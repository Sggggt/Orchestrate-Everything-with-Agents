package org.oea.mobile

import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.material3.*
import androidx.compose.runtime.Composable
import androidx.compose.runtime.key
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import org.json.JSONObject

internal data class Child(val id: String, val name: String, val state: String) {
    constructor(row: JSONObject) : this(row.getString("id"), titleForUi(row.string("title"), usageText("子代理", "Subagent")), row.string("state"))
}

internal data class ChildView(
    val current: Child, val parents: List<Child>, val nested: List<Child> = emptyList(),
    val messages: List<Message> = emptyList(), val cursor: Any? = null,
    val live: String = "", val loaded: Boolean = false
)

@OptIn(ExperimentalMaterial3Api::class)
@Composable
internal fun ChildSheet(view: ChildView, model: ChatModel) {
    val state = model.screen
    ModalBottomSheet(onDismissRequest = { model.viewChild(null) }, containerColor = palette.background,
        sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true)) {
        Column(Modifier.fillMaxWidth().padding(horizontal = 18.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(usageText("子任务 · 只读", "Subagents · Read-only"), Modifier.weight(1f), fontWeight = titleWeight)
                TextButton({ model.readChild() }, enabled = state.online) { Text(usageText("刷新", "Refresh")) }
            }
            Row(Modifier.horizontalScroll(rememberScrollState())) {
                if (view.parents.isEmpty()) for (child in state.children) {
                    FilterChip(view.current.id == child.id, { model.viewChild(child) }, {
                        Text(child.name)
                        Spacer(Modifier.width(8.dp))
                        TaskState(child.state)
                    }, enabled = state.online)
                    Spacer(Modifier.width(6.dp))
                } else {
                    for ((i, parent) in view.parents.withIndex()) TextButton(
                        { model.viewChild(parent, view.parents.take(i)) }, enabled = state.online
                    ) { Text(parent.name + " ›") }
                    Text(view.current.name, Modifier.align(Alignment.CenterVertically), fontWeight = titleWeight)
                }
            }
            if (view.nested.isNotEmpty()) Row(Modifier.horizontalScroll(rememberScrollState())) {
                for (child in view.nested) TextButton(
                    { model.viewChild(child, view.parents + view.current) }, enabled = state.online
                ) { Text("" + child.name) }
            }
            if (!view.loaded) LinearProgressIndicator(Modifier.fillMaxWidth())
            if (view.loaded && view.messages.isEmpty() && view.live.isBlank()) {
                EmptyView(if (view.current.state == "running") usageText("正在处理…", "Working…") else usageText("暂无可查看的消息", "No messages yet"))
            }
            key(view.current.id) {
                LazyColumn(Modifier.fillMaxWidth().fillMaxHeight(0.75f), reverseLayout = true,
                    verticalArrangement = Arrangement.spacedBy(10.dp), contentPadding = PaddingValues(vertical = 12.dp)) {
                    if (view.live.isNotBlank()) item { TranscriptMessage(state.route, Message("", "assistant", "", view.live), streaming = true) }
                    items(view.messages.asReversed(), key = { it.id }) { row ->
                        if (row.isWorkStep) WorkSteps(state.route, listOf(row))
                        else TranscriptMessage(state.route, row)
                    }
                    if (view.cursor != null) item { MoreButton(usageText("加载更早的消息", "Earlier messages"), state.online) { model.readChild(true) } }
                }
            }
        }
    }
}
