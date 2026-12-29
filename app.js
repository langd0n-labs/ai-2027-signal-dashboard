// Renders data/signals.json. All data-derived text goes through textContent;
// links are restricted to http(s). The data is LLM- and third-party-derived.

// Minutes to midnight shown on the clock for each status. The only place this mapping lives.
// no_change has no entry: a quiet month is not a direction. The card says "No change since" the
// signal's last directional reading, and its history line stays at that reading's level.
const MINUTES_TO_MIDNIGHT = { accelerating: 2, unclear: 7, slowing: 15 };

const STATUS = {
  accelerating: { label: "Accelerating", glyph: "▲" },
  slowing: { label: "Slowing", glyph: "▼" },
  unclear: { label: "Unclear", glyph: "?" },
  no_change: { label: "No change", glyph: "=" },
};

const SVG_NS = "http://www.w3.org/2000/svg";
const PERIOD_RE = /^(\d{4})-(0[1-9]|1[0-2])$/;

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") node.className = v;
    else if (k === "text") node.textContent = v;
    else node.setAttribute(k, v);
  }
  for (const c of children) if (c != null) node.append(c);
  return node;
}

function svg(tag, attrs = {}) {
  const node = document.createElementNS(SVG_NS, tag);
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
  return node;
}

function safeUrl(u) {
  try {
    const url = new URL(u);
    return url.protocol === "https:" || url.protocol === "http:" ? url.href : null;
  } catch {
    return null;
  }
}

function periodDate(p) {
  const m = String(p).match(PERIOD_RE);
  return m ? new Date(Date.UTC(+m[1], +m[2] - 1, 1)) : null;
}

function formatPeriod(p, month = "long") {
  const d = periodDate(p);
  if (!d) return String(p);
  return d.toLocaleDateString("en-US", { month, year: month === "long" ? "numeric" : "2-digit", timeZone: "UTC" });
}

// Hover text for "updated monthly". The monthly run is on the 10th (update_signals.yml) and reads the month
// before, so a month's reading arrives on the 10th of the month after next: November's on 10 January.
function nextUpdateText(period) {
  const d = periodDate(period);
  if (!d) return "Updated once a month";
  const due = new Date(Date.UTC(d.getUTCFullYear(), d.getUTCMonth() + 2, 10));
  if (Date.now() >= due.getTime() + 86400000) return "Next update due soon";
  return `Next update around ${due.toLocaleDateString("en-US", { month: "short", day: "numeric", timeZone: "UTC" })}`;
}

function formatDate(iso) {
  const d = new Date(iso);
  if (isNaN(d)) return String(iso);
  return d.toLocaleDateString("en-US", { year: "numeric", month: "long", day: "numeric", timeZone: "UTC" });
}

// "2026-12" -> "2027-01".
function nextMonth(p) {
  const [y, m] = p.split("-").map(Number);
  return m === 12 ? `${y + 1}-01` : `${y}-${String(m + 1).padStart(2, "0")}`;
}

// "stabilizing" is the old name for "slowing" (renamed 2026-12); a cached older signals.json can still carry it.
function knownStatus(s) {
  if (s === "stabilizing") s = "slowing";
  return Object.hasOwn(STATUS, s) ? s : null;
}

// The overall clock: the top-left of a clock face, from :42 to midnight, in the form of the Doomsday
// Clock. The minute hand sits `seconds` before 12 (the cumulative clock from pipeline/overall.py);
// null seconds (no reading) shows the face without hands. The face shows 18 minutes; the hand stops at its edge.
// `pace` (seconds, or null) adds a dotted hand where the AI 2027 pace would put the clock.
function quarterClock(seconds, status, label, pace = null) {
  const cx = 100, cy = 112, R = 92;
  const rad = (d) => (d * Math.PI) / 180;
  const at = (len, deg) => [cx + len * Math.sin(rad(deg)), cy - len * Math.cos(rad(deg))];
  const s = svg("svg", { class: "clock", viewBox: "4 -16 104 164", role: "img", "aria-label": label });
  const [fx, fy] = at(R, -108);
  s.append(svg("path", { class: "face", d: `M${cx},${cy} L${fx},${fy} A${R},${R} 0 0 1 ${cx},${cy - R} Z` }));
  const min = Number.isFinite(seconds) ? Math.min(seconds, 18 * 60) / 60 : null;
  if (min !== null) {
    const [wx, wy] = at(R - 6, -min * 6);
    s.append(svg("path", { class: "wedge", d: `M${cx},${cy} L${wx},${wy} A${R - 6},${R - 6} 0 0 1 ${cx},${cy - R + 6} Z` }));
  }
  for (let m = 0; m <= 18; m++) {
    const [x1, y1] = at(R, -m * 6);
    const [x2, y2] = at(m % 5 ? R - 5 : R - 9, -m * 6);
    s.append(svg("line", { class: m % 5 ? "tick" : "tick major", x1, y1, x2, y2 }));
  }
  // The last two minutes before midnight, in red.
  const [dx, dy] = at(R - 2, -12);
  s.append(svg("path", { class: "danger", d: `M${dx},${dy} A${R - 2},${R - 2} 0 0 1 ${cx},${cy - R + 2}` }));
  s.append(svg("line", { class: "midnight", x1: cx, y1: cy - R - 6, x2: cx, y2: cy - R + 10 }));
  // Anchored at its right end, so the label never reaches into the text beside the dial.
  const mid = svg("text", { class: "mid-label", x: cx + 3, y: cy - R - 9, "text-anchor": "end" });
  mid.textContent = "midnight";
  s.append(mid);
  if (min !== null) {
    const hand = (len, deg, cls) => { const [x2, y2] = at(len, deg); return svg("line", { class: cls, x1: cx, y1: cy, x2, y2 }); };
    // No hour hand: it carried no information and drew the eye away from the minute hand.
    // The pace hand is a quiet contrast, not the reading: dotted, no tip, under the clock's own hand.
    if (Number.isFinite(pace)) s.append(hand(R - 14, -(Math.min(pace, 18 * 60) / 60) * 6, "hand pace"));
    s.append(hand(R - 14, -min * 6, "hand minute"));
  }
  s.append(svg("circle", { class: "hub", cx, cy, r: 4.5 }));
  return s;
}

function statusLine(status, text = null) {
  if (!status) return el("div", { class: "status", text: "No reading" });
  return el("div", { class: "status" },
    el("span", { "aria-hidden": "true", text: STATUS[status].glyph }),
    el("span", { text: text ?? STATUS[status].label }));
}

// Share icon: copies `share` from signals.json, a plain-text summary built by the pipeline.
// `fallback` is where the text appears for manual copying when the clipboard is unavailable.
// On a phone it opens the share sheet with the text only. A shared file would arrive as a photo with a
// caption, and apps such as Telegram build no link preview for a caption; the preview carries the clock picture.
function shareButton(text, fallback) {
  const phone = matchMedia("(pointer: coarse)").matches;
  const status = el("span", { class: "share-status", role: "status" });
  const icon = svg("svg", { viewBox: "0 0 24 24", width: "20", height: "20", "aria-hidden": "true" });
  for (const d of ["M12 3v12", "M7 8l5-5 5 5", "M5 12v8h14v-8"]) icon.append(svg("path", { d }));
  const button = el("button", { type: "button", class: "share-button", "aria-label": "Share this month", title: "Share this month" }, icon);
  button.addEventListener("click", async () => {
    try {
      if (navigator.share && phone) {
        await navigator.share({ text });
        return;
      }
      await navigator.clipboard.writeText(text);
      status.textContent = "Copied";
    } catch (err) {
      if (err?.name === "AbortError") return;
      status.textContent = "Copy failed";
      if (!fallback.querySelector(".share-text")) fallback.append(el("pre", { class: "share-text", text }));
    }
  });
  return el("div", { class: "share" }, button, status);
}

// Overall dial. `overall` is null when the newest month lacks a reading for some signal.
// Time to midnight as minutes and seconds: [[6, "m"], [36, "s"]] from 396; never "6:36", which reads as a
// time of day. Matches clock_text in pipeline/overall.py.
function clockParts(sec) {
  const parts = [[Math.floor(sec / 60), "m"], [sec % 60, "s"]].filter(([n]) => n);
  return parts.length ? parts : [[0, "s"]];
}
// "6m 36s": plain text.
const clockText = (sec) => clockParts(sec).map(([n, u]) => `${n}${u}`).join(" ");
// The big number: "6m 36s" with the units set smaller.
function clockNum(sec) {
  const span = el("span", { class: "num" });
  clockParts(sec).forEach(([n, u], i) => span.append(i ? " " : "", String(n), el("span", { class: "unit", text: u })));
  return span;
}
// "14 seconds", "1 minute 10 seconds": for a move and for screen readers.
function moveText(sec) {
  const m = Math.floor(sec / 60), s = sec % 60;
  return [m && `${m} minute${m > 1 ? "s" : ""}`, s && `${s} second${s > 1 ? "s" : ""}`].filter(Boolean).join(" ") || "0 seconds";
}

function renderOverall(overall, share) {
  const box = document.getElementById("overall");
  box.replaceChildren();
  const status = overall ? knownStatus(overall.status) : null;
  const seconds = Number.isInteger(overall?.seconds) && overall.seconds >= 0 ? overall.seconds : null;
  const month = PERIOD_RE.test(overall?.period ?? "") ? formatPeriod(overall.period) : null;
  // Where the AI 2027 pace would put the clock after the same month: the dotted hand.
  const pace = seconds !== null && month && overall.period >= CLOCK_START_PERIOD ? paceAt(monthIndex(overall.period)) : null;
  const head = el("div", { class: "overall-head" }, el("h2", {}, ...(month ? [el("span", { text: periodDate(overall.period).toLocaleDateString("en-US", { month: "short", year: "numeric", timeZone: "UTC" }) }), " · ", el("span", { class: "cadence", title: nextUpdateText(overall.period), text: "updated monthly" })] : ["Overall"])));
  const body = el("div", { class: "overall-text" }, head);
  delete box.dataset.status;
  let label = "Overall: no reading.";
  if (status) {
    box.dataset.status = status;
    label = `Overall: ${STATUS[status].label}.`;
    // Data without the clock fields (an older signals.json) still shows the month's direction.
    if (seconds !== null) {
      label = `Overall: ${moveText(seconds)} to midnight. This month: ${STATUS[status].label}.${pace !== null ? ` The AI 2027 pace would be ${moveText(pace)} to midnight.` : ""}`;
      // Screen readers get "6 minutes 36 seconds", not "6 m 36 s".
      const num = clockNum(seconds);
      num.setAttribute("aria-hidden", "true");
      body.append(el("p", { class: "minutes" }, num, el("span", { class: "visually-hidden", text: moveText(seconds) }), " to midnight"));
      const change = Number(overall.change_seconds) || 0;
      body.append(el("p", { class: "move", text: change < 0 ? `${moveText(-change)} closer this month` : change > 0 ? `${moveText(change)} further this month` : "No move this month" }));
      if (pace !== null) {
        const gap = seconds - pace;  // positive: further from midnight than the pace
        const lead = gap > 0 ? `${clockText(gap)} behind the ` : gap < 0 ? `${clockText(-gap)} ahead of the ` : "On the ";
        body.append(el("p", { class: "pace-line" }, lead, el("a", { href: "method.html#calibration", text: "AI 2027 pace" })));
      }
    }
    body.append(statusLine(status));
    if (overall.justification) body.append(el("p", { class: "note", text: String(overall.justification) }));
    body.append(el("p", { class: "wink" }, "Midnight is the AI 2027 scenario. The clock is a reading, not a forecast. ",
      el("a", { href: "method.html#overall", text: "How the clock moves" })));
    if (month) body.append(el("p", { class: "card-link" }, el("a", { href: `brief.html?month=${overall.period}`, text: "Read the monthly brief →" })));
  } else {
    body.append(el("p", { class: "minutes", text: "No reading" }));
    body.append(el("p", { class: "note", text: "The overall reading needs a reading from all five signals for the month." }));
  }
  box.append(el("figure", { class: "overall-clock" }, quarterClock(seconds, status, label, pace)), body);
  if (status && typeof share === "string" && share) head.append(shareButton(share, body));
}

// The clock image (card.html): the dial, the time to midnight, the AI 2027 pace and the month, with no
// controls or links. pipeline/clock_image.js photographs it once data-ready is set on <body>.
function renderClockCard(overall) {
  const box = document.getElementById("clock-card");
  const status = overall ? knownStatus(overall.status) : null;
  const seconds = Number.isInteger(overall?.seconds) && overall.seconds >= 0 ? overall.seconds : null;
  if (!status || seconds === null || !PERIOD_RE.test(overall?.period ?? "")) throw new Error("no clock reading");
  const pace = overall.period >= CLOCK_START_PERIOD ? paceAt(monthIndex(overall.period)) : null;
  box.dataset.status = status;
  const text = el("div", { class: "overall-text" },
    el("p", { class: "card-site", text: "AI Singularity Signals" }),
    el("p", { class: "card-month", text: formatPeriod(overall.period) }),
    el("p", { class: "minutes" }, clockNum(seconds), " to midnight"));
  if (pace !== null) {
    const gap = seconds - pace;
    text.append(el("p", { class: "pace-line", text: gap > 0 ? `${clockText(gap)} behind the AI 2027 pace` : gap < 0 ? `${clockText(-gap)} ahead of the AI 2027 pace` : "On the AI 2027 pace" }));
  }
  text.append(el("p", { class: "card-url", text: "ai-signals.langd0n.com" }));
  const label = `${moveText(seconds)} to midnight, ${formatPeriod(overall.period)}`;
  box.replaceChildren(el("figure", { class: "overall-clock" }, quarterClock(seconds, status, label, pace)), text);
  document.body.dataset.ready = "1";
}

// History as a line: up for accelerating, middle for unclear, down for slowing, one point a month.
// "No change" sits at the level it carries forward. Filled points are monthly runs; hollow points were
// added later from older data; a month without a reading breaks the line.
const LEVEL = { accelerating: 0, unclear: 1, slowing: 2 };
const LEVEL_LABEL = ["▲ Accelerating", "? Unclear", "▼ Slowing"];

function trend(name, byPeriod, periods) {
  const W = 300, H = 92, X0 = 92, X1 = 290, Y = [12, 38, 64];
  const x = (i) => (periods.length === 1 ? X1 : X0 + (i * (X1 - X0)) / (periods.length - 1));
  const chart = svg("svg", { class: "trend", viewBox: `0 0 ${W} ${H}`, role: "img" });
  LEVEL_LABEL.forEach((t, k) => {
    chart.append(svg("line", { class: "trend-grid", x1: X0 - 6, x2: W, y1: Y[k], y2: Y[k] }));
    const label = svg("text", { class: "trend-level", x: 0, y: Y[k] + 4 });
    label.textContent = t;
    chart.append(label);
  });
  const points = [];
  const counts = {};
  let carry = 1;
  periods.forEach((p, i) => {
    const e = byPeriod.get(p);
    const st = e ? knownStatus(e.status) : null;
    if (!st) { points.push(null); return; }
    if (st in LEVEL) carry = LEVEL[st];
    counts[STATUS[st].label] = (counts[STATUS[st].label] ?? 0) + 1;
    points.push({ p, st, x: x(i), y: Y[carry], run: e.run === "scheduled" ? "scheduled" : "backfill" });
  });
  let d = "";
  points.forEach((pt, i) => {
    if (!pt) return;
    d += `${points[i - 1] ? "L" : "M"}${pt.x} ${pt.y} `;
  });
  if (d) chart.append(svg("path", { class: "trend-line", d }));
  points.forEach((pt, i) => {
    if (!pt) return;
    const dot = svg("circle", { class: "trend-dot", cx: pt.x, cy: pt.y, r: i === points.length - 1 ? 6.5 : 4.5 });
    dot.dataset.status = pt.st;
    dot.dataset.run = pt.run;
    const title = svg("title");
    title.textContent = `${formatPeriod(pt.p)}: ${STATUS[pt.st].label}${pt.run === "backfill" ? " (added later from older data)" : ""}`;
    dot.append(title);
    chart.append(dot);
  });
  const ends = periods.length === 1 ? [[0, "end"]] : [[0, "start"], [periods.length - 1, "end"]];
  for (const [i, anchor] of ends) {
    const t = svg("text", { class: "trend-axis", x: i === 0 ? X0 - 4 : X1 + 4, y: H - 2, "text-anchor": anchor });
    t.textContent = formatPeriod(periods[i], "short");
    chart.append(t);
  }
  const summary = Object.entries(counts).map(([k, n]) => `${k.toLowerCase()} ${n}`).join(", ");
  const span = periods.length === 1 ? formatPeriod(periods[0]) : `${formatPeriod(periods[0])} to ${formatPeriod(periods[periods.length - 1])}`;
  chart.setAttribute("aria-label", `${name} history, ${span}: ${summary || "no readings"}.`);
  // The month-by-month list, for screen readers.
  const list = el("ol", { class: "visually-hidden" });
  for (const p of periods) {
    const e = byPeriod.get(p);
    const st = e ? knownStatus(e.status) : null;
    const later = st && e.run !== "scheduled" ? " (added later from older data)" : "";
    list.append(el("li", { text: `${formatPeriod(p)}: ${st ? STATUS[st].label : "no reading"}${later}` }));
  }
  return el("div", { class: "history" }, el("span", { class: "history-label", text: "History" }), chart, list);
}

function renderCard(signal, entries, periods, pageModel) {
  const byPeriod = new Map(entries.map((e) => [e.period, e]));
  const newest = entries.length ? entries.reduce((a, b) => (b.period > a.period ? b : a)) : null;
  // The card speaks for the newest month on the dashboard. A signal whose newest entry is older than
  // that has no reading for it, so its last reading must not pass as current.
  const current = periods[periods.length - 1];
  const latest = newest && newest.period === current ? newest : null;
  const status = latest ? knownStatus(latest.status) : null;
  const lastStatus = newest ? knownStatus(newest.status) : null;
  const name = String(signal.name ?? signal.id);
  // A no_change month carries forward the newest earlier reading that had a direction (one with minutes).
  const carriedFrom = status === "no_change"
    ? entries.filter((e) => e.period < latest.period && MINUTES_TO_MIDNIGHT[knownStatus(e.status)])
      .reduce((a, b) => (!a || b.period > a.period ? b : a), null)
    : null;
  const carried = carriedFrom ? knownStatus(carriedFrom.status) : null;
  const statusText = carried ? `No change since ${formatPeriod(carriedFrom.period)}` : null;

  const card = el("article", { class: "card", "aria-labelledby": `sig-${signal.id}` });
  if (status) card.dataset.status = status;

  card.append(el("div", { class: "card-head" },
    el("h3", { id: `sig-${signal.id}`, text: name })));

  const info = el("div", {}, statusLine(status, statusText));
  if (latest) {
    const c = Number(latest.confidence);
    const conf = Number.isInteger(c) && c >= 1 && c <= 5 ? `${c}/5` : "unknown";
    info.append(el("p", { class: "meta-line", text: `Model confidence ${conf}` }));
    if (latest.run !== "scheduled") info.append(el("p", { class: "meta-line", text: "Added later from older data" }));
    // The page meta line names the model; a card names it only when it differs.
    if (latest.model !== pageModel) info.append(el("p", { class: "meta-line model-id", text: String(latest.model ?? "model unknown") }));
  }
  card.append(el("div", { class: "reading" }, info));
  if (periods.length) card.append(trend(name, byPeriod, periods));

  let note = "No reading yet for this signal.";
  if (latest) note = String(latest.justification ?? "");
  else if (newest) {
    note = `No reading for ${formatPeriod(current)}. Last reading, ${formatPeriod(newest.period)}: ${lastStatus ? STATUS[lastStatus].label : "unknown"}.`;
  }
  card.append(el("p", { class: "justification", text: note }));
  if (latest) card.append(el("p", { class: "card-link" }, el("a", { href: `brief.html?signal=${encodeURIComponent(signal.id)}&month=${latest.period}`, text: "Read the brief →" })));

  const sources = Array.isArray(latest?.sources) ? latest.sources : [];
  if (sources.length) {
    const ul = el("ul");
    for (const s of sources) {
      const title = String(s?.title ?? s?.url ?? "Source");
      const url = safeUrl(s?.url);
      ul.append(el("li", {}, url ? el("a", { href: url, target: "_blank", rel: "noopener noreferrer", text: title }) : el("span", { text: title })));
    }
    card.append(el("details", { class: "sources" }, el("summary", { text: `Sources (${sources.length})` }), ul));
  }
  return card;
}

// The scenario's pace, for the dotted hand on the clock. Matches pipeline/overall.py: the clock starts at CLOCK_START_SECONDS
// before April 2025, and the pace is the overall margin (2 signals) times STEP_SECONDS (14) a month, which
// reaches midnight at the end of 2027 (#74). test_pipeline.py checks these against overall.py.
const CLOCK_START_SECONDS = 900;
const CLOCK_START_PERIOD = "2025-04";
const PACE_SECONDS_PER_MONTH = 28;

// Months from the start: 0 is the start of April 2025, k is the end of the k-th month.
function monthIndex(p) {
  const a = periodDate(CLOCK_START_PERIOD), b = periodDate(p);
  return (b.getUTCFullYear() - a.getUTCFullYear()) * 12 + b.getUTCMonth() - a.getUTCMonth() + 1;
}
const paceAt = (k) => Math.max(0, CLOCK_START_SECONDS - PACE_SECONDS_PER_MONTH * k);

function renderDashboard(data) {
  document.getElementById("sample-banner").hidden = !data.sample;

  renderOverall(data.overall ?? null, data.share);

  const entries = (Array.isArray(data.entries) ? data.entries : []).filter((e) => PERIOD_RE.test(e?.period));
  // Every calendar month from the first reading to the newest, so a month with no readings at all
  // shows as a gap rather than being skipped.
  const seen = [...new Set(entries.map((e) => e.period))].sort();
  const periods = [];
  for (let p = seen[0]; p && p <= seen[seen.length - 1]; p = nextMonth(p)) periods.push(p);
  periods.splice(0, Math.max(0, periods.length - 12));
  // The model that made most of the newest month's readings; named once, in the page meta line.
  const tally = new Map();
  for (const e of entries) if (e.period === periods[periods.length - 1] && e.model) tally.set(e.model, (tally.get(e.model) ?? 0) + 1);
  const pageModel = [...tally].sort((a, b) => b[1] - a[1])[0]?.[0] ?? null;
  const legend = document.getElementById("legend");
  document.getElementById("signals").replaceChildren(...(data.signals ?? []).map((s) =>
    renderCard(s, entries.filter((e) => e.signal === s.id), periods, pageModel)), ...(legend ? [legend] : []));

  // The month assessed comes from the entries, not from `updated`, which is when the file was generated:
  // September readings generated in October must not read as October. Newest period wins, so a backfill
  // of older months never moves it back.
  const current = periods[periods.length - 1];
  document.getElementById("reading-month").textContent = current ? `${formatPeriod(current)} readings` : "No readings yet";

  // #updated is the page's one status region: set it last, so "Loading…" is replaced only once the
  // dashboard is on the page, and a screen reader announces that it loaded.
  const kind = !entries.length ? "No data" : data.sample ? "Sample data" : "Real data";
  const generated = data.updated ? `Generated ${formatDate(data.updated)}` : "Not generated yet";
  const by = pageModel ? ` · Classified by ${pageModel}` : "";
  document.getElementById("updated").textContent = `${kind}${by} · ${generated}`;
}

const WEEKLY_STATE = {
  none: "No notable developments this week.",
  no_data: "No update: every source for this signal failed this week.",
  failed: "No update: the summary for this signal could not be made this week.",
};

function dayRange(w) {
  return w?.start && w?.end ? `${formatDate(w.start)} to ${formatDate(w.end)}` : "unknown dates";
}

// data/weekly.json, or null when no weekly update has been published.
function renderWeekly(data) {
  const list = document.getElementById("weekly-list");
  const head = document.getElementById("weekly-window");
  if (!data) {
    head.textContent = "";
    list.replaceChildren(el("p", { text: "No weekly update has been published yet." }));
    return;
  }
  head.textContent = `Week of ${dayRange(data.window)} (compared with ${dayRange(data.comparison)}) · Published ${data.published ? formatDate(data.published) : "date unknown"}${data.model ? ` · Summarized by ${String(data.model)}` : ""}`;
  list.replaceChildren(...(Array.isArray(data.signals) ? data.signals : []).map((s) => {
    const item = el("article", { class: "weekly-item" }, el("h3", { text: String(s?.name ?? s?.id ?? "Signal") }));
    const devs = Array.isArray(s?.developments) ? s.developments : [];
    if (devs.length) {
      const ul = el("ul");
      for (const d of devs) {
        const links = (Array.isArray(d?.sources) ? d.sources : []).map((src) => {
          const url = safeUrl(src?.url);
          const title = String(src?.title ?? src?.url ?? "Source");
          return url ? el("a", { href: url, target: "_blank", rel: "noopener noreferrer", text: title }) : el("span", { text: title });
        });
        const cite = el("span", { class: "cite" }, " Sources: ");
        links.forEach((a, i) => cite.append(...(i ? ["; ", a] : [a])));
        ul.append(el("li", {}, String(d?.summary ?? ""), links.length ? cite : null));
      }
      item.append(ul);
    } else {
      item.append(el("p", { class: "quiet", text: WEEKLY_STATE[s?.state] ?? WEEKLY_STATE.failed }));
    }
    const failed = Array.isArray(s?.failed_sources) ? s.failed_sources.map(String) : [];
    if (failed.length && s?.state !== "no_data") {
      item.append(el("p", { class: "meta-line", text: `Unavailable this week: ${failed.join(", ")}.` }));
    }
    return item;
  }));
}

function renderDefinitions(data) {
  const dl = document.getElementById("definitions");
  dl.replaceChildren();
  for (const s of data.signals ?? []) {
    dl.append(el("dt", { text: String(s.name ?? s.id) }));
    dl.append(el("dd", {},
      el("p", {}, el("span", { class: "tag a", text: "▲ Accelerating: " }), String(s.accelerating ?? "")),
      el("p", {}, el("span", { class: "tag s", text: "▼ Slowing: " }), String(s.slowing ?? s.stabilizing ?? ""))));
  }
}

// The weekly file is optional and loads on its own, so a missing or broken one never hides the monthly readings.
async function loadWeekly() {
  try {
    const res = await fetch("data/weekly.json", { cache: "no-cache" });
    if (res.status === 404) return renderWeekly(null);
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    renderWeekly(await res.json());
  } catch (err) {
    document.getElementById("weekly-list").replaceChildren(
      el("p", { class: "error", text: `The weekly developments could not be loaded (${err.message}). Try again later.` }));
  }
}

async function main() {
  const page = document.body.dataset.page;
  if (page !== "dashboard" && page !== "signals" && page !== "card") return;
  if (page === "dashboard") loadWeekly();
  try {
    const res = await fetch("data/signals.json", { cache: "no-cache" });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    if (page === "dashboard") renderDashboard(data);
    else if (page === "card") renderClockCard(data.overall ?? null);
    else renderDefinitions(data);
  } catch (err) {
    if (page === "card") { document.body.dataset.ready = "error"; return; }
    document.getElementById("legend")?.remove();  // it explains history lines that are not shown
    const target = document.getElementById(page === "dashboard" ? "signals" : "definitions");
    target.replaceWith(el("p", { class: "error", role: "alert", text: `The signal data could not be loaded (${err.message}). Try again later.` }));
  }
}

main();
