"use strict";

const NS = "http://www.w3.org/2000/svg";
const WIDTH = 820;
const HEIGHT = 480;
const TYPES = {
  Agent: ["#b5f07a", 11, "Agent"],
  Human: ["#f3be82", 11, "Human"],
  Commit: ["#84bde9", 8, "Commit"],
  File: ["#dedec3", 8, "File"],
  Task: ["#d0b6f3", 11, "Task"],
  Test: ["#81e5d0", 9, "Test"],
  TestRun: ["#7bdbad", 9, "Test run"],
  Result: ["#8daba0", 6, "Test result"],
};
const DESCRIPTIONS = {
  unverified: "Files whose latest change has agent attribution and lacks passing coverage.",
  "blast-radius": "Co-changed files and the tasks, authors, and tests linked to them.",
  "who-to-ask": "People and agents ranked by touches and passing runs across the last 20 commits.",
  handoff: "Files to inspect, recent commits, and unresolved failures for the next agent.",
  trust: "Agent-attributed commits with passing coverage across every touched file, or a recorded revert.",
};

const byId = (id) => document.getElementById(id);
const graph = byId("graph");
const viewport = byId("viewport");
let data, nodes, edges, question, selected;
let highlighted = new Set();
let answerEdges = new Set();
let scopeValues = {};
let view = {x: 0, y: 0, scale: 1};
let selectionTrigger;

function html(tag, value, className) {
  const element = document.createElement(tag);
  if (value !== undefined) element.textContent = value;
  if (className) element.className = className;
  return element;
}

function svg(tag, attributes = {}) {
  const element = document.createElementNS(NS, tag);
  for (const [key, value] of Object.entries(attributes)) element.setAttribute(key, value);
  return element;
}

function fullLabel(node) {
  const props = node.props;
  return props.subject || props.path || props.name || (node.kind + " " + props.status);
}

function shortLabel(node) {
  if (node.kind === "Commit") return node.key.slice(0, 7);
  if (node.kind === "Result") return node.props.status;
  const name = fullLabel(node).split(/\/|::/).pop();
  return name.length > 23 ? name.slice(0, 21) + "…" : name;
}

function layout() {
  const items = [...nodes.values()];
  items.forEach((node, index) => {
    const angle = index * 2.399963;
    const radius = 205 * Math.sqrt((index + 1) / items.length);
    node.x = WIDTH / 2 + Math.cos(angle) * radius;
    node.y = HEIGHT / 2 + Math.sin(angle) * radius;
    node.dx = 0;
    node.dy = 0;
  });
  if (items.length > 350) return;
  for (let tick = 0; tick < 360; tick++) {
    for (let left = 0; left < items.length; left++) {
      for (let right = left + 1; right < items.length; right++) {
        const a = items[left];
        const b = items[right];
        const x = a.x - b.x;
        const y = a.y - b.y;
        const repulsion = 610 / Math.max(100, x * x + y * y);
        a.dx += x * repulsion; a.dy += y * repulsion;
        b.dx -= x * repulsion; b.dy -= y * repulsion;
      }
    }
    for (const edge of edges) {
      const x = edge.to.x - edge.from.x;
      const y = edge.to.y - edge.from.y;
      const length = Math.max(1, Math.hypot(x, y));
      const spring = (length - 96) * 0.15 / length;
      edge.from.dx += x * spring; edge.from.dy += y * spring;
      edge.to.dx -= x * spring; edge.to.dy -= y * spring;
    }
    const cooling = 0.26 * (1 - tick / 380);
    for (const node of items) {
      node.dx += (WIDTH / 2 - node.x) * 0.11;
      node.dy += (HEIGHT / 2 - node.y) * 0.25;
      node.x = Math.max(34, Math.min(WIDTH - 65, node.x + node.dx * cooling));
      node.y = Math.max(26, Math.min(HEIGHT - 26, node.y + node.dy * cooling));
      node.dx *= 0.46;
      node.dy *= 0.46;
    }
  }
}

function draw() {
  const lines = svg("g", {"aria-hidden": true});
  const paths = svg("g", {"aria-hidden": true});
  const points = svg("g");
  for (const edge of edges) {
    const dx = edge.to.x - edge.from.x;
    const dy = edge.to.y - edge.from.y;
    const length = Math.hypot(dx, dy) || 1;
    const start = edge.from.radius + 1;
    const end = edge.to.radius + 3;
    edge.element = svg("line", {
      class: "link",
      x1: edge.from.x + dx * start / length, y1: edge.from.y + dy * start / length,
      x2: edge.to.x - dx * end / length, y2: edge.to.y - dy * end / length,
    });
    const title = svg("title");
    title.textContent = fullLabel(edge.from) + " → " + edge.kind + " → " + fullLabel(edge.to);
    edge.element.append(title);
    lines.append(edge.element);
    edge.lineLayer = lines;
    edge.pathLayer = paths;
  }
  for (const node of nodes.values()) {
    const point = svg("g", {
      class: "node", transform: "translate(" + node.x + " " + node.y + ")",
      tabindex: 0, role: "button",
      "aria-label": node.kind === "Result" ? fullLabel(node) : TYPES[node.kind][2] + " " + fullLabel(node),
    });
    const title = svg("title");
    title.textContent = fullLabel(node);
    const text = svg("text", {x: node.radius + 4, y: 4});
    text.textContent = shortLabel(node);
    point.append(
      title, svg("circle", {class: "hit", r: Math.max(node.radius, 11) + 3}),
      svg("circle", {class: "core", r: node.radius, fill: node.color}), text,
    );
    point.addEventListener("click", () => inspect(node.id, true, point));
    point.addEventListener("keydown", (event) => {
      if (event.key !== "Enter" && event.key !== " ") return;
      event.preventDefault();
      inspect(node.id, true, point);
    });
    node.element = point;
    points.append(point);
  }
  viewport.replaceChildren(lines, paths, points);
}

function focusGraph() {
  const adjacent = new Set();
  for (const edge of edges) {
    const attached = selected === edge.source || selected === edge.target;
    if (attached) {
      adjacent.add(edge.source);
      adjacent.add(edge.target);
    }
    const traced = answerEdges.has(edge);
    const relevant = attached || traced;
    edge.element.classList.toggle("focus", traced);
    edge.element.classList.toggle("attached", attached);
    edge.element.classList.toggle("muted", !relevant && (selected || highlighted.size > 0));
    const layer = relevant ? edge.pathLayer : edge.lineLayer;
    if (edge.element.parentNode !== layer) layer.append(edge.element);
    if (relevant) edge.element.setAttribute("marker-end", attached ? "url(#selected-arrow)" : "url(#arrow)");
    else edge.element.removeAttribute("marker-end");
  }
  for (const node of nodes.values()) {
    const relevant = node.id === selected || adjacent.has(node.id) || highlighted.has(node.id);
    const showLabel = node.id === selected || adjacent.has(node.id) ||
      (relevant && node.kind !== "Result") || ["Agent", "Human", "Task"].includes(node.kind);
    node.element.classList.toggle("selected", node.id === selected);
    node.element.classList.toggle("muted", !relevant && (selected || highlighted.size > 0));
    node.element.classList.toggle("quiet", !showLabel);
    node.element.setAttribute("aria-pressed", node.id === selected);
  }
}

function entry(title, detail, nodeId) {
  const clickable = nodes.has(nodeId);
  const element = html(clickable ? "button" : "div", undefined, "entry");
  if (clickable) {
    element.type = "button";
    element.addEventListener("click", () => {
      const inInspector = byId("node-detail").contains(element);
      inspect(nodeId, false, inInspector ? selectionTrigger : element);
      if (inInspector) byId("node-detail").focus();
      revealNode(nodes.get(nodeId));
    });
  }
  element.append(html("strong", title));
  if (detail) element.append(html("small", detail));
  return element;
}

function inspect(id, updateScope, trigger) {
  const node = nodes.get(id);
  selected = node?.id || null;
  const card = byId("inspection");
  card.hidden = !node;
  byId("workspace").classList.toggle("inspecting", !!node);
  selectionTrigger = node ? trigger : null;
  if (node) {
    const scope = node.kind.toLowerCase();
    if (updateScope && question.scope === scope && Object.hasOwn(question.examples, node.key)) {
      scopeValues[scope] = node.key;
      renderAnswer();
    } else if (updateScope && (scope === "file" || scope === "task")) {
      scopeValues[scope] = node.key;
    }
    const detail = byId("node-detail");
    detail.replaceChildren(html("p", node.kind + " · " + fullLabel(node)));
    if (node.kind === "Commit") {
      detail.append(html("p", node.key));
      detail.append(html("p", new Date(node.props.time * 1000).toISOString().slice(0, 10)));
    } else if (node.kind === "TestRun" || node.kind === "Result") {
      detail.append(html("p", [node.props.status, node.props.message].filter(Boolean).join(" · ")));
    }
    const list = html("ul");
    for (const edge of edges) {
      if (edge.source !== id && edge.target !== id) continue;
      const outgoing = edge.source === id;
      const neighbor = outgoing ? edge.to : edge.from;
      const facts = [edge.props.method, edge.props.roles?.join(", ")].filter(Boolean).join(" · ");
      const item = html("li");
      item.append(entry(fullLabel(neighbor), (outgoing ? "→ " : "← ") + edge.kind + (facts ? " · " + facts : ""), neighbor.id));
      list.append(item);
    }
    detail.append(list);
  }
  focusGraph();
}

function percent(value) {
  return Math.round(value * 100) + "%";
}

function countLabel(count, singular, plural = singular + "s") {
  return count + " " + (count === 1 ? singular : plural);
}

function trace(kind, matches) {
  const traced = edges.filter((edge) => edge.kind === kind && matches(edge));
  for (const edge of traced) {
    answerEdges.add(edge);
    highlighted.add(edge.source);
    highlighted.add(edge.target);
  }
  return traced;
}

function traceAnswer(rows, key) {
  const file = "File:" + key;
  switch (question.id) {
    case "unverified":
      for (const row of rows) {
        const commit = "Commit:" + row.commit;
        trace("TOUCHES", (edge) => edge.source === commit && edge.target === "File:" + row.file);
        trace("AUTHORED", (edge) => edge.target === commit && edge.from.kind === "Agent" &&
          row.agents.includes(edge.from.props.name));
      }
      break;
    case "blast-radius": {
      // The query permits only TOUCHES before the final hop.
      const distances = new Map(rows.map((row) => [row.kind + ":" + row.key, row.hops]));
      distances.set(file, 0);
      for (const kind of ["TOUCHES", "PART_OF", "AUTHORED", "COVERS"]) {
        const advances = (from, to) => distances.has(from.id) &&
          (from.id === file || ["File", "Commit"].includes(from.kind)) &&
          distances.get(to.id) === distances.get(from.id) + 1;
        trace(kind, (edge) => advances(edge.from, edge.to) || advances(edge.to, edge.from));
      }
      break;
    }
    case "who-to-ask":
      for (const row of rows) {
        const person = row.kind + ":" + row.key;
        const commits = new Set(row.change_commits.map((sha) => "Commit:" + sha));
        const runs = new Set(row.runs.map((id) => "TestRun:" + id));
        trace("AUTHORED", (edge) => edge.source === person && commits.has(edge.target));
        trace("TOUCHES", (edge) => commits.has(edge.source) && edge.target === file);
        trace("RUN_BY", (edge) => runs.has(edge.source) && edge.target === person);
        trace("VERIFIED", (edge) => runs.has(edge.source));
        for (const result of trace("RECORDED", (edge) => runs.has(edge.source) &&
            edge.to.props.status === "passed" && edges.some((coverage) =>
              coverage.kind === "COVERS" && coverage.source === edge.target && coverage.target === file))) {
          trace("COVERS", (edge) => edge.source === result.target && edge.target === file);
        }
      }
      break;
    case "handoff": {
      const task = "Task:" + key;
      const files = new Set(rows.files.map((path) => "File:" + path));
      const commits = new Set(rows.commits.map((commit) => "Commit:" + commit.sha));
      const owner = rows.last_agent;
      if (owner) {
        trace("AUTHORED", (edge) => edge.source === "Agent:" + owner.key && edge.target === "Commit:" + owner.commit);
        commits.add("Commit:" + owner.commit);
      }
      trace("PART_OF", (edge) => edge.target === task && commits.has(edge.source));
      trace("TOUCHES", (edge) => commits.has(edge.source) && files.has(edge.target));
      for (const failure of rows.failing_tests) {
        const test = "Test:" + failure.key;
        const snapshots = trace("VERIFIED", (edge) => edge.from.props.name === failure.report &&
          edge.target === "Commit:" + failure.commit);
        const runs = new Set(snapshots.map((edge) => edge.source));
        for (const result of trace("RECORDED", (edge) => runs.has(edge.source) &&
            edge.to.props.status === "failed" && edges.some((caseLink) =>
              caseLink.kind === "OF_TEST" && caseLink.source === edge.target && caseLink.target === test))) {
          trace("OF_TEST", (edge) => edge.source === result.target && edge.target === test);
          trace("COVERS", (edge) => edge.source === result.target && files.has(edge.target));
        }
      }
      break;
    }
    case "trust": {
      const agents = new Set(rows.map((row) => "Agent:" + row.key));
      const authored = trace("AUTHORED", (edge) => agents.has(edge.source) && edge.to.props.active);
      const commits = new Set(authored.map((edge) => edge.target));
      trace("REVERTS", (edge) => commits.has(edge.target) && edge.from.props.active);
      break;
    }
  }
}

function renderAnswer() {
  byId("answer-title").textContent = question.title;
  byId("answer-description").textContent = DESCRIPTIONS[question.id];
  byId("scope-label").hidden = !question.scope;
  const select = byId("scope");
  let key = "";
  if (question.scope) {
    byId("scope-title").textContent = question.scope === "file" ? "File" : "Task";
    const keys = Object.keys(question.examples);
    const preferred = scopeValues[question.scope] || data.defaults[question.scope];
    key = keys.includes(preferred) ? preferred : keys[0];
    select.replaceChildren(...keys.map((option) => new Option(option, option)));
    if (key) select.value = key;
    select.disabled = keys.length === 0;
  }
  const example = Object.hasOwn(question.examples, key) ? question.examples[key] : undefined;
  const rows = example?.answer;
  byId("cypher").textContent = example
    ? example.statement + "\n\nParameters\n" + JSON.stringify(example.parameters, null, 2) : "";
  byId("statement").hidden = !example;
  const answer = byId("answer");
  answer.replaceChildren();
  answer.scrollTop = 0;
  highlighted = new Set();
  answerEdges = new Set();
  const add = (kind, key) => highlighted.add(kind + ":" + key);
  if (question.scope && key) add(question.scope === "file" ? "File" : "Task", key);
  if (!example || !rows || (Array.isArray(rows) && rows.length === 0)) {
    answer.append(html("p", example ? "No matching evidence." : "No answer was exported for this selection.", "empty"));
  } else if (question.id === "handoff") {
    const owner = rows.last_agent;
    if (owner) {
      add("Agent", owner.key);
      answer.append(entry(owner.name, "Last agent on " + rows.task + (owner.model ? " · " + owner.model : ""), "Agent:" + owner.key));
    }
    answer.append(html("h3", "Unresolved test failures", "group-title"));
    if (!rows.failing_tests.length) answer.append(html("p", "No unresolved test failures recorded.", "empty"));
    for (const failure of rows.failing_tests) {
      add("Test", failure.key);
      answer.append(entry(failure.test, failure.message || failure.report, "Test:" + failure.key));
    }
    answer.append(html("h3", "Related files", "group-title"));
    for (const file of rows.files) {
      add("File", file);
      answer.append(entry(file, "", "File:" + file));
    }
    answer.append(html("h3", "Recent commits", "group-title"));
    for (const commit of rows.commits) {
      add("Commit", commit.sha);
      answer.append(entry(commit.subject, commit.sha.slice(0, 8), "Commit:" + commit.sha));
    }
  } else {
    for (const row of rows) {
      if (question.id === "unverified") {
        add("File", row.file);
        add("Commit", row.commit);
        answer.append(entry(row.file, row.agents.join(", ") + " · " + row.subject, "File:" + row.file));
      } else if (question.id === "trust") {
        add("Agent", row.key);
        answer.append(entry(row.agent, percent(row.verified_share) + " verified · " + percent(row.reverted_share) +
          " reverted · " + countLabel(row.commits, "commit"), "Agent:" + row.key));
      } else if (question.id === "who-to-ask") {
        add(row.kind, row.key);
        answer.append(entry(row.name, row.kind + " · " + countLabel(row.touches, "touch", "touches") + " · " +
          countLabel(row.verifications, "passing run") + " · score " + row.score, row.kind + ":" + row.key));
      } else {
        add(row.kind, row.key);
        answer.append(entry(row.name, row.kind + " · " + countLabel(row.hops, "hop"), row.kind + ":" + row.key));
      }
    }
  }
  if (rows) traceAnswer(rows, key);
  byId("path-status").hidden = !answerEdges.size;
  focusGraph();
}

function render(exportData) {
  if (exportData.version !== 1 || !Array.isArray(exportData.nodes) || !Array.isArray(exportData.edges) ||
      !Array.isArray(exportData.questions) || !exportData.questions.length) {
    throw new Error("Expected an Agent Trail graph export, version 1.");
  }
  data = exportData;
  selected = null;
  scopeValues = {};
  nodes = new Map(data.nodes.map((node) => {
    [node.color, node.radius] = TYPES[node.kind];
    if (node.kind === "TestRun" && node.props.status === "failed") node.color = "#ff9a92";
    return [node.id, node];
  }));
  edges = data.edges.map((edge) => ({...edge, from: nodes.get(edge.source), to: nodes.get(edge.target)}));
  layout();
  draw();
  const counts = new Map();
  for (const node of nodes.values()) counts.set(node.kind, (counts.get(node.kind) || 0) + 1);
  const legendItem = (color, name, count) => {
    const label = html("li");
    const dot = html("span", undefined, "dot");
    dot.style.background = color;
    label.append(dot, document.createTextNode(name), html("strong", count));
    return label;
  };
  const legend = Object.entries(TYPES).map(([kind, [color, , name]]) =>
    legendItem(color, name, counts.get(kind) || 0));
  const failed = [...nodes.values()].filter((node) => node.kind === "TestRun" && node.props.status === "failed").length;
  if (failed) legend.push(legendItem("#ff9a92", "Failed run", failed));
  byId("legend").replaceChildren(...legend);
  byId("counts").textContent = nodes.size + " nodes · " + edges.length + " relationships";
  byId("dataset").textContent = data.demo ? "Checkout demo" : "Repository export";
  byId("dataset").hidden = false;
  const buttons = data.questions.map((item) => {
    const button = html("button", item.title);
    button.type = "button";
    button.addEventListener("click", () => {
      question = item;
      for (const other of buttons) other.setAttribute("aria-pressed", other === button);
      clearSelection();
      renderAnswer();
    });
    return button;
  });
  byId("questions").replaceChildren(...buttons);
  buttons[0].click();
  byId("inspection").hidden = true;
  byId("workspace").hidden = false;
  byId("load-status").hidden = true;
  byId("load-file").hidden = true;
}

function revealNode(node, center = false) {
  const x = node.x * view.scale + view.x;
  const y = node.y * view.scale + view.y;
  if (center || x < 32 || x > WIDTH - 100) view.x += WIDTH / 2 - x;
  if (center || y < 32 || y > HEIGHT - 32) view.y += HEIGHT / 2 - y;
  applyView();
}

const search = byId("node-search");
const searchResults = byId("search-results");
const searchStatus = byId("search-status");

function searchMatches() {
  const term = search.value.trim().toLowerCase();
  if (!term) return [];
  return [...nodes.values()]
    .filter((node) => ["File", "Agent"].includes(node.kind) && fullLabel(node).toLowerCase().includes(term))
    .sort((a, b) => Number(fullLabel(b).toLowerCase() === term) - Number(fullLabel(a).toLowerCase() === term));
}

function chooseSearchResult(node) {
  search.value = fullLabel(node);
  searchResults.hidden = true;
  searchStatus.textContent = "Focused " + fullLabel(node) + ".";
  inspect(node.id, false, search);
  revealNode(node, true);
  search.focus();
}

search.addEventListener("input", () => {
  const matches = searchMatches();
  searchResults.hidden = !search.value.trim();
  searchStatus.textContent = searchResults.hidden ? "" : countLabel(matches.length, "match", "matches") + ".";
  searchResults.replaceChildren(...matches.slice(0, 8).map((node) => {
    const button = html("button", fullLabel(node) + " · " + node.kind);
    button.type = "button";
    button.addEventListener("click", () => chooseSearchResult(node));
    return button;
  }));
  if (!matches.length) searchResults.append(html("p", "No matching files or agents."));
});
byId("search-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const [match] = searchMatches();
  if (match) chooseSearchResult(match);
  else searchStatus.textContent = "Enter a matching file path or agent name.";
});
byId("search-form").addEventListener("keydown", (event) => {
  if (event.key !== "Escape" || searchResults.hidden) return;
  event.preventDefault();
  searchResults.hidden = true;
  search.focus();
});
byId("search-form").addEventListener("focusout", (event) => {
  if (!event.currentTarget.contains(event.relatedTarget)) searchResults.hidden = true;
});

function applyView() {
  viewport.setAttribute("transform", "translate(" + view.x + " " + view.y + ") scale(" + view.scale + ")");
}

function zoom(factor) {
  const scale = Math.min(4, Math.max(0.6, view.scale * factor));
  view.x = WIDTH / 2 - (WIDTH / 2 - view.x) * scale / view.scale;
  view.y = HEIGHT / 2 - (HEIGHT / 2 - view.y) * scale / view.scale;
  view.scale = scale;
  applyView();
}

let drag;
graph.addEventListener("pointerdown", (event) => {
  if (event.target.closest(".node") || event.button !== 0) return;
  drag = {pointer: event.pointerId, x: event.clientX, y: event.clientY};
  graph.setPointerCapture(event.pointerId);
});
graph.addEventListener("pointermove", (event) => {
  if (drag?.pointer !== event.pointerId) return;
  const scale = graph.getScreenCTM().a;
  view.x += (event.clientX - drag.x) / scale;
  view.y += (event.clientY - drag.y) / scale;
  drag.x = event.clientX;
  drag.y = event.clientY;
  applyView();
});
graph.addEventListener("lostpointercapture", () => { drag = null; });
graph.addEventListener("focusin", (event) => {
  const node = [...nodes.values()].find((item) => item.element === event.target);
  if (node) revealNode(node);
});
graph.addEventListener("keydown", (event) => {
  const offsets = {ArrowUp: [0, 40], ArrowDown: [0, -40], ArrowLeft: [40, 0], ArrowRight: [-40, 0]};
  if (!Object.hasOwn(offsets, event.key)) return;
  event.preventDefault();
  const [x, y] = offsets[event.key];
  view.x += x;
  view.y += y;
  applyView();
});
function clearSelection() {
  view = {x: 0, y: 0, scale: 1};
  applyView();
  inspect(null, false);
}
byId("zoom-out").addEventListener("click", () => zoom(0.8));
byId("zoom-in").addEventListener("click", () => zoom(1.25));
byId("reset").addEventListener("click", clearSelection);
byId("clear").addEventListener("click", () => {
  const trigger = selectionTrigger;
  clearSelection();
  (trigger?.isConnected ? trigger : search).focus();
});
byId("scope").addEventListener("change", (event) => {
  scopeValues[question.scope] = event.target.value;
  clearSelection();
  renderAnswer();
  byId("scope").focus();
});
byId("file-input").addEventListener("change", async (event) => {
  if (!event.target.files.length) return;
  try {
    render(JSON.parse(await event.target.files[0].text()));
  } catch (error) {
    byId("load-status").textContent = error.message;
  }
});
fetch("graph.json")
  .then((response) => {
    if (!response.ok) throw new Error("Could not load graph.json.");
    return response.json();
  })
  .then(render)
  .catch(() => {
    byId("load-status").textContent = "The browser could not load the graph automatically.";
    byId("load-file").hidden = false;
  });
