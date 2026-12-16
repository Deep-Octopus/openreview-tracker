from copy import deepcopy
from datetime import datetime
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from app import milestone_reminders as r
from app import paper_progress as p
from app import feishu_worker as w
from app.feishu_cards import decode_card

NOW = datetime.fromisoformat("2026-11-03T09:00:00+08:00").timestamp()
VENUE = "Example.org/2027/Conference"


class Reminders(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = str(Path(self.tmp.name) / "state.sqlite3")
        self.db = w.connect(self.path)
        self.runtime = {"enabled": True, "config": {
            "papers": ["paper"], "webhook": "fixture", "feishu_enabled": True, "language": "zh-CN",
            "paper_metadata": {"paper": {"title": "A <safe> paper", "venue": "Example 2027", "venue_id": VENUE}}}}
        self.db.execute("INSERT INTO snapshots VALUES (?,?)", ("paper", json.dumps({
            "paper": {"id": "paper", "content": {"title": "A paper", "venueid": VENUE}}})))
        self.event = {"key": "decision", "label": "录用决定公布", "precision": "timestamp",
                      "at": NOW + 2 * 86400, "source": "manual"}
        self.calendar()

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def calendar(self, events=None):
        p._save(self.db, "venue", VENUE, {"events": [self.event] if events is None else events}, NOW, 21600)
        self.db.commit()

    def tick(self, now):
        r.tick(self.db, self.runtime, now)

    def queued(self):
        return self.db.execute("SELECT id,body FROM outbox").fetchall()

    def send(self, now, sender=None):
        messages = []
        with patch.object(w.stop, "wait"):
            w.deliver(self.db, sender=sender or messages.append, now=now)
        return messages

    def test_default_offsets_and_crossings_exactly_once_after_restart(self):
        self.assertEqual(r.settings({})["lead_minutes"], [1440, 60])
        self.tick(NOW)
        first = self.event["at"] - 86400
        self.tick(first - 1)
        self.assertEqual(self.queued(), [])
        self.tick(first)
        self.assertEqual(len(self.queued()), 1)
        self.tick(first + 1)
        self.assertEqual(len(self.queued()), 1)
        body = self.send(first)[0]
        card = decode_card(body)
        self.assertEqual(card["schema"], "2.0")
        self.assertIn("1 天", body)
        self.assertIn("A &lt;safe&gt; paper", body)
        self.db.close()
        self.db = w.connect(self.path)
        self.tick(first + 10)
        self.assertEqual(self.queued(), [])
        self.tick(self.event["at"] - 3600)
        self.assertEqual(len(self.queued()), 1)
        self.assertIn("1 小时", self.send(self.event["at"] - 3600)[0])
        self.assertEqual(self.db.execute("SELECT count(*) FROM milestone_reminders WHERE status='sent'").fetchone()[0], 2)

    def test_new_activation_inside_final_hour_does_not_replay(self):
        self.tick(self.event["at"] - 1800)
        self.assertEqual(self.queued(), [])
        self.assertEqual(self.db.execute("SELECT DISTINCT status FROM milestone_reminders").fetchall(), [("skipped",)])

    def test_short_outage_recovers_but_long_outage_skips(self):
        self.tick(NOW)
        first = self.event["at"] - 86400
        self.tick(first + 299)
        self.assertEqual(len(self.send(first + 299)), 1)
        self.tick(self.event["at"] - 3600 + 300)
        self.assertEqual(self.queued(), [])

    def test_failed_transport_retries_without_duplicate_then_expires(self):
        self.tick(NOW)
        due = self.event["at"] - 86400
        self.tick(due)
        def fail(_): raise RuntimeError("fixture transport unavailable")
        self.send(due, fail)
        self.tick(due + 10)
        self.assertEqual(len(self.queued()), 1)
        self.assertEqual(self.send(due + 10), [])
        self.assertEqual(len(self.send(due + 30)), 1)
        self.tick(self.event["at"] - 3600)
        self.assertEqual(len(self.queued()), 1)
        self.assertEqual(self.send(self.event["at"] - 3600 + 300), [])
        self.assertEqual(self.queued(), [])

    def test_queue_is_invalidated_by_disable_pause_paper_delete_and_feishu_disable(self):
        for change in ("reminders", "pause", "remove", "feishu", "webhook"):
            with self.subTest(change=change):
                self.db.execute("DELETE FROM milestone_reminders")
                self.db.execute("DELETE FROM outbox")
                self.db.commit()
                runtime = deepcopy(self.runtime)
                self.tick(NOW)
                due = self.event["at"] - 86400
                self.tick(due)
                self.assertEqual(len(self.queued()), 1)
                if change == "reminders": self.runtime["config"]["reminders"] = {"enabled": False}
                if change == "pause": self.runtime["enabled"] = False
                if change == "remove": self.runtime["config"]["papers"] = []
                if change == "feishu": self.runtime["config"]["feishu_enabled"] = False
                if change == "webhook": self.runtime["config"]["webhook"] = ""
                self.tick(due + 1)
                self.assertEqual(self.queued(), [])
                self.runtime = runtime

    def test_changed_or_removed_calendar_cancels_queued_and_rearms_new_future(self):
        self.tick(NOW)
        due = self.event["at"] - 86400
        self.tick(due)
        self.event["at"] += 86400
        self.calendar()
        self.tick(due + 1)
        self.assertEqual(self.queued(), [])
        self.tick(due + 86400)
        self.assertEqual(len(self.queued()), 1)
        self.calendar([])
        self.tick(due + 86401)
        self.assertEqual(self.queued(), [])

    def test_changed_offsets_cancel_old_queue_without_restarting_monitor(self):
        self.tick(NOW)
        due = self.event["at"] - 86400
        self.tick(due)
        self.runtime["config"]["reminders"] = {"lead_minutes": [30]}
        self.tick(due + 1)
        self.assertEqual(self.queued(), [])
        self.tick(self.event["at"] - 1800)
        self.assertEqual(len(self.queued()), 1)

    def test_only_next_node_and_separate_papers_share_calendar(self):
        self.runtime["config"]["papers"].append("second")
        self.runtime["config"]["paper_metadata"]["second"] = {"venue_id": VENUE}
        self.db.execute("INSERT INTO snapshots VALUES ('second',?)", (json.dumps({"second": {"id": "second"}}),))
        later = dict(self.event, key="meta_release", at=self.event["at"] + 86400)
        self.calendar([self.event, later])
        self.tick(NOW)
        self.assertEqual(self.db.execute("SELECT count(*) FROM milestone_reminders").fetchone()[0], 4)
        self.tick(self.event["at"] - 86400)
        self.assertEqual(len(self.queued()), 2)

    def test_terminal_paper_cancels_reminder(self):
        self.tick(NOW)
        self.tick(self.event["at"] - 86400)
        snap = {"paper": {"id": "paper"}, "decision": {"id": "decision", "invitations": ["V/-/Decision"], "content": {"decision": "Accept"}}}
        self.db.execute("UPDATE snapshots SET body=?", (json.dumps(snap),))
        self.db.commit()
        self.tick(self.event["at"] - 86400 + 1)
        self.assertEqual(self.queued(), [])

    def test_date_only_reference_is_explicit_shanghai_even_for_aoe(self):
        self.event = {"key": "decision", "label": "决定", "precision": "date",
                      "date": "2026-11-06", "timezone": "AoE", "source": "official"}
        self.calendar()
        prefs = {"date_only_time": "10:30"}
        target = r.target_time(self.event, prefs)
        self.assertEqual(target, datetime.fromisoformat("2026-11-06T10:30:00+08:00").timestamp())
        self.runtime["config"]["reminders"] = prefs
        self.tick(NOW)
        self.tick(target - 86400)
        body = self.send(target - 86400)[0]
        for text in ("提醒参考时间", "不是会议截止或公布时刻", "10:30", "AoE"):
            self.assertIn(text, body)

    def test_reference_clock_change_invalidates_existing_cards(self):
        self.event = {"key": "decision", "label": "决定", "precision": "date",
                      "date": "2026-11-06", "source": "official"}
        self.calendar()
        target = r.target_time(self.event, r.settings({}))
        self.tick(NOW)
        self.tick(target - 86400)
        self.runtime["config"]["reminders"] = {"date_only_time": "11:00"}
        self.tick(target - 86400 + 1)
        self.assertEqual(self.queued(), [])
        self.tick(target - 86400 + 7200)
        self.assertEqual(len(self.queued()), 1)

    def test_close_thresholds_do_not_burst_after_outage(self):
        self.runtime["config"]["reminders"] = {"lead_minutes": [2, 1]}
        self.tick(NOW)
        self.tick(self.event["at"] - 50)
        self.assertEqual(len(self.queued()), 1)
        self.assertIn("1 分钟", self.queued()[0][1])

    def test_enqueue_transaction_rolls_back_if_card_build_fails(self):
        self.tick(NOW)
        with patch.object(r, "reminder_card", side_effect=ValueError("fixture")):
            with self.assertRaises(ValueError):
                self.tick(self.event["at"] - 86400)
        self.assertEqual(self.queued(), [])
        self.assertEqual(self.db.execute("SELECT count(*) FROM milestone_reminders WHERE status='queued'").fetchone()[0], 0)

    def test_dispatcher_sends_without_waiting_for_paper_poll_or_network_reads(self):
        self.tick(NOW)
        due = self.event["at"] - 86400
        received = threading.Event()
        messages = []
        original_deliver = w.deliver
        def sender(body):
            messages.append(body)
            received.set()
            w.stop.set()
        def deliver(db):
            original_deliver(db, sender=sender, now=due)
        with patch.dict(os.environ, {"FEISHU_WEBHOOK_URL": "fixture"}), \
                patch.object(r, "read_runtime", return_value=self.runtime), \
                patch.object(w.time, "time", return_value=due), \
                patch.object(w, "deliver", side_effect=deliver), \
                patch.object(w, "fetch_snapshot") as fetch:
            thread = threading.Thread(target=w.notification_loop, args=(self.path,))
            thread.start()
            try:
                self.assertTrue(received.wait(3), "Independent dispatcher must send a due reminder")
                fetch.assert_not_called()
                self.assertEqual(len(messages), 1)
            finally:
                w.stop.set()
                w.notification_ready.set()
                thread.join(3)
                w.stop.clear()
            self.assertFalse(thread.is_alive())
