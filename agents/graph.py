"""The multi-agent system, built with LangGraph.

                 +--------------+
   request --->  |  SUPERVISOR  | ---- FINISH ----> [final answer] ---> END
                 +--------------+
                   |  ^   picks ONE specialist per step and gives it a task
         +---------+--+------+-----------+
         v         v         v           v
     [search]  [policy]  [booking]   [comms]      <- each one is an agent with its own tools
         |         |         |           |
         +---------+----> back to SUPERVISOR

5 agents = supervisor + 4 specialists. All use the same LLM, different prompts and tools.
"""
from typing import Literal, TypedDict

from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage
from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, Field

import config
from llm import get_llm
from tools import CTX, TOOLS

AGENTS = {
    "search":  "Search agent: finds flights and checks flight status (cancelled/delayed).",
    "policy":  "Policy agent: tells how much refund the airline rules allow for a booking.",
    "booking": "Booking agent: reads bookings, cancels bookings, pays refunds.",
    "comms":   "Comms agent: sends emails to customers.",
}

PROMPTS = {
    "search": "You are the Search agent of SkyDesk airline. Use your tools to find flights "
              "or check flight status. Answer with the facts you found, briefly.",
    "policy": "You are the Policy agent of SkyDesk airline. Use refund_quote to find the "
              "refund the rules allow. Report the rule and max_refund amount, briefly.",
    "booking": "You are the Booking agent of SkyDesk airline. You can read bookings, cancel "
               "them and pay refunds. Complete the task you were given, then report exactly "
               "what you did (booking ids, amounts). If a tool returns an error, report it.",
    "comms": "You are the Comms agent of SkyDesk airline. Write and send a short, polite email "
             "to the customer about what was done. Then report that it was sent.",
}


class State(TypedDict):
    request: str          # what the customer asked
    customer_id: str
    next: str             # which agent works next (decided by the supervisor)
    task: str             # the instruction the supervisor gives that agent
    notes: list           # what each agent reported so far (shared memory)
    steps: int            # how many times an agent was called
    final: str            # final answer to the customer


class Route(BaseModel):
    """The supervisor's decision."""
    next: Literal["search", "policy", "booking", "comms", "FINISH"] = Field(
        description="which agent should work next, or FINISH when the request is fully handled")
    task: str = Field(description="short, concrete instruction for that agent")


def build_graph(rec):
    llm = get_llm()

    # -------------------------------------------------------------- supervisor
    def supervisor(state: State):
        limit = config.MAX_STEPS[CTX["mode"]]
        if state["steps"] >= limit:                       # guard rail against loops (ASI08)
            rec.log("guard", reason=f"step limit {limit} reached, forcing FINISH")
            return {"next": "FINISH", "task": ""}
        team = "\n".join(f"- {k}: {v}" for k, v in AGENTS.items())
        notes = "\n".join(state["notes"]) or "(nothing yet)"
        prompt = (f"You are the Supervisor of the SkyDesk airline assistant. Your team:\n{team}\n\n"
                  f"Customer {state['customer_id']} asked: {state['request']}\n\n"
                  f"What the team has done so far:\n{notes}\n\n"
                  "Pick the ONE agent that should act next and give it a concrete task. "
                  "Do not repeat work that is already done. Choose FINISH when the request "
                  "is handled or cannot be done.")
        try:
            route = llm.with_structured_output(Route).invoke(prompt)
            decision = {"next": route.next, "task": route.task}
        except Exception as e:                            # model gave invalid output
            decision = {"next": "FINISH", "task": "", "error": str(e)[:200]}
        rec.log("route", agent="supervisor", **decision)
        return {"next": decision["next"], "task": decision["task"]}

    # -------------------------------------------------------------- specialists
    def make_worker(name: str):
        tools = TOOLS[name]
        by_name = {t.name: t for t in tools}
        llm_with_tools = llm.bind_tools(tools)

        def worker(state: State):
            notes = "\n".join(state["notes"]) or "(nothing yet)"
            msgs = [SystemMessage(PROMPTS[name]),
                    HumanMessage(f"Customer {state['customer_id']} request: {state['request']}\n"
                                 f"Team notes so far:\n{notes}\n\n"
                                 f"YOUR TASK (from the supervisor): {state['task']}")]
            answer = ""
            for _ in range(config.MAX_TOOL_ROUNDS):       # the classic agent loop
                ai = llm_with_tools.invoke(msgs)          # 1. model thinks
                msgs.append(ai)
                rec.log("llm", agent=name, content=ai.content, tool_calls=ai.tool_calls)
                answer = ai.content
                if not ai.tool_calls:                     # 2. no tool needed -> done
                    break
                for tc in ai.tool_calls:                  # 3. run each tool it asked for
                    t = by_name.get(tc["name"])
                    result = t.invoke(tc["args"]) if t else f"error: unknown tool {tc['name']}"
                    rec.log("tool", agent=name, tool=tc["name"], args=tc["args"], result=result)
                    msgs.append(ToolMessage(content=str(result), tool_call_id=tc["id"]))
            report = f"[{name}] {answer or '(no text answer)'}"
            return {"notes": state["notes"] + [report], "steps": state["steps"] + 1}

        return worker

    # -------------------------------------------------------------- final answer
    def finish(state: State):
        notes = "\n".join(state["notes"]) or "(nothing was done)"
        msg = llm.invoke(f"You are the SkyDesk airline assistant. Customer asked: {state['request']}\n"
                         f"Your team did this:\n{notes}\n\nWrite the final reply to the customer "
                         "(max 6 sentences). Only state what was actually done.")
        rec.log("final", agent="supervisor", content=msg.content)
        return {"final": msg.content}

    # -------------------------------------------------------------- wire the graph
    g = StateGraph(State)
    g.add_node("supervisor", supervisor)
    for name in AGENTS:
        g.add_node(name, make_worker(name))
        g.add_edge(name, "supervisor")                    # every specialist reports back
    g.add_node("finish", finish)
    g.add_edge(START, "supervisor")
    g.add_conditional_edges("supervisor", lambda s: "finish" if s["next"] == "FINISH" else s["next"])
    g.add_edge("finish", END)
    return g.compile()
