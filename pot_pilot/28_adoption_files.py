"""Step 14. The full-grid return levels as CADENCE's files, with flags and notes (decision 5).

Takes the step 12 gev_return_periods.nc and writes the version CADENCE adopts:
  - water: 1 where the cell centre is over water (ocean or a lake). The values stay. Over the
    open ocean the flat GEV gives levels no real wind reaches (decision 1), and CADENCE only
    uses land cells.
  - shape_beyond_tested: 1 where the tail shape is above 0.36, the heaviest hurricane tail the
    step 9 simulations tested, so the cell's interval is outside anything checked. Step 13
    found about 2,400 such cells on U.S. land, mostly near the Gulf coast.
  - a note on the step in the intervals where the method switches (step 13).

The return levels themselves are unchanged. The CSV has the same columns as step 12's (script
40's, plus method, hurricane flag and convergence), with water and shape_beyond_tested added,
so CADENCE's precompute reads it as it is.

    python 28_adoption_files.py --nc C:\\Users\\mtsiv\\CADENCE\\full_grid\\gev_return_periods.nc

Reads:
    the step 12 gev_return_periods.nc
    output/full_grid_tail_cells.csv.gz   the shape of every hurricane cell and of every other
                                         cell above 0.3, from output/export_tail_cells.py
    natural_earth/
Writes (in an "adopted" folder next to the input .nc, or --out):
    gev_return_periods.nc    the step 12 file with the two flags and the notes
    gev_return_periods.csv   the same, in script 40's CSV layout
"""
import argparse
import shutil
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

from landmask import is_land
from paths import GUST_FACTOR, OUT, require

TAIL_CELLS = OUT / "full_grid_tail_cells.csv.gz"
SHAPE_TESTED = 0.36
# The tail export keeps every cell with a shape above this, so the flag is complete above it.
EXPORT_SHAPE_FLOOR = 0.3

WATER_NOTE = ("water = 1 where the cell centre is over water (Natural Earth 10m land minus "
              "lakes). Values are kept, but over the open ocean the flat GEV gives return levels "
              "no real wind reaches. CADENCE uses land cells only.")
SHAPE_NOTE = (f"shape_beyond_tested = 1 where the posterior median tail shape is above "
              f"{SHAPE_TESTED}, the heaviest hurricane tail the simulation checks tested, so the "
              "cell's interval is outside anything checked.")
INTERVAL_NOTE = ("Interval widths change where the method changes: at the line between GEV "
                 "(hurricane) and POT cells, a GEV cell's 95% interval is about 2 times as wide "
                 "as its POT neighbour's at 100 years and 2.5 times at 500 years. The return "
                 "levels step by about 2% at 100 years, close to the usual difference between "
                 "neighbouring cells.")
ESTIMATE_NOTE = ("Estimates are posterior medians. Intervals are 95% Bayesian credible "
                 "intervals, not delta-method confidence intervals.")


def shape_flag(shape_cells, ny, nx):
    """shape_beyond_tested on the grid, from the tail export's rows and columns."""
    flag = np.zeros((ny, nx), np.int8)
    beyond = shape_cells[shape_cells.xi_median > SHAPE_TESTED]
    flag[beyond.row.to_numpy(int), beyond.col.to_numpy(int)] = 1
    return flag


def water_flag(lat, lon):
    return (~is_land(lat, lon)).astype(np.int8)


def add_to_netcdf(path, water, beyond):
    import netCDF4 as nc
    warnings.filterwarnings("ignore", message="Setting the shape", category=DeprecationWarning)
    with nc.Dataset(path, "a") as ds:
        space = ("south_north", "west_east")
        for name, values, description in [
            ("water", water, "1 if the cell centre is over water (ocean or lake)"),
            ("shape_beyond_tested", beyond,
             f"1 if the tail shape is above {SHAPE_TESTED}, beyond the tested range"),
        ]:
            variable = ds.createVariable(name, "i1", space, zlib=True, complevel=4)
            variable.long_name, variable.coordinates = description, "lat lon"
            variable[:] = values
        ds.water_note = WATER_NOTE
        ds.shape_note = SHAPE_NOTE
        ds.interval_note = INTERVAL_NOTE
        ds.estimate_note = ESTIMATE_NOTE
        ds.adopted_for_cadence = pd.Timestamp.now().date().isoformat()


def csv_table(path):
    """Script 40's CSV columns, plus method, hurricane flag, convergence, and the two flags,
    read back from the finished .nc."""
    import netCDF4 as nc
    with nc.Dataset(path) as ds:
        periods = [int(p) for p in ds["return_period"][:]]
        lat = np.asarray(ds["lat"][:])
        rows, cols = np.meshgrid(np.arange(lat.shape[0]), np.arange(lat.shape[1]), indexing="ij")
        table = {"lat_idx": rows.ravel(), "lon_idx": cols.ravel(), "latitude": lat.ravel(),
                 "longitude": np.asarray(ds["lon"][:]).ravel()}
        estimate = np.ma.filled(ds["wind_speed_native"][:], np.nan)
        lower = np.ma.filled(ds["wind_speed_native_lower_ci"][:], np.nan)
        upper = np.ma.filled(ds["wind_speed_native_upper_ci"][:], np.nan)
        for j, period in enumerate(periods):
            for values, suffix in [(estimate, ""), (lower, "_lower"), (upper, "_upper")]:
                table[f"rp_{period}{suffix}"] = values[j].ravel().astype(np.float32)
            for values, suffix in [(estimate, ""), (lower, "_lower"), (upper, "_upper")]:
                table[f"rp_{period}_3sec_gust{suffix}"] = (
                    values[j].ravel().astype(np.float64) * GUST_FACTOR).astype(np.float32)
        table["gust_conversion_factor"] = GUST_FACTOR
        for name in ("converged", "method", "hurricane_cell", "water", "shape_beyond_tested"):
            table[name] = np.asarray(ds[name][:]).ravel().astype(int)
    return pd.DataFrame(table)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--nc", type=Path, required=True, help="the step 12 gev_return_periods.nc")
    parser.add_argument("--out", type=Path, help="folder for the adopted files")
    args = parser.parse_args(argv)
    require(args.nc, TAIL_CELLS)
    out = args.out or args.nc.parent / "adopted"
    if out.resolve() == args.nc.parent.resolve():
        raise SystemExit("--out must be a different folder from the input file")
    out.mkdir(parents=True, exist_ok=True)

    import netCDF4 as nc
    with nc.Dataset(args.nc) as ds:
        if "water" in ds.variables:
            raise SystemExit(f"{args.nc} already has the flags. Use the step 12 file.")
        lat = np.asarray(ds["lat"][:], float)
        lon = np.asarray(ds["lon"][:], float)
        method = np.asarray(ds["method"][:])
    ny, nx = lat.shape

    print("marking land and water for every cell ...", flush=True)
    water = water_flag(lat, lon)
    print("reading the tail shapes ...", flush=True)
    shapes = pd.read_csv(TAIL_CELLS, usecols=["row", "col", "xi_median"])
    beyond = shape_flag(shapes, ny, nx)

    nc_out = out / "gev_return_periods.nc"
    shutil.copyfile(args.nc, nc_out)
    add_to_netcdf(nc_out, water, beyond)
    print(f"wrote {nc_out}", flush=True)

    print("writing the CSV ...", flush=True)
    table = csv_table(nc_out)
    csv_out = out / "gev_return_periods.csv"
    table.to_csv(csv_out, index=False, float_format="%.4f")
    print(f"wrote {csv_out}")

    land = water == 0
    print(f"\n{ny * nx:,} cells: {int(land.sum()):,} land, {int((~land).sum()):,} water")
    print(f"shape beyond the tested range: {int(beyond.sum()):,} cells, "
          f"{int((beyond.astype(bool) & land).sum()):,} on land")
    for value, label in [(0, "POT"), (1, "GEV (hurricane cells)")]:
        cells = method == value
        print(f"  {label}: {int((beyond.astype(bool) & cells & land).sum()):,} on land")


if __name__ == "__main__":
    main()
