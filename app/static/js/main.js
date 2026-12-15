"use strict";
/* Router. Hash routes: #/overview, #/analyze, #/result/<id>, #/forensics, #/metadata, #/tracer/<id>, #/history, #/reports, #/assistant, #/settings */
async function route() {
  const [, name = 'overview', arg] = location.hash.split('/');
  const page = VS.pages[name] ? name : 'overview';
  $$('#nav a').forEach(a => a.classList.toggle('on', a.dataset.r.split(',').includes(page)));
  VS.drawer.close();
  VS.view.innerHTML = '<p class="sub"><span class="spin"></span> Loading…</p>';
  try { await VS.pages[page](arg); window.scrollTo(0, 0); }
  catch (e) { VS.view.innerHTML = `<div class="card empty" style="color:var(--alert)">${esc(e.message)}<br><br><a class="btn ghost" href="#/overview">Back to overview</a></div>`; console.error(e); }
}
addEventListener('hashchange', route);
route();
