"""Unit and integration tests for Phase 2: paper archive lifecycle and single-paper sync."""
from datetime import datetime
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from app import feishu_worker as worker
from app import milestone_reminders as reminders
from app import paper_progress as progress
from app.monitor_web import Store, create_app
from app.paper_lifecycle import (
    ACTIVE_LIMIT,
    active_papers,
    archived_papers,
    archive_suggestion_for,
    is_archived,
    paper_state,
)

HEADERS = {"X-Monitor-Request": "1"}
PASSWORD = "local-test-password"
WEBHOOK = "https://open.feishu.cn/open-apis/bot/v2/hook/test-placeholder"
NOW = datetime.fromisoformat("2026-11-03T09:00:00+08:00").timestamp()
VENUE = "Example.org/2027/Conference"


def make_snapshot(pid, score="6: Weak accept", decision=None, venueid=VENUE):
    snap = {
        pid: {"id": pid, "content": {"title": {"value": f"Paper {pid}"}, "venueid": {"value": venueid}}},
        f"{pid}_r1": {
            "id": f"{pid}_r1",
            "replyto": pid,
            "invitations": [f"{venueid}/-/Official_Review"],
            "signatures": [f"{venueid}/Reviewer_A"],
            "content": {"rating": {"value": score}, "confidence": {"value": "4: Confident"}},
        },
    }
    if decision is not None:
        snap[f"{pid}_dec"] = {
            "id": f"{pid}_dec",
            "replyto": pid,
            "invitations": [f"{venueid}/-/Decision"],
            "content": {"decision": {"value": decision}},
        }
    return snap


class LifecycleUnitTests(unittest.TestCase):
    def test_legacy_config_defaults_all_papers_to_active(self):
        legacy = {"papers": ["p1", "p2"]}
        self.assertEqual(active_papers(legacy), ["p1", "p2"])
        self.assertEqual(archived_papers(legacy), [])
        self.assertFalse(is_archived(legacy, "p1"))
        self.assertEqual(paper_state(legacy, "p1")["status"], "active")

    def test_archive_suggestions_for_terminal_and_nonterminal_states(self):
        self.assertEqual(
            archive_suggestion_for({"state": "decision_available", "detail": "Accept (Oral)"}, "active")["suggested_outcome"],
            "accepted",
        )
        self.assertTrue(archive_suggestion_for({"state": "decision_available", "detail": "Accept (Oral)"}, "active")["archive_suggested"])
        self.assertEqual(
            archive_suggestion_for({"state": "decision_available", "detail": "Reject"}, "active")["suggested_outcome"],
            "rejected",
        )
        self.assertEqual(
            archive_suggestion_for({"state": "withdrawn", "detail": ""}, "active")["suggested_outcome"],
            "withdrawn",
        )
        self.assertEqual(
            archive_suggestion_for({"state": "desk_rejected", "detail": ""}, "active")["suggested_outcome"],
            "rejected",
        )
        self.assertFalse(archive_suggestion_for({"state": "reviewing", "detail": ""}, "active")["archive_suggested"])
        self.assertFalse(archive_suggestion_for({"state": "meta_review_available", "detail": ""}, "active")["archive_suggested"])
        # Already archived papers never prompt to archive again.
        self.assertFalse(archive_suggestion_for({"state": "decision_available", "detail": "Accept"}, "archived")["archive_suggested"])


class ArchiveAndSingleSyncIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.start_patch = patch("app.monitor_web.Supervisor.start")
        self.start = self.start_patch.start()
        self.app = create_app(self.tmp.name)
        self.client = TestClient(self.app)
        self.client.__enter__()
        self.client.post("/api/setup", json={"password": PASSWORD}, headers=HEADERS)

    def tearDown(self):
        self.client.__exit__(None, None, None)
        self.start_patch.stop()
        self.tmp.cleanup()

    def post(self, path, data=None):
        return self.client.post("/api/" + path, json=data if data is not None else {}, headers=HEADERS)

    def _seed_papers(self, papers, with_account=True):
        payload = {"papers": papers, "interval": 300, "webhook": WEBHOOK}
        if with_account:
            payload.update(username="author@example.org", password="secret-password")
        res = self.post("settings", payload)
        self.assertEqual(res.status_code, 200, res.text)
        db = worker.connect(str(Path(self.tmp.name) / "monitor.sqlite3"))
        try:
            for pid in papers:
                worker.observe(db, pid, make_snapshot(pid))
            db.execute("DELETE FROM outbox")
            db.commit()
        finally:
            db.close()

    def test_archive_last_paper_stops_worker_without_disabling_and_unarchive_restarts(self):
        self._seed_papers(["p1", "p2"])
        self.start.reset_mock()

        # Archive p1: p2 remains active, worker restarts with PAPER_IDS=p2.
        res1 = self.post("monitors/p1/archive", {"outcome": "accepted", "note": "ACL 2027 Main"})
        self.assertEqual(res1.status_code, 200, res1.text)
        self.assertEqual(res1.json()["active_count"], 1)
        self.assertEqual(res1.json()["archived_count"], 1)
        self.assertEqual(self.app.state.store.environment()["PAPER_IDS"], "p2")
        self.assertEqual(self.start.call_count, 1)

        # Edit archive metadata without restarting worker.
        self.start.reset_mock()
        meta_res = self.post("monitors/p1/archive-meta", {"outcome": "completed", "note": "Camera-ready done"})
        self.assertEqual(meta_res.status_code, 200, meta_res.text)
        self.start.assert_not_called()

        # Archived paper details remain fully readable offline.
        details = self.client.get("/api/monitors/p1/details").json()
        self.assertEqual(details["status"], "archived")
        self.assertEqual(details["outcome"], "completed")
        self.assertEqual(details["archive_note"], "Camera-ready done")
        self.assertIsNotNone(details["archived_at"])
        self.assertEqual(details["score_summary"]["average"], 6)
        self.assertEqual(details["snapshot_summary"]["final_average"], 6)

        # Archive last active paper p2: enabled stays True, PAPER_IDS is empty, worker is NOT started!
        self.start.reset_mock()
        res2 = self.post("monitors/p2/archive", {"outcome": "rejected", "note": "Revising"})
        self.assertEqual(res2.status_code, 200, res2.text)
        self.assertTrue(self.app.state.store.data["enabled"])
        self.assertEqual(self.app.state.store.environment()["PAPER_IDS"], "")
        self.start.assert_not_called()

        state = self.client.get("/api/state").json()
        self.assertEqual(state["active_count"], 0)
        self.assertEqual(state["archived_count"], 2)
        self.assertEqual(state["active_papers"], [])
        self.assertEqual(state["archived_papers"], ["p1", "p2"])
        # Resuming with zero active papers returns 400.
        self.assertEqual(self.post("resume").status_code, 400)

        # Unarchiving p1 automatically restarts worker because enabled remained True!
        self.start.reset_mock()
        unarch = self.post("monitors/p1/unarchive", {})
        self.assertEqual(unarch.status_code, 200, unarch.text)
        self.assertTrue(unarch.json()["silent_resync"])
        self.assertEqual(self.app.state.store.environment()["PAPER_IDS"], "p1")
        self.assertEqual(self.start.call_count, 1)

    def test_unarchive_silent_resync_vs_diff_resync(self):
        self._seed_papers(["p1"])
        self.assertEqual(self.post("monitors/p1/archive", {"outcome": "completed"}).status_code, 200)

        # 1) Default unarchive: silent_resync=True -> first observe refreshes baseline with 0 Feishu alerts.
        res = self.post("monitors/p1/unarchive", {})
        self.assertEqual(res.status_code, 200)
        self.assertTrue(self.client.get("/api/monitors/p1/details").json()["silent_resync_pending"])

        db = worker.connect(str(Path(self.tmp.name) / "monitor.sqlite3"))
        try:
            outcome = worker.observe(db, "p1", make_snapshot("p1", score="8: Accept"))
            self.assertTrue(outcome["silent_resync"])
            self.assertFalse(outcome["notified"])
            self.assertEqual(db.execute("SELECT count(*) FROM outbox").fetchone()[0], 0)
            self.assertFalse(worker.has_silent_resync(db, "p1"))

            # Subsequent change AFTER silent baseline refresh MUST notify normally!
            outcome2 = worker.observe(db, "p1", make_snapshot("p1", score="9: Strong Accept"))
            self.assertFalse(outcome2["silent_resync"])
            self.assertTrue(outcome2["notified"])
            self.assertEqual(db.execute("SELECT count(*) FROM outbox").fetchone()[0], 1)
            db.execute("DELETE FROM outbox")
            db.commit()
        finally:
            db.close()

        # 2) Explicit silent_resync=False -> diffs against pre-archive snapshot and pushes changes!
        self.assertEqual(self.post("monitors/p1/archive", {}).status_code, 200)
        self.assertEqual(self.post("monitors/p1/unarchive", {"silent_resync": False}).status_code, 200)
        db = worker.connect(str(Path(self.tmp.name) / "monitor.sqlite3"))
        try:
            outcome3 = worker.observe(db, "p1", make_snapshot("p1", score="10: Award"))
            self.assertFalse(outcome3["silent_resync"])
            self.assertTrue(outcome3["notified"])
            self.assertEqual(db.execute("SELECT count(*) FROM outbox").fetchone()[0], 1)
        finally:
            db.close()

    def test_archive_cancels_queued_reminders_immediately_and_tick_skips_archived(self):
        self._seed_papers(["p1"])
        db = worker.connect(str(Path(self.tmp.name) / "monitor.sqlite3"))
        try:
            event = {"key": "decision", "label": "录用决定公布", "precision": "timestamp", "at": NOW + 2 * 86400, "source": "manual"}
            progress._save(db, "venue", VENUE, {"events": [event]}, NOW, 21600)
            db.commit()
            runtime = self.app.state.store.data
            reminders.tick(db, runtime, NOW)
            reminders.tick(db, runtime, event["at"] - 86400)
            self.assertEqual(db.execute("SELECT count(*) FROM outbox").fetchone()[0], 1)
        finally:
            db.close()

        # Archiving p1 immediately retracts its queued outbox reminder.
        res = self.post("monitors/p1/archive", {"outcome": "completed"})
        self.assertEqual(res.status_code, 200)
        self.assertGreaterEqual(res.json()["cancelled_reminders"], 1)

        db = worker.connect(str(Path(self.tmp.name) / "monitor.sqlite3"))
        try:
            self.assertEqual(db.execute("SELECT count(*) FROM outbox").fetchone()[0], 0)
            # Subsequent tick() must NOT re-enqueue reminders for archived paper.
            reminders.tick(db, self.app.state.store.data, NOW + 2 * 86400 - 3600)
            self.assertEqual(db.execute("SELECT count(*) FROM outbox").fetchone()[0], 0)
        finally:
            db.close()

    def test_account_deletion_unbinds_archived_papers_and_blocks_active_papers(self):
        self._seed_papers(["p1"], with_account=True)
        account_id = self.client.get("/api/state").json()["accounts"][0]["id"]

        # Blocked while p1 is active.
        self.assertEqual(self.post(f"accounts/{account_id}/delete").status_code, 409)

        # Archive p1 -> account deletion succeeds and unbinds p1 cleanly.
        self.assertEqual(self.post("monitors/p1/archive", {"outcome": "accepted"}).status_code, 200)
        del_res = self.post(f"accounts/{account_id}/delete")
        self.assertEqual(del_res.status_code, 200, del_res.text)
        self.assertEqual(del_res.json()["unbound_archived_papers"], ["p1"])

        cfg = self.app.state.store.data["config"]
        self.assertIsNone(cfg["paper_accounts"]["p1"])
        details = self.client.get("/api/monitors/p1/details").json()
        self.assertTrue(details["account_removed"])
        self.assertEqual(details["account_label"], "原账号已移除")

        # Unarchiving falls back cleanly to public access (account_id=None).
        unarch = self.post("monitors/p1/unarchive", {})
        self.assertEqual(unarch.status_code, 200)
        self.assertIsNone(unarch.json()["account_id"])

    def test_preview_distinguishes_none_active_archived_and_terminal_suggestion_never_auto_archives(self):
        self._seed_papers(["p1"])
        # Inject visible Decision note into p1 snapshot.
        db = worker.connect(str(Path(self.tmp.name) / "monitor.sqlite3"))
        try:
            worker.observe(db, "p1", make_snapshot("p1", score="8: Accept", decision="Accept (Spotlight)"))
        finally:
            db.close()

        # p1 remains active (NEVER auto-archived!) with gentle archive suggestion.
        state = self.client.get("/api/state").json()
        m = state["monitors"][0]
        self.assertEqual(m["status"], "active")
        self.assertTrue(m["archive_suggested"])
        self.assertEqual(m["suggested_outcome"], "accepted")
        details = self.client.get("/api/monitors/p1/details").json()
        self.assertTrue(details["archive_suggested"])
        self.assertEqual(details["suggested_outcome"], "accepted")

        # Preview for new, active, and archived papers.
        with patch("app.monitor_web.detect_paper", side_effect=lambda pid, env: {"id": pid, "title": f"Paper {pid}", "venue": "Example 2027"}):
            p_new = self.post("monitors/preview", {"url": "brand_new"}).json()
            self.assertEqual(p_new["monitor_status"], "none")
            self.assertFalse(p_new["already_monitored"])

            p_active = self.post("monitors/preview", {"url": "p1"}).json()
            self.assertEqual(p_active["monitor_status"], "active")
            self.assertTrue(p_active["already_monitored"])

            self.assertEqual(self.post("monitors/p1/archive", {"outcome": "accepted"}).status_code, 200)
            p_arch = self.post("monitors/preview", {"url": "p1"}).json()
            self.assertEqual(p_arch["monitor_status"], "archived")
            self.assertEqual(p_arch["archive_state"]["outcome"], "accepted")

    def test_active_quota_excludes_archived_papers_and_schedules_report_counts(self):
        self._seed_papers(["p1", "p2"])
        self.assertEqual(self.post("monitors/p1/archive", {"outcome": "accepted"}).status_code, 200)

        # Schedules inventory distinguishes active_count and archived_count.
        venues = self.client.get("/api/schedules").json()["venues"]
        self.assertEqual(len(venues), 1)
        self.assertEqual(venues[0]["active_count"], 1)
        self.assertEqual(venues[0]["archived_count"], 1)
        self.assertEqual([p["id"] for p in venues[0]["active_papers"]], ["p2"])
        self.assertEqual([p["id"] for p in venues[0]["archived_papers"]], ["p1"])

        # Archived papers do not consume the 50-paper active quota.
        cfg = self.app.state.store.data["config"]
        for i in range(ACTIVE_LIMIT):
            pid = f"arch_{i}"
            cfg["papers"].append(pid)
            cfg.setdefault("paper_states", {})[pid] = {"status": "archived", "archived_at": NOW, "outcome": "completed", "archive_note": "", "archived_by": "manual"}
        self.app.state.store.save()
        with patch("app.monitor_web.detect_paper", return_value={"id": "extra_active", "title": "Extra", "venue": "Example 2027"}):
            token = self.post("monitors/preview", {"url": "extra_active"}).json()["preview_token"]
            self.assertEqual(self.post("monitors", {"preview_token": token}).status_code, 200)

    def test_single_paper_sync_updates_snapshot_without_restarting_worker(self):
        self._seed_papers(["p1"])
        self.start.reset_mock()

        def fake_sync(pid, env, *, silent=False):
            db = worker.connect(str(Path(self.tmp.name) / "monitor.sqlite3"))
            try:
                worker.observe(db, pid, make_snapshot(pid, score="9: Strong Accept"), silent=silent)
                db.execute("INSERT OR REPLACE INTO checks VALUES (?, ?, 0)", (pid, NOW))
                db.commit()
            finally:
                db.close()
            return {"ok": True, "paper_id": pid, "checked_at": NOW, "visible_notes": 2, "changed": True, "notified": not silent, "silent_resync": silent}

        with patch("app.monitor_web.sync_single_paper", side_effect=fake_sync) as sync_mock:
            res = self.post("monitors/p1/check", {})
        self.assertEqual(res.status_code, 200, res.text)
        sync_mock.assert_called_once()
        # Critical requirement: single-paper sync must NOT restart the whole worker!
        self.start.assert_not_called()
        body = res.json()
        self.assertEqual(body["monitor"]["score_summary"]["average"], 9)
        self.assertEqual(body["details"]["score_summary"]["average"], 9)

        # Archived paper cannot be synced until unarchived.
        self.assertEqual(self.post("monitors/p1/archive", {}).status_code, 200)
        self.assertEqual(self.post("monitors/p1/check", {}).status_code, 400)
        self.assertEqual(self.post("monitors/missing/check", {}).status_code, 404)

    def test_check_paper_once_and_purge_snapshot_remove(self):
        self._seed_papers(["p1"])
        db_path = str(Path(self.tmp.name) / "monitor.sqlite3")
        db = worker.connect(db_path)
        try:
            fake_root = MagicMock(domain=VENUE)
            fake_root.to_json.return_value = {"id": "p1", "content": {"venueid": {"value": VENUE}}}
            fake_client = MagicMock()
            fake_client.get_all_invitations.return_value = []
            fake_client.get_invitations.return_value = []
            with patch.object(worker, "fetch_snapshot", return_value=(make_snapshot("p1", score="8: Accept"), fake_client, fake_root)), \
                    patch("app.conference_schedules.refresh_shared"):
                res = worker.check_paper_once(db, "p1")
            self.assertEqual(res["paper_id"], "p1")
            self.assertTrue(res["changed"])
            self.assertEqual(db.execute("SELECT failures FROM checks WHERE paper='p1'").fetchone()[0], 0)
        finally:
            db.close()

        # Remove with purge_snapshot=True cleans SQLite state too.
        rem = self.post("monitors/p1/remove", {"purge_snapshot": True})
        self.assertEqual(rem.status_code, 200)
        db = worker.connect(db_path)
        try:
            self.assertEqual(db.execute("SELECT count(*) FROM snapshots WHERE paper='p1'").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT count(*) FROM checks WHERE paper='p1'").fetchone()[0], 0)
        finally:
            db.close()


if __name__ == "__main__":
    unittest.main()
