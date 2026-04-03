"""
database.py — SQLite schema and helpers for SkySnag
Tables: deals, subscribers, price_history, scan_log
"""

import sqlite3
import json
from datetime import datetime
from config import DATABASE_PATH


# ── Bootstrap ─────────────────────────────────────────────────────────────────

def get_db():
    conn = sqlite3.connect(DATABASE_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db():
    conn = get_db()
    c = conn.cursor()

    c.executescript("""
    CREATE TABLE IF NOT EXISTS deals (
        id              INTEGER PRIMARY KEY AUTOINCREMENT,
        from_code       TEXT NOT NULL,
        from_city       TEXT NOT NULL,
        to_code         TEXT NOT NULL,
        to_city         TEXT NOT NULL,
        to_country      TEXT NOT NULL,
        to_region       TEXT NOT NULL,
        to_img          TEXT,
        airline         TEXT NOT NULL,
        price_inr       INTEGER NOT NULL,
        baseline_inr    INTEGER NOT NULL,
        discount_pct    INTEGER NOT NULL,
        stops           INTEGER NOT NULL,       -- 0 = non-stop, 1 = one-stop
        layover_airport TEXT,
        layover_mins    INTEGER,
        baggage         TEXT DEFAULT 'Included',
        travel_class    TEXT DEFAULT 'Economy',
        trip_type       TEXT DEFAULT 'Round Trip',
        outbound_date   TEXT,
        return_date     TEXT,
        valid_months    TEXT,                   -- JSON list e.g. ["Mar","Apr","May"]
        google_flights_url TEXT,
        is_mistake_fare INTEGER DEFAULT 0,
        is_active       INTEGER DEFAULT 1,
        found_at        TEXT NOT NULL,
        expires_at      TEXT NOT NULL
    );

    CREATE TABLE IF NOT EXISTS price_history (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        from_code   TEXT NOT NULL,
        to_code     TEXT NOT NULL,
        price_inr   INTEGER NOT NULL,
        scanned_at  TEXT NOT NULL
    );

    CREATE TABLE IF NOT EXISTS subscribers (
        id              INTEGER PRIMARY KEY AUTOINCREMENT,
        email           TEXT UNIQUE NOT NULL,
        home_airport    TEXT NOT NULL,
        plan            TEXT DEFAULT 'free',    -- 'free' | 'premium'
        is_active       INTEGER DEFAULT 1,
        subscribed_at   TEXT NOT NULL
    );

    CREATE TABLE IF NOT EXISTS scan_log (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        from_code   TEXT NOT NULL,
        to_code     TEXT NOT NULL,
        price_found INTEGER,
        is_deal     INTEGER DEFAULT 0,
        error       TEXT,
        scanned_at  TEXT NOT NULL
    );

    CREATE TABLE IF NOT EXISTS baseline_cache (
        from_code       TEXT NOT NULL,
        to_code         TEXT NOT NULL,
        baseline_price  INTEGER NOT NULL,
        updated_at      TEXT NOT NULL,
        PRIMARY KEY (from_code, to_code)
    );

    CREATE INDEX IF NOT EXISTS idx_deals_region   ON deals(to_region);
    CREATE INDEX IF NOT EXISTS idx_deals_active   ON deals(is_active);
    CREATE INDEX IF NOT EXISTS idx_deals_discount ON deals(discount_pct DESC);
    CREATE INDEX IF NOT EXISTS idx_ph_route       ON price_history(from_code, to_code);
    """)

    conn.commit()

    # Migration: add date_options column if it doesn't exist yet
    try:
        conn.execute("ALTER TABLE deals ADD COLUMN date_options TEXT DEFAULT '[]'")
        conn.commit()
    except Exception:
        pass  # column already exists

    conn.close()
    print("✅ Database initialised:", DATABASE_PATH)


# ── Deal helpers ───────────────────────────────────────────────────────────────

def upsert_deal(deal: dict) -> int:
    """Insert or update a deal (matched by from+to route). Returns deal id."""
    conn = get_db()
    c = conn.cursor()

    c.execute("""
        SELECT id FROM deals
        WHERE from_code=? AND to_code=? AND is_active=1
        LIMIT 1
    """, (deal["from_code"], deal["to_code"]))
    row = c.fetchone()

    now = datetime.utcnow().isoformat()

    date_options_json = json.dumps(deal.get("date_options", []))

    if row:
        c.execute("""
            UPDATE deals SET
                price_inr=?, discount_pct=?, airline=?, stops=?,
                layover_airport=?, layover_mins=?, outbound_date=?,
                return_date=?, google_flights_url=?, is_mistake_fare=?,
                date_options=?, found_at=?, expires_at=?
            WHERE id=?
        """, (
            deal["price_inr"], deal["discount_pct"], deal["airline"],
            deal["stops"], deal.get("layover_airport"), deal.get("layover_mins"),
            deal.get("outbound_date"), deal.get("return_date"),
            deal.get("google_flights_url"), deal.get("is_mistake_fare", 0),
            date_options_json, now, deal["expires_at"], row["id"]
        ))
        deal_id = row["id"]
    else:
        c.execute("""
            INSERT INTO deals (
                from_code, from_city, to_code, to_city, to_country, to_region,
                to_img, airline, price_inr, baseline_inr, discount_pct, stops,
                layover_airport, layover_mins, baggage, travel_class, trip_type,
                outbound_date, return_date, valid_months, google_flights_url,
                is_mistake_fare, is_active, found_at, expires_at, date_options
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,1,?,?,?)
        """, (
            deal["from_code"], deal["from_city"],
            deal["to_code"],   deal["to_city"],   deal["to_country"], deal["to_region"],
            deal.get("to_img"),
            deal["airline"], deal["price_inr"], deal["baseline_inr"], deal["discount_pct"],
            deal["stops"], deal.get("layover_airport"), deal.get("layover_mins"),
            deal.get("baggage", "Included"), deal.get("travel_class", "Economy"),
            deal.get("trip_type", "Round Trip"),
            deal.get("outbound_date"), deal.get("return_date"),
            json.dumps(deal.get("valid_months", [])),
            deal.get("google_flights_url"),
            deal.get("is_mistake_fare", 0),
            now, deal["expires_at"], date_options_json
        ))
        deal_id = c.lastrowid

    conn.commit()
    conn.close()
    return deal_id


def get_deals(region: str = None, limit: int = 50, premium: bool = False) -> list:
    conn = get_db()
    c = conn.cursor()

    # Fetch a larger set so we can deduplicate by (from_code, to_city) in Python
    query = "SELECT * FROM deals WHERE is_active=1"
    params = []

    if region and region != "all":
        query += " AND to_region=?"
        params.append(region)

    query += " ORDER BY price_inr ASC"  # sort ascending so cheapest wins dedup

    c.execute(query, params)
    rows = c.fetchall()
    conn.close()

    # Deduplicate: one card per (from_code, to_city), keeping the cheapest price row
    seen: dict = {}
    for r in rows:
        key = (r["from_code"], r["to_city"])
        if key not in seen:
            seen[key] = dict(r)
        # Since rows are sorted by price_inr ASC, first seen is always cheapest

    # Sort the unique deals by discount_pct descending, then apply limit
    unique_deals = sorted(seen.values(), key=lambda x: -x["discount_pct"])[:limit]

    deals = []
    for i, d in enumerate(unique_deals):
        d["locked"] = (not premium) and (i % 4 == 3)
        d["valid_months"] = json.loads(d["valid_months"] or "[]")
        d["stops_label"] = "Non-stop" if d["stops"] == 0 else "1 Stop"
        d["date_options"] = json.loads(d.get("date_options") or "[]")
        deals.append(d)

    return deals


def expire_old_deals(max_age_hours: int = 48):
    conn = get_db()
    now = datetime.utcnow().isoformat()
    conn.execute(
        "UPDATE deals SET is_active=0 WHERE expires_at < ?", (now,)
    )
    conn.commit()
    conn.close()


def log_price(from_code: str, to_code: str, price: int):
    conn = get_db()
    conn.execute(
        "INSERT INTO price_history (from_code, to_code, price_inr, scanned_at) VALUES (?,?,?,?)",
        (from_code, to_code, price, datetime.utcnow().isoformat())
    )
    conn.commit()
    conn.close()


def get_rolling_baseline(from_code: str, to_code: str, days: int = 90) -> int | None:
    """Return median price over last N days if we have enough data."""
    conn = get_db()
    c = conn.cursor()
    c.execute("""
        SELECT price_inr FROM price_history
        WHERE from_code=? AND to_code=?
          AND scanned_at > datetime('now', ? || ' days')
        ORDER BY price_inr
    """, (from_code, to_code, f"-{days}"))
    rows = c.fetchall()
    conn.close()

    if len(rows) < 5:
        return None

    prices = [r["price_inr"] for r in rows]
    prices.sort()
    mid = len(prices) // 2
    return prices[mid]  # median


def add_subscriber(email: str, airport: str, plan: str = "free") -> dict:
    conn = get_db()
    try:
        conn.execute(
            "INSERT INTO subscribers (email, home_airport, plan, subscribed_at) VALUES (?,?,?,?)",
            (email, airport, plan, datetime.utcnow().isoformat())
        )
        conn.commit()
        return {"ok": True, "message": "Subscribed successfully"}
    except sqlite3.IntegrityError:
        # Already subscribed — update plan if upgrading
        conn.execute(
            "UPDATE subscribers SET home_airport=?, plan=? WHERE email=?",
            (airport, plan, email)
        )
        conn.commit()
        return {"ok": True, "message": "Subscription updated"}
    finally:
        conn.close()


def get_subscriber_count() -> int:
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT COUNT(*) as n FROM subscribers WHERE is_active=1")
    n = c.fetchone()["n"]
    conn.close()
    return n


def log_scan(from_code: str, to_code: str, price: int = None,
             is_deal: bool = False, error: str = None):
    conn = get_db()
    conn.execute(
        "INSERT INTO scan_log (from_code, to_code, price_found, is_deal, error, scanned_at) VALUES (?,?,?,?,?,?)",
        (from_code, to_code, price, int(is_deal), error, datetime.utcnow().isoformat())
    )
    conn.commit()
    conn.close()
