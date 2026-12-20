package org.oea.mobile

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.AtomicFile
import computer.iroh.SecretKey as EndpointKey
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.io.File
import java.security.KeyStore
import java.util.Base64
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

internal class Peer(
    val host: HostTicket, val secret: ByteArray, val token: String, val remember: Boolean,
    var code: String? = null, val home: Route = Route()
) {
    var imageUpload = false
    var chatControls = false
    var providerEpoch = ""

    constructor(invite: Invitation, remember: Boolean) : this(
        invite.host, EndpointKey.generate().use { it.toBytes() }, randomHex(32), remember, invite.code
    )
}

/** One validated pairing. The invitation secret, drafts and transcripts never enter storage. */
internal class PairStore(context: Context) {
    private val file = AtomicFile(File(context.noBackupFilesDir, "paired-host-v4"))
    private val legacy = listOf("paired-host-v2", "paired-host-v3").map {
        AtomicFile(File(context.noBackupFilesDir, it))
    }
    private val alias = "org.oea.mobile.host.v4"
    private val io = Dispatchers.IO.limitedParallelism(1)

    private fun key(): SecretKey {
        val store = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        (store.getKey(alias, null) as? SecretKey)?.let { return it }
        val generator = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore")
        generator.init(KeyGenParameterSpec.Builder(alias, KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
            .setKeySize(256)
            .setBlockModes(KeyProperties.BLOCK_MODE_GCM).setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
            .build())
        return generator.generateKey()
    }

    suspend fun restore(): Peer? = withContext(io) {
        val upgraded = legacy.any { it.baseFile.exists() }
        if (upgraded) {
            legacy.forEach { it.delete() }
            val store = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
            for (version in 2..3) store.deleteEntry("org.oea.mobile.host.v$version")
        }
        if (!file.baseFile.exists()) {
            if (upgraded) throw PairingRejected()
            return@withContext null
        }
        val bytes = file.readFully()
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.DECRYPT_MODE, key(), GCMParameterSpec(128, bytes, 0, 12))
        val json = JSONObject(String(cipher.doFinal(bytes, 12, bytes.size - 12), Charsets.UTF_8))
        val project = json.optJSONObject("project")?.let(::Entry)
        val session = json.optJSONObject("session")?.let(::Entry)
        val page = if (session != null) Page.Dialogs else if (project != null) Page.Sessions else Page.Projects
        val host = HostTicket.parse(json.getString("host"))
        val secret = Base64.getDecoder().decode(json.getString("secret"))
        val token = json.getString("token")
        require(secret.size == 32 && token.matches(Regex("[0-9a-f]{64}")))
        Peer(host, secret, token, true, home = Route(page, project, session))
    }

    suspend fun save(peer: Peer, home: Route) = withContext(io) {
        val json = JSONObject().put("host", peer.host.payload)
            .put("secret", Base64.getEncoder().encodeToString(peer.secret))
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
    }
}
