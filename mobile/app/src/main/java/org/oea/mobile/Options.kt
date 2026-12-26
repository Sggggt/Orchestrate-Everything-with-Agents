package org.oea.mobile

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

@OptIn(ExperimentalMaterial3Api::class)
@Composable
internal fun Options(panel: Panel, model: ChatModel) {
    val state = model.screen
    val enabled = state.online && !model.busy
    fun close() = model.panel(null)
    if (panel is Panel.Launch) {
        AlertDialog(onDismissRequest = ::close, containerColor = palette.surface,
            title = { Text("新建 ${panel.mode.name} 对话？") },
            text = {
                Column {
                    Text("将启动独立的 ${state.route.providerName} 进程并登录当前群聊。${panel.mode.description}")
                    state.error?.let { Warning(it, model) }
                }
            }, confirmButton = {
                TextButton(onClick = { model.createProvider(panel.mode) }, enabled = enabled) { Text("新建并开启 ${panel.mode.name}") }
            }, dismissButton = { TextButton(onClick = ::close) { Text("取消") } })
        return
    }
    if (panel == Panel.NewSession) {
        var name by remember { mutableStateOf("") }
        AlertDialog(onDismissRequest = ::close, containerColor = palette.surface, title = { Text("新建会话") },
            text = {
                Column {
                    OutlinedTextField(name, { name = it }, label = { Text("会话名称") }, singleLine = true,
                        modifier = Modifier.fillMaxWidth(), shape = cardShape)
                    state.error?.let { Warning(it, model) }
                }
            }, confirmButton = {
                TextButton(onClick = { model.create(name) }, enabled = enabled && name.isNotBlank()) { Text("创建") }
            }, dismissButton = { TextButton(onClick = ::close) { Text("取消") } })
        return
    }
    val title = when (panel) {
        is Panel.Accounts -> if (panel.manage) "账号管理" else "选择账号"
        Panel.Members -> "@ 群聊成员"
        Panel.NewAgent -> "选择 Agent"
        Panel.Model -> "选择模型"
        Panel.Effort -> "推理强度"
        Panel.Permission -> "权限"
        Panel.Approval -> "审批方式"
        Panel.Commands -> "原生命令与技能"
        Panel.Window -> "上下文窗口"
        else -> "Agent 设置"
    }
    ModalBottomSheet(onDismissRequest = ::close, containerColor = palette.surface,
        sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true)) {
        Column(Modifier.fillMaxWidth().imePadding().padding(horizontal = 20.dp).padding(bottom = 12.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(title, Modifier.weight(1f), fontSize = 22.sp, fontWeight = titleWeight)
                IconButton(onClick = ::close) { Icon(Icons.Rounded.Close, "关闭") }
            }
            state.error?.let { Warning(it, model) }
            when (panel) {
                is Panel.Accounts -> AccountPicker(panel, model, enabled && !state.picking)
                is Panel.Settings -> EditAgent(panel.agent, model, enabled)
                Panel.Members, Panel.NewAgent -> PickMembers(panel == Panel.Members, model, enabled)
                else -> ConversationOptions(panel, model, enabled)
            }
        }
    }
}

@Composable
private fun PickMembers(members: Boolean, model: ChatModel, enabled: Boolean) {
    var filter by remember { mutableStateOf("") }
    var selected by remember { mutableStateOf(if (members) model.draft.mentions else emptyList()) }
    var name by remember { mutableStateOf("") }
    var firstMessage by remember { mutableStateOf("") }
    val options = model.screen.choices.items
    val filtered = options.filter { it.name.contains(filter.trim(), ignoreCase = true) }
    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        if (!members) OutlinedTextField(name, { name = it }, singleLine = true,
            label = { Text("对话名称") }, modifier = Modifier.fillMaxWidth(), shape = RoundedCornerShape(14.dp))
        if (members && options.any { !it.available }) Text("对方离线时仍可留言，但暂时无法唤醒。", color = palette.onSurfaceVariant)
        if (options.size > 6 || filter.isNotEmpty()) SearchField(filter) { filter = it }
        LazyColumn(Modifier.fillMaxWidth().weight(1f, fill = false).heightIn(max = 420.dp)) {
            items(filtered, key = { it.kind + "/" + it.id }) { row ->
                val selectedRow = selected.find { it.id == row.id && it.kind == row.kind }
                Row(Modifier.fillMaxWidth().clickable(enabled = row.available || selectedRow != null) {
                    selected = if (selectedRow != null) selected - selectedRow else if (members) selected + row else listOf(row)
                }.padding(vertical = 12.dp), verticalAlignment = Alignment.CenterVertically) {
                    if (members) Checkbox(checked = selectedRow != null, onCheckedChange = null, enabled = row.available)
                    else RadioButton(selected = selectedRow != null, onClick = null, enabled = row.available)
                    if (row.kind == "external") model.screen.providers.find { it.id == row.providerId }?.let {
                        ProductLogo(it, Modifier.padding(start = 10.dp).size(25.dp))
                    }
                    Text(titleForUi(row.name, "Agent"), Modifier.weight(1f).padding(start = 12.dp),
                        fontWeight = titleWeight, color = if (row.available) palette.onSurface else palette.onSurfaceVariant)
                    if (!row.available) Text(if (members) "不可用" else "已停用", color = palette.onSurfaceVariant)
                }
            }
            if (model.screen.choices.cursor != null) item {
                MoreButton("加载更多", enabled && !model.screen.picking) { model.loadChoices(true) }
            }
            if (filtered.isEmpty() && !model.screen.picking) item { EmptyView(when {
                filter.isNotBlank() -> "已加载的列表中没有匹配项"
                members -> "目前没有可提及的成员"
                else -> "请先在电脑上添加 Agent"
            }) }
        }
        if (model.screen.picking) LinearProgressIndicator(Modifier.fillMaxWidth())
        if (!members && selected.isNotEmpty()) {
            OutlinedTextField(firstMessage, { firstMessage = it }, maxLines = 3, label = { Text("首条消息") },
                modifier = Modifier.fillMaxWidth(), shape = RoundedCornerShape(14.dp), enabled = !model.busy)
        }
        Button(enabled = enabled && (members || selected.isNotEmpty()), modifier = Modifier.fillMaxWidth().height(50.dp),
            onClick = {
                if (members) {
                    model.draft = model.draft.copy(mentions = selected, notifyOnly = selected.isNotEmpty() && model.draft.notifyOnly)
                    model.panel(null)
                } else model.create(name, selected.first(), firstMessage)
            }) {
            Text(if (members) "确定（${selected.size}）" else if (firstMessage.isBlank()) "开始对话" else "创建并发送")
        }
    }
}

@Composable
private fun EditAgent(agent: Item, model: ChatModel, enabled: Boolean) {
    var name by remember(agent) { mutableStateOf(agent.name) }
    var description by remember(agent) { mutableStateOf(agent.detail) }
    var active by remember(agent) { mutableStateOf(agent.available) }
    var selected by remember(agent) { mutableStateOf(agent.modelRef) }
    var expanded by remember { mutableStateOf(false) }
    val choices = model.screen.choices
    val changed = name.trim() != agent.name || description != agent.detail || active != agent.available || selected != agent.modelRef
    Column(Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(14.dp)) {
        OutlinedTextField(name, { name = it }, singleLine = true, label = { Text("名称") },
            modifier = Modifier.fillMaxWidth(), shape = RoundedCornerShape(14.dp))
        OutlinedTextField(description, { description = it }, minLines = 3, maxLines = 8, label = { Text("职责描述") },
            modifier = Modifier.fillMaxWidth(), shape = RoundedCornerShape(14.dp))
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text("启用 Agent", Modifier.weight(1f))
            Switch(active, { active = it })
        }
        HorizontalDivider()
        if (model.selectsModels) Text("默认模型", fontWeight = titleWeight, fontSize = 15.sp)
        if (model.selectsModels) Box {
            val value = if (selected.isEmpty()) "未指定模型" else choices.items.find { it.id == selected }?.name
                ?: agent.defaultModelName
            OutlinedButton(onClick = { expanded = true }, shape = RoundedCornerShape(14.dp),
                modifier = Modifier.fillMaxWidth().heightIn(min = 50.dp)) {
                Text(titleForUi(value, "模型"), Modifier.weight(1f), maxLines = 2, overflow = TextOverflow.Ellipsis)
                Icon(Icons.Rounded.ArrowDropDown, null)
            }
            DropdownMenu(expanded, { expanded = false }, modifier = Modifier.heightIn(max = 360.dp),
                containerColor = palette.surface) {
                DropdownMenuItem(text = { Text("未指定模型") }, onClick = { selected = ""; expanded = false })
                choices.items.forEach { option ->
                    DropdownMenuItem(text = { Text(titleForUi(option.name, "模型")) }, onClick = { selected = option.id; expanded = false },
                        trailingIcon = { if (selected == option.id) Icon(Icons.Rounded.Check, null) })
                }
                if (choices.cursor != null) DropdownMenuItem(text = { Text("加载更多") },
                    onClick = { model.loadChoices(true) }, enabled = enabled && !model.screen.picking)
            }
        }
        if (model.screen.picking) LinearProgressIndicator(Modifier.fillMaxWidth())
        Button(onClick = { model.save(agent, name, description, active, selected) },
            enabled = enabled && name.isNotBlank() && changed, modifier = Modifier.fillMaxWidth().height(50.dp)) {
            Text("保存设置")
        }
    }
}
