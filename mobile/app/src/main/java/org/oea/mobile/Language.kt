package org.oea.mobile

import android.app.LocaleManager
import android.content.Context
import android.content.res.Configuration
import android.os.Build
import android.os.LocaleList
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.selectableGroup
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalResources
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.unit.dp
import java.util.Locale

// The app language belongs to the phone, independently of the active computer or account.
internal object AppLanguage {
    private const val KEY = "language"
    var selected by mutableStateOf("")
        private set
    var locale by mutableStateOf(Locale.getDefault())
        private set

    fun load(context: Context) {
        if (Build.VERSION.SDK_INT >= 33) {
            val manager = context.getSystemService(LocaleManager::class.java)
            update(manager.applicationLocales[0], manager.systemLocales[0])
        } else {
            val tag = context.getSharedPreferences("appearance", Context.MODE_PRIVATE).getString(KEY, "").orEmpty()
            update(LocaleList.forLanguageTags(tag)[0], context.resources.configuration.locales[0])
        }
    }

    fun choose(context: Context, tag: String) {
        if (tag == selected) return
        if (Build.VERSION.SDK_INT >= 33) {
            context.getSystemService(LocaleManager::class.java).applicationLocales = LocaleList.forLanguageTags(tag)
        } else {
            context.getSharedPreferences("appearance", Context.MODE_PRIVATE).edit().putString(KEY, tag).apply()
        }
        load(context)
    }

    private fun update(preference: Locale?, system: Locale) {
        selected = when (preference?.language) {
            "zh" -> "zh-Hans"
            "en" -> "en"
            else -> ""
        }
        val requested = preference ?: system
        locale = when (requested.language) {
            "zh" -> Locale.SIMPLIFIED_CHINESE
            "en" -> requested
            else -> Locale.ENGLISH
        }
    }
}

internal fun usageText(zh: String, en: String) = if (AppLanguage.locale.language == "zh") zh else en

// Translate only known interface text sent by the host. Leave provider and user content intact.
internal fun hostHint(text: String): String {
    if (text == CONNECTION_ERROR) return usageText("无法连接电脑，请检查两端网络及电脑端直连状态", text)
    if (AppLanguage.locale.language == "zh") return text
    return when (text) {
        "项目未授权给当前手机。" -> "This phone doesn’t have access to the project."
        "项目已更换。" -> "The project has changed."
        "手机连接已撤销。" -> "The computer revoked this phone’s access."
        "会话已删除。" -> "This session was deleted."
        "归档会话仅供查看。" -> "Archived sessions are read-only."
        "此会话没有公共群聊。" -> "This session has no group chat."
        "对话不属于当前会话或已移除。" -> "The chat was removed or belongs to a different session."
        "手机端不支持此操作。" -> "This action isn’t available on the phone."
        "操作参数无效，请检查输入。" -> "Check your input and try again."
        "请输入消息正文。" -> "Enter a message."
        "图片分块已过期，请重新选择图片。" -> "The upload expired. Select the image again."
        "图片分块格式无效。" -> "Invalid image data."
        "单张图片不能超过 5 MiB。" -> "Each image must be 5 MiB or less."
        "同一请求的参数已改变。" -> "The original request has changed."
        "任务未完成。" -> "Task incomplete."
        "任务不属于当前对话。" -> "This task belongs to another chat."
        "当前任务没有向你提出此问题。" -> "This question isn’t addressed to you."
        "引用的消息不在当前群聊中，已保留正文。" -> "The quote is outside this group. Your message was kept."
        "通知已送达，未能启动任务。" -> "Notification delivered, but the task couldn’t start."
        "实例当前不可用，通知未送达。" -> "The instance is unavailable. Notification not delivered."
        "Manager当前不可用，通知未送达。" -> "The manager is unavailable. Notification not delivered."
        "外部成员当前不可用，通知未送达。" -> "The external member is unavailable. Notification not delivered."
        else -> text
    }
}

// Use the same locale for Android resources and Compose labels on Android 10–12 too.
@Composable
internal fun LanguageResources(content: @Composable () -> Unit) {
    val context = LocalContext.current
    val locale = AppLanguage.locale
    val resources = remember(LocalConfiguration.current, locale) {
        context.createConfigurationContext(Configuration().apply { setLocale(locale) }).resources
    }
    CompositionLocalProvider(LocalResources provides resources, content = content)
}

@Composable
internal fun LanguagePicker(compact: Boolean = false) {
    val context = LocalContext.current
    var open by remember { mutableStateOf(false) }
    val title = usageText("语言", "Language")
    val choices = mapOf("" to usageText("跟随系统", "System default"), "zh-Hans" to "简体中文", "en" to "English")
    if (compact) {
        IconButton(onClick = { open = true }) { Icon(painterResource(R.drawable.language), title) }
    } else {
        Shortcut(R.drawable.language, title, detail = choices[AppLanguage.selected].orEmpty()) { open = true }
    }
    if (open) AlertDialog(onDismissRequest = { open = false }, title = { Text(title) }, text = {
        Column(Modifier.selectableGroup()) {
            for ((tag, name) in choices) {
                val checked = tag == AppLanguage.selected
                Row(Modifier.fillMaxWidth().heightIn(min = 48.dp).selectable(checked, role = Role.RadioButton) {
                    open = false
                    AppLanguage.choose(context, tag)
                }, verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                    RadioButton(selected = checked, onClick = null)
                    Text(name, style = MaterialTheme.typography.bodyLarge)
                }
            }
        }
    }, confirmButton = { TextButton(onClick = { open = false }) { Text(usageText("取消", "Cancel")) } })
}
