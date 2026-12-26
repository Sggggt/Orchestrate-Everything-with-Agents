"""Client side of the endpoint-bound protocol 4 proof and key exchange."""

import base64
import hashlib
import hmac
import secrets

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from srptools import SRPContext
from srptools.constants import PRIME_3072, PRIME_3072_GEN

from oea.web.mobile_auth import _binary, _N


class ClientAuth:
    """Create and verify exactly one challenge response."""

    def __init__(self, pin: str | None, token: str, rid: str, sid: str, host_id: str, phone_id: str):
        self.pin, self.token = pin, token
        kind = "pair" if pin is not None else "resume"
        self.identity = f"OEA4/iroh/{kind}/{host_id}/{phone_id}/{rid}/{sid}"

    def prove(self, challenge: dict) -> dict:
        salt = _binary(challenge["salt"], 32)
        if self.pin is None:
            key = hashlib.sha256(self.token.encode()).digest()
            transcript = self.identity.encode() + salt
            m1 = hmac.digest(key, b"client/" + transcript, "sha256")
            self.m2 = hmac.digest(key, b"server/" + transcript, "sha256")
            proof = {"M1": m1.hex()}
        else:
            ctx = SRPContext(self.identity, self.pin, prime=PRIME_3072, generator=PRIME_3072_GEN,
                             hash_func=hashlib.sha256)
            private = ctx.generate_client_private()
            a = ctx.get_client_public(client_private=private)
            b = int.from_bytes(_binary(challenge["B"], 384), "big")
            if not 0 < b < _N:
                raise ValueError("Invalid server challenge")
            secret = ctx.get_client_premaster_secret(
                password_hash=ctx.get_common_password_hash(salt), server_public=b,
                client_private=private, common_secret=ctx.get_common_secret(b, a)
            )
            m1 = ctx.hash(ctx.pad(a), ctx.pad(b), ctx.pad(secret))
            self.m2 = ctx.hash(ctx.pad(a), ctx.pad(m1), ctx.pad(secret), as_bytes=True)
            key = ctx.hash(ctx.pad(secret), as_bytes=True)
            proof = {"A": ctx.pad(a).hex(), "M1": f"{m1:064x}"}
        self.keys = HKDF(hashes.SHA256(), 64, salt, self.identity.encode()).derive(key)
        return proof

    def verify(self, response: dict):
        if not hmac.compare_digest(self.m2, _binary(response["M2"], 32)):
            raise ValueError("Invalid server proof")
        self.outbound = AESGCM(self.keys[:32])

    def seal(self, label: str, value: str) -> str:
        iv = secrets.token_bytes(12)
        return base64.b64encode(iv + self.outbound.encrypt(iv, value.encode(), label.encode())).decode()
