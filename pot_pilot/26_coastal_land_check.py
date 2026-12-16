"""Step 13, part 1. Do the coastal land cells have the ocean cells' problem?

Prof. Borsuk's answer to decision 1: no cap on the shape, document the ocean cells' implausible
estimates as a limitation, and check whether coastal land cells show the same problem.

This groups the hurricane cells (GEV, flat prior) by how far they are from the ocean coast,
on land and over water, and compares their tails and 100-year levels band by band. Two
screens mark an estimate as suspect:
  - a shape above 0.36, the heaviest hurricane tail the step 9 simulations
    (22_mixed_storm_simulation.py) tested, so its interval is outside anything checked
  - a 100-year level above 50 m/s (native 20-second wind), the screen the step 12 results used.
    70 m/s is reported too.

Reads:
    output/full_grid_tail_cells.csv.gz    from output/export_tail_cells.py on DCC: every
                                          hurricane cell, plus any cell with a shape above 0.3
    natural_earth/                        land, lakes, and state outlines
Writes:
    output/coastal_land_check.csv         one row per distance band
    output/coastal_land_by_state.csv      U.S. land hurricane cells within 50 km of the coast,
                                          by state
    output/coastal_land_by_fraction.csv   the same cells, by how much of their 4 km footprint
                                          is land
    output/coastal_land_cells.csv.gz      every hurricane cell with its land flag, coast
                                          distance, state or country, and band
"""
import numpy as np
import pandas as pd

from landmask import coast_distance_km, is_land, is_us_state, state_or_country
from paths import OUT, require

TAIL_CELLS = OUT / "full_grid_tail_cells.csv.gz"
SHAPE_TESTED = 0.36
LEVEL_HIGH = 50.0
LEVEL_VERY_HIGH = 70.0
WATER_BANDS = [(50, np.inf, "water, more than 50 km offshore"), (0, 50, "water, within 50 km of the coast")]
LAND_BANDS = [(0, 10, "U.S. land, 0 to 10 km inland"), (10, 25, "U.S. land, 10 to 25 km inland"),
              (25, 50, "U.S. land, 25 to 50 km inland"), (50, 100, "U.S. land, 50 to 100 km inland"),
              (100, 250, "U.S. land, 100 to 250 km inland"), (250, np.inf, "U.S. land, more than 250 km inland")]
OTHER_LAND = "land, other countries"
FRACTION_BINS = [0, 0.5, 0.9, 0.999, 1.0]
FRACTION_LABELS = ["under 50% land", "50% to 90% land", "90% to 99.9% land", "all land"]


def band_of(on_land, us, km):
    """Distance band label for each cell."""
    labels = np.full(km.shape, OTHER_LAND, dtype=object)
    for low, high, label in WATER_BANDS:
        labels[~on_land & (km >= low) & (km < high)] = label
    for low, high, label in LAND_BANDS:
        labels[on_land & us & (km >= low) & (km < high)] = label
    return labels


def land_fraction(lat, lon, half_km=2.0, n=5):
    """Share of each cell's 4 km footprint that is land, from n x n points around its centre.
    The footprint is approximated as a box aligned with north, which is close enough here."""
    offsets = np.linspace(-half_km, half_km, n)
    dy, dx = (grid.ravel() for grid in np.meshgrid(offsets, offsets, indexing="ij"))
    lat = np.asarray(lat, float)[:, None]
    lon = np.asarray(lon, float)[:, None]
    points_lat = lat + dy[None, :] / 111.2
    points_lon = lon + dx[None, :] / (111.2 * np.cos(np.radians(lat)))
    return is_land(points_lat, points_lon).mean(axis=1)


def summarize(cells, by):
    width = cells.rp100_upper - cells.rp100_lower
    frame = cells.assign(width=width,
                         shape_beyond=cells.xi_median > SHAPE_TESTED,
                         level_high=cells.rp100_estimate > LEVEL_HIGH,
                         level_very_high=cells.rp100_estimate > LEVEL_VERY_HIGH)
    grouped = frame.groupby(by, sort=False, observed=True)
    table = pd.DataFrame({
        "cells": grouped.size(),
        "median_shape": grouped.xi_median.median(),
        "shape_90th_percentile": grouped.xi_median.quantile(0.9),
        "share_shape_above_0.36_pct": 100 * grouped.shape_beyond.mean(),
        "median_100yr_m_s": grouped.rp100_estimate.median(),
        "100yr_99th_percentile_m_s": grouped.rp100_estimate.quantile(0.99),
        "max_100yr_m_s": grouped.rp100_estimate.max(),
        "cells_100yr_above_50": grouped.level_high.sum(),
        "cells_100yr_above_70": grouped.level_very_high.sum(),
        "median_100yr_interval_width_m_s": grouped.width.median(),
    })
    return table.reset_index()


def main():
    require(TAIL_CELLS)
    print("reading the hurricane cells ...", flush=True)
    cells = pd.read_csv(TAIL_CELLS)
    cells = cells[cells.method == 1].reset_index(drop=True)
    print(f"{len(cells):,} hurricane cells", flush=True)

    print("land, coast distance, and state ...", flush=True)
    cells["on_land"] = is_land(cells.lat.to_numpy(), cells.lon.to_numpy())
    cells["coast_km"] = coast_distance_km(cells.lat.to_numpy(), cells.lon.to_numpy())
    cells["region"] = ""
    land_index = np.flatnonzero(cells.on_land)
    cells.loc[land_index, "region"] = state_or_country(cells.lat.to_numpy()[land_index],
                                                       cells.lon.to_numpy()[land_index])
    cells["us"] = cells.on_land & is_us_state(cells.region)
    cells["band"] = band_of(cells.on_land.to_numpy(), cells.us.to_numpy(), cells.coast_km.to_numpy())

    order = [label for _, _, label in WATER_BANDS] + [label for _, _, label in LAND_BANDS] + [OTHER_LAND]
    bands = summarize(cells, "band").set_index("band").reindex(order).dropna(how="all").reset_index()
    bands.to_csv(OUT / "coastal_land_check.csv", index=False, float_format="%.3f")

    coastal_us = cells[cells.us & (cells.coast_km < 50)]
    states = summarize(coastal_us, "region").sort_values("cells", ascending=False)
    states.to_csv(OUT / "coastal_land_by_state.csv", index=False, float_format="%.3f")

    coastal_us = coastal_us.assign(land_fraction=land_fraction(coastal_us.lat, coastal_us.lon))
    coastal_us["fraction_band"] = pd.cut(coastal_us.land_fraction, FRACTION_BINS,
                                         include_lowest=True, labels=FRACTION_LABELS)
    fractions = summarize(coastal_us, "fraction_band").set_index("fraction_band")
    fractions = fractions.reindex([f for f in FRACTION_LABELS if f in fractions.index]).reset_index()
    fractions.to_csv(OUT / "coastal_land_by_fraction.csv", index=False, float_format="%.3f")
    cells["land_fraction"] = np.nan
    cells.loc[coastal_us.index, "land_fraction"] = coastal_us.land_fraction

    columns = ["row", "col", "lat", "lon", "on_land", "us", "region", "coast_km", "land_fraction", "band",
               "xi_median", "rp100_estimate", "rp100_lower", "rp100_upper", "rp500_estimate"]
    cells[columns].to_csv(OUT / "coastal_land_cells.csv.gz", index=False, float_format="%.4f")

    pd.set_option("display.width", 200)
    pd.set_option("display.max_columns", 20)
    print("\nBy distance from the coast:")
    print(bands.round(2).to_string(index=False))
    print("\nU.S. land within 50 km of the coast, by state:")
    print(states.round(2).to_string(index=False))
    print("\nU.S. land within 50 km of the coast, by how much of the cell is land:")
    print(fractions.round(2).to_string(index=False))
    worst = cells[cells.us].nlargest(15, "rp100_estimate")
    print("\nThe 15 U.S. land cells with the highest 100-year levels:")
    print(worst[["lat", "lon", "region", "coast_km", "land_fraction", "xi_median", "rp100_estimate",
                 "rp100_lower", "rp100_upper"]].round(2).to_string(index=False))
    print(f"\nwrote {OUT / 'coastal_land_check.csv'}, coastal_land_by_state.csv, "
          "coastal_land_by_fraction.csv, and coastal_land_cells.csv.gz")


if __name__ == "__main__":
    main()
