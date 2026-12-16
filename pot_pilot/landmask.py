"""Land, coast, and state lookups for grid cells, from the Natural Earth files.

Used by 26_coastal_land_check.py and 27_method_seam_check.py (step 13). Same land rule as 01_snap_and_screen.py: a point is on land if it's
inside the 10m land polygons and not in a lake. The box is wider than step 01's, so it covers
the whole CONUS404 grid.

    is_land(lat, lon)            True on land
    coast_distance_km(lat, lon)  distance to the nearest ocean coastline, in km
    state_or_country(lat, lon)   U.S. state name, or the country name outside the U.S.
"""
import json
from functools import lru_cache

import numpy as np
from scipy.spatial import cKDTree

from paths import NATURAL_EARTH

# west, south, east, north in degrees: the CONUS404 grid with a margin
BBOX = (-140, 10, -50, 60)
EARTH_RADIUS_KM = 6371.0088
CHUNK = 4000
UNITED_STATES = "United States of America"


class RingSet:
    """Closed polygon outlines (rings) with a ray-casting test for points inside them.

    The same test as step 01's RingSet, run on chunks of points sorted by latitude, so each
    chunk only looks at the edges near its own latitudes.
    """

    def __init__(self, rings):
        self.rings = [np.asarray(ring, float) for ring in rings]
        self.boxes = np.array(
            [[r[:, 0].min(), r[:, 1].min(), r[:, 0].max(), r[:, 1].max()] for r in self.rings]
        ).reshape(-1, 4)
        self.edge_low = [np.minimum(r[:-1, 1], r[1:, 1]) for r in self.rings]
        self.edge_high = [np.maximum(r[:-1, 1], r[1:, 1]) for r in self.rings]

    def _contains_chunk(self, px, py):
        is_inside = np.zeros(px.shape, bool)
        candidates = np.flatnonzero(
            (self.boxes[:, 0] <= px.max()) & (self.boxes[:, 2] >= px.min())
            & (self.boxes[:, 1] <= py.max()) & (self.boxes[:, 3] >= py.min())
        )
        for k in candidates:
            ring = self.rings[k]
            near = (self.edge_high[k] > py.min()) & (self.edge_low[k] <= py.max())
            x1, y1 = ring[:-1, 0][near], ring[:-1, 1][near]
            x2, y2 = ring[1:, 0][near], ring[1:, 1][near]
            if x1.size == 0:
                continue
            point_x, point_y = px[:, None], py[:, None]
            straddles = (y1[None, :] > point_y) != (y2[None, :] > point_y)
            with np.errstate(divide="ignore", invalid="ignore"):
                crossing_x = (
                    (x2 - x1)[None, :] * (point_y - y1[None, :]) / (y2 - y1)[None, :] + x1[None, :]
                )
            crossings = np.count_nonzero(straddles & (point_x < crossing_x), axis=1)
            is_inside |= (crossings % 2) == 1
        return is_inside

    def contains_any(self, px, py):
        """True for each point (px = longitude, py = latitude) inside at least one ring."""
        px, py = np.asarray(px, float).ravel(), np.asarray(py, float).ravel()
        is_inside = np.zeros(px.shape, bool)
        if not self.rings or px.size == 0:
            return is_inside
        order = np.argsort(py, kind="stable")
        for start in range(0, px.size, CHUNK):
            index = order[start:start + CHUNK]
            is_inside[index] = self._contains_chunk(px[index], py[index])
        return is_inside


def _polygons(geometry):
    return geometry["coordinates"] if geometry["type"] == "MultiPolygon" else [geometry["coordinates"]]


def _in_box(ring):
    return not (ring[:, 0].max() < BBOX[0] or ring[:, 0].min() > BBOX[2]
                or ring[:, 1].max() < BBOX[1] or ring[:, 1].min() > BBOX[3])


def _features(filename):
    with open(NATURAL_EARTH / filename, encoding="utf-8") as fh:
        return json.load(fh)["features"]


def _rings(features):
    outer, holes = [], []
    for feature in features:
        for polygon in _polygons(feature["geometry"]):
            ring = np.asarray(polygon[0], float)
            if _in_box(ring):
                outer.append(ring)
                holes += [np.asarray(hole, float) for hole in polygon[1:]]
    return outer, holes


@lru_cache(maxsize=None)
def _land():
    land_outer, land_holes = _rings(_features("ne_10m_land.geojson"))
    lake_outer, lake_holes = _rings(_features("ne_10m_lakes.geojson")
                                    + _features("ne_10m_lakes_north_america.geojson"))
    return (RingSet(land_outer), RingSet(land_holes), RingSet(lake_outer), RingSet(lake_holes),
            land_outer + land_holes)


def is_land(lat, lon):
    """True where a point is on land: inside the land polygons and not in a lake."""
    land_outer, land_holes, lake_outer, lake_holes, _ = _land()
    px, py = np.ravel(lon).astype(float), np.ravel(lat).astype(float)
    land = land_outer.contains_any(px, py) & ~land_holes.contains_any(px, py)
    lake = lake_outer.contains_any(px, py) & ~lake_holes.contains_any(px, py)
    return (land & ~lake).reshape(np.shape(lat))


def unit_vector(lat, lon):
    lat_rad, lon_rad = np.radians(lat), np.radians(lon)
    return np.stack(
        [np.cos(lat_rad) * np.cos(lon_rad), np.cos(lat_rad) * np.sin(lon_rad), np.sin(lat_rad)],
        -1,
    )


@lru_cache(maxsize=None)
def _coast_tree():
    vertices = np.concatenate([ring[:-1] for ring in _land()[4]])
    return cKDTree(unit_vector(vertices[:, 1], vertices[:, 0]))


def coast_distance_km(lat, lon):
    """Distance from each point to the nearest vertex of the ocean coastline (land outlines,
    not lake shores). The 10m outlines have a vertex every 1 to 2 km or so."""
    chord, _ = _coast_tree().query(unit_vector(np.ravel(lat), np.ravel(lon)))
    km = 2 * EARTH_RADIUS_KM * np.arcsin(np.minimum(chord / 2, 1))
    return km.reshape(np.shape(lat))


@lru_cache(maxsize=None)
def _states():
    regions = []
    for feature in _features("ne_50m_admin_1_states_provinces_lakes.geojson"):
        properties = feature["properties"]
        rings = [np.asarray(p[0], float) for p in _polygons(feature["geometry"])]
        rings = [ring for ring in rings if _in_box(ring)]
        if rings:
            label = properties["name"] if properties["admin"] == UNITED_STATES else properties["admin"]
            regions.append((label, properties["admin"] == UNITED_STATES, RingSet(rings)))
    return regions


def state_or_country(lat, lon):
    """U.S. state name, or the country name outside the U.S. Empty where no outline covers the
    point (open water, or a coastal cell just outside the 50m outlines)."""
    px, py = np.ravel(lon).astype(float), np.ravel(lat).astype(float)
    labels = np.full(px.shape, "", dtype=object)
    for label, _, rings in _states():
        todo = labels == ""
        if todo.any():
            hit = rings.contains_any(px[todo], py[todo])
            labels[np.flatnonzero(todo)[hit]] = label
    return labels.reshape(np.shape(lat))


def is_us_state(labels):
    us = {label for label, is_us, _ in _states() if is_us}
    return np.isin(np.asarray(labels, dtype=object), list(us))
