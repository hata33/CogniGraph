"""能力图公共 API。"""

from .compile_ontology import compile_capability_row, compile_version
from .compile_py import compile_function, register_into
from .executor import BUILTIN_STEPS, StepError, make_step_executor
from .graph import CapabilityGraph, CapabilityNode, NoPlan, PlanResult, Port
from .planner import HybridPlan, plan_hybrid
from .registry import Snapshot, build_snapshot, global_graph, register_domain

__all__ = [
    "Port",
    "CapabilityNode",
    "CapabilityGraph",
    "PlanResult",
    "NoPlan",
    "compile_function",
    "register_into",
    "compile_capability_row",
    "compile_version",
    "BUILTIN_STEPS",
    "StepError",
    "make_step_executor",
    "Snapshot",
    "build_snapshot",
    "global_graph",
    "register_domain",
    "HybridPlan",
    "plan_hybrid",
]
