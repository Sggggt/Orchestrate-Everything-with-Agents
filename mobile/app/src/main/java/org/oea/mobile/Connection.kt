package org.oea.mobile

import android.net.ConnectivityManager
import android.net.Network
import kotlinx.coroutines.*
import kotlinx.coroutines.channels.Channel
import org.json.JSONException
import org.json.JSONObject
import java.io.IOException

private class Revoked : IOException()
private val heartbeat = "{\"ping\":1}\n".toByteArray()

internal const val CONNECTION_ERROR = "无法连接电脑，请检查两端网络及电脑端直连状态"

/** Lifecycle and workbench callbacks run on main. One IO coroutine owns each endpoint. */
internal class Connection(
    private val scope: CoroutineScope, private val peer: Peer, private val network: ConnectivityManager,
    private val phase: (Phase) -> Unit, private val ready: (String) -> Unit,
    private val receive: (JSONObject) -> Unit, private val fail: (String) -> Unit,
    private val offline: (String) -> Unit
) {
    private var job: Job? = null
    private var outgoing: Channel<ByteArray>? = null

    fun send(frame: JSONObject): Boolean {
        val line = (frame.toString() + "\n").toByteArray()
        return line.size <= MAX_REQUEST && outgoing?.trySend(line)?.isSuccess == true
    }

    fun resume() {
        val previous = job
        if (previous?.isActive == true) return
        job = scope.launch {
            previous?.join()
            val available = Channel<Unit>(Channel.CONFLATED)
            val monitor = object : ConnectivityManager.NetworkCallback() {
                override fun onAvailable(network: Network) {
                    available.trySend(Unit)
                    launch { outgoing?.trySend(heartbeat) }
                }
                override fun onLost(network: Network) {
                    available.tryReceive()
                }
            }
            network.registerDefaultNetworkCallback(monitor)
            try {
                maintain(available)
            } finally {
                network.unregisterNetworkCallback(monitor)
                available.close()
            }
        }
    }

    private suspend fun maintain(available: Channel<Unit>) {
        var failures = 0
        while (currentCoroutineContext().isActive) {
            phase(if (peer.code == null) Phase.Reconnecting else Phase.Connecting)
            try {
                withContext(Dispatchers.IO) {
                    IrohTransport.connect(peer) { wire, host ->
                        exchange(wire, host) { failures = 0 }
                    }
                }
            } catch (_: Revoked) {
                currentCoroutineContext().ensureActive()
                return fail("电脑已关闭直连，请重新开启后扫码配对")
            } catch (_: PairingRejected) {
                currentCoroutineContext().ensureActive()
                return fail(if (peer.code == null) "配对已失效，请使用电脑端的新邀请重新连接"
                    else "配对信息错误或已过期，请重新扫码或粘贴配对信息")
            } catch (_: JSONException) {
                currentCoroutineContext().ensureActive()
                return fail("收到不兼容的消息，请检查两端版本")
            } catch (_: IOException) {
                currentCoroutineContext().ensureActive()
                val reason = CONNECTION_ERROR
                if (peer.code != null) return fail(reason)
                if (++failures >= 6) {
                    phase(Phase.Offline)
                    return offline(reason)
                }
            }
            phase(Phase.Reconnecting)
            // Let QUIC migrate live paths. A new default network can shorten the retry delay.
            available.tryReceive()
            val delay = 1_000L shl (failures - 1).coerceAtLeast(0)
            withTimeoutOrNull((delay + kotlin.random.Random.nextLong(delay / 4)).coerceAtMost(30_000)) { available.receive() }
        }
    }

    private suspend fun exchange(wire: IrohTransport, host: String, connected: () -> Unit) = coroutineScope {
        // Include the writer's current frame in the 32 MiB pending-data bound.
        val queue = Channel<ByteArray>(MAX_RESPONSE / MAX_REQUEST - 1)
        launch {
            while (isActive) {
                val line = withTimeoutOrNull(15_000) { queue.receive() } ?: heartbeat
                wire.send(line)
            }
        }
        try {
            withContext(Dispatchers.Main) {
                outgoing = queue
                connected()
                ready(host)
            }
            while (isActive) {
                val frame = wire.read()
                when (frame.getString("type")) {
                    "result", "error", "event", "peer_changed" -> withContext(Dispatchers.Main) { receive(frame) }
                    "pong" -> Unit
                    "revoked", "denied" -> throw Revoked()
                    else -> throw JSONException("Unexpected frame")
                }
            }
        } finally {
            withContext(NonCancellable + Dispatchers.Main) {
                if (outgoing === queue) outgoing = null
            }
        }
    }

    fun close() {
        outgoing = null
        job?.cancel()
    }
}
