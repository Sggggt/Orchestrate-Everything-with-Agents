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
import androidx.compose.ui.semantics.Role
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.selectableGroup
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.saveable.rememberSaveableStateHolder
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.delay

internal val palette @Composable get() = MaterialTheme.colorScheme
internal val titleWeight = FontWeight.SemiBold
internal val cardShape = RoundedCornerShape(16.dp)

private enum class Section(val title: String) {
    Projects("项目"), Recent("最近"), Inbox("收件箱"), Usage("用量"), Preferences("设置")
}

@Composable
internal fun Workbench(state: Screen, model: ChatModel, checkUpdate: () -> Unit) {
    val route = state.route
    var leave by remember { mutableStateOf(false) }
    val holder = key(model.activeId) { rememberSaveableStateHolder() }
    var previous by remember(model.activeId) { mutableStateOf<Route?>(null) }
    var overlay by rememberSaveable(model.activeId, route.identity()) { mutableStateOf<Section?>(null) }
    val section = overlay ?: if (route.page == Page.Usage) Section.Usage else Section.Projects
    val home = previous?.takeIf { last ->
        val project = last.project
        project?.computer == null || model.sharedProjects.any { it.id == project.id && it.computer == project.computer }
    } ?: route.back()
    val toProjects: () -> Unit = {
        overlay = null
        if (route.page == Page.Usage) model.open(home)
    }
    val navigate: (Section) -> Unit = { destination ->
        when (destination) {
            Section.Projects -> if (section == Section.Projects) model.open(Route()) else toProjects()
            Section.Usage -> {
                if (route.page == Page.Usage) overlay = null
                else if (model.fullUsage || route.project != null) {
                    previous = route
                    overlay = null
                    model.open(Route(Page.Usage, route.project?.takeIf { it.computer == null }))
                } else overlay = Section.Usage
            }
            Section.Inbox -> { overlay = destination; model.refreshInbox() }
            else -> overlay = destination
        }
    }
    val back: () -> Unit = {
        if (overlay != null) overlay = null
        else if (route.page == Page.Usage) toProjects()
        else model.open(route.back())
    }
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
    BackHandler((route.page != Page.Projects || overlay != null) && state.panel == null) { back() }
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
    state.panel?.let { Options(it, model) }
    Column(Modifier.widthIn(max = 760.dp).fillMaxSize()) {
        Header(state, model, section, back) {
            inbox = true
            model.refreshInbox()
        }
        if (route.remoteOffline && overlay == null) Text("对方电脑已离线 · 上次同步内容只读",
            Modifier.fillMaxWidth().background(palette.primaryContainer).padding(10.dp), color = palette.onPrimaryContainer)
        if (route.session != null && model.inboxAccess && overlay == null) {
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
        val surface = section.name + "/" + route.identity().joinToString("/")
        EnterContent(surface, Modifier.fillMaxWidth().weight(1f)) {
            if (route.isChat && overlay == null && !state.leftGroup) {
                key(surface) { Conversation(state, model) }
            } else holder.SaveableStateProvider(surface) {
                when {
                    section == Section.Inbox && model.inboxAccess -> InboxContent(model)
                    section == Section.Recent -> Recent(state) { next -> overlay = null; model.openRecent(next) }
                    section == Section.Preferences -> Preferences(state, model, checkUpdate, { leave = true }) {
                        overlay = null
                        model.open(it)
                    }
                    section == Section.Usage && route.page != Page.Usage -> UsageProjects(state, model) { project ->
                        previous = route
                        overlay = null
                        model.open(Route(Page.Usage, project))
                    }
                    route.page == Page.Usage -> UsagePage(state, model)
                    state.leftGroup -> Column(Modifier.fillMaxWidth().padding(24.dp),
                        horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(16.dp)) {
                        Text("你已退出群聊")
                        Button({ model.groupMembership(true) }, enabled = state.online && !model.busy && !route.remoteOffline) {
                            Text("重新加入")
                        }
                    }
                    else -> DirectoryPage(state, model)
                }
            }
            if (overlay == null && route.page != Page.Usage && state.loading && !state.loaded) {
                var delayed by remember { mutableStateOf(false) }
                LaunchedEffect(Unit) { delay(120); delayed = true }
                if (delayed) LinearProgressIndicator(Modifier.fillMaxWidth())
            }
        }
        if (!route.isChat) Navigation(section, model, navigate)
    }
}

@Composable
private fun Header(state: Screen, model: ChatModel, section: Section, back: () -> Unit,
                   inbox: () -> Unit) {
    val route = state.route
    val root = section != Section.Projects || route.page == Page.Projects
    var menu by remember(section, route.identity()) { mutableStateOf(false) }
    val title = when {
        section == Section.Usage -> usageText("用量中心", "Usage")
        section != Section.Projects -> section.title
        route.page == Page.Projects -> "OEA"
        route.page == Page.Sessions -> titleForUi(route.project!!.name, "项目")
        else -> route.title
    }
    val context = when {
        section == Section.Usage && !model.fullUsage -> route.project?.name
        root || route.page == Page.Sessions -> state.host
        route.page == Page.Dialogs || route.page == Page.Settings -> route.project?.name
        else -> route.session?.name
    }
    Row(Modifier.fillMaxWidth().padding(horizontal = 12.dp, vertical = 8.dp).heightIn(min = 48.dp),
        verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
        if (root) Image(painterResource(R.drawable.mark), null, Modifier.padding(6.dp).size(30.dp))
        else IconButton(onClick = back) { Icon(Icons.AutoMirrored.Rounded.ArrowBack, "返回") }
        if (route.page == Page.Thread) state.providerInfo?.let { ProductLogo(it, Modifier.size(27.dp)) }
        Column(Modifier.weight(1f).padding(horizontal = 3.dp)) {
            Text(title, fontSize = if (root) 21.sp else 17.sp, fontWeight = titleWeight,
                maxLines = 1, overflow = TextOverflow.Ellipsis)
            if (!context.isNullOrBlank() && context != title)
                Text(titleForUi(context, "已连接"), color = palette.onSurfaceVariant, fontSize = 12.sp,
                    maxLines = 1, overflow = TextOverflow.Ellipsis)
        }
        if (route.page == Page.Thread && !route.archived && !state.joined) {
            FilledTonalButton(onClick = { model.joinGroup() }, enabled = state.online && !model.busy,
                contentPadding = PaddingValues(horizontal = 12.dp), shape = RoundedCornerShape(12.dp)) {
                Text(usageText("加入群聊", "Join group"), maxLines = 1, fontSize = 13.sp)
            }
        }
        if (!route.isChat && section != Section.Preferences && section != Section.Recent) {
            if (section == Section.Usage && model.fullUsage) {
                IconButton(onClick = { model.usageSettings() }, enabled = state.online) {
                    Icon(Icons.Rounded.Settings, usageText("用量设置","Usage settings"))
                }
            }
            if (section == Section.Projects && route.page == Page.Sessions && route.project?.computer == null) {
                IconButton(onClick = { model.open(Route(Page.Settings, route.project)) }) {
                    Icon(painterResource(R.drawable.agent), "管理智能体", Modifier.size(22.dp))
                }
            }
            IconButton(onClick = {
                when {
                    section == Section.Inbox -> model.refreshInbox()
                    route.page == Page.Usage -> model.loadUsage(state.days, true)
                    else -> model.refresh()
                }
            }, enabled = state.online && !state.loading) { Icon(Icons.Rounded.Refresh, "刷新") }
        }
        if (section == Section.Projects && route.page != Page.Projects) Box {
            IconButton(onClick = { menu = true }) { Icon(Icons.Rounded.MoreVert, "更多操作") }
            DropdownMenu(expanded = menu, onDismissRequest = { menu = false }, containerColor = palette.surface) {
                if (route.isChat) {
                    DropdownMenuItem(text = { Text("刷新") }, enabled = state.online && !state.loading,
                        onClick = { menu = false; model.refresh() })
                    if (model.supportsChildren && state.children.isNotEmpty())
                        DropdownMenuItem(text = { Text("子任务 · ${state.children.size}") }, enabled = state.online,
                            onClick = { menu = false; model.viewChild(state.children.first()) })
                    if (model.inboxAccess) DropdownMenuItem(text = { Text("收件箱") }, onClick = { menu = false; inbox() })
                }
                if (route.page == Page.Thread) {
                    if (model.managesProviders) {
                        DropdownMenuItem(text = { Text("新建对话") }, enabled = state.online && !model.busy && !route.archived,
                            onClick = { menu = false; model.createProvider() })
                        for (mode in state.providerInfo?.launchModes.orEmpty())
                            DropdownMenuItem(text = { Text("新建 ${mode.name} 对话") },
                                enabled = state.online && !model.busy && !route.archived,
                                onClick = { menu = false; model.panel(Panel.Launch(mode)) })
                        if (!state.joined) DropdownMenuItem(text = { Text("选择群聊账号") },
                            enabled = state.online && !model.busy && !route.archived,
                            onClick = { menu = false; model.joinGroup(true) })
                        if (state.joined && route.target?.loginId != null)
                            DropdownMenuItem(text = { Text("退出账号") }, enabled = state.online && !model.busy && !route.archived,
                                onClick = { menu = false; model.logoutProvider(route.target) })
                    }
                    if (state.joined) DropdownMenuItem(text = { Text("退出群聊", color = palette.error) },
                        enabled = state.online && !model.busy && !state.feed.task.running && !route.archived,
                        onClick = { menu = false; model.leaveGroup() })
                }
                if (model.canLeaveGroup && !state.leftGroup)
                    DropdownMenuItem(text = { Text("退出群聊", color = palette.error) },
                        enabled = state.online && !model.busy && !route.archived, onClick = { menu = false; model.groupMembership(false) })
                if (route.project != null) {
                    if (route.project.computer == null && route.page !in setOf(Page.Settings, Page.Sessions))
                        DropdownMenuItem(text = { Text("管理智能体") }, onClick = {
                            menu = false
                            model.open(Route(Page.Settings, route.project))
                        })
                    DropdownMenuItem(text = { Text("切换项目") }, onClick = { menu = false; model.open(Route()) })
                }
            }
        }
    }
}

@Composable
private fun Navigation(section: Section, model: ChatModel, select: (Section) -> Unit) {
    // Destinations depend only on the paired computer's grants, never on the current project.
    val tabs = Section.entries.filter { tab -> when(tab) {
        Section.Usage -> model.usageAccess
        Section.Inbox -> model.inboxAccess
        else -> true
    } }
    Surface(color = palette.surface) {
        Column {
            HorizontalDivider(color = palette.outlineVariant)
            Row(Modifier.fillMaxWidth().selectableGroup().padding(horizontal = 8.dp, vertical = 6.dp)) {
                for (tab in tabs) {
                    val selected = tab == section
                    val tint = if (selected) palette.primary else palette.onSurfaceVariant
                    Column(Modifier.weight(1f).clip(cardShape).selectable(selected, role = Role.Tab) { select(tab) }
                        .padding(vertical = 2.dp), horizontalAlignment = Alignment.CenterHorizontally,
                        verticalArrangement = Arrangement.spacedBy(2.dp)) {
                        Box(Modifier.width(48.dp).height(30.dp).clip(CircleShape)
                            .background(if (selected) palette.primaryContainer else Color.Transparent), contentAlignment = Alignment.Center) {
                            when(tab) {
                                Section.Inbox -> BadgedBox(badge = {
                                    if (model.unread > 0) Badge { Text(if (model.unread > 99) "99+" else model.unread.toString()) }
                                }) { Icon(Icons.Rounded.Email, null, Modifier.size(21.dp), tint) }
                                Section.Preferences -> Icon(Icons.Rounded.Settings, null, Modifier.size(21.dp), tint)
                                else -> Icon(painterResource(when(tab) {
                                    Section.Projects -> R.drawable.folder
                                    Section.Usage -> R.drawable.usage
                                    else -> R.drawable.history
                                }), null, Modifier.size(21.dp), tint)
                            }
                        }
                        Text(tab.title, color = tint, fontSize = 12.sp, style = MaterialTheme.typography.labelMedium,
                            fontWeight = if (selected) titleWeight else FontWeight.Normal, maxLines = 1)
                    }
                }
            }
        }
    }
}

@Composable
private fun Preferences(state: Screen, model: ChatModel, checkUpdate: () -> Unit, leave: () -> Unit, open: (Route) -> Unit) {
    val project = state.route.project
    val context = androidx.compose.ui.platform.LocalContext.current
    val version = remember(context) { context.packageManager.getPackageInfo(context.packageName, 0).versionName.orEmpty() }
    LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(18.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp)) {
        item { Text("当前电脑", style = MaterialTheme.typography.titleMedium) }
        item {
            Surface(shape = cardShape, color = palette.surface) {
                Row(Modifier.fillMaxWidth().padding(16.dp), verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                    Column(Modifier.weight(1f)) {
                        Text(state.host, fontWeight = titleWeight, maxLines = 2, overflow = TextOverflow.Ellipsis)
                        Text(if (state.online) "已连接" else "离线", color = if (state.online) palette.tertiary else palette.onSurfaceVariant,
                            style = MaterialTheme.typography.bodySmall)
                    }
                    FilledTonalButton(onClick = model::switchComputer) { Text("切换电脑") }
                }
            }
        }
        if (project != null && project.computer == null) item {
            Shortcut(R.drawable.agent, "管理智能体", subtitle = titleForUi(project.name)) { open(Route(Page.Settings, project)) }
        }
        item { Shortcut(R.drawable.note, "检查更新", subtitle = "OEA " + version) { checkUpdate() } }
        item { TextButton(onClick = leave, enabled = state.phase != Phase.Closing) { Text("移除此电脑", color = palette.error) } }
    }
}

@Composable
private fun UsageProjects(state: Screen, model: ChatModel, open: (Entry) -> Unit) {
    LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(18.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        item { Text("选择项目", style = MaterialTheme.typography.titleMedium) }
        items(state.directory.items, key = { it.id }) { row -> Shortcut(R.drawable.folder, row.name) { open(row.entry) } }
        if (state.directory.cursor != null) item { MoreButton("加载更多", !state.loading) { model.refresh(true) } }
        if (state.loaded && state.directory.items.isEmpty()) item { EmptyView("暂无可查看的项目") }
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
        Text("外部智能体", fontWeight = titleWeight, fontSize = 20.sp, modifier = Modifier.padding(horizontal = 20.dp))
        if (items.isEmpty()) Text("暂无可用工具", Modifier.padding(20.dp))
        LazyColumn(Modifier.navigationBarsPadding().padding(vertical = 12.dp)) {
            items(items) { product ->
                ListItem(headlineContent = { Text(product.name, fontWeight = titleWeight) },
                    leadingContent = { ProductLogo(product, Modifier.size(32.dp)) },
                    supportingContent = { if (!product.available) Text("暂不可用") },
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
            row.globalAgent -> "这项更改会影响使用它的所有项目。"
            row.entry.archived -> "恢复后可继续使用。"
            page == Page.Sessions -> "归档后会话只读，历史消息与文件会保留。"
            else -> "归档后将无法新建对话，可随时恢复。"
        }
        AlertDialog(onDismissRequest = { archive = null }, title = { Text("$action「${titleForUi(row.name)}」？") },
            text = { Text(detail) }, confirmButton = {
                TextButton(onClick = { archive = null; model.archive(row) }, enabled = state.online && !model.busy) { Text(action) }
            }, dismissButton = { TextButton(onClick = { archive = null }) { Text("取消") } })
    }
    var search by rememberSaveable { mutableStateOf("") }
    var choose by remember { mutableStateOf(false) }
    if (choose) ProviderPicker(state.providers, { choose = false }) { product ->
        choose = false
        model.open(Route(Page.Providers, route.project, route.session, provider = product.id, providerName = product.name))
    }
    val rows = remember(search, list.items) {
        if (search.isBlank()) list.items else list.items.filter { it.name.contains(search, ignoreCase = true) }
    }
    LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(horizontal = 18.dp, vertical = 14.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp)) {
        item {
            Row(Modifier.fillMaxWidth().heightIn(min = 48.dp), verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                val heading = when (page) {
                    Page.Dialogs -> "对话"
                    Page.Providers -> "私聊"
                    Page.Settings -> "管理智能体"
                    else -> route.title
                }
                Text(heading, Modifier.weight(1f), fontSize = 23.sp, fontWeight = FontWeight.Bold,
                    maxLines = 1, overflow = TextOverflow.Ellipsis)
                if (page == Page.Providers && !route.archived)
                    TextButton(onClick = { model.panel(Panel.Accounts(manage = true)) },
                        enabled = state.online && !model.busy) { Text("群聊账号") }
                if (route.archived) Text("只读", color = palette.onSurfaceVariant, fontSize = 14.sp)
                else if (page == Page.Sessions || page == Page.Dialogs ||
                    (page == Page.Providers && state.providerInfo?.available == true)) {
                    Button(onClick = {
                        when (page) {
                            Page.Sessions -> model.panel(Panel.NewSession)
                            Page.Dialogs -> model.panel(Panel.NewAgent)
                            else -> model.createProvider()
                        }
                    }, enabled = state.online && !model.busy, contentPadding = PaddingValues(horizontal = 14.dp),
                        shape = RoundedCornerShape(12.dp)) {
                        if (model.busy) CircularProgressIndicator(Modifier.size(16.dp), strokeWidth = 2.dp)
                        else Icon(Icons.Rounded.Add, null, Modifier.size(17.dp))
                        Spacer(Modifier.width(5.dp))
                        Text(if (page == Page.Sessions) "新建会话" else "新建对话", maxLines = 1)
                    }
                }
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
                    label = { Text(if (archived) "已归档" else "使用中") })
            }
        }
        if (page == Page.Providers) {
            val ready = state.providerInfo?.available == true
            if (state.loaded && !ready) item {
                val detail = state.providerInfo?.detail.orEmpty()
                Text(if (detail.contains("目录")) "请先在电脑的项目设置中选择文件夹。" else "请在电脑上安装并登录 ${route.providerName}。",
                    color = palette.onSurfaceVariant)
            }
            if (ready && !route.archived) items(state.providerInfo?.launchModes.orEmpty()) { mode ->
                OutlinedButton(onClick = { model.panel(Panel.Launch(mode)) }, enabled = state.online && !model.busy,
                    modifier = Modifier.fillMaxWidth()) {
                    Icon(Icons.Rounded.Add, null, Modifier.size(17.dp))
                    Text(" 新建 ${mode.name} 对话")
                }
            }
        }
        if (page == Page.Dialogs) {
            item { Shortcut(R.drawable.group, "群聊", accent = true) { model.open(route.copy(page = Page.Group)) } }
            if (model.managesProviders) item {
                Shortcut(R.drawable.terminal, "外部智能体", enabled = state.online,
                    subtitle = state.providers.take(3).joinToString(" · ") { it.name }.ifBlank { null }) { choose = true }
            }
            if (model.sharedTools) {
                items(state.sharedChats) { chat ->
                    Shortcut(R.drawable.terminal, chat.name, enabled = state.online) { model.sharedConversation(chat) }
                }
                items(state.tools) { tool ->
                    OutlinedButton({ model.sharedConversation(tool, true) }, enabled = state.online && !model.busy && !route.archived,
                        modifier = Modifier.fillMaxWidth()) { Text("新建 ${tool.name} 对话") }
                }
            }
            if (list.items.isNotEmpty()) item {
                Text("我的对话", fontWeight = titleWeight, fontSize = 15.sp, color = palette.onSurfaceVariant,
                    modifier = Modifier.padding(top = 8.dp))
            }
        }
        if (list.items.size > 6 || search.isNotBlank()) item {
            SearchField(search) { search = it }
        }
        items(rows, key = { it.id }) { row ->
            val stateLabel = when {
                page == Page.Providers -> if (row.loggedIn) "已入群" else if (row.entry.loginId != null) "私聊" else "历史"
                row.readOnly -> "只读"
                row.entry.archived -> "已归档"
                row.globalAgent -> "全局"
                page == Page.Settings && !row.available -> "已停用"
                row.kind == "manager" -> "负责人"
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
                date.format(java.util.Date(row.updatedAt))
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
                Text("暂无私聊", color = palette.onSurfaceVariant)
            }
            item { Text("其他会话", fontWeight = titleWeight, modifier = Modifier.padding(top = 12.dp)) }
            items(list.otherChats) { group ->
                Shortcut(R.drawable.group, "${group.project.name} / ${group.session.name}",
                    subtitle = group.detail, enabled = state.online && !model.busy) {
                    model.open(route.copy(project = group.project, session = group.session))
                }
            }
        } else if (rows.isEmpty() && state.loaded && !(page == Page.Providers && state.providerInfo?.available != true)) item {
            EmptyView(if (search.isNotBlank()) "没有匹配结果" else when (page) {
                Page.Projects -> "暂无项目"
                Page.Sessions -> "暂无会话"
                Page.Dialogs -> "暂无对话"
                Page.Settings -> if (route.archivedAgents) "暂无已归档的智能体" else "暂无智能体"
                else -> "暂无对话"
            })
        }
    }
}

@Composable
internal fun SearchField(text: String, change: (String) -> Unit) {
    OutlinedTextField(value = text, onValueChange = change, modifier = Modifier.fillMaxWidth(), singleLine = true,
        leadingIcon = { Icon(Icons.Rounded.Search, null) }, placeholder = { Text("搜索") },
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
    var showActions by remember { mutableStateOf(false) }
    Surface(onClick = onClick, enabled = enabled, shape = cardShape, color = palette.surface,
        border = androidx.compose.foundation.BorderStroke(1.dp, palette.outlineVariant.copy(alpha = .72f))) {
        Row(Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 14.dp),
            verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
            val tint = if (accent) palette.tertiary else palette.primary
            Box(Modifier.size(42.dp).background(if (accent) palette.tertiaryContainer else palette.primaryContainer,
                RoundedCornerShape(13.dp)), contentAlignment = Alignment.Center) {
                if (product != null) ProductLogo(product, Modifier.size(30.dp))
                else Icon(painterResource(icon), null, Modifier.size(22.dp), tint)
            }
            Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(3.dp)) {
                Text(title, style = MaterialTheme.typography.titleMedium, maxLines = 2, overflow = TextOverflow.Ellipsis)
                val meta = listOfNotNull(subtitle, detail.takeIf { it.isNotBlank() }).joinToString(" · ")
                if (meta.isNotBlank()) Text(meta, style = MaterialTheme.typography.bodySmall,
                    maxLines = 2, overflow = TextOverflow.Ellipsis, color = palette.onSurfaceVariant)
                if (state.isNotBlank() && state != "idle") TaskState(state)
            }
            if (archive != null || logout != null) Box {
                IconButton(onClick = { showActions = true }) { Icon(Icons.Rounded.MoreVert, "更多操作", tint = palette.onSurfaceVariant) }
                DropdownMenu(showActions, { showActions = false }, containerColor = palette.surface) {
                    archive?.let { action ->
                        DropdownMenuItem(text = { Text(if (archived) "恢复" else "归档") },
                            onClick = { showActions = false; action() })
                    }
                    logout?.let { action ->
                        DropdownMenuItem(text = { Text("退出账号") }, onClick = { showActions = false; action() })
                    }
                }
            } else if (enabled && !archived) {
                if (edit) Icon(Icons.Rounded.Settings, "设置", Modifier.size(19.dp), palette.onSurfaceVariant)
                else Icon(painterResource(R.drawable.chevron), null, Modifier.size(15.dp), palette.onSurfaceVariant)
            }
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

@Composable
private fun Recent(state: Screen, select: (Route) -> Unit) {
    LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(18.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp)) {
        if (state.recent.isEmpty()) item { EmptyView("暂无最近对话") }
        items(state.recent) { route ->
            val icon = when (route.page) {
                Page.Group -> R.drawable.group
                Page.Agent -> R.drawable.agent
                else -> R.drawable.terminal
            }
            Shortcut(icon, route.title, subtitle = route.subtitle, enabled = state.online || route.remoteOffline) { select(route) }
        }
    }
}
