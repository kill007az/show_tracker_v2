# ✨ Shiny Dex — MCP Host for Shiny Pokémon Hunting

A from-scratch MCP **host** built on FastMCP + Prefab + Gemini, specialized for
shiny Pokémon hunting. Look up any Pokémon and see its regular and **shiny**
sprites side-by-side, start hunts with method/charm/chain bonuses, tap a live
encounter counter that persists on every click, visualize cumulative odds, and
celebrate when you catch one.

The dynamic right-hand panel is composed exclusively from Prefab components —
no hand-written HTML/JS ever lands in the dynamic side.

> Branch: `shiny-dex` (forked from the original `master` show-tracker example).

## Architecture

```
┌──────────────────────────── Browser ────────────────────────────┐
│  Sidebar (20%, resizable)        │  Dynamic side (Prefab only)  │
│  • chat transcript               │  <iframe src="/current">     │
│  • tool log + render plan        │      ↑ swapped each turn     │
│  • "thinking…" banner            │      (one composed PrefabApp │
│  • Clear All (wipes session +    │       page per turn)         │
│    hunts.json + shiny_dex.json)  │                              │
└────────────────┬─────────────────┴──────────────────────────────┘
                 │ POST /chat                      │ POST /api/hunts/{id}/…
                 ▼                                 ▼
       ┌─────────────────────────────────────────────────┐
       │  FastAPI host (app/main.py)                     │
       │  + Session(agent loop)  + live-counter routes   │
       └────────────┬────────────────────────────────────┘
                    │ tool.run(args) in-process
                    ▼
       ┌─────────────────────────────────────────────────┐
       │  FastMCP server (app/mcp_server.py)             │
       │   suggest_pokemon  →  Gemini (theme → names)    │
       │   fetch_pokemon    →  PokeAPI (sprites + stats) │
       │   hunts            →  CRUD hunts.json           │
       │   shiny_dex        →  CRUD shiny_dex.json       │
       │   calc_odds        →  pure-math shiny odds      │
       │   render_*  (13)   →  Prefab widgets            │
       └─────────────────────────────────────────────────┘
```

### Two-phase agent loop

Every user turn runs in two explicit phases. Same design as the show-tracker
parent: it prevents silent widget overwrites and surfaces "what is the agent
about to draw?" in the sidebar.

**Phase 1 — Plan.** Gemini sees only data tools + one terminal tool
`propose_ui(widgets=[…], reasoning="…")`. Render tools are NOT exposed.

**Phase 2 — Render.** Server validates the plan and composes every widget in
the list into ONE `PrefabApp` page, then serves it to the iframe.

### Live-counter persistence

The hero widget (`render_hunt_tracker`) is built for real shiny-hunting
ergonomics: tap +1 a thousand times without ever leaving the page.

Every counter button does two things in parallel:
1. **`SetState`** updates client-side state — instant visual feedback.
2. **`Fetch.post("/api/hunts/{id}/increment", body={"count": +1})`** persists
   the change to `hunts.json` on the spot. On success the server's
   authoritative count is written back into client state, so the counter
   stays consistent even if you mash the buttons faster than the network can
   keep up.

Result: every tap persists; reload the page and your count is still there.

## Tools

### Data tools

| Tool | Purpose |
|---|---|
| `suggest_pokemon(query, count)` | **Gemini-backed.** PokeAPI is name-based, so semantic queries (`"ghost types in Sword/Shield"`, `"good masuda eggs"`, `"shiny-locked legendaries"`) need to be translated to real names first. Returns lowercase PokeAPI slugs (`"alolan-vulpix"`, `"giratina-origin"`). |
| `fetch_pokemon(name_or_id)` | **PokeAPI lookup.** Returns sprites (regular + **shiny** + animated where available), stats, types, abilities, dex entry, generation, legendary/mythical flags. |
| `hunts(action, hunt?, hunt_id?, count?)` | `list / start / increment / set_count / complete / cancel / clear` on `hunts.json`. `complete` moves a hunt into `shiny_dex.json`. |
| `shiny_dex(action, entry?, pokemon?)` | `list / add / remove / clear` on `shiny_dex.json`. |
| `calc_odds(method, base_gen, charm, encounters)` | Pure-math shiny odds. Supports `gen2-5` (1/8192) and `gen6+` (1/4096) bases, all standard methods (random, masuda, chain-fishing, SOS, catch-combo, mass outbreak, Dynamax Adventure, raid-event), and the +2-roll shiny-charm bonus. Returns per-encounter probability, 1-in-N, cumulative probability, and median encounters. |

### Render tools (Prefab widgets)

**Pokémon visualization**
| Tool | What you get |
|---|---|
| `render_pokemon_detail` | **The visual centerpiece.** Regular vs **SHINY** sprite side-by-side, type badges, stat bars, dex entry, height/weight/abilities. |
| `render_pokemon_grid` | Card grid of Pokémon (official artwork + types + BST). |
| `render_stat_bar_chart` | Grouped bar chart of HP/Atk/Def/SpA/SpD/Spe across multiple Pokémon. |
| `render_type_pie` | Pie chart of type distribution across a list. |

**Hunt management** ✨
| Tool | What you get |
|---|---|
| **`render_hunt_tracker(hunt_id)`** | **HERO WIDGET.** Big shiny sprite + giant encounter count + `+1 / +10 / +50 / −1 / Reset / Mark Caught` buttons. Every button persists to `hunts.json` via `Fetch.post` on the spot. Live cumulative-odds % in the counter card. Progress bar against the median encounter count. |
| `render_hunt_list` | All active hunts as cards, with method, current count, cumulative %, and game tag. |
| `render_shiny_dex_grid` | Your trophy room — every caught shiny with its sprite, method, and encounter count. |
| `render_dashboard` | KPIs: total caught, active hunts, longest/shortest hunt, favourite method (with chart). |

**Odds**
| Tool | What you get |
|---|---|
| `render_odds_curve` | Line chart of cumulative shiny probability vs encounter number, for a given method config. |
| `render_method_compare` | Bar chart comparing all methods' median-encounters-to-find at a given base-gen + charm config, plus a sortable table. |

**Other**
| Tool | What you get |
|---|---|
| `render_quiz` | Interactive quiz (Pokémon trivia, type matchups, dex numbers). Verbatim-text answers — see "Quiz answer contract" in the parent README. |
| `render_accordion_pokedex` | Collapsible per-Pokémon entries. |
| `render_message` | Plain markdown panel for status / errors. |

### Server-side data hydration

A handful of render widgets (`render_hunt_tracker`, `render_hunt_list`,
`render_shiny_dex_grid`, `render_dashboard`) take only **identifiers** in their
`args` (or nothing). The server's `compose()` hydrates them from disk just
before render — so the agent never has to embed the full hunts/dex dataset into
its tool call. Smaller plans, less Gemini bandwidth, no stale data.

## Setup

```powershell
# 1. Conda env (already exists if you came from the show-tracker branch)
conda create -n prefab-assign python=3.11 -y
conda activate prefab-assign
pip install -r requirements.txt

# 2. API key
copy .env.example .env     # fill in GEMINI_API_KEY and (optional) GEMINI_MODEL

# 3. Run
uvicorn app.main:app --reload --port 8000
# open http://localhost:8000
```

## Try it

```
start a shiny hunt for ralts in pokemon violet, mass outbreak, with charm
```

```
fetch gardevoir and show me regular vs shiny
```

```
compare shiny hunting methods with the shiny charm
```

```
plot the odds curve for masuda method with charm out to 5000 eggs
```

```
suggest 6 pseudo-legendaries and bar-chart their base stats
```

```
quiz me on type matchups
```

```
show my hunter dashboard
```

Then start mashing **+1** on the hunt tracker — every tap writes to disk.

## HTTP surface

| Route | Method | Purpose |
|---|---|---|
| `/` | GET | Static shell (sidebar + iframe) |
| `/current` | GET | Latest composed Prefab HTML for the iframe |
| `/chat` | POST | One full agent turn |
| `/clear` | POST | Wipe session + `hunts.json` + `shiny_dex.json` |
| `/transcript` | GET | Replay current session (used on page load) |
| `/api/hunts/{id}/increment` | POST | `{count: int}` → updates `encounter_count`, returns new count. Called from inside Prefab via `Fetch.post`. |
| `/api/hunts/{id}/set_count` | POST | `{count: int}` → sets `encounter_count` absolute. |
| `/api/hunts/{id}/complete` | POST | Moves hunt → dex, returns the caught entry. |

## Layout

```
app/
  main.py        FastAPI app + chat + counter API
  agent.py       Two-phase Gemini agent loop
  mcp_server.py  FastMCP server: data tools + render_* tools
                   • compute_odds()       shared math
                   • METHOD_ROLLS         roll counts per method
                   • BASE_ODDS            gen2-5 vs gen6+
  widgets.py     Prefab widget builders
                   • _section_* / _state_*
                   • _odds_for / TYPE_COLORS / STAT_KEYS
                   • compose() with server-side data hydration
                   • hunt_tracker built on SetState + Fetch.post
static/
  index.html     Shell — sidebar + iframe
  app.js         Resize, optimistic user bubble, plan box, clear handler
  style.css      Dark theme + pulsing thinking banner
hunts.json       Active hunts (persisted)
shiny_dex.json   Caught shinies (persisted)
.env.example     GEMINI_API_KEY, GEMINI_MODEL
requirements.txt
```

## Notes / non-goals

- **Counter persistence is real but optimistic.** Local state increments instantly;
  the Fetch call writes to disk. If the network drops, you see an error toast and
  the local count may have drifted by a few — refresh the tracker (any chat turn
  re-renders it from disk) to resync.
- **Sprite caching at hunt-start.** The agent is prompted to copy `sprite_shiny`
  from `fetch_pokemon` into the hunt dict when starting a hunt, so the tracker
  widget can display the sprite without an extra API call on each render.
- **One renderer per turn.** The hunt-tracker page is re-rendered when the next
  chat turn fires. Counter state survives because it lives in `hunts.json`, not
  in the iframe; the new render reads the current count back from disk.
- **`/clear` is destructive.** It wipes the chat *and* both JSON files. There's
  no undo. Use the agent's `hunts(cancel, hunt_id)` for surgical removals.
