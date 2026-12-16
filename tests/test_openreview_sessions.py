import base64
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timezone
from email.utils import format_datetime
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from cryptography.fernet import Fernet
import requests
from app.openreview_sessions import (SessionPool, ReadClient, MonitoredClient,
    RequestFailure, failure_for, retry_seconds)
from app import check_diagnostics as d


def token(exp):
    payload=base64.urlsafe_b64encode(json.dumps({'exp':exp,'id':'fixture'}).encode()).decode().rstrip('=')
    return 'eyJhbGciOiJIUzI1NiJ9.'+payload+'.fixture'


class FakeFactory:
    def __init__(self):
        self.logins=0;self.restores=0;self.next_status=None;self.next_login_status=None
        self.expiry=10000;self.remaining=1

    def __call__(self,**kwargs):
        factory=self
        if kwargs.get('username'):
            self.logins+=1
            if self.next_login_status:
                raise RequestFailure('rate_limit','/login',self.next_login_status,60)
        if kwargs.get('token'):self.restores+=1
        class Client:
            def __init__(self):
                self.token=kwargs.get('token') or token(factory.expiry)
                self.last_request=None;self.login_not_before=0;self.request_lock=threading.RLock()
            def get_note(self,*args):
                if factory.next_status:
                    status=factory.next_status;factory.next_status=None
                    self.last_request={'endpoint':'/notes','status':status}
                    raise RuntimeError('sensitive-response-body')
                return 'visible-note'
        return Client()


class SessionTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);key=Fernet.generate_key();self.cipher=Fernet(key)
        (self.root/'settings.key').write_bytes(key)
        self.factory=FakeFactory();self.now=1000
        self.pool=SessionPool(self.factory,lambda:self.now)

    def client(self,**kw):
        return ReadClient('fixture-user','fixture-credential',pool=self.pool,directory=str(self.root),**kw)

    def test_three_papers_use_one_login_and_restart_restores_encrypted_session(self):
        for pid in ('one','two','three'):self.assertEqual(self.client().get_note(pid),'visible-note')
        self.assertEqual(self.factory.logins,1)
        content=(self.root/'openreview-sessions.enc').read_bytes()
        for secret in (b'fixture-user',b'fixture-credential',self.pool.get('fixture-user','fixture-credential',str(self.root)).token.encode()):
            self.assertNotIn(secret,content)
        if os.name != "nt":
            self.assertEqual((self.root/'openreview-sessions.enc').stat().st_mode & 0o777,0o600)
        newpool=SessionPool(self.factory,lambda:self.now)
        newpool.get('fixture-user','fixture-credential',str(self.root))
        self.assertEqual(self.factory.logins,1);self.assertEqual(self.factory.restores,1)

    def test_concurrent_pools_share_disk_lock_and_login(self):
        def load(_):
            SessionPool(self.factory,lambda:self.now).get('fixture-user','fixture-credential',str(self.root))
        with ThreadPoolExecutor(max_workers=4) as executor:list(executor.map(load,range(4)))
        self.assertEqual(self.factory.logins,1)

    def test_identity_and_credential_isolation(self):
        first=self.pool.get('one','credential',str(self.root))
        public=self.pool.get(directory=str(self.root))
        other=self.pool.get('two','credential',str(self.root))
        changed=self.pool.get('one','new-credential',str(self.root))
        self.assertEqual(self.factory.logins,3)
        self.assertEqual(len({id(c) for c in (first,public,other,changed)}),4)
        with self.assertRaises(ValueError):self.pool.get('incomplete',None,str(self.root))

    def test_expired_session_gets_fresh_login(self):
        self.client();self.now=10001;self.factory.expiry=20000
        self.client();self.assertEqual(self.factory.logins,2)

    def test_401_refresh_once_but_403_does_not_login(self):
        client=self.client();self.factory.next_status=401
        self.assertEqual(client.get_note('paper'),'visible-note');self.assertEqual(self.factory.logins,2)
        self.factory.next_status=403
        with self.assertRaises(RequestFailure) as caught:client.get_note('paper')
        self.assertEqual(caught.exception.category,'permission');self.assertEqual(self.factory.logins,2)
        self.assertNotIn('sensitive',str(caught.exception))

    def test_429_cooldown_survives_new_pool(self):
        self.factory.next_login_status=429
        with self.assertRaises(RequestFailure):self.client()
        self.factory.next_login_status=None
        pool=SessionPool(self.factory,lambda:self.now)
        with self.assertRaises(RequestFailure) as caught:pool.get('other','credential',str(self.root))
        self.assertEqual(caught.exception.endpoint,'/login');self.assertEqual(self.factory.logins,1)
        self.now+=62;pool.get('other','credential',str(self.root));self.assertEqual(self.factory.logins,2)

    def test_malformed_encrypted_cache_is_rebuilt(self):
        for data in ([],{'sessions':[]},{'sessions':{'bad':None}}, {'login_not_before':'bad'}):
            (self.root/'openreview-sessions.enc').write_bytes(self.cipher.encrypt(json.dumps(data).encode()))
            SessionPool(self.factory,lambda:self.now).get('fixture-user','fixture-credential',str(self.root))
        self.assertEqual(self.factory.logins,4)

    def test_sdk_anonymous_ignores_ambient_credentials_and_tracks_safe_errors(self):
        with patch.dict(os.environ,OPENREVIEW_USERNAME='ambient',OPENREVIEW_PASSWORD='credential'),patch('requests.Session.send') as send:
            client=MonitoredClient(baseurl='https://api2.openreview.net')
            send.assert_not_called()
            response=requests.Response();response.status_code=403
            response._content=b'{"name":"ForbiddenError","message":"sensitive-response-body"}'
            send.return_value=response
            pool=SessionPool(lambda **_:client,lambda:self.now)
            with self.assertRaises(RequestFailure) as caught:ReadClient(pool=pool).get_note('private-query')
            self.assertEqual(caught.exception.status,403);self.assertEqual(caught.exception.endpoint,'/notes')
            self.assertNotIn('private-query',str(caught.exception));self.assertNotIn('sensitive',str(caught.exception))
            self.assertEqual(send.call_args.kwargs['timeout'],(10,30))
            self.assertFalse(next(iter(client.session.adapters.values())).max_retries.respect_retry_after_header)

    def test_sdk_token_restore_does_not_fetch_unneeded_profile(self):
        with patch('requests.Session.send') as send:
            client=MonitoredClient(baseurl='https://api2.openreview.net',token=token(time.time()+3600))
            send.assert_not_called()
            self.assertIsNotNone(client.token)

    def test_sdk_login_mfa_response_is_explicit_and_does_not_leak_pending_token(self):
        response=requests.Response();response.status_code=200
        response._content=json.dumps({'mfaPending':True,'mfaPendingToken':'fixture-private-pending-token',
                                      'mfaMethods':['totp','emailOtp']}).encode()
        with patch('requests.Session.send',return_value=response):
            with self.assertRaises(RequestFailure) as caught:
                MonitoredClient(baseurl='https://api2.openreview.net',username='fixture',password='fixture-credential')
        self.assertEqual(caught.exception.category,'mfa_required')
        self.assertEqual(caught.exception.status,200)
        self.assertEqual(caught.exception.endpoint,'/login')
        self.assertNotIn('fixture-private-pending-token',str(caught.exception.as_dict()))

    def test_sdk_login_429_records_endpoint_and_delay(self):
        response=requests.Response();response.status_code=429;response.headers['Retry-After']='75'
        response._content=b'{"name":"RateLimitError","message":"sensitive-response-body"}'
        with patch('requests.Session.send',return_value=response):
            with self.assertRaises(RequestFailure) as caught:
                MonitoredClient(baseurl='https://api2.openreview.net',username='fixture',password='credential')
        self.assertEqual(caught.exception.status,429);self.assertEqual(caught.exception.retry_after,75)
        self.assertNotIn('sensitive',str(caught.exception))

    def test_sdk_426_client_version_error_classified_cleanly_without_leaking_body(self):
        with patch('requests.Session.send') as send:
            client=MonitoredClient(baseurl='https://api2.openreview.net')
            response=requests.Response();response.status_code=426
            response._content=b'{"name":"ClientVersionError","message":"Your openreview-py client version is outdated secret-body","status":426}'
            send.return_value=response
            pool=SessionPool(lambda **_:client,lambda:self.now)
            with self.assertRaises(RequestFailure) as caught:ReadClient(pool=pool).get_note('paper')
            self.assertEqual(caught.exception.category,'client_version')
            self.assertEqual(caught.exception.status,426)
            self.assertEqual(caught.exception.endpoint,'/notes')
            self.assertIn('客户端版本过旧',caught.exception.as_dict()['summary'])
            self.assertNotIn('secret-body',str(caught.exception))

    def test_urllib3_does_not_auto_retry_429_on_get(self):
        client = MonitoredClient(baseurl='https://api2.openreview.net')
        for adapter in client.session.adapters.values():
            retries = adapter.max_retries
            self.assertNotIn(429, retries.status_forcelist or ())
            self.assertFalse(retries.is_retry('GET', 429))
            self.assertEqual(retries.total, 2)
            self.assertFalse(retries.respect_retry_after_header)
        resp = requests.Response()
        resp.status_code = 429
        resp.headers['Retry-After'] = '60'
        resp._content = b'{"name":"RateLimitError","message":"too many requests"}'
        with patch.object(requests.adapters.HTTPAdapter, 'send', return_value=resp) as adapter_send:
            pool = SessionPool(lambda **_: client, lambda: self.now)
            with self.assertRaises(RequestFailure) as caught:
                ReadClient(pool=pool).get_note('paper')
            self.assertEqual(caught.exception.category, 'rate_limit')
            self.assertEqual(caught.exception.retry_after, 60)
            self.assertEqual(adapter_send.call_count, 1)

    def test_per_account_remaining_zero_does_not_block_other_accounts_and_never_shortens_cooldown(self):
        class PacedFactory:
            def __init__(self):
                self.logins = 0
                self.next_nb = 0
                self.next_429 = None
            def __call__(self, **kwargs):
                if kwargs.get('username'):
                    self.logins += 1
                    if self.next_429 is not None:
                        wait = self.next_429
                        self.next_429 = None
                        raise RequestFailure('rate_limit', '/login', 429, wait, 'UpstreamRateLimit')
                class Client:
                    token_val = token(10000)
                    def __init__(self_c):
                        self_c.token = kwargs.get('token') or self_c.token_val
                        self_c.last_request = None
                        self_c.login_not_before = self.next_nb
                        self_c.request_lock = threading.RLock()
                return Client()

        pf = PacedFactory()
        pool = SessionPool(pf, lambda: self.now)
        pf.next_nb = self.now + 120
        pool.get('acct1', 'pw1', str(self.root))
        pf.next_nb = 0
        # Other account must NOT be blocked by acct1's x-ratelimit-remaining=0 pacing.
        pool.get('acct2', 'pw2', str(self.root))
        self.assertEqual(pf.logins, 2)
        # acct1 forcing login IS blocked for 120s.
        with self.assertRaises(RequestFailure) as caught:
            pool.get('acct1', 'pw1', str(self.root), force=True)
        self.assertEqual(caught.exception.error_type, 'LoginCooldown')
        # A shorter 429 later must never shorten an existing longer cooldown.
        with pool._locked_cache(str(self.root)) as cache:
            cache['global_login_not_before'] = self.now + 300
        # Advance 10s; simulate a manual 429 write of 60s via direct global check
        self.now += 10
        with self.assertRaises(RequestFailure) as caught2:
            pool.get('acct2', 'pw2', str(self.root), force=True)
        self.assertGreaterEqual(caught2.exception.retry_after, 289)

    def test_schedule_probe_uses_allow_login_false_and_never_calls_login(self):
        import io
        from contextlib import redirect_stdout
        from app import schedule_probe
        logins = []
        def tracking_factory(**kwargs):
            if kwargs.get('username'):
                logins.append(kwargs['username'])
                raise AssertionError('schedule_probe must never call /login')
            return self.factory(**kwargs)
        test_pool = SessionPool(tracking_factory, lambda: self.now)
        with patch('app.openreview_sessions.POOL', test_pool), \
             patch('app.schedule_probe.logging.disable'), \
             patch('app.schedule_probe.credentials_for_paper', return_value=('mfa-user', 'pw')), \
             patch('app.schedule_probe.connect') as mock_connect, \
             patch('app.schedule_probe.refresh_shared') as mock_refresh, \
             patch('sys.argv', ['schedule_probe', 'ICLR.cc/2026/Conference', 'paper1']):
            out = io.StringIO()
            with redirect_stdout(out):
                schedule_probe.main()
            self.assertEqual(json.loads(out.getvalue()), {'ok': True})
            self.assertEqual(logins, [])
            mock_refresh.assert_called_once()
            mock_connect.return_value.close.assert_called_once()


class DiagnosticsTests(unittest.TestCase):
    def test_retry_headers_and_failure_categories(self):
        self.assertEqual(retry_seconds({'Retry-After':'24'},1000),24)
        date=format_datetime(datetime.fromtimestamp(1060,timezone.utc),usegmt=True)
        self.assertEqual(retry_seconds({'Retry-After':date},1000),60)
        self.assertEqual(retry_seconds({'X-RateLimit-Reset':'1080'},1000),80)
        self.assertEqual(retry_seconds({'RateLimit-Reset':'60'},1000),60)
        self.assertEqual(retry_seconds({},1000),60)
        self.assertEqual(failure_for(requests.Timeout('secret')).category,'timeout')
        self.assertEqual(failure_for(requests.ConnectionError('secret')).category,'network')
        self.assertEqual(failure_for(Exception(),{'status':503}).category,'upstream')
        self.assertEqual(failure_for(Exception(),{'status':426,'endpoint':'/notes'}).category,'client_version')
        err_426=failure_for(RuntimeError({'name':'ClientVersionError','status':426,'message':'outdated'}))
        self.assertEqual(err_426.category,'client_version')
        self.assertEqual(err_426.status,426)
        self.assertIn('openreview-py',err_426.as_dict()['summary'])
        error=RequestFailure('rate_limit','/notes?private=query',429,75).as_dict()
        self.assertEqual(error['endpoint'],'/api');self.assertEqual(d.retry_delay(error,1,1800),76)
        login_429=RequestFailure('rate_limit','/login',429,60).as_dict()
        self.assertEqual([d.retry_delay(login_429,i,1800) for i in range(1,7)],[61,120,240,480,960,1800])
        long_429=RequestFailure('rate_limit','/login',429,900).as_dict()
        self.assertEqual(d.retry_delay(long_429,1,1800),901)
        self.assertEqual(d.retry_delay({'category':'mfa_required'},1,1800),60)
        self.assertEqual(d.retry_delay({'category':'mfa_required'},1,30),30)
        self.assertEqual([d.retry_delay({'category':'network'},i,1800) for i in range(1,6)],[60,120,240,300,300])
        self.assertEqual(d.retry_delay({'category':'permission'},1,1800),1800)

    def test_error_history_survives_connection_and_recovers(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'state.sqlite3'
            with closing(sqlite3.connect(path)) as db, db:
                d.initialize(db);d.record(db,'paper',RequestFailure('rate_limit','/login',429,60).as_dict(),1000)
            with closing(sqlite3.connect(path)) as db, db:
                self.assertEqual(d.latest(db)['paper']['http_status'],429)
                self.assertIsNone(d.latest(db)['paper']['resolved_at'])
                d.resolved(db,'paper',1100)
                self.assertEqual(d.latest(db)['paper']['resolved_at'],1100)
                self.assertEqual(d.latest(db)['paper']['occurred_at'],1000)


if __name__=='__main__':unittest.main()
