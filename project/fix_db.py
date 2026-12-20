import sqlite3

connection = sqlite3.connect("getairborne.db")
cursor = connection.cursor()

# Forcefully destroy the old table if it exists
cursor.execute("DROP TABLE IF EXISTS price_history")

# Rebuild it with the exact columns we need, including recorded_at
cursor.execute("""
CREATE TABLE price_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    route_id INTEGER,
    price REAL,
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

# Commit makes the drop and recreate operations permanent.
connection.commit()
connection.close()
print("Table successfully dropped and rebuilt with the recorded_at column!")
