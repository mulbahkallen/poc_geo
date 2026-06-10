from __future__ import annotations

import os
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path

from geopy.distance import geodesic
from geopy.geocoders import Nominatim

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
DATA_DIR.mkdir(exist_ok=True)
GEOCODE_DB = DATA_DIR / "geocode_cache.sqlite3"


@dataclass(frozen=True)
class GeoPoint:
    point_id: str
    row: int
    col: int
    lat: float
    lon: float
    miles_from_center: float


def _init_geocode_db() -> None:
    with sqlite3.connect(GEOCODE_DB) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS geocode_cache (
                query TEXT PRIMARY KEY,
                label TEXT,
                lat REAL NOT NULL,
                lon REAL NOT NULL,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        conn.commit()


def geocode_location(query: str) -> tuple[str, float, float]:
    """Geocode a location using free public Nominatim with local caching.

    Public Nominatim is appropriate only for low-volume, user-triggered POC use.
    """
    if not query or not query.strip():
        raise ValueError("A target location is required.")
    normalized = query.strip().lower()
    _init_geocode_db()

    with sqlite3.connect(GEOCODE_DB) as conn:
        row = conn.execute(
            "SELECT label, lat, lon FROM geocode_cache WHERE query = ?", (normalized,)
        ).fetchone()
        if row:
            return str(row[0]), float(row[1]), float(row[2])

    user_agent = os.getenv("NOMINATIM_USER_AGENT", "local-seo-heatmap-poc/0.1")
    geocoder = Nominatim(user_agent=user_agent, timeout=12)
    # Respect public Nominatim's low-volume policy. Cache prevents repeats.
    time.sleep(1.1)
    result = geocoder.geocode(query, addressdetails=False, exactly_one=True)
    if not result:
        raise ValueError(f"Could not geocode location: {query}")

    label = str(result.address)
    lat = float(result.latitude)
    lon = float(result.longitude)
    with sqlite3.connect(GEOCODE_DB) as conn:
        conn.execute(
            "INSERT OR REPLACE INTO geocode_cache(query, label, lat, lon) VALUES (?, ?, ?, ?)",
            (normalized, label, lat, lon),
        )
        conn.commit()
    return label, lat, lon


def _offset(lat: float, lon: float, north_miles: float, east_miles: float) -> tuple[float, float]:
    # Move north/south first, then east/west from that intermediate point.
    if abs(north_miles) > 0:
        bearing = 0 if north_miles >= 0 else 180
        p = geodesic(miles=abs(north_miles)).destination((lat, lon), bearing=bearing)
        lat, lon = float(p.latitude), float(p.longitude)
    if abs(east_miles) > 0:
        bearing = 90 if east_miles >= 0 else 270
        p = geodesic(miles=abs(east_miles)).destination((lat, lon), bearing=bearing)
        lat, lon = float(p.latitude), float(p.longitude)
    return lat, lon


def generate_square_grid(center_lat: float, center_lon: float, radius_miles: float, grid_size: int) -> list[GeoPoint]:
    """Create an odd n x n geo-grid covering a square around the center point.

    radius_miles is the distance from center to the outer row/column. For example,
    radius=5 and grid=5 produces points roughly at -5, -2.5, 0, +2.5, +5 miles.
    """
    if radius_miles <= 0:
        raise ValueError("Radius must be greater than zero.")
    if grid_size < 3:
        raise ValueError("Grid size must be at least 3.")
    if grid_size % 2 == 0:
        raise ValueError("Use an odd grid size so there is a true center point.")

    if grid_size == 1:
        offsets = [0]
    else:
        step = (radius_miles * 2) / (grid_size - 1)
        offsets = [-radius_miles + (i * step) for i in range(grid_size)]

    points: list[GeoPoint] = []
    for row, north_offset in enumerate(reversed(offsets)):
        for col, east_offset in enumerate(offsets):
            lat, lon = _offset(center_lat, center_lon, north_offset, east_offset)
            miles_from_center = geodesic((center_lat, center_lon), (lat, lon)).miles
            points.append(
                GeoPoint(
                    point_id=f"r{row + 1}c{col + 1}",
                    row=row + 1,
                    col=col + 1,
                    lat=lat,
                    lon=lon,
                    miles_from_center=float(miles_from_center),
                )
            )
    return points
