"use strict";
/* Digital Origin Tracer: clues, relationship graph, timeline, confidence, comparison, AI investigator. */
const KIND_COL = {self: 'var(--accent)', identical: 'var(--good)', near: 'var(--info)', similar: 'var(--warn)', source: 'var(--warn)'};

function drawGraph(el, g, onPick) {
  const W = 620, H = 380, cx = W / 2, cy = H / 2, pos = {}, nodes = g.nodes;
  nodes.forEach((n, i) => {
    if (n.kind === 'self') pos[n.id] = {x: cx, y: cy};
    else { const k = nodes.filter(m => m.kind !== 'self').indexOf(n), t = nodes.length - 1, a = -Math.PI / 2 + 2 * Math.PI * k / Math.max(t, 1); pos[n.id] = {x: cx + 220 * Math.cos(a), y: cy + 135 * Math.sin(a)}; }
  });
  el.innerHTML = `<svg class="graph" viewBox="0 0 ${W} ${H}">${g.edges.map((e, i) => `<line class="${e.label === 'claimed' ? 'dash' : ''}" data-e="${i}"/>`).join('')}
    ${g.edges.map((e, i) => `<text data-t="${i}" text-anchor="middle" style="fill:var(--muted);font-size:10px">${esc(e.label)}</text>`).join('')}
    ${nodes.map(n => `<g class="node" data-n="${n.id}"><circle r="${n.kind === 'self' ? 26 : 19}" fill="${KIND_COL[n.kind]}" fill-opacity=".22" stroke="${KIND_COL[n.kind]}" stroke-width="2" ${n.kind === 'source' ? 'stroke-dasharray="4 3"' : ''}/>
      <text text-anchor="middle" y="${n.kind === 'self' ? 42 : 34}">${esc(n.label.length > 22 ? n.label.slice(0, 20) + '…' : n.label)}</text><text text-anchor="middle" y="4" style="font-weight:700">${n.score != null ? Math.round(n.score) : '?'}</text></g>`).join('')}</svg>`;
  const svg = $('svg', el);
  const upd = () => {
    g.edges.forEach((e, i) => { const a = pos[e.from], b = pos[e.to], l = $(`[data-e="${i}"]`, svg), t = $(`[data-t="${i}"]`, svg); l.setAttribute('x1', a.x); l.setAttribute('y1', a.y); l.setAttribute('x2', b.x); l.setAttribute('y2', b.y); t.setAttribute('x', (a.x + b.x) / 2); t.setAttribute('y', (a.y + b.y) / 2 - 4); });
    nodes.forEach(n => $(`[data-n="${n.id}"]`, svg).setAttribute('transform', `translate(${pos[n.id].x},${pos[n.id].y})`));
  }; upd();
  const pt = ev => { const r = svg.getBoundingClientRect(); return {x: (ev.clientX - r.left) * W / r.width, y: (ev.clientY - r.top) * H / r.height}; };
  $$('.node', svg).forEach(gn => {
    let drag = false, moved = false; const n = nodes.find(m => m.id === gn.dataset.n);
    gn.addEventListener('pointerdown', ev => { drag = true; moved = false; gn.setPointerCapture(ev.pointerId); });
    gn.addEventListener('pointermove', ev => { if (!drag) return; moved = true; const p = pt(ev); pos[n.id] = {x: Math.max(20, Math.min(W - 20, p.x)), y: Math.max(20, Math.min(H - 30, p.y))}; upd(); });
    gn.addEventListener('pointerup', () => { drag = false; if (!moved) onPick(n); });
  });
}

VS.pages.tracer = async arg => {
  const list = await api('/api/evidence');
  if (!list.length) { VS.view.innerHTML = '<h1>Digital Origin Tracer</h1>' + empty('No files yet. Analyze an image, then trace where it may have come from.', ['#/analyze', 'Analyze an image']); return; }
  const id = Number(arg) || list[0].id;
  const P = await api(`/api/evidence/${id}/provenance`), src = P.source, C = P.confidence, cnt = C.counts;
  const group = k => P.clues.filter(c => c.status === k);
  VS.view.innerHTML = `<div class="row sp"><div><h1>Digital Origin Tracer</h1><p class="sub">Investigate where a file may have come from and how it changed. Everything is a lead: nothing here is a verified origin.</p></div>
    <div class="row"><a class="btn ghost" href="/api/evidence/${id}/provenance/export" target="_blank">Preview summary</a><a class="btn" href="/api/evidence/${id}/provenance/export?dl=1">Export provenance summary</a></div></div>
  <div class="card"><div class="grid g3" style="align-items:end"><div><label class="f" style="margin-top:0">Investigation file</label><select id="pick">${list.map(r => `<option value="${r.id}" ${r.id === id ? 'selected' : ''}>#${r.id} ${esc(r.filename)}</option>`).join('')}</select></div>
    <div><label class="f" style="margin-top:0">Investigation status</label><select id="stat">${['Open', 'In progress', 'Needs review', 'Closed'].map(s => `<option ${s === P.status ? 'selected' : ''}>${s}</option>`).join('')}</select></div>
    <div><label class="f" style="margin-top:0">Add another file to trace</label><input type="file" id="up" accept="image/*"></div></div></div>
  <div class="grid g2 gap" style="align-items:start">
    <div class="card"><h2>Source information (what you know)</h2><label class="f" style="margin-top:0">Source URL</label><input id="s_url" value="${esc(src.url || '')}" placeholder="Where you found it (optional)">
      <div class="grid g2" style="grid-template-columns:1fr 1fr;gap:10px"><div><label class="f">Author / claimed source</label><input id="s_author" value="${esc(src.author || '')}"></div><div><label class="f">Claimed date</label><input id="s_date" value="${esc(src.date || '')}" placeholder="YYYY-MM-DD"></div></div>
      <label class="f">Notes</label><textarea id="s_note" rows="2">${esc(src.note || '')}</textarea><div class="row gap"><button id="s_save">Save source information</button><span class="mute" style="font-size:12px">Stored as unverified claims.</span></div></div>
    <div class="card"><h2>Provenance confidence</h2><div class="row sp"><b style="font-size:22px">${C.label}</b><span class="mute">${C.percent}%</span></div><div class="meter" style="margin:8px 0"><i style="width:${C.percent}%"></i></div><p class="mute" style="margin:0;font-size:12.5px">${esc(C.note)}</p></div></div>
  <div class="cols4 gap">${[['supported', 'Supported clues'], ['uncertain', 'Uncertain clues'], ['missing', 'Missing information'], ['contradictory', 'Contradictory information']].map(([k, t]) =>
    `<div class="st-${k}" style="--c:var(--${k === 'supported' ? 'good' : k === 'uncertain' ? 'warn' : k === 'missing' ? 'muted' : 'alert'})"><h3>${t} (${cnt[k]})</h3>${group(k).length ? `<ul>${group(k).map(c => `<li>${esc(c.label)}</li>`).join('')}</ul>` : '<span class="mute" style="font-size:12.5px">None</span>'}</div>`).join('')}</div>
  <div class="grid g2 gap" style="align-items:start">
    <div class="card"><h2>Origin Clue Explorer</h2><div class="chips" id="clues">${P.clues.map(c => `<button class="chip st-${c.status}" data-c="${c.id}">${esc(c.label)}</button>`).join('')}</div>
      <div id="clue" class="card" style="margin-top:12px;background:var(--bg)"><span class="mute">Select a clue to see its value and what it means.</span></div></div>
    <div class="card"><h2>Content Relationship Graph</h2><div id="graph"></div><div id="node" class="mute" style="margin-top:8px;font-size:12.5px">Drag nodes to rearrange. Click a node for details. Numbers show suspicion scores.</div>
      <div class="legend" style="margin-top:8px"><span><i style="background:var(--accent)"></i>this file</span><span><i style="background:var(--good)"></i>identical</span><span><i style="background:var(--info)"></i>near-duplicate</span><span><i style="background:var(--warn)"></i>similar / claimed source</span></div></div></div>
  <div class="grid g2 gap" style="align-items:start">
    <div class="card"><h2>Transformation Timeline</h2><ul class="tl">${P.timeline.map(t => `<li class="${t.kind}"><span class="k">${t.kind.toUpperCase()}</span><b>${esc(t.title)}</b><div class="mute" style="font-size:12.5px">${esc(t.when || 'time unknown')} · ${esc(t.detail)}</div></li>`).join('')}</ul>
      <p class="mute" style="font-size:12px;margin:0"><b>Known</b> = seen by VeriScope · <b>Claimed</b> = stated by the file or you, unverified · <b>Inferred</b> = deduced from analysis signals. Metadata dates are not verified editing history.</p></div>
    <div class="card"><h2>Source Comparison</h2><label class="f" style="margin-top:0">Compare with</label><select id="cmp"><option value="">Choose a file…</option>${list.filter(r => r.id !== id).map(r => `<option value="${r.id}" ${P.related[0] && P.related[0].id === r.id ? 'selected' : ''}>#${r.id} ${esc(r.filename)}</option>`).join('')}</select><div id="cmpres" style="margin-top:12px"><span class="mute">Pick a second file to see similarity and differences.</span></div></div></div>
  <div class="card gap"><h2>AI Origin Investigator</h2><div id="chat"></div></div>`;

  $('#pick').onchange = e => location.hash = '#/tracer/' + e.target.value;
  $('#stat').onchange = e => post(`/api/evidence/${id}/status`, {status: e.target.value}).then(() => toast('Status updated'));
  $('#s_save').onclick = () => post(`/api/evidence/${id}/source`, {url: $('#s_url').value, author: $('#s_author').value, date: $('#s_date').value, note: $('#s_note').value}).then(() => { toast('Source saved'); VS.pages.tracer(id); });
  $('#up').onchange = async e => { const f = e.target.files[0]; if (!f) return; const fd = new FormData(); fd.append('file', f); toast('Analyzing…'); try { const r = await upload('/api/analyze', fd, () => {}); location.hash = '#/tracer/' + r.id; } catch (err) { toast(err.message); } };
  $$('#clues .chip').forEach(b => b.onclick = () => { $$('#clues .chip').forEach(x => x.classList.toggle('on', x === b)); const c = P.clues[b.dataset.c]; $('#clue').innerHTML = `<div class="row sp"><b>${esc(c.label)}</b>${pill(c.status === 'supported' ? 'good' : c.status === 'uncertain' ? 'warn' : c.status === 'contradictory' ? 'alert' : 'info', c.status)}</div><div class="mono" style="margin:6px 0">${esc(c.value)}</div><div class="mute">${esc(c.note)}</div>`; });
  drawGraph($('#graph'), P.graph, n => { $('#node').innerHTML = `<b>${esc(n.label)}</b>${n.detail ? ' · ' + esc(n.detail) : ''}${n.evidence_id && n.evidence_id !== id ? ` <a href="#/tracer/${n.evidence_id}">Trace this file</a> · <a href="#" id="cmpbtn">Compare</a>` : ''}`; const cb = $('#cmpbtn'); if (cb) cb.onclick = ev => { ev.preventDefault(); $('#cmp').value = n.evidence_id; runCompare(); }; });
  const runCompare = async () => {
    const b = $('#cmp').value; if (!b) return; $('#cmpres').innerHTML = '<span class="spin"></span>';
    try {
      const r = await api(`/api/compare?a=${id}&b=${b}`);
      $('#cmpres').innerHTML = `<div class="grid" style="grid-template-columns:1fr 1fr 1fr;gap:8px"><figure style="margin:0"><img src="/api/evidence/${id}/img/original" style="width:100%;border-radius:8px"><figcaption class="mute" style="font-size:11px">This file</figcaption></figure>
        <figure style="margin:0"><img src="/api/evidence/${b}/img/original" style="width:100%;border-radius:8px"><figcaption class="mute" style="font-size:11px">Other file</figcaption></figure>
        <figure style="margin:0"><img src="/api/compare/diff?a=${id}&b=${b}" style="width:100%;border-radius:8px"><figcaption class="mute" style="font-size:11px">Difference map</figcaption></figure></div>
        <h3 style="margin-top:12px">${esc(r.conclusion)}</h3><p class="mute" style="margin:4px 0">Visual similarity <b>${r.similarity}%</b> · hash distance <b>${r.distance}/64</b> · mean pixel difference <b>${r.mean_pixel_diff}</b></p>${bar(r.similarity, 'accent')}
        <ul style="padding-left:18px;font-size:12.5px;margin:10px 0 0">${r.differences.length ? r.differences.map(d => `<li>${esc(d)}</li>`).join('') : '<li>No differences found in size, format or metadata.</li>'}</ul>`;
    } catch (e) { $('#cmpres').innerHTML = `<span style="color:var(--alert)">${esc(e.message)}</span>`; }
  };
  $('#cmp').onchange = runCompare; if ($('#cmp').value) runCompare();
  VS.chatWidget($('#chat'), {mode: 'origin', evidenceId: () => id, placeholder: 'Ask about the origin clues…',
    greeting: 'I can explain the clues, contradictions and gaps for this file and suggest where to look next. I cannot verify an origin or invent sources.',
    suggestions: ['Explain these clues simply', 'What contradicts what?', 'What should I investigate next?', 'Summarize possible relationships']});
};
