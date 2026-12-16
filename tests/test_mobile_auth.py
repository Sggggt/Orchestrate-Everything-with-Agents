"""Protocol peer for mobile integration tests. No device credentials are persisted."""

import base64
import hashlib
import hmac
import secrets
import unittest
from unittest.mock import patch

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from srptools import SRPContext
from srptools.constants import PRIME_3072, PRIME_3072_GEN

from oea.web.mobile_auth import ServerAuth, route


class ClientAuth:
    """Emulate PairAuth on the phone, using srptools client arithmetic."""

    def __init__(self, pin: str | None, token: str, rid: str, sid: str, mode: str):
        self.pin, self.token = pin, token
        kind = "pair" if pin is not None else "resume"
        self.identity = f"OEA3/{mode}/{kind}/{rid}/{sid}"

    def prove(self, challenge: dict) -> dict:
        salt = bytes.fromhex(challenge["salt"])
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
            b = int(challenge["B"], 16)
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
        if not hmac.compare_digest(self.m2.hex(), response["M2"]):
            raise ValueError("Invalid server proof")
        self.outbound, self.inbound = AESGCM(self.keys[:32]), AESGCM(self.keys[32:])

    def seal(self, label: str, value: str) -> str:
        iv = secrets.token_bytes(12)
        return base64.b64encode(iv + self.outbound.encrypt(iv, value.encode(), label.encode())).decode()

    def open(self, label: str, sealed: str) -> str:
        data = base64.b64decode(sealed)
        return self.inbound.decrypt(data[:12], data[12:], label.encode()).decode()


class MobileAuthTest(unittest.TestCase):
    def setUp(self):
        self.pin = f"0{secrets.randbelow(100000):05}"
        self.token = secrets.token_hex(32)
        self.key = hashlib.sha256(self.token.encode()).digest()
        self.ids = (secrets.token_hex(16), secrets.token_hex(16), "rtc")

    def test_padded_salt_and_mutual_confirmation(self):
        salt = b"\0\0" + secrets.token_bytes(30)
        with patch("oea.web.mobile_auth.secrets.token_bytes", return_value=salt):
            server = ServerAuth(self.pin, None, *self.ids)
        client = ClientAuth(self.pin, "", *self.ids)
        with self.assertRaises(ValueError):
            server.accept({})
        challenge = server.challenge()
        self.assertEqual(set(challenge), {"salt", "B"})
        self.assertEqual(challenge["salt"], salt.hex())
        self.assertEqual(len(challenge["B"]), 768)
        with self.assertRaises(ValueError):
            server.seal("pin", "fingerprint")
        proof = client.prove(challenge)
        response = server.accept(proof)
        with self.assertRaises(ValueError):
            client.verify({"M2": proof["M1"]})
        client.verify(response)
        with self.assertRaises(ValueError):
            server.accept(proof)
        with self.assertRaises(ValueError):
            server.challenge()
        self.assertEqual(client.open("pin", server.seal("pin", "fingerprint")), "fingerprint")

    def test_wrong_code_consumes_challenge(self):
        server = ServerAuth(self.pin, None, *self.ids)
        challenge = server.challenge()
        wrong = ClientAuth("1" + self.pin[1:], "", *self.ids)
        with self.assertRaises(ValueError):
            server.accept(wrong.prove(challenge))
        with self.assertRaises(ValueError):
            server.accept(ClientAuth(self.pin, "", *self.ids).prove(challenge))
        with self.assertRaises(ValueError):
            server.seal("answer", "secret")

    def test_invalid_credentials_and_oversized_or_invalid_public_values(self):
        for pin, key in [(None, None), (self.pin, self.key), ("１２３４５６", None), ("12345", None),
                         (None, b""), (None, self.key[:-1])]:
            with self.assertRaises(ValueError):
                ServerAuth(pin, key, *self.ids)
        for value in ("00" * 384, "00" * 385, "f" * 768, PRIME_3072.lower(), [], 1):
            server = ServerAuth(self.pin, None, *self.ids)
            server.challenge()
            with self.assertRaises(ValueError):
                server.accept({"A": value, "M1": "00" * 32})

    def test_session_binding_and_proof_replay(self):
        rid, sid, mode = self.ids
        for pin, key in [(self.pin, None), (None, self.key)]:
            for ids in [(secrets.token_hex(16), sid, mode), (rid, secrets.token_hex(16), mode), (rid, sid, "lan")]:
                server = ServerAuth(pin, key, *self.ids)
                with self.assertRaises(ValueError):
                    server.accept(ClientAuth(pin, self.token, *ids).prove(server.challenge()))
            server = ServerAuth(pin, key, *self.ids)
            proof = ClientAuth(pin, self.token, *self.ids).prove(server.challenge())
            server.accept(proof)
            other = ServerAuth(pin, key, *self.ids)
            other.challenge()
            with self.assertRaises(ValueError):
                other.accept(proof)

    def test_resume_authenticates_both_directions_and_labels(self):
        self.assertEqual(route(self.key), hmac.digest(self.key, b"OEA3/route", "sha256").hex())
        wrong = ClientAuth(None, secrets.token_hex(32), *self.ids)
        server = ServerAuth(None, self.key, *self.ids)
        with self.assertRaises(ValueError):
            server.accept(wrong.prove(server.challenge()))
        server = ServerAuth(None, self.key, *self.ids)
        client = ClientAuth(None, self.token, *self.ids)
        challenge = server.challenge()
        self.assertEqual(set(challenge), {"salt"})
        client.verify(server.accept(client.prove(challenge)))
        offer = client.seal("offer", "手机")
        answer = server.seal("answer", "电脑")
        for label, message in [("answer", offer), ("answer", answer), ("offer", "???"), ("offer", "")]:
            with self.assertRaises(ValueError):
                server.open(label, message)
        for receiver, label, value in [(server, "offer", offer), (client, "answer", answer)]:
            for index in (0, 12, -1):
                data = bytearray(base64.b64decode(value))
                data[index] ^= 1
                with self.assertRaises((ValueError, InvalidTag)):
                    receiver.open(label, base64.b64encode(data).decode())
        self.assertEqual(server.open("offer", offer), "手机")
        self.assertEqual(client.open("answer", answer), "电脑")
        with self.assertRaises(ValueError):
            server.open("offer", offer)
        with self.assertRaises(ValueError):
            server.seal("answer", "again")
