import sqlite3

# Initialize the SQLite database and create necessary tables
# connect opens the SQLite file and creates it if it does not exist yet.
connection = sqlite3.connect("getairborne.db")
cursor = connection.cursor()

# SQLite requires this connection-level setting before it enforces foreign-key relationships.
cursor.execute("PRAGMA foreign_keys = ON;")

# Execute the checked-in schema as one repeatable initialization step.
with open("schema.sql", "r") as schema_file:
    schema_sql = schema_file.read()
    cursor.executescript(schema_sql)

# Add newer preference columns when initializing an existing database created by an older schema.
tracked_route_columns = {
    row[1] for row in cursor.execute("PRAGMA table_info(tracked_routes)")
}
missing_columns = {
    "airline_alliance": "TEXT DEFAULT ''",
    "allowed_stops": "TEXT DEFAULT '[0, 1, 2]'",
    "departure_time_min": "INTEGER DEFAULT 0",
    "departure_time_max": "INTEGER DEFAULT 1439",
    "arrival_time_min": "INTEGER DEFAULT 0",
    "arrival_time_max": "INTEGER DEFAULT 1439",
    "return_departure_time_min": "INTEGER DEFAULT 0",
    "return_departure_time_max": "INTEGER DEFAULT 1439",
    "return_arrival_time_min": "INTEGER DEFAULT 0",
    "return_arrival_time_max": "INTEGER DEFAULT 1439",
}
for column, definition in missing_columns.items():
    if column not in tracked_route_columns:
        cursor.execute(f"ALTER TABLE tracked_routes ADD COLUMN {column} {definition}")

# commit permanently applies the schema changes made through this connection.
connection.commit()
connection.close()
print("Database initialized successfully.")
