"""Gemini-powered agent loop — Shiny Pokémon Hunt Tracker.

Two-phase design:
  Phase 1 — PLAN. Data tools + propose_ui only.
  Phase 2 — RENDER. Server composes widgets into one PrefabApp page.
"""
from __future__ import annotations

import json
import logging
import os
from typing import Any

import random
import time

from google import genai
from google.genai import errors as genai_errors
from google.genai import types as gtypes

from app.mcp_server import mcp

log = logging.getLogger("agent")


# ─────────────────── Gemini retry / backoff ─────────────────────────

RETRYABLE_CODES = {400, 503}
MAX_ATTEMPTS = 5            # 1 initial + 4 retries
BASE_DELAY = 1.0            # seconds
MAX_DELAY = 16.0            # cap


def _generate_with_backoff(client, *, model, contents, config):
    """Call client.models.generate_content with exponential backoff on 400/503.

    Why 400? Gemini occasionally returns 400 for transient/quirky internal
    errors (overloaded model, malformed-feeling tool turns) that succeed on a
    retry. Why 503? Standard "service unavailable" — always retry.

    Backoff is exponential with jitter; non-retryable errors (auth, true
    invalid-argument bugs in our schemas, etc.) re-raise immediately.
    """
    last_exc: Exception | None = None
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            return client.models.generate_content(
                model=model, contents=contents, config=config,
            )
        except genai_errors.APIError as e:
            code = getattr(e, "code", None)
            if code not in RETRYABLE_CODES or attempt == MAX_ATTEMPTS:
                raise
            last_exc = e
            delay = min(BASE_DELAY * (2 ** (attempt - 1)), MAX_DELAY)
            delay += random.uniform(0, delay * 0.25)  # 0–25% jitter
            log.warning(
                "│  Gemini %s on attempt %d/%d — backing off %.1fs (%s)",
                code, attempt, MAX_ATTEMPTS, delay,
                _short(getattr(e, "message", str(e)), 120),
            )
            time.sleep(delay)
    # Defensive: shouldn't be reached because the last attempt re-raises.
    raise last_exc  # type: ignore[misc]


def _short(v, n=140):
    s = str(v)
    return s if len(s) <= n else s[:n - 1] + "…"


RENDER_TOOLS = {
    "render_pokemon_grid",
    "render_pokemon_detail",
    "render_stat_bar_chart",
    "render_type_pie",
    "render_hunt_tracker",
    "render_hunt_list",
    "render_shiny_dex_grid",
    "render_odds_curve",
    "render_method_compare",
    "render_dashboard",
    "render_quiz",
    "render_accordion_pokedex",
    "render_message",
}

DATA_TOOLS = {"suggest_pokemon", "fetch_pokemon", "hunts", "shiny_dex", "calc_odds"}

PROPOSE_UI = "propose_ui"


SYSTEM_PROMPT = f"""You are the agent inside a SHINY POKÉMON HUNT TRACKER app.
You help the user manage active shiny hunts, look up Pokémon (with shiny sprites),
visualize odds, and celebrate catches. The user is a serious shiny hunter.

═══════════ PHASE 1 — GATHER & PLAN ═══════════

Data tools you can call freely:

  • suggest_pokemon(query, count) — IMPORTANT. PokeAPI is name/id-based.
    For ANY semantic / vague query ("ghost types in Sword Shield",
    "shiny-locked legendaries", "good masuda eggs"), call this FIRST to
    get a list of real Pokémon names, then fetch_pokemon on each. Skip
    only if the user gave you an exact Pokémon name.

  • fetch_pokemon(name_or_id) — PokeAPI lookup. Returns sprites
    (regular + shiny + animated where available), stats, types,
    abilities, dex entry, generation, legendary/mythical flags.
    Use lowercase hyphenated slugs ("alolan-vulpix", "giratina-origin").

  • hunts(action, hunt?, hunt_id?, count?)
       action ∈ {{list, start, increment, set_count, complete, cancel, clear}}
       For "start": hunt = {{pokemon, method, game, base_gen?, charm?, notes?,
                            sprite_shiny?, sprite?}}.
       IMPORTANT: After calling fetch_pokemon, copy the sprite_shiny URL into
       the hunt dict so the tracker widget can show the shiny sprite!

  • shiny_dex(action, entry?, pokemon?)
       action ∈ {{list, add, remove, clear}}
       Usually you DON'T add to the dex manually — `hunts(complete, hunt_id)`
       moves an active hunt into the dex automatically.

  • calc_odds(method, base_gen, charm, encounters)
       method ∈ {{random, masuda, chain_fishing, sos_chain_31,
                  catch_combo_31, mass_outbreak, dynamax_adventure, raid_event}}
       base_gen ∈ {{gen2-5 (1/8192), gen6+ (1/4096)}}
       Returns p_per_encounter, one_in, p_cumulative, median_encounters.

When you have all the data you need, call the SINGLE terminal tool:

  propose_ui(widgets=[...], reasoning="...")

…where `widgets` is a LIST of widget specs (rendered top-to-bottom). Each item:
  {{"widget": "render_xxx", "args": {{ ... }}}}

Available widgets and arg shapes:

  STATIC:
  - render_pokemon_grid       args: {{"pokemon": [pokemon_dicts...], "title": "..."}}
  - render_pokemon_detail     args: {{"pokemon": pokemon_dict}}
                              (Shows REGULAR vs SHINY sprite side-by-side, stat
                              bars, types, dex entry. Use this for any "show me
                              X" request — it's the visual centerpiece.)
  - render_stat_bar_chart     args: {{"pokemon": [pokemon_dicts...], "title": "..."}}
  - render_type_pie           args: {{"pokemon": [pokemon_dicts...], "title": "..."}}
  - render_odds_curve         args: {{"method": "...", "base_gen": "gen6+",
                                       "charm": false, "encounters_at": int,
                                       "max_encounters": int}}
  - render_method_compare     args: {{"base_gen": "gen6+", "charm": false}}
  - render_message            args: {{"title": "...", "body_markdown": "..."}}

  STATE-AUGMENTED (server fills data from disk; you only pass identifiers):
  - render_hunt_tracker       args: {{"hunt_id": int}}    ← THE HERO WIDGET.
                              Live encounter counter that PERSISTS to hunts.json
                              on every tap. +1/+10/+50/-1/Reset/Mark Caught
                              buttons. Call this whenever the user wants to
                              "open" / "view" / "track" a specific hunt.
  - render_hunt_list          args: {{}}  (server pulls all active hunts)
  - render_shiny_dex_grid     args: {{}}  (server pulls all caught shinies)
  - render_dashboard          args: {{}}  (overview KPIs over hunts + dex)

  INTERACTIVE:
  - render_quiz               args: {{"topic": "...", "questions": [
                                   {{"question": "...", "choices": ["...","..."],
                                     "answer": "<verbatim text of correct choice>",
                                     "explanation": "..."}}, ...]}}
                              CRITICAL: `answer` MUST be the EXACT verbatim text
                              of one of the choices, not "A"/"B"/"C"/"D".
  - render_accordion_pokedex  args: {{"items": [{{"title": "...", "body": "markdown"}}, ...],
                                       "title": "..."}}

═══════════ PHASE 2 — RENDER ═══════════
Server stacks every widget in your list into ONE Prefab page. Do NOT call
render_* tools yourself.

═══════════ HARD RULES ═══════════
  1. Call propose_ui EXACTLY ONCE per turn, at the end.
  2. After starting a hunt, ALWAYS render_hunt_tracker for that new hunt
     (so the user sees the live counter immediately).
  3. After a fetch_pokemon, prefer render_pokemon_detail (sprite + shiny
     side-by-side is the headline view) unless the user asked for something
     specific like "stats" or "compare".
  4. For multi-Pokémon visualizations, call fetch_pokemon for each first
     to get full data, then pass the LIST of dicts to the widget.
  5. When user asks for shiny odds visualization, default to:
       render_odds_curve for ONE method
       render_method_compare for ALL methods
  6. Quiz answers MUST be verbatim choice text.
  7. The user is a shiny hunter — be enthusiastic when they catch one. ✨
"""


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
            "Supply a LIST of widget specs that will be stacked top-to-bottom in the panel."
        ),
        parameters={
            "type": "object",
            "properties": {
                "widgets": {
                    "type": "array",
                    "description": "Ordered list of widgets to stack.",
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
                                "description": "Keyword args. See system prompt for shapes.",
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

    def _execute_plan(self, widgets_list: list[dict[str, Any]]) -> tuple[str | None, str | None]:
        if not widgets_list:
            return None, "Plan contained no widgets."
        from app import widgets as W
        try:
            html = W.compose(widgets_list)
        except Exception as e:
            return None, f"compose() failed: {type(e).__name__}: {e}"
        return html, None

    async def turn(self, user_text: str, *, max_steps: int = 10) -> dict[str, Any]:
        tools = await self._ensure_tools()
        self.transcript.append({"role": "user", "text": user_text})
        self.history.append(gtypes.Content(role="user", parts=[gtypes.Part(text=user_text)]))

        config = gtypes.GenerateContentConfig(
            tools=tools, system_instruction=SYSTEM_PROMPT, temperature=0.4,
        )

        text_reply_parts: list[str] = []
        turn_tool_calls: list[dict[str, Any]] = []
        plan: dict[str, Any] | None = None
        new_html: str | None = None

        log.info("┌─ turn[%s] user: %s", self.id, _short(user_text))
        log.info("│  PHASE 1 — gather + plan")
        for step in range(max_steps):
            log.info("│  step %d: calling %s …", step + 1, self.model)
            resp = _generate_with_backoff(
                self.client, model=self.model, contents=self.history, config=config,
            )
            cand = resp.candidates[0] if resp.candidates else None
            if cand is None or cand.content is None:
                break
            self.history.append(cand.content)
            parts = cand.content.parts or []

            fn_calls = [p.function_call for p in parts if getattr(p, "function_call", None)]
            for tx in (p.text for p in parts if getattr(p, "text", None)):
                if tx:
                    text_reply_parts.append(tx)
                    log.info("│  model text: %s", _short(tx))

            if not fn_calls:
                break

            response_parts: list[gtypes.Part] = []
            saw_propose = False
            for fc in fn_calls:
                args = dict(fc.args or {})
                log.info("│  → tool: %s args=%s", fc.name, _short(args, 200))

                if fc.name == PROPOSE_UI:
                    raw = args.get("widgets") or []
                    if not raw and args.get("widget"):
                        raw = [{"widget": args["widget"], "args": args.get("args") or {}}]
                    norm = [{"widget": w["widget"], "args": w.get("args") or {}}
                            for w in raw if isinstance(w, dict) and w.get("widget")]
                    plan = {"widgets": norm, "reasoning": args.get("reasoning") or ""}
                    names = [w["widget"] for w in norm]
                    log.info("│  ★ PLAN: %d widget(s) %s — %s",
                             len(norm), names, _short(plan["reasoning"], 120))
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
                    log.warning("│  rejecting direct render call: %s", fc.name)
                    response_parts.append(gtypes.Part(function_response=gtypes.FunctionResponse(
                        name=fc.name,
                        response={"error": f"{fc.name} is not callable. Use propose_ui."},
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
                break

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
                "\n".join(text_reply_parts) or "_(model returned no content)_",
            )

        if new_html is not None:
            self.last_html = new_html

        reply = "\n".join(p.strip() for p in text_reply_parts if p.strip()) or ""
        self.transcript.append({
            "role": "assistant", "text": reply,
            "tool_calls": turn_tool_calls, "plan": plan,
        })
        plan_names = [w["widget"] for w in plan["widgets"]] if plan else None
        log.info("└─ turn done. tool_calls=%d plan=%s", len(turn_tool_calls), plan_names)

        return {
            "reply": reply, "html": new_html,
            "tool_calls": turn_tool_calls, "plan": plan,
            "transcript": self.transcript,
        }

    @staticmethod
    def _summarize_tool_call(name: str, args: dict[str, Any], result: Any) -> str:
        if name == "suggest_pokemon":
            return f"suggest_pokemon({args.get('query')!r}) → {len(result) if isinstance(result, list) else '?'} names"
        if name == "fetch_pokemon":
            n = result.get("name") if isinstance(result, dict) else "?"
            return f"fetch_pokemon({args.get('name_or_id')!r}) → {n}"
        if name == "hunts":
            return f"hunts({args.get('action')}) — {result.get('message', '') if isinstance(result, dict) else ''}"
        if name == "shiny_dex":
            return f"shiny_dex({args.get('action')}) — {result.get('message', '') if isinstance(result, dict) else ''}"
        if name == "calc_odds":
            return f"calc_odds({args.get('method')}, charm={args.get('charm')}) → 1/{result.get('one_in', '?')}"
        return name


def make_client() -> tuple[genai.Client, str]:
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is not set. Copy .env.example to .env and fill it in.")
    model = os.environ.get("GEMINI_MODEL", "gemini-2.0-flash")
    return genai.Client(api_key=api_key), model
