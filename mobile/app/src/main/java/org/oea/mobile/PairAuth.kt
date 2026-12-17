package org.oea.mobile

import org.bouncycastle.crypto.agreement.srp.SRP6Client
import org.bouncycastle.crypto.agreement.srp.SRP6StandardGroups
import org.bouncycastle.crypto.digests.SHA256Digest
import org.bouncycastle.crypto.generators.HKDFBytesGenerator
import org.bouncycastle.crypto.params.HKDFParameters
import org.bouncycastle.util.BigIntegers
import org.json.JSONObject
import java.math.BigInteger
import java.security.MessageDigest
import java.security.SecureRandom
import java.util.Base64
import javax.crypto.Cipher
import javax.crypto.Mac
import javax.crypto.spec.GCMParameterSpec
import javax.crypto.spec.SecretKeySpec

/** A single challenge bound to both authenticated QUIC endpoint IDs. */
internal class PairAuth(
    private val pin: String?, token: String, rid: String, sid: String, hostId: String, phoneId: String
) {
    private enum class State { NEW, PENDING, SPENT, VERIFIED }
    private var state = State.NEW
    private val context: ByteArray
    private val key: ByteArray?
    private lateinit var salt: ByteArray
    private lateinit var srp: SRP6Client
    private lateinit var outbound: SecretKeySpec

    init {
        require(hostId.matches(KEY) && phoneId.matches(KEY))
        require(rid.matches(ID) && sid.matches(ID))
        require(pin == null || pin.matches(Regex("[0-9]{6}")))
        val kind = if (pin == null) "resume" else "pair"
        context = "OEA4/iroh/$kind/$hostId/$phoneId/$rid/$sid".toByteArray()
        key = if (pin == null) deviceKey(token) else null
    }

    fun prove(challenge: JSONObject): JSONObject {
        require(state == State.NEW)
        state = State.SPENT
        salt = challenge.binary("salt", 32)
        val proof = JSONObject()
        if (pin != null) {
            val group = SRP6StandardGroups.rfc5054_3072
            val b = BigInteger(1, challenge.binary("B", 384))
            require(b.signum() > 0 && b < group.n)
            srp = SRP6Client().apply { init(group, SHA256Digest(), rng) }
            val a = srp.generateClientCredentials(salt, context, pin.toByteArray())
            require(srp.calculateSecret(b).signum() > 0)
            proof.put("A", BigIntegers.asUnsignedByteArray(384, a).hex())
            proof.put("M1", BigIntegers.asUnsignedByteArray(32, srp.calculateClientEvidenceMessage()).hex())
        } else {
            proof.put("M1", mac(requireNotNull(key), "client/".toByteArray() + context + salt).hex())
        }
        state = State.PENDING
        return proof
    }

    fun verify(response: JSONObject) {
        require(state == State.PENDING)
        state = State.SPENT
        val m2 = response.binary("M2", 32)
        val secret = if (key == null) {
            require(srp.verifyServerEvidenceMessage(BigInteger(1, m2)))
            BigIntegers.asUnsignedByteArray(32, srp.calculateSessionKey())
        } else {
            require(MessageDigest.isEqual(m2, mac(key, "server/".toByteArray() + context + salt)))
            key
        }
        val keys = ByteArray(64)
        HKDFBytesGenerator(SHA256Digest()).apply {
            init(HKDFParameters(secret, salt, context))
            generateBytes(keys, 0, keys.size)
        }
        outbound = SecretKeySpec(keys, 0, 32, "AES")
        state = State.VERIFIED
    }

    fun sealDevice(token: String): String {
        require(state == State.VERIFIED)
        state = State.SPENT
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        val nonce = ByteArray(12).also(rng::nextBytes)
        cipher.init(Cipher.ENCRYPT_MODE, outbound, GCMParameterSpec(128, nonce))
        cipher.updateAAD("device".toByteArray())
        val data = nonce + cipher.doFinal(token.toByteArray())
        return Base64.getEncoder().encodeToString(data)
    }

    companion object {
        private val ID = Regex("[0-9a-f]{32}")
        private val KEY = Regex("[0-9a-f]{64}")
        private val rng = SecureRandom()

        private fun JSONObject.binary(field: String, size: Int): ByteArray {
            val raw = opt(field)
            require(raw is String && raw.length == size * 2 && raw.matches(Regex("[0-9a-f]+")))
            return ByteArray(size) { i -> raw.substring(i * 2, i * 2 + 2).toInt(16).toByte() }
        }

        private fun deviceKey(token: String): ByteArray {
            require(token.matches(KEY))
            return MessageDigest.getInstance("SHA-256").digest(token.toByteArray())
        }

        private fun mac(key: ByteArray, data: ByteArray): ByteArray =
            Mac.getInstance("HmacSHA256").run {
                init(SecretKeySpec(key, "HmacSHA256"))
                doFinal(data)
            }
    }
}
