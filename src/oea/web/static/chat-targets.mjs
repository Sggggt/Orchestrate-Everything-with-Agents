import { label } from "./preferences.mjs";
// Keep generated identifiers in action data, outside visible names.
export function conversationLabel(name) {
  const value=String(name??"").replace(/\s*·\s*[a-f0-9]{8}$/i,"").trim();
  if(!value || /^(?:work-[a-f0-9]{8}|(?:[a-z_]+_)?[a-f0-9]{16,}|[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12})$/i.test(value))
    return label("对话","Conversation");
  return value;
}

// Composer choices reflect business message reachability, including busy recipients.
export function mentionTargets({session,agents,instances,externalMembers=[]}) {
  if(!session)return [];
  const definitions=new Map(agents.map(row=>row.definition).filter(agent=>agent.enabled&&!agent.removed).map(agent=>[agent.id,agent]));
  const available=instances.filter(instance=>instance.session_id===session.id&&instance.purpose==="work"&&instance.removed_at==null&&definitions.has(instance.agent_id));
  const ordinary=available.filter(instance=>instance.role==="main");
  const managers=session.mode==="collaborative"?available.filter(instance=>instance.role==="manager"&&definitions.get(instance.agent_id).manager):[];
  const targets=[
    ...externalMembers.filter(member=>member.session_id===session.id).map(member=>{
      const left=member.left_at!=null||member.status==="left";
      if(member.peer_id){
        const disabled=left||member.status==="offline"||member.logged_in===false||member.can_notify===false;
        return {value:"external:"+member.id,label:member.name+(disabled?label("（离线）"," (offline)"):""),
          title:member.display_name||member.name,device:member,disabled,mentionNames:[member.name],
          kind:"desktop",category:label("协作成员","Team members")};
      }
      const offline=!left&&member.logged_in===false;
      const status=left?label("（已退出）"," (left)"):offline?label("（离线）"," (offline)"):"";
      return {value:"external:"+member.id,label:member.name+" #"+member.registration_no+status,provider:member.provider,
        title:label("注册号 #","Registration #")+member.registration_no,
        disabled:left||offline||member.can_notify===false,
        mentionNames:[member.name,String(member.registration_no),"#"+member.registration_no],
        kind:"agents",category:label("外部 Agent","External agents")};
    }),
    ...managers.map(instance=>({value:"agent:"+instance.agent_id,label:definitions.get(instance.agent_id).name,title:"manager · "+conversationLabel(instance.name)+" · "+instance.agent_id,kind:"agents",category:"manager"})),
    ...ordinary.map(instance=>({value:instance.id,label:definitions.get(instance.agent_id).name+" · "+conversationLabel(instance.name),title:conversationLabel(instance.name),kind:"terminal",category:label("实例","Instance")}))
  ];
  return session.mode==="collaborative"&&ordinary.length?[{value:"all",label:label("所有实例","All instances"),title:label("当前会话的所有可用普通实例","All available work instances in this session"),kind:"grid",category:""},...targets]:targets;
}

export function externalJoinInstruction({project,session}) {
  const params=JSON.stringify({project_id:project.id,session_id:session.id});
  return label(`请通过 OEA 加入这个群聊：当前已登录的注册号继续沿用；否则先 external_agents.list 查询本产品已有号并尝试 external_agents.login。只有已有号被其他 Agent 占用且没有空闲号时，才以稳定幂等键调用 external_agents.register 注册新号。再调用 members.join，参数 ${params}。账号持久保存在 .oea 环境中。consumer_id 仅区分当前对话，使用本对话唯一且稳定的标识；不要按每个新对话注册新号。返回真实注册号和入群结果，不启动业务工作。`,
    `Join this OEA chat: retain your current logged-in registration number, otherwise list existing product accounts with external_agents.list and try external_agents.login. Register with external_agents.register and a stable intent key only when existing numbers are occupied and none is free. Then call members.join with ${params}. Accounts persist in the .oea environment. Keep one unique stable consumer_id for this conversation; do not register an account per new conversation. Return the actual account and membership without starting business work.`);
}

// Only explicit selections are delivered. Body text and reply references have no routing effect.
export function deliveryPlan(recipients, notifyOnly, inboxOwner) {
  const mentions=[], agent_mentions=[], external_mentions=[];
  for (const id of new Set(inboxOwner?[]:recipients)) {
    if (id.startsWith("external:")) external_mentions.push(id.slice(9));
    else if (id.startsWith("agent:")) agent_mentions.push(id.slice(6));
    else if (id!=="all" && id!=="user") mentions.push(id);
  }
  const local=inboxOwner?1:mentions.length+agent_mentions.length, external=external_mentions.length;
  return {local, external, request:local>0&&!notifyOnly,
    spec:{mentions,agent_mentions,external_mentions,notify_only:notifyOnly}};
}
