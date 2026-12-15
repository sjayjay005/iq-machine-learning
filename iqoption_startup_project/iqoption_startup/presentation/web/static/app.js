/* IQ Terminal front end.
 *
 * Three regions, each fed from one source:
 *   navigator  <- /api/strategies  (discovered strategies + their inputs)
 *   charts     <- ANALYSIS events  (one card per watched asset)
 *   terminal   <- the /ws event stream and the REST history endpoints
 *
 * No framework and no build step: the server is a plain FastAPI app and
 * this stays a file you can read top to bottom.
 */

const $ = (id) => document.getElementById(id);
const fmt = (n, d = 2) => (n == null || isNaN(n) ? "–" : Number(n).toFixed(d));
const sign = (n) => (n > 0 ? "pos" : n < 0 ? "neg" : "");

const state = {
  strategies: [],
  selected: null,
  params: {},        // strategy name -> {param: value}
  assets: {},        // asset -> latest analysis
  running: false,
  focus: null,
};

/* ------------------------------------------------------------ navigator */

async function loadStrategies() {
  const r = await fetch("/api/strategies");
  const data = await r.json();
  state.strategies = data.strategies;
  selectStrategy(data.default || (data.strategies[0] || {}).name);
  renderStrategyList();
}

function renderStrategyList() {
  const ul = $("strategyList");
  ul.innerHTML = "";
  state.strategies.forEach((s) => {
    const li = document.createElement("li");
    li.className = s.name === state.selected ? "active" : "";
    li.innerHTML = `<div class="sname">${s.name}</div>
                    <div class="sdesc">${s.description}</div>`;
    li.onclick = () => { selectStrategy(s.name); renderStrategyList(); };
    ul.appendChild(li);
  });
}

function selectStrategy(name) {
  state.selected = name;
  const s = state.strategies.find((x) => x.name === name);
  if (!s) return;
  if (!state.params[name]) {
    state.params[name] = {};
    s.params.forEach((p) => (state.params[name][p.name] = p.default));
  }
  renderParams(s);
}

function renderParams(s) {
  const box = $("params");
  box.innerHTML = "";
  if (!s.params.length) {
    box.innerHTML = `<div class="nav-note">No inputs.</div>`;
    return;
  }
  s.params.forEach((p) => {
    const cur = state.params[s.name][p.name];
    const label = document.createElement("label");
    if (p.kind === "bool") label.className = "check";
    const input = document.createElement("input");

    if (p.kind === "bool") {
      input.type = "checkbox";
      input.checked = !!cur;
      input.onchange = () => (state.params[s.name][p.name] = input.checked);
      label.appendChild(input);
      label.appendChild(document.createTextNode(" " + p.label));
    } else {
      input.type = "number";
      input.step = p.kind === "int" ? "1" : "any";
      input.value = cur;
      input.onchange = () => {
        const v = parseFloat(input.value);
        state.params[s.name][p.name] = p.kind === "int" ? Math.round(v) : v;
      };
      label.appendChild(document.createTextNode(p.label));
      label.appendChild(input);
    }
    if (p.help) label.title = p.help;
    box.appendChild(label);
  });

  const tf = document.createElement("div");
  tf.className = "nav-note";
  tf.textContent = `Candles: ${s.timeframes.join("s, ")}s`;
  box.appendChild(tf);
}

/* ---------------------------------------------------------------- charts */

function chartCard(asset) {
  let el = document.getElementById("chart-" + asset);
  if (el) return el;
  const empty = $("chartsEmpty");
  if (empty) empty.remove();
  el = document.createElement("div");
  el.className = "chart";
  el.id = "chart-" + asset;
  el.innerHTML = `<div class="chart-head">
      <span class="asset">${asset}</span>
      <span class="payout"></span>
      <span class="sig"></span>
    </div><svg viewBox="0 0 400 170" preserveAspectRatio="none"></svg>`;
  $("charts").appendChild(el);
  return el;
}

/* Candles plus whatever the strategy asked to plot. The strategy supplies
 * named series in its Signal.plot, so a Bollinger strategy draws bands and
 * an Alligator draws its moving averages, with no change here. */
async function drawChart(asset, analysis) {
  const card = chartCard(asset);
  card.className = "chart" + (analysis.confirmed ? " signal-" + analysis.signal : "");
  card.querySelector(".payout").textContent =
    analysis.payout != null ? `payout ${fmt(analysis.payout, 0)}%` : "";
  const sig = card.querySelector(".sig");
  sig.textContent = analysis.signal && analysis.signal !== "none"
    ? `${analysis.signal.toUpperCase()} ${analysis.strength}/10` : "–";
  sig.className = "sig " + (analysis.signal === "call" ? "pos"
    : analysis.signal === "put" ? "neg" : "");

  let candles = [];
  try {
    const r = await fetch(`/api/chart/${encodeURIComponent(asset)}`);
    candles = (await r.json()).candles || [];
  } catch (e) { /* chart is best-effort; the journal still tells the story */ }
  if (!candles.length) return;

  const svg = card.querySelector("svg");
  const W = 400, H = 170, pad = 6;
  const lows = candles.map((c) => c.min), highs = candles.map((c) => c.max);
  const overlays = ["upper_band", "middle_band", "lower_band", "jaws", "lips"]
    .filter((k) => analysis[k] != null);
  overlays.forEach((k) => { lows.push(analysis[k]); highs.push(analysis[k]); });

  const lo = Math.min(...lows), hi = Math.max(...highs);
  const span = hi - lo || 1;
  const y = (v) => pad + (1 - (v - lo) / span) * (H - 2 * pad);
  const bw = (W - 2 * pad) / candles.length;

  let out = "";
  candles.forEach((c, i) => {
    const x = pad + i * bw + bw / 2;
    const up = c.close >= c.open;
    const col = up ? "var(--up)" : "var(--down)";
    out += `<line x1="${x}" y1="${y(c.max)}" x2="${x}" y2="${y(c.min)}" stroke="${col}" stroke-width="1"/>`;
    const top = y(Math.max(c.open, c.close));
    const h = Math.max(1, Math.abs(y(c.open) - y(c.close)));
    out += `<rect x="${x - bw * 0.3}" y="${top}" width="${bw * 0.6}" height="${h}" fill="${col}"/>`;
  });

  const colours = { upper_band: "#5c6b7f", middle_band: "#8b97a6",
                    lower_band: "#5c6b7f", jaws: "#4c8dff", lips: "#e0a030" };
  overlays.forEach((k) => {
    const yy = y(analysis[k]);
    const dash = k === "middle_band" ? ' stroke-dasharray="3 3"' : "";
    out += `<line x1="${pad}" y1="${yy}" x2="${W - pad}" y2="${yy}" stroke="${colours[k] || "#8b97a6"}" stroke-width="1"${dash}/>`;
  });

  svg.innerHTML = out;
}

/* -------------------------------------------------------------- terminal */

function journal(text, cls = "") {
  const box = $("journal");
  const atBottom = box.scrollHeight - box.scrollTop - box.clientHeight < 40;
  const row = document.createElement("div");
  row.className = "row " + cls;
  const ts = new Date().toLocaleTimeString();
  row.innerHTML = `<span class="ts">${ts}</span>${text}`;
  box.appendChild(row);
  while (box.childElementCount > 500) box.removeChild(box.firstChild);
  if (atBottom) box.scrollTop = box.scrollHeight;
}

function table(el, cols, rows) {
  el.innerHTML = `<tr>${cols.map((c) => `<th>${c}</th>`).join("")}</tr>` +
    rows.map((r) => `<tr>${r.map((v) => `<td>${v}</td>`).join("")}</tr>`).join("");
}

function renderAssets() {
  const rows = Object.entries(state.assets).map(([a, x]) => [
    a, fmt(x.payout, 0) + "%", (x.signal || "none").toUpperCase(),
    `${x.strength ?? 0}/10`, x.streak ?? 0, x.confirmed ? "yes" : "",
    x.htf_trend || "",
  ]);
  table($("assetsGrid"), ["Asset", "Payout", "Signal", "Strength", "Streak", "Confirmed", "5m trend"], rows);
}

async function loadTrades() {
  const r = await fetch("/api/trades?limit=100");
  const rows = ((await r.json()).trades || []).map((t) => [
    new Date((t.opened_at || 0) * 1000).toLocaleTimeString(),
    t.asset, (t.direction || "").toUpperCase(), fmt(t.amount),
    t.result || "open",
    `<span class="${sign(t.profit)}">${t.profit != null ? fmt(t.profit) : ""}</span>`,
    t.martingale_level ?? "",
  ]);
  table($("tradesGrid"), ["Time", "Asset", "Dir", "Amount", "Result", "P/L", "Level"], rows);
}

async function loadHistory() {
  const r = await fetch("/api/sessions?limit=50");
  const rows = ((await r.json()).sessions || []).map((s) => {
    const n = (s.wins || 0) + (s.losses || 0);
    return [
      new Date((s.started_at || 0) * 1000).toLocaleString(),
      (s.market_type || "").toUpperCase(), s.balance_type || "",
      `${s.wins || 0}W/${s.losses || 0}L/${s.ties || 0}T`,
      n ? fmt((100 * (s.wins || 0)) / n, 1) + "%" : "–",
      `<span class="${sign(s.total_pl)}">${fmt(s.total_pl)}</span>`,
      s.stop_reason || "",
    ];
  });
  table($("historyGrid"), ["Started", "Market", "Balance", "W/L/T", "Win rate", "P/L", "Stopped"], rows);
}

/* ---------------------------------------------------------------- status */

function applyStatus(s) {
  state.running = s.state === "running";
  $("state").textContent = s.state || "idle";
  $("state").className = "chip " + (s.state || "idle");
  $("railState").className = "rail-state " + (s.state || "idle");
  $("balance").textContent = fmt(s.balance);
  const mode = s.demo ? "SIM" : (s.balance_type || "");
  $("balanceMode").textContent = mode;
  $("balanceMode").className = "pill" + (mode === "REAL" ? " real" : "");
  const pl = s.total_pl ?? 0;
  $("pl").textContent = (pl > 0 ? "+" : "") + fmt(pl);
  $("pl").className = "value " + sign(pl);
  $("trades").textContent = `${s.trades_today ?? 0}/${s.max_trades ?? "–"}`;
  const n = (s.wins || 0) + (s.losses || 0);
  $("winrate").textContent = n ? fmt((100 * (s.wins || 0)) / n, 1) + "%" : "–";
  $("btnStart").disabled = state.running;
  $("btnStop").disabled = !state.running;
}

/* ---------------------------------------------------------------- events */

function onEvent(ev) {
  const p = ev.payload || {};
  switch (ev.type) {
    case "status":   journal(p.message); break;
    case "analysis":
      state.assets[p.asset] = p;
      if (!state.focus) state.focus = p.asset;
      drawChart(p.asset, p);
      renderAssets();
      renderInstrumentTabs();
      if (p.payout != null) $("payoutTop").textContent = fmt(p.payout, 0) + "%";
      if (p.confirmed) armDirection(p.signal);
      break;
    case "signal_confirmed":
      journal(`${p.asset}: ${(p.direction || "").toUpperCase()} confirmed (${p.strength}/10, streak ${p.streak})`, "ev-signal");
      break;
    case "trade_opened":
      journal(`OPEN  ${p.asset} ${(p.direction || "").toUpperCase()} ${fmt(p.amount)} #${p.order_id}`);
      loadTrades();
      break;
    case "trade_result":
      journal(`CLOSE ${p.asset} ${(p.result || "").toUpperCase()} ${fmt(p.profit)}`,
              p.result === "win" ? "ev-win" : p.result === "lose" ? "ev-lose" : "");
      loadTrades();
      break;
    case "balance":  applyStatus({ ...p, state: state.running ? "running" : "idle" }); break;
    case "mode_changed": journal(`mode: ${p.mode}`); break;
    case "error":    journal(p.message, "ev-error"); break;
    case "session_started": journal(`session started — ${p.market_type} on ${p.balance_type}`); loadHistory(); break;
    case "session_ended":   journal(`session ended (${p.reason})`); loadHistory(); loadTrades(); break;
  }
}

function connect() {
  const ws = new WebSocket(`ws://${location.host}/ws`);
  ws.onmessage = (m) => { try { onEvent(JSON.parse(m.data)); } catch (e) {} };
  ws.onclose = () => { journal("event stream closed — reconnecting in 3s", "ev-error"); setTimeout(connect, 3000); };
}


/* ------------------------------------------------------- rail + tabs */

document.querySelectorAll(".rail-btn").forEach((b) => {
  b.onclick = () => {
    document.querySelectorAll(".rail-btn").forEach((x) => x.classList.remove("active"));
    b.classList.add("active");
    document.querySelectorAll(".side-left .panel").forEach((p) => {
      p.hidden = p.dataset.panel !== b.dataset.panel;
    });
  };
});

/* Instrument tabs mirror IQ Option's: one per watched asset, the active
 * one scrolls its chart into view. The underline carries the signal
 * colour so the whole watchlist reads at a glance. */
function renderInstrumentTabs() {
  const bar = $("instrumentTabs");
  const names = Object.keys(state.assets);
  bar.innerHTML = "";
  names.forEach((a) => {
    const x = state.assets[a];
    const b = document.createElement("button");
    b.className = "itab" + (a === state.focus ? " active" : "") +
      (x.confirmed && x.signal !== "none" ? " " + x.signal : "");
    b.innerHTML = `${a} <span class="pct">${fmt(x.payout, 0)}%</span>`;
    b.onclick = () => {
      state.focus = a;
      renderInstrumentTabs();
      document.getElementById("chart-" + a)?.scrollIntoView({ behavior: "smooth", block: "nearest" });
    };
    bar.appendChild(b);
  });
}

/* The HIGHER/LOWER blocks are a readout, not a control: this app does not
 * take manual trades. They light up to show what the strategy just chose. */
function armDirection(dir) {
  document.querySelectorAll(".dir").forEach((d) => d.classList.remove("armed"));
  if (dir === "call") document.querySelector(".dir.up")?.classList.add("armed");
  if (dir === "put") document.querySelector(".dir.down")?.classList.add("armed");
}

const MEASURED = [
  ["bollinger_bands", 50.3, "12,889"],
  ["course_method_1", 49.7, "760"],
  ["course_method_2", 51.3, "2,273"],
  ["alligator_rsi", 48.1, "2,720"],
];

function renderMeasured() {
  const payout = parseFloat($("cfgMinPayout").value) / 100 || 0.8;
  const be = 100 / (1 + payout);
  $("breakeven").textContent = be.toFixed(1) + "%";
  $("measured").innerHTML =
    `<table>${MEASURED.map(([n, wr, t]) =>
      `<tr><td>${n}</td><td class="${wr < be ? "below" : ""}">${wr}%</td><td>${t}</td></tr>`
    ).join("")}</table>
     <p>Backtested win rate, flat stake. Breakeven at the configured
     ${(payout * 100).toFixed(0)}% payout is <strong>${be.toFixed(1)}%</strong>.
     Red means the strategy loses money at that payout.</p>`;
}

$("amtUp").onclick = () => { $("cfgAmount").value = Math.max(1, (+$("cfgAmount").value || 0) + 1); };
$("amtDown").onclick = () => { $("cfgAmount").value = Math.max(1, (+$("cfgAmount").value || 0) - 1); };
$("cfgMinPayout").addEventListener("change", renderMeasured);

/* ---------------------------------------------------------------- wiring */

$("btnStart").onclick = async () => {
  const body = {
    market_type: $("cfgMarket").value,
    amount: parseFloat($("cfgAmount").value),
    max_trades: parseInt($("cfgMaxTrades").value, 10),
    min_payout: parseFloat($("cfgMinPayout").value),
    demo: $("cfgDemo").checked,
    speed: parseFloat($("cfgSpeed").value),
    strategy: state.selected,
    strategy_params: state.params[state.selected] || {},
  };
  const r = await fetch("/api/session/start", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!r.ok) {
    const e = await r.json().catch(() => ({}));
    journal("start failed: " + (e.detail || r.status), "ev-error");
    return;
  }
  journal(`starting ${state.selected} on ${body.market_type}${body.demo ? " (simulator)" : ""}`);
};

$("btnStop").onclick = async () => {
  await fetch("/api/session/stop", { method: "POST" });
  journal("stop requested");
};

document.querySelectorAll(".tab").forEach((t) => {
  t.onclick = () => {
    document.querySelectorAll(".tab").forEach((x) => x.classList.remove("active"));
    document.querySelectorAll(".tabpane").forEach((x) => x.classList.remove("active"));
    t.classList.add("active");
    $(t.dataset.tab).classList.add("active");
    if (t.dataset.tab === "tradesTab") loadTrades();
    if (t.dataset.tab === "historyTab") loadHistory();
  };
});

$("cfgDemo").onchange = () => { $("speedRow").style.display = $("cfgDemo").checked ? "" : "none"; };

async function poll() {
  try { applyStatus(await (await fetch("/api/status")).json()); } catch (e) {}
}

$("cfgMarket").addEventListener("change", () => {
  $("expiry").textContent = $("cfgMarket").value === "blitz" ? "00:01:00" : "00:02:00";
});

renderMeasured();
loadStrategies();
loadTrades();
loadHistory();
poll();
connect();
setInterval(poll, 4000);
