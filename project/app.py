import sqlite3
import json
import secrets
from datetime import datetime
from dotenv import load_dotenv
from flask import Flask, abort, redirect, render_template, request, session
from helpers import login_required
import os
from tracker import get_watchlist, track_flight_prices
from werkzeug.security import check_password_hash, generate_password_hash


# Flask uses this module name to locate templates and static files.
app = Flask(__name__)
DATABASE = "getairborne.db"
DATE_FORMAT = "%Y-%m-%d"
# The secret key signs Flask's session cookie so users cannot alter session data safely.
load_dotenv()
secret_key = os.getenv("FLASK_SECRET_KEY")
if not secret_key:
    raise RuntimeError("FLASK_SECRET_KEY must be set before starting the application.")
app.config["SECRET_KEY"] = secret_key


def get_connection(row_factory=None):

    # Create a new database connection with the specified row factory
    """Return a configured database connection."""
    # A fresh connection per operation avoids sharing SQLite cursors between requests.
    connection = sqlite3.connect(DATABASE, timeout=20)
    if row_factory:
        # sqlite3.Row lets code access columns by name, such as user["email"].
        connection.row_factory = row_factory
    return connection


def store_search_results(flights):
    """Store search results in SQLite and return a small session-safe token."""
    result_token = secrets.token_urlsafe(18)
    with get_connection() as connection:
        connection.execute(
            "DELETE FROM search_results WHERE created_at < datetime('now', '-1 day')")
        connection.execute(
            "INSERT INTO search_results (id, results) VALUES (?, ?)",
            (result_token, json.dumps(flights)),
        )
    return result_token


def load_search_results(result_token):
    """Load search results by token, returning an empty list for expired data."""
    if not result_token:
        return []
    with get_connection() as connection:
        row = connection.execute(
            "SELECT results FROM search_results WHERE id = ?",
            (result_token,),
        ).fetchone()
    if not row:
        return []
    return json.loads(row[0])


def clean_return_date(value):

    # Clean the return date by removing any template-generated values
    """Convert empty or template-generated return dates to an empty value."""
    value = (value or "").strip()
    return "" if value.lower() in {"none", "null", "undefined"} else value


def parse_date(value, field_name):

    # Validate the date format and parse it
    """Parse a form date and provide a consistent validation error."""
    if len(value) != 10:
        abort(400, description=f"Invalid {field_name} format. Please use YYYY-MM-DD.")
    try:
        # strptime checks both the expected layout and whether the calendar date exists.
        return datetime.strptime(value, DATE_FORMAT).date()
    except ValueError:
        abort(400, description="Invalid date. Please ensure the date is valid (e.g., not February 30th).")


def validate_airport_code(code, field_name):

    # Validate that the airport code is a 3-letter uppercase string
    if len(code) != 3 or not code.isalpha() or not code.isupper():
        abort(
            400, description=f"Invalid {field_name} airport code format. Please use a 3-letter uppercase code.")


def validate_airports_and_route(departure, arrival):
    if departure == arrival:
        abort(400, description="Departure and arrival airport codes cannot be the same.")

    # Combine format validation with database membership checks before calling the external API.
    # Validate that both airport codes exist in the airport catalog.
    with get_connection() as connection:
        cursor = connection.cursor()

        # Validate airport codes and check if they exist in the database
        # Loop over both fields so departure and arrival use identical validation rules.
        for code, field_name in ((departure, "departure"), (arrival, "arrival")):
            validate_airport_code(code, field_name)
            # ? is a parameter placeholder; SQLite safely inserts the value without SQL concatenation.
            cursor.execute("SELECT code FROM airports WHERE code = ?", (code,))
            if not cursor.fetchone():
                abort(400, description=f"Invalid {field_name} airport code: {code}")


def validate_flight_dates(outbound_date, return_date):

    # Separate date syntax checks from application rules such as future-only travel and trip length.
    # Validate that the outbound and return dates are in the correct format and logical order
    today = datetime.now().date()
    outbound_date_obj = parse_date(outbound_date, "outbound date")
    return_date_obj = parse_date(return_date, "return date") if return_date else None

    # Ensure that the outbound date is not in the past and that the return date is not before the outbound date
    if outbound_date_obj < today:
        abort(400, description="Outbound date cannot be in the past.")
    if return_date_obj and return_date_obj < outbound_date_obj:
        abort(400, description="Return date cannot be before outbound date.")

    # Ensure that the outbound and return dates are not more than 1 year in the future
    one_year_from_today = today.replace(year=today.year + 1)
    if outbound_date_obj > one_year_from_today:
        abort(400, description="Outbound date cannot be more than 1 year in the future.")
    if return_date_obj and return_date_obj > one_year_from_today:
        abort(400, description="Return date cannot be more than 1 year in the future.")
    if return_date_obj and (return_date_obj - outbound_date_obj).days > 365:
        abort(400, description="Return date cannot be more than 1 year after the outbound date.")


def parse_target_price(value):
    """Return a validated target price or None when no threshold was submitted."""
    # Empty input means the user wants no target-price threshold.
    value = (value or "").strip()
    if not value:
        return None
    try:
        # Convert browser text into a numeric value before comparing its bounds.
        target_price = float(value)
    except ValueError:
        abort(400, description="Invalid target price. Please enter a numeric value.")
    if target_price < 1 or target_price > 10000:
        abort(400, description="Target price must be between EUR 1 and EUR 10,000.")
    return target_price


def parse_filter_minute(value, field_name, default):
    """Parse a saved time-slider bound in minutes after midnight."""
    if value in (None, ""):
        return default
    try:
        minutes = int(value)
    except (TypeError, ValueError):
        abort(400, description=f"Invalid {field_name} filter.")
    if minutes < 0 or minutes > 1439:
        abort(400, description=f"Invalid {field_name} filter.")
    return minutes


def parse_allowed_stops(value):
    """Return the selected stop categories as a normalized JSON list."""
    if value is None:
        return "[0, 1, 2]"
    if value == "":
        return "[]"
    try:
        stops = sorted({int(stop) for stop in value.split(",")})
    except ValueError:
        abort(400, description="Invalid stops filter.")
    if any(stop not in {0, 1, 2} for stop in stops):
        abort(400, description="Invalid stops filter.")
    return json.dumps(stops)


@app.route("/", methods=["GET", "POST"])
def index():

    # Handle POST request for flight search
    if request.method == "POST":
        # request.form contains values submitted by an HTML form.
        departure = request.form.get("departure", "").strip().upper()
        arrival = request.form.get("arrival", "").strip().upper()
        outbound_date = request.form.get("outbound_date", "")
        return_date = clean_return_date(request.form.get("return_date"))

        if not departure or not arrival or not outbound_date:
            abort(400, description="Missing required fields.")

        # Validate date formats and logical order
        validate_flight_dates(outbound_date, return_date)
        validate_airports_and_route(departure, arrival)

        # Redirect to the search page with query parameters
        # Redirecting creates a clean GET URL that can be bookmarked or shared.
        return redirect(f"/search?departure={departure}&arrival={arrival}&outbound_date={outbound_date}&return_date={return_date}")

    # Render the index page with the list of airports for GET requests
    with get_connection(sqlite3.Row) as connection:
        airports = connection.execute(
            "SELECT code, name, city FROM airports ORDER BY city ASC"
        ).fetchall()
    # render_template combines this Python data with the Jinja/HTML template.
    return render_template("index.html", airports=airports)


# Route for the registration page
@app.route("/register", methods=["GET", "POST"])
def register():

    # Handle POST request for user registration
    if request.method == "POST":
        # Normalize email addresses so accidental capitalization does not create login problems.
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        confirmation = request.form.get("confirmation")

        # Validate input fields
        if not email or not password:
            abort(400, description="Please fill in all required fields.")

        if password != confirmation:
            abort(400, description="Passwords do not match.")

        # Hash the password
        # Store a one-way password hash instead of storing the original password.
        pwd_hash = generate_password_hash(password)

        connection = sqlite3.connect("getairborne.db")
        cursor = connection.cursor()

        # Check if the email already exists in the database
        try:
            # Parameterized INSERT prevents user input from becoming SQL syntax.
            cursor.execute("""
            INSERT INTO users (email, password_hash)
            VALUES (?, ?)
            """, (email, pwd_hash))
            connection.commit()

        # Let the database's UNIQUE constraint be the final duplicate email check.
        except sqlite3.IntegrityError:
            connection.close()
            abort(400, description="Email already exists.")

        connection.close()
        return redirect("/login")
    return render_template("register.html")


# Route for the login page
@app.route("/login", methods=["GET", "POST"])
def login():

    # Handle POST request for user login
    if request.method == "POST":
        # Email is the login identifier because notifications are sent to this address.
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        # Validate input fields
        if not email or not password:
            abort(400, description="Please fill in all required fields.")

        connection = sqlite3.connect("getairborne.db")
        # Configure rows by column name because password_hash and id are read below.
        connection.row_factory = sqlite3.Row
        cursor = connection.cursor()

        # LOWER keeps login case-insensitive for both new and previously stored email addresses.
        cursor.execute("""
        SELECT * FROM users WHERE LOWER(email) = ?
        """, (email,))
        user = cursor.fetchone()
        connection.close()

        # Use one failure message so attackers cannot discover registered email addresses.
        if not user or not check_password_hash(user["password_hash"], password):
            abort(400, description="Invalid email or password.")

        # Store user ID in session
        # Flask stores these values in the signed session for later requests.
        session["user_id"] = user["id"]
        session["email"] = user["email"]

        return redirect("/")

    return render_template("login.html")


@app.route("/logout", methods=["POST"])
def logout():
    # Remove every session value so the browser is treated as logged out.
    session.clear()
    return redirect("/login")


@app.route("/profile")
@login_required
def profile():
    # Keep the profile page read-only; password and deletion actions use separate POST routes.
    return render_template(
        "profile.html",
        email=session["email"],
        password_updated=request.args.get("password") == "updated",
    )


@app.route("/profile/password", methods=["POST"])
@login_required
def profile_password():
    # Require the current password before allowing a password replacement.
    current_password = request.form.get("current_password", "")
    new_password = request.form.get("new_password", "")
    confirmation = request.form.get("confirmation", "")

    with get_connection(sqlite3.Row) as connection:
        user = connection.execute(
            "SELECT password_hash FROM users WHERE id = ?",
            (session["user_id"],),
        ).fetchone()

        if not user or not check_password_hash(user["password_hash"], current_password):
            abort(400, description="Current password is incorrect.")
        if not new_password:
            abort(400, description="New password is required.")
        if new_password != confirmation:
            abort(400, description="New passwords do not match.")
        if check_password_hash(user["password_hash"], new_password):
            abort(400, description="New password must be different from the current password.")

        connection.execute(
            "UPDATE users SET password_hash = ? WHERE id = ?",
            (generate_password_hash(new_password), session["user_id"]),
        )

    return redirect("/profile?password=updated")


@app.route("/profile/delete", methods=["POST"])
@login_required
def profile_delete():
    # Account deletion is deliberately separate from password changes and requires explicit confirmation.
    current_password = request.form.get("current_password", "")
    confirmation = request.form.get("confirmation", "")
    user_id = session["user_id"]

    with get_connection(sqlite3.Row) as connection:
        user = connection.execute(
            "SELECT password_hash FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()
        if not user or not check_password_hash(user["password_hash"], current_password):
            abort(400, description="Current password is incorrect.")
        if confirmation != "DELETE":
            abort(400, description="Type DELETE to confirm account removal.")

        # Remove dependent records explicitly so deletion is safe even on SQLite connections
        # where foreign-key enforcement was not enabled when the data was created.
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute(
            "DELETE FROM price_history WHERE route_id IN (SELECT id FROM tracked_routes WHERE user_id = ?)",
            (user_id,),
        )
        connection.execute("DELETE FROM tracked_routes WHERE user_id = ?", (user_id,))
        connection.execute("DELETE FROM users WHERE id = ?", (user_id,))

    session.clear()
    return redirect("/register")


@app.route("/watchlist")
@login_required
def watchlist():

    # Fetch the user's watchlist from the database and render the watchlist page
    user_id = session["user_id"]
    routes = get_watchlist(user_id)
    return render_template("watchlist.html", routes=routes)


@app.route("/watchlist/delete", methods=["POST"])
@login_required
def watchlist_delete():
    user_id = session["user_id"]
    route_id = request.form.get("route_id")

    # Validate that the route_id is provided
    if not route_id:
        abort(400, description="Missing route ID.")

    with sqlite3.connect("getairborne.db", timeout=20) as connection:
        cursor = connection.cursor()

        # Include user_id in the ownership check before deleting either the route or its history.
        cursor.execute("DELETE FROM tracked_routes WHERE id = ? AND user_id = ?",
                       (route_id, user_id))
        if cursor.rowcount:
            cursor.execute("DELETE FROM price_history WHERE route_id = ?", (route_id,))

    return redirect("/watchlist")


@app.route("/watchlist/add", methods=["POST"])
@login_required
def watchlist_add():
    user_id = session["user_id"]

    departure = request.form.get("departure", "").strip().upper()
    arrival = request.form.get("arrival", "").strip().upper()
    outbound_date = request.form.get("outbound_date", "").strip()
    return_date = request.form.get("return_date", "").strip()

    # Clean out "None" string artifacts from Jinja
    if return_date.lower() in ["none", "null", "undefined"]:
        return_date = ""

    # Validate required fields
    if not departure or not arrival or not outbound_date:
        abort(400, description="Missing required fields.")

    # Validate date formats
    if len(outbound_date) != 10 or (return_date and len(return_date) != 10):
        abort(400, description="Invalid date format. Please use YYYY-MM-DD.")

    # Validate airport codes and route
    validate_airports_and_route(departure, arrival)

    # Validate date formats and logical order
    validate_flight_dates(outbound_date, return_date)

    # Extreme price bounds check (e.g., $1 to $10,000)
    target_price_input = request.form.get("target_price")
    target_price = parse_target_price(target_price_input)
    departure_time_min = parse_filter_minute(
        request.form.get("departure_time_min"), "departure time", 0)
    departure_time_max = parse_filter_minute(
        request.form.get("departure_time_max"), "departure time", 1439)
    arrival_time_min = parse_filter_minute(request.form.get("arrival_time_min"), "arrival time", 0)
    arrival_time_max = parse_filter_minute(
        request.form.get("arrival_time_max"), "arrival time", 1439)
    return_departure_time_min = parse_filter_minute(request.form.get(
        "return_departure_time_min"), "return departure time", 0)
    return_departure_time_max = parse_filter_minute(request.form.get(
        "return_departure_time_max"), "return departure time", 1439)
    return_arrival_time_min = parse_filter_minute(request.form.get(
        "return_arrival_time_min"), "return arrival time", 0)
    return_arrival_time_max = parse_filter_minute(request.form.get(
        "return_arrival_time_max"), "return arrival time", 1439)
    if (
        departure_time_min > departure_time_max
        or arrival_time_min > arrival_time_max
        or return_departure_time_min > return_departure_time_max
        or return_arrival_time_min > return_arrival_time_max
    ):
        abort(400, description="Invalid time filter range.")
    allowed_stops = parse_allowed_stops(request.form.get("allowed_stops"))
    airline_alliance_values = [
        alliance for alliance in request.form.get("airline_alliance", "").split(",") if alliance
    ]
    if any(alliance not in {"STAR ALLIANCE", "SKYTEAM", "ONEWORLD"} for alliance in airline_alliance_values):
        abort(400, description="Invalid airline alliance filter.")
    airline_alliance = ",".join(sorted(set(airline_alliance_values))) or "__NONE__"
    airlines = request.form.get("airlines", "").strip() or "__NONE__"

    # Unauthorized users should not be able to add routes, but this is a safeguard
    if not user_id:
        abort(403, description="You must be logged in to add a route to your watchlist.")

    # Verify the date isnt before todays date

    today = datetime.now().date()
    outbound_date_obj = datetime.strptime(outbound_date, "%Y-%m-%d").date()
    if outbound_date_obj < today:
        abort(400, description="Outbound date cannot be in the past.")

    connection = sqlite3.connect("getairborne.db", timeout=20)
    cursor = connection.cursor()

    # Treat NULL and an empty string as equivalent so one-way routes cannot be duplicated accidentally.
    cursor.execute("""
        SELECT id FROM tracked_routes
        WHERE user_id = ? AND departure = ? AND arrival = ?
          AND outbound_date = ? AND (return_date = ? OR (return_date IS NULL AND ? = ''))
    """, (user_id, departure, arrival, outbound_date, return_date, return_date))

    existing_route = cursor.fetchone()
    if existing_route:
        route_id = existing_route[0]
        cursor.execute("""
            UPDATE tracked_routes
            SET target_price = COALESCE(?, target_price), airline_alliance = ?, allowed_stops = ?,
                departure_time_min = ?, departure_time_max = ?,
                arrival_time_min = ?, arrival_time_max = ?,
                return_departure_time_min = ?, return_departure_time_max = ?,
                return_arrival_time_min = ?, return_arrival_time_max = ?, airlines = ?
            WHERE id = ? AND user_id = ?
        """, (target_price if target_price_input is not None else None, airline_alliance, allowed_stops,
              departure_time_min, departure_time_max,
              arrival_time_min, arrival_time_max,
              return_departure_time_min, return_departure_time_max,
              return_arrival_time_min, return_arrival_time_max,
              airlines, route_id, user_id))
    else:
        cursor.execute("""
            INSERT INTO tracked_routes (
                user_id, departure, arrival, outbound_date, return_date,
                target_price, airline_alliance, allowed_stops,
                departure_time_min, departure_time_max,
                arrival_time_min, arrival_time_max,
                return_departure_time_min, return_departure_time_max,
                return_arrival_time_min, return_arrival_time_max, airlines
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (user_id, departure, arrival, outbound_date, return_date,
              target_price, airline_alliance, allowed_stops,
              departure_time_min, departure_time_max,
              arrival_time_min, arrival_time_max,
              return_departure_time_min, return_departure_time_max,
              return_arrival_time_min, return_arrival_time_max, airlines))

    connection.commit()
    connection.close()

    # Fetch and save the first price only after the user explicitly tracks the route.
    track_flight_prices(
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

    return redirect("/watchlist")


@app.route("/watchlist/update", methods=["POST"])
@login_required
def watchlist_update():
    user_id = session["user_id"]
    route_id = request.form.get("route_id")
    # Reuse the same validation as the initial tracking form.
    target_price = parse_target_price(request.form.get("target_price"))

    if not route_id:
        abort(400, description="Missing route ID.")

    # Update only the logged-in user's route so IDs cannot be used to edit another user's watchlist.
    with sqlite3.connect("getairborne.db", timeout=20) as connection:
        # The context manager commits on success and rolls back if an exception occurs.
        cursor = connection.execute(
            "UPDATE tracked_routes SET target_price = ? WHERE id = ? AND user_id = ?",
            (target_price, route_id, user_id),
        )
        if cursor.rowcount == 0:
            abort(404, description="Tracked route not found.")

    return redirect("/watchlist")


@app.route("/search", methods=["GET", "POST"])
def search():

    # Accept both form data and query parameters so searches can be opened from forms and saved links.
    # Handle both GET and POST requests for flight search
    if request.method == "POST":
        departure = request.form.get("departure", "").strip().upper()
        arrival = request.form.get("arrival", "").strip().upper()
        outbound_date = request.form.get("outbound_date", "")
        return_date = request.form.get("return_date", "")
        time_window = request.form.get("time_window", "")
        airline_alliance = request.form.get("airline_alliance", "")
        max_stops = request.form.get("max_stops")

    else:
        departure = request.args.get("departure", "").strip().upper()
        arrival = request.args.get("arrival", "").strip().upper()
        outbound_date = request.args.get("outbound_date", "")
        return_date = request.args.get("return_date", "")
        time_window = request.args.get("time_window", "")
        airline_alliance = request.args.get("airline_alliance", "")

        max_stops = request.args.get("max_stops")

    # Convert max_stops to an integer if it's provided and valid
    max_stops = int(max_stops) if max_stops and max_stops.isdigit() else None

    # If accessed via GET without required parameters, render the search page with empty fields
    if request.method == "GET" and not (departure and arrival and outbound_date):
        return render_template("search.html", flights=[], departure="", arrival="", outbound_date="", return_date="")

    # Handle cases where return_date is empty or invalid
    if return_date.lower() in ["", "none", "null", "undefined"]:
        return_date = None

    # Restore saved watchlist filters when this search was opened from "Search again".
    departure_time_min = parse_filter_minute(
        request.args.get("departure_time_min"), "departure time", 0)
    departure_time_max = parse_filter_minute(
        request.args.get("departure_time_max"), "departure time", 1439)
    arrival_time_min = parse_filter_minute(request.args.get("arrival_time_min"), "arrival time", 0)
    arrival_time_max = parse_filter_minute(
        request.args.get("arrival_time_max"), "arrival time", 1439)
    return_departure_time_min = parse_filter_minute(request.args.get(
        "return_departure_time_min"), "return departure time", 0)
    return_departure_time_max = parse_filter_minute(request.args.get(
        "return_departure_time_max"), "return departure time", 1439)
    return_arrival_time_min = parse_filter_minute(request.args.get(
        "return_arrival_time_min"), "return arrival time", 0)
    return_arrival_time_max = parse_filter_minute(request.args.get(
        "return_arrival_time_max"), "return arrival time", 1439)
    saved_stops = request.args.get("allowed_stops", "[0, 1, 2]")
    try:
        parsed_stops = json.loads(saved_stops)
        selected_allowed_stops = [str(stop)
                                  for stop in parsed_stops if str(stop) in {"0", "1", "2"}]
    except json.JSONDecodeError:
        selected_allowed_stops = [stop for stop in saved_stops.split(",") if stop in {
            "0", "1", "2"}]
    selected_alliances = [alliance for alliance in request.args.get(
        "saved_alliances", "STAR ALLIANCE,SKYTEAM,ONEWORLD").split(",") if alliance]
    saved_airlines = request.args.get("saved_airlines", "__ALL__")

    # Validate date lengths
    if outbound_date and len(outbound_date) != 10:
        abort(400, description="Invalid outbound date format. Please use YYYY-MM-DD.")

    if return_date and len(return_date) != 10:
        abort(400, description="Invalid return date format. Please use YYYY-MM-DD.")

    # Validate required fields for POST request
    if not departure or not arrival or not outbound_date:
        abort(400, description="Missing required fields.")

    validate_flight_dates(outbound_date, return_date)
    validate_airports_and_route(departure, arrival)

    # Validate date formats for POST request
    if len(outbound_date) != 10 or (return_date and len(return_date) != 10):
        abort(400, description="Invalid date format. Please use YYYY-MM-DD.")

    # Validate max_stops for POST request
    if max_stops is not None and (not isinstance(max_stops, int) or max_stops < 0):
        abort(400, description="Invalid max stops value. Please enter a non-negative integer.")

    # Validate airline_alliance for POST request
    if airline_alliance and airline_alliance not in {"Star Alliance", "SkyTeam", "Oneworld"}:
        abort(400, description="Invalid airline alliance. Please choose from Star Alliance, SkyTeam, or Oneworld.")
    airline_alliance = {
        "Star Alliance": "STAR ALLIANCE",
        "SkyTeam": "SKYTEAM",
        "Oneworld": "ONEWORLD",
    }.get(airline_alliance, airline_alliance)

    # Call tracker engine to search for flights
    user_id = session["user_id"] if "user_id" in session else None
    flights = track_flight_prices(
        departure=departure,
        arrival=arrival,
        outbound_date=outbound_date,
        return_date=return_date,
        time_window=time_window,
        airline_alliance=airline_alliance,
        max_stops=max_stops,
        user_id=user_id,
        save_to_watchlist=False,
    )

    # Keep the large result payload server-side; the signed session stores only its token.
    session["search_results_token"] = store_search_results(flights)
    return render_template(
        "search.html",
        departure=departure,
        arrival=arrival,
        flights=flights,
        outbound_date=outbound_date,
        return_date=return_date,
        time_window=time_window,
        airline_alliance=airline_alliance,
        max_stops=max_stops,
        departure_time_min=departure_time_min,
        departure_time_max=departure_time_max,
        arrival_time_min=arrival_time_min,
        arrival_time_max=arrival_time_max,
        return_departure_time_min=return_departure_time_min,
        return_departure_time_max=return_departure_time_max,
        return_arrival_time_min=return_arrival_time_min,
        return_arrival_time_max=return_arrival_time_max,
        selected_allowed_stops=selected_allowed_stops,
        selected_alliances=selected_alliances,
        saved_airlines=saved_airlines,
    )


@app.route("/search/details")
def search_details():
    flight_id = request.args.get("id")
    search_results = load_search_results(session.get("search_results_token"))

    # The ID is a session-local index, so validate its type and bounds before indexing the list.
    if flight_id is None or not flight_id.isdigit():
        abort(400, description="Invalid or missing flight ID parameter.")

    idx = int(flight_id)
    if idx < 0 or idx >= len(search_results):
        abort(404, description="Flight details expired or session timed out.")

    flight = search_results[idx]
    return render_template("details.html", flight=flight)


@app.errorhandler(400)
def bad_request(error):
    return render_template("400.html", error_message=error.description), 400
