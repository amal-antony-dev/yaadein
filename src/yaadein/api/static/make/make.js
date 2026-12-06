// The sender's making screens (half 1 of the sender app): basics → interview (a chat) → photos → device and vibe →
// ideas (swipe cards) → refining → accepted (then the finishing screens). Plain JavaScript, no framework.
// The page lives at /gifts/<id>/make, under the sender's cookie path; what comes next arrives over the event stream.

const giftId = location.pathname.split("/")[2];
const base = `/gifts/${giftId}`;
const $ = (id) => document.getElementById(id);
let current = null;
let pending = null;          // the prompt waiting for an answer: {id, kind, text, options, choices}
let memories = [];           // told memories, to link photos to
const photos = new Map();    // id -> photo
let chosen = null;           // the idea version being refined
let versions = [];
let tweaks = [];
let source = null;

try { localStorage.setItem("yaadein.gift", giftId); } catch { /* private mode */ }

// ---- basics --------------------------------------------------------------------------------------------------------

function show(view) {
  document.querySelectorAll(".view").forEach((v) => { v.hidden = v.id !== view; });
  if (current !== view) {
    current = view;
    if (view !== "interview") window.scrollTo(0, 0);
    const h = document.querySelector(`#${view} h1`);
    if (h) { h.tabIndex = -1; h.focus({ preventScroll: true }); }
  }
}

function say(id, message) { $(id).textContent = message || ""; $(id).hidden = !message; }

function newKey() {
  if (crypto.randomUUID) return crypto.randomUUID();
  return [...crypto.getRandomValues(new Uint8Array(16))].map((b) => b.toString(16).padStart(2, "0")).join("");
}

async function api(path, options = {}) {
  const r = await fetch(base + path, { credentials: "same-origin", ...options });
  if (!r.ok) {
    let detail = "Something went wrong. Please try again.";
    try { detail = (await r.json()).detail || detail; } catch { /* not JSON */ }
    const e = new Error(typeof detail === "string" ? detail : "Please check what you wrote.");
    e.status = r.status;
    throw e;
  }
  return r.status === 204 ? null : r.json();
}

function act(action) {
  return api("/actions", { method: "POST", headers: { "Content-Type": "application/json" },
                           body: JSON.stringify({ idempotency_key: newKey(), action }) });
}

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") node.className = v; else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else node.setAttribute(k, v);
  }
  node.append(...children.filter((c) => c !== null && c !== undefined));
  return node;
}

// chips: pick one; "other" reveals a text field
function chipGroup(id) {
  const group = $(id), other = $(group.dataset.other);
  group.querySelectorAll("button").forEach((b) => {
    b.setAttribute("aria-pressed", "false");
    b.addEventListener("click", () => {
      group.querySelectorAll("button").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
      other.hidden = !b.hasAttribute("data-other");
      if (!other.hidden) other.focus();
    });
  });
  return () => {
    const on = group.querySelector("button[aria-pressed=true]");
    return !on ? "" : on.hasAttribute("data-other") ? other.value.trim() : on.textContent;
  };
}
const relationship = chipGroup("relationship");
const occasion = chipGroup("occasion");

$("basicsForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const sender = $("senderName").value.trim(), recipient = $("recipientName").value.trim();
  const missing = !sender ? "your name" : !recipient ? "their name" : !relationship() ? "who they are to you"
    : !occasion() ? "the occasion" : null;
  if (missing) return say("basicsError", `Please add ${missing}.`);
  say("basicsError", "");
  $("basicsGo").disabled = true;
  try {
    await act({ type: "basics", sender_name: sender, recipient_name: recipient,
                nickname: $("nickname").value.trim() || "same", relationship: relationship(), occasion: occasion(),
                language: "English" });
    show("interview");
    typing(true);
  } catch (err) { say("basicsError", err.message); }
  finally { $("basicsGo").disabled = false; }
});

// ---- the interview ---------------------------------------------------------------------------------------------------

function bubble(text, who, extra = "") {
  const b = el("div", { class: `msg ${who} ${extra}` }, text);
  $("chat").append(b);
  requestAnimationFrame(() => b.scrollIntoView({ behavior: "smooth", block: "end" }));
  return b;
}

function typing(on) { $("typing").hidden = !on; if (on) $("typing").scrollIntoView({ block: "end" }); }

const CHOICE_KINDS = ["target", "vibe"];

function showPrompt(p) {
  p.id = p.id || p.prompt_id;                      // the snapshot says id, the event prompt_id
  pending = p;
  typing(false);
  if (CHOICE_KINDS.includes(p.kind)) return showChoice(p);
  show("interview");
  bubble(p.text, "bot");
  const box = $("replyOptions");
  box.replaceChildren(...(p.options || []).map((opt) => el("button", { type: "button", onclick: () => answer(opt, true) }, opt)));
  box.hidden = !(p.options || []).length;
  $("composer").hidden = p.kind === "checkpoint";
  $("softActions").hidden = p.kind !== "question";
  $("answer").value = "";
  if (!$("composer").hidden) $("answer").focus({ preventScroll: true });
}

async function reply(p, text, action, extra = "") {
  $("replyOptions").hidden = true; $("composer").hidden = true; $("softActions").hidden = true;
  const mine = bubble(text, "me", extra);           // before sending: the next question may arrive first
  say("chatError", "");
  typing(true);
  try { await act(action); }
  catch (err) {                                     // put things back so they can try again
    mine.remove(); typing(false); say("chatError", err.message);
    if (pending === p) showPromptControls(p);
  }
}

function showPromptControls(p) {
  $("replyOptions").hidden = !(p.options || []).length;
  $("composer").hidden = p.kind === "checkpoint";
  $("softActions").hidden = p.kind !== "question";
}

function answer(text, tapped) {
  const p = pending;
  if (!p || !text.trim()) return;
  if (p.kind === "checkpoint") {
    return reply(p, text, { type: "checkpoint", prompt_id: p.id, choice: text === p.options[0] ? "more" : "ideas" });
  }
  return reply(p, text, { type: p.kind === "avoid" ? "avoid" : "answer", prompt_id: p.id, text: text.trim(), tapped });
}

$("composer").addEventListener("submit", (e) => { e.preventDefault(); answer($("answer").value, false); });
$("answer").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey && window.matchMedia("(pointer: fine)").matches) {
    e.preventDefault(); answer($("answer").value, false);
  }
});
$("answer").addEventListener("input", () => {     // grow with the text
  $("answer").style.height = "auto"; $("answer").style.height = `${$("answer").scrollHeight}px`;
});
$("skip").addEventListener("click", () => pending && reply(pending, "Skipped", { type: "skip", prompt_id: pending.id }, "skip"));
$("enough").addEventListener("click", () => pending && reply(pending, "That's enough", { type: "done", prompt_id: pending.id }, "skip"));

// ---- device and vibe: big choices ------------------------------------------------------------------------------------

function showChoice(p) {
  $("chooseEyebrow").textContent = p.kind === "target" ? "Where they'll open it" : "The feeling";
  $("chooseTitle").textContent = p.text;
  say("chooseError", "");
  $("chooseOptions").replaceChildren(...(p.choices || p.options.map((o) => ({ label: o, value: o }))).map((c) =>
    el("button", { type: "button", class: "option", onclick: () => pick(p, c) }, el("strong", {}, c.label),
       c.help ? el("small", {}, c.help) : null)));
  show("choose");
}

async function pick(p, c) {
  $("chooseOptions").querySelectorAll("button").forEach((b) => { b.disabled = true; });
  try {
    await act(p.kind === "target" ? { type: "target", prompt_id: p.id, choice: c.value }
                                  : { type: "vibe", prompt_id: p.id, mood: c.value });
  } catch (err) {
    say("chooseError", err.message);
    $("chooseOptions").querySelectorAll("button").forEach((b) => { b.disabled = false; });
  }
}

// ---- photos -----------------------------------------------------------------------------------------------------------

function showPhotos(prompt) {
  memories = prompt.memories || [];
  $("photosText").textContent = prompt.text;
  renderPhotos();
  show("photos");
}

function renderPhotos() {
  $("photoList").replaceChildren(...[...photos.values()].map((p) => {
    const select = el("select", { "aria-label": "Which memory is this?" },
      el("option", { value: "" }, "Which memory is this?"),
      ...memories.map((m) => el("option", { value: String(m.seq) }, m.label)),
      el("option", { value: "other" }, "Something else"));
    select.value = p.linked_answer_seq != null ? String(p.linked_answer_seq) : "";
    const caption = el("input", { placeholder: "A few words about it", maxlength: "500", "aria-label": "About this photo" });
    caption.value = p.caption || "";
    const save = () => {
      const seq = select.value && select.value !== "other" ? Number(select.value) : null;
      if (seq === null && !caption.value.trim()) return;
      act({ type: "caption", photo_id: p.id, text: caption.value.trim(), linked_answer_seq: seq })
        .catch((err) => say("photosError", err.message));
    };
    select.addEventListener("change", save);
    caption.addEventListener("change", save);
    const remove = el("button", { type: "button", class: "link", onclick: () =>
      api(`/uploads/${p.id}`, { method: "DELETE" }).catch((err) => say("photosError", err.message)) }, "Remove");
    const hints = el("div", { class: "chips suggest", id: `suggest-${p.id}` });
    fillSuggestion(hints, p, caption, select, save);
    return el("div", { class: "photo" }, el("img", { src: p.thumb_url, alt: p.caption || "Your photo" }),
              el("div", {}, select, caption, hints, remove));
  }));
  $("photoCount").textContent = String(photos.size);
  $("addPhotos").disabled = photos.size >= 15;
}

// what the photo reader suggests: chips the sender taps to use (nothing is used until they do)
function fillSuggestion(box, p, caption, select, save) {
  const s = p.suggestion;
  const chips = [];
  const used = (chip) => { chip.remove(); if (!box.querySelector("button")) box.replaceChildren(); };   // only that one
  if (s && s.caption && !caption.value.trim()) {
    const chip = el("button", { type: "button", onclick: () => { caption.value = s.caption; save(); used(chip); } },
                    `Use “${s.caption}”`);
    chips.push(chip);
  }
  if (s && s.memory_seq != null && s.memory_label && !select.value) {
    const chip = el("button", { type: "button", onclick: () => { select.value = String(s.memory_seq); save(); used(chip); } },
                    `Is it: ${s.memory_label}?`);
    chips.push(chip);
  }
  box.replaceChildren(...(chips.length ? [el("small", {}, "Suggested from the photo:"), ...chips] : []));
}

function showSuggestion(id) {   // a suggestion arrived: refresh only that photo's chips (keeps what's being typed)
  const p = photos.get(id), box = $(`suggest-${id}`);
  if (!p || !box) return;
  const card = box.parentElement;
  fillSuggestion(box, p, card.querySelector("input"), card.querySelector("select"), () => {
    card.querySelector("input").dispatchEvent(new Event("change"));
  });
}

$("addPhotos").addEventListener("click", () => $("photoInput").click());
$("photoInput").addEventListener("change", async (e) => {
  say("photosError", "");
  for (const file of e.target.files) {
    if (photos.size >= 15) break;
    const form = new FormData();
    form.append("file", file);
    try { await api("/uploads", { method: "POST", body: form }); }
    catch (err) { say("photosError", `${file.name}: ${err.message}`); }
  }
  e.target.value = "";
});
$("photosDone").addEventListener("click", async () => {
  $("photosDone").disabled = true;
  try { await act({ type: "photos_done" }); show("interview"); typing(true); }
  catch (err) { say("photosError", err.message); }
  finally { $("photosDone").disabled = false; }
});

// ---- ideas ------------------------------------------------------------------------------------------------------------

const STRUCTURE = { journey: "A journey", explore: "A place to explore", grows: "Something that grows" };

function ideaCard(c, withChoose = true) {
  const k = c.concept;
  return el("article", { class: "idea" },
    el("p", { class: "kind" }, STRUCTURE[c.structure] || c.structure),
    el("h2", {}, k.title),
    el("p", { class: "logline" }, k.logline),
    el("ol", {}, ...k.scenes.map((s) => el("li", { class: s.signature ? "peak" : "" }, s.title,
                                              el("small", {}, s.what_happens)))),
    withChoose ? el("button", { type: "button", class: "button", onclick: () => choose(c) }, "Choose this one") : null);
}

function showIdeas(status) {
  if (status !== undefined) $("ideasStatus").textContent = status;
  show("ideas");
}

function addCard(c) {
  $("cards").querySelector(".pending")?.remove();
  if ([...$("cards").children].some((x) => x.dataset.id === String(c.id))) return;
  const card = ideaCard(c);
  card.dataset.id = String(c.id);
  $("cards").append(card);
  dots();
}

function waitingCard() { $("cards").append(el("article", { class: "idea pending" }, "Imagining…")); dots(); }

function dots() {
  const n = $("cards").children.length;
  const at = Math.round($("cards").scrollLeft / Math.max(1, $("cards").clientWidth * 0.88));
  $("dots").replaceChildren(...Array.from({ length: n }, (_, i) => el("span", { class: i === at ? "on" : "" })));
}
$("cards").addEventListener("scroll", () => requestAnimationFrame(dots), { passive: true });

async function choose(c) {
  say("ideasError", "");
  try { await act({ type: "choose", concept_id: c.id }); }
  catch (err) { say("ideasError", err.message); }
}

$("moreIdeas").addEventListener("click", async () => {
  say("ideasError", "");
  try { await act({ type: "more_ideas" }); } catch (err) { say("ideasError", err.message); }
});

// ---- refining -----------------------------------------------------------------------------------------------------------

function showChosen(c, status) {
  chosen = c;
  if (!versions.some((v) => v.id === c.id)) versions.push(c);
  $("chosenCard").replaceChildren(ideaCard(c, false));
  $("versions").replaceChildren(...(versions.length > 1 ? versions.map((v) =>
    el("button", { type: "button", "aria-current": String(v.id === c.id), title: v.feedback || "the first version",
                   onclick: () => v.id !== chosen.id && act({ type: "revert", concept_id: v.id })
                     .catch((err) => say("refineError", err.message)) }, `Version ${v.version}`)) : []));
  $("tweaks").replaceChildren(...tweaks.map((t) => el("button", { type: "button", onclick: () => tweak(t, true) }, t)));
  if (status !== undefined) $("refineStatus").textContent = status;
  show("refine");
}

async function tweak(text, tapped) {
  if (!chosen || !text.trim()) return;
  say("refineError", "");
  $("refineStatus").textContent = "Changing it…";
  try { await act({ type: "feedback", concept_id: chosen.id, text: text.trim(), tapped }); $("tweakText").value = ""; }
  catch (err) { say("refineError", err.message); }
}
$("tweakForm").addEventListener("submit", (e) => { e.preventDefault(); tweak($("tweakText").value, false); });
$("backToIdeas").addEventListener("click", () => showIdeas());
$("accept").addEventListener("click", async () => {
  if (!chosen) return;
  $("accept").disabled = true;
  try { await act({ type: "accept", concept_id: chosen.id }); }
  catch (err) { say("refineError", err.message); $("accept").disabled = false; }
});

function finished() { location.href = `${base}/finish`; }

// ---- the state on load, then live events --------------------------------------------------------------------------------

function renderConcepts(c) {
  tweaks = c.tweaks || [];
  if (c.phase === "accepted") return finished();
  if (c.pending) return showPrompt(c.pending);
  $("cards").replaceChildren();
  (c.cards || []).forEach(addCard);
  if (c.phase === "generating") { if (c.cards.length < 3) waitingCard(); return showIdeas(c.text.generating); }
  if (c.phase === "presenting") { $("moreBox").hidden = false; return showIdeas(c.text.ready); }
  if (c.phase === "refining") {
    versions = c.versions || [];
    showChosen(versions.find((v) => v.id === c.chosen_id), c.working ? c.text.refining : undefined);
  }
}

async function start() {
  let s;
  try { s = await api(""); } catch { show("missing"); return; }
  if (s.stage === "building" || s.stage === "published") return finished();
  if (s.phase === "basics") { show("basics"); return listen(s.last_event_seq); }
  for (const c of s.conversation) {
    bubble(c.question, "bot");
    bubble(c.skipped ? "Skipped" : c.answer, "me", c.skipped ? "skip" : "");
  }
  for (const p of s.photos || []) photos.set(p.id, p);
  if (s.concepts) renderConcepts(s.concepts);
  else if (s.pending) showPrompt(s.pending);
  else if (s.photos_prompt) showPhotos(s.photos_prompt);
  else { show("interview"); typing(true); }
  listen(s.last_event_seq);
}

function listen(after) {
  source?.close();
  source = new EventSource(`${base}/events?after=${after}`);
  const on = (type, fn) => source.addEventListener(type, (e) => fn(JSON.parse(e.data)));
  on("question", showPrompt);
  on("message", (d) => { show("interview"); bubble(d.text, "bot"); });
  on("photos.prompt", (d) => { typing(false); showPhotos(d); });
  on("photo.added", (d) => { photos.set(d.photo.id, d.photo); renderPhotos(); });
  on("photo.removed", (d) => { photos.delete(d.photo_id); renderPhotos(); });
  on("photo.suggested", (d) => { const p = photos.get(d.photo_id); if (p) { p.suggestion = d.suggestion; showSuggestion(d.photo_id); } });
  on("photo.captioned", (d) => {
    const p = photos.get(d.photo_id);
    if (p) { p.caption = d.caption; p.linked_answer_seq = d.linked_answer_seq; }
  });
  on("intake.done", () => { typing(false); $("composer").hidden = true; $("softActions").hidden = true; });
  on("error", (d) => { typing(false); say("chatError", d.message); });
  on("concepts.generating", (d) => { $("cards").replaceChildren(); waitingCard(); $("moreBox").hidden = true; showIdeas(d.text); });
  on("concept.ready", (d) => { addCard(d.concept); if ($("cards").children.length < 3) waitingCard(); });
  on("concepts.ready", (d) => { $("cards").querySelector(".pending")?.remove(); dots(); $("moreBox").hidden = false; showIdeas(d.text); });
  on("concept.chosen", (d) => { tweaks = d.tweaks || tweaks; showChosen(d.concept, ""); });
  on("concept.refining", (d) => { $("refineStatus").textContent = d.text; });
  on("concept.updated", (d) => showChosen(d.concept, d.change_summary));
  on("concept.conflict", (d) => { $("refineStatus").textContent = d.message; });
  on("concept.accepted", finished);
}

start();
