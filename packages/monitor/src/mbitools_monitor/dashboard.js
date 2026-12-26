"use strict";
(() => {
const D = JSON.parse(document.getElementById("data").textContent);
const PAGE = 100;
// Every text goes through textContent, so names can never become code.
const el = (tag, attrs, ...children) => {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "onclick") node.addEventListener("click", v);
    else if (k === "class") node.className = v;
    else if (k === "width") node.style.width = v;
    else node.setAttribute(k, v === true ? "" : v);
  }
  node.append(...children.flat().filter(c => c !== null && c !== undefined && c !== false));
  return node;
};
const pad = n => String(n).padStart(2, "0");
const time = s => {
  if (s === null || s === undefined) return "–";
  const d = new Date(s * 1000);
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
};
const duration = s => {
  if (s === null || s === undefined) return "–";
  s = Math.max(0, Math.floor(s));
  const d = Math.floor(s / 86400), h = Math.floor(s % 86400 / 3600), m = Math.floor(s % 3600 / 60);
  if (d) return `${d}d ${h}h`;
  if (h) return `${h}h ${pad(m)}m`;
  return m ? `${m}m ${pad(s % 60)}s` : `${s}s`;
};
const size = b => {
  if (b === null || b === undefined) return "–";
  const units = ["B", "KiB", "MiB", "GiB", "TiB"];
  let i = 0;
  while (b >= 1024 && i < 4) { b /= 1024; i++; }
  return `${i ? b.toFixed(1) : b} ${units[i]}`;
};
const count = (n, one, many) => `${n.toLocaleString("en")} ${n === 1 ? one : many || one + "s"}`;
const percent = v => `${Math.round(v * 100)}%`;

const ICONS = { completed: ["✓", "--good"], failed: ["✕", "--bad"], running: ["▶", "--bar"], pending: ["…", "--ink2"], cancelled: ["–", "--ink2"], unknown: ["?", "--warn"], critical: ["✕", "--bad"], warning: ["!", "--warn"], info: ["i", "--bar"] };
const state = (group, text) => {
  const [icon, color] = ICONS[group] || ICONS.unknown;
  const mark = el("i", { "aria-hidden": "true" }, icon);
  mark.style.color = `var(${color})`;
  return el("span", { class: "state" }, mark, text || group);
};
const meter = (value, missing) => value === null || value === undefined
  ? el("span", { class: "s" }, missing ? `Not available: ${missing}` : "–")
  : el("div", { class: "meter" }, el("span", {}, percent(value)), el("div", { class: "track" }, el("i", { width: `${Math.min(100, value * 100)}%` })));

// A table that sorts, and shows a limited number of rows at a time.
const table = (columns, rows, options = {}) => {
  let sort = options.sort || null, down = options.down !== false, shown = options.page || PAGE;
  const body = el("tbody"), foot = el("p", { class: "s" });
  const heads = columns.map(c => {
    const th = el("th", { class: c.n ? "n" : null, scope: "col" });
    if (c.key) th.append(el("button", { onclick: () => { if (sort === c) down = !down; else { sort = c; down = !!c.n; } draw(); } }, c.title));
    else th.append(c.title);
    return th;
  });
  if (typeof sort === "string") sort = columns.find(c => c.title === sort);
  const draw = () => {
    let list = rows;
    if (sort) {
      list = rows.map((r, i) => [sort.key(r), i, r]).sort((a, b) => {
        const [x, y] = [a[0], b[0]];
        const nx = x === null || x === undefined || x === "", ny = y === null || y === undefined || y === "";
        if (nx || ny) return nx - ny || a[1] - b[1];
        const order = typeof x === "number" && typeof y === "number" ? x - y : String(x).localeCompare(String(y), "en", { numeric: true });
        return (down ? -order : order) || a[1] - b[1];
      }).map(x => x[2]);
    }
    heads.forEach((th, i) => { if (columns[i] === sort) th.setAttribute("aria-sort", down ? "descending" : "ascending"); else th.removeAttribute("aria-sort"); });
    body.replaceChildren(...list.slice(0, shown).map(r => {
      const open = options.open && (() => options.open(r));
      const row = el("tr", open ? { class: "link", tabindex: "0", onclick: open } : {}, columns.map(c => el("td", { class: [c.n ? "n" : "", c.w ? "w" : "", c.nw ? "nw" : ""].join(" ").trim() || null }, c.cell(r) ?? "–")));
      if (open) row.addEventListener("keydown", e => { if (e.key === "Enter") open(); });
      return row;
    }));
    foot.replaceChildren();
    if (!rows.length) foot.append(options.empty || "Nothing to show.");
    else if (list.length > shown) foot.append(`Showing ${shown.toLocaleString("en")} of ${list.length.toLocaleString("en")}. `, el("button", { class: "button", onclick: () => { shown += 500; draw(); } }, "Show more"));
  };
  const node = el("div", {}, el("div", { class: "scroll" }, el("table", {}, el("thead", {}, el("tr", {}, heads)), body)), foot);
  draw();
  return { node, set: next => { rows = next; shown = options.page || PAGE; draw(); } };
};
const section = (title, text, ...children) => el("section", {}, el("h2", {}, title), text && el("p", { class: "s" }, text), children);
const list = (pairs) => el("dl", {}, pairs.filter(p => p && p[1] !== null && p[1] !== undefined && p[1] !== "").flatMap(([k, v]) => [el("dt", {}, k), el("dd", {}, v)]));
const paths = items => items.map(p => el("div", {}, el("code", {}, p)));

const jobsById = new Map(D.jobs.map(j => [j.id, j]));
const runsById = new Map(D.workflows.map(w => [w.id, w]));
const dialog = document.getElementById("details");
const show = (...content) => {
  dialog.replaceChildren(el("button", { class: "button close", onclick: () => dialog.close() }, "Close"), ...content.flat(2).filter(Boolean));
  if (!dialog.open) dialog.showModal();
  dialog.scrollTop = 0;
};
dialog.addEventListener("click", e => { if (e.target === dialog) dialog.close(); });

const jobState = j => j.state.toLowerCase().replaceAll("_", " ");
const cpus = n => n === null || n === undefined ? null : count(n, "CPU");
const openJob = j => {
  const run = runsById.get(j.workflow);
  const found = D.findings.filter(f => f.jobs.includes(j.id));
  const exit = j.exit_code === null ? null : `${j.exit_code}${j.signal ? `, signal ${j.signal}` : ""}`;
  show(
    el("h2", {}, `Job ${j.id}: ${j.stage ? "rule " + j.stage : j.name}`),
    el("p", {}, state(j.group, jobState(j)), j.cancelled_by ? ` by ${j.cancelled_by}` : ""),
    j.live_note ? el("p", { class: "s" }, j.live_note) : null,
    found.map(f => el("p", {}, state(f.severity, f.title), ": ", f.evidence, ".")),
    el("h3", {}, "Requested"),
    list([["CPUs", cpus(j.requested_cpus) || "not known"], ["Memory", j.requested_memory === null ? "not known" : size(j.requested_memory)], ["GPUs", j.requested_gpus || null], ["Time limit", j.time_limit === null ? "none, or not known" : duration(j.time_limit)]]),
    el("h3", {}, "Allocated"),
    list([["CPUs", cpus(j.allocated_cpus) || "nothing yet, or not known"], ["Memory", j.allocated_memory === null ? "nothing yet, or not known" : size(j.allocated_memory)], ["GPUs", j.allocated_gpus || null], ["Nodes", j.node_list]]),
    el("h3", {}, "Measured by Slurm"),
    list([["CPU time", j.cpu_seconds === null ? "not available" : duration(j.cpu_seconds)], ["CPU efficiency", meter(j.cpu, j.cpu_missing)], ["Highest memory", j.max_rss === null ? "not available" : size(j.max_rss) + (j.max_rss_tasks > 1 ? " (largest task only)" : "")], ["Memory efficiency", meter(j.memory, j.memory_missing)], ["GPU use", j.gpu_utilization === null ? (j.allocated_gpus ? "not available: this cluster does not record it" : null) : `${j.gpu_utilization}%`], ["Time used", meter(j.time, j.time_missing)], ["Exit code", exit]]),
    el("h3", {}, "More"),
    list([["Name", j.name], ["Partition", j.partition], ["Account", j.account], ["Submitted", time(j.submitted)], ["Started", time(j.started)], ["Expected start", j.expected_start ? `${time(j.expected_start)} (Slurm's estimate)` : null], ["Ended", time(j.ended)], ["Run time", duration(j.elapsed)], ["Reason", j.reason && j.group !== "completed" ? j.reason + (j.reason_text ? `: ${j.reason_text}` : "") : null], ["Depends on", j.dependency], ["Workflow", run ? el("button", { class: "button", onclick: () => openRun(run) }, run.name) : null], ["Directory", j.work_dir ? el("code", {}, j.work_dir) : null], ["Logs", j.logs.length ? paths(j.logs) : null]]),
  );
};

const openRun = w => {
  const stages = table([
    { title: "Stage", key: s => s.name, cell: s => s.name, w: true },
    { title: "Done", key: s => s.done, n: true, cell: s => s.expected ? `${s.done} of ${s.expected}` : `${s.done}` },
    { title: "Running", key: s => s.running, n: true, cell: s => s.running },
    { title: "Waiting", key: s => s.pending, n: true, cell: s => s.pending ?? "–" },
    { title: "Failed", key: s => s.failed, n: true, cell: s => s.failed },
    { title: "Total time", key: s => s.seconds, n: true, cell: s => s.timed ? duration(s.seconds) : "–" },
    { title: "Longest step", key: s => s.longest, n: true, cell: s => s.timed ? duration(s.longest) : "–" },
  ], w.stages, { page: 50, empty: "The stages of this run are not known." });
  const tasks = table([
    { title: "Stage", key: t => t.stage, cell: t => t.stage, w: true },
    { title: "For", key: t => t.label, cell: t => t.label || "–", w: true },
    { title: "State", key: t => t.state, cell: t => state(t.state, t.cached ? "cached" : t.state + (t.attempts > 1 ? `, attempt ${t.attempts}` : "")) },
    { title: "Slurm job", key: t => t.slurm_id, cell: t => t.slurm_id || "–" },
    { title: "Time", key: t => t.seconds, n: true, cell: t => t.cached ? "–" : duration(t.seconds) },
    { title: "Declared resources", cell: t => t.resources || "–", w: true },
  ], w.tasks, { page: 50, empty: "The steps of this run are not known." });
  const failed = w.tasks.filter(t => t.state === "failed");
  const past = D.runs.filter(r => r.directory === w.directory && r.engine === w.engine && r.id !== w.id);
  show(
    el("h2", {}, `${w.engine}: ${w.name}`),
    el("p", {}, state(w.status), ` – ${w.evidence}`),
    list([["Progress", w.total ? el("div", {}, meter(w.done / w.total), `${w.done} of ${w.total} steps`) : `${w.done} steps done, and the total is not known`], ["Started", time(w.started)], ["Ended", w.ended ? time(w.ended) : null], ["Duration", w.ended && w.started ? duration(w.ended - w.started) : null], ["Version", w.version], ["Directory", el("code", {}, w.directory)], ["Log", w.log ? el("code", {}, w.log) : null], ["Errors", w.errors.length ? paths(w.errors) : null]]),
    failed.length ? el("h3", {}, "Failed steps") : null,
    failed.slice(0, 20).map(t => el("div", { class: "finding" }, el("b", {}, `${t.stage} ${t.label}`), t.exit_code !== null ? ` exit code ${t.exit_code}` : "", t.message ? el("p", {}, t.message) : null, paths(t.logs))),
    el("h3", {}, "Stages"), stages.node, el("p", { class: "s" }, w.time_note),
    past.length ? [el("h3", {}, "Other runs in this directory"), table(runColumns, past, { page: 10 }).node] : null,
    el("details", {}, el("summary", {}, `All steps seen so far (${w.tasks_total.toLocaleString("en")})`), w.tasks_total > w.tasks.length ? el("p", { class: "s" }, `The ${w.tasks.length.toLocaleString("en")} most relevant are listed.`) : null, tasks.node),
  );
};
const runColumns = [
  { title: "Started", key: r => r.started, cell: r => time(r.started), nw: true },
  { title: "Status", key: r => r.status, cell: r => state(r.status) },
  { title: "Steps done", key: r => r.done, n: true, cell: r => r.total ? `${r.done} of ${r.total}` : `${r.done}` },
  { title: "Duration", key: r => r.ended && r.started ? r.ended - r.started : null, n: true, cell: r => r.ended && r.started ? duration(r.ended - r.started) : "–" },
  { title: "Slowest stage", cell: r => { const s = Object.entries(r.stages).filter(x => x[1].timed).sort((a, b) => b[1].seconds - a[1].seconds)[0]; return s ? `${s[0]} (${duration(s[1].seconds)})` : "–"; }, w: true },
];

const finding = f => el("div", { class: "finding" },
  el("h3", {}, state(f.severity, f.title), f.count > 1 ? ` (${f.count.toLocaleString("en")} times)` : ""),
  el("p", {}, f.subject),
  list([["Evidence", f.evidence], ["Meaning", f.explanation], ["What to do", f.action], ["Confidence", f.confidence],
    ["Jobs", f.jobs.length ? el("span", {}, f.jobs.map(id => jobsById.has(id) ? el("button", { class: "button", onclick: () => openJob(jobsById.get(id)) }, id) : id).flatMap(x => [x, " "]), f.count > f.jobs.length ? "and more" : "") : null],
    ["Workflow", runsById.has(f.workflow) ? el("button", { class: "button", onclick: () => openRun(runsById.get(f.workflow)) }, runsById.get(f.workflow).name) : null],
    ["Logs", f.logs.length ? el("div", {}, paths(f.logs.slice(0, 5)), f.logs.length > 5 ? el("span", { class: "s" }, `and ${f.logs.length - 5} more`) : null) : null]]));
const brief = f => el("div", { class: "finding" }, el("h3", {}, state(f.severity, f.title), f.count > 1 ? ` (${f.count.toLocaleString("en")} times)` : ""), el("p", {}, `${f.subject}. ${f.evidence}.`), el("p", { class: "s" }, f.action));
const findings = (items, empty, form = finding) => {
  const box = el("div");
  let shown = 20;
  const draw = () => {
    box.replaceChildren(...items.slice(0, shown).map(form));
    if (!items.length) box.append(el("p", { class: "s" }, empty));
    if (items.length > shown) box.append(el("button", { class: "button", onclick: () => { shown += 50; draw(); } }, `Show more (${items.length - shown} left)`));
  };
  draw();
  return box;
};

const store = { get(k) { try { return sessionStorage.getItem("mbi-monitor-" + k); } catch { return null; } }, set(k, v) { try { sessionStorage.setItem("mbi-monitor-" + k, v); } catch { /* The page works without it. */ } } };

const jobColumns = [
  { title: "Job", key: j => j.id, cell: j => j.id, nw: true },
  { title: "Name", key: j => j.stage || j.name, cell: j => j.stage ? [j.stage, el("div", { class: "s" }, runsById.get(j.workflow)?.name || (j.work_dir || "").split("/").pop() || "workflow")] : j.name, w: true },
  { title: "State", key: j => j.state, cell: j => state(j.group, jobState(j)) },
  { title: "Partition", key: j => j.partition, cell: j => j.partition },
  { title: "Submitted", key: j => j.submitted, cell: j => time(j.submitted), nw: true },
  { title: "Run time", key: j => j.elapsed, n: true, cell: j => duration(j.elapsed) },
  { title: "CPUs", key: j => j.allocated_cpus ?? j.requested_cpus, n: true, cell: j => j.allocated_cpus ?? j.requested_cpus },
  { title: "Memory", key: j => j.allocated_memory ?? j.requested_memory, n: true, cell: j => size(j.allocated_memory ?? j.requested_memory) },
  { title: "Notes", cell: j => j.group === "pending" ? [j.reason, j.waiting_tasks ? `, ${count(j.waiting_tasks, "task")}` : "", j.reason_text ? el("div", { class: "s" }, j.reason_text) : ""] : j.cause ? j.cause.replaceAll("-", " ") : j.exit_code ? `exit code ${j.exit_code}` : "", w: true },
];
const jobsView = () => {
  const values = key => [...new Set(D.jobs.map(key).filter(Boolean))].sort();
  const select = (name, title, options) => {
    const node = el("select", {}, options.map(([v, t]) => el("option", { value: v }, t)));
    const saved = store.get(name);
    if (saved !== null && options.some(o => o[0] === saved)) node.value = saved;
    node.addEventListener("change", apply);
    return [name, node, el("label", {}, title, node)];
  };
  const result = table(jobColumns, [], { open: openJob, sort: "Submitted", empty: D.jobs.length ? "No job matches the filters." : "You have no jobs in this period." });
  const total = el("p", { class: "s", "aria-live": "polite" });
  const search = el("input", { type: "search", placeholder: "Job, rule or workflow" });
  search.value = store.get("search") || "";
  search.addEventListener("input", () => apply());
  const controls = [
    select("state", "State", [["", "All"], ...["pending", "running", "completed", "failed", "cancelled", "unknown"].map(s => [s, s]), ...values(j => j.state).map(s => ["=" + s, s.toLowerCase().replaceAll("_", " ") + " (Slurm)"])]),
    select("partition", "Partition", [["", "All"], ...values(j => j.partition).map(p => [p, p])]),
    select("time", "Submitted", [["", "Any time"], ["3600", "Last hour"], ["86400", "Last day"], ["604800", "Last 7 days"], ["2592000", "Last 30 days"]]),
  ];
  function apply() {
    const [s, p, t] = controls.map(c => c[1].value);
    controls.forEach(c => store.set(c[0], c[1].value));
    store.set("search", search.value);
    const words = search.value.toLowerCase().split(/\s+/).filter(Boolean);
    const rows = D.jobs.filter(j => (!s || (s[0] === "=" ? j.state === s.slice(1) : j.group === s)) && (!p || j.partition === p)
      && (!t || (j.submitted || 0) >= D.collected - Number(t))
      && words.every(w => `${j.id} ${j.name} ${j.stage} ${runsById.get(j.workflow)?.name || ""}`.toLowerCase().includes(w)));
    total.textContent = `${count(rows.length, "entry", "entries")} of ${D.jobs.length.toLocaleString("en")}. Waiting array tasks share one entry. Select a row for its details.`;
    result.set(rows);
  }
  jobsView.filter = value => { controls[0][1].value = value; controls[1][1].value = controls[2][1].value = search.value = ""; apply(); };
  apply();
  return [section("Slurm jobs", null, el("div", { class: "filters" }, el("label", {}, "Search", search), controls.map(c => c[2])), total, result.node)];
};

// Steps, because the number of jobs is only known at each collection.
const queueChart = () => {
  const points = D.snapshots;
  if (points.length < 3) return el("p", { class: "s" }, "The queue's history appears after three collections.");
  const W = 900, H = 200, L = 44, B = 24, T = 22, R = 92;
  const svg = (tag, attrs, text) => { const n = document.createElementNS("http://www.w3.org/2000/svg", tag); for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v); if (text) n.textContent = text; return n; };
  const t0 = points[0].collected_at, t1 = points[points.length - 1].collected_at;
  const top = Math.max(1, ...points.flatMap(p => [p.counts.running, p.counts.pending]));
  const x = t => L + (W - L - R) * (t - t0) / Math.max(1, t1 - t0), y = v => H - B - (H - B - T) * v / top;
  const root = svg("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": "Running and pending jobs over time" });
  for (const v of [...new Set([0, Math.round(top / 2), top])]) root.append(svg("line", { x1: L, x2: W - R, y1: y(v), y2: y(v), stroke: "var(--line)" }), svg("text", { x: L - 6, y: y(v) + 4, "text-anchor": "end" }, v.toLocaleString("en")));
  root.append(svg("text", { x: L, y: H - 6 }, time(t0)), svg("text", { x: W - R, y: H - 6, "text-anchor": "end" }, time(t1)));
  const ends = ["running", "pending"].map(k => ({ k, v: points[points.length - 1].counts[k] }));
  const close = Math.abs(y(ends[0].v) - y(ends[1].v)) < 14;
  for (const { k, v } of ends) {
    const path = points.map((p, i) => (i ? `H${x(p.collected_at).toFixed(1)}V` : `M${x(p.collected_at).toFixed(1)} `) + y(p.counts[k]).toFixed(1)).join("");
    root.append(svg("path", { d: path, fill: "none", "stroke-width": 2, stroke: k === "running" ? "var(--bar)" : "var(--ink2)", "stroke-dasharray": k === "running" ? "none" : "6 4" }));
    const shift = close ? ((v > ends.find(e => e.k !== k).v || (k === "running" && ends[0].v === ends[1].v)) ? -5 : 13) : 4;
    root.append(svg("text", { x: W - R + 6, y: y(v) + shift }, `${k} ${v.toLocaleString("en")}`));
  }
  points.forEach((p, i) => {
    const left = i ? (x(p.collected_at) + x(points[i - 1].collected_at)) / 2 : L, right = i < points.length - 1 ? (x(p.collected_at) + x(points[i + 1].collected_at)) / 2 : W - R;
    const area = svg("rect", { x: left, y: T, width: Math.max(1, right - left), height: H - B - T, fill: "transparent" });
    area.append(svg("title", {}, `${time(p.collected_at)}: ${p.counts.running} running, ${p.counts.pending} pending`));
    root.append(area);
  });
  return root;
};

const overview = () => {
  const c = D.counts;
  const tile = (title, value, go, group) => el("button", { class: "tile", onclick: go }, state(group, title), el("b", {}, value.toLocaleString("en")));
  const jobs = group => () => { open("jobs"); jobsView.filter(group); };
  const serious = D.findings.filter(f => f.severity !== "info");
  const u = D.usage;
  return [
    el("div", { class: "tiles" }, tile("Running", c.running, jobs("running"), "running"), tile("Pending", c.pending, jobs("pending"), "pending"), tile("Completed", c.completed, jobs("completed"), "completed"), tile("Failed", c.failed, jobs("failed"), "failed"), tile("Cancelled", c.cancelled, jobs("cancelled"), "cancelled"), c.unknown ? tile("Unknown result", c.unknown, jobs("unknown"), "unknown") : null,
      el("button", { class: "tile", onclick: () => open("workflows") }, "Workflow runs", el("b", {}, D.workflows.length.toLocaleString("en")))),
    section("Important alerts", serious.length > 5 ? `The first 5 of ${serious.length}.` : null, findings(serious.slice(0, 5), "No problem was found in the available information.", brief), serious.length ? el("button", { class: "button", onclick: () => open("failures") }, "Show the details") : null),
    section("Resource use", `Jobs that ended in this period: ${count(u.jobs, "job")}, of which ${u.measured.toLocaleString("en")} have usable measurements.`,
      list([["CPU time used", u.cpu === null ? "not available" : el("div", {}, meter(u.cpu), `${duration(u.cpu_used)} of ${duration(u.cpu_reserved)} of reserved CPU time`)], ["In use now", `${count(u.cpus_now, "CPU")}, ${size(u.memory_now)} of memory${u.gpus_now ? `, ${count(u.gpus_now, "GPU")}` : ""} allocated`], ["Missing", D.usage_note ? `Usage is ${D.usage_note}` : null]])),
    section("Queue over time", "Between two collections, the line keeps the last known value. Waiting array tasks are counted one by one.", el("div", { class: "scroll" }, queueChart())),
    section("Recent activity", "Changes that Monitor saw between two collections.", table([
      { title: "Seen", cell: t => time(t.seen_at), nw: true },
      { title: "Job", cell: t => t.job, nw: true },
      { title: "Name", cell: t => t.name, w: true },
      { title: "New state", cell: t => state(t.group, t.state.toLowerCase().replaceAll("_", " ")) },
    ], D.transitions, { page: 15, empty: "No change has been recorded yet." }).node),
  ];
};

const resources = () => [
  section("Requested and used", "Only finished jobs are measured. Jobs with the same rule or name share one row, which shows the highest value.", table([
    { title: "Work", key: g => g.name, cell: g => [g.name, g.workflow ? el("div", { class: "s" }, g.workflow) : ""], w: true },
    { title: "Jobs", key: g => g.jobs, n: true, cell: g => g.jobs.toLocaleString("en") },
    { title: "CPUs", key: g => g.cpus, n: true, cell: g => g.cpus },
    { title: "CPU efficiency", key: g => g.cpu, cell: g => meter(g.cpu, g.cpu_missing) },
    { title: "Memory allocated", key: g => g.memory_allocated, n: true, cell: g => size(g.memory_allocated) },
    { title: "Highest measured", key: g => g.memory_peak, n: true, cell: g => size(g.memory_peak) },
    { title: "Memory efficiency", key: g => g.memory, cell: g => meter(g.memory, g.memory_missing) },
    { title: "Longest run", key: g => g.longest, n: true, cell: g => duration(g.longest) },
    { title: "Time limit used", key: g => g.time, cell: g => meter(g.time, g.time_missing) },
    ...(D.groups.some(g => g.gpus) ? [{ title: "GPUs", key: g => g.gpus, n: true, cell: g => g.gpus ? `${g.gpus}, ${g.gpu === null ? "use not recorded" : g.gpu + "% used"}` : "–" }] : []),
  ], D.groups, { page: 50, empty: "No job has ended in this period." }).node,
    el("details", {}, el("summary", {}, "How to read this"),
      el("p", {}, "CPU efficiency is the CPU time used, divided by the time that the CPUs were reserved. Memory efficiency is the highest measured memory, divided by the allocated memory. Slurm measures memory from time to time, so short peaks can be missed, and a very short job may have no measurement."),
      el("p", {}, "A low value is not always a mistake. A request must also suit the largest input."))),
  section("Possible savings", null, findings(D.findings.filter(f => f.category === "resources"), "No clear waste was found. Jobs that are too short or not measured are not judged.")),
  D.partitions.length ? section("Partitions", "What Slurm shows to you. Nodes can be in several partitions.", table([
    { title: "Partition", key: p => p.name, cell: p => p.name, w: true },
    { title: "Available", cell: p => state(p.available ? "completed" : "failed", p.available ? "yes" : "no") },
    { title: "Time limit", key: p => p.time_limit, n: true, cell: p => p.time_limit === null ? "none" : duration(p.time_limit) },
    { title: "Nodes", cell: p => Object.entries(p.node_states).map(([s, n]) => `${n} ${s}`).join(", "), w: true },
  ], D.partitions, { page: 30 }).node) : null,
];

const workflows = () => [section("Workflow runs", "Select a run for its stages, steps and errors.", table([
  { title: "Workflow", key: w => w.name, cell: w => [w.name, el("div", { class: "s" }, w.engine + (w.version ? " " + w.version : ""))], w: true },
  { title: "Status", key: w => w.status, cell: w => [state(w.status), el("div", { class: "s" }, w.evidence)], w: true },
  { title: "Progress", key: w => w.total ? w.done / w.total : null, cell: w => w.total ? [meter(w.done / w.total), el("div", { class: "s" }, `${w.done} of ${w.total} steps`)] : w.total === 0 ? "nothing to do" : `${w.done} done, total not known` },
  { title: "Running", key: w => w.states.running, n: true, cell: w => w.states.running },
  { title: "Failed", key: w => w.states.failed, n: true, cell: w => w.states.failed },
  { title: "Failed stages", cell: w => w.stages.filter(s => s.failed).map(s => s.name).join(", ") || "–", w: true },
  { title: "Started", key: w => w.started, cell: w => time(w.started), nw: true },
  { title: "Duration", key: w => w.ended && w.started ? w.ended - w.started : null, n: true, cell: w => w.started && w.ended ? duration(w.ended - w.started) : w.status === "running" && w.started ? `${duration(D.collected - w.started)} so far` : "–" },
], D.workflows, { page: 50, open: openRun, empty: "No workflow was found. Monitor looks in the current directory and in those of your Slurm jobs. Name others with: mbi-monitor --workflows DIRECTORY" }).node)];

const failures = () => {
  const items = D.findings.filter(f => f.category === "failure" || f.category === "queue");
  const causes = Object.entries(D.jobs.reduce((a, j) => { if (j.cause) a[j.cause] = (a[j.cause] || 0) + 1; return a; }, {})).sort((a, b) => b[1] - a[1]);
  const most = causes.length ? causes[0][1] : 1;
  return [
    causes.length ? section("Failed jobs by reason", null, el("table", {}, el("tbody", {}, causes.map(([name, n]) => el("tr", {}, el("td", { class: "nw" }, name.replaceAll("-", " ")), el("td", { class: "n" }, n.toLocaleString("en")), el("td", { width: "60%" }, el("div", { class: "track" }, el("i", { width: `${100 * n / most}%` })))))))) : null,
    section("Problems", "The rules are fixed, and each one shows its evidence.", findings(items, "No failure was found in the available information.")),
  ];
};

const performance = () => {
  const stages = D.workflows.flatMap(w => w.stages.filter(s => s.timed).map(s => ({ ...s, run: w })));
  return [
    section("Observations", null, findings(D.findings.filter(f => f.category === "performance"), "Nothing unusual was found. At least six finished jobs of the same kind are needed to compare durations.")),
    section("Slowest workflow stages", "Total time adds up steps that can run at the same time.", table([
      { title: "Stage", key: s => s.name, cell: s => s.name, w: true },
      { title: "Workflow", key: s => s.run.name, cell: s => [s.run.name, el("div", { class: "s" }, time(s.run.started))], w: true },
      { title: "Steps", key: s => s.timed, n: true, cell: s => s.timed },
      { title: "Total time", key: s => s.seconds, n: true, cell: s => duration(s.seconds) },
      { title: "Average step", key: s => s.seconds / s.timed, n: true, cell: s => duration(s.seconds / s.timed) },
      { title: "Longest step", key: s => s.longest, n: true, cell: s => duration(s.longest) },
    ], stages, { page: 20, sort: "Total time", open: s => openRun(s.run), empty: "No finished workflow step has a known duration." }).node),
    section("Longest jobs", null, table(jobColumns.filter(c => ["Job", "Name", "State", "Run time", "CPUs"].includes(c.title)).concat([{ title: "CPU efficiency", key: j => j.cpu, cell: j => meter(j.cpu, j.cpu_missing) }]), D.jobs.filter(j => j.elapsed), { page: 20, sort: "Run time", open: openJob, empty: "No job has started in this period." }).node),
    section("Earlier workflow runs", "Kept in Monitor's history, also after the logs are gone.", table([{ title: "Workflow", key: r => r.name, cell: r => [r.name, el("div", { class: "s" }, r.engine)], w: true }, ...runColumns], D.runs, { page: 20, empty: "No workflow run has been saved." }).node),
  ];
};

const download = (name, type, text) => {
  const url = URL.createObjectURL(new Blob([text], { type }));
  el("a", { href: url, download: name }).click();
  setTimeout(() => URL.revokeObjectURL(url), 10000);
};
const csv = (columns, rows) => {
  // A spreadsheet would run a text that starts like a formula.
  const cell = v => { if (v === null || v === undefined) return ""; let t = Array.isArray(v) ? v.join(" ") : String(v); if (typeof v !== "number" && /^[=+\-@\t\r]/.test(t)) t = "'" + t; return /[",\r\n]/.test(t) ? `"${t.replaceAll('"', '""')}"` : t; };
  return "\ufeff" + [columns, ...rows.map(r => columns.map(c => r[c]))].map(r => r.map(cell).join(",")).join("\r\n") + "\r\n";
};
const reports = () => {
  const stamp = time(D.collected).replace(" ", "-").replace(":", "");
  const button = (text, run) => el("button", { class: "button", onclick: run }, text);
  const table1 = (name, rows, columns) => button(`${name} (CSV)`, () => download(`mbi-monitor-${name.toLowerCase().replaceAll(" ", "-")}-${stamp}.csv`, "text/csv", csv(columns, rows)));
  return [
    section("Export", "Files are made in your browser. They contain job names and paths, so check them before you share them. Times are in seconds since 1970, and sizes in bytes.",
      el("div", { class: "filters" }, table1("Jobs", D.jobs, D.job_columns), table1("Findings", D.findings, ["severity", "confidence", "category", "rule", "title", "subject", "count", "evidence", "action", "jobs", "logs"]), table1("Workflows", D.workflows.map(w => ({ ...w, running: w.states.running, failed: w.states.failed })), ["engine", "name", "status", "evidence", "done", "total", "running", "failed", "started", "ended", "version", "directory", "log"]), table1("Resources", D.groups, ["name", "workflow", "jobs", "cpus", "cpu", "memory_allocated", "memory_peak", "memory", "longest", "time", "gpus", "gpu"]), button("Everything (JSON)", () => download(`mbi-monitor-${stamp}.json`, "application/json", JSON.stringify(D, null, 1))))),
    section("Information sources", "What this cluster and account allow Monitor to read.", table([
      { title: "Source", cell: c => c.name, w: true },
      { title: "Used", cell: c => state(c.available ? "completed" : "unknown", c.available ? "yes" : "no") },
      { title: "Detail", cell: c => c.detail, w: true },
    ], D.capabilities).node),
    section("Earlier collections", "Saved in Monitor's history.", table([
      { title: "Collected", key: s => s.collected_at, cell: s => time(s.collected_at), nw: true },
      ...["running", "pending", "completed", "failed", "cancelled", "unknown"].map(k => ({ title: k[0].toUpperCase() + k.slice(1), key: s => s.counts[k], n: true, cell: s => s.counts[k].toLocaleString("en") })),
      { title: "Warnings", key: s => s.warnings, n: true, cell: s => s.warnings },
    ], D.snapshots, { page: 20, sort: "Collected", empty: "Nothing has been saved." }).node),
    section("About this page", null, list([["Collected", time(D.collected)], ["Page made", time(D.generated)], ["Period", `${count(D.days, "day")} of job history`], ["User", D.user], ["Cluster", D.cluster || "not known"], ["Version", D.version]])),
  ];
};

const VIEWS = { overview: ["Overview", overview], jobs: ["Slurm jobs", jobsView], resources: ["Resources", resources], workflows: ["Workflows", workflows], failures: ["Failures", failures], performance: ["Performance", performance], reports: ["Reports", reports] };
const tabs = document.getElementById("tabs"), main = document.getElementById("main");
for (const [name, [title, build]] of Object.entries(VIEWS)) {
  tabs.append(el("button", { role: "tab", id: `tab-${name}`, "aria-controls": name, onclick: () => open(name) }, title));
  const panel = el("div", { role: "tabpanel", id: name, "aria-labelledby": `tab-${name}` });
  panel.append(...build().filter(Boolean));
  main.append(panel);
}
function open(name) {
  if (!VIEWS[name]) name = "overview";
  for (const key of Object.keys(VIEWS)) {
    document.getElementById(key).hidden = key !== name;
    const tab = document.getElementById(`tab-${key}`);
    tab.setAttribute("aria-selected", String(key === name));
    tab.tabIndex = key === name ? 0 : -1;
  }
  store.set("view", name);
}
tabs.addEventListener("keydown", e => {
  if (e.key !== "ArrowRight" && e.key !== "ArrowLeft") return;
  const all = [...tabs.children], next = all[(all.indexOf(document.activeElement) + (e.key === "ArrowRight" ? 1 : -1) + all.length) % all.length];
  next.focus(); next.click();
});

const when = () => {
  const age = Math.max(0, Date.now() / 1000 - D.collected);
  document.getElementById("when").textContent = `Collected ${time(D.collected)}, ${age < 60 ? "just now" : duration(age) + " ago"}. User ${D.user}${D.cluster ? `, cluster ${D.cluster}` : ""}. Jobs of the last ${count(D.days, "day")}.` + (age > 3600 ? " This page is historical: run mbi-monitor again for the current state." : "");
};
when();
setInterval(when, 30000);
if (D.warnings.length) document.getElementById("notes").append(el("div", { class: "note" }, el("b", {}, "This page is incomplete."), el("ul", {}, D.warnings.slice(0, 10).map(w => el("li", {}, w))), D.warnings.length > 10 ? `And ${D.warnings.length - 10} more.` : ""));
if (D.jobs_left_out) document.getElementById("notes").append(el("div", { class: "note" }, `Only the ${D.jobs.length.toLocaleString("en")} most recent jobs are listed. ${D.jobs_left_out.toLocaleString("en")} older ones are counted, but not shown.`));
open(store.get("view") || "overview");
})();
