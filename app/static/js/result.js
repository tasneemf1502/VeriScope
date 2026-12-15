"use strict";
/* Results page: verdict, media player with a timeline of edit points, and one tile per check. */
function pointsHtml(ex) { return `<ol class="pts">${ex.points.map(p => `<li><b>${esc(p.label)}</b>${esc(p.text)}</li>`).join('')}</ol>`; }

function openExplain(res, key) {
  const ex = res.explanations[key], eng = res.engines.find(e => e.id === key);
  const vl = res.visual_list || [];
  const visuals = key === 'heat' ? vl : (eng && eng.has_visual ? vl.filter(v => v.id === eng.id) : []);
  VS.drawer.open(`<div class="row sp"><h2 style="margin:0">${esc(ex.title)}</h2><button class="ghost sm" id="dx">Close</button></div>
    <div class="row" style="margin:8px 0">${ex.score != null ? pill(ex.level, ex.score.toFixed(0) + '/100 · ' + LABEL[ex.level]) : pill('info', 'Guide')}</div>
    ${pointsHtml(ex)}
    ${visuals.length ? `<div class="card flat"><div class="tabs">${visuals.map((v, i) => `<button data-v="${v.id}" class="${i ? '' : 'on'}">${esc(v.label)}</button>`).join('')}</div>
      <div class="stage"><img id="hb" src="/api/evidence/${res.id}/img/original" alt="original"><img id="ht" alt="map" style="position:absolute;inset:0;margin:auto;opacity:.75"></div>
      <div class="row" id="hs" style="margin-top:8px"><small>Original</small><input type="range" min="0" max="100" value="75" style="padding:0"><small>Map</small></div></div>` : ''}
    <div class="row gap"><button id="ai">Ask AI about this 🤖</button></div>`);
  $('#dx').onclick = VS.drawer.close;
  $('#ai').onclick = () => VS.askAI(res.id, key === 'overall' ? 'Explain the overall verdict for this file in simple words.' : key === 'heat' ? 'How should I read the heatmaps / timeline for this file?' : key === 'why' ? 'Why did this file get this score?' : `Explain the ${ex.title} result for this file in simple words.`);
  if (visuals.length) {
    const ht = $('#ht'), hb = $('#hb'), byId = Object.fromEntries(visuals.map(v => [v.id, v]));
    const show = v => { ht.src = `/api/evidence/${res.id}/img/${v}`; if (!byId[v].overlay) { hb.style.visibility = 'hidden'; ht.style.opacity = 1; $('#hs').style.display = 'none'; } else { hb.style.visibility = 'visible'; ht.style.opacity = $('#hs input').value / 100; $('#hs').style.display = 'flex'; } };
    $$('.tabs button', $('#drawer-panel')).forEach(b => b.onclick = () => { $$('.tabs button', $('#drawer-panel')).forEach(x => x.classList.toggle('on', x === b)); show(b.dataset.v); });
    $('#hs input').oninput = e => ht.style.opacity = e.target.value / 100; show(visuals[0].id);
  }
}

/* SVG timeline: area chart of a signal, coloured markers for flagged moments, playhead, click to seek */
function timelineSvg(res, seriesId) {
  const tl = res.timeline, W = 1000, H = 120, P = 6, dur = tl.duration || 1, X = t => P + (t / dur) * (W - 2 * P);
  const s = tl.series.find(x => x.id === seriesId) || tl.series[0];
  let area = '';
  if (s && s.v.length) {
    const mx = Math.max(...s.v, 1e-6), Y = v => H - 22 - (v / mx) * (H - 52);
    const pts = s.t.map((t, i) => `${X(t).toFixed(1)},${Y(s.v[i]).toFixed(1)}`);
    area = `<polygon points="${X(s.t[0])},${H - 22} ${pts.join(' ')} ${X(s.t[s.t.length - 1])},${H - 22}" fill="var(--accent)" opacity=".22"/><polyline points="${pts.join(' ')}" fill="none" stroke="var(--accent)" stroke-width="2" stroke-linejoin="round"/>`;
  }
  const ep = res.edit_points || [];
  const regions = ep.filter(p => p.end).map(p => `<rect x="${X(p.t)}" y="6" width="${Math.max(3, X(p.end) - X(p.t))}" height="${H - 28}" fill="${col(p.level === 'alert' ? 'alert' : 'warn')}" opacity=".22"/>`).join('');
  const marks = ep.map((p, i) => { const c = p.kind === 'cut' ? 'info' : p.kind === 'note' ? 'muted' : p.level === 'alert' ? 'alert' : 'warn';
    return `<g class="mk" data-i="${i}"><line x1="${X(p.t)}" x2="${X(p.t)}" y1="6" y2="${H - 22}" stroke="${col(c)}" stroke-width="2.5" ${p.kind === 'cut' ? 'stroke-dasharray="4 3"' : ''}/><circle cx="${X(p.t)}" cy="${H - 12}" r="7" fill="${col(c)}" stroke="var(--edge)" stroke-width="2"><title>${fmtT(p.t)} · ${esc(p.title)}</title></circle></g>`; }).join('');
  return `<svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" id="tlsvg"><rect x="0" y="0" width="${W}" height="${H - 22}" fill="none"/>${regions}${area}<line x1="${P}" x2="${W - P}" y1="${H - 22}" y2="${H - 22}" stroke="var(--edge)" stroke-width="2"/>${marks}<line id="ph" x1="${P}" x2="${P}" y1="0" y2="${H - 22}" stroke="var(--text)" stroke-width="2"/></svg>`;
}

VS.pages.result = async id => {
  const r = await api('/api/evidence/' + id);
  const kind = r.media_type || 'image', near = (r.matches || []).filter(m => m.id !== r.id), v = VIBE[r.level];
  const ep = r.edit_points || [], flagged = ep.filter(p => p.kind === 'edit'), src = r.source || {};
  const viewer = kind === 'video' ? `<div class="card viewer"><video id="media" controls playsinline preload="metadata" src="/api/evidence/${r.id}/media" poster="/api/evidence/${r.id}/img/original"></video></div>`
    : kind === 'audio' ? `<div class="card viewer"><div class="spec" id="spec"><img src="/api/evidence/${r.id}/img/original" alt="spectrogram"></div><audio id="media" controls preload="metadata" src="/api/evidence/${r.id}/media"></audio></div>`
    : `<div class="card viewer"><img class="pic" src="/api/evidence/${r.id}/img/original" alt="your image"></div>`;
  const srcRow = (src.url || src.author) ? `<p class="mute" style="margin:10px 0 0;font-size:13px">🔗 ${src.url ? `<a href="${esc(src.url)}" target="_blank" rel="noopener noreferrer">${esc(src.url.slice(0, 70))}</a>` : ''}${src.author ? ` · by <b>${esc(src.author)}</b>` : ''}${src.date ? ` · posted ${esc(src.date)}` : ''}</p>` : '';
  const group = (list) => list.map(e => { const l = lvl(e.score);
    return `<button class="tile" data-k="${e.id}" style="--c:${col(l)}"><span class="s">${Number(e.score).toFixed(0)}</span><span class="n">${esc(e.name)}</span><small>${LABEL[l]} · tap to explain</small></button>`; }).join('');
  const own = r.engines.filter(e => !e.name.startsWith('Audio ·')), snd = r.engines.filter(e => e.name.startsWith('Audio ·'));
  VS.__c = r.level === 'good'; VS.view.innerHTML = `<div class="row sp fadein"><a href="#/analyze" class="btn ghost sm">← Check another</a><div class="row"><a class="btn ghost sm" href="#/tracer/${r.id}">🧭 Where's it from</a><a class="btn ghost sm" href="/api/evidence/${r.id}/report" target="_blank">Preview report</a><a class="btn sm" href="/api/evidence/${r.id}/report?dl=1">Download report</a></div></div>
  <div class="grid g2 gap fadein" style="grid-template-columns:repeat(auto-fit,minmax(min(420px,100%),1fr));align-items:start">
    <div class="card verdict ${r.level}"><div class="vleft">${ring(r.score, r.level)}<div class="vm">${mascot(r.level, 84)}</div></div>
      <div><div class="row"><span class="sticker" style="--c:${col(r.level)}">${v[0]} ${v[1]}</span>${kindBadge(kind)}</div>
        <h2 style="margin:12px 0 4px;font-size:22px;word-break:break-word">${esc(r.filename)}</h2>
        <p style="margin:0 0 6px">${esc(r.summary)}</p>
        <p class="mute" style="margin:0;font-size:13px">${pill(r.level, r.verdict)} · confidence ${r.confidence}% · ${r.engines.length} checks${r.duration ? ` · ${fmtT(r.duration)} long${r.truncated ? ` (first ${fmtT(r.analysed_seconds)} analysed)` : ''}` : ''}</p>${srcRow}
        ${near.length ? `<p style="margin:8px 0 0;color:var(--warn)">👀 Seen before: ${near.map(m => `<a href="#/result/${m.id}">#${m.id} ${esc(m.filename)}</a> (${m.exact ? 'identical' : 'similar'})`).join(', ')}</p>` : ''}</div></div>
    ${viewer}</div>
  ${r.notice ? `<div class="notice fadein">ℹ️ ${esc(r.notice)}</div>` : ''}
  ${kind !== 'image' ? `<div class="sechead"><h2>Where it got edited ✂️</h2><span class="mute">${flagged.length ? `${flagged.length} suspected edit point${flagged.length > 1 ? 's' : ''} · tap a marker to jump there` : 'nothing was flagged'}</span></div>
    <div class="card" style="padding:0"><div class="tline">${timelineSvg(r)}<div class="lab"><span>0:00</span><span id="now"></span><span>${fmtT(r.timeline.duration)}</span></div></div>
      <div class="legend" style="padding:0 16px 14px"><span><i style="background:var(--alert)"></i>several checks agree</span><span><i style="background:var(--warn)"></i>one check flagged</span><span><i style="background:var(--info)"></i>normal cut</span><span><i style="background:var(--accent)"></i>${esc((r.timeline.series[0] || {}).label || '')}</span></div></div>
    ${ep.length ? `<div class="eps gap">${ep.map((p, i) => `<div class="ep ${p.kind}" data-i="${i}" style="--c:${col(p.kind === 'edit' ? (p.level === 'alert' ? 'alert' : 'warn') : p.kind === 'cut' ? 'info' : 'muted')}">
      ${p.thumb ? `<img loading="lazy" src="/api/evidence/${r.id}/img/${p.thumb}" alt="">` : ''}<div style="min-width:0"><div class="tm">${fmtT(p.t)}${p.end ? ' → ' + fmtT(p.end) : ''}</div>
      <div style="font-weight:600;line-height:1.3">${esc(p.title)}</div>${p.agree >= 2 ? `<small>🔥 ${p.agree} checks agree</small>` : `<small>${p.kind === 'cut' ? 'normal cut' : p.kind === 'note' ? 'weak hint' : '1 check'}</small>`}
      <ul>${p.items.slice(0, 3).map(i => `<li>${esc(i.engine)}</li>`).join('')}</ul></div></div>`).join('')}</div>` : `<div class="card empty gap">🎉 No moment in this file was flagged. That is a good sign, not a guarantee.</div>`}` : ''}
  <div class="sechead"><h2>All the checks 🧪</h2><span class="mute">tap one to see what it does and what it found</span></div>
  <div class="tiles">${group([{id: 'overall', name: 'Overall verdict', score: r.score}, ...own])}${kind === 'image' || r.visual_list.length || kind === 'audio' ? `<button class="tile" data-k="heat" style="--c:var(--info)"><span class="s">🗺️</span><span class="n">${kind === 'image' ? 'Heatmaps' : 'How to read the timeline'}</span><small>guide</small></button>` : ''}<button class="tile" data-k="why" style="--c:var(--info)"><span class="s">🤔</span><span class="n">Why this score?</span><small>guide</small></button></div>
  ${snd.length ? `<div class="sechead"><h2>Soundtrack checks 🎧</h2><span class="mute">the audio inside this video</span></div><div class="tiles">${group(snd)}</div>` : ''}`;
  $$('.tile', VS.view).forEach(b => b.onclick = () => openExplain(r, b.dataset.k));
  if (kind === 'image') return;
  const media = $('#media'), svg = $('#tlsvg'), dur = r.timeline.duration || 1;
  const seek = t => { if (!media) return; media.currentTime = Math.max(0, t - 0.4); media.play().catch(() => { }); media.scrollIntoView({behavior: 'smooth', block: 'center'}); };
  $$('.mk', VS.view).forEach(g => g.onclick = e => { e.stopPropagation(); seek(ep[+g.dataset.i].t); });
  $$('.ep', VS.view).forEach(c => c.onclick = () => seek(ep[+c.dataset.i].t));
  svg.addEventListener('click', e => { const b = svg.getBoundingClientRect(); media.currentTime = Math.max(0, Math.min(dur, (e.clientX - b.left) / b.width * dur)); });
  const spec = $('#spec'); if (spec) { ep.forEach(p => { const m = document.createElement('div'); m.style.cssText = `position:absolute;top:0;bottom:0;left:${p.t / dur * 100}%;width:${p.end ? Math.max(0.4, (p.end - p.t) / dur * 100) + '%' : '3px'};background:${col(p.kind === 'cut' ? 'info' : p.level === 'alert' ? 'alert' : 'warn')};opacity:.55;pointer-events:none`; spec.appendChild(m); });
    spec.onclick = e => { const b = spec.getBoundingClientRect(); media.currentTime = (e.clientX - b.left) / b.width * dur; media.play().catch(() => { }); }; }
  const ph = $('#ph'), now = $('#now');
  media.ontimeupdate = () => { const x = 6 + (media.currentTime / dur) * 988; ph.setAttribute('x1', x); ph.setAttribute('x2', x); now.textContent = fmtT(media.currentTime); };
};

new MutationObserver(() => { if (VS.__c && $(".verdict.good")) { VS.__c = false; VS.confetti(); } }).observe(document.getElementById("view"), {childList: true});
