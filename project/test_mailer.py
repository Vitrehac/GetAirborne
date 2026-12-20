import os
import sqlite3
import smtplib
import importlib
import requests
from urllib.parse import quote
from email.message import EmailMessage
from dotenv import load_dotenv

try:
    GoogleSearch = getattr(importlib.import_module("serpapi"), "GoogleSearch")
except ImportError:
    GoogleSearch = None

# Load environment variables
load_dotenv()

# Fetch SMTP and SerpApi settings from environment variables
SMTP_SERVER = os.getenv("SMTP_SERVER", "smtp.seznam.cz")
SMTP_PORT = int(os.getenv("SMTP_PORT", 465))
SMTP_USERNAME = os.getenv("SMTP_USERNAME")
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD")
SERPAPI_KEY = os.getenv("SERPAPI_KEY")

# Function to send a flight alert email with a direct booking URL


def get_airport_info(code):
    """Fetches full airport name and city from getairborne.db."""
    if not code:
        return "Unknown Airport"
    try:
        connection = sqlite3.connect("getairborne.db")
        cursor = connection.cursor()
        row = cursor.execute("SELECT name, city FROM airports WHERE code = ?", (code,)).fetchone()
        connection.close()
        if row:
            return f"{row[1]} ({row[0]})"
    except Exception:
        pass
    return code

# Function to fetch a direct vendor booking link from SerpApi using a booking token


def fetch_vendor_booking_url(booking_token):
    """Fetches direct vendor booking link from SerpApi using booking_token."""
    if not SERPAPI_KEY or not booking_token or GoogleSearch is None:
        return None
    try:
        params = {
            "engine": "google_flights",
            "booking_token": booking_token,
            "api_key": SERPAPI_KEY
        }
        search = GoogleSearch(params)
        results = search.get_dict()
        options = results.get("booking_options", [])
        if options and "link" in options[0]:
            return options[0]["link"]
    except Exception as e:
        print(f"Error fetching booking link from SerpApi: {e}")
    return None

# Function to fetch a one-way search URL from SerpApi


def fetch_one_way_search_url(dep_code, arr_code, outbound_date):

    # Fetches a one-way search URL from SerpApi for the given route and date.
    if not SERPAPI_KEY:
        return None
    try:
        params = {
            "engine": "google_flights",
            "departure_id": dep_code,
            "arrival_id": arr_code,
            "outbound_date": outbound_date,
            "type": "2",
            "currency": "EUR",
            "api_key": SERPAPI_KEY,
        }

        # Use requests.get instead of GoogleSearch to avoid dependency on serpapi module
        response = requests.get("https://serpapi.com/search.json", params=params, timeout=30)
        response.raise_for_status()
        return response.json().get("search_metadata", {}).get("google_flights_url")
    except Exception as error:
        print(f"Error fetching one-way search link from SerpApi: {error}")
        return None

# Function to send a flight alert email with a direct booking URL


def send_flight_alert(to_email, dep_code, arr_code, outbound_date, price, booking_token=None, booking_link=None, return_date=None):
    # Sends a flight alert email with a direct booking URL to the user.
    if not SMTP_USERNAME or not SMTP_PASSWORD:
        raise ValueError("SMTP_USERNAME or SMTP_PASSWORD is missing from your .env file.")

    # Fetch full airport names for the departure and arrival codes
    dep_full = get_airport_info(dep_code)
    arr_full = get_airport_info(arr_code)

    # A one-way route must not reuse a booking token or link from a return itinerary.
    is_one_way = str(return_date or "").lower() in {"", "none", "null", "undefined"}
    final_booking_url = None if is_one_way else booking_link
    if not final_booking_url and booking_token and not is_one_way:
        final_booking_url = fetch_vendor_booking_url(booking_token)

    # Use an API-generated one-way URL so Google cannot infer a return trip.
    if not final_booking_url:
        final_booking_url = fetch_one_way_search_url(dep_code, arr_code, outbound_date)
    if not final_booking_url:
        query = quote(f"Flights from {dep_code} to {arr_code} on {outbound_date}")
        final_booking_url = f"https://www.google.com/travel/flights?q={query}"

    # Create the email message with the flight details and price information
    # EmailMessage represents the complete email before it is handed to SMTP.
    msg = EmailMessage()
    msg["Subject"] = f"GetAirborne Deal: {dep_code} -> {arr_code} (€{price})"
    msg["From"] = SMTP_USERNAME
    msg["To"] = to_email

    # Plain text version
    msg.set_content(
        f"GetAirborne Flight Deal\n\n"
        f"Route: {dep_full} -> {arr_full}\n"
        f"Outbound Date: {outbound_date}\n"
        f"Price: €{price}\n\n"
        f"Book Flight Now: {final_booking_url}"
    )

    # HTML formatted email
    html_content = f"""
    <!DOCTYPE html>
    <html>
    <head><meta charset="utf-8"></head>
    <!-- Email body with dark theme and structured layout -->
    <body style="background-color: #121212; color: #ffffff; font-family: Arial, sans-serif; margin: 0; padding: 24px;">
        <div style="max-width: 600px; margin: 0 auto; background-color: #1e1e1e; border: 1px solid #333333; border-radius: 8px; padding: 24px; color: #ffffff;">

            <h2 style="color: #ff5722; margin-top: 0; border-bottom: 1px solid #333333; padding-bottom: 12px;">
                GetAirborne Flight Deal
            </h2>

            <div style="background-color: #2a2a2a; border-left: 4px solid #ff5722; padding: 16px; border-radius: 4px; margin: 20px 0;">
                <h3 style="color: #ffffff; margin: 0 0 12px 0; font-size: 20px;">
                    {dep_code} &rarr; {arr_code}
                </h3>
                <p style="color: #cccccc; margin: 0 0 6px 0; font-size: 14px;">
                    <strong style="color: #ff9800;">From:</strong> {dep_full}
                </p>
                <p style="color: #cccccc; margin: 0 0 12px 0; font-size: 14px;">
                    <strong style="color: #ff9800;">To:</strong> {arr_full}
                </p>
                <p style="color: #ffffff; margin: 0 0 4px 0; font-size: 14px;">
                    <strong>Outbound Date:</strong> {outbound_date}
                </p>
                {f'<p style="color: #ffffff; margin: 0; font-size: 14px;"><strong>Return Date:</strong> {return_date}</p>' if return_date else ''}
            </div>
            <!-- Price display with emphasis on the tracked price -->
            <div style="margin: 24px 0; padding: 12px; background-color: #121212; border-radius: 6px; text-align: center;">
                <span style="color: #aaaaaa; font-size: 14px; display: block; margin-bottom: 4px;">Tracked Price</span>
                <span style="color: #4caf50; font-size: 32px; font-weight: bold;">&euro;{price}</span>
            </div>
            <!-- Call-to-action button for booking the flight with a direct link -->
            <div style="text-align: center; margin-top: 28px;">
                <a href="{final_booking_url}" style="background-color: #ff5722; color: #ffffff; text-decoration: none; padding: 14px 28px; border-radius: 4px; font-weight: bold; font-size: 15px; display: inline-block;">
                    Book Flight Now
                </a>
            </div>

        </div>
    </body>
    </html>
    """

    # Add the HTML alternative to the email message
    msg.add_alternative(html_content, subtype="html")

    # Send the email using SMTP over SSL
    with smtplib.SMTP_SSL(SMTP_SERVER, SMTP_PORT) as server:
        server.login(SMTP_USERNAME, SMTP_PASSWORD)
        server.send_message(msg)


# Test the email sending functionality when running this script directly
if __name__ == "__main__":
    try:
        print("Sending test email with direct booking link...")
        send_flight_alert(
            to_email=SMTP_USERNAME,
            dep_code="AUH",
            arr_code="ACC",
            outbound_date="2026-10-30",
            price="452"
        )
        print("Success: Test email sent!")
    except Exception as e:
        print(f"Error sending email: {e}")
