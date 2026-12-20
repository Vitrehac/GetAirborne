import json
import os
from concurrent.futures import ThreadPoolExecutor

import requests
from dotenv import load_dotenv


# Load key/value settings from .env into the process environment.
load_dotenv()
# Keep API configuration in one module so callers do not need to know how requests are built.
SERPAPI_URL = "https://serpapi.com/search.json"
SERPAPI_KEY = os.getenv("SERPAPI_KEY")
# This switch lets development use a saved response instead of spending an API request.
USE_LOCAL_CACHE = False


def _request_flight_data(params):
    """Fetch one Google Flights response from SerpApi."""
    params = {
        "currency": "EUR",
        "api_key": SERPAPI_KEY,
        **params,
    }

    try:
        # timeout prevents the Flask request from waiting forever for the external service.
        response = requests.get(SERPAPI_URL, params=params, timeout=30)
        # Turn HTTP errors such as 401 or 500 into Python exceptions.
        response.raise_for_status()
        # Convert the JSON response body into normal Python dictionaries and lists.
        data = response.json()
    except requests.exceptions.RequestException as error:
        print(f"SerpApi Error: {error}")
        return {}

    return data


def _set_operating_airlines(itinerary):
    """Store unique operating airlines in the order they appear in the itinerary."""
    segments = itinerary.get("flights", [])
    itinerary["operating_airlines"] = list(dict.fromkeys(
        segment.get("airline") for segment in segments if segment.get("airline")
    ))
    itinerary["flight_numbers"] = list(dict.fromkeys(
        segment.get("flight_number") for segment in segments if segment.get("flight_number")
    ))
    return itinerary


def _fetch_return_options(outbound, departure, arrival, outbound_date, return_date):
    if not outbound.get("departure_token"):
        return []
    return_data = _request_flight_data({
        "engine": "google_flights",
        "departure_token": outbound["departure_token"],
        "departure_id": departure,
        "arrival_id": arrival,
        "outbound_date": outbound_date,
        "return_date": return_date,
        "type": "1",
    })
    return return_data.get("best_flights", []) + return_data.get("other_flights", [])


def _attach_return_flights(data, departure, arrival, outbound_date, return_date):
    """Attach return data while preserving separate journey-level details."""
    outbound_flights = data.get("best_flights", []) + data.get("other_flights", [])
    return_flights = data.get("return_flights", [])
    token_results = []
    if not return_flights:
        # Resolve return options concurrently so one slow token request cannot make the page feel stuck.
        with ThreadPoolExecutor(max_workers=min(5, len(outbound_flights) or 1)) as executor:
            token_results = list(executor.map(
                lambda outbound: _fetch_return_options(
                    outbound, departure, arrival, outbound_date, return_date
                ),
                outbound_flights,
            ))

    for index, outbound in enumerate(outbound_flights):
        return_options = return_flights or token_results[index]

        if not return_options:
            _set_operating_airlines(outbound)
            outbound["display_layovers"] = outbound.get("layovers", [])
            continue

        return_itinerary = return_options[index] if index < len(
            return_options) else return_options[0]
        outbound_segments = outbound.get("flights", [])
        return_segments = return_itinerary.get("flights", [])
        outbound["outbound_flights"] = outbound_segments
        outbound["return_flights"] = return_segments
        outbound["outbound_layovers"] = outbound.get("layovers", [])
        outbound["return_layovers"] = return_itinerary.get("layovers", [])
        outbound["outbound_duration"] = outbound.get(
            "total_duration", sum(segment.get("duration", 0) for segment in outbound_segments)
        )
        outbound["return_duration"] = return_itinerary.get(
            "total_duration", sum(segment.get("duration", 0) for segment in return_segments)
        )
        outbound["flights"] = outbound_segments + return_segments
        outbound["layovers"] = outbound["outbound_layovers"] + outbound["return_layovers"]
        outbound["display_layovers"] = (
            outbound["outbound_layovers"]
            + ([None] if return_segments else [])
            + outbound["return_layovers"]
        )
        outbound["total_duration"] = outbound["outbound_duration"] + outbound["return_duration"]
        _set_operating_airlines(outbound)

    return data


def fetch_flight_data(departure, arrival, outbound_date, return_date=None):
    """Fetch Google Flights data with return segments attached to round trips."""
    params = {
        "engine": "google_flights",
        "departure_id": departure,
        "arrival_id": arrival,
        "outbound_date": outbound_date,
        "type": "1" if return_date and return_date.strip() else "2",
    }
    if return_date and return_date.strip():
        params["return_date"] = return_date.strip()

    if USE_LOCAL_CACHE and os.path.exists("dummy_data.json"):
        with open("dummy_data.json", "r") as cache_file:
            data = json.load(cache_file)
    else:
        data = _request_flight_data(params)
        with open("dummy_data.json", "w") as cache_file:
            json.dump(data, cache_file, indent=4)

    if return_date and data:
        data = _attach_return_flights(data, departure, arrival, outbound_date, return_date.strip())
    elif data:
        for itinerary in data.get("best_flights", []) + data.get("other_flights", []):
            _set_operating_airlines(itinerary)
    return data


def fetch_deals_data(departure, arrival, date_range, length_range):
    """Fetch flexible-date deals from SerpApi."""
    # Deals use a different SerpApi engine but follow the same request pattern.
    params = {
        "engine": "google_flights_deals",
        "departure_id": departure,
        "arrival_id": arrival,
        "outbound_date": date_range,
        "trip_length": length_range,
        "api_key": SERPAPI_KEY,
    }

    # The caller receives the decoded dictionary instead of dealing with HTTP details.
    response = requests.get(SERPAPI_URL, params=params, timeout=30)
    response.raise_for_status()
    data = response.json()

    # Keep a copy of deal responses for local inspection during development.
    with open("deals_dummy_data.json", "w") as cache_file:
        json.dump(data, cache_file, indent=4)
    return data
