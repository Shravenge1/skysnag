"""
config.py — SkySnag Configuration
"""

import os
from dotenv import load_dotenv

load_dotenv()

SERPAPI_KEY = os.getenv("SERPAPI_KEY", "")
SECRET_KEY  = os.getenv("SECRET_KEY", "skysnag-dev-secret")

DATABASE_PATH = os.path.join(os.path.dirname(__file__), "skysnag.db")

SCAN_INTERVAL_HOURS   = 6
DEAL_EXPIRY_HOURS     = 48
MIN_DISCOUNT_PCT      = 40
MAX_STOPS             = 1
MAX_LAYOVER_HOURS     = 10
BASELINE_FREEZE_DAYS  = 30

DEPARTURE_AIRPORTS = [
    {"code": "BOM", "city": "Mumbai"},
    {"code": "DEL", "city": "Delhi"},
    {"code": "BLR", "city": "Bengaluru"},
    {"code": "MAA", "city": "Chennai"},
    {"code": "HYD", "city": "Hyderabad"},
    {"code": "CCU", "city": "Kolkata"},
    {"code": "PNQ", "city": "Pune"},
    {"code": "AMD", "city": "Ahmedabad"},
]

DESTINATIONS = [
    {"code": "NRT", "city": "Tokyo",        "country": "Japan",       "region": "asia",       "baseline": 80000,  "img": "https://images.unsplash.com/photo-1540959733332-eab4deabeeaf?w=600&q=80"},
    {"code": "HND", "city": "Tokyo",        "country": "Japan",       "region": "asia",       "baseline": 80000,  "img": "https://images.unsplash.com/photo-1540959733332-eab4deabeeaf?w=600&q=80"},
    {"code": "HKG", "city": "Hong Kong",    "country": "Hong Kong",   "region": "asia",       "baseline": 70000,  "img": "https://images.unsplash.com/photo-1508009603885-50cf7c579365?w=600&q=80"},
    {"code": "SIN", "city": "Singapore",    "country": "Singapore",   "region": "asia",       "baseline": 24000,  "img": "https://images.unsplash.com/photo-1525625293386-3f8f99389edd?w=600&q=80"},
    {"code": "BKK", "city": "Bangkok",      "country": "Thailand",    "region": "asia",       "baseline": 33000,  "img": "https://images.unsplash.com/photo-1501619757722-90b4f55cdfba?w=600&q=80"},
    {"code": "PNH", "city": "Phnom Penh",   "country": "Cambodia",    "region": "asia",       "baseline": 45000,  "img": "https://images.unsplash.com/photo-1528181304800-259b08848526?w=600&q=80"},
    {"code": "KUL", "city": "Kuala Lumpur", "country": "Malaysia",    "region": "asia",       "baseline": 28000,  "img": "https://images.unsplash.com/photo-1586495777744-4e6b0c24c941?w=600&q=80"},
    {"code": "ICN", "city": "Seoul",        "country": "South Korea", "region": "asia",       "baseline": 56000,  "img": "https://images.unsplash.com/photo-1517154421773-0529f29ea451?w=600&q=80"},
    {"code": "BER", "city": "Berlin",       "country": "Germany",     "region": "europe",     "baseline": 72000,  "img": "https://images.unsplash.com/photo-1467269204594-9661b134dd2b?w=600&q=80"},
    {"code": "ATH", "city": "Athens",       "country": "Greece",      "region": "europe",     "baseline": 65000,  "img": "https://images.unsplash.com/photo-1555993539-1732b0258235?w=600&q=80"},
    {"code": "LHR", "city": "London",       "country": "UK",          "region": "europe",     "baseline": 95000,  "img": "https://images.unsplash.com/photo-1513635269975-59663e0ac1ad?w=600&q=80"},
    {"code": "CDG", "city": "Paris",        "country": "France",      "region": "europe",     "baseline": 100000, "img": "https://images.unsplash.com/photo-1502602898657-3e91760cbb34?w=600&q=80"},
    {"code": "FCO", "city": "Rome",         "country": "Italy",       "region": "europe",     "baseline": 70000,  "img": "https://images.unsplash.com/photo-1552832230-c0197dd311b5?w=600&q=80"},
    {"code": "BCN", "city": "Barcelona",    "country": "Spain",       "region": "europe",     "baseline": 72000,  "img": "https://images.unsplash.com/photo-1539037116277-4db20889f2d4?w=600&q=80"},
    {"code": "AMS", "city": "Amsterdam",    "country": "Netherlands", "region": "europe",     "baseline": 105000, "img": "https://images.unsplash.com/photo-1534351590666-13e3e96b5017?w=600&q=80"},
    {"code": "JFK", "city": "New York",     "country": "USA",         "region": "americas",   "baseline": 140000, "img": "https://images.unsplash.com/photo-1490644658840-3f2e3f8c5625?w=600&q=80"},
    {"code": "YYZ", "city": "Toronto",      "country": "Canada",      "region": "americas",   "baseline": 125000, "img": "https://images.unsplash.com/photo-1507992781348-310259076fe0?w=600&q=80"},
    {"code": "LAX", "city": "Los Angeles",  "country": "USA",         "region": "americas",   "baseline": 128000, "img": "https://images.unsplash.com/photo-1444723121867-7a241cacace9?w=600&q=80"},
    {"code": "DXB", "city": "Dubai",        "country": "UAE",         "region": "middleeast", "baseline": 32000,  "img": "https://images.unsplash.com/photo-1512453979798-5ea266f8880c?w=600&q=80"},
    {"code": "DOH", "city": "Doha",         "country": "Qatar",       "region": "middleeast", "baseline": 38000,  "img": "https://images.unsplash.com/photo-1559717434-34572a1d3b67?w=600&q=80"},
]

seen = set()
DESTINATIONS_UNIQUE = []
for d in DESTINATIONS:
    if d["code"] not in seen:
        seen.add(d["code"])
        DESTINATIONS_UNIQUE.append(d)

SMTP_HOST     = os.getenv("SMTP_HOST", "smtp.gmail.com")
SMTP_PORT     = int(os.getenv("SMTP_PORT", 587))
SMTP_USER     = os.getenv("SMTP_USER", "")
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "")
FROM_EMAIL    = os.getenv("FROM_EMAIL", "deals@skysnag.in")
