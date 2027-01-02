package org.oea.mobile

import android.Manifest
import android.content.ContentResolver
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Bitmap
import android.graphics.ImageDecoder
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.speech.RecognitionListener
import android.speech.RecognizerIntent
import android.speech.SpeechRecognizer
import android.util.Base64
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Close
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.lifecycle.compose.LifecycleEventEffect
import androidx.lifecycle.Lifecycle
import kotlinx.coroutines.*
import java.io.ByteArrayOutputStream
import java.nio.ByteBuffer
import java.util.UUID

internal data class Photo(val id: String, val preview: Bitmap)
internal class PickedPhoto(val data: ByteArray, val preview: Bitmap) {
    val key = UUID.randomUUID().toString().replace("-", "")
}

private fun decode(source: ImageDecoder.Source, edge: Int) = ImageDecoder.decodeBitmap(source) { decoder, info, _ ->
    decoder.allocator = ImageDecoder.ALLOCATOR_SOFTWARE
    val size = info.size
    val scale = maxOf(size.width, size.height).toFloat() / edge
    if (scale > 1) decoder.setTargetSize((size.width / scale).toInt().coerceAtLeast(1),
        (size.height / scale).toInt().coerceAtLeast(1))
}

private fun pick(resolver: ContentResolver, uri: Uri): PickedPhoto {
    // Bound camera photos before transport. Android also handles HEIC and EXIF orientation.
    val bitmap = decode(ImageDecoder.createSource(resolver, uri), 2560)
    val bytes = ByteArrayOutputStream().use { stream ->
        bitmap.compress(if (bitmap.hasAlpha()) Bitmap.CompressFormat.PNG else Bitmap.CompressFormat.JPEG, 92, stream)
        require(stream.size() in 1..5 * 1024 * 1024)
        stream.toByteArray()
    }
    return PickedPhoto(bytes, decode(ImageDecoder.createSource(ByteBuffer.wrap(bytes)), 176))
}

@Composable
internal fun PhotoPicker(model: ChatModel, enabled: Boolean) {
    val resolver = LocalContext.current.contentResolver
    val scope = rememberCoroutineScope()
    var loading by remember { mutableStateOf(false) }
    val picker = rememberLauncherForActivityResult(ActivityResultContracts.PickMultipleVisualMedia(4)) { uris ->
        if (uris.isEmpty()) return@rememberLauncherForActivityResult
        if (uris.size + model.draft.images.size > 4) return@rememberLauncherForActivityResult model.errorMessage(usageText("每条消息最多 4 张图片", "Attach up to 4 images per message."))
        scope.launch {
            loading = true
            try {
                val photos = withContext(Dispatchers.IO) { uris.map { pick(resolver, it) } }
                model.uploadPhotos(photos)
            } catch (cancel: CancellationException) {
                throw cancel
            } catch (_: Exception) {
                model.errorMessage(usageText("图片无法读取或处理后超过 5 MiB，请选择较小的图片", "The image couldn’t be read or is over 5 MiB. Choose a smaller image."))
            } finally { loading = false }
        }
    }
    IconButton(enabled = enabled && !loading && model.draft.images.size < 4, onClick = {
        picker.launch(PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageOnly))
    }) {
        if (loading) CircularProgressIndicator(Modifier.size(18.dp))
        else Icon(painterResource(R.drawable.photo), usageText("添加图片", "Add image"))
    }
}

@Composable
internal fun PhotoStrip(model: ChatModel, enabled: Boolean) {
    val photos = model.draft.images
    if (photos.isEmpty()) return
    Row(Modifier.padding(6.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        for (photo in photos) Box {
            Image(photo.preview.asImageBitmap(), usageText("待发送图片", "Image to send"), Modifier.size(60.dp).clip(cardShape), contentScale = ContentScale.Crop)
            Icon(Icons.Rounded.Close, usageText("移除图片", "Remove image"), Modifier.align(Alignment.TopEnd).size(26.dp)
                .background(palette.surface, CircleShape).clickable(enabled = enabled) {
                    model.draft = model.draft.copy(images = photos - photo)
                }.padding(4.dp))
        }
    }
}

@Composable
internal fun MessagePhotos(model: ChatModel, ids: List<String>) {
    var preview by remember { mutableStateOf<Bitmap?>(null) }
    val scope = rememberCoroutineScope()
    preview?.let { bitmap ->
        Dialog(onDismissRequest = { preview = null }) {
            Image(bitmap.asImageBitmap(), usageText("图片预览", "Image preview"), Modifier.fillMaxWidth().aspectRatio(bitmap.width.toFloat() / bitmap.height).clickable { preview = null })
        }
    }
    Row(Modifier.padding(vertical = 4.dp), horizontalArrangement = Arrangement.spacedBy(5.dp)) {
        ids.forEachIndexed { index, id ->
            var small by remember(id) { mutableStateOf<Bitmap?>(null) }
            fun show(thumbnail: Boolean) {
                model.readPhoto(id, thumbnail) { data ->
                    scope.launch {
                        try {
                            val bitmap = withContext(Dispatchers.Default) {
                                decode(ImageDecoder.createSource(ByteBuffer.wrap(Base64.decode(data, Base64.DEFAULT))),
                                    if (thumbnail) 256 else 2048)
                            }
                            if (thumbnail) small = bitmap else preview = bitmap
                        } catch (_: java.io.IOException) {
                            model.notice(usageText("图片无法解码", "Can’t open this image."))
                        }
                    }
                }
            }
            LaunchedEffect(id, model.screen.online) {
                if (small == null && model.screen.online) show(true)
            }
            Box(Modifier.size(when (ids.size) { 1 -> 156.dp; 2 -> 90.dp; 3 -> 66.dp; else -> 49.dp })
                .clip(cardShape).background(palette.surfaceVariant)
                .clickable(enabled = model.screen.online) { show(false) }, contentAlignment = Alignment.Center) {
                small?.let { Image(it.asImageBitmap(), usageText("查看图片 ${index + 1}", "View image ${index + 1}"), Modifier.fillMaxSize(), contentScale = ContentScale.Crop) }
                    ?: Icon(painterResource(R.drawable.photo), usageText("查看图片 ${index + 1}", "View image ${index + 1}"), Modifier.size(20.dp))
            }
        }
    }
}

@Composable
internal fun Dictation(model: ChatModel, enabled: Boolean) {
    val context = LocalContext.current
    var recognizer by remember { mutableStateOf<SpeechRecognizer?>(null) }
    var interim by remember { mutableStateOf("") }
    fun clear() {
        val previous = recognizer
        recognizer = null
        interim = ""
        previous?.destroy()
    }
    DisposableEffect(Unit) { onDispose { clear() } }
    LifecycleEventEffect(Lifecycle.Event.ON_STOP) { clear() }
    fun listen() {
        if (Build.VERSION.SDK_INT < 31 || !SpeechRecognizer.isOnDeviceRecognitionAvailable(context)) {
            model.notice(usageText("此手机未提供本地听写，请检查系统语音服务和离线语言包", "On-device dictation is unavailable. Check your speech service and offline language pack."))
            return
        }
        val speech = SpeechRecognizer.createOnDeviceSpeechRecognizer(context)
        recognizer = speech
        speech.setRecognitionListener(object : RecognitionListener {
            override fun onResults(results: Bundle) {
                if (recognizer !== speech) return
                val text = results.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)?.firstOrNull()
                if (!text.isNullOrBlank()) model.draft = model.draft.copy(text = model.draft.text + text)
                clear()
            }
            override fun onPartialResults(results: Bundle) {
                if (recognizer === speech) interim = results.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)?.firstOrNull().orEmpty()
            }
            override fun onError(error: Int) {
                if (recognizer !== speech) return
                clear()
                model.notice(when (error) {
                    SpeechRecognizer.ERROR_NO_MATCH, SpeechRecognizer.ERROR_SPEECH_TIMEOUT -> usageText("没有听清，请重试", "Didn’t catch that. Try again.")
                    SpeechRecognizer.ERROR_LANGUAGE_UNAVAILABLE, SpeechRecognizer.ERROR_LANGUAGE_NOT_SUPPORTED -> usageText("请在系统语音服务中安装当前语言的离线包", "Install the offline language pack in your speech service settings.")
                    else -> usageText("本地听写不可用，请检查麦克风和系统语音服务", "Dictation is unavailable. Check your microphone and speech service.")
                })
            }
            override fun onReadyForSpeech(params: Bundle?) {}
            override fun onBeginningOfSpeech() {}
            override fun onRmsChanged(rmsdB: Float) {}
            override fun onBufferReceived(buffer: ByteArray?) {}
            override fun onEndOfSpeech() {}
            override fun onEvent(eventType: Int, params: Bundle?) {}
        })
        speech.startListening(Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH)
            .putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
            .putExtra(RecognizerIntent.EXTRA_PARTIAL_RESULTS, true))
    }
    val permission = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) {
        if (it) listen() else model.notice(usageText("开启麦克风权限后可使用本地听写", "Allow microphone access to dictate."))
    }
    IconButton(enabled = enabled, onClick = {
        if (context.checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) listen()
        else permission.launch(Manifest.permission.RECORD_AUDIO)
    }) { Icon(painterResource(R.drawable.mic), usageText("本地听写", "Dictate")) }
    if (recognizer != null) AlertDialog(onDismissRequest = { clear() },
        title = { Text(usageText("正在听写", "Listening")) }, text = { Text(interim.ifBlank { usageText("请说话，识别后可编辑", "Speak now. You can edit the text before sending.") }) },
        confirmButton = { TextButton(onClick = { recognizer?.stopListening() }) { Text(usageText("完成", "Done")) } },
        dismissButton = { TextButton(onClick = { clear() }) { Text(usageText("取消", "Cancel")) } })
}
