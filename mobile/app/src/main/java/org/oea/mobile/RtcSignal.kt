package org.oea.mobile

import org.eclipse.paho.client.mqttv3.*
import org.eclipse.paho.client.mqttv3.persist.MemoryPersistence
import org.json.JSONException
import org.json.JSONObject
import java.io.IOException
import java.net.SocketTimeoutException
import java.util.concurrent.ArrayBlockingQueue
import java.util.concurrent.TimeUnit
import javax.net.ssl.SSLSocketFactory

private const val TOPIC = "oea/link/v3"
private const val BROKER = "ssl://broker.emqx.io:8883"
private const val SIGNAL_ERROR = "无法连接公网信令服务，请检查网络后重试"
private const val DIRECT_ERROR = "未能建立点对点连接，请更换网络或使用 IP 直连"

/** MQTT is scoped to a single negotiation. The token and business frames only use the data channel. */
internal class RtcTransport : Transport() {
    @Volatile private var channel = RtcChannel()
    private val inbox = ArrayBlockingQueue<ByteArray>(24)
    @Volatile private var closed = false

    override fun open(peer: Peer, rid: String): JSONObject {
        val topic = "$TOPIC/p/$rid"
        var subscribed = false
        try {
            val client = MqttAsyncClient(BROKER, "oea-" + randomHex(16), MemoryPersistence())
            client.setCallback(object : MqttCallback {
                override fun messageArrived(name: String, message: MqttMessage) {
                    if (name == topic && !message.isRetained && message.payload.size in 1..65536) {
                        inbox.offer(message.payload)
                    }
                }
                override fun connectionLost(cause: Throwable?) { inbox.offer(ByteArray(0)) }
                override fun deliveryComplete(token: IMqttDeliveryToken?) = Unit
            })
            val options = MqttConnectOptions().apply {
                mqttVersion = MqttConnectOptions.MQTT_VERSION_3_1_1
                socketFactory = SSLSocketFactory.getDefault()
                isHttpsHostnameVerificationEnabled = true
                isCleanSession = true
                isAutomaticReconnect = false
                connectionTimeout = 8
                keepAliveInterval = 15
            }
            try {
                checkOpen()
                client.connect(options).waitForCompletion(12000)
                checkOpen()
                val subscription = client.subscribe(topic, 0)
                subscription.waitForCompletion(5000)
                if (subscription.grantedQos.singleOrNull() != 0) throw LinkFailure(SIGNAL_ERROR)
                subscribed = true
                val (sid, auth) = authenticate(client, peer, rid)
                val offer = signal("offer", rid, sid).put("box", auth.seal("offer", localOffer()))
                publish(client, "h/$sid", offer)
                val deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(20)
                while (true) {
                    val frame = next(rid, deadline, DIRECT_ERROR)
                    if (frame.opt("type") != "answer" || frame.opt("sid") != sid) continue
                    val box = frame.opt("box") as? String ?: continue
                    val answer = try { auth.open("answer", box) } catch (_: IllegalArgumentException) { continue }
                    channel.connect(answer)
                    break
                }
            } finally {
                // Cleanup must not tear down a working peer connection.
                try { client.disconnectForcibly(0, 0, false) } catch (_: MqttException) { /* Already down. */ }
                try { client.close() } catch (_: MqttException) { /* Already down. */ }
                inbox.clear()
            }
            return JSONObject().put("token", peer.token)
        } catch (error: MqttException) {
            val timeout = error.reasonCode == MqttException.REASON_CODE_CLIENT_TIMEOUT.toInt() ||
                error.cause is SocketTimeoutException
            throw LinkFailure(SIGNAL_ERROR, error, beforeHelloTimeout = !subscribed && timeout)
        } catch (error: LinkFailure) {
            throw error
        } catch (error: IOException) {
            throw LinkFailure(DIRECT_ERROR, error)
        }
    }

    private fun localOffer(): String {
        return try {
            channel.offer()
        } catch (_: RtcChannel.NoCandidates) {
            // On cold start Android can report an empty network list before its
            // callbacks arrive. Re-enumerate via native ICE before publishing any SDP.
            channel.close()
            channel = RtcChannel(monitor = false)
            checkOpen()
            channel.offer()
        }
    }

    private fun authenticate(client: MqttAsyncClient, peer: Peer, rid: String): Pair<String, PairAuth> {
        val pairing = peer.code != null
        val route = if (pairing) "discover" else "r/${PairAuth.route(peer.token)}"
        publish(client, route, hello(rid))
        val deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(12)
        val timeout = if (pairing) "未匹配到电脑，请检查配对码是否正确、是否过期以及两端网络"
            else "未找到已配对的电脑，请检查网络和电脑端直连状态，或断开后重新配对"
        val candidates = mutableMapOf<String, PairAuth?>()
        while (true) {
            val frame = next(rid, deadline, timeout)
            val sid = frame.opt("sid") as? String ?: continue
            if (!sid.matches(sessionId)) continue
            when (frame.opt("type")) {
                "challenge" -> {
                    if (sid in candidates || candidates.size >= 5) continue
                    val fields = frame.optJSONObject("challenge") ?: continue
                    if (fields.has("B") != pairing) continue
                    val auth = PairAuth(peer.code, peer.token, rid, sid, "rtc")
                    val proof = try { auth.prove(fields) } catch (_: IllegalArgumentException) { continue }
                    candidates[sid] = auth
                    publish(client, "h/$sid", signal("proof", rid, sid).put("proof", proof))
                }
                "verified" -> {
                    val auth = candidates[sid] ?: continue
                    val response = frame.optJSONObject("response") ?: continue
                    candidates[sid] = null
                    try { auth.verify(response) } catch (_: IllegalArgumentException) { continue }
                    return sid to auth
                }
            }
        }
    }

    private fun publish(client: MqttAsyncClient, path: String, frame: JSONObject) {
        checkOpen()
        client.publish("$TOPIC/$path", frame.toString().toByteArray(), 0, false).waitForCompletion(5000)
    }

    private fun next(rid: String, deadline: Long, timeout: String): JSONObject {
        while (true) {
            checkOpen()
            val remaining = deadline - System.nanoTime()
            if (remaining <= 0) throw LinkFailure(timeout)
            val bytes = inbox.poll(remaining, TimeUnit.NANOSECONDS) ?: throw LinkFailure(timeout)
            if (bytes.isEmpty()) throw LinkFailure(SIGNAL_ERROR)
            val frame = try { JSONObject(String(bytes, Charsets.UTF_8)) } catch (_: JSONException) { continue }
            if (frame.opt("rid") == rid) return frame
        }
    }

    private fun checkOpen() {
        if (closed) throw IOException("Closed")
    }

    override fun send(frame: JSONObject) = channel.send(frame.toString())
    override fun read() = JSONObject(channel.read())
    override fun close() {
        closed = true
        inbox.offer(ByteArray(0))
        channel.close()
    }
}
