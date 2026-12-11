"""Security primitives: PBKDF2-SHA256 passwords (SEC-03), TOTP MFA (SEC-04),
JWT RBAC tokens (SEC-01/02/09), and pure-Python AES-256-CTR + HMAC-SHA256 at-rest encryption (SEC-05/06).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets
import struct
import time
from enum import Enum
from typing import Iterable
from urllib.parse import quote

import jwt

from platform_shared.config import get_settings


class Role(str, Enum):
    SYSTEM_ADMIN = "SYSTEM_ADMIN"
    HR_ADMIN = "HR_ADMIN"
    PAYROLL_ADMIN = "PAYROLL_ADMIN"
    MANAGER = "MANAGER"
    EMPLOYEE = "EMPLOYEE"
    INTERNAL_SERVICE = "INTERNAL_SERVICE"


PRIVILEGED_ROLES = {Role.SYSTEM_ADMIN.value, Role.HR_ADMIN.value, Role.PAYROLL_ADMIN.value}


# ---------------------------------------------------------------------------
# SEC-03: Salted Password Hashing (PBKDF2-HMAC-SHA256, 310,000 iterations)
# ---------------------------------------------------------------------------
PBKDF2_ITERATIONS = 310_000


def hash_password(password: str) -> str:
    """Hash a password with a random 16-byte salt using PBKDF2-HMAC-SHA256."""
    if not password or len(password) < 6:
        raise ValueError("Password must be at least 6 characters long.")
    salt = os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ITERATIONS)
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${base64.b64encode(salt).decode()}${base64.b64encode(digest).decode()}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Verify a plaintext password against a stored salted PBKDF2 hash."""
    try:
        scheme, iter_str, salt_b64, digest_b64 = stored_hash.split("$", 3)
        if scheme != "pbkdf2_sha256":
            return False
        iterations = int(iter_str)
        salt = base64.b64decode(salt_b64)
        expected = base64.b64decode(digest_b64)
    except (ValueError, TypeError):
        return False
    candidate = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return hmac.compare_digest(candidate, expected)


# ---------------------------------------------------------------------------
# SEC-04: RFC 6238 TOTP Multi-Factor Authentication
# ---------------------------------------------------------------------------
def generate_totp_secret() -> str:
    """Generate a 160-bit Base32 TOTP secret."""
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")


def _normalize_b32(secret: str) -> bytes:
    padded = secret.strip().upper()
    pad_len = (-len(padded)) % 8
    return base64.b32decode(padded + ("=" * pad_len))


def generate_totp(secret: str, for_time: int | None = None, step: int = 30, digits: int = 6) -> str:
    """Compute an RFC 6238 TOTP code for the given secret and timestamp."""
    counter = int((for_time if for_time is not None else time.time()) // step)
    key = _normalize_b32(secret)
    msg = struct.pack(">Q", counter)
    digest = hmac.new(key, msg, hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code_int = (struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF) % (10**digits)
    return f"{code_int:0{digits}d}"


def verify_totp(secret: str, code: str, window: int = 1, step: int = 30) -> bool:
    """Verify a 6-digit TOTP code allowing +/- `window` time steps for clock skew."""
    clean_code = (code or "").strip()
    if not clean_code.isdigit() or len(clean_code) != 6:
        return False
    now = int(time.time())
    for delta in range(-window, window + 1):
        expected = generate_totp(secret, for_time=now + delta * step, step=step)
        if hmac.compare_digest(clean_code, expected):
            return True
    return False


def get_totp_uri(secret: str, account_name: str, issuer: str = "Nexus HRM") -> str:
    """Build an otpauth:// provisioning URI for authenticator apps."""
    encoded_issuer = quote(issuer, safe="")
    return f"otpauth://totp/{encoded_issuer}:{account_name}?secret={secret}&issuer={encoded_issuer}&algorithm=SHA1&digits=6&period=30"


# ---------------------------------------------------------------------------
# SEC-01/02/09: JWT Issuance and Verification
# ---------------------------------------------------------------------------
def create_access_token(
    *,
    user_id: str,
    username: str,
    role: str,
    employee_id: str | None = None,
    mfa_verified: bool = False,
    ttl_seconds: int | None = None,
) -> str:
    settings = get_settings()
    now = int(time.time())
    exp = now + (ttl_seconds or settings.jwt_ttl_seconds)
    payload = {
        "sub": user_id,
        "username": username,
        "role": role,
        "employee_id": employee_id,
        "mfa_verified": mfa_verified,
        "token_type": "access",
        "iat": now,
        "exp": exp,
        "jti": secrets.token_hex(12),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def create_mfa_challenge_token(*, user_id: str, username: str, role: str) -> str:
    settings = get_settings()
    now = int(time.time())
    payload = {
        "sub": user_id,
        "username": username,
        "role": role,
        "token_type": "mfa_challenge",
        "iat": now,
        "exp": now + settings.mfa_challenge_ttl_seconds,
        "jti": secrets.token_hex(12),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def decode_token(token: str, expected_type: str = "access") -> dict:
    settings = get_settings()
    payload = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
    if payload.get("token_type") != expected_type:
        raise jwt.InvalidTokenError("Unexpected token type.")
    if expected_type == "access" and payload.get("role") in PRIVILEGED_ROLES:
        if not payload.get("mfa_verified"):
            raise jwt.InvalidTokenError("Privileged role requires MFA verification.")
    return payload


def has_required_role(user_role: str, allowed_roles: Iterable[str]) -> bool:
    return user_role in set(allowed_roles)


# ---------------------------------------------------------------------------
# SEC-05/06: Pure-Python AES-256 (FIPS 197) CTR + HMAC-SHA256 Field Encryption
# ---------------------------------------------------------------------------
_SBOX = (
    0x63, 0x7C, 0x77, 0x7B, 0xF2, 0x6B, 0x6F, 0xC5, 0x30, 0x01, 0x67, 0x2B, 0xFE, 0xD7, 0xAB, 0x76,
    0xCA, 0x82, 0xC9, 0x7D, 0xFA, 0x59, 0x47, 0xF0, 0xAD, 0xD4, 0xA2, 0xAF, 0x9C, 0xA4, 0x72, 0xC0,
    0xB7, 0xFD, 0x93, 0x26, 0x36, 0x3F, 0xF7, 0xCC, 0x34, 0xA5, 0xE5, 0xF1, 0x71, 0xD8, 0x31, 0x15,
    0x04, 0xC7, 0x23, 0xC3, 0x18, 0x96, 0x05, 0x9A, 0x07, 0x12, 0x80, 0xE2, 0xEB, 0x27, 0xB2, 0x75,
    0x09, 0x83, 0x2C, 0x1A, 0x1B, 0x6E, 0x5A, 0xA0, 0x52, 0x3B, 0xD6, 0xB3, 0x29, 0xE3, 0x2F, 0x84,
    0x53, 0xD1, 0x00, 0xED, 0x20, 0xFC, 0xB1, 0x5B, 0x6A, 0xCB, 0xBE, 0x39, 0x4A, 0x4C, 0x58, 0xCF,
    0xD0, 0xEF, 0xAA, 0xFB, 0x43, 0x4D, 0x33, 0x85, 0x45, 0xF9, 0x02, 0x7F, 0x50, 0x3C, 0x9F, 0xA8,
    0x51, 0xA3, 0x40, 0x8F, 0x92, 0x9D, 0x38, 0xF5, 0xBC, 0xB6, 0xDA, 0x21, 0x10, 0xFF, 0xF3, 0xD2,
    0xCD, 0x0C, 0x13, 0xEC, 0x5F, 0x97, 0x44, 0x17, 0xC4, 0xA7, 0x7E, 0x3D, 0x64, 0x5D, 0x19, 0x73,
    0x60, 0x81, 0x4F, 0xDC, 0x22, 0x2A, 0x90, 0x88, 0x46, 0xEE, 0xB8, 0x14, 0xDE, 0x5E, 0x0B, 0xDB,
    0xE0, 0x32, 0x3A, 0x0A, 0x49, 0x06, 0x24, 0x5C, 0xC2, 0xD3, 0xAC, 0x62, 0x91, 0x95, 0xE4, 0x79,
    0xE7, 0xC8, 0x37, 0x6D, 0x8D, 0xD5, 0x4E, 0xA9, 0x6C, 0x56, 0xF4, 0xEA, 0x65, 0x7A, 0xAE, 0x08,
    0xBA, 0x78, 0x25, 0x2E, 0x1C, 0xA6, 0xB4, 0xC6, 0xE8, 0xDD, 0x74, 0x1F, 0x4B, 0xBD, 0x8B, 0x8A,
    0x70, 0x3E, 0xB5, 0x66, 0x48, 0x03, 0xF6, 0x0E, 0x61, 0x35, 0x57, 0xB9, 0x86, 0xC1, 0x1D, 0x9E,
    0xE1, 0xF8, 0x98, 0x11, 0x69, 0xD9, 0x8E, 0x94, 0x9B, 0x1E, 0x87, 0xE9, 0xCE, 0x55, 0x28, 0xDF,
    0x8C, 0xA1, 0x89, 0x0D, 0xBF, 0xE6, 0x42, 0x68, 0x41, 0x99, 0x2D, 0x0F, 0xB0, 0x54, 0xBB, 0x16,
)
_RCON = (0x00, 0x01, 0x02, 0x04, 0x08, 0x10, 0x20, 0x40, 0x80, 0x1B, 0x36)


def _xtime(a: int) -> int:
    return ((a << 1) ^ 0x1B) & 0xFF if (a & 0x80) else ((a << 1) & 0xFF)


def _aes256_expand_key(key: bytes) -> list[bytes]:
    if len(key) != 32:
        raise ValueError("AES-256 requires a 32-byte key.")
    nk, nr = 8, 14
    w = [list(key[4 * i : 4 * (i + 1)]) for i in range(nk)]
    for i in range(nk, 4 * (nr + 1)):
        temp = list(w[i - 1])
        if i % nk == 0:
            temp = [_SBOX[temp[1]] ^ _RCON[i // nk], _SBOX[temp[2]], _SBOX[temp[3]], _SBOX[temp[0]]]
        elif i % nk == 4:
            temp = [_SBOX[b] for b in temp]
        w.append([w[i - nk][j] ^ temp[j] for j in range(4)])
    return [bytes(sum(w[4 * r : 4 * (r + 1)], [])) for r in range(nr + 1)]


def _aes_encrypt_block(block: bytes, round_keys: list[bytes]) -> bytes:
    state = [byte ^ rk for byte, rk in zip(block, round_keys[0])]
    nr = len(round_keys) - 1
    for r in range(1, nr + 1):
        # SubBytes
        state = [_SBOX[b] for b in state]
        # ShiftRows (column-major layout)
        state = [
            state[0], state[5], state[10], state[15],
            state[4], state[9], state[14], state[3],
            state[8], state[13], state[2], state[7],
            state[12], state[1], state[6], state[11],
        ]
        # MixColumns (all rounds except last)
        if r < nr:
            mixed = []
            for c in range(4):
                s0, s1, s2, s3 = state[4 * c : 4 * c + 4]
                t = s0 ^ s1 ^ s2 ^ s3
                mixed.extend([
                    s0 ^ t ^ _xtime(s0 ^ s1),
                    s1 ^ t ^ _xtime(s1 ^ s2),
                    s2 ^ t ^ _xtime(s2 ^ s3),
                    s3 ^ t ^ _xtime(s3 ^ s0),
                ])
            state = mixed
        # AddRoundKey
        rk = round_keys[r]
        state = [state[i] ^ rk[i] for i in range(16)]
    return bytes(state)


def _aes256_ctr_xor(key: bytes, iv: bytes, data: bytes) -> bytes:
    round_keys = _aes256_expand_key(key)
    counter = int.from_bytes(iv, "big")
    out = bytearray(len(data))
    for offset in range(0, len(data), 16):
        ctr_block = (counter & ((1 << 128) - 1)).to_bytes(16, "big")
        keystream = _aes_encrypt_block(ctr_block, round_keys)
        chunk = data[offset : offset + 16]
        for i, b in enumerate(chunk):
            out[offset + i] = b ^ keystream[i]
        counter += 1
    return bytes(out)


def _derive_enc_and_mac_keys() -> tuple[bytes, bytes]:
    master = bytes.fromhex(get_settings().encryption_key_hex)
    enc_key = hashlib.sha256(b"enc:" + master).digest()
    mac_key = hashlib.sha256(b"mac:" + master).digest()
    return enc_key, mac_key


def encrypt_field(plaintext: str | None) -> str | None:
    """Encrypt a sensitive string using AES-256-CTR + HMAC-SHA256 (Encrypt-then-MAC)."""
    if plaintext is None:
        return None
    enc_key, mac_key = _derive_enc_and_mac_keys()
    iv = os.urandom(16)
    ciphertext = _aes256_ctr_xor(enc_key, iv, plaintext.encode("utf-8"))
    tag = hmac.new(mac_key, iv + ciphertext, hashlib.sha256).digest()
    blob = iv + ciphertext + tag
    return "aes256v1:" + base64.urlsafe_b64encode(blob).decode("ascii")


def decrypt_field(token: str | None) -> str | None:
    """Decrypt and verify integrity of an AES-256 encrypted field."""
    if token is None:
        return None
    if not token.startswith("aes256v1:"):
        return token
    raw = base64.urlsafe_b64decode(token[len("aes256v1:") :])
    if len(raw) < 48:
        raise ValueError("Invalid encrypted payload.")
    iv = raw[:16]
    tag = raw[-32:]
    ciphertext = raw[16:-32]
    enc_key, mac_key = _derive_enc_and_mac_keys()
    expected_tag = hmac.new(mac_key, iv + ciphertext, hashlib.sha256).digest()
    if not hmac.compare_digest(tag, expected_tag):
        raise ValueError("Encrypted field integrity check failed.")
    return _aes256_ctr_xor(enc_key, iv, ciphertext).decode("utf-8")

