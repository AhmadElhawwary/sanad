// Sanad web page: no framework, no build step.
"use strict";

const $ = (id) => document.getElementById(id);

const EXAMPLES = [
  "كم يوماً مدة الإجازة السنوية؟",
  "كم بدل الانتداب اليومي داخل المملكة حسب سياسة 2025؟",
  "هل يختار طلاب الفرقة الاولي مقررات اختيارية؟",
  "How long should I hold the reset button?",
  "How much is a specialist consultation?",
  "What is the warranty on the Orbit X3 router?",
];

async function api(path, options = {}) {
  const res = await fetch(path, options);
  if (res.status === 204) return null;
  const body = await res.json().catch(() => ({}));
  if (!res.ok) {
    const msg = (body.error && body.error.message) || `Request failed (${res.status})`;
    throw new Error(msg);
  }
  return body;
}

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") node.className = v;
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else node.setAttribute(k, v);
  }
  for (const c of children) node.append(c);
  return node;
}

function showError(message) {
  $("error").textContent = message;
  $("error").hidden = !message;
}

async function loadInfo() {
  const info = await api("/api/info");
  const mode = $("mode");
  mode.textContent = info.mode === "claude" ? "Claude answers" : "Practice mode (offline)";
  mode.dataset.mode = info.mode;
  mode.title = info.mode === "claude"
    ? "Answers are written by Claude and every quote is checked against the documents."
    : "No API key: answers are the best matching sentence from your documents.";
}

async function loadDocuments() {
  const { documents } = await api("/api/documents");
  const list = $("doc-list");
  list.replaceChildren();
  for (const d of documents) {
    const del = el("button", { class: "link danger", "data-doc": d.id, "aria-label": `Remove ${d.title}`,
      onclick: () => removeDocument(d.id) }, "Remove");
    list.append(el("li", { "data-doc-id": d.id },
      el("span", { class: "doc-title", dir: "auto" }, d.title),
      el("span", { class: "muted" }, ` ${d.language.toUpperCase()} · ${d.chunks} passages `), del));
  }
  if (!documents.length) list.append(el("li", { class: "muted" }, "No documents yet. Upload one to start."));
}

async function removeDocument(id) {
  await api(`/api/documents/${id}`, { method: "DELETE" });
  await loadDocuments();
}

function openSource(c) {
  // Show the whole document with the cited sentence highlighted.
  api(`/api/documents/${c.doc_id}`).then((doc) => {
    $("source-title").textContent = doc.title;
    const box = $("source-text");
    const mark = el("mark", { id: "cited" }, doc.text.slice(c.start, c.end));
    box.replaceChildren(doc.text.slice(0, c.start), mark, doc.text.slice(c.end));
    const dlg = $("source");
    if (typeof dlg.showModal === "function") dlg.showModal(); else dlg.setAttribute("open", "");
    if (mark.scrollIntoView) mark.scrollIntoView({ block: "center" });
  }).catch((e) => showError(e.message));
}

function renderAnswer(out) {
  $("answer").hidden = false;
  const text = $("answer-text");
  text.textContent = out.answer;
  text.dataset.answerable = String(out.answerable);
  text.classList.toggle("refused", !out.answerable);

  const cits = $("citations");
  cits.replaceChildren();
  for (const c of out.citations) {
    cits.append(el("li", {},
      el("button", { class: "cite", type: "button", "data-n": c.n, onclick: () => openSource(c) },
        `[${c.n}] ${c.doc_title}${c.heading ? " › " + c.heading : ""}`),
      el("blockquote", { dir: "auto" }, c.quote)));
  }

  const ps = $("passages");
  ps.replaceChildren();
  for (const p of out.passages) {
    ps.append(el("li", {},
      el("div", { class: "muted" }, `${p.doc_title}${p.heading ? " › " + p.heading : ""} · score ${p.score}`),
      el("div", { dir: "auto", class: "passage" }, p.text)));
  }
  $("passage-count").textContent = out.passages.length;
  const t = out.timings_ms;
  $("timing").textContent = `Search ${t.retrieve} ms · answer ${t.answer} ms`;
}

async function ask(question) {
  showError("");
  const btn = $("ask-btn");
  btn.disabled = true;
  btn.textContent = "Searching…";
  try {
    const out = await api("/api/ask", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question }),
    });
    renderAnswer(out);
  } catch (e) {
    showError(e.message);
  } finally {
    btn.disabled = false;
    btn.textContent = "Ask";
  }
}

function init() {
  for (const q of EXAMPLES) {
    $("examples").append(el("button", { type: "button", class: "chip", dir: "auto",
      onclick: () => { $("question").value = q; ask(q); } }, q));
  }
  $("ask-form").addEventListener("submit", (e) => {
    e.preventDefault();
    const q = $("question").value.trim();
    if (!q) return showError("Please type a question.");
    ask(q);
  });
  $("question").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); $("ask-form").requestSubmit(); }
  });
  $("upload-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const file = $("file").files[0];
    if (!file) { $("upload-msg").textContent = "Choose a file first."; return; }
    const form = new FormData();
    form.append("file", file);
    $("upload-msg").textContent = "Uploading…";
    try {
      const out = await api("/api/documents", { method: "POST", body: form });
      $("upload-msg").textContent = out.created
        ? `Added "${out.document.title}" (${out.document.chunks} passages).`
        : `"${out.document.title}" was already uploaded.`;
      $("file").value = "";
      await loadDocuments();
    } catch (err) {
      $("upload-msg").textContent = err.message;
    }
  });
  loadInfo().catch((e) => showError(e.message));
  loadDocuments().catch((e) => showError(e.message));
}

init();
