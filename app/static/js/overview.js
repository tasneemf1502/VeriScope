"use strict";
function donut(d) {
  const C = {'Likely Authentic': 'good', 'Inconclusive': 'info', 'Likely Manipulated': 'warn', 'Highly Suspicious': 'alert'}, N = {'Likely Authentic': 'Looks real', 'Inconclusive': 'Not sure', 'Likely Manipulated': 'Maybe edited', 'Highly Suspicious': 'Edited'};
  const tot = Object.values(d).reduce((a, b) => a + b, 0), R = 46, L = 2 * Math.PI * R; let off = 0;
  const arcs = Object.entries(d).map(([k, v]) => { const len = v / (tot || 1) * L; const s = `<circle r="${R}" cx="60" cy="60" fill="none" stroke="${col(C[k])}" stroke-width="16" stroke-dasharray="${len} ${L - len}" stroke-dashoffset="${-off}" transform="rotate(-90 60 60)"/>`; off += len; return s; }).join('');
  return `<div class="row"><svg width="130" height="130" viewBox="0 0 120 120"><circle r="${R}" cx="60" cy="60" fill="none" stroke="var(--border)" stroke-width="16"/>${arcs}<text x="60" y="68" text-anchor="middle" font-size="24" font-weight="800" fill="currentColor">${tot}</text></svg>
  <div class="legend" style="flex-direction:column;gap:6px;font-size:13px">${Object.entries(C).map(([k, c]) => `<span><i style="background:${col(c)}"></i>${N[k]}: <b>${d[k] || 0}</b></span>`).join('')}</div></div>`;
}
function spark(t) {
  if (!t.length) return '<p class="empty">Nothing yet. Check something!</p>';
  const W = 460, H = 140, x = i => 16 + i * (W - 32) / Math.max(1, t.length - 1), y = s => H - 16 - s / 100 * (H - 32);
  return `<svg viewBox="0 0 ${W} ${H}" width="100%"><line x1="0" x2="${W}" y1="${y(50)}" y2="${y(50)}" stroke="var(--warn)" stroke-dasharray="4 4"/><text x="${W - 4}" y="${y(50) - 5}" text-anchor="end" font-size="10" fill="var(--warn)">edited line (50)</text>
  <polyline fill="none" stroke="var(--accent)" stroke-width="3" stroke-linejoin="round" points="${t.map((p, i) => `${x(i)},${y(p.score)}`).join(' ')}"/>
  ${t.map((p, i) => `<circle cx="${x(i)}" cy="${y(p.score)}" r="5.5" fill="${col(lvl(p.score))}" stroke="var(--edge)" stroke-width="2"><title>${esc(p.name)}: ${p.score}</title></circle>`).join('')}</svg>`;
}
VS.pages.overview = async () => {
  const [s, eng, list] = await Promise.all([api('/api/stats'), api('/api/engines'), api('/api/evidence')]);
  const auth = s.total ? Math.round((s.verdicts['Likely Authentic'] || 0) / s.total * 100) : 0, k = s.kinds || {}, n = m => eng.filter(e => e.media === m).length;
  VS.view.innerHTML = `<div class="hero fadein"><div class="herorow"><div><h1>Is it <span class="grad">real?</span> Let's check! ✨</h1>
    <p class="sub">Drop a photo, video or voice note, or paste a YouTube / Instagram link. We run <b>${n('image')} photo checks, ${n('video')} video checks and ${n('audio')} audio checks</b> and show you the exact seconds where something was cut, pasted or swapped.</p></div><div class="herom">${mascot('hi', 190)}<div class="bubble">Hi! I'm Scopy 👋<br>Drop something in!</div></div></div><div id="chk"></div></div>
  <div class="grid g4 fadein">
    <div class="card kpi"><span class="em">🔎</span><b>${s.total}</b><span>things checked · ${k.image || 0} 📸 ${k.video || 0} 🎬 ${k.audio || 0} 🎧</span></div>
    <div class="card kpi"><span class="em">🧢</span><b style="color:var(--alert)">${s.flagged}</b><span>flagged as maybe edited (score 50+)</span></div>
    <div class="card kpi"><span class="em">✅</span><b style="color:var(--good)">${auth}%</b><span>looked real</span></div>
    <div class="card kpi"><span class="em">✂️</span><b>${s.edit_points || 0}</b><span>edit points found in video &amp; audio</span></div></div>
  <div class="grid g2 gap"><div class="card"><h2>Result mix 🍬</h2>${donut(s.verdicts)}</div><div class="card"><h2>Last ${s.timeline.length || 20} scores</h2>${spark(s.timeline)}</div></div>
  <div class="sechead"><h2>Recent checks</h2>${list.length ? '<a class="btn ghost sm" href="#/history">See all receipts →</a>' : ''}</div>
  ${list.length ? `<div class="eps">${list.slice(0, 6).map(r => `<a class="ep" href="#/result/${r.id}" style="--c:${col(r.level)};text-decoration:none;color:inherit"><img src="/api/evidence/${r.id}/img/original" alt="" loading="lazy" onerror="this.style.visibility='hidden'">
    <div style="min-width:0"><div class="row" style="gap:6px"><span class="sticker" style="--c:${col(r.level)};font-size:12px;padding:3px 9px">${VIBE[r.level][0]} ${VIBE[r.level][1]}</span></div><div style="font-weight:700;margin-top:6px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(r.filename)}</div><small>${kindBadge(r.kind)} · score ${r.score}</small></div></a>`).join('')}</div>` : '<div class="card empty">Nothing here yet. Drop something above to get started ☝️</div>'}
  <div class="sechead"><h2>What we look at</h2><a class="btn ghost sm" href="#/forensics">How each check works →</a></div>
  <div class="tiles">${[['image', '📸', 'Photos'], ['video', '🎬', 'Videos'], ['audio', '🎧', 'Audio']].map(([m, e, t]) => { const l = s.engine_avg ? 'info' : 'info';
    return `<a class="tile" style="--c:var(--${m === 'image' ? 'accent' : m === 'video' ? 'accent2' : 'info'});text-decoration:none;color:inherit" href="#/forensics"><span class="s">${e}</span><span class="n">${t}</span><small>${n(m)} checks${m !== 'image' ? ' + timeline of edits' : ' + heatmaps'}</small></a>`; }).join('')}
    <a class="tile" style="--c:var(--good);text-decoration:none;color:inherit" href="#/analyze"><span class="s">🔗</span><span class="n">Links</span><small>YouTube · Instagram · direct URLs</small></a></div>`;
  await VS.mountChecker($('#chk'));
};
