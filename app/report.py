"""Self-contained HTML forensic report (images embedded, print-to-PDF friendly)."""
import base64
import html
import os
import time


def _b64(path):
    return "data:image/png;base64," + base64.b64encode(open(path, "rb").read()).decode() if os.path.exists(path) else ""


def build_report(row, res, log, edir):
    e = html.escape
    col = {"good": "#1c8a4f", "info": "#4a5b6b", "warn": "#c77a00", "alert": "#c62828"}
    eng = "".join(
        f"<section><h3>{e(x['name'])} <span style='color:{col['alert' if x['score']>=60 else 'warn' if x['score']>=35 else 'good']}'>{x['score']:.0f}/100</span></h3>"
        f"<small>weight {x['weight']} · confidence {x['confidence']:.2f}</small><ul>" +
        "".join(f"<li style='color:{col[f['level']]}'>{e(f['text'])}</li>" for f in x["findings"]) + "</ul>" +
        (f"<img src='{_b64(os.path.join(edir, x['id'] + '.png'))}'>" if x.get("has_visual") else "") + "</section>"
        for x in res["engines"])
    def ts(t):
        return f"{int(t // 60)}:{t % 60:05.2f}"
    kind = res.get("media_type", "image")
    pts = "".join(f"<tr><td>{ts(p['t'])}{' – ' + ts(p['end']) if p.get('end') else ''}</td><td>{e(p['level'])}</td><td>{p['agree']}</td><td>{e(p['title'])}</td></tr>"
                  for p in res.get("edit_points", []) if p.get("kind") != "note")
    edits = (f"<h2>Suspected edit points</h2><table><tr><td><b>Time</b></td><td><b>Level</b></td><td><b>Checks agreeing</b></td><td><b>What was found</b></td></tr>{pts}</table>"
             if kind != "image" and pts else "<h2>Suspected edit points</h2><p>None found.</p>" if kind != "image" else "")
    src = res.get("source") or {}
    srctxt = (f"<h2>Source</h2><table>{''.join(f'<tr><td>{k}</td><td>{e(str(v))}</td></tr>' for k, v in src.items() if v)}</table>" if any(src.values()) else "")
    notice = f"<p><i>{e(res['notice'])}</i></p>" if res.get("notice") else ""
    logs = "".join(f"<tr><td>{time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(l['ts']))}</td><td>{e(l['action'])}</td><td>{e(l['detail'] or '')}</td></tr>" for l in log)
    return f"""<!doctype html><meta charset=utf-8><title>VeriScope report #{row['id']}</title>
<style>body{{font:15px/1.5 Georgia,serif;max-width:860px;margin:30px auto;padding:0 20px;color:#14212b}}h1,h2,h3{{font-family:system-ui}}
img{{max-width:100%;border:1px solid #ccd}}table{{border-collapse:collapse;width:100%;font:13px monospace}}td{{border:1px solid #ccd;padding:4px 8px}}
.v{{padding:14px 18px;border-left:6px solid {col[res['level']]};background:#f3f5f8}}section{{break-inside:avoid;margin:18px 0}}code{{word-break:break-all}}</style>
<h1>VeriScope forensic report</h1><p>Generated {time.strftime('%Y-%m-%d %H:%M')} · Evidence #{row['id']} · <b>{e(row['filename'])}</b></p>
<div class=v><h2 style='margin:0'>{e(res['verdict'])} — {res['score']:.0f}/100</h2><p>{e(res['summary'])}</p></div>
<h2>Integrity</h2><table><tr><td>SHA-256</td><td><code>{row['sha256']}</code></td></tr><tr><td>MD5</td><td><code>{row['md5']}</code></td></tr>
<tr><td>Perceptual hash</td><td>{row['phash']}</td></tr><tr><td>Size</td><td>{row['size']} bytes{(' · ' + str(res['size'][0]) + '×' + str(res['size'][1])) if res['size'][0] else ''}{(' · ' + str(res['duration']) + ' s') if res.get('duration') else ''}</td></tr></table>
{notice}{srctxt}{edits}<h2>Specimen ({kind})</h2><img src='{_b64(os.path.join(edir, 'original.png'))}'>
<h2>Engine findings</h2>{eng}<h2>Analyst notes</h2><p>{e(row['notes'] or '—')}</p>
<h2>Chain of custody</h2><table>{logs}</table>
<p><small>Automated analysis gives investigative leads, not legal proof. Verify with an expert before relying on it.</small></p>"""
