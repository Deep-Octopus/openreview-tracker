"""Encrypted, process-shared OpenReview sessions and safe request diagnostics.

Never log credentials, tokens, query strings, response bodies or review text.
"""
import base64
from contextlib import contextmanager
from email.utils import parsedate_to_datetime
import hashlib
import importlib.metadata
import json
import logging
import math
import os
from pathlib import Path
import secrets
import sys
import tempfile
import threading
import time
from urllib.parse import urlparse

from cryptography.fernet import Fernet

from .monitor_accounts import totp_secret_for_credentials
from .platform_compat import advisory_file_lock
from .totp import generate_totp

_MONITORED_CLIENT_CLS = None


def _get_requests():
    import requests as _requests
    return _requests


def _get_monitored_client_cls():
    global _MONITORED_CLIENT_CLS
    if _MONITORED_CLIENT_CLS is not None:
        return _MONITORED_CLIENT_CLS
    import openreview

    class MonitoredClient(openreview.api.OpenReviewClient):
        def __init__(self, **kwargs):
            self.last_request = None
            self.login_not_before = 0
            self.login_rate_limited = False
            self._tracking_installed = False
            self._restoring_token = bool(kwargs.get('token'))
            self._allow_login = bool(kwargs.get('username') and kwargs.get('password'))
            self.request_lock = threading.RLock()
            try:
                super().__init__(**kwargs)
                self._restoring_token = False
                self._track_session()
            except Exception as exc:
                raise failure_for(exc, self.last_request) from None

        def login_user(self, *args, **kwargs):
            if not self._allow_login:
                return None  # Ignore the SDK's ambient credential fallback.
            self._track_session()
            kwargs['expiresIn'] = 604800
            return super().login_user(*args, **kwargs)

        def get_profile(self, *args, **kwargs):
            # The SDK asks /profiles with no id on token restore (HTTP 400 on API v2).
            # The first real read validates the token and refreshes once on HTTP 401.
            if self._restoring_token:
                return None
            self._track_session()
            return super().get_profile(*args, **kwargs)

        def _track_session(self):
            if self._tracking_installed:
                return
            self._tracking_installed = True
            original = self.session.send
            for adapter in self.session.adapters.values():
                # Never let urllib3 blindly hammer OpenReview 8 times on HTTP 429.
                forcelist = tuple(code for code in (adapter.max_retries.status_forcelist or ()) if code != 429)
                adapter.max_retries = adapter.max_retries.new(
                    total=2,
                    status_forcelist=forcelist,
                    respect_retry_after_header=False,
                )

            def send(request, **kwargs):
                path = urlparse(request.url).path
                endpoint = path if path in ENDPOINTS else '/api'
                self.last_request = {'endpoint': endpoint}
                kwargs['timeout'] = kwargs.get('timeout') or (10, 30)
                response = original(request, **kwargs)
                headers = {k.lower(): v for k, v in response.headers.items()}
                self.last_request = {'endpoint': endpoint, 'status': response.status_code}
                if endpoint == '/login' and (
                    response.status_code == 429
                    or headers.get('x-ratelimit-remaining', headers.get('ratelimit-remaining')) == '0'
                ):
                    wait = retry_seconds(headers)
                    self.login_not_before = time.time() + wait
                    self.login_rate_limited = response.status_code == 429
                    self.last_request['retry_after'] = wait
                if endpoint == '/login' and response.status_code == 200:
                    try:
                        payload = response.json()
                    except (ValueError, TypeError):
                        payload = None
                    if isinstance(payload, dict) and payload.get('mfaPending'):
                        # Older SDKs read token unconditionally and turn this into KeyError.
                        # Never expose or log the pending MFA token or response body.
                        challenge = MfaRequired(payload)
                        challenge.login_not_before = self.login_not_before
                        raise challenge
                if response.status_code == 429:
                    self.last_request['retry_after'] = retry_seconds(headers)
                return response

            self.session.send = send

    _MONITORED_CLIENT_CLS = MonitoredClient
    return _MONITORED_CLIENT_CLS


def __getattr__(name):
    if name == 'MonitoredClient':
        return _get_monitored_client_cls()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

log = logging.getLogger('monitor')
TOTP_FAILURE_COOLDOWN = 900
ENDPOINTS = {
    '/login', '/notes', '/profiles', '/invitations', '/groups',
    '/references', '/edges', '/mfa/challenge', '/mfa/verify',
}
LABELS = {
    'rate_limit': 'OpenReview 暂时限流',
    'authentication': 'OpenReview 登录或会话认证失败',
    'mfa_required': 'OpenReview 要求完成双因素验证（动态验证码或邮箱验证码）',
    'mfa_invalid': '验证码未通过，请检查验证码后重试',
    'mfa_expired': '验证请求已过期，请重新验证登录',
    'permission': '当前身份没有读取权限',
    'not_found': '论文或记录不存在或不可见',
    'client_version': 'OpenReview 客户端版本过旧，服务端拒绝请求，请升级 openreview-py',
    'upstream': 'OpenReview 服务暂时异常',
    'timeout': 'OpenReview 请求超时',
    'network': '无法连接 OpenReview',
    'invalid_response': 'OpenReview 返回内容无法解析',
    'invalid_data': '返回的论文数据不完整',
    'internal': '本地检查处理异常',
}

_FLIGHT_LOCKS_GUARD = threading.Lock()
_FLIGHT_LOCKS: dict[tuple[str | None, str], threading.RLock] = {}


def mfa_headers():
    """Match openreview-py's standard request headers for /mfa/* endpoints."""
    try:
        version = importlib.metadata.version('openreview-py')
    except Exception:
        version = '2.11.0'
    py_ver = f'{sys.version_info.major}.{sys.version_info.minor}'
    return {
        'User-Agent': f'openreview-py/{version} (Python/{py_ver})',
        'Accept': 'application/json',
    }


class RequestFailure(RuntimeError):
    def __init__(self, category, endpoint='/api', status=None, retry_after=None, error_type=None):
        self.category = category
        self.endpoint = endpoint if endpoint in ENDPOINTS else '/api'
        self.status = status if isinstance(status, int) else None
        self.retry_after = (
            max(1, min(86400, float(retry_after)))
            if isinstance(retry_after, (int, float)) and math.isfinite(retry_after)
            else None
        )
        self.error_type = error_type if isinstance(error_type, str) and error_type.isidentifier() else None
        super().__init__(
            LABELS.get(category, LABELS['internal'])
            + f' (endpoint={self.endpoint}, HTTP={self.status or "unknown"})'
        )

    def as_dict(self):
        return {
            'category': self.category,
            'summary': LABELS.get(self.category, LABELS['internal']),
            'endpoint': self.endpoint,
            'http_status': self.status,
            'retry_after': self.retry_after,
            'error_type': self.error_type,
        }


class MfaRequired(RequestFailure):
    def __init__(self, payload, *, error_type='MFARequired'):
        super().__init__('mfa_required', '/login', 200, error_type=error_type)
        payload = payload or {}
        self.pending_token = payload.get('mfaPendingToken')
        self.methods = [m for m in payload.get('mfaMethods', []) if m in ('totp', 'emailOtp')]
        self.preferred = payload.get('preferredMethod')
        self.login_not_before = 0


def retry_seconds(headers, now=None):
    now = time.time() if now is None else now
    normalized = {k.lower(): str(v) for k, v in headers.items()}
    value = normalized.get('retry-after')
    if value:
        try:
            return max(1, min(86400, float(value)))
        except ValueError:
            try:
                return max(1, min(86400, parsedate_to_datetime(value).timestamp() - now))
            except (ValueError, TypeError, OverflowError):
                pass
    for key, absolute in [('x-ratelimit-reset', True), ('ratelimit-reset', False)]:
        try:
            value = float(normalized[key])
            value = value - now if absolute else value
            if math.isfinite(value):
                return max(1, min(86400, value))
        except (KeyError, ValueError, OverflowError):
            pass
    return 60


def failure_for(exc, request=None):
    if isinstance(exc, RequestFailure):
        return exc
    request = request or {}
    status = request.get('status')
    endpoint = request.get('endpoint', '/api')
    exc_payload = exc.args[0] if getattr(exc, 'args', None) and isinstance(exc.args[0], dict) else None
    is_client_version = (
        status == 426
        or type(exc).__name__ == 'ClientVersionError'
        or (exc_payload is not None and (exc_payload.get('status') == 426 or exc_payload.get('name') == 'ClientVersionError'))
    )
    if is_client_version:
        category = 'client_version'
        status = status or 426
    elif status == 429:
        category = 'rate_limit'
    elif status == 401:
        category = 'authentication'
    elif status == 403:
        category = 'permission'
    elif status == 404:
        category = 'not_found'
    elif isinstance(status, int) and status >= 500:
        category = 'upstream'
    else:
        _requests = sys.modules.get('requests')
        if isinstance(exc, TimeoutError) or (_requests is not None and isinstance(exc, _requests.exceptions.Timeout)):
            category = 'timeout'
        elif _requests is not None and isinstance(exc, _requests.exceptions.RequestException):
            category = 'network'
        else:
            category = 'invalid_response'
    error_type = 'UpstreamRateLimit' if category == 'rate_limit' else type(exc).__name__
    return RequestFailure(category, endpoint, status, request.get('retry_after'), error_type)


def token_expiry(token, now):
    try:
        payload = token.split('.')[1]
        payload += '=' * (-len(payload) % 4)
        value = json.loads(base64.urlsafe_b64decode(payload)).get('exp')
        if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
            return float(value)
    except Exception:
        pass
    return now + 300


def _num(value, default=0.0):
    if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
        return float(value)
    return float(default)


def _normalize_account_meta(raw):
    raw = raw if isinstance(raw, dict) else {}
    last_step = raw.get('last_totp_step', -1)
    if not isinstance(last_step, int) or isinstance(last_step, bool):
        last_step = -1
    consec = raw.get('consecutive_429', 0)
    if not isinstance(consec, int) or isinstance(consec, bool) or consec < 0:
        consec = 0
    return {
        'mfa_required': bool(raw.get('mfa_required', False)),
        'has_mfa': bool(raw.get('has_mfa', False)),
        'mfa_since': _num(raw.get('mfa_since', 0)),
        'login_not_before': _num(raw.get('login_not_before', 0)),
        'consecutive_429': consec,
        'totp_cooldown_until': _num(raw.get('totp_cooldown_until', 0)),
        'last_totp_step': last_step,
    }


def _normalize_pending_entry(raw):
    if not (
        isinstance(raw, dict)
        and isinstance(raw.get('token'), str)
        and isinstance(raw.get('methods'), list)
        and isinstance(raw.get('id'), str)
        and isinstance(raw.get('expires'), (int, float))
        and not isinstance(raw.get('expires'), bool)
    ):
        return None
    legacy_retry = _num(raw.get('retry_at', 0))
    email_retry = _num(raw.get('email_retry_at', legacy_retry))
    verify_retry = _num(raw.get('verify_retry_at', legacy_retry))
    return {
        'token': raw['token'],
        'methods': list(raw['methods']),
        'preferred': raw.get('preferred'),
        'id': raw['id'],
        'expires': float(raw['expires']),
        'email_after': _num(raw.get('email_after', 0)),
        'email_retry_at': email_retry,
        'verify_retry_at': verify_retry,
    }


def _normalize_cache(data, now):
    if not isinstance(data, dict):
        data = {}
    pending = data.get('pending', {})
    clean_pending = {}
    if isinstance(pending, dict):
        for k, v in pending.items():
            norm = _normalize_pending_entry(v)
            if isinstance(k, str) and norm and norm['expires'] > now:
                clean_pending[k] = norm
    data['pending'] = clean_pending

    saved = data.get('sessions', {})
    clean_sessions = {}
    if isinstance(saved, dict):
        for k, v in saved.items():
            if (
                isinstance(k, str)
                and isinstance(v, dict)
                and isinstance(v.get('token'), str)
                and isinstance(v.get('expires'), (int, float))
                and not isinstance(v.get('expires'), bool)
            ):
                clean_sessions[k] = {'token': v['token'], 'expires': float(v['expires'])}
    data['sessions'] = clean_sessions

    accounts = data.get('accounts', {})
    clean_accounts = {}
    if isinstance(accounts, dict):
        for k, v in accounts.items():
            if isinstance(k, str) and isinstance(v, dict):
                clean_accounts[k] = _normalize_account_meta(v)
    data['accounts'] = clean_accounts

    legacy_global = _num(data.get('login_not_before', 0))
    global_nb = _num(data.get('global_login_not_before', legacy_global))
    data['global_login_not_before'] = max(global_nb, legacy_global)
    data['login_not_before'] = data['global_login_not_before']
    return data


def _get_flight_rlock(directory, key):
    norm_dir = str(Path(directory).resolve()) if directory else None
    lock_key = (norm_dir, key)
    with _FLIGHT_LOCKS_GUARD:
        lock = _FLIGHT_LOCKS.get(lock_key)
        if lock is None:
            lock = threading.RLock()
            _FLIGHT_LOCKS[lock_key] = lock
        return lock


class SessionPool:
    def __init__(self, factory=None, clock=time.time):
        self._factory = factory
        self.clock = clock
        self.lock = threading.RLock()
        self.clients = {}
        self.volatile = {}

    @property
    def factory(self):
        return self._factory if self._factory is not None else _get_monitored_client_cls()

    @factory.setter
    def factory(self, value):
        self._factory = value

    @contextmanager
    def _account_flight_lock(self, directory, key):
        """Serialize /login and /mfa/* network calls for one account without blocking others."""
        rlock = _get_flight_rlock(directory, key)
        with rlock:
            if not directory:
                yield
                return
            root = Path(directory)
            root.mkdir(parents=True, exist_ok=True)
            lock_path = root / f'.openreview-acct-{key[:16]}.lock'
            with advisory_file_lock(lock_path, exclusive=True):
                yield

    def _read_cache(self, directory):
        """Short read-only snapshot of encrypted cache; never writes disk or holds locks across I/O."""
        now = self.clock()
        if not directory:
            with self.lock:
                _normalize_cache(self.volatile, now)
                return json.loads(json.dumps(self.volatile))
        root = Path(directory)
        key_path = root / 'settings.key'
        path = root / 'openreview-sessions.enc'
        if not key_path.exists() or not path.exists():
            return _normalize_cache({}, now)
        lock_path = root / 'openreview-sessions.lock'
        if not lock_path.exists():
            try:
                cipher = Fernet(key_path.read_bytes())
                data = json.loads(cipher.decrypt(path.read_bytes()))
            except Exception:
                data = {}
            return _normalize_cache(data, now)
        with advisory_file_lock(lock_path, exclusive=False):
            try:
                cipher = Fernet(key_path.read_bytes())
                data = json.loads(cipher.decrypt(path.read_bytes()))
            except Exception:
                data = {}
        return _normalize_cache(data, now)

    @contextmanager
    def _locked_cache(self, directory):
        """Short exclusive read-modify-write transaction on encrypted cache."""
        now = self.clock()
        if not directory:
            with self.lock:
                _normalize_cache(self.volatile, now)
                yield self.volatile
                _normalize_cache(self.volatile, self.clock())
            return
        root = Path(directory)
        root.mkdir(parents=True, exist_ok=True)
        with advisory_file_lock(root / 'openreview-sessions.lock', exclusive=True):
            cipher = Fernet((root / 'settings.key').read_bytes())
            path = root / 'openreview-sessions.enc'
            try:
                data = json.loads(cipher.decrypt(path.read_bytes()))
            except Exception:
                data = {}
            data = _normalize_cache(data, now)
            try:
                yield data
            finally:
                # The complete cache, including credential fingerprints, is encrypted.
                now_end = self.clock()
                data['sessions'] = {
                    k: v for k, v in data.get('sessions', {}).items()
                    if v.get('expires', 0) > now_end
                }
                if len(data['sessions']) > 200:
                    data['sessions'] = dict(
                        sorted(data['sessions'].items(), key=lambda item: item[1]['expires'], reverse=True)[:200]
                    )
                if len(data.get('accounts', {})) > 400:
                    active_keys = set(data['sessions']) | set(data.get('pending', {}))
                    extras = [k for k in data['accounts'] if k not in active_keys]
                    for k in extras[: max(0, len(data['accounts']) - 400)]:
                        data['accounts'].pop(k, None)
                data['login_not_before'] = _num(data.get('global_login_not_before', 0))
                fd, name = tempfile.mkstemp(prefix='.sessions-', dir=root)
                try:
                    with os.fdopen(fd, 'wb') as out:
                        out.write(cipher.encrypt(json.dumps(data).encode()))
                        out.flush()
                        os.fsync(out.fileno())
                    os.replace(name, path)
                finally:
                    if os.path.exists(name):
                        os.unlink(name)

    @staticmethod
    def credential_key(username, password):
        return hashlib.sha256((str(username or '') + '\0' + str(password or '')).encode()).hexdigest()

    def _try_restore_session(self, saved, memory_key, directory, key, now):
        try:
            client = self.factory(baseurl='https://api2.openreview.net', token=saved['token'])
            if getattr(client, 'last_request', None) and client.last_request.get('status') == 401:
                raise RequestFailure('authentication', '/profiles', 401)
            with self.lock:
                self.clients[memory_key] = {'client': client, 'expires': saved['expires']}
            log.info('Restored encrypted OpenReview session without login')
            return client
        except RequestFailure as exc:
            if exc.status != 401:
                raise
            with self._locked_cache(directory) as cache:
                cur = cache.get('sessions', {}).get(key)
                if cur and cur.get('token') == saved['token']:
                    cache['sessions'].pop(key, None)
            return None

    def _resolve_totp_secret(self, username, password, directory, totp_secret=None):
        if isinstance(totp_secret, str) and totp_secret.strip():
            return totp_secret.strip()
        if username and password:
            return totp_secret_for_credentials(username, password, directory)
        return None

    def _eligible_totp_code(self, acct, totp_secret, now):
        if not totp_secret:
            return None
        if acct.get('totp_cooldown_until', 0) > now:
            return None
        try:
            code, step = generate_totp(totp_secret, timestamp=now)
        except ValueError:
            return None
        if step == acct.get('last_totp_step', -1):
            return None
        return code, step

    def _attempt_auto_totp(self, key, memory_key, directory, pending, totp_secret):
        now = self.clock()
        if not pending or pending.get('expires', 0) <= now:
            return None
        if 'totp' not in pending.get('methods', []):
            return None
        if pending.get('verify_retry_at', 0) > now:
            return None
        cache = self._read_cache(directory)
        acct = cache.get('accounts', {}).get(key) or _normalize_account_meta({})
        eligible = self._eligible_totp_code(acct, totp_secret, now)
        if not eligible:
            return None
        code, step = eligible
        # Record step before HTTP so concurrent/retry paths never replay the same 30s code.
        with self._locked_cache(directory) as mutable:
            m_acct = _normalize_account_meta(mutable.setdefault('accounts', {}).get(key))
            if m_acct.get('totp_cooldown_until', 0) > now or m_acct.get('last_totp_step', -1) == step:
                return None
            m_acct['last_totp_step'] = step
            mutable['accounts'][key] = m_acct

        endpoint = '/mfa/verify'
        payload = {'mfaPendingToken': pending['token'], 'method': 'totp', 'code': code}
        status = None
        response = None
        _requests = _get_requests()
        try:
            with _requests.Session() as transport:
                response = transport.post(
                    'https://api2.openreview.net' + endpoint,
                    json=payload,
                    headers=mfa_headers(),
                    timeout=(10, 30),
                )
            status = response.status_code
        except _requests.RequestException:
            status = None

        now_after = self.clock()
        token = None
        expires = 0
        if response is not None and status is not None and 200 <= status < 300:
            try:
                parsed = response.json()
                candidate = parsed.get('token') if isinstance(parsed, dict) else None
                if isinstance(candidate, str) and candidate:
                    exp = token_expiry(candidate, now_after)
                    if exp > now_after + 60:
                        token, expires = candidate, exp
            except (ValueError, TypeError):
                token = None

        if token:
            with self._locked_cache(directory) as mutable:
                mutable.setdefault('sessions', {})[key] = {'token': token, 'expires': expires}
                mutable.setdefault('pending', {}).pop(key, None)
                m_acct = _normalize_account_meta(mutable.setdefault('accounts', {}).get(key))
                m_acct['mfa_required'] = False
                m_acct['has_mfa'] = True
                m_acct['mfa_since'] = 0
                m_acct['consecutive_429'] = 0
                m_acct['totp_cooldown_until'] = 0
                m_acct['last_totp_step'] = step
                mutable['accounts'][key] = m_acct
            client = self.factory(baseurl='https://api2.openreview.net', token=token)
            with self.lock:
                self.clients[memory_key] = {'client': client, 'expires': expires}
            log.info('Renewed OpenReview session automatically via TOTP')
            return client

        # Safety valve: any auto-TOTP failure trips circuit breaker + 15m cooldown to prevent 429 loops.
        wait = retry_seconds(response.headers, now_after) if (response is not None and status == 429) else None
        with self._locked_cache(directory) as mutable:
            m_acct = _normalize_account_meta(mutable.setdefault('accounts', {}).get(key))
            m_acct['mfa_required'] = True
            m_acct['has_mfa'] = True
            m_acct['mfa_since'] = m_acct['mfa_since'] or now_after
            cooldown_until = now_after + TOTP_FAILURE_COOLDOWN
            if wait is not None:
                cooldown_until = max(cooldown_until, now_after + wait)
            m_acct['totp_cooldown_until'] = max(m_acct.get('totp_cooldown_until', 0), cooldown_until)
            mutable['accounts'][key] = m_acct
            cur = mutable.get('pending', {}).get(key)
            if cur and secrets.compare_digest(cur.get('id', ''), pending.get('id', '')):
                if status == 429 and wait is not None:
                    cur['verify_retry_at'] = max(cur.get('verify_retry_at', 0), now_after + wait)
                elif status == 410:
                    mutable['pending'].pop(key, None)
        log.warning('Automatic TOTP verification failed; falling back to manual 2FA with cooldown')
        if status == 429 and wait is not None:
            raise RequestFailure('rate_limit', endpoint, 429, wait, 'UpstreamRateLimit')
        raise MfaRequired(
            {
                'mfaPendingToken': pending.get('token'),
                'mfaMethods': pending.get('methods', []),
                'preferredMethod': pending.get('preferred'),
            },
            error_type='TOTPAutoFailed',
        )

    def _check_pre_login_gates(self, cache, key, now, *, interactive, allow_login, directory, totp_secret=None):
        acct = cache.get('accounts', {}).get(key) or _normalize_account_meta({})
        can_auto_totp = self._eligible_totp_code(acct, totp_secret, now) is not None
        pending = cache.get('pending', {}).get(key)
        if pending and pending.get('expires', 0) > now:
            if (
                can_auto_totp
                and 'totp' in pending.get('methods', [])
                and pending.get('verify_retry_at', 0) <= now
            ):
                return 'auto_totp_pending'
            raise MfaRequired({
                'mfaPendingToken': pending['token'],
                'mfaMethods': pending['methods'],
                'preferredMethod': pending.get('preferred'),
            })
        if not allow_login:
            raise RequestFailure('authentication', '/login', 401, error_type='LoginDisallowed')
        if not interactive and (acct.get('mfa_required') or acct.get('has_mfa')) and not can_auto_totp:
            if not acct.get('mfa_required'):
                with self._locked_cache(directory) as mutable:
                    m_acct = _normalize_account_meta(mutable.setdefault('accounts', {}).get(key))
                    m_acct['mfa_required'] = True
                    m_acct['has_mfa'] = True
                    if not m_acct['mfa_since']:
                        m_acct['mfa_since'] = now
                    mutable['accounts'][key] = m_acct
            raise MfaRequired({}, error_type='MFABlocked')
        blocked = max(cache.get('global_login_not_before', 0), acct.get('login_not_before', 0))
        if blocked > now:
            raise RequestFailure('rate_limit', '/login', 429, blocked - now, 'LoginCooldown')
        return 'login'

    def get(
        self,
        username=None,
        password=None,
        directory=None,
        force=False,
        *,
        interactive=False,
        allow_login=True,
        totp_secret=None,
    ):
        if bool(username) != bool(password):
            raise ValueError('Set both OpenReview credentials')
        key = self.credential_key(username, password)
        memory_key = (directory, key)
        now = self.clock()

        with self.lock:
            entry = self.clients.get(memory_key)
            if entry and not force and entry['expires'] > now + 60:
                return entry['client']
            if not username:
                client = self.factory(baseurl='https://api2.openreview.net')
                self.clients[memory_key] = {'client': client, 'expires': now + 3600}
                return client

        effective_totp = self._resolve_totp_secret(username, password, directory, totp_secret)

        # Fast path: short read-only cache check (never blocks other accounts).
        cache = self._read_cache(directory)
        saved = cache.get('sessions', {}).get(key)
        if saved and not force and saved.get('expires', 0) > now + 60:
            restored = self._try_restore_session(saved, memory_key, directory, key, now)
            if restored is not None:
                return restored
        self._check_pre_login_gates(
            cache, key, now,
            interactive=interactive, allow_login=allow_login, directory=directory, totp_secret=effective_totp,
        )

        # Slow path: serialize login only for this specific credential_key.
        with self._account_flight_lock(directory, key):
            now = self.clock()
            with self.lock:
                entry = self.clients.get(memory_key)
                if entry and not force and entry['expires'] > now + 60:
                    return entry['client']
            cache = self._read_cache(directory)
            saved = cache.get('sessions', {}).get(key)
            if saved and not force and saved.get('expires', 0) > now + 60:
                restored = self._try_restore_session(saved, memory_key, directory, key, now)
                if restored is not None:
                    return restored
            elif saved and (force or saved.get('expires', 0) <= now + 60):
                with self._locked_cache(directory) as mutable:
                    mutable.setdefault('sessions', {}).pop(key, None)
            gate = self._check_pre_login_gates(
                cache, key, now,
                interactive=interactive, allow_login=allow_login, directory=directory, totp_secret=effective_totp,
            )
            if gate == 'auto_totp_pending':
                pending = cache.get('pending', {}).get(key)
                renewed = self._attempt_auto_totp(key, memory_key, directory, pending, effective_totp)
                if renewed is not None:
                    return renewed
                raise MfaRequired({
                    'mfaPendingToken': pending['token'],
                    'mfaMethods': pending['methods'],
                    'preferredMethod': pending.get('preferred'),
                })

            # Perform HTTP /login WITHOUT holding self.lock or openreview-sessions.lock.
            try:
                client = self.factory(baseurl='https://api2.openreview.net', username=username, password=password)
            except RequestFailure as exc:
                now_after = self.clock()
                saved_pending = None
                with self._locked_cache(directory) as mutable:
                    acct = _normalize_account_meta(mutable.setdefault('accounts', {}).get(key))
                    if isinstance(exc, MfaRequired):
                        acct['mfa_required'] = True
                        acct['has_mfa'] = True
                        acct['mfa_since'] = acct['mfa_since'] or now_after
                        exc_nb = _num(getattr(exc, 'login_not_before', 0))
                        if exc_nb > now_after:
                            acct['login_not_before'] = max(acct['login_not_before'], exc_nb)
                        if isinstance(exc.pending_token, str) and exc.methods:
                            saved_pending = {
                                'token': exc.pending_token,
                                'methods': list(exc.methods),
                                'preferred': exc.preferred,
                                'id': secrets.token_urlsafe(24),
                                'expires': min(now_after + 600, token_expiry(exc.pending_token, now_after)),
                                'email_after': 0,
                                'email_retry_at': 0,
                                'verify_retry_at': 0,
                            }
                            mutable.setdefault('pending', {})[key] = saved_pending
                    if exc.status == 429:
                        wait = exc.retry_after or 60
                        until = now_after + wait + 1
                        acct['login_not_before'] = max(acct['login_not_before'], until)
                        acct['consecutive_429'] = acct.get('consecutive_429', 0) + 1
                        mutable['global_login_not_before'] = max(mutable.get('global_login_not_before', 0), until)
                    mutable['accounts'][key] = acct
                if isinstance(exc, MfaRequired) and saved_pending and effective_totp:
                    renewed = self._attempt_auto_totp(key, memory_key, directory, saved_pending, effective_totp)
                    if renewed is not None:
                        return renewed
                raise

            now_after = self.clock()
            token = client.token
            expires = token_expiry(token, now_after)
            client_nb = _num(getattr(client, 'login_not_before', 0))
            with self._locked_cache(directory) as mutable:
                acct = _normalize_account_meta(mutable.setdefault('accounts', {}).get(key))
                acct['mfa_required'] = False
                acct['mfa_since'] = 0
                acct['consecutive_429'] = 0
                acct['totp_cooldown_until'] = 0
                if client_nb > now_after:
                    # 200 OK with x-ratelimit-remaining=0 only paces this account, never other accounts.
                    acct['login_not_before'] = max(acct['login_not_before'], client_nb)
                mutable['accounts'][key] = acct
                mutable.setdefault('sessions', {})[key] = {'token': token, 'expires': expires}
                mutable.setdefault('pending', {}).pop(key, None)
            with self.lock:
                self.clients[memory_key] = {'client': client, 'expires': expires}
            log.info('Created shared OpenReview login session')
            return client

    def _status_from_cache(self, cache, key, now, *, totp_configured=False):
        acct = cache.get('accounts', {}).get(key) or _normalize_account_meta({})
        login_nb = max(cache.get('global_login_not_before', 0), acct.get('login_not_before', 0))
        login_retry_at = login_nb if login_nb > now else 0
        mfa_blocked = bool(acct.get('mfa_required', False))
        has_mfa = bool(acct.get('has_mfa', False))
        meta = {
            'login_retry_at': login_retry_at,
            'verify_retry_at': 0,
            'email_retry_at': 0,
            'mfa_blocked': mfa_blocked,
            'has_mfa': has_mfa,
            'totp_configured': bool(totp_configured),
        }
        saved = cache.get('sessions', {}).get(key)
        if saved and saved.get('expires', 0) > now + 60:
            return {
                'status': 'authenticated',
                'expires_at': saved['expires'],
                **meta,
                'mfa_blocked': False,
            }
        pending = cache.get('pending', {}).get(key)
        if pending and pending.get('expires', 0) > now:
            email_retry = max(pending.get('email_after', 0), pending.get('email_retry_at', 0))
            verify_retry = pending.get('verify_retry_at', 0)
            return {
                'status': 'mfa_required',
                'challenge_id': pending['id'],
                'methods': pending['methods'],
                'preferred_method': pending.get('preferred'),
                'expires_at': pending['expires'],
                **meta,
                'email_retry_at': email_retry if email_retry > now else 0,
                'verify_retry_at': verify_retry if verify_retry > now else 0,
            }
        return {'status': 'unverified', 'expires_at': None, **meta}

    def auth_status(self, username, password, directory, *, totp_configured=False):
        key = self.credential_key(username, password)
        now = self.clock()
        cache = self._read_cache(directory)
        return self._status_from_cache(cache, key, now, totp_configured=totp_configured)

    def accounts_summary(self, accounts_map, directory):
        """Return compact non-sensitive session status for all saved accounts in one read."""
        now = self.clock()
        cache = self._read_cache(directory)
        summary = {}
        for account_id, account in (accounts_map or {}).items():
            username = account.get('username')
            password = account.get('password')
            totp_configured = bool(account.get('totp_secret'))
            if not username or not password:
                summary[account_id] = {
                    'auth_status': 'unverified',
                    'expires_at': None,
                    'mfa_blocked': False,
                    'has_mfa': False,
                    'login_retry_at': 0,
                    'totp_configured': totp_configured,
                }
                continue
            key = self.credential_key(username, password)
            info = self._status_from_cache(cache, key, now, totp_configured=totp_configured)
            summary[account_id] = {
                'auth_status': info['status'],
                'expires_at': info.get('expires_at'),
                'mfa_blocked': info['mfa_blocked'],
                'has_mfa': info['has_mfa'],
                'login_retry_at': info['login_retry_at'],
                'totp_configured': totp_configured,
            }
        return summary

    def begin_auth(self, username, password, directory, *, totp_configured=False, totp_secret=None):
        try:
            self.get(username, password, directory, interactive=True, totp_secret=totp_secret)
        except MfaRequired:
            pass
        return self.auth_status(username, password, directory, totp_configured=totp_configured)

    def clear_totp_cooldown(self, username, password, directory):
        key = self.credential_key(username, password)
        with self._locked_cache(directory) as cache:
            if key in cache.get('accounts', {}):
                acct = _normalize_account_meta(cache['accounts'][key])
                acct['totp_cooldown_until'] = 0
                acct['last_totp_step'] = -1
                cache['accounts'][key] = acct

    def mfa_action(self, username, password, directory, challenge_id, action, method=None, code=None, *, totp_configured=False):
        key = self.credential_key(username, password)
        if action == 'cancel':
            with self._locked_cache(directory) as cache:
                now = self.clock()
                pending = cache.setdefault('pending', {}).get(key)
                if pending and pending.get('expires', 0) > now and challenge_id:
                    if not secrets.compare_digest(pending.get('id', ''), challenge_id):
                        raise RequestFailure('mfa_expired', '/mfa/verify')
                cache['pending'].pop(key, None)
                return self._status_from_cache(cache, key, now, totp_configured=totp_configured)

        with self._account_flight_lock(directory, key):
            now = self.clock()
            cache = self._read_cache(directory)
            pending = cache.get('pending', {}).get(key)
            if not pending or pending.get('expires', 0) <= now or not secrets.compare_digest(pending.get('id', ''), challenge_id):
                raise RequestFailure('mfa_expired', '/mfa/verify')
            if method not in pending['methods'] or method not in ('totp', 'emailOtp'):
                raise ValueError('请选择支持的验证方式')
            endpoint = '/mfa/challenge' if action == 'email' else '/mfa/verify'
            if action == 'email':
                if method != 'emailOtp':
                    raise ValueError('此方式无需发送邮件')
                blocked = max(pending.get('email_retry_at', 0), pending.get('email_after', 0))
            else:
                blocked = pending.get('verify_retry_at', 0)
            if blocked > now:
                raise RequestFailure('rate_limit', endpoint, 429, blocked - now, 'LocalCooldown')
            payload = {'mfaPendingToken': pending['token'], 'method': method}
            if action != 'email':
                payload['code'] = code

            # Perform HTTP /mfa/* outside self.lock and openreview-sessions.lock.
            _requests = _get_requests()
            try:
                # A fresh transport deliberately has no automatic POST retries.
                with _requests.Session() as transport:
                    response = transport.post(
                        'https://api2.openreview.net' + endpoint,
                        json=payload,
                        headers=mfa_headers(),
                        timeout=(10, 30),
                    )
            except _requests.RequestException as exc:
                raise failure_for(exc, {'endpoint': endpoint}) from None

            status = response.status_code
            now_after = self.clock()
            if status == 426:
                raise RequestFailure('client_version', endpoint, 426)
            if status == 429:
                wait = retry_seconds(response.headers, now_after)
                with self._locked_cache(directory) as mutable:
                    cur = mutable.get('pending', {}).get(key)
                    if cur and secrets.compare_digest(cur.get('id', ''), challenge_id):
                        if action == 'email':
                            cur['email_retry_at'] = max(cur.get('email_retry_at', 0), now_after + wait)
                        else:
                            cur['verify_retry_at'] = max(cur.get('verify_retry_at', 0), now_after + wait)
                raise RequestFailure('rate_limit', endpoint, 429, wait, 'UpstreamRateLimit')
            if status >= 500:
                raise RequestFailure('upstream', endpoint, status)
            if status == 410:
                with self._locked_cache(directory) as mutable:
                    cur = mutable.get('pending', {}).get(key)
                    if cur and secrets.compare_digest(cur.get('id', ''), challenge_id):
                        mutable['pending'].pop(key, None)
                raise RequestFailure('mfa_expired', endpoint, status)
            if status in (400, 401, 403, 404, 422):
                # A rejected code must not destroy a still usable pending challenge.
                raise RequestFailure('mfa_invalid', endpoint, status)
            if not 200 <= status < 300:
                raise RequestFailure('invalid_response', endpoint, status)

            if action == 'email':
                with self._locked_cache(directory) as mutable:
                    cur = mutable.get('pending', {}).get(key)
                    email_after = now_after + 60
                    if cur and secrets.compare_digest(cur.get('id', ''), challenge_id):
                        cur['email_after'] = max(cur.get('email_after', 0), email_after)
                        result = self._status_from_cache(mutable, key, now_after, totp_configured=totp_configured)
                        result['message'] = '验证码已发送，请检查邮箱。'
                        return result
                    return {
                        'status': 'mfa_required',
                        'email_retry_at': email_after,
                        'message': '验证码已发送，请检查邮箱。',
                    }

            try:
                result = response.json()
                token = result['token']
            except (ValueError, KeyError, TypeError):
                raise RequestFailure('invalid_response', endpoint, status) from None
            if not isinstance(token, str) or not token:
                raise RequestFailure('invalid_response', endpoint, status)
            expires = token_expiry(token, now_after)
            if expires <= now_after + 60:
                raise RequestFailure('invalid_response', endpoint, status)
            with self._locked_cache(directory) as mutable:
                mutable.setdefault('sessions', {})[key] = {'token': token, 'expires': expires}
                mutable.setdefault('pending', {}).pop(key, None)
                acct = _normalize_account_meta(mutable.setdefault('accounts', {}).get(key))
                acct['mfa_required'] = False
                acct['has_mfa'] = True
                acct['mfa_since'] = 0
                acct['consecutive_429'] = 0
                acct['totp_cooldown_until'] = 0
                mutable['accounts'][key] = acct
                status_out = self._status_from_cache(mutable, key, now_after, totp_configured=totp_configured)
            with self.lock:
                self.clients.pop((directory, key), None)
            return status_out

    def forget(self, username, password, directory, *, preserve_mfa_to=None):
        key = self.credential_key(username, password)
        with self.lock:
            self.clients.pop((directory, key), None)
        with self._locked_cache(directory) as cache:
            now = self.clock()
            old_acct = cache.setdefault('accounts', {}).get(key) or {}
            had_pending = key in cache.get('pending', {})
            had_mfa = bool(old_acct.get('has_mfa') or old_acct.get('mfa_required') or had_pending)
            cache.setdefault('sessions', {}).pop(key, None)
            cache.setdefault('pending', {}).pop(key, None)
            cache['accounts'].pop(key, None)
            if preserve_mfa_to is not None and had_mfa:
                new_user, new_pass = preserve_mfa_to
                if new_user and new_pass:
                    new_key = self.credential_key(new_user, new_pass)
                    new_acct = _normalize_account_meta(cache['accounts'].get(new_key))
                    new_acct['has_mfa'] = True
                    new_acct['mfa_required'] = True
                    new_acct['mfa_since'] = new_acct['mfa_since'] or now
                    cache['accounts'][new_key] = new_acct

    def invalidate(self, username, password, directory, expected_token=None):
        key = self.credential_key(username, password)
        with self.lock:
            self.clients.pop((directory, key), None)
        with self._locked_cache(directory) as data:
            saved = data.setdefault('sessions', {}).get(key)
            if expected_token is None or (saved and saved.get('token') == expected_token):
                data['sessions'].pop(key, None)


POOL = SessionPool()


class ReadClient:
    def __init__(
        self,
        username=None,
        password=None,
        pool=None,
        directory=None,
        *,
        interactive=False,
        allow_login=True,
        totp_secret=None,
    ):
        self.username = username
        self.password = password
        self.pool = pool or POOL
        self.directory = directory if directory is not None else os.getenv('MONITOR_SETTINGS_DIR')
        self.interactive = interactive
        self.allow_login = allow_login
        self.totp_secret = totp_secret
        self.pool.get(
            username, password, self.directory,
            interactive=interactive, allow_login=allow_login, totp_secret=totp_secret,
        )

    def __getattr__(self, name):
        client = self.pool.get(
            self.username, self.password, self.directory,
            interactive=self.interactive, allow_login=self.allow_login, totp_secret=self.totp_secret,
        )
        target = getattr(client, name)
        if not callable(target) or not name.startswith('get_'):
            return target

        def read(*args, **kwargs):
            current = self.pool.get(
                self.username, self.password, self.directory,
                interactive=self.interactive, allow_login=self.allow_login, totp_secret=self.totp_secret,
            )
            # Requests and diagnostics for one identity must not race between web threads.
            with current.request_lock:
                current.last_request = None
                try:
                    return getattr(current, name)(*args, **kwargs)
                except Exception as exc:
                    error = failure_for(exc, current.last_request)
            if error.status == 401 and self.username and self.allow_login:
                self.pool.invalidate(self.username, self.password, self.directory, expected_token=current.token)
                current = self.pool.get(
                    self.username, self.password, self.directory,
                    interactive=self.interactive, allow_login=self.allow_login, totp_secret=self.totp_secret,
                )
                with current.request_lock:
                    current.last_request = None
                    try:
                        return getattr(current, name)(*args, **kwargs)
                    except Exception as second:
                        raise failure_for(second, current.last_request) from None
            raise error from None

        return read
