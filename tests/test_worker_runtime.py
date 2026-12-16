"""Run the real worker loop in subprocesses against a local Feishu HTTP fixture."""
import base64
from contextlib import closing
import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest


RUNNER = '''
import json, os, sys, threading
from pathlib import Path
from urllib.request import Request, urlopen
from app import feishu_worker as w
def fixture_snapshot(pid, with_context=False):
    data = json.loads(Path(os.environ['FIXTURE_SNAPSHOT']).read_text())
    return (data, None, None) if with_context else data
w.fetch_snapshot = fixture_snapshot
def fixture_transport(request, timeout):
    replacement = Request(os.environ['FIXTURE_FEISHU'], data=request.data,
                          headers=dict(request.header_items()), method='POST')
    return urlopen(replacement, timeout=timeout)
w.urlopen = fixture_transport
sys.argv = ['worker']
threading.Timer(2, w.stop.set).start()
w.main()
'''


class WorkerRuntimeTests(unittest.TestCase):
    def test_monitor_without_notification_source_keeps_baseline_and_queue(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "snapshot.json"
            path.write_text(json.dumps({"paper": {"id": "paper", "content": {"title": "Public paper"}}}))
            dbpath = str(Path(tmp) / "state.sqlite3")
            env = os.environ.copy()
            env.update(PAPER_IDS="paper", STATE_DB=dbpath, FEISHU_WEBHOOK_URL="",
                       FIXTURE_SNAPSHOT=str(path), FIXTURE_FEISHU="http://127.0.0.1:1")
            result = subprocess.run([sys.executable, "-c", RUNNER], env=env,
                                    capture_output=True, text=True, timeout=15)
            self.assertEqual(result.returncode, 0, result.stderr)
            with closing(sqlite3.connect(dbpath)) as db:
                self.assertEqual(db.execute("SELECT count(*) FROM snapshots").fetchone()[0], 1)
                self.assertEqual(db.execute("SELECT attempts FROM outbox").fetchone()[0], 0)

    def test_restart_preserves_failure_counter_and_redacted_diagnostics(self):
        from app.feishu_worker import connect
        from app.check_diagnostics import latest
        runner = """
import sys,threading
from app import feishu_worker as w
from app.openreview_sessions import RequestFailure
def fail(*args,**kwargs):
    raise RequestFailure('permission','/notes',403,error_type='OpenReviewException')
w.fetch_snapshot=fail
sys.argv=['worker']
threading.Timer(2,w.stop.set).start()
w.main()
"""
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp)/'state.sqlite3')
            with closing(connect(path)) as db, db:
                db.execute('INSERT INTO checks VALUES (?, ?, ?)',('paper',1000,2))
            env=os.environ.copy()
            env.update(PAPER_IDS='paper',STATE_DB=path,FEISHU_WEBHOOK_URL='',POLL_INTERVAL_SECONDS='1800',
                       OPENREVIEW_USERNAME='',OPENREVIEW_PASSWORD='')
            result=subprocess.run([sys.executable,'-c',runner],env=env,capture_output=True,text=True,timeout=15)
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertIn('endpoint=/notes HTTP=403 retry_in=1800s',result.stderr)
            with closing(sqlite3.connect(path)) as db:
                self.assertEqual(db.execute('SELECT failures FROM checks').fetchone()[0],3)
                self.assertEqual(latest(db)['paper']['http_status'],403)
                self.assertEqual(db.execute('SELECT count(*) FROM outbox').fetchone()[0],1)

    def test_worker_skips_same_account_papers_in_round_on_mfa_required(self):
        runner = """
import json, os, sys, threading
from pathlib import Path
from app import feishu_worker as w
from app.openreview_sessions import MfaRequired
called = []
def fail_mfa(pid, with_context=False):
    called.append(pid)
    raise MfaRequired({})
w.fetch_snapshot = fail_mfa
sys.argv = ['worker']
threading.Timer(1.5, w.stop.set).start()
w.main()
Path(os.environ['CALLED_LOG']).write_text(json.dumps(called))
"""
        with tempfile.TemporaryDirectory() as tmp:
            from app.monitor_web import Store
            from app.monitor_accounts import save_account
            store = Store(tmp)
            cfg = {"papers": ["p1", "p2", "p3"], "paper_accounts": {}}
            acct1 = save_account(cfg, "user1@example.org", "pw1")
            acct2 = save_account(cfg, "user2@example.org", "pw2")
            cfg["paper_accounts"] = {"p1": acct1, "p2": acct1, "p3": acct2}
            store.data["config"] = cfg
            store.save()
            called_log = Path(tmp) / "called.json"
            env = store.environment()
            env.update(PAPER_IDS="p1,p2,p3", POLL_INTERVAL_SECONDS="1800", CALLED_LOG=str(called_log))
            result = subprocess.run([sys.executable, "-c", runner], env=env, capture_output=True, text=True, timeout=15)
            self.assertEqual(result.returncode, 0, result.stderr)
            called = json.loads(called_log.read_text())
            # p1 and p2 share acct1 -> p2 is skipped after p1 hits mfa_required; p3 uses acct2 so it still runs.
            self.assertEqual(called, ["p1", "p3"])

    def test_real_loop_http_signing_restart_dedup_and_durable_retry(self):
        accepted = []
        failures = []
        invalid_signatures = []

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                expected = base64.b64encode(hmac.new(
                    (data["timestamp"] + "\nfixture-secret").encode(), b"", hashlib.sha256).digest()).decode()
                if data["sign"] != expected:
                    invalid_signatures.append(data)
                code = 19021 if failures else 0
                if not code:
                    if data.get("msg_type") != "interactive" or data.get("card", {}).get("schema") != "2.0":
                        invalid_signatures.append("Expected interactive schema 2.0 card")
                    accepted.append(json.dumps(data["card"], ensure_ascii=False))
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({"code": code}).encode())

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "snapshot.json"
                dbpath = str(Path(tmp) / "state.sqlite3")
                data = {"paper": {"id": "paper", "content": {"title": "Fixture"}},
                        "review": {"id": "review", "content": {"rating": "6"},
                                   "invitations": ["Venue/-/Official_Review"], "signatures": ["Venue/Reviewer_A"]}}
                path.write_text(json.dumps(data))
                env = os.environ.copy()
                env.update(PAPER_IDS="paper", STATE_DB=dbpath, FEISHU_SECRET="fixture-secret",
                           FEISHU_WEBHOOK_URL="https://open.feishu.cn/open-apis/bot/v2/hook/fixture",
                           FIXTURE_FEISHU=f"http://127.0.0.1:{server.server_port}",
                           FIXTURE_SNAPSHOT=str(path),
                           MONITOR_LANGUAGE="zh-CN")

                def run_worker():
                    run = subprocess.run([sys.executable, "-c", RUNNER], env=env,
                                         capture_output=True, text=True, timeout=15)
                    self.assertEqual(run.returncode, 0, run.stderr)

                run_worker()
                self.assertEqual(len(accepted), 1)
                self.assertIn("监控已就绪", accepted[0])
                run_worker()
                self.assertEqual(len(accepted), 1, "Unchanged baseline must not resend after restart")
                data["review"]["content"]["rating"] = "8"
                path.write_text(json.dumps(data))
                failures.append(True)
                run_worker()
                with closing(sqlite3.connect(dbpath)) as db, db:
                    self.assertEqual(db.execute("SELECT count(*) FROM outbox").fetchone()[0], 1)
                    self.assertEqual(db.execute("SELECT failures FROM checks").fetchone()[0], 0)
                    db.execute("UPDATE outbox SET next_try=0")
                failures.clear()
                run_worker()
                self.assertEqual(len(accepted), 2)
                self.assertIn("6 → 8", accepted[-1])
                self.assertEqual(invalid_signatures, [])
                with closing(sqlite3.connect(dbpath)) as db:
                    self.assertEqual(db.execute("SELECT count(*) FROM outbox").fetchone()[0], 0)
                    self.assertIsNotNone(db.execute("SELECT value FROM meta WHERE key='heartbeat'").fetchone())
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)


if __name__ == "__main__":
    unittest.main()
