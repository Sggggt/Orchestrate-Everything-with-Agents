# web module interface

Local HTTP access and the browser management interface.

Source: [src/oea/web/](../../src/oea/web/)

## Python interface

- `web/app.py`: `Call`
- `web/app.py`: `create_app(state_dir=None, *, host=None, allow_commands=False, client_url=None)`

## Dependencies and boundaries

Dependencies: catalog, contracts, runtime, security, storage, workspace.

Cross-module calls use explicit Python objects and injected services. The shared operation registry defines callable HTTP and MCP operations; the implementing service enforces execution authorization.

## Management interface adapters

In **Group chat → Other agents**, choose a provider and open a signed-in conversation directly. New and signed-out conversations prompt for a group registration. **Sign out** preserves membership and history. **Leave chat** stops new deliveries. **Manage accounts** adds, renames or deletes registrations. Unavailable choices are disabled. The authenticated workbench uses `POST /api/ui/conversation` with a provider operation and its arguments. `GET /api/ui/conversation/events` signals changes for a selected project, session, provider and thread. The browser reloads the scoped history. Phone disconnection leaves desktop-created logins intact.

Use the image button, paste or drop in an Agent conversation, a group or an image-capable provider chat. The browser uses the existing artifact upload endpoint. Click a sent thumbnail to view the image and click again to switch to actual size. Uploaded images remain session artifacts even if removed from a draft.

The toolbar’s **Connect phone** dialog starts and inspects an [experimental Android connection](../../mobile/README.md) through authenticated local `POST` and `GET` requests to `/api/ui/mobile`. The browser follows status at `/api/ui/mobile/{id}/events` and revokes the pairing with `DELETE /api/ui/mobile/{id}`. Closing the dialog leaves the link active.

The dialog defaults to **Automatic**. Send `{"relay_mode":"default","relay_urls":[]}` to use public discovery and relays, or `{"relay_mode":"disabled","relay_urls":[]}` for **Direct only**. **Custom relay** accepts one to three distinct HTTPS origins, for example `{"relay_mode":"custom","relay_urls":["https://relay.example.com"]}`. The phone receives the selected policy in the invitation.

The request accepts optional `project_ids` (omit for all ordinary projects) and `remember` (default false). The workbench can retry a failed restore at `POST /api/ui/mobile/restore` or remove that saved pairing at `DELETE /api/ui/mobile/saved`. The read-only `GET /api/ui/mobile/clients` reports detected provider executables without signing in.

The link returns its ID, Host name, protocol version, relay mode, state and pairing and connection flags. Only a pending pairing includes `invitation`, `matrix` and `code`. The event stream reports `pairing`, `online-direct`, `online-relay`, `online` when the selected path is unknown, `offline` or `closed`. A path change can update the state while the phone stays connected.

[Direct-link protocol 4](../mobile.md) carries workbench traffic on one encrypted iroh QUIC stream. The Host maps specific mobile operations onto shared services. The phone has access to the authorized ordinary projects. It cannot forward arbitrary RPC calls or choose a working directory. Control HTTP, Host credentials and OAP remain local.

Plugin, MCP, Skill, application and API Box setup provide guided import/connection previews. Plugin ZIP upload and connection export use browser system pickers, with standard upload/download when File System Access API is unavailable. Persistent source/program references use the Host's native picker for actual paths. Windows dialogs belong to the browser window without a Python GUI. Remote/headless environments can explicitly enter Host paths.

local_ui.py adapts authenticated local workbench requests to shared MCP, plugin, Skill, model, application and client-installation services. desktop.py owns native pickers, browser-files.mjs browser file handles, and file-picker.mjs workbench path selection. Writes preserve unshown fields. Import, model discovery, connection verification and business completion are reported separately.

Desktop Agent settings separate **Overview and canvas**, **Identity and responsibilities**, **Tools and run settings** and **Communication and coordination**. Overview shows readiness, active versions and candidates. Communication forms edit partners and manager enablement, model binding and instructions. Settings omit identifier/revision/status footnotes. Check/delete icons share an action group, with saved-configuration checks in a dialog. Checks and active model-connection probes remain independent.

The whole node preview opens the full-screen workbench by click or keyboard. It provides a node library, canvas, property/state panels, subgraph breadcrumbs and expandable trials. Node positions are saved in the declaration; viewport movement does not dirty it. Save/leave states support saving, discarding or continuing edits, and SSE never overwrites local edits.

Candidate drafts are Agent-scoped and support create/copy/rename/delete. Selection changes only preview; confirmed version switching calls the shared publish and bind operations. If publication succeeds but binding fails, the old active version remains and the UI reports the failure. Draft deletion preserves published history, bindings and Runs. Deletion/switching require confirmation. Shared legacy architectures are edited through copies. Switching is allowed by default for subsequent accepted work; unresolved historical execution/usage does not disable it, and original resumptions retain their graph. Other unsaved fields remain.

Settings read cached topology and load full declarations only for edit/copy/rename. Thirteen native Agent node types, state/reducers, mappings, branches, loops, pure-computation parallelism, subgraphs and interrupts retain LangGraph semantics. Registered code graphs are read-only; the browser never executes uploaded Python strings. Trials use dedicated sessions/instances, original grants/budgets and original node receipts; interrupts continue the same Run.

The workbench has an independent application route with refresh/back support, short transitions and reduced-motion preferences. It adds no polling or model formatting repair. Node schemas are fetched by type and reused during editing. Unshown advanced configuration remains intact.

Recent tasks and attention headings have arrow actions opening compact paginated tables, defaulting to all current-project sessions including archived ones, with a current-session option. Attention is queried separately and includes unresolved usage on completed tasks. Cross-page checkboxes support batch acknowledgement through durable handling_state, removing items/counts without changing original execution/receipts. New state changes can create attention again. SSE refreshes these views without polling.

Workflow editing shares the canvas shell (`canvas-shell.mjs`) with the Agent architecture editor for zoom, fit, neighbor-only focus, subtitle and minimap navigation, keeping the canvas and actions on one screen with separate scrolling for long settings/catalogs. Canvas resize refits nodes; same-version refresh preserves the view, and view changes never mark configuration unsaved.

Workbench navigation, tabs, forms and dialogs retain their roles. MCP discovery uses shared operations to read local Codex TOML, import selected registrations and softly remove services. Discovery/history use returned cursors without exposing secrets. Saved import and connection discovery remain distinct.

Project menus allow rename and exact-name-confirmed permanent deletion, without a project trash bin. Archived sessions leave active selectors, open-page lists and quick search; selection moves to the next active session or empty state. Trash has separate paginated views for sessions and Agents with restore and permanent deletion. Session actions require no name entry. Instance deletion skips Trash. The workbench uses theme-aware rounded scrollbars and preserves system forced colors. Project-deletion SSE ends the original stream; recreating an ID never treats an old deletion as new. Attachments and RunSpec.artifact_ids retain explicit assignment.

Instance history pages at most 100 visible messages; folded execution activity does not consume that count. Long saved text is fetched into its original message, while activity receipts expand on demand. SSE updates the current Run. Entering a conversation or receiving new messages scrolls to latest; loading older history or unchanged updates preserves reading position, drafts and expanded activity. IME composition Enter never sends. Group chat reads at most 250 complete older messages per request. Dropdown/fold controls use consistent line arrows.

An Agent without instances opens an empty conversation and creates a stable instance on first send. A sole instance opens directly; multiple instances require selection. Task dialogs combine status, time and usage with a link to the original conversation. Settings use a gear; navigation keeps readable names and icon actions have accessible names/tooltips.

Group chat has a taller natural-language composer with its rounded outer border/focus feedback. Only inner typing edges use a soft gradient, without textarea focus outlines. Select or type @ to address an Agent/instance or an online external member (offline or exited external members appear disabled in the picker). Before sending, a delivery preview strip summarizes which local recipients can start runs under their budgets and which external conversations may wake. Directed sends switch between **Request work** (default) and **Notify only** segmented controls. Idle recipients accept Runs, busy recipients receive existing context and untargeted broadcasts start no models. Receipts expose delivery, read and work-acceptance issues. Communication has no assignment toggle. New manager configuration follows the Agent model with editable instructions, or can be unbound for an independent model. Collaborative sessions can explicitly add configured manager instances. Browser-user messages appear on the right with server-recorded source.kind=user; controller/platform messages appear left. Controller names never establish user identity. Unproven historical provenance stays left. messages.list deliveries identify recipients and issues expose ambiguity requiring an exact target.

Direct-mode recipient choices contain only ordinary instances, labeled Agent name + instance name. Collaborative mode also offers Agent addresses, which target only that Agent's manager; managers do not appear again as instance choices. The mode itself requires no manager. Creating the first manager requires two ordinary business instances of the same Agent/session and no existing manager; the manager role option is disabled when ineligible. Unfinished manager work prevents switching to direct mode.

Task metadata separates local accounting, provider reports, estimates, in-flight reservations and unresolved usage. Unknown reports stay unknown; send attempts, response receipt, complete generation and failure remain distinct. Shared diagnostics expose original cause, send facts, integrity and attempt-specific receipts. History folding changes only presentation. Unfinished generation, truncated capture and the 1 MB artifact preview limit are separate facts.

Primary navigation groups **Home**, **Agents** and **Deliverables**, with **Build** expanding **Agent settings**, **Workflows**, **API Box**, **Plugins** and **Applications**. Unread badges sit beside conversation Agents, Agent cards and the **Group chat** tab; status follows the Agent name, while **Needs attention** tracks pending items separately. Read cursors advance only when a visible conversation/group chat reaches latest, preserving server positions after refresh. Manager avatars open that Agent's instance selection; instance avatars open their conversation. Selection dialogs use server cursors for further pages.

Model streams accumulate by action/attempt and sequence. Reconnecting model/progress streams show reconnecting state. Progress connections retry at most five times from the original event cursor and reread runs.response. Reread pages pin content version; same-generation updates are buffered and old connections/attempts cannot overwrite newer text. Completed Markdown blocks keep their DOM; only the active tail is redrawn.

Task details show the goal, execution status, result and published files. Provider-reported input and output tokens appear when available. Tasks that need a reply, review or recovery show the corresponding action. In **Resume task**, select **Use current model settings** to apply a model configuration change. The graph step limit is under **Advanced options**.

Plugins has installed, MCP and Skills tabs. Select a model or plugin name to open its details. Secondary actions appear in row menus. **Tools and run settings** lists plugins before MCP servers and Skills. In a conversation, the ring beside the model selector below the message box shows the last model input as a share of the full context window. Open it to see token counts and whether the reading is estimated. An unknown window size has no percentage. Selecting a model changes the next task’s model. The Agent default is configured separately. Narrow screens allow horizontal settings navigation and collapsible canvas libraries and properties.

The MCP page's client-plugin dialog installs Codex or Antigravity directly through POST /api/ui/clients/install, reusing the CLI installer and binding the current Host. Ordinary installation needs one click. Existing differing files require confirmation for backed-up replacement; occupied profiles return an actionable error. Progress disables repeated submission, success shows a check and a reload notification, and failures remain retryable. The dialog shows no commands or copy buttons. CLI installation and upstream business-MCP import/discovery/testing remain available.

The collaborative recipient group is labeled manager and contains only existing, configured managers of enabled Agents in this session. Both modes list only available ordinary business instances; disabled/removed Agents, removed instances, probes and other-session instances are excluded. Busy recipients remain available for incremental messages. The all-instances choice expands only to these available ordinary instances.

## Language and appearance

The top bar provides independent Chinese/English and light/dark controls. Preferences are stored in the current browser, with Chinese and light as the initial defaults. They apply to interface labels, accessibility text and display formatting; user-entered names, messages, model output, file content, code and saved configuration retain their original values. Switching language preserves active editors and drafts. Dark mode uses the same layout and semantic status colors across the workbench, dialogs and graph canvases.
