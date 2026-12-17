"""Single-use mobile authentication bound to the two QUIC endpoint keys.

SRP-6a uses the RFC 5054 3072-bit group, SHA-256 and Bouncy Castle's
SRP6Util evidence encoding. A, B and every integer inside an evidence
hash are unsigned big-endian padded to 384 bytes. Salts, proofs and
digests are raw 32-byte strings. Binary handshake fields use lowercase
hex, including leading zeroes. The SRP identity also binds both nonces.
HKDF-SHA256 uses this context and the fresh salt to derive two AES-256-GCM
keys (client first, server second). A box is Base64(nonce[12] | ciphertext
| tag[16]), authenticated with the UTF-8 message label as associated data.
"""

import base64
import hashlib
import hmac
import re
import secrets

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from srptools import SRPContext
from srptools.constants import PRIME_3072, PRIME_3072_GEN


_GROUP = dict(prime=PRIME_3072, generator=PRIME_3072_GEN, hash_func=hashlib.sha256, bits_random=384)
_SRP = SRPContext("", **_GROUP)
_N = int(PRIME_3072, 16)
_DENIED = "Mobile authentication failed"


def _binary(value: str, size: int) -> bytes:
    if not isinstance(value, str) or len(value) != size * 2 or not re.fullmatch("[0-9a-f]+", value):
        raise ValueError(_DENIED)
    return bytes.fromhex(value)


class ServerAuth:
    """One challenge, one proof attempt and one sealed device credential."""

    def __init__(self, pin: str | None, key: bytes | None, rid: str, sid: str, host_id: str, phone_id: str):
        if (pin is None) == (key is None):
            raise ValueError(_DENIED)
        _binary(host_id, 32)
        _binary(phone_id, 32)
        _binary(rid, 16)
        _binary(sid, 16)
        kind = "pair" if pin is not None else "resume"
        identity = f"OEA4/iroh/{kind}/{host_id}/{phone_id}/{rid}/{sid}"
        self._context = identity.encode("ascii")
        self._salt = secrets.token_bytes(32)
        self._key = key
        if pin is not None:
            if not isinstance(pin, str) or not re.fullmatch("[0-9]{6}", pin):
                raise ValueError(_DENIED)
            credentials = SRPContext(identity, pin, **_GROUP)
            self._verifier = credentials.get_common_password_verifier(credentials.get_common_password_hash(self._salt))
            self._private = _SRP.generate_server_private()
            self._public = _SRP.get_server_public(password_verifier=self._verifier, server_private=self._private)
        elif not isinstance(key, bytes) or len(key) != 32:
            raise ValueError(_DENIED)
        self._state = "new"

    def challenge(self) -> dict:
        if self._state != "new":
            raise ValueError(_DENIED)
        self._state = "pending"
        fields = {"salt": self._salt.hex()}
        if self._key is None:
            fields["B"] = _SRP.pad(self._public).hex()
        return fields

    def _pair(self, public: bytes, proof: bytes) -> tuple[bytes, bytes]:
        client = int.from_bytes(public, "big")
        if not 0 < client < _N:
            raise ValueError(_DENIED)
        u = _SRP.get_common_secret(self._public, client)
        if not u:
            raise ValueError(_DENIED)
        secret = _SRP.get_server_premaster_secret(
            password_verifier=self._verifier, server_private=self._private, client_public=client, common_secret=u
        )
        # Match SRP6Util.calculateM1, calculateM2 and calculateKey, including PAD(M1).
        padded = _SRP.pad(secret)
        expected = hashlib.sha256(public + _SRP.pad(self._public) + padded).digest()
        if not hmac.compare_digest(expected, proof):
            raise ValueError(_DENIED)
        response = hashlib.sha256(public + proof.rjust(len(public), b"\0") + padded).digest()
        return response, hashlib.sha256(padded).digest()

    def accept(self, proof: dict) -> dict:
        if self._state != "pending":
            raise ValueError(_DENIED)
        self._state = "spent"
        if not isinstance(proof, dict):
            raise ValueError(_DENIED)
        m1 = _binary(proof.get("M1"), 32)
        if self._key is None:
            m2, key = self._pair(_binary(proof.get("A"), 384), m1)
        else:
            key = self._key
            transcript = self._context + self._salt
            expected = hmac.digest(key, b"client/" + transcript, "sha256")
            if not hmac.compare_digest(expected, m1):
                raise ValueError(_DENIED)
            m2 = hmac.digest(key, b"server/" + transcript, "sha256")
        keys = HKDF(hashes.SHA256(), 64, self._salt, self._context).derive(key)
        self._inbound = AESGCM(keys[:32])
        self._state = "verified"
        return {"M2": m2.hex()}

    def open_device(self, sealed: str) -> str:
        if self._state != "verified" or not isinstance(sealed, str):
            raise ValueError(_DENIED)
        self._state = "spent"
        raw = base64.b64decode(sealed, validate=True)
        if len(raw) < 28 or base64.b64encode(raw).decode("ascii") != sealed:
            raise ValueError(_DENIED)
        try:
            value = self._inbound.decrypt(raw[:12], raw[12:], b"device").decode()
        except InvalidTag:
            raise ValueError(_DENIED) from None
        return value
