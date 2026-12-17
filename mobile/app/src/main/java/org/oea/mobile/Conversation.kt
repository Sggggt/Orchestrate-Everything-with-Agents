package org.oea.mobile

import android.content.ClipData
import android.content.ClipboardManager
import android.os.Build
import android.widget.Toast
import androidx.compose.foundation.background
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
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontFamily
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
    val list = rememberLazyListState()
    val scope = rememberCoroutineScope()
    val bottom by remember { derivedStateOf { !list.canScrollBackward } }
    val references = remember(feed.messages) { feed.messages.associateBy { it.id } }
    val latest = feed.messages.lastOrNull()?.id
    LaunchedEffect(latest, feed.live.isEmpty(), feed.partial?.id) {
        if (list.firstVisibleItemIndex < 2 && list.firstVisibleItemScrollOffset == 0) list.scrollToItem(0)
    }
    Column(Modifier.fillMaxSize()) {
        if (task.running || task.detail.isNotBlank() || task.state !in listOf("", "idle")) {
            TaskBanner(task, enabled, model)
        }
        Box(Modifier.weight(1f).fillMaxWidth()) {
            if (feed.messages.isEmpty() && feed.live.isEmpty() && feed.partial == null && state.loaded && feed.earlier == null) {
                Box(Modifier.align(Alignment.Center)) {
                    EmptyView(when {
                        route.archived -> "此处暂无消息"
                        group -> "发一条群聊消息，或点 @ 选择成员"
                        task.running -> "正在处理…"
                        else -> "发消息给${if (route.provider == null) route.title else route.providerName}"
                    })
                }
            }
            LazyColumn(Modifier.fillMaxSize(), state = list, reverseLayout = true,
                contentPadding = PaddingValues(horizontal = 16.dp, vertical = 12.dp),
                verticalArrangement = Arrangement.spacedBy(12.dp)) {
                if (feed.live.isNotEmpty()) item("live") {
                    Bubble(route, Message("", "assistant", "", feed.live), streaming = true)
                }
                feed.partial?.let { row ->
                    item("message." + row.id) { Bubble(route, row, streaming = true) }
                }
                items(feed.messages.asReversed(), key = { "message." + it.id }) { msg ->
                    Bubble(route, msg, reference = references[msg.replyTo], reply = if (group && !route.archived) {
                        { model.draft = model.draft.copy(reply = msg) }
                    } else null)
                }
                if (feed.earlier != null) item {
                    MoreButton("查看更早消息", state.online && !state.loading) { model.refresh(true) }
                }
            }
            if (!bottom) SmallFloatingActionButton(
                onClick = { scope.launch { list.animateScrollToItem(0) } },
                modifier = Modifier.align(Alignment.BottomEnd).padding(12.dp), shape = CircleShape,
                containerColor = palette.surface, contentColor = palette.primary
            ) { Icon(Icons.Rounded.KeyboardArrowDown, "回到最新消息") }
        }
        if (route.archived || task.readOnly) {
            if (!group) ComposerControls(model, false, Modifier.fillMaxWidth().padding(horizontal = 16.dp))
            Text(if (task.readOnly) "对话由其他窗口控制，仅供查看" else "此会话已归档，仅供查看",
                Modifier.align(Alignment.CenterHorizontally).padding(16.dp),
                color = palette.onSurfaceVariant, fontSize = 14.sp)
        } else {
            val providerQuestion = route.page == Page.Thread && task.request.isNotEmpty()
            if (task.request.isNotEmpty()) {
                Prompt(task, providerQuestion, enabled, model)
            }
            if (!providerQuestion) Composer(model, group, enabled)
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
        if (task.running && !model.screen.route.archived && !task.readOnly) {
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
    Surface(color = palette.primaryContainer, shape = cardShape,
        modifier = Modifier.fillMaxWidth().padding(horizontal = 12.dp, vertical = 4.dp)) {
        Column(Modifier.padding(14.dp)) {
            Text(if (approval) "需要你的确认" else "等待你答复", fontWeight = titleWeight, fontSize = 14.sp)
            Spacer(Modifier.height(5.dp))
            key(task.request) {
                SelectionContainer(Modifier.heightIn(max = 155.dp).verticalScroll(rememberScrollState())) {
                    Text(task.prompt, lineHeight = 22.sp, fontSize = 15.sp)
                }
            }
            if (approval) Row(Modifier.fillMaxWidth().padding(top = 8.dp),
                horizontalArrangement = Arrangement.spacedBy(10.dp, Alignment.End)) {
                OutlinedButton(onClick = { model.approve(task.request, false) }, enabled = enabled) { Text("拒绝") }
                Button(onClick = { model.approve(task.request, true) }, enabled = enabled && task.prompt.isNotBlank()) { Text("允许") }
            }
        }
    }
}

@Composable
private fun Composer(model: ChatModel, group: Boolean, enabled: Boolean) {
    val draft = model.draft
    val task = model.screen.feed.task
    val question = task.request.isNotBlank()
    val placeholder = when {
        group && draft.mentions.isNotEmpty() -> if (draft.notifyOnly) "仅通知选中成员" else "请选中成员处理…"
        group -> "发到群聊…"
        question -> "输入答复…"
        task.running -> if (model.screen.route.page == Page.Agent) "加入下一条任务…" else "追加消息…"
        else -> "发送消息…"
    }
    Column(Modifier.fillMaxWidth().background(palette.surface).padding(horizontal = 10.dp, vertical = 8.dp)) {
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
        Column(Modifier.fillMaxWidth().background(palette.surfaceVariant.copy(alpha = 0.52f),
            RoundedCornerShape(24.dp)).padding(horizontal = 8.dp, vertical = 4.dp)) {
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
                FilledIconButton(onClick = model::send, enabled = enabled && draft.text.isNotBlank(),
                    modifier = Modifier.size(44.dp)) {
                    if (model.busy) CircularProgressIndicator(Modifier.size(16.dp), strokeWidth = 2.dp)
                    else Icon(painterResource(R.drawable.up), if (question) "提交答复" else "发送")
                }
            }
        }
    }
}

@Composable
private fun Bubble(
    route: Route, msg: Message, reference: Message? = null, streaming: Boolean = false, reply: (() -> Unit)? = null
) {
    val user = msg.role == "user"
    val activity = msg.role == "tool" || msg.role == "system"
    var expanded by remember(msg.id) { mutableStateOf(false) }
    val label = when {
        user -> "我"
        msg.name.isNotEmpty() -> titleForUi(msg.name, "成员")
        activity -> if (msg.role == "tool") "工具调用" else "执行活动"
        route.provider != null -> route.providerName
        else -> route.title
    }
    Column(Modifier.fillMaxWidth(), horizontalAlignment = if (user) Alignment.End else Alignment.Start) {
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Text(label, Modifier.weight(1f, fill = false), color = palette.onSurfaceVariant, fontWeight = titleWeight,
                fontSize = 15.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
            if (streaming) Text(if (route.page == Page.Group) "正在接收…" else "正在生成…", color = palette.primary, fontSize = 14.sp)
            else if (msg.time > 0) {
                val time = remember(msg.time) { SimpleDateFormat("MM-dd HH:mm", Locale.getDefault()).format(Date(msg.time)) }
                Text(time, color = palette.onSurfaceVariant, fontSize = 14.sp)
            }
        }
        Spacer(Modifier.height(4.dp))
        Surface(shape = RoundedCornerShape(if (user) 18.dp else 4.dp, if (user) 4.dp else 18.dp, 18.dp, 18.dp),
            color = if (user) palette.primaryContainer else palette.surface,
            modifier = if (user) Modifier.padding(start = 26.dp) else Modifier) {
            Column(Modifier.padding(horizontal = 14.dp, vertical = 10.dp), horizontalAlignment = Alignment.Start) {
                if (msg.replyTo.isNotBlank()) {
                    Text(reference?.let { "↳ ${if (it.role == "user") "我" else titleForUi(it.name, "成员")}  ${it.text}" } ?: "↳ 引用较早的消息",
                        Modifier.padding(bottom = 6.dp), fontSize = 15.sp, maxLines = 2,
                        overflow = TextOverflow.Ellipsis, color = palette.onSurfaceVariant)
                }
                if (activity) {
                    Row(Modifier.clickable { expanded = !expanded }, verticalAlignment = Alignment.CenterVertically) {
                        Icon(Icons.Rounded.ArrowDropDown, null)
                        Text(if (expanded) "收起" else msg.text, maxLines = 1, overflow = TextOverflow.Ellipsis,
                            fontSize = 15.sp, color = palette.onSurfaceVariant, fontFamily = FontFamily.Monospace)
                    }
                }
                when {
                    activity && !expanded -> Unit
                    user || streaming || activity -> SelectionContainer { Text(msg.text, lineHeight = 24.sp) }
                    else -> Answer(msg.text)
                }
            }
        }
        if (!streaming) Row(verticalAlignment = Alignment.CenterVertically) {
            if (msg.delivered > 0) Text("送达 ${msg.delivered} · 已读 ${msg.read}", color = palette.onSurfaceVariant, fontSize = 14.sp)
            if (reply != null) IconButton(onClick = reply, modifier = Modifier.size(38.dp)) {
                Icon(painterResource(R.drawable.reply), "回复", Modifier.size(17.dp), palette.onSurfaceVariant)
            }
            CopyButton(msg.text)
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
