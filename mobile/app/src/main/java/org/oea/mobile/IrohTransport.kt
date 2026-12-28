package org.oea.mobile

import computer.iroh.Connection as QuicConnection
import computer.iroh.Endpoint
import computer.iroh.EndpointOptions
import computer.iroh.IrohException
import computer.iroh.RecvStream
import computer.iroh.SendStream
import computer.iroh.presetMinimal
import computer.iroh.presetN0
import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull
import org.json.JSONException
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.io.EOFException
import java.io.IOException
import java.net.SocketTimeoutException

private val ALPN = "oea/mobile/4".toByteArray()

/** A single authenticated bidirectional stream. Its owning coroutine closes the endpoint on cancellation. */
internal class IrohTransport private constructor(private val input: RecvStream, private val output: SendStream) {
    private var chunk = ByteArray(0)
    private var start = 0

    suspend fun send(line: ByteArray) {
        withTimeoutOrNull(45_000) { output.writeAll(line) } ?: throw SocketTimeoutException()
    }

    suspend fun read(): JSONObject =
        withTimeoutOrNull(45_000) { readFrame(MAX_RESPONSE) } ?: throw SocketTimeoutException()

    private suspend fun readFrame(limit: Int): JSONObject {
        var partial: ByteArrayOutputStream? = null
        while (true) {
            if (start == chunk.size) {
                chunk = input.read(64u * 1024u)
                if (chunk.isEmpty()) throw EOFException()
                start = 0
            }
            var end = start
            while (end < chunk.size && chunk[end] != 10.toByte()) end++
            if ((partial?.size() ?: 0) + end - start >= limit) throw JSONException("Frame too large")
            if (end < chunk.size) {
                val text = if (partial == null) {
                    chunk.decodeToString(start, end, throwOnInvalidSequence = true)
                } else {
                    partial.write(chunk, start, end - start)
                    partial.toByteArray().decodeToString(throwOnInvalidSequence = true)
                }
                start = end + 1
                return JSONObject(text)
            }
            if (partial == null) partial = ByteArrayOutputStream(end - start)
            partial.write(chunk, start, end - start)
            start = end
        }
    }

    private suspend fun authenticate(peer: Peer, hostId: String, phoneId: String): String {
        val rid = randomHex(16)
        suspend fun exchange(request: JSONObject, type: String): JSONObject {
            send((request.toString() + "\n").toByteArray())
            val frame = readFrame(4096)
            require(frame.opt("type") == type && frame.opt("rid") == rid)
            return frame
        }
        val challenge = exchange(JSONObject().put("type", "hello").put("version", LINK_VERSION).put("rid", rid), "challenge")
        val sid = challenge.getString("sid")
        val fields = challenge.getJSONObject("challenge")
        require(fields.has("B") == (peer.code != null))
        val auth = PairAuth(peer.code, peer.token, rid, sid, hostId, phoneId)
        val proof = JSONObject().put("type", "proof").put("rid", rid).put("sid", sid).put("proof", auth.prove(fields))
        val verified = exchange(proof, "verified")
        require(verified.opt("sid") == sid)
        auth.verify(verified.getJSONObject("response"))
        val device = JSONObject().put("version", LINK_VERSION).put("box", auth.sealDevice(peer.token))
        // The host may have accepted the device even if the ready frame is lost.
        peer.code = null
        send((device.toString() + "\n").toByteArray())
        val ready = readFrame(4096)
        require(ready.opt("type") == "ready" && ready.opt("version") == LINK_VERSION)
        peer.imageUpload = ready.optBoolean("image_upload")
        peer.chatControls = ready.optBoolean("chat_controls")
        peer.usageCenter = ready.optBoolean("usage_center")
        peer.canManageInbox = ready.optBoolean("can_manage_inbox")
        peer.canApproveProvider = ready.optBoolean("can_approve_provider")
        peer.canGrantWorkspace = ready.optBoolean("can_grant_workspace")
        peer.canManageSessions = ready.optBoolean("can_manage_sessions", true)
        peer.canManageProviders = ready.optBoolean("can_manage_providers", true)
        peer.canUseSharedTools = ready.optBoolean("can_use_shared_tools")
        peer.canSelectModels = ready.optBoolean("can_select_models", true)
        peer.canProxyPeers = ready.optBoolean("can_proxy_peers")
        peer.providerEpoch = ready.string("provider_epoch")
        return ready.getString("host")
    }

    companion object {
        suspend fun connect(peer: Peer, exchange: suspend (IrohTransport, String) -> Unit) {
            val candidates = peer.host.candidates
            val timeout = if (candidates.size == 1) 20_000L else minOf(4_000L, 20_000L / candidates.size)
            try {
                for ((index, hints) in candidates.withIndex()) {
                    // A fresh endpoint avoids reusing unreachable hints cached by the previous dial.
                    val options = EndpointOptions(
                        preset = if (peer.host.mode == "default") presetN0() else presetMinimal(),
                        secretKey = peer.secret, relayMode = peer.host.relayMode()
                    )
                    val endpoint = try { Endpoint.bind(options) } finally { options.destroy() }
                    try {
                        val conn = try {
                            withTimeoutOrNull(timeout) {
                                peer.host.address(hints).use { addr -> endpoint.connect(addr, ALPN) }
                            }
                        } catch (error: IrohException) {
                            if (index == candidates.lastIndex) throw error
                            null
                        } ?: continue
                        // Only the QUIC dial may rotate addresses. Never replay a pairing proof.
                        conn.use { runSession(peer, endpoint, it, exchange) }
                        return
                    } finally {
                        withContext(NonCancellable) { endpoint.use { it.shutdown() } }
                    }
                }
                throw SocketTimeoutException()
            } catch (e: IrohException) {
                throw IOException("Connection interrupted", e)
            }
        }

        private suspend fun runSession(
            peer: Peer, endpoint: Endpoint, conn: QuicConnection, exchange: suspend (IrohTransport, String) -> Unit
        ) {
            try {
                val hostId = conn.remoteId().use { it.toBytes().hex() }
                val phoneId = endpoint.id().use { it.toBytes().hex() }
                conn.openBi().use { stream ->
                    stream.recv().use { input ->
                        stream.send().use { output ->
                            val wire = IrohTransport(input, output)
                            val host = try {
                                withTimeoutOrNull(if (peer.code != null) 320_000L else 20_000L) {
                                    wire.authenticate(peer, hostId, phoneId)
                                } ?: throw SocketTimeoutException()
                            } catch (_: IllegalArgumentException) {
                                throw PairingRejected()
                            }
                            exchange(wire, host)
                        }
                    }
                }
            } finally {
                conn.close(0L, byteArrayOf())
            }
        }
    }
}
