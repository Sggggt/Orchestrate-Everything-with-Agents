package org.oea.mobile

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.foundation.BorderStroke
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.ArrowDropDown
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import org.json.JSONObject
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

internal fun usageText(zh: String, en: String) = if (Locale.getDefault().language == "zh") zh else en
private val series = listOf(Color(0xff3284b5), Color(0xff23a18a), Color(0xffd38b35), Color(0xff7892a2), Color(0xffd46960))
private val providers = mapOf("codex" to "Codex", "claude-code" to "Claude Code", "antigravity" to "Antigravity",
    "hermes" to "Hermes", "deepseek-harness" to "DeepSeek Harness", "oea" to "OEA")
private fun JSONObject.list(key: String): List<JSONObject> {
    val a = optJSONArray(key) ?: return emptyList()
    return List(a.length()) { a.getJSONObject(it) }
}
private fun JSONObject.deviceName() = string("name").ifBlank { usageText("所连电脑", "Connected computer") }
private fun JSONObject.modelName() = string("model").ifBlank { providers[string("provider")] ?: string("provider") }
private fun JSONObject.countTokens() = optLong("input_tokens") + optLong("output_tokens")
private fun compact(value: Long): String = when {
    value >= 1000000 -> "%.2fM".format(value / 1000000.0)
    value >= 1000 -> "%.1fK".format(value / 1000.0)
    else -> value.toString()
}
private fun amount(value: Long, currency: String): String {
    val number = if (value in 1..9999) "%.6f".format(value / 1e6).trimEnd('0') else "%.2f".format(value / 1e6)
    return (if (currency == "USD") "$" else "$currency ") + number
}
private fun List<JSONObject>.metric(index: Int) = filter {
    when(index) {
        0 -> it.string("billing") == "api" && !it.isNull("amount_micros")
        1 -> it.string("billing") == "subscription" && !it.isNull("amount_micros")
        else -> !it.isNull("input_tokens") || !it.isNull("output_tokens")
    }
}
private fun List<JSONObject>.display(index: Int): String {
    val rows = metric(index)
    if (rows.isEmpty()) return "—"
    if (index == 2) return compact(rows.sumOf { it.countTokens() })
    val totals = rows.groupBy { it.string("currency") }.map { (currency, entries) ->
        amount(entries.sumOf { it.optLong("amount_micros") }, currency)
    }
    return (if (index == 0 && rows.any { it.string("kind") != "actual" }) "≈ " else "") + totals.joinToString(" · ")
}
private fun JSONObject.period(): String {
    val m = optInt("minutes")
    return string("name").ifBlank {
        when {
            m == 10080 -> usageText("每周", "Weekly")
            m % 1440 == 0 -> "${m/1440}" + usageText(" 天", "d")
            m % 60 == 0 -> "${m/60}" + usageText(" 小时", "h")
            else -> "$m min"
        }
    }
}
private fun JSONObject.fresh() = isNull("reset_at") || optLong("reset_at") > System.currentTimeMillis()
private fun date(ms: Long) = SimpleDateFormat("MM/dd HH:mm", Locale.getDefault()).format(Date(ms))

private data class Meter(val report: JSONObject, val windows: List<JSONObject>) {
    val id = windows.first().string("limit_id")
    val imported = windows.first().optInt("imported", report.optInt("imported"))
    val measured = windows.first().optLong("measured_at", report.optLong("measured_at"))
}

private fun latestMeters(reports: List<JSONObject>) = reports.flatMap { report ->
    report.list("windows").groupBy { it.string("limit_id") }.values.map { Meter(report, it) }
}.groupBy { it.id }.values.map { observations ->
    observations.minWith(compareBy<Meter> { it.imported }.thenByDescending { it.measured })
}

@Composable
private fun Quota(account: JSONObject, subtitle: String, windows: List<JSONObject> = account.list("windows")) {
    OutlinedCard(Modifier.fillMaxWidth(), shape = cardShape, border = BorderStroke(1.dp, palette.outlineVariant), colors = CardDefaults.outlinedCardColors(containerColor = palette.surface)) {
        Column(Modifier.padding(horizontal = 18.dp, vertical = 16.dp), verticalArrangement = Arrangement.spacedBy(13.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Box(Modifier.size(30.dp).clip(RoundedCornerShape(10.dp)).background(palette.primaryContainer),
                    contentAlignment = Alignment.Center) {
                    Icon(painterResource(R.drawable.usage), null, tint = palette.primary, modifier = Modifier.size(18.dp))
                }
                Spacer(Modifier.width(10.dp))
                Text(account.modelName(), Modifier.weight(1f), fontSize = 16.sp, fontWeight = titleWeight,
                    maxLines = 2, overflow = TextOverflow.Ellipsis)
                Spacer(Modifier.width(8.dp))
                val identity = if (account.string("account").isBlank()) usageText("未识别账号", "Unidentified account") + "\n" else ""
                Text(identity + subtitle, Modifier.widthIn(max = 144.dp), color = palette.onSurfaceVariant, fontSize = 12.sp,
                    maxLines = 4, overflow = TextOverflow.Ellipsis)
            }
            for (w in windows) {
                val remaining = w.optDouble("remaining")
                val valid = w.fresh()
                val color = if (remaining <= 20) Color(0xffdd843b) else series[1]
                Column(verticalArrangement = Arrangement.spacedBy(5.dp)) {
                    if (w.string("limit_id").isNotBlank()) Text(w.string("limit_id"), fontSize = 13.sp, fontWeight = titleWeight)
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Text(w.period(), fontSize = 13.sp)
                        Text(if (!valid) usageText("  待更新", "  Pending")
                            else if (remaining == 0.0) usageText("  已用尽", "  Used up")
                            else usageText("  剩余 ${remaining.toInt()}%", "  ${remaining.toInt()}% left"), Modifier.weight(1f), fontSize = 13.sp,
                            fontWeight = titleWeight, color = if (valid && remaining <= 20) palette.error else palette.onSurface)
                        if (!w.isNull("reset_at")) Text(date(w.optLong("reset_at")) + usageText(" 重置", " reset"),
                            fontSize = 12.sp, color = palette.onSurfaceVariant)
                    }
                    Box(Modifier.fillMaxWidth().height(6.dp).clip(RoundedCornerShape(5.dp)).background(palette.surfaceVariant)) {
                        if (valid) Box(Modifier.fillMaxHeight().fillMaxWidth((remaining / 100).toFloat().coerceIn(0f,1f)).background(color))
                    }
                }
            }
            if (System.currentTimeMillis() - account.optLong("measured_at") > 900000)
                Text(usageText("上次更新 ", "Updated ") + date(account.optLong("measured_at")), fontSize = 12.sp, color = palette.onSurfaceVariant)
        }
    }
}

@Composable
private fun Breakdown(rows: List<JSONObject>) {
    val first = rows.first()
    val type = when (first.string("billing")) {
        "api" -> "API"
        "subscription" -> usageText("订阅折算", "API equivalent")
        else -> usageText("付费方式未知", "Billing unknown")
    }
    val billing = when (first.string("kind")) {
        "actual" -> usageText("实扣", "Billed")
        "snapshot" -> usageText("按当时价格计算", "Recorded price")
        "custom" -> usageText("自定价估算", "Custom rate")
        "estimate" -> usageText("工具估算", "Tool estimate")
        "catalog" -> usageText("标准价估算", "List price")
        else -> usageText("未定价", "Unpriced")
    }
    val source = when (first.string("origin")) {
        "external" -> usageText("其他客户端", "Other clients")
        "conversation" -> usageText("第三方会话", "Chat")
        else -> "OEA"
    }
    fun total(key: String) = rows.mapNotNull { if (it.isNull(key)) null else it.getLong(key) }.takeIf { it.isNotEmpty() }?.sum()
    val cost = total("amount_micros")?.let { amount(it, first.string("currency")) } ?: "—"
    Column(Modifier.fillMaxWidth().padding(vertical = 6.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
        Row { Text(first.modelName(), Modifier.weight(1f), fontWeight = titleWeight)
            Text(cost, fontWeight = titleWeight) }
        Text("$source · $type · $billing", fontSize = 12.sp, color = palette.onSurfaceVariant)
        if (first.string("time_precision") == "aggregate") Text(
            usageText("会话累计，时间近似", "Session total, approximate time"), fontSize = 12.sp, color = palette.onSurfaceVariant)
        val fields = listOf("input_tokens", "output_tokens", "cache_read", "cache_write")
        val labels = listOf(usageText("输入","In"),usageText("输出","Out"),usageText("缓存读","Read"),usageText("缓存写","Write"))
        Text(fields.mapIndexed { i,k -> labels[i] + " " + (total(k)?.let(::compact) ?: "—") }.joinToString("   "),
            fontSize = 12.sp, color = palette.onSurfaceVariant)
    }
    HorizontalDivider(color = palette.outlineVariant)
}
private fun List<JSONObject>.grouped() = groupBy { row ->
    listOf("provider","model","origin","currency","billing","kind","time_precision").map { row.string(it) }
}.values.toList()

@OptIn(ExperimentalMaterial3Api::class)
@Composable
internal fun UsageIndicator(data: JSONObject) {
    var expanded by remember { mutableStateOf(false) }
    val rows = data.list("items")
    val limits = data.list("limits")
    val window = limits.flatMap { it.list("windows") }.filter { it.fresh() }.minByOrNull { it.optDouble("remaining") }
    val label = when {
        rows.metric(0).isNotEmpty() -> rows.display(0) + if (rows.any { it.string("billing")=="api" && it.isNull("amount_micros") }) usageText(" · 部分"," · Partial") else ""
        window != null -> window.period() + usageText("余 ", " · ") + window.optDouble("remaining").toInt() + "%"
        rows.metric(2).isNotEmpty() -> rows.display(2) + " tokens"
        else -> return
    }
    Text(label, Modifier.widthIn(max = 156.dp).clickable { expanded = true }
        .padding(horizontal = 8.dp, vertical = 12.dp), maxLines = 1, overflow = TextOverflow.Ellipsis,
        fontSize = 12.sp, fontWeight = titleWeight, color = palette.primary)
    if (expanded) ModalBottomSheet(onDismissRequest = { expanded = false }, containerColor = palette.surface) {
        LazyColumn(Modifier.fillMaxWidth().weight(1f, fill = false), contentPadding = PaddingValues(18.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp)) {
            items(limits) { Quota(it, usageText("账号额度","Account limits")) }
            items(rows.grouped()) { Breakdown(it) }
        }
    }
}

@Composable
private fun UsageChart(devices: List<JSONObject>, records: List<List<JSONObject>>, days: Int, metric: Int, colors: List<Color>) {
    val count = if (days == 1) 24 else days
    val currencies = if (metric == 2) listOf("") else records.flatten().metric(metric).map { it.string("currency") }.distinct()
    for (currency in currencies) {
        val bars = List(devices.size) { LongArray(count) }
        records.forEachIndexed { j,rows ->
            rows.metric(metric).forEach { r ->
                val i = r.optInt("bucket", -1)
                if (i in 0 until count && (metric == 2 || r.string("currency") == currency))
                    bars[j][i] += if (metric == 2) r.countTokens() else r.optLong("amount_micros")
            }
        }
        val peak = (0 until count).maxOf { i -> bars.sumOf { it[i] } }
        if (peak == 0L) continue
        val line = palette.outlineVariant
        val label = if (metric == 2) compact(peak) else amount(peak, currency)
        Text(usageText("单时段最高 ", "Peak ") + label, fontSize = 12.sp, color = palette.onSurfaceVariant)
        Spacer(Modifier.height(12.dp))
        Canvas(Modifier.fillMaxWidth().height(112.dp).semantics { contentDescription = label }) {
            val dx = size.width / count
            for (i in 0..2) drawLine(line, Offset(0f, i * size.height / 2), Offset(size.width, i * size.height / 2))
            for (i in 0 until count) {
                var y = size.height
                bars.forEachIndexed { j,bar ->
                    val h = size.height * bar[i] / peak
                    y -= h
                    if (h > 0) drawRoundRect(colors[j], Offset(dx*(i+.21f),y), Size(dx*.58f,h),
                        cornerRadius = CornerRadius(minOf(3.dp.toPx(), dx*.12f, h/2)))
                }
            }
        }
        Row(Modifier.fillMaxWidth().padding(top = 6.dp), horizontalArrangement = Arrangement.SpaceBetween) {
            val date = SimpleDateFormat("MM/dd", Locale.getDefault())
            val ticks = if (count == 7) 4 else 5
            repeat(ticks) {
                val bucket = (count-1)*it/(ticks-1)
                Text(if (days == 1) "$bucket:00" else date.format(Date(System.currentTimeMillis()-(count-1-bucket)*86400000L)),
                    fontSize = 12.sp, color = palette.onSurfaceVariant)
            }
        }
    }
}

@Composable
internal fun UsagePage(state: Screen, model: ChatModel) {
    var selected by rememberSaveable { mutableStateOf("") }
    var metric by rememberSaveable { mutableIntStateOf(0) }
    var source by rememberSaveable { mutableStateOf("") }
    var pickingSource by remember { mutableStateOf(false) }
    val sources = mapOf("" to usageText("全部来源", "All sources"), "oea" to "OEA",
        "conversation" to usageText("外部智能体", "Other agents"), "external" to usageText("其他客户端", "Other clients"))
    val devices = remember(state.usage) { state.usage?.list("devices").orEmpty() }
    LaunchedEffect(devices) {
        if (state.usage != null && selected.isNotEmpty() && devices.none { it.string("id") == selected }) selected = ""
    }
    val chosen = devices.filter { selected.isBlank() || selected == it.string("id") }.ifEmpty { devices }
    val colors = chosen.map { series[devices.indexOf(it) % series.size] }
    val records = chosen.map { d -> d.list("items").filter { source.isEmpty() || it.string("origin") == source } }
    val rows = records.flatten()
    val groups = devices.flatMap { d -> d.list("limits").filter {
        it.string("account").isNotBlank() || d in chosen
    }.map { d to it } }.groupBy { (_,a) -> a.string("provider") to a.string("account") }
        .values.filter { list -> list.any { it.first in chosen } }
    val (accounts, unidentified) = groups.partition { it.first().second.string("account").isNotBlank() }
    val known = accounts.groupBy { it.first().second.string("provider") }
    val primary = unidentified.filter { it.first().second.string("provider") !in known }
        .map { group -> group.maxBy { it.second.optLong("measured_at") } }
    val other = unidentified.flatten().filter { it !in primary }
    var expanded by remember(selected) { mutableStateOf(false) }
    fun sourceLabel(record: Pair<JSONObject, JSONObject>) = record.first.deviceName() +
        if (record.second.optInt("imported") == 1) usageText(" · 历史", " · History") else ""
    val labels = listOf(usageText("API 消费","API cost"),usageText("订阅折算","Equivalent"),usageText("使用量","Tokens"))
    LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
        item {
            if (devices.size > 1) Row(Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                FilterChip(selected.isBlank(), { selected = "" }, label = { Text(usageText("全部电脑","All computers")) })
                devices.forEach { d -> FilterChip(selected == d.string("id"), { selected = d.string("id") },
                    label = { Text(d.deviceName()) }) }
            }
            if (state.loading) LinearProgressIndicator(Modifier.fillMaxWidth())
        }
        item { Text(usageText("账号额度","Account limits"), fontSize = 17.sp, fontWeight = titleWeight) }
        if (groups.isEmpty() && !state.loading) item {
            Text(usageText("暂未收到额度信息","Limits appear when a supported tool reports them."),
                color = palette.onSurfaceVariant, fontSize = 13.sp)
        }
        items(accounts) { matches ->
            val meters = latestMeters(matches.map { it.second })
            val card = meters.firstOrNull { it.id.isBlank() }?.report ?: matches.first().second
            val owners = matches.map { it.first.deviceName() }
            val toolAccounts = known.getValue(card.string("provider"))
            val code = if (toolAccounts.size > 1) {
                val number = toolAccounts.sortedBy { it.first().second.string("account") }.indexOf(matches) + 1
                usageText("账号 $number · ", "Account $number · ")
            } else ""
            Quota(card, code + if (owners.size == 1) owners.first() else owners.size.toString()+usageText(" 台设备共用"," computers"),
                meters.flatMap { it.windows })
        }
        items(primary) { Quota(it.second, sourceLabel(it)) }
        if (other.isNotEmpty()) item {
            TextButton(onClick = { expanded = !expanded }) {
                Text(if (expanded) usageText("收起", "Collapse") else
                    usageText("无法确认归属的额度记录", "Unattributed quota readings") + " (${other.size})")
            }
            if (expanded) Text(usageText("这些记录缺少账号标识，可能来自上方已显示的账号。",
                "These readings lack an account ID and may belong to an account shown above."),
                fontSize = 13.sp, color = palette.onSurfaceVariant)
        }
        if (expanded) items(other) { Quota(it.second, sourceLabel(it)) }
        item {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(usageText("费用与用量","Cost and tokens"), Modifier.weight(1f), fontWeight = titleWeight, fontSize = 17.sp)
                Box {
                    TextButton(onClick = { pickingSource = true }) {
                        Text(sources.getValue(source), fontSize = 13.sp)
                        Icon(Icons.Rounded.ArrowDropDown, usageText("选择来源","Filter sources"))
                    }
                    DropdownMenu(pickingSource, { pickingSource = false }) {
                        for ((key,title) in sources) DropdownMenuItem(text = { Text(title) },
                            onClick = { source = key; pickingSource = false })
                    }
                }
            }
            Row(Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                listOf(1,7,30,90).forEach { days ->
                    FilterChip(days == state.days, { model.loadUsage(days) }, enabled = state.online && !state.loading,
                        label = { Text(if (days == 1) usageText("今天","Today") else days.toString()+usageText(" 天","d")) })
                }
            }
            Spacer(Modifier.height(10.dp))
            Row(Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()),
                horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                labels.forEachIndexed { i,label ->
                    Column(Modifier.widthIn(min = 104.dp).clip(RoundedCornerShape(14.dp))
                        .background(if (metric == i) palette.primaryContainer else palette.surface)
                        .clickable { metric = i }.padding(horizontal = 15.dp, vertical = 12.dp),
                        horizontalAlignment = Alignment.CenterHorizontally) {
                        Text(label, color = palette.onSurfaceVariant, fontSize = 12.sp)
                        Text(rows.display(i), fontSize = 16.sp, fontWeight = FontWeight.Bold,
                            color = if (metric == i) palette.primary else palette.onSurface)
                    }
                }
            }
        }
        item {
            Text(listOf(usageText("不含订阅折算 · ≈ 表示估算","Excludes subscriptions · ≈ estimated"),
                usageText("按 API 价格估算，不计入消费","API equivalent, excluded from cost"),
                usageText("单位为 Token，已含缓存","Tokens including cache reads"))[metric], fontSize = 12.sp, color = palette.onSurfaceVariant)
            Spacer(Modifier.height(10.dp))
            if (rows.any { it.string("time_precision") == "aggregate" }) Text(
                usageText("Hermes 会话累计按可用记录时间归期，计入合计，不绘入分时图。",
                    "Hermes session totals use the available timestamp and are excluded from time charts."), fontSize = 12.sp)
            UsageChart(chosen,records,state.days,metric,colors)
        }
        items(chosen.size) { i ->
            val device = chosen[i]
            if (records[i].isEmpty()) return@items
            Row(Modifier.fillMaxWidth().clickable { selected = if (selected.isEmpty()) device.string("id") else "" }
                .padding(vertical = 13.dp), verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(9.dp)) {
                Box(Modifier.size(10.dp).clip(RoundedCornerShape(3.dp)).background(colors[i]))
                Text(device.deviceName(), Modifier.weight(1f))
                if (!device.optBoolean("online")) Text(usageText("离线 ","Offline ") + date(device.optLong("updated_at")),fontSize = 11.sp)
                Text(records[i].display(metric), fontWeight = titleWeight)
            }
        }
        item { Text(usageText("模型明细","Model details"), fontWeight = titleWeight, fontSize = 17.sp) }
        if (rows.any { it.string("billing") == "unknown" }) item {
            Text(usageText("未确定付费方式的记录不计入合计。","Records with unknown billing are excluded. Choose billing in settings."), fontSize = 13.sp, color = palette.onSurfaceVariant)
        }
        if (rows.any { it.string("billing") != "unknown" && it.isNull("amount_micros") }) item {
            Text(usageText("合计不含未定价记录。","Unpriced records are excluded from totals."), fontSize = 13.sp, color = palette.onSurfaceVariant)
        }
        if (rows.isEmpty() && !state.loading) item { Text(usageText("这个时段暂无记录","No usage in this period"),color = palette.onSurfaceVariant) }
        items(rows.grouped()) { Breakdown(it) }
    }
    state.usageSettings?.let { UsageSettings(it,model,rows) }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun UsageSettings(settings: JSONObject, model: ChatModel, rows: List<JSONObject>) {
    var name by remember { mutableStateOf(rows.firstOrNull()?.string("model").orEmpty()) }
    val values = listOf("currency","input","output","read","write")
    val price = settings.optJSONObject("prices")?.optJSONObject(name) ?: settings.optJSONObject("catalog")?.optJSONObject(name)
    val fields = remember(name, price?.toString()) { values.map { key -> mutableStateOf(price?.string(key) ?: if (key=="currency") "USD" else "") } }
    ModalBottomSheet(onDismissRequest = { model.usageSettings(true) }, containerColor = palette.surface) {
        LazyColumn(Modifier.fillMaxWidth().weight(1f,fill=false).imePadding(), contentPadding = PaddingValues(16.dp),
            verticalArrangement = Arrangement.spacedBy(9.dp)) {
            item { Text(usageText("所连电脑的工具历史","History on connected computer"), fontWeight = titleWeight, fontSize = 18.sp)
                Text(usageText("关闭会移除导入的用量记录。","Turning off removes imported records."),fontSize = 12.sp) }
            items(settings.list("tools")) { tool ->
                val p = tool.string("provider")
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text(providers[p] ?: p,Modifier.weight(1f))
                    if (p == "antigravity") Text(usageText("仅实时","Live only"),fontSize = 12.sp)
                    else Switch(tool.optBoolean("enabled"), { model.configureUsage(JSONObject().put("provider",p).put("enabled",it)) }, enabled = !model.busy)
                }
                Row(Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    listOf("auto" to usageText("自动","Auto"),
                        "subscription" to usageText("未知按订阅","Unknown as subscription"),
                        "api" to usageText("未知按 API","Unknown as API"),
                        "force_subscription" to usageText("全部按订阅（含历史）","All as subscription (incl. history)"),
                        "force_api" to usageText("全部按 API（含历史）","All as API (incl. history)")).forEach { (k,label) ->
                        FilterChip(tool.string("billing")==k, { model.configureUsage(JSONObject().put("provider",p).put("billing",k)) },
                            enabled = !model.busy, label = { Text(label) })
                    }
                }
            }
            if (settings.list("peers").isNotEmpty()) item { Text(usageText("共享所连电脑的用量","Share this computer’s usage"),fontWeight=titleWeight) }
            items(settings.list("peers")) { row ->
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text(row.string("display_name"),Modifier.weight(1f))
                    Switch(row.optInt("shared")==1,{model.configureUsage(JSONObject().put("peer_id",row.string("peer_id")).put("shared",it))},
                        enabled = !model.busy)
                }
            }
            item {
                Text(usageText("每百万 Token 单价","Price per million tokens"), fontWeight = titleWeight,
                    modifier = Modifier.padding(top = 12.dp, bottom = 10.dp))
                OutlinedTextField(name, { name=it }, label={Text(usageText("模型","Model"))},singleLine=true, modifier=Modifier.fillMaxWidth().padding(bottom = 10.dp))
                values.forEachIndexed { i,_ ->
                    val labels = listOf(usageText("币种","Currency"),usageText("输入","Input"),usageText("输出","Output"),
                        usageText("缓存读","Cache read"),usageText("缓存写","Cache write"))
                    OutlinedTextField(fields[i].value, { fields[i].value=it }, label={Text(labels[i])},
                        keyboardOptions = KeyboardOptions(keyboardType=if(i==0) KeyboardType.Text else KeyboardType.Decimal),
                        singleLine=true, modifier=Modifier.fillMaxWidth().padding(bottom = 10.dp))
                }
                Row(horizontalArrangement=Arrangement.spacedBy(8.dp)) {
                    TextButton(onClick={model.configureUsage(JSONObject().put("model",name))},enabled=!model.busy && name.isNotBlank()) {
                        Text(usageText("恢复自动","Automatic"))
                    }
                    Button(onClick={
                        val rates=JSONObject().put("currency",fields[0].value)
                        for(i in 1..4) fields[i].value.toDoubleOrNull()?.let { rates.put(values[i],it) }
                        model.configureUsage(JSONObject().put("model",name).put("rates",rates))
                    },enabled=!model.busy && name.isNotBlank() && fields[0].value.length==3 &&
                        (1..4).all { i -> (i>2 && fields[i].value.isBlank()) || fields[i].value.toDoubleOrNull()?.let { it>=0 && it.isFinite() }==true }) {
                        Text(usageText("保存价格","Save"))
                    }
                }
                model.screen.error?.let { Text(it,color=palette.error) }
            }
        }
    }
}
