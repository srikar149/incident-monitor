/* Incident Monitor dashboard (no framework; all dynamic text goes through textContent or escape()). */
(() => {
  "use strict";

  const WINDOW_MIN = Number(document.body.dataset.windowMinutes || 5);
  const SEVERITIES = ["P1", "P2", "P3", "P4"];
  const SEV_NAME = { P1: "Critical", P2: "Major", P3: "Minor", P4: "Low" };
  const SEV_COLOR = { P1: "#f0545c", P2: "#f2a33a", P3: "#e3cf5b", P4: "#9fb0c3" };
  const REFRESH_MS = 15000;

  const state = {
    incidents: [], metrics: null, trend: [], rules: [],
    filter: "active", selectedId: null, tab: "overview", animatedOnce: false,
  };

  const $ = (id) => document.getElementById(id);
  const el = (tag, props = {}, ...children) => {
    const node = document.createElement(tag);
    for (const [k, v] of Object.entries(props)) {
      if (v === undefined || v === null || v === false) continue;
      if (k === "class") node.className = v;
      else if (k === "text") node.textContent = v;
      else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
      else node.setAttribute(k, v === true ? "" : v);
    }
    for (const c of children.flat()) if (c !== null && c !== undefined) node.append(c);
    return node;
  };
  const svg = (tag, attrs = {}) => {
    const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
    for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
    return node;
  };
  const escape = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  // ------------------------------------------------------------------ formatting

  const toDate = (iso) => (iso ? new Date(iso) : null);
  const clock = (d) => d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  const dateTime = (iso) => {
    const d = toDate(iso);
    return d ? d.toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" }) : "Not yet";
  };
  const duration = (ms) => {
    if (ms === null || ms === undefined || Number.isNaN(ms)) return "–";
    const s = Math.max(0, Math.round(ms / 1000));
    if (s < 60) return `${s}s`;
    const m = Math.round(s / 60);
    if (m < 60) return `${m} min`;
    const h = Math.floor(m / 60);
    return `${h}h ${m % 60}m`;
  };
  const minutes = (v) => (v === null || v === undefined ? null : v * 60000);

  // ------------------------------------------------------------------ API

  async function api(path, options = {}) {
    const res = await fetch(path, options);
    const body = await res.json().catch(() => ({}));
    if (!res.ok) {
      const detail = typeof body.detail === "string" ? body.detail
        : Array.isArray(body.detail) ? body.detail.map((d) => d.msg).join("; ") : `Request failed (${res.status})`;
      throw new Error(detail);
    }
    return body;
  }
  const postJSON = (path, data) => api(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) });

  // ------------------------------------------------------------------ toasts

  function toast(message, kind = "ok") {
    const t = el("div", { class: `toast ${kind === "error" ? "error" : ""}`, text: message });
    $("toasts").append(t);
    setTimeout(() => t.remove(), kind === "error" ? 7000 : 4000);
  }

  // ------------------------------------------------------------------ status + readouts

  function renderStatus() {
    const m = state.metrics;
    const box = $("status");
    const text = $("status-text");
    if (!m) return;
    const o = m.open_by_severity;
    let level = "ok", label = "All systems operational";
    if (o.P1 > 0) { level = "outage"; label = `Outage: ${o.P1} critical incident${o.P1 > 1 ? "s" : ""} open`; }
    else if (o.P2 > 0) { level = "major"; label = `Degraded: ${o.P2} major incident${o.P2 > 1 ? "s" : ""} open`; }
    else if (o.P3 + o.P4 > 0) { level = "minor"; label = `Operational with ${o.P3 + o.P4} minor issue${o.P3 + o.P4 > 1 ? "s" : ""}`; }
    if (m.last_health_check && !m.last_health_check.up) { level = "outage"; label = "Health check failing"; }
    box.dataset.level = level;
    text.textContent = label;
    $("updated").textContent = `Updated ${new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" })}`;
  }

  function renderReadouts() {
    const m = state.metrics;
    const root = $("readouts");
    root.replaceChildren();
    if (!m) return;
    const o = m.open_by_severity;
    const requests = activeTrend().reduce((sum, p) => sum + p.requests, 0);
    const timeValue = (mins) => {
      if (mins === null || mins === undefined) return ["–", ""];
      if (mins < 60) return [String(Math.round(mins * 10) / 10), "min"];
      return [String(Math.round((mins / 60) * 10) / 10), "h"];
    };
    const items = [
      { value: o.P1, label: "Critical open", tone: o.P1 ? "p1" : "quiet" },
      { value: o.P2, label: "Major open", tone: o.P2 ? "p2" : "quiet" },
      { value: o.P3 + o.P4, label: "Minor open", tone: o.P3 + o.P4 ? "p3" : "quiet" },
      { value: m.resolved_incidents, label: "Resolved", tone: m.resolved_incidents ? "ok" : "quiet" },
      { value: timeValue(m.mtta_minutes), label: "Mean time to acknowledge", tone: "quiet" },
      { value: timeValue(m.mttr_minutes), label: "Mean time to resolve", tone: "quiet" },
      { value: requests.toLocaleString(), label: "Requests analyzed", tone: "quiet" },
    ];
    for (const it of items) {
      const value = Array.isArray(it.value)
        ? el("div", { class: "value" }, it.value[0], it.value[1] ? el("small", { text: it.value[1] }) : null)
        : el("div", { class: "value", text: String(it.value) });
      root.append(el("div", { class: "readout", "data-tone": it.tone }, value, el("div", { class: "label", text: it.label })));
    }
  }

  // Trend windows from the first to the last window that has traffic (drops empty leading/trailing windows).
  function activeTrend() {
    const idx = state.trend.map((p, i) => (p.requests > 0 || p.errors_5xx > 0 ? i : -1)).filter((i) => i >= 0);
    return idx.length ? state.trend.slice(idx[0], idx[idx.length - 1] + 1) : [];
  }

  // ------------------------------------------------------------------ hero timeline (custom SVG)

  function renderTimeline() {
    const host = $("timeline");
    const empty = $("empty");
    host.replaceChildren();
    const points = activeTrend();
    if (!points.length && !state.incidents.length) {
      empty.hidden = false;
      $("timeline-range").textContent = "";
      return;
    }
    empty.hidden = true;

    const firstPoint = points[0] || state.trend[0];
    const lastPoint = points[points.length - 1] || state.trend[state.trend.length - 1];
    let start = toDate(firstPoint.window_start).getTime();
    let end = toDate(lastPoint.window_start).getTime() + WINDOW_MIN * 60000;
    for (const i of state.incidents) {
      start = Math.min(start, toDate(i.first_seen).getTime());
      end = Math.max(end, toDate(i.last_seen).getTime() + WINDOW_MIN * 60000);
    }
    $("timeline-range").textContent = `${clock(new Date(start))} to ${clock(new Date(end))}, log time`;

    const W = Math.max(host.clientWidth, 320);
    const labelW = W < 600 ? 64 : 92;
    const laneH = 30, laneGap = 6, trafficH = 92, axisH = 26, legendH = 22;
    const lanesH = SEVERITIES.length * (laneH + laneGap);
    const H = lanesH + 14 + trafficH + axisH + legendH;
    const x = (t) => labelW + ((t - start) / (end - start)) * (W - labelW - 8);

    const root = svg("svg", { viewBox: `0 0 ${W} ${H}`, height: H, role: "group", "aria-label": "Incident timeline" });

    // time grid every 30 minutes
    const step = 30 * 60000;
    const firstTick = Math.ceil(start / step) * step;
    for (let t = firstTick; t <= end; t += step) {
      const gx = x(t);
      root.append(svg("line", { class: "tl-grid", x1: gx, x2: gx, y1: 0, y2: lanesH + 14 + trafficH }));
      const label = svg("text", { class: "tl-tick", x: gx, y: lanesH + 14 + trafficH + 18, "text-anchor": "middle" });
      label.textContent = clock(new Date(t));
      root.append(label);
    }

    // severity lanes
    SEVERITIES.forEach((sev, idx) => {
      const y = idx * (laneH + laneGap);
      root.append(svg("rect", { class: "tl-lane", x: labelW, y, width: W - labelW - 8, height: laneH, rx: 5 }));
      const label = svg("text", { class: "tl-lane-label", x: 0, y: y + laneH / 2 + 5 });
      const s = svg("tspan", { class: "sev", fill: SEV_COLOR[sev] });
      s.textContent = sev;
      const n = svg("tspan", { dx: 6 });
      n.textContent = W < 600 ? "" : SEV_NAME[sev];
      label.append(s, n);
      root.append(label);
    });

    // incident bars
    const selected = state.incidents.find((i) => i.id === state.selectedId);
    state.incidents.forEach((inc, k) => {
      const lane = SEVERITIES.indexOf(inc.severity);
      if (lane < 0) return;
      const x1 = x(toDate(inc.first_seen).getTime());
      const x2 = x(toDate(inc.last_seen).getTime() + WINDOW_MIN * 60000);
      const y = lane * (laneH + laneGap) + 3;
      const g = svg("g", {
        class: `tl-bar ${inc.status === "RESOLVED" ? "resolved" : ""} ${inc.id === state.selectedId ? "selected" : ""}`,
        tabindex: 0, role: "button",
        "aria-label": `${inc.key}, ${inc.severity} ${inc.title}, ${inc.status.toLowerCase()}`,
        style: `animation-delay:${120 + k * 90}ms`,
      });
      const width = Math.max(x2 - x1, 6);
      g.append(svg("rect", { x: x1, y, width, height: laneH - 6, fill: SEV_COLOR[inc.severity], stroke: SEV_COLOR[inc.severity] }));
      const tip = svg("title");
      tip.textContent = `${inc.key} ${inc.title}\n${inc.summary}`;
      g.append(tip);
      if (width > 58) {
        const t = svg("text", { x: x1 + 8, y: y + (laneH - 6) / 2 + 4.5 });
        t.textContent = width > 220 ? `${inc.key}  ${inc.title}` : inc.key;
        g.append(t);
      }
      g.addEventListener("click", () => select(inc.id));
      g.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); select(inc.id); } });
      root.append(g);
    });

    // traffic seismograph: requests (area), 4xx and 5xx (bars)
    const baseY = lanesH + 14 + trafficH;
    const maxReq = Math.max(1, ...points.map((p) => p.requests));
    const yv = (v) => baseY - (v / maxReq) * (trafficH - 8);
    const trendPts = points.map((p) => [x(toDate(p.window_start).getTime() + (WINDOW_MIN * 60000) / 2), p]);
    if (trendPts.length > 1) {
      const line = trendPts.map(([px, p], i) => `${i ? "L" : "M"}${px.toFixed(1)},${yv(p.requests).toFixed(1)}`).join("");
      const area = `${line}L${trendPts[trendPts.length - 1][0].toFixed(1)},${baseY}L${trendPts[0][0].toFixed(1)},${baseY}Z`;
      root.append(svg("path", { class: "tl-traffic", d: area }));
      const barW = Math.max(3, (x(start + WINDOW_MIN * 60000) - x(start)) * 0.55);
      for (const [px, p] of trendPts) {
        if (p.errors_4xx) root.append(svg("rect", { class: "tl-4xx", x: px - barW / 2, y: yv(p.errors_4xx), width: barW, height: baseY - yv(p.errors_4xx), rx: 1.5 }));
        if (p.errors_5xx) root.append(svg("rect", { class: "tl-errors", x: px - barW / 2, y: yv(p.errors_5xx), width: barW, height: baseY - yv(p.errors_5xx), rx: 1.5 }));
      }
    }
    const trafficLabel = svg("text", { class: "tl-lane-label", x: 0, y: lanesH + 14 + 18 });
    trafficLabel.textContent = "Traffic";
    root.append(trafficLabel);

    // legend
    const ly = H - 4;
    const legend = [["Requests", "rgba(98,198,242,0.7)"], ["4xx", "rgba(242,163,58,0.6)"], ["5xx", "rgba(240,84,92,0.8)"], ["Resolved", "rgba(255,255,255,0.25)"]];
    let lx = labelW;
    for (const [name, color] of legend) {
      root.append(svg("rect", { x: lx, y: ly - 10, width: 12, height: 10, rx: 2, fill: color }));
      const t = svg("text", { class: "tl-legend", x: lx + 17, y: ly });
      t.textContent = name;
      root.append(t);
      lx += 30 + name.length * 7.2;
    }

    // selected marker
    if (selected) {
      const sx = x(toDate(selected.first_seen).getTime());
      root.append(svg("line", { class: "tl-selected-line", x1: sx, x2: sx, y1: 0, y2: baseY }));
    }

    host.append(root);
    if (!state.animatedOnce && state.incidents.length) {
      host.classList.add("animate");
      state.animatedOnce = true;
      setTimeout(() => host.classList.remove("animate"), 2500);
    }
  }

  // ------------------------------------------------------------------ incident queue

  const isActive = (i) => i.status !== "RESOLVED";
  function filtered() {
    if (state.filter === "active") return state.incidents.filter(isActive);
    if (state.filter === "resolved") return state.incidents.filter((i) => !isActive(i));
    return state.incidents;
  }

  function renderQueue() {
    const counts = {
      active: state.incidents.filter(isActive).length,
      resolved: state.incidents.filter((i) => !isActive(i)).length,
      all: state.incidents.length,
    };
    document.querySelectorAll("[data-count]").forEach((s) => { s.textContent = counts[s.dataset.count]; });
    document.querySelectorAll("#filters button").forEach((b) => b.setAttribute("aria-selected", String(b.dataset.filter === state.filter)));

    const list = $("incident-list");
    list.replaceChildren();
    const items = filtered();
    if (!items.length) {
      const msg = state.incidents.length
        ? (state.filter === "active" ? "No active incidents. Everything detected so far has been resolved." : "No incidents in this view.")
        : "No incidents yet. Load the sample incidents or upload a log file to start.";
      list.append(el("li", { class: "list-empty", text: msg }));
      return;
    }
    for (const inc of items) {
      const row = el("button", {
        class: "incident", type: "button", "aria-current": String(inc.id === state.selectedId),
        onclick: () => select(inc.id),
      },
        el("span", { class: "stripe", style: `background:${SEV_COLOR[inc.severity]}` }),
        el("span", { class: "main" },
          el("span", { class: "line1" }, el("span", { class: "key", text: inc.key }), el("span", { class: "title", text: inc.title })),
          el("span", { class: "summary", text: inc.summary, title: inc.summary }),
        ),
        el("span", { class: "side" },
          el("span", { class: `sev ${inc.severity}`, text: inc.severity }),
          el("span", { class: `state ${inc.status}`, text: inc.status.charAt(0) + inc.status.slice(1).toLowerCase() }),
          el("span", { class: "when", text: `Seen ${clock(toDate(inc.first_seen))}` }),
        ),
      );
      list.append(el("li", {}, row));
    }
  }

  // ------------------------------------------------------------------ detail panel

  function select(id) {
    state.selectedId = id;
    state.tab = "overview";
    renderQueue();
    renderTimeline();
    renderDetail();
    if (window.matchMedia("(max-width: 1100px)").matches) $("detail").scrollIntoView({ behavior: "smooth", block: "start" });
  }

  function renderDetail() {
    const host = $("detail");
    const inc = state.incidents.find((i) => i.id === state.selectedId);
    host.replaceChildren();
    if (!inc) {
      host.append(el("div", { class: "detail-empty" }, el("p", { text: "Select an incident to see its evidence, runbook and response timeline." })));
      return;
    }

    host.append(el("header", { class: "detail-head" },
      el("div", { class: "meta" },
        el("span", { class: "key", text: inc.key }),
        el("span", { class: `sev ${inc.severity}`, text: `${inc.severity} ${SEV_NAME[inc.severity]}` }),
        el("span", { class: `state ${inc.status}`, text: inc.status.charAt(0) + inc.status.slice(1).toLowerCase() }),
      ),
      el("h2", { text: inc.title }),
      el("p", { class: "summary", text: inc.summary }),
    ));

    const tabs = [["overview", "Overview"], ["evidence", `Evidence (${inc.evidence.length})`]];
    if (inc.runbook) tabs.push(["runbook", `Runbook ${inc.runbook}`]);
    host.append(el("div", { class: "tabs", role: "tablist" },
      tabs.map(([id, label]) => el("button", {
        type: "button", role: "tab", "aria-selected": String(state.tab === id), text: label,
        onclick: () => { state.tab = id; renderDetail(); },
      })),
    ));

    const panel = el("div", { class: "tabpanel", role: "tabpanel" });
    host.append(panel);
    if (state.tab === "evidence") panel.append(renderEvidence(inc));
    else if (state.tab === "runbook") loadRunbook(inc.runbook, panel);
    else panel.append(...renderOverview(inc));
  }

  function renderOverview(inc) {
    const opened = toDate(inc.opened_at), acked = toDate(inc.acknowledged_at), resolved = toDate(inc.resolved_at);
    const steps = [
      { name: "Detected by monitor", at: opened, took: null, done: true },
      { name: "Acknowledged", at: acked, took: acked ? acked - opened : null, done: Boolean(acked) },
      { name: "Resolved", at: resolved, took: resolved ? resolved - opened : null, done: Boolean(resolved) },
    ];
    const response = el("ol", { class: "response", "aria-label": "Response timeline" },
      steps.map((s) => el("li", { class: s.done ? "done" : "" },
        el("div", { class: "step", text: s.name }),
        el("div", { class: "time", text: s.at ? dateTime(s.at.toISOString()) : "Waiting" }),
        s.took !== null ? el("div", { class: "took", text: `+${duration(s.took)}` }) : null,
      )),
    );

    const facts = el("dl", { class: "facts" });
    const fact = (k, v) => facts.append(el("dt", { text: k }), el("dd", { text: v }));
    fact("Seen in logs", `${dateTime(inc.first_seen)} to ${clock(new Date(toDate(inc.last_seen).getTime() + WINDOW_MIN * 60000))}`);
    fact("Rule fired", `${inc.occurrences} time${inc.occurrences > 1 ? "s" : ""} (one per ${WINDOW_MIN}-minute window)`);
    fact("Owner", inc.assignee || "Unassigned");
    if (inc.root_cause) fact("Root cause", inc.root_cause);
    if (inc.resolution) fact("Resolution", inc.resolution);

    const actions = el("div", { class: "actions" });
    if (inc.status === "OPEN") {
      const name = el("input", { type: "text", placeholder: "Your name", "aria-label": "Your name", maxlength: 100, required: true });
      const form = el("form", { class: "row", onsubmit: async (e) => {
        e.preventDefault();
        await act(`/api/incidents/${inc.id}/acknowledge`, { assignee: name.value.trim() }, `${inc.key} acknowledged.`, form);
      } }, name, el("button", { class: "primary", type: "submit", text: "Acknowledge" }));
      actions.append(el("h3", { text: "Take ownership" }), form);
    }
    if (inc.status !== "RESOLVED") {
      const rc = el("textarea", { rows: 2, required: true, minlength: 5, maxlength: 5000, placeholder: "What caused it?" });
      const fix = el("textarea", { rows: 2, required: true, minlength: 5, maxlength: 5000, placeholder: "What did you do to fix it?" });
      const form = el("form", { onsubmit: async (e) => {
        e.preventDefault();
        await act(`/api/incidents/${inc.id}/resolve`, { root_cause: rc.value.trim(), resolution: fix.value.trim() }, `${inc.key} resolved.`, form);
      } },
        el("div", { style: "display:grid;gap:10px" },
          el("label", {}, "Root cause", rc),
          el("label", {}, "Resolution", fix),
          el("div", {}, el("button", { class: "primary", type: "submit", text: "Resolve incident" })),
        ),
      );
      actions.append(el("h3", { text: "Close it out" }), form);
    }
    return [response, facts, actions.childElementCount ? actions : el("span")];
  }

  async function act(path, body, okMessage, form) {
    const buttons = form.querySelectorAll("button");
    buttons.forEach((b) => { b.disabled = true; });
    try {
      await postJSON(path, body);
      toast(okMessage);
      await refresh();
    } catch (err) {
      toast(err.message, "error");
    } finally {
      buttons.forEach((b) => { b.disabled = false; });
    }
  }

  // Syntax-highlight one Spring Boot log line: timestamp, level, logger, key=value pairs.
  function highlightLog(line) {
    const m = line.match(/^(\S+)\s+(TRACE|DEBUG|INFO|WARN|ERROR)\s+(\[[^\]]*\])\s+(\S+)\s+-\s+(.*)$/);
    if (!m) return escape(line);
    const [, ts, lvl, thread, logger, msg] = m;
    const body = escape(msg).replace(/(\w+)=(&quot;.*?&quot;|\S+)/g, (_, k, v) => {
      const hot = /^(errorCode|status)$/.test(k) && /(ERROR|UNAVAILABLE|LOCKED|INVALID|^5\d\d$|^4(01|29)$)/.test(v);
      return `<span class="log-key">${k}</span>=<span class="${hot ? "log-hot" : ""}">${v}</span>`;
    });
    return `<span class="log-ts">${escape(ts)}</span> <span class="log-lvl ${lvl}">${lvl}</span> <span class="log-logger">${escape(thread)} ${escape(logger)}</span> ${body}`;
  }

  function renderEvidence(inc) {
    if (!inc.evidence.length) return el("p", { class: "hint", text: "No sample log lines were stored for this incident." });
    const list = el("ol", { class: "evidence", "aria-label": "Evidence log lines" });
    for (const line of inc.evidence) {
      const li = el("li");
      li.innerHTML = highlightLog(line); // highlightLog escapes all log content before adding markup
      list.append(li);
    }
    return el("div", {}, el("p", { class: "hint", style: "margin-bottom:10px", text: "The log lines that made this rule fire." }), list);
  }

  // ------------------------------------------------------------------ runbooks (small, escape-first Markdown renderer)

  function inline(text) {
    return escape(text)
      .replace(/`([^`]+)`/g, "<code>$1</code>")
      .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
      .replace(/\*([^*]+)\*/g, "<em>$1</em>")
      .replace(/\[([^\]]+)\]\(([^)\s]+)\)/g, (_, label, href) => {
        const safe = /^(https?:\/\/|#)/.test(href);
        return safe ? `<a href="${href}" target="_blank" rel="noopener">${label}</a>` : `<span>${label}</span>`;
      });
  }

  function markdown(src) {
    const lines = src.replace(/\r/g, "").split("\n");
    const out = [];
    let i = 0;
    while (i < lines.length) {
      const line = lines[i];
      if (/^```/.test(line)) {
        const code = [];
        i++;
        while (i < lines.length && !/^```/.test(lines[i])) code.push(lines[i++]);
        i++;
        out.push(`<pre><code>${escape(code.join("\n"))}</code></pre>`);
        continue;
      }
      const h = line.match(/^(#{1,4})\s+(.*)$/);
      if (h) { out.push(`<h${h[1].length}>${inline(h[2])}</h${h[1].length}>`); i++; continue; }
      if (/^\|/.test(line)) {
        const rows = [];
        while (i < lines.length && /^\|/.test(lines[i])) rows.push(lines[i++]);
        const cells = (r) => r.replace(/^\||\|$/g, "").split("|").map((c) => c.trim());
        const body = rows.filter((r) => !/^\|\s*:?-{2,}/.test(r));
        const [head, ...rest] = body;
        out.push(`<table><thead><tr>${cells(head).map((c) => `<th>${inline(c)}</th>`).join("")}</tr></thead><tbody>${
          rest.map((r) => `<tr>${cells(r).map((c) => `<td>${inline(c)}</td>`).join("")}</tr>`).join("")}</tbody></table>`);
        continue;
      }
      if (/^\s*([-*]|\d+\.)\s+/.test(line)) {
        const ordered = /^\s*\d+\./.test(line);
        const items = [];
        while (i < lines.length && /^\s*([-*]|\d+\.)\s+/.test(lines[i])) {
          let item = lines[i++].replace(/^\s*([-*]|\d+\.)\s+/, "");
          while (i < lines.length && /^\s{2,}\S/.test(lines[i]) && !/^\s*([-*]|\d+\.)\s+/.test(lines[i])) item += " " + lines[i++].trim();
          const task = item.match(/^\[( |x)\]\s+(.*)$/i);
          items.push(task
            ? `<li class="task"><input type="checkbox" ${task[1].toLowerCase() === "x" ? "checked" : ""}><span>${inline(task[2])}</span></li>`
            : `<li>${inline(item)}</li>`);
          if (i < lines.length && /^\s+```/.test(lines[i])) {
            const code = [];
            i++;
            while (i < lines.length && !/^\s*```/.test(lines[i])) code.push(lines[i++].replace(/^\s{2}/, ""));
            i++;
            items[items.length - 1] = items[items.length - 1].replace(/<\/li>$/, `<pre><code>${escape(code.join("\n"))}</code></pre></li>`);
          }
        }
        out.push(ordered ? `<ol>${items.join("")}</ol>` : `<ul>${items.join("")}</ul>`);
        continue;
      }
      if (!line.trim()) { i++; continue; }
      const para = [line];
      i++;
      while (i < lines.length && lines[i].trim() && !/^(#|```|\||\s*([-*]|\d+\.)\s)/.test(lines[i])) para.push(lines[i++]);
      out.push(`<p>${inline(para.join(" "))}</p>`);
    }
    return out.join("\n");
  }

  const runbookCache = new Map();
  async function fetchRunbook(id) {
    if (!runbookCache.has(id)) runbookCache.set(id, await api(`/api/runbooks/${encodeURIComponent(id)}`));
    return runbookCache.get(id);
  }

  async function loadRunbook(id, panel) {
    panel.append(el("p", { class: "hint", text: "Loading runbook…" }));
    try {
      const rb = await fetchRunbook(id);
      const box = el("div", { class: "markdown" });
      box.innerHTML = markdown(rb.markdown); // markdown() escapes all source text first
      panel.replaceChildren(box);
    } catch (err) {
      panel.replaceChildren(el("p", { class: "hint", text: err.message }));
    }
  }

  async function openRunbookDialog(id) {
    const dialog = $("runbook-dialog");
    try {
      const rb = await fetchRunbook(id);
      $("runbook-dialog-title").textContent = rb.title;
      $("runbook-dialog-body").innerHTML = markdown(rb.markdown);
      dialog.showModal();
    } catch (err) {
      toast(err.message, "error");
    }
  }

  // ------------------------------------------------------------------ rules + latency chart

  function renderRules() {
    const body = $("rules").querySelector("tbody");
    body.replaceChildren();
    const sourceLabel = { logs: "From logs", metrics: "From metrics", health: "From health checks" };
    const titles = Object.fromEntries(state.rules.map((r) => [r.id, r.title]));
    for (const r of state.rules) {
      body.append(el("tr", {},
        el("td", {}, el("span", { class: `sev ${r.severity}`, text: r.severity })),
        el("td", {},
          el("div", { class: "rule-title", text: r.title }),
          el("div", { class: "rule-cond", text: r.condition }),
          r.suppressed_by.length ? el("div", { class: "rule-source", text: `Muted while "${r.suppressed_by.map((id) => titles[id] || id).join('", "')}" is firing` }) : null,
        ),
        el("td", { class: "rule-source", text: sourceLabel[r.source] || r.source }),
        el("td", {}, r.runbook ? el("button", { class: "linkish", type: "button", text: r.runbook, onclick: () => openRunbookDialog(r.runbook) }) : null),
      ));
    }
  }

  let latencyChart = null;
  function renderLatency() {
    if (typeof Chart === "undefined") return;
    const threshold = 2000;
    const points = activeTrend();
    const labels = points.map((p) => clock(toDate(p.window_start)));
    const data = points.map((p) => p.p95_ms);
    const config = {
      type: "line",
      data: {
        labels,
        datasets: [
          { label: "p95 latency (ms)", data, borderColor: "#62c6f2", backgroundColor: "rgba(98,198,242,0.12)", fill: true, tension: 0.25, pointRadius: 0, borderWidth: 2, spanGaps: true },
          { label: "Alert threshold", data: labels.map(() => threshold), borderColor: "rgba(240,84,92,0.8)", borderDash: [6, 5], pointRadius: 0, borderWidth: 1.5, fill: false },
        ],
      },
      options: {
        animation: false, maintainAspectRatio: false, interaction: { mode: "index", intersect: false },
        plugins: { legend: { labels: { color: "#8fa2b7", boxWidth: 12, font: { family: "Barlow" } } } },
        scales: {
          x: { ticks: { color: "#5f7389", maxTicksLimit: 8, font: { family: "Barlow Condensed", size: 12 } }, grid: { color: "rgba(143,162,183,0.08)" } },
          y: { beginAtZero: true, ticks: { color: "#5f7389", font: { family: "Barlow Condensed", size: 12 } }, grid: { color: "rgba(143,162,183,0.08)" } },
        },
      },
    };
    if (latencyChart) {
      latencyChart.data = config.data;
      latencyChart.update();
    } else {
      latencyChart = new Chart($("latency"), config);
    }
  }

  // ------------------------------------------------------------------ data loading

  async function refresh() {
    try {
      const [incidents, metrics, trend] = await Promise.all([api("/api/incidents"), api("/api/metrics"), api("/api/metrics/trend")]);
      state.incidents = incidents;
      state.metrics = metrics;
      state.trend = trend;
      if (state.selectedId === null && incidents.length) state.selectedId = (incidents.find(isActive) || incidents[0]).id;
      renderStatus();
      renderReadouts();
      renderTimeline();
      renderQueue();
      renderDetail();
      renderLatency();
    } catch (err) {
      $("status").dataset.level = "outage";
      $("status-text").textContent = "Can't reach the monitor API";
      toast(err.message, "error");
    }
  }

  async function ingest(promise, label) {
    document.querySelectorAll("[data-action='load-sample'], [data-action='pick-file']").forEach((b) => { b.disabled = true; });
    try {
      const r = await promise;
      const opened = r.incidents_opened.length;
      toast(opened
        ? `${label}: ${r.entries.toLocaleString()} log entries analyzed, ${opened} incident${opened > 1 ? "s" : ""} opened.`
        : `${label}: ${r.entries.toLocaleString()} log entries analyzed, no new incidents.`);
      state.selectedId = null;
      await refresh();
    } catch (err) {
      toast(err.message, "error");
    } finally {
      document.querySelectorAll("[data-action='load-sample'], [data-action='pick-file']").forEach((b) => { b.disabled = false; });
    }
  }

  function uploadFile(file) {
    if (!file) return;
    const form = new FormData();
    form.append("file", file);
    ingest(api("/api/ingest/file", { method: "POST", body: form }), file.name);
  }

  // ------------------------------------------------------------------ wiring

  document.addEventListener("click", (e) => {
    const action = e.target.closest("[data-action]")?.dataset.action;
    if (action === "load-sample") ingest(api("/api/demo/sample", { method: "POST" }), "Sample day");
    if (action === "pick-file") $("file").click();
    if (action === "close-dialog") $("runbook-dialog").close();
  });
  $("file").addEventListener("change", (e) => { uploadFile(e.target.files[0]); e.target.value = ""; });
  $("refresh").addEventListener("click", refresh);
  $("filters").addEventListener("click", (e) => {
    const b = e.target.closest("button[data-filter]");
    if (!b) return;
    state.filter = b.dataset.filter;
    renderQueue();
  });

  // Drag and drop a log file onto the timeline panel
  const hero = document.querySelector(".hero");
  const veil = $("dropveil");
  hero.addEventListener("dragover", (e) => { e.preventDefault(); veil.hidden = false; });
  veil.addEventListener("dragleave", () => { veil.hidden = true; });
  hero.addEventListener("drop", (e) => { e.preventDefault(); veil.hidden = true; uploadFile(e.dataTransfer.files[0]); });

  document.addEventListener("keydown", (e) => {
    if (e.target.closest("input, textarea, dialog")) return;
    if (e.key === "r" && !e.metaKey && !e.ctrlKey) refresh();
  });

  let resizeTimer;
  window.addEventListener("resize", () => { clearTimeout(resizeTimer); resizeTimer = setTimeout(renderTimeline, 120); });

  api("/api/rules").then((r) => { state.rules = r.rules; renderRules(); }).catch(() => {});
  refresh();
  setInterval(refresh, REFRESH_MS);
})();
