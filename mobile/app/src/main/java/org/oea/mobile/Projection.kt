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
    val controller = row.string("handoff").takeIf { it.isNotBlank() }
    val allowSettings = row.optBoolean("allow_settings")
    val disabled = row.optJSONArray("disabled")?.values().orEmpty()
    val capabilities = row.optJSONArray("capabilities")?.values().orEmpty() - disabled
    val sharedCapabilities = row.sharedCapabilities()

    fun permits(catalog: JSONObject, key: String) = key !in disabled && catalog.optBoolean(key)
}

internal fun providerAccessError(code: String, existing: Boolean) = when (code) {
    "PROVIDER_LOGIN" -> usageText("请先在运行电脑上登录该程序。", "Sign in to the app on the host computer first.")
    "LOGIN_CHANGED" -> usageText("运行电脑上的登录已更换，请核对原账号。", "The host login changed. Check the original account.")
    "PROVIDER_CONFIG" -> usageText("请先在运行电脑上核对程序的模型设置。", "Check the app’s model settings on the host computer.")
    "PROVIDER_CHANGED" -> if (existing) projectionReason("incompatible")
        else usageText("运行电脑上的程序版本或设置已变化。", "The host app version or settings changed.")
    "PROVIDER_UNSUPPORTED" -> if (existing) projectionReason("incompatible") else null
    else -> null
}

internal fun projectionReason(reason: String) = when (reason) {
    "incompatible" -> usageText("在运行电脑上恢复原客户端和插件版本，或查看已同步的历史后新建对话。",
        "Restore the original client and plugin versions on the host computer, or review the synced history and start a new chat.")
    "upgrade_required" -> usageText("请先更新运行电脑上的程序", "Update the app on the host computer")
    "offline" -> usageText("运行电脑离线，只能查看历史", "Host offline. History only")
    "signed_out" -> usageText("会话已登出", "Signed out")
    "missing" -> usageText("程序不可用或已停止共享", "App unavailable or no longer shared")
    else -> usageText("程序暂不支持跨机工作", "This app does not support working across computers")
}

internal fun computers(runner: String, work: String) = usageText("运行于 $runner · 工作于 $work", "Runs on $runner · Works on $work")

@Composable
internal fun ProjectWorkspace(panel: Panel.Workspace, model: ChatModel, enabled: Boolean) {
    val create = panel.tool.workspace == null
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
    val selected = catalog.optJSONObject("workspace") ?: panel.tool.workspace
    val revision = catalog.string("workspace_revision")
    val editable = create || revision.isNotEmpty() && !model.screen.route.archived
    val choices = remember(panel) { mutableStateMapOf<String, Boolean>() }
    val extensions = remember(panel, catalog) {
        mutableStateMapOf<String, Set<String>>().apply {
            for (key in listOf("plugins", "skills", "mcp_servers")) {
                val current = selected?.optJSONArray(key)?.values().orEmpty()
                val stale = catalog.optJSONObject("stale")?.optJSONArray(key)?.values().orEmpty()
                val available = catalog.optJSONArray(key).objects().map { it.getString("id") }
                put(key, current.intersect(available.toSet()) - stale)
            }
        }
    }
    val required = remember(panel, catalog) {
        val saved = selected?.optJSONArray("required")
        mutableStateMapOf<String, Boolean>().apply {
            saved?.values()?.forEach { put(it, true) }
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
                    val offline = catalog.optJSONArray("plugins").objects().filter { it.optBoolean("requires_network") }
                    offline.forEach { required.remove(it.getString("id")) }
                    extensions["plugins"] = extensions["plugins"].orEmpty() - offline.map { it.getString("id") }.toSet()
                }
            }
        }
        val groups = listOf("plugins" to usageText("插件", "Plugins"), "mcp_servers" to usageText("MCP 服务", "MCP servers"),
            "skills" to "Skills")
        for ((key, title) in groups) {
            val entries = catalog.optJSONArray(key).objects().associateBy { it.getString("id") }
            val saved = selected?.optJSONArray(key)?.values().orEmpty()
            val ids = if (editable) entries.keys else saved
            val missing = saved - entries.keys
            if (ids.isEmpty() && missing.isEmpty()) continue
            HorizontalDivider()
            Text(title, fontWeight = titleWeight, fontSize = 16.sp)
            val network = selected?.optBoolean("network") ?: (choices["network"] == true)
            if (!network && key == "mcp_servers" && entries.isNotEmpty()) {
                Text(usageText("需允许联网", "Network access required"), color = palette.onSurfaceVariant)
            }
            val current = extensions[key].orEmpty()
            val stale = catalog.optJSONObject("stale")?.optJSONArray(key)?.values().orEmpty()
            for (id in ids) {
                val entry = entries[id] ?: continue
                val active = network || key != "mcp_servers" && !entry.optBoolean("requires_network")
                val name = titleForUi(entry.string("name"), title) +
                    if (id in stale && id !in current) usageText(" · 已更新，请重新选择", " · Updated, reselect to use") else ""
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Box(Modifier.weight(1f)) {
                        AccessRow(name, active && id in current, enabled && editable && active) {
                            if (id in current) required.remove(id)
                            extensions[key] = if (id in current) current - id else current + id
                        }
                    }
                    if (active && id in current) {
                        FilterChip(required[id] == true, { required[id] = required[id] != true },
                            label = { Text(usageText("必需", "Required")) }, enabled = enabled && editable)
                    }
                }
            }
            if (missing.isNotEmpty()) Text(usageText("已不可用（${missing.size}）", "Unavailable (${missing.size})"))
        }
        val selection = groups.flatMap { extensions[it.first].orEmpty() }.toSet()
        val mandatory = selection.filter { required[it] == true }.toSet()
        val changed = groups.any { (id, _) -> selected?.optJSONArray(id)?.values().orEmpty() != extensions[id].orEmpty() } ||
            mandatory != selected?.optJSONArray("required")?.values().orEmpty() ||
            groups.any { (id, _) -> catalog.optJSONObject("stale")?.optJSONArray(id)?.length()?.let { it > 0 } == true }
        if (editable) Button(onClick = {
            val options = JSONObject()
            if (create) for ((key, _) in permissions) options.put(key, tool.permits(catalog, key) && choices[key] == true)
            for ((key, _) in groups) options.put(key, JSONArray(extensions[key].orEmpty()))
            options.put("required", JSONArray(mandatory))
            if (create) model.startProjection(tool, options) else model.updateWorkspace(tool, revision, options)
        }, enabled = enabled && (create || changed), modifier = Modifier.fillMaxWidth().height(50.dp)) {
            Text(if (create) usageText("新建对话", "Start conversation") else usageText("保存", "Save"))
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
            val choices = field.optJSONArray("choices").objects().associate {
                val key = it.getString("id")
                val name = it.string("name")
                key to when (id) {
                    "permission", "approval" -> permissionText(name)
                    "effort" -> effortName(key, name)
                    else -> name
                }
            }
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
