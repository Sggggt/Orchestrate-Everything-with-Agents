package org.oea.mobile

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Check
import androidx.compose.material.icons.rounded.KeyboardArrowDown
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlin.math.roundToInt

private fun effortName(value: String) = when (value) {
    "none" -> "关闭"
    "minimal" -> "最低"
    "low" -> "低"
    "medium" -> "中"
    "high" -> "高"
    "xhigh" -> "极高"
    "max" -> "最大"
    "ultra" -> "超高"
    "persistent" -> "持续"
    else -> value
}

private fun WindowUsage.description(): String {
    val amount = used?.let { (if (estimated) "约 " else "") + "%,d".format(it) }
    return when {
        amount != null && limit != null -> "已用 $amount / ${"%,d".format(limit)} tokens"
        amount != null -> "已用 $amount tokens，窗口容量未知"
        limit != null -> "窗口容量 ${"%,d".format(limit)} tokens"
        else -> "尚未收到上下文用量"
    }
}

@Composable
internal fun ComposerControls(model: ChatModel, enabled: Boolean, modifier: Modifier) {
    val state = model.screen
    val agent = state.route.page == Page.Agent
    val settings = state.controls
    if (settings == Controls()) {
        Spacer(modifier)
        return
    }
    val active = enabled && settings.editable && (agent || !state.feed.task.running)
    Row(modifier, verticalAlignment = Alignment.CenterVertically) {
        if (settings.commands.isNotEmpty()) Text("/", Modifier.clickable(enabled = enabled, role = Role.Button) {
            model.panel(Panel.Commands)
        }.semantics { contentDescription = "原生命令与技能" }.padding(horizontal = 10.dp, vertical = 8.dp),
            fontSize = 18.sp, fontWeight = titleWeight, color = palette.primary)
        Row(Modifier.weight(1f), horizontalArrangement = if (agent) Arrangement.End else Arrangement.Start,
            verticalAlignment = Alignment.CenterVertically) {
            if (agent) WindowGauge(model)
            val label = settings.model?.label.orEmpty().ifBlank { if (agent) "模型" else state.route.providerName }
            Row(Modifier.weight(1f, fill = false).clickable(enabled = active &&
                (agent || !settings.model?.choices.isNullOrEmpty()), role = Role.Button) { model.panel(Panel.Model) }
                .padding(vertical = 12.dp), verticalAlignment = Alignment.CenterVertically) {
                Text(label, Modifier.weight(1f, fill = false), maxLines = 1, overflow = TextOverflow.Ellipsis,
                    fontWeight = titleWeight, fontSize = 14.sp)
                Icon(Icons.Rounded.KeyboardArrowDown, "选择模型", Modifier.size(16.dp))
            }
            settings.effort?.takeIf { it.choices.isNotEmpty() }?.let { effort ->
                Text(effortName(effort.value).ifEmpty { "推理" }, color = palette.onSurfaceVariant, fontSize = 13.sp,
                    modifier = Modifier.clickable(enabled = active, role = Role.Button) { model.panel(Panel.Effort) }
                        .padding(horizontal = 7.dp, vertical = 12.dp), maxLines = 1)
            }
        }
    }
}

@Composable
private fun WindowGauge(model: ChatModel) {
    val state = model.screen
    val settings = state.controls
    val usage = state.feed.usage
    val limit = usage.limit ?: settings.capacity
    val ratio = if (limit != null && limit > 0 && usage.used != null)
        (usage.used.toFloat() / limit).coerceIn(0f, 1f) else null
    val ring = palette.onSurfaceVariant
    val fill = palette.primary
    IconButton(onClick = { model.panel(Panel.Window) }, modifier = Modifier.size(42.dp)) {
        Canvas(Modifier.size(17.dp).semantics {
            contentDescription = "上下文窗口，" + usage.copy(limit = limit).description()
        }) {
            val stroke = Stroke(width = 2.5.dp.toPx(), cap = StrokeCap.Round)
            drawCircle(ring.copy(alpha = 0.35f), style = stroke)
            if (ratio != null) drawArc(fill, -90f, ratio * 360f, false, style = stroke)
            else drawLine(ring, center, center.copy(y = 2.dp.toPx()), stroke.width, StrokeCap.Round)
        }
    }
}

@Composable
internal fun ProviderStatus(model: ChatModel, enabled: Boolean) {
    val state = model.screen
    val settings = state.controls
    val active = enabled && settings.editable && !state.feed.task.running
    Row(Modifier.fillMaxWidth().padding(horizontal = 5.dp), verticalAlignment = Alignment.CenterVertically) {
        val access = settings.permission
        if (access != null) {
            val current = access.choices.find { it.id == access.value }
            val label = current?.name ?: access.value
            val elevated = current?.elevated == true
            val color = if (!elevated) palette.onSurfaceVariant else if (palette.surface.red < 0.5f)
                Color(0xFFFFAD71) else Color(0xFFAC4800)
            Text(label, fontSize = 13.sp, color = color, fontWeight = titleWeight, maxLines = 1,
                modifier = Modifier.clickable(enabled = active, role = Role.Button) { model.panel(Panel.Permission) }
                    .padding(horizontal = 5.dp, vertical = 12.dp))
        }
        Spacer(Modifier.weight(1f))
        if (state.feed.task.running) {
            CircularProgressIndicator(Modifier.size(13.dp), strokeWidth = 2.dp)
            Text("执行中", Modifier.padding(horizontal = 7.dp), fontSize = 13.sp, color = palette.onSurfaceVariant)
        }
        state.usage?.let { UsageIndicator(it) }
        val usage = state.feed.usage
        val capacity = usage.limit ?: settings.capacity
        if (usage.used != null && capacity != null && capacity > 0) {
            Text("${(100.0 * usage.used / capacity).roundToInt()}%", fontSize = 12.sp, color = palette.onSurfaceVariant)
        }
        WindowGauge(model)
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
internal fun ConversationOptions(panel: Panel, model: ChatModel, enabled: Boolean) {
    val state = model.screen
    val settings = state.controls
    val agent = state.route.page == Page.Agent
    val active = enabled && settings.editable && (agent || !state.feed.task.running)
    if (panel == Panel.Window) return WindowPanel(model, active)
    if (panel == Panel.Commands) {
        var search by remember { mutableStateOf("") }
        SearchField(search) { search = it }
        LazyColumn(Modifier.heightIn(max = 400.dp)) {
            items(settings.commands.filter { it.id.contains(search, true) || it.name.contains(search, true) }) { cmd ->
                Column(Modifier.fillMaxWidth().clickable(enabled = enabled) {
                    model.draft = model.draft.copy(text = cmd.id + " " + model.draft.text)
                    model.panel(null)
                }.padding(vertical = 10.dp)) {
                    Text(cmd.id, color = palette.primary, fontWeight = titleWeight)
                    Text(cmd.name, fontSize = 14.sp, color = palette.onSurfaceVariant)
                }
            }
        }
        return
    }
    if (panel == Panel.Effort) {
        val effort = settings.effort ?: return
        val values = effort.choices
        if (values.isEmpty()) return
        var selected by remember(effort) { mutableIntStateOf(values.indexOfFirst { it.id == effort.value }.coerceAtLeast(0)) }
        val label = effortName(values[selected].id)
        val haptic = LocalHapticFeedback.current
        fun choose(index: Int) {
            if (selected != index) {
                selected = index
                haptic.performHapticFeedback(HapticFeedbackType.TextHandleMove)
            }
        }
        Surface(shape = cardShape, color = palette.surfaceContainerLow, modifier = Modifier.fillMaxWidth()) {
            Column(Modifier.padding(16.dp)) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text(label, fontSize = 22.sp, color = palette.primary, fontWeight = titleWeight, modifier = Modifier.weight(1f))
                    Text("${selected + 1} / ${values.size}", color = palette.onSurfaceVariant, fontSize = 13.sp)
                }
                val detail = values[selected].description
                if (detail.isNotBlank()) Text(detail, color = palette.onSurfaceVariant, fontSize = 14.sp,
                    modifier = Modifier.padding(top = 6.dp))
                if (values.size > 1) {
                    val tint = palette.primary
                    val accent = palette.tertiary
                    val base = palette.outlineVariant
                    val surface = palette.surface
                    val fraction = 1f / values.size
                    BoxWithConstraints(Modifier.fillMaxWidth()) {
                        val inset = maxOf(0.dp, maxWidth * (fraction / 2f) - 12.dp)
                        Slider(value = selected.toFloat(), onValueChange = { choose(it.roundToInt()) },
                            steps = values.size - 2, valueRange = 0f..values.lastIndex.toFloat(), enabled = active,
                            modifier = Modifier.fillMaxWidth().padding(horizontal = inset)
                                .semantics { contentDescription = "推理强度，$label" },
                            thumb = {
                                Box(Modifier.size(24.dp).background(tint, CircleShape).padding(4.dp)
                                    .background(surface, CircleShape).padding(4.dp).background(tint, CircleShape))
                            },
                            track = {
                                Canvas(Modifier.fillMaxWidth().height(20.dp)) {
                                    val start = Offset(0f, center.y)
                                    val step = size.width / values.lastIndex
                                    drawLine(base, start, Offset(size.width, center.y), 5.dp.toPx(), StrokeCap.Round)
                                    if (selected > 0) drawLine(Brush.horizontalGradient(listOf(accent, tint)),
                                        start, Offset(step * selected, center.y), 5.dp.toPx(), StrokeCap.Round)
                                    for (i in values.indices) drawCircle(if (i <= selected) tint else base,
                                        4.dp.toPx(), Offset(i * step, center.y))
                                }
                            })
                    }
                    Row(Modifier.fillMaxWidth()) {
                        values.forEachIndexed { index, choice ->
                            val chosen = index == selected
                            Text(effortName(choice.id), fontSize = 13.sp, textAlign = TextAlign.Center,
                                fontWeight = if (chosen) titleWeight else null,
                                color = if (chosen) palette.primary else palette.onSurfaceVariant, maxLines = 1,
                                overflow = TextOverflow.Ellipsis,
                                modifier = Modifier.weight(1f).clip(CircleShape)
                                    .background(if (chosen) palette.primaryContainer else Color.Transparent)
                                    .clickable(enabled = active) { choose(index) }.padding(vertical = 9.dp))
                        }
                    }
                }
            }
        }
        Button(onClick = { model.select("effort", values[selected].id) },
            enabled = active && values[selected].id != effort.value, modifier = Modifier.fillMaxWidth()) { Text("应用") }
        return
    }
    val permissions = panel == Panel.Permission
    val approval = panel == Panel.Approval
    if (permissions) {
        if (settings.notice.isNotEmpty()) Text(settings.notice, color = palette.onSurfaceVariant)
        for (mode in state.providerInfo?.launchModes.orEmpty().filter { it.id != settings.permission?.value }) {
            TextButton(onClick = { model.panel(Panel.Launch(mode)) }, enabled = enabled) {
                Text("新建独立 ${mode.name} 对话")
            }
        }
        settings.approval?.let {
            TextButton(onClick = { model.panel(Panel.Approval) }, enabled = active) { Text("审批方式 · ${it.label}  ›") }
            Text("沙箱范围", fontWeight = titleWeight)
        }
    }
    if (approval) Text("审批方式与访问范围分别设置。客户端要求的登录、表单与提问仍会显示。", color = palette.onSurfaceVariant)
    val setting = when { permissions -> settings.permission; approval -> settings.approval; else -> settings.model }
    val choices = if (agent) listOf(Choice("", "跟随 Agent 默认模型")) +
        state.choices.items.map { Choice(it.id, it.name) } else setting?.choices.orEmpty()
    if (agent) Text("只影响这个实例后续的新任务", color = palette.onSurfaceVariant)
    if (state.picking) LinearProgressIndicator(Modifier.fillMaxWidth())
    LazyColumn(Modifier.fillMaxWidth().heightIn(max = 440.dp)) {
        items(choices, key = { it.id }) { item ->
            Row(Modifier.fillMaxWidth().clickable(enabled = active) {
                if (setting?.value == item.id) model.panel(null)
                else model.select(when { permissions -> "permission"; approval -> "approval"; else -> "model" }, item.id)
            }.padding(vertical = 14.dp), verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text(item.name, fontSize = 16.sp)
                    if (item.description.isNotBlank()) Text(item.description,
                        color = palette.onSurfaceVariant, fontSize = 13.sp)
                }
                if (setting?.value == item.id) Icon(Icons.Rounded.Check, "已选中", tint = palette.primary)
            }
        }
        if (agent && state.choices.cursor != null) item {
            TextButton(onClick = { model.loadChoices(true) }, enabled = !state.picking) { Text("加载更多") }
        }
    }
}

@Composable
private fun WindowPanel(model: ChatModel, active: Boolean) {
    val state = model.screen
    val usage = state.feed.usage
    val settings = state.controls
    val limit = usage.limit ?: settings.capacity
    Column(Modifier.fillMaxWidth().verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(14.dp)) {
        Text(usage.copy(limit = limit).description(), fontWeight = titleWeight, fontSize = 18.sp)
        if (usage.used != null && limit != null && limit > 0) {
            val fraction = (usage.used.toFloat() / limit).coerceIn(0f, 1f)
            LinearProgressIndicator(progress = { fraction }, modifier = Modifier.fillMaxWidth())
        }
        if (state.route.page == Page.Agent) {
            Text("上次模型请求的输入用量。新任务的容量由所选模型决定。", color = palette.onSurfaceVariant)
            settings.capacity?.let { Text("当前模型窗口   ${"%,d".format(it)} tokens") }
        } else if (state.providerInfo?.capabilities?.contains("context_window") == true) {
            var text by remember(settings.capacity) { mutableStateOf(settings.capacity?.toString().orEmpty()) }
            val value = text.toIntOrNull()
            val canResume = settings.canResume || state.feed.messages.isNotEmpty()
            OutlinedTextField(text, { if (it.length <= 10 && it.all(Char::isDigit)) text = it },
                label = { Text("窗口上限（tokens）") }, placeholder = { Text("模型默认") },
                modifier = Modifier.fillMaxWidth(), singleLine = true, enabled = active,
                keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number))
            Text("留空使用模型默认值。实际容量以客户端返回的数据为准。", color = palette.onSurfaceVariant)
            Button(onClick = {
                if (canResume) model.select("window", text) else model.newWindow(value)
            }, enabled = active && (text.isEmpty() || (value ?: 0) > 0) && value?.toLong() != settings.capacity,
                modifier = Modifier.fillMaxWidth()) {
                Text(if (canResume) "下轮生效" else "用此窗口新建对话")
            }
        } else if (settings.window != null) {
            settings.window.choices.forEach { option ->
                TextButton(onClick = { model.select("window", option.id) }, enabled = active) { Text(option.name) }
            }
        } else Text("当前客户端未提供调整窗口的选项。", color = palette.onSurfaceVariant)
    }
}
