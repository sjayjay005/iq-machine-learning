/* IQ Option trading dashboard — vanilla JS, hand-rolled SVG charts */
"use strict";

const $ = (id) => document.getElementById(id);
const fmt = (n, d = 2) => (n == null || isNaN(n)) ? "–" : Number(n).toFixed(d);
const fmtSign = (n) => (n == null || isNaN(n)) ? "–" : (n >= 0 ? "+" : "") + Number(n).toFixed(2);
const timeHM = (ts) => new Date(ts * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });

const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

// ---------------------------------------------------------------- tabs
document.querySelectorAll("nav.tabs button").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll("nav.tabs button").forEach((b) => b.classList.remove("active"));
    document.querySelectorAll(".view").forEach((v) => v.classList.remove("active"));
    btn.classList.add("active");
    $("view-" + btn.dataset.view).classList.add("active");
    if (btn.dataset.view === "history") loadHistory();
    if (btn.dataset.view === "analytics") loadAnalytics();
    if (btn.dataset.view === "chart") loadChart();
  });
});

// ---------------------------------------------------------------- state
let status = { state: "idle" };
let balancePoints = [];       // [{ts, balance}] for the live session
let currentSession = null;

// ---------------------------------------------------------------- controls
$("btnStart").addEventListener("click", async () => {
  const body = {
    market_type: $("cfgMarket").value,
    amount: parseFloat($("cfgAmount").value) || 1,
    max_trades: parseInt($("cfgMaxTrades").value) || 15,
    min_payout: parseFloat($("cfgMinPayout").value) || 70,
    demo: $("cfgDemo").checked,
    speed: parseFloat($("cfgSpeed").value) || 60,
  };
  $("btnStart").disabled = true;
  try {
    const res = await fetch("/api/session/start", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    if (!res.ok) throw new Error((await res.json()).detail || res.statusText);
    const data = await res.json();
    currentSession = data.session_id;
    balancePoints = [];
    clearFeed();
    addFeedRow("Session started: " + data.session_id);
  } catch (e) {
    addFeedRow("Start failed: " + e.message, "err");
    $("btnStart").disabled = false;
  }
  refreshStatus();
});

$("btnStop").addEventListener("click", async () => {
  try { await fetch("/api/session/stop", { method: "POST" }); } catch (_) {}
  addFeedRow("Stop requested…");
});

// ---------------------------------------------------------------- status
async function refreshStatus() {
  try {
    const res = await fetch("/api/status");
    status = await res.json();
  } catch (_) { return; }
  renderStatus();
}

function renderStatus() {
  const running = status.state === "running" || status.state === "connecting";
  const pill = $("statusPill");
  pill.textContent = status.state || "idle";
  pill.classList.toggle("running", status.state === "running");
  $("demoPill").hidden = !status.demo;
  const modePill = $("modePill");
  if (status.mode) { modePill.hidden = false; modePill.textContent = status.mode; }
  else modePill.hidden = true;

  $("btnStart").disabled = running;
  $("btnStop").disabled = !running;

  $("tBalance").textContent = fmt(status.balance);
  $("tBalanceSub").textContent = status.starting_balance != null
    ? `started at ${fmt(status.starting_balance)}` : "";
  const pl = status.total_pl;
  const plEl = $("tPl");
  plEl.textContent = fmtSign(pl);
  plEl.className = "value " + (pl > 0 ? "pos" : pl < 0 ? "neg" : "");
  $("tPlSub").textContent = status.stop_reason ? `ended: ${status.stop_reason}` : "";
  $("tWinRate").textContent = status.win_rate != null ? fmt(status.win_rate, 1) + "%" : "–";
  $("tRecord").textContent = status.wins != null
    ? `${status.wins}W / ${status.losses}L / ${status.ties}T` : "";
  $("tTrades").textContent = status.trades_today != null
    ? `${status.trades_today} / ${status.max_trades}` : "–";

  renderAssetTable(status.assets || {});
  renderMartingale(status.martingale || {});
}

function renderAssetTable(assets) {
  const names = Object.keys(assets);
  if (!names.length) return;
  const rows = names.map((name) => {
    const a = assets[name];
    const sig = a.signal !== "none"
      ? `<span class="dir ${a.signal}">${a.signal.toUpperCase()} ${a.strength}/10</span>`
      : `<span class="muted">–</span>`;
    const factors = (a.factors || [])
      .map((f) => `${f.name} (${f.call > 0 ? "+" + f.call + "c" : ""}${f.put > 0 ? "+" + f.put + "p" : ""})`)
      .slice(0, 4).join(", ");
    return `<tr>
      <td>${name}</td>
      <td class="num">${fmt(a.close, 5)}</td>
      <td class="num">${fmt(a.payout, 0)}%</td>
      <td>${sig}</td>
      <td class="num">${a.streak || 0}</td>
      <td>${a.htf_trend || "–"}</td>
      <td class="muted">${factors}</td>
    </tr>`;
  }).join("");
  $("assetTable").innerHTML = `<table>
    <thead><tr><th>Asset</th><th class="num">Close</th><th class="num">Payout</th>
    <th>Signal</th><th class="num">Streak</th><th>5m trend</th><th>Top factors</th></tr></thead>
    <tbody>${rows}</tbody></table>`;
}

function renderMartingale(levels) {
  const names = Object.keys(levels);
  if (!names.length) return;
  const rows = names.map((n) =>
    `<tr><td>${n}</td><td class="num">${levels[n].level}</td>
     <td class="num">${fmt(levels[n].next_amount)}</td></tr>`).join("");
  $("martingaleTable").innerHTML = `<table>
    <thead><tr><th>Asset</th><th class="num">Level</th><th class="num">Next amount</th></tr></thead>
    <tbody>${rows}</tbody></table>`;
}

// ---------------------------------------------------------------- event feed
function clearFeed() { $("feed").innerHTML = ""; }

function addFeedRow(text, cls = "") {
  const feed = $("feed");
  const empty = feed.querySelector(".empty");
  if (empty) empty.remove();
  const row = document.createElement("div");
  row.className = "row";
  row.innerHTML = `<span class="t">${new Date().toLocaleTimeString()}</span>
    <span class="${cls}">${text}</span>`;
  feed.prepend(row);
  while (feed.children.length > 200) feed.lastChild.remove();
}

function handleEvent(msg) {
  const p = msg.payload || {};
  switch (msg.type) {
    case "status": addFeedRow(p.message); break;
    case "signal_confirmed":
      addFeedRow(`${p.asset}: ${p.direction.toUpperCase()} confirmed (strength ${p.strength}/10)`);
      break;
    case "trade_opened":
      addFeedRow(`Trade opened — ${p.asset} ${p.direction.toUpperCase()} ${fmt(p.amount)}`);
      break;
    case "trade_result":
      addFeedRow(`Result — ${p.asset} ${p.direction.toUpperCase()}: ${p.result.toUpperCase()} (${fmtSign(p.profit)})`,
        p.result === "lose" ? "warn" : "");
      break;
    case "balance":
      balancePoints.push({ ts: msg.ts, balance: p.balance });
      drawBalanceChart();
      break;
    case "mode_changed": addFeedRow("Mode: " + p.mode, "warn"); break;
    case "error": addFeedRow(p.message, "err"); break;
    case "session_ended":
      addFeedRow(`Session ended (${p.reason}) — P/L ${fmtSign(p.total_pl)}`);
      break;
  }
  refreshStatus();
}

// ---------------------------------------------------------------- websocket
function connectWs() {
  const proto = location.protocol === "https:" ? "wss" : "ws";
  const ws = new WebSocket(`${proto}://${location.host}/ws`);
  ws.onmessage = (e) => {
    const msg = JSON.parse(e.data);
    if (msg.type === "hello") { status = msg.payload; renderStatus(); return; }
    handleEvent(msg);
  };
  ws.onclose = () => setTimeout(connectWs, 2000);
  setInterval(() => { if (ws.readyState === 1) ws.send("ping"); }, 25000);
}

// ---------------------------------------------------------------- SVG helpers
const NS = "http://www.w3.org/2000/svg";

function svgEl(tag, attrs) {
  const el = document.createElementNS(NS, tag);
  for (const k in attrs) el.setAttribute(k, attrs[k]);
  return el;
}

function makeSvg(box, W, H) {
  box.innerHTML = "";
  const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}` });
  box.appendChild(svg);
  let tip = box.querySelector(".chart-tip");
  if (!tip) {
    tip = document.createElement("div");
    tip.className = "chart-tip";
    box.appendChild(tip);
  }
  return { svg, tip };
}

function scale(domainMin, domainMax, rangeMin, rangeMax) {
  const d = domainMax - domainMin || 1;
  return (v) => rangeMin + ((v - domainMin) / d) * (rangeMax - rangeMin);
}

function drawAxis(svg, x0, x1, y0, y1, yTicks, yFmt) {
  for (const t of yTicks) {
    svg.appendChild(svgEl("line", {
      x1: x0, x2: x1, y1: t.y, y2: t.y,
      stroke: css("--grid"), "stroke-width": 1,
    }));
    const lbl = svgEl("text", {
      x: x0 - 6, y: t.y + 4, "text-anchor": "end",
      "font-size": 11, fill: css("--text-muted"),
    });
    lbl.textContent = yFmt(t.v);
    svg.appendChild(lbl);
  }
  svg.appendChild(svgEl("line", {
    x1: x0, x2: x1, y1: y1, y2: y1, stroke: css("--baseline"), "stroke-width": 1,
  }));
}

function niceTicks(min, max, n = 4) {
  if (min === max) { min -= 1; max += 1; }
  const step = (max - min) / n;
  const ticks = [];
  for (let i = 0; i <= n; i++) ticks.push(min + step * i);
  return ticks;
}

// ---------------------------------------------------------------- line chart
function drawLineChart(boxId, points, { yFmt = (v) => fmt(v), color = "--series-1", xIsTime = true } = {}) {
  const box = $(boxId);
  if (!points || points.length < 2) return;
  const W = 560, H = 220, padL = 52, padR = 12, padT = 10, padB = 24;
  const { svg, tip } = makeSvg(box, W, H);

  const xs = points.map((p) => p.x), ys = points.map((p) => p.y);
  const yMin = Math.min(...ys), yMax = Math.max(...ys);
  const yPad = (yMax - yMin) * 0.1 || Math.abs(yMax) * 0.05 || 1;
  const sx = scale(Math.min(...xs), Math.max(...xs), padL, W - padR);
  const sy = scale(yMin - yPad, yMax + yPad, H - padB, padT);

  drawAxis(svg, padL, W - padR, padT, H - padB,
    niceTicks(yMin - yPad, yMax + yPad).map((v) => ({ v, y: sy(v) })), yFmt);

  const d = points.map((p, i) => `${i ? "L" : "M"}${sx(p.x).toFixed(1)},${sy(p.y).toFixed(1)}`).join("");
  svg.appendChild(svgEl("path", { d, fill: "none", stroke: css(color), "stroke-width": 2 }));

  // crosshair + tooltip
  const dot = svgEl("circle", { r: 4, fill: css(color), stroke: css("--surface-1"), "stroke-width": 2, opacity: 0 });
  svg.appendChild(dot);
  svg.addEventListener("mousemove", (e) => {
    const rect = svg.getBoundingClientRect();
    const mx = ((e.clientX - rect.left) / rect.width) * W;
    let best = 0, bd = Infinity;
    points.forEach((p, i) => {
      const dd = Math.abs(sx(p.x) - mx);
      if (dd < bd) { bd = dd; best = i; }
    });
    const p = points[best];
    dot.setAttribute("cx", sx(p.x)); dot.setAttribute("cy", sy(p.y));
    dot.setAttribute("opacity", 1);
    tip.style.display = "block";
    tip.style.left = Math.min((sx(p.x) / W) * rect.width + 10, rect.width - 130) + "px";
    tip.style.top = (sy(p.y) / H) * rect.height - 10 + "px";
    tip.innerHTML = `<span class="k">${xIsTime ? timeHM(p.x) : p.x}</span>${yFmt(p.y)}`;
  });
  svg.addEventListener("mouseleave", () => { tip.style.display = "none"; dot.setAttribute("opacity", 0); });
}

function drawBalanceChart() {
  if (balancePoints.length < 2) return;
  drawLineChart("balanceChart",
    balancePoints.map((p) => ({ x: p.ts, y: p.balance })),
    { yFmt: (v) => fmt(v, 0) });
}

// ---------------------------------------------------------------- bar chart
function drawBarChart(boxId, rows, { label, value, yFmt = (v) => fmt(v, 0), signed = false }) {
  const box = $(boxId);
  if (!rows || !rows.length) return;
  const W = 560, H = 240, padL = 52, padR = 12, padT = 10, padB = 40;
  const { svg, tip } = makeSvg(box, W, H);

  const vals = rows.map(value);
  const vMax = Math.max(...vals, 0), vMin = Math.min(...vals, 0);
  const sy = scale(vMin, vMax || 1, H - padB, padT);
  const zero = sy(0);
  const bw = Math.min(40, ((W - padL - padR) / rows.length) - 2);

  drawAxis(svg, padL, W - padR, padT, H - padB,
    niceTicks(vMin, vMax || 1).map((v) => ({ v, y: sy(v) })), yFmt);

  rows.forEach((r, i) => {
    const v = value(r);
    const x = padL + ((W - padL - padR) / rows.length) * i + 1;
    const y = v >= 0 ? sy(v) : zero;
    const h = Math.abs(sy(v) - zero);
    const color = signed ? (v >= 0 ? css("--good") : css("--critical")) : css("--series-1");
    const rect = svgEl("rect", {
      x, y, width: bw, height: Math.max(h, 1), fill: color, rx: 3,
    });
    svg.appendChild(rect);
    const lbl = svgEl("text", {
      x: x + bw / 2, y: H - padB + 14, "text-anchor": "middle",
      "font-size": 10, fill: css("--text-muted"),
    });
    lbl.textContent = String(label(r)).replace("-OTC", "");
    if (rows.length > 12 && i % 2 === 1) lbl.textContent = "";
    svg.appendChild(lbl);
    rect.addEventListener("mousemove", (e) => {
      const rct = svg.getBoundingClientRect();
      tip.style.display = "block";
      tip.style.left = Math.min(((x + bw / 2) / W) * rct.width, rct.width - 130) + "px";
      tip.style.top = (y / H) * rct.height - 8 + "px";
      tip.innerHTML = `<span class="k">${label(r)}</span>${yFmt(v)}`;
    });
    rect.addEventListener("mouseleave", () => { tip.style.display = "none"; });
  });
}

// ---------------------------------------------------------------- candlestick
async function loadChart() {
  const sel = $("chartAsset");
  if (!sel.options.length) {
    const assets = ["EURUSD-OTC", "GBPUSD-OTC", "USDCHF-OTC", "EURJPY-OTC",
      "NZDUSD-OTC", "EURGBP-OTC", "GBPCAD-OTC"];
    for (const a of assets) sel.add(new Option(a, a));
  }
  const asset = sel.value;
  const tf = $("chartTf").value;
  let data;
  try {
    const res = await fetch(`/api/chart/${encodeURIComponent(asset)}?timeframe=${tf}&count=60`);
    if (!res.ok) throw new Error((await res.json()).detail || res.statusText);
    data = await res.json();
  } catch (e) {
    $("candleChart").innerHTML = `<div class="empty">${e.message}</div>`;
    return;
  }
  drawCandles(data);
}

function drawCandles(data) {
  const box = $("candleChart");
  const candles = data.candles.filter((c) => c.close != null);
  if (candles.length < 2) { box.innerHTML = `<div class="empty">Not enough data</div>`; return; }
  const W = 1100, H = 380, padL = 64, padR = 12, padT = 10, padB = 26;
  const { svg, tip } = makeSvg(box, W, H);

  const lows = candles.map((c) => c.low ?? c.close);
  const highs = candles.map((c) => c.high ?? c.close);
  const bandVals = candles.flatMap((c) => [c.upper, c.lower]).filter((v) => v != null);
  const yMin = Math.min(...lows, ...bandVals);
  const yMax = Math.max(...highs, ...bandVals);
  const yPad = (yMax - yMin) * 0.06 || 0.0005;
  const sy = scale(yMin - yPad, yMax + yPad, H - padB, padT);
  const slot = (W - padL - padR) / candles.length;
  const cx = (i) => padL + slot * i + slot / 2;
  const bw = Math.max(3, Math.min(12, slot * 0.6));

  drawAxis(svg, padL, W - padR, padT, H - padB,
    niceTicks(yMin - yPad, yMax + yPad).map((v) => ({ v, y: sy(v) })),
    (v) => fmt(v, 5));

  // Bollinger band area + lines
  const bandPath = (key) => candles
    .map((c, i) => c[key] == null ? null : `${cx(i).toFixed(1)},${sy(c[key]).toFixed(1)}`)
    .map((pt, i) => pt ? (i && candles[i - 1][key] != null ? "L" : "M") + pt : "")
    .join("");
  const blue = css("--series-1");
  const upper = candles.filter((c) => c.upper != null);
  if (upper.length > 1) {
    const areaD = bandPath("upper")
      + candles.slice().reverse()
        .map((c, ri) => {
          const i = candles.length - 1 - ri;
          return c.lower == null ? "" : `L${cx(i).toFixed(1)},${sy(c.lower).toFixed(1)}`;
        }).join("").replace(/^L/, "L") + "Z";
    svg.appendChild(svgEl("path", { d: areaD, fill: blue, opacity: 0.07, stroke: "none" }));
    for (const key of ["upper", "middle", "lower"]) {
      svg.appendChild(svgEl("path", {
        d: bandPath(key), fill: "none", stroke: blue,
        "stroke-width": key === "middle" ? 1 : 1.5,
        "stroke-dasharray": key === "middle" ? "4 3" : "none",
        opacity: 0.75,
      }));
    }
  }

  // candles
  candles.forEach((c, i) => {
    const up = c.close >= c.open;
    const color = up ? css("--good") : css("--critical");
    if (c.high != null && c.low != null) {
      svg.appendChild(svgEl("line", {
        x1: cx(i), x2: cx(i), y1: sy(c.high), y2: sy(c.low),
        stroke: color, "stroke-width": 1,
      }));
    }
    const bodyTop = sy(Math.max(c.open, c.close));
    const bodyH = Math.max(Math.abs(sy(c.open) - sy(c.close)), 1);
    const rect = svgEl("rect", {
      x: cx(i) - bw / 2, y: bodyTop, width: bw, height: bodyH,
      fill: color, rx: 1.5, stroke: css("--surface-1"), "stroke-width": 0.5,
    });
    svg.appendChild(rect);
    rect.addEventListener("mousemove", () => {
      const rct = svg.getBoundingClientRect();
      tip.style.display = "block";
      tip.style.left = Math.min((cx(i) / W) * rct.width + 8, rct.width - 170) + "px";
      tip.style.top = (bodyTop / H) * rct.height - 8 + "px";
      tip.innerHTML = `<span class="k">${timeHM(c.time)}</span>O ${fmt(c.open, 5)} C ${fmt(c.close, 5)}<br>
        <span class="k">H/L</span>${fmt(c.high, 5)} / ${fmt(c.low, 5)}`;
    });
    rect.addEventListener("mouseleave", () => { tip.style.display = "none"; });
  });

  // trade markers within range
  const t0 = candles[0].time, t1 = candles[candles.length - 1].time;
  (data.markers || []).filter((m) => m.time >= t0 && m.time <= t1 + 120).forEach((m) => {
    let idx = candles.findIndex((c) => c.time >= m.time);
    if (idx < 0) idx = candles.length - 1;
    const isCall = m.direction === "call";
    const y = isCall ? H - padB - 6 : padT + 8;
    const mark = svgEl("text", {
      x: cx(idx), y, "text-anchor": "middle", "font-size": 13,
      fill: m.result === "win" ? css("--good") : m.result === "lose" ? css("--critical") : css("--text-muted"),
    });
    mark.textContent = isCall ? "▲" : "▼";
    svg.appendChild(mark);
  });
}

$("btnChartRefresh").addEventListener("click", loadChart);
$("chartAsset").addEventListener("change", loadChart);
$("chartTf").addEventListener("change", loadChart);

// ---------------------------------------------------------------- history
async function loadHistory() {
  try {
    const [sessions, trades] = await Promise.all([
      fetch("/api/sessions").then((r) => r.json()),
      fetch("/api/trades?limit=100").then((r) => r.json()),
    ]);
    if (sessions.length) {
      $("sessionsTable").innerHTML = `<table>
        <thead><tr><th>Started</th><th>Market</th><th class="num">W/L/T</th>
        <th class="num">P/L</th><th>Ended by</th></tr></thead><tbody>` +
        sessions.map((s) => `<tr>
          <td>${new Date(s.started_at * 1000).toLocaleString()}${s.demo ? ' <span class="pill demo">demo</span>' : ""}</td>
          <td>${(s.market_type || "").toUpperCase()}</td>
          <td class="num">${s.wins}/${s.losses}/${s.ties}</td>
          <td class="num ${s.total_pl > 0 ? "result win" : s.total_pl < 0 ? "result lose" : ""}">${fmtSign(s.total_pl)}</td>
          <td class="muted">${s.stop_reason || (s.ended_at ? "?" : "running")}</td>
        </tr>`).join("") + "</tbody></table>";
    }
    if (trades.length) {
      $("tradesTable").innerHTML = `<table>
        <thead><tr><th>Time</th><th>Asset</th><th>Dir</th><th class="num">Amount</th>
        <th>Result</th><th class="num">P/L</th></tr></thead><tbody>` +
        trades.map((t) => `<tr>
          <td>${new Date(t.opened_at * 1000).toLocaleTimeString()}</td>
          <td>${t.asset}</td>
          <td><span class="dir ${t.direction}">${t.direction.toUpperCase()}</span></td>
          <td class="num">${fmt(t.amount)}</td>
          <td><span class="result ${t.result || ""}">${(t.result || "open").toUpperCase()}</span></td>
          <td class="num">${t.profit != null ? fmtSign(t.profit) : "–"}</td>
        </tr>`).join("") + "</tbody></table>";
    }
  } catch (_) {}
}

// ---------------------------------------------------------------- analytics
async function loadAnalytics() {
  let a;
  try { a = await fetch("/api/analytics").then((r) => r.json()); } catch (_) { return; }
  const t = a.totals || {};
  $("aTrades").textContent = t.trades ?? "–";
  const decided = (t.wins || 0) + (t.losses || 0) + (t.ties || 0);
  $("aWinRate").textContent = decided ? fmt((t.wins / decided) * 100, 1) + "%" : "–";
  $("aRecord").textContent = decided ? `${t.wins}W / ${t.losses}L / ${t.ties}T` : "";
  const plEl = $("aPl");
  plEl.textContent = fmtSign(t.total_pl);
  plEl.className = "value " + (t.total_pl > 0 ? "pos" : t.total_pl < 0 ? "neg" : "");

  if (a.cumulative && a.cumulative.length > 1) {
    drawLineChart("cumChart",
      a.cumulative.map((r) => ({ x: r.ts, y: r.cumulative_pl })),
      { yFmt: (v) => fmtSign(v), color: "--series-1" });
  }
  if (a.by_asset && a.by_asset.length) {
    drawBarChart("assetPlChart", a.by_asset,
      { label: (r) => r.asset, value: (r) => r.pl, yFmt: (v) => fmtSign(v), signed: true });
  }
  if (a.by_hour && a.by_hour.length) {
    drawBarChart("hourChart", a.by_hour, {
      label: (r) => r.hour + "h",
      value: (r) => r.trades ? (r.wins / r.trades) * 100 : 0,
      yFmt: (v) => fmt(v, 0) + "%",
    });
  }
  if (a.by_strength && a.by_strength.length) {
    drawBarChart("strengthChart", a.by_strength, {
      label: (r) => r.strength + "/10",
      value: (r) => r.trades ? (r.wins / r.trades) * 100 : 0,
      yFmt: (v) => fmt(v, 0) + "%",
    });
  }
}

// ---------------------------------------------------------------- boot
connectWs();
refreshStatus();
setInterval(refreshStatus, 5000);
