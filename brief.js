// Brief pages. ?signal=<id>&month=YYYY-MM is one signal's brief; ?month=YYYY-MM is the all-signals brief.
// Shares helpers (el, svg, formatPeriod, safeUrl, STATUS...) with app.js, which loads first.
// All text from the data goes through textContent. Text the model wrote sits in a shaded block
// with a MODEL-WRITTEN tag; numbers, charts, headlines and the thin-evidence list are computed by the pipeline.

const WINDOW = 8; // months in a strip

const fmtNum = (n) => Number(n).toLocaleString("en-US", { maximumFractionDigits: 3 });
const monthName = (p) => formatPeriod(p);

function pill(status) {
  const s = knownStatus(status);
  if (!s) return el("span", { class: "pill", text: "No reading" });
  const p = el("span", { class: "pill", text: `${STATUS[s].glyph} ${STATUS[s].label}` });
  p.dataset.status = s;
  return p;
}

function confidence(c) {
  const n = Number.isInteger(Number(c)) && c >= 1 && c <= 5 ? Number(c) : 0;
  const dots = el("span", { class: "dots", role: "img", "aria-label": n ? `Confidence ${n} of 5` : "Confidence unknown" });
  for (let i = 1; i <= 5; i++) dots.append(el("span", { class: i <= n ? "dot on" : "dot" }));
  return el("span", { class: "conf" }, dots, el("span", { text: n ? `Confidence ${n} of 5` : "Confidence unknown" }));
}

function strip(label, periods, statusOf) {
  const ol = el("ol", { class: "strip", "aria-label": label });
  for (const p of periods) {
    const st = knownStatus(statusOf(p));
    const mark = el("li", { class: st ? "mark" : "mark none" });
    if (st) {
      mark.dataset.status = st;
      mark.dataset.run = "scheduled";
      mark.textContent = STATUS[st].glyph;
      mark.title = `${formatPeriod(p)}: ${STATUS[st].label}`;
    } else {
      mark.textContent = "–";
      mark.title = `${formatPeriod(p)}: no reading`;
    }
    mark.setAttribute("aria-label", mark.title);
    ol.append(mark);
  }
  return el("div", { class: "strip-box" }, ol,
    el("div", { class: "strip-axis", "aria-hidden": "true" },
      el("span", { text: formatPeriod(periods[0], "short") }),
      el("span", { text: formatPeriod(periods[periods.length - 1], "short") })));
}

// A block of model-written text. Paragraphs are separated by blank lines.
function modelBlock(title, text, items) {
  const box = el("section", { class: "model" },
    el("div", { class: "model-head" }, el("h2", { text: title }), el("span", { class: "tag-model", text: "MODEL-WRITTEN" })));
  if (text) for (const para of String(text).split(/\n{2,}/)) box.append(el("p", { text: para.trim() }));
  if (items) box.append(el("ul", {}, ...items.map((i) => el("li", { text: String(i) }))));
  return box;
}

function missingBlock(title, why) {
  return el("section", { class: "model absent" }, el("div", { class: "model-head" }, el("h2", { text: title })), el("p", { class: "note", text: why }));
}

function lineChart(points, label, small = false) {
  const w = small ? 120 : 320, h = small ? 32 : 120;
  const left = small ? 2 : 40, right = small ? 2 : 10, top = small ? 3 : 10, bottom = small ? 3 : 22;
  const ys = points.map((p) => Number(p[1]));
  let lo = Math.min(...ys), hi = Math.max(...ys);
  if (lo === hi) { lo -= 1; hi += 1; }
  const x = (i) => left + ((w - left - right) * i) / (points.length - 1);
  const y = (v) => top + ((h - top - bottom) * (hi - v)) / (hi - lo);
  const s = svg("svg", { viewBox: `0 0 ${w} ${h}`, class: small ? "spark" : "chart", role: "img",
    "aria-label": `${label}, ${points.length} points from ${points[0][0].slice(0, 7)} to ${points[points.length - 1][0].slice(0, 7)}: ${fmtNum(ys[0])} to ${fmtNum(ys[ys.length - 1])}` });
  s.append(svg("polyline", { class: "line", points: points.map((p, i) => `${x(i).toFixed(1)},${y(Number(p[1])).toFixed(1)}`).join(" ") }));
  s.append(svg("circle", { class: "end", cx: x(points.length - 1).toFixed(1), cy: y(ys[ys.length - 1]).toFixed(1), r: small ? 2 : 3 }));
  if (!small) {
    const text = (t, attrs) => { const n = svg("text", attrs); n.textContent = t; return n; };
    s.append(svg("line", { class: "axis", x1: left, y1: h - bottom, x2: w - right, y2: h - bottom }));
    s.append(text(fmtNum(hi), { class: "lbl", x: left - 4, y: top + 4, "text-anchor": "end" }));
    s.append(text(fmtNum(lo), { class: "lbl", x: left - 4, y: h - bottom, "text-anchor": "end" }));
    s.append(text(formatPeriod(points[0][0].slice(0, 7), "short"), { class: "lbl", x: left, y: h - 6 }));
    s.append(text(formatPeriod(points[points.length - 1][0].slice(0, 7), "short"), { class: "lbl", x: w - right, y: h - 6, "text-anchor": "end" }));
  }
  return s;
}

function figureTiles(figures) {
  const row = el("div", { class: "figs" });
  for (const f of figures) {
    const tile = el("div", { class: "fig" },
      el("div", { class: "fig-label", text: String(f.label) }),
      el("div", { class: "fig-value", text: fmtNum(f.value) }));
    if (f.prior != null) tile.append(el("div", { class: "fig-prior", text: `before: ${fmtNum(f.prior)}` }));
    if (f.as_of) tile.append(el("div", { class: "fig-prior", text: `as of ${String(f.as_of)}` }));
    row.append(tile);
  }
  return row;
}

function sourceList(sources) {
  const ul = el("ul");
  for (const s of sources) {
    const url = safeUrl(s?.url);
    const title = String(s?.title ?? s?.url ?? "Source");
    ul.append(el("li", {}, url ? el("a", { href: url, target: "_blank", rel: "noopener noreferrer", text: title }) : el("span", { text: title })));
  }
  return ul;
}

function newsList(news) {
  const ul = el("ul", { class: "news" });
  for (const n of news) {
    const url = safeUrl(n?.url);
    const title = String(n?.title ?? "");
    ul.append(el("li", {},
      url ? el("a", { href: url, target: "_blank", rel: "noopener noreferrer", text: title }) : el("span", { text: title }),
      el("span", { class: "meta-line", text: ` ${n.points ?? 0} points · ${String(n.date ?? "")}` })));
  }
  return ul;
}

function section(title, ...nodes) {
  return el("section", { class: "brief-section" }, el("h2", { text: title }), ...nodes);
}

function monthNav(periods, month, signalId) {
  const i = periods.indexOf(month);
  const href = (p) => `brief.html?${signalId ? `signal=${encodeURIComponent(signalId)}&` : ""}month=${p}`;
  const nav = el("nav", { class: "brief-nav", "aria-label": "Month" });
  nav.append(i > 0 ? el("a", { href: href(periods[i - 1]), text: `← ${formatPeriod(periods[i - 1])}` }) : el("span"));
  nav.append(el("a", { href: "index.html", text: "Dashboard" }));
  nav.append(i >= 0 && i < periods.length - 1 ? el("a", { href: href(periods[i + 1]), text: `${formatPeriod(periods[i + 1])} →` }) : el("span"));
  return nav;
}

function footer(brief, extra) {
  const bits = [];
  if (brief?.model) bits.push(`Written by ${brief.model}`);
  if (extra) bits.push(extra);
  return el("p", { class: "brief-foot", text: bits.join(" · ") });
}

function empty(month, what) {
  return el("div", { class: "empty" },
    el("p", { class: "empty-title", text: `No ${what} for ${monthName(month)} yet.` }),
    el("p", { class: "note", text: "Briefs are written after each monthly classification. Earlier months may not have one." }));
}

function signalBrief(data, entries, brief, signal, month, periods) {
  const mine = entries.filter((e) => e.signal === signal.id);
  const entry = mine.find((e) => e.period === month);
  const win = periods.filter((p) => p <= month).slice(-WINDOW);
  const readings = win.map((p) => mine.find((e) => e.period === p)).filter(Boolean);
  const root = el("div", {});
  root.append(el("p", { class: "eyebrow", text: `Signal brief · ${monthName(month)}` }));
  root.append(el("h1", { text: String(signal.name ?? signal.id) }));
  if (!entry) {
    root.append(empty(month, "reading"));
    return root;
  }
  const same = readings.filter((e) => e.status === entry.status).length;
  const label = STATUS[knownStatus(entry.status)]?.label.toLowerCase() ?? String(entry.status);
  root.append(el("div", { class: "brief-meta" }, pill(entry.status), confidence(entry.confidence),
    el("span", { class: "tally", text: `${same} of ${readings.length} months ${label}` })));
  root.append(strip(`${signal.name} history, oldest to newest`, win, (p) => mine.find((e) => e.period === p)?.status));

  const part = brief?.signals?.[signal.id];
  if (!part) {
    root.append(empty(month, "brief for this signal"));
    root.append(section("The reading", el("p", { text: String(entry.justification ?? "") })));
  } else {
    const text = (key, title, why) => part[key] ? modelBlock(title, part[key]) : missingBlock(title, why);
    const why = "Left out: the model's text failed the check that every number appears in the evidence.";
    root.append(text("short_version", "The short version", why));
    if (part.figures?.length) {
      const nodes = [figureTiles(part.figures)];
      const f = part.figures.find((g) => g.label === part.chart && g.series?.length >= 3);
      if (f) nodes.push(lineChart(f.series, f.label));
      root.append(section("The numbers", ...nodes));
    }
    root.append(text("what_happened", "What happened", why));
    root.append(text("what_would_change", "What would change the reading", why));
    if (part.news?.length) root.append(section("In the news", newsList(part.news)));
  }
  const sources = Array.isArray(entry.sources) ? entry.sources : [];
  if (sources.length) root.append(section("Sources", sourceList(sources)));
  root.append(footer(part ? brief : null, `Classified ${formatDate(entry.classified_at)} by ${entry.model}`));
  root.append(el("p", { class: "meta-line" }, el("a", { href: `brief.html?month=${month}`, text: `All signals, ${monthName(month)}` })));
  return root;
}

function monthlyBrief(data, entries, brief, month, periods) {
  const root = el("div", {});
  const m = brief?.monthly;
  root.append(el("p", { class: "eyebrow", text: `Monthly brief · ${monthName(month)}` }));
  root.append(el("h1", { text: m?.headline ? String(m.headline) : `All signals, ${monthName(month)}` }));
  if (m?.headline) root.append(el("p", { class: "tag-model inline", text: "MODEL-WRITTEN HEADLINE" }));
  if (!brief) {
    root.append(empty(month, "brief"));
    return root;
  }
  const hist = data.overall_by_period ?? {};
  const overall = hist[month];
  const win = periods.filter((p) => p <= month).slice(-WINDOW);
  const ov = el("section", { class: "brief-section" }, el("h2", { text: "Overall reading" }));
  if (overall) {
    ov.append(el("div", { class: "brief-meta" }, pill(overall.status)));
    ov.append(el("p", { text: String(overall.justification ?? "") }));
  } else {
    ov.append(el("p", { text: "No overall reading: some signal has no reading this month." }));
  }
  ov.append(strip("Overall history, oldest to newest", win, (p) => hist[p]?.status));
  root.append(ov);

  root.append(m?.month_paragraph ? modelBlock("The month in one paragraph", m.month_paragraph)
    : missingBlock("The month in one paragraph", "Not available for this month."));

  const prev = periods.filter((p) => p < month).slice(-1)[0];
  for (const s of data.signals ?? []) {
    const e = entries.find((x) => x.signal === s.id && x.period === month);
    const before = prev && entries.find((x) => x.signal === s.id && x.period === prev);
    const part = brief.signals?.[s.id];
    const box = el("section", { class: "brief-signal" });
    if (e) box.dataset.status = knownStatus(e.status) ?? "";
    box.append(el("h2", {}, el("a", { href: `brief.html?signal=${encodeURIComponent(s.id)}&month=${month}`, text: String(s.name ?? s.id) })));
    if (!e) { box.append(el("p", { class: "note", text: "No reading this month." })); root.append(box); continue; }
    let change = "No reading the month before.";
    if (before) change = before.status === e.status
      ? `Unchanged from ${formatPeriod(prev)}.`
      : `Changed from ${STATUS[knownStatus(before.status)]?.label ?? before.status} in ${formatPeriod(prev)}.`;
    box.append(el("div", { class: "brief-meta" }, pill(e.status), confidence(e.confidence), el("span", { class: "tally", text: change })));
    const f = part?.figures?.find((g) => g.label === part.chart && g.series?.length >= 3) ?? part?.figures?.[0];
    if (f) {
      const fig = el("div", { class: "key-fig" }, el("span", { class: "fig-value", text: fmtNum(f.value) }), el("span", { class: "fig-label", text: String(f.label) }));
      if (f.series?.length >= 3) fig.append(lineChart(f.series, f.label, true));
      box.append(fig);
    }
    const sum = m?.signal_summaries?.[s.id];
    box.append(sum ? modelBlock("Summary", sum) : el("p", { class: "note", text: String(e.justification ?? "") }));
    box.append(el("p", { class: "meta-line" }, el("a", { href: `brief.html?signal=${encodeURIComponent(s.id)}&month=${month}`, text: `Full ${s.name} brief →` })));
    root.append(box);
  }

  root.append(m?.across_signals ? modelBlock("Across the signals", m.across_signals) : missingBlock("Across the signals", "Not available for this month."));

  const names = Object.fromEntries((data.signals ?? []).map((s) => [s.id, s.name ?? s.id]));
  const thin = Array.isArray(brief.thin_evidence) ? brief.thin_evidence : [];
  const thinList = thin.length ? el("ul", {}, ...thin.map((t) => el("li", { text: `${names[t.signal] ?? t.signal} (confidence ${t.confidence} of 5): ${t.evidence}` })))
    : el("p", { text: "Every signal had confidence of 3 or higher this month." });
  root.append(section("Where the evidence is thin", thinList));

  const watch = Array.isArray(m?.watch_next) ? m.watch_next : [];
  root.append(watch.length ? modelBlock("Watch next month", "", watch)
    : section("Watch next month", el("p", { text: m ? "The evidence names nothing scheduled." : "Not available for this month." })));
  root.append(footer(brief, `Generated ${formatDate(brief.generated_at)}`));
  return root;
}

async function briefMain() {
  const root = document.getElementById("brief");
  const params = new URLSearchParams(location.search);
  try {
    const res = await fetch("data/signals.json", { cache: "no-cache" });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    const entries = (Array.isArray(data.entries) ? data.entries : []).filter((e) => PERIOD_RE.test(e?.period));
    const periods = [...new Set(entries.map((e) => e.period))].sort();
    const asked = params.get("month");
    const month = PERIOD_RE.test(asked ?? "") ? asked : periods[periods.length - 1];
    if (!month) throw new Error("no readings yet");
    const id = params.get("signal");
    const signal = id ? (data.signals ?? []).find((s) => s.id === id) : null;
    if (id && !signal) throw new Error(`unknown signal ${id}`);

    let brief = null;
    try {
      const r = await fetch(`data/briefs/${month}.json`, { cache: "no-cache" });
      if (r.ok) brief = await r.json();
    } catch { /* no brief: the empty state shows */ }

    document.title = `${signal ? signal.name : "All signals"} · ${monthName(month)} · AI Singularity Signals`;
    root.replaceChildren(signal ? signalBrief(data, entries, brief, signal, month, periods) : monthlyBrief(data, entries, brief, month, periods),
      monthNav(periods, month, signal?.id));
  } catch (err) {
    root.replaceChildren(el("p", { class: "error", role: "alert", text: `The brief could not be loaded (${err.message}). Try again later.` }));
  }
}

if (document.body.dataset.page === "brief") briefMain();
