package org.oea.mobile

import android.net.InetAddresses
import org.json.JSONObject
import java.io.IOException
import java.net.InetSocketAddress
import java.security.MessageDigest
import java.security.cert.CertificateException
import java.security.cert.X509Certificate
import javax.net.ssl.SSLContext
import javax.net.ssl.SSLSocket
import javax.net.ssl.X509TrustManager

internal class Invitation(val ip: String, val port: Int, val code: String) {
    init {
        require(port in 1..65535 && code.matches(Regex("[0-9a-f]{56}")))
    }

    fun address(): InetSocketAddress = endpoint(ip, port)

    companion object {
        fun parse(raw: String): Invitation? {
            val parts = raw.trim().split('|', limit = 5)
            if (parts.size != 4 || parts[0] != "OEA2") return null
            return try {
                Invitation(parts[1], parts[2].toInt(), parts[3]).also { it.address() }
            } catch (_: IllegalArgumentException) { null }
        }
    }
}

internal fun endpoint(ip: String, port: Int): InetSocketAddress {
    val addr = InetAddresses.parseNumericAddress(ip)
    require(!addr.isAnyLocalAddress && !addr.isMulticastAddress && '%' !in ip)
    return InetSocketAddress(addr, port)
}

internal fun ByteArray.hex() = joinToString("") { "%02x".format(it) }

/** Only the out-of-band pin is trusted. No default CA, DNS lookup or plaintext fallback. */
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

internal class Transport(pin: String) {
    private val socket = SSLContext.getInstance("TLS").run {
        init(null, arrayOf(PinTrust(pin)), null)
        socketFactory.createSocket() as SSLSocket
    }
    private val input by lazy { socket.inputStream.bufferedReader(Charsets.UTF_8) }
    private val output by lazy { socket.outputStream.bufferedWriter(Charsets.UTF_8) }

    fun connect(peer: Peer): JSONObject {
        socket.soTimeout = 10000
        socket.enabledProtocols = arrayOf("TLSv1.3")
        socket.connect(peer.address, 8000)
        socket.startHandshake()
        send(JSONObject().put("version", 2).put("token", peer.token).put("pair", peer.secret))
        // The host may already have consumed the invitation if the ready frame is lost.
        peer.secret = null
        val response = read()
        socket.soTimeout = 55000
        return response
    }

    fun send(frame: JSONObject) {
        output.write(frame.toString())
        output.write(10)
        output.flush()
    }

    fun read(): JSONObject {
        val line = input.readLine() ?: throw IOException("Disconnected")
        return JSONObject(line)
    }

    fun close() { socket.close() }
}
