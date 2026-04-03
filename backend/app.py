"""
app.py — SkySnag Flask REST API

Endpoints:
  GET  /api/deals              → list active deals (filter by region, premium)
  GET  /api/deals/<id>         → single deal detail
  GET  /api/search             → search flights for a specific route + dates
  POST /api/subscribe          → subscribe to deal alerts
  GET  /api/savings            → savings calculator
  GET  /api/stats              → platform stats
  POST /api/admin/scan         → trigger manual scan (admin only)
  GET  /api/health             → health check

Run dev server:
  python app.py

Run production:
  gunicorn -w 2 -b 0.0.0.0:5000 app:app
"""

import logging
import os
import json
from datetime import datetime, timedelta
from functools import wraps

from flask import Flask, jsonify, request, abort
from flask_cors import CORS

import config
import database as db
import deal_finder as finder
import emailer
import scheduler

# ── App setup ─────────────────────────────────────────────────────────────────

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

app = Flask(__name__)
app.secret_key = config.SECRET_KEY
CORS(app, resources={r"/api/*": {"origins": "*"}})

# ── Startup ────────────────────────────────────────────────────────────────────

with app.app_context():
    db.init_db()

    # If no SerpApi key: seed demo data so the site works out of the box
    if not config.SERPAPI_KEY:
        logger.warning("⚠️  No SERPAPI_KEY set — loading demo deals")
        finder.seed_demo_deals()
    else:
        logger.info(f"✅ SerpApi key configured — live deal scanning enabled")
        # Start background scheduler
        scheduler.start(run_immediately=True)


# ── Helpers ────────────────────────────────────────────────────────────────────

def fmt_inr(n: int) -> str:
    return f"₹{n:,}"


def deal_to_json(d: dict) -> dict:
    """Serialise a deal row into a clean API response dict."""
    savings = d["baseline_inr"] - d["price_inr"]
    return {
        "id":              d["id"],
        "from":            {"code": d["from_code"], "city": d["from_city"]},
        "to":              {"code": d["to_code"],   "city": d["to_city"],
                            "country": d["to_country"], "region": d["to_region"]},
        "image":           d.get("to_img"),
        "airline":         d["airline"],
        "price":           d["price_inr"],
        "price_fmt":       fmt_inr(d["price_inr"]),
        "baseline":        d["baseline_inr"],
        "baseline_fmt":    fmt_inr(d["baseline_inr"]),
        "savings":         savings,
        "savings_fmt":     fmt_inr(savings),
        "discount_pct":    d["discount_pct"],
        "stops":           d["stops"],
        "stops_label":     "Non-stop" if d["stops"] == 0 else "1 Stop",
        "layover_airport": d.get("layover_airport"),
        "layover_mins":    d.get("layover_mins"),
        "baggage":         d.get("baggage", "Included"),
        "travel_class":    d.get("travel_class", "Economy"),
        "trip_type":       d.get("trip_type", "Round Trip"),
        "outbound_date":   d.get("outbound_date"),
        "return_date":     d.get("return_date"),
        "valid_months":    d.get("valid_months", []),
        "booking_url":     d.get("google_flights_url"),
        "is_mistake_fare": bool(d.get("is_mistake_fare")),
        "locked":          d.get("locked", False),
        "found_at":        d.get("found_at"),
        "date_options":    d.get("date_options", []),
    }


def require_admin(f):
    """Simple admin gate — checks X-Admin-Key header against SECRET_KEY."""
    @wraps(f)
    def wrapper(*args, **kwargs):
        key = request.headers.get("X-Admin-Key", "")
        if key != config.SECRET_KEY:
            abort(403, "Unauthorized")
        return f(*args, **kwargs)
    return wrapper


# ── Routes ─────────────────────────────────────────────────────────────────────

@app.get("/api/health")
def health():
    return jsonify({
        "status":     "ok",
        "time":       datetime.utcnow().isoformat(),
        "live_data":  bool(config.SERPAPI_KEY),
        "version":    "1.0.0",
    })


@app.get("/api/deals")
def list_deals():
    """
    Query params:
      region    → all | asia | europe | americas | middleeast
      premium   → 0 | 1 (unlocks all cards; real app would verify subscription)
      limit     → int (default 50)
    """
    region  = request.args.get("region", "all")
    premium = request.args.get("premium", "0") == "1"
    limit   = min(int(request.args.get("limit", 50)), 100)

    deals = db.get_deals(region=region, limit=limit, premium=premium)

    return jsonify({
        "deals":    [deal_to_json(d) for d in deals],
        "total":    len(deals),
        "live":     bool(config.SERPAPI_KEY),
        "region":   region,
    })


@app.get("/api/deals/<int:deal_id>")
def get_deal(deal_id: int):
    conn = db.get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM deals WHERE id=? AND is_active=1", (deal_id,))
    row = c.fetchone()
    conn.close()

    if not row:
        abort(404, "Deal not found or expired")

    d = dict(row)
    d["valid_months"] = json.loads(d["valid_months"] or "[]")
    d["date_options"] = json.loads(d.get("date_options") or "[]")
    d["locked"] = False
    return jsonify(deal_to_json(d))


@app.get("/api/search")
def search_flights():
    """
    Live flight search for a specific route and date range.
    Query params: from, to, outbound_date, return_date, travelers (default 1)
    """
    origin      = request.args.get("from", "").upper()
    destination = request.args.get("to",   "").upper()
    out_date    = request.args.get("outbound_date")
    ret_date    = request.args.get("return_date")
    travelers   = int(request.args.get("travelers", 1))

    if not all([origin, destination, out_date, ret_date]):
        return jsonify({"error": "from, to, outbound_date, return_date are required"}), 400

    if not config.SERPAPI_KEY:
        return jsonify({
            "error":   "live_search_unavailable",
            "message": "Live search requires a SerpApi key. Showing curated deals instead.",
            "redirect": "/api/deals"
        }), 503

    result = finder.fetch_google_flights(origin, destination, out_date, ret_date)

    if not result:
        return jsonify({"found": False, "message": "No qualifying flights found for this route and dates"}), 200

    price_per_person = result["price_inr"]
    total_price = price_per_person * travelers

    # Find baseline for this route
    dest_info = next((d for d in config.DESTINATIONS_UNIQUE if d["code"] == destination), None)
    baseline  = dest_info["baseline"] if dest_info else price_per_person
    live_base = db.get_rolling_baseline(origin, destination) or baseline
    discount  = max(0, round(100 * (live_base - price_per_person) / live_base))

    google_url = finder._build_google_flights_url(origin, destination, out_date, ret_date)

    return jsonify({
        "found":      True,
        "origin":     origin,
        "destination": destination,
        "outbound_date": out_date,
        "return_date":   ret_date,
        "travelers":  travelers,
        "airline":    result["airline"],
        "price_per_person": price_per_person,
        "price_per_person_fmt": fmt_inr(price_per_person),
        "total_price": total_price,
        "total_price_fmt": fmt_inr(total_price),
        "baseline":   live_base,
        "discount_pct": discount,
        "is_deal":    discount >= config.MIN_DISCOUNT_PCT,
        "stops":      result["stops"],
        "stops_label": "Non-stop" if result["stops"] == 0 else "1 Stop",
        "baggage":    result.get("baggage", "Included"),
        "booking_url": google_url,
    })


@app.get("/api/savings")
def savings_calculator():
    """
    Calculate savings for a destination.
    Query params: to (airport code), travelers (default 1)
    """
    to_code   = request.args.get("to", "").upper()
    travelers = int(request.args.get("travelers", 1))

    if not to_code:
        return jsonify({"error": "to parameter required"}), 400

    dest = next((d for d in config.DESTINATIONS_UNIQUE if d["code"] == to_code), None)
    if not dest:
        return jsonify({"error": "Unknown destination"}), 404

    baseline = dest["baseline"]

    # Best active deal for this destination
    conn = db.get_db()
    c = conn.cursor()
    c.execute("""
        SELECT * FROM deals WHERE to_code=? AND is_active=1
        ORDER BY discount_pct DESC LIMIT 1
    """, (to_code,))
    row = c.fetchone()
    conn.close()

    if row:
        deal_price   = row["price_inr"]
        discount_pct = row["discount_pct"]
        airline      = row["airline"]
        booking_url  = row["google_flights_url"]
        stops_label  = "Non-stop" if row["stops"] == 0 else "1 Stop"
    else:
        # Estimate: use 55% of baseline as a likely deal price
        deal_price   = round(baseline * 0.45)
        discount_pct = 55
        airline      = "Various airlines"
        booking_url  = None
        stops_label  = "Varies"

    savings_pp    = baseline - deal_price
    total_savings = savings_pp * travelers

    return jsonify({
        "destination":      dest["city"],
        "country":          dest["country"],
        "travelers":        travelers,
        "usual_price_pp":   baseline,
        "usual_price_fmt":  fmt_inr(baseline),
        "deal_price_pp":    deal_price,
        "deal_price_fmt":   fmt_inr(deal_price),
        "total_usual":      baseline * travelers,
        "total_deal":       deal_price * travelers,
        "total_savings":    total_savings,
        "total_savings_fmt": fmt_inr(total_savings),
        "discount_pct":     discount_pct,
        "airline":          airline,
        "stops_label":      stops_label,
        "booking_url":      booking_url,
        "live_deal":        row is not None,
    })


@app.post("/api/subscribe")
def subscribe():
    data = request.get_json(silent=True) or {}
    email   = (data.get("email") or "").strip().lower()
    airport = (data.get("airport") or "").strip()
    plan    = data.get("plan", "free")

    if not email or "@" not in email:
        return jsonify({"error": "Valid email required"}), 400
    if not airport:
        return jsonify({"error": "Home airport required"}), 400
    if plan not in ("free", "premium"):
        plan = "free"

    result = db.add_subscriber(email, airport, plan)
    return jsonify(result)


@app.get("/api/stats")
def stats():
    conn = db.get_db()
    c = conn.cursor()

    c.execute("SELECT COUNT(*) as n FROM deals WHERE is_active=1")
    active_deals = c.fetchone()["n"]

    c.execute("SELECT AVG(discount_pct) as avg FROM deals WHERE is_active=1")
    avg_discount = round(c.fetchone()["avg"] or 0)

    c.execute("SELECT MAX(discount_pct) as mx FROM deals WHERE is_active=1")
    max_discount = c.fetchone()["mx"] or 0

    c.execute("SELECT SUM(baseline_inr - price_inr) as total FROM deals WHERE is_active=1")
    total_savings = c.fetchone()["total"] or 0

    c.execute("SELECT COUNT(*) as n FROM scan_log WHERE scanned_at > datetime('now','-24 hours')")
    scans_24h = c.fetchone()["n"]

    c.execute("SELECT COUNT(*) as n FROM scan_log WHERE is_deal=1")
    deals_all_time = c.fetchone()["n"]

    conn.close()

    return jsonify({
        "active_deals":     active_deals,
        "avg_discount_pct": avg_discount,
        "max_discount_pct": max_discount,
        "total_savings_inr": total_savings,
        "scans_last_24h":   scans_24h,
        "deals_found_all_time": deals_all_time,
        "subscribers":      db.get_subscriber_count(),
        "live_data":        bool(config.SERPAPI_KEY),
        "scan_interval_h":  config.SCAN_INTERVAL_HOURS,
        "min_discount_pct": config.MIN_DISCOUNT_PCT,
    })


@app.get("/api/destinations")
def destinations():
    return jsonify({
        "departures":   config.DEPARTURE_AIRPORTS,
        "destinations": [
            {"code": d["code"], "city": d["city"],
             "country": d["country"], "region": d["region"]}
            for d in config.DESTINATIONS_UNIQUE
        ],
    })


@app.post("/api/admin/scan")
@require_admin
def trigger_scan():
    """Manually trigger a full deal scan (admin only)."""
    import threading
    t = threading.Thread(target=finder.run_full_scan, daemon=True)
    t.start()
    return jsonify({"status": "scan_started", "message": "Deal scan running in background"})


@app.post("/api/admin/seed")
@require_admin
def seed():
    """Re-seed demo deals."""
    finder.seed_demo_deals()
    return jsonify({"status": "ok", "message": f"Seeded {len(finder.DEMO_DEALS)} demo deals"})


@app.errorhandler(404)
def not_found(e):
    return jsonify({"error": str(e)}), 404


@app.errorhandler(403)
def forbidden(e):
    return jsonify({"error": str(e)}), 403


@app.errorhandler(500)
def server_error(e):
    logger.error(f"500: {e}", exc_info=True)
    return jsonify({"error": "Internal server error"}), 500


# ── Run ────────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    port = int(os.getenv("PORT", 5000))
    debug = os.getenv("FLASK_ENV") == "development"
    logger.info(f"🚀 SkySnag API starting on port {port} (debug={debug})")
    app.run(host="0.0.0.0", port=port, debug=debug, use_reloader=False)
