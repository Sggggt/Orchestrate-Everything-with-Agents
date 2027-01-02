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
    fun display(account: ProviderAccount) = if (state.accounts.count { it.name == account.name } > 1)
        "${account.name} · ${account.number}" else account.name
    var edit by remember(panel) { mutableStateOf<ProviderAccount?>(null) }
    var adding by remember(panel) { mutableStateOf(false) }
    var remove by remember(panel) { mutableStateOf<ProviderAccount?>(null) }
    fun cancelEdit() { edit = null; adding = false }
    if (adding || edit != null) {
        var name by remember { mutableStateOf(edit?.name.orEmpty()) }
        AlertDialog(onDismissRequest = ::cancelEdit, title = { Text(if (adding) usageText("新增账号", "Add account") else usageText("编辑账号", "Edit account")) },
            text = {
                OutlinedTextField(name, { if (it.length <= 80) name = it }, label = { Text(usageText("账号名称", "Account name")) },
                    singleLine = true, modifier = Modifier.fillMaxWidth())
            }, confirmButton = {
                TextButton(enabled = enabled && name.isNotBlank(), onClick = {
                    model.saveAccount(edit?.number, name)
                    cancelEdit()
                }) { Text(usageText("保存", "Save")) }
            }, dismissButton = { TextButton(onClick = ::cancelEdit) { Text(usageText("取消", "Cancel")) } })
    }
    remove?.let { account ->
        AlertDialog(onDismissRequest = { remove = null }, title = { Text(usageText("删除「${display(account)}」？", "Delete “${display(account)}”?")) },
            text = { Text(usageText("将退出所有群聊，已有消息会保留。", "The account will leave all groups. Existing messages will stay.")) },
            confirmButton = {
                TextButton(enabled = enabled, onClick = {
                    model.saveAccount(account.number, null)
                    remove = null
                }) { Text(usageText("删除", "Delete"), color = palette.error) }
            }, dismissButton = { TextButton(onClick = { remove = null }) { Text(usageText("取消", "Cancel")) } })
    }
    Row(verticalAlignment = Alignment.CenterVertically) {
        if (!archived) TextButton(onClick = { adding = true }, enabled = enabled) { Text(usageText("新增账号", "Add account")) }
        TextButton(onClick = { model.loadChoices() }, enabled = enabled) { Text(usageText("刷新", "Refresh")) }
        if (state.picking || model.busy) CircularProgressIndicator(Modifier.size(18.dp), strokeWidth = 2.dp)
    }
    if (!state.picking && state.accounts.isEmpty()) Text(usageText("暂无账号", "No accounts yet"), Modifier.padding(vertical = 16.dp))
    LazyColumn(Modifier.fillMaxWidth().weight(1f, fill = false)) {
        items(state.accounts, key = { it.number }) { account ->
            val selectable = account.available && (!archived || account.current)
            val status = when {
                account.current -> usageText("当前账号", "Current account")
                account.reason == "this_chat" -> usageText("本群已有对话登录", "Already signed in to a chat in this group")
                account.reason == "other_login" -> usageText("已登录 · ${account.location}", "Signed in · ${account.location}")
                account.reason == "external" -> usageText("其他窗口正在使用，未绑定本群对话", "In use in another window and not linked to this group")
                account.reason == "other_chat" -> usageText("电脑端版本较旧，尚不支持跨群复用", "Update OEA on the computer to use this account in multiple groups.")
                account.reason == "bound" -> usageText("此对话已登录，请先退出账号", "Already signed in to this chat. Sign out first.")
                account.occupied -> usageText("使用中", "In use")
                archived -> usageText("已归档", "Archived")
                else -> usageText("可用", "Available")
            }
            Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.fillMaxWidth()) {
                Column(Modifier.weight(1f).alpha(if (selectable) 1f else 0.45f)
                    .clickable(enabled = enabled && !panel.manage && selectable) { model.chooseAccount(account) }
                    .padding(vertical = 14.dp)) {
                    Text(display(account), fontWeight = titleWeight)
                    Text(status, color = palette.onSurfaceVariant, style = MaterialTheme.typography.bodyMedium)
                }
                if (!archived && panel.manage) {
                    TextButton(enabled = enabled, onClick = { edit = account }) { Text(usageText("编辑", "Edit")) }
                    TextButton(enabled = enabled && !account.occupied, onClick = { remove = account },
                        colors = ButtonDefaults.textButtonColors(contentColor = palette.error)) { Text(usageText("删除", "Delete")) }
                }
            }
            HorizontalDivider()
        }
    }
}
