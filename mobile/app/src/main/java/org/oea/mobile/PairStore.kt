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
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

internal class Peer(
    val lan: LanAddress?, val token: String, val remember: Boolean,
    var code: String? = null, val home: Route = Route()
) {
    constructor(invite: Invitation, remember: Boolean) : this(
        invite.lan, randomHex(32), remember, invite.code
    )
    val display get() = lan?.display ?: "公网直连"
}

/** One validated pairing. The invitation secret, drafts and transcripts never enter storage. */
internal class PairStore(context: Context) {
    private val file = AtomicFile(File(context.noBackupFilesDir, "paired-host-v3"))
    private val legacy = AtomicFile(File(context.noBackupFilesDir, "paired-host-v2"))
    private val alias = "org.oea.mobile.host.v3"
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
        if (!file.baseFile.exists()) {
            if (legacy.baseFile.exists()) throw PairingRejected()
            return@withContext null
        }
        val bytes = file.readFully()
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.DECRYPT_MODE, key(), GCMParameterSpec(128, bytes, 0, 12))
        val json = JSONObject(String(cipher.doFinal(bytes, 12, bytes.size - 12), Charsets.UTF_8))
        val project = json.optJSONObject("project")?.let(::Entry)
        val session = json.optJSONObject("session")?.let(::Entry)
        val page = if (session != null) Page.Dialogs else if (project != null) Page.Sessions else Page.Projects
        val lan = when (json.getString("mode")) {
            "lan" -> LanAddress(json.getString("ip"), json.getInt("port"))
            "rtc" -> null
            else -> throw PairingRejected()
        }
        val token = json.getString("token")
        require(token.matches(Regex("[0-9a-f]{64}")))
        Peer(lan, token, true, home = Route(page, project, session))
    }

    suspend fun save(peer: Peer, home: Route) = withContext(io) {
        val json = JSONObject().put("mode", if (peer.lan == null) "rtc" else "lan")
            .put("ip", peer.lan?.ip).put("port", peer.lan?.port)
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

    suspend fun forget() = withContext(io) {
        file.delete()
        legacy.delete()
    }
}
