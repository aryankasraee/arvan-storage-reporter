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


class TestTimeline(unittest.TestCase):
    def snaps(self, *specs):
        return [panel.snapshot_from_rows(rows(*spec), when) for when, spec in specs]

    def test_needs_two_snapshots(self):
        self.assertEqual(panel.build_timeline([]).intervals, [])
        one = panel.snapshot_from_rows(rows(("a", 1, 1, 0, 1)), T0)
        self.assertEqual(panel.build_timeline([one]).intervals, [])

    def test_one_column_per_interval(self):
        line = panel.build_timeline(
            [
                panel.snapshot_from_rows(rows(("a", 0, 0, 0, 0)), T0),
                panel.snapshot_from_rows(rows(("a", 0, 5, 0, 0)), T0 + datetime.timedelta(hours=1)),
                panel.snapshot_from_rows(rows(("a", 0, 12, 0, 0)), T1),
            ],
            alias="acct",
        )
        self.assertEqual(len(line.intervals), 2)
        self.assertEqual(line.traffic("a"), [5, 7])
        self.assertEqual(line.total("a"), 12)
        self.assertEqual(line.column_totals(), [5, 7])
        self.assertEqual(line.grand_total, 12)
        self.assertEqual(line.alias, "acct")

    def test_snapshots_get_sorted(self):
        early = panel.snapshot_from_rows(rows(("a", 0, 0, 0, 0)), T0)
        late = panel.snapshot_from_rows(rows(("a", 0, 9, 0, 0)), T1)
        line = panel.build_timeline([late, early])
        self.assertEqual(line.traffic("a"), [9])

    def test_bucket_appearing_late_gets_leading_zeros(self):
        line = panel.build_timeline(
            [
                panel.snapshot_from_rows(rows(("a", 0, 0, 0, 0)), T0),
                panel.snapshot_from_rows(rows(("a", 0, 1, 0, 0)), T0 + datetime.timedelta(hours=1)),
                panel.snapshot_from_rows(
                    rows(("a", 0, 2, 0, 0), ("newcomer", 0, 6, 0, 0)), T1
                ),
            ]
        )
        self.assertEqual(len(line.traffic("newcomer")), 2)
        self.assertEqual(line.traffic("newcomer"), [0, 6])

    def test_bucket_that_disappears_still_has_cells(self):
        line = panel.build_timeline(
            [
                panel.snapshot_from_rows(rows(("a", 0, 0, 0, 0), ("gone", 0, 0, 0, 0)), T0),
                panel.snapshot_from_rows(rows(("a", 0, 3, 0, 0), ("gone", 0, 4, 0, 0)),
                                         T0 + datetime.timedelta(hours=1)),
                panel.snapshot_from_rows(rows(("a", 0, 5, 0, 0)), T1),
            ]
        )
        self.assertEqual(len(line.traffic("gone")), 2)
        self.assertEqual(line.traffic("gone"), [4, 0])

    def test_rows_sorted_busiest_first(self):
        line = panel.build_timeline(
            [
                panel.snapshot_from_rows(rows(("small", 0, 0, 0, 0), ("big", 0, 0, 0, 0)), T0),
                panel.snapshot_from_rows(rows(("small", 0, 1, 0, 0), ("big", 0, 50, 0, 0)), T1),
            ]
        )
        self.assertEqual(line.buckets, ["big", "small"])
        self.assertEqual(line.active_buckets, ["big", "small"])

    def test_month_reset_column_is_flagged(self):
        line = panel.build_timeline(
            [
                panel.snapshot_from_rows(rows(("a", 0, 90 * GB, 0, 0)),
                                         datetime.datetime(2026, 7, 22, 10)),
                panel.snapshot_from_rows(rows(("a", 0, 2 * GB, 0, 0)),
                                         datetime.datetime(2026, 7, 23, 10)),
            ]
        )
        self.assertEqual(line.reset_columns, {0})
        self.assertEqual(line.traffic("a"), [2 * GB])

    def test_load_timeline_from_disk(self):
        with tempfile.TemporaryDirectory() as d:
            panel.save_snapshot(panel.snapshot_from_rows(rows(("a", 0, 0, 0, 0)), T0), d)
            panel.save_snapshot(panel.snapshot_from_rows(rows(("a", 0, 7, 0, 0)), T1), d)
            line = panel.load_timeline(d, "acct")
            self.assertEqual(line.traffic("a"), [7])

    def test_load_timeline_skips_corrupt_files(self):
        with tempfile.TemporaryDirectory() as d:
            (pathlib.Path(d) / "junk.json").write_text("{oops", encoding="utf-8")
            panel.save_snapshot(panel.snapshot_from_rows(rows(("a", 0, 0, 0, 0)), T0), d)
            panel.save_snapshot(panel.snapshot_from_rows(rows(("a", 0, 3, 0, 0)), T1), d)
            self.assertEqual(panel.load_timeline(d).traffic("a"), [3])


class TestTimelineRender(unittest.TestCase):
    def setUp(self):
        from arvan import panel_render

        self.pr = panel_render
        self.line = panel.build_timeline(
            [
                panel.snapshot_from_rows(rows(("busy", GB, 0, 0, 5), ("idle", 0, 0, 0, 0)), T0),
                panel.snapshot_from_rows(rows(("busy", GB, 4 * GB, 0, 9), ("idle", 0, 0, 0, 0)), T1),
            ],
            alias="acct",
        )
        self.empty = panel.build_timeline([], alias="acct")

    def test_text_has_rows_and_totals(self):
        out = self.pr.render_timeline_text(self.line)
        self.assertIn("busy", out)
        self.assertIn("4.00 GB", out)
        self.assertIn("acct", out)

    def test_text_hides_idle_buckets(self):
        self.assertNotIn("idle", self.pr.render_timeline_text(self.line))

    def test_empty_timeline_explains_itself(self):
        out = self.pr.render_timeline_text(self.empty)
        self.assertIn("دو snapshot", out)
        self.assertIn("<!doctype html>", self.pr.render_timeline_html(self.empty))

    def test_html_self_contained_and_escaped(self):
        out = self.pr.render_timeline_html(self.line)
        self.assertIn("<!doctype html>", out)
        self.assertNotIn("https://", out)
        line = panel.build_timeline(
            [
                panel.snapshot_from_rows(rows(("<script>x", 0, 0, 0, 0)), T0),
                panel.snapshot_from_rows(rows(("<script>x", 0, 1, 0, 0)), T1),
            ]
        )
        self.assertNotIn("<script>x", self.pr.render_timeline_html(line))

    def test_csv_and_json(self):
        head = self.pr.timeline_to_csv(self.line).splitlines()[0]
        self.assertTrue(head.startswith("bucket,"))
        self.assertIn("total_bytes", head)
        data = json.loads(json.dumps(self.pr.timeline_to_dict(self.line)))
        self.assertEqual(data["kind"], "timeline")
        self.assertEqual(data["account"], "acct")
        self.assertEqual(len(data["intervals"]), 1)
        self.assertEqual(data["buckets"][0]["name"], "busy")
        self.assertEqual(data["grandTotal"], 4 * GB)


class TestCompleteOutputs(unittest.TestCase):
    """Files are the record: they carry every bucket, whatever --top says."""

    def setUp(self):
        from arvan import panel_render

        self.pr = panel_render
        many = [(f"bucket-{i:03d}", GB, (200 - i) * 1000, 0, i) for i in range(200)]
        self.snap = panel.snapshot_from_rows(rows(*many), T1)
        self.before = panel.snapshot_from_rows(
            rows(*[(n, s, 0, u, o) for n, s, _, u, o in many]), T0
        )
        self.diff = panel.diff_snapshots(self.before, self.snap)
        self.line = panel.build_timeline([self.before, self.snap], alias="acct")

    def test_month_html_holds_every_bucket(self):
        out = self.pr.render_month_html(self.snap, top=0)
        self.assertIn("bucket-000", out)
        self.assertIn("bucket-199", out)
        self.assertNotIn("در CSV و JSON", out)

    def test_diff_html_holds_every_bucket(self):
        out = self.pr.render_diff_html(self.diff, top=0)
        self.assertIn("bucket-199", out)
        self.assertNotIn("مصرف کمتر", out)

    def test_timeline_html_holds_every_bucket(self):
        out = self.pr.render_timeline_html(self.line, top=0)
        self.assertIn("bucket-199", out)

    def test_csv_always_complete(self):
        self.assertEqual(len(self.pr.month_to_csv(self.snap).strip().splitlines()), 201)
        self.assertEqual(len(self.pr.diff_to_csv(self.diff).strip().splitlines()), 201)
        self.assertEqual(
            len(self.pr.timeline_to_csv(self.line).strip().splitlines()), 201
        )

    def test_text_still_respects_top(self):
        out = self.pr.render_month_text(self.snap, top=5)
        self.assertIn("bucket-000", out)
        self.assertNotIn("bucket-199", out)


class TestNoDuplicateColumns(unittest.TestCase):
    def test_same_timestamp_twice_is_one_reading(self):
        # A run reloads the snapshot it just wrote; both copies share a
        # timestamp and must not produce an empty extra interval.
        snap = panel.snapshot_from_rows(rows(("a", 0, 5, 0, 0)), T1)
        line = panel.build_timeline(
            [panel.snapshot_from_rows(rows(("a", 0, 0, 0, 0)), T0), snap, snap]
        )
        self.assertEqual(len(line.intervals), 1)
        self.assertEqual(line.traffic("a"), [5])

    def test_load_timeline_does_not_double_count_the_fresh_snapshot(self):
        with tempfile.TemporaryDirectory() as d:
            first = panel.snapshot_from_rows(rows(("a", 0, 0, 0, 0)), T0)
            fresh = panel.snapshot_from_rows(rows(("a", 0, 8, 0, 0)), T1)
            panel.save_snapshot(first, d)
            panel.save_snapshot(fresh, d)
            line = panel.load_timeline(d, "acct", extra=fresh)
            self.assertEqual(len(line.intervals), 1)
            self.assertEqual(line.traffic("a"), [8])

    def test_unsaved_fresh_snapshot_still_counts(self):
        with tempfile.TemporaryDirectory() as d:
            panel.save_snapshot(panel.snapshot_from_rows(rows(("a", 0, 0, 0, 0)), T0), d)
            fresh = panel.snapshot_from_rows(rows(("a", 0, 3, 0, 0)), T1)
            line = panel.load_timeline(d, "acct", extra=fresh)
            self.assertEqual(line.traffic("a"), [3])
