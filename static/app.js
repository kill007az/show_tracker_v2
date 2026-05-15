// Watchlist host — sidebar chat + dynamic Prefab iframe.

const sidebar = document.getElementById("sidebar");
const resizer = document.getElementById("resizer");
const history = document.getElementById("history");
const form = document.getElementById("chat-form");
const input = document.getElementById("chat-input");
const sendBtn = document.getElementById("send-btn");
const clearBtn = document.getElementById("clear-btn");
const status = document.getElementById("status");
const thinking = document.getElementById("thinking");
const frame = document.getElementById("dyn-frame");

// ── resizable sidebar ─────────────────────────────────────────────
let dragging = false;
resizer.addEventListener("mousedown", () => { dragging = true; document.body.style.userSelect = "none"; });
window.addEventListener("mouseup", () => { dragging = false; document.body.style.userSelect = ""; });
window.addEventListener("mousemove", (e) => {
  if (!dragging) return;
  const w = Math.min(Math.max(e.clientX, 220), window.innerWidth * 0.6);
  sidebar.style.width = w + "px";
});

// ── transcript renderer ───────────────────────────────────────────
function renderTranscript(transcript) {
  history.innerHTML = "";
  for (const m of transcript) {
    const div = document.createElement("div");
    div.className = "msg " + m.role;
    const head = document.createElement("div");
    head.textContent = m.role === "user" ? "you" : "agent";
    head.style.fontSize = "11px";
    head.style.color = "#6c7891";
    head.style.marginBottom = "4px";
    div.appendChild(head);
    const body = document.createElement("div");
    body.textContent = m.text || (m.role === "assistant" ? "(rendered widget)" : "");
    div.appendChild(body);
    if (m.tool_calls && m.tool_calls.length) {
      const ul = document.createElement("ul");
      ul.className = "tool-list";
      for (const tc of m.tool_calls) {
        const li = document.createElement("li");
        li.textContent = tc.summary;
        ul.appendChild(li);
      }
      div.appendChild(ul);
    }
    if (m.plan && m.plan.widgets && m.plan.widgets.length) {
      const pb = document.createElement("div");
      pb.className = "plan-box";
      const head = document.createElement("div");
      head.className = "plan-head";
      head.textContent = "▸ render plan (" + m.plan.widgets.length + " widget" +
                         (m.plan.widgets.length > 1 ? "s, stacked" : "") + ")";
      pb.appendChild(head);
      const wlist = document.createElement("ol");
      wlist.className = "plan-widgets";
      for (const w of m.plan.widgets) {
        const li = document.createElement("li");
        li.textContent = w.widget;
        wlist.appendChild(li);
      }
      pb.appendChild(wlist);
      const reason = document.createElement("div");
      reason.className = "plan-reasoning";
      reason.textContent = m.plan.reasoning || "";
      pb.appendChild(reason);
      div.appendChild(pb);
    }
    history.appendChild(div);
  }
  history.scrollTop = history.scrollHeight;
}

// ── chat send ─────────────────────────────────────────────────────
function appendPendingUser(message) {
  const div = document.createElement("div");
  div.className = "msg user pending";
  div.dataset.pending = "1";
  const head = document.createElement("div");
  head.textContent = "you";
  head.style.fontSize = "11px";
  head.style.color = "#6c7891";
  head.style.marginBottom = "4px";
  div.appendChild(head);
  const body = document.createElement("div");
  body.textContent = message;
  div.appendChild(body);
  history.appendChild(div);
  history.scrollTop = history.scrollHeight;
}

async function send(message) {
  sendBtn.disabled = true;
  appendPendingUser(message);
  thinking.hidden = false;
  status.textContent = "";
  try {
    const r = await fetch("/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message }),
    });
    if (!r.ok) throw new Error("HTTP " + r.status);
    const data = await r.json();
    renderTranscript(data.transcript);
    if (data.has_html) {
      // Cache-bust the iframe to force a re-fetch of /current
      frame.src = "/current?t=" + Date.now();
    }
    status.textContent = "";
  } catch (err) {
    status.textContent = "error: " + err.message;
  } finally {
    thinking.hidden = true;
    sendBtn.disabled = false;
    input.focus();
  }
}

form.addEventListener("submit", (e) => {
  e.preventDefault();
  const msg = input.value.trim();
  if (!msg) return;
  input.value = "";
  send(msg);
});

input.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey) {
    e.preventDefault();
    form.requestSubmit();
  }
});

// ── clear all ─────────────────────────────────────────────────────
clearBtn.addEventListener("click", async () => {
  if (!confirm("Clear conversation and de-render the dynamic side?")) return;
  await fetch("/clear", { method: "POST" });
  history.innerHTML = "";
  frame.src = "/current?t=" + Date.now();
  status.textContent = "cleared.";
  setTimeout(() => (status.textContent = ""), 1500);
});

// ── boot: load existing transcript if any ─────────────────────────
(async () => {
  try {
    const r = await fetch("/transcript");
    if (r.ok) {
      const d = await r.json();
      renderTranscript(d.transcript || []);
    }
  } catch {}
})();
