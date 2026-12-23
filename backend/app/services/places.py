"""Live Google Places API (New). No local facility catalogue or fallback data."""
import math
import re
from urllib.parse import urlencode
import httpx
from ..errors import ServiceError

FIELDS = ["id", "displayName", "formattedAddress", "location", "rating", "userRatingCount",
          "nationalPhoneNumber", "internationalPhoneNumber", "websiteUri", "googleMapsUri",
          "businessStatus", "currentOpeningHours", "attributions"]

# What to ask Google for when a specialty has been suggested. Plain words that match how
# Bangladeshi hospitals and chambers name themselves on Google Maps.
SPECIALTY_QUERIES = {
    "Cardiology": "cardiology heart hospital",
    "Dermatology": "dermatology skin clinic",
    "ENT": "ENT ear nose throat hospital",
    "General Medicine": "medicine specialist hospital",
    "Endocrinology": "diabetes endocrinology hospital",
    "Gastroenterology": "gastroenterology liver hospital",
    "Mental Health": "psychiatry mental health hospital",
    "Neurology": "neurology neuroscience hospital",
    "Oncology": "cancer oncology hospital",
    "Ophthalmology": "eye hospital",
    "Orthopedics": "orthopedic hospital",
    "Pulmonology": "chest disease pulmonology hospital",
    "Rheumatology": "rheumatology arthritis clinic",
    "Urology": "urology kidney hospital",
}


def distance_km(lat1, lng1, lat2, lng2):
    a, b = math.radians(lat1), math.radians(lat2)
    h = math.sin((b-a)/2)**2 + math.cos(a)*math.cos(b)*math.sin(math.radians(lng2-lng1)/2)**2
    return round(6371.0088 * 2 * math.asin(min(1, math.sqrt(h))), 2)


class PlacesService:
    def __init__(self, key: str, client=None):
        self.key = key
        self.client = client  # Dependency injection for HTTP contract tests only.

    def request(self, method, suffix, fields, body=None):
        if not self.key:
            raise ServiceError("Real hospital search needs GOOGLE_PLACES_API_KEY on the server. No sample hospitals are substituted.", "places_not_configured", 503)
        headers = {"X-Goog-Api-Key": self.key, "X-Goog-FieldMask": fields}
        try:
            if self.client:
                response = self.client.request(method, "https://places.googleapis.com/v1/" + suffix, headers=headers, json=body)
            else:
                with httpx.Client(timeout=20, follow_redirects=False) as client:
                    response = client.request(method, "https://places.googleapis.com/v1/" + suffix, headers=headers, json=body)
            if response.status_code in (401, 403):
                raise ServiceError("Google rejected the server key. Check Places API (New), billing and key restrictions.", "places_auth_error", 503)
            if response.status_code == 429:
                raise ServiceError("Google Places quota has been reached. Please try later.", "places_quota", 429)
            if response.status_code == 404:
                raise ServiceError("This place is no longer available from Google.", "place_not_found", 404)
            if not response.is_success:
                raise ServiceError("Google Places could not complete this search. Check the server configuration and try again.", "places_upstream_error", 502)
            return response.json()
        except (httpx.HTTPError, ValueError):
            raise ServiceError("Google Places is unreachable or returned an invalid response. Please try again.", "places_unavailable", 502) from None

    @staticmethod
    def normalize(place, origin=None):
        location = place.get("location", {})
        lat, lng = location.get("latitude"), location.get("longitude")
        place_id = place.get("id", "")
        query = {"api": 1, "destination": f"{lat},{lng}", "destination_place_id": place_id}
        if origin:
            query["origin"] = f"{origin[0]},{origin[1]}"
        return {
            "place_id": place_id, "name": place.get("displayName", {}).get("text", "Unnamed facility"),
            "address": place.get("formattedAddress"), "latitude": lat, "longitude": lng,
            "rating": place.get("rating"), "rating_count": place.get("userRatingCount"),
            "phone": place.get("internationalPhoneNumber") or place.get("nationalPhoneNumber"),
            "website": place.get("websiteUri"), "google_maps_url": place.get("googleMapsUri"),
            "directions_url": "https://www.google.com/maps/dir/?" + urlencode(query),
            "distance_km": distance_km(*origin, lat, lng) if origin and lat is not None and lng is not None else None,
            "business_status": place.get("businessStatus"),
            "open_now": place.get("currentOpeningHours", {}).get("openNow"),
            "attributions": place.get("attributions", []),
            "data_source": "Google Places API (New)", "is_demo": False
        }

    def nearby(self, latitude, longitude, radius_km, specialty=None):
        """Hospitals and clinics near a point. With a known specialty, search for that kind of care."""
        circle = {"center": {"latitude": latitude, "longitude": longitude}, "radius": radius_km * 1000}
        fields = ",".join("places." + f for f in FIELDS)
        query = SPECIALTY_QUERIES.get(specialty)
        if query:
            # Text search only accepts a circle as a bias, so results outside the radius are dropped below.
            body = {"textQuery": query, "maxResultCount": 20, "rankPreference": "DISTANCE", "languageCode": "en",
                    "regionCode": "BD", "locationBias": {"circle": circle}}
            data = self.request("POST", "places:searchText", fields, body)
        else:
            body = {"includedTypes": ["hospital", "medical_clinic", "medical_center"],
                    "maxResultCount": 20, "rankPreference": "DISTANCE", "languageCode": "en",
                    "locationRestriction": {"circle": circle}}
            data = self.request("POST", "places:searchNearby", fields, body)
        places = [self.normalize(p, (latitude, longitude)) for p in data.get("places", [])]
        if query:
            places = [p for p in places if p["distance_km"] is not None and p["distance_km"] <= radius_km]
        places.sort(key=lambda p: p["distance_km"] if p["distance_km"] is not None else math.inf)
        return {"places": places, "radius_km": radius_km, "result_limit": 20, "specialty": specialty if query else None,
                "distance_type": "straight_line", "source": "Google Places API (New)", "is_demo": False}

    def search_location(self, query):
        body = {"textQuery": query, "maxResultCount": 5, "languageCode": "en", "regionCode": "BD"}
        fields = "places.id,places.displayName,places.formattedAddress,places.location,places.attributions"
        data = self.request("POST", "places:searchText", fields, body)
        return {"locations": [self.normalize(p) for p in data.get("places", [])], "source": "Google Places API (New)"}

    def details(self, place_id):
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,256}", place_id):
            raise ServiceError("Invalid Google place ID.")
        return self.normalize(self.request("GET", "places/" + place_id, ",".join(FIELDS)))
