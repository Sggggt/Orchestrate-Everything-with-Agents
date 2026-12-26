package org.oea.mobile

import android.Manifest
import android.content.ClipboardManager
import android.content.pm.PackageManager
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.activity.viewModels
import androidx.compose.foundation.Image
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.ArrowForward
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import computer.iroh.IrohAndroid
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

class MainActivity : ComponentActivity() {
    private val model by viewModels<ChatModel>()
    private val updates by viewModels<AppUpdates>()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        IrohAndroid.installAndroidContext(applicationContext)
        enableEdgeToEdge()
        setContent {
            val state = model.screen
            val colors = if (isSystemInDarkTheme()) darkColorScheme(
                primary = Color(0xFFB7C5FF), background = Color(0xFF10131A), surface = Color(0xFF1A1F29),
                onPrimary = Color(0xFF10285A), onSurface = Color(0xFFECEFF8),
                onSurfaceVariant = Color(0xFFA8B3C7), outlineVariant = Color(0xFF333D50),
                tertiary = Color(0xFF6DDCC2),
                primaryContainer = Color(0xFF213F86), onPrimaryContainer = Color(0xFFE7EEFF)
            ) else lightColorScheme(
                primary = Color(0xFF2858D9), background = Color(0xFFF4F6FB), surface = Color.White,
                tertiary = Color(0xFF00755F),
                primaryContainer = Color(0xFFE4EBFF), onPrimaryContainer = Color(0xFF17377B),
                onSurface = Color(0xFF151F37), onSurfaceVariant = Color(0xFF56617A),
                outline = Color(0xFF8590A6), outlineVariant = Color(0xFFD7DEEC)
            )
            MaterialTheme(colorScheme = colors) {
                UpdateDialog(updates)
                Surface(color = colors.background, modifier = Modifier.fillMaxSize()) {
                    Box(Modifier.safeDrawingPadding().imePadding(), contentAlignment = Alignment.TopCenter) {
                        when {
                            state.phase == Phase.Restoring -> CircularProgressIndicator(Modifier.align(Alignment.Center))
                            state.host.isEmpty() -> Pairing(state, model) { updates.check() }
                            else -> Workbench(state, model) { updates.check() }
                        }
                    }
                }
            }
        }
    }

    override fun onStart() { super.onStart(); model.resume(); updates.check(automatic = true) }
    override fun onStop() { model.background(); super.onStop() }
}

@Composable
private fun Brand() {
    Row(verticalAlignment = Alignment.CenterVertically) {
        Image(painterResource(R.drawable.mark), null, Modifier.size(34.dp))
        Spacer(Modifier.width(8.dp))
        Text("OEA", fontSize = 23.sp, fontWeight = FontWeight.Bold)
    }
}

@Composable
private fun Pairing(screen: Screen, model: ChatModel, checkUpdate: () -> Unit) {
    var invitation by remember { mutableStateOf<Invitation?>(null) }
    var save by remember { mutableStateOf(true) }
    var scanning by remember { mutableStateOf(false) }
    var parsing by remember { mutableStateOf(false) }
    var issue by remember { mutableStateOf<String?>(null) }
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val busy = screen.phase == Phase.Connecting || screen.phase == Phase.Reconnecting
    val permission = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) {
        scanning = it
        if (!it) issue = "未授权相机，仍可粘贴配对信息"
    }
    fun fill(invite: Invitation?) {
        invitation = invite
        issue = if (invite == null) "请从电脑端复制完整的手机邀请" else null
        model.errorMessage(null)
    }
    if (scanning) {
        BackHandler { scanning = false }
        Scanner(onResult = { fill(it); scanning = false }, onClose = { scanning = false; issue = it })
        return
    }
    Column(Modifier.widthIn(max = 520.dp).fillMaxWidth().verticalScroll(rememberScrollState()).padding(22.dp)) {
        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
            Brand()
            Spacer(Modifier.weight(1f))
            TextButton(onClick = checkUpdate) { Text("检查更新") }
        }
        Spacer(Modifier.height(24.dp))
        ComputerList(model, !busy && !parsing)
        Spacer(Modifier.height(16.dp))
        Text("连接电脑", fontSize = 30.sp, fontWeight = FontWeight.Bold)
        Spacer(Modifier.height(18.dp))
        Surface(shape = RoundedCornerShape(24.dp), color = MaterialTheme.colorScheme.surface) {
            Column(Modifier.fillMaxWidth().padding(18.dp), verticalArrangement = Arrangement.spacedBy(14.dp)) {
                Text(if (busy) "请在电脑上核对并同意连接。" else "在电脑端打开「已连接设备 → 添加设备 → 添加手机」，扫描二维码，或粘贴完整的配对信息。",
                    color = MaterialTheme.colorScheme.onSurfaceVariant, lineHeight = 24.sp)
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    FilledTonalButton(onClick = {
                        if (context.checkSelfPermission(Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED)
                            scanning = true
                        else permission.launch(Manifest.permission.CAMERA)
                    }, modifier = Modifier.weight(1f), enabled = !busy && !parsing, shape = RoundedCornerShape(12.dp),
                        colors = ButtonDefaults.filledTonalButtonColors(containerColor = MaterialTheme.colorScheme.primaryContainer,
                            contentColor = MaterialTheme.colorScheme.onPrimaryContainer)) {
                        Icon(painterResource(R.drawable.scan), null, Modifier.size(19.dp))
                        Text("  扫码配对", fontWeight = FontWeight.SemiBold)
                    }
                    OutlinedButton(onClick = {
                        val clipboard = context.getSystemService(ClipboardManager::class.java)
                        val text = clipboard.primaryClip?.getItemAt(0)?.text?.toString().orEmpty()
                        scope.launch {
                            parsing = true
                            fill(withContext(Dispatchers.Default) { Invitation.parse(text) })
                            parsing = false
                        }
                    }, modifier = Modifier.weight(1f), enabled = !busy && !parsing,
                        shape = RoundedCornerShape(12.dp), contentPadding = PaddingValues(horizontal = 8.dp)) {
                        Text("粘贴配对信息")
                    }
                }
                invitation?.let { invite ->
                    Text("请核对电脑端的六位数字 · ${invite.host.display}",
                        color = MaterialTheme.colorScheme.onSurfaceVariant, fontSize = 14.sp)
                    Text(invite.code, modifier = Modifier.fillMaxWidth(), textAlign = TextAlign.Center,
                        style = MaterialTheme.typography.headlineMedium, letterSpacing = 7.sp, fontWeight = FontWeight.Medium)
                }
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text("记住此电脑", Modifier.weight(1f), fontWeight = FontWeight.Medium)
                    Switch(checked = save, onCheckedChange = { save = it }, enabled = !busy)
                }
                (issue ?: screen.error)?.let { Text(it, color = MaterialTheme.colorScheme.error, fontSize = 14.sp) }
                Button(onClick = {
                    if (busy) model.disconnect() else invitation?.let {
                        model.connect(it, save)
                        invitation = null
                    }
                }, enabled = busy || (!parsing && invitation != null),
                    modifier = Modifier.fillMaxWidth().height(52.dp), shape = RoundedCornerShape(14.dp)) {
                    if (busy) {
                        CircularProgressIndicator(Modifier.size(18.dp), color = LocalContentColor.current, strokeWidth = 2.dp)
                        Text("  正在连接 · 取消")
                    } else {
                        Text("加密连接  ", fontSize = 16.sp, fontWeight = FontWeight.SemiBold)
                        Icon(Icons.AutoMirrored.Rounded.ArrowForward, null, Modifier.size(20.dp))
                    }
                }
            }
        }
    }
}
