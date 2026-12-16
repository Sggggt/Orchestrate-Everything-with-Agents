package org.oea.mobile

import kotlinx.coroutines.*
import kotlinx.coroutines.channels.Channel
import org.json.JSONException
import org.json.JSONObject
import java.io.IOException
import javax.net.ssl.SSLHandshakeException
import kotlin.coroutines.EmptyCoroutineContext

private class Revoked : IOException()

/** Only the reader and writer use IO workers. All lifecycle and protocol callbacks run on main. */
internal class Connection(
    private val scope: CoroutineScope, private val peer: Peer,
    private val phase: (Phase) -> Unit, private val ready: (String) -> Unit,
    private val receive: (JSONObject) -> Unit, private val fail: (String) -> Unit,
    private val offline: (String) -> Unit
) {
    private var job: Job? = null
    private var transport: Transport? = null
    private var outgoing: Channel<JSONObject>? = null
    private var confirmed = peer.code == null

    fun send(frame: JSONObject) = outgoing?.trySend(frame)?.isSuccess == true

    fun resume() {
        if (job?.isActive == true) return
        job = scope.launch {
            var failures = 0
            while (isActive) {
                phase(if (confirmed) Phase.Reconnecting else Phase.Connecting)
                ensureActive()
                val wire = peer.lan?.let(::LanTransport) ?: RtcTransport()
                transport = wire
                try {
                    val hello = withContext(Dispatchers.IO) { wire.connect(peer) }
                    if (hello.optString("type") != "ready" || hello.optInt("version") != LINK_VERSION) {
                        fail("配对已失效，请在电脑端重新开启直连并检查两端版本")
                        return@launch
                    }
                    peer.code = null
                    confirmed = true
                    failures = 0
                    exchange(wire, hello.getString("host"))
                } catch (_: Revoked) {
                    ensureActive()
                    fail("电脑已关闭直连。重新开启后可使用新码配对")
                    return@launch
                } catch (_: PairingRejected) {
                    ensureActive()
                    fail(if (peer.code == null) "配对已失效，请使用电脑端的新码重新连接"
                        else "配对码错误或已过期，请检查电脑端配对码")
                    return@launch
                } catch (_: SSLHandshakeException) {
                    ensureActive()
                    fail("无法验证电脑证书，请核对配对码或重新扫码")
                    return@launch
                } catch (_: JSONException) {
                    ensureActive()
                    fail("收到不兼容的消息，请检查两端版本")
                    return@launch
                } catch (error: IOException) {
                    ensureActive()
                    val reason = (error as? LinkFailure)?.reason ?: if (peer.lan == null)
                        "公网直连中断，请检查两端网络及电脑端直连状态" else "无法连接电脑，请检查 IP、端口和网络"
                    val initialTimeout = error is LinkFailure && error.beforeHelloTimeout
                    if (!confirmed && (failures >= 1 || (!wire.tokenSubmitted && !initialTimeout))) {
                        fail(reason)
                        return@launch
                    }
                    if (wire.tokenSubmitted) peer.code = null
                    if (++failures > (if (peer.lan == null) 1 else 5)) {
                        phase(Phase.Offline)
                        offline(reason)
                        return@launch
                    }
                } finally {
                    if (transport === wire) release()
                }
                phase(if (confirmed) Phase.Reconnecting else Phase.Connecting)
                delay(500L shl (failures - 1))
            }
        }
    }

    private suspend fun exchange(wire: Transport, host: String) = coroutineScope {
        val queue = Channel<JSONObject>(Channel.BUFFERED)
        outgoing = queue
        launch(Dispatchers.IO) {
            while (isActive) {
                val frame = withTimeoutOrNull(20000) { queue.receive() } ?: JSONObject().put("ping", 1)
                wire.send(frame)
            }
        }
        ready(host)
        while (isActive) {
            val frame = withContext(Dispatchers.IO) { wire.read() }
            when (frame.getString("type")) {
                "result", "error", "event" -> receive(frame)
                "pong" -> Unit
                "revoked", "denied" -> throw Revoked()
                else -> throw JSONException("Unexpected frame")
            }
        }
    }

    fun pause() {
        job?.cancel()
        job = null
        release()
    }

    private fun release() {
        outgoing = null
        val socket = transport ?: return
        transport = null
        Dispatchers.IO.dispatch(EmptyCoroutineContext) {
            try { socket.close() } catch (_: IOException) { /* Disconnected. */ }
        }
    }
}
