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
            "reasoning" -> if (count == 1) usageText("思考摘要", "Reasoning summary")
                else usageText("$count 段思考摘要", "$count reasoning summaries")
            "command" -> usageText("$count 条命令", if (count == 1) "1 command" else "$count commands")
            "file" -> usageText("$count 次文件变更", if (count == 1) "1 file change" else "$count file changes")
            else -> usageText("$count 次工具使用", if (count == 1) "1 tool call" else "$count tool calls")
        }
    }
    val title = when {
        failure != null -> usageText("执行失败 · ", "Failed · ") + failure.title
        running?.kind == "reasoning" -> usageText("思考中", "Thinking")
        running != null -> running.title.ifBlank { usageText("正在处理", "Working") }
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
                if (expanded) usageText("收起步骤", "Collapse steps") else usageText("展开步骤", "Expand steps"), Modifier.size(18.dp), tint)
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
                Text(if (model.runQueue) usageText("回合结束后发送 · ${queue.size}", "Queued · ${queue.size}")
                    else usageText("排队已暂停 · ${queue.size}", "Paused · ${queue.size}"),
                    Modifier.weight(1f), fontSize = 13.sp, color = palette.onSurfaceVariant)
                TextButton(onClick = model::toggleQueue, enabled = enabled) {
                    Text(if (model.runQueue) usageText("暂停", "Pause") else usageText("继续", "Resume"))
                }
            }
            Column(Modifier.heightIn(max = 128.dp).verticalScroll(rememberScrollState())) {
                queue.forEachIndexed { i, text ->
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Text(text, Modifier.weight(1f), fontSize = 14.sp, maxLines = 2, overflow = TextOverflow.Ellipsis)
                        if (i == 0) TextButton(onClick = model::sendQueued, enabled = enabled) {
                            Text(if (running) usageText("立即追加", "Send now") else usageText("立即发送", "Send now"))
                        }
                        IconButton(onClick = { model.removeQueued(i) }, enabled = !model.busy) {
                            Icon(Icons.Rounded.Close, usageText("移除排队消息", "Remove queued message"), Modifier.size(17.dp))
                        }
                    }
                }
            }
        }
    }
}
