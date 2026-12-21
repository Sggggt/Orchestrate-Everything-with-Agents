package org.oea.mobile

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.unit.dp

@Composable
internal fun ColumnScope.AccountPicker(panel: Panel.Accounts, model: ChatModel, enabled: Boolean) {
    val state = model.screen
    val archived = state.route.archived
    var edit by remember(panel) { mutableStateOf<ProviderAccount?>(null) }
    var adding by remember(panel) { mutableStateOf(false) }
    var remove by remember(panel) { mutableStateOf<ProviderAccount?>(null) }
    fun cancelEdit() { edit = null; adding = false }
    if (adding || edit != null) {
        var name by remember { mutableStateOf(edit?.name.orEmpty()) }
        AlertDialog(onDismissRequest = ::cancelEdit, title = { Text(if (adding) "新增账号" else "编辑账号 #${edit?.number}") },
            text = {
                OutlinedTextField(name, { if (it.length <= 80) name = it }, label = { Text("账号名称") },
                    singleLine = true, modifier = Modifier.fillMaxWidth())
            }, confirmButton = {
                TextButton(enabled = enabled && name.isNotBlank(), onClick = {
                    model.saveAccount(edit?.number, name)
                    cancelEdit()
                }) { Text("保存") }
            }, dismissButton = { TextButton(onClick = ::cancelEdit) { Text("取消") } })
    }
    remove?.let { account ->
        AlertDialog(onDismissRequest = { remove = null }, title = { Text("删除 ${account.name} #${account.number}？") },
            text = { Text("此 OEA 账号将退出已加入的所有群聊。历史对话和消息会保留。") },
            confirmButton = {
                TextButton(enabled = enabled, onClick = {
                    model.saveAccount(account.number, null)
                    remove = null
                }) { Text("删除", color = palette.error) }
            }, dismissButton = { TextButton(onClick = { remove = null }) { Text("取消") } })
    }
    val action = when {
        panel.manage -> "注册号用于让对话加入 OEA 群聊"
        panel.thread != null -> "打开对话 · ${panel.thread.id.takeLast(6)}"
        else -> "新建${panel.mode?.name.orEmpty()}对话并加入群聊"
    }
    Text("${state.route.providerName} · $action", color = palette.onSurfaceVariant)
    Row(verticalAlignment = Alignment.CenterVertically) {
        if (!archived) TextButton(onClick = { adding = true }, enabled = enabled) { Text("新增账号") }
        TextButton(onClick = { model.loadChoices() }, enabled = enabled) { Text("刷新") }
        if (state.picking || model.busy) CircularProgressIndicator(Modifier.size(18.dp), strokeWidth = 2.dp)
    }
    if (!state.picking && state.accounts.isEmpty()) Text("暂无账号", Modifier.padding(vertical = 16.dp))
    LazyColumn(Modifier.fillMaxWidth().weight(1f, fill = false)) {
        items(state.accounts, key = { it.number }) { account ->
            val selectable = account.available && (!archived || account.current)
            val status = when {
                account.current -> "当前账号"
                account.reason == "this_chat" -> "本群已有对话登录"
                account.reason == "other_login" -> "已登录 · ${account.location}"
                account.reason == "external" -> "外部连接已登录，未绑定本群对话"
                account.reason == "other_chat" -> "电脑端版本较旧，尚不支持跨群复用"
                account.reason == "bound" -> "此对话已登录，请先登出"
                account.occupied -> "使用中"
                archived -> "已归档"
                else -> "可用"
            }
            Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.fillMaxWidth()) {
                Column(Modifier.weight(1f).alpha(if (selectable) 1f else 0.45f)
                    .clickable(enabled = enabled && !panel.manage && selectable) { model.chooseAccount(account) }
                    .padding(vertical = 14.dp)) {
                    Text("${account.name} #${account.number}", fontWeight = titleWeight)
                    Text(status, color = palette.onSurfaceVariant, style = MaterialTheme.typography.bodyMedium)
                }
                if (!archived && panel.manage) {
                    TextButton(enabled = enabled, onClick = { edit = account }) { Text("编辑") }
                    TextButton(enabled = enabled && !account.occupied, onClick = { remove = account },
                        colors = ButtonDefaults.textButtonColors(contentColor = palette.error)) { Text("删除") }
                }
            }
            HorizontalDivider()
        }
    }
}
