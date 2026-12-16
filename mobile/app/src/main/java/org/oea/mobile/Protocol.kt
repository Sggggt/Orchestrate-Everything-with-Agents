package org.oea.mobile

import android.net.InetAddresses
import org.json.JSONObject
import java.io.BufferedReader
import java.io.BufferedWriter
import java.io.IOException
import java.net.InetSocketAddress
import java.net.Socket
import java.security.MessageDigest
import java.security.SecureRandom
import java.security.cert.CertificateException
import java.security.cert.X509Certificate
import javax.net.ssl.SSLContext
import javax.net.ssl.SSLSocket
import javax.net.ssl.X509TrustManager

internal class LanAddress(val ip: String, val port: Int) {
    val socketAddress: InetSocketAddress
    init {
        require(port in 1..65535 && '%' !in ip)
        val addr = InetAddresses.parseNumericAddress(ip)
        require(!addr.isAnyLocalAddress && !addr.isMulticastAddress)
        socketAddress = InetSocketAddress(addr, port)
    }
    val display get() = if (':' in ip) "[$ip]:$port" else "$ip:$port"
}

internal class Invitation(val code: String, val lan: LanAddress? = null) {
    init { require(code.matches(Regex("[0-9]{6}"))) }

    companion object {
        fun parse(raw: String): Invitation? {
            val parts = raw.trim().split('|', limit = 5)
            if (parts.first() != "OEA3") return null
            return try {
                when {
                    parts.size == 3 && parts[1] == "rtc" -> Invitation(parts[2])
                    parts.size == 5 && parts[1] == "lan" ->
                        Invitation(parts[4], LanAddress(parts[2], parts[3].toInt()))
                    else -> null
                }
            } catch (_: IllegalArgumentException) { null }
        }
    }
}

internal fun ByteArray.hex() = joinToString("") { "%02x".format(it) }
internal fun randomHex(bytes: Int) = ByteArray(bytes).also { SecureRandom().nextBytes(it) }.hex()

internal const val LINK_VERSION = 3
internal val sessionId = Regex("[0-9a-f]{32}")
internal class PairingRejected : IOException()
internal class LinkFailure(
    val reason: String, cause: Throwable? = null, val beforeHelloTimeout: Boolean = false
) : IOException(reason, cause)

internal fun hello(rid: String) = JSONObject().put("type", "hello").put("rid", rid).put("version", LINK_VERSION)
internal fun signal(type: String, rid: String, sid: String) =
    JSONObject().put("type", type).put("rid", rid).put("sid", sid)

internal abstract class Transport {
    var tokenSubmitted = false
        private set

    fun connect(peer: Peer): JSONObject {
        val identification = open(peer, randomHex(16))
        // A lost ready reply may mean the host already bound the token. Never repeat the PIN.
        tokenSubmitted = true
        send(identification.put("version", LINK_VERSION))
        return readReady()
    }

    protected abstract fun open(peer: Peer, rid: String): JSONObject
    protected open fun readReady() = read()
    abstract fun send(frame: JSONObject)
    abstract fun read(): JSONObject
    abstract fun close()
}

/** Only the fingerprint from the authenticated exchange is trusted for the local TLS socket. */
private class PinTrust(pin: String) : X509TrustManager {
    private val expected = pin.chunked(2).map { it.toInt(16).toByte() }.toByteArray()
    override fun getAcceptedIssuers() = emptyArray<X509Certificate>()
    override fun checkClientTrusted(chain: Array<X509Certificate>, authType: String) {
        throw CertificateException("Not a server")
    }
    override fun checkServerTrusted(chain: Array<X509Certificate>, authType: String) {
        val leaf = chain.firstOrNull() ?: throw CertificateException("Missing certificate")
        val digest = MessageDigest.getInstance("SHA-256").digest(leaf.encoded)
        if (!MessageDigest.isEqual(expected, digest.copyOf(16))) throw CertificateException("Pin mismatch")
        leaf.checkValidity()
    }
}

internal class LanTransport(private val address: LanAddress) : Transport() {
    private val tcp = Socket()
    @Volatile private var tls: SSLSocket? = null
    private lateinit var input: BufferedReader
    private lateinit var output: BufferedWriter

    override fun open(peer: Peer, rid: String): JSONObject {
        tcp.soTimeout = 10000
        tcp.connect(address.socketAddress, 8000)
        val (pin, auth) = try {
            authenticate(peer, rid)
        } catch (_: IllegalArgumentException) {
            throw PairingRejected()
        }
        val context = SSLContext.getInstance("TLS")
        context.init(null, arrayOf(PinTrust(pin)), null)
        val socket = context.socketFactory.createSocket(tcp, address.ip, address.port, true) as SSLSocket
        tls = socket
        socket.soTimeout = 10000
        socket.enabledProtocols = arrayOf("TLSv1.3")
        socket.startHandshake()
        input = socket.inputStream.bufferedReader(Charsets.UTF_8)
        output = socket.outputStream.bufferedWriter(Charsets.UTF_8)
        return JSONObject().put("box", auth.seal("device", peer.token))
    }

    private fun authenticate(peer: Peer, rid: String): Pair<String, PairAuth> {
        val source = tcp.getInputStream().buffered()
        val sink = tcp.getOutputStream()
        fun exchange(request: JSONObject, type: String): JSONObject {
            sink.write((request.toString() + "\n").toByteArray())
            sink.flush()
            val line = ByteArray(4096)
            for (i in line.indices) {
                val b = source.read()
                if (b == -1) throw IOException("Disconnected")
                if (b == 10) {
                    val frame = JSONObject(String(line, 0, i, Charsets.UTF_8))
                    require(frame.opt("type") == type && frame.opt("rid") == rid)
                    return frame
                }
                line[i] = b.toByte()
            }
            throw PairingRejected()
        }
        val challenge = exchange(hello(rid), "challenge")
        val sid = challenge.getString("sid")
        val fields = challenge.getJSONObject("challenge")
        require(fields.has("B") == (peer.code != null))
        val auth = PairAuth(peer.code, peer.token, rid, sid, "lan")
        val proof = signal("proof", rid, sid).put("proof", auth.prove(fields))
        val verified = exchange(proof, "verified")
        require(verified.opt("sid") == sid)
        auth.verify(verified.getJSONObject("response"))
        val pin = auth.open("pin", verified.getString("box"))
        require(pin.matches(sessionId))
        return pin to auth
    }

    override fun send(frame: JSONObject) {
        output.write(frame.toString())
        output.write(10)
        output.flush()
    }

    override fun readReady() = read().also { tls?.soTimeout = 55000 }

    override fun read(): JSONObject {
        val line = input.readLine() ?: throw IOException("Disconnected")
        return JSONObject(line)
    }

    override fun close() { (tls ?: tcp).close() }
}
