"""RFC 6238 TOTP unit tests, auto-renewal, safety-valve cooldown, and API secret redaction."""
import base64
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
import requests

from app.monitor_accounts import save_account
from app.monitor_web import Store, create_app
from app.openreview_sessions import MfaRequired, RequestFailure, SessionPool, TOTP_FAILURE_COOLDOWN
from app.totp import generate_totp, normalize_totp_secret, parse_totp_config
from test_openreview_sessions import FakeFactory, token


class Rfc6238TotpTests(unittest.TestCase):
    def test_rfc6238_official_vectors_sha1_sha256_sha512(self):
        # Official RFC 6238 Appendix B test secrets (ASCII 20, 32, and 64 bytes)
        secret_sha1 = base64.b32encode(b'12345678901234567890').decode()
        secret_sha256 = base64.b32encode(b'12345678901234567890123456789012').decode()
        secret_sha512 = base64.b32encode(
            b'1234567890123456789012345678901234567890123456789012345678901234'
        ).decode()

        vectors = [
            (59, '94287082', '46119246', '90693936'),
            (1111111109, '07081804', '68084774', '25091201'),
            (1111111111, '14050471', '67062674', '99943326'),
            (1234567890, '89005924', '91819424', '93441116'),
            (2000000000, '69279037', '90698825', '38618901'),
            (20000000000, '65353130', '77737706', '47863826'),
        ]
        uri_sha1 = f'otpauth://totp/OpenReview:test?secret={secret_sha1}&digits=8&period=30&algorithm=SHA1'
        uri_sha256 = f'otpauth://totp/OpenReview:test?secret={secret_sha256}&digits=8&period=30&algorithm=SHA256'
        uri_sha512 = f'otpauth://totp/OpenReview:test?secret={secret_sha512}&digits=8&period=30&algorithm=SHA512'

        for ts, exp1, exp256, exp512 in vectors:
            with self.subTest(ts=ts):
                code1, step1 = generate_totp(uri_sha1, timestamp=ts)
                code256, _ = generate_totp(uri_sha256, timestamp=ts)
                code512, _ = generate_totp(uri_sha512, timestamp=ts)
                self.assertEqual(step1, ts // 30)
                self.assertEqual(code1, exp1)
                self.assertEqual(code256, exp256)
                self.assertEqual(code512, exp512)

    def test_base32_and_otpauth_normalization_and_validation_never_leaks_secret(self):
        raw_secret = 'jbsw y3dp-ehpk 3pxp'
        normalized = normalize_totp_secret(raw_secret)
        self.assertEqual(normalized, 'JBSWY3DPEHPK3PXP')
        code_a, step_a = generate_totp(raw_secret, timestamp=1700000000)
        code_b, step_b = generate_totp(normalized, timestamp=1700000000)
        self.assertEqual((code_a, step_a), (code_b, step_b))
        self.assertEqual(len(code_a), 6)
        self.assertTrue(code_a.isdigit())

        uri = 'otpauth://totp/OpenReview:author@example.edu?secret=jbsw%20y3dp%20ehpk%203pxp&issuer=OpenReview&digits=6&period=30&algorithm=SHA1'
        # Default parameters strip label/issuer and normalize cleanly to Base32 secret.
        self.assertEqual(normalize_totp_secret(uri), 'JBSWY3DPEHPK3PXP')

        custom_uri = 'otpauth://totp/OpenReview:author@example.edu?secret=JBSWY3DPEHPK3PXP&digits=8&period=60&algorithm=SHA256'
        norm_custom = normalize_totp_secret(custom_uri)
        self.assertNotIn('author@example.edu', norm_custom)
        cfg = parse_totp_config(norm_custom)
        self.assertEqual((cfg['digits'], cfg['period'], cfg['algorithm']), (8, 60, 'SHA256'))

        for bad in (
            '',
            'NOT-VALID-BASE32-SECRET!!!',
            'AAAA',
            'otpauth://hotp/Test?secret=JBSWY3DPEHPK3PXP',
            'otpauth://totp/Test?secret=JBSWY3DPEHPK3PXP&algorithm=MD5',
            'otpauth://totp/Test?secret=JBSWY3DPEHPK3PXP&digits=7',
            'otpauth://totp/Test?secret=JBSWY3DPEHPK3PXP&period=5',
        ):
            with self.assertRaises(ValueError) as caught:
                normalize_totp_secret(bad)
            if bad:
                self.assertNotIn(bad, str(caught.exception))


class AutoTotpRenewalTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.directory = str(self.root)
        self.key = Fernet.generate_key()
        (self.root / 'settings.key').write_bytes(self.key)
        self.now = 1700000010.0
        self.logins = 0
        self.restores = FakeFactory()
        self.secret = 'JBSWY3DPEHPK3PXP'

        def factory(**kwargs):
            if kwargs.get('username'):
                self.logins += 1
                raise MfaRequired({
                    'mfaPendingToken': token(self.now + 600),
                    'mfaMethods': ['totp', 'emailOtp'],
                    'preferredMethod': 'totp',
                })
            return self.restores(**kwargs)

        self.factory = factory
        self.pool = SessionPool(factory, lambda: self.now)

    def _response(self, status=200, payload=None, headers=None):
        resp = requests.Response()
        resp.status_code = status
        resp._content = json.dumps(payload or {}).encode()
        resp.headers.update(headers or {})
        return resp

    def test_auto_totp_renews_session_from_encrypted_settings_and_across_expiry(self):
        store = Store(self.directory)
        cfg = {'papers': [], 'accounts': {}, 'paper_accounts': {}}
        save_account(cfg, 'auto@example.org', 'pw', totp_secret=self.secret)
        store.data['config'] = cfg
        store.save()

        expected_code, _ = generate_totp(self.secret, timestamp=self.now)
        with patch('requests.Session.post', return_value=self._response(200, {'token': token(self.now + 3600)})) as post:
            client = self.pool.get('auto@example.org', 'pw', self.directory, interactive=False)
            self.assertEqual(client.token, token(self.now + 3600))
            self.assertEqual(self.logins, 1)
            self.assertEqual(post.call_count, 1)
            self.assertEqual(post.call_args.args[0], 'https://api2.openreview.net/mfa/verify')
            self.assertEqual(post.call_args.kwargs['json']['code'], expected_code)
            self.assertEqual(post.call_args.kwargs['json']['method'], 'totp')
            self.assertTrue(post.call_args.kwargs['headers']['User-Agent'].startswith('openreview-py/'))

        status = self.pool.auth_status('auto@example.org', 'pw', self.directory, totp_configured=True)
        self.assertEqual(status['status'], 'authenticated')
        self.assertFalse(status['mfa_blocked'])
        self.assertTrue(status['has_mfa'])
        self.assertTrue(status['totp_configured'])

        # Advance past JWT expiry: background poll seamlessly auto-renews with a new TOTP step!
        self.now += 4000
        expected_code2, _ = generate_totp(self.secret, timestamp=self.now)
        with patch('requests.Session.post', return_value=self._response(200, {'token': token(self.now + 7200)})) as post:
            client2 = SessionPool(self.factory, lambda: self.now).get('auto@example.org', 'pw', self.directory, interactive=False)
            self.assertEqual(client2.token, token(self.now + 7200))
            self.assertEqual(self.logins, 2)
            self.assertEqual(post.call_args.kwargs['json']['code'], expected_code2)

    def test_wrong_totp_secret_trips_single_attempt_circuit_breaker_and_cooldown(self):
        with patch('requests.Session.post', return_value=self._response(400, {'message': 'invalid code'})) as post:
            with self.assertRaises(MfaRequired) as caught:
                self.pool.get('badtotp@example.org', 'pw', self.directory, interactive=False, totp_secret=self.secret)
            self.assertEqual(caught.exception.error_type, 'TOTPAutoFailed')
            self.assertEqual(self.logins, 1)
            self.assertEqual(post.call_count, 1)

        # Pending challenge stays intact for immediate manual fallback, while background retries are blocked!
        status = self.pool.auth_status('badtotp@example.org', 'pw', self.directory, totp_configured=True)
        self.assertEqual(status['status'], 'mfa_required')
        self.assertTrue(status['mfa_blocked'])

        # Even across multiple 30s TOTP windows (and after pending expires at +650s),
        # within the 15-minute cooldown zero /login and zero /mfa/verify calls are sent!
        with patch('requests.Session.post') as post:
            for offset in (35, 70, 650, 700, 850):
                self.now = 1700000010.0 + offset
                with self.assertRaises(MfaRequired):
                    SessionPool(self.factory, lambda: self.now).get(
                        'badtotp@example.org', 'pw', self.directory, interactive=False, totp_secret=self.secret,
                    )
            self.assertEqual(self.logins, 1)
            post.assert_not_called()

        # After clearing cooldown (e.g. user updated TOTP secret), auto-renewal can try again.
        self.pool.clear_totp_cooldown('badtotp@example.org', 'pw', self.directory)
        with patch('requests.Session.post', return_value=self._response(200, {'token': token(self.now + 3600)})) as post:
            client = SessionPool(self.factory, lambda: self.now).get(
                'badtotp@example.org', 'pw', self.directory, interactive=False, totp_secret=self.secret,
            )
            self.assertEqual(client.token, token(self.now + 3600))
            self.assertEqual(self.logins, 2)
            self.assertEqual(post.call_count, 1)

    def test_totp_never_replays_same_30s_step(self):
        # Simulate a pending challenge already present, then auto-TOTP fails on step S.
        # Even if cooldown were cleared within the same 30s step, it must NOT replay step S unless step changed.
        with patch('requests.Session.post', return_value=self._response(400)):
            with self.assertRaises(MfaRequired):
                self.pool.get('replay@example.org', 'pw', self.directory, interactive=False, totp_secret=self.secret)
        # Manually clear only totp_cooldown_until while keeping last_totp_step intact
        with self.pool._locked_cache(self.directory) as cache:
            key = self.pool.credential_key('replay@example.org', 'pw')
            cache['accounts'][key]['totp_cooldown_until'] = 0
        with patch('requests.Session.post') as post:
            with self.assertRaises(MfaRequired):
                self.pool.get('replay@example.org', 'pw', self.directory, interactive=False, totp_secret=self.secret)
            post.assert_not_called()


class TotpWebApiTests(unittest.TestCase):
    HEADERS = {'X-Monitor-Request': '1'}

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.start_patch = patch('app.monitor_web.Supervisor.start')
        self.start_patch.start()
        self.app = create_app(self.tmp.name)
        self.client = TestClient(self.app)
        self.client.__enter__()
        self.client.post('/api/setup', json={'password': 'local-test-password'}, headers=self.HEADERS)

    def tearDown(self):
        self.client.__exit__(None, None, None)
        self.start_patch.stop()
        self.tmp.cleanup()

    def test_totp_secret_encrypted_never_echoed_preserved_and_clearable(self):
        raw_secret = 'JBSWY3DPEHPK3PXP'
        res = self.client.post(
            '/api/accounts',
            json={'username': 'totp@example.org', 'password': 'pw1', 'totp_secret': f'  {raw_secret.lower()}  '},
            headers=self.HEADERS,
        )
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.json()['totp_configured'])
        self.assertNotIn(raw_secret, res.text)
        account_id = res.json()['id']

        # Encrypted on disk, never echoed in /api/state or /api/accounts/{id}/auth
        self.assertNotIn(raw_secret.encode(), (Path(self.tmp.name) / 'settings.enc').read_bytes())
        state_resp = self.client.get('/api/state')
        self.assertNotIn(raw_secret, state_resp.text)
        acct = next(a for a in state_resp.json()['accounts'] if a['id'] == account_id)
        self.assertTrue(acct['totp_configured'])
        self.assertNotIn('totp_secret', acct)

        auth_resp = self.client.post(f'/api/accounts/{account_id}/auth', json={'action': 'status'}, headers=self.HEADERS)
        self.assertEqual(auth_resp.status_code, 200)
        self.assertTrue(auth_resp.json()['totp_configured'])
        self.assertNotIn(raw_secret, auth_resp.text)

        # Updating account without totp_secret preserves existing secret
        upd = self.client.post(f'/api/accounts/{account_id}', json={'username': 'totp@example.org'}, headers=self.HEADERS)
        self.assertEqual(upd.status_code, 200)
        self.assertTrue(upd.json()['totp_configured'])
        self.assertEqual(Store(self.tmp.name).data['config']['accounts'][account_id]['totp_secret'], raw_secret)

        # Invalid secret returns 400 and never echoes secret
        bad = self.client.post(
            f'/api/accounts/{account_id}',
            json={'username': 'totp@example.org', 'totp_secret': 'INVALID!!!SECRET'},
            headers=self.HEADERS,
        )
        self.assertEqual(bad.status_code, 400)
        self.assertNotIn('INVALID!!!SECRET', bad.text)

        # Explicit clear_totp removes stored secret
        clr = self.client.post(
            f'/api/accounts/{account_id}',
            json={'username': 'totp@example.org', 'clear_totp': True},
            headers=self.HEADERS,
        )
        self.assertEqual(clr.status_code, 200)
        self.assertFalse(clr.json()['totp_configured'])
        self.assertNotIn('totp_secret', Store(self.tmp.name).data['config']['accounts'][account_id])


if __name__ == '__main__':
    unittest.main()
