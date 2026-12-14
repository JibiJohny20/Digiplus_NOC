const COLORS = { "0": "#d5ecd4", "1": "#d64545", "P": "#3b73c4", "2": "#b8bcc2", "3": "#e5a00d" };
const NAMES = { "0": "OK", "1": "Down, not planned", "P": "Planned down", "2": "Missing", "3": "Sleeping suspect" };
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const LW = 112, RH = 14, GAP = 8;   // label column width, row height, gap between sites (pixels)
let map = null, shown = [], rowY = [], selected = null;
let incidents = [], suspects = [], filter = "all", tab = "overview";
const drawers = { overview: [], map: [], sleep: [] };   // functions that paint canvases for each tab

const $ = id => document.getElementById(id);
const fmt = ts => `${+ts.slice(8, 10)} ${MONTHS[+ts.slice(5, 7) - 1]} ${ts.slice(11, 16)}`;
const hourOf = ts => +ts.slice(11, 13) + +ts.slice(14, 16) / 60;
const siteOf = cell => cell.slice(0, cell.lastIndexOf("-"));
const minutes = i => (Date.parse(i.end) - Date.parse(i.start)) / 60000;
const gb = v => v.toFixed(v >= 10 ? 0 : v >= 1 ? 1 : 2);

// Data only ever enters the page as textContent, so nothing needs HTML escaping.
function el(tag, text = "", className = "") {
  const node = document.createElement(tag);
  node.textContent = text;
  node.className = className;
  return node;
}

async function getJSON(url) {
  const response = await fetch(url);
  if (!response.ok) throw new Error(`${url} returned ${response.status}`);
  return response.json();
}

function fail(id, error) {
  $(id).replaceChildren(el("p", `Could not load: ${error.message}. Check the server, then reload.`, "error"));
}

// Tabs: show one panel, then paint its canvases (hidden canvases have no width).
function show(name) {
  tab = name;
  for (const b of document.querySelectorAll("[data-tab]")) b.setAttribute("aria-selected", b.dataset.tab === name);
  for (const p of ["overview", "map", "sleep"]) $("panel-" + p).hidden = p !== name;
  drawers[name].forEach(f => f());
}
function register(name, f) { drawers[name].push(f); if (tab === name) f(); }
document.querySelectorAll("[data-tab]").forEach(b => b.onclick = () => show(b.dataset.tab));
addEventListener("resize", () => drawers[tab].forEach(f => f()));

// Make a canvas sharp: backing store is scaled by devicePixelRatio, drawing stays in CSS pixels.
function fit(canvas, h) {
  const d = devicePixelRatio || 1, w = canvas.clientWidth;
  canvas.width = w * d;
  canvas.height = h * d;
  canvas.style.height = h + "px";
  const g = canvas.getContext("2d");
  g.scale(d, d);
  return [g, w];
}

// Shared line chart. lines: [{pts: [{x, y} or null for a gap], color, dash}], o: {xmax, shade, xtitle, ytitle}
function lineChart(canvas, lines, o) {
  const h = 220, L = 52, R = 12, T = 12, B = 44;
  const [g, w] = fit(canvas, h);
  const max = Math.max(0.001, ...lines.flatMap(l => l.pts.filter(Boolean).map(p => p.y)));
  const X = x => L + x / o.xmax * (w - L - R), Y = y => T + (h - T - B) * (1 - y / max);
  g.font = "11px system-ui";
  g.fillStyle = "#fbebc4";
  for (const [a, b] of o.shade || []) g.fillRect(X(a), T, X(b) - X(a), h - T - B);
  g.fillStyle = "#5f6b76";
  g.strokeStyle = "#dde2e6";
  g.textAlign = "right";
  for (const f of [0, 0.5, 1]) {
    g.beginPath(); g.moveTo(L, Y(max * f)); g.lineTo(w - R, Y(max * f)); g.stroke();
    g.fillText(gb(max * f), L - 8, Y(max * f) + 4);
  }
  g.textAlign = "center";
  for (let x = 0; x <= o.xmax; x += 4) g.fillText(String(x).padStart(2, "0"), X(x), h - B + 16);
  g.fillText(o.xtitle, L + (w - L - R) / 2, h - 8);
  g.save();
  g.translate(12, T + (h - T - B) / 2);
  g.rotate(-Math.PI / 2);
  g.fillText(o.ytitle, 0, 0);
  g.restore();
  g.lineWidth = 2;
  for (const line of lines) {
    g.strokeStyle = line.color;
    g.setLineDash(line.dash ? [6, 4] : []);
    g.beginPath();
    let pen = false;                       // false = next point starts a new segment
    for (const p of line.pts) {
      if (!p) { pen = false; continue; }
      pen ? g.lineTo(X(p.x), Y(p.y)) : g.moveTo(X(p.x), Y(p.y));
      pen = true;
    }
    g.stroke();
  }
  g.setLineDash([]);
}

// Overview: summary cards (problems first)
function showStats(s, meanPrb) {
  const cards = [["Unplanned incidents", s.unplanned, "down"], ["Sleeping suspects", s.suspects, "sleep"],
                 ["Planned incidents", s.planned, "planned"], ["Total GB", s.total_gb, ""],
                 ["Mean PRB", meanPrb, ""]];
  $("stats").replaceChildren(...cards.map(([name, value, kind]) => {
    const card = el("div", name, "stat " + kind);
    const text = typeof value === "number" ? value.toLocaleString("en", { maximumFractionDigits: 1 }) : "n/a";
    card.prepend(el("b", text));
    return card;
  }));
  if (s.handover_ref) $("ref").textContent = `Handover ${s.handover_ref}`;
}

function showQuality(a) {
  const q = a.quality;
  const rows = [["Rows read", q.rows_read], ["Duplicates removed", q.duplicates_removed],
                ["Late rows dropped", q.late_rows_dropped], ["Missing cell-intervals", q.missing_cell_intervals]];
  $("quality").replaceChildren(...rows.map(([name, v]) => {
    const box = el("div", name, "muted");
    box.prepend(el("b", v.toLocaleString("en")));
    return box;
  }));
}

function showHourly(a) {
  const day = (values, i) => values.map((y, x) => y == null ? null : { x, y });
  register("overview", () => lineChart($("hourly-chart"), [
    { pts: day(a.hourly.day1), color: "#8a939b", dash: true },
    { pts: day(a.hourly.day2), color: "#0f6e6e" }],
    { xmax: 23, xtitle: "Hour of day (UTC)", ytitle: "GB per hour" }));
}

async function loadOverview() {
  const [s, a] = await Promise.all([getJSON("/api/summary"),
    getJSON("/api/analytics").catch(e => { fail("quality", e); fail("hourly", e); return null; })]);
  showStats(s, s.mean_prb ?? a?.mean_prb);
  if (a) { showQuality(a); showHourly(a); }
}

function showAttention() {
  const rows = incidents.filter(i => !i.planned).sort((a, b) => minutes(b) - minutes(a)).map(i => {
    const row = el("div", "", "item");
    row.append(el("span", "Unplanned", "badge down"), el("b", i.site_id),
      el("span", `${i.cells.join(", ")}, ${fmt(i.start)} to ${fmt(i.end)}, ${minutes(i)} min`));
    row.onclick = () => jump(i.cells[0], i.start);
    return row;
  });
  for (const s of suspects) {
    const row = el("div", "", "item");
    row.append(el("span", "Sleeping", "badge sleep"), el("b", s.cell_id),
      el("span", `${fmt(s.start)} to ${fmt(s.end)}, ${s.reason}`));
    row.onclick = () => jump(s.cell_id, s.start);
    rows.push(row);
  }
  for (const r of rows) { r.tabIndex = 0; r.onkeydown = e => { if (e.key === "Enter") r.onclick(); }; }
  $("attention").replaceChildren(...(rows.length ? rows : [el("p", "Nothing needs attention.")]));
}

function showIncidents() {
  const items = incidents.filter(i => filter === "all" || (filter === "planned") === !!i.planned);
  if (!items.length) return $("incidents").replaceChildren(el("p", "No incidents match this filter."));
  items.sort((a, b) => a.planned - b.planned || minutes(b) - minutes(a));
  const table = el("table"), head = table.createTHead().insertRow(), body = table.createTBody();
  ["Site", "Cells", "Start", "End", "Minutes", "Type"].forEach(t =>
    head.append(el("th", t, t === "Minutes" ? "num" : "")));
  for (const i of items) {
    const row = body.insertRow();
    row.append(el("td", i.site_id), el("td", i.cells.join(", ")), el("td", fmt(i.start)), el("td", fmt(i.end)),
      el("td", minutes(i), "num"));
    const type = row.insertCell();
    type.append(i.planned ? el("span", "Planned", "badge planned") : el("span", "Unplanned", "badge down"));
    row.tabIndex = 0;
    row.onclick = () => jump(i.cells[0], i.start);
    row.onkeydown = e => { if (e.key === "Enter") row.onclick(); };
  }
  $("incidents").replaceChildren(table);
}

document.querySelectorAll("#incident-filter button").forEach(b => b.onclick = () => {
  filter = b.dataset.f;
  document.querySelectorAll("#incident-filter button").forEach(x => x.setAttribute("aria-pressed", x === b));
  showIncidents();
});

// Cell map
async function loadMap() {
  map = await getJSON("/api/heatmap");
  if (!map.cells.length || !map.intervals.length) {
    $("map-status").textContent = "No heatmap data. Run the pipeline, then reload.";
    return;
  }
  $("window").textContent = `Data window ${fmt(map.intervals[0])} to ${fmt(map.intervals.at(-1))}, all times UTC`;
  // Recolour down slots that belong to a planned incident.
  for (const i of incidents.filter(x => x.planned)) {
    for (const cell of i.cells) {
      const row = map.cells.indexOf(cell);
      if (row < 0) continue;
      map.states[row] = [...map.states[row]].map((state, col) =>
        state === "1" && map.intervals[col] >= i.start && map.intervals[col] < i.end ? "P" : state).join("");
    }
  }
  for (const v of [...new Set(map.vendors)].sort()) $("vendor").add(new Option(v));
  for (const s of [...new Set(map.cells.map(siteOf))]) $("site").add(new Option(s));
  $("all-text").textContent = `Show all ${map.cells.length} cells`;
  $("vendor").onchange = $("site").onchange = $("all").onchange = draw;
  $("map-status").textContent = "";
  $("map").hidden = false;
  register("map", draw);
}

function draw() {
  if (!map || tab !== "map") return;
  const vendor = $("vendor").value, site = $("site").value, all = $("all").checked;
  shown = map.cells.map((_, i) => i).filter(i =>
    (!vendor || map.vendors[i] === vendor) && (!site || siteOf(map.cells[i]) === site) &&
    (all || /[13P]/.test(map.states[i])));
  $("count").textContent = `${shown.length} of ${map.cells.length} cells`;
  $("map-status").textContent = shown.length ? "" : "No cells match these filters.";
  // y position of each row; a gap is added whenever the site changes
  rowY = [];
  let y = 0;
  shown.forEach((index, r) => {
    if (r && siteOf(map.cells[index]) !== siteOf(map.cells[shown[r - 1]])) y += GAP;
    rowY.push(y);
    y += RH;
  });
  const n = map.intervals.length, [g, w] = fit($("grid"), y), [a] = fit($("axis"), 28);
  const cw = (w - LW) / n;                    // all intervals fit the card width
  g.font = "11px system-ui";
  shown.forEach((index, r) => {
    const states = map.states[index], cell = map.cells[index];
    for (let x = 0; x < n; x++) {
      g.fillStyle = COLORS[states[x]];
      g.fillRect(LW + x * cw, rowY[r], cw + 0.5, RH - 2);
    }
    g.fillStyle = cell === selected ? "#0f6e6e" : "#1d262d";
    g.font = cell === selected ? "bold 11px system-ui" : "11px system-ui";
    g.fillText(cell, 8, rowY[r] + 10);
  });
  // time axis: a label every 6 hours (12 on narrow screens); midnight shows the date and a boundary line
  const step = w < 500 ? 12 : 6;
  a.font = "11px system-ui";
  a.fillStyle = "#5f6b76";
  a.fillText("Cell", 8, 18);
  map.intervals.forEach((ts, x) => {
    if (ts.slice(14, 16) !== "00" || Number(ts.slice(11, 13)) % step) return;
    const midnight = ts.slice(11, 16) === "00:00", px = LW + x * cw;
    a.textAlign = x === 0 ? "left" : "center";
    a.fillStyle = midnight ? "#1d262d" : "#5f6b76";
    a.fillText(midnight ? fmt(ts).slice(0, -6) : ts.slice(11, 16), px, 16);
    a.fillRect(px, 20, 1, 8);
    if (midnight && x) { g.fillStyle = "#1d262d"; g.fillRect(px, 0, 1, y); }
  });
}

function jump(cell, start) {
  if (!map || !map.cells.includes(cell)) return;
  selected = cell;
  $("vendor").value = $("site").value = "";
  $("all").checked = false;
  show("map");
  if (!shown.includes(map.cells.indexOf(cell))) { $("all").checked = true; draw(); }
  $("map").scrollTop = rowY[shown.indexOf(map.cells.indexOf(cell))] - 100;
}

$("grid").onmousemove = e => {
  const cw = ($("grid").clientWidth - LW) / map.intervals.length, x = Math.floor((e.offsetX - LW) / cw);
  const r = rowY.findLastIndex(top => top <= e.offsetY), index = shown[r];
  if (index === undefined || x < 0 || !map.intervals[x] || e.offsetY > rowY[r] + RH) return $("tip").hidden = true;
  $("tip").textContent = `${map.cells[index]}, ${fmt(map.intervals[x])}, ${NAMES[map.states[index][x]]}`;
  $("tip").style.left = `${Math.max(8, Math.min(e.clientX + 16, innerWidth - 300))}px`;
  $("tip").style.top = `${e.clientY + 16}px`;
  $("tip").hidden = false;
};
$("grid").onmouseleave = () => { $("tip").hidden = true; };

// Sleeping cells: day 1 (grey dashed) and day 2 (solid) on one 24-hour axis
function suspectChart(canvas, series, s) {
  const d1 = series[0].ts.slice(0, 10), days = [[], []], last = [0, 0];
  for (const p of series) {
    const day = p.ts.slice(0, 10) === d1 ? 0 : 1, t = Date.parse(p.ts);
    if (t - last[day] > 450000) days[day].push(null);          // break the line over missing rows
    last[day] = t;
    days[day].push(p.vol_bytes == null ? null : { x: hourOf(p.ts), y: p.vol_bytes / 1e9 });
  }
  const a = hourOf(s.start), b = hourOf(s.end);
  lineChart(canvas, [{ pts: days[0], color: "#8a939b", dash: true }, { pts: days[1], color: "#0f6e6e" }],
    { xmax: 24, shade: b > a ? [[a, b]] : [[a, 24], [0, b]], xtitle: "Hour of day (UTC)", ytitle: "GB per 5 min" });
}

async function loadSuspects() {
  const data = await getJSON("/api/suspects");
  suspects = data.items;
  showAttention();
  if (!suspects.length) return $("suspects").replaceChildren(el("p", "No sleeping suspects found."));
  $("suspects").replaceChildren();
  for (const s of suspects) {
    const card = el("article", "", "card"), canvas = el("canvas", "", "chart"), button = el("button", "Show in cell map");
    const drop = s.expected_gb ? Math.round((1 - s.observed_gb / s.expected_gb) * 100) : 0;
    const hours = (Date.parse(s.end) - Date.parse(s.start)) / 3600000;
    const fact = (name, value) => { const f = el("div", name, "muted"); f.prepend(el("b", value)); return f; };
    const facts = el("div", "", "facts");
    facts.append(fact("Expected GB", s.expected_gb.toFixed(2)), fact("Observed GB", s.observed_gb.toFixed(2)),
      fact("Drop", `${drop}%`));
    button.onclick = () => jump(s.cell_id, s.start);
    card.append(el("p", s.cell_id, "cell-id"), el("p", `${fmt(s.start)} to ${fmt(s.end)}, ${hours} h`, "muted"),
      facts, el("p", s.reason), el("p", "Day 1 dashed grey, day 2 solid, shaded = suspect hours.", "muted"), canvas, button);
    $("suspects").append(card);
    getJSON(`/api/cells/${encodeURIComponent(s.cell_id)}`)
      .then(d => register("sleep", () => suspectChart(canvas, d.series, s)))
      .catch(e => canvas.replaceWith(el("p", `Chart unavailable: ${e.message}`, "error")));
  }
}

loadOverview().catch(e => fail("stats", e));
loadSuspects().catch(e => { fail("suspects", e); fail("attention", e); });
getJSON("/api/incidents")
  .then(d => { incidents = d.items; showIncidents(); showAttention(); })
  .catch(e => { fail("incidents", e); })
  .then(loadMap)
  .catch(e => { $("map-status").textContent = `Could not load heatmap: ${e.message}`; });
