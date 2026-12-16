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
  balanceType: "PRACTICE",
};

/* The REST endpoints return a bare list; older builds wrapped it in an
 * object. Accept either rather than silently rendering an empty table. */
function asList(payload, key) {
  if (Array.isArray(payload)) return payload;
  if (payload && Array.isArray(payload[key])) return payload[key];
  return [];
}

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
    candles = asList(await r.json(), "candles");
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

/* Terminal grids share one renderer so filtering, sorting and Clear
 * behave identically across Trades, Assets and History. Each caller keeps
 * its rows as arrays of cells plus a parallel `raw` array of comparable
 * values, so sorting compares numbers as numbers rather than as the
 * formatted strings the user sees. */
const sortState = {};   // tableId -> {col, dir}

function table(el, cols, rows, raws) {
  const id = el.id;
  const st = sortState[id];
  const data = rows.map((cells, i) => ({ cells, raw: (raws && raws[i]) || cells }));

  const filtered = data.filter((d) => matchesFilters(d.raw, cols));
  if (st) {
    const dir = st.dir === "asc" ? 1 : -1;
    filtered.sort((a, b) => {
      const x = a.raw[st.col], y = b.raw[st.col];
      if (typeof x === "number" && typeof y === "number") return (x - y) * dir;
      return String(x).localeCompare(String(y)) * dir;
    });
  }

  el.innerHTML =
    `<tr>${cols.map((c, i) => {
      const on = st && st.col === i;
      const arrow = on ? `<span class="arrow">${st.dir === "asc" ? "▲" : "▼"}</span>` : "";
      return `<th class="sortable" data-col="${i}"
                  aria-sort="${on ? (st.dir === "asc" ? "ascending" : "descending") : "none"}">${c}${arrow}</th>`;
    }).join("")}</tr>` +
    filtered.map((d) => `<tr>${d.cells.map((v) => `<td>${v}</td>`).join("")}</tr>`).join("");

  el.querySelectorAll("th.sortable").forEach((th) => {
    th.onclick = () => {
      const col = +th.dataset.col;
      const cur = sortState[id];
      sortState[id] = { col, dir: cur && cur.col === col && cur.dir === "asc" ? "desc" : "asc" };
      lastRender[id] && lastRender[id]();
    };
  });

  $("fltCount").textContent = filtered.length === data.length
    ? `${data.length} rows`
    : `${filtered.length} of ${data.length}`;
}

const lastRender = {};   // tableId -> re-render closure, for sort/filter

/* A row survives if it matches the free-text box, the strategy select and
 * the result select. Columns are matched by header name so the same logic
 * works on tables with different shapes. */
function matchesFilters(raw, cols) {
  const text = $("fltText").value.trim().toLowerCase();
  if (text && !raw.some((v) => String(v).toLowerCase().includes(text))) return false;

  const strat = $("fltStrategy").value;
  if (strat) {
    const i = cols.indexOf("Strategy");
    if (i >= 0 && String(raw[i]) !== strat) return false;
  }
  const res = $("fltResult").value;
  if (res) {
    const i = cols.indexOf("Result");
    if (i >= 0 && String(raw[i]).toLowerCase() !== res) return false;
  }
  return true;
}

function renderAssets() {
  const rows = Object.entries(state.assets).map(([a, x]) => [
    a, fmt(x.payout, 0) + "%", (x.signal || "none").toUpperCase(),
    `${x.strength ?? 0}/10`, x.streak ?? 0, x.confirmed ? "yes" : "",
    x.htf_trend || "",
  ]);
  const cols = ["Asset", "Payout", "Signal", "Strength", "Streak", "Confirmed", "5m trend"];
  const raws = Object.entries(state.assets).map(([a, x]) => [
    a, x.payout || 0, x.signal || "none", x.strength || 0,
    x.streak || 0, x.confirmed ? "yes" : "", x.htf_trend || "",
  ]);
  lastRender.assetsGrid = () => table($("assetsGrid"), cols, rows, raws);
  lastRender.assetsGrid();
}

async function loadTrades() {
  const r = await fetch("/api/trades?limit=200");
  const list = asList(await r.json(), "trades");
  const cols = ["Time", "Strategy", "Asset", "Dir", "Amount", "Result", "P/L", "Level"];
  const rows = list.map((t) => [
    new Date((t.opened_at || 0) * 1000).toLocaleTimeString(),
    t.strategy || "—", t.asset, (t.direction || "").toUpperCase(), fmt(t.amount),
    t.result || "open",
    `<span class="${sign(t.profit)}">${t.profit != null ? fmt(t.profit) : ""}</span>`,
    t.martingale_level ?? "",
  ]);
  const raws = list.map((t) => [
    t.opened_at || 0, t.strategy || "—", t.asset || "", t.direction || "",
    t.amount || 0, t.result || "open", t.profit || 0, t.martingale_level || 0,
  ]);
  lastRender.tradesGrid = () => table($("tradesGrid"), cols, rows, raws);
  lastRender.tradesGrid();
  refreshStrategyFilter(list.map((t) => t.strategy));
}

async function loadHistory() {
  const r = await fetch("/api/sessions?limit=100");
  const list = asList(await r.json(), "sessions");
  const cols = ["Started", "Strategy", "Market", "Balance", "W/L/T", "Win rate", "P/L", "Stopped"];
  const rows = list.map((s) => {
    const n = (s.wins || 0) + (s.losses || 0);
    return [
      new Date((s.started_at || 0) * 1000).toLocaleString(),
      s.strategy || "—",
      (s.market_type || "").toUpperCase(), s.balance_type || "",
      `${s.wins || 0}W/${s.losses || 0}L/${s.ties || 0}T`,
      n ? fmt((100 * (s.wins || 0)) / n, 1) + "%" : "–",
      `<span class="${sign(s.total_pl)}">${fmt(s.total_pl)}</span>`,
      s.stop_reason || "",
    ];
  });
  const raws = list.map((s) => {
    const n = (s.wins || 0) + (s.losses || 0);
    return [s.started_at || 0, s.strategy || "—", s.market_type || "",
            s.balance_type || "", n, n ? (100 * (s.wins || 0)) / n : 0,
            s.total_pl || 0, s.stop_reason || ""];
  });
  lastRender.historyGrid = () => table($("historyGrid"), cols, rows, raws);
  lastRender.historyGrid();
  refreshStrategyFilter(list.map((s) => s.strategy));
}

/* The strategy dropdown is built from what the data actually contains, so
 * retired or renamed strategies still appear while their rows exist. */
const knownStrategies = new Set();
function refreshStrategyFilter(names) {
  let added = false;
  names.filter(Boolean).forEach((n) => { if (!knownStrategies.has(n)) { knownStrategies.add(n); added = true; } });
  if (!added) return;
  const sel = $("fltStrategy"), keep = sel.value;
  sel.innerHTML = `<option value="">All strategies</option>` +
    [...knownStrategies].sort().map((n) => `<option value="${n}">${n}</option>`).join("");
  sel.value = keep;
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

/* Simulator and Real are mutually exclusive: the simulator never touches
 * a broker balance, so offering an account choice alongside it would be a
 * lie about where the money is. */
function syncAccountSwitch() {
  const sim = $("cfgDemo").checked;
  document.querySelectorAll(".seg").forEach((b) => {
    b.disabled = sim;
    b.classList.toggle("active", !sim && b.dataset.balance === state.balanceType);
  });
  $("acctWarn").hidden = sim || state.balanceType !== "REAL";
}

document.querySelectorAll(".seg").forEach((b) => {
  b.onclick = () => { state.balanceType = b.dataset.balance; syncAccountSwitch(); };
});

/* Mode lives in the trade panel, next to the account it affects -- it was
 * previously a checkbox hidden behind a rail icon, which made going live
 * undiscoverable. */
document.querySelectorAll(".mode").forEach((b) => {
  b.onclick = () => {
    $("cfgDemo").checked = b.dataset.mode === "sim";
    $("cfgDemo").dispatchEvent(new Event("change"));
    syncMode();
  };
});

function syncMode() {
  const sim = $("cfgDemo").checked;
  document.querySelectorAll(".mode").forEach((b) =>
    b.classList.toggle("active", (b.dataset.mode === "sim") === sim));
  syncAccountSwitch();
}

function rerenderGrids() {
  Object.values(lastRender).forEach((fn) => fn && fn());
}
["fltText", "fltStrategy", "fltResult"].forEach((id) => {
  $(id).addEventListener("input", rerenderGrids);
  $(id).addEventListener("change", rerenderGrids);
});

/* Clear means "clear what I am looking at". On the Journal that is the
 * log; on a grid it is the filters and sort, which is what is actually in
 * the way there. */
$("btnClear").onclick = () => {
  const active = document.querySelector(".tab.active").dataset.tab;
  if (active === "journal") {
    $("journal").innerHTML = "";
    journal("journal cleared");
    return;
  }
  $("fltText").value = "";
  $("fltStrategy").value = "";
  $("fltResult").value = "";
  Object.keys(sortState).forEach((k) => delete sortState[k]);
  rerenderGrids();
};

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
    balance_type: $("cfgDemo").checked ? "PRACTICE" : state.balanceType,
    strategy: state.selected,
    strategy_params: state.params[state.selected] || {},
  };

  // Real money is the one irreversible action in this app. State the
  // stake, the ladder exposure and the measured edge, then ask once.
  if (!body.demo && body.balance_type === "REAL") {
    const m = MEASURED.find((x) => x[0] === state.selected);
    const be = 100 / (1 + (body.min_payout / 100 || 0.8));
    const ok = confirm(
      `Start a REAL-money session?\n\n` +
      `Strategy: ${state.selected}\n` +
      `Stake: ${body.amount} per trade, up to ${body.max_trades} trades\n` +
      `Martingale can take one sequence to ${(body.amount * 3.5).toFixed(0)}\n\n` +
      `Backtested win rate: ${m ? m[1] + "%" : "unknown"}\n` +
      `Breakeven at ${body.min_payout}% payout: ${be.toFixed(1)}%\n\n` +
      `These orders cannot be undone.`
    );
    if (!ok) { journal("real-money session cancelled"); return; }
  }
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

$("cfgDemo").onchange = () => {
  $("speedRow").style.display = $("cfgDemo").checked ? "" : "none";
  syncMode();
};

async function poll() {
  try { applyStatus(await (await fetch("/api/status")).json()); } catch (e) {}
}

$("cfgMarket").addEventListener("change", () => {
  $("expiry").textContent = $("cfgMarket").value === "blitz" ? "00:01:00" : "00:02:00";
});


/* ------------------------------------------------------- trading sessions

 * Everything is shown in SAST, which never shifts. London and New York do,
 * twice a year, so their hours are declared in their OWN timezones and
 * converted at render time via Intl -- hardcoding SAST offsets would
 * silently drift by an hour after each changeover.
 */

const BASE_TZ = "Africa/Johannesburg";

const MARKETS = [
  { name: "Sydney", tz: "Australia/Sydney", open: 7,  close: 16 },
  { name: "Tokyo",  tz: "Asia/Tokyo",       open: 9,  close: 18 },
  { name: "London", tz: "Europe/London",    open: 8,  close: 16.5 },
  { name: "New York", tz: "America/New_York", open: 8, close: 17 },
];

/* Minutes that `tz` is ahead of UTC at `date`, DST included. */
function tzOffsetMinutes(tz, date) {
  const dtf = new Intl.DateTimeFormat("en-US", {
    timeZone: tz, hour12: false,
    year: "numeric", month: "2-digit", day: "2-digit",
    hour: "2-digit", minute: "2-digit", second: "2-digit",
  });
  const p = {};
  dtf.formatToParts(date).forEach((x) => (p[x.type] = x.value));
  const asUTC = Date.UTC(+p.year, +p.month - 1, +p.day,
                         +p.hour % 24, +p.minute, +p.second);
  return (asUTC - date.getTime()) / 60000;
}

/* Local wall-clock time and weekday inside a timezone. */
function localParts(tz, date) {
  const dtf = new Intl.DateTimeFormat("en-US", {
    timeZone: tz, hour12: false, weekday: "short",
    hour: "2-digit", minute: "2-digit",
  });
  const p = {};
  dtf.formatToParts(date).forEach((x) => (p[x.type] = x.value));
  return { hours: (+p.hour % 24) + (+p.minute) / 60, weekday: p.weekday };
}

const hhmm = (mins) => {
  const m = ((mins % 1440) + 1440) % 1440;
  return `${String(Math.floor(m / 60)).padStart(2, "0")}:${String(Math.round(m % 60)).padStart(2, "0")}`;
};

function sessionState(now = new Date()) {
  const baseOff = tzOffsetMinutes(BASE_TZ, now);
  return MARKETS.map((m) => {
    const { hours, weekday } = localParts(m.tz, now);
    const weekend = weekday === "Sat" || weekday === "Sun";
    const open = !weekend && hours >= m.open && hours < m.close;
    // the same instant expressed in SAST
    const shift = baseOff - tzOffsetMinutes(m.tz, now);
    return {
      ...m, open, weekend,
      openSast: m.open * 60 + shift,
      closeSast: m.close * 60 + shift,
      minsToChange: Math.round((open ? m.close - hours : m.open - hours) * 60),
    };
  });
}

function renderSessions() {
  const now = new Date();
  const states = sessionState(now);
  const openNow = states.filter((s) => s.open).map((s) => s.name);

  $("sastClock").textContent = new Intl.DateTimeFormat("en-GB", {
    timeZone: BASE_TZ, hour12: false, hour: "2-digit", minute: "2-digit",
  }).format(now);

  const label = $("windowLabel");
  if (openNow.includes("London") && openNow.includes("New York")) {
    label.textContent = "London + New York overlap — peak liquidity";
    label.className = "window-label peak";
  } else if (openNow.length === 0) {
    label.textContent = "All major sessions closed";
    label.className = "window-label closed";
  } else if (openNow.length === 1 && (openNow[0] === "Sydney")) {
    label.textContent = "Sydney only — thinnest book";
    label.className = "window-label thin";
  } else {
    label.textContent = openNow.join(" + ") + " session";
    label.className = "window-label";
  }

  $("sessionChips").innerHTML = states.map((s) =>
    `<span class="session-chip${s.open ? " open" : ""}"
           title="${s.name}: ${hhmm(s.openSast)}–${hhmm(s.closeSast)} SAST">` +
    `${s.open ? "●" : "○"} ${s.name} ${hhmm(s.openSast)}–${hhmm(s.closeSast)}</span>`
  ).join("");

  // soonest upcoming open or close, whichever comes first
  const soonest = states
    .filter((s) => !s.weekend && s.minsToChange > 0)
    .sort((a, b) => a.minsToChange - b.minsToChange)[0];
  $("nextChange").textContent = soonest
    ? `${soonest.name} ${soonest.open ? "closes" : "opens"} in ` +
      `${Math.floor(soonest.minsToChange / 60)}h ${soonest.minsToChange % 60}m`
    : "";
}

renderSessions();
setInterval(renderSessions, 30000);

renderMeasured();
syncMode();
loadStrategies();
loadTrades();
loadHistory();
poll();
connect();
setInterval(poll, 4000);
