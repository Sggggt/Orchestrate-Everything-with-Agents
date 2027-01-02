package org.oea.mobile

import android.content.res.Resources
import org.json.JSONObject
import androidx.compose.ui.graphics.ImageBitmap

internal fun JSONObject.string(key: String): String = if (isNull(key)) "" else getString(key)
internal fun JSONObject.cursor(): Any? = if (isNull("cursor")) null else get("cursor")
internal inline fun <T> JSONObject.rows(read: (JSONObject) -> T): List<T> {
    val array = getJSONArray("items")
    return List(array.length()) { read(array.getJSONObject(it)) }
}

internal enum class Phase { Restoring, Idle, Connecting, Online, Reconnecting, Offline, Closing }
internal enum class Page { Usage, Projects, Sessions, Dialogs, Group, Agent, Providers, Thread }

private val generatedSuffix = Regex("""(?i)\s*·\s*[0-9a-f]{8}$""")
private val opaqueId = Regex("""(?i)\b(?:[a-z][a-z0-9_]*_)?(?:[0-9a-f]{16,}|[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12})\b""")
private val workId = Regex("""(?i)^work-[0-9a-f]{8}$""")
private val memberNumber = Regex("""\s+#(?=\d+$)""")

// Display labels only. Keep identifiers, editable values and message content untouched.
internal fun titleForUi(raw: String, fallback: String = usageText("对话", "Conversation")): String =
    raw.replace(generatedSuffix, "").replace(workId, fallback).replace(opaqueId, "")
        .replace(memberNumber, " ").trim(' ', '·', '-').ifBlank { fallback }

internal data class Entry(val id: String, val name: String, val archived: Boolean = false,
                          val registration: Long? = null, val loginId: String? = null,
                          val computer: String? = null, val lastRegistration: Long? = null, val privateId: String? = null,
                          val handoff: Boolean = false, val canStop: Boolean = false) {
    constructor(row: JSONObject) : this(row.getString("id"), row.string("name").ifBlank {
        val title = row.string("title").ifBlank { usageText("新对话", "New chat") }
        if (row.has("conversation_key")) {
            val suffix = row.getString("id").takeLast(6)
            val number = row.optLong("registration_no")
            title.replace(" · $suffix", "").replace(" #$number", "")
        } else title
    }, row.optBoolean("archived"), row.optLong("registration_no").takeIf { it > 0 },
        row.string("login_id").ifBlank { null }, lastRegistration = row.optLong("last_registration_no").takeIf { it > 0 },
        privateId = row.string("conversation_key").ifBlank { null })

    fun json(): JSONObject = JSONObject().put("id", id).put("name", name).put("archived", archived)
}

internal data class Item(
    val entry: Entry, val detail: String, val kind: String, val available: Boolean,
    val state: String, val readOnly: Boolean = false,
    val loggedIn: Boolean = false, val updatedAt: Long = 0,
    val capabilities: Set<String> = emptySet(), val launchModes: List<Choice> = emptyList(),
    val logoRevision: Long = 0, val logo: ImageBitmap? = null, val providerId: String = ""
) {
    constructor(row: JSONObject) : this(
        Entry(row), row.string("description").ifBlank { row.string("detail") },
        row.string("kind").ifBlank { row.string("role") },
        row.optBoolean("available", row.optBoolean("enabled", true)),
        if (row.string("active_run_id").isNotBlank()) "running" else row.string("state"),
        row.optBoolean("read_only"),
        row.optBoolean("logged_in"), row.optLong("updated_at"),
        row.optJSONArray("capabilities")?.let { list -> (0 until list.length()).map { list.getString(it) }.toSet() }
            ?: emptySet(), row.choices("launch_modes"), row.optLong("logo_revision", 0), providerId = row.string("provider")
    )
    val id get() = entry.id
    val name get() = entry.name
}

internal data class Route(
    val page: Page = Page.Projects, val project: Entry? = null, val session: Entry? = null,
    val provider: String? = null, val target: Entry? = null,
    val providerName: String = provider.orEmpty(), val linked: Boolean = false, val fromGroup: Boolean = false
) {
    val isChat get() = page == Page.Group || page == Page.Agent || page == Page.Thread
    val projected get() = linked && project?.computer == null
    val handoff get() = linked && project?.computer != null && target?.handoff == true
    val remoteOffline get() = project?.computer != null && project.archived
    val archived get() = session?.archived == true || remoteOffline
    val title get() = when (page) {
        Page.Usage -> usageText("用量中心", "Usage")
        Page.Projects -> usageText("我的项目", "My projects")
        Page.Sessions -> usageText("会话", "Sessions")
        Page.Dialogs -> titleForUi(session!!.name, usageText("会话", "Sessions"))
        Page.Group -> usageText("群聊", "Group chat")
        Page.Agent, Page.Thread -> titleForUi(target!!.name)
        Page.Providers -> providerName
    }
    val subtitle get() = listOfNotNull(project?.name, session?.name, provider?.let { providerName })
        .joinToString(" / ") { titleForUi(it) }
    val source get() = when (page) {
        Page.Usage -> "usage.summary"
        Page.Projects -> "projects"
        Page.Sessions -> "sessions"
        Page.Dialogs -> "instances"
        Page.Group -> "chat"
        Page.Agent -> "history"
        Page.Providers -> "provider.threads"
        Page.Thread -> "provider.history"
    }
    fun back() = if (fromGroup) Route(Page.Group, project, session) else when (page) {
        Page.Group, Page.Agent -> copy(page = Page.Dialogs, target = null)
        Page.Thread -> if (linked || target?.computer != null) Route(Page.Dialogs, project, session) else copy(page = Page.Providers, target = null)
        Page.Providers -> Route(Page.Dialogs, project, session)
        Page.Dialogs -> Route(Page.Sessions, project)
        Page.Usage -> if (project != null) Route(Page.Sessions, project) else Route()
        Page.Sessions, Page.Projects -> Route()
    }
    fun open(entry: Entry) = when (page) {
        Page.Projects -> Route(Page.Sessions, project = entry)
        Page.Sessions -> copy(page = Page.Dialogs, session = entry)
        Page.Dialogs -> copy(page = Page.Agent, target = entry)
        Page.Providers -> copy(page = Page.Thread, target = entry)
        else -> error("Not a directory")
    }
    fun args() = JSONObject().put("project_id", project?.id).put("session_id", session?.id)
        .put("registration_no", target?.registration).put("login_id", target?.loginId)
        .put("provider", provider).put(if (provider == null) "instance_id" else "thread_id", target?.id)
    fun matches(event: JSONObject): Boolean {
        if (event.string("project_id") != project?.id) return false
        if (provider != null) return session?.id == event.string("session_id") && provider == event.string("provider") &&
            (target == null || target.id == event.string("thread_id"))
        return event.string("session_id") == session?.id &&
            (target == null || event.isNull("instance_id") || target.id == event.string("instance_id"))
    }

    // Labels and availability may change while a draft or a receipt is outstanding.
    fun identity() = listOf(page.name, project?.id, session?.id, provider, target?.id, target?.privateId, linked.toString(), project?.computer)
}

internal data class ReceiptIssue(val field: String, val target: String, val reason: String, val code: String) {
    fun label(r: Resources): String {
        val text = when (reason) {
            "WAKE_EXTERNAL" -> r.getString(R.string.chat_wake_external, 1)
            "WAKE_PENDING" -> r.getString(R.string.chat_wake_pending, 1)
            "WAKE_UNCONFIRMED" -> r.getString(R.string.chat_wake_unconfirmed, 1)
            "NOT_DELIVERED" -> r.getString(R.string.chat_not_delivered)
            "WORK_NOT_ACCEPTED" -> r.getString(R.string.chat_not_accepted)
            "RECIPIENT_AMBIGUOUS", "SESSION_REQUIRED" -> r.getString(R.string.chat_choose_recipient)
            "REFERENCE_UNAVAILABLE" -> r.getString(R.string.chat_reference_unavailable)
            else -> reason
        }
        return if (code.isBlank()) text else "$text · $code"
    }
}

internal data class ReceiptTarget(
    val id: String, val name: String, val status: String, val deliveredAt: Long?, val readAt: Long?,
    val runId: String, val accepted: Boolean?, val state: String, val errorCode: String
)

private inline fun <T> JSONObject.receiptRows(field: String, parse: (JSONObject) -> T): List<T> {
    val rows = optJSONArray(field) ?: return emptyList()
    return (0 until rows.length()).mapNotNull { rows.optJSONObject(it)?.let(parse) }
}

internal data class GroupReceipt(
    val delivered: Int, val read: Int?, val queuedOffline: Int,
    val wakeExternal: Int, val wakePending: Int, val wakeUnconfirmed: Int,
    val notifyOnly: Boolean, val targets: List<ReceiptTarget>, val issues: List<ReceiptIssue>
) {
    constructor(row: JSONObject) : this(
        row.optInt("delivered"), if (row.has("read")) row.optInt("read") else null,
        row.optInt("queued_offline"), row.optInt("wake_external"),
        row.optInt("wake_pending"), row.optInt("wake_unconfirmed"), row.optBoolean("notify_only"),
        row.receiptRows("deliveries") {
            val name = it.string("instance_name").ifEmpty { it.string("name") }
            val suffix = it.string("registration_no").let { no -> if (no.isEmpty()) "" else " #$no" }
            ReceiptTarget(it.string("instance_id").ifEmpty { it.string("member_id") }, name + suffix,
                it.string("status"), it.string("delivered_at").toLongOrNull(), it.string("read_at").toLongOrNull(),
                it.string("run_id"), if (it.isNull("work_accepted")) null else it.getBoolean("work_accepted"),
                it.string("run_state"), it.string("run_error_code"))
        },
        row.receiptRows(if (row.has("receipt_issues")) "receipt_issues" else "issues") {
            ReceiptIssue(it.string("field"), it.string("target"), it.string("reason"), it.string("code"))
        }
    )

    fun label(resources: Resources): String = buildList {
        if (queuedOffline > 0) add(resources.getString(R.string.chat_queued_offline, queuedOffline))
        if (delivered > 0) {
            add(resources.getString(R.string.chat_delivered, delivered))
            if (read != null) add(resources.getString(R.string.chat_read, read))
        }
        if (wakeExternal > 0) add(resources.getString(R.string.chat_wake_external, wakeExternal))
        if (wakePending > 0) add(resources.getString(R.string.chat_wake_pending, wakePending))
        if (wakeUnconfirmed > 0) add(resources.getString(R.string.chat_wake_unconfirmed, wakeUnconfirmed))
        val problems = issues.count { !it.reason.startsWith("WAKE_") }
        if (problems > 0) add(resources.getString(R.string.chat_receipt_issues, problems))
        val linked = targets.count { it.accepted == true || it.runId.isNotEmpty() }
        if (linked > 0) add(resources.getString(R.string.chat_linked, linked))
    }.joinToString(" · ")

    fun details(r: Resources): List<String> = buildList {
        val pending = issues.groupBy { it.target }.toMutableMap()
        for (target in targets) {
            val statuses = buildList {
                add(r.getString(when {
                    target.status == "queued_offline" -> R.string.chat_queued_offline
                    target.readAt != null -> R.string.chat_read
                    else -> R.string.chat_delivered
                }, 1))
                if (notifyOnly) add(r.getString(R.string.chat_notify_only))
                if (target.accepted == true || target.runId.isNotEmpty()) add(r.getString(R.string.chat_accepted))
                when (target.state) {
                    "running" -> add(r.getString(R.string.chat_running))
                    "completed" -> add(r.getString(R.string.chat_completed))
                    "failed" -> add(r.getString(R.string.chat_failed))
                    "waiting" -> add(r.getString(R.string.chat_waiting))
                    "cancelled" -> add(r.getString(R.string.chat_cancelled))
                    "needs_review" -> add(r.getString(R.string.chat_review))
                }
                if (target.errorCode.isNotBlank()) add(target.errorCode)
                pending.remove(target.id)?.forEach { add(it.label(r)) }
            }
            add(titleForUi(target.name, r.getString(R.string.chat_recipient)) + " · " + statuses.joinToString(" · "))
        }
        for ((target, notices) in pending) {
            val name = titleForUi(target, r.getString(R.string.chat_recipient))
            add((if (target.isEmpty()) "" else "$name · ") + notices.joinToString(" · ") { it.label(r) })
        }
    }
}

internal data class Message(
    val id: String, val role: String, val name: String, val text: String,
    val time: Long = 0, val replyTo: String = "", val receipt: GroupReceipt? = null,
    val position: Long = 0, val kind: String = "", val title: String = "",
    val state: String = "", val sequence: Long = 0,
    val images: List<String> = emptyList(), val product: String = "", val groupSender: String? = null,
    val childIds: List<String> = emptyList(), val sourceKind: String = "", val groupMentionByUser: Boolean = false
) {
    constructor(row: JSONObject) : this(
        row.getString("id"), if (row.optBoolean("user") && row.string("source_kind") != "remote_user") "user" else row.string("role"),
        row.string("name"), row.string("text"), row.optLong("time"), row.string("reply_to"),
        if (row.has("delivered")) GroupReceipt(row) else null, row.optLong("position"),
        row.string("kind"), row.string("title"), row.string("state"), row.optLong("sequence"),
        row.optJSONArray("image_ids")?.let { ids -> List(ids.length()) { ids.getString(it) } }.orEmpty(),
        row.string("product").ifEmpty { row.optJSONObject("group_mention")?.string("product").orEmpty() },
        row.optJSONObject("group_mention")?.string("sender"),
        row.optJSONArray("child_ids")?.let { ids -> List(ids.length()) { ids.getString(it) } }.orEmpty(),
        row.string("source_kind"), row.optJSONObject("group_mention")?.optBoolean("user") == true
    )
}

private fun JSONObject.choices(key: String): List<Choice> {
    val array = optJSONArray(key) ?: return emptyList()
    return List(array.length()) { i -> Choice(array.getJSONObject(i)) }
}

internal data class Question(val id: String, val label: String, val choices: List<Choice>,
    val required: Boolean, val multiple: Boolean, val secret: Boolean, val other: Boolean) {
    constructor(q: JSONObject) : this(q.getString("id"), q.string("label"), q.choices("choices"),
        q.optBoolean("required"), q.optBoolean("multiple"), q.optBoolean("secret"), q.optBoolean("other"))
}

internal data class Task(
    val id: String = "", val state: String = "", val request: String = "", val prompt: String = "",
    val detail: String = "", val readOnly: Boolean = false, val questions: List<Question> = emptyList(),
    val sessionApproval: Boolean = false
) {
    val running get() = state in setOf("accepted", "running", "waiting", "cancelling")
    companion object {
        fun read(data: JSONObject): Task {
            val run = data.optJSONObject("run")
            val pending = data.optJSONObject("pending")
            return if (run != null) Task(
                run.string("id"), run.string("state"), run.string("request_id"), run.string("prompt"),
                run.string("error")
            ) else Task(
                state = data.string("state"), request = pending?.string("id").orEmpty(),
                prompt = pending?.string("prompt").orEmpty(), detail = data.string("detail"),
                readOnly = data.optBoolean("read_only"), sessionApproval = pending?.optBoolean("session") == true,
                questions = pending?.optJSONArray("questions")?.let { array ->
                    List(array.length()) { Question(array.getJSONObject(it)) }
                }.orEmpty()
            )
        }
    }
}

internal data class ProviderGroup(val project: Entry, val session: Entry, val total: Int) {
    constructor(row: JSONObject) : this(
        Entry(row.getString("project_id"), row.getString("project")),
        Entry(row.getString("session_id"), row.getString("chat")),
        row.getInt("total")
    )
    val detail get() = usageText("$total 条对话", if (total == 1) "1 chat" else "$total chats")
}

internal data class Directory(val items: List<Item> = emptyList(), val cursor: Any? = null,
                              val otherChats: List<ProviderGroup> = emptyList())
internal data class WindowUsage(val used: Long?, val limit: Long?, val estimated: Boolean) {
    constructor(data: JSONObject?) : this(
        data?.optLong("input_tokens", -1)?.takeIf { it >= 0 },
        data?.optLong("context_window_tokens")?.takeIf { it > 0 },
        data?.optBoolean("estimated") == true
    )
}

internal data class Choice(val id: String, val name: String,
    val description: String = "", val elevated: Boolean = false) {
    constructor(row: JSONObject) : this(row.getString("id"), row.string("name"),
        row.string("description"), row.optBoolean("elevated"))
}
internal data class Setting(val value: String, val choices: List<Choice>) {
    constructor(data: JSONObject) : this(data.string("value"), data.getJSONArray("choices").let { rows ->
        List(rows.length()) { i -> Choice(rows.getJSONObject(i)) }
    })
    val label get() = choices.find { it.id == value }?.name ?: value
}

internal data class Controls(
    val model: Setting? = null, val effort: Setting? = null, val permission: Setting? = null,
    val window: Setting? = null, val capacity: Long? = null, val canResume: Boolean = false,
    val revision: Long = 0, val editable: Boolean = false, val approval: Setting? = null,
    val commands: List<Choice> = emptyList(), val notice: String = ""
) {
    companion object {
        fun provider(data: JSONObject) = Controls(
            data.optJSONObject("model")?.let(::Setting), data.optJSONObject("effort")?.let(::Setting),
            data.optJSONObject("permission")?.let(::Setting), data.optJSONObject("window")?.let(::Setting),
            data.optLong("context_window").takeIf { it > 0 }, data.optBoolean("can_resume"),
            editable = data.optBoolean("editable"), approval = data.optJSONObject("approval")?.let(::Setting),
            commands = data.choices("commands"), notice = data.string("notice")
        )
        fun agent(data: JSONObject) = Controls(
            model = Setting(data.string("model_ref"), listOf(Choice(data.string("model_ref"), data.string("model_name")))),
            capacity = data.optLong("window").takeIf { it > 0 }
        )
    }
}

internal data class Feed(
    val messages: List<Message> = emptyList(), val earlier: Any? = null, val task: Task = Task(),
    val live: String = "", val sequence: Long = -1, val attempt: String = "",
    val usage: WindowUsage = WindowUsage(null), val partial: Message? = null,
    val artifacts: List<Deliverable> = emptyList()
) {
    fun update(result: JSONObject, older: Boolean, advanced: Boolean): Feed {
        val batch = result.rows(::Message)
        val files = result.optJSONArray("artifacts").objects().map(::Deliverable)
        if (older) return copy(messages = (batch + messages).distinctBy { it.id }, earlier = result.cursor(),
            artifacts = (files + artifacts).distinctBy { it.id })
        val start = batch.firstOrNull()?.let { first -> messages.indexOfFirst { it.id == first.id } } ?: -1
        // Only keep a continuous prefix. A long disconnection may have skipped a whole page.
        val prefix = if (start > 0) messages.take(start) else emptyList()
        var rows = prefix + batch
        if (advanced && messages.any { it.role == "activity" }) {
            // Late snapshots must never roll back a newer tool fragment or remove a live call.
            val active = messages.filter { it.role == "activity" }.associateBy { it.id }
            val present = rows.mapTo(mutableSetOf()) { it.id }
            rows = rows.map { row -> active[row.id]?.takeIf { it.sequence > row.sequence } ?: row } +
                active.values.filter { it.id !in present && it.state == "running" }
        }
        val cursor = if (start > 0) earlier else result.cursor()
        if (advanced && ((messages.lastOrNull()?.position ?: 0) > 0 || partial != null)) {
            val last = rows.lastOrNull()?.position ?: 0
            return copy(messages = rows + messages.filter { it.position > last }, earlier = cursor,
                partial = partial?.takeIf { it.position > last })
        }
        val next = Task.read(result)
        val seq = result.optLong("sequence", -1)
        val attemptId = result.string("attempt_id")
        // A new attempt can emit its first fragment while a snapshot of its predecessor is in flight.
        if (advanced && (next.id != task.id || attempt != attemptId || sequence > seq)) {
            return copy(messages = rows, earlier = cursor)
        }
        return Feed(rows, cursor, next, result.string("live"), seq, attemptId,
            WindowUsage(result.optJSONObject("context_usage")),
            artifacts = if (start > 0) (artifacts + files).distinctBy { it.id } else files)
    }
}

internal data class Draft(
    val text: String = "", val mentions: List<Item> = emptyList(), val notifyOnly: Boolean = false,
    val images: List<Photo> = emptyList(), val reply: Message? = null
)

internal data class ProviderAccount(val number: Long, val name: String, val available: Boolean,
    val current: Boolean, val occupied: Boolean, val reason: String, val location: String) {
    constructor(row: JSONObject) : this(row.getLong("registration_no"), row.getString("name"),
        row.getBoolean("available"), row.getBoolean("current"), row.getBoolean("occupied"), row.string("reason"),
        row.optJSONObject("location")?.let { it.string("project") + " / " + it.string("chat") }.orEmpty())
}

internal sealed interface Panel {
    data class Accounts(val thread: Entry? = null, val mode: Choice? = null, val manage: Boolean = false) : Panel
    data object NewSession : Panel
    data object NewAgent : Panel
    data class Launch(val mode: Choice) : Panel
    data object Members : Panel
    data object Model : Panel
    data object Effort : Panel
    data object Permission : Panel
    data object Approval : Panel
    data object Commands : Panel
    data object Window : Panel
    data class Workspace(val tool: Projection) : Panel
    data object ProjectionSettings : Panel
    data object GitReview : Panel
}

internal data class Screen(
    val phase: Phase = Phase.Restoring, val host: String = "", val address: String = "",
    val route: Route = Route(), val recent: List<Route> = emptyList(),
    val directory: Directory = Directory(), val providers: List<Item> = emptyList(),
    val accounts: List<ProviderAccount> = emptyList(),
    val panel: Panel? = null, val choices: Directory = Directory(),
    val feed: Feed = Feed(), val controls: Controls = Controls(), val loaded: Boolean = false, val loading: Boolean = false,
    val picking: Boolean = false, val error: String? = null, val notice: String? = null,
    val tools: List<Entry> = emptyList(), val sharedChats: List<Entry> = emptyList(),
    val usage: JSONObject? = null, val days: Int = 7, val joined: Boolean = false,
    val usageSettings: JSONObject? = null, val projections: List<Projection> = emptyList(),
    val workspace: JSONObject? = null, val options: JSONObject? = null,
    val handoffState: String = "", val handoffRevision: String = "", val changes: JSONObject? = null,
    val leftGroup: Boolean = false, val contact: Message? = null, val children: List<Child> = emptyList(),
    val childView: ChildView? = null, val sharedCapabilities: Map<String, Set<String>> = emptyMap()
) {
    val projection get() = if (route.projected) projections.find { it.id == route.target?.id } else null
    val providerInfo get() = if (route.linked) null else providers.find { it.id == route.provider }
    val canChat get() = !feed.task.readOnly && !route.archived &&
        (!route.projected || projection?.available == true && projection?.controller == null) &&
        (!route.handoff || handoffState == "self")
    fun supports(name: String) = when {
        route.handoff -> if (route.target?.canStop == true) setOf("stop") else emptySet()
        route.projected -> projection?.capabilities
        else -> providerInfo?.capabilities ?: sharedCapabilities[route.provider]
    }?.contains(name) == true
    val online get() = phase == Phase.Online
}
