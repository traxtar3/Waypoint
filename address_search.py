"""Live address and place search for the Address / location fields.

Uses a Photon geocoder (OpenStreetMap data; https://photon.komoot.io by
default, which needs no key and is built for search-as-you-type). Requests go
from this server, not the browser, with a generic User-Agent. Results near the
item's trip city rank first.

Settings (environment):
  WAYPOINT_ADDRESS_SEARCH_URL  Photon /api endpoint, or "off" to disable.
"""

import json
import os
import threading
import urllib.parse
import urllib.request
from collections import OrderedDict

DEFAULT_URL = "https://photon.komoot.io/api/"
USER_AGENT = "Waypoint trip planner (self-hosted)"
TIMEOUT = 6
_cache = OrderedDict()
_lock = threading.Lock()


def endpoint():
    url = os.environ.get("WAYPOINT_ADDRESS_SEARCH_URL", DEFAULT_URL).strip()
    return "" if url.lower() in {"", "off", "none"} else url


def _get(params):
    key = json.dumps(params, sort_keys=True)
    with _lock:
        if key in _cache:
            _cache.move_to_end(key)
            return _cache[key]
    url = endpoint() + "?" + urllib.parse.urlencode(params)
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
        data = json.load(response)
    with _lock:
        _cache[key] = data
        while len(_cache) > 500:
            _cache.popitem(last=False)
    return data


def label(props):
    """One readable line: name, street address, city, state, postcode, country."""
    street = " ".join(
        x for x in (props.get("housenumber"), props.get("street")) if x
    ).strip()
    parts = []
    for value in (
        props.get("name"),
        street,
        props.get("city") or props.get("town") or props.get("village"),
        props.get("state"),
        props.get("postcode"),
        props.get("country"),
    ):
        value = (value or "").strip()
        if value and value.lower() not in {p.lower() for p in parts}:
            parts.append(value)
    return ", ".join(parts)


def _near(city):
    """Coordinates for a trip city name, used to rank nearby results first."""
    if not city:
        return None
    features = _get({"q": city, "limit": 1}).get("features") or []
    if not features:
        return None
    lon, lat = features[0]["geometry"]["coordinates"][:2]
    return lat, lon


def search(query, city=""):
    """Up to 6 matching places: [{"label": ...}]. Raises ValueError if unavailable."""
    query = (query or "").strip()[:200]
    city = (city or "").strip()[:200]
    if len(query) < 3:
        return []
    if not endpoint():
        raise ValueError("Address search is turned off")
    params = {"q": query, "limit": 6}
    try:
        near = _near(city)
        if near:
            params.update(lat=round(near[0], 3), lon=round(near[1], 3))
        features = _get(params).get("features") or []
    except (OSError, ValueError, KeyError, IndexError) as exc:
        raise ValueError("Address search is unavailable right now") from exc
    results, seen = [], set()
    for feature in features:
        text = label(feature.get("properties") or {})
        if text and text.lower() not in seen:
            seen.add(text.lower())
            results.append({"label": text})
    return results
