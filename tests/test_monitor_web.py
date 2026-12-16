from contextlib import closing
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from app.monitor_web import create_app, Store, _record_login_attempt
from app.feishu_worker import connect, observe


HEADERS = {"X-Monitor-Request": "1"}
PASSWORD = "local-test-password"
WEBHOOK = "https://open.feishu.cn/open-apis/bot/v2/hook/test-placeholder"


class WebTests(unittest.TestCase):
    def test_reminder_settings_auth_validation_persistence_without_worker_restart(self):
        self.assertEqual(self.post("reminders", {"enabled": False}).status_code, 401)
        self.setup_admin()
        initial = self.client.get("/api/state").json()["reminders"]
        self.assertEqual(initial, {"enabled": True, "lead_minutes": [1440, 60], "date_only_time": "09:00"})
        self.start.reset_mock()
        data = {"enabled": True, "lead_minutes": [30, 60, 30], "date_only_time": "08:30"}
        self.assertEqual(self.post("reminders", data).status_code, 200)
        self.start.assert_not_called()
        saved = Store(self.tmp.name).data["config"]["reminders"]
        self.assertEqual(saved["lead_minutes"], [60, 30])
        self.assertEqual(saved["date_only_time"], "08:30")
        self.assertEqual(self.client.get("/api/state").json()["reminders"], saved)
        for bad in ([], [0], [-1], [43201], [True], ["60"], [1.1], list(range(1, 10))):
            self.assertEqual(self.post("reminders", {**data, "lead_minutes": bad}).status_code, 422)
        for bad in ("24:00", "9:00", "09:60", "garbage"):
            self.assertEqual(self.post("reminders", {**data, "date_only_time": bad}).status_code, 422)

    def test_account_mfa_protected_and_safe(self):
        self.assertEqual(self.post('accounts/missing/auth', {'action':'status'}).status_code,401)
        self.setup_admin()
        account_id=self.post('accounts',{'username':'mfa-fixture','password':'fixture-value'}).json()['id']
        path='accounts/'+account_id+'/auth'
        from app.openreview_sessions import RequestFailure
        with patch('app.monitor_web.POOL.begin_auth',return_value={'status':'mfa_required','methods':['totp','emailOtp'],'challenge_id':'safe-id','expires_at':12345}) as start:
            result=self.post(path,{'action':'start'})
            self.assertEqual(result.status_code,200)
            self.assertNotIn('fixture-value',result.text)
            self.assertEqual(start.call_args.args[:2],('mfa-fixture','fixture-value'))
        with patch('app.monitor_web.POOL.mfa_action',side_effect=RequestFailure('mfa_invalid','/mfa/verify',401)):
            result=self.post(path,{'action':'verify','challenge_id':'safe-id','method':'totp','code':'123456'})
            self.assertEqual(result.status_code,400)  # upstream401 must not log admin out
            self.assertEqual(self.client.get('/api/state').status_code,200)
        with patch('app.monitor_web.POOL.mfa_action') as action:
            self.assertEqual(self.post(path,{'action':'verify','code':'not-digits'}).status_code,400)
            action.assert_not_called()
        self.assertEqual(self.post(path,{'action':'unknown'}).status_code,422)
        self.assertEqual(self.client.post('/api/'+path,json={'action':'start'}).status_code,403)
        self.assertEqual(self.post('accounts/missing/auth',{'action':'start'}).status_code,404)

    def test_429_structured_response_and_mfa_preserved_on_update_and_nonblocking_state(self):
        self.setup_admin()
        account_id = self.post('accounts', {'username': 'rl@example.org', 'password': 'pw1'}).json()['id']
        path = f'accounts/{account_id}/auth'
        from app.openreview_sessions import POOL, RequestFailure
        # Local cooldown 429 returns Retry-After header and structured metadata.
        with patch('app.monitor_web.POOL.begin_auth', side_effect=RequestFailure('rate_limit', '/login', 429, 42, 'LoginCooldown')):
            res = self.post(path, {'action': 'start'})
            self.assertEqual(res.status_code, 429)
            self.assertEqual(res.headers.get('retry-after'), '42')
            body = res.json()
            self.assertEqual(body['code'], 'rate_limit')
            self.assertEqual(body['endpoint'], '/login')
            self.assertEqual(body['retry_after'], 42)
            self.assertEqual(body['source'], 'local_cooldown')
            self.assertIn('本地冷却保护', body['detail'])
            self.assertIn('/login', body['detail'])
        # Upstream 429 on /mfa/verify distinguishes upstream vs local.
        with patch('app.monitor_web.POOL.mfa_action', side_effect=RequestFailure('rate_limit', '/mfa/verify', 429, 75, 'UpstreamRateLimit')):
            res = self.post(path, {'action': 'verify', 'challenge_id': 'c1', 'method': 'totp', 'code': '123456'})
            self.assertEqual(res.status_code, 429)
            self.assertEqual(res.headers.get('retry-after'), '75')
            body = res.json()
            self.assertEqual(body['endpoint'], '/mfa/verify')
            self.assertEqual(body['source'], 'upstream')
            self.assertIn('服务端限流', body['detail'])
        # Preview 429 also propagates Retry-After and structured fields.
        probe_429 = json.dumps({
            'ok': False, 'status': 429,
            'message': 'OpenReview 暂时限流（本地冷却保护），请在 35 秒后重新检测。（接口 /login，HTTP 429）',
            'error': {'category': 'rate_limit', 'endpoint': '/login', 'http_status': 429, 'retry_after': 35, 'error_type': 'LoginCooldown'},
        })
        from types import SimpleNamespace
        with patch('app.monitor_web.subprocess.run', return_value=SimpleNamespace(returncode=0, stdout=probe_429)):
            res = self.post('monitors/preview', {'url': 'paper1', 'account_id': account_id})
            self.assertEqual(res.status_code, 429)
            self.assertEqual(res.headers.get('retry-after'), '35')
            body = res.json()
            self.assertEqual(body['retry_after'], 35)
            self.assertEqual(body['endpoint'], '/login')
            self.assertEqual(body['source'], 'local_cooldown')
        # Marking account as has_mfa and updating password preserves mfa_required circuit breaker.
        with POOL._locked_cache(self.tmp.name) as cache:
            key = POOL.credential_key('rl@example.org', 'pw1')
            cache.setdefault('accounts', {})[key] = {'has_mfa': True, 'mfa_required': False}
        self.assertEqual(self.post(f'accounts/{account_id}', {'username': 'rl@example.org', 'password': 'pw2'}).status_code, 200)
        state_accounts = self.client.get('/api/state').json()['accounts']
        acct_state = next(a for a in state_accounts if a['id'] == account_id)
        self.assertTrue(acct_state['mfa_blocked'])
        self.assertTrue(acct_state['has_mfa'])
        self.assertEqual(acct_state['auth_status'], 'unverified')
        # Verify account_auth releases store.lock before network call so /api/state isn't blocked.
        import threading
        in_call = threading.Event()
        release_call = threading.Event()
        def slow_begin(*args, **kwargs):
            in_call.set()
            release_call.wait(timeout=3)
            return {'status': 'unverified'}
        with patch('app.monitor_web.POOL.begin_auth', side_effect=slow_begin):
            t = threading.Thread(target=lambda: self.post(path, {'action': 'start'}))
            t.start()
            self.assertTrue(in_call.wait(2))
            # While account_auth is blocked in network I/O, /api/state must still respond immediately.
            self.assertEqual(self.client.get('/api/state').status_code, 200)
            release_call.set()
            t.join(timeout=3)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.start_patch = patch("app.monitor_web.Supervisor.start")
        self.start = self.start_patch.start()
        self.app = create_app(self.tmp.name)
        self.client = TestClient(self.app)
        self.client.__enter__()

    def tearDown(self):
        self.client.__exit__(None, None, None)
        self.start_patch.stop()
        self.tmp.cleanup()

    def post(self, path, data):
        return self.client.post("/api/" + path, json=data, headers=HEADERS)

    def setup_admin(self):
        self.assertEqual(self.post("setup", {"password": PASSWORD}).status_code, 200)

    def settings(self):
        return {"papers": ["https://openreview.net/forum?id=paper"], "interval": 300,
                "webhook": WEBHOOK, "feishu_secret": "private-signature",
                "username": "person@example.com", "password": "private-password"}

    def test_initial_auth_setup_login_logout_and_csrf(self):
        self.assertEqual(self.client.get("/health").status_code, 200)
        self.assertEqual(self.client.get("/api/state").status_code, 401)
        self.assertEqual(self.client.post("/api/setup", json={"password": PASSWORD}).status_code, 403)
        self.setup_admin()
        self.assertEqual(self.post("setup", {"password": PASSWORD}).status_code, 409)
        response = self.client.get('/api/state')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['timezone'], 'Asia/Shanghai')
        self.assertIsInstance(response.json()['server_now'], (int, float))
        self.post("logout", {})
        self.assertEqual(self.client.get("/api/state").status_code, 401)
        self.assertEqual(self.post("login", {"password": "wrong-password"}).status_code, 401)
        self.assertEqual(self.post("login", {"password": PASSWORD}).status_code, 200)
        self.assertIn("httponly", self.post("login", {"password": PASSWORD}).headers["set-cookie"].lower())

    def test_save_secret_redaction_encryption_and_restart_persistence(self):
        self.setup_admin()
        self.assertEqual(self.post("settings", self.settings()).status_code, 200)
        body = self.client.get("/api/state").text
        for secret in (WEBHOOK, "private-password", "private-signature"):
            self.assertNotIn(secret, body)
            self.assertNotIn(secret.encode(), (Path(self.tmp.name) / "settings.enc").read_bytes())
        state = json.loads(body)
        self.assertTrue(state["has_webhook"])
        self.assertTrue(state["enabled"])
        restored = Store(self.tmp.name)
        self.assertEqual(restored.data["config"]["password"], "private-password")
        self.assertEqual(restored.environment()["PAPER_IDS"], "paper")
        if os.name != "nt":
            self.assertEqual((Path(self.tmp.name) / "settings.key").stat().st_mode & 0o777, 0o600)

    def test_blank_secrets_preserved_explicit_clear_pause_and_resume(self):
        self.setup_admin()
        self.post("settings", self.settings())
        changed = {"papers": ["paper"], "username": "person@example.com"}
        self.assertEqual(self.post("settings", changed).status_code, 200)
        self.assertEqual(self.app.state.store.data["config"]["password"], "private-password")
        changed.update(clear_credentials=True, clear_feishu_secret=True)
        self.assertEqual(self.post("settings", changed).status_code, 200)
        cfg = self.app.state.store.data["config"]
        self.assertEqual(cfg["password"], "")
        self.assertEqual(cfg["feishu_secret"], "")
        self.post("pause", {})
        self.assertFalse(self.app.state.store.data["enabled"])
        self.post("resume", {})
        self.assertTrue(self.app.state.store.data["enabled"])

    def test_invalid_settings_do_not_start_worker(self):
        self.setup_admin()
        settings = self.settings()
        settings["webhook"] = "http://localhost/private"
        self.assertEqual(self.post("settings", settings).status_code, 400)
        self.start.assert_not_called()
        self.assertEqual(self.post("settings", {"papers": []}).status_code, 400)
        self.assertEqual(self.post("settings", {"papers": ["paper"], "interval": 1}).status_code, 422)

    def test_test_notification_error_and_success(self):
        self.setup_admin()
        self.assertEqual(self.post("test-feishu", {}).status_code, 400)
        self.post("settings", self.settings())
        with patch("app.monitor_web.subprocess.run") as run:
            run.return_value.returncode = 1
            self.assertEqual(self.post("test-feishu", {}).status_code, 502)
            run.return_value.returncode = 0
            self.assertEqual(self.post("test-feishu", {}).status_code, 200)

    def test_detect_then_confirm_and_reject_duplicate(self):
        self.setup_admin()
        info = {"id": "paper", "title": "A real title", "venue": "ICLR 2026",
                "venue_id": "ICLR.cc/2026/Conference", "visible_notes": 4, "access": "public"}
        with patch("app.monitor_web.detect_paper", return_value=info):
            result = self.post("monitors/preview", {"url": "paper"})
        self.assertEqual(result.status_code, 200)
        self.assertEqual(self.client.get("/api/state").json()["papers"], [])
        token = result.json()["preview_token"]
        self.assertEqual(self.post("monitors", {"preview_token": token}).status_code, 200)
        state = self.client.get("/api/state").json()
        self.assertEqual(state["monitors"][0]["title"], "A real title")
        self.assertFalse(state["has_webhook"])
        self.assertTrue(state["enabled"])
        with patch("app.monitor_web.detect_paper", return_value=info):
            duplicate = self.post("monitors/preview", {"url": "paper"}).json()
        self.assertTrue(duplicate["already_monitored"])
        self.assertEqual(self.post("monitors", {"preview_token": duplicate["preview_token"]}).status_code, 409)
        self.assertEqual(self.post("monitors", {"preview_token": "forged"}).status_code, 400)

    def test_failed_and_expired_preview_cannot_add(self):
        from fastapi import HTTPException
        self.setup_admin()
        with patch("app.monitor_web.detect_paper", side_effect=HTTPException(403, "No access")):
            self.assertEqual(self.post("monitors/preview", {"url": "paper"}).status_code, 403)
        self.assertEqual(self.app.state.previews, {})
        self.app.state.previews["expired"] = {"created": 0, "paper": {"id": "paper"}}
        self.assertEqual(self.post("monitors", {"preview_token": "expired"}).status_code, 400)
        self.assertEqual(self.post("monitors/preview", {"url": "https://other.example/paper"}).status_code, 400)
        self.assertEqual(self.client.get("/api/state").json()["papers"], [])

    def test_independent_notifications_preserve_papers_account_and_pause_state(self):
        self.setup_admin()
        self.post("settings", self.settings())
        self.post("pause", {})
        result = self.post("notifications", {"webhook": "", "enabled": False})
        self.assertEqual(result.status_code, 200)
        cfg = self.app.state.store.data["config"]
        self.assertEqual(cfg["papers"], ["paper"])
        self.assertEqual(cfg["password"], "private-password")
        self.assertEqual(cfg["feishu_secret"], "private-signature")
        self.assertFalse(self.app.state.store.data["enabled"])
        self.assertEqual(self.app.state.store.environment()["FEISHU_WEBHOOK_URL"], "")
        self.assertEqual(self.post("runtime", {"interval": 600}).status_code, 200)
        self.assertEqual(self.app.state.store.data["config"]["interval"], 600)
        self.assertFalse(self.app.state.store.data["enabled"])

    def test_existing_snapshot_migrates_title_and_conference_without_network(self):
        self.setup_admin()
        self.post("settings", self.settings())
        with closing(connect(str(Path(self.tmp.name) / "monitor.sqlite3"))) as db:
            observe(db, "paper", {"paper": {"id": "paper", "content": {
                "title": {"value": "Existing monitored paper"},
                "venueid": {"value": "AAAI.org/2027/Conference/AISI"}}}})
        state = self.client.get("/api/state").json()
        self.assertEqual(state["monitors"][0]["title"], "Existing monitored paper")
        self.assertEqual(state["monitors"][0]["venue"], "AAAI 2027 AISI")
        self.assertEqual(state["baselines"], 1)
        self.assertEqual(self.post("monitors/paper/remove", {}).status_code, 200)
        self.assertEqual(self.client.get("/api/state").json()["papers"], [])
        with closing(connect(str(Path(self.tmp.name) / "monitor.sqlite3"))) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM snapshots").fetchone()[0], 1)

    def test_new_credentials_only_saved_after_confirmation_and_never_returned(self):
        self.setup_admin()
        info = {"id": "paper", "title": "Private paper", "venue": "ICLR 2026"}
        with patch("app.monitor_web.detect_paper", return_value=info) as detector:
            result = self.post("monitors/preview", {"url": "paper", "use_saved_account": False,
                "username": "private-user", "password": "never-return-this"})
        self.assertNotIn("never-return-this", result.text)
        self.assertNotIn("config", self.app.state.store.data)
        self.assertEqual(detector.call_args.args[1]["OPENREVIEW_PASSWORD"], "never-return-this")
        self.post("monitors", {"preview_token": result.json()["preview_token"]})
        self.assertEqual(self.app.state.store.data["config"]["password"], "never-return-this")
        self.assertNotIn("never-return-this", self.client.get("/api/state").text)

    def test_routes_and_assets_support_direct_navigation(self):
        with tempfile.TemporaryDirectory() as missing_dir:
            missing_app = create_app(self.tmp.name, static_dir=missing_dir)
            with TestClient(missing_app) as missing_client:
                resp = missing_client.get("/")
                self.assertEqual(resp.status_code, 503)
                self.assertIn("npm run build", resp.text)
                self.assertEqual(missing_client.get("/assets/index-abc123.js").status_code, 404)

        with tempfile.TemporaryDirectory() as static_dir:
            static_root = Path(static_dir)
            assets_dir = static_root / "assets"
            assets_dir.mkdir(parents=True)
            (static_root / "index.html").write_text(
                '<!doctype html><html><body><div id="root"></div></body></html>',
                encoding="utf-8",
            )
            (assets_dir / "index-abc12345.js").write_text("console.log('ok');", encoding="utf-8")
            (assets_dir / "index-abc12345.css").write_text("body { margin: 0; }", encoding="utf-8")
            (assets_dir / "monitor.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg'/>", encoding="utf-8")

            spa_app = create_app(self.tmp.name, static_dir=static_root)
            with TestClient(spa_app) as spa_client:
                for route in ("/", "/add", "/notifications", "/accounts", "/schedules", "/settings", "/papers/paper"):
                    response = spa_client.get(route)
                    self.assertEqual(response.status_code, 200)
                    self.assertIn('<div id="root"></div>', response.text)
                    self.assertEqual(response.headers.get("cache-control"), "no-store")
                    csp = response.headers.get("content-security-policy", "")
                    self.assertIn("script-src 'self';", csp)
                    self.assertNotIn("script-src 'self' 'unsafe-inline'", csp)
                    self.assertIn("object-src 'none'", csp)
                    self.assertIn("base-uri 'self'", csp)
                for built in ("index-abc12345.js", "index-abc12345.css"):
                    resp = spa_client.get("/assets/" + built)
                    self.assertEqual(resp.status_code, 200, built)
                    self.assertTrue(resp.content)
                    self.assertEqual(resp.headers.get("cache-control"), "public, max-age=31536000, immutable")
                svg_resp = spa_client.get("/assets/monitor.svg")
                self.assertEqual(svg_resp.status_code, 200)
                self.assertIn("image/svg+xml", svg_resp.headers.get("content-type", ""))
                self.assertEqual(svg_resp.headers.get("cache-control"), "public, max-age=3600")
                missing_resp = spa_client.get("/assets/settings.key")
                self.assertEqual(missing_resp.status_code, 404)
                self.assertEqual(missing_resp.headers.get("cache-control"), "no-store")
                self.assertEqual(spa_client.get("/assets/%2e%2e/monitor_web.py").status_code, 404)
                self.assertEqual(spa_client.get("/assets/vendor/richtext/renderer.js").status_code, 404)

    def test_cookie_secure_modes_and_reverse_proxy_headers(self):
        import os
        self.setup_admin()
        with patch.dict(os.environ, {"COOKIE_SECURE": "auto"}, clear=False):
            plain = self.post("login", {"password": PASSWORD})
            self.assertEqual(plain.status_code, 200)
            self.assertNotIn("; secure", plain.headers["set-cookie"].lower())

            proxied = self.client.post(
                "/api/login",
                json={"password": PASSWORD},
                headers={**HEADERS, "X-Forwarded-Proto": "https, http"},
            )
            self.assertEqual(proxied.status_code, 200)
            self.assertIn("; secure", proxied.headers["set-cookie"].lower())

        with patch.dict(os.environ, {"COOKIE_SECURE": "true"}, clear=False):
            forced = self.post("login", {"password": PASSWORD})
            self.assertEqual(forced.status_code, 200)
            self.assertIn("; secure", forced.headers["set-cookie"].lower())

        with patch.dict(os.environ, {"COOKIE_SECURE": "false"}, clear=False):
            disabled = self.client.post(
                "/api/login",
                json={"password": PASSWORD},
                headers={**HEADERS, "X-Forwarded-Proto": "https"},
            )
            self.assertEqual(disabled.status_code, 200)
            self.assertNotIn("; secure", disabled.headers["set-cookie"].lower())

    def test_login_rate_limiter_prunes_expired_and_caps_buckets(self):
        attempts: dict[str, list[float]] = {}
        # Fill 3 buckets (cap = 3) at t=100
        self.assertTrue(_record_login_attempt(attempts, "10.0.0.1", 100.0, max_buckets=3))
        self.assertTrue(_record_login_attempt(attempts, "10.0.0.2", 101.0, max_buckets=3))
        self.assertTrue(_record_login_attempt(attempts, "10.0.0.3", 102.0, max_buckets=3))
        self.assertEqual(len(attempts), 3)
        # Adding a 4th active IP evicts the oldest active IP ("10.0.0.1")
        self.assertTrue(_record_login_attempt(attempts, "10.0.0.4", 103.0, max_buckets=3))
        self.assertEqual(len(attempts), 3)
        self.assertNotIn("10.0.0.1", attempts)
        # Enforces per-IP attempt limit within window
        for idx in range(4):
            self.assertTrue(_record_login_attempt(attempts, "10.0.0.4", 104.0 + idx, max_buckets=3))
        self.assertFalse(_record_login_attempt(attempts, "10.0.0.4", 110.0, max_buckets=3))
        # Expired buckets are swept when a new IP arrives after window elapses
        self.assertTrue(_record_login_attempt(attempts, "10.0.0.5", 500.0, max_buckets=3))
        self.assertEqual(list(attempts.keys()), ["10.0.0.5"])

    def test_set_default_account_endpoint(self):
        self.assertEqual(self.post("accounts/missing/default", {}).status_code, 401)
        self.setup_admin()
        first = self.post("accounts", {"username": "first@example.org", "password": "one"}).json()["id"]
        second = self.post("accounts", {"username": "second@example.org", "password": "two"}).json()["id"]
        self.assertEqual(self.client.get("/api/state").json()["default_account_id"], first)
        self.assertEqual(self.post("accounts/missing/default", {}).status_code, 404)
        res = self.post(f"accounts/{second}/default", {})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["default_account_id"], second)
        state = self.client.get("/api/state").json()
        self.assertEqual(state["default_account_id"], second)
        self.assertTrue(next(a for a in state["accounts"] if a["id"] == second)["is_default"])
        self.assertFalse(next(a for a in state["accounts"] if a["id"] == first)["is_default"])

    def test_multiple_saved_accounts_selection_and_paper_binding(self):
        self.setup_admin()
        self.post("settings", self.settings())
        original_id = self.client.get("/api/state").json()["accounts"][0]["id"]
        def detected(pid, env):
            return {"id": pid, "title": "Selected account paper", "venue": "ICLR 2027"}
        with patch("app.monitor_web.detect_paper", side_effect=detected) as detector:
            result = self.post("monitors/preview", {"url": "second", "account_id": "new",
                "username": "second@example.com", "password": "second-secret"}).json()
            self.assertEqual(self.post("monitors", {"preview_token": result["preview_token"]}).status_code, 200)
            state = self.client.get("/api/state").json()
            self.assertEqual(len(state["accounts"]), 2)
            self.assertNotIn("second-secret", json.dumps(state))
            config = self.app.state.store.data["config"]
            self.assertEqual(config["paper_accounts"]["paper"], original_id)
            second_id = config["paper_accounts"]["second"]
            self.assertNotEqual(second_id, original_id)
            selected = self.post("monitors/preview", {"url": "third", "account_id": original_id}).json()
            self.assertEqual(detector.call_args.args[1]["OPENREVIEW_USERNAME"], "person@example.com")
            self.assertEqual(detector.call_args.args[1]["OPENREVIEW_PASSWORD"], "private-password")
            self.post("monitors", {"preview_token": selected["preview_token"]})
            self.assertEqual(config["paper_accounts"]["third"], original_id)
            public = self.post("monitors/preview", {"url": "public", "account_id": "public"}).json()
            self.assertEqual(detector.call_args.args[1]["OPENREVIEW_USERNAME"], "")
            self.post("monitors", {"preview_token": public["preview_token"]})
            self.assertIsNone(config["paper_accounts"]["public"])
            self.assertEqual(config["paper_accounts"]["second"], second_id)
        self.assertEqual(self.post("monitors/preview", {"url": "paper", "account_id": "unknown"}).status_code, 400)

    def test_saved_account_changed_after_preview_requires_recheck(self):
        self.setup_admin()
        self.post("settings", self.settings())
        account_id = self.client.get("/api/state").json()["accounts"][0]["id"]
        with patch("app.monitor_web.detect_paper", return_value={"id": "new", "title": "Title"}):
            result = self.post("monitors/preview", {"url": "new", "account_id": account_id}).json()
        self.app.state.store.data["config"]["accounts"][account_id]["password"] = "updated-password"
        self.assertEqual(self.post("monitors", {"preview_token": result["preview_token"]}).status_code, 400)
        self.assertNotIn("new", self.app.state.store.data["config"]["papers"])

    def test_account_crud_preserves_id_and_hides_passwords(self):
        self.setup_admin()
        response = self.post("accounts", {"username": "account@example.org", "password": "account-secret"})
        self.assertEqual(response.status_code, 200)
        account_id = response.json()["id"]
        self.assertNotIn("account-secret", response.text)
        self.assertEqual(self.post("accounts", {"username": "account@example.org", "password": "other"}).status_code, 409)
        self.assertEqual(self.post("accounts", {"username": "   ", "password": "secret"}).status_code, 400)
        self.assertEqual(self.post("accounts", {"username": "another", "password": ""}).status_code, 400)
        self.assertEqual(self.post("accounts/" + account_id, {"username": "account@example.org"}).status_code, 200)
        config = self.app.state.store.data["config"]
        self.assertEqual(config["accounts"][account_id]["password"], "account-secret")
        self.assertEqual(self.post("accounts/" + account_id, {"username": "renamed@example.org"}).status_code, 400)
        self.assertEqual(self.post("accounts/" + account_id, {"username": "renamed@example.org", "password": "new-account-secret"}).status_code, 200)
        self.assertEqual(config["accounts"][account_id]["username"], "renamed@example.org")
        self.assertEqual(config["username"], "renamed@example.org")
        self.assertEqual(config["password"], "new-account-secret")
        state = self.client.get("/api/state").json()
        self.assertEqual(state["accounts"][0]["paper_ids"], [])
        self.assertNotIn("new-account-secret", json.dumps(state))
        self.assertNotIn(b"new-account-secret", (Path(self.tmp.name) / "settings.enc").read_bytes())
        self.assertEqual(self.post("accounts/" + account_id + "/delete", {}).status_code, 200)
        self.assertEqual(self.client.get("/api/state").json()["accounts"], [])
        self.assertEqual(config["username"], "")
        self.assertEqual(config["password"], "")
        self.assertIsNone(config["default_account_id"])
        self.assertEqual(self.post("accounts/" + account_id + "/delete", {}).status_code, 404)
        restored = Store(self.tmp.name)
        self.assertEqual(restored.data["config"]["accounts"], {})

    def test_associations_guarded_deletion_and_verified_transfer(self):
        from fastapi import HTTPException
        self.setup_admin()
        self.post("settings", self.settings())
        source_id = self.client.get("/api/state").json()["accounts"][0]["id"]
        target_id = self.post("accounts", {"username": "target@example.org", "password": "target-secret"}).json()["id"]
        state = self.client.get("/api/state").json()
        self.assertEqual(next(a for a in state["accounts"] if a["id"] == source_id)["paper_ids"], ["paper"])
        self.assertEqual(state["monitors"][0]["account_id"], source_id)
        self.assertEqual(self.post("accounts/" + source_id + "/delete", {}).status_code, 409)
        with patch("app.monitor_web.detect_paper", side_effect=HTTPException(403, "No access")):
            self.assertEqual(self.post("monitors/paper/account", {"account_id": target_id}).status_code, 403)
        cfg = self.app.state.store.data["config"]
        self.assertEqual(cfg["paper_accounts"]["paper"], source_id)
        with patch("app.monitor_web.detect_paper", return_value={"id": "paper", "title": "Transferred title", "venue": "ICLR 2027"}) as detect:
            self.assertEqual(self.post("monitors/paper/account", {"account_id": target_id}).status_code, 200)
            self.assertEqual(detect.call_args.args[1]["OPENREVIEW_USERNAME"], "target@example.org")
            self.assertEqual(detect.call_args.args[1]["OPENREVIEW_PASSWORD"], "target-secret")
        self.assertEqual(cfg["paper_accounts"]["paper"], target_id)
        self.assertEqual(cfg["papers"], ["paper"])
        self.assertEqual(self.post("accounts/" + source_id + "/delete", {}).status_code, 200)
        self.assertEqual(cfg["default_account_id"], target_id)
        self.assertEqual(cfg["username"], "target@example.org")
        self.assertEqual(self.post("accounts/" + target_id + "/delete", {}).status_code, 409)

    def test_transfer_to_public_and_back_preserves_credentials_and_pause_state(self):
        self.setup_admin()
        self.post("settings", self.settings())
        self.post("pause", {})
        cfg = self.app.state.store.data["config"]
        original_id = cfg["default_account_id"]
        with patch("app.monitor_web.detect_paper", return_value={"id": "paper", "title": "Title"}) as detect:
            self.assertEqual(self.post("monitors/paper/account", {"account_id": "public"}).status_code, 200)
            self.assertEqual(detect.call_args.args[1]["OPENREVIEW_USERNAME"], "")
            self.assertEqual(detect.call_args.args[1]["OPENREVIEW_PASSWORD"], "")
            self.assertIsNone(cfg["paper_accounts"]["paper"])
            self.assertFalse(self.app.state.store.data["enabled"])
            self.assertEqual(self.post("monitors/paper/account", {"account_id": original_id}).status_code, 200)
        self.assertEqual(cfg["paper_accounts"]["paper"], original_id)
        self.assertEqual(cfg["accounts"][original_id]["password"], "private-password")
        self.assertFalse(self.app.state.store.data["enabled"])

    def test_account_transfer_detects_concurrent_edits_and_invalid_targets(self):
        self.setup_admin()
        self.post("settings", self.settings())
        cfg = self.app.state.store.data["config"]
        source_id = cfg["default_account_id"]
        target_id = self.post("accounts", {"username": "second", "password": "second-secret"}).json()["id"]
        def edited_during_detection(pid, env):
            cfg["accounts"][target_id]["password"] = "changed-during-check"
            return {"id": pid, "title": "Title"}
        with patch("app.monitor_web.detect_paper", side_effect=edited_during_detection):
            self.assertEqual(self.post("monitors/paper/account", {"account_id": target_id}).status_code, 409)
        self.assertEqual(cfg["paper_accounts"]["paper"], source_id)
        self.assertEqual(self.post("monitors/paper/account", {"account_id": "unknown"}).status_code, 400)
        self.assertEqual(self.post("monitors/missing/account", {"account_id": "public"}).status_code, 404)
        with patch("app.monitor_web.detect_paper", return_value={"id": "different-paper"}):
            self.assertEqual(self.post("monitors/paper/account", {"account_id": "public"}).status_code, 400)
        self.assertEqual(cfg["paper_accounts"]["paper"], source_id)

    def test_account_update_duplicate_and_authenticated_access(self):
        self.assertEqual(self.post("accounts", {"username": "user", "password": "secret"}).status_code, 401)
        self.setup_admin()
        first = self.post("accounts", {"username": "first", "password": "one"}).json()["id"]
        second = self.post("accounts", {"username": "second", "password": "two"}).json()["id"]
        self.assertEqual(self.post("accounts/" + first, {"username": "second", "password": "secret"}).status_code, 409)
        self.assertEqual(self.post("accounts/missing", {"username": "third", "password": "secret"}).status_code, 404)
        self.assertEqual(self.app.state.store.data["config"]["accounts"][second]["password"], "two")

    def test_paper_details_use_visible_snapshot_without_network_or_writes(self):
        self.assertEqual(self.client.get("/api/monitors/paper/details").status_code, 401)
        self.setup_admin()
        self.post("settings", self.settings())
        self.assertEqual(self.client.get("/api/monitors/missing/details").status_code, 404)
        self.assertFalse(self.client.get("/api/monitors/paper/details").json()["has_snapshot"])
        with closing(connect(str(Path(self.tmp.name) / "monitor.sqlite3"))) as db:
            observe(db, "paper", {"paper": {"id": "paper", "content": {"title": {"value": "Cached title"}, "abstract": {"value": "Cached abstract"}}},
                "review": {"id": "review", "replyto": "paper", "invitations": ["Venue/-/Official_Review"],
                           "content": {"summary": {"value": "Visible review"}, "rating": {"value": "6"}}}})
            db.execute("INSERT OR REPLACE INTO checks VALUES ('paper',123,2)")
            import time
            now = time.time()
            db.execute("INSERT INTO progress_cache(kind,key,body,checked_at,next_try) VALUES ('paper','paper',?,?,?)", (
                json.dumps({'venue_id': 'Venue', 'windows': [{'kind': 'response', 'start': now-60, 'end': now+600,
                            'source_url': 'https://openreview.net/invitation?id=response'}]}), now, now+3600))
            db.commit()
            queued = db.execute("SELECT count(*) FROM outbox").fetchone()[0]
            with patch("app.openreview_sessions.ReadClient", side_effect=AssertionError("Must not access network")):
                response = self.client.get("/api/monitors/paper/details")
                home = self.client.get("/api/state").json()["monitors"][0]
            self.assertEqual(response.status_code, 200)
            body = response.json()
            self.assertEqual(home["score_summary"], body["score_summary"])
            self.assertEqual(home['progress'], body['progress'])
            self.assertEqual(home['progress']['state'], 'author_response')
            self.assertEqual(home['progress']['next_event']['key'], 'response_end')
            self.assertEqual(home["score_summary"]["average"], 6)
            self.assertEqual(home["score_summary"]["reviewers"][0]["score"]["numeric"], 6)
            self.assertEqual(body["paper"]["abstract"], "Cached abstract")
            self.assertEqual(body["counts"]["review"], 1)
            self.assertEqual(body["last_success"], 123)
            self.assertEqual(body["failures"], 2)
            self.assertEqual(body["source"], "saved_snapshot")
            self.assertNotIn("private-password", response.text)
            self.assertNotIn(WEBHOOK, response.text)
            self.assertEqual(db.execute("SELECT count(*) FROM outbox").fetchone()[0], queued)
            self.post("monitors/paper/remove", {})
            self.assertEqual(self.client.get("/api/monitors/paper/details").status_code, 404)
            self.assertEqual(db.execute("SELECT count(*) FROM snapshots").fetchone()[0], 1)


    def test_generic_shared_schedule_save_applies_to_all_papers_and_preserves_monitoring(self):
        self.setup_admin()
        data=self.settings();data['papers']=['one','two'];self.post('settings',data)
        with closing(connect(str(Path(self.tmp.name)/'monitor.sqlite3'))) as db:
            for pid in ('one','two'):
                observe(db,pid,{pid:{'id':pid,'content':{'title':pid,'venueid':'Example.org/2028/Conference/Submission'}}})
            queued=db.execute('SELECT count(*) FROM outbox').fetchone()[0]
            self.post('pause',{})
            inventory=self.client.get('/api/schedules').json()
            self.assertEqual(len(inventory['venues']),1)
            venue=inventory['venues'][0]
            self.assertEqual(len(venue['papers']),2)
            payload={'venue_id':venue['venue_id'],'revision':0,'source_url':'https://conference.example/2028/dates',
                     'events':[{'key':'decision','date':'2027-11-30'}],'hidden_keys':[]}
            result=self.post('schedules/save',payload)
            self.assertEqual(result.status_code,200,result.text)
            self.assertEqual(self.post('schedules/save',payload).status_code,409)
            state=self.client.get('/api/state').json()
            self.assertFalse(state['enabled'])
            for monitor in state['monitors']:
                self.assertEqual(monitor['progress']['next_announcement']['date'],'2027-11-30')
                self.assertEqual(monitor['progress']['next_announcement']['source'],'manual')
            self.assertEqual(self.client.get('/api/monitors/one/details').json()['progress'],state['monitors'][0]['progress'])
            self.assertEqual(db.execute('SELECT count(*) FROM outbox').fetchone()[0],queued)
            body=self.client.get('/api/schedules').text
            self.assertNotIn('private-password',body);self.assertNotIn(WEBHOOK,body)
            # Removing papers retains the conference's saved calendar for later reuse.
            self.post('monitors/one/remove',{});self.post('monitors/two/remove',{})
            retained=self.client.get('/api/schedules').json()['venues'][0]
            self.assertEqual(retained['papers'],[]);self.assertEqual(retained['config']['revision'],1)

    def test_schedule_auth_validation_and_refresh_job_use_bounded_subprocess(self):
        self.assertEqual(self.client.get('/api/schedules').status_code,401)
        self.assertEqual(self.post('schedules/save',{'venue_id':'V','revision':0}).status_code,401)
        self.setup_admin();self.post('settings',self.settings())
        with closing(connect(str(Path(self.tmp.name)/'monitor.sqlite3'))) as db:
            observe(db,'paper',{'paper':{'id':'paper','content':{'venueid':'Example.org/2028/Conference/Submission'}}})
        venue='Example.org/2028/Conference'
        bad={'venue_id':venue,'revision':0,'source_url':'https://127.0.0.1/','events':[]}
        self.assertEqual(self.post('schedules/save',bad).status_code,400)
        bad.update(source_url='',events=[{'key':'decision','date':'2027-02-31'}])
        self.assertEqual(self.post('schedules/save',bad).status_code,400)
        self.assertEqual(self.post('schedules/save',{'venue_id':'Unknown','revision':0,'events':[]}).status_code,404)
        import threading,time
        called=threading.Event()
        def fake_run(*args,**kwargs):
            called.set()
            self.assertEqual(kwargs['timeout'],60)
            self.assertNotIn('FEISHU_WEBHOOK_URL',kwargs['env'])
            from types import SimpleNamespace
            return SimpleNamespace(returncode=0,stdout='{"ok":true}')
        with patch('app.monitor_web.subprocess.run',side_effect=fake_run) as run:
            response=self.post('schedules/refresh',{'venue_id':venue})
            self.assertEqual(response.status_code,200,response.text)
            self.assertTrue(called.wait(2))
            for _ in range(50):
                job=self.client.get('/api/schedules').json()['venues'][0]['job']
                if job.get('status')=='done':break
                time.sleep(.01)
            self.assertEqual(job['status'],'done')
            self.assertEqual(run.call_args.args[0][1:3],['-m','app.schedule_probe'])


if __name__ == "__main__":
    unittest.main()
