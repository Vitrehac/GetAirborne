from functools import wraps
from flask import redirect, session

# Function to enforce login requirement for certain routes


def login_required(f):
    # This decorator intercepts protected requests before the wrapped route is allowed to run.
    @wraps(f)
    def decorated_function(*args, **kwargs):
        # The session stores the logged-in user's ID between separate HTTP requests.
        if session.get("user_id") is None:
            return redirect("/login")
        # Call the original route only after the authentication check succeeds.
        return f(*args, **kwargs)
    return decorated_function
