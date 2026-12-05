// The sender's finishing screens (half 2 of the sender app): building → preview → texts → lock → done.
// Plain JavaScript, no framework. The page lives at /gifts/<id>/finish, so the sender's cookie (path /gifts/<id>)
// comes with every call. What happens next arrives over the gift's event stream.

const giftId = location.pathname.split("/")[2];
const base = `/gifts/${giftId}`;
const $ = (id) => document.getElementById(id);
const STEPS = ["design", "match", "build_components", "script", "texts", "verify", "package"];
const STEP_WORDS = {
  design: "Designing your scenes", match: "Choosing what goes in them", build_components: "Making what's new",
  script: "Setting each scene", texts: "Writing the letter", verify: "Checking it plays on phones and laptops",
  package: "Wrapping it up",
};
let current = null;          // the view on screen
let texts = [];              // [{id, value, kind, max_chars, max_lines}]
let lastSeq = 0;

// ---- views --------------------------------------------------------------------------------------------------------

function show(view) {
  document.querySelectorAll(".view").forEach((v) => { v.hidden = v.id !== view; });
  current = view;
  if (view === "preview") $("previewFrame").src = `${base}/preview/?quality=low&t=${Date.now()}`;
  if (view === "texts") loadTexts();
  window.scrollTo(0, 0);
  const h = document.querySelector(`#${view} h1`);
  if (h) { h.tabIndex = -1; h.focus({ preventScroll: true }); }
}

function progress(step) {
  const at = STEPS.indexOf(step);
  $("progress").replaceChildren(...STEPS.map((s, i) => {
    const li = document.createElement("li");
    li.textContent = STEP_WORDS[s];
    li.className = i < at ? "done" : i === at ? "now" : "";
    return li;
  }));
}

// ---- talking to the server -----------------------------------------------------------------------------------------

async function api(path, options = {}) {
  const r = await fetch(base + path, { credentials: "same-origin", ...options });
  if (!r.ok) {
    let detail = "Something went wrong. Please try again.";
    try { detail = (await r.json()).detail || detail; } catch { /* not JSON */ }
    const e = new Error(typeof detail === "string" ? detail : "Please check what you entered.");
    e.status = r.status;
    throw e;
  }
  return r.status === 204 ? null : r.json();
}

function act(action) {
  return api("/actions", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ idempotency_key: newKey(), action }),
  });
}

function newKey() {   // randomUUID needs a secure page (https or localhost); a phone on the dev server has neither
  if (crypto.randomUUID) return crypto.randomUUID();
  return [...crypto.getRandomValues(new Uint8Array(16))].map((b) => b.toString(16).padStart(2, "0")).join("");
}

function say(id, message) { $(id).textContent = message || ""; $(id).hidden = !message; }

// ---- the state on load, then live events --------------------------------------------------------------------------

async function start() {
  let snap;
  try { snap = await api(""); } catch { show("missing"); return; }
  lastSeq = snap.last_event_seq || 0;
  if (snap.published) {
    doneState(snap.published.status === "live" ? "live" : "publishing", snap.published.link);
    $("lostEdit").hidden = false;
  } else if (!snap.build) {
    if (snap.stage === "building") { progress("design"); show("building"); }   // queued: a worker starts it soon
    else show("missing");
  } else if (snap.build.status === "ready") {
    show("preview");
  } else if (snap.build.status === "failed") {
    say("failedText", "The build stopped before it finished."); show("failed");
  } else {
    progress(snap.build.step); show("building");
    if (snap.build.status === "needs_component") waiting("We're putting the finishing touches on your gift.");
  }
  listen();
}

function waiting(text) { $("waiting").textContent = text; $("waiting").hidden = false; }

function listen() {
  const es = new EventSource(`${base}/events?after=${lastSeq}`);
  const on = (type, fn) => es.addEventListener(type, (e) => fn(JSON.parse(e.data)));
  on("build.progress", (d) => { $("waiting").hidden = true; progress(d.step); if (current !== "building") show("building"); });
  on("build.waiting", (d) => waiting(d.text));
  on("build.ready", () => show("preview"));
  on("build.failed", (d) => { say("failedText", d.message); show("failed"); });
  on("gift.publishing", () => { if (current !== "done") doneState("publishing"); });
  on("gift.published", (d) => doneState("live", d.link));
  on("gift.publish_failed", (d) => { say("doneError", d.message); $("doneEyebrow").textContent = "Not published";
                                     $("doneTitle").textContent = "We couldn't publish it just now"; });
}

// ---- texts ----------------------------------------------------------------------------------------------------------

function label(id) {
  if (id === "letter") return "The letter";
  if (id === "signoff") return "How you sign it";
  if (id.startsWith("photos.")) return "A photo's caption";
  const m = id.match(/line(\d+)$/);
  return m ? `Line ${m[1]}` : "A line";
}

async function loadTexts() {
  say("textsError", "");
  try { texts = (await api("/texts")).texts; } catch (e) { say("textsError", e.message); return; }
  const out = [];
  let scene = null;
  for (const t of texts) {
    const group = t.scene ? `Scene ${t.scene}` : "The ending";
    if (group !== scene) {
      scene = group;
      const h = document.createElement("h2"); h.className = "group-title"; h.textContent = group; out.push(h);
    }
    out.push(textField(t));
  }
  $("textFields").replaceChildren(...out);
}

function textField(t) {
  const wrap = document.createElement("label");
  wrap.className = "field text-field";
  const name = document.createElement("span"); name.textContent = label(t.id);
  const input = document.createElement("textarea");      // the whole line stays visible while it's edited
  input.value = t.value; input.dataset.id = t.id; input.maxLength = t.max_chars + 200;   // the counter says the limit
  input.rows = t.kind === "long-text" ? 8 : 2;
  const meta = document.createElement("span"); meta.className = "meta";
  const lines = document.createElement("span");
  const count = document.createElement("span");
  meta.append(lines, count);
  const update = () => {
    const n = input.value.trim().length, nl = input.value.split("\n").length;
    count.textContent = `${n} / ${t.max_chars}`;
    count.className = n > t.max_chars ? "over" : "";
    lines.textContent = t.max_lines ? `${nl > t.max_lines ? "Too many lines: " : ""}at most ${t.max_lines} line${t.max_lines > 1 ? "s" : ""}` : "";
    lines.className = t.max_lines && nl > t.max_lines ? "over" : "";
  };
  input.addEventListener("input", update);
  update();
  wrap.append(name, input, meta);
  return wrap;
}

$("textsForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  say("textsError", "");
  const edits = {};
  for (const el of $("textFields").querySelectorAll("[data-id]")) {
    const t = texts.find((x) => x.id === el.dataset.id);
    if (t && el.value.trim() !== t.value) edits[t.id] = el.value;
  }
  if (!Object.keys(edits).length) { show("preview"); return; }
  $("saveTexts").disabled = true;
  try { await act({ type: "edit_texts", edits }); show("preview"); }
  catch (err) { say("textsError", err.message); }
  finally { $("saveTexts").disabled = false; }
});

// ---- the lock -------------------------------------------------------------------------------------------------------

function addAnswer(value = "") {
  const row = document.createElement("div"); row.className = "answer";
  const input = document.createElement("input");
  input.value = value; input.maxLength = 120; input.autocomplete = "off";
  input.setAttribute("aria-label", "An answer that opens it");
  const remove = document.createElement("button");
  remove.type = "button"; remove.className = "button quiet"; remove.textContent = "Remove";
  remove.addEventListener("click", () => { if ($("answers").children.length > 1) row.remove(); });
  row.append(input, remove);
  $("answers").append(row);
  return input;
}

function lockKind() { return document.querySelector("input[name=kind]:checked").value; }

document.querySelectorAll("input[name=kind]").forEach((r) => r.addEventListener("change", () => {
  $("questionPart").hidden = lockKind() !== "question";
  $("passwordPart").hidden = lockKind() !== "password";
}));
$("addAnswer").addEventListener("click", () => addAnswer().focus());

function revealIso() {
  const v = $("revealAt").value;
  if (!v) return null;
  const d = new Date(v);                                  // the sender's local time, with its offset
  const off = -d.getTimezoneOffset(), sign = off >= 0 ? "+" : "-", a = Math.abs(off);
  return `${v}:00${sign}${String(Math.floor(a / 60)).padStart(2, "0")}:${String(a % 60).padStart(2, "0")}`;
}

$("lockForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  say("lockError", "");
  const kind = lockKind();
  const answers = kind === "question"
    ? [...$("answers").querySelectorAll("input")].map((i) => i.value.trim()).filter(Boolean)
    : [$("password").value];
  if (kind === "question" && !$("question").value.trim()) return say("lockError", "Write the question they'll answer.");
  if (!answers.length || !answers[0]) return say("lockError", kind === "question" ? "Add at least one answer." : "Choose a password.");
  const action = { type: "publish", title: $("title").value.trim() || "A gift for you", lock: kind, answers };
  if (kind === "question") action.question = $("question").value.trim();
  if ($("hint").value.trim()) action.hint = $("hint").value.trim();
  const reveal = revealIso();
  if (reveal) action.reveal_at = reveal;
  $("approve").disabled = true;
  try {
    const r = await act(action);
    doneState("publishing", r.link);
    if (r.edit_link) showEditLink(r.edit_link);
  } catch (err) { say("lockError", err.message); }
  finally { $("approve").disabled = false; }
});

// ---- done -----------------------------------------------------------------------------------------------------------

function doneState(state, link) {
  if (current !== "done") show("done");
  const live = state === "live";
  $("doneEyebrow").textContent = live ? "Published" : "Publishing…";
  $("doneTitle").textContent = live ? "Your gift is live" : "Your gift is on its way";
  $("doneText").textContent = live ? "Send them the link whenever you're ready." : "This takes a minute. The link will work as soon as it's live.";
  if (link) {
    $("giftLink").textContent = link; $("giftLink").href = link; $("giftLinkBox").hidden = false;
    $("shareGift").hidden = !navigator.share;
  }
}

function showEditLink(link) {
  $("editLink").textContent = link; $("editLinkBox").hidden = false; $("lostEdit").hidden = true;
}

async function copy(text, button) {
  try { await navigator.clipboard.writeText(text); button.textContent = "Copied"; }
  catch { button.textContent = "Select and copy it"; }
  setTimeout(() => { button.textContent = "Copy"; }, 2000);
}

$("copyGift").addEventListener("click", (e) => copy($("giftLink").textContent, e.currentTarget));
$("copyEdit").addEventListener("click", (e) => copy($("editLink").textContent, e.currentTarget));
$("shareGift").addEventListener("click", () => navigator.share({ title: "A gift for you", url: $("giftLink").textContent }).catch(() => {}));
$("newEdit").addEventListener("click", async () => {
  say("doneError", "");
  try { showEditLink((await act({ type: "new_edit_link" })).edit_link); } catch (err) { say("doneError", err.message); }
});

document.querySelectorAll("[data-go]").forEach((b) => b.addEventListener("click", () => show(b.dataset.go)));
addAnswer();
start();
