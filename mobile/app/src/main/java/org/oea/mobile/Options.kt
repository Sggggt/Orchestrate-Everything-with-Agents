package org.oea.mobile

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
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
            title = { Text(usageText("新建 ${panel.mode.name} 对话？", "New ${panel.mode.name} chat?")) },
            text = {
                Column {
                    Text(permissionText(panel.mode.description))
                    state.error?.let { Warning(it, model) }
                }
            }, confirmButton = {
                TextButton(onClick = { model.createProvider(panel.mode) }, enabled = enabled) { Text(usageText("新建对话", "New chat")) }
            }, dismissButton = { TextButton(onClick = ::close) { Text(usageText("取消", "Cancel")) } })
        return
    }
    if (panel == Panel.NewSession) {
        var name by remember { mutableStateOf("") }
        AlertDialog(onDismissRequest = ::close, containerColor = palette.surface, title = { Text(usageText("新建会话", "New session")) },
            text = {
                Column {
                    OutlinedTextField(name, { name = it }, label = { Text(usageText("会话名称", "Session name")) }, singleLine = true,
                        modifier = Modifier.fillMaxWidth(), shape = cardShape)
                    state.error?.let { Warning(it, model) }
                }
            }, confirmButton = {
                TextButton(onClick = { model.create(name) }, enabled = enabled && name.isNotBlank()) { Text(usageText("创建", "Create")) }
            }, dismissButton = { TextButton(onClick = ::close) { Text(usageText("取消", "Cancel")) } })
        return
    }
    val title = when (panel) {
        is Panel.Accounts -> if (panel.manage) usageText("群聊账号", "Group accounts") else usageText("选择账号", "Choose an account")
        is Panel.Workspace -> if (panel.tool.workspace != null) usageText("工作环境", "Workspace")
            else usageText("新建 ${panel.tool.name} 对话", "New ${panel.tool.name} conversation")
        Panel.ProjectionSettings -> usageText("会话设置", "Conversation settings")
        Panel.GitReview -> usageText("审阅 Git 变更", "Review Git changes")
        Panel.Members -> usageText("@ 群聊成员", "Mention group members")
        Panel.NewAgent -> usageText("选择助手","Choose an agent")
        Panel.Model -> usageText("选择模型", "Choose a model")
        Panel.Effort -> usageText("推理强度", "Reasoning effort")
        Panel.Permission -> usageText("权限", "Permissions")
        Panel.Approval -> usageText("确认方式", "Approval")
        Panel.Commands -> usageText("命令和技能", "Commands and skills")
        Panel.Window -> usageText("上下文长度", "Context window")
        else -> usageText("会话设置","Conversation settings")
    }
    ModalBottomSheet(onDismissRequest = ::close, containerColor = palette.surface,
        sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true)) {
        Column(Modifier.fillMaxWidth().imePadding().padding(horizontal = 20.dp).padding(bottom = 16.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(title, Modifier.weight(1f), fontSize = 22.sp, fontWeight = titleWeight)
                IconButton(onClick = ::close) { Icon(Icons.Rounded.Close, usageText("关闭", "Close")) }
            }
            state.error?.let { Warning(it, model) }
            when (panel) {
                is Panel.Workspace -> ProjectWorkspace(panel, model, enabled)
                Panel.ProjectionSettings -> ProjectionOptions(model, enabled && state.canChat)
                Panel.GitReview -> GitReview(model, enabled && state.canChat)
                is Panel.Accounts -> AccountPicker(panel, model, enabled && !state.picking)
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
            label = { Text(usageText("对话名称","Conversation name")) }, modifier = Modifier.fillMaxWidth(), shape = RoundedCornerShape(14.dp))
        if (members && options.any { !it.available }) Text(usageText("离线成员可收到留言。", "Offline members can still receive messages."), color = palette.onSurfaceVariant)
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
                    Text(titleForUi(row.name, usageText("智能体", "Agent")), Modifier.weight(1f).padding(start = 12.dp),
                        fontWeight = titleWeight, color = if (row.available) palette.onSurface else palette.onSurfaceVariant)
                    if (!row.available) Text(if (members) usageText("不可用", "Unavailable") else usageText("已停用", "Disabled"), color = palette.onSurfaceVariant)
                }
            }
            if (model.screen.choices.cursor != null) item {
                MoreButton(usageText("加载更多", "Load more"), enabled && !model.screen.picking) { model.loadChoices(true) }
            }
            if (filtered.isEmpty() && !model.screen.picking) item { EmptyView(when {
                filter.isNotBlank() -> usageText("没有匹配结果", "No matches")
                members -> usageText("目前没有可提及的成员", "No group members to mention")
                else -> usageText("暂无可对话的助手","No agents available for chat")
            }) }
        }
        if (model.screen.picking) LinearProgressIndicator(Modifier.fillMaxWidth())
        if (!members && selected.isNotEmpty()) {
            OutlinedTextField(firstMessage, { firstMessage = it }, maxLines = 3, label = { Text(usageText("首条消息","First message")) },
                modifier = Modifier.fillMaxWidth(), shape = RoundedCornerShape(14.dp), enabled = !model.busy)
        }
        Button(enabled = enabled && (members || selected.isNotEmpty()), modifier = Modifier.fillMaxWidth().height(50.dp),
            onClick = {
                if (members) {
                    model.draft = model.draft.copy(mentions = selected, notifyOnly = selected.isNotEmpty() && model.draft.notifyOnly)
                    model.panel(null)
                } else model.create(name, selected.first(), firstMessage)
            }) {
            Text(if (members) usageText("确定（${selected.size}）", "Done (${selected.size})") else if (firstMessage.isBlank()) usageText("开始对话","Start conversation") else usageText("创建并发送","Create and send"))
        }
    }
}
