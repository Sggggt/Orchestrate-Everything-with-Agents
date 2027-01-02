package org.oea.mobile

import android.Manifest
import android.content.ClipboardManager
import android.content.pm.PackageManager
import android.content.res.Configuration
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.activity.viewModels
import androidx.compose.foundation.Image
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
            WorkbenchTheme {
                UpdateDialog(updates)
                Surface(color = palette.background, modifier = Modifier.fillMaxSize()) {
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

    override fun onConfigurationChanged(newConfig: Configuration) {
        super.onConfigurationChanged(newConfig)
        AppLanguage.load(this)
    }

    override fun onStart() {
        super.onStart()
        AppLanguage.load(this)
        model.resume()
        updates.check(automatic = true)
    }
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
        if (!it) issue = usageText("未授权相机，仍可粘贴邀请", "Camera access is off. You can still paste an invitation.")
    }
    fun fill(invite: Invitation?) {
        invitation = invite
        issue = if (invite == null) usageText("请从电脑复制完整邀请", "Copy the full invitation from the computer.") else null
        model.errorMessage(null)
    }
    if (scanning) {
        BackHandler { scanning = false }
        Scanner(onResult = { fill(it); scanning = false }, onClose = { scanning = false; issue = it })
        return
    }
    Column(Modifier.widthIn(max = 520.dp).fillMaxWidth().verticalScroll(rememberScrollState()).padding(22.dp), verticalArrangement = Arrangement.spacedBy(16.dp)) {
        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
            Brand()
            Spacer(Modifier.weight(1f))
            LanguagePicker(compact = true)
            TextButton(onClick = checkUpdate, contentPadding = PaddingValues(horizontal = 6.dp)) {
                Text(usageText("检查更新", "Check for updates"))
            }
        }
        ComputerList(model, !busy && !parsing)
        Text(if (model.computers.isEmpty()) usageText("连接电脑", "Connect a computer") else usageText("连接新电脑", "Connect another computer"), fontSize = 26.sp, fontWeight = FontWeight.SemiBold)
        Spacer(Modifier.height(18.dp))
        Surface(shape = cardShape, color = palette.surface, border = androidx.compose.foundation.BorderStroke(1.dp, palette.outlineVariant)) {
            Column(Modifier.fillMaxWidth().padding(18.dp), verticalArrangement = Arrangement.spacedBy(14.dp)) {
                Text(if (busy) usageText("请在电脑上确认连接。", "Approve the connection on your computer.") else usageText("在电脑上打开「已连接设备」，选择「添加手机」。", "On your computer, open Connected devices and choose Add phone."),
                    color = MaterialTheme.colorScheme.onSurfaceVariant, lineHeight = 24.sp)
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    FilledTonalButton(onClick = {
                        if (context.checkSelfPermission(Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED)
                            scanning = true
                        else permission.launch(Manifest.permission.CAMERA)
                    }, modifier = Modifier.weight(1f), enabled = !busy && !parsing, shape = RoundedCornerShape(12.dp),
                        contentPadding = PaddingValues(horizontal = 8.dp),
                        colors = ButtonDefaults.filledTonalButtonColors(containerColor = MaterialTheme.colorScheme.primaryContainer,
                            contentColor = MaterialTheme.colorScheme.onPrimaryContainer)) {
                        Icon(painterResource(R.drawable.scan), null, Modifier.size(19.dp))
                        Text(usageText("  扫码", "  Scan"), fontWeight = FontWeight.SemiBold)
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
                        Text(usageText("粘贴邀请", "Paste invite"))
                    }
                }
                invitation?.let { invite ->
                    Text(usageText("核对配对码 · ${invite.host.display}", "Check the code · ${invite.host.display}"),
                        color = MaterialTheme.colorScheme.onSurfaceVariant, fontSize = 14.sp)
                    Text(invite.code, modifier = Modifier.fillMaxWidth(), textAlign = TextAlign.Center,
                        style = MaterialTheme.typography.headlineMedium, letterSpacing = 7.sp, fontWeight = FontWeight.Medium)
                }
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text(usageText("记住此电脑", "Remember this computer"), Modifier.weight(1f), fontWeight = FontWeight.Medium)
                    Switch(checked = save, onCheckedChange = { save = it }, enabled = !busy)
                }
                (issue ?: screen.error)?.let { Text(hostHint(it), color = MaterialTheme.colorScheme.error, fontSize = 14.sp) }
                if (busy || invitation != null) Button(onClick = {
                    if (busy) model.disconnect() else invitation?.let {
                        model.connect(it, save)
                        invitation = null
                    }
                }, enabled = busy || (!parsing && invitation != null),
                    modifier = Modifier.fillMaxWidth().height(52.dp), shape = RoundedCornerShape(14.dp)) {
                    if (busy) {
                        CircularProgressIndicator(Modifier.size(18.dp), color = LocalContentColor.current, strokeWidth = 2.dp)
                        Text(usageText("  正在连接 · 取消", "  Connecting · Cancel"))
                    } else {
                        Text(usageText("连接  ", "Connect  "), fontSize = 16.sp, fontWeight = FontWeight.SemiBold)
                        Icon(Icons.AutoMirrored.Rounded.ArrowForward, null, Modifier.size(20.dp))
                    }
                }
            }
        }
    }
}
