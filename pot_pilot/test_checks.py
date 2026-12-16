"""Checks for 26_coastal_land_check.py and 27_method_seam_check.py (step 13) on made-up grids, where the right answer is known.

    python test_checks.py
"""
import importlib

import numpy as np

coastal = importlib.import_module("26_coastal_land_check")
seam = importlib.import_module("27_method_seam_check")

PERIODS = [10, 50, 100, 500]


def made_up_grid(jump=0.0, ny=40, nx=60, boundary=30):
    """A smooth field rising to the east and north, GEV west of `boundary` and POT east of it,
    with the GEV side raised by `jump` m/s."""
    rows, cols = np.meshgrid(np.arange(ny), np.arange(nx), indexing="ij")
    method = np.where(cols < boundary, seam.GEV, seam.POT)
    base = 20 + 0.05 * cols + 0.03 * rows
    estimate = np.stack([base * (1 + 0.1 * k) + jump * (method == seam.GEV) for k in range(4)])
    width = np.where(method == seam.GEV, 10.0, 2.0)
    lat = 30 + 0.04 * rows
    lon = -90 + 0.04 * cols
    return lat, lon, method, estimate, estimate - width / 2, estimate + width / 2


def run(jump):
    lat, lon, method, estimate, lower, upper = made_up_grid(jump)
    everywhere = lambda la, lo: np.ones(np.shape(la), bool)
    texas = lambda la, lo: np.full(np.shape(la), "Texas", dtype=object)
    return seam.seam_check(PERIODS, lat, lon, method, estimate, lower, upper, everywhere, texas)


def test_a_smooth_field_has_no_step():
    summary, seam_runs = run(jump=0.0)
    row = summary[(summary.cells == "U.S. land") & (summary.return_period == 100)].iloc[0]
    assert row.seam_runs == 40
    assert abs(row.median_step_gev_minus_pot_pct) < 1e-9
    assert row.median_size_of_same_method_step_pct < 1e-9
    assert np.allclose(seam_runs.step_100yr_pct, 0, atol=1e-9)


def test_a_jump_on_the_gev_side_is_found_with_its_sign():
    summary, seam_runs = run(jump=2.0)
    row = summary[(summary.cells == "U.S. land") & (summary.return_period == 10)].iloc[0]
    # at the seam, a = 20 + 0.05*29 + 2 and b = 20 + 0.05*30 (plus the row term), so the step is
    # 2 m/s over a mean of about 22.5 m/s, about +8.9%
    assert 8.0 < row.median_step_gev_minus_pot_pct < 9.5
    assert row.share_gev_side_higher_pct == 100
    assert np.isclose(row.median_width_ratio_gev_over_pot, 5.0)
    assert set(seam_runs.region) == {"Texas"}
    assert (seam_runs.gev_100yr > seam_runs.pot_100yr).all()


def test_a_jump_on_the_pot_side_is_negative():
    lat, lon, method, estimate, lower, upper = made_up_grid(jump=0.0)
    estimate = estimate + 3.0 * (method == seam.POT)
    everywhere = lambda la, lo: np.ones(np.shape(la), bool)
    texas = lambda la, lo: np.full(np.shape(la), "Texas", dtype=object)
    summary, _ = seam.seam_check(PERIODS, lat, lon, method, estimate, lower, upper, everywhere, texas)
    row = summary[(summary.cells == "every cell") & (summary.return_period == 10)].iloc[0]
    assert row.median_step_gev_minus_pot_pct < -10
    assert row.share_gev_side_higher_pct == 0


def test_water_cells_are_left_out_of_the_us_land_rows():
    lat, lon, method, estimate, lower, upper = made_up_grid(jump=2.0)
    west_half = lambda la, lo: np.asarray(lo) < -90 + 0.04 * 20
    texas = lambda la, lo: np.full(np.shape(la), "Texas", dtype=object)
    summary, _ = seam.seam_check(PERIODS, lat, lon, method, estimate, lower, upper, west_half, texas)
    land = summary[(summary.cells == "U.S. land") & (summary.return_period == 100)].iloc[0]
    every = summary[(summary.cells == "every cell") & (summary.return_period == 100)].iloc[0]
    assert land.seam_runs == 0
    assert every.seam_runs == 40


def test_distance_bands():
    on_land = np.array([False, False, True, True, True, True])
    us = np.array([False, False, True, True, True, False])
    km = np.array([80.0, 10.0, 5.0, 30.0, 400.0, 5.0])
    bands = coastal.band_of(on_land, us, km)
    assert list(bands) == [
        "water, more than 50 km offshore", "water, within 50 km of the coast",
        "U.S. land, 0 to 10 km inland", "U.S. land, 25 to 50 km inland",
        "U.S. land, more than 250 km inland", "land, other countries",
    ]


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            test()
            print(f"passed: {name}")
