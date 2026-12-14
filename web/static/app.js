startClock($("#clock"));
const ICON = {answer_questions: ["⌕", "#8e8e93"], improve_model: ["✦", "#bf5af2"], analytics: ["▥", "#ff9f0a"]};
const TONE = {ok: "var(--green)", bad: "var(--red)", info: "var(--accent)", del: "var(--purple)"};
const KIND = {email: "Email", phone_in: "Phone", pan: "PAN", aadhaar: "Aadhaar", card: "Card number", upi_id: "UPI ID", ipv4: "IP address"};
let ST = null, days = 14;

async function act(path, body, opts) {
  try {
    const r = await api(path, body, opts);
    if (r.state) render(r.state);
    if (r.message) notify("ForgetMe", r.message, r.blocked ? "var(--red)" : "var(--green)");
    return r;
  } catch (e) { notify("Something went wrong", e.message, "var(--red)"); }
}

function render(s) {
  ST = s;
  $("#mbDay").textContent = `Day ${Math.floor(s.day)}`;
  $("#dayNum").textContent = Math.floor(s.day);
  const f = s.files;
  ring($("#ring"), [{value: f.in_use, color: "#0a84ff"}, {value: f.kept_idle, color: "#ffd60a"}, {value: f.deleted, color: "#bf5af2"}],
       String(f.live), f.live === 1 ? "file held" : "files held", 112, 13);
  $("#ringLegend").innerHTML = `<span><i style="background:#0a84ff"></i>In use: <b>${f.in_use}</b></span>
     <span><i style="background:#ffd60a"></i>Kept, not used: <b>${f.kept_idle}</b></span>
     <span><i style="background:#bf5af2"></i>Deleted: <b>${f.deleted}</b></span>
     <span class="faint">${s.held_for_days == null ? "" : `Held for ${s.held_for_days} days`}</span>`;

  $("#perms").innerHTML = s.permissions.map(p => {
    const [ic, col] = ICON[p.purpose];
    const frac = p.on && p.days_total ? p.days_left / p.days_total : 0;
    const status = p.on ? `<span class="pill g">${p.days_left} days left</span>` : p.expired ? `<span class="pill o">Expired</span>` : `<span class="pill r">Off</span>`;
    return `<div class="perm"><div class="pi" style="background:${col}">${ic}</div>
      <div><div class="spread"><b>${esc(p.name)}</b>${status}</div><div class="pd">${esc(p.description)} · used ${p.times_used} time${p.times_used === 1 ? "" : "s"}</div>
      <div class="bar"><i style="width:${Math.round(frac * 100)}%;background:${frac < .25 ? "var(--orange)" : "var(--green)"}"></i></div></div>
      <label class="switch"><input type="checkbox" data-p="${p.purpose}" ${p.on ? "checked" : ""}><span></span></label></div>`;
  }).join("");

  const m = s.memory;
  if (!m) { gauge($("#gauge"), null, "–"); $("#gaugeNote").textContent = s.started ? "Appears once your listings are in use." : "Load sample files to see this."; }
  else {
    gauge($("#gauge"), Math.max(0, (m.percentile - .5) / .5), Math.round(m.percentile * 100) + "%");
    const base = m.baseline != null ? ` Before the model saw you: ${Math.round(m.baseline * 100)}%.` : "";
    $("#gaugeNote").textContent = m.source === "certificate"
      ? `After forgetting: ${Math.round(m.percentile * 100)}%, down from ${Math.round(m.before * 100)}%.${base}`
      : `Your files score higher than ${Math.round(m.percentile * 100)}% of files it never saw.${base}`;
  }

  const L = s.ledger;
  $("#lock").style.background = L.intact ? "var(--green)" : "var(--red)";
  $("#lock").textContent = L.intact ? "🔒" : "⚠";
  $("#ledgerTxt").innerHTML = L.intact ? `<b class="good">Intact</b> · ${L.events} events<br><span class="mono faint">${L.root}…</span>`
    : `<b class="bad">Tampering detected</b> at event ${L.broken_at}`;
  $("#tamperBtn").textContent = L.intact ? "Try tampering" : "Start over";

  const pc = s.personal.counts, kinds = Object.entries(pc);
  $("#piiBox").innerHTML = kinds.length ? `<div class="chips">${kinds.map(([k, v]) => `<span class="chip">${esc(KIND[k] || k)} <b>${v}</b></span>`).join("")}</div>
     ${s.personal.files.slice(0, 1).map(x => `<div class="faint" style="margin-top:4px">${esc(x.name)}: “${esc(x.preview.slice(0, 120))}…”</div>`).join("")}
     <div class="faint">Only the kinds and counts go in the ledger, never the values.</div>`
    : `<div class="faint">${s.started ? "No personal info found in your files." : "Nothing scanned yet."}</div>`;

  $("#blockedPill").style.display = s.blocked ? "" : "none";
  $("#blockedPill").textContent = `${s.blocked} blocked`;
  const mine = s.activity;
  $("#feed").innerHTML = mine.length ? mine.map(a => `<div class="feed-item ${a.tone === "bad" ? "bad" : ""}"><span class="dot" style="background:${TONE[a.tone]}"></span><span>${esc(a.text)}</span><span class="d">day ${Math.floor(a.day)}</span></div>`).join("")
    : `<div class="faint">Nothing has happened to your data yet. ${s.others} other sellers are already using ShopAI.</div>`;

  $("#files").innerHTML = s.file_list.length ? s.file_list.map(x => `<div class="file"><span class="n">${x.personal ? "⚠︎ " : ""}${esc(x.name)}</span>
      <span class="loc"><span class="on">storage</span><span class="${x.search ? "on" : ""}">search</span><span class="${x.model ? "on" : ""}">model</span></span></div>`).join("")
    : `<div class="faint">${f.deleted ? `All ${f.deleted} of your files were deleted.` : "No files yet."}</div>`;

  const c = s.certificate;
  $("#forgetBtn").disabled = f.live === 0;
  $("#forgetBtn").textContent = f.live === 0 && c ? "Forgotten" : "Forget me";
  if (c && !$("#certLink")) {
    const b = document.createElement("button"); b.className = "btn small"; b.id = "certLink"; b.textContent = "View certificate"; b.dataset.open = "w-cert";
    $("#forgetBox").append(b);
  }
  if (!c) $("#certLink")?.remove();
  if (c) renderCert(c);
  $("#startBtn").textContent = s.started ? "Start over" : "Load sample files";
}

function renderCert(c) {
  const p = c.payload, k = p.checks;
  const row = (ok, t, v) => `<div class="check"><span>${ok ? "✅" : "❌"}</span><span>${t}</span><b>${v}</b></div>`;
  $("#certBody").innerHTML = `<h2>Deleted ${p.records_deleted} files</h2>
    <p class="muted">From ${p.stores_purged.map(x => x.replace("_", " ")).join(", ")}${p.model_shards_retrained.length ? `. Only part ${p.model_shards_retrained.map(x => x + 1).join(", ")} of 5 of the model was retrained.` : "."}</p>
    ${row(k.raw_files_left === 0, "Raw files left in storage", k.raw_files_left)}
    ${row(k.index_entries_left === 0, "Entries left in the search index", k.index_entries_left)}
    ${row(k.search_probe_hits === 0, "Searching with your files' exact text finds them", k.search_probe_hits + " hits")}
    ${row(k.model_records_left === 0, "Model parts still trained on your files", k.model_records_left)}
    ${row(k.ledger_intact, "Ledger hash chain verifies", k.ledger_intact ? "yes" : "no")}
    ${k.memory_percentile_before == null ? "" : row(k.memory_percentile_after <= k.memory_percentile_before, "Model's memory of you, before → after", `${Math.round(k.memory_percentile_before * 100)}% → ${Math.round(k.memory_percentile_after * 100)}%`)}
    <p class="faint" style="margin-top:10px">Signature (HMAC-SHA256): <span class="mono">${esc(c.signature.slice(0, 32))}…</span><br>Ledger root: <span class="mono">${esc(p.ledger_root.slice(0, 32))}…</span></p>
    <div class="row" style="flex-wrap:wrap;margin-top:8px"><a class="btn primary" href="/api/certificate" download>Download certificate</a>
      <button class="btn" id="vOk">Check signature</button><button class="btn" id="vBad">Change one number and check</button></div>
    <div id="vOut" style="margin-top:10px"></div>`;
  $("#vOk").onclick = async () => { const r = await api("/api/certificate/verify", {cert: c}); $("#vOut").innerHTML = r.valid ? `<b class="good">✅ Signature valid: this certificate is unchanged.</b>` : `<b class="bad">❌ Signature check failed.</b>`; };
  $("#vBad").onclick = async () => { const fake = JSON.parse(JSON.stringify(c)); fake.payload.records_deleted += 1;
    const r = await api("/api/certificate/verify", {cert: fake});
    $("#vOut").innerHTML = r.valid ? `<b class="bad">Unexpected: edited certificate passed.</b>` : `<b class="bad">❌ Someone changed “files deleted” to ${fake.payload.records_deleted}. The signature no longer matches, so the edit is caught.</b>`; };
}

$("#perms").addEventListener("change", e => {
  const i = e.target.closest("input[data-p]"); if (!i) return;
  act("/api/permission", {purpose: i.dataset.p, on: i.checked, days});
});
$("#daysSeg").addEventListener("click", e => { const b = e.target.closest("button"); if (!b) return;
  $$("#daysSeg button").forEach(x => x.classList.toggle("on", x === b)); days = +b.dataset.d; });
$("#askForm").addEventListener("submit", async e => {
  e.preventDefault(); const q = $("#askQ").value.trim(); if (!q) return;
  const r = await act("/api/ask", {q}); if (!r) return;
  $("#askOut").innerHTML = r.blocked ? `<div class="hit bad">⛔ ${esc(r.message)}</div>`
    : r.hits.length ? r.hits.map(h => `<div class="hit"><b>${esc(h.name)}</b><div class="muted">${esc(h.snippet)}…</div></div>`).join("") : `<div class="faint">Nothing in your files matches.</div>`;
});
$("#jump").oninput = () => $("#jumpLbl").textContent = `+${$("#jump").value} days`;
$("#jumpBtn").onclick = () => act("/api/time", {days: +$("#jump").value});
$("#jobsBtn").onclick = () => act("/api/jobs", {});
$("#tamperBtn").onclick = async () => {
  if (ST && !ST.ledger.intact) { await act("/api/reset", {}); $("#askOut").innerHTML = ""; return; }
  const r = await act("/api/ledger/tamper", {});
  if (r) notify("Ledger", r.state.ledger.intact ? "The ledger still verifies." : `Caught: the hash chain breaks at event ${r.state.ledger.broken_at}.`, "var(--red)");
};
$("#forgetBtn").onclick = async () => {
  $("#forgetBtn").disabled = true; $("#forgetBtn").innerHTML = `<span class="spin"></span> Forgetting…`;
  const r = await act("/api/forget", {});
  if (r) openWin("w-cert"); else render(ST);
};
async function start() {
  if (ST && ST.started) { await act("/api/reset", {}); $("#askOut").innerHTML = ""; }
  await act("/api/samples", {});
  if (ST && !ST.permissions.some(p => p.on)) {
    await act("/api/permission", {purpose: "answer_questions", on: true, days: 30});
    await act("/api/permission", {purpose: "improve_model", on: true, days: 7});
  }
}
$("#startBtn").onclick = start;
$("#welcomeStart").onclick = start;
$("#endBtn").onclick = async () => {
  await api("/api/session", undefined, {method: "DELETE"});
  notify("Session ended", "Everything from this session was wiped from memory.");
  ST = null; $("#askOut").innerHTML = ""; render(await api("/api/state"));
};

const drop = $("#drop");
["dragover", "dragenter"].forEach(t => drop.addEventListener(t, e => { e.preventDefault(); drop.classList.add("over"); }));
["dragleave", "drop"].forEach(t => drop.addEventListener(t, e => { e.preventDefault(); drop.classList.remove("over"); }));
drop.addEventListener("drop", e => { $("#upFiles").files = e.dataTransfer.files; $("#dropTxt").textContent = `${e.dataTransfer.files.length} file(s) chosen`; });
$("#upFiles").onchange = () => $("#dropTxt").textContent = `${$("#upFiles").files.length} file(s) chosen`;
$("#upForm").addEventListener("submit", async e => {
  e.preventDefault();
  const fd = new FormData(); [...$("#upFiles").files].forEach(f => fd.append("files", f)); fd.append("text", $("#upText").value);
  const r = await act("/api/upload", fd);
  if (r) { closeWin("w-upload"); $("#upForm").reset(); $("#dropTxt").textContent = "Choose files or drop them here";
    if (!ST.permissions[0].on) notify("Tip", "Turn on Search in Permissions to ask the AI about these files."); }
});

(async () => {
  render(await api("/api/state"));
  if (!localStorage.getItem("forgetme_seen")) { openWin("w-welcome"); localStorage.setItem("forgetme_seen", "1"); }
})();
