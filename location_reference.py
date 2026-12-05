"""Local place-name reference search. No trip context, coordinates or network calls."""

import csv
import io
import os
import unicodedata
import zipfile
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

ROOT = Path(__file__).resolve().parent
REFERENCE = ROOT / "reference-data"


def normalize(value):
    return " ".join(
        "".join(
            c if c.isalnum() else " "
            for c in unicodedata.normalize("NFKD", value.casefold())
            if not unicodedata.combining(c)
        ).split()
    )


@lru_cache(maxsize=1024)
def valid_zone(value):
    try:
        ZoneInfo(value)
        return True
    except (ValueError, ZoneInfoNotFoundError):
        return False


def default_path(kind):
    if kind == "city" and (REFERENCE / "cities500.zip").is_file():
        return REFERENCE / "cities500.zip"
    return ROOT / "fixtures" / f"fictional-{kind}-reference.csv"


def source_path(kind):
    return os.environ.get(
        "WAYPOINT_CITY_DATA" if kind == "city" else "WAYPOINT_ADDRESS_DATA",
        str(default_path(kind)),
    )


def source_status(kind):
    path = Path(source_path(kind))
    return (
        "sample"
        if path.parent == ROOT / "fixtures"
        else "reference" if path.is_file() else "unavailable"
    )


@lru_cache(maxsize=1)
def region_names():
    def read(path, key, value):
        if not path.is_file():
            return {}
        with path.open(encoding="utf-8") as data:
            return {
                r[key]: r[value]
                for r in csv.reader(data, delimiter="\t")
                if len(r) > max(key, value) and not r[0].startswith("#")
            }

    return read(REFERENCE / "admin1CodesASCII.txt", 0, 1), read(
        REFERENCE / "countryInfo.txt", 0, 4
    )


def city_rows(source):
    regions, countries = region_names()
    for r in csv.reader(source, delimiter="\t"):
        if len(r) < 19:
            continue
        region = regions.get(f"{r[8]}.{r[10]}", r[10])
        country = countries.get(r[8], r[8])
        label = ", ".join(dict.fromkeys(filter(None, (r[1], region, country))))
        yield {"label": label, "city": r[1], "zone": r[17], "population": r[14]}


@lru_cache(maxsize=4)
def load(kind, path):
    if not path or not Path(path).is_file():
        return ()
    records = []

    def collect(rows):
        for row in rows:
            label = (row.get("label") or "").strip()
            city = (row.get("city") or "").strip()
            zone = (row.get("zone") or "").strip()
            if not label or len(label) > 240 or not valid_zone(zone):
                continue
            try:
                population = max(0, int(row.get("population") or 0))
            except (TypeError, ValueError):
                population = 0
            records.append(
                (
                    normalize(label),
                    normalize(city),
                    population,
                    {"label": label, "city": city, "zone": zone},
                )
            )

    if kind == "city" and Path(path).suffix.lower() == ".zip":
        with zipfile.ZipFile(path) as archive:
            entries = [n for n in archive.namelist() if n.endswith(".txt")]
            if len(entries) == 1:
                with archive.open(entries[0]) as raw, io.TextIOWrapper(
                    raw, encoding="utf-8"
                ) as source:
                    collect(city_rows(source))
    else:
        with Path(path).open(encoding="utf-8", newline="") as source:
            collect(
                city_rows(source)
                if kind == "city" and Path(path).suffix.lower() in {".txt", ".tsv"}
                else csv.DictReader(source)
            )
    return tuple(records)


def search(kind, query):
    if (
        kind not in {"city", "address"}
        or not isinstance(query, str)
        or len(query) > 240
    ):
        raise ValueError("Invalid location search")
    q = normalize(query)
    if len(q) < 3:
        return []
    path = source_path(kind)
    tokens = q.split()
    matches = []
    for key, city, population, row in load(kind, path):
        if q not in key and not (
            kind == "city" and all(token in key for token in tokens)
        ):
            continue
        if kind == "city":
            rank = (
                0
                if len(q) >= 4 and (city == q or key == q)
                else 1 if city.startswith(q) else 2 if key.startswith(q) else 3
            )
        else:
            rank = 0 if key.startswith(q) else 1
        matches.append((rank, -population, key, row))
    matches.sort(key=lambda item: (item[0], item[1], item[2], item[3]["zone"]))
    seen = set()
    results = []
    for _, _, _, row in matches:
        identity = (row["label"], row["zone"])
        if identity in seen:
            continue
        seen.add(identity)
        results.append(row)
        if len(results) == 12:
            break
    return results
