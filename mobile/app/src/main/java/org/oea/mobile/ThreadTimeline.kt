package org.oea.mobile

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

internal val Message.isWorkStep get() = role == "activity" && kind != "plan"

// Keep chronological order inside each run of adjacent work. Never fold across a reply.
internal fun timelineEntries(messages: List<Message>, fold: Boolean): List<List<Message>> = buildList {
    var start = 0
    while (start < messages.size) {
        var end = start + 1
        if (fold && messages[start].isWorkStep) {
            while (end < messages.size && messages[end].isWorkStep) end++
        }
        add(messages.subList(start, end))
        start = end
    }
}

@Composable
internal fun WorkSteps(route: Route, steps: List<Message>) {
    val running = steps.lastOrNull { it.state in setOf("running", "starting") }
    val failure = steps.lastOrNull { it.state == "failed" }
    var expanded by rememberSaveable(steps.first().id) { mutableStateOf(false) }
    val counts = remember(steps) { steps.groupingBy { it.kind }.eachCount() }
    val summary = counts.entries.joinToString(" · ") { (kind, count) ->
        when (kind) {
            "reasoning" -> if (count == 1) "思考摘要" else "$count 段思考摘要"
            "command" -> "$count 条命令"
            "file" -> "$count 次文件变更"
            else -> "$count 次工具使用"
        }
    }
    val title = when {
        failure != null -> "执行失败 · " + failure.title
        running?.kind == "reasoning" -> "思考中"
        running != null -> running.title.ifBlank { "正在处理" }
        steps.size == 1 && steps[0].kind == "tool" -> steps[0].title.ifBlank { summary }
        else -> summary
    }
    val tint = if (failure == null) palette.onSurfaceVariant else palette.error
    Column(Modifier.fillMaxWidth()) {
        Row(Modifier.fillMaxWidth().clickable { expanded = !expanded }.heightIn(min = 44.dp),
            verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            if (running != null) CircularProgressIndicator(Modifier.size(14.dp), color = tint, strokeWidth = 2.dp)
            else Icon(painterResource(R.drawable.terminal), null, Modifier.size(16.dp), tint)
            Text(title, Modifier.weight(1f, fill = false), fontSize = 14.sp, color = tint, maxLines = 1,
                overflow = TextOverflow.Ellipsis)
            Icon(if (expanded) Icons.Rounded.KeyboardArrowUp else Icons.Rounded.KeyboardArrowDown,
                if (expanded) "收起步骤" else "展开步骤", Modifier.size(18.dp), tint)
        }
        if (expanded) Column(Modifier.padding(start = 12.dp, top = 6.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            steps.forEach { step -> key(step.id) { TranscriptMessage(route, step) } }
        }
    }
}

@Composable
internal fun FollowUps(model: ChatModel, enabled: Boolean) {
    val queue = model.queued
    if (queue.isEmpty()) return
    val running = model.screen.feed.task.running
    Surface(Modifier.fillMaxWidth().padding(horizontal = 12.dp), shape = cardShape,
        color = palette.surfaceVariant.copy(alpha = 0.5f)) {
        Column(Modifier.padding(horizontal = 12.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(if (model.runQueue) "回合结束后发送 · ${queue.size}" else "排队已暂停 · ${queue.size}",
                    Modifier.weight(1f), fontSize = 13.sp, color = palette.onSurfaceVariant)
                TextButton(onClick = model::toggleQueue, enabled = enabled) {
                    Text(if (model.runQueue) "暂停" else "继续")
                }
            }
            Column(Modifier.heightIn(max = 128.dp).verticalScroll(rememberScrollState())) {
                queue.forEachIndexed { i, text ->
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Text(text, Modifier.weight(1f), fontSize = 14.sp, maxLines = 2, overflow = TextOverflow.Ellipsis)
                        if (i == 0) TextButton(onClick = model::sendQueued, enabled = enabled) {
                            Text(if (running) "立即追加" else "立即发送")
                        }
                        IconButton(onClick = { model.removeQueued(i) }, enabled = !model.busy) {
                            Icon(Icons.Rounded.Close, "移除排队消息", Modifier.size(17.dp))
                        }
                    }
                }
            }
        }
    }
}
