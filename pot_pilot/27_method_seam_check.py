"""Step 13, part 2. Does switching between the flat GEV and POT cause spatial discontinuities?

Prof. Borsuk's closing point: using different methods in different wind regimes is a result in
itself, so check whether the line between the two approaches leaves a jump in the return levels.

The full-grid run (step 12, 25_full_grid_fits.py) fits hurricane cells with the GEV (flat prior) and every other cell with POT
(wider prior). Where the two meet, this compares neighbouring cells along runs of four, two on
each side of the line:

    GEV  GEV | POT  POT        a2  a | b  b2

Wind return levels change smoothly across the grid, so neighbours differ a little anyway. The
step across the line is the change from a to b minus the local trend, the average of the
changes a2 to a and b to b2:

    step = (b - a) - ((a - a2) + (b2 - b)) / 2

This is turned so that positive means the GEV side is higher, and divided by the mean of a and
b. The same step for runs of four cells that all use one method, within 3 cells of the line,
is the noise level to compare against. A real discontinuity shows as seam steps that are mostly
one sign and larger than that noise.

Interval widths are compared too, as the ratio of the GEV cell's width to the POT cell's, since
the two methods' widths were expected to differ (49.5 against 4.9 m/s at 100 years).

Run it where the full-grid gev_return_periods.nc is, for example on DCC:

    python 27_method_seam_check.py --nc /work/ms1400/cadence_full_grid/gev_return_periods.nc

Reads:
    the full-grid gev_return_periods.nc from step 12 (method, lat, lon, wind_speed_native and
    its bounds)
    natural_earth/    land, lakes, and state outlines
Writes (in output/, or ANALYSIS_OUT):
    method_seam_summary.csv      the steps by return period, U.S. land and every cell
    method_seam_by_state.csv     the 100-year step on U.S. land, by state
    method_seam_runs.csv.gz      every seam run, with its cells, values, and steps
"""
import argparse
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.ndimage import binary_dilation

from paths import OUT

NEAR_CELLS = 3
SUMMARY_PERIODS = (10, 50, 100, 500)
POT, GEV = 0, 1


def runs_of_four(shape, axis):
    """Index arrays (rows, cols) for a2, a, b, b2 of every run of four cells along an axis."""
    rows, cols = np.meshgrid(np.arange(shape[0]), np.arange(shape[1]), indexing="ij")
    if axis == 1:
        take = [(slice(None), slice(k, shape[1] - 3 + k)) for k in range(4)]
    else:
        take = [(slice(k, shape[0] - 3 + k), slice(None)) for k in range(4)]
    return [(rows[t].ravel(), cols[t].ravel()) for t in take]


def classify_runs(method, usable):
    """Every run of four usable cells that is either a seam (two GEV then two POT, or the
    reverse) or all one method. Returns a table of the runs' cell indices and kinds."""
    frames = []
    for axis in (0, 1):
        (r0, c0), (r1, c1), (r2, c2), (r3, c3) = runs_of_four(method.shape, axis)
        m0, m1, m2, m3 = method[r0, c0], method[r1, c1], method[r2, c2], method[r3, c3]
        ok = usable[r0, c0] & usable[r1, c1] & usable[r2, c2] & usable[r3, c3]
        seam = ok & (m0 == m1) & (m2 == m3) & (m1 != m2)
        same = ok & (m0 == m1) & (m1 == m2) & (m2 == m3)
        keep = seam | same
        frames.append(pd.DataFrame({
            "axis": axis,
            "r_a2": r0[keep], "c_a2": c0[keep], "r_a": r1[keep], "c_a": c1[keep],
            "r_b": r2[keep], "c_b": c2[keep], "r_b2": r3[keep], "c_b2": c3[keep],
            "kind": np.where(seam[keep], "seam", np.where(m1[keep] == GEV, "all GEV", "all POT")),
            "gev_side": np.where(seam[keep], np.where(m1[keep] == GEV, "a", "b"), ""),
        }))
    return pd.concat(frames, ignore_index=True)


def relative_steps(values, runs):
    """Step across the middle of each run, minus the local trend, over the mean of a and b.
    Seam steps are turned so that positive means the GEV side is higher."""
    a2 = values[runs.r_a2, runs.c_a2]
    a = values[runs.r_a, runs.c_a]
    b = values[runs.r_b, runs.c_b]
    b2 = values[runs.r_b2, runs.c_b2]
    step = (b - a) - ((a - a2) + (b2 - b)) / 2
    step = np.where(runs.gev_side.to_numpy() == "a", -step, step)
    return step / ((a + b) / 2)


def gev_over_pot(values, runs):
    """GEV cell's value over the POT cell's, across the middle of each seam run."""
    a = values[runs.r_a, runs.c_a]
    b = values[runs.r_b, runs.c_b]
    gev_on_a = runs.gev_side.to_numpy() == "a"
    return np.where(gev_on_a, a / b, b / a)


def near_seam(method, usable, cells=NEAR_CELLS):
    """Cells within `cells` of a place where neighbouring usable cells use different methods."""
    seam = np.zeros(method.shape, bool)
    for axis in (0, 1):
        first = [slice(None), slice(None)]
        second = [slice(None), slice(None)]
        first[axis], second[axis] = slice(0, -1), slice(1, None)
        differ = (method[tuple(first)] != method[tuple(second)]) & usable[tuple(first)] & usable[tuple(second)]
        seam[tuple(first)] |= differ
        seam[tuple(second)] |= differ
    return binary_dilation(seam, iterations=cells)


def summary_rows(label, runs, steps, widths):
    """One row per return period: seam steps against the noise in same-method runs."""
    seam = runs.kind.to_numpy() == "seam"
    near = runs.near.to_numpy() & ~seam
    rows = []
    for period, step in steps.items():
        seam_step = step[seam]
        noise = np.abs(step[near])
        seam_step, noise = seam_step[np.isfinite(seam_step)], noise[np.isfinite(noise)]
        row = {"cells": label, "return_period": period, "seam_runs": seam_step.size,
               "same_method_runs_nearby": noise.size}
        if seam_step.size:
            row.update({
                "median_step_gev_minus_pot_pct": 100 * np.median(seam_step),
                "step_10th_percentile_pct": 100 * np.percentile(seam_step, 10),
                "step_90th_percentile_pct": 100 * np.percentile(seam_step, 90),
                "share_gev_side_higher_pct": 100 * np.mean(seam_step > 0),
                "median_size_of_seam_step_pct": 100 * np.median(np.abs(seam_step)),
            })
        if noise.size:
            row.update({
                "median_size_of_same_method_step_pct": 100 * np.median(noise),
                "same_method_step_90th_percentile_pct": 100 * np.percentile(noise, 90),
            })
        if seam_step.size and noise.size and np.median(noise) > 0:
            row["seam_step_over_noise"] = np.median(np.abs(seam_step)) / np.median(noise)
        width = widths.get(period)
        if width is not None and seam.any():
            ratio = width[seam]
            ratio = ratio[np.isfinite(ratio)]
            if ratio.size:
                row["median_width_ratio_gev_over_pot"] = np.median(ratio)
        rows.append(row)
    return rows


def read_full_grid(path):
    import netCDF4 as nc
    with nc.Dataset(path) as ds:
        periods = [int(p) for p in ds["return_period"][:]]
        lat = np.asarray(ds["lat"][:], float)
        lon = np.asarray(ds["lon"][:], float)
        method = np.asarray(ds["method"][:]).astype(int)
        estimate = np.ma.filled(ds["wind_speed_native"][:].astype(float), np.nan)
        lower = np.ma.filled(ds["wind_speed_native_lower_ci"][:].astype(float), np.nan)
        upper = np.ma.filled(ds["wind_speed_native_upper_ci"][:].astype(float), np.nan)
    return periods, lat, lon, method, estimate, lower, upper


def seam_check(periods, lat, lon, method, estimate, lower, upper, land_fn=None, region_fn=None):
    """The whole check on arrays. land_fn and region_fn default to the Natural Earth lookups."""
    if land_fn is None or region_fn is None:
        from landmask import is_land, state_or_country
        land_fn = land_fn or is_land
        region_fn = region_fn or state_or_country
    from landmask import is_us_state

    usable = (method >= 0) & np.isfinite(estimate).all(axis=0)
    near = near_seam(method, usable)
    print(f"{int(near.sum()):,} cells within {NEAR_CELLS} cells of the line between methods",
          flush=True)

    print("land and state for those cells ...", flush=True)
    on_land = np.zeros(method.shape, bool)
    region = np.full(method.shape, "", dtype=object)
    on_land[near] = land_fn(lat[near], lon[near])
    land_cells = near & on_land
    region[land_cells] = region_fn(lat[land_cells], lon[land_cells])
    us_land = on_land & is_us_state(region)

    tables, runs_out = [], None
    for label, mask in [("U.S. land", usable & us_land), ("every cell", usable)]:
        runs = classify_runs(method, mask)
        runs["near"] = near[runs.r_a, runs.c_a] | near[runs.r_b, runs.c_b]
        runs = runs[(runs.kind == "seam") | runs.near].reset_index(drop=True)
        steps, widths = {}, {}
        for j, period in enumerate(periods):
            if period not in SUMMARY_PERIODS:
                continue
            steps[period] = relative_steps(estimate[j], runs)
            widths[period] = gev_over_pot(upper[j] - lower[j], runs)
        tables += summary_rows(label, runs, steps, widths)
        if label == "U.S. land":
            seam_runs = runs[runs.kind == "seam"].copy()
            j100 = periods.index(100)
            gev_a = seam_runs.gev_side == "a"
            seam_runs["lat"] = (lat[seam_runs.r_a, seam_runs.c_a] + lat[seam_runs.r_b, seam_runs.c_b]) / 2
            seam_runs["lon"] = (lon[seam_runs.r_a, seam_runs.c_a] + lon[seam_runs.r_b, seam_runs.c_b]) / 2
            seam_runs["region"] = region[seam_runs.r_b, seam_runs.c_b]
            gev_r = np.where(gev_a, seam_runs.r_a, seam_runs.r_b)
            gev_c = np.where(gev_a, seam_runs.c_a, seam_runs.c_b)
            pot_r = np.where(gev_a, seam_runs.r_b, seam_runs.r_a)
            pot_c = np.where(gev_a, seam_runs.c_b, seam_runs.c_a)
            seam_runs["gev_100yr"] = estimate[j100][gev_r, gev_c]
            seam_runs["pot_100yr"] = estimate[j100][pot_r, pot_c]
            seam_runs["gev_100yr_width"] = (upper[j100] - lower[j100])[gev_r, gev_c]
            seam_runs["pot_100yr_width"] = (upper[j100] - lower[j100])[pot_r, pot_c]
            for period in steps:
                seam_runs[f"step_{period}yr_pct"] = 100 * steps[period][runs.kind == "seam"]
            runs_out = seam_runs.drop(columns=["near", "kind"])
    return pd.DataFrame(tables), runs_out


def by_state(seam_runs):
    grouped = seam_runs.groupby("region")
    table = pd.DataFrame({
        "seam_runs": grouped.size(),
        "median_step_100yr_pct": grouped.step_100yr_pct.median(),
        "share_gev_side_higher_pct": grouped.step_100yr_pct.apply(lambda s: 100 * (s > 0).mean()),
        "median_gev_100yr_m_s": grouped.gev_100yr.median(),
        "median_pot_100yr_m_s": grouped.pot_100yr.median(),
    })
    return table.sort_values("seam_runs", ascending=False).reset_index()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--nc", type=Path, required=True,
                        help="the full-grid gev_return_periods.nc from step 12")
    args = parser.parse_args(argv)

    print(f"reading {args.nc} ...", flush=True)
    periods, lat, lon, method, estimate, lower, upper = read_full_grid(args.nc)
    if not set(SUMMARY_PERIODS) <= set(periods):
        raise SystemExit(f"expected return periods {SUMMARY_PERIODS}, found {periods}")
    summary, seam_runs = seam_check(periods, lat, lon, method, estimate, lower, upper)
    states = by_state(seam_runs)

    summary.to_csv(OUT / "method_seam_summary.csv", index=False, float_format="%.3f")
    states.to_csv(OUT / "method_seam_by_state.csv", index=False, float_format="%.3f")
    seam_runs.to_csv(OUT / "method_seam_runs.csv.gz", index=False, float_format="%.4f")

    pd.set_option("display.width", 220)
    pd.set_option("display.max_columns", 20)
    print("\nSteps across the line between methods (positive = GEV side higher):")
    print(summary.round(2).to_string(index=False))
    print("\n100-year step on U.S. land, by state:")
    print(states.round(2).to_string(index=False))
    print(f"\nwrote {OUT / 'method_seam_summary.csv'}, method_seam_by_state.csv, "
          "and method_seam_runs.csv.gz")


if __name__ == "__main__":
    main()
