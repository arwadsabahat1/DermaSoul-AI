"use strict";
(() => {
  const data = JSON.parse(document.getElementById("catalog").textContent);
  const byId = id => document.getElementById(id);
  const features = data.modules.flatMap(module => module.features.map(feature => ({ ...feature, module })));
  const state = { module: "all", audience: "all", query: "", selected: null };
  let noticeTimer;
  const el = (tag, className, text) => {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  };
  const notify = message => {
    clearTimeout(noticeTimer);
    byId("notice").textContent = message;
    noticeTimer = setTimeout(() => { byId("notice").textContent = ""; }, 4000);
  };
  const matches = feature => {
    if (state.audience !== "all" && state.audience !== feature.module.audience) return false;
    const text = [feature.title, feature.explanation, feature.note, feature.module.title,
      ...feature.tags, ...feature.refs.flatMap(ref => [ref.path, ref.symbol || "", ref.why])].join(" ").toLowerCase();
    return state.query.toLowerCase().trim().split(/\s+/).filter(Boolean).every(term => text.includes(term));
  };
  async function copyLocation(ref, item) {
    const location = `${ref.absolute}:${ref.line}`;
    try {
      if (!navigator.clipboard?.writeText) throw new Error("Clipboard unavailable");
      await navigator.clipboard.writeText(location);
      notify("File path and line number copied. No editor was opened.");
    } catch {
      let field = item.querySelector(".path-box");
      if (!field) {
        field = el("input", "path-box");
        field.readOnly = true;
        field.setAttribute("aria-label", "File location to copy");
        item.append(field);
      }
      field.value = location;
      field.focus();
      field.select();
      notify("Path selected. Press Ctrl+C to copy it.");
    }
  }
  function renderDetail(feature, focus = false) {
    const panel = byId("detail");
    panel.replaceChildren();
    if (!feature) {
      panel.append(el("h2", "", "Choose a feature"), el("p", "empty", "Select a feature to see its source locations. Try a different search if nothing matches."));
      panel.firstElementChild.id = "detail-title";
      return;
    }
    const category = el("p", "eyebrow", feature.module.title);
    const heading = el("h2", "", feature.title);
    heading.id = "detail-title";
    heading.tabIndex = -1;
    panel.append(category, heading, el("p", "detail-description", feature.explanation));
    const chips = el("div", "chips");
    for (const label of [feature.module.audience, "Implemented in source", `${feature.refs.length} code locations`]) chips.append(el("span", "chip", label));
    panel.append(chips);
    if (feature.note) panel.append(el("p", "note", feature.note));
    const traceHeading = el("div", "trace-heading");
    traceHeading.append(el("h3", "", "Follow the implementation"), el("span", "", "Paths + verified line numbers"));
    panel.append(traceHeading);
    const list = el("ol", "trace-list");
    feature.refs.forEach((ref, index) => {
      const item = el("li", "trace-item");
      const top = el("div", "trace-top");
      top.append(el("span", "step-number", String(index + 1).padStart(2, "0")), el("span", "layer", ref.layer));
      item.append(top, el("code", "location", `${ref.path}:${ref.line}`), el("p", "trace-why", ref.why));
      if (ref.symbol) item.append(el("p", "symbol", `Anchor: ${ref.symbol}`));
      const copy = el("button", "copy-button", "Copy location");
      copy.type = "button";
      copy.setAttribute("aria-label", `Copy ${ref.path}, line ${ref.line}`);
      copy.addEventListener("click", () => copyLocation(ref, item));
      item.append(copy);
      const details = el("details");
      details.append(el("summary", "", "Show source excerpt"));
      const source = el("pre", "source");
      const code = el("code");
      ref.snippet.forEach(line => {
        const row = el("span", `source-line${line.number === ref.line ? " anchor-line" : ""}`);
        const number = el("span", "line-number", String(line.number));
        number.setAttribute("aria-hidden", "true");
        row.append(number, document.createTextNode(line.text + "\n"));
        code.append(row);
      });
      source.append(code);
      details.append(source);
      item.append(details);
      list.append(item);
    });
    panel.append(list, el("p", "muted", "The order above is a reading guide through the implementation, not a claim that every file executes in that order. Source excerpts are a build-time snapshot."));
    if (focus) {
      heading.focus({ preventScroll: true });
      if (matchMedia("(max-width: 850px)").matches) panel.scrollIntoView({ block: "start", behavior: "auto" });
    }
  }
  function selectFeature(feature, focus = false) {
    state.selected = feature?.id || null;
    document.querySelectorAll(".feature-button").forEach(button => button.setAttribute("aria-pressed", String(button.dataset.featureId === state.selected)));
    renderDetail(feature, focus);
    if (focus) byId("detail").parentElement.scrollTop = 0;
    if (feature) {
      try { history.replaceState(null, "", `#${feature.id}`); } catch { /* file URL history may be restricted */ }
    }
  }
  function render() {
    const nav = byId("modules");
    nav.replaceChildren();
    const choices = [{ id: "all", title: "All modules" }, ...data.modules];
    for (const choice of choices) {
      const count = features.filter(feature => (choice.id === "all" || feature.module.id === choice.id) && matches(feature)).length;
      const button = el("button", "module-button");
      button.type = "button";
      button.setAttribute("aria-current", String(choice.id === state.module));
      button.setAttribute("aria-label", `${choice.title}, ${count} matching features`);
      button.append(el("span", "", choice.title), el("span", "module-count", String(count)));
      button.addEventListener("click", () => { state.module = choice.id; render(); });
      nav.append(button);
    }
    const module = data.modules.find(item => item.id === state.module);
    byId("module-title").textContent = module?.title || "All modules";
    byId("module-description").textContent = module?.description || "Browse the full implementation map, or narrow it by module, audience or a file name.";
    const visible = features.filter(feature => (state.module === "all" || state.module === feature.module.id) && matches(feature));
    byId("result-count").textContent = `${visible.length} ${visible.length === 1 ? "feature" : "features"} shown`;
    const list = byId("features");
    list.replaceChildren();
    for (const feature of visible) {
      const button = el("button", "feature-button");
      button.type = "button";
      button.dataset.featureId = feature.id;
      button.setAttribute("aria-controls", "detail");
      button.append(el("span", "feature-category", feature.module.title), el("span", "feature-name", feature.title));
      const meta = el("span", "feature-meta");
      meta.append(el("span", "", feature.module.audience), el("span", "", `${feature.refs.length} locations →`));
      button.append(meta);
      button.addEventListener("click", () => selectFeature(feature, true));
      list.append(button);
    }
    if (!visible.length) list.append(el("p", "empty", "No matching features. Clear your search, change the audience or choose another module."));
    selectFeature(visible.find(feature => feature.id === state.selected) || visible[0]);
  }
  for (const [key, label] of [["modules", "modules"], ["features", "features"], ["files", "source files"]]) {
    const stat = el("div", "stat");
    stat.append(el("strong", "", String(data.counts[key])), el("span", "", label));
    byId("stats").append(stat);
  }
  byId("build-info").textContent = `Workspace: ${data.root} · Snapshot: ${new Date(data.builtAt).toLocaleString()}`;
  byId("search").addEventListener("input", event => { state.query = event.target.value; render(); });
  byId("audience").addEventListener("change", event => { state.audience = event.target.value; render(); });
  byId("reset").addEventListener("click", () => {
    state.module = "all"; state.audience = "all"; state.query = "";
    byId("search").value = ""; byId("audience").value = "all"; render();
    byId("modules").parentElement.scrollTop = 0;
    byId("features").scrollTop = 0;
  });
  document.addEventListener("keydown", event => {
    if (event.key === "/" && !event.ctrlKey && !event.metaKey && !["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement.tagName)) {
      event.preventDefault(); byId("search").focus();
    }
    if (event.key === "Escape" && document.activeElement === byId("search")) {
      byId("search").value = ""; state.query = ""; render();
    }
  });
  try { state.selected = decodeURIComponent(location.hash.slice(1)); } catch { state.selected = null; }
  render();
})();
