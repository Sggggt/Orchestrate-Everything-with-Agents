"""OEA: Agent capabilities and LangGraph orchestration."""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ._exports import *


__version__ = "5.2.1"

__all__ = ["AgentCreation", "RunConfiguration", "RunHandlingSelection", "AgentArchitecture", "ArchitectureGraph", "ArchitectureNode", "ArchitectureEdge", "ArchitectureBuilder", "ArchitectureOptions", "ArchitectureClient", "StateField", "ArchitectureBinding",
           "Agent", "AgentInstance", "AgentDefinition", "Model", "ModelPricing", "SummaryPolicy", "Instructions", "Tools", "ToolKit", "tool", "FunctionTool", "ResumeExecutionLimits",
           "ToolProvider", "ToolSpec", "SkillBinding", "ContextPolicy", "Workspace", "ProjectWorkspace", "ProjectSpec", "Execution", "Delivery", "Budget",
           "Communication", "Manager", "MCPBinding", "CapabilityUse", "UsePolicy", "PlatformClient", "RuntimeFault", "AgentDescriptor", "Artifact",
           "Completion", "MessageSpec", "RunHandle", "RunResult", "RunSpec", "RunDisplay", "Wait", "WorkflowBuilder", "WorkflowGraph", "MCPServer", "SkillSource", "PROTOCOL_VERSION", "__version__",
           "ApplicationClient", "ApplicationBinding", "ApplicationGrant", "OAP_VERSION"]


def __getattr__(name):
    # File workers run in a fresh native sandbox. Importing an internal module
    # must not initialize the entire SDK, orchestration and HTTP dependencies.
    if name not in __all__:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    from . import _exports

    value = getattr(_exports, name)
    globals()[name] = value
    return value


def __dir__():
    return sorted(set(globals()).union(__all__))
