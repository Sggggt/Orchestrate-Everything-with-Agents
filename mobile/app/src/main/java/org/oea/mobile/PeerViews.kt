package org.oea.mobile

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.*
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.MoreVert
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.dp
import org.json.JSONObject

private fun displayField(key: String) = when (key) {
    "name" -> usageText("名称", "Name")
    "description" -> usageText("描述", "Description")
    "instructions" -> usageText("指令", "Instructions")
    "provider" -> usageText("第三方工具", "Third-party tool")
    "enabled" -> usageText("启用", "Enabled")
    "model_ref" -> usageText("模型", "Model")
    "archived" -> usageText("归档", "Archived")
    "removed" -> usageText("删除", "Delete")
    else -> usageText("内容", "Content")
}

private fun displayValue(value: Any?) = when (value) {
    null, JSONObject.NULL -> "—"
    true -> usageText("是", "Yes")
    false -> usageText("否", "No")
    is JSONObject -> value.string("system")
    else -> value.toString()
}

internal class InboxEntry(private val row: JSONObject) {
    val id = row.getString("id")
    val name = row.string("display_name")
    val project = row.string("project_id")
    val subject = listOf(row.string("project_name"), row.string("agent_name"))
        .filter { it.isNotBlank() }.joinToString(" · ")
    val title get() = when (kind) {
        "provider" -> row.string("title") + usageText(" · 本机操作确认", " · Approve an action on this computer")
        "workspace" -> usageText("即时执行确认", "Approve an action")
        "approval" -> usageText("项目变更申请", "Project change request")
        "message" -> usageText("协作消息", "Message")
        else -> row.string("title")
    }
    val token = row.string("dir_token")
    val status = row.string("status")
    val kind = row.string("kind")
    val summary get() = if (kind != "workspace") row.string("summary") else {
        val preview = row.optJSONObject("preview")
        val action = when (preview?.string("kind")) {
            "command" -> usageText("执行命令", "Run a command")
            "file" -> usageText("修改文件", "Edit files")
            "publish" -> usageText("发布文件", "Publish a file")
            "input" -> usageText("向运行中的命令发送输入", "Send input to a running command")
            else -> usageText("助手正在等待确认", "Agent awaiting approval")
        }
        listOfNotNull(action, preview?.string("operation"), preview?.string("target"), preview?.string("detail"))
            .filter { it.isNotBlank() }.joinToString("\n")
    }
    val scope get() = row.optJSONObject("preview")?.optJSONObject("scope")?.let { access ->
        buildList {
            add(usageText("原生沙箱 · 可写入私有工作目录", "Native sandbox · Private workspace is writable"))
            add(if (access.optBoolean("commands")) usageText("可执行命令", "Commands allowed") else usageText("命令已禁用", "Commands disabled"))
            add(if (access.string("network") == "allow") usageText("允许联网", "Network allowed") else usageText("禁止联网", "Network blocked"))
            val folder = access.string("folder")
            if (folder.isNotBlank()) add((if (access.string("write_scope") == "project") usageText("可写项目目录 ", "Writable project folder ") else usageText("项目目录 ", "Project folder ")) + folder)
            for ((key, label) in listOf("writable" to usageText("可写", "Writable"), "references" to usageText("只读", "Read-only"), "denied" to usageText("禁止访问", "Blocked"))) {
                val paths = access.optJSONArray(key) ?: continue
                for (i in 0 until paths.length()) add(label + " " + paths.getString(i))
            }
        }.joinToString(" · ")
    } ?: usageText("仅限此设备的此助手在该项目的原生沙箱内操作", "Only this agent on this device may act in the project’s native sandbox.")
    val waiting = kind in setOf("approval", "workspace", "provider") && status in setOf("pending", "waiting", "awaiting_approval")
    val fields get() = row.optJSONArray("diff")?.let { changes ->
        List(changes.length()) {
            val item = changes.getJSONObject(it)
            Triple(displayField(item.string("field")), displayValue(item.opt("before")), displayValue(item.opt("after")))
        }
    }.orEmpty()
}

@Composable
internal fun ComputerList(model: ChatModel, enabled: Boolean) {
    var editing by remember { mutableStateOf<Entry?>(null) }
    var removing by remember { mutableStateOf<Entry?>(null) }
    if (model.computers.isEmpty()) return
    Text(usageText("已连接的电脑", "Paired computers"), style = MaterialTheme.typography.titleLarge)
    Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
        for (entry in model.computers) {
            var expanded by remember(entry.id) { mutableStateOf(false) }
            Surface(shape = cardShape, color = palette.surface) {
                Row(verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                    modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 12.dp)) {
                    Text(entry.name, modifier = Modifier.weight(1f), maxLines = 2, fontWeight = titleWeight)
                    FilledTonalButton(onClick = { model.selectComputer(entry.id) }, enabled = enabled) { Text(usageText("连接", "Connect")) }
                    Box {
                        IconButton(onClick = { expanded = true }, enabled = enabled) {
                            Icon(Icons.Rounded.MoreVert, usageText("更多操作", "More actions"))
                        }
                        DropdownMenu(expanded, { expanded = false }) {
                            DropdownMenuItem(text = { Text(usageText("修改备注", "Rename")) }, onClick = { expanded = false; editing = entry })
                            DropdownMenuItem(text = { Text(usageText("移除", "Remove"), color = palette.error) }, onClick = { expanded = false; removing = entry })
                        }
                    }
                }
            }
        }
    }
    editing?.let { entry ->
        var name by remember(entry) { mutableStateOf(entry.name) }
        AlertDialog(onDismissRequest = { editing = null }, title = { Text(usageText("电脑名称", "Computer name")) }, text = {
            OutlinedTextField(name, { if (it.length <= 80) name = it }, singleLine = true)
        }, confirmButton = {
            TextButton(onClick = { model.renameComputer(entry.id, name); editing = null }, enabled = name.isNotBlank()) {
                Text(usageText("保存", "Save"))
            }
        })
    }
    removing?.let { entry ->
        AlertDialog(onDismissRequest = { removing = null }, title = { Text(usageText("移除「${entry.name}」？", "Remove “${entry.name}”?")) },
            text = { Text(usageText("将移除此电脑的配对和本机草稿。", "This removes the pairing and drafts for this computer from your phone.")) },
            confirmButton = { TextButton(onClick = { model.forgetComputer(entry.id); removing = null }) {
                Text(usageText("移除", "Remove"), color = palette.error)
            } }, dismissButton = { TextButton(onClick = { removing = null }) { Text(usageText("取消", "Cancel")) } })
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
internal fun Inbox(model: ChatModel, close: () -> Unit) {
    ModalBottomSheet(onDismissRequest = close, containerColor = palette.background,
        sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true)) {
        InboxContent(model)
    }
}

@Composable
internal fun InboxContent(model: ChatModel) {
    Column(Modifier.fillMaxWidth().padding(horizontal = 18.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp)) {
            Row(Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                listOf("all" to usageText("全部", "All"), "pending" to usageText("待我处理", "Pending"), "processed" to usageText("已处理", "Handled"), "messages" to usageText("协作消息", "Messages")).forEach { (key, title) ->
                    FilterChip(model.inboxFilter == key, { model.filterInbox(key) }, { Text(title) })
                }
            }
            if (model.inboxLoading) LinearProgressIndicator(Modifier.fillMaxWidth())
            val entries = model.inbox
            LazyColumn(verticalArrangement = Arrangement.spacedBy(12.dp), contentPadding = PaddingValues(bottom = 24.dp)) {
                if (entries.isEmpty() && !model.inboxLoading) item { EmptyView(usageText("这里还没有消息", "No messages yet")) }
                items(entries, key = { it.id }) { item -> DecisionCard(model, item) }
                if (model.inboxCursor.isNotEmpty()) item {
                    TextButton(model::loadEarlierInbox, enabled = !model.inboxLoading && model.screen.online) { Text(usageText("加载更早消息", "Load earlier messages")) }
                }
            }
    }
}

@Composable
internal fun DecisionCard(model: ChatModel, item: InboxEntry) {
    val working = item.id in model.deciding
    val available = model.screen.online && !working
    val command = item.kind in setOf("workspace", "provider")
    Surface(shape = cardShape, color = palette.surface,
        border = if (command && item.waiting) androidx.compose.foundation.BorderStroke(1.dp, Color(0xffde9b28)) else null) {
        Column(Modifier.fillMaxWidth().padding(18.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
            Text(item.name, color = palette.primary)
            if (item.kind == "workspace") Text(item.subject, fontWeight = titleWeight)
            item.title.takeIf { it.isNotBlank() }?.let { Text(it, fontWeight = titleWeight) }
            item.summary.takeIf { it.isNotBlank() }?.let { Text(it) }
            if (item.kind == "workspace") Text(item.scope, style = MaterialTheme.typography.bodySmall)
            for ((field, before, after) in item.fields) {
                Text(field, fontWeight = titleWeight)
                Text("−  $before", color = palette.error)
                Text("+  $after", color = palette.tertiary)
            }
            if (working) LinearProgressIndicator(Modifier.fillMaxWidth())
            if (item.waiting) Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedButton({ model.decide(item.id, false) }, Modifier.weight(1f), enabled = available) { Text(usageText("拒绝", "Decline")) }
                Button({ model.decide(item.id, true) }, Modifier.weight(1f), enabled = available) {
                    Text(if (command) usageText("允许本次", "Allow once") else usageText("同意", "Approve"))
                }
            } else if (item.status == "unread") {
                TextButton({ model.decide(item.id, null) }, enabled = available) { Text(usageText("标为已读", "Mark as read")) }
            } else Text(when (item.status) {
                "approved", "applied", "completed" -> usageText("已同意", "Approved")
                "rejected", "denied" -> usageText("已拒绝", "Declined")
                "conflict" -> usageText("内容已变化，请重新核对", "The content changed. Review it again.")
                "cancelled" -> usageText("已取消", "Canceled")
                "read" -> usageText("已读", "Read")
                else -> usageText("请刷新查看处理结果", "Refresh to see the result.")
            }, color = palette.onSurfaceVariant)
        }
    }
}
