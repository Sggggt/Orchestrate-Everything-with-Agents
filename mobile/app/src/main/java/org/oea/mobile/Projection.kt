package org.oea.mobile

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import org.json.JSONArray
import org.json.JSONObject

internal fun JSONArray?.objects() = if (this == null) emptyList() else List(length()) { getJSONObject(it) }

private fun JSONArray.values() = (0 until length()).map { getString(it) }.toSet()
internal fun JSONObject.sharedCapabilities() = (optJSONArray("shared_capabilities") ?: optJSONArray("capabilities"))?.values().orEmpty()

internal class Projection(row: JSONObject) {
    val id = row.string("id")
    val computer = row.getString("peer_id")
    val host = titleForUi(row.string("display_name"), usageText("运行电脑", "Host computer"))
    val provider = row.getString("provider_id")
    val name = titleForUi(row.string("tool_name").ifBlank { row.string("name") }, usageText("其他 Agent", "Other agents"))
    val available = row.optInt("workspace_protocol") == 1 && row.optBoolean("available")
    val signedOut = row.string("state") == "signed_out"
    val reason = row.string("reason")
    val created = row.optLong("created_at")
    val workspace = row.optJSONObject("workspace")
    val allowSettings = row.optBoolean("allow_settings")
    val disabled = row.optJSONArray("disabled")?.values().orEmpty()
    val capabilities = row.optJSONArray("capabilities")?.values().orEmpty() - disabled
    val sharedCapabilities = row.sharedCapabilities()

    fun permits(catalog: JSONObject, key: String) = key !in disabled && catalog.optBoolean(key)
}

internal fun providerAccessError(code: String) = when (code) {
    "PROVIDER_LOGIN" -> usageText("请先在运行电脑上登录该程序。", "Sign in to the app on the host computer first.")
    "LOGIN_CHANGED" -> usageText("运行电脑上的登录已更换，请核对原账号。", "The host login changed. Check the original account.")
    "PROVIDER_CONFIG" -> usageText("请先在运行电脑上核对程序的模型设置。", "Check the app’s model settings on the host computer.")
    "PROVIDER_CHANGED" -> usageText("运行电脑上的程序版本或设置已变化。", "The host app version or settings changed.")
    else -> null
}

internal fun projectionReason(reason: String) = when (reason) {
    "upgrade_required" -> usageText("请先更新运行电脑上的程序", "Update the app on the host computer")
    "offline" -> usageText("运行电脑离线，只能查看历史", "Host offline. History only")
    "signed_out" -> usageText("会话已登出", "Signed out")
    "missing" -> usageText("程序不可用或已停止共享", "App unavailable or no longer shared")
    else -> usageText("程序暂不支持跨机工作", "This app does not support working across computers")
}

internal fun computers(runner: String, work: String) = usageText("运行于 $runner · 工作于 $work", "Runs on $runner · Works on $work")

@Composable
internal fun ProjectWorkspace(panel: Panel.Workspace, model: ChatModel, enabled: Boolean) {
    val selected = panel.tool.workspace
    val create = selected == null
    val tool = if (create) model.remoteTools.find {
        it.computer == panel.tool.computer && it.provider == panel.tool.provider
    } else panel.tool
    if (tool == null || create && !tool.available) {
        Text(projectionReason(tool?.reason ?: "missing"))
        return
    }
    val catalog = model.screen.workspace
    if (catalog == null) {
        if (model.screen.error == null) LinearProgressIndicator(Modifier.fillMaxWidth())
        return
    }
    val choices = remember(panel) { mutableStateMapOf<String, Boolean>() }
    val extensions = remember(panel) { mutableStateMapOf<String, Set<String>>() }
    val required = remember(panel) {
        val saved = selected?.optJSONArray("required")
        mutableStateMapOf<String, Boolean>().apply {
            if (saved != null) for (i in 0 until saved.length()) put(saved.getString(i), true)
        }
    }
    val hasFolder = catalog.optBoolean("has_folder", true)
    Column(Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        val scope = if ("children" in tool.disabled) usageText(" · 仅主会话", " · Main conversation only") else ""
        Text(computers(tool.host, model.screen.host) + scope, fontWeight = titleWeight)
        if (create && !hasFolder) {
            Text(usageText("请先在工作电脑上选择项目文件夹。", "Choose a project folder on the work computer first."))
            return@Column
        }
        if (create) Text(usageText("对话和任务所需的文件片段、工具结果会发送给 ${tool.host} 上的程序及所选模型服务。",
            "Messages, relevant file excerpts and tool results go to the app on ${tool.host} and the selected model service."))
        val permissions = listOf("write" to usageText("写入项目文件", "Write project files"),
            "commands" to usageText("执行命令", "Run commands"), "network" to usageText("联网", "Network access"))
        for ((key, title) in permissions) {
            val allowed = create && tool.permits(catalog, key)
            val value = selected?.optBoolean(key) ?: (allowed && choices[key] == true)
            AccessRow(title, value, enabled && allowed) {
                choices[key] = !value
                if (key == "network" && value) {
                    extensions.remove("mcp_servers")?.forEach { required.remove(it) }
                }
            }
        }
        val groups = listOf("plugins" to usageText("插件", "Plugins"), "mcp_servers" to usageText("MCP 服务", "MCP servers"),
            "skills" to "Skills")
        for ((key, title) in groups) {
            val entries = catalog.optJSONArray(key).objects().associate { it.getString("id") to it.string("name") }
            val saved = selected?.optJSONArray(key)?.let { list -> List(list.length()) { list.getString(it) } }
            val ids = saved ?: entries.keys
            if (ids.isEmpty()) continue
            HorizontalDivider()
            Text(title, fontWeight = titleWeight, fontSize = 16.sp)
            val active = key != "mcp_servers" || tool.permits(catalog, "network") && choices["network"] == true
            if (!active && create) Text(usageText("需允许联网", "Network access required"), color = palette.onSurfaceVariant)
            val current = extensions[key].orEmpty()
            for (id in ids) {
                val name = entries[id]?.let { titleForUi(it, title) } ?: usageText("已不可用", "No longer available")
                Row(verticalAlignment = Alignment.CenterVertically) {
                    if (create) Box(Modifier.weight(1f)) {
                        AccessRow(name, active && id in current, enabled && active) {
                            if (id in current) required.remove(id)
                            extensions[key] = if (id in current) current - id else current + id
                        }
                    } else Text(name, Modifier.weight(1f))
                    if (create && active && id in current) {
                        FilterChip(required[id] == true, { required[id] = required[id] != true },
                            label = { Text(usageText("必需", "Required")) }, enabled = enabled)
                    } else if (!create && required[id] == true) Text(usageText("必需", "Required"))
                }
            }
        }
        if (create) Button(onClick = {
            val options = JSONObject()
            val mandatory = mutableSetOf<String>()
            for ((key, _) in permissions) options.put(key, tool.permits(catalog, key) && choices[key] == true)
            for ((key, _) in groups) {
                if (key == "mcp_servers" && !options.getBoolean("network")) continue
                val ids = extensions[key].orEmpty()
                options.put(key, JSONArray(ids))
                mandatory += ids.filter { required[it] == true }
            }
            options.put("required", JSONArray(mandatory))
            model.startProjection(tool, options)
        }, enabled = enabled, modifier = Modifier.fillMaxWidth().height(50.dp)) {
            Text(usageText("新建对话", "Start conversation"))
        }
    }
}

@Composable
private fun AccessRow(name: String, selected: Boolean, enabled: Boolean, change: () -> Unit) {
    Row(Modifier.fillMaxWidth().heightIn(min = 48.dp).clickable(enabled = enabled, onClick = change),
        verticalAlignment = Alignment.CenterVertically) {
        Text(name, Modifier.weight(1f), color = if (enabled) palette.onSurface else palette.onSurfaceVariant)
        Checkbox(selected, onCheckedChange = null, enabled = enabled)
    }
}

@Composable
internal fun ProjectionOptions(model: ChatModel, enabled: Boolean) {
    val view = model.screen.options
    if (view == null) {
        if (model.screen.error == null) LinearProgressIndicator(Modifier.fillMaxWidth())
        return
    }
    val allowed = model.screen.projection?.allowSettings == true
    val changes = remember(view) { mutableStateMapOf<String, String>() }
    val options = view.optJSONArray("options").objects()
    Column(Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        if (!allowed) Text(usageText("运行设备未开放设置", "Settings locked by the host"))
        else if (options.isEmpty()) Text(usageText("当前会话没有可用设置", "No settings available for this conversation"))
        for (field in options) {
            val id = field.getString("id")
            val title = when (id) {
                "model" -> usageText("模型", "Model")
                "effort" -> usageText("推理强度", "Reasoning effort")
                "permission" -> usageText("会话权限", "Permissions")
                "approval" -> usageText("审核方式", "Approval")
                "window" -> usageText("上下文窗口", "Context window")
                else -> field.string("name")
            }
            val choices = field.optJSONArray("choices").objects().associate { it.getString("id") to it.string("name") }
            val effective = choices[field.string("value")] ?: field.string("value")
            val inherited = field.optBoolean("inherited")
            val initial = if (inherited) "" else field.string("value")
            val follow = if (inherited && effective.isNotBlank()) usageText("跟随原程序（$effective）", "App default ($effective)")
                else usageText("跟随原程序", "Use app default")
            val labels = mapOf("" to follow) + choices
            val editable = field.optBoolean("editable") && choices.isNotEmpty()
            val effect = when {
                !editable -> usageText("只读", "Read-only")
                field.string("effect") == "next_turn" -> usageText("下次发送时生效", "Next turn")
                field.string("effect") == "restart" -> usageText("重启会话后生效", "On restart")
                else -> usageText("立即生效", "Immediately")
            }
            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                Text(title, Modifier.weight(1f), fontWeight = titleWeight)
                if (allowed) Text(effect, color = palette.onSurfaceVariant)
            }
            Box {
                var menu by remember(view, id) { mutableStateOf(false) }
                OutlinedButton(onClick = { menu = true }, enabled = enabled && allowed && editable, modifier = Modifier.fillMaxWidth()) {
                    Text(labels[changes[id] ?: initial] ?: effective)
                }
                DropdownMenu(menu, { menu = false }, containerColor = palette.surface) {
                    for ((key, name) in labels) DropdownMenuItem(text = { Text(name) }, onClick = {
                        if (key == initial) changes.remove(id) else changes[id] = key
                        menu = false
                    })
                }
            }
        }
        if (allowed && options.isNotEmpty()) Button(onClick = {
            val values = JSONObject()
            for ((id, value) in changes) values.put(id, if (value.isEmpty()) JSONObject.NULL else value)
            model.configureProjection(values, view.getLong("revision"))
        }, enabled = enabled && changes.isNotEmpty(), modifier = Modifier.fillMaxWidth()) {
            Text(usageText("保存", "Save"))
        }
    }
}
