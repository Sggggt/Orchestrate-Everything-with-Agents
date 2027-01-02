package org.oea.mobile

import android.net.InetAddresses
import android.util.JsonReader
import android.util.JsonToken
import computer.iroh.EndpointAddr
import computer.iroh.EndpointId
import computer.iroh.EndpointTicket
import computer.iroh.IrohException
import computer.iroh.RelayMode
import java.io.IOException
import java.io.StringReader
import java.net.InetAddress
import java.security.SecureRandom
import java.util.Base64

internal const val LINK_VERSION = 4
internal const val MAX_INVITATION = 2048
internal const val MAX_REQUEST = 512 * 1024
internal const val MAX_RESPONSE = 32 * 1024 * 1024
internal class PairingRejected : IOException()

internal fun ByteArray.hex() = joinToString("") { "%02x".format(it) }
internal fun randomHex(bytes: Int) = ByteArray(bytes).also { SecureRandom().nextBytes(it) }.hex()

internal class Invitation(val host: HostTicket, val code: String) {
    companion object {
        fun parse(raw: String): Invitation? {
            val text = raw.trim()
            if (text.length > MAX_INVITATION) return null
            val fields = text.split('|', limit = 4)
            if (fields.size != 3 || fields[0] != "OEA4" || !fields[2].matches(Regex("[0-9]{6}"))) return null
            return try {
                Invitation(HostTicket.parse(fields[1]), fields[2])
            } catch (_: IllegalArgumentException) {
                null
            } catch (_: IOException) {
                null
            } catch (_: IrohException) {
                null
            }
        }
    }
}

/** The reusable part of a pairing request contains neither the PIN nor the device key. */
internal class HostTicket private constructor(
    val payload: String, val mode: String, private val urls: List<String>,
    private val id: ByteArray, private val relay: String?, private val addresses: List<String>
) {
    val computerId = id.hex()
    val display get() = when (mode) {
        "disabled" -> usageText("仅直连", "Direct only")
        "custom" -> usageText("自建中继", "Custom relay")
        else -> usageText("自动选择路径", "Automatic")
    }

    fun relayMode(): RelayMode = when (mode) {
        "disabled" -> RelayMode.disabled()
        "custom" -> RelayMode.customFromUrls(urls)
        else -> RelayMode.defaultMode()
    }

    // A multi-homed peer can advertise an unreachable interface alongside a usable one.
    val candidates = if (mode == "disabled" && addresses.size > 1)
        listOf(addresses) + addresses.map { listOf(it) } else listOf(addresses)

    fun address(hints: List<String>) = EndpointId.fromBytes(id).use { EndpointAddr(it, relay, hints) }

    companion object {
        fun parse(payload: String): HostTicket {
            require(payload.length in 1..(MAX_INVITATION - 12))
            val bytes = Base64.getUrlDecoder().decode(payload)
            require(Base64.getUrlEncoder().withoutPadding().encodeToString(bytes) == payload)
            val json = bytes.decodeToString(throwOnInvalidSequence = true)
            var ticket: String? = null
            var mode: String? = null
            val urls = mutableListOf<String>()
            val fields = mutableSetOf("ticket", "relay_mode", "relay_urls")
            JsonReader(StringReader(json)).use { reader ->
                fun string(): String {
                    require(reader.peek() == JsonToken.STRING)
                    return reader.nextString()
                }
                require(reader.peek() == JsonToken.BEGIN_OBJECT)
                reader.beginObject()
                while (reader.hasNext()) {
                    require(reader.peek() == JsonToken.NAME)
                    val field = reader.nextName()
                    require(fields.remove(field))
                    when (field) {
                        "ticket" -> ticket = string()
                        "relay_mode" -> mode = string()
                        "relay_urls" -> {
                            require(reader.peek() == JsonToken.BEGIN_ARRAY)
                            reader.beginArray()
                            while (reader.hasNext()) {
                                require(urls.size < 3)
                                urls.add(string())
                            }
                            reader.endArray()
                        }
                    }
                }
                reader.endObject()
                require(fields.isEmpty() && reader.peek() == JsonToken.END_DOCUMENT)
            }
            val policy = requireNotNull(mode)
            require(policy in setOf("disabled", "default", "custom"))
            require((policy == "custom") == urls.isNotEmpty())
            require(urls.map(::relayOrigin).distinct().size == urls.size)
            return EndpointTicket.fromString(requireNotNull(ticket)).use { native ->
                require(native.toString() == ticket)
                native.endpointAddr().use { addr ->
                    val addresses = addr.directAddresses().filter(::usableAddress)
                    val relay = addr.relayUrl()
                    val key = addr.id().use { it.toBytes() }
                    val host = HostTicket(payload, policy, urls, key, relay, addresses)
                    if (policy == "disabled") {
                        require(relay == null && addresses.isNotEmpty())
                    } else {
                        require(relay != null)
                        host.relayMode().use { config ->
                            config.relayMap().use { map -> require(map.contains(relay)) }
                        }
                    }
                    host
                }
            }
        }
    }
}

private fun usableAddress(socket: String): Boolean {
    val ip = socket.substringBeforeLast(':').removeSurrounding("[", "]")
    val port = socket.substringAfterLast(':').toIntOrNull() ?: return false
    if (port !in 1..65535 || '%' in ip || !InetAddresses.isNumericAddress(ip)) return false
    return usableIp(InetAddresses.parseNumericAddress(ip))
}

private fun usableIp(addr: InetAddress): Boolean {
    val bytes = addr.address
    val fake = bytes.size == 4 && bytes[0] == 198.toByte() && bytes[1].toInt() in 18..19
    return !fake && !addr.isLoopbackAddress && !addr.isAnyLocalAddress &&
        !addr.isLinkLocalAddress && !addr.isMulticastAddress
}

private fun relayOrigin(raw: String): Pair<String, Int> {
    require(raw.length <= 256)
    val origin = Regex("""(?i:https)://(\[[0-9a-fA-F:.]+]|[a-zA-Z0-9.-]+)(?::([0-9]{1,5}))?/?""")
    val (name, port) = requireNotNull(origin.matchEntire(raw)).destructured
    require(port.isEmpty() || port.toInt() in 1..65535)
    val host = name.removeSurrounding("[", "]").lowercase()
    require(!name.startsWith('[') || ':' in host)
    val canonical = if (InetAddresses.isNumericAddress(host)) {
        val addr = InetAddresses.parseNumericAddress(host)
        require(usableIp(addr))
        requireNotNull(addr.hostAddress)
    } else {
        val domain = host.removeSuffix(".")
        require(domain.length in 1..253 && domain != "localhost" && !domain.endsWith(".localhost"))
        require(domain.split('.').all { it.matches(Regex("[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")) })
        require(!domain.substringAfterLast('.').matches(Regex("[0-9]+|0x[0-9a-f]*")))
        domain
    }
    return canonical to (port.toIntOrNull() ?: 443)
}
