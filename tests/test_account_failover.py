"""Unit and integration tests for automatic account failover, visibility guard,
negative probe cooldown, and cross-process Store hot-reload concurrency."""
import base64
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app import account_failover as af
from app import feishu_worker as w
from app import openreview_sessions as sessions
from app.check_diagnostics import latest as latest_check_errors, record as record_error
from app.monitor_accounts import persist_paper_failover, read_settings_payload, save_account
from app.monitor_web import Store, create_app
from app.openreview_sessions import MfaRequired, ReadClient, RequestFailure, SessionPool


def make_jwt(exp, label="tok"):
    body = base64.urlsafe_b64encode(json.dumps({"exp": exp, "sub": label}).encode()).decode().rstrip("=")
    return f"hdr.{body}.sig"


class FakeNote:
    def __init__(self, nid, forum, content=None, invitations=None, signatures=None, replyto=None):
        self.id = nid
        self.forum = forum
        self.content = content or {}
        self.invitations = invitations or []
        self.signatures = signatures or []
        self.replyto = replyto

    def to_json(self):
        payload = {
            "id": self.id,
            "content": self.content,
            "invitations": self.invitations,
            "signatures": self.signatures,
        }
        if self.replyto is not None:
            payload["replyto"] = self.replyto
        return payload


class FakeOpenReviewClient:
    """Minimal stand-in for MonitoredClient that tracks /login and note reads."""

    def __init__(self, *, notes_map, token_value=None, identity=None):
        self.notes_map = notes_map
        self.token = token_value
        self.identity = identity
        self.last_request = None
        self.login_not_before = 0
        self.request_lock = threading.RLock()

    def get_note(self, pid):
        item = self.notes_map.get((self.identity, pid))
        if isinstance(item, Exception):
            raise item
        if not item:
            raise RequestFailure("permission", "/notes", 403)
        return item[0]

    def get_all_notes(self, forum):
        item = self.notes_map.get((self.identity, forum))
        if isinstance(item, Exception):
            raise item
        return list(item)


def make_private_notes(pid, *, with_review=True, with_meta=False, with_decision=False, extra_review=False):
    notes = [
        FakeNote(
            pid,
            pid,
            content={"title": {"value": f"Paper {pid}"}, "venue": {"value": "ICLR 2027"}},
        )
    ]
    if with_review:
        notes.append(
            FakeNote(
                f"{pid}-rev1",
                pid,
                replyto=pid,
                content={"rating": {"value": "7: Accept"}},
                invitations=["ICLR.cc/2027/Conference/Submission1/-/Official_Review"],
                signatures=["ICLR.cc/2027/Conference/Submission1/Reviewer_A"],
            )
        )
    if extra_review:
        notes.append(
            FakeNote(
                f"{pid}-rev2",
                pid,
                replyto=pid,
                content={"rating": {"value": "8: Strong Accept"}},
                invitations=["ICLR.cc/2027/Conference/Submission1/-/Official_Review"],
                signatures=["ICLR.cc/2027/Conference/Submission1/Reviewer_B"],
            )
        )
    if with_meta:
        notes.append(
            FakeNote(
                f"{pid}-meta1",
                pid,
                replyto=pid,
                content={"metareview": {"value": "Solid work"}},
                invitations=["ICLR.cc/2027/Conference/Submission1/-/Meta_Review"],
                signatures=["ICLR.cc/2027/Conference/Submission1/Area_Chair"],
            )
        )
    if with_decision:
        notes.append(
            FakeNote(
                f"{pid}-dec1",
                pid,
                replyto=pid,
                content={"decision": {"value": "Accept"}},
                invitations=["ICLR.cc/2027/Conference/Submission1/-/Decision"],
                signatures=["ICLR.cc/2027/Conference/Program_Chairs"],
            )
        )
    return notes


def snapshot_from_notes(notes):
    return {n.id: w.normalize(n.to_json()) for n in notes}


class AccountFailoverUnitTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.db_path = str(self.root / "monitor.sqlite3")
        self.db = w.connect(self.db_path)
        self.addCleanup(self.db.close)
        self.now = 1_700_000_000.0

    def _seed_store(self, accounts_spec, papers, paper_accounts, *, default_index=0):
        store = Store(self.root)
        cfg = {
            "papers": list(papers),
            "paper_accounts": {},
            "accounts": {},
            "interval": 300,
        }
        ids = []
        for spec in accounts_spec:
            aid = save_account(
                cfg,
                spec["username"],
                spec["password"],
                totp_secret=spec.get("totp_secret"),
            )
            ids.append(aid)
        if ids and default_index is not None:
            cfg["default_account_id"] = ids[default_index]
        for pid, idx in paper_accounts.items():
            cfg["paper_accounts"][pid] = None if idx is None else ids[idx]
        store.data["config"] = cfg
        store.data["enabled"] = True
        store.save()
        return store, ids

    def _seed_session_cache(self, pool, *, sessions_by_cred=None, accounts_by_cred=None, global_login_not_before=0):
        with pool._locked_cache(str(self.root)) as cache:
            for (user, pw), exp in (sessions_by_cred or {}).items():
                key = pool.credential_key(user, pw)
                cache.setdefault("sessions", {})[key] = {
                    "token": make_jwt(exp, f"tok-{user}-{exp}"),
                    "expires": float(exp),
                }
            for (user, pw), meta in (accounts_by_cred or {}).items():
                key = pool.credential_key(user, pw)
                cache.setdefault("accounts", {})[key] = dict(meta)
            if global_login_not_before:
                cache["global_login_not_before"] = float(global_login_not_before)

    def test_1_mfa_primary_failover_to_tier1_cached_session_zero_login_and_snapshot_reuse(self):
        """Scenario 1: Primary hits mfa_required -> Tier 1 cached backup (0 /login),
        persists paper_accounts & metadata, reuses snapshot without duplicate fetch, clears errors."""
        _, (acct1, acct2) = self._seed_store(
            [
                {"username": "primary@example.org", "password": "pw1"},
                {"username": "backup@example.org", "password": "pw2"},
            ],
            papers=["paperA"],
            paper_accounts={"paperA": 0},
        )
        # Seed prior snapshot with 1 review + prior failure & unresolved check_error
        prev_notes = make_private_notes("paperA", with_review=True)
        w.observe(self.db, "paperA", snapshot_from_notes(prev_notes), silent=True)
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO checks VALUES ('paperA', ?, 2)", (self.now - 300,))
            record_error(
                self.db,
                "paperA",
                {"category": "mfa_required", "endpoint": "/login", "http_status": 200, "retry_after": None, "error_type": "MFABlocked"},
                self.now - 60,
            )

        updated_notes = make_private_notes("paperA", with_review=True, extra_review=True)
        login_calls = []
        note_reads = []
        tok_backup = make_jwt(self.now + 7200, "backup-cached-tok")

        def factory(**kwargs):
            if kwargs.get("username"):
                login_calls.append(kwargs["username"])
                raise AssertionError("Must not call /login when primary is MFA-blocked and backup has valid session")
            tok = kwargs.get("token")
            if tok == tok_backup:
                client = FakeOpenReviewClient(
                    notes_map={("backup", "paperA"): updated_notes},
                    token_value=tok_backup,
                    identity="backup",
                )
                orig_get_note = client.get_note

                def tracked_get_note(pid):
                    note_reads.append(("backup", pid))
                    return orig_get_note(pid)

                client.get_note = tracked_get_note
                return client
            raise RequestFailure("permission", "/notes", 403)

        pool = SessionPool(factory=factory, clock=lambda: self.now)
        with pool._locked_cache(str(self.root)) as cache:
            k1 = pool.credential_key("primary@example.org", "pw1")
            k2 = pool.credential_key("backup@example.org", "pw2")
            cache["accounts"][k1] = {"mfa_required": True, "has_mfa": True, "mfa_since": self.now - 100}
            cache["sessions"][k2] = {"token": tok_backup, "expires": self.now + 7200}

        with patch.dict(os.environ, {"MONITOR_SETTINGS_DIR": str(self.root)}), \
             patch.object(sessions, "POOL", pool), \
             patch.object(af, "POOL", pool):
            summary = w.check_paper_once(self.db, "paperA", silent=False, refresh_calendar=False)

        # 0 /login calls across the entire check + failover!
        self.assertEqual(login_calls, [])
        # Backup read OpenReview exactly ONCE (reused directly for observe(), no duplicate fetch)
        self.assertEqual(note_reads, [("backup", "paperA")])
        self.assertTrue(summary["changed"])
        self.assertEqual(summary["visible_notes"], 3)
        self.assertIn("account_failover", summary)
        self.assertEqual(summary["account_failover"]["from_account_id"], acct1)
        self.assertEqual(summary["account_failover"]["to_account_id"], acct2)
        self.assertEqual(summary["account_failover"]["from_label"], "primary@example.org")
        self.assertEqual(summary["account_failover"]["to_label"], "backup@example.org")
        self.assertEqual(summary["account_failover"]["reason"], "mfa_required")

        # Persisted in settings.enc with no secrets in failover metadata
        data, _ = read_settings_payload(self.root, locked=True)
        self.assertEqual(data["config"]["paper_accounts"]["paperA"], acct2)
        fo_saved = data["config"]["paper_failovers"]["paperA"]
        self.assertEqual(fo_saved["to_account_id"], acct2)
        self.assertNotIn("pw1", json.dumps(fo_saved))
        self.assertNotIn("pw2", json.dumps(fo_saved))
        self.assertNotIn(tok_backup, json.dumps(fo_saved))

        # Failures cleared and check_errors marked resolved
        last_success, fail_count = self.db.execute(
            "SELECT last_success, failures FROM checks WHERE paper='paperA'"
        ).fetchone()
        self.assertIsNotNone(last_success)
        self.assertEqual(fail_count, 0)
        self.assertIsNotNone(latest_check_errors(self.db)["paperA"]["resolved_at"])
        # Snapshot updated with new review
        saved_snap = json.loads(
            self.db.execute("SELECT body FROM snapshots WHERE paper='paperA'").fetchone()[0]
        )
        self.assertIn("paperA-rev2", saved_snap)

    def test_2_mfa_primary_failover_to_tier2_non_mfa_safe_login(self):
        """Scenario 2: Primary mfa_required -> Tier 2 non-2FA, non-cooled backup logs in safely
        with interactive=False; known-2FA-without-TOTP account is skipped with 0 /login."""
        _, (acct1, acct_mfa_no_totp, acct_plain) = self._seed_store(
            [
                {"username": "primary@example.org", "password": "pw1"},
                {"username": "mfa-only@example.org", "password": "pw_mfa"},
                {"username": "plain@example.org", "password": "pw_plain"},
            ],
            papers=["paperB"],
            paper_accounts={"paperB": 0},
        )
        prev_notes = make_private_notes("paperB", with_review=True)
        w.observe(self.db, "paperB", snapshot_from_notes(prev_notes), silent=True)

        login_calls = []
        tok_plain = make_jwt(self.now + 7200, "plain-new-tok")

        def factory(**kwargs):
            user = kwargs.get("username")
            if user:
                login_calls.append(user)
                if user == "plain@example.org":
                    return FakeOpenReviewClient(
                        notes_map={("plain", "paperB"): prev_notes},
                        token_value=tok_plain,
                        identity="plain",
                    )
                raise AssertionError(f"Unexpected /login for {user}")
            if kwargs.get("token") == tok_plain:
                return FakeOpenReviewClient(
                    notes_map={("plain", "paperB"): prev_notes},
                    token_value=tok_plain,
                    identity="plain",
                )
            raise RequestFailure("permission", "/notes", 403)

        pool = SessionPool(factory=factory, clock=lambda: self.now)
        self._seed_session_cache(
            pool,
            accounts_by_cred={
                ("primary@example.org", "pw1"): {"mfa_required": True, "has_mfa": True, "mfa_since": self.now - 50},
                # Known 2FA (has_mfa=True) without TOTP secret, even if mfa_required=False
                ("mfa-only@example.org", "pw_mfa"): {"mfa_required": False, "has_mfa": True},
            },
        )

        with patch.dict(os.environ, {"MONITOR_SETTINGS_DIR": str(self.root)}), \
             patch.object(sessions, "POOL", pool), \
             patch.object(af, "POOL", pool):
            summary = w.check_paper_once(self.db, "paperB", silent=False, refresh_calendar=False)

        # Only plain@example.org logged in; primary & mfa-only never sent /login!
        self.assertEqual(login_calls, ["plain@example.org"])
        self.assertEqual(summary["account_failover"]["to_account_id"], acct_plain)
        data, _ = read_settings_payload(self.root, locked=True)
        self.assertEqual(data["config"]["paper_accounts"]["paperB"], acct_plain)

    def test_3_backup_in_mfa_circuit_breaker_or_cooldown_skipped_with_zero_login(self):
        """Scenario 3: Backups under mfa_required, login_not_before, or totp_cooldown_until
        are all skipped with 0 /login requests."""
        _, (acct1, acct_mfa, acct_login_cd, acct_totp_cd) = self._seed_store(
            [
                {"username": "p@example.org", "password": "pw1"},
                {"username": "b_mfa@example.org", "password": "pw2"},
                {"username": "b_cd@example.org", "password": "pw3"},
                {"username": "b_totp@example.org", "password": "pw4", "totp_secret": "JBSWY3DPEHPK3PXP"},
            ],
            papers=["paperC"],
            paper_accounts={"paperC": 0},
        )
        # Seed a private review so Tier 3 public (403) also cannot take over
        w.observe(self.db, "paperC", snapshot_from_notes(make_private_notes("paperC", with_review=True)), silent=True)

        login_calls = []

        def factory(**kwargs):
            if kwargs.get("username"):
                login_calls.append(kwargs["username"])
                raise AssertionError(f"Circuit breaker violated for {kwargs['username']}")
            return FakeOpenReviewClient(notes_map={}, identity="public")

        pool = SessionPool(factory=factory, clock=lambda: self.now)
        self._seed_session_cache(
            pool,
            accounts_by_cred={
                ("p@example.org", "pw1"): {"mfa_required": True, "has_mfa": True},
                ("b_mfa@example.org", "pw2"): {"mfa_required": True, "has_mfa": True},
                ("b_cd@example.org", "pw3"): {"login_not_before": self.now + 600},
                ("b_totp@example.org", "pw4"): {"has_mfa": True, "totp_cooldown_until": self.now + 900},
            },
        )

        with patch.dict(os.environ, {"MONITOR_SETTINGS_DIR": str(self.root)}), \
             patch.object(sessions, "POOL", pool), \
             patch.object(af, "POOL", pool):
            with self.assertRaises(MfaRequired):
                w.check_paper_once(self.db, "paperC", silent=False, refresh_calendar=False)

        self.assertEqual(login_calls, [])
        data, _ = read_settings_payload(self.root, locked=True)
        self.assertEqual(data["config"]["paper_accounts"]["paperC"], acct1)

    def test_4_anti_downgrade_guard_blocks_review_loss_and_allows_valid_public_fallback(self):
        """Scenario 4: Candidates missing existing review/meta_review/decision are rejected
        without switching, polluting snapshots, or enqueuing false delete notifications.
        Public fallback succeeds only when guard passes."""
        _, (acct1, acct_partial) = self._seed_store(
            [
                {"username": "author@example.org", "password": "pw1"},
                {"username": "outsider@example.org", "password": "pw2"},
            ],
            papers=["paperPriv", "paperPub"],
            paper_accounts={"paperPriv": 0, "paperPub": 0},
        )
        # paperPriv already has 1 review + 1 meta_review + 1 decision
        full_priv_notes = make_private_notes("paperPriv", with_review=True, with_meta=True, with_decision=True)
        full_priv_snap = snapshot_from_notes(full_priv_notes)
        w.observe(self.db, "paperPriv", full_priv_snap, silent=True)

        # paperPub only has root note so far (0 reviews)
        pub_notes = make_private_notes("paperPub", with_review=False)
        w.observe(self.db, "paperPub", snapshot_from_notes(pub_notes), silent=True)

        # Clear any outbox items
        with self.db:
            self.db.execute("DELETE FROM outbox")

        # Outsider sees only 1 review (missing meta_review & decision); public sees only abstract (0 reviews)
        partial_priv_notes = make_private_notes("paperPriv", with_review=True, with_meta=False, with_decision=False)
        abstract_only_priv = make_private_notes("paperPriv", with_review=False)
        tok_outsider = make_jwt(self.now + 7200, "outsider-tok")

        def factory(**kwargs):
            if kwargs.get("token") == tok_outsider:
                return FakeOpenReviewClient(
                    notes_map={
                        ("outsider", "paperPriv"): partial_priv_notes,
                        ("outsider", "paperPub"): RequestFailure("permission", "/notes", 403),
                    },
                    token_value=tok_outsider,
                    identity="outsider",
                )
            if not kwargs.get("username") and not kwargs.get("token"):
                return FakeOpenReviewClient(
                    notes_map={
                        ("public", "paperPriv"): abstract_only_priv,
                        ("public", "paperPub"): pub_notes,
                    },
                    identity="public",
                )
            raise AssertionError(f"Unexpected login {kwargs}")

        pool = SessionPool(factory=factory, clock=lambda: self.now)
        with pool._locked_cache(str(self.root)) as cache:
            cache["accounts"][pool.credential_key("author@example.org", "pw1")] = {
                "mfa_required": True,
                "has_mfa": True,
            }
            cache["sessions"][pool.credential_key("outsider@example.org", "pw2")] = {
                "token": tok_outsider,
                "expires": self.now + 7200,
            }

        with patch.dict(os.environ, {"MONITOR_SETTINGS_DIR": str(self.root)}), \
             patch.object(sessions, "POOL", pool), \
             patch.object(af, "POOL", pool):
            # paperPriv: both outsider (missing meta/decision) and public (0 reviews) MUST be rejected!
            with self.assertRaises(MfaRequired):
                w.check_paper_once(self.db, "paperPriv", silent=False, refresh_calendar=False)
            # paperPub: outsider 403 -> Tier 3 public passes visibility guard -> switches to public (None)!
            pub_summary = w.check_paper_once(self.db, "paperPub", silent=False, refresh_calendar=False)

        data, _ = read_settings_payload(self.root, locked=True)
        # paperPriv untouched, snapshot intact, zero false deleted-review alerts in outbox!
        self.assertEqual(data["config"]["paper_accounts"]["paperPriv"], acct1)
        self.assertNotIn("paperPriv", data["config"].get("paper_failovers", {}))
        saved_priv = json.loads(
            self.db.execute("SELECT body FROM snapshots WHERE paper='paperPriv'").fetchone()[0]
        )
        self.assertEqual(saved_priv, full_priv_snap)
        self.assertEqual(self.db.execute("SELECT count(*) FROM outbox").fetchone()[0], 0)

        # paperPub switched cleanly to public (None)
        self.assertIsNone(data["config"]["paper_accounts"]["paperPub"])
        self.assertEqual(pub_summary["account_failover"]["to_account_id"], None)
        self.assertEqual(pub_summary["account_failover"]["to_label"], "公开访问")

    def test_5_negative_cooldown_suppresses_repeat_probes_and_unlocks_on_new_session_or_account(self):
        """Scenario 5: Failed failover enters 30m negative cooldown -> 0 repeat probes next round;
        new valid session on backup OR newly added account changes fingerprint and unlocks immediately.
        Also verifies non-auth errors never trigger failover."""
        store, (acct1, acct2) = self._seed_store(
            [
                {"username": "u1@example.org", "password": "pw1"},
                {"username": "u2@example.org", "password": "pw2"},
            ],
            papers=["paperD"],
            paper_accounts={"paperD": 0},
        )
        full_notes = make_private_notes("paperD", with_review=True)
        full_snap = snapshot_from_notes(full_notes)
        w.observe(self.db, "paperD", full_snap, silent=True)

        pool = SessionPool(clock=lambda: self.now)
        self._seed_session_cache(
            pool,
            accounts_by_cred={
                ("u1@example.org", "pw1"): {"mfa_required": True, "has_mfa": True},
                ("u2@example.org", "pw2"): {"mfa_required": True, "has_mfa": True},
            },
        )

        # Transient/non-auth errors must NEVER trigger failover
        probed = []

        def fake_fetcher(pid, creds, allow_login):
            probed.append((pid, creds, allow_login))
            raise RequestFailure("permission", "/notes", 403)

        for non_auth_cat in ("network", "timeout", "upstream", "rate_limit", "client_version", "not_found"):
            res = af.attempt_account_failover(
                self.db,
                "paperD",
                {"category": non_auth_cat, "http_status": 429 if non_auth_cat == "rate_limit" else 503},
                fetcher=fake_fetcher,
                directory=str(self.root),
                pool=pool,
                now=self.now,
            )
            self.assertIsNone(res)
        self.assertEqual(probed, [])

        # Round 1: mfa_required -> u2 is MFA-blocked so only Tier 3 public is probed -> fails -> cooldown set
        err = {"category": "mfa_required", "http_status": 200}
        res1 = af.attempt_account_failover(
            self.db, "paperD", err, fetcher=fake_fetcher, directory=str(self.root), pool=pool, now=self.now
        )
        self.assertIsNone(res1)
        self.assertEqual(len(probed), 1)  # Only public Tier 3 probed

        # Round 2 (5 minutes later, inside 30m cooldown): 0 probes!
        res2 = af.attempt_account_failover(
            self.db, "paperD", err, fetcher=fake_fetcher, directory=str(self.root), pool=pool, now=self.now + 300
        )
        self.assertIsNone(res2)
        self.assertEqual(len(probed), 1)

        # Now user completes 2FA for u2 -> new valid session in openreview-sessions.enc -> fingerprint changes!
        self._seed_session_cache(
            pool,
            sessions_by_cred={("u2@example.org", "pw2"): self.now + 7200},
            accounts_by_cred={("u2@example.org", "pw2"): {"mfa_required": False, "has_mfa": True}},
        )

        def succeeding_fetcher(pid, creds, allow_login):
            probed.append((pid, creds, allow_login))
            if creds == ("u2@example.org", "pw2"):
                self.assertFalse(allow_login)  # Tier 1 must use allow_login=False
                return full_snap, None, full_notes[0]
            raise RequestFailure("permission", "/notes", 403)

        # Round 3 (still within original 30m window, at +360s): fingerprint changed -> unlocked immediately!
        res3 = af.attempt_account_failover(
            self.db, "paperD", err, fetcher=succeeding_fetcher, directory=str(self.root), pool=pool, now=self.now + 360
        )
        self.assertIsNotNone(res3)
        self.assertEqual(res3["account_id"], acct2)
        self.assertEqual(res3["tier"], 1)
        self.assertEqual(len(probed), 2)
        # Cooldown cleared on success
        self.assertIsNone(
            self.db.execute("SELECT paper FROM failover_cooldowns WHERE paper='paperD'").fetchone()
        )

    def test_6_cross_process_store_hot_reload_and_concurrent_save_merge(self):
        """Scenario 6: Worker persists failover to settings.enc -> Web Store hot-reloads on
        /api/state & /api/monitors/{pid}/details without restart; subsequent unrelated web config
        edits (and even in-flight concurrent Store.save()) never roll back the failover."""
        app = create_app(str(self.root))
        with patch("app.monitor_web.Supervisor.restart"), TestClient(app) as client:
            headers = {"X-Monitor-Request": "1"}
            self.assertEqual(client.post("/api/setup", json={"password": "admin-password-123"}, headers=headers).status_code, 200)

            store = app.state.store
            with store.lock:
                cfg = store.data.setdefault("config", {})
                acct1 = save_account(cfg, "expired@example.org", "secret-pw-1")
                acct2 = save_account(cfg, "healthy@example.org", "secret-pw-2", totp_secret="JBSWY3DPEHPK3PXP")
                cfg["default_account_id"] = acct1
                cfg["papers"] = ["paperX"]
                cfg["paper_accounts"] = {"paperX": acct1}
                cfg["paper_metadata"] = {"paperX": {"id": "paperX", "title": "Paper X", "venue": "ICLR 2027"}}
                cfg["interval"] = 300
                store.data["enabled"] = True
                store.save()

            # Simulate separate worker process updating settings.enc via persist_paper_failover
            fo = persist_paper_failover(
                self.root,
                "paperX",
                expected_from_account_id=acct1,
                to_account_id=acct2,
                reason="mfa_required",
                switched_at=self.now,
            )
            self.assertIsNotNone(fo)

            # 1) Web /api/state and /api/monitors/paperX/details immediately see acct2 + account_failover!
            st = client.get("/api/state").json()
            mon = next(m for m in st["monitors"] if m["id"] == "paperX")
            self.assertEqual(mon["account_id"], acct2)
            self.assertEqual(mon["account_failover"]["to_account_id"], acct2)
            self.assertEqual(mon["account_failover"]["from_label"], "expired@example.org")
            self.assertEqual(mon["account_failover"]["to_label"], "healthy@example.org")

            det = client.get("/api/monitors/paperX/details").json()
            self.assertEqual(det["account_id"], acct2)
            self.assertEqual(det["account_label"], "healthy@example.org")
            self.assertEqual(det["account_failover"]["reason"], "mfa_required")
            # Zero secret leakage
            blob = json.dumps({"state": st, "details": det})
            self.assertNotIn("secret-pw-1", blob)
            self.assertNotIn("secret-pw-2", blob)
            self.assertNotIn("JBSWY3DPEHPK3PXP", blob)

            # 2) User updates an unrelated setting (/api/runtime) -> failover is preserved!
            r = client.post("/api/runtime", json={"interval": 600}, headers=headers)
            self.assertEqual(r.status_code, 200)
            st2 = client.get("/api/state").json()
            self.assertEqual(st2["interval"], 600)
            mon2 = next(m for m in st2["monitors"] if m["id"] == "paperX")
            self.assertEqual(mon2["account_id"], acct2)
            self.assertEqual(mon2["account_failover"]["to_account_id"], acct2)

            # 3) Hard race simulation: worker switches paperX to public AFTER Store read settings
            #    and BEFORE Store.save() commits an unrelated interval change!
            with store.lock:
                # Hold in-memory stale view (paperX -> acct2), modify unrelated interval=900
                store.data["config"]["interval"] = 900
                # Worker writes failover to disk while web holds store.lock (before store.save())
                fo2 = persist_paper_failover(
                    self.root,
                    "paperX",
                    expected_from_account_id=acct2,
                    to_account_id=None,
                    reason="authentication",
                    switched_at=self.now + 60,
                )
                self.assertIsNotNone(fo2)
                # Now web saves interval=900 -> 3-way merge MUST preserve BOTH interval=900 AND paperX -> None!
                store.save()

            data_after, _ = read_settings_payload(self.root, locked=True)
            self.assertEqual(data_after["config"]["interval"], 900)
            self.assertIsNone(data_after["config"]["paper_accounts"]["paperX"])
            self.assertEqual(data_after["config"]["paper_failovers"]["paperX"]["to_label"], "公开访问")

            # 4) Stale CAS in persist_paper_failover must never clobber a newer assignment
            stale = persist_paper_failover(
                self.root,
                "paperX",
                expected_from_account_id=acct1,
                to_account_id=acct2,
                reason="mfa_required",
                switched_at=self.now + 120,
            )
            self.assertIsNone(stale)

            # 5) Manual account transfer clears account_failover notice
            with patch("app.monitor_web.detect_paper", return_value={"id": "paperX", "title": "Paper X", "venue": "ICLR 2027"}):
                tr = client.post("/api/monitors/paperX/account", json={"account_id": acct1}, headers=headers)
                self.assertEqual(tr.status_code, 200)
            det_after = client.get("/api/monitors/paperX/details").json()
            self.assertEqual(det_after["account_id"], acct1)
            self.assertIsNone(det_after["account_failover"])

    def test_7_worker_loop_subprocess_failover_does_not_block_switched_or_healthy_accounts(self):
        """Scenario 7: Real feishu_worker.main() subprocess: p1 & p2 start on expired acct1,
        p3 starts on healthy acct2. In one round, p1 fails on acct1 -> switches to acct2,
        p2 directly fails over to acct2 without re-calling acct1, and p3 runs unblocked on acct2."""
        store, (acct1, acct2) = self._seed_store(
            [
                {"username": "u1@example.org", "password": "pw1"},
                {"username": "u2@example.org", "password": "pw2"},
            ],
            papers=["p1", "p2", "p3"],
            paper_accounts={"p1": 0, "p2": 0, "p3": 1},
        )
        # Seed valid session for acct2 so it is Tier 1 (0 /login)
        pool = SessionPool(clock=time.time)
        with pool._locked_cache(str(self.root)) as cache:
            k1 = pool.credential_key("u1@example.org", "pw1")
            k2 = pool.credential_key("u2@example.org", "pw2")
            cache["accounts"][k1] = {"mfa_required": True, "has_mfa": True, "mfa_since": time.time() - 60}
            cache["sessions"][k2] = {"token": make_jwt(time.time() + 7200, "u2-valid"), "expires": time.time() + 7200}

        calls_log = self.root / "calls.json"
        runner = """
import json, os, sys, threading
from pathlib import Path
from app import feishu_worker as w
from app.monitor_accounts import credentials_for_paper
from app.openreview_sessions import MfaRequired

calls = []
def stub_fetch(pid, with_context=False, *, credentials=None, allow_login=True):
    creds = credentials_for_paper(pid) if credentials is None else credentials
    calls.append({"pid": pid, "user": creds[0], "allow_login": allow_login})
    if creds[0] == "u1@example.org":
        raise MfaRequired({})
    if creds[0] == "u2@example.org":
        snap = {
            pid: {"id": pid, "content": {"title": {"value": f"Paper {pid}"}}},
            f"{pid}-r1": {"id": f"{pid}-r1", "content": {"rating": {"value": "7"}}, "invitations": ["V/-/Official_Review"]},
        }
        return (snap, None, None) if with_context else snap
    raise RuntimeError("unexpected")

w.fetch_snapshot = stub_fetch
sys.argv = ["worker"]
threading.Timer(4.0, w.stop.set).start()
w.main()
Path(os.environ["CALLS_LOG"]).write_text(json.dumps(calls))
"""
        env = store.environment()
        env.update(
            PAPER_IDS="p1,p2,p3",
            POLL_INTERVAL_SECONDS="1800",
            CALLS_LOG=str(calls_log),
        )
        result = subprocess.run(
            [sys.executable, "-c", runner],
            env=env,
            capture_output=True,
            text=True,
            timeout=15,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        calls = json.loads(calls_log.read_text())
        # Expected exact call sequence:
        # 1. p1 on u1 -> MfaRequired
        # 2. p1 failover probe on u2 (allow_login=False) -> succeeds & switches p1 to acct2
        # 3. p2 sees acct1 already blocked -> skips u1, directly probes u2 (allow_login=False) -> switches p2 to acct2
        # 4. p3 runs normally on u2 -> succeeds
        self.assertEqual(
            calls,
            [
                {"pid": "p1", "user": "u1@example.org", "allow_login": True},
                {"pid": "p1", "user": "u2@example.org", "allow_login": False},
                {"pid": "p2", "user": "u2@example.org", "allow_login": False},
                {"pid": "p3", "user": "u2@example.org", "allow_login": True},
            ],
        )

        # Store hot-reloads and reflects all three papers on acct2
        self.assertTrue(store.reload_if_changed())
        self.assertEqual(store.data["config"]["paper_accounts"], {"p1": acct2, "p2": acct2, "p3": acct2})
        self.assertEqual(store.data["config"]["paper_failovers"]["p1"]["to_account_id"], acct2)
        self.assertEqual(store.data["config"]["paper_failovers"]["p2"]["to_account_id"], acct2)
        with closing(sqlite3.connect(self.db_path)) as db:
            rows = dict(db.execute("SELECT paper, failures FROM checks").fetchall())
            self.assertEqual(rows, {"p1": 0, "p2": 0, "p3": 0})

    def test_8_permission_403_failover_new_account_unlocks_cooldown_and_guard_edge_cases(self):
        """HTTP 403/401 triggers failover; adding a new account unlocks negative cooldown;
        guard rejects mismatched review IDs and missing root note; Tier 2 allows TOTP-enabled has_mfa."""
        # Guard edge cases
        prev = snapshot_from_notes(make_private_notes("pG", with_review=True))
        self.assertFalse(af.validate_failover_snapshot("pG", {}, prev)[0])
        # Same count (1 review) but different review ID -> rejected
        swapped_id = snapshot_from_notes([
            FakeNote("pG", "pG", content={"title": {"value": "Paper pG"}}),
            FakeNote("pG-different-rev", "pG", replyto="pG",
                     content={"rating": {"value": "7"}},
                     invitations=["ICLR.cc/2027/Conference/Submission1/-/Official_Review"]),
        ])
        self.assertEqual(af.validate_failover_snapshot("pG", swapped_id, prev), (False, "missing_known_reviews"))
        # Superset (original review + new review) -> accepted
        superset = snapshot_from_notes(make_private_notes("pG", with_review=True, extra_review=True))
        self.assertEqual(af.validate_failover_snapshot("pG", superset, prev), (True, "ok"))

        # Tier 2 planning: has_mfa + TOTP (not mfa_required, not cooled) IS eligible, has_mfa without TOTP is NOT
        store, (acct1, acct_totp, acct_mfa_plain) = self._seed_store(
            [
                {"username": "u1@example.org", "password": "pw1"},
                {"username": "u_totp@example.org", "password": "pw2", "totp_secret": "JBSWY3DPEHPK3PXP"},
                {"username": "u_mfa_no_totp@example.org", "password": "pw3"},
            ],
            papers=["paper403"],
            paper_accounts={"paper403": 0},
        )
        pool = SessionPool(clock=lambda: self.now)
        self._seed_session_cache(
            pool,
            accounts_by_cred={
                ("u_totp@example.org", "pw2"): {"mfa_required": False, "has_mfa": True},
                ("u_mfa_no_totp@example.org", "pw3"): {"mfa_required": False, "has_mfa": True},
            },
        )
        cache = pool._read_cache(str(self.root))
        planned = af.plan_failover_candidates(store.data["config"], acct1, cache, self.now, pool=pool)
        self.assertEqual([c["account_id"] for c in planned], [acct_totp, None])
        self.assertEqual([c["tier"] for c in planned], [2, 3])

        # Permission 403 fails all current candidates -> enters negative cooldown
        full_notes = make_private_notes("paper403", with_review=True)
        full_snap = snapshot_from_notes(full_notes)
        w.observe(self.db, "paper403", full_snap, silent=True)

        probed = []

        def fetcher(pid, creds, allow_login):
            probed.append(creds[0])
            if creds[0] == "new_coauthor@example.org":
                return full_snap, None, full_notes[0]
            raise RequestFailure("permission", "/notes", 403)

        err_403 = {"category": "permission", "http_status": 403}
        self.assertIsNone(
            af.attempt_account_failover(
                self.db, "paper403", err_403, fetcher=fetcher, directory=str(self.root), pool=pool, now=self.now
            )
        )
        count_after_first = len(probed)
        self.assertGreater(count_after_first, 0)

        # Within cooldown -> 0 probes
        self.assertIsNone(
            af.attempt_account_failover(
                self.db, "paper403", err_403, fetcher=fetcher, directory=str(self.root), pool=pool, now=self.now + 120
            )
        )
        self.assertEqual(len(probed), count_after_first)

        # Adding a brand-new account changes fingerprint -> unlocks cooldown immediately!
        acct_new = save_account(store.data["config"], "new_coauthor@example.org", "pw_new")
        store.save()
        res = af.attempt_account_failover(
            self.db, "paper403", err_403, fetcher=fetcher, directory=str(self.root), pool=pool, now=self.now + 180
        )
        self.assertIsNotNone(res)
        self.assertEqual(res["account_id"], acct_new)
        self.assertEqual(res["failover"]["reason"], "permission")


if __name__ == "__main__":
    unittest.main()
