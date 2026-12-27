#!/usr/bin/env python3
"""Save what Roman's WFI observed, one JSON file per UTC day, for the static site in site/.

    python update.py                                       # the last 7 UTC days, and days up to 30 back that lack L2 files
    python update.py --start 2026-12-26 --end 2026-12-26   # chosen days

The list comes from MAST's L1 rows (product_type UNCAL): some on-sky exposures never get an L2,
and MAST's CAOM service (astroquery.mast.Observations) runs days behind. No image data are read.
"""

import argparse
import datetime as dt
import io
import json
import re
import subprocess
import tempfile
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import requests
from astropy.io import fits
from PIL import Image

SITE = Path(__file__).resolve().parent / "site"
DATA = SITE / "data"
ROW_CAP = 5000
RECENT_DAYS = 7         # always rechecked: the slowest files seen reached MAST 44 h after the exposure
LOOKBACK_DAYS = 30      # rechecked while L2 files are missing: some programs had none after two weeks
FIELD_DEG = 2.5         # largest distance of an exposure from its field's center
LINK_DEG = 1.0          # exposures of a program this close together share a field, so a mosaic stays whole
TARGET_DEG = 2.0        # farthest a listed target may be from a field that takes its name
PROGRAM_PDF = "https://www.stsci.edu/roman/phase2-public/{}.pdf"
SEGMENTS = "https://www.stsci.edu/roman-program-info/segments/?program={}&download="
SKYVIEW = "https://skyview.gsfc.nasa.gov/current/cgi/runquery.pl"

# Saved column -> MAST column. One row per exposure (detector WFI01 stands for all 18).
COLUMNS = {
    "id": "fileSetName", "program": "program", "start": "exposure_start_time", "end": "exposure_end_time",
    "filter": "optical_element", "type": "exposure_type", "exptime": "exposure_time",
    "ra_v1": "ra_v1", "dec_v1": "dec_v1", "pa_v3": "pa_v3", "levels": "productLevel",
    "ma_table": "ma_table_name", "nresultants": "exposure_nresultants", "truncated": "exposure_truncated",
    "dither": "dither_primary_name", "subpixel_dither": "dither_subpixel_name",
    "visit_type": "visit_type", "aperture": "target_aperture", "parallel": "wfi_parallel",
    "guide_mode": "guide_mode", "quality": "engineering_quality", "filedate": "filedate",
}
PROGRAM_COLUMNS = {"title": "program_title", "pi": "investigator_name",
                   "category": "program_category", "subcategory": "program_subcategory"}
CORNERS = np.array(json.loads((SITE / "corners.json").read_text()))     # (18, 4, 2) deg around V1
CATALOG = json.loads((SITE / "catalog.json").read_text())
REGIONS = json.loads((SITE / "regions.json").read_text())
TAG_ARCMIN = 60         # galaxies at least this long are tags on the site, like the regions


# --- geometry (same as site/geometry.js) ---

# Rows: the Galactic x, y, and z axes in ICRS (the same as astropy's to 1e-7).
GALACTIC = np.array([[-0.0548755604, -0.8734370902, -0.4838350155], [0.4941094279, -0.4448296300, 0.7469822445],
                     [-0.8676661490, -0.1980763734, 0.4559837762]])


def unit(lon, lat):
    lon, lat = np.radians(lon), np.radians(lat)
    return np.stack([np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon), np.sin(lat)], -1)


def v1_axes(ra, dec, pa):
    """Rows: the V1, V2, and V3 axes on the sky; pa is the angle of V3, east of north."""
    a, d, p = np.radians([ra, dec, pa])
    north = np.array([-np.sin(d) * np.cos(a), -np.sin(d) * np.sin(a), np.cos(d)])
    east = np.array([-np.sin(a), np.cos(a), 0.0])
    v1, v3 = unit(ra, dec), np.cos(p) * north + np.sin(p) * east
    return np.array([v1, np.cross(v3, v1), v3])


def corners_on_sky(ra_v1, dec_v1, pa_v3):
    """Unit vectors (18, 4, 3) of the detector corners."""
    return unit(CORNERS[..., 0], CORNERS[..., 1]) @ v1_axes(ra_v1, dec_v1, pa_v3)


def lonlat(v):
    return float(np.degrees(np.arctan2(v[1], v[0])) % 360), float(np.degrees(np.arctan2(v[2], np.hypot(v[0], v[1]))))


def middle(vectors):
    mean = np.mean(vectors, axis=0)
    return mean / np.linalg.norm(mean)


def separation(a, b):
    """Degrees between unit vectors."""
    return np.degrees(2 * np.arcsin(np.clip(np.linalg.norm(a - b, axis=-1) / 2, 0, 1)))


def has_pointing(e):
    """(1, 1) is MAST's placeholder for a missing pointing."""
    return None not in (e["ra_v1"], e["dec_v1"], e["pa_v3"]) and (e["ra_v1"], e["dec_v1"]) != (1, 1)


def objects_on_detectors(ra_v1, dec_v1, pa_v3):
    """Names of the catalog objects with any part on a detector (the same rule as touches() in site/geometry.js)."""
    corners = corners_on_sky(ra_v1, dec_v1, pa_v3)
    center = middle(corners.reshape(-1, 3))
    radius = np.array([o[6] for o in CATALOG]) / 120
    places = unit(np.array([o[4] for o in CATALOG]), np.array([o[5] for o in CATALOG]))
    near = np.flatnonzero(separation(places, center) <= separation(corners, center).max() + radius)
    ra, dec = np.radians(lonlat(center))
    east = np.array([-np.sin(ra), np.cos(ra), 0])
    axes = np.stack([east, np.cross(center, east)], -1)
    plane = lambda v: np.degrees(v @ axes / (v @ center)[..., None])
    major, minor, pa = np.array([CATALOG[i][6:9] for i in near]).reshape(-1, 3).T
    sin, cos = np.sin(np.radians(pa)), np.cos(np.radians(pa))
    # Corners from each object's center, turned and stretched so that its ellipse becomes a circle: (objects, 18, 4, 2).
    stretch = np.divide(major, minor, out=np.ones(len(near)), where=minor > 0)
    turned = np.stack([np.stack([cos * stretch, -sin * stretch], -1), np.stack([sin, cos], -1)], -1)
    a = np.einsum("dcx,oxy->odcy", plane(corners), turned) - np.einsum("ox,oxy->oy", plane(places[near]), turned)[:, None, None]
    b = np.roll(a, -1, axis=2)
    along = np.clip(-(a * (b - a)).sum(-1) / ((b - a) ** 2).sum(-1), 0, 1)
    distance = np.linalg.norm(a + along[..., None] * (b - a), axis=-1).min((1, 2))
    turn = a[..., 0] * b[..., 1] - a[..., 1] * b[..., 0]
    inside = ((turn > 0).all(-1) | (turn < 0).all(-1)).any(-1)      # detectors are convex
    return [CATALOG[i][0] for i in near[inside | (distance <= radius[near])]]


def regions_on_detectors(ra_v1, dec_v1, pa_v3):
    """Names of the regions in regions.json that hold any of 12 points along the edge of a detector (every 0.04 deg)."""
    corners = corners_on_sky(ra_v1, dec_v1, pa_v3)
    points = np.concatenate([corners + t * (np.roll(corners, -1, axis=1) - corners) for t in (0, 1 / 3, 2 / 3)]).reshape(-1, 3)
    points /= np.linalg.norm(points, axis=-1, keepdims=True)
    found = []
    for region in REGIONS:
        if "circle" in region:
            ra, dec, radius = region["circle"]
            held = separation(points, unit(ra, dec)) <= radius
        elif "galactic" in region:
            x, y, z = GALACTIC @ points.T
            l, b = np.degrees(np.arctan2(y, x)), np.degrees(np.arcsin(z))
            held = (abs(l) <= region["galactic"][0]) & (abs(b) <= region["galactic"][1])
        else:       # a convex polygon: on the same side of every edge as its middle
            vertices = np.array([unit(*v) for v in region["polygon"]])
            edges = np.cross(vertices, np.roll(vertices, -1, axis=0))
            held = ((points @ edges.T) * (edges @ middle(vertices)) >= 0).all(-1)
        if held.any():
            found.append(region["name"])
    return found


# --- MAST ---

def plain(value):
    """A table cell as a JSON value; MAST's empty markers become None."""
    if np.ma.is_masked(value) or str(value).strip() in ("", "--", "None", "nan"):
        return None
    if isinstance(value, np.bool_):
        return bool(value)
    if isinstance(value, np.integer):
        return int(value)
    if isinstance(value, np.floating):
        return round(float(value), 6)
    text = str(value).strip()
    return text[:19] if re.match(r"\d{4}-\d\d-\d\dT", text) else text


def query_day(day):
    """All WFI exposures that started on a UTC day, as an astropy table."""
    from astroquery.mast import MastMissions
    for attempt in range(3):
        try:
            # Only these three criteria: MAST rejects some longer combinations.
            table = MastMissions(mission="roman_wfi").query_criteria(
                detector="WFI01", product_type="UNCAL",
                exposure_start_time=f"{day}T00:00:00..{day}T23:59:59.999",
                select_cols=[*COLUMNS.values(), *PROGRAM_COLUMNS.values()], limit=ROW_CAP)
            break
        except Exception as error:      # astroquery raises many types; the last one stops the run
            if attempt == 2:
                raise
            print(f"{day}: {type(error).__name__}, trying again")
            time.sleep(20 * (attempt + 1))
    check_cap(day, len(table))
    return table


def check_cap(day, rows):
    if rows >= ROW_CAP:
        raise RuntimeError(f"{day}: MAST returned its maximum of {ROW_CAP} rows, so the day is incomplete")


def on_sky(exposure):
    return not re.search("DARK|FLAT", f"{exposure['type']} {exposure['filter']}")


def merge(old, new):
    """Exposures of a day by ID: MAST's latest values win, nothing recorded is dropped, fields and targets stay."""
    merged = {e["id"]: e for e in old}
    for e in new:
        known = merged.get(e["id"], {})
        merged[e["id"]] = {**e, "field": known.get("field"), "target": known.get("target")}
    return sorted(merged.values(), key=lambda e: (e["start"], e["id"]))


# --- programs, fields, and sky images ---

def parse_targets(text):
    """[[name, ra, dec], ...] from the text of a public program PDF."""
    found = re.findall(r"\(\d+\)[ \t]+(\S[^\n]*?)[ \t]{2,}RA:[ \d.]+\(([\d.]+)d\)[^\n]*\n(?:[^\n]*\n)??"
                       r"[^\n]*?Dec:[-+ \d.]+\(([-+\d.]+)d\)", text)
    return [[name, float(ra), float(dec)] for name, ra, dec in found]


def program_targets(program):
    """Targets listed in the program's PDF, or None if it cannot be read now."""
    try:
        reply = requests.get(PROGRAM_PDF.format(program), timeout=60)
        reply.raise_for_status()
        with tempfile.NamedTemporaryFile(suffix=".pdf") as pdf:
            pdf.write(reply.content)
            pdf.flush()
            text = subprocess.run(["pdftotext", "-layout", pdf.name, "-"], check=True, capture_output=True, text=True).stdout
        return parse_targets(text)
    except (requests.RequestException, subprocess.CalledProcessError) as error:
        print(f"program {program}: no target list ({error})")
        return None


def parse_segments(xml):
    """{plan, pass, and segment digits of the visit ID: target} from STScI's segment status report."""
    return {f"{int(s.get('execution_plan')):02d}{int(s.get('pass')):03d}{int(s.get('segment')):03d}":
            ", ".join(dict.fromkeys(t.text for t in s.findall("target") if t.text)) or None for s in ET.fromstring(xml).iter("segment")}


def segment_targets(program):
    """The target of each segment, or {} if STScI does not answer now (it is slow for some programs)."""
    try:
        reply = requests.get(SEGMENTS.format(program), timeout=90)
        reply.raise_for_status()
        return parse_segments(reply.content)
    except (requests.RequestException, ET.ParseError) as error:
        print(f"program {program}: no segment targets ({type(error).__name__})")
        return {}


def assign_fields(exposures, fields):
    """Give each new exposure a field of its program, adding or widening fields. Returns the field IDs used."""
    pointed = []
    for e in exposures:
        if not has_pointing(e):
            continue
        corners = corners_on_sky(e["ra_v1"], e["dec_v1"], e["pa_v3"]).reshape(-1, 3)
        pointed.append((e, corners, middle(corners)))
    used = set()
    for e, corners, center in pointed:
        if not e["field"]:
            near = [(separation(unit(f["ra"], f["dec"]), center), k) for k, f in fields.items()
                    if f["program"] == e["program"] and separation(unit(f["ra"], f["dec"]), center) <= min(FIELD_DEG, f["size"] / 2 + LINK_DEG / 2)]
            if near:
                e["field"] = min(near)[1]
            else:
                # A new field takes the chain of new exposures around this one, so a mosaic stays whole.
                new = [(o, c) for o, _, c in pointed if o["program"] == e["program"] and not o["field"]]
                centers = np.array([c for _, c in new])
                linked, count = separation(centers, center) <= LINK_DEG, 0
                while linked.sum() > count:
                    count = linked.sum()
                    linked = np.array([(separation(centers[linked], c) <= LINK_DEG).any() for c in centers])
                around = middle(centers[linked])
                if separation(around, center) > FIELD_DEG:
                    around = center
                ra, dec = (round(x, 4) for x in lonlat(around))
                key = f"{e['program']}_{ra:.2f}{dec:+.2f}"
                fields[key] = {"program": e["program"], "ra": ra, "dec": dec, "size": 0, "image": None}
                e["field"] = key
                for (o, c), member in zip(new, linked):
                    if member and separation(around, c) <= FIELD_DEG:
                        o["field"] = key
        f = fields[e["field"]]
        reach = separation(unit(f["ra"], f["dec"]), corners).max()
        f["size"] = max(f["size"], float(np.ceil(4 * (reach + 0.05)) / 2))      # full width, in steps of 0.5 deg
        used.add(e["field"])
    return used


def name_field(field, targets):
    """Nearest listed target within TARGET_DEG as field["target"] and its distance in field["target_deg"]."""
    here = unit(field["ra"], field["dec"])
    near = min(((float(separation(unit(ra, dec), here)), name) for name, ra, dec in targets or []), default=(np.inf, None))
    field["target"], field["target_deg"] = (near[1], round(near[0], 2)) if near[0] <= TARGET_DEG else (None, None)


def sky_image(key, field):
    """Save a DSS2 Red image of the field (north up, east left, TAN); on failure, the next run tries again."""
    name = f"{key}_{field['size']}.jpg"
    if field["image"] == name:
        return
    pixels = round(min(900, 450 * field["size"]))
    try:
        reply = requests.get(SKYVIEW, timeout=120, params={
            "Survey": "DSS2 Red", "Position": f"{field['ra']},{field['dec']}", "Size": f"{field['size']},{field['size']}",
            "Pixels": f"{pixels},{pixels}", "Projection": "Tan", "Coordinates": "J2000", "Return": "FITS"})
        reply.raise_for_status()
        pixels = fits.getdata(io.BytesIO(reply.content))[::-1]      # first FITS row is the bottom one
    except (requests.RequestException, OSError) as error:
        print(f"field {key}: no sky image ({error})")
        return
    # SkyView's own JPEGs are nearly flat gray on wide fields, so stretch the pixels here.
    low, high = np.nanpercentile(pixels, [5, 99.7])
    scaled = np.arcsinh(5 * np.clip(np.nan_to_num((pixels - low) / max(high - low, 1e-9)), 0, 1)) / np.arcsinh(5)
    Image.fromarray((255 * scaled).astype("uint8")).save(DATA / "sky" / name, quality=80)
    if field["image"]:
        (DATA / "sky" / field["image"]).unlink(missing_ok=True)
    field.update(image=name, image_size=field["size"])


# --- files ---

def load(name, default):
    path = DATA / name
    return json.loads(path.read_text()) if path.exists() else default


def save(name, value):
    (DATA / name).write_text(json.dumps(value, indent=1, ensure_ascii=False) + "\n")


def load_day(day):
    saved = load(f"{day}.json", {"columns": [], "rows": []})
    return [dict(zip(saved["columns"], row)) for row in saved["rows"]]


def save_day(day, exposures):
    """Column names once, then one exposure per line: small files and readable diffs."""
    columns = [*COLUMNS, "field", "target"]
    rows = ",\n".join(json.dumps([e.get(c) for c in columns], separators=(",", ":")) for e in exposures)
    (DATA / f"{day}.json").write_text(f'{{"date":"{day}","columns":{json.dumps(columns)},"rows":[\n{rows}\n]}}\n')


def now():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def write_objects(results, fields):
    """objects.json: {day: {program: catalog objects and regions on the detectors}}, for the site's search. Also adds
    the regions and large galaxies to each field's tags."""
    large = {o[0] for o in CATALOG if o[3] in ("G", "LV") and o[6] >= TAG_ARCMIN}
    objects = load("objects.json", {})
    for day, exposures in results.items():
        found = {}
        for program, field, *pointing in {(e["program"], e["field"], e["ra_v1"], e["dec_v1"], e["pa_v3"]) for e in exposures if has_pointing(e)}:
            objects_here, regions = objects_on_detectors(*pointing), regions_on_detectors(*pointing)
            found.setdefault(program, set()).update(objects_here, regions)
            fields[field]["tags"] = sorted({*fields[field].get("tags", []), *regions, *large.intersection(objects_here)})
        objects[day] = {program: sorted(names) for program, names in sorted(found.items()) if names}
    save("objects.json", {day: programs for day, programs in sorted(objects.items()) if programs})


def retag():
    """Work out every day's objects and tags again, after a change to catalog.json or regions.json."""
    fields = load("fields.json", {})
    for field in fields.values():
        field["tags"] = []
    write_objects({path.stem: load_day(path.stem) for path in sorted(DATA.glob("????-??-??.json"))}, fields)
    save("fields.json", fields)


def write_pointings():
    """pointings.json, for the all-sky map: [program, field, ra_v1, dec_v1, pa_v3, exposures, first day, last day], with a
    program's pointings within about 4 arcsec and 0.1 deg of roll counted as one."""
    found = {}
    for path in sorted(DATA.glob("????-??-??.json")):
        for e in filter(has_pointing, load_day(path.stem)):
            key = e["program"], round(e["ra_v1"] * np.cos(np.radians(e["dec_v1"])), 3), round(e["dec_v1"], 3), round(e["pa_v3"], 1)
            row = found.setdefault(key, [e["program"], e["field"], round(e["ra_v1"], 4), round(e["dec_v1"], 4), round(e["pa_v3"], 2), 0, path.stem, path.stem])
            row[5] += 1
            row[7] = path.stem
    (DATA / "pointings.json").write_text("[\n" + ",\n".join(json.dumps(row, separators=(",", ":")) for row in found.values()) + "\n]\n")


def write_index(current_through, checked):
    """List every day ever checked, with the time of its last check and its exposures and exposure seconds per program (none: {})."""
    previous = load("index.json", {"current_through": "", "days": []})
    checked = {**{d["date"]: d.get("checked") for d in previous["days"]}, **checked}
    days = []
    for day in sorted(checked):
        counts, seconds = {}, {}
        for e in load_day(day):
            counts[e["program"]] = counts.get(e["program"], 0) + 1
            seconds[e["program"]] = round(seconds.get(e["program"], 0) + (e["exptime"] or 0), 1)
        days.append({"date": day, "checked": checked[day], "programs": counts, "seconds": seconds})
    save("index.json", {"updated": now(), "current_through": max(previous["current_through"], current_through), "days": days})


def update(days):
    (DATA / "sky").mkdir(parents=True, exist_ok=True)
    programs, fields = load("programs.json", {}), load("fields.json", {})
    current_through, seen, used, results, checked = "", set(), set(), {}, {}
    for day in days:
        table = query_day(day)
        checked[day] = now()
        new = []
        for row in table:
            e = {name: plain(row[column]) for name, column in COLUMNS.items()}
            current_through = max(current_through, e["end"] or "")
            if not on_sky(e):
                continue
            e["id"] = re.match(r"r(\d{19}_\d{4})_wfi", e["id"])[1]
            e["program"] = str(e["program"])
            new.append(e)
            programs.setdefault(e["program"], {"targets": None}).update({k: plain(row[c]) for k, c in PROGRAM_COLUMNS.items()})
        exposures = merge(load_day(day), new)
        used |= assign_fields(exposures, fields)
        seen |= {e["program"] for e in exposures}
        results[day] = exposures
        print(f"{day}: {len(table)} exposures on MAST, {len(exposures)} on the sky")
    with ThreadPoolExecutor(3) as pool:
        for program, targets in zip(sorted(seen), pool.map(program_targets, sorted(seen))):     # programs get revised
            if targets is not None:
                programs[program]["targets"] = targets
        # Exact targets; where STScI does not answer, the site shows the nearest listed target instead.
        segments = dict(zip(sorted(seen), pool.map(segment_targets, sorted(seen))))
        for e in (e for exposures in results.values() for e in exposures):
            e["target"] = segments[e["program"]].get(e["id"][5:13]) or e.get("target")
        for key in used:
            name_field(fields[key], programs[fields[key]["program"]]["targets"])
        list(pool.map(lambda key: sky_image(key, fields[key]), sorted(used)))
    for day, exposures in results.items():
        if exposures:
            save_day(day, exposures)
    save("programs.json", programs)
    write_objects(results, fields)
    save("fields.json", fields)
    write_pointings()
    write_index(current_through, checked)


def due_days(today):
    """The last RECENT_DAYS days, and those of the last LOOKBACK_DAYS never checked or with exposures that lack L2 files."""
    checked = {d["date"] for d in load("index.json", {"days": []})["days"]}
    days = [str(today - dt.timedelta(i)) for i in reversed(range(LOOKBACK_DAYS))]
    return [day for day in days if day in days[-RECENT_DAYS:] or day not in checked
            or any("2" not in (e["levels"] or "") for e in load_day(day))]


def main():
    today = dt.datetime.now(dt.timezone.utc).date()
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--start", type=dt.date.fromisoformat)
    parser.add_argument("--end", type=dt.date.fromisoformat)
    args = parser.parse_args()
    if not args.start:
        if args.end:
            parser.error("--end needs --start")
        return update(due_days(today))
    args.end = args.end or today
    if args.start > args.end:
        parser.error("--start is after --end")
    update([str(args.start + dt.timedelta(i)) for i in range((args.end - args.start).days + 1)])


if __name__ == "__main__":
    main()
