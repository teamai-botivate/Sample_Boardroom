from __future__ import annotations

import json
import time
from collections import defaultdict, deque
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

from . import board, db, llm, report

app = FastAPI(title="AI Boardroom demo")
STATIC = Path(__file__).resolve().parent.parent / "static"
_hits: dict[str, deque] = defaultdict(deque)
LIMIT, WINDOW = 20, 3600  # questions per IP per hour (protects the API key)


def _allowed(ip: str) -> bool:
    q, now = _hits[ip], time.time()
    while q and now - q[0] > WINDOW:
        q.popleft()
    if len(q) >= LIMIT:
        return False
    q.append(now)
    return True


@app.get("/api/status")
async def status():
    return {"ready": bool(llm.api_key())}


@app.post("/api/ask")
async def ask(request: Request):
    try:
        question = str((await request.json()).get("question", "")).strip()[:300]
    except ValueError:
        question = ""
    ip = request.headers.get("x-forwarded-for", request.client.host if request.client else "?").split(",")[0].strip()
    if not question:
        return JSONResponse({"error": "empty question"}, status_code=400)
    if not llm.api_key():
        return JSONResponse({"error": "not configured"}, status_code=503)
    if not _allowed(ip):
        return JSONResponse({"error": "too many questions, try later"}, status_code=429)

    async def stream():
        async for ev in board.run_board(question):
            yield f"data: {json.dumps(ev)}\n\n"

    return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.get("/api/db")
async def db_overview():
    """Read-only view of the demo company database (fictional sample data)."""
    out = []
    for name, (cols, rows) in db.SCHEMA.items():
        out.append({"name": name, "description": db.DESCRIPTIONS.get(name, ""), "columns": [c.split()[0] for c in cols.split(", ")], "count": len(rows)})
    return {"company": db.COMPANY, "tables": out}


@app.get("/api/db/{table}")
async def db_table(table: str):
    if table not in db.SCHEMA:
        return JSONResponse({"error": "unknown table"}, status_code=404)
    cols, rows, _ = db.run_select(board._CONN, f"SELECT * FROM {table}", 500)
    return {"name": table, "columns": cols, "rows": rows}


@app.get("/api/report/{rid}.pdf")
async def report_pdf(rid: str):
    rep = report.get(rid)
    if not rep:
        return JSONResponse({"error": "report expired, please ask again"}, status_code=404)
    name = "".join(c if c.isalnum() else "_" for c in rep["title"])[:50] or "report"
    return Response(report.make_pdf(rep), media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="AutoRocket_{name}.pdf"'})


@app.get("/")
async def index():
    return FileResponse(STATIC / "index.html")


app.mount("/static", StaticFiles(directory=STATIC), name="static")
