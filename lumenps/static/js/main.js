import { api, url, ApiError } from './api.js';
import { Viewer } from './viewer.js';

const $ = (q, el = document) => el.querySelector(q);
const $$ = (q, el = document) => [...el.querySelectorAll(q)];
const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
const icon = (n, cls = '') => `<svg class="i ${cls}" viewBox="0 0 24 24" aria-hidden="true"><use href="#i-${n}"/></svg>`;
const roles = m => Array.from({ length: m.scan_count }, (_, i) => 'k' + i);
const every = m => m.scan_count === 4 ? 'four' : 'eight';
const perSide = m => m.double_sided ? 4 : m.scan_count, step = m => 360 / perSide(m);
const base = (m, k) => k - k % perSide(m);
const groups = m => m.double_sided ? [0, 4] : [0];
const main = $('#main');

const S = { list: null, m: null, view: 'scans', job: null, schema: [], scanner: null, map: 'relight', subject: 0, log: [], q: '' };
let viewer = null, poll = 0, light = null;

// ---- small helpers -------------------------------------------------------
function say(text) { const el = $('#announce'); el.textContent = ''; requestAnimationFrame(() => el.textContent = text); }
function toast(text, kind = 'info') {
  const el = document.createElement('div');
  el.className = 'toast ' + kind;
  el.innerHTML = `${icon(kind === 'error' ? 'warn' : kind === 'ok' ? 'check' : 'info')}<span>${esc(text)}</span><button class="icon-btn small" type="button" aria-label="Dismiss">${icon('close')}</button>`;
  const box = $('#toasts'); box.append(el);
  while (box.children.length > 3) box.firstChild.remove();
  let t; const go = () => t = setTimeout(close, kind === 'error' ? 9000 : 4500);
  const close = () => { clearTimeout(t); el.classList.add('out'); setTimeout(() => el.remove(), 160); };
  el.onpointerenter = () => clearTimeout(t); el.onpointerleave = go; el.onfocusin = () => clearTimeout(t);
  $('button', el).onclick = close; go();
}
async function attempt(fn, button) {
  if (button) { button.disabled = true; button.setAttribute('aria-busy', 'true'); }
  try { return await fn(); }
  catch (e) { toast(e instanceof ApiError ? e.message : 'Something went wrong. Reload the page and try again.', 'error'); if (!(e instanceof ApiError)) console.error(e); }
  finally { if (button?.isConnected) { button.disabled = false; button.removeAttribute('aria-busy'); } }
}
function confirmBox(title, text, yes, danger = true) {
  const d = $('#confirm');
  $('#confirm-title').textContent = title; $('#confirm-text').textContent = text;
  const b = $('#confirm-yes'); b.textContent = yes; b.className = 'btn ' + (danger ? 'btn-danger' : 'btn-main');
  d.returnValue = 'no'; d.showModal();
  return new Promise(ok => d.addEventListener('close', () => ok(d.returnValue === 'yes'), { once: true }));
}
const when = iso => {
  const d = new Date(iso); if (isNaN(d)) return '';
  const days = Math.floor((new Date().setHours(0, 0, 0, 0) - new Date(d).setHours(0, 0, 0, 0)) / 864e5);
  return days <= 0 ? 'Today' : days === 1 ? 'Yesterday' : d.toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: d.getFullYear() === new Date().getFullYear() ? undefined : 'numeric' });
};
const bytes = n => n > 1e9 ? (n / 1e9).toFixed(1) + ' GB' : n > 1e6 ? (n / 1e6).toFixed(n < 1e7 ? 1 : 0) + ' MB' : Math.max(1, Math.round(n / 1e3)) + ' KB';
const clock = s => s < 60 ? `${Math.round(s)} s` : `${Math.floor(s / 60)} min ${Math.round(s % 60)} s`;
const count = m => roles(m).filter(r => m.scans[r]).length;
const busy = () => S.job?.status === 'running';

// ---- routing -------------------------------------------------------------
async function route() {
  const [, id, view] = location.hash.match(/^#\/s\/([^/]+)(?:\/(\w+))?/) || [];
  document.body.classList.toggle('in-session', !!id);
  if (!id) { leave(); S.m = null; renderList(); renderHome(); return; }
  if (S.m?.id !== id) {
    leave(); S.m = null; S.job = null; S.log = []; S.subject = 0; S.pick = null;
    main.innerHTML = '<div class="empty"><p class="dim">Opening…</p></div>';
    try { S.m = await api.get(id); }
    catch (e) { main.innerHTML = `<div class="empty"><h1>${esc(e.message)}</h1><a class="btn" href="#/">Back to library</a></div>`; return; }
    if (!location.hash.includes(id)) return;
    S.job = await api.job(id).catch(() => null);
    S.log = S.job?.log || [];
    if (busy()) watch();
  }
  const ready = S.m.result && count(S.m) === S.m.scan_count;
  S.view = view || (ready || S.job?.kind === 'process' && busy() ? 'maps' : 'scans');
  renderList(); renderSession();
}
function leave() { clearTimeout(poll); poll = 0; dropViewer(); }
function dropViewer() { viewer?.dispose(); viewer = null; }
const go = (id, view) => { const h = `#/s/${id}${view ? '/' + view : ''}`; if (location.hash === h) route(); else location.hash = h; };

// ---- library -------------------------------------------------------------
async function refreshList() { const l = await attempt(() => api.list()); if (l) { S.list = l; renderList(); if (!S.m && !location.hash.includes('/s/')) renderHome(); } }
function stateText(m) {
  if (m.busy) return 'working…';
  if (m.result && count(m) === m.scan_count) return m.result.double_sided ? 'both sides ready' : m.result.subjects.length > 1 ? `${m.result.subjects.length} subjects ready` : 'maps ready';
  if (m.outdated) return 'old maps';
  const n = count(m); return n === m.scan_count ? problem(m) ? 'needs a rescan' : 'ready to build' : `${n} of ${m.scan_count} scans`;
}
function renderList() {
  const nav = $('#list');
  if (!S.list) { nav.innerHTML = '<div class="skeleton"></div>'.repeat(4); return; }
  $('#search-box').hidden = S.list.length < 7;
  const q = S.q.trim().toLowerCase(), l = S.list.filter(m => m.name.toLowerCase().includes(q));
  nav.innerHTML = l.length ? `<ul>${l.map(m => `<li><a href="#/s/${m.id}" class="item" ${S.m?.id === m.id ? 'aria-current="page"' : ''}>
      <span class="thumb">${m.scans.k0 ? `<img src="${url.scan(m, 'k0', 128)}" alt="" loading="lazy" decoding="async">` : icon('scan')}</span>
      <span class="item-text"><b title="${esc(m.name)}">${esc(m.name)}</b><small>${when(m.created)}, ${esc(stateText(m))}</small></span></a></li>`).join('')}</ul>`
    : `<p class="dim pad">${q ? 'No match.' : 'Your scans will appear here.'}</p>`;
}
function renderHome() {
  document.title = 'LUMEN-PS';
  main.innerHTML = `<div class="empty">
    <div class="turns" aria-hidden="true">${[0, 90, 180, 270].map(a => `<span class="glass"><i style="transform:rotate(${a}deg)"></i></span>`).join('')}</div>
    <h1>Scan four times, get the surface</h1>
    <p>Lay something flat on the scanner and scan it. Turn it a quarter turn and scan again until you have four. LUMEN-PS works out the relief, height, colour and outline. For shiny or very bumpy subjects you can use eight scans instead.</p>
    <div class="row"><button class="btn btn-main" type="button" data-do="new">${icon('plus')}New scan</button></div></div>`;
}
async function newSession(button) {
  const m = await attempt(() => api.create('Untitled'), button); if (!m) return;
  S.m = null; S.list = [m, ...(S.list || [])];
  location.hash = `#/s/${m.id}/scans`;
  const t = setInterval(() => { const n = $('#name'); if (n) { clearInterval(t); n.focus(); n.select(); } }, 30);
  setTimeout(() => clearInterval(t), 3000);
}

// ---- scanner -------------------------------------------------------------
async function checkScanner(quiet) {
  const el = $('#scanner'); if (quiet !== true) el.innerHTML = `<span class="dot wait"></span><span>Looking for a scanner…</span>`;
  const s = await api.scanner().catch(e => ({ connected: false, note: e.message, dpi: [] })), before = S.scanner;
  if (quiet === true && s.connected === before?.connected && s.note === before?.note && s.busy === before?.busy) return;
  showScanner(s);
}
function showScanner(s) {
  const el = $('#scanner'), several = !s.busy && s.devices?.length > 1;
  S.scanner = s;
  el.innerHTML = `<span class="dot ${s.connected ? 'on' : ''}"></span><span class="grow">${several ? `<select id="c-scanner" aria-label="Scanner to use">${s.devices.map(d => `<option value="${esc(d.id)}" ${d.id === s.id ? 'selected' : ''}>${esc(d.name)}</option>`).join('')}</select>` : `<b>${s.connected ? esc(s.busy ? 'Scanning' : s.name) : 'No scanner'}</b>`}${s.connected ? '' : `<small>${esc(s.note.replace(/^No scanner found\. /, ''))}</small>`}</span>
    <button class="icon-btn small" type="button" data-do="scanner" aria-label="Check the scanner again">${icon('turn')}</button>`;
  if (several) $('#c-scanner').onchange = async e => showScanner(await attempt(() => api.chooseScanner(e.target.value), e.target) || S.scanner);
  if (S.m && S.view === 'scans') renderScans();
}
let looking = false;                // notices a scanner that is switched on later
setInterval(async () => {
  if (looking || document.hidden || busy() || !S.scanner || (S.scanner.connected && !S.scanner.busy)) return;
  looking = true; try { await checkScanner(true); } finally { looking = false; }
}, 6000);

// ---- session shell -------------------------------------------------------
function renderSession() {
  const m = S.m; document.title = `${m.name}, LUMEN-PS`;
  const tab = (id, label, extra = '') => `<button role="tab" type="button" id="tab-${id}" aria-controls="panel" aria-selected="${S.view === id}" tabindex="${S.view === id ? 0 : -1}" data-tab="${id}">${label}${extra}</button>`;
  dropViewer();
  main.innerHTML = `<header class="bar">
      <a class="icon-btn back" href="#/" aria-label="Back to library">${icon('back')}</a>
      <h1 class="sr">${esc(m.name)}</h1>
      <input id="name" class="name" value="${esc(m.name)}" maxlength="80" aria-label="Name" autocomplete="off" spellcheck="false">
      <div class="tabs" role="tablist" aria-label="View">${tab('scans', 'Scans', `<span class="n">${count(m)}/${m.scan_count}</span>`)}${tab('maps', 'Maps')}</div>
      <div class="menu-wrap"><button class="icon-btn" id="more" type="button" aria-label="More actions" popovertarget="menu">${icon('more')}</button>
        <div id="menu" popover class="menu">
          <button type="button" data-do="reveal">${icon('folder')}Open folder</button>
          <button type="button" data-do="delete" class="bad">${icon('trash')}Delete</button></div></div>
    </header>
    <div id="job"></div>
    <section id="panel" class="panel ${S.view}" role="tabpanel" aria-labelledby="tab-${S.view}"></section>`;
  const name = $('#name');
  const commit = async () => {
    const v = name.value.trim(); if (!v) { name.value = S.m.name; return; } if (v === S.m.name) return;
    const r = await attempt(() => api.update(m.id, { name: v }));
    if (r && S.m?.id === r.id) { S.m = r; document.title = `${r.name}, LUMEN-PS`; refreshList(); } else name.value = S.m.name;
  };
  name.onblur = commit;
  name.onkeydown = e => { if (e.key === 'Enter') name.blur(); if (e.key === 'Escape') { name.value = S.m.name; name.blur(); } };
  $('#menu').addEventListener('toggle', e => {
    if (e.newState !== 'open') return;
    const b = $('#more').getBoundingClientRect(), p = $('#menu');
    p.style.top = b.bottom + 6 + 'px'; p.style.left = Math.max(8, b.right - p.offsetWidth) + 'px';
  });
  renderJob(); S.view === 'scans' ? renderScans() : renderMaps();
}

// ---- progress ------------------------------------------------------------
function renderJob() {
  const el = $('#job'); if (!el) return; const j = S.job;
  if (busy()) {
    if (!$('.job', el)) {
      el.innerHTML = `<div class="job"><div class="job-text"><b></b><span class="dim num"></span></div>
        <div class="track" role="progressbar" aria-label="Progress" aria-valuemin="0" aria-valuemax="100"><i></i></div>
        <button class="btn" type="button" data-do="cancel">Cancel</button></div>`;
    }
    $('b', el).textContent = j.stage; $('.num', el).textContent = clock(j.elapsed);
    $('.track i', el).style.transform = `scaleX(${Math.max(0.01, j.progress)})`;
    $('.track', el).setAttribute('aria-valuenow', Math.round(j.progress * 100));
    $('.track', el).classList.toggle('pulse', j.kind === 'scan');
  } else if (j?.status === 'error') {
    el.innerHTML = `<div class="note error" role="alert">${icon('warn')}<div><b>${j.kind === 'scan' ? 'The scan did not finish.' : 'The maps could not be built.'}</b> ${esc(j.error)}
      ${S.log.length ? `<details><summary>Details</summary><pre>${esc(S.log.slice(-60).join('\n'))}</pre></details>` : ''}</div>
      <button class="icon-btn small" type="button" data-do="dismiss" aria-label="Dismiss">${icon('close')}</button></div>`;
  } else el.innerHTML = '';
}
function watch() { clearTimeout(poll); poll = setTimeout(tick, 350); }
let lastStage = '';
async function tick() {
  const id = S.m?.id; if (!id) return;
  try {
    const j = await api.job(id, S.log.length); if (S.m?.id !== id) return;
    S.log.push(...(j.log || [])); S.job = j;
    if (j.status === 'running') {
      const stage = j.stage.replace(/:.*/, ''); if (stage !== lastStage) say(lastStage = stage);
      renderJob(); return watch();
    }
    S.m = await api.get(id); refreshList();
    if (j.kind === 'scan') checkScanner();
    if (j.status === 'done') {
      if (j.kind === 'process') { S.subject = 0; toast('Maps are ready.', 'ok'); }
      else {
        const c = S.m.checks?.[j.role], next = roles(S.m).find(r => !S.m.scans[r]);
        say(c?.versus?.[0] || c?.messages?.[0] || (S.m.double_sided && next === 'k4' ? 'Front complete. Flip the leaf over.'
          : next ? 'Scan saved. Turn the subject.' : `All ${every(S.m)} scans saved.`));
      }
      if (j.kind === 'process' && S.view !== 'maps') return go(id, 'maps');
    } else if (j.status === 'cancelled') toast(j.kind === 'scan' ? 'Scan cancelled. Earlier scans are untouched.' : 'Cancelled. Earlier maps are untouched.');
    renderSession();
  } catch (e) { if (e.offline) { S.job = { status: 'error', kind: S.job?.kind, error: e.message }; renderJob(); } else watch(); }
}
async function start(fn, button) {
  const j = await attempt(fn, button); if (!j) return;
  S.job = j; S.log = []; lastStage = ''; S.pick = null;
  renderSession(); refreshList(); watch();
}

// ---- scans ---------------------------------------------------------------
const norm = a => ((a + 180) % 360 + 360) % 360 - 180;
const angle = (m, k) => { const r = 'k' + k; return !m.scans[r] ? null : k === base(m, k) ? 0 : m.checks?.[r]?.turn ?? null; };
function clashes(m) {              // scans that show the subject at the same angle
  const t = roles(m).map((r, k) => angle(m, k)), near = perSide(m) === 4 ? 45 : 20, out = {};
  t.forEach((a, i) => t.forEach((b, j) => { if (j >= base(m, i) && j < i && a !== null && b !== null && Math.abs(norm(a - b)) < near) out['k' + i] = j + 1; }));
  return out;
}
function problem(m) {              // the first scan worth a second look; the user decides
  for (const start of groups(m)) {
    const over = roles(m).slice(start, start + perSide(m)).filter(r => m.scans[r] && m.checks?.[r]?.over);
    if (over.length) return { role: over.length > 1 ? 'k' + start : over[0], roles: over, kind: 'over' };
  }
  const clash = Object.entries(clashes(m))[0];
  return clash ? { role: clash[0], roles: [clash[0]], twin: clash[1], kind: 'angle' } : null;
}
const plan = (m, redo = -1) => groups(m).flatMap(start => sidePlan(m, start, redo));
function sidePlan(m, start, redo) {
  const s = step(m), slots = roles(m).slice(start, start + perSide(m));
  const at = slots.map((r, k) => start + k === redo ? null : angle(m, start + k)), first = at.find((a, k) => k && a !== null);
  const way = first == null || (first > 0 && first < 135) ? 1 : -1;  // clockwise until a turn is measured
  const done = at.map((a, k) => a !== null || start + k !== redo && !!m.scans[slots[k]]);
  let last = 0;
  at[0] ??= 0;
  at.forEach((a, k) => {
    if (a === null && !done[k]) {
      const taken = at.filter(b => b !== null), next = slots.map((_, i) => last + way * s * (i + 1));
      at[k] = next.find(b => taken.every(c => Math.abs(norm(b - c)) > s / 2)) ?? last + way * s;
    }
    last = at[k] ?? last + way * s;
  });
  return at.map(a => a === null ? null : { shown: norm(a), turned: Math.round(((way * a) % 360 + 360) % 360) % 360 });
}
const freeTurn = (m, k) => k ? plan(m, k)[k].shown : 0;

function leafGuide(turn) {
  return `<svg class="leaf-guide" viewBox="0 0 100 100" aria-hidden="true" style="transform:rotate(${turn}deg)">
    <use href="#i-leaf"/>
  </svg>`;
}

function guide(m, k) {
  const start = base(m, k), ref = 'k' + start;
  const other = roles(m).slice(start, start + perSide(m)).find(r => r !== ref && m.scans[r]);
  const from = m.scans[ref] && (k !== start || !other) ? ref : other;
  const turn = freeTurn(m, k) - (m.checks?.[from]?.turn ?? 0);
  if (from) return `<img src="${url.scan(m, from, 500)}" alt="" style="transform:rotate(${turn}deg)">`;
  if (start && m.scans.k0) return `<img src="${url.scan(m, 'k0', 500)}" alt="" style="transform:rotate(${turn}deg) scaleX(-1)">`;
  return leafGuide(turn);
}
function renderScans() {
  const m = S.m, el = $('#panel'); if (!el) return;
  const clash = clashes(m), can = S.scanner?.connected, next = roles(m).find(r => !m.scans[r]), want = plan(m);
  const working = busy() ? S.job.role : null, pick = picked(m);
  const slot = (r, k) => {
    const c = m.checks?.[r], has = m.scans[r], msgs = [...(c?.versus || []), ...(c?.messages || [])];
    if (clash[r] && !msgs.some(t => /same angle/i.test(t))) msgs.unshift(`Might be the same angle as scan ${clash[r]}.`);
    const src = m.capture_sources?.[r] === 'imported' ? 'Imported' : 'Scanned';
    return `<li class="slot ${has ? '' : 'blank'} ${working === r ? 'working' : ''}" data-role="${r}">
      <button class="shot" type="button" data-do="pick" data-role="${r}" aria-pressed="${pick === r}" aria-label="Choose scan ${k + 1}${m.double_sided ? k < 4 ? ', front' : ', back' : ''}" title="${pick === r ? 'Chosen' : has ? `Redo scan ${k + 1}` : `Scan this one`}" ${busy() ? 'disabled' : ''}>${has ? `<img src="${url.scan(m, r, 700)}" alt="Scan ${k + 1} of ${esc(m.name)}" decoding="async">` : `<span class="guide dim">${leafGuide(want[k].shown)}<span>${working === r ? 'Scanning…' : r === (pick || next) ? 'Next' : 'Choose'}</span></span>`}</button>
      <div class="slot-foot"><div class="grow"><b>Scan ${k + 1}</b><small class="num">${has ? `${src}${m.capture_dpis?.[r] ? `, ${m.capture_dpis[r]} dpi` : ''}${k && c?.turn != null ? `, turned ${want[k].turned}°` : ''}` : k !== base(m, k) ? `${want[k].turned}° from scan ${base(m, k) + 1}` : k ? 'Flip over' : 'Any angle'}</small></div>
        ${busy() ? '' : has ? `<button class="icon-btn small" type="button" data-do="rescan" data-role="${r}" aria-label="Scan ${k + 1} again" title="Scan again" ${can ? '' : 'disabled'}>${icon('turn')}</button>
          <button class="icon-btn small" type="button" data-do="unscan" data-role="${r}" aria-label="Remove scan ${k + 1}" title="Remove">${icon('trash')}</button>`
        : `<label class="icon-btn small" title="Import a file"><input type="file" class="sr" accept="image/png,image/tiff,image/jpeg,image/bmp" data-import="${r}" aria-label="Import scan ${k + 1} from a file">${icon('file')}</label>`}</div>
      ${msgs.length ? `<p class="flag">${icon('warn')}<span class="grow">${msgs.map(esc).join(' ')}</span>${busy() ? '' : `<button type="button" data-do="keep" data-role="${r}" aria-label="Ignore the note on scan ${k + 1}">Ignore</button>`}</p>` : ''}</li>`;
  };
  const gallery = groups(m).map(start => {
    const side = start ? 'back' : 'front', slots = roles(m).slice(start, start + perSide(m));
    const filled = slots.filter(r => m.scans[r]).length;
    const heading = m.double_sided ? `<div class="row side-heading">
      <h3 class="grow">${start ? 'Back' : 'Front'} <span class="dim small">${filled} of 4</span></h3>
      ${filled < 4 && !busy() ? `<label class="btn"><input type="file" class="sr" multiple accept="image/png,image/tiff,image/jpeg,image/bmp" data-import="${side}">${icon('file')}Import ${side}</label>` : ''}</div>` : '';
    return `<section class="scan-set" data-side="${side}">${heading}<ol class="slots" start="${start + 1}">${slots.map((r, i) => slot(r, start + i)).join('')}</ol></section>`;
  }).join('');
  el.innerHTML = `<div class="scan-main">${leadBox()}${gallery}</div>
    <aside class="side" aria-label="Settings">${captureForm()}${optionsForm()}</aside>`;
  bindSettings(el);
}
function jump(m, i) {              // how far to turn from the scan before
  const at = plan(m), d = Math.round(Math.abs(norm(at[i].shown - (at[i - 1]?.shown ?? 0))) / step(m)) * step(m);
  return { 45: 'an eighth of a turn', 90: 'a quarter turn', 180: 'half a turn' }[d] || 'until it looks like this';
}
const picked = m => !busy() && roles(m).includes(S.pick) ? S.pick : null;
function pickBox(m, role) {        // one scan chosen by hand; the others are left alone
  const k = roles(m).indexOf(role), has = m.scans[role], can = S.scanner?.connected, other = roles(m).find(r => r !== role && m.scans[r]);
  return `<div class="lead"><div class="place" aria-hidden="true">${guide(m, k)}</div>
    <div class="lead-text"><h2>${has ? 'Redo' : 'Do'} scan ${k + 1}${m.double_sided ? k < 4 ? ' · Front' : ' · Back' : ''}</h2>
      <p>${m.double_sided ? `Place the ${k < 4 ? 'front' : 'back'} against the glass. ` : 'Lay the subject down so it comes out roughly like this. '}${has ? `Only scan ${k + 1} is replaced` : `Only scan ${k + 1} is added`}. ${other ? 'Your other scans stay as they are.' : ''}${m.result ? ' The maps will need building again.' : ''}</p>
      <div class="row"><button class="btn btn-main big" type="button" data-do="scan" data-role="${role}" ${can ? '' : 'disabled'}>${icon('scan')}Scan ${k + 1}${has ? ' again' : ''}</button>
        <label class="btn"><input type="file" class="sr" accept="image/png,image/tiff,image/jpeg,image/bmp" data-import="${role}">${icon('file')}Import a file</label>
        <button class="btn" type="button" data-do="pick" data-role="">Cancel</button></div>
      ${can || !S.scanner ? '' : `<p class="dim small">${esc(S.scanner.note)}</p>`}</div></div>`;
}
function leadBox() {                // what to do next
  if (picked(S.m)) return pickBox(S.m, S.pick);
  const m = S.m, next = roles(m).find(r => !m.scans[r]), n = count(m), i = roles(m).indexOf(next), can = S.scanner?.connected;
  const bad = problem(m), changed = differs();
  if (bad) {                        // advice only: keeping the scan is as easy as redoing it
    const again = bad.role, k = roles(m).indexOf(again), over = bad.kind === 'over', off = busy() ? 'disabled' : '';
    return `<div class="lead"><div class="place" aria-hidden="true">${guide(m, k)}</div>
      <div class="lead-text"><h2>${over ? `Scan ${k + 1} might show the other side` : `Scan ${k + 1} might repeat the angle of scan ${bad.twin}`}</h2>
        <p>${over ? 'This is a guess and can be wrong. If the same side faced down, keep the scan and go on. If not, turn the subject over so it comes out roughly like this and scan it again.' : 'This is a guess and can be wrong. If you did turn the subject, keep the scan and go on. If not, turn it so it comes out roughly like this and scan it again.'}</p>
        <div class="row"><button class="btn btn-main big" type="button" data-do="keep" data-role="${bad.roles.join()}" ${off}>${n < m.scan_count ? 'Keep it and go on' : 'Keep it'}</button>
          <button class="btn big" type="button" data-do="rescan" data-role="${again}" ${busy() || !can ? 'disabled' : ''}>${icon('scan')}Redo scan ${k + 1}</button></div></div></div>`;
  }
  if (next) {
    const side = i < 4 ? 'front' : 'back';
    const missing = m.double_sided && roles(m).slice(i + 1).some(r => m.scans[r]);
    const flip = m.double_sided && i === 4 && !missing;
    const title = missing ? `Scan ${i + 1} is missing · ${i < 4 ? 'Front' : 'Back'}`
      : flip ? 'Flip the leaf over' : !n && m.double_sided ? 'Place the front of one leaf against the glass'
      : !n ? 'Lay your subject face down on the glass' : !i ? 'Scan 1 is missing' : `Turn it ${jump(m, i)}`;
    const help = missing ? `Place the ${side} against the glass. Match the missing angle, or import the missing file.`
      : flip ? 'Put the back against the glass. Start at any angle and take four scans, turning the leaf a quarter turn between scans.'
      : !n && m.double_sided ? 'Start at any angle. Turn the leaf a quarter turn between scans. After four scans, flip it over for four more. For a single import, number the front files first.'
      : !n ? 'Leave a finger-width of space around it and close the lid. Several small items at once are fine with the same gap between them.'
      : !i ? 'Put the subject back at its first angle.' : `Turn it the same way each time. Scan ${i + 1} should come out roughly like this. A few degrees off is fine.`;
    return `<div class="lead">
      <div class="place" aria-hidden="true">${guide(m, i)}</div>
      <div class="lead-text"><h2>${title}</h2><p>${help}</p>
        <div class="row"><button class="btn btn-main big" type="button" data-do="scan" data-role="${next}" ${busy() || !can ? 'disabled' : ''}>${icon('scan')}Scan ${i + 1} of ${m.scan_count}</button>
          <label class="btn ${busy() ? 'off' : ''}"><input type="file" class="sr" multiple accept="image/png,image/tiff,image/jpeg,image/bmp" data-import="all" ${busy() ? 'disabled' : ''}>${icon('file')}Import files</label></div>
        ${can || !S.scanner ? '' : `<p class="dim small">${esc(S.scanner.note)}</p>`}</div></div>`;
  }
  return `<div class="lead"><div class="lead-text"><h2>${changed ? 'Settings have changed' : m.result ? 'The maps are up to date' : `All ${every(m)} scans are in`}</h2>
      <p>${changed ? 'Build again to use them. The current maps stay until the new ones are done.' : m.result ? 'Change a setting to build them again.' : `Building the maps takes ${m.scan_count === 4 ? 'a minute or two' : 'a few minutes'}. The result is checked as it is made.`}</p>
      <div class="row"><button class="btn ${m.result && !changed ? '' : 'btn-main'} big" type="button" data-do="build" ${busy() ? 'disabled' : ''}>${m.result ? 'Build again' : 'Build maps'}</button></div></div></div>`;
}

// ---- settings ------------------------------------------------------------
function captureForm() {
  const c = S.m.capture, offered = (S.scanner?.dpi || []).filter(d => d >= 150),
    list = offered.length ? offered : [...new Set([300, 600, 1200, c.dpi])].sort((a, b) => a - b),
    off = d => Math.abs(Math.log(d / c.dpi)), dpi = list.reduce((a, b) => off(b) < off(a) ? b : a);   // what this scanner will use
  return `<section class="group"><h3>Scanning</h3>
    <div class="field check"><input type="checkbox" role="switch" id="c-both" ${S.m.double_sided ? 'checked' : ''} aria-describedby="c-both-h"><label for="c-both">Double-sided scan</label><p class="help" id="c-both-h">One leaf, four scans per side. Both sets of maps share the same outline and orientation.</p></div>
    ${S.m.double_sided ? '' : `<div class="field"><label for="c-count">Number of scans</label><select id="c-count" aria-describedby="c-count-h"><option value="4" ${S.m.scan_count === 4 ? 'selected' : ''}>4</option><option value="8" ${S.m.scan_count === 8 ? 'selected' : ''}>8</option></select><p class="help" id="c-count-h">Four quarter turns or eight smaller turns on the same side. Eight gives cleaner relief on shiny or bumpy subjects.</p></div>`}
    <div class="field"><label for="c-dpi">Resolution</label><select id="c-dpi">${list.map(d => `<option value="${d}" ${d === dpi ? 'selected' : ''}>${d} dpi</option>`).join('')}</select></div>
    <div class="field check"><input type="checkbox" role="switch" id="c-area" ${c.auto_area ? 'checked' : ''}><label for="c-area">Scan only the subject</label><p class="help">Takes a quick look first, then scans just that part. Faster.</p></div></section>`;
}
function optionsForm() {
  const o = S.m.options || {};
  const field = f => {
    const v = o[f.name] ?? f.default, id = 'o-' + f.name, help = `<p class="help" id="${id}-h">${esc(f.help)}</p>`;
    if (f.type === 'bool') return `<div class="field check"><input type="checkbox" role="switch" id="${id}" data-opt="${f.name}" ${v ? 'checked' : ''} aria-describedby="${id}-h"><label for="${id}">${esc(f.label)}</label>${help}</div>`;
    if (f.choices) return `<div class="field"><label for="${id}">${esc(f.label)}</label><select id="${id}" data-opt="${f.name}" data-type="${f.type}" aria-describedby="${id}-h">${f.choices.map(c => `<option value="${c}" ${c === v ? 'selected' : ''}>${typeof c === 'number' ? c === 1 ? 'Full size' : c === .5 ? 'Half' : 'Quarter' : /^\d/.test(c) ? `${c} ${f.unit}` : c[0].toUpperCase() + c.slice(1)}</option>`).join('')}</select>${help}</div>`;
    return `<div class="field"><label for="${id}">${esc(f.label)}</label><output for="${id}" class="num">${(+v).toFixed(f.step < .1 ? 2 : 1)}${f.unit ? ' ' + f.unit : ''}</output>
      <input type="range" id="${id}" data-opt="${f.name}" data-type="float" data-unit="${f.unit}" min="${f.lo}" max="${f.hi}" step="${f.step}" value="${v}" style="--p:${(v - f.lo) / (f.hi - f.lo)}" aria-describedby="${id}-h">${help}</div>`;
  };
  const g = n => S.schema.filter(f => f.group === n && !(S.m.double_sided && f.name === 'atlas')).map(field).join('');
  const changed = Object.keys(o).length;
  return `<section class="group"><h3>Surface</h3>${g('basic')}</section>
    <section class="group"><h3>Files</h3>${g('output')}
      <div class="field"><label for="o-dir">Also save a copy to</label><div class="row tight"><input type="text" id="o-dir" value="${esc(S.m.output_dir || '')}" placeholder="No extra copy" spellcheck="false" autocomplete="off"><button class="btn" type="button" data-do="folder">Choose</button></div></div></section>
    ${changed ? `<button class="btn wide" type="button" data-do="defaults">Restore defaults</button>` : ''}`;
}
let pending = Promise.resolve();
const patch = p => (pending = pending.then(() => attempt(async () => { const r = await api.update(S.m.id, p); if (S.m?.id === r.id) S.m = r; return r; })));
function bindSettings(el) {
  $$("input[data-opt],select,#o-dir,#c-area,#c-both", el).forEach(x => { if (busy()) x.disabled = true; });
  $$('[data-opt]', el).forEach(x => {
    if (x.type === 'range') x.oninput = () => { x.style.setProperty('--p', (x.value - x.min) / (x.max - x.min)); x.parentElement.querySelector('output').textContent = (+x.value).toFixed(+x.step < .1 ? 2 : 1) + (x.dataset.unit ? ' ' + x.dataset.unit : ''); };
    x.onchange = () => {
      const v = x.type === 'checkbox' ? x.checked : x.dataset.type === 'float' ? +x.value : x.value;
      S.m.options = { ...S.m.options, [x.dataset.opt]: v }; patch({ options: S.m.options }).then(() => stale());
    };
  });
  const cap = () => patch({ capture: { dpi: +$('#c-dpi', el).value, auto_area: $('#c-area', el).checked } });
  if ($('#c-dpi', el)) { $('#c-dpi', el).onchange = cap; $('#c-area', el).onchange = cap; }
  const both = $('#c-both', el);
  if (both) both.onchange = async () => {
    const saved = await patch({ double_sided: both.checked });
    if (!both.isConnected) return;
    if (saved) {
      S.pick = null; renderSession(); refreshList(); $('#c-both').focus();
    } else both.checked = S.m.double_sided;
  };
  const many = $('#c-count', el); if (many) many.onchange = async () => {
    if (await patch({ scan_count: +many.value })) { renderSession(); refreshList(); $('#c-count').focus(); } else many.value = S.m.scan_count;
  };
  const dir = $('#o-dir', el); if (dir) dir.onchange = async () => { if (!await patch({ output_dir: dir.value })) dir.value = S.m.output_dir || ''; };
}
const differs = () => S.m?.result && S.schema.some(f => (S.m.options?.[f.name] ?? f.default) !== (S.m.result.options?.[f.name] ?? f.default));
function stale() {
  const b = $('#rebuild'), l = $('.lead');
  const ready = count(S.m) === S.m.scan_count;
  if (b) b.hidden = !ready || !differs();
  if (l && ready) l.outerHTML = leadBox();
}

// ---- maps ----------------------------------------------------------------
const MAPS = [
  ['relight', 'Relight', 'normal_gl.png'], ['normal', 'Normal', 'normal_gl.png'], ['albedo', 'Colour', 'albedo_srgb.png'],
  ['height', 'Height', 'height.png'], ['roughness', 'Roughness', 'roughness.png'], ['backlit', 'Backlit', 'backlit.png'], ['alpha', 'Cut-out', 'alpha.png'], ['misfit', 'Check', 'checks/misfit.png'],
];
const HINT = {
  relight: matchMedia('(pointer: coarse)').matches ? 'Drag to move the light. Pinch to zoom and move.' : 'Drag to move the light. Scroll to zoom, right-drag to move.', normal: 'OpenGL normal map. A DirectX copy is saved too.', albedo: 'Colour with the lighting removed.',
  height: 'White is closest to you.', roughness: 'Your base value plus fine relief. This one is an estimate.', alpha: 'White is kept, black is transparent.',
  backlit: 'Estimated leaf transmission. Lighter areas let more light through.',
  misfit: 'Bright areas did not match a matte surface: glare, shadow or movement. Black is a perfect match.',
};
const views = () => { const r = S.m.result; return r.atlas ? [...r.subjects, r.atlas] : r.subjects; };   // the shared sheet comes last
function renderMaps() {
  const m = S.m, el = $('#panel'), r = m.result;
  if (!r) {
    const n = count(m);
    el.innerHTML = `<div class="empty">${busy() ? '<h2>Building the maps</h2><p>You can leave this page. The work carries on.</p>'
      : n < m.scan_count ? `<h2>No maps yet</h2><p>${m.scan_count - n} more ${n === m.scan_count - 1 ? 'scan' : 'scans'} needed first.</p><button class="btn btn-main" type="button" data-tab="scans">Go to scans</button>`
      : `<h2>${m.outdated ? 'These maps came from the old version' : 'Ready to build'}</h2><p>${m.outdated ? 'The old version often tilted relief the wrong way. Build them again from the same scans for a correct result.' : `All ${every(m)} scans are in.`}</p><button class="btn btn-main" type="button" data-do="build">Build maps</button>`}</div>`;
    return;
  }
  S.subject = Math.min(S.subject, views().length - 1);
  const multi = r.subjects.length > 1;
  const tabs = MAPS.filter(([id]) => id !== 'backlit' || r.options.backlit);
  if (!tabs.some(([id]) => id === S.map)) S.map = 'relight';
  el.innerHTML = `<div class="stage-wrap">
      <div class="stage"><canvas id="canvas" tabindex="0" role="application" aria-label="Map viewer. Arrow keys move the light or the picture, plus and minus zoom, 0 fits."></canvas>
        <div class="stage-load" hidden>Loading…</div>
        <div class="puck" id="puck" aria-hidden="true">${icon('light')}</div>
        <div class="zoom"><button class="icon-btn small" type="button" data-zoom="out" aria-label="Zoom out">${icon('minus')}</button><button class="num pct" type="button" data-zoom="one" title="Actual pixels" aria-label="Zoom to actual pixels">100%</button><button class="icon-btn small" type="button" data-zoom="in" aria-label="Zoom in">${icon('plus')}</button><button class="icon-btn small" type="button" data-zoom="fit" aria-label="Fit to view">${icon('fit')}</button></div></div>
      <div class="map-bar"><div class="maps-tabs" role="radiogroup" aria-label="Map">${tabs.map(([id, label]) => `<button type="button" role="radio" aria-checked="${S.map === id}" tabindex="${S.map === id ? 0 : -1}" data-map="${id}">${label}</button>`).join('')}</div>
        <p class="dim small" id="hint"></p></div>
      ${multi ? `<div class="subjects" role="radiogroup" aria-label="${r.double_sided ? 'Side' : 'Subject'}">${views().map((q, i) => `<button type="button" role="radio" aria-checked="${i === S.subject}" tabindex="${i === S.subject ? 0 : -1}" data-subject="${i}" ${q === r.atlas ? 'aria-label="Shared sheet" title="Shared sheet: every subject in one texture"' : q.side ? '' : `aria-label="Subject ${+q.folder.slice(-2)}"`}><img src="${url.map(m, `${q.folder}/${r.options.cutout ? 'albedo_srgb_rgba' : 'albedo_srgb'}.png`, 160)}" alt="" loading="lazy">${q === r.atlas ? '<span>Sheet</span>' : q.side ? `<span>${q.side === 'front' ? 'Front' : 'Back'}</span>` : `<i class="q ${q.quality}"></i>`}</button>`).join('')}</div>` : ''}</div>
    <aside class="side" id="info" aria-label="Result"></aside>`;
  try {
    viewer = new Viewer($('#canvas'), { onLight: placePuck, onZoom: zoomed });
    if (light) viewer.light = light; light = viewer.light;
  } catch { $('.stage').innerHTML = '<img id="flat" class="flat" alt="">'; if (S.map === 'relight') S.map = 'normal'; }
  renderInfo(); showMap();
}
let detail = 0;
async function showMap() {
  const m = S.m, q = views()[S.subject], sheet = q === m.result.atlas;
  if (sheet && S.map === 'misfit') S.map = 'relight';
  $$('[data-map=misfit]').forEach(b => { b.hidden = sheet; });
  const pre = q.folder ? q.folder + '/' : '', def = MAPS.find(x => x[0] === S.map);
  $$('[data-map]').forEach(b => { const on = b.dataset.map === S.map; b.setAttribute('aria-checked', on); b.tabIndex = on ? 0 : -1; });
  $('#hint').textContent = HINT[S.map];
  $('#lights') && ($('#lights').hidden = S.map !== 'relight');
  if (!viewer) { const f = $('#flat'); f.src = url.map(m, pre + def[2], 2048); f.alt = def[1]; $('#puck')?.remove(); return; }
  $('#puck').hidden = S.map !== 'relight';
  const size = detail || 2048, u = n => url.map(m, pre + n, size);
  const src = S.map === 'relight' ? { uN: u('normal_gl.png'), uA: u('albedo_srgb.png'), uR: u('roughness.png'), uM: u('alpha.png') } : { uImg: u(def[2]), uM: u('alpha.png') };
  const v = viewer, slow = setTimeout(() => { const l = $('.stage-load'); if (l) l.hidden = false; }, 250);
  try { await v.show(S.map, src, [q.width, q.height], !['alpha', 'misfit'].includes(S.map)); }
  catch (e) { toast(e.message, 'error'); }
  finally { clearTimeout(slow); const l = $('.stage-load'); if (l) l.hidden = true; }
  if (viewer === v) { placePuck(); zoomed(v); }
}
function placePuck() {
  const p = $('#puck'), c = $('#canvas'); if (!p || !c || !viewer) return;
  const L = viewer.light, r = Math.min(c.clientWidth, c.clientHeight) * 0.48 * (88 - L.height) / 80;
  p.style.transform = `translate(${c.clientWidth / 2 + Math.cos(L.angle) * r}px,${c.clientHeight / 2 - Math.sin(L.angle) * r}px)`;
  const h = $('#l-height'); if (h && document.activeElement !== h) { h.value = L.height; h.style.setProperty('--p', (L.height - 8) / 80); $('#l-height-o').textContent = Math.round(L.height) + '°'; }
}
function zoomed(v) {
  const el = $('.pct'); if (el) el.textContent = v.percent() + '%';
  const q = views()[S.subject], full = Math.max(q.width, q.height);
  if (!detail && full > 2048 && v.percent() > 100 * 2048 / full * 1.1) { detail = 4096; showMap(); }
}
const turnsOf = q => { const way = q.turns[1] > 0 && q.turns[1] < 135 ? 1 : -1; return q.turns.slice(1).map(t => ((way * t) % 360 + 360) % 360); };   // counted the way the subject was turned
const notes = l => `<ul class="notes">${l.map(w => `<li>${esc(w)}</li>`).join('')}</ul>`;
function notesFor(r, q) {           // a subject shows its own notes, and what concerns them all
  const own = q.folder?.match(/^subject_0*(\d+)$/)?.[1], about = w => w.match(/^Subject (\d+) of \d+: (?!Skipped)/);
  return own ? r.warnings.filter(w => !about(w) || about(w)[1] === own).map(w => about(w) ? w.slice(about(w)[0].length) : w) : r.warnings;
}
function renderInfo() {
  const m = S.m, r = m.result, q = views()[S.subject], sheet = q === r.atlas, a = q.alignment, el = $('#info'), said = notesFor(r, q);
  const word = { good: 'Good result', fair: 'Usable result', poor: 'Poor result' }[q.quality];
  const row = (k, v, t = '') => `<div ${t ? `title="${esc(t)}"` : ''}><dt>${k}</dt><dd class="num">${v}</dd></div>`;
  const slider = (id, label, v, lo, hi, step, fmt) => `<div class="field"><label for="${id}">${label}</label><output id="${id}-o" class="num">${fmt(v)}</output><input type="range" id="${id}" min="${lo}" max="${hi}" step="${step}" value="${v}" style="--p:${(v - lo) / (hi - lo)}"></div>`;
  const L = viewer?.light, pc = v => Math.round(v * 100) + '%', deg = v => Math.round(v) + '°';
  el.innerHTML = `${sheet ? `<section class="group"><h3>Shared sheet</h3><p class="help">All ${q.places.length} subjects in one texture, at the same scale and height range. Every map uses the same layout.</p></section>`
    : `<section class="group verdict ${q.quality}">${icon(q.quality === 'good' ? 'check' : 'warn')}<div><h3>${word}</h3><p>${esc(q.quality_note)}</p></div></section>`}
    ${count(m) < m.scan_count ? '<p class="help">These are the previous maps. Finish the remaining scans to build again.</p>' : ''}
    <button class="btn btn-main wide" id="rebuild" type="button" data-do="build" ${differs() && count(m) === m.scan_count ? '' : 'hidden'}>Build again with new settings</button>
    ${said.length ? `<section class="group"><h3>Notes</h3>${notes(said.slice(0, 3))}${said.length > 3 ? `<details><summary>${said.length - 3} more</summary>${notes(said.slice(3))}</details>` : ''}</section>` : ''}
    ${L ? `<section class="group" id="lights"><h3>Light</h3>${slider('l-height', 'Height', L.height, 8, 88, 1, deg)}${slider('l-shine', 'Shine', L.shine, 0, 1.5, .05, pc)}${slider('l-ambient', 'Fill', L.ambient, 0, .6, .02, pc)}</section>` : ''}
    <section class="group"><h3>Save</h3><a class="btn wide" href="${url.zip(m)}" download>${icon('down')}Download everything</a>
      <button class="btn wide" type="button" data-do="reveal">${icon('folder')}Open folder</button>
      <details class="files"><summary>Single files</summary><ul>${q.files.map(f => `<li><a href="${url.file(m, (q.folder ? q.folder + '/' : '') + f)}" download>${esc(f)}</a></li>`).join('')}</ul></details>
      ${r.copied_to ? `<p class="help">Copied to ${esc(r.copied_to)}</p>` : ''}</section>
    <section class="group"><h3>Measurements</h3><dl class="facts">
      ${sheet ? '' : row('Size', `${q.size_mm[0]} × ${q.size_mm[1]} mm`)}${sheet ? row('Resolution', `${Math.round(q.dpi)} dpi`) : ''}${row('Maps', `${q.width} × ${q.height} px`)}${row('Height range', `${q.height_range_mm.toFixed(2)} mm`, 'Use this as the displacement scale. It assumes the lamp sits at 45 degrees.')}
      ${sheet ? '' : `${row('Scans agree to', a.median_px == null ? 'not measurable' : `${a.median_px.toFixed(2)} px`, 'Typical distance left between scans after alignment.')}
      ${row('Turns', turnsOf(q).map(t => t.toFixed(1) + '°').join(', '), 'Measured from the scans, not assumed.')}
      ${row('Bending fixed', `up to ${Math.max(...q.bend_px)} px`)}${row('Glare or shadow', `${(q.repaired * 100).toFixed(1)}%`, 'Share of the surface where a scan was set aside.')}`}
      ${r.pair ? row('Outline overlap', (r.pair.outline_iou * 100).toFixed(2) + '%', 'Front and back before sharing the cut-out. Check the veins as well.') : ''}
      ${row('Lamp side', `${(q.lamp || r.lamp).side}${{ auto: ', measured', usual: ', as before', assumed: ', assumed' }[(q.lamp || r.lamp).mode] || ''}`, 'The edge of the scan the light comes from.')}${row('Time taken', clock(r.seconds))}</dl></section>
    <details class="more-settings"><summary>Settings</summary>${optionsForm()}</details>`;
  bindSettings(el);
  const bind = (id, key, fmt) => { const x = $('#' + id); if (x) x.oninput = () => { x.style.setProperty('--p', (x.value - x.min) / (x.max - x.min)); $(`#${id}-o`).textContent = fmt(+x.value); viewer?.setLight({ [key]: +x.value }); }; };
  bind('l-height', 'height', deg); bind('l-shine', 'shine', pc); bind('l-ambient', 'ambient', pc);
}

// ---- import --------------------------------------------------------------
async function importFiles(files, role) {
  if (busy()) return;
  const id = S.m.id;
  files = [...files]; // A drop's FileList is only available during the event.
  await pending;
  if (S.m?.id !== id || busy()) return;
  S.pick = null;
  const paired = S.m.double_sided, side = paired && (role === 'front' || role === 'back');
  const supported = f => /\.(png|tiff?|jpe?g|bmp)$/i.test(f.name);
  files.sort((a, b) => a.name.localeCompare(b.name, undefined, { numeric: true }));
  if (!paired) files = files.filter(supported);
  if (!files.length) return toast('Use PNG, TIFF, JPEG or BMP files.', 'error');
  const all = roles(S.m);
  const group = side ? (role === 'front' ? all.slice(0, 4) : all.slice(4)) : all;
  const slots = side || role === 'all' ? group.filter(r => !S.m.scans[r]) : [role];
  const frontFree = all.slice(0, 4).filter(r => !S.m.scans[r]).length;
  if (paired && role === 'all' && files.length <= 4 && frontFree && files.length > frontFree)
    return toast('Choose Import front or Import back to keep these files on the same side.', 'error');
  if (!slots.length) return toast(side ? `The ${role} already has four scans.` : `All ${every(S.m)} slots are full. Remove a scan first.`, 'error');
  if (files.length > slots.length) toast(`Only ${slots.length} ${slots.length === 1 ? 'slot is' : 'slots are'} free, so the first ${slots.length} by name will be used.`);
  for (const control of $$('#c-both, #c-count')) control.disabled = true;
  let slot = 0;
  for (const [i, f] of files.entries()) {
    if (slot >= slots.length) break;
    if (!supported(f)) {
      toast(`Skipped ${f.name}. Use PNG, TIFF, JPEG or BMP files.`, 'error');
      slot++;
      continue;
    }
    S.job = { status: 'running', kind: 'import', role: slots[slot], stage: `Importing ${f.name}`, progress: (i + .3) / files.length, elapsed: 0 };
    renderJob(); $(`.slot[data-role="${slots[slot]}"]`)?.classList.add('working'); $('[data-do=cancel]')?.setAttribute('hidden', '');
    const m = await attempt(() => api.importScan(id, slots[slot], f));
    if (S.m?.id !== id) return;
    if (m) S.m = m;
    // Leave a hole for a failed import. Back files must never slide into the front.
    if (m || paired) slot++;
  }
  S.job = null; renderSession(); refreshList();
}

// ---- events --------------------------------------------------------------
const actions = {
  new: (e, b) => newSession(b), scanner: checkScanner,
  pick(e, b) {                     // choose which scan comes next, in any order
    const r = b.dataset.role; S.pick = r && S.pick !== r ? r : null; renderScans();
    ($(`.shot[data-role="${r}"]`) || $('.lead .btn-main'))?.focus({ preventScroll: true });
    $('.lead')?.scrollIntoView({ block: 'nearest' });
  },
  scan: (e, b) => start(() => api.scan(S.m.id, b.dataset.role), b),
  async rescan(e, b) { start(() => api.scan(S.m.id, b.dataset.role), b); },
  async keep(e, b) {                // the user knows better than the check
    let m; for (const r of b.dataset.role.split(',')) if (!(m = await attempt(() => api.keepScan(S.m.id, r), b))) return;
    S.m = m; renderSession(); refreshList();
  },
  async unscan(e, b) {
    const k = roles(S.m).indexOf(b.dataset.role) + 1;
    if (!await confirmBox(`Remove scan ${k}?`, 'The image file is deleted. The other scans stay.' + (S.m.result ? ' The finished maps will need building again.' : ''), 'Remove')) return;
    const m = await attempt(() => api.removeScan(S.m.id, b.dataset.role)); if (m) { S.m = m; renderSession(); refreshList(); }
  },
  async build(e, b) { await pending; start(() => api.process(S.m.id), b); },
  cancel: (e, b) => { b.textContent = 'Cancelling…'; attempt(() => api.cancel(S.m.id), b); },
  dismiss: () => { S.job = null; renderJob(); },
  reveal: () => { $('#menu')?.hidePopover?.(); attempt(() => api.reveal(S.m.id)); },
  async delete() {
    $('#menu').hidePopover();
    if (!await confirmBox(`Delete “${S.m.name}”?`, 'Its scans and maps are deleted from this computer. This cannot be undone. Copies you saved to another folder stay.', 'Delete')) return;
    if (await attempt(() => api.remove(S.m.id))) { S.list = S.list.filter(x => x.id !== S.m.id); S.m = null; location.hash = '#/'; toast('Deleted.', 'ok'); }
  },
  async folder(e, b) { const r = await attempt(() => api.chooseFolder(), b); if (r?.path) { $('#o-dir').value = r.path; patch({ output_dir: r.path }); } },
  async defaults() { S.m.options = {}; await patch({ options: {} }); S.view === 'scans' ? renderScans() : (renderInfo(), $('.more-settings').open = true); toast('Settings restored.', 'ok'); },
};
for (const t of ['load', 'error']) document.addEventListener(t, e => { if (e.target.tagName === 'IMG') e.target.classList.add('in'); }, true);
document.addEventListener('click', e => {
  const b = e.target.closest('[data-do],[data-tab],[data-map],[data-subject],[data-zoom]'); if (!b || b.disabled) return;
  const d = b.dataset;
  if (d.do) actions[d.do]?.(e, b);
  else if (d.tab) go(S.m.id, d.tab);
  else if (d.map) { S.map = d.map; showMap(); }
  else if (d.subject) {
    S.subject = +d.subject;
    if (!S.m.result.double_sided) detail = 0;  // paired maps share the same frame and preview scale
    $$('[data-subject]').forEach((x, i) => { x.setAttribute('aria-checked', i === S.subject); x.tabIndex = i === S.subject ? 0 : -1; });
    renderInfo(); showMap();
  }
  else if (d.zoom) viewer && ({ in: () => viewer.zoomAt(1.6), out: () => viewer.zoomAt(1 / 1.6), fit: () => viewer.fit(), one: () => viewer.actual() })[d.zoom]();
});
document.addEventListener('change', e => { const x = e.target.closest('[data-import]'); if (x?.files.length) importFiles(x.files, x.dataset.import); });
document.addEventListener('keydown', e => {      // arrow keys inside tab strips and choice rows
  const g = e.target.closest?.('[role=tablist],[role=radiogroup]'); if (!g) return;
  const k = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[e.key]; if (!k) return;
  const all = $$('button:not([hidden])', g), n = all[(all.indexOf(e.target) + k + all.length) % all.length], sel = n.dataset.tab ? `#tab-${n.dataset.tab}` : null;
  e.preventDefault(); n.focus(); n.click(); if (sel) setTimeout(() => $(sel)?.focus(), 0);
});
let drags = 0;
const canDrop = e => S.m && !busy() && [...(e.dataTransfer?.types || [])].includes('Files');
addEventListener('dragenter', e => { if (canDrop(e)) { drags++; document.body.classList.add('drop'); } });
addEventListener('dragleave', e => { if (canDrop(e) && --drags <= 0) { drags = 0; document.body.classList.remove('drop'); } });
addEventListener('dragover', e => { if ([...(e.dataTransfer?.types || [])].includes('Files')) e.preventDefault(); });
addEventListener('drop', e => {
  drags = 0; document.body.classList.remove('drop');
  const files = e.dataTransfer?.files;
  if (!files?.length) return;
  e.preventDefault();
  if (!canDrop(e)) return;
  const slot = e.target.closest?.('.slot.blank');
  const side = S.m.double_sided && files.length <= 4 && e.target.closest?.('.scan-set')?.dataset.side;
  importFiles(files, slot && files.length === 1 ? slot.dataset.role : side || 'all');
});
addEventListener('resize', placePuck);
addEventListener('hashchange', () => { detail = 0; route(); });
$('#new').onclick = e => newSession(e.currentTarget);
$('#search').oninput = e => { S.q = e.target.value; renderList(); };
$('#theme').onclick = () => {
  const dark = document.documentElement.dataset.theme ? document.documentElement.dataset.theme === 'dark' : matchMedia('(prefers-color-scheme: dark)').matches;
  const t = dark ? 'light' : 'dark'; document.documentElement.dataset.theme = t; try { localStorage.setItem('theme', t); } catch {} say(t === 'dark' ? 'Dark theme' : 'Light theme');
};
$('#power').onclick = async () => {
  if (!await confirmBox('Shut down LUMEN-PS?', busy() ? 'The current job will be stopped. Saved scans and maps are safe.' : 'Start it again with run.bat.', 'Shut down', false)) return;
  if (await attempt(() => api.shutdown())) { leave(); document.body.innerHTML = '<main class="empty" style="min-height:100dvh"><h1>LUMEN-PS is off</h1><p>You can close this tab. Run run.bat to start again.</p></main>'; }
};
renderList(); refreshList(); checkScanner();
S.schema = await api.options().catch(() => []);
route();
