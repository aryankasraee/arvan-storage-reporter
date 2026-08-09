import datetime
import json
import pathlib
import tempfile
import unittest

from arvan import panel

GB = 1024 ** 3
T0 = datetime.datetime(2026, 8, 9, 15, 0, 0)
T1 = datetime.datetime(2026, 8, 10, 15, 0, 0)


def rows(*specs):
    return [
        {
            "name": name,
            "storage_bytes": storage,
            "download_traffic_bytes": download,
            "upload_traffic_bytes": upload,
            "total_objects": objects,
            "is_deleted": False,
        }
        for name, storage, download, upload, objects in specs
    ]


class TestSnapshot(unittest.TestCase):
    def test_month_start_is_jalali(self):
        # Mordad 1, 1405 == 2026-07-23; verified against the live account.
        self.assertEqual(
            panel.jalali_month_start(datetime.date(2026, 8, 9)),
            datetime.date(2026, 7, 23),
        )
        self.assertEqual(
            panel.jalali_month_start(datetime.date(2026, 7, 23)),
            datetime.date(2026, 7, 23),
        )
        self.assertEqual(
            panel.jalali_month_start(datetime.date(2026, 7, 22)),
            datetime.date(2026, 6, 22),
        )

    def test_rows_to_snapshot(self):
        snap = panel.snapshot_from_rows(rows(("a", 10, 20, 5, 3)), T0)
        self.assertEqual(snap.month_start, datetime.date(2026, 7, 23))
        self.assertEqual(snap.buckets["a"].traffic, 25)
        self.assertEqual(snap.totals.storage, 10)

    def test_deleted_buckets_skipped(self):
        raw = rows(("a", 10, 0, 0, 1), ("b", 10, 0, 0, 1))
        raw[1]["is_deleted"] = True
        snap = panel.snapshot_from_rows(raw, T0)
        self.assertEqual(list(snap.buckets), ["a"])

    def test_missing_and_junk_values(self):
        snap = panel.snapshot_from_rows(
            [{"name": "a", "storage_bytes": None, "download_traffic_bytes": "x"}], T0
        )
        self.assertEqual(snap.buckets["a"].storage, 0)
        self.assertEqual(snap.buckets["a"].download, 0)

    def test_save_and_load_roundtrip(self):
        snap = panel.snapshot_from_rows(rows(("a", 1, 2, 3, 4)), T0)
        with tempfile.TemporaryDirectory() as d:
            path = panel.save_snapshot(snap, d)
            self.assertTrue(path.exists())
            back = panel.load_snapshot(path)
            self.assertEqual(back.taken_at, T0)
            self.assertEqual(back.month_start, snap.month_start)
            self.assertEqual(back.buckets["a"].download, 2)
            self.assertEqual(back.buckets["a"].objects, 4)

    def test_latest_snapshot_before(self):
        with tempfile.TemporaryDirectory() as d:
            older = panel.save_snapshot(panel.snapshot_from_rows([], T0), d)
            panel.save_snapshot(panel.snapshot_from_rows([], T1), d)
            found = panel.latest_snapshot_before(d, T1)
            self.assertEqual(found, older)
            self.assertIsNone(panel.latest_snapshot_before(d, T0))

    def test_corrupt_snapshot_is_skipped(self):
        with tempfile.TemporaryDirectory() as d:
            (pathlib.Path(d) / "broken.json").write_text("{not json", encoding="utf-8")
            good = panel.save_snapshot(panel.snapshot_from_rows([], T0), d)
            self.assertEqual(panel.latest_snapshot_before(d, T1), good)

    def test_list_snapshots_on_missing_dir(self):
        self.assertEqual(panel.list_snapshots("/no/such/dir/at/all"), [])


class TestDiff(unittest.TestCase):
    def diff(self, before, after, t0=T0, t1=T1):
        return panel.diff_snapshots(
            panel.snapshot_from_rows(before, t0), panel.snapshot_from_rows(after, t1)
        )

    def test_plain_growth(self):
        d = self.diff(
            rows(("a", 100, 10 * GB, 0, 5)), rows(("a", 150, 13 * GB, 2, 9))
        )
        delta = d.deltas[0]
        self.assertEqual(delta.download, 3 * GB)
        self.assertEqual(delta.upload, 2)
        self.assertEqual(delta.storage_change, 50)
        self.assertEqual(delta.objects_change, 4)
        self.assertFalse(delta.counter_reset)
        self.assertFalse(delta.is_new)

    def test_month_rollover_counts_current_value(self):
        # The panel counter restarts each Jalali month: a drop is a reset,
        # so the new reading is the usage, not a negative delta.
        d = self.diff(rows(("a", 100, 90 * GB, 0, 5)), rows(("a", 100, 2 * GB, 0, 5)))
        delta = d.deltas[0]
        self.assertTrue(delta.counter_reset)
        self.assertEqual(delta.download, 2 * GB)
        self.assertGreaterEqual(delta.download, 0)

    def test_new_bucket_counts_whole_value(self):
        d = self.diff(rows(("a", 1, 1, 0, 1)), rows(("a", 1, 1, 0, 1), ("b", 7, 9, 0, 2)))
        by_name = {x.name: x for x in d.deltas}
        self.assertTrue(by_name["b"].is_new)
        self.assertEqual(by_name["b"].download, 9)
        self.assertEqual(by_name["b"].storage_change, 7)

    def test_removed_bucket_is_dropped(self):
        d = self.diff(rows(("a", 1, 1, 0, 1), ("gone", 5, 5, 0, 1)), rows(("a", 1, 2, 0, 1)))
        self.assertEqual([x.name for x in d.deltas], ["a"])

    def test_sorted_by_traffic_desc(self):
        d = self.diff(
            rows(("small", 0, 0, 0, 0), ("big", 0, 0, 0, 0)),
            rows(("small", 0, 1, 0, 0), ("big", 0, 99, 0, 0)),
        )
        self.assertEqual([x.name for x in d.deltas], ["big", "small"])

    def test_totals_and_hours(self):
        d = self.diff(rows(("a", 0, 0, 0, 0)), rows(("a", 0, 5, 7, 0)))
        self.assertEqual(d.total_download, 5)
        self.assertEqual(d.total_upload, 7)
        self.assertAlmostEqual(d.hours, 24.0)

    def test_crossed_month_flag(self):
        # 2026-07-22 is still Tir; 2026-07-23 is Mordad 1.
        d = self.diff(
            rows(("a", 0, 0, 0, 0)),
            rows(("a", 0, 1, 0, 0)),
            t0=datetime.datetime(2026, 7, 22, 10),
            t1=datetime.datetime(2026, 7, 23, 10),
        )
        self.assertTrue(d.crossed_month)

    def test_same_month_flag(self):
        d = self.diff(rows(("a", 0, 0, 0, 0)), rows(("a", 0, 1, 0, 0)))
        self.assertFalse(d.crossed_month)


class TestClient(unittest.TestCase):
    def test_token_prefix(self):
        self.assertEqual(panel.PanelClient("abc").token, "Bearer abc")
        self.assertEqual(panel.PanelClient("Bearer abc").token, "Bearer abc")

    def test_empty_token_rejected(self):
        with self.assertRaises(ValueError):
            panel.PanelClient("")


class TestRender(unittest.TestCase):
    def setUp(self):
        from arvan import panel_render

        self.pr = panel_render
        self.snap = panel.snapshot_from_rows(
            rows(("busy", 5 * GB, 9 * GB, 0, 100), ("idle", 0, 0, 0, 0)), T0
        )
        self.diff = panel.diff_snapshots(
            panel.snapshot_from_rows(rows(("busy", 4 * GB, 3 * GB, 0, 90)), T0),
            self.snap,
        )

    def test_month_text(self):
        out = self.pr.render_month_text(self.snap)
        self.assertIn("busy", out)
        self.assertIn("مرداد 1405", out)
        self.assertIn("9.00 GB", out)

    def test_month_html_is_self_contained(self):
        out = self.pr.render_month_html(self.snap)
        self.assertIn("<!doctype html>", out)
        self.assertNotIn("https://", out)
        self.assertIn("busy", out)

    def test_diff_text_and_html(self):
        text = self.pr.render_diff_text(self.diff)
        self.assertIn("6.00 GB", text)  # 9 GB now minus 3 GB before
        self.assertIn("<!doctype html>", self.pr.render_diff_html(self.diff))

    def test_csv_and_json(self):
        self.assertTrue(self.pr.month_to_csv(self.snap).startswith("bucket,"))
        data = json.loads(json.dumps(self.pr.diff_to_dict(self.diff)))
        self.assertEqual(data["kind"], "diff")
        self.assertEqual(data["buckets"][0]["downloadTrafficBytes"], 6 * GB)

    def test_html_escapes_bucket_names(self):
        snap = panel.snapshot_from_rows(rows(("<script>x", 1, 1, 0, 1)), T0)
        out = self.pr.render_month_html(snap)
        self.assertNotIn("<script>x", out)


if __name__ == "__main__":
    unittest.main()
