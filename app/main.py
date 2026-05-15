"""FastAPI host — Shiny Pokémon Hunt Tracker.

GET  /                              static shell (sidebar + iframe)
GET  /static/*                      static assets
POST /chat                          one agent turn → {reply, html, plan, transcript}
POST /clear                         wipe session + hunts + dex
GET  /current                       last-rendered Prefab HTML
GET  /transcript                    replay current session

Live counter endpoints (called from inside the Prefab iframe via Fetch):
POST /api/hunts/{hunt_id}/increment   body: {"count": int}  → {"encounter_count": int}
POST /api/hunts/{hunt_id}/set_count   body: {"count": int}  → {"encounter_count": int}
POST /api/hunts/{hunt_id}/complete    body: {}             → moves to dex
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

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

load_dotenv()

from app.agent import Session, make_client  # noqa: E402
from app import widgets  # noqa: E402
from app.mcp_server import (  # noqa: E402
    _load_hunts, _save_hunts, _load_dex, _save_dex,
)

ROOT = Path(__file__).resolve().parent.parent
STATIC_DIR = ROOT / "static"

app = FastAPI(title="Shiny Dex MCP Host")
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

_client, _model = make_client()
SESSION = Session(session_id="default", client=_client, model=_model)
SESSION.last_html = widgets.empty_state()


# ──────────────────── shell + chat ─────────────────────────────────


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
        "plan": result.get("plan"),
        "has_html": result["html"] is not None,
    })


@app.post("/clear")
def clear():
    SESSION.clear()
    _save_hunts([])
    _save_dex([])
    SESSION.last_html = widgets.empty_state()
    return {"ok": True}


@app.get("/transcript")
def transcript():
    return {"transcript": SESSION.transcript, "tool_log": SESSION.tool_log}


# ──────────────────── live counter endpoints ───────────────────────


class CountBody(BaseModel):
    count: int = 1


def _find_hunt_idx(hunt_id: int) -> tuple[list, int]:
    hunts = _load_hunts()
    idx = next((i for i, h in enumerate(hunts) if int(h.get("id", -1)) == int(hunt_id)), -1)
    if idx == -1:
        raise HTTPException(status_code=404, detail=f"hunt {hunt_id} not found")
    return hunts, idx


@app.post("/api/hunts/{hunt_id}/increment")
def increment(hunt_id: int, body: CountBody):
    hunts, idx = _find_hunt_idx(hunt_id)
    h = hunts[idx]
    h["encounter_count"] = max(0, int(h.get("encounter_count", 0)) + int(body.count))
    _save_hunts(hunts)
    log = logging.getLogger("counter")
    log.info("hunt %s: %s → %d", hunt_id,
             ("+" + str(body.count)) if body.count >= 0 else str(body.count),
             h["encounter_count"])
    return {"hunt_id": hunt_id, "encounter_count": h["encounter_count"]}


@app.post("/api/hunts/{hunt_id}/set_count")
def set_count(hunt_id: int, body: CountBody):
    hunts, idx = _find_hunt_idx(hunt_id)
    hunts[idx]["encounter_count"] = max(0, int(body.count))
    _save_hunts(hunts)
    return {"hunt_id": hunt_id, "encounter_count": hunts[idx]["encounter_count"]}


@app.post("/api/hunts/{hunt_id}/complete")
def complete(hunt_id: int):
    import time
    hunts, idx = _find_hunt_idx(hunt_id)
    h = hunts[idx]
    caught = {
        "pokemon": h["pokemon"],
        "method": h.get("method"),
        "game": h.get("game"),
        "encounters_taken": int(h.get("encounter_count", 0)),
        "caught_at": int(time.time()),
        "notes": h.get("notes", ""),
        "sprite_shiny": h.get("sprite_shiny"),
    }
    dex = _load_dex()
    dex.append(caught)
    _save_dex(dex)
    hunts.pop(idx)
    _save_hunts(hunts)
    logging.getLogger("counter").info("✨ caught shiny %s after %d encounters",
                                       caught["pokemon"], caught["encounters_taken"])
    return {"caught": caught, "remaining_hunts": len(hunts)}
