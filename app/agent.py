"""Gemini-powered agent loop over the FastMCP tool registry.

Two-phase design:

  Phase 1 — PLAN
    Model has data tools (fetch_shows, watchlist) and one terminal tool
    `propose_ui(widget, args, reasoning)`. Render tools are NOT exposed.
    Model must call propose_ui exactly once when ready to draw.

  Phase 2 — RENDER
    Server validates the plan and executes the chosen render_* tools.

Public surface:
    Session(...).turn(text)  → {"reply", "html", "tool_calls", "plan"}
    Session.clear()
"""
from __future__ import annotations

import json
import logging
import os
from typing import Any

from google import genai
from google.genai import types as gtypes

from app.mcp_server import mcp

log = logging.getLogger("agent")


def _short(v, n=140):
    s = str(v)
    return s if len(s) <= n else s[:n - 1] + "…"


# Names of the render tools (Phase 2). Anything else proposed = invalid plan.
RENDER_TOOLS = {
    "render_show_grid",
    "render_show_table",
    "render_show_detail",
    "render_bar_chart_ratings",
    "render_pie_chart_genres",
    "render_line_chart_premiered",
    "render_metric_dashboard",
    "render_quiz",
    "render_counter",
    "render_rating_filter",
    "render_toggle_summaries",
    "render_accordion_faq",
    "render_message",
}

# Tools the model can call directly during Phase 1.
DATA_TOOLS = {"suggest_show_names", "fetch_shows", "watchlist"}

# Virtual tool the model uses to declare its render plan and end Phase 1.
PROPOSE_UI = "propose_ui"


SYSTEM_PROMPT = f"""You are the agent inside a TV-show watchlist app. Your job has TWO phases.

═══════════ PHASE 1 — GATHER & PLAN ═══════════

You have these data tools you can call freely:
  • suggest_show_names(query, count) — IMPORTANT. fetch_shows is NAME-based,
    so a query like "drama" returns shows whose TITLE contains "drama" (junk).
    For ANY genre/mood/semantic query ("drama", "shows like Breaking Bad",
    "top crime thrillers"), call suggest_show_names FIRST to get a list of
    real titles, then call fetch_shows on each title individually. Skip this
    tool ONLY when the user gave you an exact title.
  • fetch_shows(query, limit) — search TVMaze by name. Best when the query
    is already a specific show title.
  • watchlist(action, show?, show_id?) — action ∈ {{list, add, remove, clear}}.
      For "add" you must pass the FULL show dict you got from fetch_shows.

When you have all the data you need, call the SINGLE terminal tool:

  propose_ui(widgets=[...], reasoning="...")

…where `widgets` is a LIST of one or more widget specs (rendered top-to-bottom
in the dynamic panel). Each item is:
  {{"widget": "render_xxx", "args": {{ ... }}}}

Available widgets and their arg shapes:

  STATIC:
  - render_show_grid          args: {{"shows": [...], "title": "..."}}
  - render_show_table         args: {{"shows": [...], "title": "..."}}
  - render_show_detail        args: {{"show": {{...}}}}
  - render_bar_chart_ratings  args: {{"shows": [...], "title": "..."}}
  - render_pie_chart_genres   args: {{"shows": [...], "title": "..."}}
  - render_line_chart_premiered args: {{"shows": [...], "title": "..."}}
  - render_metric_dashboard   args: {{"shows": [...], "title": "..."}}
  - render_message            args: {{"title": "...", "body_markdown": "..."}}

  INTERACTIVE (use these whenever the user wants something they can poke at):
  - render_quiz               args: {{"topic": "...", "questions": [
                                   {{"question": "...", "choices": ["...","..."],
                                     "answer": "<verbatim text of the correct choice>",
                                     "explanation": "..."}}, ...]}}
                              CRITICAL: `answer` MUST be the EXACT, VERBATIM text of
                              one of the strings in `choices` (not "A"/"B"/"C"/"D" —
                              models routinely shuffle the letter and the choice).
                              Example:
                                choices: ["Albuquerque, NM", "Phoenix, AZ", ...]
                                answer:  "Albuquerque, NM"   ← copy-paste the string
                              The widget itself derives the letter at render time.
                              (Buttons reveal correct/incorrect feedback live.)
  - render_counter            args: {{"label": "...", "start": int, "step": int}}
                              (+ / − / Reset. Good for "episodes watched".)
  - render_rating_filter      args: {{"shows": [...], "title": "..."}}
                              (Slider sets a min-rating threshold over a table.)
  - render_toggle_summaries   args: {{"shows": [...], "title": "..."}}
                              (Switch hides/shows the summary text on cards.)
  - render_accordion_faq      args: {{"items": [{{"title": "...", "body": "markdown"}}, ...],
                                       "title": "..."}}
                              (Collapsible sections — great for ranked lists,
                              episode notes, FAQ-style breakdowns.)

  reasoning: 1–2 sentences explaining your widget choice(s).

═══════════ PHASE 2 — RENDER ═══════════
The server stacks every widget in your list into ONE Prefab page. Do NOT call
render_* tools yourself — they are not exposed. Only `propose_ui`.

═══════════ HARD RULES ═══════════
  1. Call propose_ui EXACTLY ONCE per turn, at the end.
  2. If the user asks for MULTIPLE views in one message ("show as a table AND
     bar-chart their ratings"), include EACH as a separate item in `widgets`,
     IN THE ORDER THE USER ASKED. Do not collapse to a single widget.
  3. If the user asks for one thing, the list has one item.
  4. Widget choice rules of thumb:
       "bar chart"        → render_bar_chart_ratings
       "pie chart" / "genre breakdown" → render_pie_chart_genres
       "line chart"       → render_line_chart_premiered
       "table"            → render_show_table
       "dashboard" / "overview" → render_metric_dashboard
       "quiz"             → render_quiz (write 4–6 A/B/C/D questions yourself)
       single-show detail → render_show_detail
       generic listing    → render_show_grid
       text-only / errors → render_message
  5. If the user said "add to my watchlist", actually call watchlist(add) for
     each show first, then propose the UI.
  6. The args you pass to each widget are forwarded verbatim — use the show
     dicts you got from fetch_shows / watchlist as-is.
"""


# ─────────────────── schema sanitizer ─────────


def _sanitize_schema(schema: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(schema, dict):
        return schema
    out: dict[str, Any] = {}
    for k, v in schema.items():
        if k in ("additionalProperties", "$schema", "$defs", "title"):
            continue
        if k == "anyOf":
            non_null = [s for s in v if s.get("type") != "null"]
            has_null = any(s.get("type") == "null" for s in v)
            if len(non_null) == 1:
                inner = _sanitize_schema(non_null[0])
                if has_null:
                    inner["nullable"] = True
                out.update(inner)
            else:
                out["anyOf"] = [_sanitize_schema(s) for s in non_null]
                if has_null:
                    out["nullable"] = True
            continue
        if k == "properties" and isinstance(v, dict):
            out[k] = {pk: _sanitize_schema(pv) for pk, pv in v.items()}
            continue
        if k == "items" and isinstance(v, dict):
            out[k] = _sanitize_schema(v)
            continue
        if k == "default":
            continue
        out[k] = v
    return out


def _propose_ui_decl() -> gtypes.FunctionDeclaration:
    return gtypes.FunctionDeclaration(
        name=PROPOSE_UI,
        description=(
            "TERMINAL tool. Call exactly once when ready to display the dynamic panel. "
            "Supply a LIST of widget specs that will be stacked top-to-bottom in the panel. "
            "If the user asked for several views in one message (e.g. 'table AND bar chart'), "
            "include each as a separate item in the widgets list, in user-asked order."
        ),
        parameters={
            "type": "object",
            "properties": {
                "widgets": {
                    "type": "array",
                    "description": "Ordered list of widgets to stack in the dynamic panel.",
                    "items": {
                        "type": "object",
                        "properties": {
                            "widget": {
                                "type": "string",
                                "enum": sorted(RENDER_TOOLS),
                                "description": "Name of the render_* widget.",
                            },
                            "args": {
                                "type": "object",
                                "description": "Keyword args for that widget. See system prompt.",
                            },
                        },
                        "required": ["widget", "args"],
                    },
                },
                "reasoning": {
                    "type": "string",
                    "description": "1–2 sentences explaining your widget choice(s).",
                },
            },
            "required": ["widgets", "reasoning"],
        },
    )


# ─────────────────────────── session ──────────────────────────


class Session:
    def __init__(self, session_id: str, *, client: genai.Client, model: str):
        self.id = session_id
        self.client = client
        self.model = model
        self.history: list[gtypes.Content] = []
        self.transcript: list[dict[str, Any]] = []
        self.tool_log: list[dict[str, Any]] = []
        self.last_html: str | None = None
        self._phase1_tools: list[gtypes.Tool] | None = None
        self._tool_index: dict[str, Any] = {}

    async def _ensure_tools(self) -> list[gtypes.Tool]:
        if self._phase1_tools is not None:
            return self._phase1_tools
        decls = []
        for t in await mcp.list_tools():
            self._tool_index[t.name] = t
            if t.name in DATA_TOOLS:
                decls.append(gtypes.FunctionDeclaration(
                    name=t.name,
                    description=(t.description or "").strip()[:1024],
                    parameters=_sanitize_schema(t.parameters or {"type": "object", "properties": {}}),
                ))
        decls.append(_propose_ui_decl())
        self._phase1_tools = [gtypes.Tool(function_declarations=decls)]
        return self._phase1_tools

    async def _exec_tool(self, name: str, args: dict[str, Any]) -> Any:
        tool = self._tool_index.get(name)
        if tool is None:
            return {"error": f"Unknown tool {name!r}"}
        try:
            result = await tool.run(args)
        except Exception as e:
            log.exception("tool %s failed", name)
            return {"error": f"{type(e).__name__}: {e}"}
        sc = getattr(result, "structured_content", None)
        if sc is not None:
            return sc
        content = getattr(result, "content", None)
        if content:
            try:
                txt = getattr(content[0], "text", None)
                if txt:
                    try:
                        return json.loads(txt)
                    except json.JSONDecodeError:
                        return txt
            except Exception:
                pass
        return result

    def clear(self) -> None:
        self.history.clear()
        self.transcript.clear()
        self.tool_log.clear()
        self.last_html = None

    # ────────── phase 2: server-side render ──────────
    def _execute_plan(self, widgets_list: list[dict[str, Any]]) -> tuple[str | None, str | None]:
        """Compose all widgets in `widgets_list` into ONE PrefabApp page.

        widgets_list: [{"widget": "render_xxx", "args": {...}}, ...]
        """
        if not widgets_list:
            return None, "Plan contained no widgets."
        # Validate widget names; let widgets.compose render an inline error
        # for any unknown ones so the rest still draw.
        from app import widgets as W
        try:
            html = W.compose(widgets_list)
        except Exception as e:
            return None, f"compose() failed: {type(e).__name__}: {e}"
        return html, None

    # ────────── main turn ──────────
    async def turn(self, user_text: str, *, max_steps: int = 8) -> dict[str, Any]:
        tools = await self._ensure_tools()
        self.transcript.append({"role": "user", "text": user_text})
        self.history.append(gtypes.Content(role="user", parts=[gtypes.Part(text=user_text)]))

        config = gtypes.GenerateContentConfig(
            tools=tools,
            system_instruction=SYSTEM_PROMPT,
            temperature=0.4,
        )

        text_reply_parts: list[str] = []
        turn_tool_calls: list[dict[str, Any]] = []
        plan: dict[str, Any] | None = None
        new_html: str | None = None

        log.info("┌─ turn[%s] user: %s", self.id, _short(user_text))
        log.info("│  PHASE 1 — gather + plan")

        for step in range(max_steps):
            log.info("│  step %d: calling %s …", step + 1, self.model)
            resp = self.client.models.generate_content(
                model=self.model, contents=self.history, config=config,
            )
            cand = resp.candidates[0] if resp.candidates else None
            if cand is None or cand.content is None:
                log.info("│  (no candidate, breaking)")
                break
            self.history.append(cand.content)
            parts = cand.content.parts or []

            fn_calls = [p.function_call for p in parts if getattr(p, "function_call", None)]
            for tx in (p.text for p in parts if getattr(p, "text", None)):
                if tx:
                    text_reply_parts.append(tx)
                    log.info("│  model text: %s", _short(tx))

            if not fn_calls:
                log.info("│  no more tool calls — done.")
                break

            response_parts: list[gtypes.Part] = []
            saw_propose = False
            for fc in fn_calls:
                args = dict(fc.args or {})
                log.info("│  → tool: %s args=%s", fc.name, _short(args, 200))

                if fc.name == PROPOSE_UI:
                    raw_widgets = args.get("widgets") or []
                    # Defensive: also accept legacy single-widget shape
                    if not raw_widgets and args.get("widget"):
                        raw_widgets = [{"widget": args["widget"], "args": args.get("args") or {}}]
                    # Normalize each item
                    norm_widgets = []
                    for w in raw_widgets:
                        if isinstance(w, dict) and w.get("widget"):
                            norm_widgets.append({"widget": w["widget"], "args": w.get("args") or {}})
                    plan = {
                        "widgets": norm_widgets,
                        "reasoning": args.get("reasoning") or "",
                    }
                    names = [w["widget"] for w in norm_widgets]
                    log.info("│  ★ PLAN: %d widget(s) %s — %s",
                             len(norm_widgets), names, _short(plan["reasoning"], 120))
                    summary = f"propose_ui → [{', '.join(names) or '∅'}]"
                    turn_tool_calls.append({"name": PROPOSE_UI, "summary": summary,
                                            "reasoning": plan["reasoning"]})
                    self.tool_log.append({"name": PROPOSE_UI, "summary": summary})
                    response_parts.append(gtypes.Part(function_response=gtypes.FunctionResponse(
                        name=PROPOSE_UI,
                        response={"ok": True, "note": "Plan accepted. Server will render."},
                    )))
                    saw_propose = True
                    continue

                if fc.name in RENDER_TOOLS:
                    # Defensive: model tried to call render_* directly. Reject.
                    log.warning("│  rejecting direct render call: %s", fc.name)
                    response_parts.append(gtypes.Part(function_response=gtypes.FunctionResponse(
                        name=fc.name,
                        response={"error": f"{fc.name} is not callable. Use propose_ui(widget={fc.name!r}, args=...)."},
                    )))
                    continue

                result = await self._exec_tool(fc.name, args)
                log.info("│  ← result: %s", _short(result, 200))
                summary = self._summarize_tool_call(fc.name, args, result)
                turn_tool_calls.append({"name": fc.name, "summary": summary})
                self.tool_log.append({"name": fc.name, "summary": summary})
                response_parts.append(gtypes.Part(function_response=gtypes.FunctionResponse(
                    name=fc.name,
                    response=result if isinstance(result, dict) else {"result": result},
                )))

            self.history.append(gtypes.Content(role="user", parts=response_parts))
            if saw_propose:
                break  # Phase 1 complete

        # ─── PHASE 2 ───
        log.info("│  PHASE 2 — render")
        if plan is not None:
            new_html, plan_error = self._execute_plan(plan["widgets"])
            if plan_error:
                log.warning("│  plan failed: %s", plan_error)
                from app import widgets
                new_html = widgets.message(
                    "Render error",
                    f"Plan widgets: `{[w['widget'] for w in plan['widgets']]}`\n\n"
                    f"**Error:** {plan_error}\n\n"
                    f"**Reasoning was:** {plan['reasoning']}",
                )
            else:
                log.info("│  ✓ composed %d widget(s) (%d bytes)",
                         len(plan["widgets"]), len(new_html or ""))
        else:
            log.warning("│  model never called propose_ui — falling back to message panel")
            from app import widgets
            new_html = widgets.message(
                "No widget proposed",
                "\n".join(text_reply_parts) or "_(model returned no content)_"
            )

        if new_html is not None:
            self.last_html = new_html

        reply = "\n".join(p.strip() for p in text_reply_parts if p.strip()) or ""
        self.transcript.append({
            "role": "assistant",
            "text": reply,
            "tool_calls": turn_tool_calls,
            "plan": plan,
        })
        plan_names = [w["widget"] for w in plan["widgets"]] if plan else None
        log.info("└─ turn done. tool_calls=%d plan=%s", len(turn_tool_calls), plan_names)

        return {
            "reply": reply,
            "html": new_html,
            "tool_calls": turn_tool_calls,
            "plan": plan,
            "transcript": self.transcript,
        }

    @staticmethod
    def _summarize_tool_call(name: str, args: dict[str, Any], result: Any) -> str:
        if name == "fetch_shows":
            return f"fetch_shows(query={args.get('query')!r}) → {len(result) if isinstance(result, list) else '?'} shows"
        if name == "watchlist":
            n = len(result.get("items", [])) if isinstance(result, dict) else "?"
            return f"watchlist({args.get('action')}) → {n} items"
        return name


def make_client() -> tuple[genai.Client, str]:
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is not set. Copy .env.example to .env and fill it in.")
    model = os.environ.get("GEMINI_MODEL", "gemini-2.0-flash")
    return genai.Client(api_key=api_key), model
