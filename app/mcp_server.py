"""FastMCP server — Shiny Pokémon Hunt Tracker.

Data tools:
  - suggest_pokemon   : Gemini brainstorm: theme → list of Pokémon names
  - fetch_pokemon     : PokeAPI lookup (sprites incl. shiny, stats, types, dex entry)
  - hunts             : CRUD on hunts.json (active shiny hunts)
  - shiny_dex         : CRUD on shiny_dex.json (caught shinies)
  - calc_odds         : pure-math shiny odds calculator (handles charm/masuda/chains)

Render tools: see RENDER_TOOLS in app/agent.py.
"""
from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path
from typing import Any

import httpx
from fastmcp import FastMCP

from app import widgets

log = logging.getLogger("mcp_server")

ROOT = Path(__file__).resolve().parent.parent
HUNTS_PATH = ROOT / "hunts.json"
DEX_PATH = ROOT / "shiny_dex.json"

mcp = FastMCP("shiny-dex")


# ───────────────────────────── persistence helpers ──────────────────


def _load(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    try:
        return json.loads(path.read_text(encoding="utf-8") or "[]")
    except json.JSONDecodeError:
        return []


def _save(path: Path, items: list[dict[str, Any]]) -> None:
    path.write_text(json.dumps(items, indent=2), encoding="utf-8")


def _load_hunts() -> list[dict[str, Any]]:
    return _load(HUNTS_PATH)


def _save_hunts(items: list[dict[str, Any]]) -> None:
    _save(HUNTS_PATH, items)


def _load_dex() -> list[dict[str, Any]]:
    return _load(DEX_PATH)


def _save_dex(items: list[dict[str, Any]]) -> None:
    _save(DEX_PATH, items)


# ───────────────────────────── odds math (shared) ───────────────────

# Base shiny chances by generation
BASE_ODDS = {
    "gen2-5": 1 / 8192,
    "gen6+": 1 / 4096,
}

# Method-specific roll counts (extra "rolls per encounter" approach).
# Each roll has the base probability p; total chance = 1 - (1-p)^rolls.
METHOD_ROLLS = {
    "random":            1,    # base
    "masuda":            6,    # masuda method (foreign-language parents in egg)
    "chain_fishing":     20,   # X/Y; max bonus
    "sos_chain_31":      13,   # Sun/Moon SOS chain ≥ 31
    "catch_combo_31":    11,   # LGPE / Let's Go catch combo ≥ 31
    "mass_outbreak":     25,   # SV outbreak fully cleared (60+) — approx
    "dynamax_adventure": 1,    # 1/300 base — special-cased below
    "raid_event":        1,    # event-shiny rates — usually forced or 1/100
}

SHINY_CHARM_BONUS = 2  # +2 rolls when held


def compute_odds(
    method: str = "random",
    base: str = "gen6+",
    charm: bool = False,
) -> dict[str, Any]:
    """Return base/per-encounter/odds-string for a method config."""
    base = base if base in BASE_ODDS else "gen6+"
    method = method if method in METHOD_ROLLS else "random"
    p_base = BASE_ODDS[base]

    if method == "dynamax_adventure":
        rolls = SHINY_CHARM_BONUS + 1 if charm else 1
        p_each = 1 / 300
    else:
        rolls = METHOD_ROLLS[method] + (SHINY_CHARM_BONUS if charm else 0)
        p_each = p_base

    p_total = 1 - (1 - p_each) ** rolls
    return {
        "method": method,
        "base_gen": base,
        "charm": charm,
        "rolls": rolls,
        "p_per_encounter": p_total,
        "one_in": round(1 / p_total) if p_total > 0 else 0,
        "p_base_each_roll": p_each,
    }


# ───────────────────────────── data tools ───────────────────────────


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
async def suggest_pokemon(query: str, count: int = 6) -> list[str]:
    """Brainstorm real POKÉMON NAMES that match a vague/semantic query.

    PokeAPI is name/id-based — useful when the user asks for a specific Pokémon,
    but useless for vague queries like "good shiny-hunt starters in Sword/Shield",
    "ghost types I haven't caught yet", "pseudo-legendaries". Use THIS tool first
    for vague queries to get a list of real names, then call fetch_pokemon on
    each. Skip ONLY when the user gave you a specific Pokémon name/id.

    Args:
        query: free-text description of the Pokémon the user wants.
        count: how many names to brainstorm (1–12).

    Returns:
        List of Pokémon name strings (lowercase, hyphenated for forms — e.g.
        "alolan-vulpix", "galarian-zigzagoon"). These are PokeAPI-compatible.
    """
    count = max(1, min(int(count), 12))
    model = os.environ.get("GEMINI_MODEL", "gemini-2.0-flash")
    prompt = (
        f"List {count} real Pokémon names that best match: \"{query}\".\n"
        "Reply with EXACTLY a JSON array of lowercase strings. For regional forms "
        "or alternate forms use PokeAPI's hyphenated slug "
        "(e.g. \"alolan-vulpix\", \"galarian-zigzagoon\", \"giratina-origin\"). "
        "No markdown, no commentary.\n"
        "Example: [\"charizard\", \"gengar\", \"dragonite\"]"
    )
    try:
        client = _get_genai()
        resp = client.models.generate_content(model=model, contents=prompt)
        text = (resp.text or "").strip()
        if text.startswith("```"):
            text = text.strip("`")
            text = text.split("\n", 1)[1] if "\n" in text else text
            text = text.rsplit("```", 1)[0]
        i, j = text.find("["), text.rfind("]")
        if i != -1 and j != -1:
            text = text[i : j + 1]
        names = json.loads(text)
        if not isinstance(names, list):
            return []
        return [str(n).strip().lower() for n in names if str(n).strip()][:count]
    except Exception as e:
        log.warning("suggest_pokemon failed: %s", e)
        return []


@mcp.tool
async def fetch_pokemon(name_or_id: str) -> dict[str, Any]:
    """Look up a Pokémon on PokeAPI. Returns sprites (incl. SHINY), stats, types,
    abilities, height/weight, dex entry, and species info.

    Args:
        name_or_id: lowercase name slug or numeric id, e.g. "pikachu", "25",
                    "alolan-vulpix", "giratina-origin".

    Returns:
        {
          "id", "name", "types": [...], "stats": {"hp":.., "attack":.., ...},
          "abilities": [...], "height_m", "weight_kg",
          "sprite", "sprite_shiny",
          "sprite_animated", "sprite_animated_shiny",  (gen5 BW gifs if available)
          "official_artwork", "official_artwork_shiny",
          "dex_entry": "...", "generation": "...",
        }
    """
    slug = str(name_or_id).strip().lower().replace(" ", "-")
    async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as client:
        try:
            r = await client.get(f"https://pokeapi.co/api/v2/pokemon/{slug}")
            r.raise_for_status()
        except httpx.HTTPStatusError:
            return {"error": f"PokeAPI: no such Pokémon '{slug}'"}
        p = r.json()

        species_data = {}
        try:
            sp = await client.get(p["species"]["url"])
            if sp.status_code == 200:
                species_data = sp.json()
        except Exception:
            pass

    sprites = p.get("sprites") or {}
    other = sprites.get("other") or {}
    versions = sprites.get("versions") or {}
    gen5 = ((versions.get("generation-v") or {}).get("black-white") or {}).get("animated") or {}

    stats = {s["stat"]["name"]: s["base_stat"] for s in p.get("stats", [])}

    dex_entry = ""
    for entry in (species_data.get("flavor_text_entries") or []):
        if (entry.get("language") or {}).get("name") == "en":
            dex_entry = (entry.get("flavor_text") or "").replace("\n", " ").replace("\f", " ")
            break

    generation = ((species_data.get("generation") or {}).get("name") or "").replace("generation-", "")

    return {
        "id": p.get("id"),
        "name": p.get("name"),
        "types": [t["type"]["name"] for t in p.get("types", [])],
        "stats": stats,
        "abilities": [a["ability"]["name"] for a in p.get("abilities", [])],
        "height_m": (p.get("height") or 0) / 10,
        "weight_kg": (p.get("weight") or 0) / 10,
        "sprite": sprites.get("front_default"),
        "sprite_shiny": sprites.get("front_shiny"),
        "sprite_animated": gen5.get("front_default"),
        "sprite_animated_shiny": gen5.get("front_shiny"),
        "official_artwork": (other.get("official-artwork") or {}).get("front_default"),
        "official_artwork_shiny": (other.get("official-artwork") or {}).get("front_shiny"),
        "dex_entry": dex_entry,
        "generation": generation,
        "is_legendary": species_data.get("is_legendary", False),
        "is_mythical": species_data.get("is_mythical", False),
    }


@mcp.tool
def hunts(
    action: str,
    hunt: dict[str, Any] | None = None,
    hunt_id: int | None = None,
    count: int | None = None,
) -> dict[str, Any]:
    """CRUD on the active-hunts list (hunts.json).

    Args:
        action: one of
          - "list"        : return all hunts
          - "start"       : begin a new hunt. `hunt` must include at least
                            {pokemon, method, game}. Optional: charm (bool),
                            base_gen ('gen2-5'|'gen6+'), notes, started_at (auto).
                            Encounter count starts at 0.
          - "increment"   : +1 to a hunt's encounter count (or +`count`).
          - "set_count"   : set a hunt's encounter count to `count`.
          - "complete"    : mark hunt as caught — moves to shiny_dex.json and
                            removes from hunts. Returns the caught entry.
          - "cancel"      : delete a hunt without adding to the dex.
          - "clear"       : wipe all hunts.

        hunt: dict for "start" — pokemon, method, game required.
        hunt_id: required for increment/set_count/complete/cancel.
        count: integer for increment (default 1) or set_count.

    Returns: {"items": [...current hunts...], "message": "...", "caught"?: {...}}
    """
    items = _load_hunts()
    action = action.lower().strip()

    if action == "list":
        return {"items": items, "message": f"{len(items)} active hunt(s)."}

    if action == "start":
        if not hunt or not hunt.get("pokemon"):
            return {"items": items, "message": "ERROR: 'hunt' with at least 'pokemon' is required."}
        # Auto-assign id
        next_id = max((h.get("id", 0) for h in items), default=0) + 1
        new_h = {
            "id": next_id,
            "pokemon": hunt["pokemon"],
            "method": hunt.get("method", "random"),
            "game": hunt.get("game", ""),
            "base_gen": hunt.get("base_gen", "gen6+"),
            "charm": bool(hunt.get("charm", False)),
            "encounter_count": int(hunt.get("encounter_count", 0)),
            "started_at": hunt.get("started_at") or int(time.time()),
            "notes": hunt.get("notes", ""),
            "sprite_shiny": hunt.get("sprite_shiny"),
            "sprite": hunt.get("sprite"),
        }
        items.append(new_h)
        _save_hunts(items)
        return {"items": items, "message": f"Started hunt #{next_id}: {new_h['pokemon']} ({new_h['method']})"}

    if action in ("increment", "set_count", "complete", "cancel"):
        if hunt_id is None:
            return {"items": items, "message": f"ERROR: 'hunt_id' required for '{action}'."}
        idx = next((i for i, h in enumerate(items) if int(h.get("id", -1)) == int(hunt_id)), -1)
        if idx == -1:
            return {"items": items, "message": f"ERROR: no hunt with id={hunt_id}."}
        h = items[idx]

        if action == "increment":
            step = int(count) if count is not None else 1
            h["encounter_count"] = int(h.get("encounter_count", 0)) + step
            _save_hunts(items)
            return {"items": items, "message": f"Hunt #{hunt_id} now at {h['encounter_count']} encounters."}

        if action == "set_count":
            h["encounter_count"] = int(count or 0)
            _save_hunts(items)
            return {"items": items, "message": f"Hunt #{hunt_id} set to {h['encounter_count']} encounters."}

        if action == "complete":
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
            items.pop(idx)
            _save_hunts(items)
            return {"items": items, "caught": caught,
                    "message": f"🎉 Caught shiny {caught['pokemon']} after {caught['encounters_taken']} encounters!"}

        if action == "cancel":
            removed = items.pop(idx)
            _save_hunts(items)
            return {"items": items, "message": f"Cancelled hunt #{hunt_id} ({removed['pokemon']})."}

    if action == "clear":
        _save_hunts([])
        return {"items": [], "message": "All hunts cleared."}

    return {"items": items, "message": f"ERROR: unknown action {action!r}."}


@mcp.tool
def shiny_dex(action: str, entry: dict[str, Any] | None = None, pokemon: str | None = None) -> dict[str, Any]:
    """CRUD on the personal shiny dex (shiny_dex.json) — your *caught* shinies.

    Args:
        action: "list" | "add" | "remove" | "clear".
        entry: full caught-entry dict for "add". Should include at least 'pokemon'.
        pokemon: name (case-insensitive) — used for "remove".

    Returns: {"items": [...], "message": "..."}
    """
    items = _load_dex()
    action = action.lower().strip()

    if action == "list":
        return {"items": items, "message": f"{len(items)} shiny/shinies caught."}

    if action == "add":
        if not entry or not entry.get("pokemon"):
            return {"items": items, "message": "ERROR: 'entry' with 'pokemon' required."}
        items.append(entry)
        _save_dex(items)
        return {"items": items, "message": f"✨ Added {entry['pokemon']} to shiny dex."}

    if action == "remove":
        if not pokemon:
            return {"items": items, "message": "ERROR: 'pokemon' required to remove."}
        new = [e for e in items if str(e.get("pokemon", "")).lower() != pokemon.lower()]
        _save_dex(new)
        return {"items": new, "message": f"Removed {pokemon} ({len(items) - len(new)} entry/entries)."}

    if action == "clear":
        _save_dex([])
        return {"items": [], "message": "Shiny dex cleared."}

    return {"items": items, "message": f"ERROR: unknown action {action!r}."}


@mcp.tool
def calc_odds(
    method: str = "random",
    base_gen: str = "gen6+",
    charm: bool = False,
    encounters: int = 0,
) -> dict[str, Any]:
    """Compute shiny odds for a method+modifier config.

    Args:
        method: see METHOD_ROLLS keys — "random", "masuda", "chain_fishing",
                "sos_chain_31", "catch_combo_31", "mass_outbreak",
                "dynamax_adventure", "raid_event".
        base_gen: "gen2-5" (1/8192 base) or "gen6+" (1/4096 base).
        charm: shiny-charm bonus (+2 rolls).
        encounters: how many encounters the user has done so far.

    Returns: per-encounter probability + cumulative probability over N encounters.
    """
    o = compute_odds(method=method, base=base_gen, charm=charm)
    n = max(0, int(encounters))
    p = o["p_per_encounter"]
    o["encounters"] = n
    o["p_cumulative"] = 1 - (1 - p) ** n if n > 0 else 0
    o["pct_cumulative"] = round(o["p_cumulative"] * 100, 2)
    o["median_encounters"] = round(0.6931472 / p) if p > 0 else 0  # ln(2)/p
    return o


# ───────────────────────────── render tools ────────────────────────


@mcp.tool
def render_pokemon_grid(pokemon: list[dict[str, Any]], title: str = "Pokémon") -> dict[str, str]:
    """Grid of Pokémon cards (sprite, name, types, stats summary)."""
    return {"kind": "pokemon_grid", "html": widgets.pokemon_grid(pokemon=pokemon, title=title)}


@mcp.tool
def render_pokemon_detail(pokemon: dict[str, Any]) -> dict[str, str]:
    """Detail page: regular sprite + SHINY sprite side by side, stats, types, dex entry."""
    return {"kind": "pokemon_detail", "html": widgets.pokemon_detail(pokemon=pokemon)}


@mcp.tool
def render_stat_bar_chart(pokemon: list[dict[str, Any]], title: str = "Base Stats") -> dict[str, str]:
    """Stacked / grouped bar chart of base stats (HP, Atk, Def, SpA, SpD, Spe) per Pokémon."""
    return {"kind": "stat_bar", "html": widgets.stat_bar_chart(pokemon=pokemon, title=title)}


@mcp.tool
def render_type_pie(pokemon: list[dict[str, Any]], title: str = "Type Distribution") -> dict[str, str]:
    """Pie chart of types across the given Pokémon list."""
    return {"kind": "type_pie", "html": widgets.type_pie(pokemon=pokemon, title=title)}


@mcp.tool
def render_hunt_tracker(hunt_id: int) -> dict[str, str]:
    """🎯 HERO WIDGET. Live encounter tracker for one hunt:
    huge shiny sprite, current count, +1 / +10 / +50 buttons that
    PERSIST to hunts.json instantly via POST /api/hunts/{id}/increment,
    live cumulative-odds badge, Mark Caught button, Reset & Set buttons."""
    hunts_data = _load_hunts()
    h = next((x for x in hunts_data if int(x.get("id", -1)) == int(hunt_id)), None)
    if not h:
        return {"kind": "hunt_tracker_error",
                "html": widgets.message("Hunt not found", f"No active hunt with id={hunt_id}. Use the hunts list.")}
    return {"kind": "hunt_tracker", "html": widgets.hunt_tracker(hunt=h)}


@mcp.tool
def render_hunt_list() -> dict[str, str]:
    """Table of all active hunts with progress bars and quick links to each tracker."""
    return {"kind": "hunt_list", "html": widgets.hunt_list(hunts=_load_hunts())}


@mcp.tool
def render_shiny_dex_grid() -> dict[str, str]:
    """Grid of caught shinies — your personal trophy room."""
    return {"kind": "shiny_dex", "html": widgets.shiny_dex_grid(entries=_load_dex())}


@mcp.tool
def render_odds_curve(
    method: str = "random",
    base_gen: str = "gen6+",
    charm: bool = False,
    encounters_at: int = 0,
    max_encounters: int = 8000,
) -> dict[str, str]:
    """Line chart: cumulative shiny probability vs encounter number for the given config."""
    return {
        "kind": "odds_curve",
        "html": widgets.odds_curve(
            method=method, base_gen=base_gen, charm=charm,
            encounters_at=encounters_at, max_encounters=max_encounters,
        ),
    }


@mcp.tool
def render_method_compare(base_gen: str = "gen6+", charm: bool = False) -> dict[str, str]:
    """Bar chart comparing odds across all methods (one-in-N or median encounters)."""
    return {"kind": "method_compare",
            "html": widgets.method_compare(base_gen=base_gen, charm=charm)}


@mcp.tool
def render_dashboard() -> dict[str, str]:
    """KPI dashboard: total caught, active hunts, longest hunt, shortest hunt, favourite method."""
    return {"kind": "dashboard",
            "html": widgets.hunter_dashboard(hunts=_load_hunts(), dex=_load_dex())}


@mcp.tool
def render_quiz(topic: str, questions: list[dict[str, Any]]) -> dict[str, str]:
    """Interactive quiz: type matchups, dex numbers, regional forms, evolution methods.
    Each question = {question, choices:[...], answer:'<verbatim choice text>', explanation?}."""
    return {"kind": "quiz", "html": widgets.quiz_widget(topic=topic, questions=questions)}


@mcp.tool
def render_accordion_pokedex(items: list[dict[str, Any]], title: str = "Pokédex") -> dict[str, str]:
    """Collapsible per-Pokémon entries — title + markdown body."""
    return {"kind": "accordion", "html": widgets.accordion_widget(items=items, title=title)}


@mcp.tool
def render_message(title: str, body_markdown: str) -> dict[str, str]:
    """Plain markdown panel — status messages, errors, explanations."""
    return {"kind": "message", "html": widgets.message(title, body_markdown)}
