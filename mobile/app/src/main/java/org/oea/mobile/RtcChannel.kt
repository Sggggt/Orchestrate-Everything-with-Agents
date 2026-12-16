package org.oea.mobile

import android.content.Context
import org.webrtc.DataChannel
import org.webrtc.IceCandidate
import org.webrtc.MediaStream
import org.webrtc.PeerConnection
import org.webrtc.PeerConnectionFactory
import org.webrtc.SdpObserver
import org.webrtc.SessionDescription
import java.io.ByteArrayOutputStream
import java.io.IOException
import java.nio.ByteBuffer
import java.util.concurrent.ArrayBlockingQueue
import java.util.concurrent.CompletableFuture
import java.util.concurrent.ConcurrentLinkedQueue
import java.util.concurrent.ExecutionException
import java.util.concurrent.TimeUnit
import java.util.concurrent.TimeoutException

/** One blocking reader and writer on IO workers. No business data passes through signaling. */
internal class RtcChannel(private val monitor: Boolean = true) {
    class NoCandidates : IOException("No direct candidates")
    companion object {
        private const val CHUNK = 16 * 1024
        private const val STUN = "stun:stun.miwifi.com:3478"
        private lateinit var application: Context
        private val initialized by lazy {
            PeerConnectionFactory.initialize(
                PeerConnectionFactory.InitializationOptions.builder(application).createInitializationOptions()
            )
        }

        fun initialize(context: Context) {
            application = context.applicationContext
        }
    }

    private val stopped = CompletableFuture<Unit>()
    private val gathered = CompletableFuture<Unit>()
    private val candidates = ConcurrentLinkedQueue<String>()
    private val opened = CompletableFuture<Unit>()
    private val input = ArrayBlockingQueue<ByteArray>(1024)
    private val writable = ArrayBlockingQueue<Unit>(1)
    private var factory: PeerConnectionFactory? = null
    private var peer: PeerConnection? = null
    private var channel: DataChannel? = null

    // JNI may issue callbacks while dispose() is waiting for the signaling thread.
    // Only the IO workers acquire the native handle lock.
    private fun stop() {
        if (stopped.complete(Unit)) {
            writable.offer(Unit)
            input.offer(ByteArray(0))
        }
    }

    private inline fun <T> native(block: () -> T): T = synchronized(this) {
        if (stopped.isDone) throw IOException("WebRTC closed")
        try {
            block()
        } catch (error: RuntimeException) {
            throw IOException("WebRTC unavailable", error)
        } catch (error: UnsatisfiedLinkError) {
            throw IOException("WebRTC library unavailable", error)
        }
    }

    private inline fun <T> waiting(block: () -> T): T {
        try {
            return block()
        } catch (error: TimeoutException) {
            throw IOException("WebRTC timeout", error)
        } catch (error: ExecutionException) {
            throw IOException("WebRTC negotiation failed", error.cause)
        } catch (error: InterruptedException) {
            Thread.currentThread().interrupt()
            throw IOException("WebRTC interrupted", error)
        }
    }

    private fun <T> await(result: CompletableFuture<T>, seconds: Long = 12): T = waiting {
        CompletableFuture.anyOf(result, stopped).get(seconds, TimeUnit.SECONDS)
        if (stopped.isDone) throw IOException("WebRTC closed")
        result.get()
    }

    private class Description : SdpObserver {
        val ready = CompletableFuture<Unit>()
        override fun onSetSuccess() { ready.complete(Unit) }
        override fun onSetFailure(reason: String) { ready.completeExceptionally(IOException("Invalid SDP")) }
        override fun onCreateSuccess(value: SessionDescription) = Unit
        override fun onCreateFailure(reason: String) = onSetFailure(reason)
    }

    private val observer = object : PeerConnection.Observer {
        override fun onIceGatheringChange(state: PeerConnection.IceGatheringState) {
            if (state == PeerConnection.IceGatheringState.COMPLETE) gathered.complete(Unit)
        }
        override fun onConnectionChange(state: PeerConnection.PeerConnectionState) {
            if (state == PeerConnection.PeerConnectionState.FAILED ||
                state == PeerConnection.PeerConnectionState.CLOSED) stop()
        }
        override fun onDataChannel(extra: DataChannel) {
            extra.dispose()
            stop()
        }
        override fun onSignalingChange(state: PeerConnection.SignalingState) = Unit
        override fun onIceConnectionChange(state: PeerConnection.IceConnectionState) = Unit
        override fun onIceConnectionReceivingChange(receiving: Boolean) = Unit
        override fun onIceCandidate(candidate: IceCandidate) {
            val line = candidate.sdp.trim()
            candidates.add(line)
            if (line.contains(" typ srflx")) gathered.complete(Unit)
        }
        override fun onIceCandidatesRemoved(candidates: Array<out IceCandidate>) {
            candidates.forEach { this@RtcChannel.candidates.remove(it.sdp.trim()) }
        }
        override fun onAddStream(stream: MediaStream) = stop()
        override fun onRemoveStream(stream: MediaStream) = Unit
        override fun onRenegotiationNeeded() = Unit
    }

    private val data = object : DataChannel.Observer {
        override fun onBufferedAmountChange(previous: Long) { writable.offer(Unit) }
        override fun onStateChange() {
            when (channel?.state()) {
                DataChannel.State.OPEN -> opened.complete(Unit)
                DataChannel.State.CLOSING, DataChannel.State.CLOSED -> stop()
                else -> Unit
            }
        }
        override fun onMessage(buffer: DataChannel.Buffer) {
            if (stopped.isDone) return
            val size = buffer.data.remaining()
            if (!buffer.binary || size !in 1..CHUNK) return stop()
            // libwebrtc owns the ByteBuffer only until this callback returns.
            val bytes = ByteArray(size)
            buffer.data.get(bytes)
            if (!input.offer(bytes)) stop()
        }
    }

    fun offer(): String {
        val local = Description()
        native {
            initialized
            val options = PeerConnectionFactory.Options().apply { disableNetworkMonitor = !monitor }
            val owner = PeerConnectionFactory.builder().setOptions(options).createPeerConnectionFactory()
            factory = owner
            val config = PeerConnection.RTCConfiguration(listOf(PeerConnection.IceServer.builder(STUN).createIceServer()))
            config.tcpCandidatePolicy = PeerConnection.TcpCandidatePolicy.DISABLED
            val connection = owner.createPeerConnection(config, observer) ?: throw IOException("WebRTC unavailable")
            peer = connection
            channel = connection.createDataChannel("oea", DataChannel.Init()) ?: throw IOException("No data channel")
            channel!!.registerObserver(data)
            connection.setLocalDescription(local)
        }
        await(local.ready)
        // A failed STUN query on one interface can keep the native collector
        // running long after other interfaces have yielded usable routes.
        waiting {
            try {
                CompletableFuture.anyOf(gathered, stopped).get(7, TimeUnit.SECONDS)
            } catch (_: TimeoutException) {
                // Use the candidates already gathered. A peer behind NAT can
                // also learn a peer-reflexive route during connectivity checks.
            }
        }
        return native {
            val sdp = peer!!.localDescription?.description ?: throw NoCandidates()
            val lines = sdp.lineSequence().filter { it.isNotEmpty() && it != "a=end-of-candidates" }.toList()
            val routes = (lines.filter { it.startsWith("a=candidate:") } + candidates.map { "a=$it" })
                .distinct().filter { it.contains(" udp ", ignoreCase = true) }
            if (routes.isEmpty()) throw NoCandidates()
            // There is exactly one data m-line. Some Android builds only
            // expose new candidates in the callback until gathering finishes.
            (lines.filterNot { it.startsWith("a=candidate:") } + routes + "a=end-of-candidates")
                .joinToString("\r\n", postfix = "\r\n")
        }
    }

    fun connect(answer: String) {
        val media = answer.lineSequence().filter { it.startsWith("m=") }.singleOrNull()
        val candidates = answer.lineSequence().filter { it.startsWith("a=candidate:") }.toList()
        if (media?.startsWith("m=application ") != true || !media.endsWith(" UDP/DTLS/SCTP webrtc-datachannel") ||
            candidates.isEmpty() || candidates.any {
                val parts = it.split(' ')
                parts.size < 8 || !parts[2].equals("udp", true) || parts[6] != "typ" ||
                    (parts[7] != "host" && parts[7] != "srflx")
            }) {
            throw IOException("Expected direct WebRTC data channel")
        }
        val remote = Description()
        native { peer!!.setRemoteDescription(remote, SessionDescription(SessionDescription.Type.ANSWER, answer)) }
        await(remote.ready)
        await(opened, 20)
    }

    fun send(line: String) {
        val bytes = (line + '\n').toByteArray(Charsets.UTF_8)
        if (bytes.size > 512 * 1024 + 1) throw IOException("Request too large")
        for (offset in bytes.indices step CHUNK) {
            while (native { channel!!.bufferedAmount() } >= 256 * 1024) {
                if (waiting { writable.poll(55, TimeUnit.SECONDS) } == null) throw IOException("Send timeout")
            }
            val buffer = ByteBuffer.wrap(bytes, offset, minOf(CHUNK, bytes.size - offset))
            if (!native { channel!!.send(DataChannel.Buffer(buffer, true)) }) throw IOException("Send failed")
        }
    }

    fun read(): String {
        val line = ByteArrayOutputStream()
        while (true) {
            if (stopped.isDone && input.isEmpty()) throw IOException("WebRTC closed")
            val bytes = waiting { input.poll(55, TimeUnit.SECONDS) } ?: throw IOException("Read timeout")
            if (bytes.isEmpty()) throw IOException("WebRTC closed")
            if (line.size() + bytes.size > 32 * 1024 * 1024) throw IOException("Response too large")
            val end = bytes.indexOf(10.toByte())
            if (end >= 0) {
                if (end != bytes.lastIndex) throw IOException("Invalid fragment")
                line.write(bytes, 0, end)
                return line.toString("UTF-8")
            }
            line.write(bytes)
        }
    }

    @Synchronized
    fun close() {
        stop()
        channel?.unregisterObserver()
        channel?.dispose()
        channel = null
        peer?.dispose()
        peer = null
        factory?.dispose()
        factory = null
    }
}
