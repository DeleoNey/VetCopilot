from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph

from app.agents.triage.deps import TriageDeps
from app.agents.triage.nodes import TriageNodes, route_after_assess
from app.agents.triage.schemas import TriageState

MAX_STEPS = 12


def build_triage_graph(deps: TriageDeps, checkpointer: BaseCheckpointSaver):
    nodes = TriageNodes(deps)
    graph = StateGraph(TriageState)
    graph.add_node("parse_intake", nodes.parse_intake)
    graph.add_node("resolve_pet", nodes.resolve_pet)
    graph.add_node("fetch_history", nodes.fetch_history)
    graph.add_node("retrieve_guidelines", nodes.retrieve_guidelines)
    graph.add_node("assess", nodes.assess)
    graph.add_node("human_review", nodes.human_review)
    graph.add_node("finalize", nodes.finalize)

    graph.add_edge(START, "parse_intake")
    graph.add_edge("parse_intake", "resolve_pet")
    graph.add_edge("resolve_pet", "fetch_history")
    graph.add_edge("fetch_history", "retrieve_guidelines")
    graph.add_edge("retrieve_guidelines", "assess")
    graph.add_conditional_edges(
        "assess", route_after_assess, {"human_review": "human_review", "finalize": "finalize"}
    )
    graph.add_edge("human_review", "finalize")
    graph.add_edge("finalize", END)
    return graph.compile(checkpointer=checkpointer)


def run_config(thread_id: str) -> dict:
    return {"configurable": {"thread_id": thread_id}, "recursion_limit": MAX_STEPS}
