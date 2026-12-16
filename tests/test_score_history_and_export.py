"""Tests for score history tracking, trajectories, recent_score_delta, and Rebuttal Markdown export."""
import json
from pathlib import Path
import tempfile
import unittest

from fastapi.testclient import TestClient

from app import feishu_worker as w
from app import rebuttal_export as rx
from app import score_history as sh
from app.monitor_web import create_app


CSRF = {"X-Monitor-Request": "1"}


def _make_arr_snapshot(rating1="3.5: Fairly good", soundness1="3: Acceptable", rating2=None, with_reply=False, with_decision=False):
    snap = {
        "P1": {
            "id": "P1",
            "content": {
                "title": {"value": "Universal OpenReview Monitoring"},
                "venue": {"value": "ACL ARR 2026"},
                "venueid": {"value": "aclweb.org/ACL/ARR/2026"},
                "abstract": {"value": "We study automated review monitoring."},
                "TLDR": {"value": "A self-hosted monitor for OpenReview."},
                "authors": {"value": ["Alice Zhang", "Bob Li"]},
                "keywords": {"value": ["NLP", "Systems"]},
            },
        },
        "R1": {
            "id": "R1",
            "replyto": "P1",
            "invitations": ["aclweb.org/ACL/ARR/2026/-/Official_Review"],
            "signatures": ["aclweb.org/ACL/ARR/2026/Reviewer_A1"],
            "mdate": 1700000100000,
            "content": {
                "overall_assessment": {"value": rating1},
                "soundness": {"value": soundness1},
                "confidence": {"value": "4: Quite sure"},
                "summary": {"value": "Well-motivated systems paper."},
                "strengths": {"value": "Clean design and strong engineering."},
                "weaknesses": {"value": "Needs more ablations on scaling."},
            },
        },
    }
    if rating2 is not None:
        snap["R2"] = {
            "id": "R2",
            "replyto": "P1",
            "invitations": ["aclweb.org/ACL/ARR/2026/-/Official_Review"],
            "signatures": ["aclweb.org/ACL/ARR/2026/Reviewer_B2"],
            "mdate": 1700000200000,
            "content": {
                "overall_assessment": {"value": rating2},
                "soundness": {"value": "4: Strong"},
                "confidence": {"value": "3: Pretty sure"},
                "summary": {"value": "Solid contribution."},
            },
        }
    if with_reply:
        snap["REP1"] = {
            "id": "REP1",
            "replyto": "R1",
            "invitations": ["aclweb.org/ACL/ARR/2026/-/Official_Comment"],
            "signatures": ["aclweb.org/ACL/ARR/2026/Authors"],
            "mdate": 1700000300000,
            "content": {
                "title": {"value": "Response to Reviewer A1"},
                "comment": {"value": "Thank you! We added Table 4 with full scaling ablations."},
            },
        }
    if with_decision:
        snap["META1"] = {
            "id": "META1",
            "replyto": "P1",
            "invitations": ["aclweb.org/ACL/ARR/2026/-/Meta_Review"],
            "signatures": ["aclweb.org/ACL/ARR/2026/Area_Chair"],
            "mdate": 1700000400000,
            "content": {
                "metareview": {"value": "Reviewers converged positively after rebuttal."},
                "overall_assessment": {"value": "4: Accept"},
            },
        }
    return snap


class ScoreHistoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = str(Path(self.tmp.name) / "state.sqlite3")
        self.db = w.connect(self.db_path)

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def test_observe_records_initial_and_updated_primary_and_subscores(self):
        snap1 = _make_arr_snapshot("3.5: Fairly good", "3: Acceptable")
        w.observe(self.db, "P1", snap1)
        hist1 = sh.load_score_history(self.db, "P1")
        self.assertEqual(len(hist1), 2)
        self.assertTrue(all(h["change_type"] == "initial" for h in hist1))
        self.assertIsNone(sh.recent_score_delta_map(self.db, ["P1"])["P1"])

        # Same snapshot -> no duplicate rows
        w.observe(self.db, "P1", snap1)
        self.assertEqual(len(sh.load_score_history(self.db, "P1")), 2)

        # Primary score 3.5 -> 4.0, soundness unchanged
        snap2 = _make_arr_snapshot("4.0: Good", "3: Acceptable")
        w.observe(self.db, "P1", snap2)
        # Primary score 4.0 -> 4.5, soundness 3 -> 4, plus Reviewer B2 added
        snap3 = _make_arr_snapshot("4.5: Very good", "4: Strong", rating2="4.0: Good")
        w.observe(self.db, "P1", snap3)

        hist = sh.load_score_history(self.db, "P1")
        trajectories = sh.build_score_trajectories(hist)
        r1_primary = trajectories["R1"]["overall_assessment"]
        self.assertEqual(r1_primary["values"], [3.5, 4.0, 4.5])
        self.assertEqual(r1_primary["delta"], 1.0)
        self.assertTrue(r1_primary["changed"])

        r1_soundness = trajectories["R1"]["soundness"]
        self.assertEqual(r1_soundness["values"], [3.0, 4.0])
        self.assertEqual(r1_soundness["delta"], 1.0)

        r2_primary = trajectories["R2"]["overall_assessment"]
        self.assertEqual(r2_primary["values"], [4.0])
        self.assertFalse(r2_primary["changed"])

        delta = sh.recent_score_delta_map(self.db, ["P1"])["P1"]
        self.assertIsNotNone(delta)
        self.assertEqual(delta["delta"], 0.5)
        self.assertEqual(delta["old_numeric"], 4.0)
        self.assertEqual(delta["new_numeric"], 4.5)
        self.assertEqual(delta["reviewer"], "Reviewer A1")

    def test_pre_upgrade_first_updated_entry_builds_two_point_trajectory(self):
        # Simulate pre-upgrade paper where snapshot already existed before score_history table
        snap1 = _make_arr_snapshot("3.5: Fairly good")
        snap2 = _make_arr_snapshot("4.5: Very good")
        with self.db:
            sh.record_snapshot_score_changes(self.db, "P1", snap1, snap2, recorded_at=2000.0)
        hist = sh.load_score_history(self.db, "P1")
        trajectories = sh.build_score_trajectories(hist)
        self.assertEqual(trajectories["R1"]["overall_assessment"]["values"], [3.5, 4.5])
        self.assertEqual(trajectories["R1"]["overall_assessment"]["delta"], 1.0)


class ScoreHistoryAndExportApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.app = create_app(self.tmp.name)
        self.cm = TestClient(self.app)
        self.client = self.cm.__enter__()
        self.assertEqual(
            self.client.post("/api/setup", json={"password": "test-password-123"}, headers=CSRF).status_code,
            200,
        )
        # Seed config with paper P1 and run two observations to populate score_history
        store = self.app.state.store
        with store.lock:
            store.data["config"] = {
                "papers": ["P1"],
                "paper_metadata": {
                    "P1": {"id": "P1", "title": "Universal OpenReview Monitoring", "venue": "ACL ARR 2026", "venue_id": "aclweb.org/ACL/ARR/2026"}
                },
                "paper_accounts": {"P1": None},
            }
            store.save()
        db = w.connect(str(Path(self.tmp.name) / "monitor.sqlite3"))
        try:
            w.observe(db, "P1", _make_arr_snapshot("3.5: Fairly good", "3: Acceptable"))
            w.observe(
                db,
                "P1",
                _make_arr_snapshot("4.5: Very good", "4: Strong", rating2="4.0: Good", with_reply=True, with_decision=True),
            )
        finally:
            db.close()

    def tearDown(self):
        self.cm.__exit__(None, None, None)
        self.tmp.cleanup()

    def test_state_and_details_include_score_delta_history_and_trajectories(self):
        state = self.client.get("/api/state").json()
        mon = next(m for m in state["monitors"] if m["id"] == "P1")
        self.assertIsNotNone(mon["recent_score_delta"])
        self.assertEqual(mon["recent_score_delta"]["delta"], 1.0)
        self.assertEqual(mon["recent_score_delta"]["reviewer"], "Reviewer A1")

        details = self.client.get("/api/monitors/P1/details").json()
        self.assertGreaterEqual(len(details["score_history"]), 4)
        self.assertEqual(details["score_trajectories"]["R1"]["overall_assessment"]["values"], [3.5, 4.5])
        self.assertEqual(details["score_trajectories"]["R1"]["soundness"]["values"], [3.0, 4.0])

    def test_export_rebuttal_markdown_zh_en_and_download_header(self):
        # Legacy "zh" maps transparently to "zh-CN"
        r_zh = self.client.get("/api/monitors/P1/export?format=markdown&lang=zh")
        self.assertEqual(r_zh.status_code, 200)
        data_zh = r_zh.json()
        self.assertEqual(data_zh["lang"], "zh-CN")
        self.assertTrue(data_zh["filename"].endswith("-zh-CN.md"))
        md_zh = data_zh["markdown"]
        for expected in (
            "# Universal OpenReview Monitoring",
            "## 1. 论文元信息",
            "## 2. 多维评分总览",
            "3.5 → 4.5",
            "Reviewer A1",
            "Reviewer B2",
            "Response to Reviewer A1",
            "Reviewers converged positively",
            "Rebuttal Checklist 模板",
        ):
            self.assertIn(expected, md_zh)

        # English download export
        r_en = self.client.get("/api/monitors/P1/export?format=markdown&lang=en&download=1")
        self.assertEqual(r_en.status_code, 200)
        self.assertIn("text/markdown", r_en.headers["content-type"])
        self.assertIn("attachment; filename=", r_en.headers["content-disposition"])
        self.assertIn("## 1. Paper Metadata", r_en.text)
        self.assertIn("## 2. Multi-Dimensional Score Overview", r_en.text)
        self.assertIn("Rebuttal Checklist Template", r_en.text)
        self.assertIn("3.5 → 4.5", r_en.text)

        # Invalid format
        r_bad = self.client.get("/api/monitors/P1/export?format=pdf")
        self.assertEqual(r_bad.status_code, 400)


if __name__ == "__main__":
    unittest.main()
