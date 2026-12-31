package org.oea.mobile

import android.content.ContentResolver
import android.content.ContentValues
import android.provider.MediaStore
import android.util.Base64
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.currentCoroutineContext
import org.json.JSONObject
import java.io.IOException
import java.security.MessageDigest

internal class Deliverable(row: JSONObject) {
    val id = row.getString("id")
    val name = row.getString("name")
    private val size = row.getLong("bytes")
    private val checksum = row.getString("sha256")
    private val mediaType = row.string("media_type").ifBlank { "application/octet-stream" }

    // Publish only complete, verified files in Downloads. IS_PENDING keeps partial data private.
    suspend fun save(resolver: ContentResolver, read: suspend (Long) -> JSONObject) {
        val values = ContentValues().apply {
            put(MediaStore.Downloads.DISPLAY_NAME, name.substringAfterLast('/').substringAfterLast('\\'))
            put(MediaStore.Downloads.MIME_TYPE, mediaType)
            put(MediaStore.Downloads.IS_PENDING, 1)
        }
        val uri = resolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values) ?: throw IOException()
        var complete = false
        try {
            val digest = MessageDigest.getInstance("SHA-256")
            var offset = 0L
            val output = resolver.openOutputStream(uri) ?: throw IOException()
            output.use { stream ->
                do {
                    val chunk = read(offset)
                    val data = Base64.decode(chunk.getString("data"), Base64.DEFAULT)
                    if (chunk.getLong("offset") != offset || chunk.string("sha256") != checksum ||
                        data.isEmpty() && offset < size || offset + data.size > size) throw IOException()
                    offset += data.size
                    if (chunk.optLong("next_offset", size) != offset) throw IOException()
                    stream.write(data)
                    digest.update(data)
                } while (offset < size)
            }
            if (digest.digest().hex() != checksum) throw IOException()
            currentCoroutineContext().ensureActive()
            values.clear()
            values.put(MediaStore.Downloads.IS_PENDING, 0)
            if (resolver.update(uri, values, null, null) != 1) throw IOException()
            complete = true
        } finally {
            if (!complete) resolver.delete(uri, null, null)
        }
    }
}
