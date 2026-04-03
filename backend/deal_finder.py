"""
deal_finder.py — Core engine for SkySnag

Key improvements:
- Baseline prices are frozen for 30 days once set — no wasted API calls
- Google Flights deep link uses actual dates and airport codes found
- Baseline auto-updates from collected price history (monthly)
"""

import time
import random
import logging
from datetime import datetime, timedelta
from typing import Optional

import requests

import config
import database as db

logger = logging.getLogger(__name__)

SERPAPI_BASE = "https://serpapi.com/search.json"


# ── Google Flights deep link (pre-fills exact route + dates) ──────────────────

def _build_google_flights_url(origin, dest, out_date, ret_date):
    """
    Build a Google Flights URL that reliably navigates to search results for
    the exact route and dates. Uses ?q= which is the current supported format
    (the old #flt= hash is deprecated and no longer pre-fills the search form).
    """
    from urllib.parse import quote
    # Natural-language query: Google Flights reads this and shows results
    q = quote(f"Flights from {origin} to {dest} on {out_date} return {ret_date}")
    return f"https://www.google.com/travel/flights?q={q}&hl=en&gl=in"


# ── Baseline management (frozen for 30 days) ──────────────────────────────────

def get_frozen_baseline(from_code: str, to_code: str, config_default: int) -> int:
    """
    Returns the baseline price for a route.

    Priority order:
    1. If we have a saved baseline that is less than 30 days old → use it (no API call)
    2. If we have 6+ prices in price_history → compute median, save it, freeze it
    3. Fall back to config default

    This means baselines are only recalculated once a month max.
    """
    conn = db.get_db()
    c = conn.cursor()

    # Check if we have a frozen baseline that is still fresh
    c.execute("""
        SELECT baseline_price, updated_at FROM baseline_cache
        WHERE from_code=? AND to_code=?
        LIMIT 1
    """, (from_code, to_code))
    row = c.fetchone()
    conn.close()

    if row:
        updated_at = datetime.fromisoformat(row["updated_at"])
        age_days = (datetime.utcnow() - updated_at).days
        if age_days < config.BASELINE_FREEZE_DAYS:
            return row["baseline_price"]

    # No frozen baseline or it's stale — try to compute from price history
    live = db.get_rolling_baseline(from_code, to_code, days=90)
    if live:
        _save_baseline_cache(from_code, to_code, live)
        return live

    # Fall back to config default, save it so we don't keep checking
    _save_baseline_cache(from_code, to_code, config_default)
    return config_default


def _save_baseline_cache(from_code: str, to_code: str, price: int):
    """Save or update the frozen baseline for a route."""
    conn = db.get_db()
    now = datetime.utcnow().isoformat()
    conn.execute("""
        INSERT INTO baseline_cache (from_code, to_code, baseline_price, updated_at)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(from_code, to_code) DO UPDATE SET
            baseline_price=excluded.baseline_price,
            updated_at=excluded.updated_at
    """, (from_code, to_code, price, now))
    conn.commit()
    conn.close()


# ── SerpApi call ──────────────────────────────────────────────────────────────

def _serpapi_search(params: dict) -> dict:
    params["api_key"] = config.SERPAPI_KEY
    resp = requests.get(SERPAPI_BASE, params=params, timeout=20)
    resp.raise_for_status()
    return resp.json()


def fetch_google_flights(origin, destination, outbound_date, return_date,
                         travel_class=1) -> Optional[dict]:
    if not config.SERPAPI_KEY:
        return None

    params = {
        "engine":        "google_flights",
        "departure_id":  origin,
        "arrival_id":    destination,
        "outbound_date": outbound_date,
        "return_date":   return_date,
        "currency":      "INR",
        "hl":            "en",
        "gl":            "in",
        "type":          "1",
        "travel_class":  travel_class,
        "adults":        "1",
        "max_stops":     str(config.MAX_STOPS),
    }

    try:
        data = _serpapi_search(params)
    except requests.RequestException as e:
        logger.warning(f"SerpApi error ({origin}→{destination}): {e}")
        return None

    return _pick_best_flight(data, origin, destination, outbound_date, return_date)


def _pick_best_flight(data, origin, destination, out_date, ret_date) -> Optional[dict]:
    best_flights  = data.get("best_flights", []) or []
    other_flights = data.get("other_flights", []) or []
    all_options   = best_flights + other_flights

    if not all_options:
        return None

    candidates = []
    for option in all_options:
        try:
            price = option.get("price")
            if not price:
                continue

            legs = option.get("flights", [])
            if not legs:
                continue

            stops = len(legs) - 1
            if stops > config.MAX_STOPS:
                continue

            layovers = option.get("layovers", [])
            max_layover = max((l.get("duration", 0) for l in layovers), default=0)
            if max_layover > config.MAX_LAYOVER_HOURS * 60:
                continue

            airline = legs[0].get("airline", "Unknown")

            layover_airport = None
            layover_mins    = None
            if layovers:
                layover_airport = layovers[0].get("name", "")
                layover_mins    = layovers[0].get("duration", 0)

            # Prefer SerpAPI's booking_token for the most accurate deep link;
            # fall back to constructed URL if not present.
            booking_token = option.get("booking_token")
            if booking_token:
                google_url = f"https://www.google.com/travel/flights#bookable=1&token={booking_token}"
            else:
                google_url = _build_google_flights_url(origin, destination, out_date, ret_date)

            candidates.append({
                "price_inr":          int(price),
                "airline":            airline,
                "stops":              stops,
                "layover_airport":    layover_airport,
                "layover_mins":       layover_mins,
                "baggage":            "Included",
                "google_flights_url": google_url,
                "total_duration":     option.get("total_duration", 0),
            })

        except Exception as e:
            logger.debug(f"Skipping option: {e}")
            continue

    if not candidates:
        return None

    candidates.sort(key=lambda x: (x["stops"], x["price_inr"]))
    return candidates[0]


# ── Date helpers ──────────────────────────────────────────────────────────────

def _generate_search_dates(months_ahead=3):
    pairs = []
    today = datetime.utcnow().date()
    for month_offset in range(1, months_ahead + 1):
        out = today.replace(day=1) + timedelta(days=32 * month_offset)
        out = out.replace(day=10)
        ret = out + timedelta(days=8)
        pairs.append((out.isoformat(), ret.isoformat()))
        out2 = out.replace(day=20)
        ret2 = out2 + timedelta(days=7)
        pairs.append((out2.isoformat(), ret2.isoformat()))
    return pairs


def _month_names(date_str):
    try:
        d = datetime.strptime(date_str, "%Y-%m-%d")
        return d.strftime("%b %Y")
    except Exception:
        return date_str


# ── Main scan logic ───────────────────────────────────────────────────────────

def scan_route(origin: dict, destination: dict) -> Optional[dict]:
    ocode = origin["code"]
    dcode = destination["code"]

    # Use frozen baseline — only recalculates once every 30 days
    baseline = get_frozen_baseline(ocode, dcode, destination["baseline"])

    date_pairs = _generate_search_dates(months_ahead=3)

    # Collect ALL qualifying date options so we can show multiple dates in the modal
    qualifying_options = []
    full_results = {}  # out_date -> full result dict

    for out_date, ret_date in date_pairs:
        result = fetch_google_flights(ocode, dcode, out_date, ret_date)
        if not result:
            continue

        price = result["price_inr"]

        # Log every price to build up history over time
        db.log_price(ocode, dcode, price)

        discount = round(100 * (baseline - price) / baseline)
        db.log_scan(ocode, dcode, price, is_deal=(discount >= config.MIN_DISCOUNT_PCT))

        logger.info(f"{ocode}→{dcode} {out_date}: ₹{price:,} ({discount}% off baseline ₹{baseline:,})")

        if discount < config.MIN_DISCOUNT_PCT:
            time.sleep(random.uniform(1.5, 3.0))
            continue

        qualifying_options.append({
            "outbound_date":     out_date,
            "return_date":       ret_date,
            "price_inr":         price,
            "discount_pct":      discount,
            "airline":           result["airline"],
            "stops":             result["stops"],
            "google_flights_url": result.get("google_flights_url"),
        })
        full_results[out_date] = result

        time.sleep(random.uniform(1.5, 3.0))

    if not qualifying_options:
        return None

    # Sort options by price ascending — cheapest first
    qualifying_options.sort(key=lambda x: x["price_inr"])
    cheapest_opt = qualifying_options[0]
    cheapest_result = full_results[cheapest_opt["outbound_date"]]

    expires_at = (datetime.utcnow() + timedelta(hours=config.DEAL_EXPIRY_HOURS)).isoformat()
    is_mistake = cheapest_opt["discount_pct"] >= 70

    deal = {
        "from_code":         ocode,
        "from_city":         origin["city"],
        "to_code":           dcode,
        "to_city":           destination["city"],
        "to_country":        destination["country"],
        "to_region":         destination["region"],
        "to_img":            destination.get("img"),
        "airline":           cheapest_result["airline"],
        "price_inr":         cheapest_opt["price_inr"],
        "baseline_inr":      baseline,
        "discount_pct":      cheapest_opt["discount_pct"],
        "stops":             cheapest_result["stops"],
        "layover_airport":   cheapest_result.get("layover_airport"),
        "layover_mins":      cheapest_result.get("layover_mins"),
        "baggage":           cheapest_result.get("baggage", "Included"),
        "travel_class":      "Economy",
        "trip_type":         "Round Trip",
        "outbound_date":     cheapest_opt["outbound_date"],
        "return_date":       cheapest_opt["return_date"],
        "valid_months":      list({_month_names(o["outbound_date"]) for o in qualifying_options}),
        "google_flights_url": cheapest_opt["google_flights_url"],
        "is_mistake_fare":   int(is_mistake),
        "expires_at":        expires_at,
        "date_options":      qualifying_options,  # all qualifying dates sorted cheapest first
    }

    deal_id = db.upsert_deal(deal)
    logger.info(f"✅ Deal saved: {ocode}→{dcode} ₹{cheapest_opt['price_inr']:,} ({cheapest_opt['discount_pct']}% off) {len(qualifying_options)} date options, id={deal_id}")

    return deal


def run_full_scan():
    db.expire_old_deals()
    departures   = config.DEPARTURE_AIRPORTS
    destinations = config.DESTINATIONS_UNIQUE

    total = len(departures) * len(destinations)
    logger.info(f"🔍 Starting full scan: {total} route combinations")

    deals_found = 0
    for origin in departures:
        for dest in destinations:
            try:
                deal = scan_route(origin, dest)
                if deal:
                    deals_found += 1
            except Exception as e:
                logger.error(f"Error scanning {origin['code']}→{dest['code']}: {e}")
                db.log_scan(origin["code"], dest["code"], error=str(e))
            time.sleep(random.uniform(2, 4))

    logger.info(f"✅ Scan complete. {deals_found} new deals found.")
    return deals_found


# ── Demo seeder ───────────────────────────────────────────────────────────────
# URLs are generated at seed time via _build_google_flights_url so they always
# reflect the current URL format — never hardcoded.

_DEMO_RAW = [
    {
        "from_code":"BOM","from_city":"Mumbai","to_code":"HND","to_city":"Tokyo","to_country":"Japan",
        "to_region":"asia","to_img":"https://images.unsplash.com/photo-1540959733332-eab4deabeeaf?w=600&q=80",
        "airline":"Japan Airlines","price_inr":39162,"baseline_inr":80000,"discount_pct":51,
        "stops":0,"layover_airport":None,"layover_mins":None,"baggage":"Included",
        "travel_class":"Economy","trip_type":"Round Trip",
        "outbound_date":"2026-06-20","return_date":"2026-06-27",
        "valid_months":["Jun 2026","Jul 2026"],"is_mistake_fare":0,
        "date_options_raw":[
            ("2026-06-20","2026-06-27","Japan Airlines",39162,0,51),
            ("2026-06-10","2026-06-18","ANA Airways",  43073,0,46),
            ("2026-07-10","2026-07-17","Japan Airlines",44800,0,44),
            ("2026-07-20","2026-07-27","ANA Airways",  47200,0,41),
        ],
    },
    {
        "from_code":"BOM","from_city":"Mumbai","to_code":"FCO","to_city":"Rome","to_country":"Italy",
        "to_region":"europe","to_img":"https://images.unsplash.com/photo-1552832230-c0197dd311b5?w=600&q=80",
        "airline":"Emirates","price_inr":45311,"baseline_inr":70000,"discount_pct":35,
        "stops":1,"layover_airport":"Dubai","layover_mins":90,"baggage":"Included",
        "travel_class":"Economy","trip_type":"Round Trip",
        "outbound_date":"2026-05-10","return_date":"2026-05-18",
        "valid_months":["May 2026","Jun 2026"],"is_mistake_fare":0,
        "date_options_raw":[
            ("2026-05-10","2026-05-18","Emirates",     45311,1,35),
            ("2026-05-20","2026-05-28","Emirates",     47800,1,32),
            ("2026-06-10","2026-06-18","Qatar Airways",49500,1,29),
        ],
    },
    {
        "from_code":"BOM","from_city":"Mumbai","to_code":"BCN","to_city":"Barcelona","to_country":"Spain",
        "to_region":"europe","to_img":"https://images.unsplash.com/photo-1539037116277-4db20889f2d4?w=600&q=80",
        "airline":"Qatar Airways","price_inr":48512,"baseline_inr":72000,"discount_pct":33,
        "stops":1,"layover_airport":"Doha","layover_mins":100,"baggage":"Included",
        "travel_class":"Economy","trip_type":"Round Trip",
        "outbound_date":"2026-05-10","return_date":"2026-05-18",
        "valid_months":["May 2026","Jun 2026"],"is_mistake_fare":0,
        "date_options_raw":[
            ("2026-05-10","2026-05-18","Qatar Airways",48512,1,33),
            ("2026-05-20","2026-05-28","Qatar Airways",51200,1,29),
            ("2026-06-10","2026-06-18","Emirates",     53800,1,25),
        ],
    },
]


def seed_demo_deals():
    expires = (datetime.utcnow() + timedelta(hours=48)).isoformat()
    for raw in _DEMO_RAW:
        d = {k: v for k, v in raw.items() if k != "date_options_raw"}
        d["google_flights_url"] = _build_google_flights_url(
            d["from_code"], d["to_code"], d["outbound_date"], d["return_date"]
        )
        d["date_options"] = [
            {
                "outbound_date": out, "return_date": ret,
                "price_inr": price, "discount_pct": disc,
                "airline": airline, "stops": stops,
                "google_flights_url": _build_google_flights_url(
                    d["from_code"], d["to_code"], out, ret
                ),
            }
            for out, ret, airline, price, stops, disc in raw["date_options_raw"]
        ]
        d["expires_at"] = expires
        db.upsert_deal(d)
    logger.info(f"Seeded {len(_DEMO_RAW)} demo deals")
