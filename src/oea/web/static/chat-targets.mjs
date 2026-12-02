// Composer choices reflect business message reachability, including busy recipients.
export function mentionTargets({session,agents,instances}) {
  if(!session)return [];
  const definitions=new Map(agents.map(row=>row.definition).filter(agent=>agent.enabled&&!agent.removed).map(agent=>[agent.id,agent]));
  const available=instances.filter(instance=>instance.session_id===session.id&&instance.purpose==="work"&&instance.removed_at==null&&definitions.has(instance.agent_id));
  const ordinary=available.filter(instance=>instance.role==="main");
  const managers=session.mode==="collaborative"?available.filter(instance=>instance.role==="manager"&&definitions.get(instance.agent_id).manager):[];
  const targets=[
    ...managers.map(instance=>({value:"agent:"+instance.agent_id,label:definitions.get(instance.agent_id).name,title:"manager · "+instance.name+" · "+instance.agent_id,kind:"agents",category:"manager"})),
    ...ordinary.map(instance=>({value:instance.id,label:definitions.get(instance.agent_id).name+" · "+instance.name,title:"实例 · "+instance.id,kind:"terminal",category:"实例"}))
  ];
  return session.mode==="collaborative"&&ordinary.length?[{value:"all",label:"所有实例",title:"当前会话的所有可用普通实例",kind:"grid",category:""},...targets]:targets;
}
