import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import location_reference as locations


class LocationReferenceTest(unittest.TestCase):
    def test_fictional_lookup(self):
        with patch.dict(
            os.environ,
            {
                "WAYPOINT_CITY_DATA": str(
                    locations.ROOT / "fixtures" / "fictional-city-reference.csv"
                )
            },
        ):
            cities = locations.search("city", "example north")
            self.assertEqual(cities[0]["zone"], "America/New_York")
        self.assertEqual(
            locations.search("address", "imaginary lane")[0]["city"],
            "Example Northport",
        )
        self.assertEqual(locations.search("address", "unlisted road"), [])
        self.assertEqual(locations.search("city", "ex"), [])

    def test_public_city_catalog(self):
        if not (locations.REFERENCE / "cities500.zip").is_file():
            self.skipTest("Optional public reference dataset unavailable")
        with patch.dict(
            os.environ,
            {"WAYPOINT_CITY_DATA": str(locations.REFERENCE / "cities500.zip")},
        ):
            matches = locations.search("city", "Paris, Arkansas")
            self.assertTrue(
                any(
                    r["label"] == "Paris, Arkansas, United States"
                    and r["zone"] == "America/Chicago"
                    for r in matches
                )
            )
            self.assertEqual(
                locations.search("city", "tai")[0]["label"], "Taipei, Taiwan"
            )
            self.assertEqual(
                locations.search("city", "Taipei Taiwan")[0]["zone"], "Asia/Taipei"
            )

    def test_configured_reference_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "cities.csv"
            file.write_text(
                "label,city,zone\nExample City A,Example City,UTC\nExample City B,Example City,Invalid/Zone\n",
                encoding="utf-8",
            )
            with patch.dict(os.environ, {"WAYPOINT_CITY_DATA": str(file)}):
                self.assertEqual(len(locations.search("city", "example city")), 1)
            with patch.dict(os.environ, {"WAYPOINT_CITY_DATA": str(file) + ".missing"}):
                self.assertEqual(locations.search("city", "example city"), [])
        with self.assertRaises(ValueError):
            locations.search("unknown", "test")
