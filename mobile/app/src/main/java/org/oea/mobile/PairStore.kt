package org.oea.mobile

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.AtomicFile
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.io.File
import java.security.KeyStore
import java.security.SecureRandom
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

internal class Peer(
    val ip: String, val port: Int, val pin: String, val token: String, val remember: Boolean,
    @Volatile var secret: String? = null, val home: Route = Route()
) {
    constructor(invite: Invitation, remember: Boolean) : this(
        invite.ip, invite.port, invite.code.take(32),
        ByteArray(32).also { SecureRandom().nextBytes(it) }.hex(), remember, invite.code.drop(32)
    )
    val address = endpoint(ip, port)
    val display get() = if (':' in ip) "[$ip]:$port" else "$ip:$port"
}

/** One validated pairing. The invitation secret, drafts and transcripts never enter storage. */
internal class PairStore(context: Context) {
    private val file = AtomicFile(File(context.noBackupFilesDir, "paired-host-v2"))
    private val alias = "org.oea.mobile.host.v2"
    private val io = Dispatchers.IO.limitedParallelism(1)

    private fun key(): SecretKey {
        val store = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        (store.getKey(alias, null) as? SecretKey)?.let { return it }
        val generator = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore")
        generator.init(KeyGenParameterSpec.Builder(alias, KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
            .setBlockModes(KeyProperties.BLOCK_MODE_GCM).setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
            .build())
        return generator.generateKey()
    }

    suspend fun restore(): Peer? = withContext(io) {
        if (!file.baseFile.exists()) return@withContext null
        val bytes = file.readFully()
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.DECRYPT_MODE, key(), GCMParameterSpec(128, bytes, 0, 12))
        val json = JSONObject(String(cipher.doFinal(bytes, 12, bytes.size - 12), Charsets.UTF_8))
        val project = json.optJSONObject("project")?.let(::Entry)
        val session = json.optJSONObject("session")?.let(::Entry)
        val page = if (session != null) Page.Dialogs else if (project != null) Page.Sessions else Page.Projects
        Peer(json.getString("ip"), json.getInt("port"), json.getString("pin"), json.getString("token"),
            true, home = Route(page, project, session))
    }

    suspend fun save(peer: Peer, home: Route) = withContext(io) {
        val json = JSONObject().put("ip", peer.ip).put("port", peer.port).put("pin", peer.pin)
            .put("token", peer.token).put("project", home.project?.json()).put("session", home.session?.json())
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.ENCRYPT_MODE, key())
        val encrypted = cipher.iv + cipher.doFinal(json.toString().toByteArray())
        val stream = file.startWrite()
        try {
            stream.write(encrypted)
            file.finishWrite(stream)
        } catch (failure: Exception) {
            file.failWrite(stream)
            throw failure
        }
    }

    suspend fun forget() = withContext(io) { file.delete() }
}
