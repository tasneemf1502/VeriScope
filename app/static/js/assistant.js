"use strict";
/* Reusable chat widget (AI Forensic Assistant page and the Origin Investigator share it). */
VS.chatWidget = (el, opt) => {
  const hist = [];
  el.innerHTML = `<div class="chat"><div class="chat-log"></div><div class="chips" style="margin-top:10px">${opt.suggestions.map(s => `<button class="chip" type="button">${esc(s)}</button>`).join('')}</div>
    <div class="chat-in"><input type="text" placeholder="${esc(opt.placeholder)}" maxlength="1000"><button type="button">Send</button></div></div>`;
  const log = $('.chat-log', el), input = $('input', el), btn = $('.chat-in button', el);
  const add = (cls, html) => { const d = document.createElement('div'); d.className = 'msg ' + cls; d.innerHTML = html; log.append(d); log.scrollTop = log.scrollHeight; return d; };
  add('bot', `<span class="ai-ico">AI</span>${esc(opt.greeting)}`);
  const send = async text => {
    text = (text || input.value).trim(); if (!text) return; input.value = ''; btn.disabled = true;
    add('user', esc(text)); const t = add('bot', '<span class="typing"><span></span><span></span><span></span></span>');
    try {
      const r = await post('/api/assistant', {message: text, history: hist, evidence_id: opt.evidenceId(), mode: opt.mode});
      t.innerHTML = '<span class="ai-ico">AI</span>' + md(r.reply); hist.push({role: 'user', text}, {role: 'assistant', text: r.reply});
    } catch (e) { t.className = 'msg bot err'; t.innerHTML = esc(e.message); }
    btn.disabled = false; log.scrollTop = log.scrollHeight;
  };
  btn.onclick = () => send(); input.onkeydown = e => { if (e.key === 'Enter') send(); };
  $$('.chip', el).forEach(c => c.onclick = () => send(c.textContent));
  return {send};
};

VS.pages.assistant = async () => {
  const [list, st] = await Promise.all([api('/api/evidence'), api('/api/assistant/status')]);
  const seed = JSON.parse(sessionStorage.getItem('vs_ai_seed') || 'null'); sessionStorage.removeItem('vs_ai_seed');
  VS.view.innerHTML = `<h1>VeriScope AI Forensic Assistant</h1><p class="sub">Ask about a result in plain language. The assistant only sees the real analysis data of the file you choose, and it cannot declare a file authentic or fake by itself.</p>
  ${st.configured ? '' : `<div class="card" style="border-color:var(--alert)">The AI key is not configured. Add it to the <code>.env</code> file and restart.</div>`}
  <div class="card gap"><label class="f">File to discuss</label><select id="ctx"><option value="">No file (general forensics questions)</option>${list.map(r => `<option value="${r.id}" ${seed && seed.id == r.id ? 'selected' : ''}>#${r.id} ${esc(r.filename)} · ${r.verdict}</option>`).join('')}</select><br>
  <div id="chat"></div></div>`;
  const w = VS.chatWidget($('#chat'), {mode: 'forensic', evidenceId: () => $('#ctx').value || null, placeholder: 'Ask about the results…',
    greeting: 'Hello. Choose a file above and ask me to explain its results, compare engines, or suggest next investigation steps.',
    suggestions: ['Explain the overall verdict in simple words', 'Which engine matters most here?', 'What are the limits of these results?', 'What should I check next?']});
  if (seed && seed.text) w.send(seed.text);
};
