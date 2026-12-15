"use strict";
/* The checker: drop files or paste a link. Work runs as a background job; we poll it and show live steps. */
function sendFile(fd, onUp) {
  return new Promise((resolve, reject) => {
    const x = new XMLHttpRequest(); x.open('POST', '/api/analyze');
    x.upload.onprogress = e => e.lengthComputable && onUp(e.loaded / e.total);
    x.onload = () => { let j = {}; try { j = JSON.parse(x.responseText); } catch (e) { /* ignore */ } x.status < 300 ? resolve(j) : reject(new Error(j.error || (x.status === 413 ? 'That file is too big for this server.' : 'Upload failed'))); };
    x.onerror = () => reject(new Error('Could not reach the VeriScope server.'));
    x.send(fd);
  });
}
async function waitJob(id, onStep) {
  for (;;) {
    const j = await api('/api/jobs/' + id);
    onStep(j);
    if (j.state === 'done') return j;
    if (j.state === 'error') throw new Error(j.error || 'Analysis failed');
    await new Promise(r => setTimeout(r, 600));
  }
}

VS.mountChecker = async (host, opt = {}) => {
  const [cs, caps] = await Promise.all([api('/api/cases'), api('/api/capabilities')]);
  const exts = new Set([].concat(...Object.values(caps.formats)));
  let mode = 'file', files = [], busy = false;
  host.innerHTML = `<div class="checker">
    <div class="seg" role="tablist"><button class="on" data-m="file">📁 Upload</button><button data-m="link">🔗 Paste a link</button></div>
    <div id="p-file"><label class="drop" id="drop"><input type="file" id="file" accept="image/*,video/*,audio/*" multiple hidden>
      <span class="emo">📸</span><span class="emo">🎬</span><span class="emo">🎧</span><b>Drop it here</b>
      <span class="mute">photos, videos or audio · or tap to browse · up to ${caps.max_upload_mb} MB each</span></label></div>
    <div id="p-link" hidden><div class="linkbox"><input id="url" type="url" inputmode="url" placeholder="Paste a YouTube, Instagram or direct file link…" autocomplete="off"><button id="golink">Check link</button></div>
      <div class="plats" style="margin-top:10px"><span class="kind">▶️ YouTube</span><span class="kind">📷 Instagram</span><span class="kind">🔗 any direct .jpg / .mp4 / .mp3 link</span></div>
      <p class="mute" style="font-size:13px;margin:10px 0 0">Platforms squash and re-save everything people upload, which erases some clues. VeriScope tells you which checks that affects.${caps.ytdlp ? '' : ' <b style="color:var(--warn)">Platform links are switched off on this server (yt-dlp missing).</b>'}</p></div>
    ${caps.ffmpeg ? '' : '<div class="notice">⚠️ ffmpeg is not installed on this server, so video and audio checks are off. Photos still work.</div>'}
    <div id="queue" class="queue"></div>
    <div class="row" id="ctl"><select id="case" style="max-width:240px">${cs.map(c => `<option value="${c.id}">📁 ${esc(c.name)}</option>`).join('')}</select><button id="go">Check it ✨</button></div></div>`;
  const q = $('#queue', host), ctl = $('#ctl', host), go = $('#go', host);
  const icon = f => /^video/.test(f.type) || /\.(mp4|mov|m4v|webm|mkv|avi|3gp|mpe?g|flv|wmv|ts)$/i.test(f.name) ? '🎬' : /^audio/.test(f.type) || /\.(mp3|wav|m4a|aac|og[ga]|opus|flac|wma|aiff?|amr)$/i.test(f.name) ? '🎧' : '📸';
  const item = (em, name, extra = '') => { const d = document.createElement('div'); d.className = 'qi fadein'; d.innerHTML = `<span class="em">${em}</span><div class="nm"><b>${esc(name)}</b><div class="mute" style="font-size:12.5px" data-s>${extra}</div><div class="prog"><i></i></div></div>`; q.appendChild(d); return d; };
  const draw = () => { q.innerHTML = ''; files.forEach(f => { const d = item(icon(f), f.name, fmtSize(f.size)); d.querySelector('.prog').style.display = 'none'; }); $('#go', host).hidden = !files.length; ctl.hidden = mode !== 'file' && false; };
  const take = fl => { files = [...fl].filter(f => exts.has((f.name.split('.').pop() || '').toLowerCase())); if (!files.length) toast('That file type is not supported yet'); draw(); };
  $$('.seg button', host).forEach(b => b.onclick = () => { if (busy) return; mode = b.dataset.m; $$('.seg button', host).forEach(x => x.classList.toggle('on', x === b)); $('#p-file', host).hidden = mode !== 'file'; $('#p-link', host).hidden = mode !== 'link'; q.innerHTML = ''; files = []; $('#go', host).hidden = true; });
  const drop = $('#drop', host), input = $('#file', host);
  ['dragover', 'dragenter'].forEach(e => drop.addEventListener(e, ev => { ev.preventDefault(); drop.classList.add('hot'); }));
  ['dragleave', 'drop'].forEach(e => drop.addEventListener(e, ev => { ev.preventDefault(); drop.classList.remove('hot'); }));
  drop.addEventListener('drop', ev => take(ev.dataTransfer.files)); input.onchange = () => take(input.files);
  const step = (d, text, pct) => { $('[data-s]', d).textContent = text; $('.prog', d).style.display = ''; $('.prog i', d).style.width = Math.round(pct * 100) + '%'; };
  const finish = ids => { busy = false; if (ids.length === 1) location.hash = '#/result/' + ids[0]; else if (ids.length > 1) { toast(ids.length + ' files checked'); location.hash = '#/history'; } };
  go.onclick = async () => {
    busy = true; go.disabled = true; q.innerHTML = ''; const done = [];
    for (const f of files) {
      const d = item(icon(f), f.name, 'Uploading…'); const fd = new FormData(); fd.append('file', f); fd.append('case_id', $('#case', host).value);
      try {
        const r = await sendFile(fd, p => step(d, `Uploading ${Math.round(p * 100)}%`, p * 0.15));
        const j = await waitJob(r.job, j => step(d, j.step, 0.15 + 0.85 * (j.pct || 0)));
        done.push(j.evidence_id); step(d, 'Done ✅', 1);
      } catch (e) { $('[data-s]', d).innerHTML = `<span style="color:var(--alert)">${esc(e.message)}</span>`; toast(f.name + ': ' + e.message); }
    }
    go.disabled = false; if (done.length) finish(done); else busy = false;
  };
  const runLink = async () => {
    const url = $('#url', host).value.trim(); if (!url) return toast('Paste a link first');
    busy = true; $('#golink', host).disabled = true; q.innerHTML = ''; const d = item('🔗', url);
    try {
      const fd = new FormData(); fd.append('url', url); fd.append('case_id', $('#case', host)?.value || 1);
      const r = await sendFile(fd, () => { });
      const j = await waitJob(r.job, j => step(d, j.step, j.pct || 0.03));
      finish([j.evidence_id]);
    } catch (e) { $('[data-s]', d).innerHTML = `<span style="color:var(--alert)">${esc(e.message)}</span>`; busy = false; }
    $('#golink', host).disabled = false;
  };
  $('#golink', host).onclick = runLink; $('#url', host).addEventListener('keydown', e => e.key === 'Enter' && runLink());
  if (!$('#case', host)) { /* link mode before any file: use the default case */ }
  $('#go', host).hidden = true;
};

VS.pages.analyze = async () => {
  VS.view.innerHTML = `<h1>Check <span class="grad">anything</span> 🔎</h1><p class="sub">Photos, videos, voice notes or a YouTube / Instagram link. We run a whole stack of checks and show you <b>where</b> it was edited, not just a number.</p><div id="chk"></div>`;
  await VS.mountChecker($('#chk'));
};
