"""OEA-owned management graph, independent of an Agent's execution binding."""

from langgraph.graph import END, START, StateGraph

from oea.orchestration.graphs.default import (
    AgentGraphContext, AgentState, deliver, model, observe, prepare, recover_context, tools, wait,
)


def compile_manager_graph(checkpointer):
    if checkpointer is None:
        raise ValueError("The manager requires a persistent checkpointer")
    builder = StateGraph(AgentState, context_schema=AgentGraphContext)
    for name, node in (("prepare", prepare), ("model", model), ("recover_context", recover_context),
                       ("tools", tools), ("observe", observe), ("deliver", deliver), ("wait", wait)):
        builder.add_node(name, node)
    builder.add_edge(START, "prepare")
    builder.add_edge("prepare", "model")
    builder.add_conditional_edges("model", lambda state: state["decision"],
        {"tools": "tools", "deliver": "deliver", "wait": "wait", "recover_context": "recover_context"})
    builder.add_edge("recover_context", "model")
    builder.add_edge("tools", "observe")
    builder.add_conditional_edges("observe", lambda state: state.get("decision", "model"), {"model": "model", "wait": "wait"})
    builder.add_edge("wait", "model")
    builder.add_edge("deliver", END)
    return builder.compile(checkpointer=checkpointer, name="oea-manager")
