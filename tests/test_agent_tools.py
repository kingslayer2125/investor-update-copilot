import json
from pathlib import Path

import pytest
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult

import agent as A
import tools as T

ROOT = Path(__file__).resolve().parents[1]


# ---------- the three stories can be found through the tools alone ----------

def flagged(series, month):
    return any(a["series"] == series and a["month"] == month for a in T.find_anomalies()["anomalies"])


def test_story_1_addon_expansion():
    assert flagged("mrr_bridge.expansion", "2026-05")
    c = T.compare_periods("nrr", "2025-12", "2026-04", "2026-05", "2026-06")
    assert c["total"]["period_b_avg"] > 1.0 > c["total"]["period_a_avg"]
    movers = T.account_movers("2026-05", "expansion", 25)
    assert set(movers["count_by_plan"]) <= {"growth", "pro", "starter"}
    assert movers["count_by_plan"].get("starter", 0) < movers["accounts_count"] / 3   # driven by growth/pro


def test_story_2_starter_churn():
    assert flagged("logo_churn.plan=starter", "2026-08")
    c = T.compare_periods("logo_churn", "2025-12", "2026-07", "2026-08", "2026-08", breakdown="plan")
    assert c["by_plan"]["starter"]["ratio_b_to_a"] > 2
    assert T.account_movers("2026-08", "churned")["count_by_plan"]["starter"] > 15


def test_story_3_hiring_burn():
    assert flagged("expense.payroll", "2026-09")
    r = T.get_metric("runway", "2026-08", "2026-09")["values"]
    assert r[0]["value"] - r[1]["value"] > 6
    base = T.runway_projection()["runway_months"]
    cut = T.runway_projection(monthly_spend_change=-95000)["runway_months"]
    assert cut is None or cut > base          # None = cash-flow positive


def test_tools_return_plain_json_with_units():
    for out in (T.list_metrics(), T.get_metric("cac"), T.mrr_bridge("2026-03", "plan"),
                T.account_movers("2026-03"), T.compare_periods("mrr", "2025-12", "2026-02", "2026-09", "2026-11"),
                T.find_anomalies(), T.runway_projection()):
        json.dumps(out)
    assert T.get_metric("cac")["unit"] == "usd"
    assert "error" in T.get_metric("not_a_metric")
    assert "error" in T.mrr_bridge("2030-01")


def test_answer_key_never_read():
    for f in ["app.py", "agent.py", "tools.py", "metrics.py", "prompts.py"]:
        p = ROOT / f
        if p.exists():
            assert "answer_key" not in p.read_text()


# ---------- the agent loop, with a scripted fake model instead of Claude ----------

class ScriptedModel(BaseChatModel):
    """Replays a fixed list of AI messages: tool calls first, then a final answer."""
    script: list

    @property
    def _llm_type(self):
        return "scripted"

    def bind_tools(self, tools, **kwargs):
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        n_ai = sum(1 for m in messages if m.type == "ai")
        return ChatResult(generations=[ChatGeneration(message=self.script[min(n_ai, len(self.script) - 1)])])


def call(name, args, i):
    return {"name": name, "args": args, "id": f"c{i}", "type": "tool_call"}


def test_agent_runs_tools_and_returns_trace():
    script = [
        AIMessage(content="", tool_calls=[call("find_anomalies", {}, 1)]),
        AIMessage(content="", tool_calls=[call("compare_periods", {"metric": "logo_churn", "period_a_start": "2025-12",
                  "period_a_end": "2026-07", "period_b_start": "2026-08", "period_b_end": "2026-08",
                  "breakdown": "plan"}, 2)]),
        AIMessage(content="Starter churn spiked in August."),
    ]
    ag = A.build_agent(model=ScriptedModel(script=script))
    answer, trace = A.run_agent("What happened to churn?", agent=ag)
    assert answer == "Starter churn spiked in August."
    assert [s["tool"] for s in trace] == ["find_anomalies", "compare_periods"]
    assert '"starter"' in trace[1]["result"]


def test_tool_budget_caps_calls():
    loop = [AIMessage(content="", tool_calls=[call("list_metrics", {}, i)]) for i in range(20)] + [AIMessage(content="done")]
    ag = A.build_agent(model=ScriptedModel(script=loop))
    answer, trace = A.run_agent("loop", agent=ag)
    executed = [s for s in trace if "budget" not in s["result"] and "not run" not in s["result"]]
    assert len(executed) == A.MAX_TOOL_CALLS     # never more than 15 real tool calls
    assert "limit" in answer or answer == "done"
