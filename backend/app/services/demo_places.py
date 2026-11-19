"""Fictional Dhaka hospitals for demos without Google keys.

Same interface and result shape as PlacesService, so the API and the page work unchanged.
Every name is marked (Demo); there are no phone numbers, so a demo can never dial a real person.
"""
import csv
import math
from datetime import datetime
from pathlib import Path
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from ..errors import ServiceError
from .places import distance_km

TZ = ZoneInfo("Asia/Dhaka")
SOURCE = "ShebaRoute demo data"


def open_now(hours: str, now: datetime) -> bool:
    if hours == "24/7":
        return True
    start, end = hours.split("-")
    minutes = now.hour * 60 + now.minute
    to_min = lambda hm: int(hm[:2]) * 60 + int(hm[3:])
    return to_min(start) <= minutes < to_min(end)


class DemoPlacesService:
    is_demo = True

    def __init__(self, data_dir: Path):
        with (data_dir / "demo_hospitals.csv").open(encoding="utf-8", newline="") as stream:
            self.hospitals = list(csv.DictReader(stream))
        with (data_dir / "demo_areas.csv").open(encoding="utf-8", newline="") as stream:
            self.areas = list(csv.DictReader(stream))
        self.by_id = {h["place_id"]: h for h in self.hospitals}
        if any("(Demo)" not in h["name_en"] for h in self.hospitals):
            raise ValueError("Every demo hospital name must be marked (Demo).")

    def normalize(self, h, origin=None, now=None):
        lat, lng = float(h["latitude"]), float(h["longitude"])
        query = {"api": 1, "destination": f"{lat},{lng}"}
        if origin:
            query["origin"] = f"{origin[0]},{origin[1]}"
        return {
            "place_id": h["place_id"], "name": h["name_en"], "name_bn": h["name_bn"],
            "address": h["address_en"], "address_bn": h["address_bn"], "latitude": lat, "longitude": lng,
            "rating": float(h["rating"]), "rating_count": int(h["rating_count"]),
            "phone": None, "demo_call": True, "website": None, "google_maps_url": None,
            "directions_url": "https://www.google.com/maps/dir/?" + urlencode(query),
            "distance_km": distance_km(*origin, lat, lng) if origin else None,
            "business_status": "OPERATIONAL", "open_now": open_now(h["hours"], now or datetime.now(TZ)),
            "hours": h["hours"], "departments": h["departments"].split(";"),
            "attributions": [], "data_source": SOURCE, "is_demo": True,
        }

    def nearby(self, latitude, longitude, radius_km, specialty=None):
        now = datetime.now(TZ)
        origin = (latitude, longitude)
        known = {d for h in self.hospitals for d in h["departments"].split(";")}
        wanted = specialty if specialty in known else None
        places = []
        for h in self.hospitals:
            if wanted and wanted not in h["departments"].split(";"):
                continue
            place = self.normalize(h, origin, now)
            if place["distance_km"] <= radius_km:
                places.append(place)
        places.sort(key=lambda p: p["distance_km"])
        closest_area = min(self.areas, key=lambda a: distance_km(latitude, longitude, float(a["latitude"]), float(a["longitude"])))
        far = distance_km(latitude, longitude, float(closest_area["latitude"]), float(closest_area["longitude"])) > 25
        return {"places": places[:20], "radius_km": radius_km, "result_limit": 20, "specialty": wanted,
                "distance_type": "straight_line", "source": SOURCE, "is_demo": True, "outside_coverage": far}

    def search_location(self, query):
        q = query.strip().lower()
        matches = [a for a in self.areas if q in a["name_en"].lower() or q in a["name_bn"] or a["name_en"].lower() in q or a["name_bn"] in query]
        return {"locations": [{
            "place_id": "area-" + a["area_id"], "name": f'{a["name_en"]}, Dhaka', "name_bn": f'{a["name_bn"]}, ঢাকা',
            "address": "Area in Dhaka (demo search)", "latitude": float(a["latitude"]), "longitude": float(a["longitude"]),
            "attributions": [], "is_demo": True,
        } for a in matches[:5]], "source": SOURCE, "is_demo": True}

    def details(self, place_id):
        h = self.by_id.get(place_id)
        if not h:
            raise ServiceError("This demo hospital was not found.", "place_not_found", 404)
        return self.normalize(h)
