package org.oea.mobile

import android.content.ClipData
import android.content.ClipboardManager
import android.os.Build
import android.widget.Toast
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalResources
import androidx.compose.animation.core.tween
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.launch
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

@Composable
internal fun Conversation(state: Screen, model: ChatModel) {
    val route = state.route
    val feed = state.feed
    val task = feed.task
    val enabled = state.online && state.loaded && !model.busy && !route.archived && !task.readOnly
    val group = route.page == Page.Group
    val provider = route.page == Page.Thread
    val timeline = remember(feed.messages, provider) { timelineEntries(feed.messages, provider) }
    val saved = if (group) model.groupPosition else null
    val list = rememberLazyListState(saved?.first ?: 0, saved?.second ?: 0)
    val scope = rememberCoroutineScope()
    val bottom by remember { derivedStateOf { !list.canScrollBackward } }
    val references = remember(feed.messages) { if (group) feed.messages.associateBy { it.id } else emptyMap() }
    val latest = feed.messages.lastOrNull()?.id
    val initialTail = remember { mutableStateOf<String?>(null) }
    LaunchedEffect(state.loaded, latest) {
        if (state.loaded && initialTail.value == null) initialTail.value = latest.orEmpty()
    }
    // The list is reversed. Stable message keys keep the reader anchored while older rows are appended.
    LaunchedEffect(list, route.identity()) {
        var requested: Any? = null
        snapshotFlow {
            val info = list.layoutInfo
            val visible = info.visibleItemsInfo
            val end = visible.lastOrNull()?.index ?: -1
            val page = model.screen
            if (list.isScrollInProgress && list.lastScrolledForward && visible.isNotEmpty() &&
                end + visible.size >= info.totalItemsCount - 1 && page.online && !page.loading)
                page.feed.earlier else null
        }.collect { cursor ->
            if (cursor != null && cursor != requested) {
                requested = cursor
                model.refresh(true)
            }
        }
    }
    LaunchedEffect(latest, feed.live.isEmpty(), feed.partial?.id) {
        if (!list.canScrollBackward && !list.isScrollInProgress) list.scrollToItem(0)
    }
    Column(Modifier.fillMaxSize()) {
        if (task.detail.isNotBlank() || (!provider && task.running) ||
            (!task.running && task.state !in listOf("", "idle"))) {
            TaskBanner(task, enabled, model)
        }
        Box(Modifier.weight(1f).fillMaxWidth()) {
            if (feed.messages.isEmpty() && feed.live.isEmpty() && feed.partial == null && state.loaded && feed.earlier == null) {
                Box(Modifier.align(Alignment.Center)) {
                    EmptyView(when {
                        route.archived -> "此处暂无消息"
                        group -> "输入消息，或 @ 成员"
                        task.running -> "正在处理…"
                        provider -> "想让 ${route.providerName} 做什么？"
                        else -> "发消息给${route.title}"
                    })
                }
            }
            LazyColumn(Modifier.fillMaxSize(), state = list, reverseLayout = true,
                contentPadding = PaddingValues(horizontal = 18.dp, vertical = 16.dp),
                verticalArrangement = Arrangement.spacedBy(16.dp)) {
                if (feed.live.isNotEmpty()) item("live") {
                    TranscriptMessage(route, Message("", "assistant", "", feed.live), streaming = true)
                }
                feed.partial?.let { row ->
                    item("message." + row.id) { TranscriptMessage(route, row, streaming = true) }
                }
                items(timeline.asReversed(), key = { "message." + it.first().id }) { entries ->
                    val msg = entries.first()
                    val showArrival = msg.id == latest && initialTail.value != null &&
                        msg.id != initialTail.value && msg.role !in setOf("activity", "tool")
                    Column(if (showArrival) Modifier.animateItem(fadeInSpec = tween(130),
                        placementSpec = null, fadeOutSpec = null) else Modifier, verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    if (provider && msg.isWorkStep) {
                        WorkSteps(route, entries)
                        if (model.supportsChildren) {
                            for (id in entries.flatMap { it.childIds }.distinct()) {
                                val row = state.children.find { it.id == id } ?: continue
                                TextButton({ model.viewChild(row) }, enabled = state.online) { Text("子任务 · ${row.name}") }
                            }
                        }
                    }
                    else TranscriptMessage(route, msg, model = model, reference = references[msg.replyTo],
                        openSender = if (group && msg.sourceKind != "user" && state.online && !route.remoteOffline)
                            ({ model.openSender(msg, list.firstVisibleItemIndex to list.firstVisibleItemScrollOffset) }) else null,
                        reply = if (group && !route.archived) {
                            { model.draft = model.draft.copy(reply = msg) }
                        } else null)
                    }
                }
                if (feed.earlier != null) item("earlier") {
                    FilledTonalButton(onClick = { model.refresh(true) }, enabled = state.online && !state.loading,
                        modifier = Modifier.fillMaxWidth().padding(vertical = 6.dp).heightIn(min = 52.dp)) {
                        Icon(Icons.Rounded.KeyboardArrowUp, null)
                        Text(if (state.loading) "正在加载…" else "更早消息")
                    }
                }
            }
            if (!bottom) SmallFloatingActionButton(
                onClick = { scope.launch { if (list.firstVisibleItemIndex > 5) list.scrollToItem(0) else list.animateScrollToItem(0) } },
                modifier = Modifier.align(Alignment.BottomEnd).padding(12.dp), shape = CircleShape,
                containerColor = palette.surface, contentColor = palette.primary
            ) { Icon(Icons.Rounded.KeyboardArrowDown, "回到最新消息") }
        }
        if (route.archived || task.readOnly) {
            if (!group) ComposerControls(model, false, Modifier.fillMaxWidth().padding(horizontal = 16.dp))
            Text(if (route.remoteOffline) "离线只读" else if (task.readOnly) "对话已在其他窗口打开" else "已归档 · 只读",
                Modifier.align(Alignment.CenterHorizontally).padding(16.dp),
                color = palette.onSurfaceVariant, fontSize = 14.sp)
        } else {
            val providerQuestion = route.page == Page.Thread && task.request.isNotEmpty()
            if (task.request.isNotEmpty()) {
                key(task.request) { Prompt(task, providerQuestion, enabled, model) }
            }
            if (!providerQuestion) {
                if (provider) FollowUps(model, enabled)
                Composer(model, group, enabled)
            }
        }
    }
}

@Composable
private fun TaskBanner(task: Task, enabled: Boolean, model: ChatModel) {
    var expanded by remember(task.detail) { mutableStateOf(false) }
    Row(Modifier.fillMaxWidth().background(palette.surface).padding(horizontal = 16.dp, vertical = 4.dp),
        verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
        if (task.running && task.request.isEmpty())
            CircularProgressIndicator(Modifier.size(14.dp), strokeWidth = 2.dp)
        TaskState(task.state)
        Text(if (task.detail.isBlank()) "" else titleForUi(task.detail, "操作未完成"), Modifier.weight(1f).clickable(enabled = task.detail.isNotEmpty()) { expanded = !expanded },
            color = if (task.state == "failed") palette.error else palette.onSurfaceVariant,
            style = MaterialTheme.typography.bodyLarge, maxLines = if (expanded) 8 else 2,
            overflow = TextOverflow.Ellipsis)
        if (model.screen.route.page != Page.Thread && task.running && !model.screen.route.archived && !task.readOnly &&
            (model.screen.route.provider == null || model.screen.providerInfo?.capabilities?.contains("stop") == true)) {
            TextButton(onClick = model::stop, enabled = enabled,
                colors = ButtonDefaults.textButtonColors(contentColor = palette.error)) {
                Box(Modifier.size(10.dp).background(LocalContentColor.current, RoundedCornerShape(2.dp)))
                Text("  停止")
            }
        }
    }
}

@Composable
private fun Prompt(task: Task, approval: Boolean, enabled: Boolean, model: ChatModel) {
    Column(Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 4.dp)) {
        HorizontalDivider(Modifier.padding(bottom = 10.dp))
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(if (approval && task.questions.isNotEmpty()) "需要你补充信息" else if (approval) "需要你的确认" else "等待你答复",
                Modifier.weight(1f), fontWeight = titleWeight, fontSize = 14.sp)
            if (approval && model.screen.providerInfo?.capabilities?.contains("stop") == true) {
                TextButton(onClick = model::stop, enabled = enabled) { Text("停止") }
            }
        }
        Spacer(Modifier.height(5.dp))
        val answers = remember { mutableStateMapOf<String, List<String>>() }
        var session by remember { mutableStateOf(false) }
        Column(Modifier.heightIn(max = if (approval) 245.dp else 155.dp).verticalScroll(rememberScrollState())) {
            SelectionContainer { Text(task.prompt, lineHeight = 22.sp, fontSize = 15.sp) }
            for (q in task.questions) key(q.id) {
                Text(q.label + if (q.required) " *" else "", fontWeight = titleWeight, modifier = Modifier.padding(top = 10.dp))
                val chosen = answers[q.id].orEmpty()
                var custom by remember { mutableStateOf("") }
                q.choices.forEach { choice ->
                    val checked = choice.id in chosen
                    Row(Modifier.fillMaxWidth().clickable(enabled = enabled) {
                        custom = ""
                        answers[q.id] = when {
                            checked -> chosen - choice.id
                            q.multiple -> chosen + choice.id
                            else -> listOf(choice.id)
                        }
                    }.padding(vertical = 6.dp), verticalAlignment = Alignment.CenterVertically) {
                        if (q.multiple) Checkbox(checked, null) else RadioButton(checked, null)
                        Text(choice.name, Modifier.padding(start = 8.dp))
                    }
                }
                if (q.choices.isEmpty() || q.other) OutlinedTextField(value = custom, onValueChange = {
                    custom = it
                    answers[q.id] = if (it.isBlank()) emptyList() else listOf(it)
                }, modifier = Modifier.fillMaxWidth(), enabled = enabled, maxLines = 4,
                    placeholder = { Text(if (q.other) "其他回答" else "输入回答") },
                    visualTransformation = if (q.secret) PasswordVisualTransformation() else VisualTransformation.None)
            }
            if (task.sessionApproval) {
                Row(Modifier.clickable(enabled = enabled) { session = !session }.padding(vertical = 10.dp),
                    verticalAlignment = Alignment.CenterVertically) {
                    Checkbox(session, null)
                    Text("本次会话始终允许", Modifier.padding(start = 8.dp))
                }
            }
        }
        if (approval) Row(Modifier.fillMaxWidth().padding(top = 8.dp),
            horizontalArrangement = Arrangement.spacedBy(10.dp, Alignment.End)) {
            OutlinedButton(onClick = { model.approve(task.request, false) }, enabled = enabled) { Text("拒绝") }
            Button(onClick = { model.approve(task.request, true, answers.toMap(), session) },
                enabled = enabled && task.questions.all { !it.required || !answers[it.id].isNullOrEmpty() }) {
                Text(if (task.questions.isNotEmpty()) "确认提交" else if (session) "本次会话允许" else "允许一次")
            }
        }
    }
}

@Composable
private fun Composer(model: ChatModel, group: Boolean, enabled: Boolean) {
    val draft = model.draft
    val task = model.screen.feed.task
    val question = task.request.isNotBlank()
    val native = model.screen.route.page == Page.Thread
    val placeholder = when {
        group && draft.mentions.isNotEmpty() -> if (draft.notifyOnly) "仅通知选中成员" else "请选中成员处理…"
        group -> "发到群聊…"
        question -> "输入答复…"
        task.running -> if (model.screen.route.page == Page.Agent) "加入下一条任务…" else "追加消息…"
        native -> "给 ${model.screen.route.providerName} 发消息…"
        else -> "发送消息…"
    }
    Column(Modifier.fillMaxWidth().padding(horizontal = 14.dp, vertical = 10.dp),
        verticalArrangement = Arrangement.spacedBy(6.dp)) {
        draft.reply?.let { msg ->
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text("回复${if (msg.role == "user") "自己" else titleForUi(msg.name, "成员")}  ·  ${msg.text}", Modifier.weight(1f),
                    style = MaterialTheme.typography.bodyMedium, color = palette.onSurfaceVariant,
                    maxLines = 1, overflow = TextOverflow.Ellipsis)
                IconButton(onClick = { model.draft = draft.copy(reply = null) }) {
                    Icon(Icons.Rounded.Close, "取消回复", Modifier.size(18.dp))
                }
            }
        }
        if (group && draft.mentions.isNotEmpty()) {
            val external = draft.mentions.count { it.kind == "external" }
            val work = draft.mentions.size - external
            val preview = when {
                draft.notifyOnly -> "仅通知 ${draft.mentions.size} 人"
                work == 0 -> "请 $external 位外部成员处理"
                else -> "请求 $work 位队友处理，可能消耗预算" + if (external > 0) " · 请求 $external 位外部成员处理" else ""
            }
            Text(preview, Modifier.padding(horizontal = 8.dp, vertical = 4.dp), color = palette.onSurfaceVariant, fontSize = 13.sp)
        }
        if (draft.mentions.isNotEmpty()) {
            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                Row(Modifier.weight(1f).horizontalScroll(rememberScrollState()),
                    horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    for (target in draft.mentions) InputChip(selected = true, onClick = {
                        model.draft = draft.copy(mentions = draft.mentions - target,
                            notifyOnly = draft.notifyOnly && draft.mentions.size > 1)
                    }, label = { Text("@${titleForUi(target.name, "成员")}") },
                        trailingIcon = { Icon(Icons.Rounded.Close, "移除", Modifier.size(15.dp)) })
                }
                Row(Modifier.clickable { model.draft = draft.copy(notifyOnly = !draft.notifyOnly) },
                    verticalAlignment = Alignment.CenterVertically) {
                    Checkbox(checked = draft.notifyOnly, onCheckedChange = null, modifier = Modifier.padding(8.dp))
                    Text("仅通知", fontSize = 15.sp)
                }
            }
        }
        val shape = RoundedCornerShape(22.dp)
        Column(Modifier.fillMaxWidth().background(palette.surface, shape)
            .border(1.dp, palette.outlineVariant, shape).padding(horizontal = 12.dp, vertical = 10.dp),
            verticalArrangement = Arrangement.spacedBy(6.dp)) {
            PhotoStrip(model, enabled)
            key(task.request) {
                BasicTextField(value = draft.text, onValueChange = { model.draft = draft.copy(text = it) },
                    textStyle = MaterialTheme.typography.bodyLarge.copy(color = palette.onSurface),
                    cursorBrush = SolidColor(palette.primary), maxLines = 5, enabled = !model.busy,
                    modifier = Modifier.fillMaxWidth().padding(horizontal = 10.dp, vertical = 10.dp),
                    decorationBox = { field ->
                        Box {
                            if (draft.text.isEmpty()) Text(placeholder, color = palette.onSurfaceVariant, maxLines = 1)
                            field()
                        }
                    })
            }
            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                if (group) {
                    IconButton(onClick = { model.panel(Panel.Members) }, enabled = enabled) {
                        Icon(painterResource(R.drawable.at), "提及成员", Modifier.size(24.dp))
                    }
                    Spacer(Modifier.weight(1f))
                } else {
                    ComposerControls(model, enabled, Modifier.weight(1f))
                }
                key(task.request) {
                    if (!question && model.supportsPhotos) PhotoPicker(model, enabled)
                    Dictation(model, enabled)
                }
                if (native && task.running && draft.text.isNotBlank() && draft.images.isEmpty()) {
                    TextButton(onClick = model::queueNext, enabled = enabled,
                        contentPadding = PaddingValues(horizontal = 6.dp)) { Text("排队") }
                }
                if (native && task.running && draft.text.isBlank() && draft.images.isEmpty() && model.screen.providerInfo?.capabilities?.contains("stop") == true) {
                    FilledIconButton(onClick = model::stop, enabled = enabled,
                        colors = IconButtonDefaults.filledIconButtonColors(containerColor = palette.onSurface)) {
                        Box(Modifier.size(13.dp).background(palette.surface, RoundedCornerShape(3.dp)))
                    }
                } else FilledIconButton(onClick = model::send, enabled = enabled && (draft.text.isNotBlank() || draft.images.isNotEmpty()),
                    modifier = Modifier.size(44.dp)) {
                    if (model.busy) CircularProgressIndicator(Modifier.size(16.dp), strokeWidth = 2.dp)
                    else Icon(painterResource(R.drawable.up),
                        if (question) "提交答复" else if (native && task.running) "立即追加" else "发送")
                }
            }
        }
        if (native) ProviderStatus(model, enabled)
        else if (model.screen.route.page == Page.Agent) model.screen.usage?.let { UsageIndicator(it) }
    }
}

@Composable
internal fun TranscriptMessage(
    route: Route, msg: Message, model: ChatModel? = null, reference: Message? = null, streaming: Boolean = false, openSender: (() -> Unit)? = null, reply: (() -> Unit)? = null
) {
    val user = msg.role == "user" && msg.groupSender == null
    val activity = msg.role in setOf("tool", "system", "activity")
    var expand by remember(msg.id) { mutableStateOf<Boolean?>(null) }
    val expanded = expand ?: (msg.state == "running")
    val label = when {
        msg.groupSender != null -> "群聊 @ · " + msg.groupSender.ifBlank { "群成员" }
        user -> "我"
        msg.name.isNotEmpty() -> titleForUi(msg.name, "成员")
        activity -> when (msg.kind) {
            "command" -> "执行命令"
            "tool" -> "使用工具"
            "reasoning" -> "思考摘要"
            "plan" -> "计划"
            "file" -> "文件修改"
            else -> "操作记录"
        }
        route.provider != null -> route.providerName
        else -> route.title
    }
    Column(Modifier.fillMaxWidth(), horizontalAlignment = if (user) Alignment.End else Alignment.Start,
        verticalArrangement = Arrangement.spacedBy(6.dp)) {
        if (activity) {
            val detail = msg.title.ifBlank { if (msg.kind.isBlank()) msg.text.lineSequence().first() else "" }
            Row(Modifier.fillMaxWidth().clickable { expand = !expanded }.heightIn(min = 40.dp),
                verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(7.dp)) {
                Icon(painterResource(R.drawable.terminal), null, Modifier.size(16.dp), palette.onSurfaceVariant)
                Text(if (detail.isBlank() || detail == label) label else "$label · $detail",
                    Modifier.weight(1f, fill = false), fontSize = 14.sp, color = palette.onSurfaceVariant,
                    maxLines = 1, overflow = TextOverflow.Ellipsis)
                if (msg.state.isNotEmpty()) Text(when (msg.state) {
                    "running", "starting" -> "进行中"
                    "failed" -> "失败"
                    "completed" -> "已完成"
                    "interrupted", "cancelled" -> "已中断"
                    else -> "待核对"
                }, color = when (msg.state) {
                    "failed" -> palette.error
                    "running" -> palette.primary
                    else -> palette.onSurfaceVariant
                }, fontSize = 13.sp)
                Icon(if (expanded) Icons.Rounded.KeyboardArrowUp else Icons.Rounded.KeyboardArrowDown,
                    if (expanded) "收起" else "展开", Modifier.size(16.dp), palette.onSurfaceVariant)
            }
        } else if (route.page == Page.Group || msg.groupSender != null || streaming && route.page != Page.Thread) {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                val product = model?.screen?.providers?.find {
                    it.name.equals(msg.product, true) || it.id.equals(msg.product, true)
                }
                if (openSender != null) Surface(onClick = openSender, shape = CircleShape,
                    color = palette.primaryContainer, modifier = Modifier.size(40.dp)) {
                    Box(contentAlignment = Alignment.Center) {
                        if (product != null) ProductLogo(product, Modifier.size(27.dp))
                        else Text(label.take(1), fontWeight = titleWeight, color = palette.onPrimaryContainer)
                    }
                } else if (product != null) ProductLogo(product, Modifier.size(26.dp))
                if (route.page == Page.Group || msg.groupSender != null) Text(label, Modifier.weight(1f, fill = false), color = palette.onSurfaceVariant,
                    fontWeight = titleWeight, fontSize = 15.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
                if (streaming) Text(if (route.page == Page.Group) "正在接收…" else "正在回复…", color = palette.primary, fontSize = 14.sp)
                else if (msg.time > 0) {
                    val time = remember(msg.time) { SimpleDateFormat("MM-dd HH:mm", Locale.getDefault()).format(Date(msg.time)) }
                    Text(time, color = palette.onSurfaceVariant, fontSize = 12.sp)
                }
            }
        }
        val showBody = !activity || expanded && msg.text.isNotEmpty()
        if (showBody) {
            val body = if (user) Modifier.padding(start = 26.dp)
                .background(palette.primaryContainer,
                    RoundedCornerShape(18.dp, 7.dp, 18.dp, 18.dp))
                .padding(horizontal = 14.dp, vertical = 10.dp)
            else if (route.page == Page.Group) Modifier
                .background(palette.surface, RoundedCornerShape(7.dp, 18.dp, 18.dp, 18.dp))
                .padding(horizontal = 14.dp, vertical = 10.dp)
            else Modifier.fillMaxWidth()
            Column(body, horizontalAlignment = Alignment.Start) {
                if (model != null && msg.images.isNotEmpty()) MessagePhotos(model, msg.images)
                if (msg.replyTo.isNotBlank()) {
                    Text(reference?.let { "↳ ${if (it.role == "user") "我" else titleForUi(it.name, "成员")}  ${it.text}" } ?: "↳ 引用较早的消息",
                        Modifier.padding(bottom = 6.dp), fontSize = 15.sp, maxLines = 2,
                        overflow = TextOverflow.Ellipsis, color = palette.onSurfaceVariant)
                }
                when {
                    msg.kind == "command" || msg.kind == "file" -> SelectionContainer(
                        Modifier.horizontalScroll(rememberScrollState()).padding(top = 6.dp)
                    ) { Text(msg.text, lineHeight = 21.sp, fontSize = 14.sp, fontFamily = FontFamily.Monospace) }
                    msg.text == "[图片]" && msg.images.isNotEmpty() -> Unit
                    else -> Answer(msg.text)
                }
            }
        }
        var receiptOpen by remember(msg.id) { mutableStateOf(false) }
        if (!streaming && showBody) Row(verticalAlignment = Alignment.CenterVertically) {
            msg.receipt?.let { receipt ->
                val resources = LocalResources.current
                val label = receipt.label(resources)
                val expandable = receipt.targets.isNotEmpty() || receipt.issues.isNotEmpty()
                if (label.isNotEmpty()) Text(label + if (!expandable) "" else if (receiptOpen) " ▴" else " ▾",
                    Modifier.weight(1f, fill = false).clickable(enabled = expandable,
                        onClickLabel = resources.getString(R.string.chat_receipt_details)) { receiptOpen = !receiptOpen },
                    color = palette.onSurfaceVariant, fontSize = 14.sp)
            }
            if (reply != null) IconButton(onClick = reply, modifier = Modifier.size(38.dp)) {
                Icon(painterResource(R.drawable.reply), "回复", Modifier.size(17.dp), palette.onSurfaceVariant)
            }
            CopyButton(msg.text)
        }
        if (receiptOpen && !streaming && showBody) {
            msg.receipt?.details(LocalResources.current)?.forEach {
                Text(it, color = palette.onSurfaceVariant, fontSize = 14.sp)
            }
        }
    }
}

@Composable
internal fun CopyButton(text: String) {
    val context = LocalContext.current
    IconButton(onClick = {
        context.getSystemService(ClipboardManager::class.java).setPrimaryClip(ClipData.newPlainText("OEA", text))
        if (Build.VERSION.SDK_INT < 33) Toast.makeText(context, "已复制", Toast.LENGTH_SHORT).show()
    }, modifier = Modifier.size(38.dp)) {
        Icon(painterResource(R.drawable.copy), "复制", Modifier.size(16.dp), palette.onSurfaceVariant)
    }
}
