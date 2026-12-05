"""Address search against a local fake Photon server (no network)."""

import json
import os
import threading
import unittest
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

import address_search

REQUESTS = []


class FakePhoton(BaseHTTPRequestHandler):
    def do_GET(self):
        query = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(self.path).query))
        REQUESTS.append(query)
        if query["q"] == "Cocoa Beach, Florida, United States":
            features = [
                {"geometry": {"coordinates": [-80.61, 28.32]}, "properties": {}}
            ]
        else:
            pier = {
                "name": "Cocoa Beach Pier",
                "housenumber": "401",
                "street": "Meade Avenue",
                "city": "Cocoa Beach",
                "state": "Florida",
                "postcode": "32931",
                "country": "United States",
            }
            features = [
                {"geometry": {"coordinates": [0, 0]}, "properties": p}
                for p in (pier, pier)
            ]
        body = json.dumps({"features": features}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class AddressSearchTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), FakePhoton)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.server.server_port}/api/"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def setUp(self):
        REQUESTS.clear()
        address_search._cache.clear()

    def test_results_are_labeled_deduplicated_and_biased_to_the_city(self):
        with patch.dict(os.environ, {"WAYPOINT_ADDRESS_SEARCH_URL": self.url}):
            rows = address_search.search(
                "cocoa pier", "Cocoa Beach, Florida, United States"
            )
        self.assertEqual(
            rows,
            [
                {
                    "label": "Cocoa Beach Pier, 401 Meade Avenue, Cocoa Beach, Florida, 32931, United States"
                }
            ],
        )
        self.assertEqual(
            (REQUESTS[-1]["lat"], REQUESTS[-1]["lon"]), ("28.32", "-80.61")
        )
        self.assertEqual(address_search.search("co"), [])

    def test_off_and_unreachable(self):
        with patch.dict(os.environ, {"WAYPOINT_ADDRESS_SEARCH_URL": "off"}):
            with self.assertRaisesRegex(ValueError, "turned off"):
                address_search.search("cocoa pier")
        with patch.dict(
            os.environ, {"WAYPOINT_ADDRESS_SEARCH_URL": "http://127.0.0.1:9/api/"}
        ):
            with self.assertRaisesRegex(ValueError, "unavailable"):
                address_search.search("cocoa pier")


if __name__ == "__main__":
    unittest.main()
