import sqlite3

# Used for resetting the database schema for the price_history table
# connect opens the database file that this destructive maintenance script will modify.
connection = sqlite3.connect('getairborne.db')
cursor = connection.cursor()

# This is intentionally destructive: it removes only price observations, not users or routes.
cursor.execute("DROP TABLE IF EXISTS price_history")

# Rebuild price history so it matches the columns used by the application.
cursor.execute("""
    CREATE TABLE price_history (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        route_id INTEGER NOT NULL,
        price REAL NOT NULL,
        airline TEXT,
        aircraft TEXT,
        legroom TEXT,
        duration INTEGER,
        extensions TEXT,
        actual_departure TEXT,
        actual_arrival TEXT,
        flight_link TEXT,
        recorded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (route_id) REFERENCES tracked_routes (id)
    )
""")

# commit makes the drop and recreate operations permanent.
connection.commit()
connection.close()
print("Database table successfully rebuilt")
