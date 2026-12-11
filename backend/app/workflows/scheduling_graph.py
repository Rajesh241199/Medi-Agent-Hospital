"""Event-driven LangGraph orchestration.

PostgreSQL domain records are the durable workflow checkpoints.
No in-memory graph state is required between HTTP requests.

All nodes execute sequentially within the caller's
authenticated database transaction.
"""

from typing import TypedDict

from langgraph.graph import (
    StateGraph,
    START,
    END,
)

from app.services import negotiation_service as n


# ==========================================================
# GRAPH STATE
# ==========================================================

class GraphState(TypedDict, total=False):

    event: str

    action: str

    result: dict


# ==========================================================
# SUPERVISOR GRAPH
# ==========================================================

def run_event(
    db,
    actor,
    case,
    consultation,
    proposal,
    event,
    payload=None,
):

    # These are existing database entities retrieved
    # after authorization and row-level locking.

    c = consultation
    p = proposal

    # ======================================================
    # HUMAN-IN-THE-LOOP DECISION NODE
    # ======================================================

    def handle(state: GraphState):

        if event == "doctor_case":

            n.accept_case(
                db,
                actor,
                case,
                c,
                p,
                payload,
            )

        elif event == "doctor_slot":

            n.decide_slot(
                db,
                actor,
                case,
                c,
                p,
                payload,
            )

        elif event == "patient":

            should_book = n.decide_patient(
                db,
                actor,
                case,
                c,
                p,
                payload,
            )

            if should_book:

                return {
                    "action": "book"
                }

        elif event == "expire":

            expired = n.check_deadline(
                db,
                actor,
                case,
                c,
                p,
            )

            if not expired:

                raise n.svc.conflict(
                    "No expired active approval."
                )

        elif event == "abort":

            n.abort(
                db,
                actor,
                case,
                c,
                p,
            )

        else:

            raise ValueError(
                "Unknown authenticated event."
            )

        return {
            "action": (
                "propose"
                if c.state == "checking_calendar"
                else "finish"
            )
        }

    # ======================================================
    # APPOINTMENT BOOKING AGENT
    # ======================================================

    def book(state: GraphState):

        n.book(
            db,
            actor,
            case,
            c,
            p,
        )

        return {
            "action": (
                "propose"
                if c.state == "checking_calendar"
                else "finish"
            )
        }

    # ======================================================
    # CALENDAR AND NEGOTIATION AGENT
    # ======================================================

    def propose(state: GraphState):

        n.propose(
            db,
            actor,
            case,
            c,
        )

        return {
            "action": "finish"
        }

    # ======================================================
    # PERSISTENT RESULT NODE
    # ======================================================

    def finish(state: GraphState):

        db.flush()

        return {
            "result": n.view(
                db,
                case,
                c,
            )
        }

    # ======================================================
    # BUILD LANGGRAPH
    # ======================================================

    graph = StateGraph(
        GraphState
    )

    graph.add_node(
        "human_event",
        handle,
    )

    graph.add_node(
        "booking_agent",
        book,
    )

    graph.add_node(
        "calendar_agent",
        propose,
    )

    graph.add_node(
        "persist_result",
        finish,
    )

    graph.add_edge(
        START,
        "human_event",
    )

    graph.add_conditional_edges(
        "human_event",

        lambda state: state["action"],

        {
            "book": "booking_agent",
            "propose": "calendar_agent",
            "finish": "persist_result",
        },
    )

    graph.add_conditional_edges(
        "booking_agent",

        lambda state: state["action"],

        {
            "propose": "calendar_agent",
            "finish": "persist_result",
        },
    )

    graph.add_edge(
        "calendar_agent",
        "persist_result",
    )

    graph.add_edge(
        "persist_result",
        END,
    )

    application = graph.compile()

    result = application.invoke(
        {
            "event": event,
        }
    )

    return result["result"]