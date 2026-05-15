"""Prefab widget builders.

Sections each follow this signature:
    section_fn(args: dict, sid: str) -> None

…and are called from inside an open PrefabApp / Column context. Interactive
sections also expose a `state_fn(args, sid) -> dict[str, Any]` that compose()
calls first to seed PrefabApp's initial state with namespaced keys (so multiple
instances on the same page don't collide).
"""
from __future__ import annotations

from typing import Any, Callable

from prefab_ui import PrefabApp
from prefab_ui.actions.state import SetState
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


def _page(builder: Callable[[], None], title: str = "Watchlist",
          state: dict[str, Any] | None = None) -> str:
    with PrefabApp(title=title, css_class="p-6", state=state) as app:
        builder()
    return app.html()


def _clean_summary(s: str | None, limit: int | None = None) -> str:
    s = (s or "").replace("<p>", "").replace("</p>", "\n\n")
    s = s.replace("<b>", "**").replace("</b>", "**")
    s = s.replace("<i>", "*").replace("</i>", "*")
    if limit and len(s) > limit:
        s = s[: limit - 1] + "…"
    return s


# ───────────────────── static section builders ─────────────────────
# All accept (args: dict, sid: str). sid unused for non-interactive ones.


def _section_show_grid(args, sid):
    shows = args.get("shows", [])
    title = args.get("title", "Shows")
    with Column(gap=4):
        H1(title)
        Text(f"{len(shows)} result(s).")
        with Grid(columns=3, gap=4):
            for s in shows[:24]:
                rating = s.get("rating") or "—"
                genres = ", ".join(s.get("genres") or []) or "—"
                summary = _clean_summary(s.get("summary"), 220)
                with Card():
                    if s.get("image"):
                        Image(src=s["image"], alt=s.get("name", ""),
                              css_class="w-full h-48 object-cover rounded-md")
                    with CardHeader():
                        CardTitle(s.get("name", "Untitled"))
                        CardDescription(genres)
                    with CardContent():
                        with Row(gap=2):
                            Badge(f"★ {rating}", variant="secondary")
                            Badge(s.get("status") or "—")
                        Markdown(summary or "_No summary._")
                    with CardFooter():
                        Text(f"id: {s.get('id', '')}", css_class="text-xs text-muted-foreground")


def _section_show_table(args, sid):
    shows = args.get("shows", [])
    title = args.get("title", "Shows")
    rows = [
        {
            "name": s.get("name", ""),
            "rating": s.get("rating") or 0,
            "genres": ", ".join(s.get("genres") or []),
            "status": s.get("status") or "",
            "premiered": s.get("premiered") or "",
        }
        for s in shows
    ]
    with Column(gap=4):
        H1(title)
        DataTable(
            columns=[
                DataTableColumn(key="name", header="Name", sortable=True),
                DataTableColumn(key="rating", header="Rating", sortable=True),
                DataTableColumn(key="genres", header="Genres"),
                DataTableColumn(key="status", header="Status", sortable=True),
                DataTableColumn(key="premiered", header="Premiered", sortable=True),
            ],
            rows=rows,
            search=True,
        )


def _section_bar_chart(args, sid):
    shows = args.get("shows", [])
    title = args.get("title", "Show Ratings")
    data = [
        {"name": (s.get("name") or "")[:24], "rating": float(s.get("rating") or 0)}
        for s in shows
        if s.get("rating") is not None
    ]
    with Column(gap=4):
        H1(title)
        if not data:
            Text("No shows in this set have ratings to chart.")
            return
        Text(f"Comparing ratings across {len(data)} show(s).")
        BarChart(
            data=data,
            series=[ChartSeries(data_key="rating", label="Rating")],
            x_axis="name",
            show_legend=True,
            height=420,
        )


def _section_pie_chart(args, sid):
    shows = args.get("shows", [])
    title = args.get("title", "Genre Distribution")
    counts: dict[str, int] = {}
    for s in shows:
        for g in (s.get("genres") or []):
            counts[g] = counts.get(g, 0) + 1
    data = [{"name": k, "value": v} for k, v in counts.items()]
    with Column(gap=4):
        H1(title)
        if not data:
            Text("No genres to chart.")
            return
        PieChart(data=data, name_key="name", data_key="value", height=420, show_legend=True)


def _section_line_chart(args, sid):
    shows = args.get("shows", [])
    title = args.get("title", "Ratings Over Time")
    pts = []
    for s in shows:
        if s.get("premiered") and s.get("rating") is not None:
            pts.append({"premiered": s["premiered"], "rating": float(s["rating"]), "name": s.get("name", "")})
    pts.sort(key=lambda x: x["premiered"])
    with Column(gap=4):
        H1(title)
        if not pts:
            Text("Not enough rated shows with premiere dates to chart.")
            return
        LineChart(
            data=pts,
            series=[ChartSeries(data_key="rating", label="Rating")],
            x_axis="premiered",
            height=420,
        )


def _section_metric_dashboard(args, sid):
    shows = args.get("shows", [])
    title = args.get("title", "Watchlist Overview")
    rated = [s for s in shows if s.get("rating") is not None]
    avg = round(sum(float(s["rating"]) for s in rated) / len(rated), 2) if rated else 0
    top = max(rated, key=lambda s: float(s["rating"])) if rated else None
    genres = {g for s in shows for g in (s.get("genres") or [])}
    with Column(gap=4):
        H1(title)
        with Grid(columns=4, gap=4):
            with Card(css_class="p-6"):
                Metric(label="Total Shows", value=len(shows))
            with Card(css_class="p-6"):
                Metric(label="Average Rating ★", value=avg)
            with Card(css_class="p-6"):
                Metric(label="Distinct Genres", value=len(genres))
            with Card(css_class="p-6"):
                Metric(label="Top Rated", value=top["name"] if top else "—",
                       description=f"★ {top['rating']}" if top else "")
        Separator()
        H2("All Shows")
        DataTable(
            columns=[
                DataTableColumn(key="name", header="Name", sortable=True),
                DataTableColumn(key="rating", header="Rating", sortable=True),
                DataTableColumn(key="genres", header="Genres"),
            ],
            rows=[
                {"name": s.get("name", ""), "rating": s.get("rating") or 0, "genres": ", ".join(s.get("genres") or [])}
                for s in shows
            ],
            search=True,
        )


def _section_show_detail(args, sid):
    show = args.get("show", {}) or {}
    summary = _clean_summary(show.get("summary"))
    with Column(gap=4):
        H1("Show Detail")
        with Row(gap=6):
            if show.get("image"):
                Image(src=show["image"], alt=show.get("name", ""), css_class="w-72 rounded-lg")
            with Column(gap=3):
                H2(show.get("name", "Untitled"))
                with Row(gap=2):
                    Badge(f"★ {show.get('rating') or '—'}", variant="secondary")
                    Badge(show.get("status") or "—")
                    for g in (show.get("genres") or []):
                        Badge(g)
                Text(f"Premiered: {show.get('premiered') or '—'}")
                Markdown(summary or "_No summary._")


def _section_message(args, sid):
    title = args.get("title", "Note")
    body = args.get("body_markdown", "")
    with Column(gap=3):
        H1(title)
        Markdown(body)


# ───────────────────── INTERACTIVE sections ────────────────────────


def _state_quiz(args, sid):
    qs = args.get("questions", []) or []
    return {f"{sid}_q{i}_pick": "" for i in range(len(qs))}


def _resolve_correct_letter(answer: Any, choices: list[str]) -> str:
    """Map the model's `answer` field to a letter (A/B/C/…).

    Accepts:
      • a verbatim choice string ("Albuquerque, NM")          [PREFERRED]
      • a 1-based integer or its string form ("1", 2, ...)
      • a single letter ("A".."Z") — last resort, often wrong because
        models like Gemini frequently reorder choices vs. the answer.

    Comparison is done case-insensitively and ignores leading "A. " prefixes
    in case the model echoed the letter into the choice text.
    """
    if not choices:
        return ""

    def norm(s: str) -> str:
        s = str(s).strip().lower()
        # strip a leading "a. " / "b) " etc.
        if len(s) > 2 and s[0].isalpha() and s[1] in ".):":
            s = s[2:].strip()
        return s

    norm_choices = [norm(c) for c in choices]

    if isinstance(answer, str):
        a = answer.strip()
        # Single letter? Only trust it if there's no text-match anywhere else.
        if len(a) == 1 and a.upper().isalpha():
            idx = ord(a.upper()) - ord("A")
            if 0 <= idx < len(choices):
                return a.upper()
        # Try verbatim text match.
        a_norm = norm(a)
        if a_norm in norm_choices:
            return chr(ord("A") + norm_choices.index(a_norm))
        # Try substring fallback (handles small whitespace/punctuation drift).
        for i, c in enumerate(norm_choices):
            if a_norm and (a_norm in c or c in a_norm):
                return chr(ord("A") + i)
    if isinstance(answer, int):
        # 1-based or 0-based — accept either if it lands on a valid choice.
        for cand in (answer - 1, answer):
            if 0 <= cand < len(choices):
                return chr(ord("A") + cand)
    return ""


def _section_quiz(args, sid):
    """Interactive quiz with clickable A/B/C/D buttons.

    Per question, clicking a choice writes "A"/"B"/… into state key
    `<sid>_qN_pick`. The "correct" letter is resolved from the model's
    `answer` field by `_resolve_correct_letter` — preferring verbatim text
    over a letter (because LLMs often shuffle choices vs the answer letter).
    """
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
                        # Choice buttons
                        with Column(gap=2):
                            for j, c in enumerate(q.get("choices", [])):
                                letter = chr(ord("A") + j)
                                Button(
                                    label=f"{letter}. {c}",
                                    variant="outline",
                                    on_click=SetState(state_key, letter),
                                )
                        Separator()
                        if not correct:
                            # Couldn't resolve answer to a choice — show a warning so
                            # the bug is visible rather than silently marking wrong.
                            with Card(css_class="border-yellow-500"):
                                with CardHeader():
                                    CardTitle("⚠ Quiz data error")
                                with CardContent():
                                    Text(
                                        f"The provided answer ({q.get('answer')!r}) "
                                        f"does not match any choice. Choices were: "
                                        f"{', '.join(choices)}"
                                    )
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
                                         f"Correct answer was {correct}. {correct_text}")
                                    Markdown(q.get("explanation") or "")
                                with CardFooter():
                                    Button(label="Try again", variant="ghost",
                                           on_click=SetState(state_key, ""))


def _state_counter(args, sid):
    return {f"{sid}_count": int(args.get("start", 0))}


def _section_counter(args, sid):
    """A simple +/- counter — demo of client-side state."""
    label = args.get("label", "Counter")
    step = int(args.get("step", 1))
    start = int(args.get("start", 0))
    key = f"{sid}_count"
    with Column(gap=4):
        H1(label)
        with Card(css_class="p-6"):
            with Row(gap=4, align="center"):
                Button(label="−", variant="outline",
                       on_click=SetState(key, f"{{{{ {key} - {step} }}}}"))
                with Card(css_class="p-4 min-w-32"):
                    Metric(label="value", value=f"{{{{ {key} }}}}")
                Button(label="+", variant="outline",
                       on_click=SetState(key, f"{{{{ {key} + {step} }}}}"))
                Separator(orientation="vertical")
                Button(label="Reset", variant="ghost",
                       on_click=SetState(key, start))


def _state_rating_filter(args, sid):
    return {f"{sid}_min": float(args.get("min_rating", 0))}


def _section_rating_filter(args, sid):
    """Slider that filters a list of shows by min rating, in real time."""
    shows = args.get("shows", []) or []
    title = args.get("title", "Filter Shows by Rating")
    key = f"{sid}_min"

    # Materialize ALL rows once with their numeric rating; filter is client-side.
    all_rows = [
        {
            "name": s.get("name", ""),
            "rating": float(s.get("rating") or 0),
            "genres": ", ".join(s.get("genres") or []),
            "status": s.get("status") or "",
        }
        for s in shows
    ]
    with Column(gap=4):
        H1(title)
        Text("Drag the slider to hide shows below that rating.")
        with Row(gap=4, align="center"):
            Text("Min rating:")
            Slider(name=key, min=0, max=10, step=0.5, css_class="w-64")
            Badge(label=f"{{{{ {key} }}}} ★")
        Text(f"Below: all {len(all_rows)} rows. Use the table search to narrow down.")
        DataTable(
            columns=[
                DataTableColumn(key="name", header="Name", sortable=True),
                DataTableColumn(key="rating", header="Rating", sortable=True),
                DataTableColumn(key="genres", header="Genres"),
                DataTableColumn(key="status", header="Status", sortable=True),
            ],
            rows=all_rows,
            search=True,
        )


def _state_toggle_summaries(args, sid):
    return {f"{sid}_show": True}


def _section_toggle_summaries(args, sid):
    """Toggle that hides/reveals the summary text for a list of shows."""
    shows = args.get("shows", []) or []
    title = args.get("title", "Show Summaries")
    key = f"{sid}_show"
    with Column(gap=4):
        H1(title)
        with Row(gap=3, align="center"):
            Switch(name=key)
            Text(f"Show summaries: {{{{ {key} }}}}")
        with Grid(columns=2, gap=4):
            for s in shows[:12]:
                with Card():
                    with CardHeader():
                        CardTitle(s.get("name", "Untitled"))
                        CardDescription(", ".join(s.get("genres") or []) or "—")
                    with CardContent():
                        with Row(gap=2):
                            Badge(f"★ {s.get('rating') or '—'}", variant="secondary")
                            Badge(s.get("status") or "—")
                        with If(f"{key}"):
                            Markdown(_clean_summary(s.get("summary"), 280) or "_No summary._")


def _state_accordion_faq(args, sid):
    return {}


def _section_accordion_faq(args, sid):
    """Collapsible FAQ / what-to-watch list. Built-in expand state."""
    title = args.get("title", "Notes")
    items = args.get("items", []) or []
    with Column(gap=4):
        H1(title)
        with Accordion():
            for it in items:
                with AccordionItem(value=str(it.get("title", "item"))[:32], title=it.get("title", "—")):
                    Markdown(it.get("body", ""))


# ───────────────────── public single-widget API ─────────────────────


def _wrap(section_fn, state_fn=None):
    """Public single-widget renderer (full page) for a section."""
    def render(**args):
        sid = "s0"
        state = state_fn(args, sid) if state_fn else None
        title = args.get("title") or args.get("topic") or "Watchlist"
        return _page(lambda: section_fn(args, sid), title=title, state=state)
    return render


show_grid           = _wrap(_section_show_grid)
show_table          = _wrap(_section_show_table)
show_detail         = _wrap(lambda a, s: _section_show_detail(a, s))
ratings_bar_chart   = _wrap(_section_bar_chart)
genre_pie_chart     = _wrap(_section_pie_chart)
ratings_line_chart  = _wrap(_section_line_chart)
metric_dashboard    = _wrap(_section_metric_dashboard)
quiz_widget         = _wrap(_section_quiz, _state_quiz)
counter_widget      = _wrap(_section_counter, _state_counter)
rating_filter_widget = _wrap(_section_rating_filter, _state_rating_filter)
toggle_summaries_widget = _wrap(_section_toggle_summaries, _state_toggle_summaries)
accordion_faq_widget = _wrap(_section_accordion_faq, _state_accordion_faq)


def message(title: str, body: str) -> str:
    return _page(lambda: _section_message({"title": title, "body_markdown": body}, "s0"), title)


def empty_state(message_text: str = "Ask me to fetch shows, manage your watchlist, or visualize ratings.") -> str:
    def build():
        with Column(gap=4):
            H1("Watchlist Tracker")
            Text(message_text)
            Markdown(
                "**Try one of these:**\n\n"
                "- *suggest 5 great crime drama shows and add them to my watchlist*\n"
                "- *show my watchlist as a table AND bar-chart their ratings*\n"
                "- *give me a dashboard for my watchlist*\n"
                "- *make a clickable quiz on Breaking Bad*\n"
                "- *let me filter my watchlist by minimum rating*\n"
            )
    return _page(build)


# ───────────────────── compose multiple widgets ────────────────────


# name -> (section_fn, state_init_fn or None)
SECTION_REGISTRY: dict[str, tuple[Callable, Callable | None]] = {
    "render_show_grid":            (_section_show_grid, None),
    "render_show_table":           (_section_show_table, None),
    "render_show_detail":          (_section_show_detail, None),
    "render_bar_chart_ratings":    (_section_bar_chart, None),
    "render_pie_chart_genres":     (_section_pie_chart, None),
    "render_line_chart_premiered": (_section_line_chart, None),
    "render_metric_dashboard":     (_section_metric_dashboard, None),
    "render_message":              (_section_message, None),
    "render_quiz":                 (_section_quiz, _state_quiz),
    "render_counter":              (_section_counter, _state_counter),
    "render_rating_filter":        (_section_rating_filter, _state_rating_filter),
    "render_toggle_summaries":     (_section_toggle_summaries, _state_toggle_summaries),
    "render_accordion_faq":        (_section_accordion_faq, _state_accordion_faq),
}


def compose(items: list[dict[str, Any]]) -> str:
    """Render a list of widget specs into ONE PrefabApp page, stacked."""
    if not items:
        return empty_state("(No widgets in plan.)")

    # 1) Aggregate initial state from interactive sections (namespaced by sid).
    state: dict[str, Any] = {}
    section_plan: list[tuple[str, dict, str]] = []
    for i, it in enumerate(items):
        wname = it.get("widget", "")
        wargs = it.get("args") or {}
        sid = f"s{i}"
        section_plan.append((wname, wargs, sid))
        entry = SECTION_REGISTRY.get(wname)
        if entry:
            _, state_fn = entry
            if state_fn:
                state.update(state_fn(wargs, sid))

    # 2) Render everything inside one PrefabApp with the aggregated state.
    def build_all():
        with Column(gap=10):
            for i, (wname, wargs, sid) in enumerate(section_plan):
                entry = SECTION_REGISTRY.get(wname)
                if entry is None:
                    _section_message(
                        {"title": f"Unknown widget: {wname}",
                         "body_markdown": f"No section registered for `{wname}`."},
                        sid,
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
