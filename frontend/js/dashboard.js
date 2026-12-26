// The dashboard for a week, month or year. Loaded last, so it also starts the page.

const WHEN = { week: { day:"numeric", month:"short" }, month: { month:"long", year:"numeric" }, year: { year:"numeric" } };
const day = (iso, options) => new Date(iso + "T00:00").toLocaleDateString(hindi() ? "hi-IN" : "en-IN", options);
const money = n => (n < 0 ? "-" : "") + inr(Math.abs(n));

async function drawBoard() {
  const r = shown = await (await api(`/api/reports/${period}?offset=${offset}`)).json();
  document.querySelectorAll("[data-period]").forEach(b => b.setAttribute("aria-pressed", b.dataset.period === period));
  $("forward").disabled = offset === 0;
  $("when").textContent = day(r.start, WHEN[period]) + (period === "week" ? " – " + day(r.end, WHEN.week) : "");

  const figure = (label, key, cls) => {
    const box = el("div", "", cls), now = r.totals[key], before = r.previous[key];
    box.append(el("span", label), el("b", money(now)));
    if (before > 0 && now >= 0) {
      const change = Math.round((now - before) / before * 100);
      const against = offset ? T.beforePast : T.before[period];
      box.append(el("span", `${change > 0 ? "▲" : change < 0 ? "▼" : ""} ${Math.abs(change)}% ${against}`, "delta"));
    }
    return box;
  };
  $("figures").replaceChildren(figure(T.net, "net_profit"), figure(T.sales, "sales", "tile"),
    figure(T.profit, "profit", "tile"), figure(T.costs, "expenses", "tile"),
    figure(T.given, "credit_sales", "tile"), figure(T.repaid, "repayments", "tile"), figure(T.bought, "purchases", "tile"));
  $("summary").textContent = hindi() ? r.say : r.say_en;
  if (r.credit_agreed) $("figures").children[4].append(el("span", T.agreedShare(inr(r.credit_agreed)), "good"));
  $("noCost").hidden = !r.totals.sales_without_cost;
  $("noCost").textContent = T.noCost(inr(r.totals.sales_without_cost));
  $("sample").textContent = r.sample ? T.sampleOn : T.sampleOff;
  if (!r.sample) {
    const add = el("button", T.sampleAdd, "plain");
    add.onclick = async () => { add.disabled = true; await api("/api/demo/sample-year", {}); await drawBoard(); };
    $("sample").append(add);
  }

  chart("salesChart", r.buckets, [["cash_sales", "#257de0", T.cash], ["credit_sales", "#f47230", T.onCredit]], true);
  chart("profitChart", r.buckets, [["profit", "#257de0", T.profit], ["expenses", "#ee7fac", T.costs]], false);
  chart("creditChart", r.buckets, [["credit_sales", "#f47230", T.given], ["repayments", "#00b894", T.repaid]], false);

  $("makes").checked = r.makes_goods;
  $("costs").replaceChildren(r.costs.length ? table([T.costs, T.amount], [...r.costs.map(c => [named(c), money(c.amount)]),
    [T.total, money(r.totals.expenses)]]) : el("p", T.noCosts));
  $("tips").replaceChildren(...(r.tips.length ? r.tips.map(t => el("li", hindi() ? t.say : t.say_en)) : [el("li", T.noTips)]));
  $("items").replaceChildren(r.products.length ? table([T.item, T.qty, T.sales, T.profit], r.products.map(p =>
    [named(p), `${p.quantity} ${T.units[p.unit]}`, money(p.sales), p.cost_known ? money(p.profit) : T.unknown])) : el("p", T.noItems));
  $("numbers").replaceChildren(table([T.date, T.cash, T.onCredit, T.repaid, T.bought, T.profit, T.costs, T.net], r.buckets.map(b =>
    [label(b, true), ...["cash_sales", "credit_sales", "repayments", "purchases", "profit", "expenses", "net_profit"].map(k => money(b[k]))])));
}

const label = (b, full) => day(b.start, period === "year" ? { month: full ? "long" : "short" }
  : period === "week" ? { weekday:"short", ...(full && { day:"numeric", month:"short" }) } : { day:"numeric", ...(full && { month:"short" }) });

function table(head, rows) {
  const t = document.createElement("table"), top = t.createTHead().insertRow(), body = t.createTBody();
  head.forEach(h => top.append(el("th", h)));
  rows.forEach(cells => { const row = body.insertRow(); cells.forEach(c => row.append(el("td", c))); });
  return t;
}

// Columns from zero: stacked when the parts add up to one total, side by side when they do not.
function chart(id, buckets, series, stacked) {
  const W = Math.max(260, $(id).clientWidth), H = 230, left = 52, right = 6, top = 10, bottom = 26, NS = "http://www.w3.org/2000/svg";
  const sums = buckets.map(b => stacked ? series.reduce((n, [k]) => n + b[k], 0) : Math.max(...series.map(([k]) => b[k])));
  const high = Math.max(...sums, 0), low = Math.min(...sums, 0);
  const raw = (high - low || 100) / 4, power = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 5, 10].find(n => n * power >= raw) * power;
  const max = Math.max(Math.ceil(high / step) * step, step), min = Math.floor(low / step) * step;
  const y = v => top + (max - v) / (max - min) * (H - top - bottom);
  const slot = (W - left - right) / buckets.length;
  const svg = document.createElementNS(NS, "svg");
  svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
  svg.setAttribute("role", "group");
  const add = (tag, attrs, text) => {
    const e = document.createElementNS(NS, tag);
    for (const k in attrs) e.setAttribute(k, attrs[k]);
    if (text !== undefined) e.textContent = text;
    svg.append(e);
    return e;
  };
  const short = n => new Intl.NumberFormat("en-IN", { notation: max >= 10000 ? "compact" : "standard", maximumFractionDigits: 1 }).format(n);
  for (let v = min; v <= max + step / 2; v += step) {
    add("line", { x1: left, x2: W - right, y1: y(v), y2: y(v), stroke: v === 0 ? "#a08a8d" : "#f0e4e5" });
    add("text", { x: left - 8, y: y(v) + 4, "text-anchor": "end" }, "₹" + short(v));
  }
  const column = (x, w, from, to, color, rounded) => {  // Rounded only at the end away from zero.
    const a = y(from), b = y(to), dir = Math.sign(b - a), c = rounded ? Math.min(4, w / 2, Math.abs(b - a)) : 0;
    add("path", { fill: color, d: `M${x} ${a}V${b - dir * c}Q${x} ${b} ${x + c} ${b}H${x + w - c}Q${x + w} ${b} ${x + w} ${b - dir * c}V${a}Z` });
  };
  const tip = el("div", "", "tip");
  tip.hidden = true;
  const every = Math.ceil(buckets.length / (W / 40));
  buckets.forEach((b, i) => {
    const x = left + slot * i, mid = x + slot / 2;
    if (stacked) {
      const w = Math.min(24, slot - 2), parts = series.filter(([k]) => b[k]);
      let base = 0;
      parts.forEach(([k, color], n) => {
        const gap = n && Math.abs(y(base) - y(base + b[k])) > 3 ? 2 * (max - min) / (H - top - bottom) : 0;
        column(mid - w / 2, w, base + gap, base + b[k], color, n === parts.length - 1);
        base += b[k];
      });
    } else {
      const w = Math.min(12, (slot - 4) / series.length);
      series.forEach(([k, color], n) => b[k] && column(mid + (n - series.length / 2) * (w + 1), w, 0, b[k], color, true));
    }
    if (i % every === 0) add("text", { x: mid, y: H - 8, "text-anchor": "middle" }, label(b));
    const words = `${label(b, true)}\n` + series.map(([k, , name]) => `${name} ${money(b[k])}`).join("\n");
    const hit = add("rect", { class: "hit", x, y: top, width: slot, height: H - top - bottom, tabindex: 0, role: "img", "aria-label": words });
    hit.onpointerenter = hit.onfocus = () => {
      tip.textContent = words;
      tip.hidden = false;
      tip.style.left = Math.min(85, Math.max(15, mid / W * 100)) + "%";
    };
    hit.onpointerleave = hit.onblur = () => { tip.hidden = true; };
  });
  $(id).replaceChildren(svg, tip);
}

const board = () => drawBoard().catch(e => { $("summary").textContent = e.message; });
document.querySelectorAll("[data-page]").forEach(b => { b.onclick = () => openPage(b.dataset.page); });
document.querySelectorAll("[data-view]").forEach(b => b.onclick = () => {
  hush();
  document.querySelectorAll("[data-view]").forEach(x => x.setAttribute("aria-pressed", x === b));
  $("khata").hidden = b.dataset.view !== "khata";
  $("board").hidden = b.dataset.view !== "board";
  if (!$("board").hidden) board();
});
document.querySelectorAll("[data-period]").forEach(b => b.onclick = () => { hush(); period = b.dataset.period; offset = 0; board(); });
$("back").onclick = () => { hush(); offset--; board(); };
$("forward").onclick = () => { hush(); offset++; board(); };
$("read").onclick = async () => {
  hush();
  $("read").disabled = true;
  try {
    const r = await (await api(`/api/reports/${shown.period}/read?offset=${shown.offset}`, {})).json();
    $("summary").textContent = r.say;
    await speak(r.say, r.say_language, "readStatus");
  } catch (e) { $("readStatus").textContent = T.noVoice + e.message; }
  $("read").disabled = false;
};
$("costKind").onchange = costForm;
$("costForm").onsubmit = async e => {
  e.preventDefault();
  const button = $("costForm").querySelector("button"), name = $("costName").value.trim();
  button.disabled = true;  // One press, one entry.
  try {
    await api("/api/costs", { category: $("costKind").value, name: name || null,
      amount: Number($("costAmount").value), day: $("costDay").value || null });
    $("costName").value = $("costAmount").value = "";
    $("costStatus").textContent = "";
    await refresh();
    await drawBoard();
  } catch (e) { $("costStatus").textContent = e.message; }
  button.disabled = false;
};
$("makes").onchange = async e => { await api("/api/shop", { makes_goods: e.target.checked }); board(); };
$("language").onchange = async e => {
  hush();
  await api("/api/language", { language: e.target.value });
  await refresh();
  status(T.tap);
  if (!$("board").hidden) board();
};
$("reset").onclick = async () => { hush(); await api("/api/reset", {}); location.reload(); };
api("/api/session", {}).then(refresh).catch(e => status(e.message));
let width = innerWidth;
onresize = () => { if (width !== innerWidth && !$("board").hidden) { width = innerWidth; board(); } };
