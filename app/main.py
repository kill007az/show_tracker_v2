"""FastAPI host.

GET  /            → static shell (sidebar + dynamic iframe + chat input)
GET  /static/*    → static assets
POST /chat        → run one agent turn; returns {reply, html, tool_calls, transcript}
POST /clear       → wipe the session (history + dynamic side)
GET  /current     → return last-rendered HTML (for the dynamic iframe srcdoc)
"""
from __future__ import annotations

import logging
import sys
from pathlib import Path

from dotenv import load_dotenv

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s | %(message)s",
    datefmt="%H:%M:%S",
    stream=sys.stdout,
    force=True,
)
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("google_genai").setLevel(logging.WARNING)
from fastapi import FastAPI
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

load_dotenv()

from app.agent import Session, make_client  # noqa: E402
from app import widgets  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
STATIC_DIR = ROOT / "static"

app = FastAPI(title="Watchlist MCP Host")
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

_client, _model = make_client()
SESSION = Session(session_id="default", client=_client, model=_model)
SESSION.last_html = widgets.empty_state()


class ChatIn(BaseModel):
    message: str


@app.get("/", response_class=HTMLResponse)
def index() -> str:
    return (STATIC_DIR / "index.html").read_text(encoding="utf-8")


@app.get("/current", response_class=HTMLResponse)
def current() -> str:
    return SESSION.last_html or widgets.empty_state()


@app.post("/chat")
async def chat(body: ChatIn):
    result = await SESSION.turn(body.message)
    return JSONResponse({
        "reply": result["reply"],
        "tool_calls": result["tool_calls"],
        "transcript": SESSION.transcript,
        "has_html": result["html"] is not None,
    })


@app.post("/clear")
def clear():
    from app.mcp_server import _save_watchlist
    SESSION.clear()
    _save_watchlist([])
    SESSION.last_html = widgets.empty_state()
    return {"ok": True}


@app.get("/transcript")
def transcript():
    return {"transcript": SESSION.transcript, "tool_log": SESSION.tool_log}
