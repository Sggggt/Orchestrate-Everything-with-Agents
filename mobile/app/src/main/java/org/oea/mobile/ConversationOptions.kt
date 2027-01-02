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

internal fun effortName(value: String, fallback: String = value) = when (value) {
    "none" -> usageText("关闭", "Off")
    "minimal" -> usageText("最低", "Minimal")
    "low" -> usageText("低", "Low")
    "medium" -> usageText("中", "Medium")
    "high" -> usageText("高", "High")
    "xhigh" -> usageText("极高", "Extra high")
    "max" -> usageText("最大", "Max")
    "ultra" -> usageText("超高", "Ultra")
    "persistent" -> usageText("持续", "Persistent")
    else -> fallback
}

// The packaged adapters supply their built-in permission labels in Chinese.
internal fun permissionText(value: String): String {
    if (AppLanguage.locale.language == "zh") return value
    return when (value) {
        "只读" -> "Read-only"
        "工作区写入" -> "Workspace write"
        "完全访问" -> "Full access"
        "手动审批" -> "Manual approval"
        "仅信任安全命令" -> "Trust safe commands only"
        "自动审核" -> "Auto review"
        "不请求命令审批（超出沙箱范围将失败）" -> "Never ask for command approval (commands outside the sandbox will fail)"
        "仅已授权工具" -> "Approved tools only"
        "计划模式" -> "Plan mode"
        "允许编辑" -> "Allow edits"
        "每次确认" -> "Always ask"
        "允许工作区编辑" -> "Allow workspace edits"
        "允许本会话编辑" -> "Allow edits this session"
        "只读沙箱，命令审批方式单独设置。" -> "Read-only sandbox. Command approval is configured separately."
        "允许修改项目中的文件，MCP 工具按客户端规则确认。" -> "Allow changes to project files. The client controls MCP tool approvals."
        "可读写项目外文件并访问网络。普通 MCP 工具调用自动允许，登录和填表仍需确认。" ->
            "Allows network access and reading and writing files outside the project. Regular MCP tool calls are allowed automatically. Sign-ins and forms still need confirmation."
        "完全访问下自动允许普通 MCP 工具调用。表单、登录及其他确认仍需手动处理。" ->
            "Full access automatically allows regular MCP tool calls. Forms, sign-ins and other approvals still need your attention."
        "未获许可的工具请求会被拒绝。" -> "Unapproved tool requests will be denied."
        "仅开放只读工具。" -> "Only read-only tools are available."
        "允许 Claude Code 自动接受文件编辑。" -> "Allow Claude Code to accept file edits automatically."
        "允许修改工作区。切换权限会在新的原生进程中恢复同一会话。" ->
            "Allow changes in the workspace. Changing permissions resumes this chat in a new process."
        "电脑未授权命令执行，仅可读取历史。" -> "Commands are disabled on the computer. You can only view history."
        "电脑未授权命令执行，已将权限收窄为逐次确认。" -> "Commands are disabled on the computer. Each action now needs approval."
        "独立 Turbo 对话会跳过大部分工具审批。需要常规权限时请新建普通对话。" ->
            "Turbo skips most tool approvals. Start a regular chat to use normal permissions."
        "此对话会跳过大部分工具审批，包括被群聊 @ 唤醒时的调用。普通对话的权限不变。" ->
            "This chat skips most tool approvals, including calls triggered by group mentions. Regular chats keep their permissions."
        else -> value
    }
}

private fun Long.tokenCount() = "%,d".format(AppLanguage.locale, this)

private fun WindowUsage.description(): String {
    val amount = used?.let { (if (estimated) usageText("约 ", "≈ ") else "") + it.tokenCount() }
    val capacity = limit?.tokenCount()
    return when {
        amount != null && capacity != null -> usageText("已用 $amount / $capacity tokens", "$amount of $capacity tokens used")
        amount != null -> usageText("已用 $amount tokens，窗口容量未知", "$amount tokens used · Window size unknown")
        capacity != null -> usageText("窗口容量 $capacity tokens", "Context window · $capacity tokens")
        else -> usageText("尚未收到上下文用量", "No context usage reported yet")
    }
}

@Composable
internal fun ComposerControls(model: ChatModel, enabled: Boolean, modifier: Modifier) {
    val state = model.screen
    val settings = state.controls
    if (state.route.projected) {
        Row(modifier) {
            if (state.supports("controls") && state.canChat) TextButton(onClick = { model.panel(Panel.ProjectionSettings) },
                enabled = enabled && !state.feed.task.running) { Text(usageText("会话设置", "Settings")) }
        }
        return
    }
    if (settings == Controls()) {
        Spacer(modifier)
        return
    }
    val active = enabled && settings.editable && !state.feed.task.running
    Row(modifier, verticalAlignment = Alignment.CenterVertically) {
        if (settings.commands.isNotEmpty()) Text("/", Modifier.clickable(enabled = enabled, role = Role.Button) {
            model.panel(Panel.Commands)
        }.semantics { contentDescription = usageText("命令和技能", "Commands and skills") }.padding(horizontal = 10.dp, vertical = 8.dp),
            fontSize = 18.sp, fontWeight = titleWeight, color = palette.primary)
        Row(Modifier.weight(1f), horizontalArrangement = Arrangement.Start,
            verticalAlignment = Alignment.CenterVertically) options@{
            if (state.route.page == Page.Agent) {
                WindowGauge(model)
                Text(settings.model?.label.orEmpty().ifBlank { usageText("默认模型", "Default model") },
                    Modifier.weight(1f), maxLines = 1, overflow = TextOverflow.Ellipsis)
                return@options
            }
            val label = settings.model?.label.orEmpty().ifBlank { state.route.providerName }
            Row(Modifier.weight(1f, fill = false).clickable(enabled = active &&
                !settings.model?.choices.isNullOrEmpty(), role = Role.Button) { model.panel(Panel.Model) }
                .padding(vertical = 12.dp), verticalAlignment = Alignment.CenterVertically) {
                Text(label, Modifier.weight(1f, fill = false), maxLines = 1, overflow = TextOverflow.Ellipsis,
                    fontWeight = titleWeight, fontSize = 14.sp)
                Icon(Icons.Rounded.KeyboardArrowDown, usageText("选择模型", "Choose a model"), Modifier.size(16.dp))
            }
            settings.effort?.takeIf { it.choices.isNotEmpty() }?.let { effort ->
                Text(effortName(effort.value).ifEmpty { usageText("推理", "Reasoning") }, color = palette.onSurfaceVariant, fontSize = 13.sp,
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
            contentDescription = usageText("上下文窗口，", "Context window, ") + usage.copy(limit = limit).description()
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
            val label = permissionText(current?.name ?: access.value)
            val elevated = current?.elevated == true
            val color = if (!elevated) palette.onSurfaceVariant else if (palette.surface.red < 0.5f)
                Color(0xFFFFAD71) else Color(0xFFAC4800)
            Text(label, fontSize = 13.sp, color = color, fontWeight = titleWeight, maxLines = 1, overflow = TextOverflow.Ellipsis,
                modifier = Modifier.widthIn(max = 115.dp).clickable(enabled = active, role = Role.Button) { model.panel(Panel.Permission) }
                    .padding(horizontal = 5.dp, vertical = 12.dp))
        }
        Spacer(Modifier.weight(1f))
        if (state.feed.task.running) {
            CircularProgressIndicator(Modifier.size(13.dp), strokeWidth = 2.dp)
            Spacer(Modifier.width(8.dp))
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
    val active = enabled && settings.editable && !state.feed.task.running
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
                                .semantics { contentDescription = usageText("推理强度，$label", "Reasoning effort, $label") },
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
            enabled = active && values[selected].id != effort.value, modifier = Modifier.fillMaxWidth()) { Text(usageText("应用", "Apply")) }
        return
    }
    val permissions = panel == Panel.Permission
    val approval = panel == Panel.Approval
    if (permissions) {
        if (settings.notice.isNotEmpty()) Text(permissionText(settings.notice), color = palette.onSurfaceVariant)
        for (mode in state.providerInfo?.launchModes.orEmpty().filter { it.id != settings.permission?.value }) {
            TextButton(onClick = { model.panel(Panel.Launch(mode)) }, enabled = enabled) {
                Text(usageText("新建 ${mode.name} 对话", "New ${mode.name} chat"))
            }
        }
        settings.approval?.let {
            TextButton(onClick = { model.panel(Panel.Approval) }, enabled = active) {
                Text(usageText("确认方式", "Approval") + " · ${permissionText(it.label)}  ›")
            }
            Text(usageText("文件访问范围", "File access"), fontWeight = titleWeight)
        }
    }
    val setting = when { permissions -> settings.permission; approval -> settings.approval; else -> settings.model }
    val choices = setting?.choices.orEmpty()
    LazyColumn(Modifier.fillMaxWidth().heightIn(max = 440.dp)) {
        items(choices, key = { it.id }) { item ->
            Row(Modifier.fillMaxWidth().clickable(enabled = active) {
                if (setting?.value == item.id) model.panel(null)
                else model.select(when { permissions -> "permission"; approval -> "approval"; else -> "model" }, item.id)
            }.padding(vertical = 14.dp), verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text(if (permissions || approval) permissionText(item.name) else item.name, fontSize = 16.sp)
                    if (item.description.isNotBlank()) Text(if (permissions || approval) permissionText(item.description) else item.description,
                        color = palette.onSurfaceVariant, fontSize = 13.sp)
                }
                if (setting?.value == item.id) Icon(Icons.Rounded.Check, usageText("已选中", "Selected"), tint = palette.primary)
            }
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
            Text(usageText("上次发送时的上下文用量。", "Context used when you last sent a message."), color = palette.onSurfaceVariant)
            settings.capacity?.let { Text(usageText("上下文长度   ", "Context window · ") + "${it.tokenCount()} tokens") }
        } else if (state.supports("context_window") && !state.route.linked) {
            var text by remember(settings.capacity) { mutableStateOf(settings.capacity?.toString().orEmpty()) }
            val value = text.toIntOrNull()
            val canResume = settings.canResume || state.feed.messages.isNotEmpty()
            OutlinedTextField(text, { if (it.length <= 10 && it.all(Char::isDigit)) text = it },
                label = { Text(usageText("上下文长度（Token）", "Context window (tokens)")) }, placeholder = { Text(usageText("模型默认", "Model default")) },
                modifier = Modifier.fillMaxWidth(), singleLine = true, enabled = active,
                keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number))
            Text(usageText("留空使用默认值。", "Leave blank to use the default."), color = palette.onSurfaceVariant)
            Button(onClick = {
                if (canResume) model.select("window", text) else model.newWindow(value)
            }, enabled = active && (text.isEmpty() || (value ?: 0) > 0) && value?.toLong() != settings.capacity,
                modifier = Modifier.fillMaxWidth()) {
                Text(if (canResume) usageText("下轮生效", "Apply next turn") else usageText("用此窗口新建对话", "Start chat with this window"))
            }
        } else if (settings.window != null) {
            settings.window.choices.forEach { option ->
                TextButton(onClick = { model.select("window", option.id) }, enabled = active) { Text(option.name) }
            }
        } else Text(usageText("暂不支持调整。", "This setting can’t be changed."), color = palette.onSurfaceVariant)
    }
}
