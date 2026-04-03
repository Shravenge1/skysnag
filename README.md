# ✈ SkySnag — Dirt Cheap Flight Deals Platform

A fully functional Zomunk-style flight deal discovery platform for Indian travellers.  
Built with Python (Flask) + SQLite + SerpApi Google Flights.

---

## Architecture

```
skysnag/
├── backend/
│   ├── app.py            # Flask REST API (8 endpoints)
│   ├── config.py         # All config + route definitions  
│   ├── database.py       # SQLite schema + helpers
│   ├── deal_finder.py    # Core deal detection engine
│   ├── scheduler.py      # APScheduler background scanning
│   ├── emailer.py        # Email deal alerts
│   ├── requirements.txt
│   └── .env              # Your API keys (create this)
└── frontend/
    └── index.html        # Single-file frontend (connects to API)
```

## How the deal engine works

```
Every 6 hours:
  for each (Indian airport × destination):
    → Fetch prices from Google Flights via SerpApi
    → Log price to price_history table
    → Compare to 90-day rolling median baseline
    → If discount >= 40%:
        → Save deal to DB
        → Send email alerts to matching subscribers
    → Rate-limit: ~2-3s between route scans
```

---

## Quick Start

### 1. Get a SerpApi key (for live data)
- Sign up at https://serpapi.com (free tier = 100 searches/month)
- Paid plans from $75/month for production scale

### 2. Create .env file
```bash
cd backend
cat > .env << EOF
SERPAPI_KEY=your_serpapi_key_here
SECRET_KEY=change_this_to_random_string
FLASK_ENV=development

# Optional: Email alerts
SMTP_HOST=smtp.gmail.com
SMTP_PORT=587
SMTP_USER=your@gmail.com
SMTP_PASSWORD=your_app_password
FROM_EMAIL=deals@yourdomain.com
EOF
```

### 3. Install dependencies
```bash
cd backend
pip install -r requirements.txt
```

### 4. Run the server
```bash
python app.py
# Server starts on http://localhost:5000
```

### 5. Open the frontend
```bash
# Open frontend/index.html in a browser
# OR serve it:
cd frontend && python -m http.server 8080
# Visit http://localhost:8080
```

**Without a SerpApi key**: The app auto-seeds 12 demo deals and works fully  
**With a SerpApi key**: Live deal scanning starts immediately on launch

---

## API Endpoints

| Method | Path | Description |
|--------|------|-------------|
| GET | `/api/health` | Health check + live data status |
| GET | `/api/deals` | List active deals (filter: region, premium, limit) |
| GET | `/api/deals/<id>` | Single deal detail |
| GET | `/api/search` | Live flight search (from, to, outbound_date, return_date) |
| GET | `/api/savings` | Savings calculator (to, travelers) |
| POST | `/api/subscribe` | Subscribe to deal alerts |
| GET | `/api/stats` | Platform statistics |
| GET | `/api/destinations` | All airports and destinations |
| POST | `/api/admin/scan` | Trigger manual scan (requires X-Admin-Key header) |
| POST | `/api/admin/seed` | Re-seed demo deals |

### Example: Search for a flight
```bash
curl "http://localhost:5000/api/search?from=BOM&to=NRT&outbound_date=2025-06-10&return_date=2025-06-17"
```

### Example: Subscribe
```bash
curl -X POST http://localhost:5000/api/subscribe \
  -H "Content-Type: application/json" \
  -d '{"email":"you@example.com","airport":"BOM","plan":"free"}'
```

### Example: Savings calculator
```bash
curl "http://localhost:5000/api/savings?to=NRT&travelers=2"
```

---

## Deal Detection Logic

**What counts as a deal?**
- Price is ≥ 40% below the 90-day rolling median baseline
- Max 1 stop (no self-transfers)
- Layovers ≤ 10 hours
- Trusted airlines only (filtered by SerpApi Google Flights quality)

**What is a "mistake fare"?**
- Price is ≥ 70% below baseline (likely an airline pricing error)
- These are flagged specially — book immediately as airlines often correct them

**Baseline price:**
- Initially seeded from config.py with real market research data
- Over time, replaced by the 90-day rolling median from price_history table
- This means the baseline improves and becomes more accurate the longer the platform runs

---

## Deploying to Production

### Option A: DigitalOcean / Linode VPS
```bash
# Install gunicorn
pip install gunicorn

# Run
gunicorn -w 2 -b 0.0.0.0:5000 app:app

# Nginx config
server {
    listen 80;
    location /api/ { proxy_pass http://127.0.0.1:5000; }
    location / { root /var/www/skysnag/frontend; try_files $uri /index.html; }
}
```

### Option B: Railway / Render (free tier)
- Push to GitHub
- Add env vars in dashboard
- Deploy directly — both platforms support Flask

### Frontend
- Deploy `frontend/index.html` to Vercel, Netlify, or Cloudflare Pages for free
- Update the `API` constant in the frontend JS to your deployed backend URL

---

## SerpApi Usage & Costs

| Routes | Searches/scan | Searches/month (4 scans/day) |
|--------|---------------|-------------------------------|
| 8 airports × 20 dests × 2 date pairs | ~320/scan | ~38,400/month |

**Recommendation**: Use SerpApi's Starter plan ($75/month) which includes 5,000 searches.  
Scale up gradually — start with fewer airports/destinations and expand as you add subscribers.

**Alternative data sources:**
- **Amadeus API** (free sandbox, limited) — swap in `deal_finder.py`
- **Kiwi.com (Tequila) API** — good for multi-city and one-way deals
- **Aviation Stack** — real-time flight schedules

---

## Scaling

When you grow beyond a few thousand subscribers:

1. **Database**: Migrate SQLite → PostgreSQL (update `DATABASE_PATH` in config.py)
2. **Queue**: Add Celery + Redis for deal scanning jobs
3. **Email**: Switch to SendGrid/Mailgun for bulk sends
4. **Cache**: Add Redis cache for `/api/deals` (deals change slowly)
5. **Frontend**: Add React for dynamic filtering without page reload

---

## Monetisation (like Zomunk)

- **Free tier**: 1 in 4 deals visible
- **Premium (₹1,499/yr)**: All deals, mistake fares, early access
- **Payment**: Integrate Razorpay for INR subscriptions
  ```python
  # Add to app.py
  @app.post('/api/payment/create-order')
  def create_order():
      client = razorpay.Client(auth=(RAZORPAY_KEY, RAZORPAY_SECRET))
      order = client.order.create({'amount': 149900, 'currency': 'INR'})
      return jsonify(order)
  ```
