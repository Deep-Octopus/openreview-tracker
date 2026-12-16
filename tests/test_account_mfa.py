"""MFA lifecycle uses fake transport only; never sends real codes/email."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from cryptography.fernet import Fernet
import requests
from app.openreview_sessions import SessionPool, MfaRequired, RequestFailure
from test_openreview_sessions import FakeFactory, token


class MfaTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.directory=str(self.root)
        self.key=Fernet.generate_key();(self.root/'settings.key').write_bytes(self.key)
        self.now=1000;self.logins=0;self.restores=FakeFactory()
        def factory(**kwargs):
            if kwargs.get('username'):
                self.logins+=1
                raise MfaRequired({'mfaPendingToken':token(self.now+600),'mfaMethods':['totp','emailOtp'],'preferredMethod':'totp'})
            return self.restores(**kwargs)
        self.factory=factory;self.pool=SessionPool(factory,lambda:self.now)
        self.credentials=('user','credential',self.directory)

    def begin(self):return self.pool.begin_auth(*self.credentials)

    def response(self,status=200,payload=None,headers=None):
        response=requests.Response();response.status_code=status
        response._content=json.dumps(payload or {}).encode();response.headers.update(headers or {})
        return response

    def action(self,state,action='verify',method='totp',code='123456',**kw):
        return self.pool.mfa_action(*self.credentials,state['challenge_id'],action,method,code,**kw)

    def test_pending_reused_across_processes_and_secrets_encrypted(self):
        state=self.begin();again=SessionPool(self.factory,lambda:self.now).begin_auth(*self.credentials)
        self.assertEqual(state,again);self.assertEqual(self.logins,1)
        self.assertEqual(state['methods'],['totp','emailOtp'])
        for secret in (token(1600),'credential','mfaPendingToken'):
            self.assertNotIn(secret,json.dumps(state));self.assertNotIn(secret.encode(),(self.root/'openreview-sessions.enc').read_bytes())
        with self.assertRaises(MfaRequired):self.pool.get(*self.credentials)
        self.assertEqual(self.logins,1)

    def test_email_explicit_cooldown_then_verify_shared_session(self):
        state=self.begin()
        with patch('requests.Session.post',return_value=self.response()) as post:
            self.action(state,'email','emailOtp')
            self.assertEqual(post.call_args.args[0],'https://api2.openreview.net/mfa/challenge')
            self.assertNotIn('code',post.call_args.kwargs['json'])
            with self.assertRaises(RequestFailure):self.action(state,'email','emailOtp')
            self.assertEqual(post.call_count,1)
        with patch('requests.Session.post',return_value=self.response(payload={'token':token(10000)})) as post:
            result=self.action(state,method='emailOtp')
            self.assertEqual(post.call_args.kwargs['json']['code'],'123456')
        self.assertEqual(result['status'],'authenticated')
        restored=SessionPool(self.factory,lambda:self.now).get(*self.credentials)
        self.assertEqual(restored.token,token(10000));self.assertEqual(self.logins,1)
        self.assertEqual(self.pool.auth_status(*self.credentials)['status'],'authenticated')

    def test_wrong_code_network_limit_keep_pending_and_do_not_leak(self):
        state=self.begin()
        for response,category in [(self.response(400,{'message':'private token and code'}),'mfa_invalid'),(self.response(429,headers={'Retry-After':'90'}),'rate_limit')]:
            with patch('requests.Session.post',return_value=response):
                with self.assertRaises(RequestFailure) as caught:self.action(state)
            self.assertEqual(caught.exception.category,category)
            self.assertNotIn('private',str(caught.exception));self.assertEqual(self.pool.auth_status(*self.credentials)['challenge_id'],state['challenge_id'])
        with patch('requests.Session.post') as post:
            with self.assertRaises(RequestFailure):self.action(state)
            post.assert_not_called()
        self.now+=91
        with patch('requests.Session.post',side_effect=requests.ConnectionError('private-body')):
            with self.assertRaises(RequestFailure) as caught:self.action(state)
        self.assertEqual(caught.exception.category,'network');self.assertNotIn('private',str(caught.exception))

    def test_expiry_cancel_account_isolation_and_edit(self):
        state=self.begin()
        with patch('requests.Session.post') as post:
            with self.assertRaises(RequestFailure):self.pool.mfa_action('other','credential',self.directory,state['challenge_id'],'verify','totp','123456')
            with self.assertRaises(RequestFailure):self.action({**state,'challenge_id':'wrong'})
            post.assert_not_called()
        self.action(state,'cancel');self.assertEqual(self.pool.auth_status(*self.credentials)['status'],'unverified')
        state=self.begin();self.pool.forget(*self.credentials)
        with self.assertRaises(RequestFailure):self.action(state)
        state=self.begin();self.now=1700
        with self.assertRaises(RequestFailure) as caught:self.action(state)
        self.assertEqual(caught.exception.category,'mfa_expired')

    def test_old_worker_401_cannot_erase_new_interactive_session(self):
        state=self.begin()
        with patch('requests.Session.post',return_value=self.response(payload={'token':token(10000)})):self.action(state)
        self.pool.invalidate(*self.credentials,expected_token='old-token')
        self.assertEqual(self.pool.auth_status(*self.credentials)['status'],'authenticated')

    def test_background_mfa_circuit_breaker_blocks_login_after_pending_expires(self):
        # First background call triggers 1 /login and learns MFA is required.
        with self.assertRaises(MfaRequired):
            self.pool.get(*self.credentials, interactive=False)
        self.assertEqual(self.logins, 1)
        # Advance 15 minutes so pending (10 min max) expires completely.
        self.now += 900
        for _ in range(10):
            with self.assertRaises(MfaRequired) as caught:
                SessionPool(self.factory, lambda: self.now).get(*self.credentials, interactive=False)
            self.assertEqual(caught.exception.error_type, 'MFABlocked')
        # Total /login calls must remain strictly 1.
        self.assertEqual(self.logins, 1)
        status = self.pool.auth_status(*self.credentials)
        self.assertEqual(status['status'], 'unverified')
        self.assertTrue(status['mfa_blocked'])
        self.assertTrue(status['has_mfa'])
        # Explicit interactive start IS allowed to initiate a fresh /login.
        state = self.begin()
        self.assertEqual(state['status'], 'mfa_required')
        self.assertEqual(self.logins, 2)
        # Complete verification, then let the 7-day JWT expire: has_mfa still blocks background /login.
        with patch('requests.Session.post', return_value=self.response(payload={'token': token(self.now + 7200)})):
            verified = self.action(state)
        self.assertEqual(verified['status'], 'authenticated')
        self.assertFalse(verified['mfa_blocked'])
        self.assertTrue(verified['has_mfa'])
        self.now += 7300
        with self.assertRaises(MfaRequired) as caught:
            SessionPool(self.factory, lambda: self.now).get(*self.credentials, interactive=False)
        self.assertEqual(caught.exception.error_type, 'MFABlocked')
        self.assertEqual(self.logins, 2)

    def test_mfa_action_headers_and_isolated_email_vs_verify_cooldowns(self):
        state = self.begin()
        # /mfa/challenge gets 429 -> only email is blocked; /mfa/verify must still proceed!
        with patch('requests.Session.post', return_value=self.response(429, headers={'Retry-After': '90'})) as post:
            with self.assertRaises(RequestFailure) as caught:
                self.action(state, 'email', 'emailOtp')
            self.assertEqual(caught.exception.category, 'rate_limit')
            self.assertEqual(caught.exception.endpoint, '/mfa/challenge')
            headers = post.call_args.kwargs['headers']
            self.assertTrue(headers['User-Agent'].startswith('openreview-py/'))
            self.assertEqual(headers['Accept'], 'application/json')
        status = self.pool.auth_status(*self.credentials)
        self.assertGreater(status['email_retry_at'], self.now)
        self.assertEqual(status['verify_retry_at'], 0)
        # Immediate email retry is locally blocked, while verify is NOT blocked.
        with patch('requests.Session.post') as post:
            with self.assertRaises(RequestFailure) as caught:
                self.action(state, 'email', 'emailOtp')
            self.assertEqual(caught.exception.error_type, 'LocalCooldown')
            post.assert_not_called()
        with patch('requests.Session.post', return_value=self.response(payload={'token': token(10000)})) as post:
            result = self.action(state, 'verify', 'totp', '123456')
            self.assertEqual(result['status'], 'authenticated')
            headers = post.call_args.kwargs['headers']
            self.assertTrue(headers['User-Agent'].startswith('openreview-py/'))
            self.assertEqual(headers['Accept'], 'application/json')

    def test_expired_pending_can_be_cancelled_cleanly(self):
        state = self.begin()
        self.now = 1700  # past pending expiry (1600)
        cancelled = self.action(state, 'cancel')
        self.assertEqual(cancelled['status'], 'unverified')
        self.assertEqual(self.pool.auth_status(*self.credentials)['status'], 'unverified')
