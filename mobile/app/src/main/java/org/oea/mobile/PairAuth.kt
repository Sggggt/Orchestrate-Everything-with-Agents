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
import javax.crypto.BadPaddingException
import javax.crypto.Cipher
import javax.crypto.Mac
import javax.crypto.spec.GCMParameterSpec
import javax.crypto.spec.SecretKeySpec

/** A single mobile v3 challenge. See mobile_auth.py for the wire encoding. */
internal class PairAuth(private val pin: String?, token: String, rid: String, sid: String, mode: String) {
    private enum class State { NEW, PENDING, SPENT, VERIFIED }
    private var state = State.NEW
    private val context: ByteArray
    private val key: ByteArray?
    private lateinit var salt: ByteArray
    private lateinit var srp: SRP6Client
    private lateinit var outbound: SecretKeySpec
    private lateinit var inbound: SecretKeySpec
    private val sent = mutableSetOf<String>()
    private val received = mutableSetOf<String>()

    init {
        require(mode == "rtc" || mode == "lan")
        require(rid.matches(ID) && sid.matches(ID))
        require(pin == null || pin.matches(Regex("[0-9]{6}")))
        val kind = if (pin == null) "resume" else "pair"
        context = "OEA3/$mode/$kind/$rid/$sid".toByteArray()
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
        inbound = SecretKeySpec(keys, 32, 32, "AES")
        state = State.VERIFIED
    }

    fun seal(label: String, value: String): String {
        require(state == State.VERIFIED && label.isNotEmpty() && label !in sent)
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        val nonce = ByteArray(12).also(rng::nextBytes)
        cipher.init(Cipher.ENCRYPT_MODE, outbound, GCMParameterSpec(128, nonce))
        cipher.updateAAD(label.toByteArray())
        val data = nonce + cipher.doFinal(value.toByteArray())
        sent.add(label)
        return Base64.getEncoder().encodeToString(data)
    }

    fun open(label: String, sealed: String): String {
        require(state == State.VERIFIED && label.isNotEmpty() && label !in received)
        val data = Base64.getDecoder().decode(sealed)
        require(data.size >= 28 && Base64.getEncoder().encodeToString(data) == sealed)
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.DECRYPT_MODE, inbound, GCMParameterSpec(128, data, 0, 12))
        cipher.updateAAD(label.toByteArray())
        val value = try {
            cipher.doFinal(data, 12, data.size - 12).decodeToString(throwOnInvalidSequence = true)
        } catch (_: BadPaddingException) {
            throw IllegalArgumentException("Mobile authentication failed")
        }
        received.add(label)
        return value
    }

    companion object {
        private val ID = Regex("[0-9a-f]{32}")
        private val rng = SecureRandom()

        private fun JSONObject.binary(field: String, size: Int): ByteArray {
            val raw = opt(field)
            require(raw is String && raw.length == size * 2 && raw.matches(Regex("[0-9a-f]+")))
            return ByteArray(size) { i -> raw.substring(i * 2, i * 2 + 2).toInt(16).toByte() }
        }

        private fun deviceKey(token: String): ByteArray {
            require(token.matches(Regex("[0-9a-f]{64}")))
            return MessageDigest.getInstance("SHA-256").digest(token.toByteArray())
        }

        private fun mac(key: ByteArray, data: ByteArray): ByteArray =
            Mac.getInstance("HmacSHA256").run {
                init(SecretKeySpec(key, "HmacSHA256"))
                doFinal(data)
            }

        fun route(token: String): String = mac(deviceKey(token), "OEA3/route".toByteArray()).hex()
    }
}
