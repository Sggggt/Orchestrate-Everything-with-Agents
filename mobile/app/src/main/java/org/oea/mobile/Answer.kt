package org.oea.mobile

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.InlineTextContent
import androidx.compose.foundation.text.appendInlineContent
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.material3.LocalContentColor
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.TextUnit
import com.hrm.latex.renderer.Latex
import com.hrm.latex.renderer.measure.rememberLatexMeasurer
import com.hrm.latex.renderer.model.LatexConfig
import com.hrm.latex.renderer.model.LatexTheme
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Text
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.*
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontStyle
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextDecoration
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.conflate
import kotlinx.coroutines.withContext
import org.commonmark.ext.gfm.strikethrough.Strikethrough
import org.commonmark.ext.gfm.strikethrough.StrikethroughExtension
import org.commonmark.ext.gfm.tables.*
import org.commonmark.node.*
import org.commonmark.node.Text as MarkdownText
import org.commonmark.parser.Parser

private val markdown = Parser.builder().extensions(listOf(TablesExtension.create(), StrikethroughExtension.create())).build()
private fun Node.children() = generateSequence(firstChild) { it.next }

private val LocalFormulas = staticCompositionLocalOf<List<Formula>> { emptyList() }

private fun AnnotatedString.Builder.inline(node: Node, code: Color, accent: Color, formulas: List<Formula>) {
    fun contents() = node.children().forEach { inline(it, code, accent, formulas) }
    when (node) {
        is MarkdownText -> {
            val text = node.literal
            var cursor = 0
            if (formulas.isNotEmpty()) for (marker in mathMarker.findAll(text)) {
                val id = marker.groupValues[1]
                val formula = id.toIntOrNull()?.let { formulas.getOrNull(it) } ?: continue
                append(text.substring(cursor, marker.range.first))
                appendInlineContent(id, formula.source)
                cursor = marker.range.last + 1
            }
            append(text.substring(cursor))
        }
        is HtmlInline -> append(node.literal)
        is SoftLineBreak, is HardLineBreak -> append('\n')
        is StrongEmphasis -> withStyle(SpanStyle(fontWeight = titleWeight)) { contents() }
        is Emphasis -> withStyle(SpanStyle(fontStyle = FontStyle.Italic)) { contents() }
        is Strikethrough -> withStyle(SpanStyle(textDecoration = TextDecoration.LineThrough)) { contents() }
        is Code -> withStyle(SpanStyle(background = code, fontFamily = FontFamily.Monospace, fontSize = 14.sp)) {
            append(node.literal)
        }
        is Link -> {
            val url = node.destination
            if (url.startsWith("https://", true) || url.startsWith("http://", true)) {
                withLink(LinkAnnotation.Url(url, TextLinkStyles(SpanStyle(color = accent,
                    textDecoration = TextDecoration.Underline)))) { contents() }
            } else contents()
        }
        // Do not execute HTML or automatically request remote images.
        is Image -> { append("▧ "); contents() }
        else -> contents()
    }
}

@Composable
private fun RichText(
    node: Node, modifier: Modifier = Modifier,
    fontWeight: FontWeight? = null, color: Color = LocalContentColor.current,
    fontSize: TextUnit = 16.sp, lineHeight: TextUnit = 25.sp, textAlign: TextAlign? = null
) {
    val background = palette.surfaceVariant
    val accent = palette.primary
    val formulas = LocalFormulas.current
    val text = remember(node, background, accent, formulas) {
        buildAnnotatedString { inline(node, background, accent, formulas) }
    }
    val spans = text.getStringAnnotations(0, text.length)
    val content = if (spans.isEmpty()) emptyMap() else {
        val config = remember(fontSize, color) { LatexConfig(fontSize = fontSize, theme = LatexTheme.light(color)) }
        val measurer = rememberLatexMeasurer(config)
        remember(text, formulas, measurer) {
            buildMap<String, InlineTextContent> {
                for (span in spans) {
                    val formula = span.item.toIntOrNull()?.let { formulas.getOrNull(it) } ?: continue
                    measurer.inlineContent(formula.tex)?.let { put(span.item, it) }
                }
            }
        }
    }
    Text(text, modifier, fontWeight = fontWeight, color = color, fontSize = fontSize, lineHeight = lineHeight,
        textAlign = textAlign, inlineContent = content)
}

@Composable
private fun ParagraphText(node: Node) {
    val token = (node.firstChild as? MarkdownText)?.literal?.takeIf { node.firstChild == node.lastChild }
    val index = token?.let { mathMarker.matchEntire(it) }?.groupValues?.get(1)?.toIntOrNull()
    val formula = index?.let { LocalFormulas.current.getOrNull(it) }
    if (formula?.display == true) {
        val ink = LocalContentColor.current
        val config = remember(ink) {
            LatexConfig(fontSize = 18.sp, theme = LatexTheme.light(ink), accessibilityEnabled = true)
        }
        Box(Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()).padding(vertical = 8.dp),
            contentAlignment = Alignment.Center) {
            Latex(latex = formula.tex, config = config)
        }
    } else RichText(node)
}

@Composable
private fun MarkdownTable(table: TableBlock) {
    val rows = remember(table) {
        table.children().flatMap { it.children() }.map { it.children().filterIsInstance<TableCell>().toList() }.toList()
    }
    if (rows.isEmpty() || rows.first().isEmpty()) return
    val widths = remember(table) {
        rows.first().indices.map { i ->
            val chars = rows.maxOf { row ->
                row.getOrNull(i)?.children()?.sumOf { child ->
                    val value = (child as? MarkdownText)?.literal ?: (child as? Code)?.literal.orEmpty()
                    value.length + value.count { it.code > 255 }
                } ?: 0
            }
            (chars * 8 + 28).coerceIn(94, 248).dp
        }
    }
    // One scroll container and shared column widths keep the header aligned with every row.
    BoxWithConstraints(Modifier.fillMaxWidth().clip(RoundedCornerShape(12.dp)).border(1.dp, palette.outlineVariant, RoundedCornerShape(12.dp))) {
    val spare = (maxWidth - widths.fold(0.dp) { total, width -> total + width } - (widths.size + 1).dp)
        .coerceAtLeast(0.dp) / widths.size
    Column(Modifier.horizontalScroll(rememberScrollState()).background(palette.outlineVariant).padding(1.dp),
        verticalArrangement = Arrangement.spacedBy(1.dp)) {
        rows.forEachIndexed { index, cells ->
            Row(Modifier.height(IntrinsicSize.Min), horizontalArrangement = Arrangement.spacedBy(1.dp)) {
                cells.forEachIndexed { i, cell ->
                    val fill = when {
                        cell.isHeader -> palette.primaryContainer
                        index % 2 == 0 -> palette.surfaceVariant
                        else -> palette.surface
                    }
                    RichText(cell, Modifier.width(widths[i]+spare).fillMaxHeight().background(fill).padding(11.dp),
                        fontWeight = if (cell.isHeader) titleWeight else null,
                        color = if (cell.isHeader) palette.onPrimaryContainer else palette.onSurface,
                        fontSize = 14.sp, lineHeight = 21.sp, textAlign = when (cell.alignment) {
                            TableCell.Alignment.RIGHT -> TextAlign.End
                            TableCell.Alignment.CENTER -> TextAlign.Center
                            else -> TextAlign.Start
                        })
                }
            }
        }
    }
    }
}

@Composable
private fun CodeBlock(text: String, language: String) {
    Column(Modifier.fillMaxWidth().background(palette.surfaceContainerLow, cardShape)
        .border(1.dp, palette.outlineVariant, cardShape).padding(horizontal = 14.dp, vertical = 8.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(language.ifBlank { usageText("代码", "Code") }, Modifier.weight(1f), color = palette.onSurfaceVariant,
                fontFamily = FontFamily.Monospace, fontSize = 15.sp, maxLines = 1)
            CopyButton(text)
        }
        Text(text, Modifier.horizontalScroll(rememberScrollState()).padding(top = 6.dp, bottom = 6.dp),
            fontFamily = FontFamily.Monospace, fontSize = 14.sp, lineHeight = 21.sp)
    }
}

@Composable
private fun Blocks(parent: Node) {
    Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
        for (node in parent.children()) {
            when (node) {
                is TableBlock -> MarkdownTable(node)
                is Heading -> RichText(node, fontWeight = titleWeight, fontSize = when (node.level) { 1 -> 21.sp; 2 -> 18.sp; else -> 16.sp }, lineHeight = 27.sp)
                is FencedCodeBlock -> CodeBlock(node.literal.removeSuffix("\n"), node.info.orEmpty())
                is IndentedCodeBlock -> CodeBlock(node.literal.removeSuffix("\n"), "")
                is HtmlBlock -> Text(node.literal)
                is ThematicBreak -> HorizontalDivider()
                is BlockQuote -> Row(Modifier.height(IntrinsicSize.Min)) {
                    Spacer(Modifier.width(3.dp).fillMaxHeight().background(palette.primary))
                    Spacer(Modifier.width(10.dp))
                    Blocks(node)
                }
                is ListBlock -> {
                    val start = (node as? OrderedList)?.markerStartNumber ?: 1
                    node.children().forEachIndexed { i, child ->
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            Text(if (node is OrderedList) "${start + i}." else "•", fontWeight = titleWeight, lineHeight = 25.sp)
                            Blocks(child)
                        }
                    }
                }
                else -> ParagraphText(node)
            }
        }
    }
}

@Composable
internal fun Answer(text: String) {
    val latest = rememberUpdatedState(text)
    val document by produceState<Pair<Node, List<Formula>>?>(null) {
        // Parse off the UI thread. Superseded frames can be skipped, but each parse sees the whole message.
        snapshotFlow { latest.value }.conflate().collect { body ->
            value = withContext(Dispatchers.Default) {
                val parsed = protectFormulas(body)
                markdown.parse(parsed.text) to parsed.formulas
            }
        }
    }
    document?.let { (node, formulas) ->
        CompositionLocalProvider(LocalFormulas provides formulas) {
            SelectionContainer { Blocks(node) }
        }
    }
}
