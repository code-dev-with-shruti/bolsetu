// The khata and the conversation beside it: the mic, reading an entry back, asking the customer,
// and typing or correcting an entry.

const $ = id => document.getElementById(id);
const MAX_SECONDS = 12;
const inr = n => "₹" + Number(n).toLocaleString("en-IN");

let language = "hi-IN", languages = [], kinds = [], people = [], goods = [], T = TEXT.hi, period = "month", offset = 0, shown;
const hindi = () => T === TEXT.hi;
const named = x => hindi() ? x.name_hi : x.name;
let recorder, stopTimer, pendingId, saved, asking, asked, amount, seen = {}, turn = 0;
const player = new Audio();
const rupees = text => text.match(/₹[\d,]+/)?.[0];

const el = (tag, text, cls) => { const e = document.createElement(tag); e.textContent = text ?? ""; if (cls) e.className = cls; return e; };

async function api(path, body) {
  const options = body === undefined ? {} : body instanceof FormData ? { method: "POST", body }
    : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
  const res = await fetch(path, options);
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    const error = new Error(typeof err.detail === "string" ? err.detail : "Something went wrong. Please try again.");
    error.heard = err.heard;
    throw error;
  }
  return res;
}

function status(text, busy = false) { $("status").textContent = text; $("mic").disabled = busy; }

// Pictures, so that the khata can be followed without reading. An item is drawn by how it is sold.
const SPEAKER = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="M4 9.5h3.5L12 5.5v13l-4.5-4H4z" fill="currentColor"/><path d="M15.5 9q3 3 0 6M18.5 6.5q5.5 5.5 0 11"/></svg>`;
const RUPEE = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M7 5h11M7 10h11M11 5c7 0 7 9 0 9H7.5l7 6"/></svg>`;
const PENCIL = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round" aria-hidden="true"><path d="M4 20l1-5L16 4l4 4L9 19z"/></svg>`;
const COLOURS = ["#1f5fa8", "#a81530", "#14713f", "#b85c00", "#6b3fa0", "#0f7480"];
const SHAPES = {
  kg: c => `<path d="M9 11q9 3 18 0l4 18q-13 6-26 0z" fill="${c}"/><path d="M9 11q9-9 18 0-9 4-18 0z" fill="#fff" stroke="${c}" stroke-width="2"/><path d="M12 22h12" stroke="#fff" stroke-width="3"/>`,
  litre: c => `<path d="M15 3h6v7l5 5v16q-8 4-16 0V15l5-5z" fill="${c}"/><path d="M14 2h8v5h-8z" fill="#2a1518"/><path d="M10 19h16v7H10z" fill="#fff"/>`,
  packet: c => `<path d="M8 5l3-2 3 2 4-2 4 2 3-2 3 2v27l-3-2-3 2-4-2-4 2-3-2-3 2z" fill="${c}"/><circle cx="18" cy="18" r="6" fill="#fff"/>`,
  piece: c => `<path d="M5 12l13-7 13 7v14l-13 7-13-7z" fill="${c}"/><path d="M5 12l13 7 13-7M18 19v14" fill="none" stroke="#fff" stroke-width="2"/>`,
};
function picture(product, n) {
  const box = document.createElement("template");
  box.innerHTML = `<svg viewBox="0 0 36 36" aria-hidden="true">${SHAPES[product.unit](COLOURS[n % COLOURS.length])}</svg>`;
  return box.content.firstChild;
}
function face(customer, n) {
  const [first] = new Intl.Segmenter(undefined, { granularity: "grapheme" }).segment(named(customer));
  const box = el("span", first?.segment, "face");
  box.style.background = COLOURS[n % COLOURS.length];
  box.ariaHidden = "true";
  return box;
}
const scallops = from => Array.from({ length: 9 }, (_, i) => `M${i * 80 + from} 0h40v26q-20 22-40 0z`).join("");
$("awning").setAttribute("d", scallops(-20));
$("awningWhite").setAttribute("d", scallops(20));

const own = code => languages.find(l => l.code === code)?.name;

// What both people agreed on, as one slip with both names on it.
function seal(yes) {
  $("seal").hidden = !yes || !asked || !amount;
  if ($("seal").hidden) return;
  $("sealAmount").textContent = amount;
  $("sealName").textContent = customerName(asked.customer);
  $("sealMine").textContent = own(language);
  $("sealTheirs").textContent = own($("theirs").value);
  $("sealWords").textContent = $("theirs").value === language ? T.oneLanguage : T.tagline;
}

// The picture above the words: who is speaking, about how much, and who has agreed.
function scene(state, amount) {
  $("scene").dataset.state = state;
  $("scene").dataset.amount = amount ? "yes" : "no";
  $("slip").textContent = amount ?? "";
  $("shopLanguage").textContent = own(language);
  $("theirLanguage").textContent = ["ask", "agreed", "disputed"].includes(state) ? own($("theirs").value) : T.customer;
}

const KINDS = {  // What each kind of entry looks like: money going out on credit, coming back, and so on.
  credit_sale: ["#b85c00", "M12 24L24 12M14 12h10v10"], repayment: ["#14713f", "M24 12L12 24M12 14v10h10"],
  sale: ["#1f5fa8", "M12 11h12M12 16h12M17 11c6 0 6 9 0 9h-4l8 7"], add_stock: ["#6b3fa0", "M18 11v14M11 18h14"],
  expense: ["#a81530", "M11 18h14"] };
function kindOf(type) {
  const box = document.createElement("template"), [colour, path] = KINDS[type];
  box.innerHTML = `<svg viewBox="0 0 36 36" aria-hidden="true"><circle cx="18" cy="18" r="18" fill="${colour}"/><path d="${path}" fill="none" stroke="#fff" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/></svg>`;
  return box.content.firstChild;
}

// Each row says one thing in plain words. notes: smaller lines below, as [words, style].
function lines(id, rows) {
  $(id).replaceChildren(...rows.map(({ key, icon, label, value, notes = [], undone, acts = [] }) => {
    const row = el("div", "", "line" + (key in seen && seen[key] !== value ? " changed" : "") + (undone ? " undone" : ""));
    seen[key] = value;
    const words = el("div", label, "words");
    words.append(...notes.filter(Boolean).map(([text, style]) => el("small", text, style)));
    const buttons = el("div", "", "acts");
    for (const [text, action, icon, style = ""] of acts.filter(Boolean)) {
      const button = el("button", "", "hear " + style);
      button.type = "button";
      button.innerHTML = icon ?? "";
      button.append(text);
      button.onclick = action;
      buttons.append(button);
    }
    row.append(icon, words, el("b", value));
    if (buttons.children.length) row.append(buttons);
    return row;
  }));
  if (!rows.length) $(id).append(el("div", T.none, "empty"));
}

// One dialog for everything typed: money received, stock, and changes to an entry.
let editing;  // { path, page, item }
function openEditor({ title, about = "", fields, amountLabel = T.amount, path, page, amount, max, quantity, unit, note, remove }) {
  editing = { path, page, fields };
  $("editForm").reset();
  $("editTitle").textContent = title;
  $("editAbout").textContent = about;
  $("editError").textContent = "";
  $("editAmountLabel").textContent = amountLabel;
  $("editAmount").value = amount ?? "";
  $("editAmount").max = max ?? 1000000;
  $("editAmount").required = !fields.includes("item") && fields.includes("amount");
  $("editQuantity").value = quantity ?? "";
  $("editQuantity").required = fields.includes("quantity");
  $("editNote").value = note ?? "";
  $("editUnit").replaceChildren(...Object.entries(T.units).map(([code, name]) => new Option(name, code)));
  if (unit) $("editUnit").value = unit;
  $("editItem").replaceChildren(...goods.map(p => new Option(named(p), p.id)), new Option(T.newItem, ""));
  $("editRemove").hidden = !remove;
  $("editRemove").textContent = T.undoIt;
  $("editRemove").classList.remove("sure");
  $("editRemove").onclick = async () => {  // The second tap is the yes.
    if (!$("editRemove").classList.contains("sure")) {
      $("editRemove").classList.add("sure");
      return void ($("editRemove").textContent = T.surely);
    }
    $("editRemove").disabled = true;
    try {
      const asked = await (await api(remove, {})).json();
      if (asked.status !== "confirm") throw new Error(asked.say);
      $("editor").close();
      await run(T.saving, "/api/actions/confirm", { id: asked.id });
    } catch (e) { $("editError").textContent = e.message; }
    $("editRemove").disabled = false;
  };
  chooseItem();
  $("editor").showModal();
}

function chooseItem() {
  const { fields } = editing, item = goods.find(p => String(p.id) === $("editItem").value);
  const fresh = fields.includes("item") && !item;
  document.querySelectorAll("[data-field]").forEach(f => {
    f.hidden = f.dataset.field === "name" ? !fresh : f.dataset.field !== "note" && !fields.includes(f.dataset.field);
  });
  $("editName").required = fresh;
  if (fields.includes("item") && item) $("editUnit").value = item.unit;
  $("editUnit").disabled = !fresh;  // An item is always counted in the same unit.
}

function openPage(page) {
  document.querySelectorAll("[data-page]").forEach(b => {
    b.setAttribute("aria-pressed", b.dataset.page === page);
    $(b.dataset.page).hidden = b.dataset.page !== page;
  });
}

async function refresh() {
  const [s, talk] = await Promise.all(["/api/state", "/api/conversation"].map(async path => (await api(path)).json()));
  language = s.language; languages = s.languages;
  kinds = s.costs; people = s.customers; goods = s.products;
  translateScreen();
  showHistory(talk, s.recent);
  const nameOf = (rows, name) => named(rows.find(x => x.name === name) || { name, name_hi: name });
  const measure = (n, unit) => `${n} ${T.units[unit]}`;
  const owing = s.customers.filter(c => c.balance > 0);
  $("owed").textContent = inr(owing.reduce((sum, c) => sum + c.balance, 0));
  $("owedBy").textContent = T.owedBy(owing.length);
  lines("customers", s.customers.map((c, i) => ({ key: "c" + c.id, icon: face(c, i), label: named(c), value: inr(c.balance),
    order: c.balance, notes: [c.balance > 0 ? [T.owes] : [T.settled, "settled"]],
    acts: [c.balance > 0 && [T.addMoney, () => openEditor({ title: T.gotMoney, about: `${named(c)}, ${inr(c.balance)}. ${T.lessIsFine}`, fields: ["amount"],
      amountLabel: T.howMuch, amount: c.balance, max: c.balance, path: `/api/customers/${c.id}/paid`, page: "customers" }), RUPEE]] })).sort((a, b) => b.order - a.order));
  lines("products", s.products.map((p, i) => ({ key: "p" + p.id, icon: picture(p, i), label: named(p),
    value: measure(p.stock, p.unit), notes: [p.low && [T.low, "low"]] })));
  const when = new Intl.DateTimeFormat(hindi() ? "hi-IN" : "en-IN", { day:"numeric", month:"short", hour:"numeric", minute:"2-digit" });
  lines("recent", s.recent.map(t => {
    const goods = t.product && `${nameOf(s.products, t.product)} ${measure(t.quantity, t.unit)}`;
    const undone = t.status === "undone";
    const label = T.entry[t.type](t.customer && nameOf(s.customers, t.customer), goods, hindi() ? t.cost_hi : t.cost);
    return { key: "t" + t.id, icon: kindOf(t.type), undone, label,
      value: t.amount ? inr(t.amount) : "",
      notes: [[`${T.number} ${t.number}, ${when.format(new Date(t.created_at))}`], undone ? [T.undone, "disputed"] : t.customer_answer && [T[t.customer_answer], t.customer_answer],
        t.note && [`${T.note}: ${t.note}`, "said"]],
      acts: undone ? [] : [t.customer && t.customer_answer !== "agreed" && [T.askThem, () => {
        offer(t);
        $("scene").scrollIntoView({ block: "nearest" });
        toEnd();
        $("theirs").focus();
      }, SPEAKER], [T.change, () => openEditor({ title: T.change, about: label, page: "recent",
        fields: [t.product && "quantity", t.amount && "amount"].filter(Boolean), quantity: t.quantity, unit: t.unit, amount: t.amount, note: t.note,
        path: `/api/transactions/${t.id}/change`, remove: `/api/transactions/${t.id}/undo` }), PENCIL, "quiet"]] };
  }));
}

function showHistory({ messages, pending_id }, recent) {
  let last = messages.at(-1);
  $("examples").hidden = !!last;
  if (!turn && last?.speaker === "bolsetu") {  // The page was just opened: carry on where it stopped.
    const before = messages.at(-2);
    $("heard").textContent = before && before.speaker !== "bolsetu" ? before.text : "";
    theirs(before?.speaker === "customer");
    $("say").textContent = last.text;
    $("sayEn").textContent = last.text === last.text_en ? "" : last.text_en;
    $("reply").className = last.status;
    pendingId = pending_id;
    $("choice").hidden = !pending_id;
    if (pending_id) scene("confirm", rupees(last.text_en));
    if (last.status === "ask") offer(recent.find(t => t.customer && t.status === "posted" && !t.customer_answer));
  }
  // The latest exchange is shown larger below, with its buttons, so it is left out here.
  if (last?.speaker === "bolsetu" && last.text === $("say").textContent) {
    messages.pop();
    last = messages.at(-1);
    if (last && last.speaker !== "bolsetu" && last.text === $("heard").textContent) messages.pop();
  }
  const when = new Intl.DateTimeFormat(hindi() ? "hi-IN" : "en-IN", { day:"numeric", month:"short", hour:"numeric", minute:"2-digit" });
  $("history").replaceChildren(...messages.map(m => {
    const box = el("div", m.text, m.speaker);
    box.append(el("time", (m.speaker === "customer" ? T.customer + ", " : "") + when.format(new Date(m.at))));
    return box;
  }));
  toEnd();
}

const toEnd = () => { $("chat").scrollTop = $("chat").scrollHeight; };

// Whether the words on the right were the customer's.
function theirs(yes) {
  $("who").hidden = !yes;
  $("who").parentNode.classList.toggle("they", yes);
}

function costForm() {
  const kind = $("costKind").value;
  $("costKind").replaceChildren(...kinds.map(k => new Option(named(k), k.code)));
  if (kind) $("costKind").value = kind;
  $("costName").required = $("costKind").value === "other";
  $("costName").placeholder = $("costName").required ? T.costNameMust : T.costName;
  $("costAmount").placeholder = T.amount;
  $("costName").setAttribute("aria-label", T.costNameMust);
  $("costAmount").setAttribute("aria-label", T.amount);
}

const choices = ({ yes, no }) => { $("yes").lastChild.textContent = yes; $("no").lastChild.textContent = no; };

function translateScreen() {
  T = language === "hi-IN" ? TEXT.hi : TEXT.en;
  document.documentElement.lang = hindi() ? "hi" : "en";
  document.querySelectorAll("[data-t]").forEach(el => { el.textContent = T[el.dataset.t]; });
  document.querySelectorAll("[data-label]").forEach(el => el.setAttribute("aria-label", T[el.dataset.label]));
  costForm();
  $("text").placeholder = T.type;
  const mine = languages.find(l => l.code === language);
  choices(mine);
  if (!$("language").options.length) {
    $("language").append(...languages.map(l => new Option(l.name, l.code)));
    $("theirs").append(...languages.map(l => new Option(l.name, l.code)));
  }
  $("language").value = language;
  $("sceneName").textContent = T.scene;
  // Until something is said, the greeting follows the chosen language too.
  if (!turn || [TEXT.en.hello, TEXT.hi.hello].includes($("say").textContent)) {
    $("say").textContent = T.hello; $("status").textContent = T.tap; scene("idle");
  }
}

async function speak(text, spoken, where = "saying") {
  const mine = ++turn;
  try {
    const blob = await (await api("/api/speak", { text, language: spoken })).blob();
    if (mine !== turn) return;
    URL.revokeObjectURL(player.src);
    player.src = URL.createObjectURL(blob);
    player.onended = () => { $(where).textContent = ""; };
    $(where).textContent = T.speaking;
    await player.play();
  } catch (e) {
    if (mine === turn) $(where).textContent = T.noVoice + e.message;
  }
}

function hush() { turn++; player.pause(); $("saying").textContent = $("readStatus").textContent = ""; }

function show(r) {
  $("heard").textContent = r.heard ?? "";  // A tapped yes or no is already in the conversation above.
  $("say").textContent = r.say;
  $("sayEn").textContent = r.status === "ask" && hindi() ? r.say_hi : r.say === r.say_en ? "" : r.say_en;
  $("reply").className = r.status;
  pendingId = r.id;
  $("choice").hidden = r.status !== "confirm" && r.status !== "ask" && !asking;
  const t = r.transaction;
  offer(r.status === "saved" && t.customer && t.status === "posted" && t.customer_answer !== "agreed" ? t : null);
  $("undoIt").hidden = r.status !== "disputed";
  $("undoIt").onclick = () => run(T.writing, `/api/transactions/${r.transaction_id}/undo`, {});
  speak(r.say, r.say_language);
}

const customerName = name => named(people.find(c => c.name === name) || { name, name_hi: name });

// Offer to ask the customer about an entry, in the language they were last asked in.
function offer(t) {
  saved = t;
  $("bridge").hidden = !t;
  if (!t) return;
  $("bridgeText").textContent = T.bridge(customerName(t.customer));
  $("theirs").value = people.find(c => c.name === t.customer)?.language ?? $("theirs").value;
}

// While the customer is being asked, the mic and the yes and no buttons belong to them.
function whoseTurn(answered) {
  $("skip").hidden = !asking;
  theirs(!!asking || answered);
  if (asking) { choices(asking); }
  status(asking ? T.theySpeak(customerName(asking.customer)) : T.tap);
}

async function run(label, path, body) {
  hush();
  $("choice").hidden = true;
  status(label, true);
  try {
    const r = await (await api(path, body)).json();
    if (r.status === "ask") { asking = asked = r; $("heard").textContent = ""; }
    else if (r.status !== "unclear") asking = null;
    show(r);
    // Turn the khata to the page that just changed.
    if (["agreed", "disputed"].includes(r.status) || r.transaction?.status === "undone") openPage("recent");
    else if (r.status === "saved") openPage({ credit_sale: "customers", repayment: "customers", expense: "recent" }[r.transaction.type] ?? "stock");
    await refresh();
    whoseTurn(["agreed", "disputed"].includes(r.status));
    // The slip shows the entry being talked about, not the total owed.
    if (saved) amount = inr(saved.amount);
    else if (r.status === "confirm") amount = rupees(r.say_en);
    else if (!["ask", "agreed", "disputed", "unclear"].includes(r.status)) amount = null;
    scene(asking ? "ask" : r.status, amount);
    seal(r.status === "agreed");
    toEnd();
    $("scene").scrollIntoView({ block: "nearest" });
    return r;
  } catch (e) {
    if (e.heard) { $("text").value = e.heard; typing(); }  // Heard but not understood: ready to send again.
    status(e.message);
  }
}

$("mic").onclick = async () => {
  if (recorder?.state === "recording") return recorder.stop();
  hush();
  let stream;
  try { stream = await navigator.mediaDevices.getUserMedia({ audio: true }); }
  catch { return status(T.mic); }
  const chunks = [];
  recorder = new MediaRecorder(stream);
  recorder.ondataavailable = e => chunks.push(e.data);
  const started = Date.now();
  recorder.onstop = () => {
    clearTimeout(stopTimer);
    stream.getTracks().forEach(t => t.stop());
    $("mic").classList.remove("on");
    $("mic").setAttribute("aria-label", "Start speaking");
    const type = recorder.mimeType.split(";")[0] || "audio/webm";
    const form = new FormData();
    form.append("audio", new Blob(chunks, { type }), "speech." + (type.includes("mp4") ? "m4a" : "webm"));
    form.append("seconds", Math.max(1, (Date.now() - started) / 1000).toFixed(1));
    run(T.writing, asking ? `/api/transactions/${asking.transaction_id}/customer-voice` : "/api/assistant/voice", form);
  };
  recorder.start();
  stopTimer = setTimeout(() => recorder.state === "recording" && recorder.stop(), MAX_SECONDS * 1000);
  $("mic").classList.add("on");
  $("mic").setAttribute("aria-label", "Stop");
  status(T.listening);
};
$("addStock").onclick = () => openEditor({ title: T.addStock.replace("+ ", ""), fields: ["item", "quantity", "amount"], amountLabel: T.paidFor, path: "/api/stock", page: "stock" });
$("editItem").onchange = chooseItem;
$("editCancel").onclick = () => $("editor").close();
$("editor").onclick = e => { if (e.target === $("editor")) $("editor").close(); };
$("editForm").onsubmit = async e => {
  e.preventDefault();
  const button = e.submitter ?? $("editForm").querySelector(".main-button"), { path, page, fields } = editing, id = $("editItem").value;
  const item = !fields.includes("item") ? {} : id ? { product_id: Number(id) } : { name: $("editName").value, unit: $("editUnit").value };
  button.disabled = true;  // One press, one entry.
  const r = await run(T.saving, path, { ...item, note: $("editNote").value.trim(),
    ...(fields.includes("quantity") && { quantity: Number($("editQuantity").value) }),
    ...(fields.includes("amount") && { amount: Number($("editAmount").value) || null }) });
  button.disabled = false;
  if (r?.status !== "saved") return void ($("editError").textContent = r ? r.say : $("status").textContent);
  $("editor").close();
  openPage(page);
};
const theyAnswer = agreed => run(T.saving, `/api/transactions/${asking.transaction_id}/customer-answer`, { agreed });
$("yes").onclick = () => asking ? theyAnswer(true) : run(T.saving, "/api/actions/confirm", { id: pendingId });
$("no").onclick = () => asking ? theyAnswer(false) : run(T.cancelling, "/api/actions/cancel", { id: pendingId });
$("askThem").onclick = () => run(T.writing, `/api/transactions/${saved.id}/ask-customer`, { language: $("theirs").value });
$("skip").onclick = () => { hush(); asking = null; $("choice").hidden = true; whoseTurn(); scene("idle"); };
for (const text of ["Ramesh ne 500 ka udhaar liya", "5 kilo chawal becha", "Kya khatam ho raha hai?"]) {
  const button = el("button", text, "plain");
  button.type = "button";
  button.onclick = () => { $("text").value = text; $("text").focus(); typing(); };
  $("examples").append(button);
}
// One button, as in a chat: a mic while the box is empty, an arrow once there are words.
const typing = () => { $("send").hidden = !$("text").value.trim(); $("mic").hidden = !$("send").hidden; };
$("text").oninput = typing;
$("typed").onsubmit = e => {
  e.preventDefault();
  const text = $("text").value.trim();
  if (text) { asking = null; $("text").value = ""; typing(); run(T.writing, "/api/assistant/message", { text }); }
};
