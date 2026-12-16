"""Zero-dependency RFC 6238 TOTP generator and otpauth:// URI parser.

Never include raw TOTP secrets or generated codes in exceptions or logs.
"""
import base64
import hashlib
import hmac
import struct
import time
from urllib.parse import parse_qs, urlencode, urlparse

SUPPORTED_ALGORITHMS = {
    'SHA1': hashlib.sha1,
    'SHA256': hashlib.sha256,
    'SHA512': hashlib.sha512,
}


def _decode_base32_secret(raw_secret: str) -> tuple[str, bytes]:
    cleaned = ''.join(ch for ch in str(raw_secret or '').strip().upper() if ch not in ' \t\r\n-')
    if not cleaned:
        raise ValueError('TOTP 密钥不能为空')
    padded = cleaned + ('=' * (-len(cleaned) % 8))
    try:
        key = base64.b32decode(padded, casefold=True)
    except Exception:
        raise ValueError('TOTP 密钥格式无效，请输入有效的 Base32 密钥或 otpauth://totp/ 链接') from None
    if len(key) < 8:
        raise ValueError('TOTP 密钥长度过短，请检查是否粘贴完整')
    canonical = cleaned.rstrip('=')
    return canonical, key


def parse_totp_config(raw: str) -> dict:
    """Parse a raw Base32 secret or otpauth://totp/... URI into validated parameters."""
    text = str(raw or '').strip()
    if not text:
        raise ValueError('TOTP 密钥不能为空')
    algorithm = 'SHA1'
    digits = 6
    period = 30
    secret_part = text

    if text.lower().startswith('otpauth://'):
        parsed = urlparse(text)
        if parsed.scheme.lower() != 'otpauth' or parsed.netloc.lower() != 'totp':
            raise ValueError('仅支持 otpauth://totp/ 格式的验证器链接')
        params = parse_qs(parsed.query, keep_blank_values=False)
        secret_part = (params.get('secret') or [''])[0]
        raw_algo = (params.get('algorithm') or ['SHA1'])[0].strip().upper()
        if raw_algo not in SUPPORTED_ALGORITHMS:
            raise ValueError('不支持的 TOTP 哈希算法（仅支持 SHA1/SHA256/SHA512）')
        algorithm = raw_algo
        raw_digits = (params.get('digits') or ['6'])[0].strip()
        try:
            digits = int(raw_digits)
        except ValueError:
            raise ValueError('TOTP 位数参数无效') from None
        if digits not in (6, 8):
            raise ValueError('TOTP 位数仅支持 6 位或 8 位')
        raw_period = (params.get('period') or ['30'])[0].strip()
        try:
            period = int(raw_period)
        except ValueError:
            raise ValueError('TOTP 时间步长参数无效') from None
        if not 15 <= period <= 120:
            raise ValueError('TOTP 时间步长需在 15～120 秒之间')

    canonical_secret, key_bytes = _decode_base32_secret(secret_part)
    return {
        'secret': canonical_secret,
        'key': key_bytes,
        'algorithm': algorithm,
        'digits': digits,
        'period': period,
    }


def normalize_totp_secret(raw: str) -> str:
    """Validate and return a canonical storage string without account labels or issuer."""
    cfg = parse_totp_config(raw)
    if cfg['algorithm'] == 'SHA1' and cfg['digits'] == 6 and cfg['period'] == 30:
        return cfg['secret']
    query = urlencode({
        'secret': cfg['secret'],
        'algorithm': cfg['algorithm'],
        'digits': cfg['digits'],
        'period': cfg['period'],
    })
    return f'otpauth://totp/?{query}'


def generate_totp(secret_or_uri: str, *, timestamp: float | None = None) -> tuple[str, int]:
    """Generate an RFC 6238 TOTP code and its integer time-step counter."""
    cfg = parse_totp_config(secret_or_uri)
    now = time.time() if timestamp is None else float(timestamp)
    step = int(now // cfg['period'])
    counter = struct.pack('>Q', step)
    digest = hmac.new(cfg['key'], counter, SUPPORTED_ALGORITHMS[cfg['algorithm']]).digest()
    offset = digest[-1] & 0x0F
    code_int = struct.unpack('>I', digest[offset:offset + 4])[0] & 0x7FFFFFFF
    code = str(code_int % (10 ** cfg['digits'])).zfill(cfg['digits'])
    return code, step
