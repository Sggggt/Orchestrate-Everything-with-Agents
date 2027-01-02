package org.oea.mobile

import android.app.Application
import android.content.ActivityNotFoundException
import android.content.Intent
import android.content.pm.PackageInfo
import android.content.pm.PackageManager
import android.provider.Settings
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.platform.LocalContext
import androidx.core.content.FileProvider
import androidx.core.net.toUri
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.*
import org.json.JSONException
import org.json.JSONObject
import java.io.File
import java.io.IOException
import java.io.InputStream
import java.net.URL
import java.security.MessageDigest
import java.time.LocalDate
import javax.net.ssl.HttpsURLConnection

private const val RELEASES = "https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases"
private const val MAX_APK_BYTES = 256L * 1024 * 1024

internal data class AndroidRelease(val version: String, val code: Long, val sha256: String) {
    val url get() = "$RELEASES/download/v$version/oea-mobile.apk"

    companion object {
        fun parse(text: String): AndroidRelease {
            val record = JSONObject(text)
            val version = record.getString("version")
            val code = record.get("versionCode")
            val digest = record.getString("sha256")
            require(record.getInt("schema") == 1 && record.getString("package") == "org.oea.mobile")
            require(version.matches(Regex("""[0-9]+\.[0-9]+\.[0-9]+""")) && code is Int && code > 0)
            require(digest.matches(Regex("[0-9a-f]{64}")))
            return AndroidRelease(version, code.toLong(), digest)
        }
    }
}

private inline fun <T> download(url: String, read: (InputStream, Long) -> T): T {
    val connection = URL(url).openConnection() as HttpsURLConnection
    connection.connectTimeout = 15000
    connection.readTimeout = 30000
    connection.useCaches = false
    try {
        if (connection.responseCode != 200) throw IOException("Download unavailable")
        return connection.inputStream.use { read(it, connection.contentLengthLong) }
    } finally {
        connection.disconnect()
    }
}

internal sealed interface UpdateState {
    data object Checking : UpdateState
    data class Available(val release: AndroidRelease) : UpdateState
    data class Downloading(val percent: Int?) : UpdateState
    data class Verified(val release: AndroidRelease, val apk: File) : UpdateState
    data class Notice(val text: String) : UpdateState
}

internal class AppUpdates(app: Application) : AndroidViewModel(app) {
    private val manager = app.packageManager
    @Suppress("DEPRECATION")
    private val installed = manager.getPackageInfo(app.packageName, PackageManager.GET_SIGNING_CERTIFICATES)
    private val directory = File(app.cacheDir, "updates")
    private var checked: LocalDate? = null
    private var job: Job? = null
    var state by mutableStateOf<UpdateState?>(null)
        private set

    fun check(automatic: Boolean = false) {
        if (state != null || automatic && checked == LocalDate.now()) return
        checked = LocalDate.now()
        job?.cancel()
        if (!automatic) state = UpdateState.Checking
        job = viewModelScope.launch {
            try {
                val release = withContext(Dispatchers.IO) {
                    download("$RELEASES/latest/download/oea-android.json") { stream, _ ->
                        val bytes = stream.readBytesBounded()
                        AndroidRelease.parse(bytes.decodeToString(throwOnInvalidSequence = true))
                    }
                }
                if (release.code > installed.longVersionCode) state = UpdateState.Available(release)
                else {
                    withContext(Dispatchers.IO) { File(directory, "oea-mobile.apk").delete() }
                    if (!automatic) state = UpdateState.Notice(usageText("已是最新版本 ${installed.versionName}", "OEA ${installed.versionName} is up to date."))
                }
            } catch (_: IOException) {
                if (!automatic) state = UpdateState.Notice(usageText("无法连接 GitHub，请检查网络后重试。", "Can’t reach GitHub. Check your connection and try again."))
            } catch (_: JSONException) {
                if (!automatic) state = UpdateState.Notice(usageText("更新清单格式无效。", "The update information is invalid."))
            } catch (_: IllegalArgumentException) {
                if (!automatic) state = UpdateState.Notice(usageText("更新清单校验失败。", "Couldn’t verify the update information."))
            }
        }
    }

    private fun InputStream.readBytesBounded(): ByteArray {
        val buffer = ByteArray(4097)
        var n = 0
        while (n < buffer.size) {
            val count = read(buffer, n, buffer.size - n)
            if (count < 0) return buffer.copyOf(n)
            n += count
        }
        throw IOException("Manifest too large")
    }

    fun fetch(release: AndroidRelease) {
        state = UpdateState.Downloading(null)
        job = viewModelScope.launch {
            try {
                val apk = withContext(Dispatchers.IO) { fetchAndVerify(release) }
                state = UpdateState.Verified(release, apk)
            } catch (_: IOException) {
                state = UpdateState.Notice(usageText("下载失败，请检查网络和可用存储空间后重试。", "Download failed. Check your connection and available storage, then try again."))
            } catch (_: IllegalArgumentException) {
                state = UpdateState.Notice(usageText("安装包校验失败。请确认当前应用使用 OEA 正式签名。", "Couldn’t verify the update. Check that your installed app is an official OEA release."))
            }
        }
    }

    @Suppress("DEPRECATION")
    private suspend fun fetchAndVerify(release: AndroidRelease): File {
        directory.mkdirs()
        val file = File.createTempFile("download-", ".apk", directory)
        try {
            val digest = MessageDigest.getInstance("SHA-256")
            download(release.url) { input, size ->
                require(size <= MAX_APK_BYTES)
                file.outputStream().buffered().use { output ->
                    val block = ByteArray(64 * 1024)
                    var written = 0L
                    var percent = -1
                    while (true) {
                        currentCoroutineContext().ensureActive()
                        val count = input.read(block)
                        if (count < 0) break
                        written += count
                        require(written <= MAX_APK_BYTES)
                        digest.update(block, 0, count)
                        output.write(block, 0, count)
                        if (size > 0 && (written * 100 / size).toInt() != percent) {
                            percent = (written * 100 / size).toInt().coerceAtMost(100)
                            withContext(Dispatchers.Main) { state = UpdateState.Downloading(percent) }
                        }
                    }
                    require(size < 0 || written == size)
                }
            }
            require(digest.digest().hex() == release.sha256)
            val candidate = requireNotNull(manager.getPackageArchiveInfo(file.path, PackageManager.GET_SIGNING_CERTIFICATES))
            fun signer(info: PackageInfo) = requireNotNull(info.signingInfo?.apkContentsSigners?.singleOrNull())
            require(candidate.packageName == installed.packageName && candidate.versionName == release.version &&
                candidate.longVersionCode == release.code && release.code > installed.longVersionCode &&
                signer(candidate) == signer(installed))
            val apk = File(directory, "oea-mobile.apk")
            if (!file.renameTo(apk)) throw IOException("Cannot stage update")
            return apk
        } finally {
            file.delete()
        }
    }

    fun dismiss() {
        job?.cancel()
        state = null
    }
}

@Composable
internal fun UpdateDialog(updates: AppUpdates) {
    val context = LocalContext.current
    val state = updates.state ?: return
    var problem by remember(state) { mutableStateOf<String?>(null) }
    fun install(update: UpdateState.Verified) {
        if (!update.apk.isFile) {
            problem = usageText("安装包已清理，请重新下载。", "The download was removed. Download the update again.")
            return
        }
        val uri = FileProvider.getUriForFile(context, "${context.packageName}.updates", update.apk)
        try {
            context.startActivity(Intent(Intent.ACTION_VIEW).apply {
                setDataAndType(uri, "application/vnd.android.package-archive")
                addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
            })
            updates.dismiss()
        } catch (_: ActivityNotFoundException) {
            problem = usageText("设备上没有可用的系统安装程序。", "No app installer is available on this device.")
        } catch (_: SecurityException) {
            problem = usageText("系统限制了此应用的安装权限。", "Android has blocked OEA from installing apps.")
        }
    }
    val permission = rememberLauncherForActivityResult(ActivityResultContracts.StartActivityForResult()) {
        val ready = updates.state as? UpdateState.Verified ?: return@rememberLauncherForActivityResult
        if (context.packageManager.canRequestPackageInstalls()) install(ready)
        else problem = usageText("请在系统设置中允许 OEA 安装应用。", "Allow OEA to install apps in Android settings.")
    }
    AlertDialog(onDismissRequest = updates::dismiss, title = {
        Text(when (state) {
            is UpdateState.Available -> usageText("发现新版本 ${state.release.version}", "OEA ${state.release.version} available")
            is UpdateState.Verified -> usageText("准备安装 ${state.release.version}", "Ready to install OEA ${state.release.version}")
            is UpdateState.Downloading -> usageText("正在下载更新", "Downloading update")
            else -> usageText("检查更新", "Check for updates")
        })
    }, text = {
        when (state) {
            UpdateState.Checking -> LinearProgressIndicator()
            is UpdateState.Downloading -> {
                val progress = state.percent
                if (progress == null) LinearProgressIndicator()
                else LinearProgressIndicator(progress = { progress / 100f })
            }
            is UpdateState.Available -> Text(usageText("从 GitHub 下载 OEA 安装包。下载完成后会校验版本、摘要和应用签名。", "OEA will download the update from GitHub and verify the version, file and signing certificate."))
            is UpdateState.Verified -> Text(problem ?: usageText("安装包已验证。请在 Android 系统安装界面确认更新。", "Update verified. Confirm the installation in Android."))
            is UpdateState.Notice -> Text(state.text)
        }
    }, confirmButton = {
        when (state) {
            is UpdateState.Available -> TextButton(onClick = { updates.fetch(state.release) }) { Text(usageText("下载更新", "Download update")) }
            is UpdateState.Verified -> TextButton(onClick = {
                if (context.packageManager.canRequestPackageInstalls()) install(state)
                else try {
                    permission.launch(Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                        "package:${context.packageName}".toUri()))
                } catch (_: ActivityNotFoundException) {
                    problem = usageText("请在系统设置中为 OEA 开启安装权限。", "Allow OEA to install apps in Android settings.")
                }
            }) { Text(usageText("安装更新", "Install update")) }
            else -> TextButton(onClick = updates::dismiss) { Text(if (state is UpdateState.Notice) usageText("知道了", "OK") else usageText("取消", "Cancel")) }
        }
    }, dismissButton = {
        if (state is UpdateState.Available || state is UpdateState.Verified) {
            TextButton(onClick = updates::dismiss) { Text(usageText("稍后", "Later")) }
        }
    })
}
