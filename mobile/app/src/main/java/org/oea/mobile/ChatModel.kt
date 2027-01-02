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

private data class DraftScope(
    val computer: String?, val project: String?, val remote: String?, val route: List<String?>, val request: String
)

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
    private var saved by mutableStateOf<List<Peer>>(emptyList())
    val computers get() = saved.map { Entry(it.id, it.name.ifBlank { usageText("已配对的电脑", "Paired computer") }) }
    val activeId get() = peer?.id
    val managesSessions get() = peer?.canManageSessions == true && route.project?.computer == null
    val canLeaveGroup get() = route.page == Page.Group && !managesSessions && !route.archived
    val usageAccess get() = peer?.usageCenter == true
    val fullUsage get() = usageAccess && peer?.canProxyPeers == true
    val managesProviders get() = peer?.canManageProviders == true && route.project?.computer == null && !route.linked
    val sharedTools get() = if (route.project?.computer == null) peer?.canUseSharedTools == true else peer?.canProxyPeers == true
    val canProject get() = peer?.providerWorkspace == true && route.project?.computer == null
    var inboxAccess by mutableStateOf(false)
        private set
    private var providerApprovals by mutableStateOf<List<InboxEntry>>(emptyList())
    private var incoming by mutableStateOf<List<InboxEntry>>(emptyList())
    var inboxFilter by mutableStateOf("all")
        private set
    var inboxCursor by mutableStateOf("")
        private set
    val inbox get() = if (inboxFilter in setOf("all", "pending")) providerApprovals + incoming else incoming
    private var inboxUnread by mutableIntStateOf(0)
    val unread get() = inboxUnread + providerApprovals.size
    private var sharedSnapshots = mutableMapOf<List<String?>, Screen>()
    var inboxLoading by mutableStateOf(false)
        private set
    var remoteTools by mutableStateOf<List<Projection>>(emptyList())
        private set
    var sharedProjects by mutableStateOf<List<Entry>>(emptyList())
        private set
    val deciding get() = pending.values.mapNotNull { request ->
        if ((request.frame.string("op").startsWith("inbox.") || request.frame.string("op") == "peers.provider_decide") && request.write)
            request.frame.getJSONObject("args").string("request_id") else null
    }.toSet()

    private var savedGroup: Screen? = null
    private val projectedReaders = mutableMapOf<List<String?>, Pair<Feed, Pair<Int, Int>>>()

    fun saveReader(view: Screen, index: Int, offset: Int) {
        if (!view.route.projected || peer?.providerWorkspace != true) return
        val id = view.route.identity()
        if (index == 0 && offset == 0) projectedReaders.remove(id)
        else if (screen.recent.any { it.identity() == id }) projectedReaders[id] = view.feed to (index to offset)
    }
    fun reader(view: Route) = projectedReaders[view.identity()]?.second
    var groupPosition: Pair<Int, Int>? = null
        private set
    private val pending = mutableStateMapOf<String, Request>()
    private var transfer: Job? by mutableStateOf(null)
    val downloading get() = transfer != null
    private var refreshJob: Job? = null
    private var refreshAgain = false
    private var streamVersion = 0L
    private var controlsVersion = 0L
    private var providerEpoch = ""
    private val drafts = mutableStateMapOf<DraftScope, Draft>()
    private val followUps = mutableStateMapOf<List<String?>, List<String>>()
    val queued get() = followUps[route.identity()].orEmpty()
    var runQueue by mutableStateOf(false)
        private set

    private val route get() = screen.route
    private fun draftFor(target: Route, request: String) =
        DraftScope(activeId, target.project?.id, target.project?.computer, target.identity(), request)
    private val draftKey get() = draftFor(route, screen.feed.task.request)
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
                val message = if (failure is PairingRejected) usageText("请重新扫码或粘贴电脑端的新配对信息", "Scan or paste a new invitation from the computer.")
                    else usageText("无法读取已保存的配对，请重新连接", "Can’t read saved pairings. Connect again.")
                screen = Screen(phase = Phase.Idle, error = message)
                return@launch
            }
            saved = known.first
            val selected = saved.find { it.id == known.second }
            if (selected == null) screen = Screen(phase = Phase.Idle) else start(selected)
        }
    }

    fun connect(invitation: Invitation, remember: Boolean) {
        start(Peer(invitation, remember))
    }

    fun selectComputer(id: String) {
        val next = saved.find { it.id == id } ?: return
        if (peer != null) end(null)
        start(next)
    }

    fun renameComputer(id: String, label: String) {
        val computer = saved.find { it.id == id } ?: return
        computer.name = label.trim()
        if (computer === peer) screen = screen.copy(host = computer.name)
        persist()
    }

    fun forgetComputer(id: String) {
        if (activeId == id) return disconnect()
        saved = saved.filterNot { it.id == id }
        drafts.keys.removeAll { it.computer == id }
        persist()
    }

    fun switchComputer() = end(null)

    private fun persist() {
        val directory = saved
        val current = peer?.takeIf { it in directory }?.id
        viewModelScope.launch {
            try {
                store.save(directory, current)
            } catch (failure: Exception) {
                ensureActive()
                savedHome = null
                errorMessage(usageText("无法保存电脑列表，请检查设备存储空间", "Couldn’t save the computer list. Check your phone’s storage."))
            }
        }
    }

    private fun start(next: Peer) {
        peer = next
        providerEpoch = ""
        val restoring = next.code == null
        savedHome = if (restoring) next.home else null
        screen = Screen(
            phase = if (restoring) Phase.Reconnecting else Phase.Connecting,
            host = if (restoring) next.name.ifBlank { usageText("已配对的电脑", "Paired computer") } else "", address = next.host.display, route = next.home
        )
        val network = getApplication<Application>().getSystemService(ConnectivityManager::class.java)
        link = Connection(viewModelScope, next, network,
            { if (peer === next) phase(it) }, { if (peer === next) ready(it) },
            { if (peer === next) receive(it) }, { if (peer === next) end(it) }, { if (peer === next) errorMessage(it) })
        if (visible) link?.resume()
    }

    private fun rememberHome() {
        if (route.project?.computer != null) return
        val pairing = peer?.takeIf { it.remember && it in saved } ?: return
        val home = Route(
            if (route.session != null) Page.Dialogs else if (route.project != null) Page.Sessions else Page.Projects,
            route.project, route.session
        )
        if (home == savedHome) return
        savedHome = home
        pairing.home = home
        persist()
    }

    fun resume() {
        visible = true
        // Connection.resume is idempotent while the original I/O job is alive.
        if (screen.phase != Phase.Offline) link?.resume()
        if (screen.online) keepLink()
    }

    fun background() {
        visible = false
    }

    fun reconnect() { link?.resume() }

    private fun keepLink() {
        if (keepingLink || !visible) return
        val app = getApplication<Application>()
        try {
            app.startForegroundService(Intent(app, ComputerLinkService::class.java))
            keepingLink = true
        } catch (_: IllegalStateException) {
            // The activity may have stopped during authentication. Retry when visible.
            notice(usageText("系统暂不允许启动后台服务，当前连接仍可使用", "Android blocked background access. You can still use the current connection."))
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
        if (screen.phase == Phase.Closing) return end(usageText("已移除电脑，请在电脑端核对配对状态", "Computer removed. Check the pairing status on the computer."), remove = true)
        val unknown = pending.values.any { it.write && !it.replayable }
        pending.entries.removeAll { !it.value.replayable }
        stopReads()
        screen = screen.copy(phase = phase, loading = false, picking = false)
        if (unknown) errorMessage(usageText("连接中断，上次操作结果待核对，请检查电脑端状态", "Connection lost. Check the result of your last action on the computer before retrying."))
    }

    private fun ready(host: String) {
        keepLink()
        val computer = peer ?: return
        if (computer.name.isBlank()) {
            val previous = saved.find { it.id == computer.id }
            computer.name = previous?.name?.takeIf { it.isNotBlank() } ?: host
        }
        if (computer.remember) {
            if (saved.any { it.id == computer.id && it !== computer }) drafts.keys.removeAll { it.computer == computer.id }
            saved = listOf(computer) + saved.filterNot { it.id == computer.id }
            savedHome = null
        }
        inboxAccess = computer.canManageInbox
        if (!computer.providerWorkspace) {
            remoteTools = emptyList()
            projectedReaders.clear()
            screen = screen.copy(projections = emptyList(), options = null, workspace = null,
                recent = screen.recent.filterNot { it.projected })
        }
        if (!computer.canProxyPeers && route.project?.computer != null || !computer.providerWorkspace && route.projected) {
            screen = screen.copy(route = Route(), directory = Directory(), feed = Feed(), panel = null, recent = emptyList())
        }
        clearInbox()
        val epoch = peer?.providerEpoch.orEmpty()
        val restarted = providerEpoch.isNotEmpty() && providerEpoch != epoch
        providerEpoch = epoch
        screen = screen.copy(phase = Phase.Online, host = computer.name,
            error = screen.error?.takeUnless { it == CONNECTION_ERROR })
        if (route.page == Page.Usage) {
            screen = screen.copy(usage = null, usageSettings = null)
            if (!usageAccess || !fullUsage && route.project == null) screen = screen.copy(route = Route())
        }
        if (restarted || !computer.canManageProviders && route.page == Page.Providers) {
            followUps.clear()
            // Provider receipts belong to the previous process. Never repeat an uncertain submission.
            val unknown = pending.entries.removeAll { it.value.frame.string("op").startsWith("provider.") }
            screen = screen.copy(recent = screen.recent.filter { it.page != Page.Thread || it.projected })
            if (route.page == Page.Thread && !route.projected) {
                screen = screen.copy(route = route.back(), feed = Feed(), controls = Controls(),
                    panel = null, directory = Directory(), loaded = false)
                notice(usageText("电脑已重启，请从列表重新选择第三方对话", "The computer restarted. Reopen the chat from the list."))
            }
            if (unknown) errorMessage(usageText("电脑已重启，第三方操作结果待核对。请先查看原对话记录。", "The computer restarted. Check the original chat before retrying your last action."))
        }
        if (peer?.chatControls != true) notice(usageText("更新电脑端后可使用对话设置", "Update OEA on the computer to use chat settings."))
        rememberHome()
        // Restore only requests with server-side idempotency, including the original key and arguments.
        pending.values.toList().forEach { request ->
            if (link?.send(request.frame) != true) errorMessage(usageText("仍有操作等待确认，请重连后检查", "Some actions are still unconfirmed. Reconnect to check."))
        }
        loadPage()
        refreshInbox()
        syncShared()
        screen.panel?.let { loadChoices() }
    }

    fun disconnect() {
        if (!screen.online) return end(null, remove = screen.host.isNotBlank())
        stopReads()
        screen = screen.copy(phase = Phase.Closing)
        closing = viewModelScope.launch {
            delay(3000)
            end(usageText("已移除电脑，请在电脑端核对配对状态", "Computer removed. Check the pairing status on the computer."), remove = true)
        }
        request("disconnect", JSONObject()) { end(null, remove = true) }
    }

    private fun end(reason: String?, remove: Boolean = false) {
        val unconfirmed = pending.values.any { it.write }
        closing?.cancel()
        link?.close()
        releaseService()
        link = null
        val previous = peer
        peer = null
        inboxAccess = false
        sharedProjects = emptyList()
        remoteTools = emptyList()
        clearInbox()
        sharedSnapshots.clear()
        projectedReaders.clear()
        savedGroup = null
        groupPosition = null
        savedHome = null
        stopReads()
        pending.clear()
        if (remove || previous?.remember != true) {
            saved = saved.filterNot { it === previous }
            drafts.keys.removeAll { it.computer == previous?.id }
        }
        followUps.clear()
        runQueue = false
        persist()
        screen = Screen(phase = Phase.Idle, error = if (unconfirmed)
            (reason ?: usageText("已断开", "Disconnected")) + usageText("。有操作未收到回执，请在电脑上核对", " Check unconfirmed actions on the computer.") else reason)
    }

    override fun onCleared() {
        link?.close()
        releaseService()
    }

    private fun handoffRequest(method: String, params: JSONObject, key: String? = null): JSONObject {
        params.put("project_id", route.project!!.id).put("session_id", route.session!!.id)
            .put("link_id", route.target!!.id)
        if (method != "history") params.put("revision", screen.handoffRevision)
        return JSONObject().put("peer_id", route.project!!.computer).put("operation", "handoff.$method")
            .put("params", params).put("idempotency_key", key)
    }

    private fun request(
        op: String, args: JSONObject, write: Boolean = false, keyed: Boolean = false,
        receive: (JSONObject) -> Unit
    ) {
        val id = UUID.randomUUID().toString().replace("-", "")
        if (keyed) args.put(if (op.startsWith("peers.")) "idempotency_key" else "key", id)
        val frame = JSONObject().put("id", id).put("op", op).put("args", args)
        if (op.startsWith("provider.") && (sharedTools || route.linked)) {
            if (route.projected && !canProject) return errorMessage(usageText("当前手机未获授权", "This phone does not have access"))
            val action = when (op) {
                "provider.controls", "provider.configure", "provider.resume", "provider.logout", "provider.delete" ->
                    if (route.projected) "shared." + op.removePrefix("provider.") else return
                "provider.join" -> "shared.join"
                "provider.leave" -> "shared.leave"
                "provider.history" -> "shared.history"
                "provider.children" -> "shared.children"
                "provider.child_history" -> "shared.child_history"
                "provider.stop" -> "shared.stop"
                "provider.send" -> "shared.send"
                "provider.approve" -> "shared.answer"
                else -> return errorMessage(usageText("此操作仅限电脑端", "This action is available only on the computer."))
            }
            args.put("dir_token", args.remove("thread_id"))
            args.remove("provider")
            args.remove("key")
            args.remove("allow")
            if (action == "shared.answer" && !args.has("answers")) args.put("answers", JSONObject())
            if (route.linked) {
                val remote = route.project?.computer
                val method = action.removePrefix("shared.")
                args.remove("project_id")
                args.remove("session_id")
                if (route.handoff) {
                    if (method !in setOf("history", "send", "answer", "stop") || write && !screen.canChat) return
                    args.remove("dir_token")
                    frame.put("op", "peers.request").put("args", handoffRequest(method, args, id.takeIf { write }))
                } else {
                    val params = if (remote == null) {
                        JSONObject().put("link_id", args.remove("dir_token")).put("action", method)
                    } else JSONObject().put("peer_id", remote).put("operation", "provider.$method")
                    if (write) params.put("idempotency_key", id)
                    frame.put("op", if (remote == null) "peers.provider_action" else "peers.request").put("args", params.put("params", args))
                }
            } else frame.put("op", action)
        }
        val computer = route.project?.computer
        if (computer != null && frame.string("op") == op && !op.startsWith("inbox.") && !op.startsWith("peers.") && op !in setOf("disconnect", "projects")) {
            val operation = when (op) {
                "sessions" -> "sessions.list"
                "instances" -> "instances.list"
                "agents" -> "agents.list"
                "shared.providers" -> "provider.conversations"
                "shared.new" -> "provider.new"
                "messages.open_target", "session.create", "instance.create", "group.join", "group.leave" -> op
                "history" -> "instances.history"
                "members" -> "members.list"
                "chat" -> "messages.list"
                "chat.send" -> "messages.send"
                "run.send" -> "runs.submit"
                "input.reply" -> "inputs.reply"
                "run.cancel" -> "runs.cancel"
                "image.upload", "image.read", "artifacts.read" -> op
                else -> return errorMessage(usageText("请在项目所属电脑上操作", "Use the computer that hosts this project."))
            }
            if (peer?.canProxyPeers != true || sharedProjects.none { it.computer == computer && it.id == route.project?.id }) {
                screen = screen.copy(loading = false, picking = false)
                if (op == "artifacts.read") transfer?.cancel()
                return errorMessage(usageText("项目暂不可用，请刷新共享项目", "Project unavailable. Refresh shared projects."))
            }
            if (op != "image.upload") args.remove("key")
            val forwarded = JSONObject().put("peer_id", computer).put("operation", operation).put("params", args)
            if (write) forwarded.put("idempotency_key", id)
            frame.put("op", "peers.request").put("args", forwarded)
        }
        if (write && frame.toString().toByteArray().size >= MAX_REQUEST) {
            errorMessage(usageText("内容太长，请分开发送", "Message too long. Split it into smaller messages."))
            return
        }
        if (link?.send(frame) == true) pending[id] = Request(frame, route, write, receive)
        else {
            screen = screen.copy(loading = false, picking = false)
            if (op == "artifacts.read") transfer?.cancel()
            errorMessage(usageText("暂时无法发送，请检查连接后重试", "Couldn’t send. Check your connection and try again."))
        }
    }

    private fun receive(frame: JSONObject) {
        if (frame.string("kind") == "peer_changed" || frame.getString("type") == "peer_changed") {
            refreshInbox()
            syncShared()
            if (route.project?.computer == null) refresh()
            return
        }
        if (frame.getString("type") == "event") return event(frame)
        val call = pending.remove(frame.getString("id")) ?: return
        if (frame.getString("type") == "error") {
            val op = call.frame.getString("op")
            val action = if (op == "peers.request") call.frame.getJSONObject("args").string("operation") else op
            val accessError = providerAccessError(frame.string("code"), call.route.linked && call.route.page == Page.Thread)
            if (op == "projects.git_review" || action == "handoff.review") {
                if (screen.panel == Panel.GitReview) screen = screen.copy(changes = JSONObject().put("state", "unavailable"))
                return
            }
            if (action.startsWith("handoff.") && call.route.identity() == route.identity()) {
                screen = screen.copy(loading = false)
                if (action == "handoff.history" && frame.string("code") in setOf("NOT_FOUND", "PERMISSION_DENIED"))
                    open(route.back())
                else if (action != "handoff.history") refresh()
                else screen = screen.copy(handoffState = "", handoffRevision = "")
                return errorMessage(accessError ?: usageText("对话控制已变化，请刷新后再试。", "Conversation access changed. Refresh to try again."))
            }
            if (op in setOf("peers.project_provider","peers.provider_workspace")) {
                val message = accessError ?: when (frame.string("code")) {
                    "MCP_NOT_DISCOVERED" -> usageText("请在工作电脑上刷新所选 MCP 服务的工具列表。", "Refresh the MCP server’s tools on the work computer first.")
                    "WORKSPACE_UNAVAILABLE" -> usageText("请在工作电脑上选择项目文件夹。", "Choose a project folder on the work computer.")
                    "PLUGIN_DISABLED", "PLUGIN_UNAVAILABLE" -> usageText("所选插件不可用", "Selected plugin unavailable")
                    "PROVIDER_UNSUPPORTED" -> projectionReason("unsupported")
                    "PERMISSION_DENIED" -> usageText("工作权限已变化，请重新选择。", "Workspace access changed. Select the workspace again.")
                    "UNCERTAIN" -> usageText("新建结果待核对，请先查看对话。", "Check the conversation list before retrying.")
                    else -> usageText("无法打开工作环境，请刷新后重试。", "Workspace unavailable. Refresh and try again.")
                }
                return errorMessage(message)
            }
            if (op == "peers.provider_action") {
                val method = call.frame.getJSONObject("args").string("action")
                if (call.route.identity() != route.identity()) return
                if (method == "history" && frame.string("code") == "NOT_FOUND") {
                    readProjections()
                }
                if (method == "history") {
                    screen = screen.copy(loading = false, feed = screen.feed.copy(task = Task(readOnly = true)))
                }
                if (method == "send") runQueue = false
                if (method == "update_workspace" && frame.string("code") == "REVISION_CONFLICT") {
                    if (screen.panel is Panel.Workspace) panel(screen.panel)
                    return errorMessage(usageText("工作环境已变化，请核对后保存。", "The workspace changed. Review it before saving."))
                }
                if (method == "configure" && frame.string("code") == "REVISION_CONFLICT") {
                    readProjectionOptions()
                    return errorMessage(usageText("设置已变化，请核对最新选项。", "Settings changed. Review the latest options."))
                }
                if (method == "children") return
                if (method == "child_history") screen = screen.copy(childView = null)
                return errorMessage(accessError ?: when (frame.string("code")) {
                    "UNCERTAIN" -> usageText("操作结果待核对，请先查看对话。", "Check the conversation before retrying.")
                    "PERMISSION_DENIED" -> usageText("当前操作未获授权", "This action is not allowed")
                    "PROVIDER_BUSY" -> usageText("请先等待当前任务结束。", "Wait for the current task to finish.")
                    "PEER_OFFLINE" -> projectionReason("offline")
                    else -> usageText("共享对话暂不可用", "Shared conversation unavailable")
                })
            }
            if (action == "artifacts.read") {
                transfer?.cancel()
                return errorMessage(usageText("文件暂不可用，请刷新后再试。","File unavailable. Refresh and try again."))
            }
            if (op.endsWith(".children") || op.endsWith(".child_history")) {
                if (op.endsWith(".child_history")) {
                    screen = screen.copy(childView = null)
                    return errorMessage(usageText("此子代理对话暂不可用", "Subagent conversation unavailable."))
                }
                return
            }
            if (op == "inbox.list") inboxLoading = false
            if (route.page == Page.Group && call.route == route && canLeaveGroup &&
                action in setOf("chat", "messages.list", "watch", "chat.send", "messages.send") &&
                frame.string("code") in setOf("NOT_FOUND", "PERMISSION_DENIED", "GROUP_LEFT")) {
                sharedSnapshots.remove(route.identity())
                screen = screen.copy(leftGroup = true, loading = false, panel = null, feed = Feed(), error = null)
                return
            }
            if (op == "peers.provider_decide") refreshInbox()
            if (op == "peers.hosted_providers") providerApprovals = emptyList()
            if (op.startsWith("shared.")) {
                if (op == "shared.history" && frame.string("code") in setOf("PERMISSION_DENIED", "NOT_FOUND")) {
                    open(Route(Page.Dialogs, route.project, route.session))
                }
                screen = screen.copy(loading = false)
                return errorMessage(accessError ?: usageText("共享工具暂不可用，请刷新后核对", "Shared app unavailable. Refresh to check."))
            }
            if (op == "peers.request") {
                screen = screen.copy(loading = false, picking = false)
                if (route.remoteOffline && !call.write) return
                return errorMessage(accessError ?: usageText("对方暂不可用，请刷新后核对", "Computer unavailable. Refresh to check."))
            }
            if (op == "peers.catalog") {
                sharedProjects = emptyList()
                remoteTools = emptyList()
            }
            if (frame.string("code") in setOf("PERMISSION_DENIED", "NOT_FOUND") &&
                op == route.source && route.project != null && route.provider == null) {
                val revoked = route.project
                drafts.keys.removeAll { it.computer == activeId && it.project == revoked?.id && it.remote == revoked?.computer }
                screen = screen.copy(recent = screen.recent.filterNot { it.project == revoked })
                open(Route())
                return notice(usageText("项目访问权限已变化", "Project access changed."))
            }
            if (op == "provider.logo") return // A changed revision falls back to the generic avatar.
            if (op == "provider.send" && call.route.identity() == route.identity()) runQueue = false
            val message = when (frame.string("code")) {
                "INTERNAL_ERROR" -> usageText("电脑端无法完成操作，请检查服务状态", "Couldn’t complete the action. Check that OEA is running on the computer.")
                else -> frame.string("message").ifBlank { usageText("操作失败，请刷新后重试", "Action failed. Refresh and try again.") }
            }
            if (op == "disconnect") return end(message, remove = true)
            if (op == "inbox.resolve") refreshInbox()
            if (frame.string("code") == "PERMISSION_DENIED" && op.startsWith("inbox.")) {
                inboxAccess = false
                clearInbox()
                return
            }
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
            if (op == "usage.summary") screen = screen.copy(usage = null)
            if (op == route.source || op == "provider.list") {
                screen = screen.copy(loading = false)
                refreshAgain = false
            }
            if (screen.panel is Panel.Accounts && call.route.identity() == route.identity() && call.write) loadChoices()
            if (op == choicesSource()) screen = screen.copy(picking = false)
            errorMessage(if (route == call.route) message else usageText("「${call.route.title}」$message", "${call.route.title} · $message"))
        } else {
            val result = frame.getJSONObject("result")
            if (!call.write && call.route.page == Page.Thread && call.route.target?.loginId != route.target?.loginId) {
                if (call.frame.string("op") == "provider.history") {
                    screen = screen.copy(loading = false)
                    refresh()
                }
                return
            }
            if (call.frame.string("op") == "shared.history" || route.linked && result.has("pending")) {
                result.put("pending", result.optJSONArray("pending")?.optJSONObject(0))
                if (result.optBoolean("waiting_for_owner")) result.put("detail", usageText("等待运行电脑确认", "Waiting for the host to confirm"))
            }
            if (result.string("status") == "awaiting_approval") {
                if (call.route == route) panel(null)
                return notice(usageText("已提交，等待对方同意", "Submitted. Waiting for approval."))
            }
            call.receive(result)
        }
    }

    fun errorMessage(text: String?) { screen = screen.copy(error = text?.let { titleForUi(it, usageText("操作未完成", "Action incomplete")) }) }
    fun notice(text: String?) { screen = screen.copy(notice = text) }

    private fun stopReads() {
        transfer?.cancel()
        refreshJob?.cancel()
        refreshJob = null
        refreshAgain = false
        pending.entries.removeAll { !it.value.write && it.value.frame.string("op") !in setOf("inbox.list", "peers.catalog", "peers.hosted_providers") }
    }

    private fun clearInbox() {
        incoming = emptyList()
        inboxCursor = ""
        inboxFilter = "all"
        providerApprovals = emptyList()
        inboxUnread = 0
        inboxLoading = false
    }

    fun filterInbox(filter: String) {
        if (filter == inboxFilter || !screen.online) return
        inboxFilter = filter
        incoming = emptyList()
        inboxCursor = ""
        refreshInbox()
    }

    fun loadEarlierInbox() {
        if (!inboxLoading && inboxCursor.isNotEmpty() && screen.online && inboxAccess) loadInbox(inboxCursor)
    }

    private fun loadInbox(cursor: String = "") {
        val args = JSONObject()
        if (cursor.isNotEmpty()) args.put("cursor", cursor)
        when (inboxFilter) {
            "pending", "processed" -> args.put("status", inboxFilter)
            "messages" -> args.put("kind", "messages")
        }
        inboxLoading = true
        request("inbox.list", args) {
            val page = it.rows(::InboxEntry)
            incoming = if (cursor.isEmpty()) page else (incoming + page).distinctBy { row -> row.id }
            inboxCursor = it.string("cursor")
            inboxUnread = it.optInt("unread")
            inboxLoading = false
        }
    }

    fun refreshInbox() {
        if (!screen.online || !inboxAccess) return
        pending.entries.removeAll {
            it.value.frame.string("op") in setOf("inbox.list", "peers.hosted_providers") &&
                !it.value.frame.getJSONObject("args").has("binding")
        }
        loadInbox()
        if (peer?.canApproveProvider == true) request("peers.hosted_providers", JSONObject()) { page ->
            providerApprovals = page.rows { row ->
                row.optJSONObject("pending")?.let { item ->
                    InboxEntry(JSONObject().put("id", item.getString("id")).put("kind", "provider")
                        .put("display_name", row.string("display_name")).put("title", row.string("tool_name"))
                        .put("summary", item.string("prompt")).put("status", "pending").put("dir_token", row.getString("dir_token")))
                }
            }.filterNotNull()
        }
    }

    private fun syncShared() {
        if (!screen.online || peer?.canProxyPeers != true) return
        pending.entries.removeAll { it.value.frame.string("op") == "peers.catalog" }
        request("peers.catalog", JSONObject()) { response ->
            remoteTools = if (peer?.providerWorkspace == true)
                response.optJSONArray("providers").objects().map(::Projection) else emptyList()
            sharedProjects = response.rows {
                Entry(it.getString("project_id"), it.getString("name") + " · " + it.string("display_name"),
                    archived = !it.optBoolean("online"), computer = it.getString("peer_id"))
            }
            fun authorized(item: Entry?) = item?.computer == null || sharedProjects.any {
                it.id == item.id && it.computer == item.computer
            }
            drafts.keys.removeAll { key ->
                key.computer == activeId && key.remote != null && sharedProjects.none {
                    it.id == key.project && it.computer == key.remote
                }
            }
            sharedSnapshots.entries.removeAll { !authorized(it.value.route.project) }
            fun update(item: Route): Route {
                val project = item.project ?: return item
                return if (project.computer == null) item else item.copy(project = sharedProjects.find {
                    it.id == project.id && it.computer == project.computer
                } ?: project)
            }
            screen = screen.copy(route = update(route), recent = screen.recent.filter { authorized(it.project) }.map(::update))
            if (!authorized(route.project)) {
                open(Route())
                notice(usageText("项目已停止共享", "This project is no longer shared."))
            } else if (route.project?.computer != null) refresh()
        }
    }

    fun decide(id: String, approve: Boolean?) {
        if (!screen.online || !inboxAccess || id in deciding) return
        val args = JSONObject().put("request_id", id)
        val tool = providerApprovals.find { it.id == id }
        if (tool != null) {
            if (peer?.canApproveProvider == true && approve != null) {
                args.put("dir_token", tool.token).put("allow", approve)
                request("peers.provider_decide", args, write = true) { refreshInbox() }
            }
            return
        }
        if (approve != null) args.put("approve", approve)
        request(if (approve == null) "inbox.read" else "inbox.resolve", args, write = true) {
            refreshInbox()
            notice(when (it.string("status")) {
                "approved" -> usageText("已同意", "Approved")
                "rejected" -> usageText("已拒绝", "Declined")
                "conflict" -> usageText("项目内容已变化，请重新核对", "The project changed. Review it again.")
                "read" -> usageText("已读", "Read")
                else -> usageText("已更新，请查看处理结果", "Updated. Check the result.")
            })
        }
    }

    fun closeContact(reply: Boolean = false) {
        if (reply) draft = draft.copy(reply = screen.contact)
        screen = screen.copy(contact = null)
    }

    fun openSender(message: Message, position: Pair<Int, Int>) {
        if (!screen.online || route.page != Page.Group || route.remoteOffline) return
        val origin = route
        request("messages.open_target", route.args().put("message_id", message.id)) { target ->
            if (route != origin) return@request
            val kind = target.string("kind")
            val next = when (kind) {
                "instance" -> origin.copy(page = Page.Agent, target = Entry(target), fromGroup = true)
                "provider", "shared", "projected" -> {
                    val provider = target.string("provider").ifBlank { target.string("provider_id") }
                    if (kind == "projected" && !canProject) {
                        screen = screen.copy(contact = message)
                        return@request
                    }
                    val entry = if (kind == "projected") Entry(target.getString("id"), target.string("name")) else Entry(target)
                    origin.copy(page = Page.Thread, target = entry, provider = provider,
                        providerName = target.string("name"), fromGroup = true,
                        linked = kind == "projected" || kind == "shared" && origin.project?.computer != null)
                }
                else -> {
                    screen = screen.copy(contact = message)
                    return@request
                }
            }
            savedGroup = screen
            groupPosition = position
            open(next)
        }
    }

    fun openRecent(next: Route) {
        if (next.page != Page.Thread || next.linked || next.target?.loginId == null) return open(next)
        if (!screen.online) return
        val args = next.copy(target = null).args()
        val origin = route
        request("provider.threads", args) { reply ->
            if (origin != route) return@request
            val current = reply.rows(::Entry).find { it.id == next.target.id }
            if (current?.loginId != null) open(next.copy(target = current))
            else open(next.copy(page = Page.Providers, target = null, fromGroup = false))
        }
    }

    fun open(next: Route) {
        if (next.projected && peer?.providerWorkspace != true) return
        if (!managesProviders && next.page == Page.Providers) return open(Route(Page.Dialogs, next.project, next.session))
        if (screen.phase == Phase.Closing || next == route) return
        runQueue = false
        val unwatch = route.session != null && route.project?.computer == null && next.session == null
        stopReads()
        val recent = if (next.isChat && (next.page != Page.Thread || next.projected || next.target?.loginId != null))
            (listOf(next) + screen.recent.filter { it.identity() != next.identity() }).take(20) else screen.recent
        if (next.projected) projectedReaders.keys.retainAll(recent.map { it.identity() }.toSet())
        val previous = if (next.projected) projectedReaders[next.identity()]?.first else null
        val snapshot = savedGroup?.takeIf { it.route.identity() == next.identity() } ?:
            if (next.remoteOffline) sharedSnapshots[next.identity()] else null
        if (!next.fromGroup) {
            if (snapshot == null) groupPosition = null
            savedGroup = null
        }
        screen = Screen(phase = screen.phase, host = screen.host, address = screen.address, route = next, recent = recent,
            projections = if (route.session == next.session && route.project == next.project) screen.projections else emptyList(),
            providers = if (route.project == next.project) screen.providers else emptyList(),
            sharedCapabilities = if (route.session == next.session && route.project == next.project) screen.sharedCapabilities else emptyMap(),
            directory = snapshot?.directory ?: Directory(), feed = snapshot?.feed ?: previous ?: Feed(), loaded = snapshot != null)
        rememberHome()
        if (screen.online) {
            if (unwatch) request("watch", JSONObject()) {}
            loadPage()
        }
    }

    private fun loadPage() {
        if (route.project?.computer != null) return refresh()
        if (supportsChildren && !route.projected) loadChildren()
        if (route.session != null && !route.linked) watch()
        if (managesProviders && route.page in setOf(Page.Dialogs, Page.Group, Page.Thread)) readProviders()
        refresh()
        if (route.page == Page.Thread && managesProviders && peer?.chatControls == true) readControls()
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
            if (supportsChildren) loadChildren()
            if (route.provider != null && screen.providerInfo == null) {
                open(Route(Page.Dialogs, route.project, route.session))
                return@request notice(usageText("会话插件已停用", "The conversation plugin was disabled."))
            }
            if (route.page == Page.Providers) {
                readPage(null)
            }
            for (item in products) if (item.logoRevision > 0 && item.logo == null) readLogo(project, item)
        }
    }

    private fun readLogo(project: String, product: Item) {
        val origin = link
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
                if (origin === link && project == route.project?.id) screen = screen.copy(providers = screen.providers.map {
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
        if (route.page == Page.Usage) return loadUsage(screen.days)
        if (route.remoteOffline && (screen.loaded || route.page == Page.Dialogs || route.page == Page.Agent)) return
        if (screen.loading) {
            if (!more) refreshAgain = true
            return
        }
        val cursor = if (!more) null else (if (route.isChat) screen.feed.earlier else screen.directory.cursor) ?: return
        screen = screen.copy(loading = true)
        if (canProject && route.page == Page.Dialogs && !more) readProjections()
        if (sharedTools && route.page == Page.Dialogs && !more) {
            val computer = route.project?.computer
            request("shared.providers", route.args()) { list ->
                val chats = list.optJSONArray(if (computer == null) "conversations" else "items").objects()
                val products = if (computer == null) list.rows { row ->
                    Entry(row.getString("provider_id"), row.getString("name")) to row.sharedCapabilities()
                } else remoteTools.filter { it.computer == computer }.map {
                    Entry(it.provider, it.name) to it.sharedCapabilities
                }
                val names = products.associate { it.first.id to it.first.name }
                val handoffs = list.optJSONArray("handoffs").objects().map { item ->
                    val provider = item.getString("provider_id")
                    Entry(item.getString("id"), titleForUi(names[provider] ?: item.string("display_name")),
                        computer = provider, handoff = true, canStop = item.optBoolean("can_stop"))
                }
                screen = screen.copy(sharedCapabilities = products.associate { it.first.id to it.second },
                    tools = products.map { it.first }, sharedChats = handoffs + chats.map { item ->
                        val provider = item.string("provider_id")
                        Entry(item.getString("dir_token"), names[provider] ?: item.string("display_name"), computer = provider)
                    })
            }
        }
        if (route.page == Page.Providers && !more) readProviders() else readPage(cursor)
    }

    private fun readPage(cursor: Any?) {
        val version = streamVersion
        val settings = controlsVersion
        val args = route.args().put("cursor", cursor)
        request(route.source, args) { result ->
            val priorProjection = screen.projection
            if (route.handoff && cursor == null) {
                val control = result.string("control")
                if (control != "self" && screen.panel == Panel.GitReview) panel(null)
                if (control != "self") runQueue = false
                screen = screen.copy(handoffState = control, handoffRevision = result.string("revision"))
            }
            if (route.projected && cursor == null) result.optJSONObject("projection")?.let { summary ->
                val current = Projection(summary)
                screen = screen.copy(projections = listOf(current))
                if (!current.available) {
                    screen = screen.copy(children = emptyList(), childView = null)
                    if (screen.panel == Panel.ProjectionSettings) panel(null)
                }
            }
            screen = if (route.isChat) {
                val next = screen.feed.update(result, cursor != null, version != streamVersion)
                val title = result.string("title")
                val current = if (route.page == Page.Thread && title.isNotBlank() && title != route.title)
                    route.copy(target = route.target!!.copy(name = title)) else route
                val history = if (current == route) screen.recent else screen.recent.map { if (it == route) current else it }
                val controls = if (route.page == Page.Agent && settings == controlsVersion && cursor == null) {
                    result.optJSONObject("model")?.let(Controls::agent)
                } else null
                screen.copy(route = current, recent = history, feed = next, loading = false, loaded = true,
                    usage = result.optJSONObject("usage_summary") ?: screen.usage,
                    joined = result.optBoolean("joined", screen.joined), controls = controls ?: screen.controls)
            } else {
                val initial = if (cursor == null) emptyList() else screen.directory.items
                val groups = result.optJSONArray("other_chats")?.let { rows ->
                    List(rows.length()) { ProviderGroup(rows.getJSONObject(it)) }
                }.orEmpty()
                val directory = Directory((initial + result.rows(::Item)).distinctBy { it.id }, result.cursor(), groups)
                screen.copy(directory = directory, loading = false, loaded = true)
            }
            if (route.project?.computer != null) {
                sharedSnapshots[route.identity()] = screen.copy(recent = emptyList(), panel = null, choices = Directory())
            }
            if (supportsChildren && cursor == null) {
                if (route.projected && priorProjection?.available != true || screen.feed.messages.any { m -> m.childIds.any { id -> screen.children.none { it.id == id } } }) loadChildren()
                if (screen.childView != null) readChild()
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
        if (frame.has("child_id") && supportsChildren) {
            loadChildren()
            if (screen.childView?.current?.id == frame.string("child_id")) readChild()
            return
        }
        if (route.project?.computer != null) return
        when (frame.string("kind")) {
            "changed" -> if (route.project?.id == frame.string("project_id") &&
                route.session?.id == frame.string("session_id")) {
                val area = frame.string("area")
                if (area == "provider.list" && managesProviders &&
                    (route.page in setOf(Page.Dialogs, Page.Group) || route.provider != null)) readProviders()
                if (area == route.source || area == "provider.threads" && route.page == Page.Thread) invalidate()
                if (area == "sessions" && route.session != null) watch()
            }
            "provider" -> if (route.provider != null && route.matches(frame)) invalidate()
            "provider.controls" -> if (managesProviders && route.page == Page.Thread && route.matches(frame)) readControls()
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
        screen = screen.copy(panel = next, choices = Directory(), accounts = emptyList(), picking = false, error = null,
            workspace = null, options = null, changes = null)
        when (next) {
            is Panel.Workspace -> if (canProject) request("peers.provider_workspace",
                JSONObject().put("project_id", route.project!!.id).apply {
                    if (next.tool.workspace != null) put("link_id", next.tool.id)
                }) { data ->
                if (screen.panel == next) screen = screen.copy(workspace = data)
            }
            Panel.ProjectionSettings -> readProjectionOptions()
            Panel.GitReview -> reviewChanges()
            null -> Unit
            else -> loadChoices()
        }
    }

    private fun choicesSource() = when (screen.panel) {
        is Panel.Accounts -> "provider.accounts"
        Panel.Members -> "members"
        Panel.NewAgent -> "agents"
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
            val selfId = if (op == "members") result.string("self_id") else ""
            val page = result.rows(::Item)
            val visible = if (selfId.isEmpty()) page else page.filterNot { it.kind == "remote_user" && it.id == selfId }
            val directory = Directory((items + visible).distinctBy { it.kind to it.id }, result.cursor())
            screen = screen.copy(choices = directory, picking = false)
        }
    }

    private fun write(
        op: String, args: JSONObject, keyed: Boolean = true,
        complete: (JSONObject, Boolean) -> Unit
    ) {
        if (busy || !screen.online || (route.archived && op != "provider.open") || screen.feed.task.readOnly &&
            op !in setOf("provider.resume", "provider.delete", "provider.leave", "provider.logout", "provider.new", "provider.join", "provider.open") && !op.startsWith("provider.account_")) return
        val origin = route
        errorMessage(null)
        request(op, args, write = true, keyed = keyed) { result ->
            val same = route.identity() == origin.identity() && route.target?.loginId == origin.target?.loginId
            complete(result, same)
            if (!same && (route == origin.back() || route.page == Page.Projects)) invalidate()
        }
    }

    fun sharedConversation(entry: Entry, create: Boolean = false) {
        if (!sharedTools || route.page != Page.Dialogs) return
        fun show(chat: Entry) = open(route.copy(page = Page.Thread, provider = chat.computer,
            target = chat, providerName = chat.name, linked = route.project?.computer != null))
        if (!create) return show(entry)
        write("shared.new", route.args().put("provider_id", entry.id), keyed = false) { result, same ->
            if (same) show(Entry(result.getString("dir_token"), result.string("display_name"), computer = entry.id))
        }
    }

    private fun readProjections() {
        if (!canProject || !screen.online || route.session == null) return
        pending.entries.removeAll { it.value.frame.string("op") == "peers.projected_providers" }
        val scope = Route(Page.Dialogs, route.project, route.session)
        request("peers.projected_providers", scope.args()) { result ->
            screen = screen.copy(projections = result.rows(::Projection))
            if (route.projected && screen.projection == null) {
                screen = screen.copy(recent = screen.recent.filterNot { it.identity() == route.identity() })
                open(scope)
            }
        }
    }

    fun updateWorkspace(tool: Projection, revision: String, workspace: JSONObject) {
        if (!canProject || !route.projected || tool.id != route.target?.id) return
        val params = JSONObject().put("workspace", workspace).put("expected_revision", revision)
        write("peers.provider_action", JSONObject().put("link_id", tool.id).put("action", "update_workspace")
            .put("params", params)) { summary, same ->
            if (same) {
                screen = screen.copy(projections = listOf(Projection(summary)))
                panel(null)
                notice(usageText("工作环境已更新", "Workspace updated"))
                refresh()
            }
        }
    }

    fun changeControl() {
        if (route.archived || busy || !screen.online) return
        if (route.handoff && screen.handoffState in setOf("available", "self")) {
            val change = if (screen.handoffState == "self") "release" else "take"
            write("peers.request", handoffRequest(change, JSONObject())) { result, same ->
                if (same) {
                    screen = screen.copy(handoffState = result.string("control"), handoffRevision = result.string("revision"))
                    refresh()
                }
            }
        } else if (canProject && screen.projection?.controller != null) {
            write("peers.reclaim_provider", JSONObject().put("link_id", route.target!!.id), keyed = false) { _, same ->
                if (same) refresh()
            }
        }
    }

    private var reviewRequest = 0
    fun reviewChanges(file: JSONObject? = null) {
        if (screen.panel != Panel.GitReview || !screen.online || !screen.canChat || !(canProject || route.handoff)) return
        val version = ++reviewRequest
        screen = screen.copy(changes = null)
        val params = JSONObject().put("section", file?.getString("section")).put("path", file?.getString("path"))
        val args = if (route.handoff) handoffRequest("review", params) else params.put("project_id", route.project!!.id)
        request(if (route.handoff) "peers.request" else "projects.git_review", args) { result ->
            if (screen.panel == Panel.GitReview && reviewRequest == version) screen = screen.copy(changes = result)
        }
    }

    fun startProjection(tool: Projection, workspace: JSONObject) {
        if (!canProject || route.page != Page.Dialogs || !tool.available) return
        val args = route.args().put("peer_id", tool.computer).put("provider_id", tool.provider).put("workspace", workspace)
        write("peers.project_provider", args) { result, same ->
            if (same) openProjection(Projection(result))
        }
    }

    fun openProjection(item: Projection) {
        if (!canProject || route.page != Page.Dialogs) return
        open(route.copy(page = Page.Thread, provider = item.provider, providerName = item.name,
            linked = true, target = Entry(item.id, item.name)))
    }

    private fun readProjectionOptions() {
        if (!canProject || !route.projected || !screen.supports("controls")) return
        val version = ++controlsVersion
        request("provider.controls", route.args()) { result ->
            if (version == controlsVersion && screen.panel == Panel.ProjectionSettings) screen = screen.copy(options = result)
        }
    }

    fun configureProjection(changes: JSONObject, revision: Long) {
        if (!canProject || !screen.canChat || screen.projection?.allowSettings != true || changes.length() == 0) return
        val args = route.args().put("changes", changes).put("expected_revision", revision)
        write("provider.configure", args, keyed = false) { result, same ->
            if (same && screen.panel == Panel.ProjectionSettings) {
                controlsVersion++
                screen = screen.copy(options = result)
                notice(usageText("已应用到当前会话", "Applied to this conversation"))
            }
        }
    }

    fun changeProjection(action: String) {
        if (!canProject || !route.projected || action !in setOf("resume", "logout", "delete")) return
        val previous = route
        write("provider.$action", route.args(), keyed = false) { result, same ->
            if (action == "delete") {
                screen = screen.copy(recent = screen.recent.filterNot { it.identity() == previous.identity() })
                drafts.keys.removeAll { it.computer == activeId && it.route == previous.identity() }
                projectedReaders.remove(previous.identity())
                if (same) open(route.back())
                if (result.string("status") == "queued_offline") notice(usageText("运行电脑上线后完成清理", "Cleanup will finish when the host reconnects"))
            } else if (same) refresh()
        }
    }

    val supportsChildren get() = route.page == Page.Thread && screen.canChat &&
        screen.supports("children")

    private fun loadChildren(parent: Child? = null) {
        if (!supportsChildren || !screen.online) return
        val args = route.args().put("parent_id", parent?.id)
        pending.entries.removeAll { it.value.frame.string("op").endsWith(".children") &&
            it.value.frame.getJSONObject("args").string("parent_id") == parent?.id.orEmpty() }
        request("provider.children", args) { page ->
            val children = page.rows(::Child)
            if (parent == null) screen = screen.copy(children = children)
            else screen.childView?.takeIf { it.current.id == parent.id }?.let {
                screen = screen.copy(childView = it.copy(nested = children))
            }
        }
    }

    fun viewChild(row: Child?, parents: List<Child> = emptyList()) {
        pending.entries.removeAll { it.value.frame.string("op").endsWith(".child_history") }
        screen = screen.copy(childView = row?.let { ChildView(row, parents) })
        if (row != null) { readChild(); loadChildren(row) }
    }

    fun readChild(earlier: Boolean = false) {
        val view = screen.childView ?: return
        if (!screen.online || !supportsChildren) return
        val args = route.args().put("child_id", view.current.id)
        if (earlier) args.put("cursor", view.cursor ?: return)
        pending.entries.removeAll { it.value.frame.string("op").endsWith(".child_history") }
        request("provider.child_history", args) { page ->
            val current = screen.childView ?: return@request
            if (current.current.id != page.string("id")) return@request
            val incoming = page.rows(::Message)
            val combined = if (earlier) incoming + current.messages else current.messages + incoming
            screen = screen.copy(childView = current.copy(current = Child(page),
                messages = combined.associateBy { it.id }.values.toList(), live = page.string("live"),
                cursor = if (earlier || current.messages.isEmpty()) page.cursor() else current.cursor,
                loaded = true))
        }
    }

    fun createProvider(mode: Choice? = null) {
        if (route.provider == null || (mode != null && (screen.panel != Panel.Launch(mode) ||
                screen.providerInfo?.launchModes?.contains(mode) != true))) return
        val base = route.copy(page = Page.Providers, target = null)
        write("provider.new", base.args().put("launch_mode", mode?.id)) { result, same ->
            if (same) open(base.open(Entry(result))) else notice(usageText("已新建私聊", "Private chat created."))
        }
    }

    fun reopenProvider(entry: Entry) {
        val base = route
        if (entry.loginId != null) return open(base.open(entry))
        write("provider.open", base.args().put("thread_id", entry.id)) { result, same ->
            if (same) open(base.open(Entry(result)))
        }
    }

    fun chooseAccount(account: ProviderAccount) {
        if (account.available && (screen.panel as? Panel.Accounts)?.manage == false) joinPrivate(account.number)
    }

    fun joinGroup(manual: Boolean = false) {
        val target = route.target ?: return
        if (sharedTools || route.linked) return joinPrivate(null)
        if (manual) return panel(Panel.Accounts(thread = target))
        val origin = route
        request("provider.accounts", route.copy(target = null).args().put("thread_id", target.id)) { result ->
            if (route != origin || screen.joined) return@request
            val choices = result.rows(::ProviderAccount).filter { it.available }
            when {
                choices.any { it.number == target.lastRegistration } -> joinPrivate(target.lastRegistration)
                choices.isEmpty() && target.lastRegistration == null -> joinPrivate(null)
                else -> panel(Panel.Accounts(thread = target))
            }
        }
    }

    private fun joinPrivate(number: Long?) {
        val args = route.args().put("registration_no", number)
        write("provider.join", args, keyed = !sharedTools && !route.linked) { result, same ->
            if (same) {
                val next = if (result.has("login_id")) route.copy(target = Entry(result)) else route
                screen = screen.copy(recent = screen.recent.map { if (it.identity() == route.identity()) next else it },
                    route = next, joined = true, panel = null)
                notice(usageText("已加入当前群聊", "Joined the group chat."))
                refresh()
            }
        }
    }

    fun loadUsage(days: Int, force: Boolean = false) {
        if (!usageAccess || route.page != Page.Usage || !screen.online) return
        val args = JSONObject().put("days", days).put("refresh", force)
            .put("offset", java.util.TimeZone.getDefault().getOffset(System.currentTimeMillis()) / 60000)
        if (!fullUsage) args.put("project_id", route.project?.id ?: return)
        screen = screen.copy(loading = true, days = days, error = null, usage = if (days == screen.days) screen.usage else null)
        request("usage.summary", args) { result ->
            if (route.page == Page.Usage && screen.days == days)
                screen = screen.copy(usage = result, loading = false, loaded = true)
        }
    }

    fun usageSettings(close: Boolean = false) {
        if (close) { screen = screen.copy(usageSettings = null); return }
        if (fullUsage && screen.online) request("usage.settings", JSONObject()) {
            if (route.page == Page.Usage) screen = screen.copy(usageSettings = it)
        }
    }

    fun configureUsage(args: JSONObject) {
        if (!fullUsage || !screen.online || busy) return
        request("usage.configure", args, write = true) {
            if (route.page == Page.Usage) {
                screen = screen.copy(usageSettings = it)
                loadUsage(screen.days, true)
            }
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
                if (firstMessage.isNotBlank()) drafts[draftFor(next, "")] = Draft(text = firstMessage)
                notice(if (firstMessage.isNotBlank()) usageText("已创建「${next.title}」，首条消息保留在草稿中", "Created “${next.title}”. Your first message is saved as a draft.") else usageText("已创建「${next.title}」", "Created “${next.title}”"))
            }
        }
    }

    fun archive(item: Item) {
        if (!managesSessions || route.page != Page.Sessions) return
        val target = !item.entry.archived
        val args = route.args().put("archived", target).put("session_id", item.id)
        write("session.archive", args, keyed = false) { _, same ->
            screen = screen.copy(recent = screen.recent.map {
                if (it.session?.id == item.id) it.copy(session = item.entry.copy(archived = target)) else it
            })
            if (same) refresh()
            notice(if (target) usageText("已归档「${titleForUi(item.name)}」", "Archived “${titleForUi(item.name)}”") else usageText("已恢复「${titleForUi(item.name)}」", "Restored “${titleForUi(item.name)}”"))
        }
    }

    fun select(option: String, value: String) {
        if (route.page != Page.Thread || !managesProviders) return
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
                notice(usageText("已退出账号，仍可离线收信", "Signed out. You can still receive messages offline."))
            }
        }
    }

    fun groupMembership(join: Boolean) {
        if (!canLeaveGroup || !screen.online || busy) return
        request(if (join) "group.join" else "group.leave", route.args(), write = true) {
            if (route.page != Page.Group) return@request
            screen = screen.copy(leftGroup = !join, feed = Feed(), error = null)
            sharedSnapshots.remove(route.identity())
            if (join) loadPage()
        }
    }

    fun leaveGroup() {
        write("provider.leave", route.args(), keyed = false) { result, same ->
            if (same) {
                val thread = result.optJSONObject("thread")
                if (thread == null && !route.linked && !sharedTools) open(route.back())
                else {
                    val next = if (thread != null) route.copy(target = Entry(thread)) else route
                    screen = screen.copy(recent = screen.recent.map { if (it.identity() == route.identity()) next else it },
                        route = next, joined = false, panel = null)
                    refresh()
                }
            }
            notice(usageText("已退出群聊", "Left the group chat."))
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
        (route.projected || managesProviders) && screen.supports("images"))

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

    fun download(file: Deliverable) {
        if (downloading || !screen.online || route.page != Page.Agent || route.remoteOffline) return
        val origin = route
        transfer = viewModelScope.launch {
            try {
                withContext(Dispatchers.IO) {
                    file.save(getApplication<Application>().contentResolver) { offset ->
                        withContext(Dispatchers.Main) {
                            val reply = CompletableDeferred<JSONObject>()
                            request("artifacts.read", origin.args().put("artifact_id", file.id).put("offset", offset)) {
                                reply.complete(it)
                            }
                            reply.await()
                        }
                    }
                }
                notice(usageText("已保存到下载文件夹", "Saved to Downloads"))
            } catch (error: Exception) {
                ensureActive()
                errorMessage(usageText("文件保存失败，请重试。", "Couldn’t save the file. Try again."))
            } finally {
                transfer = null
            }
        }
    }

    fun readPhoto(id: String, thumbnail: Boolean = false, loaded: (String) -> Unit) {
        val args = imageScope().put("image_id", id).put("thumbnail", thumbnail)
        val parts = StringBuilder()
        fun read() {
            if (screen.online) request("image.read", args) { part ->
                parts.append(part.getString("data"))
                if (part.isNull("next_offset")) loaded(parts.toString())
                else {
                    args.put("offset", part.getInt("next_offset"))
                    read()
                }
            }
        }
        read()
    }

    fun queueNext() {
        if (route.page != Page.Thread || !screen.feed.task.running || busy) return
        val text = draft.text
        if (text.isBlank()) return
        if (text.codePointCount(0, text.length) > 65536) return errorMessage(usageText("单条消息最多 65,536 个字符，请分开发送", "Messages are limited to 65,536 characters. Split your message and try again."))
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
        if (route.page != Page.Thread || !screen.loaded || !screen.canChat || screen.feed.task.request.isNotEmpty()) return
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
            return errorMessage(usageText("单条消息最多 65,536 个字符，请分开发送", "Messages are limited to 65,536 characters. Split your message and try again."))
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
                        "external", "remote_agent", "remote_user", "remote_provider" -> "external_mentions"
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
                errorMessage(usageText("留言已保存，", "Message saved. ") +
                    (0 until issues.length()).joinToString(usageText("、", " ")) { hostHint(issues.getString(it)) })
            } else if (op == "chat.send" && current.mentions.isNotEmpty()) {
                notice(GroupReceipt(result).label(getApplication<Application>().resources).ifBlank { null })
            } else if (op == "run.send" && task.running && result.string("state") == "accepted") {
                notice(usageText("已加入队列", "Queued"))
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
