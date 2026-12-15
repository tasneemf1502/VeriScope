"use strict";
/* Shared helpers. Every page registers itself in VS.pages. */
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const VS = {pages: {}, view: document.getElementById('view')};
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
const api = async (u, o) => {
  const r = await fetch(u, o); let j = {};
  try { j = await r.json(); } catch (e) { /* non-JSON */ }
  if (!r.ok) throw new Error(j.error || r.statusText || 'Request failed');
  return j;
};
const post = (u, b) => api(u, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(b || {})});
const lvl = s => s >= 70 ? 'alert' : s >= 50 ? 'warn' : s >= 30 ? 'info' : 'good';
const LABEL = {good: 'Looks normal', info: 'Unclear', warn: 'Suspicious', alert: 'High risk'};
const col = l => `var(--${l})`;
const when = t => new Date(t * 1000).toLocaleString();
const fmtSize = n => n < 1024 ? n + ' B' : n < 1048576 ? (n / 1024).toFixed(1) + ' KB' : (n / 1048576).toFixed(1) + ' MB';
const bar = (v, l) => `<div class="bar"><i style="width:${Math.max(2, Math.min(100, v))}%;background:${col(l || lvl(v))}"></i></div>`;
const pill = (l, t) => `<span class="pill ${l}">${esc(t)}</span>`;
const toast = m => { const t = $('#toast'); t.textContent = m; t.className = 'show'; setTimeout(() => t.className = '', 2600); };
const empty = (msg, link) => `<div class="card empty">${esc(msg)}${link ? `<br><br><a class="btn" href="${link[0]}">${esc(link[1])}</a>` : ''}</div>`;

/* very small, safe markdown: **bold**, `code`, "- " bullets */
function md(text) {
  const out = []; let list = false;
  for (const raw of String(text).split('\n')) {
    let l = esc(raw).replace(/\*\*(.+?)\*\*/g, '<b>$1</b>').replace(/`([^`]+)`/g, '<code>$1</code>');
    const b = /^\s*[-*•]\s+(.*)/.exec(l);
    if (b) { if (!list) { out.push('<ul>'); list = true; } out.push('<li>' + b[1] + '</li>'); }
    else { if (list) { out.push('</ul>'); list = false; } if (l.trim()) out.push('<p style="margin:4px 0">' + l + '</p>'); }
  }
  if (list) out.push('</ul>');
  return out.join('');
}

/* side drawer used for the 5-point explanations and small forms */
VS.drawer = {
  open(html) { const d = $('#drawer'); $('#drawer-panel').innerHTML = html; d.hidden = false; },
  close() { $('#drawer').hidden = true; $('#drawer-panel').innerHTML = ''; }
};
$('#drawer .drawer-bg').addEventListener('click', () => VS.drawer.close());
document.addEventListener('keydown', e => { if (e.key === 'Escape') VS.drawer.close(); });

/* "Ask AI about this" hands a question to the AI Assistant page */
VS.askAI = (evidenceId, text) => {
  sessionStorage.setItem('vs_ai_seed', JSON.stringify({id: evidenceId, text}));
  VS.drawer.close(); location.hash = '#/assistant';
};

/* theme */
VS.themes = [
  ['cutie', 'Cutie Pie', ['#FFF3F8', '#FFFFFF', '#FF8FB8', '#8EC5FF', '#5CCB9B']],
  ['neon', 'Neon Night', ['#0F0A1A', '#251B3F', '#C8FF3D', '#FF4FA3', '#3DF5A4']],
  ['sunny', 'Sunny Pop', ['#FFF4DD', '#FFFFFF', '#FF4FA3', '#2B59FF', '#0E9F6E']],
  ['bubble', 'Bubblegum', ['#F6EEFF', '#FFFFFF', '#7C4DFF', '#FF6FB5', '#08A66B']],
  ['contrast', 'High Contrast', ['#000000', '#111111', '#00E5FF', '#FFE600', '#00FF88']]];
VS.setTheme = t => { document.documentElement.dataset.theme = t; try { localStorage.setItem('vs_theme', t); } catch (e) { /* private mode */ } };

/* Gen-Z wording on top of the formal verdicts */
const VIBE = {good: ['Looks real!', '🌸'], info: ['Not sure yet', '🤔'], warn: ['Maybe edited', '🧐'], alert: ['Edited!', '🚨']};
const KIND = {image: ['Photo', '📸'], video: ['Video', '🎬'], audio: ['Audio', '🎧']};
const kindBadge = k => `<span class="kind">${(KIND[k] || KIND.image)[1]} ${(KIND[k] || KIND.image)[0]}</span>`;
const fmtT = t => { t = Math.max(0, +t || 0); const m = Math.floor(t / 60); return m + ':' + (t - m * 60).toFixed(2).padStart(5, '0'); };
const ring = (score, l) => { const R = 60, C = 2 * Math.PI * R, d = Math.max(2, score) / 100 * C;
  return `<div class="ring"><svg viewBox="0 0 150 150"><circle cx="75" cy="75" r="${R}" fill="none" stroke="var(--border)" stroke-width="16"/><circle cx="75" cy="75" r="${R}" fill="none" stroke="${col(l)}" stroke-width="16" stroke-linecap="round" stroke-dasharray="${d} ${C}"/></svg><div class="n" style="color:${col(l)}">${Math.round(score)}</div></div>`; };

/* Scopy, the mascot. mood: good | info | warn | alert | scan | hi */
const mascot = (mood = 'hi', size = 120) => {
  const eyes = {good: '<path d="M38 52q5-8 10 0M72 52q5-8 10 0" fill="none" stroke="#5B3A5E" stroke-width="3.5" stroke-linecap="round"/>',
    alert: '<path d="M36 46l12 6-12 6M84 46L72 52l12 6" fill="none" stroke="#5B3A5E" stroke-width="3.5" stroke-linecap="round" stroke-linejoin="round"/>',
    info: '<circle cx="43" cy="53" r="5.5" fill="#5B3A5E"/><circle cx="77" cy="53" r="5.5" fill="#5B3A5E"/><circle cx="45" cy="51" r="2" fill="#fff"/><circle cx="79" cy="51" r="2" fill="#fff"/>'};
  const eye = eyes[mood] || '<g class="blink"><ellipse cx="43" cy="53" rx="5.5" ry="7" fill="#5B3A5E"/><ellipse cx="77" cy="53" rx="5.5" ry="7" fill="#5B3A5E"/><circle cx="45" cy="50" r="2.2" fill="#fff"/><circle cx="79" cy="50" r="2.2" fill="#fff"/></g>';
  const mouth = {good: '<path d="M50 68q10 12 20 0" fill="#FF7A9C" stroke="#5B3A5E" stroke-width="3" stroke-linejoin="round"/>', alert: '<path d="M52 74q8-9 16 0" fill="none" stroke="#5B3A5E" stroke-width="3.5" stroke-linecap="round"/>',
    warn: '<path d="M52 72h16" stroke="#5B3A5E" stroke-width="3.5" stroke-linecap="round"/>', info: '<ellipse cx="60" cy="72" rx="4" ry="5" fill="#5B3A5E"/>', scan: '<ellipse cx="60" cy="71" rx="5" ry="6" fill="#5B3A5E"/>'}[mood] || '<path d="M51 67q9 9 18 0" fill="none" stroke="#5B3A5E" stroke-width="3.5" stroke-linecap="round"/>';
  const extra = mood === 'alert' ? '<path d="M98 20l4 9 9 1-7 6 2 9-8-5-8 5 2-9-7-6 9-1z" fill="#FFB84D" stroke="#5B3A5E" stroke-width="2" stroke-linejoin="round" transform="translate(-14 -10) scale(.8)"/>' : mood === 'good' ? '<g fill="#FFD166"><path d="M104 22l3 7 7 1-5 5 1 7-6-4-6 4 1-7-5-5 7-1z"/></g>' : '';
  return `<svg class="mascot ${mood}" width="${size}" height="${size}" viewBox="0 0 120 120" aria-hidden="true"><g class="mbody">
    <ellipse cx="60" cy="112" rx="30" ry="5" fill="#000" opacity=".08"/>
    <path d="M86 88l20 22" stroke="#FF8FB8" stroke-width="12" stroke-linecap="round"/><path d="M86 88l20 22" stroke="#5B3A5E" stroke-width="3" stroke-linecap="round" opacity=".25"/>
    <circle cx="60" cy="58" r="44" fill="#FFD6E6" stroke="#5B3A5E" stroke-width="4"/><circle cx="60" cy="58" r="35" fill="#FFF8FB" stroke="#FF8FB8" stroke-width="3" opacity=".9"/>
    <path d="M36 32q10-10 24-10" fill="none" stroke="#fff" stroke-width="5" stroke-linecap="round" opacity=".9"/>${eye}<ellipse cx="32" cy="66" rx="7" ry="4.5" fill="#FF9DB8" opacity=".7"/><ellipse cx="88" cy="66" rx="7" ry="4.5" fill="#FF9DB8" opacity=".7"/>${mouth}${extra}</g></svg>`; };

/* a little confetti burst when something looks real */
VS.confetti = () => {
  if (matchMedia('(prefers-reduced-motion: reduce)').matches) return;
  const box = document.createElement('div'); box.className = 'confetti'; const cs = ['#FF8FB8', '#8EC5FF', '#FFD166', '#5CCB9B', '#C7A6FF'];
  for (let i = 0; i < 46; i++) { const p = document.createElement('i'); p.style.cssText = `left:${Math.random() * 100}%;background:${cs[i % 5]};animation-delay:${Math.random() * .5}s;animation-duration:${1.6 + Math.random() * 1.4}s;--dx:${(Math.random() - .5) * 160}px;border-radius:${i % 3 ? '50%' : '3px'}`; box.appendChild(p); }
  document.body.appendChild(box); setTimeout(() => box.remove(), 3600);
};
