package org.oea.mobile

/** Protect TeX syntax before CommonMark consumes escapes, emphasis or table separators. */
internal data class Formula(val tex: String, val source: String, val display: Boolean)
internal data class MathSource(val text: String, val formulas: List<Formula> = emptyList())

internal val mathMarker = Regex("\uE000([0-9]+)\uE001")
private val fenceLine = Regex(""" {0,3}(\x60{3,}|~{3,}).*""")
private val brackets = listOf("\$\$" to "\$\$", "\\[" to "\\]", "\\(" to "\\)", "\$" to "\$")

internal fun protectFormulas(raw: String): MathSource {
    if ('$' !in raw && '\\' !in raw) return MathSource(raw)
    val text = raw.replace('\uE000', '�').replace('\uE001', '�')
    val formulas = mutableListOf<Formula>()
    val result = StringBuilder()
    var index = 0
    var last = 0
    var fence: String? = null
    while (index < text.length) {
        if (index == 0 || text[index - 1] == '\n') {
            val end = text.indexOf('\n', index).let { if (it < 0) text.length else it }
            val line = text.substring(index, end)
            val token = fenceLine.matchEntire(line)?.groupValues?.get(1)
            if (token != null || fence != null || line.startsWith("    ") || line.startsWith('\t')) {
                if (fence == null) fence = token
                else if (token != null && token.startsWith(fence) && line.trim() == token) fence = null
                index = end + 1
                continue
            }
        }
        val char = text[index]
        if (char == ']' && text.getOrNull(index + 1) == '(') {
            index += 2
            while (index < text.length && text[index] != ')' && !text[index].isWhitespace()) index++
            continue
        }
        if (char == '\u0060') {
            var start = index + 1
            while (text.getOrNull(start) == char) start++
            val marker = text.substring(index, start)
            val end = text.indexOf(marker, start)
            index = if (end < 0) start else end + marker.length
            continue
        }
        if (char != '$' && char != '\\') { index++; continue }
        val pair = brackets.firstOrNull { text.startsWith(it.first, index) }
        if (pair == null) { index += 2; continue }
        val (open, close) = pair
        val display = open == "\$\$" || open == "\\["
        val start = index + open.length
        if (open == "\$" && text.getOrNull(start)?.isWhitespace() == true) { index = start; continue }
        var j = start
        while (j < text.length && j - start <= 4096) {
            if (text.startsWith(close, j) || (!display && text[j] == '\n') || text[j] == '\u0060') break
            if (text[j] == '\\') j++
            j++
        }
        if (!text.startsWith(close, j) || j - start > 4096 || j == start ||
            (open == "\$" && (text[j - 1].isWhitespace() || text.getOrNull(j + 1)?.isDigit() == true))) {
            index = start
            continue
        }
        val body = text.substring(start, j).trim()
        val end = j + close.length
        if (body.isNotEmpty()) {
            result.append(text, last, index)
            if (display) result.append("\n\n")
            result.append('\uE000').append(formulas.size).append('\uE001')
            if (display) result.append("\n\n")
            formulas += Formula(body, text.substring(index, end), display)
            last = end
        }
        index = end
    }
    return MathSource(result.append(text, last, text.length).toString(), formulas)
}
