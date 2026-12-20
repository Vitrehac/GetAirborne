import os
import smtplib
from email.message import EmailMessage
from urllib.parse import quote

# Function to send a price drop alert email to the user


def send_price_drop_alert(
    recipient_email,
    departure,
    arrival,
    outbound_date,
    return_date,
    current_price,
    target_price,
    flight_link,
):
    # Read SMTP settings at runtime so credentials stay outside the source code.
    # Fetch environment variables dynamically inside the function
    # os.environ.get allows a configured value while still providing a development default.
    smtp_server = os.environ.get("SMTP_SERVER", "smtp.seznam.cz")
    smtp_port = int(os.environ.get("SMTP_PORT", 465))
    smtp_username = os.environ.get("SMTP_USERNAME")
    smtp_password = os.environ.get("SMTP_PASSWORD")
    sender_email = os.environ.get("SENDER_EMAIL", smtp_username)

    # Enforce the route type at the final email boundary so stale links cannot turn
    # a one-way alert into a return-flight booking link.
    is_one_way = str(return_date or "").lower() in {"", "none", "null", "undefined"}
    if is_one_way:
        return_date = ""
        if "tfs=" not in (flight_link or ""):
            flight_link = (
                "https://www.google.com/travel/flights?q="
                + quote(f"Flights from {departure} to {arrival} on {outbound_date}")
            )

    # Create the email message with the flight details and price information
    # EmailMessage represents the complete email before it is handed to SMTP.
    msg = EmailMessage()
    msg["Subject"] = f"Price Drop Alert: {departure} to {arrival}"
    msg["From"] = sender_email
    msg["To"] = recipient_email

    # Format the route and dates for the email content
    route_str = f"{departure} to {arrival}"
    dates_str = f"Outbound: {outbound_date}"

    # If a return date is provided, include it in the email content
    if return_date:
        dates_str += f", Return: {return_date}"

    # Create the link text based on whether a flight link is provided
    link_text = (
        f"Book your flight now: {flight_link}"
        if flight_link
        else "Check the flight details."
    )

    # A missing target means this is a general drop alert rather than a threshold alert.
    target_text = f"Target price: ${target_price:.2f}\n\n" if target_price is not None else ""
    text_content = (
        f"Great news! The price for your tracked flight route from {route_str} ({dates_str}) has dropped to ${current_price:.2f}.\n\n"
        f"{target_text}"
        f"{link_text}\n"
    )

    # Set the email content and send the email using SMTP over SSL
    # set_content creates the plain-text body of the message.
    msg.set_content(text_content)

    # SMTP_SSL encrypts the connection and the context manager closes it after sending.
    with smtplib.SMTP_SSL(smtp_server, smtp_port, timeout=10) as server:
        server.login(smtp_username, smtp_password)
        server.send_message(msg)
