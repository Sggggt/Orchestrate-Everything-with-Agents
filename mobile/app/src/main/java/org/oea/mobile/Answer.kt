package org.oea.mobile

import androidx.compose.foundation.background
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

private data class Part(val text: String, val language: String? = null)

private fun blocks(text: String): List<Part> {
    val result = mutableListOf<Part>()
    val block = StringBuilder()
    var language: String? = null
    fun finish() {
        if (block.isNotEmpty()) result.add(Part(block.toString().trimEnd('\n'), language))
        block.clear()
    }
    for (line in text.lineSequence()) {
        if (line.trimStart().startsWith("```")) {
            finish()
            language = if (language == null) line.trim().drop(3) else null
        } else if (line.isNotBlank() || block.isNotEmpty() || language != null) block.appendLine(line)
    }
    finish()
    return result.ifEmpty { listOf(Part(text)) }
}

private fun format(text: String, background: Color): AnnotatedString = buildAnnotatedString {
    text.lineSequence().forEachIndexed { index, line ->
        if (index != 0) append('\n')
        val heading = line.takeWhile { it == '#' }.length
        if (heading in 1..6 && line.getOrNull(heading) == ' ') {
            withStyle(SpanStyle(fontWeight = titleWeight, fontSize = if (heading < 3) 19.sp else 17.sp)) {
                append(line.substring(heading + 1))
            }
        } else {
            var start = 0
            if (line.startsWith("- ") || line.startsWith("* ")) {
                append("• ")
                start = 2
            }
            while (start < line.length) {
                val token = when {
                    line[start] == '`' -> "`"
                    line.startsWith("**", start) -> "**"
                    else -> null
                }
                if (token == null) {
                    append(line[start++])
                    continue
                }
                val end = line.indexOf(token, start + token.length)
                if (end < 0) {
                    append(token)
                    start += token.length
                } else {
                    val style = if (token == "**") SpanStyle(fontWeight = titleWeight)
                        else SpanStyle(background = background, fontFamily = FontFamily.Monospace, fontSize = 14.sp)
                    withStyle(style) { append(line.substring(start + token.length, end)) }
                    start = end + token.length
                }
            }
        }
    }
}

@Composable
internal fun Answer(text: String) {
    val parts = remember(text) { blocks(text) }
    val background = palette.background
    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        for (part in parts) {
            if (part.language == null) {
                val annotated = remember(part.text, background) { format(part.text, background) }
                SelectionContainer { Text(annotated, lineHeight = 25.sp) }
            } else {
                Column(Modifier.fillMaxWidth().background(background, cardShape).padding(horizontal = 12.dp)) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Text(part.language.ifBlank { "代码" }, Modifier.weight(1f), color = palette.onSurfaceVariant,
                            fontFamily = FontFamily.Monospace, fontSize = 15.sp, maxLines = 1)
                        CopyButton(part.text)
                    }
                    SelectionContainer(Modifier.horizontalScroll(rememberScrollState()).padding(bottom = 12.dp)) {
                        Text(part.text, fontFamily = FontFamily.Monospace, fontSize = 14.sp, lineHeight = 21.sp)
                    }
                }
            }
        }
    }
}
