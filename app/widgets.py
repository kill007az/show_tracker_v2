"""Prefab widget builders — Shiny Pokémon Dex edition.

Sections each follow this signature:
    section_fn(args: dict, sid: str) -> None

…and are called from inside an open PrefabApp / Column context. Interactive
sections that need client state also expose a `state_fn(args, sid)` returning
the initial-state dict; compose() aggregates them with namespaced keys.

The HERO widget is `hunt_tracker`: every +1 button POSTs to our backend
(/api/hunts/{id}/increment) so encounter counts persist on every tap. Local
state mirrors the counter for instant visual feedback.
"""
from __future__ import annotations

from typing import Any, Callable

from prefab_ui import PrefabApp
from prefab_ui.actions.fetch import Fetch
from prefab_ui.actions.state import SetState
from prefab_ui.actions.ui import ShowToast
from prefab_ui.components import (
    Accordion,
    AccordionItem,
    Badge,
    Button,
    Card,
    CardContent,
    CardDescription,
    CardFooter,
    CardHeader,
    CardTitle,
    Column,
    DataTable,
    DataTableColumn,
    Elif,
    Else,
    Grid,
    H1,
    H2,
    H3,
    If,
    Image,
    Markdown,
    Metric,
    Progress,
    Row,
    Separator,
    Slider,
    Switch,
    Tab,
    Tabs,
    Text,
)
from prefab_ui.components.charts import (
    BarChart,
    ChartSeries,
    LineChart,
    PieChart,
)
from prefab_ui.rx import RESULT


# CSS hue for Pokémon types — used on Badges & chart series.
TYPE_COLORS = {
    "normal": "#A8A77A", "fire": "#EE8130", "water": "#6390F0", "electric": "#F7D02C",
    "grass": "#7AC74C", "ice": "#96D9D6", "fighting": "#C22E28", "poison": "#A33EA1",
    "ground": "#E2BF65", "flying": "#A98FF3", "psychic": "#F95587", "bug": "#A6B91A",
    "rock": "#B6A136", "ghost": "#735797", "dragon": "#6F35FC", "dark": "#705746",
    "steel": "#B7B7CE", "fairy": "#D685AD",
}

STAT_KEYS = ["hp", "attack", "defense", "special-attack", "special-defense", "speed"]
STAT_LABELS = {"hp": "HP", "attack": "Atk", "defense": "Def",
               "special-attack": "SpA", "special-defense": "SpD", "speed": "Spe"}


def _page(builder, title="Shiny Dex", state=None) -> str:
    with PrefabApp(title=title, css_class="p-6", state=state) as app:
        builder()
    return app.html()


def _odds_for(method: str, base_gen: str, charm: bool) -> dict:
    """Local re-export so widgets don't depend on mcp_server at import time."""
    from app.mcp_server import compute_odds
    return compute_odds(method=method, base=base_gen, charm=charm)


# ───────────────────── static sections ─────────────────────────────


def _section_pokemon_grid(args, sid):
    pkmn = args.get("pokemon", []) or []
    title = args.get("title", "Pokémon")
    with Column(gap=4):
        H1(title)
        Text(f"{len(pkmn)} Pokémon.")
        with Grid(columns=4, gap=4):
            for p in pkmn[:24]:
                with Card():
                    img = p.get("official_artwork") or p.get("sprite")
                    if img:
                        Image(src=img, alt=p.get("name", ""),
                              css_class="w-full h-40 object-contain bg-gray-50")
                    with CardHeader():
                        CardTitle(str(p.get("name", "?")).title())
                        CardDescription(f"#{p.get('id', '?')}")
                    with CardContent():
                        with Row(gap=2):
                            for t in (p.get("types") or []):
                                Badge(t, css_class=f"text-white",
                                      variant="secondary")
                        stats = p.get("stats") or {}
                        total = sum(stats.get(k, 0) for k in STAT_KEYS)
                        Text(f"BST: {total}")


def _section_pokemon_detail(args, sid):
    p = args.get("pokemon", {}) or {}
    if "error" in p:
        with Column(gap=3):
            H1("Pokémon not found")
            Text(p["error"])
        return
    stats = p.get("stats") or {}
    name = str(p.get("name", "?")).title()
    art_reg = p.get("official_artwork") or p.get("sprite")
    art_shiny = p.get("official_artwork_shiny") or p.get("sprite_shiny")

    with Column(gap=4):
        H1(f"#{p.get('id', '?')} {name}")
        with Row(gap=2):
            for t in (p.get("types") or []):
                Badge(t.upper(), variant="secondary")
            if p.get("is_legendary"):
                Badge("LEGENDARY", variant="destructive")
            if p.get("is_mythical"):
                Badge("MYTHICAL", variant="destructive")
            if p.get("generation"):
                Badge(f"Gen {p['generation'].upper()}")

        # Regular vs SHINY side-by-side — the whole reason this app exists.
        with Grid(columns=2, gap=4):
            with Card():
                with CardHeader():
                    CardTitle("Regular")
                with CardContent():
                    if art_reg:
                        Image(src=art_reg, alt=f"{name} regular",
                              css_class="w-full h-64 object-contain")
                    else:
                        Text("(no sprite)")
            with Card(css_class="border-yellow-400 ring-2 ring-yellow-300"):
                with CardHeader():
                    CardTitle("✨ Shiny ✨")
                with CardContent():
                    if art_shiny:
                        Image(src=art_shiny, alt=f"{name} shiny",
                              css_class="w-full h-64 object-contain")
                    else:
                        Text("(no shiny sprite)")

        # Stat bars
        H2("Base Stats")
        bst = sum(stats.get(k, 0) for k in STAT_KEYS)
        with Card(css_class="p-4"):
            with Column(gap=2):
                for k in STAT_KEYS:
                    v = stats.get(k, 0)
                    with Row(gap=3, align="center"):
                        Text(STAT_LABELS[k], css_class="w-12 font-mono")
                        Progress(value=min(v, 255), max=255, css_class="flex-1")
                        Text(str(v), css_class="w-12 text-right font-mono")
                Separator()
                with Row(gap=3, align="center"):
                    Text("BST", css_class="w-12 font-mono font-bold")
                    Text(str(bst), css_class="font-bold")

        H2("Pokédex Entry")
        Markdown(p.get("dex_entry") or "_(no entry)_")

        # Misc
        with Row(gap=4):
            with Card(css_class="p-4 flex-1"):
                Metric(label="Height", value=f"{p.get('height_m', 0)} m")
            with Card(css_class="p-4 flex-1"):
                Metric(label="Weight", value=f"{p.get('weight_kg', 0)} kg")
            with Card(css_class="p-4 flex-1"):
                Metric(label="Abilities", value=str(len(p.get("abilities") or [])),
                       description=", ".join(p.get("abilities") or []))


def _section_stat_bar_chart(args, sid):
    pkmn = args.get("pokemon", []) or []
    title = args.get("title", "Base Stats")
    data = []
    for p in pkmn[:12]:
        row = {"name": str(p.get("name", "?")).title()}
        s = p.get("stats") or {}
        for k in STAT_KEYS:
            row[STAT_LABELS[k]] = s.get(k, 0)
        data.append(row)
    with Column(gap=4):
        H1(title)
        if not data:
            Text("No Pokémon to chart.")
            return
        BarChart(
            data=data,
            series=[ChartSeries(data_key=STAT_LABELS[k], label=STAT_LABELS[k]) for k in STAT_KEYS],
            x_axis="name",
            show_legend=True,
            height=460,
        )


def _section_type_pie(args, sid):
    pkmn = args.get("pokemon", []) or []
    title = args.get("title", "Type Distribution")
    counts: dict[str, int] = {}
    for p in pkmn:
        for t in (p.get("types") or []):
            counts[t] = counts.get(t, 0) + 1
    data = [{"name": k, "value": v} for k, v in counts.items()]
    with Column(gap=4):
        H1(title)
        if not data:
            Text("No types to chart.")
            return
        PieChart(data=data, name_key="name", data_key="value", height=420, show_legend=True)


def _section_message(args, sid):
    with Column(gap=3):
        H1(args.get("title", "Note"))
        Markdown(args.get("body_markdown", ""))


# ───────────────────── HERO: hunt_tracker (live persistence) ───────


def _state_hunt_tracker(args, sid):
    h = args.get("hunt", {}) or {}
    return {
        f"{sid}_count": int(h.get("encounter_count", 0)),
    }


def _section_hunt_tracker(args, sid):
    h = args.get("hunt", {}) or {}
    hunt_id = h.get("id")
    pokemon = str(h.get("pokemon", "?")).title()
    method = h.get("method", "random")
    base_gen = h.get("base_gen", "gen6+")
    charm = bool(h.get("charm", False))
    game = h.get("game", "")
    shiny_sprite = h.get("sprite_shiny")

    odds = _odds_for(method=method, base_gen=base_gen, charm=charm)
    one_in = odds["one_in"]
    p = odds["p_per_encounter"]
    count_key = f"{sid}_count"
    inc_url = f"/api/hunts/{hunt_id}/increment"
    set_url = f"/api/hunts/{hunt_id}/set_count"
    complete_url = f"/api/hunts/{hunt_id}/complete"

    def tap(step: int):
        """A button that bumps local state AND fires server persist."""
        return [
            SetState(count_key, f"{{{{ {count_key} + {step} }}}}"),
            Fetch.post(inc_url, body={"count": step},
                       on_success=SetState(count_key, RESULT.encounter_count),
                       on_error=ShowToast("Save failed — count may be off",
                                          variant="error")),
        ]

    with Column(gap=4):
        H1(f"🎯 Hunt: Shiny {pokemon}")
        with Row(gap=2):
            Badge(f"method: {method}")
            Badge(f"odds: 1 / {one_in}")
            Badge(f"base: {base_gen}")
            if charm:
                Badge("✦ Shiny Charm", variant="secondary")
            if game:
                Badge(game)

        with Grid(columns=2, gap=4):
            # Left: SHINY sprite hero
            with Card(css_class="border-yellow-400 ring-2 ring-yellow-300"):
                with CardHeader():
                    CardTitle("✨ Target")
                with CardContent():
                    if shiny_sprite:
                        Image(src=shiny_sprite, alt=f"{pokemon} shiny",
                              css_class="w-full h-72 object-contain")
                    else:
                        Text("(no shiny sprite cached — fetch_pokemon to populate)")

            # Right: counter
            with Card(css_class="p-6"):
                with Column(gap=4, align="center"):
                    Text("Encounters", css_class="text-sm text-muted-foreground")
                    H1(f"{{{{ {count_key} }}}}", css_class="text-7xl font-mono")
                    Text(f"Cumulative odds: "
                         f"{{{{ Math.round((1 - Math.pow(1 - {p}, {count_key})) * 10000) / 100 }}}}%")
                    with Row(gap=2):
                        Button(label="+1", variant="default", on_click=tap(1))
                        Button(label="+10", variant="default", on_click=tap(10))
                        Button(label="+50", variant="default", on_click=tap(50))
                    with Row(gap=2):
                        Button(label="−1", variant="outline", on_click=tap(-1))
                        Button(
                            label="Reset",
                            variant="ghost",
                            on_click=[
                                SetState(count_key, 0),
                                Fetch.post(set_url, body={"count": 0},
                                           on_error=ShowToast("Save failed",
                                                              variant="error")),
                            ],
                        )
                    Separator()
                    Button(
                        label="✨ Mark Caught!",
                        variant="default",
                        css_class="bg-yellow-400 text-black hover:bg-yellow-500 w-full",
                        on_click=Fetch.post(
                            complete_url, body={},
                            on_success=ShowToast(f"Shiny {pokemon} added to your dex!",
                                                 variant="success"),
                            on_error=ShowToast("Save failed", variant="error"),
                        ),
                    )

        # Progress vs the median (50% point)
        median = odds.get("rolls", 1) and round(0.6931472 / p) if p > 0 else 0
        if median > 0:
            H3(f"Progress to median (1 in {median})")
            Progress(value=f"{{{{ {count_key} }}}}", max=median * 2, css_class="h-3")
            Text("Half of all hunts this method finish before the marker.")


# ───────────────────── hunt list ──────────────────────────────────


def _section_hunt_list(args, sid):
    items = args.get("hunts", []) or []
    with Column(gap=4):
        H1("Active Hunts")
        if not items:
            Markdown("_No active hunts. Start one by asking — e.g._\n\n"
                     "> *start a shiny hunt for ralts in pokemon violet, method outbreak*")
            return
        Text(f"{len(items)} active.")
        with Grid(columns=2, gap=4):
            for h in items:
                pname = str(h.get("pokemon", "?")).title()
                method = h.get("method", "random")
                base_gen = h.get("base_gen", "gen6+")
                charm = bool(h.get("charm", False))
                count = int(h.get("encounter_count", 0))
                odds = _odds_for(method=method, base_gen=base_gen, charm=charm)
                pct = round((1 - (1 - odds["p_per_encounter"]) ** count) * 100, 2) if count else 0
                with Card():
                    with CardHeader():
                        with Row(gap=3, align="center"):
                            if h.get("sprite_shiny"):
                                Image(src=h["sprite_shiny"], alt=pname,
                                      css_class="w-20 h-20 object-contain")
                            with Column(gap=1):
                                CardTitle(f"#{h.get('id')} ✨ {pname}")
                                CardDescription(f"{method} · 1/{odds['one_in']}"
                                                + (" · ✦ charm" if charm else ""))
                    with CardContent():
                        with Row(gap=2):
                            Badge(f"{count} encounters")
                            Badge(f"{pct}% cumulative")
                            if h.get("game"):
                                Badge(h["game"])
                        if h.get("notes"):
                            Markdown(h["notes"])


# ───────────────────── shiny dex grid ─────────────────────────────


def _section_shiny_dex_grid(args, sid):
    entries = args.get("entries", []) or []
    with Column(gap=4):
        H1("✨ Shiny Dex")
        if not entries:
            Markdown("_No shinies caught yet — your trophy room is empty. "
                     "Catch one to add it here._")
            return
        Text(f"{len(entries)} shiny/shinies caught.")
        with Grid(columns=4, gap=4):
            for e in entries:
                with Card(css_class="border-yellow-400"):
                    if e.get("sprite_shiny"):
                        Image(src=e["sprite_shiny"], alt=e.get("pokemon", ""),
                              css_class="w-full h-32 object-contain")
                    with CardHeader():
                        CardTitle(f"✨ {str(e.get('pokemon', '?')).title()}")
                        CardDescription(f"{e.get('method', '?')} · "
                                        f"{e.get('encounters_taken', '?')} enc.")
                    with CardContent():
                        with Row(gap=2):
                            if e.get("game"):
                                Badge(e["game"])
                        if e.get("notes"):
                            Markdown(e["notes"])


# ───────────────────── odds curve ─────────────────────────────────


def _section_odds_curve(args, sid):
    method = args.get("method", "random")
    base_gen = args.get("base_gen", "gen6+")
    charm = bool(args.get("charm", False))
    enc_at = max(0, int(args.get("encounters_at", 0)))
    max_n = max(100, int(args.get("max_encounters", 8000)))
    odds = _odds_for(method=method, base_gen=base_gen, charm=charm)
    p = odds["p_per_encounter"]
    pts = []
    step = max(1, max_n // 80)
    for n in range(0, max_n + 1, step):
        pts.append({"n": n, "pct": round((1 - (1 - p) ** n) * 100, 2)})
    with Column(gap=4):
        H1("Cumulative Shiny Probability")
        with Row(gap=2):
            Badge(f"method: {method}")
            Badge(f"odds: 1/{odds['one_in']}")
            Badge(f"base: {base_gen}")
            if charm:
                Badge("✦ shiny charm", variant="secondary")
            if enc_at:
                Badge(f"you are at {enc_at} ({round((1 - (1 - p) ** enc_at) * 100, 2)}%)")
        LineChart(
            data=pts,
            series=[ChartSeries(data_key="pct", label="% shiny by now")],
            x_axis="n",
            height=440,
        )
        Text("Median (50%) is around encounter "
             f"{odds.get('rolls', 1) and round(0.6931472 / p) if p > 0 else '?'}.")


# ───────────────────── method compare ─────────────────────────────


def _section_method_compare(args, sid):
    base_gen = args.get("base_gen", "gen6+")
    charm = bool(args.get("charm", False))
    methods = ["random", "masuda", "chain_fishing", "sos_chain_31",
               "catch_combo_31", "mass_outbreak", "dynamax_adventure"]
    data = []
    for m in methods:
        o = _odds_for(method=m, base_gen=base_gen, charm=charm)
        p = o["p_per_encounter"]
        data.append({
            "method": m,
            "one_in": o["one_in"],
            "median": round(0.6931472 / p) if p > 0 else 0,
        })
    with Column(gap=4):
        H1("Method Comparison")
        Text(f"Base: {base_gen}" + (" + ✦ Shiny Charm" if charm else "") +
             ". Lower is better.")
        BarChart(
            data=data,
            series=[ChartSeries(data_key="median", label="Median encounters")],
            x_axis="method",
            show_legend=True,
            height=420,
        )
        DataTable(
            columns=[
                DataTableColumn(key="method", header="Method", sortable=True),
                DataTableColumn(key="one_in", header="1 in N", sortable=True),
                DataTableColumn(key="median", header="Median encounters", sortable=True),
            ],
            rows=data,
            search=False,
        )


# ───────────────────── hunter dashboard ───────────────────────────


def _section_hunter_dashboard(args, sid):
    hunts = args.get("hunts", []) or []
    dex = args.get("dex", []) or []
    longest = max((e.get("encounters_taken", 0) for e in dex), default=0)
    shortest = min((e.get("encounters_taken", 0) for e in dex), default=0)
    method_counts: dict[str, int] = {}
    for e in dex:
        m = e.get("method") or "?"
        method_counts[m] = method_counts.get(m, 0) + 1
    fav = max(method_counts.items(), key=lambda x: x[1], default=("—", 0))

    with Column(gap=4):
        H1("Hunter Dashboard")
        with Grid(columns=4, gap=4):
            with Card(css_class="p-6"):
                Metric(label="Shinies Caught", value=len(dex))
            with Card(css_class="p-6"):
                Metric(label="Active Hunts", value=len(hunts))
            with Card(css_class="p-6"):
                Metric(label="Longest Hunt", value=longest, description="encounters")
            with Card(css_class="p-6"):
                Metric(label="Shortest Hunt", value=shortest, description="encounters")
        if dex:
            Separator()
            H2("Favourite Method")
            Text(f"You've caught the most shinies via **{fav[0]}** ({fav[1]} so far).")
            counts = [{"method": k, "count": v} for k, v in method_counts.items()]
            BarChart(
                data=counts,
                series=[ChartSeries(data_key="count", label="caught")],
                x_axis="method",
                height=300,
            )


# ───────────────────── interactive quiz (unchanged logic) ─────────


def _resolve_correct_letter(answer, choices):
    if not choices:
        return ""

    def norm(s):
        s = str(s).strip().lower()
        if len(s) > 2 and s[0].isalpha() and s[1] in ".):":
            s = s[2:].strip()
        return s

    norm_choices = [norm(c) for c in choices]

    if isinstance(answer, str):
        a = answer.strip()
        if len(a) == 1 and a.upper().isalpha():
            idx = ord(a.upper()) - ord("A")
            if 0 <= idx < len(choices):
                return a.upper()
        a_norm = norm(a)
        if a_norm in norm_choices:
            return chr(ord("A") + norm_choices.index(a_norm))
        for i, c in enumerate(norm_choices):
            if a_norm and (a_norm in c or c in a_norm):
                return chr(ord("A") + i)
    if isinstance(answer, int):
        for cand in (answer - 1, answer):
            if 0 <= cand < len(choices):
                return chr(ord("A") + cand)
    return ""


def _state_quiz(args, sid):
    qs = args.get("questions", []) or []
    return {f"{sid}_q{i}_pick": "" for i in range(len(qs))}


def _section_quiz(args, sid):
    topic = args.get("topic", "Quiz")
    qs = args.get("questions", []) or []
    with Column(gap=4):
        H1(f"Quiz: {topic}")
        Text(f"{len(qs)} question(s). Click a choice to lock it in.")
        with Tabs(value="q1"):
            for i, q in enumerate(qs, 1):
                state_key = f"{sid}_q{i-1}_pick"
                choices = q.get("choices", []) or []
                correct = _resolve_correct_letter(q.get("answer"), choices)
                with Tab(f"Q{i}", value=f"q{i}"):
                    with Column(gap=3):
                        H3(q.get("question", f"Question {i}"))
                        with Column(gap=2):
                            for j, c in enumerate(choices):
                                letter = chr(ord("A") + j)
                                Button(label=f"{letter}. {c}", variant="outline",
                                       on_click=SetState(state_key, letter))
                        Separator()
                        if not correct:
                            with Card(css_class="border-yellow-500"):
                                with CardHeader():
                                    CardTitle("⚠ Quiz data error")
                                with CardContent():
                                    Text(f"Answer {q.get('answer')!r} doesn't match any choice.")
                            continue
                        correct_text = choices[ord(correct) - ord("A")]
                        with If(f"{state_key} == ''"):
                            with Card():
                                with CardContent():
                                    Text("👇 Pick an answer above.")
                        with Elif(f"{state_key} == '{correct}'"):
                            with Card(css_class="border-green-500"):
                                with CardHeader():
                                    CardTitle("✅ Correct!")
                                with CardContent():
                                    Text(f"{correct}. {correct_text}")
                                    Markdown(q.get("explanation") or "")
                                with CardFooter():
                                    Button(label="Reset", variant="ghost",
                                           on_click=SetState(state_key, ""))
                        with Else():
                            with Card(css_class="border-red-500"):
                                with CardHeader():
                                    CardTitle("❌ Not quite")
                                with CardContent():
                                    Text(f"You picked {{{{ {state_key} }}}}. "
                                         f"Correct: {correct}. {correct_text}")
                                    Markdown(q.get("explanation") or "")
                                with CardFooter():
                                    Button(label="Try again", variant="ghost",
                                           on_click=SetState(state_key, ""))


def _state_accordion(args, sid):
    return {}


def _section_accordion(args, sid):
    title = args.get("title", "Notes")
    items = args.get("items", []) or []
    with Column(gap=4):
        H1(title)
        with Accordion():
            for it in items:
                with AccordionItem(value=str(it.get("title", "item"))[:32],
                                   title=it.get("title", "—")):
                    Markdown(it.get("body", ""))


# ───────────────────── public single-widget API ───────────────────


def _wrap(section_fn, state_fn=None):
    def render(**args):
        sid = "s0"
        state = state_fn(args, sid) if state_fn else None
        title = args.get("title") or args.get("topic") or "Shiny Dex"
        return _page(lambda: section_fn(args, sid), title=title, state=state)
    return render


pokemon_grid      = _wrap(_section_pokemon_grid)
pokemon_detail    = _wrap(_section_pokemon_detail)
stat_bar_chart    = _wrap(_section_stat_bar_chart)
type_pie          = _wrap(_section_type_pie)
hunt_tracker      = _wrap(_section_hunt_tracker, _state_hunt_tracker)
hunt_list         = _wrap(_section_hunt_list)
shiny_dex_grid    = _wrap(_section_shiny_dex_grid)
odds_curve        = _wrap(_section_odds_curve)
method_compare    = _wrap(_section_method_compare)
hunter_dashboard  = _wrap(_section_hunter_dashboard)
quiz_widget       = _wrap(_section_quiz, _state_quiz)
accordion_widget  = _wrap(_section_accordion, _state_accordion)


def message(title: str, body: str) -> str:
    return _page(lambda: _section_message({"title": title, "body_markdown": body}, "s0"), title)


def empty_state(message_text: str = "Ask me to start a shiny hunt, fetch a Pokémon, or visualize your odds.") -> str:
    def build():
        with Column(gap=4):
            H1("✨ Shiny Dex")
            Text(message_text)
            Markdown(
                "**Try one of these:**\n\n"
                "- *start a shiny hunt for ralts in pokemon violet, mass outbreak, with charm*\n"
                "- *show me my active hunts*\n"
                "- *fetch gardevoir and show regular vs shiny side by side*\n"
                "- *compare shiny hunting methods*\n"
                "- *plot the odds curve for masuda method with charm*\n"
                "- *show my shiny dex*\n"
                "- *give me a hunter dashboard*\n"
                "- *quiz me on type matchups*\n"
            )
    return _page(build)


# ───────────────────── compose multiple widgets ───────────────────


SECTION_REGISTRY: dict[str, tuple[Callable, Callable | None]] = {
    "render_pokemon_grid":     (_section_pokemon_grid, None),
    "render_pokemon_detail":   (_section_pokemon_detail, None),
    "render_stat_bar_chart":   (_section_stat_bar_chart, None),
    "render_type_pie":         (_section_type_pie, None),
    "render_hunt_tracker":     (_section_hunt_tracker, _state_hunt_tracker),
    "render_hunt_list":        (_section_hunt_list, None),
    "render_shiny_dex_grid":   (_section_shiny_dex_grid, None),
    "render_odds_curve":       (_section_odds_curve, None),
    "render_method_compare":   (_section_method_compare, None),
    "render_dashboard":        (_section_hunter_dashboard, None),
    "render_quiz":             (_section_quiz, _state_quiz),
    "render_accordion_pokedex": (_section_accordion, _state_accordion),
    "render_message":          (_section_message, None),
}


def compose(items: list[dict[str, Any]]) -> str:
    if not items:
        return empty_state("(No widgets in plan.)")

    state: dict[str, Any] = {}
    section_plan: list[tuple[str, dict, str]] = []
    for i, it in enumerate(items):
        wname = it.get("widget", "")
        wargs = it.get("args") or {}
        sid = f"s{i}"
        section_plan.append((wname, wargs, sid))
        entry = SECTION_REGISTRY.get(wname)
        if entry and entry[1]:
            state.update(entry[1](wargs, sid))

    # For widgets that need data from disk (hunt_tracker, hunt_list, dex, dashboard)
    # we resolve `args` upgrade here so the agent's plan doesn't have to embed
    # the full dataset.
    from app.mcp_server import _load_hunts, _load_dex
    def _augment(wname, wargs):
        if wname == "render_hunt_tracker" and "hunt" not in wargs:
            hid = wargs.get("hunt_id")
            if hid is not None:
                hs = _load_hunts()
                h = next((x for x in hs if int(x.get("id", -1)) == int(hid)), None)
                if h:
                    wargs = {**wargs, "hunt": h}
        elif wname == "render_hunt_list" and "hunts" not in wargs:
            wargs = {**wargs, "hunts": _load_hunts()}
        elif wname == "render_shiny_dex_grid" and "entries" not in wargs:
            wargs = {**wargs, "entries": _load_dex()}
        elif wname == "render_dashboard" and "hunts" not in wargs and "dex" not in wargs:
            wargs = {**wargs, "hunts": _load_hunts(), "dex": _load_dex()}
        return wargs

    def build_all():
        with Column(gap=10):
            for i, (wname, wargs, sid) in enumerate(section_plan):
                entry = SECTION_REGISTRY.get(wname)
                wargs = _augment(wname, wargs)
                if entry is None:
                    _section_message(
                        {"title": f"Unknown widget: {wname}",
                         "body_markdown": f"No section registered for `{wname}`."}, sid,
                    )
                else:
                    fn, _ = entry
                    try:
                        fn(wargs, sid)
                    except Exception as e:
                        _section_message(
                            {"title": f"Widget {wname} failed",
                             "body_markdown": f"```\n{type(e).__name__}: {e}\n```\n\nargs:\n```\n{wargs}\n```"},
                            sid,
                        )
                if i < len(section_plan) - 1:
                    Separator()
    return _page(build_all, state=state if state else None)
