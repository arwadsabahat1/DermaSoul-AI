"use strict";

const byId = (id) => document.getElementById(id);
const token = document.querySelector('meta[name="dashboard-token"]').content;
const labels = {
  idle: "Ready to run", running: "Checks in progress", stopping: "Stopping · allowing cleanup",
  passed: "Selected checks passed", failed: "Needs attention", incomplete: "Completed with gaps",
  stopped: "Stopped", pending: "Waiting", not_run: "Not run",
  passed_with_skips: "Passed with skips", blocked: "Blocked", timed_out: "Timed out",
};
let busy = false;
let sending = false;
let renderingKey = "";
let clockState = null;
let catalog = null;
let catalogError = "";

function selectedEntry() {
  return catalog?.items.find(item => item.id === byId("test-target").value);
}

function describeSelection() {
  const selected = selectedEntry();
  byId("selected-location").textContent = selected
    ? selected.name + (selected.path ? ` — ${selected.path}:${selected.line}` : " — runs only this check")
    : "No matching test. Change the category, run level or search.";
  controls();
}

function filterTests() {
  const previous = byId("test-target").value;
  const search = byId("test-search").value.toLowerCase().trim();
  const items = (catalog?.items || []).filter(item => item.group === byId("test-group").value
    && item.kind === byId("test-kind").value
    && (item.name + " " + item.path).toLowerCase().includes(search));
  byId("test-target").replaceChildren(...items.map(item => {
    const option = el("option", "", item.name + (item.kind === "case" ? ` (${item.path.split("/").pop()})` : ""));
    option.value = item.id;
    return option;
  }));
  if (items.some(item => item.id === previous)) byId("test-target").value = previous;
  else if (items.length) byId("test-target").value = items[0].id;
  byId("selection-count").textContent = `${items.length} matching ${items.length === 1 ? "selection" : "selections"}`;
  describeSelection();
}

function describePlan() {
  const profile = byId("profile").value;
  byId("test-picker").hidden = profile !== "selected";
  byId("run").firstChild.textContent = profile === "selected" ? "Run selected check " : "Run tests ";
  byId("plan-description").textContent = profile === "quick"
    ? "A short check of the dashboard safeguards and lightweight frontend regressions. It does not cover the full app."
    : profile === "selected"
      ? catalogError || "Runs only the selected suite, file or case. Browser selections include a frontend production-build prerequisite. A selected passing check is not a full-suite pass."
      : "Includes backend, browser, research regression, dependency and a synthetic 10-user load check. Full runs can take several minutes; advisory scans need internet.";
  controls();
}

async function loadCatalog() {
  try {
    const response = await fetch("/api/catalog", { cache: "no-store" });
    if (!response.ok) throw new Error("Test catalog could not load. Restart the dashboard and reload this page.");
    catalog = await response.json();
    byId("test-group").replaceChildren(...catalog.groups.map(group => {
      const option = el("option", "", group.name); option.value = group.id; return option;
    }));
    byId("test-group").value = "backend";
    byId("catalog-note").textContent = catalog.note;
    filterTests();
  } catch (error) { catalogError = error.message; }
  describePlan();
}

function showError(message) {
  byId("connection").textContent = message;
  byId("connection").hidden = !message;
}

async function mutate(path, body) {
  const response = await fetch(path, {
    method: "POST", cache: "no-store", credentials: "same-origin",
    headers: { "Content-Type": "application/json", "X-DermaSoul-Test-Token": token },
    body: JSON.stringify(body),
  });
  const payload = await response.json();
  if (!response.ok) throw new Error(payload.error || (response.status === 409 ? "A test run is already active." : "The request could not complete."));
  return payload;
}

function el(tag, className, content) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (content !== undefined) element.textContent = content;
  return element;
}

function controls() {
  byId("run").disabled = busy || sending || (byId("profile").value === "selected" && !selectedEntry());
  byId("profile").disabled = busy || sending;
  byId("stop").disabled = !busy || sending || clockState?.stop_requested;
  byId("stop").textContent = clockState?.stop_requested && busy ? "Stopping…" : "Stop tests";
  for (const id of ["test-group", "test-kind", "test-search", "test-target"]) byId(id).disabled = busy || sending;
}

function tick() {
  if (!clockState?.started_at) { byId("elapsed").textContent = "—"; return; }
  const end = clockState.finished_at ? new Date(clockState.finished_at).getTime() : Date.now();
  const seconds = Math.max(0, Math.floor((end - new Date(clockState.started_at).getTime()) / 1000));
  byId("elapsed").textContent = Math.floor(seconds / 60) + "m " + String(seconds % 60).padStart(2, "0") + "s";
}

function render(state) {
  clockState = state;
  busy = ["running", "stopping"].includes(state.status);
  controls(); tick();
  byId("result-label").textContent = state.profile === "quick" ? "Quick check result" : state.profile === "full" ? "Full suite result" : state.profile === "selected" ? "Selected check result" : "Overall result";
  byId("overall").textContent = labels[state.status] || state.status;
  byId("overall").dataset.status = state.status;
  byId("memory").textContent = state.free_ram_mb == null ? "Unavailable" : (state.free_ram_mb / 1024).toFixed(1) + " GB";
  byId("run-id").textContent = state.run_id || "No run selected";
  const finished = state.stages.filter((stage) => !["pending", "running", "not_run", "stopped"].includes(stage.status)).length;
  byId("count").textContent = finished + " / " + state.stages.length;
  byId("progress").max = Math.max(1, state.stages.length);
  byId("progress").value = finished;
  const key = JSON.stringify(state.stages);
  if (key !== renderingKey) {
    renderingKey = key;
    if (state.stages.length) {
      const fragment = document.createDocumentFragment();
      state.stages.forEach((stage, index) => {
        const item = el("article", "stage");
        item.dataset.status = stage.status;
        item.append(el("span", "stage-number", String(index + 1).padStart(2, "0")));
        const copy = el("div", "stage-copy");
        copy.append(el("h3", "", stage.name), el("p", "", stage.description));
        if (stage.summary) {
          const summary = stage.summary;
          copy.append(el("p", "test-count", `${summary.tests} tests · ${summary.failures} failures · ${summary.errors} errors · ${summary.skipped} skipped`));
          if (summary.stopped) copy.append(el("p", "test-count", `Stopped${summary.not_run == null ? "" : ` · ${summary.not_run} tests not run`}`));
        }
        if (stage.seconds != null) copy.append(el("span", "duration", stage.seconds + " seconds"));
        item.append(copy, el("span", "stage-status", labels[stage.status] || stage.status));
        fragment.append(item);
      });
      byId("stages").replaceChildren(fragment);
    }
  }
  const output = byId("logs");
  const atBottom = output.scrollHeight - output.scrollTop - output.clientHeight < 50;
  const text = state.logs.length ? state.logs.join("\n") : "No tests have started.";
  if (output.textContent !== text) {
    output.textContent = text;
    if (atBottom) output.scrollTop = output.scrollHeight;
  }
  if (!byId("exclusions").children.length) {
    byId("exclusions").replaceChildren(...state.exclusions.map((text) => el("li", "", text)));
  }
}

async function refresh() {
  try {
    const response = await fetch("/api/state", { cache: "no-store" });
    if (!response.ok) throw new Error("Dashboard is unavailable.");
    render(await response.json());
    showError("");
  } catch (error) {
    showError("Connection lost. The run may still be active; reconnect before starting another run.");
  } finally {
    window.setTimeout(refresh, 2000);
  }
}

byId("run").addEventListener("click", async () => {
  if (busy || sending) return;
  sending = true; controls();
  try {
    const profile = byId("profile").value;
    await mutate("/api/run", profile === "selected" ? { profile, selection: byId("test-target").value } : { profile });
    const response = await fetch("/api/state", { cache: "no-store" });
    render(await response.json()); showError("");
  } catch (error) { showError(error.message); }
  finally { sending = false; controls(); }
});
byId("stop").addEventListener("click", async () => {
  sending = true; controls();
  try {
    await mutate("/api/stop", {});
    const response = await fetch("/api/state", { cache: "no-store" });
    render(await response.json()); showError("");
  }
  catch (error) { showError(error.message); }
  finally { sending = false; controls(); }
});
byId("profile").addEventListener("change", describePlan);
for (const id of ["test-group", "test-kind"]) byId(id).addEventListener("change", filterTests);
byId("test-search").addEventListener("input", filterTests);
byId("test-target").addEventListener("change", describeSelection);
window.setInterval(tick, 1000);
loadCatalog();
refresh();
