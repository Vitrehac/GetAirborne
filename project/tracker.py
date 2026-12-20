from datetime import datetime, timedelta
from mailer import send_price_drop_alert
import sqlite3
import json
import re
from urllib.parse import quote
from flight_client import fetch_deals_data, fetch_flight_data


ALLIANCE_AIRLINES = {
    "STAR ALLIANCE": {"Lufthansa", "Swiss", "Austrian", "United", "Air Canada", "Singapore Airlines", "Turkish Airlines", "SAS", "TAP Air Portugal", "Brussels Airlines", "LOT Polish Airlines", "ANA", "EVA Air", "Aegean Airlines"},
    "SKYTEAM": {"Air France", "KLM", "Delta", "Korean Air", "Virgin Atlantic", "Saudia", "Vietnam Airlines", "Aeromexico", "TAROM"},
    "ONEWORLD": {"British Airways", "Iberia", "American Airlines", "Qatar Airways", "Finnair", "Cathay Pacific", "Qantas", "Japan Airlines", "Malaysia Airlines", "Royal Jordanian"},
}


def extract_legroom(flight):
    # Parse optional API text such as "31 inches" while safely handling missing or malformed values.
    try:
        # The nested list contains the first flight segment, where the API places legroom data.
        raw = flight['flights'][0].get('legroom', '0')
        # split()[0] extracts the number from text such as "31 inches".
        return int(raw.split()[0])
    # Several exception types are grouped because malformed API data has the same fallback.
    except (ValueError, IndexError, AttributeError):
        return 0


def _time_to_minutes(value):
    match = re.search(r"(\d{1,2}):(\d{2})\s*([AP]M)?", value or "", re.IGNORECASE)
    if not match:
        return None
    hour = int(match.group(1))
    if match.group(3):
        suffix = match.group(3).upper()
        if hour == 12:
            hour = 0
        if suffix == "PM":
            hour += 12
    return hour * 60 + int(match.group(2))


def _normalise_filter_values(value):
    if not value:
        return []
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
            if isinstance(parsed, list):
                return [str(item) for item in parsed]
        except json.JSONDecodeError:
            return [item for item in value.split(",") if item]
    return [str(item) for item in value]


def _format_filter_time(minutes):
    if minutes is None:
        return ""
    return f"{int(minutes) // 60:02d}:{int(minutes) % 60:02d}"


def build_search_link(departure, arrival, outbound_date, return_date=None, api_link=""):
    """Prefer SerpApi's explicit search URL so Google cannot infer a return trip."""
    if api_link:
        return api_link
    if return_date:
        return ""
    query = quote(f"Flights from {departure} to {arrival} on {outbound_date}")
    return f"https://www.google.com/travel/flights?q={query}"


def flight_matches_preferences(
        flight, departure_time_min=0, departure_time_max=1439,
        arrival_time_min=0, arrival_time_max=1439, allowed_stops=None,
    airline_alliance=None, airlines=None,
    return_departure_time_min=0, return_departure_time_max=1439,
    return_arrival_time_min=0, return_arrival_time_max=1439
):
    """Return whether an itinerary satisfies every saved watchlist filter."""
    outbound_segments = flight.get("outbound_flights") or flight.get("flights", [])
    return_segments = flight.get("return_flights", [])
    if not outbound_segments:
        return False

    departure_minutes = _time_to_minutes(
        outbound_segments[0].get("departure_airport", {}).get("time"))
    arrival_minutes = _time_to_minutes(outbound_segments[-1].get("arrival_airport", {}).get("time"))
    if departure_minutes is None or arrival_minutes is None:
        return False
    if not (departure_time_min <= departure_minutes <= departure_time_max):
        return False
    if not (arrival_time_min <= arrival_minutes <= arrival_time_max):
        return False
    if return_segments:
        return_departure_minutes = _time_to_minutes(
            return_segments[0].get("departure_airport", {}).get("time"))
        return_arrival_minutes = _time_to_minutes(
            return_segments[-1].get("arrival_airport", {}).get("time"))
        if return_departure_minutes is None or return_arrival_minutes is None:
            return False
        if not (return_departure_time_min <= return_departure_minutes <= return_departure_time_max):
            return False
        if not (return_arrival_time_min <= return_arrival_minutes <= return_arrival_time_max):
            return False

    selected_stops = [
        "0", "1", "2"] if allowed_stops is None else _normalise_filter_values(allowed_stops)
    journeys = [(outbound_segments, flight.get("outbound_layovers", flight.get("layovers", [])))]
    if return_segments:
        journeys.append((return_segments, flight.get("return_layovers", [])))
    if any(str(min(len(layovers), 2)) not in selected_stops for _, layovers in journeys):
        return False

    if airlines == "__NONE__":
        return False
    selected_airlines = _normalise_filter_values(airlines) if airlines != "__ALL__" else []
    journey_airlines = {segments[0].get("airline", "") for segments, _ in journeys}
    if selected_airlines and not journey_airlines.issubset(selected_airlines):
        return False

    selected_alliances = set(_normalise_filter_values(airline_alliance))
    if "__NONE__" in selected_alliances:
        return False
    if selected_alliances and selected_alliances != set(ALLIANCE_AIRLINES):
        if not all(any(airline in ALLIANCE_AIRLINES.get(alliance, set()) for alliance in selected_alliances) for airline in journey_airlines):
            return False
    return True


def track_flight_prices(
    departure, arrival, outbound_date, return_date=None, user_id=None,
    max_stops=None, time_window=None, airline_alliance=None, airlines=None,
    departure_time_min=0, departure_time_max=1439,
    arrival_time_min=0, arrival_time_max=1439, allowed_stops=None,
    return_departure_time_min=0, return_departure_time_max=1439,
    return_arrival_time_min=0, return_arrival_time_max=1439,
    save_to_watchlist=False
):
    # Keep HTTP details in the client so this function can focus on application workflow.
    data = fetch_flight_data(departure, arrival, outbound_date, return_date)
    if not data:
        # Do not create a watchlist route when the external search produced no response.
        return []
    # SerpApi separates results into two lists, so combine them before sorting.
    all_flights = data.get("best_flights", []) + data.get("other_flights", [])

    all_flights = [
        flight for flight in all_flights
        if flight_matches_preferences(
            flight, departure_time_min, departure_time_max,
            arrival_time_min, arrival_time_max, allowed_stops,
            airline_alliance, airlines,
            return_departure_time_min, return_departure_time_max,
            return_arrival_time_min, return_arrival_time_max
        )
    ]

    print(f"Retrieved {len(all_flights)} flight results.")

    # Catch API errors
    # An API-level error can arrive inside a successful HTTP response as an "error" key.
    if "error" in data:
        print(f"SerpApi Error for {departure}-{arrival}: {data['error']}")
        return all_flights

    # Print the best flights
    for flight in data.get('best_flights', []):
        print(f"Price: {flight['price']}")
        print(f"Departure: {flight['flights'][0]['departure_airport']['name']}")
        print(f"Departure Time: {flight['flights'][0]['departure_airport']['time']}")
        print(f"Arrival: {flight['flights'][-1]['arrival_airport']['name']}")
        print(f"Arrival Time: {flight['flights'][-1]['arrival_airport']['time']}")

        total_time = flight.get('total_duration', flight['flights'][0]['duration'])
        print(f"Total Duration: {total_time}")

        if "layovers" in flight:
            for l in flight["layovers"]:
                print(f"Layover: {l.get('duration', 0)}m in {l.get('name', 'Unknown')}")
        else:
            print("Direct flight")
    print("-" * 30)

    # Sort before returning so searches and saved prices use the same best-flight rule.
    if all_flights:
        # Tuple sorting applies priorities from left to right: price, duration, then greatest legroom.
        # Missing values receive large fallback values so incomplete API records sort last.
        all_flights.sort(key=lambda f: (
            f.get('price', float('inf')),
            f.get('total_duration', 99999),
            -extract_legroom(f)
        ))

    # A search only needs the returned list; saving is reserved for watchlist and cron workflows.
    if not save_to_watchlist:
        return all_flights

    # Load flight_data as a python dictionary
    # This connection is used for both finding a route and saving its newest price.
    connection = sqlite3.connect('getairborne.db', timeout=20)
    cursor = connection.cursor()

    # Reuse a matching tracked route for logged-in users while keeping guest searches out of the watchlist.
    # IS handles SQL NULL correctly, unlike a normal equality comparison with None.
    stop_values = ["0", "1", "2"] if allowed_stops is None else _normalise_filter_values(
        allowed_stops)
    allowed_stops = json.dumps(sorted({int(stop) for stop in stop_values}))
    airline_alliance = airline_alliance or ""
    airlines = airlines or ""
    cursor.execute("""
        SELECT id FROM tracked_routes
        WHERE user_id = ? AND departure = ? AND arrival = ?
        AND outbound_date = ? AND return_date = ?
        AND departure_time_min = ? AND departure_time_max = ?
        AND arrival_time_min = ? AND arrival_time_max = ?
        AND return_departure_time_min = ? AND return_departure_time_max = ?
        AND return_arrival_time_min = ? AND return_arrival_time_max = ?
        AND allowed_stops = ? AND airline_alliance = ?
        AND (airlines IS ? OR airlines = ?)
""",
                   (
                       user_id, departure, arrival,
                       outbound_date, return_date or '',
                       departure_time_min, departure_time_max,
                       arrival_time_min, arrival_time_max,
                       return_departure_time_min, return_departure_time_max,
                       return_arrival_time_min, return_arrival_time_max,
                       allowed_stops, airline_alliance,
                       airlines, airlines
                   ))
    # fetchone returns one matching row or None when the route has not been tracked yet.
    result = cursor.fetchone()

    route_id = None

    # Guests can search, but only logged-in users get persistent watchlist data.
    if user_id:
        if result:
            route_id = result[0]
            print(f"Route already exists! Using ID: {route_id}")
        else:
            # Insert into tracked_routes only when a logged-in user searches/tracks
            cursor.execute("""
                INSERT INTO tracked_routes (
                    user_id, departure, arrival, outbound_date, return_date,
                    max_stops, time_window, airlines, airline_alliance, allowed_stops,
                    departure_time_min, departure_time_max, arrival_time_min, arrival_time_max
                    , return_departure_time_min, return_departure_time_max,
                    return_arrival_time_min, return_arrival_time_max
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                user_id,
                departure,
                arrival,
                outbound_date,
                return_date or "",
                max_stops,
                time_window,
                airlines,
                airline_alliance,
                allowed_stops,
                departure_time_min,
                departure_time_max,
                arrival_time_min,
                arrival_time_max,
                return_departure_time_min,
                return_departure_time_max,
                return_arrival_time_min,
                return_arrival_time_max
            ))
            # SQLite exposes the generated primary key through lastrowid.
            route_id = cursor.lastrowid
            print(f"New route created with ID: {route_id}")
    else:
        print("Guest search: skipping watchlist database entry.")
        # Combine best_flights and other_flights into a single list for sorting
        all_flights = data.get('best_flights', []) + data.get('other_flights', [])

    if not all_flights:
        print(f"No flights found for {departure} to {arrival}.")
        connection.close()
        return

    # Pick the undisputed #1 winner based on user preferences
    # The first item is now the best candidate according to the sorting priorities.
    best_flight = all_flights[0]

    # Flatten the nested API response into stable fields that the database and templates can use.
    price = best_flight['price']
    airline = best_flight['flights'][0]['airline']
    aircraft = best_flight['flights'][0]['airplane']
    legroom = extract_legroom(best_flight)
    duration = best_flight.get('total_duration', best_flight['flights'][0]['duration'])
    actual_departure = best_flight['flights'][0]['departure_airport']['id']
    actual_arrival = best_flight['flights'][-1]['arrival_airport']['id']
    booking_url = build_search_link(
        departure,
        arrival,
        outbound_date,
        return_date,
        data.get("search_metadata", {}).get("google_flights_url", ""),
    )

    # Layovers are optional, so we check if they exist before trying to access them
    if "layovers" in best_flight:
        layover_parts = [
            f"{l.get('duration', 0)}m in {l.get('name', 'Unknown')}"
            for l in best_flight["layovers"]
        ]
        # join combines the list of readable layover descriptions into one database string.
        extensions = ", ".join(layover_parts)
    else:
        extensions = "Direct"

    # Insert the flight data into the price_history table
    # Parameter placeholders keep values separate from SQL instructions.
    cursor.execute("""
        INSERT INTO price_history (route_id, price, airline, aircraft, legroom, duration, actual_departure, actual_arrival, extensions, flight_link)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (route_id, price, airline, aircraft, legroom, duration, actual_departure, actual_arrival, extensions, booking_url))

    # commit makes the INSERT visible to later tracker and watchlist queries.
    connection.commit()
    cursor.close()
    connection.close()
    return all_flights


def search_flexible_dates(
        user_id, departure, arrival, search_start, search_end, min_duration=1, max_duration=30
):
    # Calculate the duration in days between the start and end dates
    # Strptime is used to convert the string dates into datetime objects for calculation
    current_date = datetime.strptime(search_start, "%Y-%m-%d")
    end_bound = datetime.strptime(search_end, "%Y-%m-%d")

    # The nested loops create every outbound-date and trip-duration combination in the requested range.
    while current_date <= end_bound:

        for duration_days in range(min_duration, max_duration + 1):

            # Calculate the return date by adding the exact duration
            return_date = current_date + timedelta(days=duration_days)

            # Convert the math objects back into standard strings
            outbound_str = current_date.strftime("%Y-%m-%d")
            return_str = return_date.strftime("%Y-%m-%d")

            print(f"Triggering search for {outbound_str} to {return_str}...")
            track_flight_prices(
                departure, arrival, outbound_str, return_str, user_id=user_id
            )

        # Move the starting date forward by exactly one day for the next loop
        current_date += timedelta(days=1)

# Function to search for flexible date deals using the SerpApi Google Flights Deals engine


def search_flexible_deals(departure, arrival, date_range, length_range):
    # Keep the deals endpoint consistent with the normal flight client.
    data = fetch_deals_data(departure, arrival, date_range, length_range)
    print("Deals data saved to deals_dummy_data.json")

    connection = sqlite3.connect('getairborne.db')
    cursor = connection.cursor()

    # Load deals data as a python dictionary
    # Loop over an empty list when the API returns no deals, avoiding a missing-key error.
    for deal in data.get("deals", []):
        print(f"Price: {deal['price']}")
        print(f"Departure: {deal['departure_airport_code']}")
        print(f"Arrival: {deal['arrival_airport_code']}")
        print(f"Outbound Date: {deal['outbound_date']}")
        print(f"Return Date: {deal['return_date']}")
        print(f"Duration: {deal['flight_duration']} days")
        print(f"Stops: {deal['stops']}")
        print(f"Airline: {deal['airline']}")
        print(f"Flight Link: {deal['flight_link']}")
        print("-" * 40)

        # Insert the deal data into the deals table in the database
        cursor.execute("""
            INSERT INTO deals (departure_airport, arrival_airport, outbound_date, return_date, price, airline, duration, stops, flight_link)
            VALUES (?,?,?,?,?,?,?,?,?)
        """, (
            deal['departure_airport_code'],
            deal['arrival_airport_code'],
            deal['outbound_date'],
            deal['return_date'],
            deal['price'],
            deal['airline'],
            deal['flight_duration'],
            deal['stops'],
            deal['flight_link']
        ))
    connection.commit()
    cursor.close()
    connection.close()

# Function to retrieve the user's watchlist from the database


def get_watchlist(user_id):

    # Connect to the SQLite database and set the row factory to sqlite3.Row for easier access to column names
    connection = sqlite3.connect("getairborne.db")
    # Row objects preserve column names, which makes the template data easier to read.
    connection.row_factory = sqlite3.Row
    cursor = connection.cursor()

    # A correlated MAX query selects the newest price while LEFT JOIN keeps routes with no price yet.
    cursor.execute("""
    SELECT
        r.id, r.departure, r.arrival, r.outbound_date, r.return_date,
        r.time_window, r.max_stops, r.airlines, r.airline_alliance, r.allowed_stops,
        r.departure_time_min, r.departure_time_max, r.arrival_time_min, r.arrival_time_max,
        r.return_departure_time_min, r.return_departure_time_max,
        r.return_arrival_time_min, r.return_arrival_time_max,
        r.target_price,
        p.price AS latest_price, p.airline, p.aircraft, p.legroom, p.duration, p.recorded_at, p.flight_link
    FROM tracked_routes r
        LEFT JOIN price_history p ON p.id = (
            SELECT latest.id
            FROM price_history latest
            WHERE latest.route_id = r.id
            ORDER BY latest.recorded_at DESC, latest.id DESC
            LIMIT 1
        )
    WHERE r.user_id = ?
""", (user_id,))
    # Fetch all results and close the database connection
    rows = cursor.fetchall()
    connection.close()

    # Process the results and retrieve price trends for each tracked route
    watchlist = []
    # Convert each SQLite row into a normal dictionary before adding calculated fields.
    for row in rows:
        route_data = dict(row)
        route_data["departure_time_label"] = (
            f"{_format_filter_time(route_data['departure_time_min'])} - "
            f"{_format_filter_time(route_data['departure_time_max'])}"
        )
        route_data["arrival_time_label"] = (
            f"{_format_filter_time(route_data['arrival_time_min'])} - "
            f"{_format_filter_time(route_data['arrival_time_max'])}"
        )
        route_data["return_departure_time_label"] = (
            f"{_format_filter_time(route_data['return_departure_time_min'])} - "
            f"{_format_filter_time(route_data['return_departure_time_max'])}"
        )
        route_data["return_arrival_time_label"] = (
            f"{_format_filter_time(route_data['return_arrival_time_min'])} - "
            f"{_format_filter_time(route_data['return_arrival_time_max'])}"
        )
        stop_values = _normalise_filter_values(route_data.get("allowed_stops"))
        route_data["allowed_stops_label"] = (
            "None" if not stop_values else ", ".join(
                "Direct" if stop == "0" else "1 stop" if stop == "1" else "2+ stops"
                for stop in stop_values
            )
        )

        # Retrieve price trends for the current route and add them to the route_data dictionary
        trends = get_price_trends(route_data['id'], user_id)
        if trends:
            route_data["status_badge"] = trends["status_badge"]
            route_data["lowest_price"] = trends["lowest_price"]
            route_data["highest_price"] = trends["highest_price"]
            route_data["price_change"] = trends["price_change"]
            route_data["drop_percent"] = trends["drop_percent"]
        watchlist.append(route_data)
    return watchlist

# Function to retrieve price trends for a specific route from the database


def get_price_trends(route_id, user_id):
    connection = sqlite3.connect("getairborne.db")
    connection.row_factory = sqlite3.Row
    cursor = connection.cursor()

    # Joining through tracked_routes verifies ownership before any historical data is returned.
    cursor.execute("""
        SELECT price, recorded_at, airline, duration, aircraft, legroom, flight_link
        FROM price_history p
        JOIN tracked_routes r ON p.route_id = r.id
        WHERE p.route_id = ? AND r.user_id = ?
        ORDER BY recorded_at ASC
    """, (route_id, user_id))

    # Fetch all results and close the database connection
    rows = cursor.fetchall()
    connection.close()

    if not rows:
        return None

    # Process the price history to calculate trends and statistics
    # A list comprehension converts every named SQLite row into a normal Python dictionary.
    history = [dict(row) for row in rows]
    prices = [h['price'] for h in history]

    # min and max summarize the full stored history, not just the latest comparison.
    current_price = prices[-1]
    lowest_price = min(prices)
    highest_price = max(prices)

    # Compare the latest observation with the previous one while also calculating all-time bounds.
    if len(prices) > 1:
        prev_price = prices[-2]
        price_diff = current_price - prev_price
        drop_percent = round(((prev_price - current_price) / prev_price) * 100, 2)

    # If there's only one price point, set previous price and differences to zero
    else:
        prev_price = current_price
        price_diff = 0.0
        drop_percent = 0.0

    # Determine the status badge based on the price trends and changes
    if current_price == lowest_price and len(prices) > 1:
        badge = "ALL TIME LOW"
    elif price_diff < 0:
        badge = f"Price dropped by {abs(price_diff)} EUR ({abs(drop_percent)}%)"
    elif price_diff > 0:
        badge = f"Price increased by {abs(price_diff)} EUR ({abs(drop_percent)}%)"
    else:
        badge = "No change in price"

    # Return a dictionary containing the calculated trends and statistics for the specified route
    return {
        "route_id": route_id,
        "current_price": current_price,
        "previous_price": prev_price,
        "price_change": price_diff,
        "drop_percent": drop_percent,
        "lowest_price": lowest_price,
        "highest_price": highest_price,
        "data_points": len(prices),
        "status_badge": badge,
        "history": history
    }


def check_and_trigger_alerts(user_id, route_id, latest_price, flight_link):
    connection = sqlite3.connect("getairborne.db", timeout=20)
    connection.row_factory = sqlite3.Row  # Enables dict-like access by column name
    cursor = connection.cursor()

    # Load the route's target and owner so the alert decision is tied to the authenticated user.
    cursor.execute("""
        SELECT tr.id, tr.departure, tr.arrival, tr.outbound_date, tr.return_date,
               tr.target_price, u.email
        FROM tracked_routes tr
        JOIN users u ON tr.user_id = u.id
        WHERE tr.id = ? AND tr.user_id = ?
    """, (route_id, user_id))

    route = cursor.fetchone()

    # Compare the newest observation with the previous one before sending an alert.
    # Fetch two observations because an alert compares the new price with the immediately previous price.
    cursor.execute("""
        SELECT price, flight_link FROM price_history
        WHERE route_id = ?
        ORDER BY recorded_at DESC, id DESC
        LIMIT 2
    """, (route_id,))
    # Selecting two rows lets prices[0] represent the newest and prices[1] the previous value.
    price_rows = cursor.fetchall()
    prices = [row[0] for row in price_rows]
    connection.close()

    if not route:
        return

    return_date = route["return_date"] or ""
    if str(return_date).lower() in {"none", "null", "undefined"}:
        return_date = ""

    # Always rebuild one-way links so a stale return-trip URL cannot reach the email.
    if not flight_link and price_rows:
        flight_link = price_rows[0][1]
    if not flight_link:
        flight_link = build_search_link(
            route["departure"], route["arrival"], route["outbound_date"], return_date
        )

    previous_price = prices[1] if len(prices) > 1 else None
    # Target alerts are edge-triggered, so one threshold crossing does not email on every later run.
    reached_target = (
        route["target_price"] is not None
        and latest_price <= route["target_price"]
        and (previous_price is None or previous_price > route["target_price"])
    )

    if not reached_target:
        return

    # Send only when the latest observation represents a meaningful improvement.
    send_price_drop_alert(
        recipient_email=route["email"],
        departure=route["departure"],
        arrival=route["arrival"],
        outbound_date=route["outbound_date"],
        return_date=return_date,
        current_price=latest_price,
        target_price=route["target_price"],
        flight_link=flight_link
    )
