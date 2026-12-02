"use strict";
const byId = id => document.getElementById(id);
const base = "/api/v1";
const fields = ["id", "customer", "amount", "currency", "interval", "start", "end", "kind", "reported_active"];
const sourceKinds = {
  customers: "Customers",
  contracts: "Contracts",
  invoices: "Invoices",
  payments: "Payments",
  refunds: "Refunds",
  credit_notes: "Credit notes",
  bank_transactions: "Bank transactions",
  payment_allocations: "Payment allocations",
  deposit_allocations: "Deposit allocations",
  financial_claims: "Financial claims",
  adjustments: "Adjustments",
  adjustment_approvals: "Adjustment approvals"
};
let current;
let currentHasPeriod = false;

function element(tag, text, parent) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (parent) parent.append(node);
  return node;
}

function formatMoney(value, currency) {
  if (value === null || value === undefined || value === "" || !Number.isFinite(Number(value))) return "Unavailable";
  return `${currency} ${new Intl.NumberFormat("en-US", {maximumFractionDigits: 2}).format(Number(value))}`;
}

function renderOverview(data) {
  const {report, options} = data;
  byId("active-workspace").textContent = data.workspace;
  byId("active-snapshot").textContent = `Snapshot #${data.id} · ${options.as_of}`;
  const comparison = byId("arr-comparison");
  comparison.replaceChildren();
  const reported = report.tests.find(test => test.code === "FIN-001")?.expected ?? options.reported;
  const reconstructed = report.arr;
  const values = [["Reported ARR", reported], ["Reconstructed ARR", reconstructed]];
  const maximum = Math.max(0, ...values.map(([, value]) => Number(value) || 0));
  for (const [label, value] of values) {
    const row = element("div", undefined, comparison);
    row.className = "comparison-row";
    const heading = element("div", undefined, row);
    element("span", label, heading);
    element("strong", formatMoney(value, report.currency), heading);
    const track = element("div", undefined, row);
    track.className = "chart-track";
    track.setAttribute("aria-hidden", "true");
    if (value != null && value !== "" && Number.isFinite(Number(value)) && maximum > 0) {
      const bar = element("div", undefined, track);
      bar.className = "chart-bar";
      bar.style.width = `${Math.max(0, Number(value) / maximum * 100)}%`;
    }
  }
  const arrCheck = report.tests.find(test => test.code === "FIN-001");
  if (arrCheck?.difference != null) {
    const discrepancy = element("p", `Difference · ${formatMoney(arrCheck.difference, report.currency)}`, comparison);
    discrepancy.className = "comparison-difference";
  }

  const checks = byId("checks-preview");
  checks.replaceChildren();
  const states = [["PASS", "Passed"], ["FAIL", "Exceptions"], ["INSUFFICIENT_EVIDENCE", "Insufficient evidence"],
    ["NOT_APPLICABLE", "Not applicable"], ["ERROR", "Errors"]];
  for (const [status, label] of states) {
    const button = element("button", undefined, checks);
    button.type = "button";
    button.className = "check-count";
    const dot = element("i", undefined, button);
    dot.className = `status-dot ${status}`;
    dot.setAttribute("aria-hidden", "true");
    element("span", label, button);
    element("strong", String(report.tests.filter(test => test.status === status).length), button);
    button.onclick = () => {
      byId("test-filter").value = status;
      filterTests();
      byId("tests").scrollIntoView();
    };
  }
}

async function api(path, payload) {
  const options = payload === undefined ? {} : {
    method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(payload)
  };
  const response = await fetch(base + path, options);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error);
  return data;
}

async function run(action) {
  byId("notice").textContent = "Working…";
  try {
    await action();
    byId("notice").textContent = "";
  } catch (error) {
    byId("notice").textContent = error.message;
  }
}

async function list() {
  const history = byId("snapshots");
  const snapshots = await api("/snapshots");
  populateResearch(snapshots);
  history.replaceChildren();
  for (const row of snapshots) {
    const button = element("button", `#${row.id} · ${row.workspace} · ${row.name}`, history);
    button.onclick = () => run(() => show(row.id));
  }
}

async function show(id) {
  const data = await api(`/snapshots/${id}`);
  current = id;
  byId("studio-library").replaceChildren();
  byId("studio-result").textContent = "";
  editingRule = undefined;
  byId("evidence-tree").replaceChildren();
  byId("identity-log").replaceChildren();
  currentHasPeriod = Boolean(data.options.period_start);
  byId("stress-result").replaceChildren();
  const {report, rows} = data;
  renderOverview(data);
  const timeline = byId("financial-timeline");
  timeline.replaceChildren();
  api(`/financial-timeline?${new URLSearchParams({workspace: data.workspace})}`).then(points => {
    if (current === id) renderTimeline(points, timeline);
  }).catch(() => {
    if (current === id) element("p", "Snapshot trend is unavailable.", timeline);
  });
  showFinancials(data);
  await loadThesis(id);
  const metrics = byId("metrics");
  metrics.replaceChildren();
  for (const [label, value] of [
    ["Reconstructed ARR", formatMoney(report.arr, report.currency)],
    ["Reconstructed MRR", formatMoney(report.mrr, report.currency)],
    ["Top customer share", report.concentration == null ? null : `${report.concentration}%`],
    ["Checks with exceptions", report.tests.filter(test => test.status === "FAIL").length]
  ]) {
    const card = element("div", undefined, metrics);
    card.className = "metric";
    element("span", label, card);
    element("strong", value ?? "Unavailable", card);
  }
  const results = byId("results");
  results.replaceChildren();
  element("p", `${data.workspace} · ${data.name}`, results);
  const lineIndex = new Map(rows.map(row => [row.line, row]));
  for (const test of report.tests) {
    const detail = element("details", undefined, results);
    detail.dataset.status = test.status;
    const heading = element("summary", undefined, detail);
    heading.className = "check-heading";
    const description = element("span", undefined, heading);
    const idLabel = element("span", test.code, description);
    idLabel.className = "check-id";
    description.append(document.createTextNode(` · ${test.title} — `));
    element("span", test.status, heading).className = `status-pill ${test.status}`;
    if (test.code === "FIN-001") {
      const trace = element("button", "Trace and review ARR check", detail);
      trace.onclick = () => run(async () => {
        await explore("test:FIN-001");
        byId("evidence").scrollIntoView();
      });
    }
    if (test.status === "FAIL" && test.evidence_refs?.length) {
      const form = element("form", undefined, detail);
      const provider = element("select", undefined, element("label", "Investigation provider", form));
      for (const value of ["fixture", "openai", "anthropic"]) element("option", value, provider);
      const evidenceIds = [...new Set(test.evidence_refs.map(ref => `${ref.source}:${ref.line}`))].slice(0, 20);
      const selections = element("fieldset", undefined, form);
      element("legend", "Approve evidence references", selections);
      for (const key of evidenceIds) {
        const label = element("label", key, selections);
        const box = element("input", undefined, label);
        box.type = "checkbox";
        box.value = key;
        box.name = "evidence";
      }
      const actions = element("div", undefined, form);
      actions.className = "wide actions";
      for (const [label, enabled] of [["Grant workspace AI consent", true], ["Revoke workspace AI consent", false]]) {
        const button = element("button", label, actions);
        button.type = "button";
        button.onclick = () => run(async () => {
          await api("/ai-consent", {snapshot: id, provider: provider.value, enabled});
          output.textContent = enabled ? "Workspace permission recorded for this provider." : "Workspace permission revoked.";
        });
      }
      const consent = element("input", undefined, element("label",
        "Authorize this request with the selected reference tokens. Financial amounts and files stay local.", form));
      consent.type = "checkbox";
      consent.required = true;
      element("button", "Generate investigation draft", actions);
      const output = element("pre", "", detail);
      form.onsubmit = event => {
        event.preventDefault();
        run(async () => {
          const result = await api("/ai-investigation", {snapshot: id, code: test.code,
            provider: provider.value, authorize: consent.checked, evidence: new FormData(form).getAll("evidence")});
          output.textContent = JSON.stringify(result, null, 2);
          consent.checked = false;
        });
      };
    }
    if (test.methodology) element("p", test.methodology, detail);
    element("p", `Expected ${test.expected ?? "—"} · Observed ${test.observed ?? "—"} · Difference ${test.difference ?? "—"}`, detail);
    const evidence = element("ul", undefined, detail);
    for (const line of test.evidence.slice(0, 100)) {
      const row = lineIndex.get(line);
      if (row) element("li", `CSV line ending ${line} · ${row.id} · ${row.customer} · ${row.currency} ${row.amount} · ${row.kind}`, evidence);
    }
    if (test.evidence.length > 100) element("p", `All ${test.evidence.length} references are in the JSON export.`, detail);
    for (const finding of (test.exceptions ?? []).slice(0, 50)) {
      const evidenceDetail = element("details", undefined, detail);
      element("summary", `${finding.status} · ${finding.reason}`, evidenceDetail);
      const investigate = element("button", "Trace and review evidence", evidenceDetail);
      investigate.onclick = () => run(async () => {
        await explore(`finding:${finding.id}`);
        byId("evidence").scrollIntoView();
      });
      if (finding.exposure !== null) element("p", `Measured amount: ${finding.exposure}`, evidenceDetail);
      for (const ref of finding.evidence) {
        element("p", `${ref.file} · line ${ref.line} · ${ref.record_id}`, evidenceDetail);
        const sourceRows = ref.source === "subscriptions" ? rows : data.sources[ref.source]?.rows;
        const record = sourceRows?.find(row => row.line === ref.line);
        if (record) element("pre", JSON.stringify(record, null, 2), evidenceDetail);
      }
    }
    if ((test.exceptions?.length ?? 0) > 50) element("p", "All exceptions are in the JSON export.", detail);
    if (test.status === "FAIL") {
      const reviews = data.reviews.filter(review => review.code === test.code);
      for (const review of reviews) element("p", `${review.decision} · ${review.note} · ${review.created}`, detail);
      const form = element("form", undefined, detail);
      const decisionLabel = element("label", "Decision", form);
      const decision = element("select", undefined, decisionLabel);
      for (const option of ["under review", "confirmed", "accepted exception", "false positive"]) {
        element("option", option, decision);
      }
      const note = element("input", undefined, element("label", "Review note", form));
      note.required = true;
      note.maxLength = 2000;
      element("button", "Save review", form);
      form.onsubmit = event => {
        event.preventDefault();
        run(async () => {
          await api("/reviews", {snapshot: id, code: test.code, decision: decision.value, note: note.value});
          await show(id);
        });
      };
    }
  }
  filterTests();
  const exports = byId("exports");
  exports.replaceChildren();
  for (const [file, label] of [["report.json", "Download JSON report"], ["findings.csv", "Download CSV findings"],
    ["report.pdf", "Download PDF"], ["report.xlsx", "Download Excel"]]) {
    element("a", label, exports).href = `${base}/snapshots/${id}/${file}`;
  }
  const changes = byId("changes");
  changes.replaceChildren();
  const revision = report.revision;
  if (revision) {
    element("p", `Compared with #${revision.previous} · Previous ARR ${revision.previous_currency} ${revision.previous_arr ?? "unavailable"}`, changes);
    element("p", `Records added ${revision.added.length} · Removed ${revision.removed.length} · Changed ${revision.changed.length}`, changes);
    element("p", `New failures ${revision.new_failures.join(", ") || "none"} · Cleared failures ${revision.cleared_failures.join(", ") || "none"}`, changes);
    if (revision.metric_changes) element("p", Object.entries(revision.metric_changes).map(
      ([name, change]) => `${name.toUpperCase()} change ${change}`).join(" · "), changes);
    if (revision.impact?.potentially_affected.length) {
      const impact = element("details", undefined, changes);
      element("summary", "Potentially affected metrics and checks", impact);
      element("p", revision.impact.potentially_affected.join(", "), impact);
      element("p", "All checks were recomputed.", impact);
    }
  }
}

function filterTests() {
  const value = byId("test-filter").value;
  byId("results").querySelectorAll("[data-status]").forEach(detail => {
    detail.hidden = Boolean(value && detail.dataset.status !== value);
  });
}

async function explore(key, offset = 0) {
  if (!current) throw new Error("Select a snapshot first.");
  const snapshot = current;
  const data = await api(`/snapshots/${snapshot}/evidence?${new URLSearchParams({node: key, offset})}`);
  if (snapshot !== current) return;
  const target = byId("evidence-tree");
  target.replaceChildren();
  element("h3", data.node.label, target);
  if (data.node.file) element("p", `${data.node.file} · line ${data.node.line}`, target);
  if (data.node.original) {
    const original = data.node.original;
    element("p", `Original: ${original.file} · ${original.worksheet ?? "CSV"} · row ${original.row}`, target);
    if (Object.keys(original.cells).length) element("pre", JSON.stringify(original.cells, null, 2), target);
  }
  if (data.node.after_cutoff) element("p", `${data.node.date} · after the reporting cutoff`, target);
  if (data.node.value != null) element("p", String(data.node.value), target);
  if (data.node.kind === "finding") {
    element("p", "Compare the cited records and request the original supporting ledger if the reference is missing or ambiguous.", target);
  }
  for (const [left, right, type, confidence] of data.edges) {
    const other = key === left ? right : left;
    const button = element("button", `${type} · ${data.nodes[other].label} · ${confidence}`, target);
    button.onclick = () => run(() => explore(other));
  }
  if (offset > 0) element("button", "Previous evidence page", target).onclick = () => run(() => explore(key, offset - 100));
  if (offset + 100 < data.total) element("button", "Next evidence page", target).onclick = () => run(() => explore(key, offset + 100));
  for (const event of data.events) element("p", `${event.actor} · ${event.action} · ${event.created} · ${event.note}`, target);
  const form = element("form", undefined, target);
  const action = element("select", undefined, element("label", "Analyst action", form));
  const actions = data.node.kind === "finding" ? ["annotate", "confirmed", "false positive", "assign"] : ["annotate"];
  if (data.candidates?.length) actions.push("approve identity mapping", "reject identity candidate");
  for (const value of actions) element("option", value, action);
  const candidate = element("select", undefined, element("label", "Identity candidate", form));
  candidate.parentElement.hidden = !data.candidates?.length;
  for (const item of data.candidates ?? []) {
    const option = element("option", `${item.name} · ${item.name_similarity} name similarity · ${item.same_email_domain ? "shared domain" : "different or unavailable domain"}`, candidate);
    option.value = item.line;
  }
  const note = element("input", undefined, element("label", "Investigation note or assignee", form));
  note.required = true;
  note.maxLength = 2000;
  element("button", "Save analyst action", form);
  form.onsubmit = event => {
    event.preventDefault();
    run(async () => {
      if (action.value === "approve identity mapping" || action.value === "reject identity candidate") {
        const result = await api("/identity-decisions", {snapshot, line: data.node.line, candidate: candidate.value,
          action: action.value === "approve identity mapping" ? "approve" : "reject", reason: note.value});
        await list();
        await show(result.id);
        await loadIdentityHistory();
      } else {
        await api("/analyst-events", {snapshot, target: key, action: action.value, note: note.value, candidate: candidate.value});
        await explore(key, offset);
      }
    });
  };
}
async function loadIdentityHistory() {
  if (!current) throw new Error("Select a snapshot first.");
  const snapshot = current;
  const data = await api(`/snapshots/${snapshot}/identities`);
  const target = byId("identity-log");
  target.replaceChildren();
  if (!data.history.length) element("p", "No identity decisions recorded.", target);
  const latestApproval = new Set();
  for (const row of data.history) {
    const entry = element("article", undefined, target);
    element("p", `${row.action} · ${row.alias} → ${row.canonical} · ${row.actor} · ${row.reason}`, entry);
    if (row.action === "approve" && data.active[row.alias] === row.canonical && !latestApproval.has(row.alias)) {
      latestApproval.add(row.alias);
      const form = element("form", undefined, entry);
      const reason = element("input", undefined, element("label", "Reversal reason", form));
      reason.required = true;
      element("button", "Reverse mapping", form);
      form.onsubmit = event => {
        event.preventDefault();
        run(async () => {
          const result = await api("/identity-decisions", {snapshot, mapping: row.id, action: "reverse", reason: reason.value});
          await list();
          await show(result.id);
          await loadIdentityHistory();
        });
      };
    }
  }
}
byId("identity-history").onclick = () => run(loadIdentityHistory);
byId("arr-evidence").onclick = () => run(() => explore("metric:arr"));

async function loadThesis(snapshot) {
  const rows = await api(`/snapshots/${snapshot}/thesis`);
  if (snapshot !== current) return;
  const history = byId("thesis-history");
  history.replaceChildren();
  for (const row of rows) {
    const disclosure = element("details", undefined, history);
    element("summary", `${row.metric.replaceAll("_", " ")} · v${row.version} · ${row.latest.status}`, disclosure);
    element("p", `Baseline ${row.baseline.value ?? "unavailable"} · ${row.operator} ${row.threshold} · Approved by ${row.actor}`, disclosure);
    for (const item of row.history) element("p", `Snapshot #${item.snapshot} · ${item.value ?? "unavailable"} · ${item.status}`, disclosure);
  }
}
byId("thesis-form").onsubmit = event => {
  event.preventDefault();
  run(async () => {
    if (!current) throw new Error("Select a baseline snapshot first.");
    await api("/thesis", {...Object.fromEntries(new FormData(event.target)), snapshot: current});
    await loadThesis(current);
  });
};
byId("test-filter").onchange = filterTests;

function showFinancials(data) {
  const {report, options} = data;
  const ledger = byId("ledger");
  ledger.replaceChildren();
  const reconciliation = report.reconciliation;
  if (reconciliation) {
    element("p", `Outstanding receivables ${reconciliation.outstanding ?? "unavailable"} · Cash collection ${reconciliation.collection_rate === null ? "unavailable" : reconciliation.collection_rate + "%"}`, ledger);
    if (reconciliation.invoiced) element("p", `Invoiced recurring ${reconciliation.invoiced.recurring} · one-time ${reconciliation.invoiced.one_time} · ${report.currency}`, ledger);
    const linked = reconciliation.crm_summary;
    if (linked) {
      element("h3", "CRM-linked billing", ledger);
      element("p", `${linked.linked_subscriptions} matched subscriptions · ${linked.linked_customers} customers · ${linked.linked_top_customer_share ?? "Unavailable"}${linked.linked_top_customer_share == null ? "" : "%"} largest linked customer share`, ledger);
    }
    const list = element("ul", undefined, ledger);
    for (const [kind, source] of Object.entries(data.sources)) {
      element("li", `${sourceKinds[kind] ?? kind.replaceAll("_", " ")} · ${source.rows.length} record(s) · ${source.name}`, list);
    }
  } else element("p", "Select a reporting-period snapshot.", ledger);
  const bridge = byId("bridge");
  bridge.replaceChildren();
  const metrics = report.revenue_intelligence;
  if (metrics) {
    element("p", `${metrics.opening_date} → ${metrics.closing_date} · MRR ${metrics.opening_mrr} → ${metrics.closing_mrr} ${report.currency}`, bridge);
    const order = ["new", "expansion", "contraction", "churned", "reactivation"];
    let running = Number(metrics.opening_mrr);
    const changes = order.map(key => {
      const delta = Number(metrics.movement[key]) * (["contraction", "churned"].includes(key) ? -1 : 1);
      const from = running;
      running += delta;
      return {key, delta, from, to: running};
    });
    const scale = Math.max(1, ...changes.flatMap(change => [change.from, change.to]));
    for (const change of changes) {
      const row = element("div", undefined, bridge);
      row.className = "trend-row";
      const header = element("div", undefined, row);
      element("strong", change.key, header);
      element("span", formatMoney(change.delta, report.currency), header);
      const track = element("div", undefined, row);
      track.className = "trend-track";
      track.setAttribute("aria-hidden", "true");
      const bar = element("div", undefined, track);
      bar.style.marginLeft = `${Math.max(0, Math.min(change.from, change.to) / scale * 100)}%`;
      bar.style.width = `${Math.abs(change.delta) / scale * 100}%`;
      if (change.delta < 0) bar.className = "trend-loss";
    }
    const percent = value => value === null ? "unavailable" : `${value}%`;
    element("p", `Customer churn ${percent(metrics.customer_churn)} · Revenue churn ${percent(metrics.revenue_churn)} · NRR ${percent(metrics.nrr)} · GRR ${percent(metrics.grr)}`, bridge);
    element("h3", "Cohort retention at cutoff", bridge);
    const heatmap = element("div", undefined, bridge);
    heatmap.className = "grid";
    for (const cohort of metrics.cohorts) {
      const cell = element("article", undefined, heatmap);
      cell.className = `metric heat-${Math.min(4, Math.floor(Number(cohort.retention) / 25))}`;
      element("span", cohort.month, cell);
      element("strong", `${cohort.retention}%`, cell);
      element("span", `${cohort.active} of ${cohort.customers} customers`, cell);
    }
  } else element("p", "Revenue movement is unavailable for this snapshot.", bridge);
  const freshness = byId("freshness");
  freshness.replaceChildren();
  element("p", `${report.freshness?.method ?? "Manual upload"} · Data through ${options.as_of} · Received ${data.created}`, freshness);
  if (options.period_start) element("p", `Reporting period ${options.period_start} to ${options.period_end} (exclusive)`, freshness);
  if (data.schedule.length) element("p", `Next scheduled retest ${data.schedule[0].due}`, freshness);
  const activity = byId("activity");
  activity.replaceChildren();
  for (const run of data.studio_runs ?? []) {
    element("p", `Studio scheduled run · ${run.evaluated_at} · ${run.outcomes.map(item => `${item.code} v${item.version} ${item.status}`).join(", ")}`, activity);
  }
  for (const alert of report.alerts ?? []) element("p", `${alert.code} · ${alert.event}`, activity);
  for (const run of data.scheduled_runs) element("p",
    `${run.ran_at} · Snapshot #${run.snapshot ?? "—"} · ${run.data_changed ? "Different snapshot" : "No newer upload"} · ${run.status.replaceAll("_", " ")}`, activity);
}

const upload = byId("upload");
for (const [kind, title] of Object.entries(sourceKinds)) {
  const label = element("label", title, byId("source-inputs"));
  const input = element("input", undefined, label);
  input.type = "file";
  input.accept = ".csv,text/csv";
  input.name = `source_${kind}`;
  const result = element("span", "", label);
  const attach = element("button", "Attach to selected snapshot", label.parentElement);
  attach.type = "button";
  attach.hidden = true;
  input.onchange = () => run(async () => {
    result.textContent = "";
    attach.hidden = true;
    const file = input.files[0];
    if (!file) return;
    if (file.size > 4_000_000) throw new Error("CSV must be 4 MB or smaller.");
    const preview = await api("/source-preview", {kind, name: file.name, csv: await file.text()});
    result.textContent = `${preview.row_count} rows validated`;
    attach.hidden = false;
  });
  attach.onclick = () => run(async () => {
    if (!currentHasPeriod) throw new Error("Select the latest reporting-period snapshot first.");
    const file = input.files[0];
    if (!file) throw new Error("Select a CSV first.");
    const response = await api("/financial-sources", {snapshot: current, kind, name: file.name,
                                                     csv: await file.text()});
    await list();
    await show(response.id);
  });
}
upload.elements.file.onchange = () => run(async () => {
  const file = upload.elements.file.files[0];
  byId("headers").textContent = file ? (await file.slice(0, 4096).text()).split(/\r?\n/)[0] : "Select a CSV to preview its header.";
});
for (const field of fields) {
  const input = element("input", undefined, element("label", field, byId("mapping")));
  input.name = `map_${field}`;
  input.placeholder = field;
}
async function ingest(payload) {
  const result = await api("/snapshots", payload);
  await list();
  await show(result.id);
}
upload.onsubmit = event => {
  event.preventDefault();
  run(async () => {
    const payload = Object.fromEntries(new FormData(upload));
    const file = payload.file;
    if (file.size > 4_000_000) throw new Error("CSV must be 4 MB or smaller.");
    const mapping = {};
    for (const field of fields) {
      const value = payload[`map_${field}`].trim();
      if (value) mapping[field] = value;
      delete payload[`map_${field}`];
    }
    const sources = {};
    for (const kind of Object.keys(sourceKinds)) {
      const source = payload[`source_${kind}`];
      if (source.size) sources[kind] = {name: source.name, csv: await source.text()};
      delete payload[`source_${kind}`];
    }
    delete payload.file;
    if (!payload.period_start && !payload.period_end && !Object.keys(sources).length) {
      delete payload.period_start;
      delete payload.period_end;
    }
    await ingest({...payload, sources, mapping, name: file.name, csv: await file.text()});
  });
};
byId("scheduler").onsubmit = event => {
  event.preventDefault();
  run(async () => {
    if (!current) throw new Error("Select a snapshot first.");
    await api("/schedule", {snapshot: current, minutes: new FormData(event.target).get("minutes")});
    await show(current);
  });
};
for (const [button, variant] of [["baseline", "baseline"], ["revision", "revision"],
  ["investigation", "investigation"], ["corrected", "corrected"]]) {
  byId(button).onclick = () => run(async () => {
    const result = await api("/synthetic", {variant});
    await list();
    await show(result.id);
  });
}
byId("stress").onsubmit = event => {
  event.preventDefault();
  run(async () => {
    if (!current) throw new Error("Select a snapshot first.");
    const model = await api("/scenarios", {...Object.fromEntries(new FormData(event.target)), snapshot: current});
    byId("stress-result").textContent = `Baseline ${model.currency} ${model.baseline} · Stressed valuation ${model.currency} ${model.stressed} · Break-even ARR loss ${model.break_even_churn ?? "unavailable"}${model.break_even_churn === null ? "" : "%"} · ${model.below_threshold ? "Below floor" : "At or above floor"}`;
  });
};
const guided = byId("guided-source");
const approved = {};
for (const [kind, label] of Object.entries(sourceKinds)) {
  element("option", label, guided.elements.kind).value = kind;
}

async function guidedDocument() {
  const file = guided.elements.file.files[0];
  if (!file || file.size > 12_000_000) throw new Error("Choose a file up to 12 MB.");
  const content = await new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onerror = () => reject(new Error("Could not read source file."));
    reader.onload = () => resolve(reader.result.split(",")[1]);
    reader.readAsDataURL(file);
  });
  return {name: file.name, content};
}

let inspected;
function showHeaders() {
  const sheet = guided.elements.worksheet.value || "CSV";
  byId("guided-headers").textContent = inspected?.headers[sheet]?.join(" · ") ?? "";
}
guided.elements.worksheet.onchange = showHeaders;
guided.elements.file.onchange = () => {
  inspected = null;
  guided.elements.worksheet.replaceChildren();
  showHeaders();
  byId("guided-preview").replaceChildren();
};
byId("inspect-import").onclick = () => run(async () => {
  inspected = await api("/import-inspect", {document: await guidedDocument()});
  guided.elements.worksheet.replaceChildren();
  for (const name of inspected.worksheets) element("option", name ?? "CSV", guided.elements.worksheet).value = name ?? "";
  showHeaders();
});

guided.onsubmit = event => {
  event.preventDefault();
  run(async () => {
    const kind = guided.elements.kind.value;
    const document = {...await guidedDocument(),
      worksheet: guided.elements.worksheet.value || null,
      mapping: JSON.parse(guided.elements.mapping.value || "{}"),
      date_format: guided.elements.date_format.value,
      number_format: guided.elements.number_format.value,
      negative_magnitudes: guided.elements.negative_magnitudes.checked};
    const preview = await api("/import-preview", {kind, document});
    const target = byId("guided-preview");
    target.replaceChildren();
    element("p", `${kind} · ${preview.rows} validated rows · ${preview.duplicate_ids} duplicate IDs retained`, target);
    element("pre", JSON.stringify(preview.sample, null, 2), target);
    const button = element("button", "Approve this preview", target);
    button.onclick = () => {
      approved[kind] = {document, digest: preview.digest};
      byId("approved-sources").textContent = `Approved sources: ${Object.keys(approved).join(", ")}`;
      button.disabled = true;
    };
  });
};
byId("save-template").onclick = () => run(async () => {
  const mapping = JSON.parse(guided.elements.mapping.value || "{}");
  localStorage.setItem(`jenny.mapping.${guided.elements.kind.value}`, JSON.stringify(mapping));
  byId("guided-headers").textContent = "Column mapping saved in this browser.";
});
byId("load-template").onclick = () => run(async () => {
  const template = localStorage.getItem(`jenny.mapping.${guided.elements.kind.value}`);
  if (!template) throw new Error("No saved mapping for this source type.");
  guided.elements.mapping.value = template;
  showHeaders();
});
byId("guided-commit").onsubmit = event => {
  event.preventDefault();
  run(async () => {
    if (!approved.subscriptions) throw new Error("Approve a subscriptions source before importing.");
    const documents = Object.fromEntries(Object.entries(approved).map(([kind, row]) => [kind, row.document]));
    const approvals = Object.fromEntries(Object.entries(approved).map(([kind, row]) => [kind, row.digest]));
    const result = await api("/guided-import", {...Object.fromEntries(new FormData(event.target)), documents, approvals});
    await list();
    await show(result.id);
    for (const kind of Object.keys(approved)) delete approved[kind];
    byId("approved-sources").textContent = `Snapshot #${result.id} created from approved sources.`;
    byId("guided-preview").replaceChildren();
  });
};
const stripeForm = byId("stripe-form");
function renderStripe(state) {
  const target = byId("stripe-state");
  target.replaceChildren();
  element("p", `${state.mode === "fixture" ? "Synthetic fixture · " : ""}Sync status: ${state.status}`, target);
  if (state.last_complete) element("p", `Last complete sync: ${state.last_complete}`, target);
  if (state.status === "partial" || state.status === "failed" || state.status === "stale") {
    element("p", "The previous snapshot may be out of date. It remains available for review.", target);
  }
  for (const row of state.runs) element("p", `${row.finished} · ${row.status} · ${row.detail}`, target);
  if (state.snapshot) {
    const view = element("button", `Open complete snapshot #${state.snapshot}`, target);
    view.onclick = () => run(() => show(state.snapshot));
  }
}

function renderTimeline(points, target) {
  target.replaceChildren();
  if (!points.length) return;
  element("h3", "Financial history", target);
  const currencies = new Set(points.map(point => point.currency));
  const maxArr = currencies.size === 1 ? Math.max(0, ...points.map(point => Number(point.arr) || 0)) : 0;
  const maxMrr = currencies.size === 1 ? Math.max(0, ...points.map(point => Number(point.mrr) || 0)) : 0;
  for (const point of points) {
    const row = element("div", undefined, target);
    row.className = "trend-row";
    const heading = element("div", undefined, row);
    element("strong", `#${point.snapshot} · ${point.as_of}`, heading);
    element("span", `ARR ${formatMoney(point.arr, point.currency)} · MRR ${formatMoney(point.mrr, point.currency)}`, heading);
    element("span", `${point.failed} failed / ${point.checks} tests`, heading);
    for (const [series, value, max] of [["arr", point.arr, maxArr], ["mrr", point.mrr, maxMrr],
      ["findings", point.failed, point.checks]]) {
      if (!max || value == null) continue;
      const track = element("div", undefined, row);
      track.className = `trend-track series-${series}`;
      track.setAttribute("aria-hidden", "true");
      element("div", undefined, track).style.width = `${Number(value) / max * 100}%`;
    }
  }
}

const crmForm = byId("crm-form");
function crmWorkspace() {
  const fixture = crmForm.elements.mode.value === "fixture";
  crmForm.elements.profile.disabled = !fixture;
  crmForm.elements.workspace.readOnly = fixture;
  if (fixture) crmForm.elements.workspace.value = `CRM fixture ${crmForm.elements.profile.value}`;
  byId("crm-event").disabled = !fixture;
}
crmForm.elements.mode.onchange = crmWorkspace;
crmForm.elements.profile.onchange = crmWorkspace;
document.querySelectorAll("button[data-provider]").forEach(button => {
  button.onclick = () => {
    crmForm.elements.provider.value = button.dataset.provider;
    crmForm.elements.mode.focus();
  };
});
async function crmAction(action) {
  const fields = Object.fromEntries(new FormData(crmForm));
  fields.minutes = Number(fields.minutes);
  const state = action ? await api(`/crm/${action}`, fields) : await api(`/crm?${new URLSearchParams({workspace: fields.workspace})}`);
  const target = byId("crm-state");
  target.replaceChildren();
  element("p", `${state.provider ?? fields.provider} · ${state.mode === "fixture" ? "Synthetic API fixture · " : ""}${state.state}`, target);
  if (state.checkpoint) element("p", `Last complete synchronization ${state.checkpoint} · ${state.records} records`, target);
  if (state.minutes) element("p", `Next scheduled poll ${state.next_due}`, target);
  for (const run of state.runs) element("p", `${run.completed} · ${run.status} · ${run.message}`, target);
  if (state.snapshot) {
    const open = element("button", `Open CRM financial snapshot #${state.snapshot}`, target);
    open.onclick = () => run(() => show(state.snapshot));
  }
  await list();
}
crmForm.onsubmit = event => { event.preventDefault(); run(() => crmAction("configure")); };
for (const action of ["sync", "event", "disconnect"]) byId(`crm-${action}`).onclick = () => run(() => crmAction(action));
byId("crm-status").onclick = () => run(() => crmAction());
crmWorkspace();
async function stripeAction(action) {
  const fields = Object.fromEntries(new FormData(stripeForm));
  const state = action ? await api(`/stripe/${action}`, fields) :
    await api(`/stripe?${new URLSearchParams({workspace: fields.workspace})}`);
  renderStripe(state);
  await list();
}
stripeForm.onsubmit = event => {
  event.preventDefault();
  run(() => stripeAction("configure"));
};
byId("stripe-sync").onclick = () => run(() => stripeAction("sync"));
byId("stripe-event").onclick = () => run(() => stripeAction("fixture-event"));
byId("stripe-status").onclick = () => run(() => stripeAction());
byId("stripe-disconnect").onclick = () => run(() => stripeAction("disconnect"));
const studioForm = byId("studio-form");
let editingRule;
async function studioCall(action, data = {}) {
  if (!current) throw new Error("Select a snapshot first.");
  return api("/studio", {snapshot: current, action, ...data});
}
function studioDefinition() {
  const {library, ...definition} = Object.fromEntries(new FormData(studioForm));
  definition.max_age_days = Number(definition.max_age_days);
  definition.review_required = studioForm.elements.review_required.checked;
  return {library, definition};
}
function fillRule(definition) {
  for (const field of studioForm.elements) {
    if (!field.name || field.name === "library") continue;
    if (field.type === "checkbox") field.checked = Boolean(definition[field.name]);
    else field.value = definition[field.name] ?? "";
  }
}
async function loadRules() {
  if (!current) throw new Error("Select a snapshot first.");
  const rows = await api(`/studio?${new URLSearchParams({snapshot: current})}`);
  const target = byId("studio-library");
  target.replaceChildren();
  if (!rows.length) element("p", "No rules in this workspace yet.", target);
  for (const row of rows) {
    const entry = element("article", undefined, target);
    element("p", `${row.library} · ${row.definition.name} · v${row.version} · ${row.approved_by ? "Approved" : "Draft"}${row.enabled && row.assigned_version === row.version ? " · Assigned" : ""}`, entry);
    const controls = element("div", undefined, entry);
    controls.className = "actions";
    for (const [label, action] of row.approved_by ?
      [["Assign version", "enable"], ["Disable rule", "disable"], ["Copy as draft", "copy"], ["Edit as new version", "edit"]] :
      [["Approve version", "approve"], ["Edit as new version", "edit"]]) {
      const button = element("button", label, controls);
      button.onclick = () => run(async () => {
        if (action === "copy" || action === "edit") {
          fillRule(row.definition);
          studioForm.elements.library.value = row.library;
          editingRule = action === "edit" ? row.id : undefined;
          byId("studio-result").textContent = editingRule ? "Save to create a new version of this rule." : "Save to create a separate draft.";
        } else {
          await studioCall(action, {rule: row.id, version: row.version});
          await loadRules();
        }
      });
    }
  }
}
studioForm.onsubmit = event => {
  event.preventDefault();
  run(async () => {
    await studioCall(editingRule ? "revise" : "create", {...studioDefinition(), rule: editingRule});
    editingRule = undefined;
    await loadRules();
  });
};
byId("studio-preview").onclick = () => run(async () => {
  const data = await studioCall("preview", studioDefinition());
  byId("studio-result").textContent = data.outcomes.map(item => `Snapshot #${item.snapshot} · ${item.status}`).join(" | ");
});
byId("studio-refresh").onclick = () => run(loadRules);
byId("studio-compile").onsubmit = event => {
  event.preventDefault();
  run(async () => {
    const payload = Object.fromEntries(new FormData(event.target));
    const result = await studioCall("compile", payload);
    editingRule = undefined;
    fillRule(result.definition);
    byId("studio-result").textContent = "Draft interpretation loaded. Review the fields before saving.";
  });
};
byId("overview-demo").onclick = () => byId("investigation").click();
const navigationLinks = [...document.querySelectorAll(".sidebar nav a")];
function syncNavigation() {
  const target = location.hash || "#overview";
  navigationLinks.forEach(link => {
    if (link.hash === target) link.setAttribute("aria-current", "location");
    else link.removeAttribute("aria-current");
  });
}
window.addEventListener("hashchange", syncNavigation);
syncNavigation();
run(list);

let researchRequest;
let researchSnapshots = [];
const researchWorkspace = byId("research-workspace");
const researchSnapshot = byId("research-snapshot");

function selectResearchSnapshots(preferred) {
  researchSnapshot.replaceChildren();
  for (const row of researchSnapshots.filter(row => row.workspace === researchWorkspace.value)) {
    const option = element("option", `#${row.id} · ${row.name}`, researchSnapshot);
    option.value = row.id;
  }
  if (Array.from(researchSnapshot.options).some(option => option.value === preferred)) {
    researchSnapshot.value = preferred;
  }
  byId("research-submit").disabled = !researchSnapshot.value || Boolean(researchRequest);
}
function populateResearch(snapshots) {
  const workspace = researchWorkspace.value;
  const snapshot = researchSnapshot.value;
  researchSnapshots = snapshots;
  researchWorkspace.replaceChildren();
  const names = [...new Set(snapshots.map(row => row.workspace))];
  for (const name of names) element("option", name, researchWorkspace);
  if (names.includes(workspace)) researchWorkspace.value = workspace;
  else if (names.includes("Synthetic Postman")) researchWorkspace.value = "Synthetic Postman";
  selectResearchSnapshots(snapshot);
}
researchWorkspace.onchange = () => selectResearchSnapshots();
const suggestions = [
  "Is the reported ARR accurate?", "Which customers create concentration risk?",
  "Are contract values consistent with billing?", "Has revenue quality deteriorated?"
];
for (const question of suggestions) {
  const button = element("button", question, byId("research-suggestions"));
  button.type = "button";
  element("span", "↗", button).setAttribute("aria-hidden", "true");
  button.onclick = () => {
    const input = byId("research-question");
    input.value = question;
    input.focus();
  };
}

function researchChart(claim, target) {
  if (claim.code !== "FIN-001" || claim.observed == null || claim.expected == null) return;
  const maximum = Math.max(Number(claim.expected), Number(claim.observed));
  if (!(maximum > 0)) return;
  for (const [label, value] of [["Reported ARR", claim.expected], ["Reconstructed ARR", claim.observed]]) {
    const caption = element("div", undefined, target);
    caption.className = "research-chart-caption";
    element("span", label, caption);
    element("strong", formatMoney(value, claim.unit), caption);
    const track = element("div", undefined, target);
    track.className = "chart-track";
    const bar = element("div", undefined, track);
    bar.className = "chart-bar";
    bar.style.width = `${Math.max(0, Number(value) / maximum * 100)}%`;
  }
}

function renderResearch(data, question) {
  const target = byId("research-result");
  target.replaceChildren();
  target.className = "research-publication";
  element("h3", question, target);
  element("p", `${data.status.replaceAll("_", " ")} · ${data.mode} · Snapshot #${data.snapshot} · Cutoff ${data.cutoff}`, target).className = "research-meta";
  if (data.period_start) element("p", `Period ${data.period_start} through ${data.period_end} (exclusive)`, target);
  if (data.workspace.startsWith("Synthetic ")) element("p", "Fictional financial data for demonstration.", target);
  if (data.top_customers.length) element("p", `Highest recurring-revenue share · ${data.top_customers.join(", ")}`, target);
  if (data.reconstructed_mrr != null) element("p", `Reconstructed MRR · ${formatMoney(data.reconstructed_mrr, data.currency)} · ARR divided by 12`, target);
  for (const [index, claim] of data.claims.entries()) {
    const card = element("article", undefined, target);
    card.className = "research-finding";
    const heading = element("header", undefined, card);
    heading.className = "research-finding-heading";
    element("span", String(index + 1).padStart(2, "0"), heading).className = "research-index";
    element("h4", claim.title, heading);
    element("span", claim.code, heading).className = "research-meta";
    element("strong", claim.status.replaceAll("_", " "), card).className = `research-verdict ${claim.status}`;
    if (claim.observed != null) element("p", `Expected ${claim.expected ?? "unavailable"} · Observed ${claim.observed} ${claim.unit ?? ""}` +
      (claim.difference == null ? "" : ` · Difference ${claim.difference} ${claim.unit ?? ""}`), card).className = "research-figures";
    researchChart(claim, card);
    const methodology = claim.methodology ? element("p", claim.methodology, card) : null;
    if (claim.citations.length) {
      const sources = element("details", undefined, card);
      sources.className = "research-sources";
      sources.id = `research-sources-${index + 1}`;
      const summary = element("summary", `${claim.citation_count} verified references · ${claim.citations.length} shown`, sources);
      if (methodology) {
        const citation = element("a", `[${index + 1}]`, methodology);
        citation.className = "research-citation";
        citation.href = `#${sources.id}`;
        citation.setAttribute("aria-label", `Show evidence for ${claim.code}`);
        citation.onclick = event => {
          event.preventDefault();
          sources.open = true;
          summary.focus();
        };
      }
      for (const source of claim.citations) {
        const origin = source.original;
        const label = origin ? `${origin.file} · ${origin.worksheet ?? "CSV"} row ${origin.row}` :
          source.file ? `${source.file} · row ${source.line} · ${source.label}` : source.label;
        const button = element("button", label, sources);
        button.className = "secondary";
        button.onclick = () => run(async () => {
          if (current !== data.snapshot) await show(data.snapshot);
          await explore(source.key);
          location.hash = "evidence";
        });
      }
    }
  }
  if (data.unresolved.length || data.alternatives.length) {
    const limitations = element("section", undefined, target);
    limitations.classList.add("research-limitations");
    element("h4", "Open questions and alternative explanations", limitations);
    for (const item of data.unresolved) element("p", item, limitations);
    if (data.alternatives.length) {
      element("p", "Source availability only. These alternatives still require analyst review.", limitations);
      const available = Object.assign({}, ...data.alternatives);
      for (const [title, kinds] of Object.entries(data.alternative_questions)) {
        const coverage = kinds.map(kind => `${kind}: ${available[kind]?.count ?? "not checked"}`).join(", ");
        element("p", `${title} · ${coverage}`, limitations);
      }
    }
  }
  if (data.comparison) element("p", `Prior snapshot #${data.comparison.snapshot} · ${data.comparison.cutoff}`, target);
  if (data.model_review?.length) element("p", `Model suggested analyst review of ${data.model_review.join(", ")}.`, target);
  const trace = element("details", undefined, target);
  element("summary", `Execution timeline · ${data.events.length} tool calls · ${data.elapsed_ms} ms`, trace);
  element("p", `Research plan: ${data.topics.join(", ") || "no supported topic"} · ${data.retries} follow-up rounds`, trace);
  const steps = element("ol", undefined, trace);
  for (const event of data.events) element("li", `${event.tool.replaceAll("_", " ")} · ${event.status} · +${event.elapsed_ms} ms`, steps);
  const report = element("a", "Download snapshot verification PDF", target);
  report.className = "research-report-link";
  report.href = `${base}/snapshots/${data.snapshot}/report.pdf`;
}
byId("research-cancel").onclick = () => researchRequest?.abort();
byId("research-form").onsubmit = async event => {
  event.preventDefault();
  if (researchRequest) return;
  const controller = new AbortController();
  researchRequest = controller;
  const state = byId("research-state");
  const question = byId("research-question").value;
  const snapshot = Number(researchSnapshot.value);
  byId("research-submit").disabled = true;
  byId("research-cancel").hidden = false;
  byId("research-result").replaceChildren();
  state.textContent = "Research running. The execution timeline will appear when the server responds.";
  try {
    const response = await fetch(base + "/research", {
      method: "POST", headers: {"Content-Type": "application/json"},
      signal: controller.signal, body: JSON.stringify({snapshot, question, authorize_model: byId("research-model").checked})
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error);
    renderResearch(result, question);
    state.textContent = result.partial ? "Partial investigation returned." : "Investigation complete.";
  } catch (error) {
    state.textContent = error.name === "AbortError" ? "Stopped waiting. Server work may finish within its budget." : error.message;
  } finally {
    researchRequest = null;
    byId("research-submit").disabled = !researchSnapshot.value;
    byId("research-cancel").hidden = true;
  }
};
