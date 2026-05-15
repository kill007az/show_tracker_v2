"""FastMCP server.

Exposes:
  Data tools:
    - suggest_show_names: brainstorm real titles from a vague query
    - fetch_shows: search TVMaze by title
    - watchlist: CRUD on watchlist.json
  Render tools: see RENDER_TOOLS in app/agent.py.
"""
from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Any

import httpx
from fastmcp import FastMCP

from app import widgets

log = logging.getLogger("mcp_server")

ROOT = Path(__file__).resolve().parent.parent
WATCHLIST_PATH = ROOT / "watchlist.json"

mcp = FastMCP("watchlist-tracker")


# ───────────────────────────── helpers ──────────────────────────────


def _load_watchlist() -> list[dict[str, Any]]:
    if not WATCHLIST_PATH.exists():
        return []
    try:
        return json.loads(WATCHLIST_PATH.read_text(encoding="utf-8") or "[]")
    except json.JSONDecodeError:
        return []


def _save_watchlist(items: list[dict[str, Any]]) -> None:
    WATCHLIST_PATH.write_text(json.dumps(items, indent=2), encoding="utf-8")


def _normalize_show(raw: dict[str, Any]) -> dict[str, Any]:
    """TVMaze show -> compact dict."""
    image = (raw.get("image") or {}).get("medium") if isinstance(raw.get("image"), dict) else None
    return {
        "id": raw.get("id"),
        "name": raw.get("name"),
        "rating": (raw.get("rating") or {}).get("average") if isinstance(raw.get("rating"), dict) else None,
        "genres": raw.get("genres") or [],
        "status": raw.get("status"),
        "premiered": raw.get("premiered"),
        "summary": raw.get("summary"),
        "image": image,
        "url": raw.get("url"),
    }


# ───────────────────────────── data tools ──────────────────────────


_genai_client = None


def _get_genai():
    global _genai_client
    if _genai_client is None:
        from google import genai
        api_key = os.environ.get("GEMINI_API_KEY")
        if not api_key:
            raise RuntimeError("GEMINI_API_KEY not set")
        _genai_client = genai.Client(api_key=api_key)
    return _genai_client


@mcp.tool
async def suggest_show_names(query: str, count: int = 6) -> list[str]:
    """Brainstorm real TV-show TITLES that match a vague/semantic query.

    TVMaze's /search is name-based — searching "drama" returns shows whose
    title literally contains "drama". Use THIS tool first to convert a vague
    query like "drama", "dark crime thrillers", "shows like Breaking Bad"
    into a list of actual show titles. Then call fetch_shows on each title
    to retrieve TVMaze metadata.

    Args:
        query: free-text description of the kind of shows the user wants.
        count: how many titles to brainstorm (1–12).

    Returns:
        List of show title strings.
    """
    count = max(1, min(int(count), 12))
    model = os.environ.get("GEMINI_MODEL", "gemini-2.0-flash")
    prompt = (
        f"Suggest {count} real, well-known TV show titles that best match this description: "
        f"\"{query}\". Reply with EXACTLY a JSON array of strings, no markdown, no commentary. "
        f"Example: [\"Breaking Bad\", \"Mad Men\", \"The Wire\"]"
    )
    try:
        client = _get_genai()
        resp = client.models.generate_content(model=model, contents=prompt)
        text = (resp.text or "").strip()
        # Strip code fences if present
        if text.startswith("```"):
            text = text.strip("`")
            text = text.split("\n", 1)[1] if "\n" in text else text
            text = text.rsplit("```", 1)[0]
        # Find first [ ... ]
        i, j = text.find("["), text.rfind("]")
        if i != -1 and j != -1:
            text = text[i:j + 1]
        names = json.loads(text)
        if not isinstance(names, list):
            return []
        return [str(n).strip() for n in names if str(n).strip()][:count]
    except Exception as e:
        log.warning("suggest_show_names failed: %s", e)
        return []


@mcp.tool
async def fetch_shows(query: str, limit: int = 10) -> list[dict[str, Any]]:
    """Search TV shows on TVMaze.

    Args:
        query: free-text search (show title, genre word, actor, etc.)
        limit: max number of results to return (default 10, max 30)
    Returns:
        List of normalized show dicts: id, name, rating, genres, status, premiered, summary, image.
    """
    limit = max(1, min(int(limit), 30))
    async with httpx.AsyncClient(timeout=20.0) as client:
        r = await client.get("https://api.tvmaze.com/search/shows", params={"q": query})
        r.raise_for_status()
        data = r.json()
    return [_normalize_show(item["show"]) for item in data[:limit]]


@mcp.tool
def watchlist(action: str, show: dict[str, Any] | None = None, show_id: int | None = None) -> dict[str, Any]:
    """CRUD on the local watchlist (watchlist.json).

    Args:
        action: one of "list", "add", "remove", "clear".
        show: full show dict (required for "add"). Should contain id+name at minimum.
        show_id: TVMaze id (required for "remove").

    Returns:
        {"items": [...current watchlist...], "message": "..."}.
    """
    items = _load_watchlist()
    action = action.lower().strip()

    if action == "list":
        return {"items": items, "message": f"{len(items)} item(s) in watchlist."}

    if action == "add":
        if not show or not show.get("id"):
            return {"items": items, "message": "ERROR: 'show' with an 'id' is required to add."}
        if any(int(s.get("id", -1)) == int(show["id"]) for s in items):
            return {"items": items, "message": f"Already in watchlist: {show.get('name')}"}
        items.append(show)
        _save_watchlist(items)
        return {"items": items, "message": f"Added: {show.get('name')}"}

    if action == "remove":
        if show_id is None:
            return {"items": items, "message": "ERROR: 'show_id' required to remove."}
        new_items = [s for s in items if int(s.get("id", -1)) != int(show_id)]
        _save_watchlist(new_items)
        return {"items": new_items, "message": f"Removed id={show_id} ({len(items) - len(new_items)} item(s))."}

    if action == "clear":
        _save_watchlist([])
        return {"items": [], "message": "Watchlist cleared."}

    return {"items": items, "message": f"ERROR: unknown action {action!r}. Use list/add/remove/clear."}


# ───────────────────────────── render tools ────────────────────────
# Each render tool returns {"html": "...", "kind": "..."} — the host pulls
# the HTML and pushes it into the dynamic-side iframe.


@mcp.tool
def render_show_grid(shows: list[dict[str, Any]], title: str = "Shows") -> dict[str, str]:
    """Render a responsive grid of show cards (poster, title, rating, summary)."""
    return {"kind": "show_grid", "html": widgets.show_grid(shows, title)}


@mcp.tool
def render_show_table(shows: list[dict[str, Any]], title: str = "Shows") -> dict[str, str]:
    """Render a sortable, searchable table of shows."""
    return {"kind": "show_table", "html": widgets.show_table(shows, title)}


@mcp.tool
def render_show_detail(show: dict[str, Any]) -> dict[str, str]:
    """Render a single-show detail page (image + metadata + summary)."""
    return {"kind": "show_detail", "html": widgets.show_detail(show)}


@mcp.tool
def render_bar_chart_ratings(shows: list[dict[str, Any]], title: str = "Show Ratings") -> dict[str, str]:
    """Render a bar chart of show ratings."""
    return {"kind": "bar_chart", "html": widgets.ratings_bar_chart(shows, title)}


@mcp.tool
def render_pie_chart_genres(shows: list[dict[str, Any]], title: str = "Genre Distribution") -> dict[str, str]:
    """Render a pie chart of genre distribution across the given shows."""
    return {"kind": "pie_chart", "html": widgets.genre_pie_chart(shows, title)}


@mcp.tool
def render_line_chart_premiered(shows: list[dict[str, Any]], title: str = "Ratings Over Time") -> dict[str, str]:
    """Render a line chart of rating vs premiere date."""
    return {"kind": "line_chart", "html": widgets.ratings_line_chart(shows, title)}


@mcp.tool
def render_metric_dashboard(shows: list[dict[str, Any]], title: str = "Watchlist Overview") -> dict[str, str]:
    """Render a KPI dashboard (totals, average rating, top show) plus a table."""
    return {"kind": "metric_dashboard", "html": widgets.metric_dashboard(shows, title)}


@mcp.tool
def render_quiz(topic: str, questions: list[dict[str, Any]]) -> dict[str, str]:
    """Render an INTERACTIVE multi-question quiz with clickable A/B/C/D buttons.
    Each question = {question, choices:[...], answer:'A'|'B'|..., explanation?}.
    Clicking a choice instantly reveals correct/incorrect feedback (client-side state)."""
    return {"kind": "quiz", "html": widgets.quiz_widget(topic=topic, questions=questions)}


@mcp.tool
def render_counter(label: str = "Counter", start: int = 0, step: int = 1) -> dict[str, str]:
    """Render an interactive counter widget with +/- buttons and a Reset.
    Good for "episodes watched" trackers or any tally the user wants to maintain."""
    return {"kind": "counter", "html": widgets.counter_widget(label=label, start=start, step=step)}


@mcp.tool
def render_rating_filter(shows: list[dict[str, Any]], title: str = "Filter by Rating") -> dict[str, str]:
    """Render a slider-controlled show table. The slider sets a min-rating threshold (live)."""
    return {"kind": "rating_filter", "html": widgets.rating_filter_widget(shows=shows, title=title)}


@mcp.tool
def render_toggle_summaries(shows: list[dict[str, Any]], title: str = "Show Summaries") -> dict[str, str]:
    """Render a grid of show cards with a Switch that toggles summary visibility for all of them at once."""
    return {"kind": "toggle_summaries", "html": widgets.toggle_summaries_widget(shows=shows, title=title)}


@mcp.tool
def render_accordion_faq(items: list[dict[str, Any]], title: str = "Notes") -> dict[str, str]:
    """Render a collapsible accordion. Each item = {title, body (markdown)}.
    Useful for episode-by-episode notes, FAQs, ranked lists with details, etc."""
    return {"kind": "accordion_faq", "html": widgets.accordion_faq_widget(items=items, title=title)}


@mcp.tool
def render_message(title: str, body_markdown: str) -> dict[str, str]:
    """Render a plain message panel (markdown body) for status / no-results / explanations."""
    return {"kind": "message", "html": widgets.message(title, body_markdown)}
