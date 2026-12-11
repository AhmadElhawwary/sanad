// End-to-end test of the web page itself, without a real browser.
//
// Loads the real page from a running server, runs the real app.js in jsdom,
// and types, clicks and uploads like a user. Every API call goes over HTTP to
// the live server. Start the server with the demo documents first:
//
//   SANAD_DB=/tmp/e2e.db uvicorn sanad.api:create_app --factory --port 8000
//   BASE_URL=http://127.0.0.1:8000 node ui_flow.mjs
import { JSDOM, VirtualConsole } from "jsdom";

const BASE = process.env.BASE_URL || "http://127.0.0.1:8000";
const results = [];
let failed = false;

function check(name, ok, detail = "") {
  results.push(`${ok ? "PASS" : "FAIL"}  ${name}${detail ? "  (" + detail + ")" : ""}`);
  if (!ok) failed = true;
}

async function waitFor(fn, { timeout = 8000, every = 50, what = "condition" } = {}) {
  const end = Date.now() + timeout;
  while (Date.now() < end) {
    const v = await fn();
    if (v) return v;
    await new Promise((r) => setTimeout(r, every));
  }
  throw new Error(`timed out waiting for ${what}`);
}

// jsdom's FormData and File can't go through Node's fetch, so rebuild them.
async function toNodeBody(win, body) {
  if (!(body instanceof win.FormData)) return body;
  const out = new FormData();
  for (const [k, v] of body.entries()) {
    if (typeof v === "string") { out.append(k, v); continue; }
    const buf = await new Promise((res, rej) => {
      const r = new win.FileReader();
      r.onload = () => res(Buffer.from(r.result));
      r.onerror = rej;
      r.readAsArrayBuffer(v);
    });
    out.append(k, new Blob([buf], { type: v.type }), v.name);
  }
  return out;
}

async function openPage() {
  const calls = [];
  const errors = [];
  const vc = new VirtualConsole();
  vc.on("jsdomError", (e) => errors.push(String(e.message)));
  vc.on("error", (...a) => errors.push(a.join(" ")));
  const html = await (await fetch(BASE + "/")).text();
  const dom = new JSDOM(html, {
    url: BASE + "/",
    runScripts: "dangerously",
    resources: "usable",
    pretendToBeVisual: true,
    virtualConsole: vc,
    beforeParse(window) {
      window.fetch = async (url, opts = {}) => {
        const body = await toNodeBody(window, opts.body);
        const res = await fetch(new URL(url, window.location.href), { ...opts, body });
        const text = await res.text();
        calls.push({ url: String(url), method: opts.method || "GET", status: res.status, body: text });
        return new Response(res.status === 204 ? null : text, { status: res.status, headers: res.headers });
      };
    },
  });
  await new Promise((r) => dom.window.addEventListener("load", r));
  return { dom, doc: dom.window.document, win: dom.window, calls, errors };
}

async function askVia(page, question) {
  const { doc, win } = page;
  const before = page.calls.filter((c) => c.url === "/api/ask").length;
  doc.getElementById("question").value = question;
  doc.getElementById("ask-btn").dispatchEvent(new win.MouseEvent("click", { bubbles: true }));
  await waitFor(() => page.calls.filter((c) => c.url === "/api/ask").length > before, { what: "answer" });
  await waitFor(() => doc.getElementById("ask-btn").textContent === "Ask", { what: "button reset" });
  return doc.getElementById("answer-text");
}

async function main() {
  const page = await openPage();
  const { doc, win } = page;

  // 1. Page loads, shows the mode and the demo documents.
  await waitFor(() => doc.querySelectorAll("#doc-list li[data-doc-id]").length >= 9, { what: "document list" });
  const docCount = doc.querySelectorAll("#doc-list li[data-doc-id]").length;
  check("page lists the demo documents", docCount === 9, `${docCount} listed`);
  await waitFor(() => doc.getElementById("mode").dataset.mode, { what: "mode badge" });
  check("mode badge shows practice mode", doc.getElementById("mode").dataset.mode === "practice");
  check("example questions are shown", doc.querySelectorAll("#examples .chip").length === 6);

  // 2. Arabic question with a spelling variant gets an answer with a source.
  let ans = await askVia(page, "كم يوما مدة الاجازة السنويه؟");
  check("Arabic question answered", ans.dataset.answerable === "true" && ans.textContent.includes("21"), ans.textContent.slice(0, 60));
  const cite = doc.querySelector("#citations .cite");
  check("answer shows a citation", !!cite && cite.textContent.includes("الإجازة السنوية"), cite && cite.textContent);
  check("retrieved passages are listed", Number(doc.getElementById("passage-count").textContent) === 5);
  check("timing is shown", /Search \d+(\.\d+)? ms/.test(doc.getElementById("timing").textContent));

  // 3. Clicking the citation opens the source with the exact sentence highlighted.
  const quote = doc.querySelector("#citations blockquote").textContent;
  cite.dispatchEvent(new win.MouseEvent("click", { bubbles: true }));
  await waitFor(() => doc.getElementById("cited"), { what: "highlighted source" });
  const dlg = doc.getElementById("source");
  check("source opens with the quoted sentence highlighted",
    dlg.hasAttribute("open") && doc.getElementById("cited").textContent === quote);
  check("source shows the whole document", doc.getElementById("source-text").textContent.length > 1000);
  dlg.removeAttribute("open");

  // 4. A chip asks its question; the 2025 policy is used, not the 2024 one.
  const chip = [...doc.querySelectorAll("#examples .chip")].find((b) => b.textContent.includes("2025"));
  const askedBefore = page.calls.filter((c) => c.url === "/api/ask").length;
  chip.dispatchEvent(new win.MouseEvent("click", { bubbles: true }));
  await waitFor(() => page.calls.filter((c) => c.url === "/api/ask").length > askedBefore, { what: "chip answer" });
  await waitFor(() => doc.getElementById("answer-text").textContent.includes("450"), { what: "2025 allowance" });
  check("example chip answers from the 2025 policy",
    doc.querySelector("#citations .cite").textContent.includes("2025"));

  // 5. English question.
  ans = await askVia(page, "How long should I hold the reset button?");
  check("English question answered", ans.textContent.includes("10 seconds"), ans.textContent.slice(0, 60));

  // 6. Something the documents don't say is refused, with no citations.
  ans = await askVia(page, "What is the warranty on the Orbit X3 router?");
  check("unsupported question is refused", ans.dataset.answerable === "false" && ans.classList.contains("refused"));
  check("refusal has no citations", doc.querySelectorAll("#citations li").length === 0);

  // 7. Empty question shows a message and calls nothing.
  const callsBefore = page.calls.length;
  doc.getElementById("question").value = "   ";
  doc.getElementById("ask-btn").dispatchEvent(new win.MouseEvent("click", { bubbles: true }));
  await new Promise((r) => setTimeout(r, 200));
  check("empty question is caught on the page", !doc.getElementById("error").hidden && page.calls.length === callsBefore);

  // 8. Upload a new document through the form, then ask about it.
  const unique = `Kestrel${Date.now() % 100000}`;
  const file = new win.File([`# Office pets\n\nOur office cat, ${unique}, sleeps sixteen hours a day and eats tuna on Fridays.\n`],
    "pets.md", { type: "text/markdown" });
  Object.defineProperty(doc.getElementById("file"), "files", { value: [file], configurable: true });
  doc.getElementById("upload-btn").dispatchEvent(new win.MouseEvent("click", { bubbles: true }));
  await waitFor(() => doc.getElementById("upload-msg").textContent.startsWith("Added"), { what: "upload message" });
  await waitFor(() => doc.querySelectorAll("#doc-list li[data-doc-id]").length === 10, { what: "list refresh" });
  check("upload adds the document to the list", true, doc.getElementById("upload-msg").textContent);
  ans = await askVia(page, `What does ${unique} eat on Fridays?`);
  check("uploaded document is searchable right away", ans.textContent.includes("tuna") &&
    doc.querySelector("#citations .cite").textContent.includes("Office pets"));

  // 9. Upload the same file again: no duplicate.
  doc.getElementById("upload-btn").dispatchEvent(new win.MouseEvent("click", { bubbles: true }));
  await waitFor(() => doc.getElementById("upload-msg").textContent.includes("already"), { what: "duplicate message" });
  check("duplicate upload is recognised", doc.querySelectorAll("#doc-list li[data-doc-id]").length === 10);

  // 10. Unsupported file type shows the server's message.
  const exe = new win.File(["MZ"], "tool.exe", { type: "application/octet-stream" });
  Object.defineProperty(doc.getElementById("file"), "files", { value: [exe], configurable: true });
  doc.getElementById("upload-btn").dispatchEvent(new win.MouseEvent("click", { bubbles: true }));
  await waitFor(() => /support|type/i.test(doc.getElementById("upload-msg").textContent), { what: "unsupported message" });
  check("unsupported file is refused with a message", true, doc.getElementById("upload-msg").textContent);

  // 11. Remove the uploaded document; it is no longer used for answers.
  const row = [...doc.querySelectorAll("#doc-list li[data-doc-id]")].find((li) => li.textContent.includes("Office pets"));
  row.querySelector("button").dispatchEvent(new win.MouseEvent("click", { bubbles: true }));
  await waitFor(() => doc.querySelectorAll("#doc-list li[data-doc-id]").length === 9, { what: "removal" });
  ans = await askVia(page, `What does ${unique} eat on Fridays?`);
  check("removed document is no longer cited", ![...doc.querySelectorAll("#citations .cite")].some((c) => c.textContent.includes("Office pets")));

  // 12. Request ids come back and nothing errored on the page.
  const bad = page.calls.filter((c) => c.status >= 500);
  check("no server errors during the run", bad.length === 0, bad.map((c) => c.url).join(", "));
  const pageErrors = page.errors.filter((e) => !e.includes("navigation"));
  check("no script errors on the page", pageErrors.length === 0, pageErrors.join(" | "));

  dom_close(page);
}

function dom_close(page) { page.dom.window.close(); }

main()
  .catch((e) => { check("run finished", false, e.message); })
  .finally(() => {
    console.log(results.join("\n"));
    console.log(failed ? "\nE2E FAILED" : `\nE2E PASSED (${results.length} checks)`);
    process.exit(failed ? 1 : 0);
  });
