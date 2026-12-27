"""One-time files: site/corners.json, site/catalog.json, and the footprints in tests/footprints.json.

corners.json: detector corners around V1, in degrees, from MAST's own outlines (s_region) of one exposure.
catalog.json: Messier, NGC, and IC objects and the LMC from OpenNGC (CC-BY-SA-4.0, github.com/mattiaverga/OpenNGC), as
    [name, other name, common names, type, RA, Dec, major axis (arcmin), minor axis, position angle (deg east of north)].
    Nearby galaxies are from the Local Volume Database (Pace 2025, OJAp 8, 142; CC0, github.com/apace7/local_volume_database):
    those that OpenNGC lacks have type "LV", and all with a known half-light radius reach out to RADII times it.

For a new release of that database, rebuild only the catalog and every day's tags: python scripts/make_static.py v1.1.3
(then update the version in the site's footer and the README).
"""
import csv
import io
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import requests

LVD = "https://github.com/apace7/local_volume_database/releases/download/{}/comb_all.csv"
LVD_RELEASE = "v1.1.3"
RADII = 2.25        # 2 misses a third of Roman's SMC exposures; from 2.5 the Sagittarius dwarf covers the bulge
CLOUDS = {"ESO056-115": "LMC", "NGC0292": "SMC"}
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import update      # noqa: E402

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
            messier = f"M {int(row['M'])}" if row["M"] else CLOUDS.get(row["Name"])
            if not row["RA"] or row["Type"] in ("NonEx", "Dup") or (not messier and (name != "NGC.csv" or row["Type"] in ("*", "**"))):
                continue
            label = re.sub(r"^(NGC|IC)0*", r"\1 ", row["Name"])
            major = float(row["MajAx"] or 0)
            shape = [float(row["MinAx"]), float(row["PosAng"])] if row["MinAx"] and row["PosAng"] else [major, 0]      # else a circle
            objects.append([messier or label, label if messier else None, row["Common names"] or None, row["Type"],
                            round(sexagesimal(row["RA"]) * 15, 4), round(sexagesimal(row["Dec"]), 4), major, *shape])
    return objects


def add_nearby_galaxies(objects, release):
    reply = requests.get(LVD.format(release), timeout=60)
    reply.raise_for_status()
    compact = lambda name: name.lower().replace(" ", "")
    known = {}
    for o in objects:
        for name in [o[0], o[1] or "", *(o[2] or "").split(",")]:
            known.setdefault(compact(name), o)
    galaxies = [o for o in objects if o[3].startswith("G") and o[3] != "GCl"]
    places = update.unit(np.array([o[4] for o in galaxies]), np.array([o[5] for o in galaxies]))
    for row in csv.DictReader(io.StringIO(reply.text)):
        if not row["table"].startswith("dwarf") or row["confirmed_real"] != "1" or row["confirmed_galaxy"] != "1":
            continue
        ra, dec, name = round(float(row["ra"]), 4), round(float(row["dec"]), 4), row["name"]
        o = known.get(compact(name))
        if not o:
            distance = update.separation(places, update.unit(ra, dec)) * 60
            if distance.min() < 0.5:        # the same galaxy under another name
                o = galaxies[distance.argmin()]
                o[2] = ",".join(filter(None, [o[2], name]))
            else:
                o = [name, None, None, "LV", ra, dec, 0, 0, 0]
                objects.append(o)
        if row["rhalf"]:
            major = 2 * RADII * float(row["rhalf"])
            shape = [major * (1 - float(row["ellipticity"])), float(row["position_angle"]) % 180] if row["ellipticity"] and row["position_angle"] else [major, 0]
            o[4:] = [ra, dec, *(round(x, 2) for x in (major, *shape))]


def write_catalog(release):
    rows = catalog()
    add_nearby_galaxies(rows, release)
    (ROOT / "site/catalog.json").write_text("[\n" + ",\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n]\n")
    print(len(rows), "objects,", sum(r[0].startswith("M ") for r in rows), "Messier,", sum(r[3] == "LV" for r in rows), "added from the Local Volume Database")


if __name__ == "__main__":
    if len(sys.argv) > 1:
        write_catalog(sys.argv[1])
        update.CATALOG = json.loads((ROOT / "site/catalog.json").read_text())
        update.retag()
        sys.exit()
    with ThreadPoolExecutor(3) as pool:
        reference, *tests = pool.map(footprint, [CORNER_EXPOSURE, *TEST_EXPOSURES])
    (ROOT / "site/corners.json").write_text(json.dumps(corners(reference)) + "\n")
    (ROOT / "tests/footprints.json").write_text(json.dumps(tests) + "\n")
    write_catalog(LVD_RELEASE)
