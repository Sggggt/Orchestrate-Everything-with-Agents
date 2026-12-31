CREATE TABLE metadata(key TEXT PRIMARY KEY,value TEXT NOT NULL);
CREATE TABLE projects(id TEXT PRIMARY KEY,name TEXT NOT NULL,folder TEXT,archived INTEGER NOT NULL DEFAULT 0,created_at INTEGER NOT NULL,workspace_json TEXT NOT NULL DEFAULT '{}',revision INTEGER NOT NULL DEFAULT 1);
CREATE TABLE agent_definitions(id TEXT PRIMARY KEY,project_id TEXT REFERENCES projects(id),config_json TEXT NOT NULL,revision INTEGER NOT NULL,updated_at INTEGER NOT NULL);
CREATE TABLE agent_architectures(id TEXT PRIMARY KEY,project_id TEXT NOT NULL REFERENCES projects(id),name TEXT NOT NULL,representation TEXT NOT NULL CHECK(representation IN ('declarative','python')),source_json TEXT NOT NULL,draft_json TEXT NOT NULL,revision INTEGER NOT NULL,created_at INTEGER NOT NULL,updated_at INTEGER NOT NULL,preview_json TEXT NOT NULL,owner_agent_id TEXT REFERENCES agent_definitions(id),removed INTEGER NOT NULL DEFAULT 0 CHECK(removed IN (0,1)));
CREATE INDEX agent_architectures_project ON agent_architectures(project_id);
CREATE INDEX agent_architectures_owner ON agent_architectures(project_id,owner_agent_id,removed);
CREATE TABLE architecture_versions(architecture_id TEXT NOT NULL REFERENCES agent_architectures(id),version INTEGER NOT NULL,draft_revision INTEGER NOT NULL,definition_json TEXT NOT NULL,dependencies_json TEXT NOT NULL,preview_json TEXT NOT NULL,sha256 TEXT NOT NULL,created_at INTEGER NOT NULL,PRIMARY KEY(architecture_id,version),UNIQUE(architecture_id,draft_revision));
CREATE TABLE architecture_steps(run_id TEXT NOT NULL REFERENCES runs(id),scope TEXT NOT NULL,node_id TEXT NOT NULL,activation TEXT NOT NULL,state TEXT NOT NULL,output_json TEXT,error_json TEXT,created_at INTEGER NOT NULL,updated_at INTEGER NOT NULL,PRIMARY KEY(run_id,scope,node_id,activation));
CREATE TABLE sessions(id TEXT PRIMARY KEY,project_id TEXT NOT NULL REFERENCES projects(id),name TEXT NOT NULL,mode TEXT NOT NULL DEFAULT 'direct' CHECK(mode IN ('direct','collaborative')),epoch INTEGER NOT NULL DEFAULT 0,created_at INTEGER NOT NULL,archived INTEGER NOT NULL DEFAULT 0,source TEXT NOT NULL DEFAULT 'platform' CHECK(source IN ('platform','application','workflow')));
CREATE TABLE instances(id TEXT PRIMARY KEY,project_id TEXT NOT NULL REFERENCES projects(id),session_id TEXT NOT NULL REFERENCES sessions(id),agent_id TEXT NOT NULL REFERENCES agent_definitions(id),name TEXT NOT NULL,role TEXT NOT NULL CHECK(role IN ('main','manager')),config_json TEXT NOT NULL,workspace_json TEXT NOT NULL,active_run_id TEXT,created_at INTEGER NOT NULL,removed_at INTEGER);
CREATE INDEX instances_session ON instances(session_id,agent_id,created_at);
CREATE UNIQUE INDEX instances_identity ON instances(session_id,agent_id,name,role) WHERE removed_at IS NULL;
CREATE TABLE budgets(id TEXT PRIMARY KEY,project_id TEXT NOT NULL REFERENCES projects(id),session_id TEXT REFERENCES sessions(id),root_run_id TEXT,root_workflow_run_id TEXT,policy_json TEXT NOT NULL,started_at INTEGER,created_at INTEGER NOT NULL,idempotency_key TEXT,input_hash TEXT,phase TEXT NOT NULL DEFAULT 'exploring' CHECK(phase IN ('exploring','finalizing')),UNIQUE(project_id,idempotency_key),CHECK(root_run_id IS NULL OR root_workflow_run_id IS NULL));
CREATE TABLE runs(id TEXT PRIMARY KEY,instance_id TEXT NOT NULL REFERENCES instances(id),root_run_id TEXT,root_workflow_run_id TEXT,parent_run_id TEXT REFERENCES runs(id),workflow_run_id TEXT,budget_id TEXT NOT NULL REFERENCES budgets(id),state TEXT NOT NULL CHECK(state IN ('accepted','running','waiting','completed','failed','cancelled','needs_review')),input_json TEXT NOT NULL,result_json TEXT,error_json TEXT,wait_json TEXT,idempotency_key TEXT NOT NULL,input_hash TEXT NOT NULL,model_role TEXT NOT NULL CHECK(model_role IN ('main','manager')),cancel_requested_at INTEGER,stopped_at INTEGER,created_at INTEGER NOT NULL,updated_at INTEGER NOT NULL,config_json TEXT NOT NULL DEFAULT '{}',source_message_id TEXT REFERENCES messages(id),policy_json TEXT NOT NULL DEFAULT '{}',artifact_count INTEGER NOT NULL DEFAULT 0,display_json TEXT NOT NULL DEFAULT '{}',execution_version TEXT NOT NULL DEFAULT '9.0',handled_at INTEGER,UNIQUE(instance_id,idempotency_key),CHECK((root_run_id IS NOT NULL)+(root_workflow_run_id IS NOT NULL)=1));
CREATE INDEX runs_instance ON runs(instance_id,state,created_at);
CREATE INDEX runs_state ON runs(state,updated_at);
CREATE INDEX runs_parent ON runs(parent_run_id);
CREATE INDEX runs_root ON runs(root_run_id,state);
CREATE INDEX runs_root_workflow ON runs(root_workflow_run_id,state);
CREATE INDEX runs_workflow ON runs(workflow_run_id,state);
CREATE TABLE run_resumptions(id TEXT PRIMARY KEY,run_id TEXT NOT NULL REFERENCES runs(id),idempotency_key TEXT NOT NULL,input_hash TEXT NOT NULL,input_json TEXT NOT NULL,interrupt_id TEXT,applied_at INTEGER,created_at INTEGER NOT NULL,event_position INTEGER NOT NULL,source_message_id TEXT REFERENCES messages(id),failure_json TEXT,execution_limits_json TEXT NOT NULL DEFAULT '{}',UNIQUE(run_id,idempotency_key));
CREATE INDEX resumptions_pending ON run_resumptions(run_id,created_at);
CREATE TABLE tool_intents(id TEXT PRIMARY KEY,project_id TEXT NOT NULL REFERENCES projects(id),consumer_id TEXT NOT NULL,name TEXT NOT NULL,binding_json TEXT NOT NULL,idempotency_key TEXT NOT NULL,input_hash TEXT NOT NULL,input_json TEXT NOT NULL,cancel_requested_at INTEGER,created_at INTEGER NOT NULL,UNIQUE(project_id,consumer_id,idempotency_key));
CREATE TABLE actions(id TEXT PRIMARY KEY,run_id TEXT REFERENCES runs(id),operation_key TEXT NOT NULL,name TEXT NOT NULL,input_hash TEXT NOT NULL,input_json TEXT,side_effects TEXT NOT NULL CHECK(side_effects IN ('none','local','external')),state TEXT NOT NULL CHECK(state IN ('intent','dispatched','completed','failed','needs_review')),result_json TEXT,error_json TEXT,created_at INTEGER NOT NULL,updated_at INTEGER NOT NULL,intent_id TEXT UNIQUE REFERENCES tool_intents(id),UNIQUE(run_id,operation_key),CHECK((run_id IS NOT NULL)+(intent_id IS NOT NULL)=1),CHECK((run_id IS NOT NULL AND input_json IS NOT NULL) OR (intent_id IS NOT NULL AND input_json IS NULL)));
CREATE INDEX actions_pending ON actions(state,run_id);
CREATE INDEX actions_tool ON actions(name);
CREATE TABLE tool_contracts(id TEXT PRIMARY KEY,spec_json TEXT NOT NULL);
CREATE TABLE action_contracts(action_id TEXT PRIMARY KEY REFERENCES actions(id),contract_id TEXT NOT NULL REFERENCES tool_contracts(id));
CREATE TABLE action_resolutions(action_id TEXT PRIMARY KEY REFERENCES actions(id),idempotency_key TEXT NOT NULL,input_hash TEXT NOT NULL,evidence TEXT NOT NULL,outcome TEXT NOT NULL CHECK(outcome IN ('completed','not_applied')),previous_error_json TEXT,created_at INTEGER NOT NULL);
CREATE TABLE usage(id TEXT PRIMARY KEY,budget_id TEXT NOT NULL REFERENCES budgets(id),run_id TEXT NOT NULL REFERENCES runs(id),action_id TEXT,purpose TEXT NOT NULL,kind TEXT NOT NULL CHECK(kind IN ('model','tool')),state TEXT NOT NULL CHECK(state IN ('reserved','settled','needs_review')),input_tokens INTEGER NOT NULL DEFAULT 0,cached_input_tokens INTEGER,output_tokens INTEGER NOT NULL DEFAULT 0,estimated INTEGER NOT NULL DEFAULT 1,created_at INTEGER NOT NULL);
CREATE INDEX usage_budget ON usage(budget_id,state);
CREATE INDEX usage_action ON usage(action_id,created_at);
CREATE INDEX usage_run ON usage(run_id,kind);
CREATE INDEX usage_attention ON usage(run_id) WHERE state='needs_review';
CREATE TABLE usage_measurements(usage_id TEXT PRIMARY KEY REFERENCES usage(id) ON DELETE CASCADE,profile TEXT NOT NULL,raw_json TEXT,normalized_json TEXT,price_json TEXT,cost_micros INTEGER,cost_state TEXT NOT NULL,revision INTEGER NOT NULL DEFAULT 1,updated_at INTEGER NOT NULL,budget_phase TEXT);
CREATE TABLE model_failures(id TEXT PRIMARY KEY REFERENCES usage(id),action_id TEXT NOT NULL REFERENCES actions(id),input_hash TEXT NOT NULL,input_json TEXT NOT NULL,result_json TEXT,error_json TEXT,created_at INTEGER NOT NULL);
CREATE INDEX model_failures_action ON model_failures(action_id,created_at);
CREATE TABLE run_progress(run_id TEXT NOT NULL REFERENCES runs(id),fingerprint TEXT NOT NULL,source TEXT NOT NULL,created_at INTEGER NOT NULL,PRIMARY KEY(run_id,fingerprint));
CREATE TABLE run_activity(run_id TEXT PRIMARY KEY REFERENCES runs(id),stalled_model_calls INTEGER NOT NULL DEFAULT 0,blocker_json TEXT,blocker_signature TEXT,blocker_repeats INTEGER NOT NULL DEFAULT 0);
CREATE TABLE context_sources(id TEXT PRIMARY KEY,project_id TEXT NOT NULL REFERENCES projects(id),instance_id TEXT NOT NULL REFERENCES instances(id),run_id TEXT NOT NULL REFERENCES runs(id),origin TEXT NOT NULL,sha256 TEXT NOT NULL,body TEXT,action_id TEXT REFERENCES actions(id),created_at INTEGER NOT NULL,CHECK(body IS NOT NULL OR action_id IS NOT NULL));
CREATE INDEX context_sources_instance ON context_sources(instance_id,created_at);
CREATE UNIQUE INDEX context_sources_identity ON context_sources(instance_id,origin,sha256);
CREATE TABLE context_grants(source_id TEXT NOT NULL REFERENCES context_sources(id),instance_id TEXT NOT NULL REFERENCES instances(id),message_id TEXT,PRIMARY KEY(source_id,instance_id));
CREATE TABLE skill_loads(run_id TEXT NOT NULL REFERENCES runs(id),skill_id TEXT NOT NULL,path TEXT NOT NULL,source_id TEXT NOT NULL REFERENCES context_sources(id),source_path TEXT NOT NULL,PRIMARY KEY(run_id,skill_id,path,source_path));
CREATE TABLE conversation(position INTEGER PRIMARY KEY AUTOINCREMENT,id TEXT NOT NULL UNIQUE,instance_id TEXT NOT NULL REFERENCES instances(id),run_id TEXT NOT NULL REFERENCES runs(id),role TEXT NOT NULL,body_json TEXT,action_id TEXT REFERENCES actions(id),input_run_id TEXT REFERENCES runs(id),resumption_id TEXT REFERENCES run_resumptions(id),message_id TEXT REFERENCES messages(id),tool_call_id TEXT,created_at INTEGER NOT NULL,CHECK((body_json IS NOT NULL)+(action_id IS NOT NULL)+(input_run_id IS NOT NULL)+(resumption_id IS NOT NULL)+(message_id IS NOT NULL)=1));
CREATE INDEX conversation_instance ON conversation(instance_id,position);
CREATE TABLE memories(id TEXT PRIMARY KEY,instance_id TEXT NOT NULL REFERENCES instances(id),run_id TEXT NOT NULL REFERENCES runs(id),through_position INTEGER NOT NULL,source_ids_json TEXT NOT NULL,body TEXT NOT NULL,created_at INTEGER NOT NULL);
CREATE INDEX memories_instance ON memories(instance_id);
CREATE TABLE boards(id TEXT PRIMARY KEY,project_id TEXT NOT NULL REFERENCES projects(id),session_id TEXT REFERENCES sessions(id),scope TEXT NOT NULL CHECK(scope IN ('project','session','inbox')),owner_instance_id TEXT REFERENCES instances(id),name TEXT NOT NULL,created_at INTEGER NOT NULL);
CREATE INDEX boards_scope ON boards(project_id,session_id);
CREATE TABLE board_readers(board_id TEXT NOT NULL REFERENCES boards(id),instance_id TEXT NOT NULL REFERENCES instances(id),PRIMARY KEY(board_id,instance_id));
CREATE TABLE messages(position INTEGER PRIMARY KEY AUTOINCREMENT,id TEXT NOT NULL UNIQUE,project_id TEXT NOT NULL REFERENCES projects(id),session_id TEXT REFERENCES sessions(id),board_id TEXT NOT NULL REFERENCES boards(id),source_json TEXT NOT NULL,body TEXT NOT NULL,root_run_id TEXT REFERENCES runs(id),root_workflow_run_id TEXT REFERENCES workflow_runs(id),reply_to TEXT REFERENCES messages(id),topic_id TEXT,idempotency_key TEXT NOT NULL,input_hash TEXT NOT NULL,issues_json TEXT NOT NULL DEFAULT '[]',created_at INTEGER NOT NULL,UNIQUE(board_id,idempotency_key));
CREATE INDEX messages_session ON messages(session_id,position);
CREATE INDEX messages_board ON messages(board_id,position);
CREATE TABLE message_context_refs(message_id TEXT NOT NULL REFERENCES messages(id),source_id TEXT NOT NULL REFERENCES context_sources(id),PRIMARY KEY(message_id,source_id));
CREATE TABLE message_artifacts(message_id TEXT NOT NULL REFERENCES messages(id),artifact_id TEXT NOT NULL REFERENCES artifacts(id),PRIMARY KEY(message_id,artifact_id));
CREATE TABLE deliveries(message_id TEXT NOT NULL REFERENCES messages(id),instance_id TEXT NOT NULL REFERENCES instances(id),run_id TEXT REFERENCES runs(id),delivered_at INTEGER NOT NULL,read_at INTEGER,PRIMARY KEY(message_id,instance_id));
CREATE INDEX deliveries_pending ON deliveries(instance_id,read_at);
CREATE TABLE board_read_positions(consumer_id TEXT NOT NULL,board_id TEXT NOT NULL REFERENCES boards(id),position INTEGER NOT NULL,updated_at INTEGER NOT NULL,PRIMARY KEY(consumer_id,board_id));
CREATE TABLE instance_read_positions(consumer_id TEXT NOT NULL,instance_id TEXT NOT NULL REFERENCES instances(id),position INTEGER NOT NULL,updated_at INTEGER NOT NULL,PRIMARY KEY(consumer_id,instance_id));
CREATE INDEX instance_read_positions_instance ON instance_read_positions(instance_id);
CREATE TABLE artifacts(id TEXT PRIMARY KEY,project_id TEXT NOT NULL REFERENCES projects(id),instance_id TEXT REFERENCES instances(id),run_id TEXT REFERENCES runs(id),name TEXT NOT NULL,path TEXT NOT NULL,sha256 TEXT NOT NULL,bytes INTEGER NOT NULL,media_type TEXT NOT NULL,created_at INTEGER NOT NULL,session_id TEXT REFERENCES sessions(id),origin TEXT NOT NULL CHECK(origin IN ('run','upload','import')),capture_json TEXT,CHECK((origin='run' AND instance_id IS NOT NULL AND run_id IS NOT NULL AND session_id IS NOT NULL) OR (origin!='run' AND instance_id IS NULL AND run_id IS NULL)));
CREATE INDEX artifacts_run ON artifacts(run_id,created_at);
CREATE INDEX artifacts_session ON artifacts(session_id,created_at);
CREATE TABLE run_artifacts(run_id TEXT NOT NULL REFERENCES runs(id),artifact_id TEXT NOT NULL REFERENCES artifacts(id),PRIMARY KEY(run_id,artifact_id));
CREATE TABLE artifact_uploads(id TEXT PRIMARY KEY,project_id TEXT NOT NULL REFERENCES projects(id),session_id TEXT REFERENCES sessions(id),consumer_id TEXT NOT NULL,idempotency_key TEXT NOT NULL,input_hash TEXT NOT NULL,name TEXT NOT NULL,bytes INTEGER NOT NULL,sha256 TEXT NOT NULL,media_type TEXT NOT NULL,created_at INTEGER NOT NULL,UNIQUE(project_id,consumer_id,idempotency_key));
CREATE TABLE workflows(id TEXT PRIMARY KEY,project_id TEXT NOT NULL REFERENCES projects(id),name TEXT NOT NULL,revision INTEGER NOT NULL,graph_json TEXT NOT NULL,created_at INTEGER NOT NULL,updated_at INTEGER NOT NULL,description TEXT NOT NULL DEFAULT '',state TEXT NOT NULL DEFAULT 'active' CHECK(state IN ('active','archived','deleted')));
CREATE TABLE workflow_runs(id TEXT PRIMARY KEY,workflow_id TEXT NOT NULL REFERENCES workflows(id),session_id TEXT NOT NULL REFERENCES sessions(id),budget_id TEXT NOT NULL REFERENCES budgets(id),root_run_id TEXT,root_workflow_run_id TEXT,parent_workflow_run_id TEXT REFERENCES workflow_runs(id),revision INTEGER NOT NULL,graph_json TEXT NOT NULL,inputs_json TEXT NOT NULL,state TEXT NOT NULL CHECK(state IN ('accepted','running','waiting','completed','failed','cancelled','needs_review')),result_json TEXT,error_json TEXT,wait_json TEXT,idempotency_key TEXT NOT NULL,input_hash TEXT NOT NULL,cancel_requested_at INTEGER,stopped_at INTEGER,created_at INTEGER NOT NULL,updated_at INTEGER NOT NULL,execution_version TEXT NOT NULL DEFAULT '9.0',handled_at INTEGER,UNIQUE(workflow_id,idempotency_key),CHECK((root_run_id IS NOT NULL)+(root_workflow_run_id IS NOT NULL)=1));
CREATE INDEX workflow_runs_parent ON workflow_runs(parent_workflow_run_id,state);
CREATE INDEX workflow_runs_state ON workflow_runs(state,updated_at);
CREATE INDEX workflow_runs_live ON workflow_runs(workflow_id,state) WHERE state IN ('accepted','running','waiting','needs_review');
CREATE TABLE workflow_steps(id TEXT PRIMARY KEY,workflow_run_id TEXT NOT NULL REFERENCES workflow_runs(id),node_id TEXT NOT NULL,operation_key TEXT NOT NULL,input_hash TEXT NOT NULL,checkpoint_id TEXT NOT NULL,native_step INTEGER NOT NULL,state TEXT NOT NULL,ref_json TEXT,error_json TEXT,outcome_hash TEXT,repair_request_id TEXT REFERENCES workflow_resumptions(id),created_at INTEGER NOT NULL,updated_at INTEGER NOT NULL,UNIQUE(workflow_run_id,node_id,operation_key));
CREATE TABLE workflow_step_failures(step_id TEXT NOT NULL REFERENCES workflow_steps(id),outcome_hash TEXT NOT NULL,state TEXT NOT NULL,ref_json TEXT,error_json TEXT,created_at INTEGER NOT NULL,PRIMARY KEY(step_id,outcome_hash));
CREATE TABLE workflow_nodes(workflow_run_id TEXT NOT NULL REFERENCES workflow_runs(id),node_id TEXT NOT NULL,state TEXT NOT NULL,head_step_id TEXT REFERENCES workflow_steps(id),error_json TEXT,updated_at INTEGER NOT NULL,PRIMARY KEY(workflow_run_id,node_id));
CREATE TABLE workflow_map_members(step_id TEXT NOT NULL REFERENCES workflow_steps(id),ordinal INTEGER NOT NULL,instance_id TEXT REFERENCES instances(id),run_id TEXT REFERENCES runs(id),error_json TEXT,PRIMARY KEY(step_id,ordinal));
CREATE TABLE workflow_resumptions(id TEXT PRIMARY KEY,workflow_run_id TEXT NOT NULL REFERENCES workflow_runs(id),idempotency_key TEXT NOT NULL,interrupt_id TEXT,input_json TEXT NOT NULL,input_hash TEXT NOT NULL,created_at INTEGER NOT NULL,checkpoint_id TEXT,repair_steps_json TEXT NOT NULL DEFAULT '[]',applied_at INTEGER,execution_limits_json TEXT NOT NULL DEFAULT '{}',failure_json TEXT,UNIQUE(workflow_run_id,idempotency_key));
CREATE TABLE events(position INTEGER PRIMARY KEY AUTOINCREMENT,kind TEXT NOT NULL,project_id TEXT,session_id TEXT,instance_id TEXT,run_id TEXT,data_json TEXT NOT NULL,created_at INTEGER NOT NULL,source TEXT NOT NULL DEFAULT 'platform' CHECK(source IN ('platform','application','workflow')));
CREATE INDEX events_session ON events(session_id,position);
CREATE INDEX events_project ON events(project_id,position);
CREATE INDEX events_run ON events(run_id,kind,position);
CREATE TABLE result_refs(id TEXT PRIMARY KEY,consumer_id TEXT NOT NULL,project_id TEXT REFERENCES projects(id),operation TEXT NOT NULL,params_json TEXT NOT NULL,version_json TEXT NOT NULL,overlay_json TEXT NOT NULL,created_at INTEGER NOT NULL);
CREATE TABLE result_snapshots(id TEXT PRIMARY KEY,project_id TEXT NOT NULL REFERENCES projects(id),consumer_id TEXT NOT NULL,sha256 TEXT NOT NULL,payload_json TEXT NOT NULL,characters INTEGER NOT NULL,created_at INTEGER NOT NULL);
CREATE INDEX result_snapshots_project ON result_snapshots(project_id);
CREATE TABLE mcp_servers(id TEXT PRIMARY KEY,config_json TEXT NOT NULL,revision INTEGER NOT NULL,updated_at INTEGER NOT NULL);
CREATE TABLE mcp_catalogs(server_id TEXT NOT NULL REFERENCES mcp_servers(id),revision INTEGER NOT NULL,tools_json TEXT NOT NULL,created_at INTEGER NOT NULL,PRIMARY KEY(server_id,revision));
CREATE TABLE run_mcp_bindings(run_id TEXT NOT NULL REFERENCES runs(id),server_id TEXT NOT NULL REFERENCES mcp_servers(id),revision INTEGER NOT NULL,PRIMARY KEY(run_id,server_id));
CREATE TABLE skills(id TEXT PRIMARY KEY,project_id TEXT REFERENCES projects(id),config_json TEXT NOT NULL,revision INTEGER NOT NULL,removed INTEGER NOT NULL DEFAULT 0,updated_at INTEGER NOT NULL);
CREATE TABLE skill_bodies(sha256 TEXT PRIMARY KEY,body TEXT NOT NULL);
CREATE TABLE skill_versions(skill_id TEXT NOT NULL REFERENCES skills(id),revision INTEGER NOT NULL,path TEXT NOT NULL,sha256 TEXT NOT NULL REFERENCES skill_bodies(sha256),name TEXT NOT NULL,description TEXT NOT NULL,created_at INTEGER NOT NULL,PRIMARY KEY(skill_id,revision));
CREATE TABLE imported_migrations(id TEXT PRIMARY KEY,source_sha256 TEXT NOT NULL,source_version INTEGER NOT NULL,created_at INTEGER NOT NULL,report_json TEXT NOT NULL);
CREATE TABLE imported_tables(migration_id TEXT NOT NULL REFERENCES imported_migrations(id),name TEXT NOT NULL,ddl TEXT NOT NULL,row_count INTEGER NOT NULL,sha256 TEXT NOT NULL,PRIMARY KEY(migration_id,name));
CREATE TABLE imported_history(position INTEGER PRIMARY KEY AUTOINCREMENT,migration_id TEXT NOT NULL REFERENCES imported_migrations(id),table_name TEXT NOT NULL,row_key TEXT NOT NULL,row_json TEXT NOT NULL,sha256 TEXT NOT NULL,project_id TEXT,session_id TEXT,instance_id TEXT,review_state TEXT NOT NULL CHECK(review_state IN ('history','needs_review')),created_at INTEGER NOT NULL,UNIQUE(migration_id,table_name,row_key));
CREATE INDEX imported_history_scope ON imported_history(project_id,table_name,position);
CREATE INDEX imported_history_session ON imported_history(session_id,instance_id,position);
CREATE TABLE imported_transcript(history_position INTEGER PRIMARY KEY REFERENCES imported_history(position),session_id TEXT NOT NULL,instance_id TEXT,source_position INTEGER NOT NULL,role TEXT NOT NULL,created_at INTEGER NOT NULL,read_at INTEGER);
CREATE INDEX imported_transcript_instance ON imported_transcript(instance_id,source_position);
CREATE TABLE imported_links(migration_id TEXT NOT NULL REFERENCES imported_migrations(id),table_name TEXT NOT NULL,source_id TEXT NOT NULL,target_type TEXT NOT NULL,target_id TEXT NOT NULL,PRIMARY KEY(migration_id,table_name,source_id,target_type));
CREATE TABLE imported_files(migration_id TEXT NOT NULL REFERENCES imported_migrations(id),relative_path TEXT NOT NULL,sha256 TEXT NOT NULL,bytes INTEGER NOT NULL,PRIMARY KEY(migration_id,relative_path));
CREATE TABLE run_tool_state(run_id TEXT NOT NULL REFERENCES runs(id),name TEXT NOT NULL,contract_id TEXT REFERENCES tool_contracts(id),loaded INTEGER NOT NULL,pinned INTEGER NOT NULL DEFAULT 0,loaded_step INTEGER NOT NULL,last_used_step INTEGER,revision INTEGER NOT NULL DEFAULT 1,PRIMARY KEY(run_id,name));

-- Application ownership (OAP 1.0).
CREATE INDEX events_source_project ON events(source,project_id,position);
CREATE TABLE applications(id TEXT PRIMARY KEY,name TEXT NOT NULL,token_hash TEXT NOT NULL,enabled INTEGER NOT NULL DEFAULT 1,removed INTEGER NOT NULL DEFAULT 0,revision INTEGER NOT NULL DEFAULT 1,credential_revision INTEGER NOT NULL DEFAULT 1,revoked_at INTEGER,created_at INTEGER NOT NULL);
CREATE TABLE application_bindings(id TEXT PRIMARY KEY,app_id TEXT NOT NULL REFERENCES applications(id),project_id TEXT NOT NULL REFERENCES projects(id),agent_id TEXT NOT NULL REFERENCES agent_definitions(id),grant_json TEXT NOT NULL,enabled INTEGER NOT NULL DEFAULT 1,revision INTEGER NOT NULL DEFAULT 1,created_at INTEGER NOT NULL,UNIQUE(id,app_id));
CREATE INDEX application_bindings_application ON application_bindings(app_id,enabled);
CREATE INDEX application_bindings_project ON application_bindings(project_id,agent_id);
CREATE TABLE application_conversations(id TEXT PRIMARY KEY,app_id TEXT NOT NULL REFERENCES applications(id),binding_id TEXT NOT NULL,session_id TEXT NOT NULL UNIQUE REFERENCES sessions(id),instance_id TEXT UNIQUE REFERENCES instances(id),name TEXT NOT NULL,closed_at INTEGER,created_at INTEGER NOT NULL,FOREIGN KEY(binding_id,app_id) REFERENCES application_bindings(id,app_id));
CREATE INDEX application_conversations_application ON application_conversations(app_id,created_at);
CREATE TABLE application_requests(app_id TEXT NOT NULL REFERENCES applications(id),operation TEXT NOT NULL,target TEXT NOT NULL,idempotency_key TEXT NOT NULL,input_hash TEXT NOT NULL,result_json TEXT NOT NULL,created_at INTEGER NOT NULL,PRIMARY KEY(app_id,operation,target,idempotency_key));
CREATE INDEX sessions_source ON sessions(project_id,source);

CREATE TABLE model_profiles(id TEXT PRIMARY KEY,name TEXT NOT NULL,revision INTEGER NOT NULL,enabled INTEGER NOT NULL DEFAULT 1,removed INTEGER NOT NULL DEFAULT 0,updated_at INTEGER NOT NULL);
CREATE UNIQUE INDEX model_profile_names ON model_profiles(name) WHERE removed=0;
CREATE TABLE model_profile_versions(profile_id TEXT NOT NULL REFERENCES model_profiles(id),revision INTEGER NOT NULL,config_json TEXT NOT NULL,created_at INTEGER NOT NULL,PRIMARY KEY(profile_id,revision));
ALTER TABLE instances ADD COLUMN model_ref TEXT REFERENCES model_profiles(id);
ALTER TABLE instances ADD COLUMN model_revision INTEGER NOT NULL DEFAULT 0;
CREATE TABLE plugins(id TEXT PRIMARY KEY,name TEXT NOT NULL,version TEXT NOT NULL,revision INTEGER NOT NULL,enabled INTEGER NOT NULL DEFAULT 1,removed INTEGER NOT NULL DEFAULT 0,official INTEGER NOT NULL DEFAULT 0,source TEXT NOT NULL,manifest_json TEXT NOT NULL,package_path TEXT,updated_at INTEGER NOT NULL);
CREATE TABLE plugin_versions(plugin_id TEXT NOT NULL REFERENCES plugins(id),revision INTEGER NOT NULL,manifest_json TEXT NOT NULL,package_path TEXT,PRIMARY KEY(plugin_id,revision));
CREATE TABLE plugin_components(plugin_id TEXT NOT NULL REFERENCES plugins(id),component_id TEXT NOT NULL,kind TEXT NOT NULL,target_id TEXT NOT NULL,ownership TEXT NOT NULL CHECK(ownership IN ('reference','owned')),PRIMARY KEY(plugin_id,component_id));
CREATE TABLE plugin_intents(project_id TEXT NOT NULL,consumer_id TEXT NOT NULL,idempotency_key TEXT NOT NULL,input_hash TEXT NOT NULL,result_json TEXT NOT NULL,created_at INTEGER NOT NULL,PRIMARY KEY(project_id,consumer_id,idempotency_key));
CREATE TABLE agent_creations(run_id TEXT NOT NULL REFERENCES runs(id),operation_key TEXT NOT NULL,input_hash TEXT NOT NULL,agent_id TEXT NOT NULL REFERENCES agent_definitions(id),created_at INTEGER NOT NULL,PRIMARY KEY(run_id,operation_key));
ALTER TABLE messages ADD COLUMN notify_only INTEGER NOT NULL DEFAULT 1 CHECK(notify_only IN (0,1));

ALTER TABLE instances ADD COLUMN purpose TEXT NOT NULL DEFAULT 'work' CHECK(purpose IN ('work','model_probe','workflow'));
DROP INDEX instances_identity;
CREATE UNIQUE INDEX instances_identity ON instances(session_id,agent_id,name,role,purpose) WHERE removed_at IS NULL;
CREATE UNIQUE INDEX instances_manager ON instances(session_id,agent_id) WHERE role='manager' AND purpose='work' AND removed_at IS NULL;
ALTER TABLE imported_history ADD COLUMN source TEXT NOT NULL DEFAULT 'platform' CHECK(source IN ('platform','application','workflow'));

-- Engine-owned workflow instances and accepted node context.
ALTER TABLE instances ADD COLUMN workflow_run_id TEXT REFERENCES workflow_runs(id);
ALTER TABLE instances ADD COLUMN workflow_node_id TEXT;
ALTER TABLE instances ADD COLUMN workflow_item_key TEXT;
ALTER TABLE instances ADD COLUMN parent_instance_id TEXT REFERENCES instances(id);
ALTER TABLE instances ADD COLUMN node_owner_id TEXT REFERENCES instances(id);
CREATE INDEX instances_workflow ON instances(workflow_run_id,workflow_node_id);
CREATE INDEX instances_node_owner ON instances(node_owner_id);
ALTER TABLE runs ADD COLUMN workflow_context_json TEXT NOT NULL DEFAULT '{}';
CREATE TABLE workflow_handoffs(node_owner_id TEXT NOT NULL REFERENCES instances(id),source_run_id TEXT NOT NULL REFERENCES runs(id),PRIMARY KEY(node_owner_id,source_run_id));

ALTER TABLE instances ADD COLUMN human_participated INTEGER NOT NULL DEFAULT 0;
ALTER TABLE workflow_runs ADD COLUMN human_participated INTEGER NOT NULL DEFAULT 0;
ALTER TABLE workflow_runs ADD COLUMN controller_json TEXT NOT NULL DEFAULT '{}';
CREATE TABLE input_requests(id TEXT PRIMARY KEY,project_id TEXT NOT NULL REFERENCES projects(id),session_id TEXT NOT NULL REFERENCES sessions(id),instance_id TEXT REFERENCES instances(id),run_id TEXT REFERENCES runs(id),workflow_run_id TEXT REFERENCES workflow_runs(id),node_id TEXT,step_id TEXT REFERENCES workflow_steps(id),owner_key TEXT NOT NULL UNIQUE,mode TEXT NOT NULL CHECK(mode IN ('human','agent')),prompt TEXT NOT NULL,recipient_instance_id TEXT REFERENCES instances(id),recipient_consumer_id TEXT,request_message_id TEXT REFERENCES messages(id),handoff_json TEXT NOT NULL DEFAULT '[]',input_hash TEXT NOT NULL,state TEXT NOT NULL DEFAULT 'pending' CHECK(state IN ('pending','answered','cancelled')),reply_json TEXT,reply_key TEXT,reply_message_id TEXT REFERENCES messages(id),responder_json TEXT,applied_at INTEGER,created_at INTEGER NOT NULL,updated_at INTEGER NOT NULL,CHECK(run_id IS NOT NULL OR workflow_run_id IS NOT NULL));
CREATE INDEX input_requests_pending ON input_requests(project_id,state,mode);
CREATE INDEX input_requests_instance ON input_requests(instance_id,state);
CREATE INDEX input_requests_run ON input_requests(run_id,state);
CREATE INDEX input_requests_workflow ON input_requests(workflow_run_id,state);
CREATE INDEX input_requests_reply ON input_requests(reply_message_id);
CREATE INDEX input_requests_ready ON input_requests(id) WHERE state='answered' AND applied_at IS NULL;
CREATE TABLE input_request_reads(consumer_id TEXT NOT NULL,request_id TEXT NOT NULL REFERENCES input_requests(id),read_at INTEGER NOT NULL,PRIMARY KEY(consumer_id,request_id));
CREATE INDEX input_request_reads_request ON input_request_reads(request_id);
ALTER TABLE run_resumptions ADD COLUMN input_request_id TEXT REFERENCES input_requests(id) ON DELETE SET NULL;
CREATE INDEX resumptions_input_request ON run_resumptions(input_request_id);
ALTER TABLE runs ADD COLUMN input_source_json TEXT NOT NULL DEFAULT '{}';
ALTER TABLE runs ADD COLUMN origin_peer_id TEXT;

CREATE TABLE external_accounts(registration_no INTEGER PRIMARY KEY AUTOINCREMENT,product_key TEXT NOT NULL,product TEXT NOT NULL,name TEXT NOT NULL,created_at INTEGER NOT NULL);
CREATE INDEX external_accounts_product ON external_accounts(product_key,registration_no);
CREATE TABLE external_account_logins(registration_no INTEGER PRIMARY KEY REFERENCES external_accounts(registration_no),consumer_id TEXT NOT NULL UNIQUE,connection_id TEXT NOT NULL,logged_in_at INTEGER NOT NULL);
CREATE INDEX external_logins_connection ON external_account_logins(connection_id);
CREATE TABLE external_account_aliases(consumer_id TEXT PRIMARY KEY,registration_no INTEGER NOT NULL REFERENCES external_accounts(registration_no));
CREATE TABLE external_account_intents(consumer_id TEXT NOT NULL,idempotency_key TEXT NOT NULL,input_hash TEXT NOT NULL,registration_no INTEGER NOT NULL REFERENCES external_accounts(registration_no),PRIMARY KEY(consumer_id,idempotency_key));
CREATE TABLE external_members(position INTEGER PRIMARY KEY AUTOINCREMENT,id TEXT NOT NULL UNIQUE,project_id TEXT NOT NULL REFERENCES projects(id),session_id TEXT NOT NULL REFERENCES sessions(id),consumer_id TEXT NOT NULL,name TEXT NOT NULL,joined_at INTEGER NOT NULL,left_at INTEGER,read_position INTEGER NOT NULL DEFAULT 0,registration_no INTEGER REFERENCES external_accounts(registration_no),is_alias INTEGER NOT NULL DEFAULT 0 CHECK(is_alias IN (0,1)),UNIQUE(session_id,consumer_id));
CREATE INDEX external_members_session ON external_members(session_id,left_at,position);
CREATE TABLE participant_deliveries(message_id TEXT NOT NULL REFERENCES messages(id),member_id TEXT NOT NULL,kind TEXT NOT NULL CHECK(kind IN ('external','user','remote_user','remote_agent','remote_provider')),name TEXT NOT NULL,delivered_at INTEGER NOT NULL,read_at INTEGER,status TEXT CHECK(status IN ('delivered','queued_offline')),PRIMARY KEY(message_id,member_id));
CREATE INDEX participant_deliveries_member ON participant_deliveries(member_id,message_id);

CREATE UNIQUE INDEX external_members_account ON external_members(session_id,registration_no) WHERE is_alias=0;
ALTER TABLE input_requests ADD COLUMN recipient_registration_no INTEGER REFERENCES external_accounts(registration_no);

CREATE TABLE workspace_file_events(position INTEGER PRIMARY KEY AUTOINCREMENT,id TEXT NOT NULL UNIQUE,project_id TEXT NOT NULL REFERENCES projects(id),scope_key TEXT NOT NULL,path_key TEXT NOT NULL,path TEXT NOT NULL,instance_id TEXT REFERENCES instances(id),run_id TEXT REFERENCES runs(id),action_id TEXT REFERENCES actions(id),kind TEXT NOT NULL,source TEXT NOT NULL,before_json TEXT NOT NULL,after_json TEXT NOT NULL,before_ref TEXT,after_ref TEXT,detail_json TEXT NOT NULL DEFAULT '{}',created_at INTEGER NOT NULL);
CREATE INDEX workspace_events_path ON workspace_file_events(scope_key,path_key,position);
CREATE INDEX workspace_events_owner ON workspace_file_events(project_id,instance_id,position);
CREATE TABLE workspace_file_reads(instance_id TEXT NOT NULL REFERENCES instances(id),path_key TEXT NOT NULL,project_id TEXT NOT NULL REFERENCES projects(id),scope_key TEXT NOT NULL,path TEXT NOT NULL,run_id TEXT NOT NULL REFERENCES runs(id),action_id TEXT REFERENCES actions(id),baseline_json TEXT NOT NULL,current_json TEXT NOT NULL,base_ref TEXT,event_id TEXT REFERENCES workspace_file_events(id),active INTEGER NOT NULL DEFAULT 1,PRIMARY KEY(instance_id,path_key));
CREATE INDEX workspace_reads_path ON workspace_file_reads(scope_key,path_key);
CREATE TABLE workspace_file_drafts(id TEXT PRIMARY KEY,project_id TEXT NOT NULL REFERENCES projects(id),instance_id TEXT NOT NULL REFERENCES instances(id),scope_key TEXT NOT NULL,path_key TEXT NOT NULL,path TEXT NOT NULL,base_json TEXT NOT NULL,base_ref TEXT,edit_ref TEXT,status TEXT NOT NULL CHECK(status IN ('ready','conflicted','committed','discarded')),open_action_id TEXT REFERENCES actions(id),commit_action_id TEXT REFERENCES actions(id),created_at INTEGER NOT NULL,updated_at INTEGER NOT NULL);
CREATE INDEX workspace_drafts_owner ON workspace_file_drafts(instance_id,status,updated_at);
CREATE INDEX workspace_reads_active ON workspace_file_reads(instance_id,active);
CREATE INDEX workspace_reads_events ON workspace_file_reads(instance_id,event_id) WHERE event_id IS NOT NULL;
CREATE INDEX workspace_reads_base_ref ON workspace_file_reads(base_ref);
CREATE INDEX workspace_events_before_ref ON workspace_file_events(before_ref);
CREATE INDEX workspace_events_after_ref ON workspace_file_events(after_ref);
CREATE INDEX workspace_drafts_base_ref ON workspace_file_drafts(base_ref);
CREATE INDEX workspace_drafts_edit_ref ON workspace_file_drafts(edit_ref);
CREATE INDEX conversation_action_position ON conversation(action_id,position);
ALTER TABLE external_accounts ADD COLUMN deleted_at INTEGER;
ALTER TABLE external_accounts ADD COLUMN created_project TEXT REFERENCES projects(id) ON DELETE SET NULL;
CREATE INDEX external_member_accounts ON external_members(registration_no,session_id) WHERE is_alias=0;
CREATE TABLE provider_conversations(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    provider TEXT NOT NULL, folder TEXT NOT NULL, thread_id TEXT NOT NULL,
    registration_no INTEGER REFERENCES external_accounts(registration_no),
    managed INTEGER NOT NULL, updated_at INTEGER NOT NULL,
    UNIQUE(session_id,provider,folder,thread_id));
CREATE INDEX provider_conversation_origin ON provider_conversations(provider,thread_id);
CREATE TABLE provider_messages(
    position INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id INTEGER NOT NULL REFERENCES provider_conversations(id) ON DELETE CASCADE,
    item_json TEXT NOT NULL);
CREATE INDEX provider_messages_page ON provider_messages(conversation_id,position);

ALTER TABLE projects ADD COLUMN visibility TEXT NOT NULL DEFAULT 'private'
  CHECK (visibility IN ('private', 'shared'));
ALTER TABLE projects ADD COLUMN share_scope TEXT NOT NULL DEFAULT 'all_peers'
  CHECK (share_scope IN ('all_peers', 'selected_peers', 'exclude_peers'));
ALTER TABLE projects ADD COLUMN approval_required INTEGER NOT NULL DEFAULT 1
  CHECK (approval_required IN (0, 1));

CREATE TABLE project_peer_rules (
  project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  peer_id TEXT NOT NULL REFERENCES peers(peer_id) ON DELETE CASCADE,
  rule TEXT NOT NULL CHECK (rule IN ('allow', 'deny')),
  created_at INTEGER NOT NULL,
  PRIMARY KEY (project_id, peer_id)
);

CREATE TABLE peer_settings (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL
);

CREATE TABLE peers (
  peer_id TEXT PRIMARY KEY,
  kind TEXT NOT NULL CHECK (kind IN ('desktop', 'mobile')),
  role TEXT NOT NULL DEFAULT 'peer' CHECK (role IN ('owner', 'peer')),
  display_name TEXT NOT NULL,
  relay_mode TEXT NOT NULL DEFAULT 'default' CHECK (relay_mode IN ('default', 'custom', 'disabled')),
  relay_urls_json TEXT NOT NULL DEFAULT '[]',
  inbound_token_digest BLOB,
  last_ticket_json TEXT,
  allowed_projects_json TEXT,
  remember INTEGER NOT NULL DEFAULT 1 CHECK (remember IN (0, 1)),
  state TEXT NOT NULL CHECK (state IN ('active', 'paused', 'revoked', 'blocked')),
  last_seq INTEGER NOT NULL DEFAULT 0,
  last_seen_at INTEGER,
  created_at INTEGER NOT NULL,
  CHECK (kind = 'mobile' OR role = 'peer'),
  CHECK (role = 'owner' OR allowed_projects_json IS NULL),
  CHECK (state IN ('blocked', 'revoked') OR inbound_token_digest IS NOT NULL)
);

CREATE TABLE peer_receipts (
  peer_id TEXT NOT NULL REFERENCES peers(peer_id) ON DELETE CASCADE,
  op TEXT NOT NULL,
  key TEXT NOT NULL,
  request_hash TEXT NOT NULL,
  status TEXT NOT NULL,
  result_json TEXT,
  created_at INTEGER NOT NULL,
  project_id TEXT REFERENCES projects(id) ON DELETE CASCADE,
  PRIMARY KEY (peer_id, op, key)
);

CREATE TABLE hosted_agent_bindings (
  peer_id TEXT NOT NULL REFERENCES peers(peer_id) ON DELETE CASCADE,
  project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  agent_id TEXT NOT NULL,
  workspace_policy_json TEXT NOT NULL,
  revision INTEGER NOT NULL DEFAULT 1,
  agent_name TEXT NOT NULL DEFAULT '',
  PRIMARY KEY (peer_id, project_id, agent_id)
);

CREATE TABLE inbox_items (
  id TEXT PRIMARY KEY,
  peer_id TEXT NOT NULL,
  source_kind TEXT NOT NULL CHECK (source_kind IN ('desktop', 'mobile')),
  kind TEXT NOT NULL CHECK (kind IN ('approval', 'message', 'notice')),
  project_id TEXT REFERENCES projects(id) ON DELETE SET NULL,
  title TEXT NOT NULL,
  summary TEXT NOT NULL,
  operation TEXT,
  payload_json TEXT,
  status TEXT NOT NULL CHECK (status IN ('unread', 'read', 'pending', 'approved', 'rejected', 'cancelled', 'conflict')),
  idempotency_key TEXT,
  created_at INTEGER NOT NULL,
  updated_at INTEGER NOT NULL,
  resolved_at INTEGER
);
CREATE INDEX idx_inbox_status ON inbox_items(status, created_at DESC);
CREATE UNIQUE INDEX idx_inbox_peer_idem ON inbox_items(peer_id, operation, idempotency_key) WHERE idempotency_key IS NOT NULL;

CREATE TABLE remote_workspace_approvals (
  id TEXT PRIMARY KEY,
  peer_id TEXT NOT NULL REFERENCES peers(peer_id),
  project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  remote_run_id TEXT NOT NULL,
  remote_action_id TEXT NOT NULL,
  tool_name TEXT NOT NULL CHECK (tool_name IN ('exec_command', 'write_stdin', 'apply_patch', 'edit_file', 'publish_artifact')),
  summary TEXT NOT NULL,
  payload_json TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('pending', 'approved', 'rejected', 'cancelled', 'expired')),
  result_json TEXT,
  created_at INTEGER NOT NULL,
  resolved_at INTEGER,
  UNIQUE (peer_id, remote_run_id, remote_action_id)
);
CREATE INDEX idx_remote_ws_approvals_pending ON remote_workspace_approvals(status, created_at DESC);

CREATE TABLE remote_projects (
  remote_peer_id TEXT NOT NULL REFERENCES peers(peer_id) ON DELETE CASCADE,
  remote_project_id TEXT NOT NULL,
  name TEXT NOT NULL,
  environment_json TEXT NOT NULL DEFAULT '{}',
  synced_at INTEGER NOT NULL,
  PRIMARY KEY (remote_peer_id, remote_project_id)
);

CREATE TABLE remote_agent_bindings (
  agent_id TEXT PRIMARY KEY REFERENCES agent_definitions(id) ON DELETE CASCADE,
  remote_peer_id TEXT NOT NULL,
  remote_project_id TEXT NOT NULL,
  workspace_policy_json TEXT NOT NULL,
  wake_scope TEXT NOT NULL DEFAULT 'project_members'
    CHECK (wake_scope IN ('project_members', 'paired_peers', 'host_only')),
  excluded_peer_ids_json TEXT NOT NULL DEFAULT '[]',
  revision INTEGER NOT NULL DEFAULT 1,
  FOREIGN KEY (remote_peer_id, remote_project_id) REFERENCES remote_projects(remote_peer_id, remote_project_id) ON DELETE CASCADE
);

CREATE TABLE remote_agent_rooms (
  agent_id TEXT NOT NULL REFERENCES remote_agent_bindings(agent_id) ON DELETE CASCADE,
  session_id TEXT NOT NULL,
  board_id TEXT NOT NULL,
  member_id TEXT NOT NULL,
  instance_id TEXT REFERENCES instances(id) ON DELETE CASCADE,
  PRIMARY KEY (agent_id, session_id)
);

CREATE TABLE provider_share_policies (
  provider_id TEXT PRIMARY KEY,
  visibility TEXT NOT NULL DEFAULT 'private' CHECK (visibility IN ('private', 'shared')),
  share_scope TEXT NOT NULL DEFAULT 'all_peers'
    CHECK (share_scope IN ('all_peers', 'selected_peers', 'exclude_peers')),
  updated_at INTEGER NOT NULL
);

CREATE TABLE provider_peer_rules (
  provider_id TEXT NOT NULL REFERENCES provider_share_policies(provider_id) ON DELETE CASCADE,
  peer_id TEXT NOT NULL REFERENCES peers(peer_id) ON DELETE CASCADE,
  rule TEXT NOT NULL CHECK (rule IN ('allow', 'deny')),
  created_at INTEGER NOT NULL,
  PRIMARY KEY (provider_id, peer_id)
);

CREATE UNIQUE INDEX sessions_project_id ON sessions(project_id, id);

CREATE TABLE remote_provider_links (
  id TEXT PRIMARY KEY,
  local_project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  local_session_id TEXT NOT NULL,
  remote_peer_id TEXT NOT NULL REFERENCES peers(peer_id),
  remote_provider TEXT NOT NULL,
  remote_thread_id TEXT NOT NULL,
  remote_registration_no INTEGER,
  remote_dir_token TEXT NOT NULL,
  display_name TEXT NOT NULL,
  logo_sha256 TEXT,
  state TEXT NOT NULL CHECK (state IN ('active', 'signed_out', 'unavailable')),
  created_at INTEGER NOT NULL,
  FOREIGN KEY (local_project_id, local_session_id) REFERENCES sessions(project_id, id) ON DELETE CASCADE,
  UNIQUE (local_project_id, remote_peer_id, remote_provider, remote_thread_id),
  UNIQUE (remote_peer_id, remote_dir_token)
);

CREATE TABLE hosted_provider_projections (
  dir_token TEXT PRIMARY KEY,
  owner_peer_id TEXT NOT NULL REFERENCES peers(peer_id),
  remote_project_id TEXT NOT NULL,
  remote_session_id TEXT NOT NULL,
  remote_board_id TEXT NOT NULL,
  remote_consumer_id TEXT NOT NULL,
  provider TEXT NOT NULL,
  thread_id TEXT NOT NULL,
  managed_dir TEXT NOT NULL,
  local_project_id TEXT REFERENCES projects(id) ON DELETE CASCADE,
  state TEXT NOT NULL DEFAULT 'active' CHECK (state IN ('active','signed_out','deleting')),
  wake_scope TEXT NOT NULL DEFAULT 'project_members'
    CHECK (wake_scope IN ('project_members', 'paired_peers', 'host_only')),
  excluded_peer_ids_json TEXT NOT NULL DEFAULT '[]',
  created_at INTEGER NOT NULL
);

CREATE TABLE remote_session_members (
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  session_id TEXT NOT NULL,
  peer_id TEXT NOT NULL,
  member_kind TEXT NOT NULL CHECK (member_kind IN ('remote_user', 'remote_agent', 'remote_provider')),
  remote_ref_id TEXT NOT NULL,
  display_name TEXT NOT NULL,
  product TEXT,
  joined_at INTEGER NOT NULL,
  left_at INTEGER,
  FOREIGN KEY (project_id, session_id) REFERENCES sessions(project_id, id) ON DELETE CASCADE,
  UNIQUE (session_id, peer_id, member_kind, remote_ref_id)
);
CREATE INDEX idx_remote_members_session ON remote_session_members(session_id, left_at);

ALTER TABLE messages ADD COLUMN origin_peer_id TEXT;
ALTER TABLE messages ADD COLUMN origin_member_id TEXT;

CREATE TABLE remote_cache (
  remote_peer_id TEXT NOT NULL,
  remote_project_id TEXT NOT NULL,
  scope TEXT NOT NULL,
  page_key TEXT NOT NULL,
  data_json TEXT NOT NULL,
  synced_at INTEGER NOT NULL,
  PRIMARY KEY (remote_peer_id, remote_project_id, scope, page_key),
  FOREIGN KEY (remote_peer_id, remote_project_id) REFERENCES remote_projects(remote_peer_id, remote_project_id) ON DELETE CASCADE
);

CREATE TABLE peer_outgoing (
  peer_id TEXT NOT NULL,
  project_id TEXT NOT NULL,
  request_id TEXT NOT NULL,
  operation TEXT NOT NULL,
  session_id TEXT,
  provider_id TEXT,
  status TEXT NOT NULL,
  result_json TEXT NOT NULL,
  created_at INTEGER NOT NULL,
  PRIMARY KEY (peer_id, request_id),
  FOREIGN KEY (peer_id, project_id) REFERENCES remote_projects(remote_peer_id, remote_project_id) ON DELETE CASCADE
);

CREATE TABLE peer_pending_cleanups (
  id TEXT PRIMARY KEY,
  peer_id TEXT NOT NULL REFERENCES peers(peer_id) ON DELETE CASCADE,
  kind TEXT NOT NULL CHECK (kind IN ('provider_dir', 'remote_member_leave', 'remote_binding_detach')),
  target_json TEXT NOT NULL,
  idempotency_key TEXT NOT NULL,
  created_at INTEGER NOT NULL,
  UNIQUE (peer_id, idempotency_key)
);

CREATE TABLE usage_preferences(
    name TEXT PRIMARY KEY, value_json TEXT NOT NULL);
CREATE TABLE usage_peers(
    peer_id TEXT PRIMARY KEY REFERENCES peers(peer_id) ON DELETE CASCADE);
CREATE TABLE usage_files(
    provider TEXT NOT NULL, source TEXT NOT NULL, cursor_json TEXT NOT NULL,
    PRIMARY KEY(provider,source));
CREATE TABLE provider_usage(
    provider TEXT NOT NULL, record_id TEXT NOT NULL, thread_id TEXT NOT NULL,
    conversation_id INTEGER REFERENCES provider_conversations(id) ON DELETE CASCADE,
    observed_at INTEGER NOT NULL, model TEXT NOT NULL, billing TEXT NOT NULL,
    input_tokens INTEGER, output_tokens INTEGER, cache_read INTEGER, cache_write INTEGER,
    amount_micros INTEGER, currency TEXT, amount_kind TEXT, imported INTEGER NOT NULL, basis TEXT NOT NULL, captured_at INTEGER NOT NULL,
    PRIMARY KEY(provider,record_id));
CREATE INDEX provider_usage_thread ON provider_usage(provider,thread_id,basis,captured_at);
CREATE INDEX provider_usage_time ON provider_usage(observed_at);
CREATE INDEX provider_usage_conversation ON provider_usage(conversation_id);
CREATE INDEX usage_time ON usage(created_at) WHERE kind='model';
CREATE TABLE provider_limits(
    provider TEXT NOT NULL, account TEXT NOT NULL, measured_at INTEGER NOT NULL,
    windows_json TEXT NOT NULL, imported INTEGER NOT NULL, PRIMARY KEY(provider,account));
CREATE TABLE usage_covered(
    record_id TEXT PRIMARY KEY, provider TEXT NOT NULL, owner_record TEXT NOT NULL,
    FOREIGN KEY(provider,owner_record) REFERENCES provider_usage(provider,record_id) ON DELETE CASCADE);

ALTER TABLE provider_conversations ADD COLUMN launch_mode TEXT;
ALTER TABLE provider_conversations ADD COLUMN controls_json TEXT NOT NULL DEFAULT '{}';
ALTER TABLE hosted_agent_bindings ADD COLUMN expires_at INTEGER;
ALTER TABLE participant_deliveries ADD COLUMN remote_run_id TEXT;
ALTER TABLE participant_deliveries ADD COLUMN run_state TEXT;
ALTER TABLE participant_deliveries ADD COLUMN run_error_code TEXT;
CREATE INDEX pending_remote_runs ON participant_deliveries(remote_run_id)
    WHERE remote_run_id IS NOT NULL AND run_state NOT IN ('completed','cancelled');

ALTER TABLE projects ADD COLUMN agent_access_json TEXT NOT NULL DEFAULT '[]';
ALTER TABLE instances ADD COLUMN chat_peer_id TEXT;
CREATE INDEX peer_conversations ON instances(session_id,chat_peer_id,agent_id) WHERE chat_peer_id IS NOT NULL;
ALTER TABLE provider_share_policies ADD COLUMN allow_settings INTEGER NOT NULL DEFAULT 0;
ALTER TABLE remote_provider_links ADD COLUMN workspace_json TEXT;
ALTER TABLE hosted_provider_projections ADD COLUMN workspace_json TEXT;
CREATE TABLE projection_messages (
  position INTEGER PRIMARY KEY AUTOINCREMENT,
  dir_token TEXT NOT NULL REFERENCES hosted_provider_projections(dir_token) ON DELETE CASCADE,
  item_json TEXT NOT NULL
);
CREATE INDEX projection_messages_page ON projection_messages(dir_token,position);
CREATE TABLE provider_history_pages (
  link_id TEXT NOT NULL REFERENCES remote_provider_links(id) ON DELETE CASCADE,
  cursor TEXT NOT NULL,
  page_json TEXT NOT NULL,
  PRIMARY KEY (link_id,cursor)
);
CREATE TABLE provider_work_turns (
  link_id TEXT NOT NULL REFERENCES remote_provider_links(id) ON DELETE CASCADE,
  turn_id TEXT NOT NULL,
  request_hash TEXT NOT NULL,
  state TEXT NOT NULL CHECK(state IN ('active','stopped','finished','uncertain')),
  policy_json TEXT NOT NULL,
  created_at INTEGER NOT NULL,
  PRIMARY KEY(link_id,turn_id)
);
CREATE INDEX active_provider_turns ON provider_work_turns(link_id) WHERE state='active';

DROP INDEX idx_remote_ws_approvals_pending;
ALTER TABLE remote_workspace_approvals RENAME TO previous_workspace_approvals;
CREATE TABLE remote_workspace_approvals (
  id TEXT PRIMARY KEY,
  peer_id TEXT NOT NULL REFERENCES peers(peer_id),
  project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  remote_run_id TEXT NOT NULL,
  remote_action_id TEXT NOT NULL,
  tool_name TEXT NOT NULL CHECK (tool_name IN ('exec_command', 'write_stdin', 'apply_patch', 'edit_file', 'publish_artifact','mcp')),
  summary TEXT NOT NULL,
  payload_json TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('pending', 'approved', 'rejected', 'cancelled', 'expired')),
  result_json TEXT,
  created_at INTEGER NOT NULL,
  resolved_at INTEGER,
  UNIQUE (peer_id, remote_run_id, remote_action_id)
);
INSERT INTO remote_workspace_approvals SELECT * FROM previous_workspace_approvals;
DROP TABLE previous_workspace_approvals;
CREATE INDEX idx_remote_ws_approvals_pending ON remote_workspace_approvals(status, created_at DESC);
