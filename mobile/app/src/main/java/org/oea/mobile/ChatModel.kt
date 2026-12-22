package org.oea.mobile

import android.app.Application
import android.graphics.BitmapFactory
import android.util.Base64
import androidx.compose.ui.graphics.asImageBitmap
import android.content.Intent
import android.net.ConnectivityManager
import androidx.compose.runtime.*
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.*
import org.json.JSONArray
import org.json.JSONObject
import java.util.UUID

private data class Request(
    val frame: JSONObject, val route: Route, val write: Boolean, val receive: (JSONObject) -> Unit
) {
    val replayable get() = frame.string("op") != "image.upload" && frame.getJSONObject("args").has("key")
}

internal class ChatModel(app: Application) : AndroidViewModel(app) {
    var screen by mutableStateOf(Screen())
        private set
    private val store = PairStore(app)
    private var savedHome: Route? = null
    private var peer: Peer? = null
    private var link: Connection? = null
    private var visible = false
    private var keepingLink = false
    private var closing: Job? = null

    private val pending = mutableStateMapOf<String, Request>()
    private var refreshJob: Job? = null
    private var refreshAgain = false
    private var streamVersion = 0L
    private var controlsVersion = 0L
    private var providerEpoch = ""
    private val drafts = mutableStateMapOf<List<String?>, Draft>()
    private val followUps = mutableStateMapOf<List<String?>, List<String>>()
    val queued get() = followUps[route.identity()].orEmpty()
    var runQueue by mutableStateOf(false)
        private set

    private val route get() = screen.route
    private val draftKey get() = route.identity() + screen.feed.task.request
    var draft: Draft
        get() = drafts[draftKey] ?: Draft()
        set(value) {
            if (value == Draft()) drafts.remove(draftKey) else drafts[draftKey] = value
        }
    val busy get() = pending.values.any { it.write && it.route.identity() == route.identity() }

    init {
        viewModelScope.launch {
            val known = try {
                store.restore()
            } catch (failure: Exception) {
                ensureActive()
                store.forget()
                val message = if (failure is PairingRejected) "通信协议已升级至 v4，请重新扫码或粘贴电脑端的新配对信息"
                    else "无法读取已保存的配对，请重新连接"
                screen = Screen(phase = Phase.Idle, error = message)
                return@launch
            }
            if (known == null) screen = Screen(phase = Phase.Idle) else start(known)
        }
    }

    fun connect(invitation: Invitation, remember: Boolean) {
        start(Peer(invitation, remember))
    }

    private fun start(next: Peer) {
        peer = next
        providerEpoch = ""
        val restoring = next.code == null
        savedHome = if (restoring) next.home else null
        screen = Screen(
            phase = if (restoring) Phase.Reconnecting else Phase.Connecting,
            host = if (restoring) "已配对的电脑" else "", address = next.host.display, route = next.home
        )
        val network = getApplication<Application>().getSystemService(ConnectivityManager::class.java)
        link = Connection(viewModelScope, next, network, ::phase, ::ready, ::receive, ::end, ::errorMessage)
        if (visible) link?.resume()
    }

    private fun rememberHome() {
        val pairing = peer?.takeIf { it.remember && it.code == null } ?: return
        val home = Route(
            if (route.session != null) Page.Dialogs else if (route.project != null) Page.Sessions else Page.Projects,
            route.project, route.session
        )
        if (home == savedHome) return
        savedHome = home
        viewModelScope.launch {
            try {
                store.save(pairing, home)
            } catch (failure: Exception) {
                ensureActive()
                if (peer === pairing) {
                    savedHome = null
                    errorMessage("无法保存配对，退出后可能需要重新连接")
                }
            }
        }
    }

    fun resume() {
        visible = true
        // Connection.resume is idempotent while the original I/O job is alive.
        link?.resume()
        if (screen.online) keepLink()
    }

    fun background() {
        visible = false
    }

    private fun keepLink() {
        if (keepingLink || !visible) return
        val app = getApplication<Application>()
        try {
            app.startForegroundService(Intent(app, ComputerLinkService::class.java))
            keepingLink = true
        } catch (_: IllegalStateException) {
            // The activity may have stopped during authentication. Retry when visible.
            notice("系统暂不允许启动后台服务，当前连接仍可使用")
        }
    }

    private fun releaseService() {
        if (!keepingLink) return
        val app = getApplication<Application>()
        app.stopService(Intent(app, ComputerLinkService::class.java))
        keepingLink = false
    }

    private fun phase(phase: Phase) {
        runQueue = false
        if (phase == Phase.Offline) releaseService()
        if (screen.phase == Phase.Closing) return end("已清除本机配对，请在电脑端确认直连已关闭")
        val unknown = pending.values.any { it.write && !it.replayable }
        pending.entries.removeAll { !it.value.replayable }
        stopReads()
        screen = screen.copy(phase = phase, loading = false, picking = false)
        if (unknown) errorMessage("连接中断，上次操作结果待核对，请检查电脑端状态")
    }

    private fun ready(host: String) {
        keepLink()
        val epoch = peer?.providerEpoch.orEmpty()
        val restarted = providerEpoch.isNotEmpty() && providerEpoch != epoch
        providerEpoch = epoch
        screen = screen.copy(phase = Phase.Online, host = host,
            error = screen.error?.takeUnless { it == CONNECTION_ERROR })
        if (restarted) {
            followUps.clear()
            // Provider receipts belong to the previous process. Never repeat an uncertain submission.
            val unknown = pending.entries.removeAll { it.value.frame.string("op").startsWith("provider.") }
            screen = screen.copy(recent = screen.recent.filter { it.page != Page.Thread })
            if (route.page == Page.Thread) {
                screen = screen.copy(route = route.back(), feed = Feed(), controls = Controls(),
                    panel = null, directory = Directory(), loaded = false)
                notice("电脑已重启，请从列表重新选择第三方对话")
            }
            if (unknown) errorMessage("电脑已重启，第三方操作结果待核对。请先查看原对话记录。")
        }
        if (peer?.chatControls != true) notice("电脑端尚未提供对话设置，请更新到支持该功能的构建")
        rememberHome()
        // Restore only requests with server-side idempotency, including the original key and arguments.
        pending.values.toList().forEach { request ->
            if (link?.send(request.frame) != true) errorMessage("仍有操作等待确认，请重连后检查")
        }
        loadPage()
        screen.panel?.let { loadChoices() }
    }

    fun disconnect() {
        if (!screen.online) return end(if (screen.host.isBlank()) null else "已清除本机配对，请在电脑端关闭直连")
        stopReads()
        screen = screen.copy(phase = Phase.Closing)
        closing = viewModelScope.launch {
            store.forget()
            delay(3000)
            end("已清除本机配对，请在电脑端确认直连已关闭")
        }
        request("disconnect", JSONObject()) { end(null) }
    }

    private fun end(reason: String?) {
        val unconfirmed = pending.values.any { it.write }
        closing?.cancel()
        link?.close()
        releaseService()
        link = null
        peer = null
        savedHome = null
        stopReads()
        pending.clear()
        drafts.clear()
        followUps.clear()
        runQueue = false
        viewModelScope.launch { store.forget() }
        screen = Screen(phase = Phase.Idle, error = if (unconfirmed)
            (reason ?: "已断开") + "。有操作未收到回执，请在电脑上核对" else reason)
    }

    override fun onCleared() {
        link?.close()
        releaseService()
    }

    private fun request(
        op: String, args: JSONObject, write: Boolean = false, keyed: Boolean = false,
        receive: (JSONObject) -> Unit
    ) {
        val id = UUID.randomUUID().toString().replace("-", "")
        if (keyed) args.put("key", id)
        val frame = JSONObject().put("id", id).put("op", op).put("args", args)
        if (write && frame.toString().toByteArray().size >= MAX_REQUEST) {
            errorMessage("内容太长，请分开发送")
            return
        }
        if (link?.send(frame) == true) pending[id] = Request(frame, route, write, receive)
        else {
            screen = screen.copy(loading = false, picking = false)
            errorMessage("暂时无法发送，请检查连接后重试")
        }
    }

    private fun receive(frame: JSONObject) {
        if (frame.getString("type") == "event") return event(frame)
        val call = pending.remove(frame.getString("id")) ?: return
        if (frame.getString("type") == "error") {
            val op = call.frame.getString("op")
            if (op == "provider.logo") return // A changed revision falls back to the generic avatar.
            if (op == "provider.send" && call.route.identity() == route.identity()) runQueue = false
            val message = when (frame.string("code")) {
                "INTERNAL_ERROR" -> "电脑端无法完成操作，请检查服务状态"
                else -> frame.string("message").ifBlank { "操作失败，请刷新后重试" }
            }
            if (op == "disconnect") return end(message)
            if (route.provider != null && call.route.identity() == route.identity()) {
                val code = frame.string("code")
                if (code == "PLUGIN_DISABLED") {
                    open(Route(Page.Dialogs, route.project, route.session))
                    return notice(message)
                }
                if (code == "SESSION_DELETED") {
                    open(Route(Page.Sessions, route.project))
                    return notice(message)
                }
                if (route.page == Page.Providers && code == "LOGIN_CHANGED") {
                    panel(null)
                    refresh()
                    return notice(message)
                }
                if (route.page == Page.Thread && (code == "LOGIN_CHANGED" ||
                        op == "provider.history" && code == "NOT_FOUND")) {
                    open(route.copy(page = Page.Providers, target = null))
                    return notice(message)
                }
            }
            if (op == "instance.model" && route.identity() == call.route.identity() &&
                frame.string("code") == "REVISION_CONFLICT") {
                panel(null)
                refresh()
                return errorMessage("模型已在其他客户端更改，请重新选择")
            }
            if (op == route.source || op == "provider.list") {
                screen = screen.copy(loading = false)
                refreshAgain = false
            }
            if (screen.panel is Panel.Accounts && call.route.identity() == route.identity() && call.write) loadChoices()
            if (op == choicesSource()) screen = screen.copy(picking = false)
            errorMessage(if (route == call.route) message else "「${call.route.title}」$message")
        } else call.receive(frame.getJSONObject("result"))
    }

    fun errorMessage(text: String?) { screen = screen.copy(error = text?.let { titleForUi(it, "操作未完成") }) }
    fun notice(text: String?) { screen = screen.copy(notice = text) }

    private fun stopReads() {
        refreshJob?.cancel()
        refreshJob = null
        refreshAgain = false
        pending.entries.removeAll { !it.value.write }
    }

    fun open(next: Route) {
        if (screen.phase == Phase.Closing || next == route) return
        runQueue = false
        val unwatch = route.session != null && next.session == null
        stopReads()
        val recent = if (next.isChat && next.page != Page.Thread)
            (listOf(next) + screen.recent.filter { it.identity() != next.identity() }).take(20) else screen.recent
        screen = Screen(phase = screen.phase, host = screen.host, address = screen.address, route = next, recent = recent,
            providers = if (route.project == next.project) screen.providers else emptyList())
        rememberHome()
        if (screen.online) {
            if (unwatch) request("watch", JSONObject()) {}
            loadPage()
        }
    }

    private fun loadPage() {
        if (route.session != null) watch()
        if (route.page in setOf(Page.Dialogs, Page.Group, Page.Thread)) readProviders()
        refresh()
        if (route.page == Page.Thread && peer?.chatControls == true) readControls()
    }

    private fun readProviders() {
        val project = route.project!!.id
        request("provider.list", JSONObject().put("project_id", project)) { result ->
            val previous = screen.providers.associateBy { it.id }
            val products = result.rows(::Item).map { item ->
                val cached = previous[item.id]?.takeIf { it.logoRevision == item.logoRevision }
                item.copy(logo = cached?.logo)
            }
            screen = screen.copy(providers = products)
            if (route.provider != null && screen.providerInfo == null) {
                open(Route(Page.Dialogs, route.project, route.session))
                return@request notice("会话插件已停用")
            }
            if (route.page == Page.Providers) {
                readPage(null)
            }
            for (item in products) if (item.logoRevision > 0 && item.logo == null) readLogo(project, item)
        }
    }

    private fun readLogo(project: String, product: Item) {
        val args = JSONObject().put("project_id", project).put("provider", product.id).put("revision", product.logoRevision)
        request("provider.logo", args) { result ->
            val encoded = result.string("png")
            if (encoded.length !in 1..349528) return@request
            viewModelScope.launch {
                val image = withContext(Dispatchers.Default) {
                    val bytes = try { Base64.decode(encoded, Base64.DEFAULT) } catch (_: IllegalArgumentException) { return@withContext null }
                    val opts = BitmapFactory.Options().apply { inJustDecodeBounds = true }
                    BitmapFactory.decodeByteArray(bytes, 0, bytes.size, opts)
                    if (opts.outMimeType != "image/png" || opts.outWidth !in 1..1024 || opts.outHeight !in 1..1024) return@withContext null
                    opts.inJustDecodeBounds = false
                    opts.inSampleSize = Integer.highestOneBit((maxOf(opts.outWidth, opts.outHeight) / 96).coerceAtLeast(1))
                    BitmapFactory.decodeByteArray(bytes, 0, bytes.size, opts)?.asImageBitmap()
                } ?: return@launch
                if (project == route.project?.id) screen = screen.copy(providers = screen.providers.map {
                    if (it.id == product.id && it.logoRevision == product.logoRevision) it.copy(logo = image) else it
                })
            }
        }
    }

    private fun readControls() {
        val version = ++controlsVersion
        request("provider.controls", route.args()) { result ->
            if (version == controlsVersion) screen = screen.copy(controls = Controls.provider(result))
        }
    }

    private fun watch() {
        val args = if (route.provider == null) route.args()
            else Route(Page.Dialogs, route.project, route.session).args()
        if (route.page == Page.Group && peer?.chatControls == true) args.put("group", true)
        request("watch", args) { result ->
            val session = result.optJSONObject("session")?.let(::Entry)
            if (session != null && session != route.session) {
                screen = screen.copy(route = route.copy(session = session), recent = screen.recent.map {
                    if (it.session?.id == session.id && it.project == route.project) it.copy(session = session) else it
                })
                if (session.archived) panel(null)
                rememberHome()
            }
        }
    }

    fun refresh(more: Boolean = false) {
        if (!screen.online) return
        if (screen.loading) {
            if (!more) refreshAgain = true
            return
        }
        val cursor = if (!more) null else (if (route.isChat) screen.feed.earlier else screen.directory.cursor) ?: return
        screen = screen.copy(loading = true)
        if (route.page == Page.Providers && !more) readProviders() else readPage(cursor)
    }

    private fun readPage(cursor: Any?) {
        val version = streamVersion
        val settings = controlsVersion
        val args = route.args().put("cursor", cursor)
        if (route.page == Page.Settings && route.archivedAgents) args.put("archived", true)
        request(route.source, args) { result ->
            screen = if (route.isChat) {
                val next = screen.feed.update(result, cursor != null, version != streamVersion)
                val title = result.string("title")
                val current = if (route.page == Page.Thread && title.isNotBlank() && title != route.title)
                    route.copy(target = route.target!!.copy(name = title)) else route
                val history = if (current == route) screen.recent else screen.recent.map { if (it == route) current else it }
                val controls = if (settings == controlsVersion && cursor == null) {
                    result.optJSONObject("model")?.let(Controls::agent)
                } else null
                screen.copy(route = current, recent = history, feed = next, loading = false, loaded = true,
                    controls = controls ?: screen.controls)
            } else {
                val initial = if (cursor == null) emptyList() else screen.directory.items
                val groups = result.optJSONArray("other_chats")?.let { rows ->
                    List(rows.length()) { ProviderGroup(rows.getJSONObject(it)) }
                }.orEmpty()
                val directory = Directory((initial + result.rows(::Item)).distinctBy { it.id }, result.cursor(), groups)
                screen.copy(directory = directory, loading = false, loaded = true)
            }
            if (route.page == Page.Thread && cursor == null && runQueue) {
                when (screen.feed.task.state) {
                    "idle" -> if (!refreshAgain && !busy) sendQueued()
                    "failed", "interrupted", "cancelled" -> runQueue = false
                }
            }
            if (refreshAgain) {
                refreshAgain = false
                invalidate()
            }
        }
    }

    // Collapse bursts of change notifications. A stream of events cannot starve the foreground refresh.
    private fun invalidate() {
        if (refreshJob?.isActive == true) return
        refreshJob = viewModelScope.launch {
            delay(120)
            refresh()
        }
    }

    private fun event(frame: JSONObject) {
        when (frame.string("kind")) {
            "changed" -> if (route.project?.id == frame.string("project_id") &&
                route.session?.id == frame.string("session_id")) {
                val area = frame.string("area")
                if (area == "provider.list" && (route.page in setOf(Page.Dialogs, Page.Group) || route.provider != null)) readProviders()
                if (area == route.source || area == "provider.threads" && route.page == Page.Thread) invalidate()
                if (area == "sessions" && route.session != null) watch()
            }
            "provider" -> if (route.provider != null && route.matches(frame)) invalidate()
            "provider.controls" -> if (route.page == Page.Thread && route.matches(frame)) readControls()
            "provider.delta" -> if (route.page == Page.Thread && route.matches(frame)) append(frame)
            "provider.activity" -> if (route.page == Page.Thread && route.matches(frame)) activity(frame)
            "activity" -> if (route.page == Page.Agent && route.matches(frame)) activity(frame)
            "chat.delta" -> if (route.page == Page.Group && route.matches(frame)) appendGroup(frame)
            "delta" -> if (route.page == Page.Agent && frame.string("instance_id") == route.target?.id &&
                (frame.isNull("project_id") || route.matches(frame))) append(frame)
        }
    }

    private fun activity(frame: JSONObject) {
        val feed = screen.feed
        val item = Message(frame.getJSONObject("activity"))
        val index = feed.messages.indexOfLast { it.id == item.id }
        val previous = feed.messages.getOrNull(index)
        if (previous != null && item.sequence > 0 && previous.sequence >= item.sequence) return
        val updated = if (frame.has("delta")) {
            if (previous == null || item.sequence != previous.sequence + 1) return invalidate()
            item.copy(text = previous.text + frame.getString("delta"))
        } else item
        streamVersion++
        val messages = if (index < 0) feed.messages + updated
            else feed.messages.toMutableList().apply { set(index, updated) }
        screen = screen.copy(feed = feed.copy(messages = messages))
    }

    private fun appendGroup(frame: JSONObject) {
        val feed = screen.feed
        val item = Message(frame.getJSONObject("message"))
        if (item.position <= (feed.messages.lastOrNull()?.position ?: 0)) return
        val same = item.id == feed.partial?.id
        val sequence = frame.getLong("sequence")
        if (sequence != (if (same) feed.sequence + 1 else 1L)) return invalidate()
        val message = item.copy(text = (if (same) feed.partial!!.text else "") + frame.getString("text"))
        streamVersion++
        screen = screen.copy(feed = if (frame.getBoolean("final")) {
            feed.copy(messages = feed.messages + message, partial = null, sequence = -1)
        } else feed.copy(partial = message, sequence = sequence))
    }

    private fun append(frame: JSONObject) {
        val feed = screen.feed
        val attempt = frame.string("attempt_id")
        val run = frame.string("run_id")
        val seq = frame.optLong("sequence", feed.sequence + 1)
        val same = attempt == feed.attempt && run == feed.task.id
        if (same && seq <= feed.sequence) return
        val expected = if (same && feed.sequence >= 0) feed.sequence + 1 else 1
        if (seq > expected) {
            invalidate()
            return
        }
        streamVersion++
        val task = if (same && feed.task.running) feed.task else Task(id = run, state = "running")
        screen = screen.copy(feed = feed.copy(live = (if (same) feed.live else "") + frame.string("text"),
            task = task, sequence = seq, attempt = attempt))
    }

    fun panel(next: Panel?) {
        val source = choicesSource()
        pending.entries.removeAll { it.value.frame.string("op") == source }
        screen = screen.copy(panel = next, choices = Directory(), accounts = emptyList(), picking = false, error = null)
        if (next != null) loadChoices()
    }

    private fun choicesSource() = when (screen.panel) {
        is Panel.Accounts -> "provider.accounts"
        Panel.Members -> "members"
        Panel.NewAgent -> "agents"
        Panel.Model -> if (route.page == Page.Agent) "models" else null
        is Panel.Settings -> "models"
        else -> null
    }

    fun loadChoices(more: Boolean = false) {
        val op = choicesSource() ?: return
        if (!screen.online || screen.picking) return
        val args = when (op) {
            "provider.accounts" -> route.copy(target = null).args()
                .put("thread_id", (screen.panel as Panel.Accounts).thread?.id)
            "members" -> route.args()
            "agents" -> JSONObject().put("project_id", route.project!!.id)
            else -> JSONObject()
        }
        if (more) args.put("cursor", screen.choices.cursor ?: return)
        screen = screen.copy(picking = true)
        request(op, args) { result ->
            if (op == "provider.accounts") {
                screen = screen.copy(accounts = result.rows(::ProviderAccount), picking = false)
                return@request
            }
            val items = if (more) screen.choices.items else emptyList()
            val directory = Directory((items + result.rows(::Item)).distinctBy { it.kind to it.id }, result.cursor())
            screen = screen.copy(choices = directory, picking = false)
        }
    }

    private fun write(
        op: String, args: JSONObject, keyed: Boolean = true,
        complete: (JSONObject, Boolean) -> Unit
    ) {
        if (busy || !screen.online || (route.archived && op != "provider.open") || screen.feed.task.readOnly &&
            op !in setOf("provider.leave", "provider.logout", "provider.new") && !op.startsWith("provider.account_")) return
        val origin = route
        errorMessage(null)
        request(op, args, write = true, keyed = keyed) { result ->
            val same = route.identity() == origin.identity()
            complete(result, same)
            if (!same && (route == origin.back() || route.page == Page.Projects)) invalidate()
        }
    }

    fun createProvider(mode: Choice? = null) {
        if (route.provider == null || (mode != null && (screen.panel != Panel.Launch(mode) ||
                screen.providerInfo?.launchModes?.contains(mode) != true))) return
        panel(Panel.Accounts(mode = mode))
    }

    fun chooseAccount(account: ProviderAccount) {
        val picker = screen.panel as? Panel.Accounts ?: return
        if (!account.available || picker.manage) return
        val list = route.copy(page = Page.Providers, target = null)
        val args = list.args().put("registration_no", account.number)
            .put("launch_mode", picker.mode?.id).put("thread_id", picker.thread?.id)
        write(if (picker.thread == null) "provider.new" else "provider.open", args) { result, same ->
            val next = list.open(Entry(result))
            if (same) open(next) else notice("已打开「${next.title}」")
        }
    }

    fun saveAccount(number: Long?, name: String?) {
        val picker = screen.panel as? Panel.Accounts ?: return
        val action = when {
            number == null -> "create"
            name == null -> "delete"
            else -> "rename"
        }
        val args = route.copy(target = null).args().put("registration_no", number).put("name", name?.trim())
        write("provider.account_$action", args) { _, same ->
            if (same && screen.panel == picker) panel(picker)
            if (same) refresh()
        }
    }

    fun create(name: String = "", agent: Item? = null, firstMessage: String = "") {
        val op = when (route.page) {
            Page.Sessions -> "session.create"
            Page.Dialogs -> "instance.create"
            else -> return
        }
        val args = route.args().put("agent_id", agent?.id).put("name", name.trim().ifBlank { null })
        val origin = route
        write(op, args) { result, same ->
            val next = origin.open(Entry(result))
            if (same) {
                open(next)
                if (firstMessage.isNotBlank()) {
                    draft = Draft(text = firstMessage)
                    send()
                }
            } else {
                if (firstMessage.isNotBlank()) drafts[next.identity() + ""] = Draft(text = firstMessage)
                notice(if (firstMessage.isNotBlank()) "已创建「${next.title}」，首条消息保留在草稿中" else "已创建「${next.title}」")
            }
        }
    }

    fun archive(item: Item) {
        val agent = route.page == Page.Settings
        val target = !item.entry.archived
        val args = route.args().put("archived", target)
        if (agent) args.put("agent_id", item.id).put("revision", item.revision)
        else args.put("session_id", item.id)
        write(if (agent) "agent.archive" else "session.archive", args, keyed = false) { _, same ->
            if (!agent) screen = screen.copy(recent = screen.recent.map {
                if (it.session?.id == item.id) it.copy(session = item.entry.copy(archived = target)) else it
            })
            if (same) refresh()
            notice(if (target) "已归档「${titleForUi(item.name)}」" else "已恢复「${titleForUi(item.name)}」")
        }
    }

    fun save(agent: Item, name: String, description: String, enabled: Boolean, model: String) {
        val args = route.args().put("agent_id", agent.id).put("revision", agent.revision)
        if (name.trim() != agent.name) args.put("name", name.trim())
        if (description != agent.detail) args.put("description", description)
        if (enabled != agent.available) args.put("enabled", enabled)
        if (model != agent.modelRef) args.put("model_ref", model.ifBlank { JSONObject.NULL })
        write("agent.update", args, keyed = false) { result, same ->
            val updated = Item(result)
            if (same) {
                val items = screen.directory.items.map { if (it.id == agent.id) updated else it }
                screen = screen.copy(directory = screen.directory.copy(items = items))
                panel(null)
            }
            notice("已保存「${titleForUi(updated.name)}」")
        }
    }

    fun select(option: String, value: String) {
        if (route.page == Page.Agent) {
            val args = route.args().put("revision", screen.controls.revision)
                .put("model_ref", if (value.isEmpty()) JSONObject.NULL else value)
            write("instance.model", args, keyed = false) { result, same ->
                if (same) {
                    controlsVersion++
                    screen = screen.copy(controls = Controls.agent(result))
                    panel(null)
                    refresh()
                }
            }
            return
        }
        val args = route.args().put("option", option).put("value", value)
        write("provider.configure", args, keyed = false) { result, same ->
            if (same) {
                controlsVersion++
                screen = screen.copy(controls = Controls.provider(result))
                panel(null)
                refresh()
            }
        }
    }

    fun logoutProvider(entry: Entry) {
        if (route.provider == null || entry.loginId == null) return
        val thread = route.copy(page = Page.Thread, target = entry)
        write("provider.logout", thread.args(), keyed = false) { _, same ->
            followUps.remove(thread.identity())
            if (same) {
                if (route.page == Page.Thread) open(route.back()) else refresh()
                notice("已登出，群聊成员和历史对话已保留")
            }
        }
    }

    fun leaveGroup() {
        val key = route.identity()
        write("provider.leave", route.args(), keyed = false) { _, same ->
            followUps.remove(key)
            if (same) open(route.copy(page = Page.Providers, target = null))
            notice("已退出群聊")
        }
    }

    fun newWindow(tokens: Int?) {
        val previous = draftKey
        val args = route.args().put("context_window", tokens)
        write("provider.new", args) { result, same ->
            if (same) {
                val saved = drafts.remove(previous)
                open(route.copy(target = Entry(result)))
                saved?.let { draft = it }
            }
        }
    }

    val supportsPhotos get() = peer?.imageUpload == true && (route.provider == null ||
        screen.providerInfo?.capabilities?.contains("images") == true)

    private fun imageScope() = JSONObject().put("project_id", route.project!!.id).put("session_id", route.session!!.id)

    fun uploadPhotos(photos: List<PickedPhoto>) {
        if (photos.isEmpty() || busy || !screen.online) return
        val key = draftKey
        fun sendChunk(index: Int, offset: Int) {
            if (key != draftKey || index >= photos.size) return
            val photo = photos[index]
            val length = minOf(photo.data.size - offset, 192 * 1024)
            val chunk = android.util.Base64.encodeToString(photo.data, offset, length, android.util.Base64.NO_WRAP)
            val last = offset + length == photo.data.size
            val args = imageScope().put("key", photo.key).put("offset", offset).put("data", chunk).put("final", last)
            write("image.upload", args, keyed = false) { result, same ->
                if (last) {
                    val previous = drafts[key] ?: Draft()
                    drafts[key] = previous.copy(images = previous.images + Photo(result.getString("id"), photo.preview))
                }
                if (same && key == draftKey) {
                    if (last) sendChunk(index + 1, 0) else sendChunk(index, result.getInt("offset"))
                }
            }
        }
        sendChunk(0, 0)
    }

    fun readPhoto(id: String, thumbnail: Boolean = false, loaded: (String) -> Unit) {
        val args = imageScope().put("image_id", id).put("thumbnail", thumbnail)
        if (screen.online) request("image.read", args) { loaded(it.getString("data")) }
    }

    fun queueNext() {
        if (route.page != Page.Thread || !screen.feed.task.running || busy) return
        val text = draft.text
        if (text.isBlank()) return
        if (text.codePointCount(0, text.length) > 65536) return errorMessage("单条消息最多 65,536 个字符，请分开发送")
        if (queued.isEmpty()) runQueue = true
        followUps[route.identity()] = queued + text
        draft = Draft()
    }

    fun removeQueued(index: Int) {
        if (busy || index !in queued.indices) return
        val remaining = queued.toMutableList().apply { removeAt(index) }
        if (remaining.isEmpty()) {
            followUps.remove(route.identity())
            runQueue = false
        } else followUps[route.identity()] = remaining
    }

    fun toggleQueue() {
        if (busy || queued.isEmpty()) return
        runQueue = !runQueue
        if (runQueue) refresh()
    }

    fun sendQueued() {
        val text = queued.firstOrNull() ?: return
        val key = route.identity()
        if (route.page != Page.Thread || !screen.loaded || screen.feed.task.request.isNotEmpty()) return
        write("provider.send", route.args().put("text", text)) { _, same ->
            val remaining = followUps[key].orEmpty().drop(1)
            if (remaining.isEmpty()) followUps.remove(key) else followUps[key] = remaining
            if (same) {
                if (remaining.isEmpty()) runQueue = false
                refresh()
            }
        }
    }

    fun send() {
        val current = draft
        if (current.text.isBlank() && current.images.isEmpty()) return
        if (current.text.codePointCount(0, current.text.length) > 65536) {
            return errorMessage("单条消息最多 65,536 个字符，请分开发送")
        }
        val key = draftKey
        val task = screen.feed.task
        val args = route.args().put("text", current.text)
        if (current.images.isNotEmpty()) args.put("image_ids", JSONArray(current.images.map { it.id }))
        val op = when (route.page) {
            Page.Group -> {
                current.mentions.groupBy { it.kind }.forEach { (kind, members) ->
                    val field = when (kind) {
                        "manager" -> "agent_mentions"
                        "external" -> "external_mentions"
                        else -> "mentions"
                    }
                    args.put(field, JSONArray(members.map { it.id }))
                }
                if (current.mentions.isNotEmpty() && current.notifyOnly) args.put("notify_only", true)
                current.reply?.let { args.put("reply_to", it.id) }
                "chat.send"
            }
            Page.Thread -> "provider.send"
            Page.Agent -> if (task.request.isEmpty()) "run.send" else {
                args.put("run_id", task.id).put("request_id", task.request)
                "input.reply"
            }
            else -> return
        }
        write(op, args) { result, same ->
            if (drafts[key] == current) drafts.remove(key)
            val issues = result.optJSONArray("issues")
            if (issues != null && issues.length() > 0) {
                errorMessage("留言已保存，" + (0 until issues.length()).joinToString("、") { issues.getString(it) })
            } else if (op == "chat.send" && current.mentions.isNotEmpty()) {
                notice("已送达 ${result.optInt("delivered")} 位成员")
            } else if (op == "run.send" && task.running && result.string("state") == "accepted") {
                notice("已加入队列")
            }
            if (same) refresh()
        }
    }

    fun stop() {
        runQueue = false
        val args = route.args()
        val op = if (route.page == Page.Thread) "provider.stop" else {
            args.put("run_id", screen.feed.task.id)
            "run.cancel"
        }
        write(op, args, keyed = false) { _, same -> if (same) refresh() }
    }

    fun approve(requestId: String, allow: Boolean, answers: Map<String, List<String>> = emptyMap(),
                session: Boolean = false) {
        if (requestId != screen.feed.task.request) return
        val args = route.args().put("request_id", requestId).put("allow", allow)
        if (session) args.put("session", true)
        if (allow && answers.isNotEmpty()) args.put("answers", JSONObject(answers))
        write("provider.approve", args, keyed = false) { _, same ->
            if (same) {
                if (screen.feed.task.request == requestId) {
                    screen = screen.copy(feed = screen.feed.copy(task = screen.feed.task.copy(request = "", prompt = "")))
                }
                refresh()
            }
        }
    }
}
