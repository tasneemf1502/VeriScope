"use strict";
/* Image Forensics, Metadata Analysis, Investigation History, Evidence Reports, Settings */
VS.pages.forensics = async () => {
  const [eng, s] = await Promise.all([api('/api/engines'), api('/api/stats')]); let tab = 'image';
  const n = m => eng.filter(e => e.media === m).length;
  VS.view.innerHTML = `<h1>How the checks <span class="grad">work</span> 🧠</h1><p class="sub">Every check is independent: it gives a 0-100 suspicion score, a confidence and plain-language findings. They are blended by importance × confidence, and one decisive signal can't be averaged away. Video and audio checks also pin their findings to exact timestamps.</p>
  <div class="tabs" id="mt">${[['image', '📸 Photos'], ['video', '🎬 Video'], ['audio', '🎧 Audio']].map(([m, t]) => `<button data-m="${m}" class="${m === tab ? 'on' : ''}">${t} · ${n(m)}</button>`).join('')}</div><div id="el"></div>
  <div class="card gap"><h2>Verdict scale</h2><div class="legend"><span><i style="background:var(--good)"></i>0-29 Looks real (likely authentic)</span><span><i style="background:var(--info)"></i>30-49 Not sure (inconclusive)</span><span><i style="background:var(--warn)"></i>50-69 Maybe edited (likely manipulated)</span><span><i style="background:var(--alert)"></i>70+ Edited! (highly suspicious)</span></div>
  <p class="mute" style="margin:12px 0 0">Honest limit: these are leads for a human, not proof. Platforms like YouTube and Instagram re-encode uploads, which erases clues; VeriScope halves the weight of checks that depend on the original file when a file came from a link.</p></div>`;
  const draw = () => { $('#el').innerHTML = `<div class="grid g2">${eng.filter(e => e.media === tab).map(e => { const a = s.engine_avg[e.name], l = a === undefined ? 'info' : lvl(a);
    return `<div class="card" style="border-color:${col(l)};box-shadow:5px 5px 0 ${col(l)}"><div class="row sp"><h3>${esc(e.name)}</h3>${pill(l, a === undefined ? 'no data yet' : 'avg ' + a)}</div>
    <p style="margin:8px 0 4px">${esc(e.does)}</p><p class="mute" style="margin:0;font-size:12.5px"><b>Limit:</b> ${esc(e.limit)}</p><p class="mute" style="margin:6px 0 0;font-size:12px">weight ${e.weight} · ${s.engine_alerts[e.name] || 0} alert(s) so far</p></div>`; }).join('')}</div>`; };
  $$('#mt button', VS.view).forEach(b => b.onclick = () => { tab = b.dataset.m; $$('#mt button', VS.view).forEach(x => x.classList.toggle('on', x === b)); draw(); }); draw();
};

VS.pages.metadata = async arg => {
  const list = await api('/api/evidence');
  if (!list.length) { VS.view.innerHTML = '<h1>Metadata</h1>' + empty('Nothing checked yet.', ['#/analyze', 'Check a file']); return; }
  const id = arg || list[0].id;
  VS.view.innerHTML = `<h1>Hidden <span class="grad">metadata</span> 🏷️</h1><p class="sub">Everything tucked inside the file: camera, dates, apps. It is only a claim: it can be removed or faked.</p>
  <div class="card"><label class="f">Choose a file</label><select id="pick">${list.map(r => `<option value="${r.id}" ${r.id == id ? 'selected' : ''}>#${r.id} ${esc(r.filename)}</option>`).join('')}</select></div><div id="md" class="gap"></div>`;
  const load = async i => {
    const r = await api('/api/evidence/' + i), m = r.engines.find(e => e.id === 'metadata'), t = Object.entries(m.table || {});
    const key = ['Make', 'Model', 'Software', 'DateTime', 'DateTimeOriginal', 'GPSInfo'];
    $('#md').innerHTML = `<div class="grid g2" style="align-items:start"><div class="card"><div class="row sp"><h2 style="margin:0">Embedded fields</h2>${pill(lvl(m.score), 'score ' + m.score)}</div><br>${t.length ? `<table>${t.map(([k, v]) => `<tr><td><b style="color:${key.includes(k) ? 'var(--accent)' : 'inherit'}">${esc(k)}</b></td><td class="mono">${esc(v)}</td></tr>`).join('')}</table>` : '<p class="empty">No embedded metadata found. This is common for screenshots and chat-app images.</p>'}</div>
    <div class="card"><h2>Findings</h2><ul style="padding-left:18px;margin:0">${m.findings.map(f => `<li style="color:${col(f.level)}">${esc(f.text)}</li>`).join('')}</ul>
    <h2 style="margin-top:18px">Counts</h2><p class="mute">${m.metrics.fields} fields · ${m.metrics.ai_markers} AI marker(s) · ${m.metrics.editor_markers} editor marker(s)</p>
    <div class="row"><button class="sm" id="e5">Explain in 5 points</button><a class="btn sm ghost" href="#/tracer/${r.id}">Open in Origin Tracer</a></div></div></div>`;
    $('#e5').onclick = () => openExplain(r, 'metadata');
  };
  $('#pick').onchange = e => { history.replaceState(null, '', '#/metadata/' + e.target.value); load(e.target.value); }; await load(id);
};

VS.pages.history = async () => {
  const [rows, cs] = await Promise.all([api('/api/evidence'), api('/api/cases')]); let filter = '';
  VS.view.innerHTML = `<h1>Your <span class="grad">receipts</span> 🧾</h1><p class="sub">Everything you checked, grouped into cases, with a chain-of-custody log. Tap a row to reopen it.</p>
  <div class="grid g2" style="grid-template-columns:2.2fr 1fr;align-items:start"><div class="card"><div class="row sp" style="margin-bottom:10px"><h2 style="margin:0">Evidence</h2><select id="cf" style="max-width:220px"><option value="">All cases</option>${cs.map(c => `<option value="${c.id}">${esc(c.name)} (${c.items})</option>`).join('')}</select></div><div id="tb"></div></div>
  <div class="card"><h2>New case</h2><label class="f">Case name</label><input id="cn" placeholder="e.g. Social media fake images"><label class="f">Description</label><textarea id="cd" rows="3" placeholder="Optional"></textarea><br><br><button id="ca">Create case</button></div></div>
  <div class="card gap"><h2>Chain of custody</h2><div id="au"></div></div>`;
  const draw = () => {
    const r = rows.filter(x => !filter || x.case_id == filter);
    $('#tb').innerHTML = r.length ? `<table><tr><th>#</th><th>File</th><th>Case</th><th>Verdict</th><th>Status</th><th></th></tr>${r.map(x => `<tr class="click" data-id="${x.id}"><td>${x.id}</td><td>${kindBadge(x.kind)} ${esc(x.filename)}<br><span class="mute mono">${x.sha256.slice(0, 14)}…</span></td>
      <td onclick="event.stopPropagation()"><select data-mv="${x.id}" style="padding:4px">${cs.map(c => `<option value="${c.id}" ${c.id === x.case_id ? 'selected' : ''}>${esc(c.name)}</option>`).join('')}</select></td>
      <td>${pill(x.level, x.verdict + ' · ' + x.score)}</td><td>${esc(x.status)}</td><td><button class="danger sm" data-del="${x.id}">Delete</button></td></tr>`).join('')}</table>` : '<p class="empty">No evidence here yet.</p>';
    $$('tr.click', VS.view).forEach(t => t.onclick = () => location.hash = '#/result/' + t.dataset.id);
    $$('[data-mv]', VS.view).forEach(s => s.onchange = () => post(`/api/evidence/${s.dataset.mv}/move`, {case_id: s.value}).then(() => toast('Moved')));
    $$('[data-del]', VS.view).forEach(b => b.onclick = async e => { e.stopPropagation(); if (confirm('Delete this evidence permanently?')) { await api('/api/evidence/' + b.dataset.del, {method: 'DELETE'}); VS.pages.history(); } });
  };
  $('#cf').onchange = e => { filter = e.target.value; draw(); }; draw();
  $('#ca').onclick = async () => { try { await post('/api/cases', {name: $('#cn').value, description: $('#cd').value}); toast('Case created'); VS.pages.history(); } catch (e) { toast(e.message); } };
  const au = await api('/api/custody');
  $('#au').innerHTML = au.length ? `<table><tr><th>Time</th><th>Action</th><th>Evidence</th><th>Detail</th></tr>${au.slice(0, 25).map(a => `<tr><td class="mono">${when(a.ts)}</td><td><b>${esc(a.action)}</b></td><td>${a.evidence_id ? '#' + a.evidence_id + ' ' + esc(a.filename || '(deleted)') : ''}</td><td>${esc(a.detail)}</td></tr>`).join('')}</table>` : '<p class="empty">No events yet.</p>';
};

VS.pages.reports = async () => {
  const rows = await api('/api/evidence');
  VS.view.innerHTML = `<h1>Reports 📄</h1><p class="sub">Grab a full write-up for any check, including the edit-point table for video and audio. Open it and hit Print → Save as PDF if you need a PDF.</p>
  <div class="card">${rows.length ? `<table><tr><th>#</th><th>File</th><th>Verdict</th><th>Created</th><th></th></tr>${rows.map(r => `<tr><td>${r.id}</td><td>${esc(r.filename)}</td><td>${pill(r.level, r.verdict + ' · ' + r.score)}</td><td>${when(r.created)}</td>
    <td class="row"><a class="btn sm ghost" href="/api/evidence/${r.id}/report" target="_blank">Preview</a><a class="btn sm" href="/api/evidence/${r.id}/report?dl=1">Download</a><button class="sm ghost" data-n="${r.id}">Analyst note</button></td></tr>`).join('')}</table>` : '<p class="empty">No reports yet. Check something first.</p>'}</div>`;
  $$('[data-n]', VS.view).forEach(b => b.onclick = async () => {
    const r = await api('/api/evidence/' + b.dataset.n);
    VS.drawer.open(`<h2>Analyst note · ${esc(r.filename)}</h2><textarea id="nt" rows="8" placeholder="Observations, source, context…">${esc(r.notes || '')}</textarea><div class="row gap"><button id="sv">Save note</button><button class="ghost" id="cl">Close</button></div>`);
    $('#cl').onclick = VS.drawer.close; $('#sv').onclick = () => post(`/api/evidence/${r.id}/notes`, {notes: $('#nt').value}).then(() => { toast('Note saved'); VS.drawer.close(); });
  });
};

VS.pages.settings = async () => {
  const [ai, caps] = await Promise.all([api('/api/assistant/status'), api('/api/capabilities')]), cur = document.documentElement.dataset.theme;
  VS.view.innerHTML = `<h1>Pick your <span class="grad">theme</span> 🎨</h1><p class="sub">Theme, server status and the AI buddy.</p>
  <div class="card"><h2>Theme</h2><div class="row">${VS.themes.map(([id, n, c]) => `<button class="theme ${id === cur ? 'on' : ''}" data-t="${id}"><b>${n}</b><div class="sw">${c.map(x => `<i style="background:${x}"></i>`).join('')}</div></button>`).join('')}</div>
  <p class="mute" style="margin:12px 0 0">To add your own theme, copy a <code>[data-theme=…]</code> block at the top of <code>app/static/css/style.css</code> and change the colours.</p></div>
  <div class="card gap"><h2>AI assistant</h2><p style="margin:0">Provider: <b>${esc(ai.provider)}</b> · Model: <b>${esc(ai.model)}</b> · Key: ${ai.configured ? pill('good', 'configured') : pill('alert', 'missing')}</p>
  <p class="mute" style="margin:8px 0 0">The key lives only in the <code>.env</code> file on the server and is never sent to your browser.${ai.configured ? '' : ' Add it to .env and restart the app.'}</p>
  <div class="row gap"><button id="tai" class="sm">Test AI connection</button><span id="tres" class="mute"></span></div><div id="tdet" style="margin-top:8px;font-size:12.5px"></div></div>
  <div class="card gap"><h2>This server</h2><div class="row">${pill(caps.ffmpeg ? 'good' : 'alert', caps.ffmpeg ? 'ffmpeg ready (video + audio)' : 'ffmpeg missing: video/audio off')}${pill(caps.ytdlp ? 'good' : 'warn', caps.ytdlp ? 'links ready: ' + caps.platforms.slice(0, 3).join(', ') + '…' : 'yt-dlp missing: platform links off')}${pill('info', 'upload limit ' + caps.max_upload_mb + ' MB')}${pill('info', 'first ' + caps.max_video_seconds + ' s of each video analysed')}</div></div>
  <div class="card gap"><h2>About</h2><p class="mute" style="margin:0">VeriScope gives investigative leads, not legal proof. Detected signals are not verified conclusions. No demo or simulated results are shown: every number comes from the engines. Files in the <code>samples</code> folder are synthetic test media.</p></div>`;
  $('#tai').onclick = async () => {
    $('#tres').innerHTML = '<span class="spin"></span> Testing…'; $('#tdet').innerHTML = '';
    try { const r = await api('/api/assistant/test'); $('#tres').innerHTML = r.ok ? pill('good', 'Working · ' + esc(r.model)) : pill('alert', 'Not working');
      $('#tdet').innerHTML = r.steps.map(x => `<div style="color:${x.ok ? 'var(--good)' : 'var(--alert)'}">${x.ok ? '✓' : '✗'} ${esc(x.step)}: <span class="mono">${esc(x.detail)}</span></div>`).join(''); }
    catch (e) { $('#tres').textContent = e.message; }
  };
  $$('.theme', VS.view).forEach(b => b.onclick = () => { VS.setTheme(b.dataset.t); $$('.theme', VS.view).forEach(x => x.classList.toggle('on', x === b)); });
};

VS.pages.about = async () => {
  const [eng, caps] = await Promise.all([api('/api/engines'), api('/api/capabilities')]), n = m => eng.filter(e => e.media === m).length;
  const team = [['Tasneem Fathima', '1VI24CD042', '#FF8FB8', '#B58CFF'], ['Fathima Sukaina', '1VI24CD011', '#8EC5FF', '#7C8CFF'], ['Sneha Biradar', '1VI24CD038', '#5CCB9B', '#4FB7D9'], ['BusiReddy Pallavi', '1VI24CD006', '#FFB84D', '#FF8FB8']];
  VS.view.innerHTML = `<div class="card about-hero fadein"><div>${mascot('hi', 150)}</div><div style="flex:1;min-width:260px"><h1 style="font-size:clamp(28px,5vw,44px)">About <span class="grad">VeriScope</span> 💖</h1>
    <p class="sub" style="margin:0">VeriScope is a media-forensics web app. Give it a photo, a video, a voice note or a YouTube / Instagram link and it tells you whether it looks edited, and for video and audio, <b>where</b> on the timeline the edit is.</p></div></div>
  <div class="grid g2 gap"><div class="card"><h2>How it works 🔬</h2><div class="steps">
    <div><b>You drop a file or paste a link.</b><br><span class="mute">Links are fetched safely on the server (private addresses are blocked).</span></div>
    <div><b>${n('image')} photo, ${n('video')} video and ${n('audio')} audio checks run.</b><br><span class="mute">Compression, noise, copy-paste, metadata, frame timing, cuts, audio splices and more.</span></div>
    <div><b>Scores are combined fairly.</b><br><span class="mute">One weak or noisy check can no longer condemn a normal photo. A result is only "edited" when strong evidence agrees.</span></div>
    <div><b>You see exactly where.</b><br><span class="mute">Edit points show on a timeline and every check explains itself in plain words.</span></div></div></div>
  <div class="card"><h2>Honest limits 🤝</h2><ul class="mute" style="padding-left:18px;margin:0;line-height:1.7">
    <li>A score is a <b>lead, not proof</b>. Never accuse anyone using this alone.</li>
    <li>Photos from phones, WhatsApp or screenshots are re-compressed, which hides some traces. A small, careful edit can come out as "not sure".</li>
    <li>Platform videos (YouTube / Instagram) are already re-encoded, so some checks are trusted less.</li>
    <li>We tuned on real camera photos: genuine photos are almost never flagged, but subtle edits are only partly caught.</li>
    <li>Only the first ${caps.max_video_seconds || 300}s of long video / audio is analysed.</li></ul></div></div>
  <div class="sechead"><h2>Made by 💕</h2><span class="mute">Vemana Institute of Technology · CSE (Data Science)</span></div>
  <div class="team">${team.map(([nm, usn, a, b]) => `<div class="card member" style="--a:${a};--b:${b}"><div class="av">${nm[0]}</div><b>${esc(nm)}</b><small>${usn}</small></div>`).join('')}</div>
  <div class="card gap"><h2>Built with 🧰</h2><div class="chips">${['Python', 'Flask', 'SQLite', 'Pillow + NumPy', 'FFmpeg', 'yt-dlp', 'HTML · CSS · JS', 'Docker', 'GitHub Projects (Kanban)'].map(t => `<span class="chip" style="cursor:default">${t}</span>`).join('')}</div></div>`;
};
