"""
emailer.py — Send deal alert emails to subscribers

Sends emails via SMTP (Gmail, Mailgun SMTP, etc.)
Configure SMTP_* env vars in .env to enable.
"""

import smtplib
import logging
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from typing import List

import config
import database as db

logger = logging.getLogger(__name__)


def _build_deal_html(deal: dict) -> str:
    savings = deal["baseline_inr"] - deal["price_inr"]
    stops = "Non-stop" if deal["stops"] == 0 else "1 Stop"

    return f"""
    <div style="font-family:sans-serif;max-width:600px;margin:0 auto;background:#0a0a0f;color:#f1f0ee;border-radius:16px;overflow:hidden;">
      <div style="background:#f97316;padding:24px 32px;text-align:center;">
        <h1 style="margin:0;font-size:28px;font-weight:800;">✈ SkySnag Deal Alert</h1>
        <p style="margin:8px 0 0;opacity:0.9;font-size:16px;">{deal['discount_pct']}% off — {deal['from_city']} → {deal['to_city']}</p>
      </div>
      <div style="padding:32px;">
        <h2 style="font-size:32px;font-weight:800;margin:0 0 8px;">{deal['to_city']}, {deal['to_country']}</h2>
        <p style="color:#8b8b9e;margin:0 0 24px;">{stops} · {deal['airline']} · {deal['travel_class']} · Baggage {deal['baggage']}</p>
        <div style="background:#17171f;border-radius:12px;padding:24px;margin-bottom:24px;text-align:center;">
          <p style="color:#8b8b9e;font-size:13px;margin:0 0 4px;text-transform:uppercase;letter-spacing:1px;">Deal Price</p>
          <p style="font-size:48px;font-weight:800;color:#f97316;margin:4px 0;">₹{deal['price_inr']:,}</p>
          <p style="color:#8b8b9e;text-decoration:line-through;margin:0;">Usual: ₹{deal['baseline_inr']:,}</p>
          <p style="color:#22c55e;font-weight:600;margin:8px 0 0;">You save ₹{savings:,}</p>
        </div>
        <a href="{deal.get('google_flights_url','https://flights.google.com')}"
           style="display:block;background:#f97316;color:#fff;text-decoration:none;text-align:center;border-radius:10px;padding:16px;font-size:16px;font-weight:700;margin-bottom:16px;">
           Book on Google Flights →
        </a>
        <p style="color:#8b8b9e;font-size:12px;text-align:center;">
          Deals go fast. This price may change without notice. Always verify on Google Flights before booking.
        </p>
      </div>
      <div style="border-top:1px solid #2a2a3a;padding:16px 32px;text-align:center;">
        <p style="color:#8b8b9e;font-size:12px;margin:0;">
          SkySnag · Handpicked deals for Indian travellers<br>
          <a href="#" style="color:#f97316;">Unsubscribe</a>
        </p>
      </div>
    </div>
    """


def send_deal_alert(deal: dict, emails: List[str]):
    """Send a deal alert email to a list of addresses."""
    if not config.SMTP_USER or not config.SMTP_PASSWORD:
        logger.info(f"[EMAIL STUB] Would send deal alert ({deal['from_city']}→{deal['to_city']}) to {len(emails)} subscribers")
        return

    subject = f"✈ {deal['discount_pct']}% off: {deal['from_city']} → {deal['to_city']} for ₹{deal['price_inr']:,}"
    html = _build_deal_html(deal)

    try:
        with smtplib.SMTP(config.SMTP_HOST, config.SMTP_PORT) as smtp:
            smtp.starttls()
            smtp.login(config.SMTP_USER, config.SMTP_PASSWORD)

            for email in emails:
                msg = MIMEMultipart("alternative")
                msg["Subject"] = subject
                msg["From"]    = config.FROM_EMAIL
                msg["To"]      = email
                msg.attach(MIMEText(html, "html"))
                smtp.sendmail(config.FROM_EMAIL, email, msg.as_string())

        logger.info(f"✅ Sent deal alert to {len(emails)} subscribers")
    except Exception as e:
        logger.error(f"Email send error: {e}")


def notify_subscribers_for_deal(deal: dict):
    """
    Load all active subscribers whose home airport matches the deal origin,
    then send them the alert.
    """
    import sqlite3
    conn = db.get_db()
    c = conn.cursor()

    # Free users get notified for non-locked deals; premium for all
    c.execute("""
        SELECT email FROM subscribers
        WHERE home_airport LIKE ? AND is_active=1
    """, (f"%{deal['from_code']}%",))

    emails = [row["email"] for row in c.fetchall()]
    conn.close()

    if emails:
        send_deal_alert(deal, emails)
