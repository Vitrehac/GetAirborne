import sqlite3
from tracker import track_flight_prices, check_and_trigger_alerts
from dotenv import load_dotenv
# Load configuration before the scheduled job imports code that needs environment variables.
load_dotenv()


def run_cron_tracker():
    # The scheduled workflow loads routes, refreshes each one, and then evaluates its newest price.
    print("[CRON] Starting background price check sequence...")

    # Connect to the SQLite database and fetch all tracked routes
    # The cursor sends SQL commands through one database connection.
    connection = sqlite3.connect("getairborne.db", timeout=20)
    cursor = connection.cursor()

    cursor.execute("""
        SELECT id, user_id, departure, arrival, outbound_date, return_date,
            departure_time_min, departure_time_max, arrival_time_min, arrival_time_max,
               return_departure_time_min, return_departure_time_max,
               return_arrival_time_min, return_arrival_time_max,
               allowed_stops, airline_alliance, airlines
        FROM tracked_routes
    """)
    # fetchall materializes every selected row so the connection can then be closed.
    routes = cursor.fetchall()
    connection.close()

    if not routes:
        print("[CRON] No tracked routes found. Exiting.")
        return

    # Log the number of tracked routes found and begin checking prices
    print(f"[CRON] Found {len(routes)} tracked routes. Checking prices...")

    # Iterate through each tracked route and check for price updates
    for route in routes:
        # Tuple unpacking gives each selected database column a meaningful local name.
        (
            route_id, user_id, departure, arrival, outbound_date, return_date,
            departure_time_min, departure_time_max, arrival_time_min, arrival_time_max,
            return_departure_time_min, return_departure_time_max,
            return_arrival_time_min, return_arrival_time_max,
            allowed_stops, airline_alliance, airlines
        ) = route
        print(f"[CRON] Updating route ID {route_id}: {departure} -> {arrival}")

        # Isolate failures per route so one bad API response does not stop the entire batch.
        try:
            # Capture returned flight list from tracker.py
            flights = track_flight_prices(
                departure=departure,
                arrival=arrival,
                outbound_date=outbound_date,
                return_date=return_date,
                user_id=user_id,
                departure_time_min=departure_time_min,
                departure_time_max=departure_time_max,
                arrival_time_min=arrival_time_min,
                arrival_time_max=arrival_time_max,
                return_departure_time_min=return_departure_time_min,
                return_departure_time_max=return_departure_time_max,
                return_arrival_time_min=return_arrival_time_min,
                return_arrival_time_max=return_arrival_time_max,
                allowed_stops=allowed_stops,
                airline_alliance=airline_alliance,
                airlines=airlines,
                save_to_watchlist=True,
            )

            # If flights are found, check for alerts based on the latest price and flight link
            if flights:
                # track_flight_prices sorts results, so index zero is the cheapest candidate.
                cheapest = flights[0]
                latest_price = cheapest.get("price")
                flight_link = cheapest.get("link", cheapest.get("booking_link", ""))

                # Log the latest price and check for alerts for the current route
                print(f"[CRON] Checking for alerts for route ID {route_id} (${latest_price})...")
                check_and_trigger_alerts(
                    user_id=user_id,
                    route_id=route_id,
                    latest_price=latest_price,
                    flight_link=flight_link
                )

            # If no flights are found, log that no flight data was found for the current route
            else:
                print(f"[CRON] No flight data found for route ID {route_id}.")

        # Handle any exceptions that occur during the price tracking and alert checking process
        except Exception as e:
            print(f"[CRON] Error processing route ID {route_id}: {e}")


# If this script is run directly, execute the run_cron_tracker function to start the background price check sequence
if __name__ == "__main__":
    run_cron_tracker()
