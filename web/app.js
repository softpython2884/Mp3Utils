/* mp3dl - interface locale
   Copyright (C) 2026 softpython2884 - GNU GPL v3 ou ulterieure */

'use strict';

const $ = (id) => document.getElementById(id);

const state = {
  name: '',          // nom de la playlist (= dossier de sortie)
  tracks: [],        // tous les morceaux du CSV
  visible: [],       // morceaux passant le filtre courant
  selected: new Set(),   // numeros (colonne #) selectionnes
  ytOld: false,
  job: null,
  source: null,      // EventSource de progression
  lastOut: '',
  failures: [],
  mode: 'csv',       // 'csv' ou 'search' : d'ou vient le dernier lot
  lastName: '',      // dossier de sortie du dernier lot
  lastTracks: [],    // morceaux envoyes au dernier lot (pour "reessayer")
  results: [],       // resultats de la derniere recherche YouTube
  searching: false,
};

/* ------------------------------------------------------------------ utils */

const fmtDur = (s) => (s == null ? '—' : `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`);

const fmtViews = (n) => (n == null ? ''
  : `${new Intl.NumberFormat('fr-FR', { notation: 'compact', maximumFractionDigits: 1 }).format(n)} vues`);

function esc(s) {
  return String(s ?? '').replace(/[&<>"']/g, (c) =>
    ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

/** Surligne les fragments correspondant aux mots de la recherche. */
function highlight(text, words) {
  let out = esc(text);
  for (const w of words) {
    if (w.length < 2) continue;
    const re = new RegExp(`(${w.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')})`, 'gi');
    out = out.replace(re, '<mark>$1</mark>');
  }
  return out;
}

/**
 * Analyse une specification de plages : "1-24&26&30-34", "tout".
 * Meme syntaxe que la ligne de commande. Renvoie null si invalide.
 */
function parseRanges(spec, max) {
  const s = (spec || '').trim();
  if (!s) return null;
  if (['tout', 'all', '*', 't'].includes(s.toLowerCase())) {
    return Array.from({ length: max }, (_, i) => i + 1);
  }
  const out = new Set();
  for (const chunk of s.split(/[&,;\s]+/).filter(Boolean)) {
    const range = chunk.match(/^(\d+)\s*-\s*(\d+)$/);
    if (range) {
      let [, a, b] = range.map(Number);
      if (a > b) [a, b] = [b, a];
      for (let i = a; i <= b; i++) out.add(i);
    } else if (/^\d+$/.test(chunk)) {
      out.add(Number(chunk));
    } else {
      return null;
    }
  }
  return [...out].filter((n) => n >= 1 && n <= max).sort((a, b) => a - b);
}

/**
 * Filtre de recherche. Chaque mot doit correspondre (ET).
 * Un mot purement numerique vise le BPM, "8A" la tonalite Camelot,
 * "120-130" une plage de BPM. Tout le reste cherche dans le texte.
 */
function matches(track, words) {
  const hay = `${track.title} ${track.artist} ${track.album} ${track.genres}`.toLowerCase();
  return words.every((w) => {
    const bpm = parseInt(track.bpm, 10);
    const span = w.match(/^(\d{2,3})-(\d{2,3})$/);
    if (span) {
      const [, lo, hi] = span.map(Number);
      return Number.isFinite(bpm) && bpm >= Math.min(lo, hi) && bpm <= Math.max(lo, hi);
    }
    if (/^\d{2,3}$/.test(w)) {
      return (Number.isFinite(bpm) && Math.abs(bpm - Number(w)) <= 1) || hay.includes(w);
    }
    if (/^\d{1,2}[ab]$/.test(w)) return (track.camelot || '').toLowerCase() === w;
    return hay.includes(w);
  });
}

/* ------------------------------------------------------------- chargement */

async function loadStatus() {
  try {
    const r = await fetch('/api/status');
    const d = await r.json();
    $('version').textContent = `v${d.version}`;
    $('outPath').textContent = d.outdir;
    state.ytOld = d.ytdlp_outdated;
    const pill = $('ytPill');
    pill.className = `pill ${d.ytdlp_outdated ? 'off' : 'ok'}`;
    $('ytText').textContent = d.ytdlp_outdated ? `yt-dlp ${d.ytdlp} — à mettre à jour` : `yt-dlp ${d.ytdlp}`;
    pill.title = d.ytdlp_age == null ? 'Version de yt-dlp' : `yt-dlp ${d.ytdlp}, sorti il y a ${d.ytdlp_age} jour(s)`;
    $('ytWarn').classList.toggle('hidden', !d.ytdlp_outdated);
  } catch { /* le serveur repondra au prochain appel */ }
}

async function loadLocalCsvs() {
  try {
    const r = await fetch('/api/csvs');
    const { files } = await r.json();
    if (!files.length) return;
    $('localList').innerHTML = files
      .map((f) => `<button class="chip" data-f="${esc(f)}">${esc(f)}</button>`).join('');
    $('localWrap').classList.remove('hidden');
    for (const b of $('localList').querySelectorAll('.chip')) {
      b.onclick = () => openLocal(b.dataset.f);
    }
  } catch { /* liste facultative */ }
}

function showPickError(msg) {
  const el = $('pickError');
  el.textContent = msg;
  el.classList.remove('hidden');
}

async function openLocal(name) {
  $('pickError').classList.add('hidden');
  try {
    const r = await fetch(`/api/local?name=${encodeURIComponent(name)}`);
    const d = await r.json();
    if (!r.ok) return showPickError(d.error || 'lecture impossible');
    adopt(d);
  } catch (e) { showPickError(String(e)); }
}

async function handleFile(file) {
  $('pickError').classList.add('hidden');
  if (!file) return;
  if (!/\.csv$/i.test(file.name)) return showPickError('Ce fichier n’est pas un CSV.');
  const content = await file.text();
  try {
    const r = await fetch('/api/parse', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name: file.name, content }),
    });
    const d = await r.json();
    if (!r.ok) return showPickError(d.error || 'CSV illisible');
    adopt(d);
  } catch (e) { showPickError(String(e)); }
}

function adopt(data) {
  state.name = data.name;
  state.tracks = data.tracks;
  state.selected = new Set();
  $('listTitle').textContent = data.name;
  $('listSub').textContent = `${data.tracks.length} morceaux · sortie dans out/${data.name}/`;
  $('search').value = '';
  $('range').value = '';
  render();
  show('stepSelect');
}

/* ------------------------------------------------------------------ rendu */

function show(stepId) {
  for (const s of ['stepPick', 'stepSelect', 'stepRun']) {
    $(s).classList.toggle('hidden', s !== stepId);
  }
  window.scrollTo({ top: 0, behavior: 'smooth' });
}

function render() {
  const words = $('search').value.trim().toLowerCase().split(/\s+/).filter(Boolean);
  state.visible = words.length ? state.tracks.filter((t) => matches(t, words)) : state.tracks;

  $('tbody').innerHTML = state.visible.map((t) => `
    <tr data-n="${t.n}" class="${state.selected.has(t.n) ? 'sel' : ''}">
      <td class="c-check"><label><input type="checkbox" ${state.selected.has(t.n) ? 'checked' : ''}><span></span></label></td>
      <td class="c-num">${t.n}</td>
      <td class="c-title" title="${esc(t.title)}">${highlight(t.title, words)}</td>
      <td class="c-artist" title="${esc(t.artist)}">${highlight(t.artist, words)}</td>
      <td class="c-bpm">${t.bpm ? `<span class="tag">${esc(t.bpm)}</span>` : ''}</td>
      <td class="c-key">${t.camelot ? `<span class="tag">${esc(t.camelot)}</span>` : ''}</td>
      <td class="c-dur">${fmtDur(t.duration)}</td>
    </tr>`).join('');

  $('noResult').classList.toggle('hidden', state.visible.length > 0);

  for (const tr of $('tbody').querySelectorAll('tr')) {
    tr.onclick = (ev) => {
      if (ev.target.tagName === 'INPUT') return;   // la case gere son propre etat
      toggle(Number(tr.dataset.n));
    };
    tr.querySelector('input').onchange = () => toggle(Number(tr.dataset.n));
  }
  refreshCounts();
}

function toggle(n) {
  state.selected.has(n) ? state.selected.delete(n) : state.selected.add(n);
  const tr = $('tbody').querySelector(`tr[data-n="${n}"]`);
  if (tr) {
    tr.classList.toggle('sel', state.selected.has(n));
    tr.querySelector('input').checked = state.selected.has(n);
  }
  refreshCounts();
}

function refreshCounts() {
  const n = state.selected.size;
  $('countSel').textContent = n;
  const filtering = state.visible.length !== state.tracks.length;
  $('countHint').textContent = filtering
    ? `· ${state.visible.length} affiché(s) sur ${state.tracks.length}` : '';
  $('go').disabled = n === 0;
  $('go').textContent = n === 0 ? 'Télécharger'
    : `Télécharger ${n} morceau${n > 1 ? 'x' : ''}`;

  const box = $('checkAll');
  const visSel = state.visible.filter((t) => state.selected.has(t.n)).length;
  box.checked = state.visible.length > 0 && visSel === state.visible.length;
  box.indeterminate = visSel > 0 && visSel < state.visible.length;
  $('checkAllLabel').textContent = filtering ? 'Tout (affichés)' : 'Tout';
}

/* ----------------------------------------------------------- selections */

function selectAllVisible(on) {
  for (const t of state.visible) on ? state.selected.add(t.n) : state.selected.delete(t.n);
  render();
}

function applyRange() {
  const nums = parseRanges($('range').value, state.tracks.length);
  const field = $('range').parentElement;
  if (nums === null) {
    field.style.borderColor = 'var(--err)';
    setTimeout(() => { field.style.borderColor = ''; }, 1400);
    return;
  }
  state.selected = new Set(nums);
  render();
}

/* ------------------------------------------------------ chercher un titre */

function setYtStatus(html, isError = false) {
  const el = $('ytStatus');
  el.innerHTML = html;
  el.classList.toggle('err', isError);
  el.classList.toggle('hidden', !html);
}

async function runSearch() {
  const q = $('ytQuery').value.trim();
  if (!q || state.searching) return;
  state.searching = true;
  $('ytGo').disabled = true;
  $('ytResults').innerHTML = '';
  setYtStatus('<span class="st run"></span> Recherche sur YouTube…');
  try {
    const r = await fetch('/api/search', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ q }),
    });
    const d = await r.json();
    if (!r.ok) return setYtStatus(esc(d.error || 'recherche impossible'), true);
    state.results = d.results;
    if (!d.results.length) return setYtStatus('Aucun résultat. Essayez avec l’artiste et le titre.');
    setYtStatus('');
    renderResults();
  } catch (e) {
    setYtStatus(esc(String(e)), true);
  } finally {
    state.searching = false;
    $('ytGo').disabled = false;
  }
}

function renderResults() {
  $('ytResults').innerHTML = state.results.map((r, i) => `
    <li class="result">
      <div class="thumb">
        <img src="${esc(r.thumbnail)}" alt="" loading="lazy" referrerpolicy="no-referrer">
        ${r.duration ? `<span class="dur">${fmtDur(r.duration)}</span>` : ''}
      </div>
      <div class="r-body">
        <p class="r-title" title="${esc(r.video_title)}">${esc(r.video_title)}</p>
        <p class="r-meta">${esc(r.channel)}${r.verified ? '<span class="verified" title="Chaîne officielle">✓</span>' : ''}${r.views != null ? ` · ${fmtViews(r.views)}` : ''}</p>
        <p class="r-tags" title="Tags et nom du fichier">→ <b>${esc(r.artist || '—')}</b> — ${esc(r.title)}</p>
      </div>
      <button class="btn primary" data-i="${i}">Télécharger</button>
    </li>`).join('');
  for (const b of $('ytResults').querySelectorAll('button')) {
    b.onclick = () => downloadResult(state.results[Number(b.dataset.i)]);
  }
}

function downloadResult(r) {
  launch('generic', [{
    n: 0, title: r.title, artist: r.artist, duration: r.duration, row: {}, source: r.id,
  }], 'search');
}

/* --------------------------------------------------------- telechargement */

function startDownload() {
  const wanted = [...state.selected];
  const chosen = state.tracks.filter((t) => wanted.includes(t.n));
  if (!chosen.length) return;
  launch(state.name || 'generic', chosen.map((t) => ({
    n: t.n, title: t.title, artist: t.artist, duration: t.duration, row: t.row,
  })), 'csv');
}

/** Lance un lot, qu'il vienne du CSV ou de la recherche. */
async function launch(name, tracks, mode) {
  if (!tracks.length) return;
  const body = {
    name,
    tracks,
    quality: $('optQuality').value,
    key_tag: $('optKey').value,
    no_cover: !$('optCover').checked,
    overwrite: $('optOverwrite').checked,
  };

  const r = await fetch('/api/download', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  const d = await r.json();
  if (!r.ok) return alert(d.error || 'démarrage impossible');

  state.job = d.job;
  state.mode = mode;
  state.lastName = name;
  state.lastTracks = tracks;
  state.lastOut = d.outdir;
  state.failures = [];
  $('log').innerHTML = '';
  $('bar').style.width = '0%';
  $('summary').classList.add('hidden');
  $('cancel').classList.remove('hidden');
  $('runTitle').textContent = `Téléchargement de ${d.count} morceau${d.count > 1 ? 'x' : ''}`;
  $('runSub').textContent = d.outdir;
  show('stepRun');
  listen(d.job);
}

function listen(job) {
  state.source?.close();
  const src = new EventSource(`/api/progress?job=${encodeURIComponent(job)}`);
  state.source = src;
  const rows = new Map();

  src.onmessage = (ev) => {
    const e = JSON.parse(ev.data);

    if (e.type === 'track') {
      let li = rows.get(e.index);
      if (!li) {
        li = document.createElement('li');
        rows.set(e.index, li);
        $('log').appendChild(li);
        li.scrollIntoView({ block: 'nearest' });
      }
      const cls = { running: 'run', ok: 'ok', skip: 'skip', error: 'err' }[e.status] || 'run';
      const mark = { ok: '✓', skip: '=', error: '✕', running: '' }[e.status] || '';
      const label = { running: '', ok: '', skip: 'déjà présent', error: e.message || 'échec' }[e.status] || '';
      const note = (e.notes && e.notes.length) ? `<span class="note" title="${esc(e.notes.join(' · '))}">⚠ durée</span>` : '';
      li.innerHTML =
        `<span class="st ${cls}">${mark}</span>` +
        `<span class="idx">${e.n || ''}</span>` +
        `<span class="name">${esc(e.label)}</span>` +
        note +
        `<span class="state">${esc(label)}</span>`;
      $('bar').style.width = `${Math.round((e.index - (e.status === 'running' ? 1 : 0)) / e.total * 100)}%`;
    }

    if (e.type === 'done' || e.type === 'cancelled') {
      src.close();
      $('bar').style.width = '100%';
      $('cancel').classList.add('hidden');
      finish(e);
    }
  };

  src.onerror = () => src.close();
}

function finish(e) {
  const failed = e.failed || 0;
  const ok = e.ok || 0;
  state.failures = (e.failures || []).map((f) => f.n);

  $('sumIcon').textContent = failed ? '!' : '✓';
  $('sumIcon').className = `summary-icon ${failed ? 'partial' : ''}`;
  $('sumTitle').textContent = e.type === 'cancelled' ? 'Téléchargement arrêté'
    : failed ? 'Terminé avec des échecs' : 'Terminé';

  const bits = [`${ok} téléchargé${ok > 1 ? 's' : ''}`];
  if (e.skipped) bits.push(`${e.skipped} déjà présent${e.skipped > 1 ? 's' : ''}`);
  if (failed) bits.push(`${failed} échec${failed > 1 ? 's' : ''}`);
  $('sumText').textContent = bits.join(' · ') +
    (failed && state.ytOld ? ' — yt-dlp n’est plus à jour, c’est la cause la plus probable : relancez le programme.' : '');

  $('sumPath').textContent = e.outdir || state.lastOut;
  $('retry').classList.toggle('hidden', !failed);
  $('summary').classList.remove('hidden');
  $('summary').scrollIntoView({ behavior: 'smooth', block: 'nearest' });
}

/* ------------------------------------------------------------ evenements */

function wire() {
  const drop = $('drop');
  drop.onclick = () => $('file').click();
  drop.onkeydown = (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); $('file').click(); } };
  $('file').onchange = (e) => handleFile(e.target.files[0]);

  for (const ev of ['dragenter', 'dragover']) {
    drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.add('over'); });
  }
  for (const ev of ['dragleave', 'drop']) {
    drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.remove('over'); });
  }
  drop.addEventListener('drop', (e) => handleFile(e.dataTransfer.files[0]));
  // Empeche le navigateur d'ouvrir un CSV lache a cote de la zone.
  window.addEventListener('dragover', (e) => e.preventDefault());
  window.addEventListener('drop', (e) => e.preventDefault());

  let timer;
  $('search').oninput = () => { clearTimeout(timer); timer = setTimeout(render, 110); };
  $('range').onkeydown = (e) => { if (e.key === 'Enter') applyRange(); };
  $('applyRange').onclick = applyRange;

  $('checkAll').onchange = (e) => selectAllVisible(e.target.checked);
  $('selNone').onclick = () => { state.selected.clear(); render(); };
  $('selVisible').onclick = () => selectAllVisible(true);
  $('selInvert').onclick = () => {
    for (const t of state.visible) {
      state.selected.has(t.n) ? state.selected.delete(t.n) : state.selected.add(t.n);
    }
    render();
  };

  $('changeCsv').onclick = () => { loadLocalCsvs(); show('stepPick'); };
  $('go').onclick = () => startDownload();

  $('cancel').onclick = async () => {
    await fetch('/api/cancel', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ job: state.job }),
    });
  };

  $('openOut').onclick = async () => {
    const r = await fetch('/api/open', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ path: state.lastOut }),
    });
    const d = await r.json();
    if (!d.ok) {
      $('sumPath').textContent =
        `Ouverture automatique indisponible ici. Dossier : ${state.lastOut}`;
    }
  };

  $('again').onclick = () => {
    loadStatus();
    if (state.mode === 'search') {
      show('stepPick');
      $('ytQuery').focus();
      $('ytQuery').select();
    } else {
      show('stepSelect');
    }
  };
  $('retry').onclick = () => {
    const again = state.lastTracks.filter((t) => state.failures.includes(t.n));
    if (again.length) launch(state.lastName, again, state.mode);
  };

  $('ytForm').onsubmit = (e) => { e.preventDefault(); runSearch(); };
}

wire();
loadStatus();
loadLocalCsvs();
setInterval(loadStatus, 20000);
