"""AI Boardroom: 7 executives answer the same question in parallel (asyncio), then the Super Agent decides."""
from __future__ import annotations

import asyncio
import json
import os
import re
from typing import Any, AsyncIterator, Awaitable, Callable

from . import db, llm

AGENTS = {
    "sales": "AI Sales Head", "cfo": "AI CFO", "coo": "AI COO", "hr": "AI HR Head",
    "purchase": "AI Purchase Head", "accountant": "AI Accountant", "strategy": "Strategy Advisor",
}
ROLE_FOCUS = {
    "sales": "pipeline, conversion, rep workload and quota attainment",
    "cfo": "cash, budget, receivables and affordability",
    "coo": "delivery, capacity, backlog and execution risk",
    "hr": "headcount, attrition, hiring time and onboarding",
    "purchase": "vendor prices, supply reliability and material cost",
    "accountant": "expenses, receivables ageing and cash discipline",
    "strategy": "company goals, growth plan and long-term fit",
}
STANCES = ("agree", "conditions", "against")
Complete = Callable[[str, str, str, int], Awaitable[str]]

_CONN = db.connect()


def _agent_prompt(aid: str) -> str:
    return (f"You are the {AGENTS[aid]} in the AI Boardroom of {db.COMPANY}. You focus on {ROLE_FOCUS[aid]}. "
            "Use ONLY the data given; never invent numbers. Judge the user's question from your role. "
            'Reply with JSON only: {"stance":"agree|conditions|against","say":"max 12 words, plain English, include one real number",'
            '"reason":"one sentence with the numbers behind your view"}. '
            "'conditions' = you agree only if a condition is met (say the condition in 'say').")


def _plain(v: Any) -> str:
    return str(v or "").replace("**", "").replace("__", "").strip()


def parse_json(text: str) -> dict[str, Any]:
    m = re.search(r"\{.*\}", text, re.S)
    if m:
        try:
            d = json.loads(m.group(0))
            if isinstance(d, dict):
                return d
        except ValueError:
            pass
    out: dict[str, Any] = {}
    for k in ("stance", "say", "reason", "decision", "rest", "basis"):
        mm = re.search(r'"' + k + r'"\s*:\s*"((?:[^"\\]|\\.)*)', text)
        if mm:
            out[k] = _plain(mm.group(1))
    return out


def clean_agent(d: dict[str, Any], raw: str) -> dict[str, str]:
    stance = str(d.get("stance", "")).lower()
    if stance not in STANCES:
        stance = "conditions"
    say = _plain(d.get("say") or raw[:120])[:140]
    return {"stance": stance, "say": say, "reason": _plain(d.get("reason"))[:300]}


async def ask_agent(aid: str, question: str, complete: Complete) -> dict[str, str]:
    data = db.snapshot(_CONN, db.ACCESS[aid])
    raw = await complete(os.getenv("AGENT_MODEL", "claude-haiku-5-5"), _agent_prompt(aid), f"Question: {question}\n\nYour data:\n{data}", 600)
    return clean_agent(parse_json(raw), raw)


CHAIR = ("You are the Super Agent, chair of the AI Boardroom of " + db.COMPANY + ". Seven executives answered the user's question. "
         "Combine their views into ONE clear decision. Where they disagree, decide and attach their conditions as action items. "
         'Reply with JSON only: {"decision":"short bold part, max 6 words, ends with a period","rest":"the rest of the decision sentence, max 14 words",'
         '"basis":"2-3 short sentences: which executive views weighed most and why, how you handled the disagreements, which numbers drove the decision",'
         '"actions":[{"text":"max 9 words","owner":"role name e.g. Sales, CFO, COO"}]} with exactly 3 actions. Plain text only, no markdown, no asterisks.')


async def run_board(question: str, complete: Complete = llm.complete) -> AsyncIterator[dict[str, Any]]:
    from . import report

    try:
        mode = await report.classify(question, complete)
    except llm.LLMError as e:
        yield {"type": "error", "message": str(e)}
        return
    yield {"type": "mode", "mode": mode}
    if mode in ("report", "review"):
        try:
            async for ev in (report.build_review if mode == "review" else report.build_report)(question, complete):
                yield ev
        except llm.LLMError as e:
            yield {"type": "error", "message": str(e)}
        return
    yield {"type": "started", "agents": list(AGENTS)}
    results: dict[str, dict[str, str]] = {}
    queue: asyncio.Queue = asyncio.Queue()

    async def one(aid: str) -> None:
        try:
            await queue.put((aid, await ask_agent(aid, question, complete), None))
        except Exception as e:  # noqa: BLE001 - one failing agent must not stop the board
            await queue.put((aid, None, e))

    tasks = [asyncio.create_task(one(a)) for a in AGENTS]
    try:
        for _ in AGENTS:
            aid, res, err = await queue.get()
            if err is not None:
                if isinstance(err, llm.LLMError):
                    yield {"type": "error", "message": str(err)}
                    return
                res = {"stance": "conditions", "say": "Could not analyse in time", "reason": ""}
            results[aid] = res
            yield {"type": "agent", "id": aid, **res}
    finally:
        for t in tasks:
            t.cancel()
    yield {"type": "deciding"}
    views = "\n".join(f"- {AGENTS[a]} [{r['stance']}]: {r['say']} ({r['reason']})" for a, r in results.items())
    try:
        raw = await complete(os.getenv("CHAIR_MODEL", "claude-sonnet-5-5"), CHAIR, f"Question: {question}\n\nExecutive views:\n{views}", 900)
    except llm.LLMError as e:
        yield {"type": "error", "message": str(e)}
        return
    d = parse_json(raw)
    acts = [{"text": _plain(a.get("text"))[:90], "owner": _plain(a.get("owner"))[:20]} for a in (d.get("actions") or []) if isinstance(a, dict)][:3]
    count = {s: sum(1 for r in results.values() if r["stance"] == s) for s in STANCES}
    yield {"type": "decision", "decision": _plain(d.get("decision") or "Decision reached.")[:80], "rest": _plain(d.get("rest"))[:140], "basis": _plain(d.get("basis"))[:600],
           "agree": count["agree"], "conditions": count["conditions"], "against": count["against"], "actions": acts}
