package org.oea.mobile

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.rememberScrollState
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import org.json.JSONObject

internal data class ChangeLine(val hunk: Int, val old: Int?, val new: Int?, val text: String)

private val header = Regex("""^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@.*""")

internal fun readPatch(patch: String): List<ChangeLine> = buildList {
    var hunk = 0
    var old = 0
    var new = 0
    for (line in patch.lineSequence()) {
        val match = header.matchEntire(line)
        if (match != null) {
            old = match.groupValues[1].toInt()
            new = match.groupValues[2].toInt()
            add(ChangeLine(++hunk, null, null, line))
        } else if (hunk > 0 && line.isNotEmpty()) {
            when (line.first()) {
                '+' -> add(ChangeLine(hunk, null, new++, line))
                '-' -> add(ChangeLine(hunk, old++, null, line))
                ' ' -> add(ChangeLine(hunk, old++, new++, line))
            }
        }
    }
}

private fun groupName(key: String) = when (key) {
    "staged" -> usageText("已暂存", "Staged")
    "unstaged" -> usageText("未暂存", "Unstaged")
    else -> usageText("未跟踪", "Untracked")
}

private fun noteLocation(lines: List<ChangeLine>): String {
    fun range(rows: List<Int>, prefix: String) = when (rows.size) {
        0 -> null
        1 -> prefix + rows.first()
        else -> prefix + rows.first() + "–" + rows.last()
    }
    return listOfNotNull(range(lines.mapNotNull { it.old }, usageText("原行 ", "Old lines ")),
        range(lines.mapNotNull { it.new }, usageText("新行 ", "New lines "))).joinToString(" → ")
}

@Composable
internal fun GitReview(model: ChatModel, enabled: Boolean) {
    val result = model.screen.changes
    var file by remember { mutableStateOf<JSONObject?>(null) }
    val target = file
    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
        if (target != null) TextButton(onClick = { file = null; model.reviewChanges() }, enabled = enabled) {
            Text(usageText("文件", "Files"))
        }
        Text(target?.string("path") ?: result?.string("branch").orEmpty(), Modifier.weight(1f).padding(10.dp))
        TextButton(onClick = { model.reviewChanges(target) }, enabled = enabled && result != null) {
            Text(usageText("刷新", "Refresh"))
        }
    }
    if (result == null) {
        LinearProgressIndicator(Modifier.fillMaxWidth())
        return
    }
    if (result.string("state") != "ready") {
        Text(when (result.string("state")) {
            "not_git" -> usageText("项目文件夹不是 Git 仓库根目录。", "The project folder is not a Git repository root.")
            "binary" -> usageText("二进制文件", "Binary file")
            "large" -> usageText("文件太大，无法预览", "File too large to preview")
            "changed" -> usageText("文件已变化，请刷新", "File changed. Refresh to review.")
            "no_git" -> usageText("工作电脑未安装 Git", "Install Git on the project computer")
            "empty" -> usageText("空文件", "Empty file")
            "metadata" -> usageText("文件内容未变化", "File content unchanged")
            else -> usageText("暂时无法显示变更", "Changes unavailable")
        })
        return
    }
    if (target == null) {
        val entries = remember(result) { result.optJSONArray("items").objects() }
        if (entries.isEmpty()) Text(usageText("没有待审阅的变更", "No changes to review"))
        LazyColumn(Modifier.fillMaxWidth().fillMaxHeight(.65f)) {
            for ((group, files) in entries.groupBy { it.string("section") }) {
                item { Text(groupName(group), fontWeight = titleWeight) }
                items(files) { entry ->
                    Row(Modifier.fillMaxWidth().clickable(enabled = enabled) {
                        file = entry
                        model.reviewChanges(entry)
                    }.padding(vertical = 13.dp)) {
                        Text(entry.string("path"), Modifier.weight(1f))
                        if (entry.has("added")) Text("+${entry.getInt("added")}  −${entry.getInt("deleted")}")
                    }
                }
            }
            if (result.optBoolean("truncated")) item { Text(usageText("仅显示部分文件", "Showing part of the file list")) }
        }
        return
    }
    val lines = remember(result) { readPatch(result.string("patch")) }
    var anchor by remember(result) { mutableIntStateOf(-1) }
    var end by remember(result) { mutableIntStateOf(-1) }
    var note by remember(target) { mutableStateOf("") }
    val range = minOf(anchor, end)..maxOf(anchor, end)
    LazyColumn(Modifier.fillMaxWidth().fillMaxHeight(.45f)) {
        itemsIndexed(lines) { index, line ->
            val selectable = line.old != null || line.new != null
            val background = when {
                index in range -> palette.primaryContainer
                line.text.startsWith("+") -> androidx.compose.ui.graphics.Color(0x2531AB68)
                line.text.startsWith("-") -> palette.error.copy(alpha = .11f)
                else -> palette.surface
            }
            Row(Modifier.fillMaxWidth().background(background).clickable(enabled = enabled && selectable) {
                if (anchor == -1 || anchor != end || lines[anchor].hunk != line.hunk) anchor = index
                end = index
            }.padding(vertical = 8.dp)) {
                Text(listOf(line.old, line.new).joinToString(" ") { it?.toString()?.padStart(4) ?: "    " },
                    fontFamily = FontFamily.Monospace, fontSize = 12.sp, color = palette.onSurfaceVariant)
                Text(line.text, Modifier.padding(start = 6.dp).weight(1f).horizontalScroll(rememberScrollState()),
                    fontFamily = FontFamily.Monospace, fontSize = 13.sp, softWrap = false)
            }
        }
    }
    if (anchor >= 0) {
        val location = remember(lines, range, AppLanguage.locale) { noteLocation(lines.slice(range)) }
        OutlinedTextField(note, { note = it }, label = { Text(location) }, maxLines = 4, modifier = Modifier.fillMaxWidth())
        Button(enabled = enabled && note.isNotBlank(), onClick = {
            val title = usageText("请修改", "Please update") + " " + JSONObject.quote(target.string("path"))
            val comment = "$title (${groupName(target.string("section"))} · $location)\n${note.trim()}"
            val draft = model.draft
            model.draft = draft.copy(text = listOf(draft.text, comment).filter(String::isNotBlank).joinToString("\n\n"))
            model.panel(null)
        }, modifier = Modifier.fillMaxWidth()) { Text(usageText("加入草稿", "Add to draft")) }
    }
}
