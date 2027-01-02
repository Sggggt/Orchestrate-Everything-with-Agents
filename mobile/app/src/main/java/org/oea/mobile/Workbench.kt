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

private enum class Section(private val zh: String, private val en: String) {
    Projects("项目", "Projects"), Recent("最近", "Recent"), Inbox("收件箱", "Inbox"),
    Usage("用量", "Usage"), Preferences("设置", "Settings");

    val title get() = usageText(zh, en)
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
        AlertDialog(onDismissRequest = { model.closeContact() }, title = { Text(titleForUi(sender.name, usageText("群成员", "Group member"))) },
            text = { Text(usageText("可以在群聊中联系这位成员。", "You can reach this person in the group chat.")) },
            confirmButton = { TextButton(onClick = { model.closeContact(reply = true) }, enabled = state.online && !route.archived) {
                Text(usageText("在群里回复", "Reply in group"))
            } }, dismissButton = { TextButton(onClick = { model.closeContact() }) { Text(usageText("关闭", "Close")) } })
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
        AlertDialog(onDismissRequest = { leave = false }, title = { Text(usageText("移除这台电脑？", "Remove this computer?")) },
            text = { Text(usageText("仅清除此电脑的配对和草稿。下次连接需要重新配对。",
                "This removes the pairing and drafts for this computer. Pair again to reconnect.")) },
            confirmButton = { TextButton(onClick = { leave = false; model.disconnect() }) { Text(usageText("移除", "Remove"), color = palette.error) } },
            dismissButton = { TextButton(onClick = { leave = false }) { Text(usageText("取消", "Cancel")) } })
    }
    state.panel?.let { Options(it, model) }
    Column(Modifier.widthIn(max = 760.dp).fillMaxSize()) {
        Header(state, model, section, back) {
            inbox = true
            model.refreshInbox()
        }
        if (model.downloading) LinearProgressIndicator(Modifier.fillMaxWidth())
        if (route.remoteOffline && overlay == null) Text(usageText("对方电脑已离线 · 上次同步内容只读", "Host offline · Saved content is read-only"),
            Modifier.fillMaxWidth().background(palette.primaryContainer).padding(10.dp), color = palette.onPrimaryContainer)
        if (route.session != null && model.inboxAccess && overlay == null) {
            model.inbox.firstOrNull { it.project == route.project?.id && it.kind == "workspace" && it.waiting }
                ?.let { item -> TextButton(onClick = { inbox = true }, modifier = Modifier.fillMaxWidth()) {
                    Text(usageText("助手正在等待确认 · ", "Approval needed · ") + item.title, maxLines = 1, overflow = TextOverflow.Ellipsis)
                } }
        }
        if (!state.online) {
            Row(Modifier.fillMaxWidth().background(palette.primaryContainer).padding(horizontal = 16.dp),
                verticalAlignment = Alignment.CenterVertically) {
                val offline = state.phase == Phase.Offline
                if (!offline) CircularProgressIndicator(Modifier.size(16.dp), strokeWidth = 2.dp)
                Text(when (state.phase) {
                    Phase.Offline -> usageText("电脑已离线 · 上次内容只读", "Offline · Saved content is read-only")
                    Phase.Closing -> usageText("正在断开…", "Disconnecting…")
                    else -> usageText("正在重连…", "Reconnecting…")
                }, Modifier.weight(1f).padding(10.dp), color = palette.onPrimaryContainer, fontSize = 14.sp)
                if (offline) TextButton(onClick = model::reconnect) { Text(usageText("重新连接", "Reconnect")) }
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
                    section == Section.Preferences -> Preferences(state, model, checkUpdate) { leave = true }
                    section == Section.Usage && route.page != Page.Usage -> UsageProjects(state, model) { project ->
                        previous = route
                        overlay = null
                        model.open(Route(Page.Usage, project))
                    }
                    route.page == Page.Usage -> UsagePage(state, model)
                    state.leftGroup -> Column(Modifier.fillMaxWidth().padding(24.dp),
                        horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(16.dp)) {
                        Text(usageText("你已退出群聊", "You left this group"))
                        Button({ model.groupMembership(true) }, enabled = state.online && !model.busy && !route.remoteOffline) {
                            Text(usageText("重新加入", "Rejoin"))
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
    var deleting by remember(route.identity()) { mutableStateOf(false) }
    if (deleting) AlertDialog(onDismissRequest = { deleting = false },
        title = { Text(usageText("删除这条对话？", "Delete this conversation?")) },
        confirmButton = { TextButton(onClick = { deleting = false; model.changeProjection("delete") },
            enabled = state.online && !model.busy) { Text(usageText("删除","Delete"), color = palette.error) } },
        dismissButton = { TextButton(onClick = { deleting = false }) { Text(usageText("取消","Cancel")) } })
    val title = when {
        section == Section.Usage -> usageText("用量中心", "Usage")
        section != Section.Projects -> section.title
        route.page == Page.Projects -> "OEA"
        route.page == Page.Sessions -> titleForUi(route.project!!.name, usageText("项目", "Project"))
        else -> route.title
    }
    val context = when {
        section == Section.Usage && !model.fullUsage -> route.project?.name
        root || route.page == Page.Sessions -> state.host
        route.projected && state.projection != null -> computers(state.projection!!.host, state.host)
        route.page == Page.Dialogs -> route.project?.name
        else -> route.session?.name
    }
    Row(Modifier.fillMaxWidth().padding(horizontal = 12.dp, vertical = 8.dp).heightIn(min = 48.dp),
        verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
        if (root) Image(painterResource(R.drawable.mark), null, Modifier.padding(6.dp).size(30.dp))
        else IconButton(onClick = back) { Icon(Icons.AutoMirrored.Rounded.ArrowBack, usageText("返回", "Back")) }
        if (route.page == Page.Thread) state.providerInfo?.let { ProductLogo(it, Modifier.size(27.dp)) }
        Column(Modifier.weight(1f).padding(horizontal = 3.dp)) {
            Text(title, fontSize = if (root) 21.sp else 17.sp, fontWeight = titleWeight,
                maxLines = 1, overflow = TextOverflow.Ellipsis)
            if (!context.isNullOrBlank() && context != title)
                Text(titleForUi(context, usageText("已连接", "Connected")), color = palette.onSurfaceVariant, fontSize = 12.sp,
                    maxLines = if (route.projected) 2 else 1, overflow = TextOverflow.Ellipsis)
        }
        if (route.handoff || state.projection?.controller != null) {
            val available = state.handoffState == "available"
            val mine = state.handoffState == "self"
            FilledTonalButton(onClick = model::changeControl, enabled = state.online && !model.busy &&
                !route.archived && (!route.handoff || available || mine),
                contentPadding = PaddingValues(horizontal = 12.dp), shape = RoundedCornerShape(12.dp)) {
                Text(when {
                    !route.handoff -> usageText("收回控制", "Reclaim")
                    mine -> usageText("交还控制", "Release")
                    else -> usageText("接管", "Take over")
                }, maxLines = 1, fontSize = 13.sp)
            }
        } else if (route.page == Page.Thread && state.canChat && !state.joined) {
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
            IconButton(onClick = {
                when {
                    section == Section.Inbox -> model.refreshInbox()
                    route.page == Page.Usage -> model.loadUsage(state.days, true)
                    else -> model.refresh()
                }
            }, enabled = state.online && !state.loading) { Icon(Icons.Rounded.Refresh, usageText("刷新", "Refresh")) }
        }
        if (section == Section.Projects && route.page != Page.Projects) Box {
            IconButton(onClick = { menu = true }) { Icon(Icons.Rounded.MoreVert, usageText("更多操作", "More actions")) }
            DropdownMenu(expanded = menu, onDismissRequest = { menu = false }, containerColor = palette.surface) {
                if (route.isChat) {
                    DropdownMenuItem(text = { Text(usageText("刷新","Refresh")) }, enabled = state.online && !state.loading,
                        onClick = { menu = false; model.refresh() })
                    if (model.supportsChildren && state.children.isNotEmpty())
                        DropdownMenuItem(text = { Text(usageText("子任务 · ${state.children.size}", "Subagents · ${state.children.size}")) }, enabled = state.online,
                            onClick = { menu = false; model.viewChild(state.children.first()) })
                    if (model.inboxAccess) DropdownMenuItem(text = { Text(usageText("收件箱", "Inbox")) }, onClick = { menu = false; inbox() })
                }
                if (route.page == Page.Agent) {
                    for (file in state.feed.artifacts) DropdownMenuItem(
                        text = { Text(usageText("下载 ", "Download ") + file.name) },
                        enabled = state.online && !route.remoteOffline && !model.downloading,
                        onClick = { menu = false; model.download(file) })
                }
                if (route.page == Page.Thread) {
                    if ((model.canProject || route.handoff) && state.canChat)
                        DropdownMenuItem(text = { Text(usageText("审阅 Git 变更", "Review Git changes")) },
                            enabled = state.online, onClick = { menu = false; model.panel(Panel.GitReview) })
                    state.projection?.let { tool ->
                        if (tool.workspace != null) DropdownMenuItem(text = { Text(usageText("工作环境","Workspace")) },
                            enabled = state.online, onClick = { menu = false; model.panel(Panel.Workspace(tool)) })
                        if (!route.archived && tool.controller == null && (tool.available || tool.signedOut)) DropdownMenuItem(
                            text = { Text(if (tool.signedOut) usageText("恢复会话","Resume conversation")
                                else usageText("登出会话","Sign out of conversation")) },
                            enabled = state.online && !model.busy && !state.feed.task.running,
                            onClick = { menu = false; model.changeProjection(if (tool.signedOut) "resume" else "logout") })
                        if (!route.archived && tool.controller == null) DropdownMenuItem(text = { Text(usageText("删除对话","Delete conversation"), color = palette.error) },
                            enabled = state.online && !model.busy, onClick = { menu = false; deleting = true })
                    }
                    if (model.managesProviders) {
                        DropdownMenuItem(text = { Text(usageText("新建对话", "New chat")) }, enabled = state.online && !model.busy && !route.archived,
                            onClick = { menu = false; model.createProvider() })
                        for (mode in state.providerInfo?.launchModes.orEmpty())
                            DropdownMenuItem(text = { Text(usageText("新建 ${mode.name} 对话", "New ${mode.name} chat")) },
                                enabled = state.online && !model.busy && !route.archived,
                                onClick = { menu = false; model.panel(Panel.Launch(mode)) })
                        if (!state.joined) DropdownMenuItem(text = { Text(usageText("选择群聊账号", "Choose a group account")) },
                            enabled = state.online && !model.busy && !route.archived,
                            onClick = { menu = false; model.joinGroup(true) })
                        if (state.joined && route.target?.loginId != null)
                            DropdownMenuItem(text = { Text(usageText("退出账号", "Sign out")) }, enabled = state.online && !model.busy && !route.archived,
                                onClick = { menu = false; model.logoutProvider(route.target) })
                    }
                    if (state.joined && state.canChat) DropdownMenuItem(text = { Text(usageText("退出群聊","Leave group"), color = palette.error) },
                        enabled = state.online && !model.busy && !state.feed.task.running && !route.archived,
                        onClick = { menu = false; model.leaveGroup() })
                }
                if (model.canLeaveGroup && !state.leftGroup)
                    DropdownMenuItem(text = { Text(usageText("退出群聊", "Leave group"), color = palette.error) },
                        enabled = state.online && !model.busy && !route.archived, onClick = { menu = false; model.groupMembership(false) })
                if (route.project != null) {
                    DropdownMenuItem(text = { Text(usageText("切换项目", "Switch project")) }, onClick = { menu = false; model.open(Route()) })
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
private fun Preferences(state: Screen, model: ChatModel, checkUpdate: () -> Unit, leave: () -> Unit) {
    val context = androidx.compose.ui.platform.LocalContext.current
    val version = remember(context) { context.packageManager.getPackageInfo(context.packageName, 0).versionName.orEmpty() }
    LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(18.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp)) {
        item { Text(usageText("当前电脑", "Connected computer"), style = MaterialTheme.typography.titleMedium) }
        item {
            Surface(shape = cardShape, color = palette.surface) {
                Row(Modifier.fillMaxWidth().padding(16.dp), verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                    Column(Modifier.weight(1f)) {
                        Text(state.host, fontWeight = titleWeight, maxLines = 2, overflow = TextOverflow.Ellipsis)
                        Text(if (state.online) usageText("已连接", "Connected") else usageText("离线", "Offline"), color = if (state.online) palette.tertiary else palette.onSurfaceVariant,
                            style = MaterialTheme.typography.bodySmall)
                    }
                    FilledTonalButton(onClick = model::switchComputer) { Text(usageText("切换电脑", "Switch computer")) }
                }
            }
        }
        item { LanguagePicker() }
        item { Shortcut(R.drawable.note, usageText("检查更新", "Check for updates"), subtitle = "OEA " + version) { checkUpdate() } }
        item { TextButton(onClick = leave, enabled = state.phase != Phase.Closing) { Text(usageText("移除此电脑", "Remove this computer"), color = palette.error) } }
    }
}

@Composable
private fun UsageProjects(state: Screen, model: ChatModel, open: (Entry) -> Unit) {
    LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(18.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        item { Text(usageText("选择项目", "Choose a project"), style = MaterialTheme.typography.titleMedium) }
        items(state.directory.items, key = { it.id }) { row -> Shortcut(R.drawable.folder, row.name) { open(row.entry) } }
        if (state.directory.cursor != null) item { MoreButton(usageText("加载更多", "Load more"), !state.loading) { model.refresh(true) } }
        if (state.loaded && state.directory.items.isEmpty()) item { EmptyView(usageText("暂无可查看的项目", "No projects available")) }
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
private fun ProviderPicker(model: ChatModel, dismiss: () -> Unit, open: (Item) -> Unit) {
    val state = model.screen
    val tools = if (model.canProject) model.remoteTools else emptyList()
    val computers = (tools + state.projections).distinctBy { it.computer }
    var selected by remember { mutableStateOf("") }
    ModalBottomSheet(onDismissRequest = dismiss, containerColor = palette.surface) {
        Text(usageText("其他 Agent", "Other agents"), fontWeight = titleWeight, fontSize = 20.sp, modifier = Modifier.padding(horizontal = 20.dp))
        if (computers.isNotEmpty()) Row(Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()).padding(horizontal = 20.dp),
            horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            FilterChip(selected.isBlank(), { selected = "" }, label = { Text(state.host) })
            for (device in computers) FilterChip(selected == device.computer, { selected = device.computer }, label = { Text(device.host) })
        }
        if (selected.isBlank() && state.providers.isEmpty()) Text(usageText("暂无可用工具", "No tools available"), Modifier.padding(20.dp))
        LazyColumn(Modifier.navigationBarsPadding().padding(vertical = 12.dp)) {
            if (selected.isNotBlank()) {
                items(tools.filter { it.computer == selected }) { tool ->
                    val enabled = state.online && tool.available && !state.route.archived && !model.busy
                    ListItem(headlineContent = { Text(tool.name, fontWeight = titleWeight) },
                        leadingContent = { Icon(Icons.Rounded.Add, null) },
                        supportingContent = { if (!tool.available) Text(projectionReason(tool.reason)) },
                        modifier = Modifier.clickable(enabled = enabled) { dismiss(); model.panel(Panel.Workspace(tool)) })
                }
                items(state.projections.filter { it.computer == selected }.asReversed()) { chat ->
                    val date = java.text.DateFormat.getDateTimeInstance(java.text.DateFormat.SHORT, java.text.DateFormat.SHORT, AppLanguage.locale)
                    ListItem(headlineContent = { Text(chat.name, fontWeight = titleWeight) },
                        leadingContent = { Icon(painterResource(R.drawable.history), null) },
                        supportingContent = { Text(date.format(java.util.Date(chat.created))) },
                        trailingContent = { Icon(painterResource(R.drawable.chevron), null) },
                        modifier = Modifier.clickable(enabled = state.online) { dismiss(); model.openProjection(chat) })
                }
            } else items(state.providers) { product ->
                ListItem(headlineContent = { Text(product.name, fontWeight = titleWeight) },
                    leadingContent = { ProductLogo(product, Modifier.size(32.dp)) },
                    supportingContent = { if (!product.available) Text(usageText("暂不可用", "Unavailable")) },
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
        val action = if (row.entry.archived) usageText("恢复", "Restore") else usageText("归档", "Archive")
        val detail = if (row.entry.archived) usageText("恢复后可继续使用。", "Restore this session to continue.") else usageText("归档后会话只读，历史消息与文件会保留。", "Archived sessions are read-only. Messages and files are kept.")
        AlertDialog(onDismissRequest = { archive = null }, title = { Text(usageText("$action「${titleForUi(row.name)}」？", "$action “${titleForUi(row.name)}”?")) },
            text = { Text(detail) }, confirmButton = {
                TextButton(onClick = { archive = null; model.archive(row) }, enabled = state.online && !model.busy) { Text(action) }
            }, dismissButton = { TextButton(onClick = { archive = null }) { Text(usageText("取消", "Cancel")) } })
    }
    var search by rememberSaveable { mutableStateOf("") }
    var choose by remember { mutableStateOf(false) }
    if (choose) ProviderPicker(model, { choose = false }) { product ->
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
                    Page.Dialogs -> usageText("对话", "Conversations")
                    Page.Providers -> usageText("私聊", "Private chat")
                    else -> route.title
                }
                Text(heading, Modifier.weight(1f), fontSize = 23.sp, fontWeight = FontWeight.Bold,
                    maxLines = 1, overflow = TextOverflow.Ellipsis)
                if (page == Page.Providers && !route.archived)
                    TextButton(onClick = { model.panel(Panel.Accounts(manage = true)) },
                        enabled = state.online && !model.busy) { Text(usageText("群聊账号", "Group accounts")) }
                if (route.archived) Text(usageText("只读", "Read-only"), color = palette.onSurfaceVariant, fontSize = 14.sp)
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
                        Text(if (page == Page.Sessions) usageText("新建会话", "New session") else usageText("新建对话", "New chat"), maxLines = 1)
                    }
                }
            }
        }
        if (page == Page.Projects && model.sharedProjects.isNotEmpty()) {
            item { Text(usageText("其他电脑共享的项目", "Shared projects"), fontWeight = titleWeight) }
            items(model.sharedProjects) { project ->
                Shortcut(R.drawable.folder, project.name, if (project.archived) usageText("离线", "Offline") else "",
                    enabled = state.online) { model.open(route.open(project)) }
            }
            item { Text(usageText("当前电脑", "Connected computer"), fontWeight = titleWeight) }
        }
        if (page == Page.Providers) {
            val ready = state.providerInfo?.available == true
            if (state.loaded && !ready) item {
                val detail = state.providerInfo?.detail.orEmpty()
                Text(if (detail.contains("目录")) usageText("请先在电脑的项目设置中选择文件夹。", "Choose a folder in project settings on the computer first.") else usageText("请在电脑上安装并登录 ${route.providerName}。", "Install ${route.providerName} on the computer and sign in."),
                    color = palette.onSurfaceVariant)
            }
            if (ready && !route.archived) items(state.providerInfo?.launchModes.orEmpty()) { mode ->
                OutlinedButton(onClick = { model.panel(Panel.Launch(mode)) }, enabled = state.online && !model.busy,
                    modifier = Modifier.fillMaxWidth()) {
                    Icon(Icons.Rounded.Add, null, Modifier.size(17.dp))
                    Text(usageText(" 新建 ${mode.name} 对话", " New ${mode.name} chat"))
                }
            }
        }
        if (page == Page.Dialogs) {
            item { Shortcut(R.drawable.group, usageText("群聊","Group chat"), accent = true) { model.open(route.copy(page = Page.Group)) } }
            if (model.managesProviders || model.canProject && (model.remoteTools.isNotEmpty() || state.projections.isNotEmpty())) item {
                Shortcut(R.drawable.terminal, usageText("其他 Agent", "Other agents"), enabled = state.online,
                    subtitle = state.providers.take(3).joinToString(" · ") { it.name }.ifBlank { null }) { choose = true }
            }
            if (model.sharedTools) {
                items(state.sharedChats) { chat ->
                    Shortcut(R.drawable.terminal, chat.name, enabled = state.online,
                        subtitle = if (chat.handoff) usageText("可接管的对话", "Shared conversation") else null) { model.sharedConversation(chat) }
                }
                items(state.tools) { tool ->
                    OutlinedButton({ model.sharedConversation(tool, true) }, enabled = state.online && !model.busy && !route.archived,
                        modifier = Modifier.fillMaxWidth()) { Text(usageText("新建 ${tool.name} 对话", "New ${tool.name} conversation")) }
                }
            }
            if (list.items.isNotEmpty()) item {
                Text(usageText("我的对话", "My chats"), fontWeight = titleWeight, fontSize = 15.sp, color = palette.onSurfaceVariant,
                    modifier = Modifier.padding(top = 8.dp))
            }
        }
        if (list.items.size > 6 || search.isNotBlank()) item {
            SearchField(search) { search = it }
        }
        items(rows, key = { it.id }) { row ->
            val stateLabel = when {
                page == Page.Providers -> if (row.loggedIn) usageText("已入群", "In group") else if (row.entry.loginId != null) usageText("私聊", "Private chat") else usageText("历史", "History")
                row.readOnly -> usageText("只读", "Read-only")
                row.entry.archived -> usageText("已归档", "Archived")
                row.kind == "manager" -> usageText("负责人", "Manager")
                else -> ""
            }
            val icon = when (page) {
                Page.Projects -> R.drawable.folder
                Page.Sessions -> R.drawable.note
                Page.Providers -> R.drawable.terminal
                else -> R.drawable.agent
            }
            val subtitle = if (page == Page.Providers) {
                val date = java.text.SimpleDateFormat("MM-dd HH:mm", AppLanguage.locale)
                date.format(java.util.Date(row.updatedAt))
            } else null
            Shortcut(icon, if (page == Page.Providers) row.name else titleForUi(row.name), stateLabel, row.state,
                product = if (page == Page.Providers) state.providerInfo else null,
                subtitle = subtitle,
                logout = if (page == Page.Providers && row.loggedIn && row.entry.loginId != null &&
                    !route.archived && state.online && !model.busy) ({ model.logoutProvider(row.entry) }) else null,
                archive = if (page == Page.Sessions && model.managesSessions && !row.readOnly && state.online)
                    ({ archive = row }) else null, archived = row.entry.archived, enabled = !row.readOnly &&
                    (page != Page.Providers || (state.online && !model.busy && state.providerInfo?.available == true &&
                        (!route.archived || row.entry.loginId != null)))) {
                if (page == Page.Providers) model.reopenProvider(row.entry) else model.open(route.open(row.entry))
            }
        }
        if (list.cursor != null) item {
            MoreButton(usageText("加载更多", "Load more"), state.online && !state.loading) { model.refresh(true) }
        }
        if (page == Page.Providers && list.otherChats.isNotEmpty() && search.isBlank()) {
            if (rows.isEmpty()) item {
                Text(usageText("暂无私聊", "No private chats"), color = palette.onSurfaceVariant)
            }
            item { Text(usageText("其他会话", "Other sessions"), fontWeight = titleWeight, modifier = Modifier.padding(top = 12.dp)) }
            items(list.otherChats) { group ->
                Shortcut(R.drawable.group, "${group.project.name} / ${group.session.name}",
                    subtitle = group.detail, enabled = state.online && !model.busy) {
                    model.open(route.copy(project = group.project, session = group.session))
                }
            }
        } else if (rows.isEmpty() && state.loaded && !(page == Page.Providers && state.providerInfo?.available != true)) item {
            EmptyView(if (search.isNotBlank()) usageText("没有匹配结果", "No matches") else when (page) {
                Page.Projects -> usageText("暂无项目", "No projects yet")
                Page.Sessions -> usageText("暂无会话", "No sessions yet")
                Page.Dialogs -> usageText("暂无对话", "No chats yet")
                else -> usageText("暂无对话", "No chats yet")
            })
        }
    }
}

@Composable
internal fun SearchField(text: String, change: (String) -> Unit) {
    OutlinedTextField(value = text, onValueChange = change, modifier = Modifier.fillMaxWidth(), singleLine = true,
        leadingIcon = { Icon(Icons.Rounded.Search, null) }, placeholder = { Text(usageText("搜索", "Search")) },
        shape = RoundedCornerShape(16.dp), trailingIcon = {
            if (text.isNotEmpty()) IconButton({ change("") }) { Icon(Icons.Rounded.Close, usageText("清除", "Clear")) }
        })
}

@Composable
internal fun Shortcut(
    icon: Int, title: String, detail: String = "", state: String = "", accent: Boolean = false,
    subtitle: String? = null, logout: (() -> Unit)? = null,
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
                IconButton(onClick = { showActions = true }) { Icon(Icons.Rounded.MoreVert, usageText("更多操作", "More actions"), tint = palette.onSurfaceVariant) }
                DropdownMenu(showActions, { showActions = false }, containerColor = palette.surface) {
                    archive?.let { action ->
                        DropdownMenuItem(text = { Text(if (archived) usageText("恢复", "Restore") else usageText("归档", "Archive")) },
                            onClick = { showActions = false; action() })
                    }
                    logout?.let { action ->
                        DropdownMenuItem(text = { Text(usageText("退出账号", "Sign out")) }, onClick = { showActions = false; action() })
                    }
                }
            } else if (enabled && !archived) {
                Icon(painterResource(R.drawable.chevron), null, Modifier.size(15.dp), palette.onSurfaceVariant)
            }
        }
    }
}

@Composable
internal fun TaskState(state: String) {
    val label = when (state) {
        "accepted" -> usageText("排队中", "Queued")
        "running" -> usageText("运行中", "Running")
        "waiting" -> usageText("等待中", "Waiting")
        "cancelling" -> usageText("停止中", "Stopping")
        "cancelled", "interrupted" -> usageText("已停止", "Stopped")
        "needs_review" -> usageText("待核对", "Needs review")
        "failed" -> usageText("失败", "Failed")
        "completed" -> usageText("已完成", "Completed")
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
        Text(hostHint(text), Modifier.weight(1f).padding(vertical = 8.dp), style = MaterialTheme.typography.bodyMedium,
            color = palette.onErrorContainer, maxLines = 5, overflow = TextOverflow.Ellipsis)
        IconButton(onClick = { model.errorMessage(null) }) { Icon(Icons.Rounded.Close, usageText("关闭提示", "Dismiss"), tint = palette.onErrorContainer) }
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
        if (state.recent.isEmpty()) item { EmptyView(usageText("暂无最近对话", "No recent conversations")) }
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
