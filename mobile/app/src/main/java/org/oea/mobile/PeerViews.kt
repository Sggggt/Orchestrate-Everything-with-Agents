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
    "name" -> "名称"
    "description" -> "描述"
    "instructions" -> "指令"
    "provider" -> "第三方工具"
    "enabled" -> "启用"
    "model_ref" -> "模型"
    "archived" -> "归档"
    "removed" -> "删除"
    else -> "内容"
}

private fun displayValue(value: Any?) = when (value) {
    null, JSONObject.NULL -> "—"
    true -> "是"
    false -> "否"
    is JSONObject -> value.string("system")
    else -> value.toString()
}

internal class InboxEntry(row: JSONObject) {
    val id = row.getString("id")
    val name = row.string("display_name")
    val project = row.string("project_id")
    val peer = row.string("peer_id")
    val agentId = row.string("agent_id")
    val subject = listOf(row.string("project_name").ifBlank { project }, row.string("agent_name").ifBlank { agentId })
        .filter { it.isNotBlank() }.joinToString(" · ")
    val bindingRevision = row.optLong("binding_revision")
    val granted = row.string("policy") == "allow"
    val expiry = if (row.isNull("expires_at")) "长期有效" else
        java.text.DateFormat.getDateTimeInstance().format(java.util.Date(row.getLong("expires_at"))) + " 到期"
    val title = row.string("title")
    val token = row.string("dir_token")
    val status = row.string("status")
    val kind = row.string("kind")
    val summary = if (kind != "workspace") row.string("summary") else {
        val preview = row.optJSONObject("preview")
        val action = when (preview?.string("kind")) {
            "command" -> "执行命令"
            "file" -> "修改文件"
            "publish" -> "发布文件"
            "input" -> "向运行中的命令发送输入"
            else -> "助手正在等待确认"
        }
        listOfNotNull(action, preview?.string("operation"), preview?.string("target"), preview?.string("detail"))
            .filter { it.isNotBlank() }.joinToString("\n")
    }
    val scope = row.optJSONObject("preview")?.optJSONObject("scope")?.let { access ->
        buildList {
            add("原生沙箱 · 可写入私有工作目录")
            add(if (access.optBoolean("commands")) "可执行命令" else "命令已禁用")
            add(if (access.string("network") == "allow") "允许联网" else "禁止联网")
            val folder = access.string("folder")
            if (folder.isNotBlank()) add((if (access.string("write_scope") == "project") "可写项目目录 " else "项目目录 ") + folder)
            for ((key, label) in listOf("writable" to "可写", "references" to "只读", "denied" to "禁止访问")) {
                val paths = access.optJSONArray(key) ?: continue
                for (i in 0 until paths.length()) add(label + " " + paths.getString(i))
            }
        }.joinToString(" · ")
    } ?: "仅限此设备的此助手在该项目的原生沙箱内操作"
    val waiting = kind in setOf("approval", "workspace", "provider") && status in setOf("pending", "waiting", "awaiting_approval")
    val fields = row.optJSONArray("diff")?.let { changes ->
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
    Text("已连接的电脑", style = MaterialTheme.typography.titleLarge)
    Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
        for (entry in model.computers) {
            var expanded by remember(entry.id) { mutableStateOf(false) }
            Surface(shape = cardShape, color = palette.surface) {
                Row(verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                    modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 12.dp)) {
                    Text(entry.name, modifier = Modifier.weight(1f), maxLines = 2, fontWeight = titleWeight)
                    FilledTonalButton(onClick = { model.selectComputer(entry.id) }, enabled = enabled) { Text("连接") }
                    Box {
                        IconButton(onClick = { expanded = true }, enabled = enabled) {
                            Icon(Icons.Rounded.MoreVert, "更多操作")
                        }
                        DropdownMenu(expanded, { expanded = false }) {
                            DropdownMenuItem(text = { Text("修改备注") }, onClick = { expanded = false; editing = entry })
                            DropdownMenuItem(text = { Text("移除", color = palette.error) }, onClick = { expanded = false; removing = entry })
                        }
                    }
                }
            }
        }
    }
    editing?.let { entry ->
        var name by remember(entry) { mutableStateOf(entry.name) }
        AlertDialog(onDismissRequest = { editing = null }, title = { Text("电脑名称") }, text = {
            OutlinedTextField(name, { if (it.length <= 80) name = it }, singleLine = true)
        }, confirmButton = {
            TextButton(onClick = { model.renameComputer(entry.id, name); editing = null }, enabled = name.isNotBlank()) {
                Text("保存")
            }
        })
    }
    removing?.let { entry ->
        AlertDialog(onDismissRequest = { removing = null }, title = { Text("移除「${entry.name}」？") },
            text = { Text("将移除此电脑的配对和本机草稿。") },
            confirmButton = { TextButton(onClick = { model.forgetComputer(entry.id); removing = null }) {
                Text("移除", color = palette.error)
            } }, dismissButton = { TextButton(onClick = { removing = null }) { Text("取消") } })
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
                listOf("all" to "全部", "pending" to "待我处理", "processed" to "已处理", "messages" to "协作消息").forEach { (key, title) ->
                    FilterChip(model.inboxFilter == key, { model.filterInbox(key) }, { Text(title) })
                }
            }
            if (model.inboxLoading) LinearProgressIndicator(Modifier.fillMaxWidth())
            val entries = model.inbox
            LazyColumn(verticalArrangement = Arrangement.spacedBy(12.dp), contentPadding = PaddingValues(bottom = 24.dp)) {
                if (entries.isEmpty() && !model.inboxLoading) item { EmptyView("这里还没有消息") }
                items(entries, key = { it.id }) { item -> DecisionCard(model, item) }
                if (model.inboxCursor.isNotEmpty()) item {
                    TextButton(model::loadEarlierInbox, enabled = !model.inboxLoading && model.screen.online) { Text("加载更早消息") }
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
            if (item.title.isNotBlank()) Text(item.title, fontWeight = titleWeight)
            if (item.summary.isNotBlank()) Text(item.summary)
            if (item.kind == "workspace") Text(item.scope, style = MaterialTheme.typography.bodySmall)
            for ((field, before, after) in item.fields) {
                Text(field, fontWeight = titleWeight)
                Text("−  $before", color = palette.error)
                Text("+  $after", color = palette.tertiary)
            }
            if (working) LinearProgressIndicator(Modifier.fillMaxWidth())
            if (item.waiting) Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedButton({ model.decide(item.id, false) }, Modifier.weight(1f), enabled = available) { Text("拒绝") }
                Button({ model.decide(item.id, true) }, Modifier.weight(1f), enabled = available) {
                    Text(if (command) "允许本次" else "同意")
                }
            } else if (item.status == "unread") {
                TextButton({ model.decide(item.id, null) }, enabled = available) { Text("标为已读") }
            } else Text(when (item.status) {
                "approved", "applied", "completed" -> "已同意"
                "rejected", "denied" -> "已拒绝"
                "conflict" -> "内容已变化，请重新核对"
                "cancelled" -> "已取消"
                "read" -> "已读"
                else -> "请刷新查看处理结果"
            }, color = palette.onSurfaceVariant)
            if (item.kind == "workspace" && item.bindingRevision > 0 && model.canGrantWorkspace) {
                var pending by remember(item.id) { mutableStateOf<List<InboxEntry>?>(null) }
                if (item.waiting) TextButton(onClick = { model.reviewGrant(item) { pending = it } }, enabled = available) {
                    Text("设置自动允许…")
                }
                if (item.granted) TextButton(onClick = { model.revokeGrant(item) }, enabled = available) {
                    Text("撤销自动允许 · ${item.expiry}")
                }
                pending?.let { others ->
                    if (item.waiting) GrantReview(item, others, available, { pending = null }) { duration, selected ->
                        pending = null
                        model.decide(item.id, true, duration, selected)
                    }
                }
            }
        }
    }
}

@Composable
private fun GrantReview(item: InboxEntry, others: List<InboxEntry>, enabled: Boolean, close: () -> Unit,
                        confirm: (String, Set<String>) -> Unit) {
    var duration by remember { mutableStateOf("hour") }
    var selected by remember { mutableStateOf(emptySet<String>()) }
    AlertDialog(onDismissRequest = close, title = { Text("确认自动允许") }, text = {
        LazyColumn(Modifier.heightIn(max = 460.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            item {
                Text(item.name + " · " + item.subject, fontWeight = titleWeight)
                Text(item.summary)
                Text(item.scope)
                Text("此助手可在上述范围内自动写入、执行命令、发送输入和发布文件。到期后恢复逐次确认，可从收件箱撤销。")
                Text("有效期", fontWeight = titleWeight)
                for ((key, title) in listOf("hour" to "1 小时", "day" to "24 小时", "week" to "7 天", "permanent" to "长期")) {
                    FilterChip(duration == key, { duration = key }, { Text(title) })
                }
                if (others.isNotEmpty()) Text("同时批准下列操作（可选）。未勾选的操作仍需单独处理。")
            }
            items(others, key = { it.id }) { other ->
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Checkbox(other.id in selected, { selected = if (it) selected + other.id else selected - other.id })
                    Text(other.summary)
                }
            }
        }
    }, confirmButton = {
        TextButton({ confirm(duration, selected) }, enabled = enabled) { Text("允许本次并开启自动允许") }
    }, dismissButton = { TextButton(close) { Text("取消") } })
}
