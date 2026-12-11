"""Report mode: the user asked for a list / report / data (not a yes-no decision).

Claude writes read-only SQL for the question, the server runs it (so every row is real, never invented),
then Claude writes a short summary. The result can be downloaded as a branded PDF.
"""
from __future__ import annotations

import io
import os
import time
import uuid
from datetime import datetime, timedelta
from typing import Any, AsyncIterator

from . import db, llm
from .board import Complete, _plain, parse_json

_REPORTS: dict[str, dict[str, Any]] = {}
_TTL = 3600
MAX_ROWS = 300

CLASSIFY = ('Classify the user message sent to a company AI Boardroom. Reply with one word only. '
            '"review" = a broad periodic or company-wide report that needs every department: "report of last month", "monthly report", "how did we do", "overall performance", "company status". '
            '"report" = a specific list or data request: "list of employees", "show pending receivables", "how many orders", one topic. '
            '"decision" = the user wants a recommendation or a yes/no judgement: "should we", "can we afford", "is it wise", hire/buy/raise/expand/close questions.')


async def classify(question: str, complete: Complete) -> str:
    try:
        out = await complete(os.getenv("AGENT_MODEL", "claude-haiku-5-5"), CLASSIFY, question, 10)
    except llm.LLMError:
        raise
    except Exception:  # noqa: BLE001
        return "decision"
    out = out.lower()
    return "review" if "review" in out else "report" if "report" in out else "decision"


def _planner() -> str:
    return (_period(datetime.now()) + " You prepare reports for the AI Boardroom of " + db.COMPANY + ". You can read these SQLite tables and views (money columns are in rupees unless the name says lakh; dates are YYYY-MM-DD; months are YYYY-MM):\n" + db.schema_text() +
            '\n\nWrite 1 to 4 read-only SELECT queries that answer the user request completely (a list request means select every matching row with readable columns; '
            'join to names instead of showing ids (for example hr_employee.name, o2d_customer.name, vendor.name); use clear column aliases like "Employee", "Department"; order sensibly; sums/averages only from the data). '
            'Reply with JSON only: {"title":"short report title","queries":[{"heading":"section heading","sql":"SELECT ..."}]}. '
            "Use plain SQL for SQLite. Never invent tables or columns. If the request cannot be answered from these tables, return an empty queries list.")


async def build_report(question: str, complete: Complete) -> AsyncIterator[dict[str, Any]]:
    yield {"type": "working", "text": "Pulling data from the company records…"}
    sections: list[dict[str, Any]] = []
    plan: dict[str, Any] = {}
    errors: list[str] = []
    for attempt in range(2):  # the second try shows the model the SQL errors of the first
        hint = "" if not errors else "\n\nYour previous SQL failed, fix it:\n" + "\n".join(errors[:3])
        raw = await complete(os.getenv("CHAIR_MODEL", "claude-sonnet-5-5"), _planner(), question + hint, 1100)
        plan = parse_json(raw)
        errors = []
        for item in (plan.get("queries") or [])[:4]:
            if not isinstance(item, dict):
                continue
            try:
                cols, rows, total = db.run_select(_conn(), str(item.get("sql", "")), MAX_ROWS)
            except Exception as e:  # noqa: BLE001 - a bad query from the model must not break the whole report
                errors.append(f"{item.get('sql', '')} -> {e}")
                continue
            sections.append({"heading": _plain(item.get("heading")) or "Data", "columns": cols,
                             "rows": [["" if v is None else v for v in r] for r in rows], "truncated": total > MAX_ROWS, "total": total})
        if sections or not errors:
            break
    if not sections:
        yield {"type": "error", "message": "I could not build that report from the company data. Try asking in a different way."}
        return
    yield {"type": "working", "text": "Writing the summary…"}
    digest = "\n\n".join(f"{s['heading']} ({len(s['rows'])} rows)\n" + " | ".join(s["columns"]) + "\n" +
                         "\n".join(" | ".join(str(v) for v in r) for r in s["rows"][:25]) for s in sections)
    summary = await complete(os.getenv("AGENT_MODEL", "claude-haiku-5-5"),
                             "You write the opening summary of a company report: 2-3 plain sentences with the key numbers. No markdown, no bullet points.",
                             f"Request: {question}\n\nData:\n{digest}", 300)
    rid = uuid.uuid4().hex[:12]
    rep = {"id": rid, "title": _plain(plan.get("title")) or "Report", "summary": _plain(summary), "sections": sections,
           "question": question, "created": time.time()}
    for k in [k for k, v in _REPORTS.items() if time.time() - v["created"] > _TTL]:
        _REPORTS.pop(k, None)
    _REPORTS[rid] = rep
    yield {"type": "report", **{k: rep[k] for k in ("id", "title", "summary", "sections")}, "pdf": f"/api/report/{rid}.pdf"}


def _conn():
    from . import board
    return board._CONN


def get(rid: str) -> dict[str, Any] | None:
    return _REPORTS.get(rid)


def _txt(v: Any) -> str:
    return str(v).replace("₹", "Rs ")


def make_pdf(rep: dict[str, Any]) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    BLUE, GOLD, NAVY, INK, MUTED = colors.HexColor("#2563EB"), colors.HexColor("#F5C451"), colors.HexColor("#0B1B3F"), colors.HexColor("#0F172A"), colors.HexColor("#64748B")
    wide = any(len(s["columns"]) > 6 for s in rep["sections"])
    page = landscape(A4) if wide else A4
    W, H = page
    stamp = datetime.now().strftime("%d %b %Y, %I:%M %p")
    company = db.COMPANY.split(" (")[0]

    def chrome(canvas, doc):
        canvas.saveState()
        canvas.setFillColor(NAVY)
        canvas.rect(0, H - 22 * mm, W, 22 * mm, stroke=0, fill=1)
        canvas.setFillColor(GOLD)
        canvas.rect(0, H - 23.2 * mm, W, 1.2 * mm, stroke=0, fill=1)
        canvas.setFillColor(BLUE)
        canvas.roundRect(15 * mm, H - 16.5 * mm, 9 * mm, 9 * mm, 1.8 * mm, stroke=0, fill=1)
        canvas.setFillColor(GOLD)
        canvas.circle(19.5 * mm, H - 12 * mm, 1.7 * mm, stroke=0, fill=1)
        canvas.setFillColor(colors.white)
        canvas.setFont("Helvetica-Bold", 16)
        canvas.drawString(27 * mm, H - 13.8 * mm, "AutoRocket")
        canvas.setFont("Helvetica", 8.5)
        canvas.setFillColor(colors.HexColor("#C9D6F2"))
        canvas.drawString(27 * mm, H - 18.3 * mm, "AI Boardroom")
        canvas.setFillColor(colors.white)
        canvas.setFont("Helvetica-Bold", 9)
        canvas.drawRightString(W - 15 * mm, H - 12.5 * mm, company)
        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(colors.HexColor("#C9D6F2"))
        canvas.drawRightString(W - 15 * mm, H - 17.5 * mm, "Generated " + stamp)
        canvas.setStrokeColor(colors.HexColor("#E2E8F0"))
        canvas.line(15 * mm, 14 * mm, W - 15 * mm, 14 * mm)
        canvas.setFillColor(MUTED)
        canvas.setFont("Helvetica", 7.5)
        canvas.drawString(15 * mm, 9.5 * mm, "Generated by AutoRocket AI Boardroom. Confidential, for internal use.")
        canvas.drawRightString(W - 15 * mm, 9.5 * mm, f"Page {doc.page}")
        canvas.restoreState()

    h1 = ParagraphStyle("h1", fontName="Helvetica-Bold", fontSize=18, leading=22, textColor=INK, spaceAfter=3)
    meta = ParagraphStyle("meta", fontName="Helvetica", fontSize=8.5, leading=11, textColor=MUTED, spaceAfter=8)
    body = ParagraphStyle("body", fontName="Helvetica", fontSize=10, leading=14.5, textColor=colors.HexColor("#334155"), spaceAfter=10)
    h2 = ParagraphStyle("h2", fontName="Helvetica-Bold", fontSize=11, leading=14, textColor=BLUE, spaceBefore=10, spaceAfter=5)
    cell = ParagraphStyle("cell", fontName="Helvetica", fontSize=8.6, leading=11, textColor=INK)
    cellr = ParagraphStyle("cellr", parent=cell, alignment=2)
    head = ParagraphStyle("head", fontName="Helvetica-Bold", fontSize=8.4, leading=10.5, textColor=colors.white)

    def esc(t: str) -> str:
        return _txt(t).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    def numeric(v: Any) -> bool:
        t = _txt(v).replace(",", "").replace("%", "").replace("Rs", "").strip()
        try:
            float(t)
            return True
        except ValueError:
            return False

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=page, leftMargin=15 * mm, rightMargin=15 * mm, topMargin=30 * mm, bottomMargin=20 * mm,
                            title=rep["title"], author="AutoRocket AI Boardroom")
    flow: list[Any] = [Paragraph(esc(rep["title"]), h1), Paragraph("Request: " + esc(rep["question"]), meta)]
    if rep.get("summary"):
        flow.append(Paragraph(esc(rep["summary"]), body))
    avail = W - 30 * mm
    for s in rep["sections"]:
        flow.append(Paragraph(esc(s["heading"]) + f"  <font color='#64748B' size='8'>({len(s['rows'])} rows)</font>", h2))
        cols = s["columns"]
        data = [[Paragraph(esc(c), head) for c in cols]]
        for r in s["rows"]:
            data.append([Paragraph(esc(v), cellr if numeric(v) else cell) for v in r])
        t = Table(data, colWidths=[avail / max(1, len(cols))] * len(cols), repeatRows=1)
        t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), BLUE), ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F3F6FC")]),
                               ("LINEBELOW", (0, 0), (-1, -1), 0.3, colors.HexColor("#E2E8F0")), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                               ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4), ("LEFTPADDING", (0, 0), (-1, -1), 5), ("RIGHTPADDING", (0, 0), (-1, -1), 5)]))
        flow += [t, Spacer(1, 4)]
        if s.get("truncated"):
            flow.append(Paragraph(f"Showing the first {len(s['rows'])} rows.", meta))
    doc.build(flow, onFirstPage=chrome, onLaterPages=chrome)
    return buf.getvalue()


def _period(today: datetime) -> str:
    last = (today.replace(day=1) - timedelta(days=1)).strftime("%Y-%m")
    return (f"Today is {today.strftime('%d %b %Y')}. Months are text like '{last}'. 'Last month' means {last}; 'this month' means {today.strftime('%Y-%m')} (still running). "
            "Compare against the month before when useful. If no period is named, show the last 3 full months.")


async def _department(aid: str, question: str, complete: Complete, today: datetime) -> dict[str, Any]:
    from . import board

    tables = db.QUERY_ACCESS[aid]
    schema = db.schema_text(_conn(), tables)
    sys1 = (f"You are the {board.AGENTS[aid]} of {db.COMPANY}. Focus: {board.ROLE_FOCUS[aid]}. {_period(today)} "
            "Write 1 or 2 read-only SQLite SELECT queries for YOUR part of the report requested by the user, using only these tables:\n" + schema +
            '\nUse clear column aliases. Reply with JSON only: {"queries":[{"heading":"short heading","sql":"SELECT ..."}]}.')
    plan = parse_json(await complete(os.getenv("AGENT_MODEL", "claude-haiku-5-5"), sys1, question, 700))
    secs: list[dict[str, Any]] = []
    for item in (plan.get("queries") or [])[:2]:
        if not isinstance(item, dict):
            continue
        try:
            cols, rows, total = db.run_select(_conn(), str(item.get("sql", "")), 40, set(tables))
        except Exception:  # noqa: BLE001
            continue
        secs.append({"heading": f"{board.AGENTS[aid].replace('AI ', '')}: {_plain(item.get('heading')) or 'Data'}", "columns": cols,
                     "rows": [["" if v is None else v for v in r] for r in rows], "truncated": total > 40, "total": total})
    if not secs:
        return {"id": aid, "sections": [], "comment": "No data available for this period."}
    digest = "\n\n".join(f"{s['heading']}\n" + " | ".join(s["columns"]) + "\n" + "\n".join(" | ".join(str(v) for v in r) for r in s["rows"][:15]) for s in secs)
    comment = await complete(os.getenv("AGENT_MODEL", "claude-haiku-5-5"),
                             f"You are the {board.AGENTS[aid]}. Write 2 plain sentences for the monthly report: the key numbers and one point to watch. No markdown.",
                             f"Request: {question}\n\n{digest}", 250)
    return {"id": aid, "sections": secs, "comment": _plain(comment)}


async def build_review(question: str, complete: Complete) -> AsyncIterator[dict[str, Any]]:
    """Company-wide report: every department prepares its own section in parallel, the Super Agent compiles them."""
    import asyncio

    from . import board

    today = datetime.now()
    yield {"type": "started", "agents": list(board.AGENTS)}
    queue: asyncio.Queue = asyncio.Queue()

    async def one(aid: str) -> None:
        try:
            await queue.put((aid, await _department(aid, question, complete, today), None))
        except Exception as e:  # noqa: BLE001
            await queue.put((aid, None, e))

    tasks = [asyncio.create_task(one(a)) for a in board.AGENTS]
    parts: dict[str, dict[str, Any]] = {}
    try:
        for _ in board.AGENTS:
            aid, res, err = await queue.get()
            if isinstance(err, llm.LLMError):
                yield {"type": "error", "message": str(err)}
                return
            if err is not None or res is None:
                res = {"id": aid, "sections": [], "comment": "Could not prepare this section."}
            parts[aid] = res
            n = sum(len(s["rows"]) for s in res["sections"])
            yield {"type": "agent", "id": aid, "stance": "agree", "say": f"Section ready ({n} rows)" if n else "No data for this period", "reason": res["comment"]}
    finally:
        for t in tasks:
            t.cancel()
    yield {"type": "deciding"}
    notes = "\n".join(f"- {board.AGENTS[a]}: {p['comment']}" for a, p in parts.items())
    summary = await complete(os.getenv("CHAIR_MODEL", "claude-sonnet-5-5"),
                             "You are the Super Agent of " + db.COMPANY + ". Seven department heads sent their notes for the requested report. Write the executive summary: "
                             "3-4 plain sentences covering overall performance with the key numbers and the 2 biggest risks. No markdown, no bullet points.",
                             f"Request: {question}\n\nDepartment notes:\n{notes}", 500)
    sections: list[dict[str, Any]] = [{"heading": "Department summaries", "columns": ["Department", "Summary"],
                                       "rows": [[board.AGENTS[a].replace("AI ", ""), p["comment"]] for a, p in parts.items()], "truncated": False, "total": len(parts)}]
    for a in board.AGENTS:
        sections += parts[a]["sections"]
    rid = uuid.uuid4().hex[:12]
    rep = {"id": rid, "title": "Monthly Business Review", "summary": _plain(summary), "sections": sections, "question": question, "created": time.time()}
    _REPORTS[rid] = rep
    yield {"type": "report", **{k: rep[k] for k in ("id", "title", "summary", "sections")}, "pdf": f"/api/report/{rid}.pdf"}
