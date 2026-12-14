"use strict";

// The labeling tool's page: one component's items, the text to label, and a form built from the
// component's label fields, each with its rule from the annotation guide.

const WITHOUT_DIRECTION = new Set(["corporate_control", "reporting_integrity", "idiosyncratic"]);
const SUPPLY_DEFAULTS = {
  flow: "unknown",
  supplier_dependency: "mentioned",
  customer_dependency: "mentioned",
  specificity: "unknown",
};
const SELECTABLE = new Set(["quote", "counterparty", "label"]);

const state = { component: null, form: null, item: null, payload: null, started: 0, root: null };
let radioGroups = 0;

const $ = (id) => document.getElementById(id);

function element(tag, attributes = {}, ...children) {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, value);
  node.append(...children.filter((child) => child !== null && child !== undefined));
  return node;
}

async function api(path, options = {}) {
  const response = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = body.detail;
    throw new Error(Array.isArray(detail) ? detail.join("\n") : detail || response.statusText);
  }
  return body;
}

function message(text, kind = "") {
  $("messages").replaceChildren(text ? element("p", { class: kind }, text) : "");
}

function humanize(name) {
  const words = name.replaceAll("_", " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

function singular(name) {
  const words = humanize(name).toLowerCase();
  if (words.endsWith("ies")) return words.slice(0, -3) + "y";
  return words.endsWith("s") ? words.slice(0, -1) : words;
}

// --- Components and items ---------------------------------------------------------------------

async function loadComponents() {
  const data = await api("/api/components");
  $("general").textContent = data.general;
  const buttons = data.components.map((component) => {
    const button = element(
      "button",
      { type: "button", title: `${component.remaining} to label, ${component.blind} blind` },
      `${component.title} ${component.labeled}/${component.items}`,
    );
    if (component.component === state.component) button.classList.add("active");
    button.onclick = () => {
      location.hash = component.component;
    };
    return button;
  });
  $("components").replaceChildren(...buttons);
}

async function openComponent(component) {
  state.component = component;
  state.form = await api(`/api/components/${component}/form`);
  $("introduction").textContent = state.form.introduction;
  await loadItems();
  await loadComponents();
  await nextUnlabeled();
}

async function loadItems() {
  const items = await api(`/api/components/${state.component}/items`);
  const options = items.map((item, index) =>
    element("option", { value: item.item }, optionText(item, index)),
  );
  $("item-select").replaceChildren(...options);
}

function optionText(item, index) {
  const flags = (item.labeled ? "\u2713 " : "") + (item.blind ? "blind " : "");
  const split = item.split === "development" ? "dev" : "test";
  return `${index + 1}. ${flags}${split} \u00b7 ${item.item}`;
}

async function nextUnlabeled() {
  const next = await api(`/api/components/${state.component}/next`);
  if (next.item) {
    await openItem(next.item);
  } else {
    $("content").replaceChildren(element("p", { class: "empty" }, "Every item is labeled."));
    $("label-form").replaceChildren();
  }
}

async function openItem(item) {
  const payload = await api(`/api/items/${state.component}/${encodeURIComponent(item)}`);
  state.item = item;
  state.payload = payload;
  state.started = Date.now();
  $("item-select").value = item;
  renderContent(payload);
  renderBadges(payload);
  const value = payload.label ?? payload.proposal ?? {};
  state.root = renderFields(state.form.fields, value);
  applyRules(state.root);
  $("label-form").replaceChildren(...state.root.elements);
  renderCandidates(payload.candidates ?? []);
  highlightQuotes(value);
  message("");
  $("content").scrollTop = 0;
  const focus = $("content").querySelector(".panel.focus");
  if (focus) focus.scrollIntoView({ block: "center" });
}

// --- Content ----------------------------------------------------------------------------------

function renderPanel(panel) {
  const box = element("div", { class: panel.focus ? "panel focus" : "panel" });
  box.append(element("h2", {}, panel.title));
  let table = null;
  for (const block of panel.blocks) {
    if (block.table) {
      if (!table) {
        table = element("table");
        box.append(table);
      }
      const cells = block.text.split(" | ").map((cell) => element("td", {}, cell));
      table.append(element("tr", {}, ...cells));
    } else {
      table = null;
      box.append(element("p", {}, block.text));
    }
  }
  return box;
}

function renderContent(payload) {
  const content = $("content");
  content.replaceChildren(element("h1", {}, payload.content.heading));
  for (const panel of payload.content.panels) content.append(renderPanel(panel));
  if (!payload.earlier) return;
  const holder = element("div");
  const list = element("ul");
  for (const earlier of payload.earlier) {
    const items = earlier.items.length ? ` (items ${earlier.items.join(", ")})` : "";
    const description = earlier.description ? ` \u00b7 ${earlier.description}` : "";
    const link = element(
      "a",
      {},
      `${earlier.accepted_at.slice(0, 10)} ${earlier.form}${items}${description}`,
    );
    link.onclick = () => openEarlier(earlier.accession, holder);
    list.append(element("li", {}, link));
  }
  const title = payload.earlier.length
    ? "The Source's earlier disclosures in the 400 days before, latest first"
    : "The Source has no earlier disclosures in the 400 days before";
  content.append(element("section", { class: "earlier" }, element("h2", {}, title), list, holder));
}

async function openEarlier(accession, holder) {
  holder.replaceChildren(element("p", { class: "empty" }, "Loading\u2026"));
  try {
    const content = await api(`/api/filings/${accession}`);
    const panels = content.panels.map((panel) => renderPanel({ ...panel, focus: false }));
    holder.replaceChildren(element("h2", {}, content.heading), ...panels);
  } catch (error) {
    holder.replaceChildren(element("p", { class: "error" }, error.message));
  }
}

function renderBadges(payload) {
  const badges = [element("span", { class: "badge" }, payload.split)];
  if (payload.blind) {
    badges.push(element("span", { class: "badge blind" }, "Blind: no pre-fill"));
  }
  if (payload.label) {
    const saved = payload.labeled_at.slice(0, 16).replace("T", " ");
    badges.push(element("span", { class: "badge saved" }, `Saved ${saved} UTC`));
  } else if (payload.proposal) {
    const model = payload.prefill.model;
    badges.push(element("span", { class: "badge prefill" }, `Pre-fill by ${model}: check it`));
  } else if (!payload.blind) {
    badges.push(element("span", { class: "badge" }, "No pre-fill yet"));
  }
  $("badges").replaceChildren(...badges);
}

// A candidate's records that match no relationship of the label: the recall pool's review.
function renderCandidates(candidates) {
  if (!candidates.length) {
    $("candidates").replaceChildren();
    return;
  }
  const rows = candidates.map((record) => {
    const add = element("button", { type: "button" }, "Stated: add");
    const reject = element("button", { type: "button" }, "Not stated: reject");
    const row = element(
      "div",
      { class: "entry" },
      element("p", {}, `${record.counterparty} (${record.role}): \u201c${record.quote}\u201d`),
      add,
      reject,
    );
    add.onclick = () => {
      state.root.widgets.relationships.add({ ...record });
      row.remove();
    };
    reject.onclick = () => {
      state.root.widgets.rejected.add({ counterparty: record.counterparty, role: record.role });
      row.remove();
    };
    return row;
  });
  const title = "A candidate found these records, which match no relationship of the label";
  $("candidates").replaceChildren(element("h2", {}, title), ...rows);
}

function quotesOf(value, found = []) {
  if (Array.isArray(value)) {
    value.forEach((nested) => quotesOf(nested, found));
  } else if (value && typeof value === "object") {
    for (const [key, nested] of Object.entries(value)) {
      if (key === "quote" && typeof nested === "string") {
        found.push(...nested.split(/\s*\.{3,}\s*/).filter((part) => part.length >= 12));
      } else {
        quotesOf(nested, found);
      }
    }
  }
  return found;
}

function highlightQuotes(value) {
  const quotes = quotesOf(value);
  for (const node of $("content").querySelectorAll(".panel.focus p, .panel.focus td")) {
    for (const quote of quotes) {
      const text = node.textContent;
      const start = text.indexOf(quote);
      if (start < 0 || node.childNodes.length !== 1) continue;
      node.replaceChildren(
        text.slice(0, start),
        element("mark", {}, quote),
        text.slice(start + quote.length),
      );
    }
  }
}

function selectionText() {
  const selection = window.getSelection();
  if (!selection || selection.isCollapsed) return "";
  if (!$("content").contains(selection.getRangeAt(0).commonAncestorContainer)) return "";
  return selection.toString().replace(/\s+/g, " ").trim();
}

// --- Form -------------------------------------------------------------------------------------

const INPUTS = {
  choice(field, value) {
    const select = element("select");
    select.append(element("option", { value: "" }, "\u2014"));
    for (const choice of field.values) select.append(element("option", { value: choice }, choice));
    select.value = value ?? "";
    return {
      element: select,
      get: () => (select.value === "" ? null : select.value),
      set: (next) => {
        select.value = next ?? "";
      },
      onChange: (listener) => select.addEventListener("change", listener),
    };
  },
  bool(field, value) {
    const name = `choice-${++radioGroups}`;
    const yes = element("input", { type: "radio", name, value: "yes" });
    const no = element("input", { type: "radio", name, value: "no" });
    yes.checked = value === true;
    no.checked = value === false;
    const box = element(
      "div",
      { class: "choices" },
      element("label", {}, yes, " yes"),
      element("label", {}, no, " no"),
    );
    return {
      element: box,
      get: () => (yes.checked ? true : no.checked ? false : null),
      set: (next) => {
        yes.checked = next === true;
        no.checked = next === false;
      },
      onChange: (listener) => {
        yes.addEventListener("change", listener);
        no.addEventListener("change", listener);
      },
    };
  },
  number(field, value) {
    const input = element("input", { type: "number", step: "any" });
    input.value = value ?? "";
    return {
      element: input,
      get: () => (input.value === "" ? null : Number(input.value)),
      set: (next) => {
        input.value = next ?? "";
      },
      onChange: (listener) => input.addEventListener("change", listener),
    };
  },
  text(field, value) {
    const input = field.name === "note" ? element("textarea") : element("input", { type: "text" });
    input.value = value ?? "";
    return withSelection(field, input);
  },
  quote(field, value) {
    const input = element("textarea");
    input.value = value ?? "";
    return withSelection(field, input);
  },
  list(field, value) {
    const entries = [];
    const holder = element("div");
    const add = element("button", { type: "button" }, `Add ${singular(field.name)}`);
    const addEntry = (entryValue) => {
      const group = renderFields(field.fields, entryValue);
      applyRules(group);
      const remove = element("button", { type: "button" }, "Remove");
      const head = element("div", { class: "entry-head" }, element("span", {}, singular(field.name)), remove);
      const box = element("div", { class: "entry" }, head, ...group.elements);
      const record = { group, box };
      remove.onclick = () => {
        entries.splice(entries.indexOf(record), 1);
        box.remove();
      };
      entries.push(record);
      holder.append(box);
    };
    (value || []).forEach(addEntry);
    add.onclick = () => addEntry({});
    return {
      element: element("div", {}, holder, add),
      get: () => entries.map((entry) => entry.group.get()),
      set: () => {},
      onChange: () => {},
      add: addEntry,
    };
  },
};

function withSelection(field, input) {
  const widget = {
    element: input,
    get: () => input.value,
    set: (next) => {
      input.value = next ?? "";
    },
    onChange: (listener) => input.addEventListener("change", listener),
  };
  if (!SELECTABLE.has(field.name)) return widget;
  const use = element("button", { type: "button", title: "Copy the text selected on the left" }, "Use selection");
  use.onmousedown = (event) => event.preventDefault();
  use.onclick = () => {
    const text = selectionText();
    if (text) input.value = text;
    else message("Select the text on the left first.", "error");
  };
  widget.element = element("div", { class: "quote-row" }, input, use);
  return widget;
}

function renderField(field, value) {
  const rule = element("div", { class: "rule" }, field.rule);
  rule.hidden = true;
  const toggle = element("button", { type: "button", class: "rule-toggle", title: "Rule" }, "?");
  toggle.onclick = () => {
    rule.hidden = !rule.hidden;
  };
  const label = element("label", {}, humanize(field.name), toggle);
  const input = INPUTS[field.kind](field, value === undefined ? field.default : value);
  return { ...input, element: element("div", { class: "field" }, label, rule, input.element) };
}

function renderFields(fields, value) {
  const widgets = fields.map((field) => renderField(field, value?.[field.name]));
  return {
    elements: widgets.map((widget) => widget.element),
    widgets: Object.fromEntries(fields.map((field, index) => [field.name, widgets[index]])),
    get() {
      return Object.fromEntries(fields.map((field, index) => [field.name, widgets[index].get()]));
    },
  };
}

// Fields that follow from others, as the guide's rules make them; the server checks them too.
function applyRules(group) {
  const w = group.widgets;
  if (w.role && w.prominence) {
    w.role.onChange(() => {
      const role = w.role.get();
      if (role === "competitor") {
        for (const name of Object.keys(SUPPLY_DEFAULTS)) w[name].set("not_applicable");
        if (!w.prominence.get() || w.prominence.get() === "not_applicable") w.prominence.set("listed");
      } else if (role) {
        w.prominence.set("not_applicable");
        for (const [name, fallback] of Object.entries(SUPPLY_DEFAULTS)) {
          if (!w[name].get() || w[name].get() === "not_applicable") w[name].set(fallback);
        }
      }
    });
  }
  if (w.channel && w.quantity_direction) {
    w.channel.onChange(() => {
      const channel = w.channel.get();
      if (WITHOUT_DIRECTION.has(channel)) w.quantity_direction.set("not_applicable");
      else if (w.quantity_direction.get() === "not_applicable") w.quantity_direction.set(null);
      if (w.control_subtype && channel !== "corporate_control") {
        w.control_subtype.set("not_applicable");
      }
    });
  }
  if (w.is_event && w.release_kind) {
    w.is_event.onChange(() => {
      if (w.is_event.get() === false) w.release_kind.set("not_applicable");
    });
  }
}

// --- Saving -----------------------------------------------------------------------------------

async function save() {
  if (!state.item) return;
  const seconds = Math.round((Date.now() - state.started) / 1000);
  const path = `/api/items/${state.component}/${encodeURIComponent(state.item)}`;
  try {
    const result = await api(path, {
      method: "PUT",
      body: JSON.stringify({ label: state.root.get(), seconds }),
    });
    const option = $("item-select").selectedOptions[0];
    if (option && !option.textContent.includes("\u2713")) {
      option.textContent = option.textContent.replace(". ", ". \u2713 ");
    }
    await loadComponents();
    if (result.next) await openItem(result.next);
    else await nextUnlabeled();
    message(`Saved; ${result.remaining} to label.`, "ok");
  } catch (error) {
    message(error.message, "error");
  }
}

$("save").onclick = save;
$("next-unlabeled").onclick = () => nextUnlabeled();
$("next-review").onclick = async () => {
  const next = await api("/api/review/next");
  if (!next.item) {
    message("No passage waits for review.", "ok");
    return;
  }
  if (state.component !== "annual_reports") await openComponent("annual_reports");
  await openItem(next.item);
  message(`${next.remaining} passages to review.`, "ok");
};
$("item-select").onchange = (event) => openItem(event.target.value);
$("guide-toggle").onclick = () => {
  $("general").hidden = !$("general").hidden;
};
document.addEventListener("keydown", (event) => {
  if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
    event.preventDefault();
    save();
  }
});

// A component named in the address, as #six_k, opens at once.
async function start() {
  await loadComponents();
  const component = decodeURIComponent(location.hash.slice(1));
  if (component) await openComponent(component);
}

window.addEventListener("hashchange", () => start());
start().catch((error) => message(error.message, "error"));
