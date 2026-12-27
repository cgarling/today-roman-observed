"""One-time files: site/corners.json, site/catalog.json, and the footprints in tests/footprints.json.

corners.json: detector corners around V1, in degrees, from MAST's own outlines (s_region) of one exposure.
catalog.json: Messier, NGC, and IC objects from OpenNGC (CC-BY-SA-4.0, github.com/mattiaverga/OpenNGC).
"""
import csv
import io
import json
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import requests

ROOT = Path(__file__).resolve().parents[1]
CORNER_EXPOSURE = "r0140001075001002007_0001"
TEST_EXPOSURES = ["r0109801024001001001_0068", "r0108414003001001008_0002"]


def footprint(exposure):
    from astroquery.mast import MastMissions
    rows = MastMissions(mission="roman_wfi").query_criteria(
        fileSetName=exposure + "_wfi*", select_cols=["fileSetName", "detector", "ra_v1", "dec_v1", "pa_v3", "s_region"])
    polygons = {int(str(r["detector"])[-2:]): np.array(str(r["s_region"]).split()[2:], float).reshape(4, 2).tolist() for r in rows}
    assert sorted(polygons) == list(range(1, 19)), f"{exposure}: detectors {sorted(polygons)}"
    return {"id": exposure, "v1": [float(rows[0][c]) for c in ("ra_v1", "dec_v1", "pa_v3")],
            "polygons": [polygons[i] for i in range(1, 19)]}


def corners(reference):
    a, d, p = np.radians(reference["v1"])
    north = np.array([-np.sin(d) * np.cos(a), -np.sin(d) * np.sin(a), np.cos(d)])
    east = np.array([-np.sin(a), np.cos(a), 0])
    v1 = np.array([np.cos(d) * np.cos(a), np.cos(d) * np.sin(a), np.sin(d)])
    v3 = np.cos(p) * north + np.sin(p) * east
    lon, lat = np.radians(np.moveaxis(np.array(reference["polygons"]), -1, 0))
    sky = np.stack([np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon), np.sin(lat)], -1)
    x, y, z = np.moveaxis(sky @ np.array([v1, np.cross(v3, v1), v3]).T, -1, 0)
    return np.degrees(np.stack([np.arctan2(y, x), np.arctan2(z, np.hypot(x, y))], -1)).round(6).tolist()


def sexagesimal(text):
    value = sum(float(part) / 60**i for i, part in enumerate(text.lstrip("+-").split(":")))
    return -value if text.startswith("-") else value


def catalog():
    objects = []
    for name in ("NGC.csv", "addendum.csv"):
        text = requests.get(f"https://raw.githubusercontent.com/mattiaverga/OpenNGC/master/database_files/{name}", timeout=60).text
        for row in csv.DictReader(io.StringIO(text), delimiter=";"):
            messier = f"M {int(row['M'])}" if row["M"] else None
            if not row["RA"] or row["Type"] in ("NonEx", "Dup") or (not messier and (name != "NGC.csv" or row["Type"] in ("*", "**"))):
                continue
            label = re.sub(r"^(NGC|IC)0*", r"\1 ", row["Name"])
            objects.append([messier or label, label if messier else None, row["Common names"] or None, row["Type"],
                            round(sexagesimal(row["RA"]) * 15, 4), round(sexagesimal(row["Dec"]), 4), float(row["MajAx"] or 0)])
    return objects


if __name__ == "__main__":
    with ThreadPoolExecutor(3) as pool:
        reference, *tests = pool.map(footprint, [CORNER_EXPOSURE, *TEST_EXPOSURES])
    (ROOT / "site/corners.json").write_text(json.dumps(corners(reference)) + "\n")
    (ROOT / "tests/footprints.json").write_text(json.dumps(tests) + "\n")
    rows = catalog()
    (ROOT / "site/catalog.json").write_text("[\n" + ",\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n]\n")
    print(len(rows), "objects,", sum(r[0].startswith("M ") for r in rows), "Messier")
