import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import update


def exposure(i, **values):
    return {"id": f"{i:019d}_0001", "program": "1", "start": f"2026-12-26T00:00:{i:02d}", "levels": "1", "exptime": 60.5,
            "ra_v1": 10.0, "dec_v1": 0.0, "pa_v3": 30.0, **values}


class TestUpdate(unittest.TestCase):
    def test_footprint_matches_mast(self):
        for saved in json.loads((ROOT / "tests/footprints.json").read_text()):
            polygons = np.array(saved["polygons"])
            error = update.separation(update.corners_on_sky(*saved["v1"]), update.unit(polygons[..., 0], polygons[..., 1]))
            self.assertLess(error.max() * 3600, 1, saved["id"])

    def test_merge_adds_late_rows_refreshes_l2_and_drops_nothing(self):
        old = [exposure(1, field="a"), exposure(2, field="a", target="M 13")]
        merged = update.merge(old, [exposure(2, levels="1, 2, 4"), exposure(0)])
        self.assertEqual([e["id"][18] for e in merged], ["0", "1", "2"])
        self.assertEqual((merged[2]["levels"], merged[2]["field"], merged[2]["target"], merged[0]["field"]), ("1, 2, 4", "a", "M 13", None))

    def test_objects_on_detectors(self):
        # V1 on M 31: its center is off the detectors, which lie well inside its outline.
        self.assertIn("M 31", update.objects_on_detectors(10.6848, 41.2691, 0))
        self.assertNotIn("M 31", update.objects_on_detectors(10.6848, 45.0, 0))
        # The WFI, about 0.5 deg from V1, 1.2 deg from the center of M 31: along its major axis (PA 35), then across it.
        for pa, expected in ((35, True), (125, False)):
            wfi = update.lonlat(update.middle(update.corners_on_sky(10.6848, 41.2691, 0).reshape(-1, 3)))
            ra = 10.6848 + 1.2 * np.sin(np.radians(pa)) / np.cos(np.radians(41.2691)) - (wfi[0] - 10.6848)
            dec = 41.2691 + 1.2 * np.cos(np.radians(pa)) - (wfi[1] - 41.2691)
            self.assertEqual("M 31" in update.objects_on_detectors(ra, dec, 0), expected)
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(update, "DATA", Path(folder)):
            on = exposure(0, ra_v1=10.6848, dec_v1=41.2691, field="a")
            fields = {"a": {}}
            update.write_objects({"2026-12-25": [on, exposure(1, program="2", ra_v1=1, dec_v1=1)], "2026-12-26": [on]}, fields)
            update.write_objects({"2026-12-26": []}, fields)
            objects = update.load("objects.json", None)
        self.assertEqual((list(objects), list(objects["2026-12-25"])), (["2026-12-25"], ["1"]))
        self.assertEqual(fields["a"]["tags"], ["M 31"])

    def test_regions_and_nearby_galaxies(self):
        def seen(ra, dec):
            """What the WFI sees when centered there."""
            for v1 in [(ra, dec)] + [None] * 4:
                v1 = v1 or (guess[0] + (ra - wfi[0] + 180) % 360 - 180, guess[1] + dec - wfi[1])
                guess, wfi = v1, update.lonlat(update.middle(update.corners_on_sky(*v1, 0).reshape(-1, 3)))
            return update.regions_on_detectors(*v1, 0) + update.objects_on_detectors(*v1, 0)
        # The WFI reaches 0.45 deg from its center, so "outside" is at least 0.6 deg beyond the edge.
        for name, inside, outside in [
                ("Galactic bulge", (266.4, -29.0), (283.8, -2.0)), ("Galactic plane", (283.8, -2.0), (269.7, 66.0)), ("COSMOS", (150.1, 3.7), (150.1, 4.6)),
                ("XMM-LSS", (34.2, -4.8), (33.3, -4.8)), ("ELAIS-N1", (242.5, 56.4), (242.5, 57.4)), ("Euclid Deep Field North", (269.7, 63.7), (269.7, 62.8)),
                ("Euclid Deep Field Fornax", (52.9, -26.5), (52.9, -25.6)), ("Euclid Deep Field South", (58.0, -50.5), (58.0, -46.0)),
                ("Kepler field", (290.7, 37.0), (290.7, 35.8)), ("SMC", (14.0, -70.4), (14.0, -68.9)), ("LMC", (80.3, -69.5), (110.0, -69.5)), ("Fornax", (39.97, -34.5), (39.97, -32.5))]:
            self.assertIn(name, seen(*inside))
            self.assertNotIn(name, seen(*outside))

    def test_index_keeps_empty_days_and_the_last_check_of_each_day(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(update, "DATA", Path(folder)):
            update.save_day("2026-12-25", [exposure(0), exposure(1), exposure(2, exptime=None)])
            update.write_index("2026-12-25T10:00:00", {"2026-12-24": "first", "2026-12-25": "first"})
            update.write_index("", {"2026-12-25": "second"})
            index = update.load("index.json", None)
        self.assertEqual(index["current_through"], "2026-12-25T10:00:00")
        self.assertEqual(index["days"], [{"date": "2026-12-24", "checked": "first", "programs": {}, "seconds": {}},
                                         {"date": "2026-12-25", "checked": "second", "programs": {"1": 3}, "seconds": {"1": 121.0}}])

    def test_due_days_are_recent_unchecked_or_missing_l2(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(update, "DATA", Path(folder)):
            today = update.dt.date(2026, 12, 30)
            old = [str(today - update.dt.timedelta(i)) for i in range(40)]
            for i, levels in ((10, "1, 2, 4"), (12, "1"), (35, "1")):
                update.save_day(old[i], [exposure(0, levels="1, 2"), exposure(1, levels=levels)])
            update.write_index("", {day: "now" for day in old if day != old[20]})
            self.assertEqual(update.due_days(today), [old[20], old[12], *reversed(old[:7])])

    def test_capped_result_fails(self):
        update.check_cap("2026-12-26", 4999)
        with self.assertRaisesRegex(RuntimeError, "incomplete"):
            update.check_cap("2026-12-26", 5000)

    def test_fields_split_by_program_and_distance_and_cover_their_footprints(self):
        fields = {}
        exposures = [exposure(0), exposure(1, ra_v1=10.5), exposure(2, ra_v1=17.0), exposure(3, program="2"), exposure(4, ra_v1=1, dec_v1=1)]
        for e in exposures:
            e["field"] = None
        update.assign_fields(exposures, fields)
        keys = [e["field"] for e in exposures]
        self.assertEqual(keys[0], keys[1])
        self.assertEqual(len(set(keys[:4])), 3)
        self.assertIsNone(keys[4])
        for e in exposures[:4]:
            f = fields[e["field"]]
            reach = update.separation(update.unit(f["ra"], f["dec"]), update.corners_on_sky(e["ra_v1"], e["dec_v1"], e["pa_v3"]))
            self.assertLess(reach.max(), f["size"] / 2)

    def test_a_mosaic_is_one_field(self):
        fields = {}
        exposures = [exposure(i, ra_v1=10 + 0.4 * i, field=None) for i in range(10)]
        update.assign_fields(exposures, fields)
        self.assertEqual(len(fields), 1)
        more = [exposure(20, ra_v1=14.2, field=None)]       # the next day extends it
        update.assign_fields(more, fields)
        self.assertEqual(len(fields), 1)

    def test_separate_targets_are_separate_fields(self):
        fields = {}
        update.assign_fields([exposure(0, field=None), exposure(1, ra_v1=12.5, field=None)], fields)
        self.assertEqual(len(fields), 2)

    def test_darks_and_flats_are_dropped(self):
        self.assertFalse(update.on_sky({"type": "WFI_IM_DARK", "filter": "DARK"}))
        self.assertFalse(update.on_sky({"type": "WFI_FLAT", "filter": "F106"}))
        self.assertTrue(update.on_sky({"type": "WFI_WFSC", "filter": "F158"}))

    def test_targets_from_segment_status(self):
        xml = ('<segmentStatusReport><segment execution_plan="1" pass="75" segment="1"><target>XMM-LSS</target></segment>'
               '<segment execution_plan="4" pass="8" segment="12"><target>A</target><target>B</target></segment></segmentStatusReport>')
        self.assertEqual(update.parse_segments(xml), {"01075001": "XMM-LSS", "04008012": "A, B"})

    def test_targets_from_program_text(self):
        text = ("   (3)     beta Car     RA: 09 13 11.9 (138.2999062d)     Proper Motion RA: -156.47 mas/yr\n"
                "                        Dec: -69 43 1.95 (-69.71721d)     Proper Motion Dec: 108.95 mas/yr\n"
                "   (4)     Field_2      RA: 19 22 40.2 (290.6678558d)\n\n"
                "                        Dec: +44 23 3.4 (44.38429d)\n")
        self.assertEqual(update.parse_targets(text), [["beta Car", 138.2999062, -69.71721], ["Field_2", 290.6678558, 44.38429]])

    def test_pointings_count_repeats_once(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(update, "DATA", Path(folder)):
            update.save_day("2026-12-25", [exposure(1, field="a"), exposure(2, field="a", ra_v1=10.0002)])
            update.save_day("2026-12-26", [exposure(3, field="a"), exposure(4, field="a", pa_v3=40.0), exposure(5, field="b", program="2"), exposure(6, field=None, ra_v1=None)])
            update.write_pointings()
            rows = update.load("pointings.json", None)
        self.assertEqual([[row[0], *row[5:]] for row in rows], [["1", 3, "2026-12-25", "2026-12-26"], ["1", 1, "2026-12-26", "2026-12-26"], ["2", 1, "2026-12-26", "2026-12-26"]])


if __name__ == "__main__":
    unittest.main()
