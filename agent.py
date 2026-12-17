"""ReAct agent (LangChain create_agent on the LangGraph runtime): Claude plus the seven read-only tools.

The agent loops: think -> call a tool -> read the result -> think again,
until it can answer. Every tool call is recorded in a trace so each number
in the answer can be checked.
"""
from __future__ import annotations

import json
import os
import uuid

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.tools import StructuredTool
from langgraph.checkpoint.memory import MemorySaver
from langgraph.errors import GraphRecursionError
from langchain.agents import create_agent

import prompts
import tools as T

MAX_TOOL_CALLS = 15
MODEL = os.getenv("LLM_MODEL", "claude-sonnet-5-5")


class ToolBudget:
    """Stops the agent after MAX_TOOL_CALLS tool calls in one request."""

    def __init__(self, limit: int = MAX_TOOL_CALLS):
        self.limit, self.used = limit, 0

    def reset(self):
        self.used = 0

    def take(self) -> bool:
        self.used += 1
        return self.used <= self.limit


BUDGET = ToolBudget()


def _wrap(fn):
    def run(**kwargs):
        if not BUDGET.take():
            return json.dumps({"error": f"Tool budget of {BUDGET.limit} calls used up. Answer with what you have."})
        try:
            return json.dumps(fn(**kwargs), default=str)
        except Exception as e:  # report, don't crash the loop
            return json.dumps({"error": f"{type(e).__name__}: {e}"})
    return StructuredTool.from_function(func=_with_signature(run, fn), name=fn.__name__, description=fn.__doc__)


def _with_signature(run, fn):
    """Give the wrapper the original function's signature so the tool schema matches it."""
    import functools
    import inspect

    @functools.wraps(fn)
    def inner(*args, **kwargs):
        bound = inspect.signature(fn).bind(*args, **kwargs)
        return run(**bound.arguments)
    inner.__annotations__ = {**fn.__annotations__, "return": str}
    return inner


def lc_tools():
    return [_wrap(f) for f in T.TOOLS]


def build_agent(model=None):
    """Build the ReAct graph. `model` can be any LangChain chat model (tests pass a fake one)."""
    if model is None:
        from langchain_anthropic import ChatAnthropic
        model = ChatAnthropic(model=MODEL, temperature=0, max_tokens=2000)
    d = T.data()
    system = prompts.SYSTEM.format(company=d.company["name"], max_calls=MAX_TOOL_CALLS,
                                   currency=d.company["currency"])
    return create_agent(model, lc_tools(), system_prompt=system, checkpointer=MemorySaver())


def new_thread_id() -> str:
    return uuid.uuid4().hex


def trace_from_messages(messages) -> list[dict]:
    """Pair every tool call with its result, in order."""
    results = {m.tool_call_id: m.content for m in messages if isinstance(m, ToolMessage)}
    steps = []
    for m in messages:
        if isinstance(m, AIMessage):
            for tc in m.tool_calls or []:
                out = results.get(tc["id"], "(not run: the agent was stopped)")
                steps.append({"tool": tc["name"], "args": tc["args"],
                              "result": out if len(out) < 4000 else out[:4000] + "..."})
    return steps


def run_agent(question: str, thread_id: str | None = None, agent=None) -> tuple[str, list[dict]]:
    """Ask one question. Returns (answer, trace)."""
    agent = agent or build_agent()
    BUDGET.reset()
    cfg = {"configurable": {"thread_id": thread_id or new_thread_id()}, "recursion_limit": 2 * MAX_TOOL_CALLS + 5}
    before = len(agent.get_state(cfg).values.get("messages", [])) if thread_id else 0
    try:
        state = agent.invoke({"messages": [HumanMessage(question)]}, cfg)
        new = state["messages"][before:]
    except GraphRecursionError:
        # The model kept calling tools past the budget: stop and return what we have.
        new = agent.get_state(cfg).values["messages"][before:]
        return (f"Stopped: the agent hit the limit of {MAX_TOOL_CALLS} tool calls before answering.",
                trace_from_messages(new))
    answer = new[-1].content if isinstance(new[-1].content, str) else "".join(
        b.get("text", "") for b in new[-1].content if isinstance(b, dict))
    return answer, trace_from_messages(new)


def investor_update(month: str | None = None, agent=None) -> tuple[str, list[dict]]:
    d = T.data()
    task = prompts.INVESTOR_UPDATE.format(company=d.company["name"], month=month or d.months[-1])
    return run_agent(task, agent=agent)
