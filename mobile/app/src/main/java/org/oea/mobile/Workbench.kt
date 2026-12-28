package org.oea.mobile

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.Image
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.ArrowBack
import androidx.compose.material.icons.rounded.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.delay

internal val palette @Composable get() = MaterialTheme.colorScheme
internal val titleWeight = FontWeight.SemiBold
internal val cardShape = RoundedCornerShape(18.dp)

@Composable
internal fun Workbench(state: Screen, model: ChatModel, checkUpdate: () -> Unit) {
    val route = state.route
    var leave by remember { mutableStateOf(false) }
    var recent by remember { mutableStateOf(false) }
    var inbox by remember { mutableStateOf(false) }
    state.childView?.let { ChildSheet(it, model) }
    state.contact?.let { sender ->
        AlertDialog(onDismissRequest = { model.closeContact() }, title = { Text(titleForUi(sender.name, "群成员")) },
            text = { Text("可以在群聊中联系这位成员。") },
            confirmButton = { TextButton(onClick = { model.closeContact(reply = true) }, enabled = state.online && !route.archived) {
                Text("在群里回复")
            } }, dismissButton = { TextButton(onClick = { model.closeContact() }) { Text("关闭") } })
    }
    if (inbox && model.inboxAccess) Inbox(model) { inbox = false }
    BackHandler(route.page != Page.Projects && state.panel == null) { model.open(route.back()) }
    LaunchedEffect(state.notice) {
        if (state.notice != null) {
            delay(3500)
            model.notice(null)
        }
    }
    if (leave) {
        AlertDialog(onDismissRequest = { leave = false }, title = { Text("移除这台电脑？") },
            text = { Text("仅清除此电脑的配对和草稿。下次连接需要重新配对。") },
            confirmButton = { TextButton(onClick = { leave = false; model.disconnect() }) { Text("移除", color = palette.error) } },
            dismissButton = { TextButton(onClick = { leave = false }) { Text("取消") } })
    }
    if (recent) Recent(state, { recent = false }) { recent = false; model.open(it) }
    state.panel?.let { Options(it, model) }
    Column(Modifier.widthIn(max = 760.dp).fillMaxSize()) {
        Header(state, model, { recent = true }, { leave = true }, checkUpdate) {
            inbox = true
            model.refreshInbox()
        }
        if (route.remoteOffline) Text("对方电脑已离线 · 上次同步内容只读",
            Modifier.fillMaxWidth().background(palette.primaryContainer).padding(10.dp), color = palette.onPrimaryContainer)
        if (route.session != null && model.inboxAccess) {
            model.inbox.firstOrNull { it.project == route.project?.id && it.kind == "workspace" && it.waiting }
                ?.let { item -> TextButton(onClick = { inbox = true }, modifier = Modifier.fillMaxWidth()) {
                    Text("助手正在等待确认 · " + item.title, maxLines = 1, overflow = TextOverflow.Ellipsis)
                } }
        }
        if (!state.online) {
            Row(Modifier.fillMaxWidth().background(palette.primaryContainer).padding(horizontal = 16.dp),
                verticalAlignment = Alignment.CenterVertically) {
                val offline = state.phase == Phase.Offline
                if (!offline) CircularProgressIndicator(Modifier.size(16.dp), strokeWidth = 2.dp)
                Text(when (state.phase) {
                    Phase.Offline -> "电脑已离线 · 上次内容只读"
                    Phase.Closing -> "正在断开…"
                    else -> "正在重连…"
                }, Modifier.weight(1f).padding(10.dp), color = palette.onPrimaryContainer, fontSize = 14.sp)
                if (offline) TextButton(onClick = model::reconnect) { Text("重新连接") }
            }
        }
        if (state.panel == null) state.error?.let { Warning(it, model) }
        state.notice?.let { text ->
            Text(text, Modifier.fillMaxWidth().background(palette.primaryContainer).padding(12.dp),
                color = palette.onPrimaryContainer, fontSize = 14.sp)
        }
        Box(Modifier.weight(1f)) {
            key(route.identity()) {
                when {
                    state.leftGroup -> Column(Modifier.fillMaxWidth().padding(18.dp),
                        horizontalAlignment = Alignment.CenterHorizontally) {
                        Text("你已退出此群聊，可随时重新加入")
                        Button({ model.groupMembership(true) }, enabled = state.online && !model.busy && !route.remoteOffline) {
                            Text("重新加入群聊")
                        }
                    }
                    route.page == Page.Usage -> UsagePage(state, model)
                    route.isChat -> Conversation(state, model)
                    else -> DirectoryPage(state, model)
                }
            }
            if (state.loading && !state.loaded) LinearProgressIndicator(Modifier.fillMaxWidth())
        }
        if (route.project != null && route.project.computer == null && !route.isChat) Tabs(route, model)
    }
}

@Composable
private fun Header(state: Screen, model: ChatModel, recent: () -> Unit, leave: () -> Unit, checkUpdate: () -> Unit, inbox: () -> Unit) {
    val route = state.route
    val projectHome = route.page in listOf(Page.Projects, Page.Sessions, Page.Settings)
    var menu by remember { mutableStateOf(false) }
    Row(Modifier.fillMaxWidth().background(palette.surface).padding(horizontal = 8.dp, vertical = 6.dp),
        verticalAlignment = Alignment.CenterVertically) {
        if (projectHome) Image(painterResource(R.drawable.mark), null, Modifier.padding(6.dp).size(33.dp))
        else IconButton(onClick = { model.open(route.back()) }) {
            Icon(Icons.AutoMirrored.Rounded.ArrowBack, "返回")
        }
        state.providerInfo?.let { ProductLogo(it, Modifier.size(30.dp)) }
        Column(Modifier.weight(1f).clip(RoundedCornerShape(12.dp)).clickable(
            enabled = route.project != null, onClickLabel = if (projectHome) "切换项目" else "切换对话"
        ) { model.open(if (projectHome) Route() else route.back()) }.padding(horizontal = 6.dp, vertical = 4.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(if (projectHome) route.project?.let { titleForUi(it.name, "当前项目") } ?: "OEA 工作台" else route.title,
                    Modifier.weight(1f, fill = false), fontSize = 18.sp, fontWeight = titleWeight,
                    maxLines = 1, overflow = TextOverflow.Ellipsis)
                if (route.project != null) Icon(Icons.Rounded.ArrowDropDown, null, Modifier.size(20.dp))
            }
            if (route.page == Page.Thread) Text(
                listOfNotNull(route.project?.name, route.session?.name).joinToString(" / ") { titleForUi(it) },
                color = palette.onSurfaceVariant, fontSize = 12.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
        }
        if (route.page == Page.Thread && !route.archived) {
            TextButton(onClick = { if (state.joined) model.leaveGroup() else model.joinGroup() },
                enabled = state.online && !model.busy && (!state.joined || !state.feed.task.running)) {
                Text(if (state.joined) usageText("退群", "Leave") else usageText("入群", "Join"))
            }
        }
        if (model.supportsChildren && state.children.isNotEmpty()) {
            TextButton(onClick = { model.viewChild(state.children.first()) }, enabled = state.online) {
                Text("子代理 · ${state.children.size}")
            }
        }
        if (model.inboxAccess && route.page != Page.Thread) TextButton(onClick = inbox) {
            Text(if (model.unread > 0) "收件箱 · ${model.unread}" else "收件箱")
        }
        if (state.recent.isNotEmpty() && route.page != Page.Thread) IconButton(onClick = recent) {
            Icon(painterResource(R.drawable.history), "最近对话", Modifier.size(22.dp))
        }
        IconButton(onClick = { model.refresh() }, enabled = state.online && !state.loading) {
            Icon(Icons.Rounded.Refresh, "刷新")
        }
        Box {
            IconButton(onClick = { menu = true }) { Icon(Icons.Rounded.MoreVert, "更多操作") }
            DropdownMenu(expanded = menu, onDismissRequest = { menu = false }, containerColor = palette.surface) {
                Text(if (state.online) "${state.host} · ${state.address}" else "未连接",
                    Modifier.padding(horizontal = 16.dp, vertical = 8.dp), fontWeight = titleWeight)
                HorizontalDivider()
                if (model.canLeaveGroup && !state.leftGroup) {
                    DropdownMenuItem(text = { Text("退出群聊") }, enabled = state.online && !model.busy,
                        onClick = { menu = false; model.groupMembership(false) })
                }
                if (route.project != null) {
                    DropdownMenuItem(text = { Text("切换项目") }, onClick = { menu = false; model.open(Route()) })
                    if (route.project.computer == null) DropdownMenuItem(text = { Text("Agent 设置") }, onClick = {
                        menu = false
                        model.open(Route(Page.Settings, route.project))
                    })
                }
                if (route.page == Page.Thread && model.managesProviders) {
                    DropdownMenuItem(text = { Text("新建普通对话") },
                        enabled = state.online && !model.busy && !route.archived,
                        onClick = { menu = false; model.createProvider() })
                    for (mode in state.providerInfo?.launchModes.orEmpty()) {
                        DropdownMenuItem(text = { Text("新建 ${mode.name} 对话") },
                            enabled = state.online && !model.busy && !route.archived,
                            onClick = { menu = false; model.panel(Panel.Launch(mode)) })
                    }
                    if (!state.joined) DropdownMenuItem(text = { Text("选择群聊账号") }, enabled = state.online && !model.busy && !route.archived, onClick = { menu = false; model.joinGroup(true) })
                    if (state.joined && route.target?.loginId != null) DropdownMenuItem(text = { Text("登出群聊账号") },
                        enabled = state.online && !model.busy && !route.archived,
                        onClick = { menu = false; model.logoutProvider(route.target) })
                    if (state.joined) DropdownMenuItem(text = { Text("退出当前群聊") },
                        enabled = state.online && !model.busy && !state.feed.task.running && !route.archived,
                        onClick = { menu = false; model.leaveGroup() })
                }
                DropdownMenuItem(text = { Text("检查更新") }, onClick = { menu = false; checkUpdate() })
                DropdownMenuItem(text = { Text("断开并切换电脑") },
                    onClick = { menu = false; model.switchComputer() }, enabled = state.phase != Phase.Closing)
                DropdownMenuItem(text = { Text("移除此电脑", color = palette.error) },
                    onClick = { menu = false; leave() }, enabled = state.phase != Phase.Closing)
            }
        }
    }
    HorizontalDivider()
}

@Composable
private fun Tabs(route: Route, model: ChatModel) {
    HorizontalDivider()
    val providers = if (route.session == null) emptyList() else model.screen.providers
    var choose by remember(route) { mutableStateOf(false) }
    if (choose) ProviderPicker(providers, { choose = false }) { product ->
        choose = false
        model.open(Route(Page.Providers, route.project, route.session, provider = product.id, providerName = product.name))
    }
    Row(Modifier.fillMaxWidth().background(palette.surface).padding(horizontal = 4.dp, vertical = 6.dp)) {
        val project = route.project
        val tabs = listOf(
            Route(Page.Sessions, project) to ("会话" to R.drawable.note),
            Route(Page.Settings, project) to ("Agent 设置" to R.drawable.agent)
        ) + if (route.session != null && model.managesProviders) listOf(
            Route(Page.Providers, project, route.session) to ("其他 Agent" to R.drawable.terminal)
        ) else emptyList()
        for ((target, label) in tabs) {
            val selected = route.page == Page.Providers && target.page == Page.Providers ||
                route.copy(archivedAgents = false) == target || route.page == Page.Dialogs && target.page == Page.Sessions
            val tint = if (selected) palette.primary else palette.onSurfaceVariant
            Column(Modifier.weight(1f).clip(cardShape).clickable {
                if (target.page == Page.Providers) choose = true else model.open(target)
            }.padding(vertical = 3.dp),
                horizontalAlignment = Alignment.CenterHorizontally) {
                Box(Modifier.width(54.dp).height(30.dp)
                    .background(if (selected) palette.primaryContainer else Color.Transparent, CircleShape),
                    contentAlignment = Alignment.Center) {
                    Icon(painterResource(label.second), null, Modifier.size(21.dp), tint)
                }
                Text(label.first, color = tint, fontSize = 14.sp,
                    fontWeight = if (selected) titleWeight else FontWeight.Normal, maxLines = 1)
            }
        }
    }
}

@Composable
internal fun ProductLogo(product: Item, modifier: Modifier) {
    val logo = product.logo
    if (logo != null) Image(logo, product.name, modifier.clip(RoundedCornerShape(7.dp)).background(Color.White).padding(2.dp))
    else Icon(painterResource(R.drawable.terminal), product.name, modifier, tint = palette.primary)
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun ProviderPicker(items: List<Item>, dismiss: () -> Unit, open: (Item) -> Unit) {
    ModalBottomSheet(onDismissRequest = dismiss, containerColor = palette.surface) {
        Text("其他 Agent", fontWeight = titleWeight, fontSize = 20.sp, modifier = Modifier.padding(horizontal = 20.dp))
        if (items.isEmpty()) Text("电脑端暂无已启用的对话插件", Modifier.padding(20.dp))
        LazyColumn(Modifier.navigationBarsPadding().padding(vertical = 12.dp)) {
            items(items) { product ->
                ListItem(headlineContent = { Text(product.name, fontWeight = titleWeight) },
                    leadingContent = { ProductLogo(product, Modifier.size(32.dp)) },
                    supportingContent = { Text(if (product.available) "查看当前群聊的对话" else product.detail) },
                    trailingContent = { Icon(painterResource(R.drawable.chevron), null) },
                    modifier = Modifier.clickable { open(product) })
            }
        }
    }
}

@Composable
private fun DirectoryPage(state: Screen, model: ChatModel) {
    val route = state.route
    val list = state.directory
    val page = route.page
    var archive by remember(route) { mutableStateOf<Item?>(null) }
    archive?.let { row ->
        val action = if (row.entry.archived) "恢复" else "归档"
        val detail = when {
            row.globalAgent -> "这是全局 Agent，更改将影响所有使用它的项目。"
            row.entry.archived -> "恢复后可继续使用。"
            page == Page.Sessions -> "归档后会话只读，历史消息与文件会保留。"
            else -> "归档后无法新建该 Agent 的对话。可从已归档列表恢复。"
        }
        AlertDialog(onDismissRequest = { archive = null }, title = { Text("$action「${titleForUi(row.name)}」？") },
            text = { Text(detail) }, confirmButton = {
                TextButton(onClick = { archive = null; model.archive(row) }, enabled = state.online && !model.busy) { Text(action) }
            }, dismissButton = { TextButton(onClick = { archive = null }) { Text("取消") } })
    }
    var search by remember { mutableStateOf("") }
    val rows = remember(search, list.items) {
        if (search.isBlank()) list.items else list.items.filter { it.name.contains(search, ignoreCase = true) }
    }
    LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(horizontal = 16.dp, vertical = 12.dp),
        verticalArrangement = Arrangement.spacedBy(8.dp)) {
        item {
            Row(Modifier.fillMaxWidth().heightIn(min = 52.dp), verticalAlignment = Alignment.CenterVertically) {
                Text(if (page == Page.Dialogs) "对话" else route.title, Modifier.weight(1f),
                    fontSize = 24.sp, fontWeight = FontWeight.Bold, maxLines = 1, overflow = TextOverflow.Ellipsis)
                if (page == Page.Providers && !route.archived) {
                    TextButton(onClick = { model.panel(Panel.Accounts(manage = true)) },
                        enabled = state.online && !model.busy) { Text("账号管理") }
                }
                if (route.archived) Text("只读", color = palette.onSurfaceVariant, fontSize = 15.sp)
                else if (page == Page.Sessions || page == Page.Dialogs ||
                    (page == Page.Providers && state.providerInfo?.available == true)) {
                    Button(onClick = {
                        when (page) {
                            Page.Sessions -> model.panel(Panel.NewSession)
                            Page.Dialogs -> model.panel(Panel.NewAgent)
                            else -> model.createProvider()
                        }
                    }, enabled = state.online && !model.busy, contentPadding = PaddingValues(horizontal = 14.dp)) {
                        if (model.busy) CircularProgressIndicator(Modifier.size(16.dp), strokeWidth = 2.dp)
                        else Icon(Icons.Rounded.Add, null, Modifier.size(18.dp))
                        Text(when (page) {
                            Page.Sessions -> " 新建会话"
                            Page.Providers -> " 新建对话"
                            else -> " 新建对话"
                        })
                    }
                }
            }
        }
        if (model.usageAccess && (page == Page.Sessions || page == Page.Projects && model.fullUsage)) item {
            Shortcut(R.drawable.note, usageText("用量中心", "Usage"), enabled = state.online,
                subtitle = usageText("账号额度 · API 消费 · Token", "Limits · API cost · Tokens")) {
                model.open(Route(Page.Usage, route.project))
            }
        }
        if (page == Page.Projects && model.sharedProjects.isNotEmpty()) {
            item { Text("其他电脑共享的项目", fontWeight = titleWeight) }
            items(model.sharedProjects) { project ->
                Shortcut(R.drawable.folder, project.name, if (project.archived) "离线" else "",
                    enabled = state.online) { model.open(route.open(project)) }
            }
            item { Text("当前电脑", fontWeight = titleWeight) }
        }
        if (page == Page.Settings) item {
            Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                for (archived in listOf(false, true)) FilterChip(selected = archived == route.archivedAgents,
                    onClick = { model.open(route.copy(archivedAgents = archived)) },
                    label = { Text(if (archived) "已归档" else "当前 Agent") })
            }
        }
        if (page == Page.Providers) item {
            val detail = state.providerInfo?.detail?.takeIf { it.isNotBlank() }
            val ready = state.providerInfo?.available == true
            if (state.loaded && !ready) Text(detail ?: "当前电脑尚未接入 ${route.providerName}",
                Modifier.padding(bottom = 6.dp), color = if (ready) palette.onSurfaceVariant else palette.error,
                style = MaterialTheme.typography.bodyLarge)
            if (ready) Text("「${titleForUi(route.session!!.name)}」的对话 · 已登录可直接进入",
                color = palette.onSurfaceVariant, style = MaterialTheme.typography.bodyMedium)
            if (ready && !route.archived) for (mode in state.providerInfo?.launchModes.orEmpty()) {
                TextButton(onClick = { model.panel(Panel.Launch(mode)) }, enabled = state.online && !model.busy) {
                    Icon(Icons.Rounded.Add, null, Modifier.size(17.dp))
                    Text(" 新建 ${mode.name} 对话")
                }
            }
        }
        if (page == Page.Dialogs) item {
            Shortcut(R.drawable.group, "协作群聊",
                accent = true) { model.open(route.copy(page = Page.Group)) }
            if (model.sharedTools) {
                for (chat in state.sharedChats) Shortcut(R.drawable.terminal, chat.name,
                    enabled = state.online) { model.sharedConversation(chat) }
                for (tool in state.tools) TextButton({ model.sharedConversation(tool, true) },
                    enabled = state.online && !model.busy && !route.archived) {
                    Text("新建 ${tool.name} 对话")
                }
            }
            Spacer(Modifier.height(16.dp))
            Text("Agent 对话", fontWeight = titleWeight, fontSize = 15.sp, color = palette.onSurfaceVariant)
        }
        if (list.items.size > 6 || search.isNotBlank()) item {
            SearchField(search) { search = it }
        }
        items(rows, key = { it.id }) { row ->
            val stateLabel = when {
                page == Page.Providers -> if (row.loggedIn) "已入群" else if (row.entry.loginId != null) "私聊" else "历史"
                row.readOnly -> "全局 · 只读"
                row.entry.archived -> "已归档"
                row.globalAgent -> "全局"
                page == Page.Settings && !row.available -> "已停用"
                row.kind == "manager" -> "Manager"
                else -> ""
            }
            val icon = when (page) {
                Page.Projects -> R.drawable.folder
                Page.Sessions -> R.drawable.note
                Page.Providers -> R.drawable.terminal
                else -> R.drawable.agent
            }
            val subtitle = if (page == Page.Providers) {
                val date = java.text.SimpleDateFormat("MM-dd HH:mm", java.util.Locale.getDefault())
                "${date.format(java.util.Date(row.updatedAt))} · ${row.id.takeLast(6)}"
            } else null
            Shortcut(icon, if (page == Page.Providers) row.name else titleForUi(row.name), stateLabel, row.state,
                product = if (page == Page.Providers) state.providerInfo else null,
                subtitle = subtitle, edit = page == Page.Settings,
                logout = if (page == Page.Providers && row.loggedIn && row.entry.loginId != null &&
                    !route.archived && state.online && !model.busy) ({ model.logoutProvider(row.entry) }) else null,
                archive = if ((page == Page.Settings || page == Page.Sessions && model.managesSessions) && !row.readOnly && state.online)
                    ({ archive = row }) else null, archived = row.entry.archived, enabled = !row.readOnly &&
                    (page != Page.Providers || (state.online && !model.busy && state.providerInfo?.available == true &&
                        (!route.archived || row.entry.loginId != null)))) {
                when {
                    page == Page.Providers -> model.reopenProvider(row.entry)
                    page != Page.Settings -> model.open(route.open(row.entry))
                    row.entry.archived -> archive = row
                    else -> model.panel(Panel.Settings(row))
                }
            }
        }
        if (list.cursor != null) item {
            MoreButton("加载更多", state.online && !state.loading) { model.refresh(true) }
        }
        if (page == Page.Providers && list.otherChats.isNotEmpty() && search.isBlank()) {
            if (rows.isEmpty()) item {
                Text("新建后可以直接私聊，需要协作时再加入群聊。", color = palette.onSurfaceVariant)
            }
            item { Text("其他群聊中的对话", fontWeight = titleWeight, modifier = Modifier.padding(top = 12.dp)) }
            items(list.otherChats) { group ->
                Shortcut(R.drawable.group, "${group.project.name} / ${group.session.name}",
                    subtitle = group.detail, enabled = state.online && !model.busy) {
                    model.open(route.copy(project = group.project, session = group.session))
                }
            }
        } else if (rows.isEmpty() && state.loaded && !(page == Page.Providers && state.providerInfo?.available != true)) item {
            EmptyView(if (search.isNotBlank()) "已加载的列表中没有匹配项" else when (page) {
                Page.Projects -> "暂无项目"
                Page.Sessions -> "暂无会话"
                Page.Dialogs -> "暂无 Agent 对话"
                Page.Settings -> if (route.archivedAgents) "暂无已归档的 Agent" else "当前项目还没有可配置的 Agent"
                else -> "当前群聊暂无可打开的 ${route.providerName} 对话"
            })
        }
    }
}

@Composable
internal fun SearchField(text: String, change: (String) -> Unit) {
    OutlinedTextField(value = text, onValueChange = change, modifier = Modifier.fillMaxWidth(), singleLine = true,
        leadingIcon = { Icon(Icons.Rounded.Search, null) }, placeholder = { Text("搜索已加载的列表") },
        shape = RoundedCornerShape(16.dp), trailingIcon = {
            if (text.isNotEmpty()) IconButton({ change("") }) { Icon(Icons.Rounded.Close, "清除") }
        })
}

@Composable
internal fun Shortcut(
    icon: Int, title: String, detail: String = "", state: String = "", accent: Boolean = false,
    subtitle: String? = null, edit: Boolean = false, logout: (() -> Unit)? = null,
    archive: (() -> Unit)? = null, archived: Boolean = false, enabled: Boolean = true,
    product: Item? = null, onClick: () -> Unit
) {
    Surface(onClick = onClick, enabled = enabled, shape = cardShape, color = if (accent) palette.primaryContainer else palette.surface) {
        Row(Modifier.fillMaxWidth().padding(horizontal = 14.dp, vertical = 14.dp),
            verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
            Box(Modifier.size(42.dp).background(if (accent) palette.primary else palette.background, RoundedCornerShape(13.dp)),
                contentAlignment = Alignment.Center) {
                if (product != null) ProductLogo(product, Modifier.size(30.dp))
                else Icon(painterResource(icon), null, Modifier.size(23.dp), if (accent) palette.onPrimary else palette.primary)
            }
            Column(Modifier.weight(1f)) {
                Text(title, fontWeight = titleWeight, fontSize = 16.sp, maxLines = 2, overflow = TextOverflow.Ellipsis)
                if (subtitle != null) Text(subtitle, fontSize = 13.sp, color = palette.onSurfaceVariant)
            }
            if (detail.isNotBlank()) Text(detail, fontSize = 15.sp, color = palette.onSurfaceVariant)
            if (state.isNotBlank() && state != "idle") TaskState(state)
            if (archive != null) TextButton(onClick = archive, contentPadding = PaddingValues(4.dp)) {
                Text(if (archived) "恢复" else "归档")
            }
            if (logout != null) TextButton(onClick = logout, contentPadding = PaddingValues(4.dp)) { Text("登出") }
            else if (!enabled || (edit && archived)) Unit
            else if (edit) Icon(Icons.Rounded.Settings, "设置", Modifier.size(19.dp), palette.onSurfaceVariant)
            else Icon(painterResource(R.drawable.chevron), null, Modifier.size(16.dp), palette.onSurfaceVariant)
        }
    }
}

@Composable
internal fun TaskState(state: String) {
    val label = when (state) {
        "accepted" -> "排队中"
        "running" -> "运行中"
        "waiting" -> "等待中"
        "cancelling" -> "停止中"
        "cancelled", "interrupted" -> "已停止"
        "needs_review" -> "待核对"
        "failed" -> "失败"
        "completed" -> "已完成"
        else -> return
    }
    Text(label, color = when (state) {
        "running", "accepted" -> palette.tertiary
        "failed", "needs_review" -> palette.error
        else -> palette.onSurfaceVariant
    }, fontWeight = titleWeight, fontSize = 15.sp)
}

@Composable
internal fun Warning(text: String, model: ChatModel) {
    Row(Modifier.fillMaxWidth().background(palette.errorContainer).padding(start = 14.dp),
        verticalAlignment = Alignment.CenterVertically) {
        Text(text, Modifier.weight(1f).padding(vertical = 8.dp), style = MaterialTheme.typography.bodyMedium,
            color = palette.onErrorContainer, maxLines = 5, overflow = TextOverflow.Ellipsis)
        IconButton(onClick = { model.errorMessage(null) }) { Icon(Icons.Rounded.Close, "关闭提示", tint = palette.onErrorContainer) }
    }
}

@Composable
internal fun EmptyView(text: String) {
    Box(Modifier.fillMaxWidth().padding(30.dp), contentAlignment = Alignment.Center) {
        Text(text, color = palette.onSurfaceVariant, fontSize = 14.sp)
    }
}

@Composable
internal fun MoreButton(title: String, enabled: Boolean, click: () -> Unit) {
    TextButton(onClick = click, enabled = enabled, modifier = Modifier.fillMaxWidth()) { Text(title) }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun Recent(state: Screen, dismiss: () -> Unit, select: (Route) -> Unit) {
    ModalBottomSheet(onDismissRequest = dismiss, containerColor = palette.background) {
        Text("最近对话", Modifier.padding(horizontal = 20.dp), fontSize = 22.sp, fontWeight = titleWeight)
        LazyColumn(contentPadding = PaddingValues(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            items(state.recent) { route ->
                val icon = when (route.page) {
                    Page.Group -> R.drawable.group
                    Page.Agent -> R.drawable.agent
                    else -> R.drawable.terminal
                }
                Shortcut(icon, listOf(route.title, route.subtitle).filter { it.isNotBlank() }.joinToString(" · "), accent = route == state.route) { select(route) }
            }
        }
    }
}
