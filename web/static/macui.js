/* macui helpers: fetch, windows, notifications, clock and small SVG charts. */
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const fmtPct = (x, d = 1) => (x == null ? "–" : (x * 100).toFixed(d) + "%");

async function api(path, body, opts = {}) {
  const init = body === undefined ? {method: opts.method || "GET"} :
    body instanceof FormData ? {method: "POST", body} :
    {method: opts.method || "POST", headers: {"content-type": "application/json"}, body: JSON.stringify(body)};
  init.credentials = "same-origin";
  const r = await fetch(path, init);
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.detail || j.error || `Request failed (${r.status})`);
  return j;
}

function openWin(id) { $("#" + id)?.classList.add("open"); }
function closeWin(id) { $("#" + id)?.classList.remove("open"); }
document.addEventListener("click", e => {
  const o = e.target.closest("[data-open]"); if (o) { openWin(o.dataset.open); return; }
  if (e.target.matches(".veil") || e.target.closest(".dots i, [data-close]")) e.target.closest(".veil")?.classList.remove("open");
});
document.addEventListener("keydown", e => { if (e.key === "Escape") $$(".veil.open").forEach(v => v.classList.remove("open")); });

function notify(title, text, color = "var(--accent)") {
  let box = $(".toasts"); if (!box) { box = document.createElement("div"); box.className = "toasts"; document.body.append(box); }
  const t = document.createElement("div"); t.className = "toast";
  t.innerHTML = `<div style="width:28px;height:28px;border-radius:7px;background:${color};flex:none"></div><div><b>${esc(title)}</b><span>${esc(text)}</span></div>`;
  box.prepend(t); setTimeout(() => t.remove(), 4200);
}

function startClock(el) {
  const tick = () => { el.textContent = new Date().toLocaleString([], {weekday: "short", hour: "numeric", minute: "2-digit"}); };
  tick(); setInterval(tick, 15000);
}

/* ring: segments [{value,color,label}] */
function ring(el, segs, centerTop = "", centerSub = "", size = 120, stroke = 14) {
  const r = (size - stroke) / 2, c = 2 * Math.PI * r, total = segs.reduce((a, s) => a + s.value, 0) || 1;
  let off = 0, arcs = "";
  for (const s of segs) {
    const len = c * s.value / total;
    if (s.value > 0) arcs += `<circle r="${r}" cx="${size/2}" cy="${size/2}" fill="none" stroke="${s.color}" stroke-width="${stroke}" stroke-linecap="round"
      stroke-dasharray="${Math.max(len - 3, 0.01)} ${c}" stroke-dashoffset="${-off}" transform="rotate(-90 ${size/2} ${size/2})" style="transition:stroke-dasharray .6s"/>`;
    off += len;
  }
  el.innerHTML = `<svg viewBox="0 0 ${size} ${size}" width="${size}" height="${size}" role="img">
    <circle r="${r}" cx="${size/2}" cy="${size/2}" fill="none" stroke="rgba(120,120,128,.18)" stroke-width="${stroke}"/>${arcs}
    <text x="50%" y="48%" text-anchor="middle" font-size="24" font-weight="700" fill="currentColor">${esc(centerTop)}</text>
    <text x="50%" y="64%" text-anchor="middle" font-size="10" fill="currentColor" opacity=".6">${esc(centerSub)}</text></svg>`;
}

/* semicircle gauge, value 0..1 */
function gauge(el, value, label = "", colors = ["#30b158", "#ffd60a", "#ff453a"]) {
  const w = 160, h = 92, r = 66, cx = 80, cy = 84;
  const pt = a => [cx + r * Math.cos(Math.PI * (1 - a)), cy - r * Math.sin(Math.PI * (1 - a))];
  const [x0, y0] = pt(0), [x1, y1] = pt(1);
  const v = value == null ? null : Math.max(0, Math.min(1, value));
  const [nx, ny] = v == null ? [cx, cy - r] : pt(v);
  el.innerHTML = `<svg viewBox="0 0 ${w} ${h}" width="100%" style="max-width:220px">
    <defs><linearGradient id="gg${el.id}" x1="0" x2="1"><stop offset="0" stop-color="${colors[0]}"/><stop offset=".5" stop-color="${colors[1]}"/><stop offset="1" stop-color="${colors[2]}"/></linearGradient></defs>
    <path d="M${x0} ${y0} A${r} ${r} 0 0 1 ${x1} ${y1}" fill="none" stroke="url(#gg${el.id})" stroke-width="12" stroke-linecap="round" opacity="${v == null ? .3 : 1}"/>
    ${v == null ? "" : `<line x1="${cx}" y1="${cy}" x2="${nx}" y2="${ny}" stroke="currentColor" stroke-width="3" stroke-linecap="round" style="transition:all .6s"/><circle cx="${cx}" cy="${cy}" r="5" fill="currentColor"/>`}
    <text x="${cx}" y="${cy - 22}" text-anchor="middle" font-size="20" font-weight="700" fill="currentColor">${esc(label)}</text></svg>`;
}

/* line chart: series [{name,color,points:[[x,y],...]}], x are labels (strings) shared by index */
function lineChart(el, labels, series, {yFmt = v => v.toFixed(2), zero = true, height = 180} = {}) {
  const W = Math.max(el.clientWidth || 320, 240), H = height, P = {l: 44, r: 10, t: 10, b: 22};
  const ys = series.flatMap(s => s.values.filter(v => v != null));
  let lo = Math.min(...ys, zero ? 0 : Infinity), hi = Math.max(...ys, zero ? 0 : -Infinity);
  if (lo === hi) { lo -= 1; hi += 1; }
  const pad = (hi - lo) * .08; lo -= pad; hi += pad;
  const X = i => P.l + (W - P.l - P.r) * (labels.length < 2 ? .5 : i / (labels.length - 1));
  const Y = v => P.t + (H - P.t - P.b) * (1 - (v - lo) / (hi - lo));
  const ticks = 4; let grid = "";
  for (let k = 0; k <= ticks; k++) { const v = lo + (hi - lo) * k / ticks; grid += `<line x1="${P.l}" x2="${W - P.r}" y1="${Y(v)}" y2="${Y(v)}" stroke="currentColor" opacity=".08"/><text x="${P.l - 6}" y="${Y(v) + 4}" text-anchor="end" font-size="10" fill="currentColor" opacity=".55">${esc(yFmt(v))}</text>`; }
  if (zero && lo < 0 && hi > 0) grid += `<line x1="${P.l}" x2="${W - P.r}" y1="${Y(0)}" y2="${Y(0)}" stroke="currentColor" opacity=".3" stroke-dasharray="3 3"/>`;
  const step = Math.max(1, Math.ceil(labels.length / 5));
  let xl = ""; labels.forEach((l, i) => { if (i % step === 0 || i === labels.length - 1) xl += `<text x="${X(i)}" y="${H - 5}" text-anchor="middle" font-size="10" fill="currentColor" opacity=".55">${esc(l)}</text>`; });
  const paths = series.map(s => `<path d="${s.values.map((v, i) => v == null ? "" : `${i ? "L" : "M"}${X(i).toFixed(1)} ${Y(v).toFixed(1)}`).join("")}" fill="none" stroke="${s.color}" stroke-width="${s.width || 2.2}" stroke-linejoin="round" stroke-linecap="round" ${s.dash ? `stroke-dasharray="${s.dash}"` : ""}/>`).join("");
  el.innerHTML = `<svg viewBox="0 0 ${W} ${H}" height="${H}">${grid}${xl}${paths}<line class="hair" y1="${P.t}" y2="${H - P.b}" stroke="currentColor" opacity="0"/></svg><div class="tip"></div>`;
  const svg = $("svg", el), tip = $(".tip", el), hair = $(".hair", el);
  svg.addEventListener("mousemove", e => {
    const b = svg.getBoundingClientRect(), x = (e.clientX - b.left) * W / b.width;
    const i = Math.max(0, Math.min(labels.length - 1, Math.round((x - P.l) / (W - P.l - P.r) * (labels.length - 1))));
    hair.setAttribute("x1", X(i)); hair.setAttribute("x2", X(i)); hair.setAttribute("opacity", ".25");
    tip.style.display = "block";
    tip.innerHTML = `<b>${esc(labels[i])}</b><br>` + series.map(s => `<span style="color:${s.color}">●</span> ${esc(s.name)}: ${s.values[i] == null ? "–" : esc(yFmt(s.values[i]))}`).join("<br>");
    const left = (X(i) / W) * b.width; tip.style.left = Math.min(left + 12, b.width - tip.offsetWidth - 4) + "px"; tip.style.top = "6px";
  });
  svg.addEventListener("mouseleave", () => { tip.style.display = "none"; hair.setAttribute("opacity", "0"); });
}

/* horizontal bars: items [{label,value,color,note}] */
function hbars(el, items, {max, fmt = v => v, marker} = {}) {
  const m = max ?? Math.max(...items.map(i => i.value), 1e-9);
  el.innerHTML = items.map(i => `<div style="margin:5px 0">
     <div class="spread" style="font-size:12px"><span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(i.label)}</span><b>${esc(fmt(i.value))}</b></div>
     <div class="bar" style="position:relative"><i style="width:${Math.max(0, Math.min(100, 100 * i.value / m))}%;background:${i.color || "var(--accent)"}"></i>
     ${marker != null ? `<span style="position:absolute;top:-2px;bottom:-2px;left:${100 * marker / m}%;width:2px;background:currentColor;opacity:.45"></span>` : ""}</div></div>`).join("");
}
