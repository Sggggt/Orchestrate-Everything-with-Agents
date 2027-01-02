package org.oea.mobile

import androidx.camera.core.CameraSelector
import androidx.camera.core.ImageAnalysis
import androidx.camera.core.ImageProxy
import androidx.camera.core.Preview
import androidx.camera.lifecycle.ProcessCameraProvider
import androidx.camera.view.PreviewView
import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.lifecycle.compose.LocalLifecycleOwner
import com.google.zxing.*
import com.google.zxing.common.HybridBinarizer
import com.google.zxing.qrcode.QRCodeReader
import java.util.concurrent.ExecutionException
import java.util.concurrent.Executors

@Composable
internal fun Scanner(onResult: (Invitation) -> Unit, onClose: (String?) -> Unit) {
    val context = LocalContext.current
    val owner = LocalLifecycleOwner.current
    val view = remember { PreviewView(context) }
    Column(Modifier.fillMaxSize().padding(20.dp), horizontalAlignment = Alignment.CenterHorizontally) {
        Text(usageText("扫描电脑端配对二维码", "Scan the pairing code on your computer"), style = MaterialTheme.typography.titleLarge)
        Spacer(Modifier.height(16.dp))
        AndroidView(factory = { view }, modifier = Modifier.weight(1f).fillMaxWidth())
        TextButton(onClick = { onClose(null) }) { Text(usageText("返回配对页", "Back to pairing")) }
    }
    DisposableEffect(owner) {
        var disposed = false
        val executor = Executors.newSingleThreadExecutor()
        val future = ProcessCameraProvider.getInstance(context)
        val preview = Preview.Builder().build().apply { setSurfaceProvider(view.surfaceProvider) }
        val analysis = ImageAnalysis.Builder()
            .setBackpressureStrategy(ImageAnalysis.STRATEGY_KEEP_ONLY_LATEST).build()
        var provider: ProcessCameraProvider? = null
        val reader = QRCodeReader()
        analysis.setAnalyzer(executor) { image ->
            try {
                val info = Invitation.parse(decode(reader, image))
                context.mainExecutor.execute {
                    if (!disposed) {
                        if (info != null) onResult(info) else onClose(usageText("请扫描电脑端的 v4 配对二维码", "Scan the current pairing code shown on your computer."))
                    }
                }
            } catch (_: ReaderException) {
                // No complete QR code in this frame.
            } finally {
                image.close()
            }
        }
        future.addListener({
            if (!disposed) {
                try {
                    val camera = future.get()
                    provider = camera
                    camera.bindToLifecycle(owner, CameraSelector.DEFAULT_BACK_CAMERA, preview, analysis)
                } catch (_: ExecutionException) {
                    onClose(usageText("相机不可用，请粘贴配对信息", "Camera unavailable. Paste the invitation instead."))
                } catch (_: IllegalArgumentException) {
                    onClose(usageText("未找到可用的后置相机", "No rear camera available."))
                }
            }
        }, context.mainExecutor)
        onDispose {
            disposed = true
            analysis.clearAnalyzer()
            provider?.unbind(preview, analysis)
            executor.shutdown()
        }
    }
}

private fun decode(reader: QRCodeReader, image: ImageProxy): String {
    val y = image.planes[0]
    val pixels = ByteArray(y.buffer.remaining())
    y.buffer.get(pixels)
    val source = PlanarYUVLuminanceSource(
        pixels, y.rowStride, image.height, 0, 0, image.width, image.height, false
    )
    return reader.decode(BinaryBitmap(HybridBinarizer(source))).text
}
