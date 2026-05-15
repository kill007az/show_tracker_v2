# Watchlist MCP Host

A from-scratch MCP **host** (not a server) built on FastMCP + Prefab.
The dynamic right-hand panel is composed exclusively from Prefab components
— no hand-written HTML/JS in the dynamic side.

## Architecture

```
┌──────────────────────────── Browser ────────────────────────────┐
│  Sidebar (20%, resizable)        │  Dynamic side (Prefab only) │
│  • chat history + tool log       │  <iframe src="/current">    │
│  • input box                     │      ↑ swapped each turn    │
│  • Clear All button              │                              │
└────────────────┬─────────────────┴─────────────────────────────┘
                 │ POST /chat
                 ▼
       ┌─────────────────────┐
       │   FastAPI host      │
       │  + agent.Session    │  ← Gemini function-calling loop
       └────────┬────────────┘
                │ tool.run(args)
                ▼
       ┌─────────────────────┐
       │   FastMCP server    │
       │  fetch_shows        │  ← TVMaze
       │  watchlist          │  ← watchlist.json CRUD
       │  render_* (×9)      │  ← return Prefab HTML
       └─────────────────────┘
```

## Tools the agent has

| Tool | Purpose |
|---|---|
| `fetch_shows(query, limit)` | Search TVMaze |
| `watchlist(action, show?, show_id?)` | `list / add / remove / clear` on `watchlist.json` |
| `render_show_grid` | Card grid (poster, rating, summary) |
| `render_show_table` | Sortable / searchable DataTable |
| `render_show_detail` | Single-show page |
| `render_bar_chart_ratings` | Bar chart |
| `render_pie_chart_genres` | Pie chart |
| `render_line_chart_premiered` | Line chart over time |
| `render_metric_dashboard` | KPI cards + table |
| `render_quiz` | Tabbed multi-question quiz |
| `render_message` | Plain markdown panel |

The system prompt requires the agent to finish every turn with exactly one
`render_*` call so the user always sees a UI.

## Setup

```powershell
# 1. Create the conda env (already done if you followed the build):
conda create -n prefab-assign python=3.11 -y
conda activate prefab-assign
pip install -r requirements.txt

# 2. API key
copy .env.example .env
#  → fill in GEMINI_API_KEY (and optionally change GEMINI_MODEL)

# 3. Run
uvicorn app.main:app --reload --port 8000
# open http://localhost:8000
```

## Try it

```
fetch some drama shows for me, add them to my watchlist and then create a bar chart of their ratings
```

Then follow up with:

```
ok now make a small quiz on Breaking Bad
```

The dynamic side re-renders each turn entirely from Prefab components —
the agent picks the right `render_*` widget via structured tool calls.

## Layout

```
app/
  main.py        FastAPI app + routes
  agent.py       Gemini agent loop (in-process FastMCP client)
  mcp_server.py  FastMCP server: data tools + render_* widget tools
  widgets.py     Prefab widget builders (PrefabApp.html() per widget)
static/
  index.html     Shell: sidebar + iframe (the only hand-written HTML)
  app.js         Sidebar/chat/clear/resize logic
  style.css
watchlist.json   Local persistence
.env.example     GEMINI_API_KEY, GEMINI_MODEL
```
