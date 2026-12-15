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
import androidx.compose.foundation.text.KeyboardOptions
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
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

class MainActivity : ComponentActivity() {
    private val model by viewModels<ChatModel>()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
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
                Surface(color = colors.background, modifier = Modifier.fillMaxSize()) {
                    Box(Modifier.safeDrawingPadding().imePadding(), contentAlignment = Alignment.TopCenter) {
                        when {
                            state.phase == Phase.Restoring -> CircularProgressIndicator(Modifier.align(Alignment.Center))
                            state.host.isEmpty() -> Pairing(state, model)
                            else -> Workbench(state, model)
                        }
                    }
                }
            }
        }
    }

    override fun onStart() { super.onStart(); model.resume() }
    override fun onStop() { model.pause(); super.onStop() }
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
private fun Pairing(screen: Screen, model: ChatModel) {
    var ip by androidx.compose.runtime.saveable.rememberSaveable { mutableStateOf("") }
    var port by androidx.compose.runtime.saveable.rememberSaveable { mutableStateOf("8892") }
    var code by remember { mutableStateOf("") }
    var save by remember { mutableStateOf(true) }
    var scanning by remember { mutableStateOf(false) }
    var issue by remember { mutableStateOf<String?>(null) }
    val context = LocalContext.current
    val busy = screen.phase == Phase.Connecting
    val permission = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) {
        scanning = it
        if (!it) issue = "未授权相机，仍可手动连接"
    }
    fun fill(invite: Invitation) {
        ip = invite.ip
        port = invite.port.toString()
        code = invite.code
        issue = null
    }
    if (scanning) {
        BackHandler { scanning = false }
        Scanner(onResult = { fill(it); scanning = false }, onClose = { scanning = false; issue = it })
        return
    }
    Column(Modifier.widthIn(max = 520.dp).fillMaxWidth().verticalScroll(rememberScrollState()).padding(22.dp)) {
        Brand()
        Spacer(Modifier.height(24.dp))
        Text("连接电脑", fontSize = 30.sp, fontWeight = FontWeight.Bold)
        Spacer(Modifier.height(18.dp))
        Surface(shape = RoundedCornerShape(24.dp), color = MaterialTheme.colorScheme.surface) {
            Column(Modifier.fillMaxWidth().padding(18.dp), verticalArrangement = Arrangement.spacedBy(14.dp)) {
                FilledTonalButton(onClick = {
                    if (context.checkSelfPermission(Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED)
                        scanning = true
                    else permission.launch(Manifest.permission.CAMERA)
                }, enabled = !busy, modifier = Modifier.fillMaxWidth().height(50.dp), shape = RoundedCornerShape(14.dp),
                    colors = ButtonDefaults.filledTonalButtonColors(containerColor = MaterialTheme.colorScheme.primaryContainer,
                        contentColor = MaterialTheme.colorScheme.onPrimaryContainer)) {
                    Icon(painterResource(R.drawable.scan), null, Modifier.size(21.dp))
                    Text("  扫描配对码", fontWeight = FontWeight.SemiBold)
                }
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text("手动输入", fontWeight = FontWeight.Medium)
                    HorizontalDivider(Modifier.weight(1f))
                    TextButton(onClick = {
                        val clipboard = context.getSystemService(ClipboardManager::class.java)
                        val text = clipboard.primaryClip?.getItemAt(0)?.text?.toString().orEmpty()
                        val invitation = Invitation.parse(text)
                        if (invitation != null) fill(invitation) else issue = "剪贴板中没有有效的 OEA 连接信息"
                    }, enabled = !busy) { Text("粘贴连接信息") }
                }
                OutlinedTextField(ip, { ip = it.take(45) }, enabled = !busy, singleLine = true,
                    label = { Text("服务端 IP 地址") }, placeholder = { Text("IPv4 或 IPv6") },
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Ascii),
                    shape = RoundedCornerShape(12.dp), modifier = Modifier.fillMaxWidth())
                OutlinedTextField(port, { port = it.filter(Char::isDigit).take(5) }, enabled = !busy, singleLine = true,
                    label = { Text("端口") }, keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
                    shape = RoundedCornerShape(12.dp), modifier = Modifier.fillMaxWidth())
                OutlinedTextField(code, { value ->
                    Invitation.parse(value)?.let { fill(it) } ?: run { code = value.filterNot(Char::isWhitespace).take(57) }
                }, enabled = !busy, singleLine = true, label = { Text("一次性配对码") },
                    visualTransformation = PasswordVisualTransformation(),
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password),
                    shape = RoundedCornerShape(12.dp), modifier = Modifier.fillMaxWidth())
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text("记住此电脑", Modifier.weight(1f), fontWeight = FontWeight.Medium)
                    Switch(checked = save, onCheckedChange = { save = it }, enabled = !busy)
                }
                (issue ?: screen.error)?.let { Text(it, color = MaterialTheme.colorScheme.error, fontSize = 14.sp) }
                Button(onClick = {
                    if (busy) model.disconnect() else { issue = null; model.connect(ip, port, code, save) }
                }, modifier = Modifier.fillMaxWidth().height(52.dp), shape = RoundedCornerShape(14.dp)) {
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
