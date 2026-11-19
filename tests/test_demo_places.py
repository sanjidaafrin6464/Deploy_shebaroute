"""Demo hospitals (no Google): sorted, within radius, specialty-filtered, clearly fictional, never dialable."""
import tempfile
import unittest
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient
from backend.app.config import ROOT, Settings
from backend.app.main import create_app
from backend.app.services.demo_places import DemoPlacesService, open_now
from backend.app.services.places import PlacesService

DHANMONDI = (23.7465, 90.3760)


class DemoPlacesServiceTests(unittest.TestCase):
    def setUp(self):
        self.service = DemoPlacesService(ROOT / "backend/data")

    def test_nearby_sorted_within_radius_and_filtered(self):
        data = self.service.nearby(*DHANMONDI, 5, "Cardiology")
        distances = [p["distance_km"] for p in data["places"]]
        self.assertTrue(distances, "expected Cardiology places near Dhanmondi")
        self.assertEqual(distances, sorted(distances))
        self.assertTrue(all(d <= 5 for d in distances))
        self.assertTrue(all("Cardiology" in p["departments"] for p in data["places"]))
        self.assertEqual(data["specialty"], "Cardiology")
        self.assertTrue(data["is_demo"])
        self.assertFalse(data["outside_coverage"])

    def test_unknown_specialty_means_all_places(self):
        self.assertIsNone(self.service.nearby(*DHANMONDI, 25, "Astrology")["specialty"])
        self.assertGreater(len(self.service.nearby(*DHANMONDI, 25)["places"]), 10)

    def test_every_place_is_marked_demo_and_has_no_phone(self):
        for place in self.service.nearby(*DHANMONDI, 25)["places"]:
            self.assertIn("(Demo)", place["name"])
            self.assertIn("(ডেমো)", place["name_bn"])
            self.assertIsNone(place["phone"])
            self.assertTrue(place["demo_call"])
            self.assertTrue(place["directions_url"].startswith("https://www.google.com/maps/dir/?"))

    def test_area_search_english_and_bangla(self):
        self.assertEqual(self.service.search_location("Dhanmondi")["locations"][0]["name"], "Dhanmondi, Dhaka")
        self.assertEqual(self.service.search_location("ধানমন্ডি")["locations"][0]["name_bn"], "ধানমন্ডি, ঢাকা")
        self.assertEqual(self.service.search_location("Chattogram")["locations"], [])

    def test_details_and_outside_coverage(self):
        self.assertEqual(self.service.details("demo-01")["place_id"], "demo-01")
        self.assertTrue(self.service.nearby(22.3569, 91.7832, 25)["outside_coverage"])  # Chattogram

    def test_open_now_from_hours(self):
        at = lambda h, m: datetime(2026, 11, 19, h, m, tzinfo=ZoneInfo("Asia/Dhaka"))
        self.assertTrue(open_now("24/7", at(3, 0)))
        self.assertTrue(open_now("09:00-21:00", at(9, 0)))
        self.assertFalse(open_now("09:00-21:00", at(21, 0)))


class PlacesModeTests(unittest.TestCase):
    def app(self, **overrides):
        temp = tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        model = Path(temp.name) / "model"; model.mkdir()
        values = {"load_models": False, "model_dir": model, "data_dir": ROOT / "backend/data",
                  "google_places_api_key": "", "google_maps_browser_key": ""}
        values.update(overrides)
        settings = replace(Settings.from_env(), **values)
        return create_app(settings)

    def test_demo_mode_when_asked_and_no_key(self):
        app = self.app(places_demo=True)
        with TestClient(app) as client:
            self.assertEqual(client.get("/api/public-config").json()["places_mode"], "demo")
            data = client.get("/api/places/nearby", params={"latitude": DHANMONDI[0], "longitude": DHANMONDI[1], "radius_km": 5}).json()
            self.assertTrue(data["is_demo"] and data["places"])

    def test_google_key_wins_and_demo_is_never_used(self):
        app = self.app(places_demo=True, google_places_api_key="test-key")
        self.assertIsInstance(app.state.places, PlacesService)
        with TestClient(app) as client:
            self.assertEqual(client.get("/api/public-config").json()["places_mode"], "google")

    def test_off_by_default_keeps_the_missing_key_error(self):
        app = self.app(places_demo=False)
        with TestClient(app) as client:
            self.assertEqual(client.get("/api/public-config").json()["places_mode"], "off")
            reply = client.get("/api/places/nearby", params={"latitude": DHANMONDI[0], "longitude": DHANMONDI[1], "radius_km": 5})
            self.assertEqual(reply.status_code, 503)


if __name__ == "__main__":
    unittest.main()
