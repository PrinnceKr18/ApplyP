// Runs inside the page (Playwright `page.evaluate`). Reads the visible form: fields with their
// labels, options and locators; buttons; and signals for blockers. It never changes the page.
() => {
  const clean = (s) => (s || "").replace(/\s+/g, " ").trim();
  const esc = (s) => (window.CSS && CSS.escape ? CSS.escape(s) : s.replace(/["\\]/g, "\\$&"));

  function visible(el) {
    if (el.closest("[hidden]")) return false;
    if (el.type === "file") {
      // Upload inputs are often visually hidden behind a styled button: judge the parent.
      const p = el.parentElement;
      return !p || p.getClientRects().length > 0 || getComputedStyle(p).display !== "none";
    }
    if (typeof el.checkVisibility === "function") {
      return el.checkVisibility({ checkOpacity: false, checkVisibilityCSS: true });
    }
    return el.getClientRects().length > 0;
  }

  // Text of an element without the text of form controls (and options) inside it.
  function ownText(el) {
    if (!el) return "";
    const copy = el.cloneNode(true);
    copy.querySelectorAll("input, select, textarea, option, button, script, style").forEach((n) => n.remove());
    return clean(copy.textContent);
  }

  function byIds(ids) {
    return clean(
      (ids || "")
        .split(/\s+/)
        .map((id) => document.getElementById(id))
        .filter(Boolean)
        .map((n) => ownText(n))
        .join(" "),
    );
  }

  function labelOf(el) {
    const parts = [];
    if (el.getAttribute("aria-labelledby")) parts.push(byIds(el.getAttribute("aria-labelledby")));
    if (el.id) {
      const l = document.querySelector(`label[for="${esc(el.id)}"]`);
      if (l) parts.push(ownText(l));
    }
    const wrap = el.closest("label");
    if (wrap) parts.push(ownText(wrap));
    if (el.getAttribute("aria-label")) parts.push(clean(el.getAttribute("aria-label")));
    const label = parts.find((p) => p);
    if (label) return { label, from: "label" };
    if (el.placeholder) return { label: clean(el.placeholder), from: "placeholder" };
    if (el.title) return { label: clean(el.title), from: "title" };
    return { label: "", from: "none" };
  }

  // The question a radio/checkbox group answers: its legend, or the text of the smallest
  // container holding the whole group, minus the options' own labels.
  function groupLabel(inputs) {
    const fs = inputs[0].closest("fieldset");
    if (fs && fs.querySelector("legend")) return clean(fs.querySelector("legend").textContent);
    let box = inputs[0].parentElement;
    while (box && !inputs.every((i) => box.contains(i))) box = box.parentElement;
    while (box && box !== document.body) {
      const copy = box.cloneNode(true);
      copy.querySelectorAll("label, input, option, button").forEach((n) => n.remove());
      const text = clean(copy.textContent);
      if (text) return text;
      box = box.parentElement;
    }
    return "";
  }

  function cssPath(el) {
    if (el.id && document.querySelectorAll(`#${esc(el.id)}`).length === 1) return `#${esc(el.id)}`;
    const name = el.getAttribute("name");
    if (name) {
      const sel = `${el.tagName.toLowerCase()}[name="${esc(name)}"]`;
      if (document.querySelectorAll(sel).length === 1) return sel;
    }
    const parts = [];
    let n = el;
    while (n && n.nodeType === 1 && n !== document.body) {
      let i = 1;
      let s = n.previousElementSibling;
      while (s) {
        if (s.tagName === n.tagName) i++;
        s = s.previousElementSibling;
      }
      parts.unshift(`${n.tagName.toLowerCase()}:nth-of-type(${i})`);
      n = n.parentElement;
    }
    return `body > ${parts.join(" > ")}`;
  }

  function required(el, label) {
    return el.required || el.getAttribute("aria-required") === "true" || /[*✱]\s*$/.test(label);
  }

  function helpText(el) {
    return byIds(el.getAttribute("aria-describedby"));
  }

  // Walk the document in order so each field knows the heading above it.
  const nodes = document.querySelectorAll("h1, h2, h3, h4, h5, legend, input, select, textarea");
  let section = "";
  const fields = [];
  const groups = new Map();
  for (const el of nodes) {
    const tag = el.tagName.toLowerCase();
    if (/^h\d$|^legend$/.test(tag)) {
      if (visible(el)) section = clean(el.textContent);
      continue;
    }
    const type = tag === "input" ? (el.type || "text").toLowerCase() : tag;
    if (["hidden", "submit", "button", "reset", "image"].includes(type)) continue;
    if (el.disabled || !visible(el)) continue;
    if (el.closest("form") === null && !el.closest("[role=form], main, body")) continue;

    if (type === "radio" || (type === "checkbox" && el.name && document.querySelectorAll(`input[type=checkbox][name="${esc(el.name)}"]`).length > 1)) {
      const key = `${type}:${el.name}`;
      if (!groups.has(key)) {
        const inputs = [...document.querySelectorAll(`input[type=${type}][name="${esc(el.name)}"]`)].filter(visible);
        const label = groupLabel(inputs);
        const f = {
          type: type === "radio" ? "radio" : "checkbox_group",
          name: el.name,
          id: "",
          label,
          label_from: label ? "group" : "none",
          placeholder: "",
          required: inputs.some((i) => i.required) || /[*✱]\s*$/.test(label),
          options: inputs.map((i) => ({ value: i.value, label: ownText(i.closest("label")) || i.value, locator: cssPathOption(i) })),
          help: "",
          section,
          locator: `input[type=${type}][name="${esc(el.name)}"]`,
          value: inputs.filter((i) => i.checked).map((i) => i.value).join(","),
        };
        groups.set(key, f);
        fields.push(f);
      }
      continue;
    }

    const { label, from } = labelOf(el);
    fields.push({
      type,
      name: el.getAttribute("name") || "",
      id: el.id || "",
      label,
      label_from: from,
      placeholder: el.placeholder || "",
      required: required(el, label),
      options:
        tag === "select"
          ? [...el.options].map((o) => ({ value: o.value, label: clean(o.textContent), locator: "" }))
          : [],
      help: helpText(el),
      section,
      locator: cssPath(el),
      value: type === "checkbox" ? (el.checked ? "on" : "") : type === "file" ? String(el.files ? el.files.length : 0) : el.value || "",
    });
  }

  function cssPathOption(i) {
    return `input[name="${esc(i.name)}"][value="${esc(i.value)}"]`;
  }

  const buttons = [...document.querySelectorAll("button, input[type=submit], input[type=button], a[role=button]")]
    .filter(visible)
    .map((b) => ({
      text: clean(b.tagName === "INPUT" ? b.value : b.textContent) || clean(b.getAttribute("aria-label")),
      type: (b.getAttribute("type") || (b.tagName === "BUTTON" ? "submit" : "")).toLowerCase(),
      in_form: !!b.closest("form"),
      locator: cssPath(b),
    }));

  const frames = [...document.querySelectorAll("iframe")].map((f) => ({
    title: f.title || "",
    src: f.getAttribute("src") || "",
  }));
  const markers = [".g-recaptcha", ".h-captcha", ".cf-turnstile", "[data-sitekey]", "#challenge-form"].filter((s) =>
    document.querySelector(s),
  );
  const errors = [...document.querySelectorAll("[role=alert], .error, .field-error, .invalid-feedback, [aria-invalid=true]")]
    .filter(visible)
    .map((e) => clean(e.textContent || e.getAttribute("aria-label") || "invalid field"))
    .filter(Boolean);

  return {
    url: location.href,
    title: document.title,
    text: clean(document.body ? document.body.innerText : "").slice(0, 4000),
    fields,
    buttons,
    frames,
    captcha_markers: markers,
    password_fields: document.querySelectorAll("input[type=password]").length,
    otp_fields: document.querySelectorAll("input[autocomplete=one-time-code]").length,
    errors,
  };
};
