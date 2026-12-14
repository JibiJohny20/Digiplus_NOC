const COLORS = { "0": "#d5ecd4", "1": "#d64545", "P": "#3b73c4", "2": "#b8bcc2", "3": "#e5a00d" };
const NAMES = { "0": "OK", "1": "Down, not planned", "P": "Planned down", "2": "Missing", "3": "Sleeping suspect" };
const W = 2, H = 10;          // heatmap pixels per interval and per cell
let map = null, shown = [], selected = null;

const $ = id => document.getElementById(id);
const when = ts => ts.slice(5, 16).replace("T", " ");
const siteOf = cell => cell.slice(0, cell.lastIndexOf("-"));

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

async function loadStats() {
  const s = await getJSON("/api/summary");
  const cards = [["Total GB", s.total_gb], ["Unplanned incidents", s.unplanned],
                 ["Planned incidents", s.planned], ["Sleeping suspects", s.suspects]];
  $("stats").replaceChildren(...cards.map(([name, value]) => {
    const card = el("div", name);
    card.prepend(el("b", value.toLocaleString("en")));
    return card;
  }));
}

function showIncidents(items) {
  if (!items.length) return $("incidents").replaceChildren(el("p", "No incidents in this data."));
  const minutes = i => (Date.parse(i.end) - Date.parse(i.start)) / 60000;
  items.sort((a, b) => a.planned - b.planned || minutes(b) - minutes(a));
  const table = el("table"), head = table.createTHead().insertRow(), body = table.createTBody();
  ["Site", "Cells", "Start", "End", "Minutes", "Type"].forEach(t => head.append(el("th", t)));
  for (const i of items) {
    const row = body.insertRow();
    [i.site_id, i.cells.join(", "), when(i.start), when(i.end), minutes(i), i.planned ? "Planned" : "Unplanned"]
      .forEach(v => row.append(el("td", v)));
    row.tabIndex = 0;
    row.onclick = () => jump(i.cells[0], i.start);
    row.onkeydown = e => { if (e.key === "Enter") row.onclick(); };
  }
  $("incidents").replaceChildren(table);
}

async function loadMap(incidents) {
  map = await getJSON("/api/heatmap");
  if (!map.cells.length || !map.intervals.length) {
    $("map-status").textContent = "No heatmap data. Run the pipeline, then reload.";
    return;
  }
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
  $("vendor").onchange = $("site").onchange = $("problems").onchange = draw;
  $("map-status").textContent = "";
  $("map").hidden = false;
  draw();
}

function draw() {
  const vendor = $("vendor").value, site = $("site").value, problems = $("problems").checked;
  shown = map.cells.map((_, i) => i).filter(i =>
    (!vendor || map.vendors[i] === vendor) && (!site || siteOf(map.cells[i]) === site) &&
    (!problems || /[13P]/.test(map.states[i])));
  $("map-status").textContent = shown.length ? "" : "No cells match these filters.";
  const grid = $("grid"), labels = $("labels"), axis = $("axis");
  grid.width = axis.width = map.intervals.length * W;
  grid.height = labels.height = shown.length * H;
  labels.width = 96;
  axis.height = 24;
  const g = grid.getContext("2d"), l = labels.getContext("2d"), a = axis.getContext("2d");
  l.font = "10px system-ui";
  shown.forEach((index, y) => {
    const states = map.states[index], cell = map.cells[index];
    for (let x = 0; x < states.length; x++) {
      g.fillStyle = COLORS[states[x]];
      g.fillRect(x * W, y * H, W, H - 1);
    }
    l.fillStyle = "#1d262d";
    l.fillText(cell, 8, y * H + 8);
    if (y && siteOf(cell) !== siteOf(map.cells[shown[y - 1]])) {
      g.fillStyle = l.fillStyle = "#6b7580";
      g.fillRect(0, y * H - 1, grid.width, 1);
      l.fillRect(0, y * H - 1, 96, 1);
    }
    if (cell === selected) {
      g.strokeStyle = "#1d262d";
      g.lineWidth = 2;
      g.strokeRect(1, y * H, grid.width - 2, H);
      l.fillStyle = "#0f6e6e";
      l.fillRect(0, y * H, 4, H);
    }
  });
  a.font = "11px system-ui";
  map.intervals.forEach((ts, x) => {
    if (ts.slice(14, 16) === "00" && Number(ts.slice(11, 13)) % 3 === 0) {
      a.fillRect(x * W, 16, 1, 8);
      a.fillText(ts.slice(11, 13) === "00" ? ts.slice(5, 10) : ts.slice(11, 16), x * W + 2, 12);
    }
  });
}

function jump(cell, start) {
  if (!map || !map.cells.includes(cell)) return;
  selected = cell;
  $("vendor").value = $("site").value = "";
  $("problems").checked = false;
  draw();
  $("map").scrollTop = shown.indexOf(map.cells.indexOf(cell)) * H - 200;
  $("map").scrollLeft = map.intervals.findIndex(t => t >= start) * W - 200;
  $("map-card").scrollIntoView({ behavior: "smooth" });
}

$("grid").onmousemove = e => {
  const x = Math.floor(e.offsetX / W), index = shown[Math.floor(e.offsetY / H)];
  if (index === undefined || !map.intervals[x]) return;
  $("tip").textContent = `${map.cells[index]}, ${when(map.intervals[x])}, ${NAMES[map.states[index][x]]}`;
  $("tip").style.left = `${Math.min(e.clientX + 16, innerWidth - 280)}px`;
  $("tip").style.top = `${e.clientY + 16}px`;
  $("tip").hidden = false;
};
$("grid").onmouseleave = () => { $("tip").hidden = true; };

function chart(canvas, series, s) {
  canvas.width = canvas.clientWidth;
  canvas.height = 160;
  const c = canvas.getContext("2d");
  const first = Date.parse(series[0].ts), span = Date.parse(series.at(-1).ts) - first || 1;
  const x = ts => (Date.parse(ts) - first) / span * canvas.width;
  const max = Math.max(1, ...series.map(p => p.vol_bytes));
  c.fillStyle = "#fbebc4";
  c.fillRect(x(s.start), 16, x(s.end) - x(s.start), 128);
  c.strokeStyle = "#0f6e6e";
  c.beginPath();
  let previous = 0;
  for (const p of series) {
    const t = Date.parse(p.ts), y = 144 - p.vol_bytes / max * 128;
    if (t - previous > 300000) c.moveTo(x(p.ts), y);   // break the line over missing rows
    else c.lineTo(x(p.ts), y);
    previous = t;
  }
  c.stroke();
  c.fillStyle = "#1d262d";
  c.fillText(`Peak ${(max / 1e9).toFixed(2)} GB per 5 min`, 4, 12);
  c.fillText(when(series[0].ts), 4, 156);
  c.textAlign = "right";
  c.fillText(when(series.at(-1).ts), canvas.width - 4, 156);
}

async function loadSuspects() {
  const { items } = await getJSON("/api/suspects");
  if (!items.length) return $("suspects").replaceChildren(el("p", "No sleeping suspects found."));
  $("suspects").replaceChildren();
  for (const s of items) {
    const card = el("article", "", "card"), button = el("button", "Show in heatmap");
    const canvas = el("canvas", "", "chart");
    button.onclick = () => jump(s.cell_id, s.start);
    card.append(el("h2", `${s.cell_id}, ${when(s.start)} to ${when(s.end)}`), el("p", s.reason),
      el("p", `Expected ${s.expected_gb.toFixed(2)} GB, observed ${s.observed_gb.toFixed(2)} GB. Shaded area = suspect hours.`),
      canvas, button);
    $("suspects").append(card);
    getJSON(`/api/cells/${encodeURIComponent(s.cell_id)}`)
      .then(d => chart(canvas, d.series, s))
      .catch(e => canvas.replaceWith(el("p", `Chart unavailable: ${e.message}`, "error")));
  }
}

loadStats().catch(e => fail("stats", e));
loadSuspects().catch(e => fail("suspects", e));
getJSON("/api/incidents")
  .then(d => { showIncidents(d.items); return d.items; })
  .catch(e => { fail("incidents", e); return []; })
  .then(loadMap)
  .catch(e => { $("map-status").textContent = `Could not load heatmap: ${e.message}`; });
