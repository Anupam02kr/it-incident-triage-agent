"""LangGraph StateGraph construction and execution entrypoint."""

from typing import Optional

from langgraph.graph import END, START, StateGraph

from app.agent.nodes import TriageWorkflowNodes
from app.agent.state import TriageGraphState
from app.api.schemas import TicketRequest, TriageResponse
from app.core.config import Settings, get_settings
from app.services.llm_adapter import LLMAdapter
from app.tools.health_tool import ServiceHealthTool
from app.tools.runbook_tool import RunbookRetrievalTool


def _route_after_retrieval(state: TriageGraphState) -> str:
    """Skip service-health check if already run or when no allowlisted service exists."""
    if state.get("health_result") is not None:
        return "decide_next_step"
    facts = state.get("incident_facts")
    if facts and facts.service_candidate and facts.service_allowlisted:
        return "check_service_health"
    return "decide_next_step"


def _route_after_decision(state: TriageGraphState) -> str:
    """Allow a single bounded retrieval retry when justified, otherwise generate report."""
    if state.get("next_action") == "retry_retrieval":
        return "retrieve_runbook"
    return "generate_report"


class IncidentTriageWorkflow:
    """Compiled LangGraph workflow for autonomous incident triage."""

    def __init__(
        self,
        settings: Optional[Settings] = None,
        llm_adapter: Optional[LLMAdapter] = None,
        runbook_tool: Optional[RunbookRetrievalTool] = None,
        health_tool: Optional[ServiceHealthTool] = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.llm_adapter = llm_adapter or LLMAdapter(settings=self.settings)
        self.runbook_tool = runbook_tool or RunbookRetrievalTool(settings=self.settings)
        self.health_tool = health_tool or ServiceHealthTool(settings=self.settings)

        self.nodes = TriageWorkflowNodes(
            settings=self.settings,
            llm_adapter=self.llm_adapter,
            runbook_tool=self.runbook_tool,
            health_tool=self.health_tool,
        )
        self.graph = self._build_graph()

    def _build_graph(self):
        builder = StateGraph(TriageGraphState)

        builder.add_node("validate_ticket", self.nodes.validate_ticket)
        builder.add_node("understand_incident", self.nodes.understand_incident)
        builder.add_node("classify_incident", self.nodes.classify_incident)
        builder.add_node("retrieve_runbook", self.nodes.retrieve_runbook)
        builder.add_node("check_service_health", self.nodes.check_service_health)
        builder.add_node("decide_next_step", self.nodes.decide_next_step)
        builder.add_node("generate_report", self.nodes.generate_report)
        builder.add_node("finalize", self.nodes.finalize)

        builder.add_edge(START, "validate_ticket")
        builder.add_edge("validate_ticket", "understand_incident")
        builder.add_edge("understand_incident", "classify_incident")
        builder.add_edge("classify_incident", "retrieve_runbook")

        builder.add_conditional_edges(
            "retrieve_runbook",
            _route_after_retrieval,
            {
                "check_service_health": "check_service_health",
                "decide_next_step": "decide_next_step",
            },
        )
        builder.add_edge("check_service_health", "decide_next_step")
        builder.add_conditional_edges(
            "decide_next_step",
            _route_after_decision,
            {
                "retrieve_runbook": "retrieve_runbook",
                "generate_report": "generate_report",
            },
        )
        builder.add_edge("generate_report", "finalize")
        builder.add_edge("finalize", END)

        return builder.compile()

    def run(self, ticket: TicketRequest) -> TriageResponse:
        """Execute the triage workflow synchronously and return a validated TriageResponse."""
        final_state = self.graph.invoke(
            {"ticket": ticket},
            config={"recursion_limit": self.settings.max_graph_iterations + 6},
        )
        response = final_state.get("final_response")
        if response is None:
            raise RuntimeError("Workflow completed without producing a final_response.")
        return response
