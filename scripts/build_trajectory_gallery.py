#!/usr/bin/env python3
"""Build a self-contained, browsable HTML gallery of held-out task trajectories.

Emits trajectories/index.html with every baseline step screenshot EMBEDDED as a
base64 data URI (resized for a reasonable file size), so the single file renders
anywhere — opened locally, downloaded on its own, via htmlpreview, GitHub Pages,
or a private repo — with no dependency on separately-hosted images.

Includes a sticky toolbar to search tasks and filter by difficulty and by
baseline outcome (pass / fail), with a live "showing X of N" counter.

    .venv/bin/python scripts/build_trajectory_gallery.py --set 50

Run after the pipeline experiment(s).
"""
from __future__ import annotations

import argparse
import base64
import html
import json
from io import BytesIO
from pathlib import Path

from PIL import Image as PILImage

PROJECT_ROOT = Path(__file__).resolve().parent.parent
RESULTS = PROJECT_ROOT / "results"
OUT = PROJECT_ROOT / "trajectories" / "index.html"


def _read_json(path: Path, default):
    try:
        return json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return default


def _records(which: str) -> list[dict]:
    def tag(path: Path, group: str) -> list[dict]:
        recs = _read_json(path / "experiment_summary.json", {}).get("records", [])
        for r in recs:
            r["_group"] = group
        return recs
    recs = tag(RESULTS / "experiment_30", "experiment_30")
    if which == "50":
        recs += tag(RESULTS / "experiment_50", "experiment_50")
    return recs


def _data_uri(path: Path, width: int, quality: int) -> str:
    with PILImage.open(path) as image:
        image = image.convert("RGB")
        scale = min(1.0, width / image.width)
        if scale < 1.0:
            image = image.resize((int(image.width * scale), int(image.height * scale)))
        buffer = BytesIO()
        image.save(buffer, format="JPEG", quality=quality, optimize=True)
    return "data:image/jpeg;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")


def main() -> None:
    parser = argparse.ArgumentParser(description="Build the self-contained trajectory gallery")
    parser.add_argument("--set", dest="which", choices=["30", "50"], default="50")
    parser.add_argument("--width", type=int, default=860, help="embedded image width (px)")
    parser.add_argument("--quality", type=int, default=82, help="embedded JPEG quality")
    args = parser.parse_args()
    records = _records(args.which)
    if not records:
        raise SystemExit("No records - run the pipeline experiment first.")

    esc = html.escape
    n = len(records)
    n_fail = sum(1 for r in records if not r.get("baseline_pass"))
    sections = []
    meta = []  # per-task metadata for the client-side CSV export
    causes = ["Environment", "Reasoning", "Grounding", "Insufficient Budget", "Task/Judge"]

    for i, r in enumerate(records, 1):
        group = r.get("_group", "experiment_30")
        task_id = r.get("task_id", "")
        shots = sorted((RESULTS / group / task_id / "baseline" / "trajectory").glob("*.png"))
        passed = bool(r.get("baseline_pass"))
        state = "pass" if passed else "fail"
        difficulty = r.get("difficulty", "")
        cause = r.get("predicted_cause")
        if passed:
            tail = "baseline passed"
        elif r.get("needs_human"):
            tail = f"{cause} → human handoff"
        else:
            tail = f"{cause} → {'RECOVERED' if r.get('recovered') is True else 'not recovered'}"
        set_tag = "first 30" if group == "experiment_30" else "extra 20"

        figs = []
        for step, path in enumerate(shots, 1):
            uri = _data_uri(path, args.width, args.quality)
            # Embed each image once; a JS lightbox reuses the same src on click.
            figs.append(
                f'<figure><img class="shot" loading="lazy" src="{uri}" '
                f'alt="Step {step} of task {i}"><figcaption>Step {step}</figcaption></figure>')
        strip = "".join(figs) or '<p class="empty">No screenshots recorded.</p>'
        search_text = esc(f"{r.get('task','')} {task_id} {cause or ''}".lower())
        meta.append({
            "n": i, "id": task_id, "difficulty": difficulty, "set": set_tag,
            "task": r.get("task", ""), "website": r.get("website", ""),
            "modelBaseline": "PASS" if passed else "FAIL",
            "modelCause": "" if passed else (cause or ""),
        })
        cause_opts = "".join(f"<option>{c}</option>" for c in causes)

        sections.append(f'''
    <section class="task {state}" data-diff="{esc(difficulty)}" data-state="{state}"
             data-id="{esc(task_id)}" data-search="{search_text}">
      <header>
        <span class="badge {state}">{'PASS' if passed else 'FAIL'}</span>
        <span class="diff {esc(difficulty)}">{esc(difficulty)}</span>
        <span class="set">{esc(set_tag)}</span>
        <h2>#{i} {esc(r.get("task",""))}</h2>
        <span class="reviewed" data-id="{esc(task_id)}"></span>
      </header>
      <p class="sub"><a href="{esc(r.get("website",""))}" target="_blank" rel="noreferrer">{esc(r.get("website",""))}</a>
         · {esc(task_id)} · {len(shots)} steps · model: {esc(tail)}</p>
      <div class="strip">{strip}</div>
      <div class="review" data-id="{esc(task_id)}">
        <div class="rrow">
          <span class="rlabel">YOUR VERDICT</span>
          <button class="vbtn success" data-v="success" type="button">SUCCESS</button>
          <button class="vbtn fail" data-v="fail" type="button">FAIL</button>
          <label class="rcause">CAUSE (if fail)
            <select class="causeSel"><option value="">—</option>{cause_opts}</select>
          </label>
        </div>
        <textarea class="noteBox" rows="2" placeholder="Note — why did it succeed / fail?"></textarea>
      </div>
    </section>''')

    meta_json = json.dumps(meta, ensure_ascii=False).replace("</", "<\\/")
    review_js = ('const META = __META__;\n' + r'''
const KEY = 'omw_review_v1';
let store = {};
try { store = JSON.parse(localStorage.getItem(KEY) || '{}'); } catch (e) { store = {}; }
function save() { try { localStorage.setItem(KEY, JSON.stringify(store)); } catch (e) {} }
function updateJudged() {
  const vals = Object.values(store);
  const succ = vals.filter(r => r && r.verdict === 'success').length;
  const fail = vals.filter(r => r && r.verdict === 'fail').length;
  const done = succ + fail, total = META.length;
  document.getElementById('judged').textContent =
    `judged ${done}/${total} · ${succ} success · ${fail} fail · ${total - done} to go`;
  const bar = document.getElementById('progBar');
  if (bar) bar.style.width = total ? (done / total * 100).toFixed(1) + '%' : '0%';
}
document.querySelectorAll('.review').forEach(panel => {
  const id = panel.dataset.id, rec = store[id] || {};
  const note = panel.querySelector('.noteBox'), sel = panel.querySelector('.causeSel');
  const badge = document.querySelector(`.reviewed[data-id="${CSS.escape(id)}"]`);
  const refreshButtons = v => panel.querySelectorAll('.vbtn').forEach(b => b.classList.toggle('active', v === b.dataset.v));
  const mark = () => { if (badge) badge.textContent = (store[id] && store[id].verdict) ? 'REVIEWED ✓' : ''; };
  refreshButtons(rec.verdict);
  if (rec.cause) sel.value = rec.cause;
  if (rec.note) note.value = rec.note;
  mark();
  panel.querySelectorAll('.vbtn').forEach(btn => btn.addEventListener('click', () => {
    const cur = store[id] || {};
    cur.verdict = cur.verdict === btn.dataset.v ? '' : btn.dataset.v;
    store[id] = cur; refreshButtons(cur.verdict); save(); mark(); updateJudged();
  }));
  sel.addEventListener('change', () => { (store[id] = store[id] || {}).cause = sel.value; save(); updateJudged(); });
  note.addEventListener('input', () => { (store[id] = store[id] || {}).note = note.value; save(); });
});
updateJudged();
document.getElementById('export').addEventListener('click', () => {
  const cols = ['#','Task ID','Difficulty','Set','Task','Website','Model baseline','Model cause','Human verdict','Human cause label','Note'];
  const q = v => '"' + String(v == null ? '' : v).replace(/"/g, '""') + '"';
  const rows = META.map(m => {
    const r = store[m.id] || {};
    const verdict = r.verdict === 'success' ? 'SUCCESS' : r.verdict === 'fail' ? 'FAIL' : '';
    return [m.n, m.id, m.difficulty, m.set, m.task, m.website, m.modelBaseline, m.modelCause, verdict, r.cause || '', r.note || ''].map(q).join(',');
  });
  const csv = '﻿' + cols.map(q).join(',') + '\n' + rows.join('\n');
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([csv], {type: 'text/csv;charset=utf-8;'}));
  a.download = 'trajectory_reviews.csv';
  a.click(); URL.revokeObjectURL(a.href);
});
''').replace('__META__', meta_json)

    page = f'''<!doctype html>
<html lang="en"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Held-out trajectories (n={n})</title>
<style>
  :root {{ --ink:#1a1c18; --mute:#6e746b; --line:#d8d6cc; --paper:#f4f2ea; --blue:#2f5bea;
          --green:#2e7d32; --red:#b84e2d; --bar:#ffffff; }}
  * {{ box-sizing:border-box; }}
  body {{ margin:0; background:var(--paper); color:var(--ink);
    font:15px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif; }}
  header.page {{ padding:20px 20px 14px; }}
  header.page h1 {{ margin:0 0 4px; font-size:22px; }}
  header.page p {{ margin:0; color:var(--mute); font-size:13px; }}
  .toolbar {{ position:sticky; top:0; z-index:10; display:flex; gap:10px; flex-wrap:wrap;
    align-items:center; padding:12px 20px; background:var(--bar); border-bottom:1px solid var(--line); }}
  .toolbar input, .toolbar select {{ padding:8px 10px; border:1px solid var(--line); border-radius:8px;
    background:#fff; color:var(--ink); font:13px/1.2 inherit; }}
  .toolbar input[type=search] {{ flex:1; min-width:180px; }}
  .toolbar label {{ font:11px monospace; color:var(--mute); display:flex; gap:6px; align-items:center; }}
  .toolbar .count {{ color:var(--mute); font:12px monospace; }}
  .toolbar #count {{ margin-left:auto; }}
  .toolbar #judged {{ color:var(--ink); font-weight:700; }}
  .progress {{ width:150px; height:9px; background:var(--line); border-radius:6px; overflow:hidden; }}
  .progress i {{ display:block; height:100%; width:0; background:var(--green); transition:width .25s ease; }}
  .toolbar button {{ padding:8px 11px; border:1px solid var(--line); border-radius:8px; background:#fff;
    color:var(--ink); font:12px monospace; cursor:pointer; }}
  .toolbar button:hover {{ background:#eef1ff; border-color:var(--blue); }}
  .wrap {{ max-width:1180px; margin:0 auto; padding:16px 20px 60px; }}
  .badge {{ display:inline-block; padding:2px 7px; border-radius:6px; font:11px/1.4 monospace;
    font-weight:700; color:#fff; }}
  .badge.pass {{ background:var(--green); }} .badge.fail {{ background:var(--red); }}
  .diff {{ display:inline-block; padding:2px 7px; border-radius:10px; font:10px/1.4 monospace;
    text-transform:uppercase; color:#fff; background:#5475ff; }}
  .diff.medium {{ background:#a47519; }} .diff.hard {{ background:#b84e2d; }} .diff.easy {{ background:#3f7f52; }}
  section.task {{ margin:0 0 22px; padding:14px; background:#fff; border:1px solid var(--line);
    border-left:4px solid var(--mute); border-radius:10px; }}
  section.task.pass {{ border-left-color:var(--green); }}
  section.task.fail {{ border-left-color:var(--red); }}
  section.task.hidden {{ display:none; }}
  section.task header {{ display:flex; gap:9px; align-items:center; flex-wrap:wrap; }}
  section.task h2 {{ margin:0; font-size:16px; flex:1; min-width:240px; }}
  .set {{ font:10px monospace; color:var(--mute); }}
  p.sub {{ margin:6px 0 10px; color:var(--mute); font:12px monospace; }}
  p.sub a {{ color:var(--blue); }}
  .strip {{ display:flex; gap:10px; overflow-x:auto; padding-bottom:8px; }}
  .strip figure {{ margin:0; flex:0 0 auto; width:340px; }}
  .strip img {{ display:block; width:340px; height:auto; border:1px solid var(--line);
    border-radius:6px; background:#111; cursor:zoom-in; }}
  .strip figcaption {{ margin-top:4px; color:var(--mute); font:11px monospace; }}
  .empty {{ color:var(--mute); font-style:italic; }}
  .reviewed {{ font:10px monospace; color:var(--green); }}
  .review {{ margin-top:12px; padding:12px; background:var(--paper); border:1px solid var(--line);
    border-radius:8px; }}
  .review .rrow {{ display:flex; gap:10px; align-items:center; flex-wrap:wrap; }}
  .rlabel {{ font:10px monospace; color:var(--mute); letter-spacing:.06em; }}
  .vbtn {{ padding:7px 14px; border:1px solid var(--line); border-radius:7px; background:#fff;
    color:var(--ink); font:12px monospace; font-weight:700; cursor:pointer; }}
  .vbtn.success.active {{ background:var(--green); border-color:var(--green); color:#fff; }}
  .vbtn.fail.active {{ background:var(--red); border-color:var(--red); color:#fff; }}
  .rcause {{ font:10px monospace; color:var(--mute); display:flex; gap:6px; align-items:center; }}
  .rcause select {{ padding:6px 8px; border:1px solid var(--line); border-radius:6px; background:#fff;
    color:var(--ink); font:12px monospace; }}
  .noteBox {{ display:block; width:100%; margin-top:9px; padding:8px 10px; border:1px solid var(--line);
    border-radius:7px; background:#fff; color:var(--ink); font:13px/1.45 inherit; resize:vertical; }}
  .no-results {{ padding:40px; text-align:center; color:var(--mute); }}
  #lb {{ position:fixed; inset:0; z-index:50; display:flex; align-items:center; justify-content:center;
    background:rgba(8,9,6,.9); padding:24px; }}
  #lb[hidden] {{ display:none; }}
  #lb img {{ max-width:calc(100% - 130px); max-height:100%; border-radius:8px;
    box-shadow:0 20px 60px rgba(0,0,0,.5); }}
  .lbnav {{ position:absolute; top:50%; transform:translateY(-50%); width:54px; height:78px; border:0;
    border-radius:10px; background:rgba(255,255,255,.14); color:#fff; font-size:38px; line-height:1;
    cursor:pointer; }}
  .lbnav:hover:not(:disabled) {{ background:rgba(255,255,255,.3); }}
  .lbnav:disabled {{ opacity:.3; cursor:default; }}
  #lbPrev {{ left:18px; }} #lbNext {{ right:18px; }}
  .lbclose {{ position:absolute; top:16px; right:18px; width:40px; height:40px; border:0; border-radius:8px;
    background:rgba(255,255,255,.14); color:#fff; font-size:22px; cursor:pointer; }}
  .lbclose:hover {{ background:rgba(255,255,255,.3); }}
  .lbpos {{ position:absolute; bottom:16px; left:50%; transform:translateX(-50%); color:#fff;
    font:12px monospace; opacity:.85; }}
  @media (prefers-color-scheme: dark) {{
    :root {{ --ink:#e9e7df; --mute:#9a9f95; --line:#33362f; --paper:#16180f; --bar:#1e2017; }}
    section.task {{ background:#1e2017; }}
    .toolbar input, .toolbar select, .toolbar button {{ background:#262b1d; color:var(--ink); }}
    .toolbar button:hover {{ background:#2c3420; }}
    .review {{ background:#15170e; }}
    .vbtn, .rcause select, .noteBox {{ background:#262b1d; color:var(--ink); }}
  }}
  #export {{ background:var(--blue); color:#fff; border-color:var(--blue); font-weight:700; }}
  #export:hover {{ filter:brightness(1.08); background:var(--blue); }}
</style></head>
<body>
<header class="page">
  <h1>Held-out OMW trajectories · {n} tasks</h1>
  <p>Baseline Browser-Use trajectories ({n_fail} failures). Self-contained — images embedded.
     Click any screenshot to open it full size.</p>
</header>
<div class="toolbar">
  <input id="q" type="search" placeholder="Search task text, id, or cause…" autocomplete="off">
  <label>Difficulty
    <select id="diff"><option value="">all</option><option>easy</option><option>medium</option><option>hard</option></select>
  </label>
  <label>Outcome
    <select id="state"><option value="">all</option><option value="pass">pass</option><option value="fail">fail</option></select>
  </label>
  <button id="reset" type="button">reset</button>
  <button id="export" type="button">⤓ Export to Excel (CSV)</button>
  <span class="count" id="count"></span>
  <span class="count" id="judged"></span>
  <div class="progress" title="verdicts given"><i id="progBar"></i></div>
</div>
<div class="wrap">
  {''.join(sections)}
  <div class="no-results" id="noResults" hidden>No tasks match these filters.</div>
</div>
<div id="lb" hidden>
  <button id="lbClose" class="lbclose" type="button" aria-label="Close">×</button>
  <button id="lbPrev" class="lbnav" type="button" aria-label="Previous">‹</button>
  <img id="lbImg" alt="Enlarged screenshot">
  <button id="lbNext" class="lbnav" type="button" aria-label="Next">›</button>
  <span id="lbPos" class="lbpos"></span>
</div>
<script>
  const lb = document.getElementById('lb'), lbImg = document.getElementById('lbImg'),
        lbPrev = document.getElementById('lbPrev'), lbNext = document.getElementById('lbNext'),
        lbPos = document.getElementById('lbPos');
  let lbShots = [], lbIdx = 0;
  function lbShow() {{
    lbImg.src = lbShots[lbIdx];
    lbPos.textContent = (lbIdx + 1) + ' / ' + lbShots.length;
    lbPrev.disabled = lbIdx === 0;
    lbNext.disabled = lbIdx === lbShots.length - 1;
  }}
  function lbMove(d) {{ const i = lbIdx + d; if (i < 0 || i >= lbShots.length) return; lbIdx = i; lbShow(); }}
  function lbClose() {{ lb.hidden = true; lbImg.removeAttribute('src'); lbShots = []; }}
  document.querySelector('.wrap').addEventListener('click', e => {{
    const shot = e.target.closest('.shot'); if (!shot) return;
    const imgs = Array.from(shot.closest('section.task').querySelectorAll('.shot'));
    lbShots = imgs.map(im => im.src); lbIdx = Math.max(0, imgs.indexOf(shot));
    lb.hidden = false; lbShow();
  }});
  lbPrev.addEventListener('click', e => {{ e.stopPropagation(); lbMove(-1); }});
  lbNext.addEventListener('click', e => {{ e.stopPropagation(); lbMove(1); }});
  lbImg.addEventListener('click', e => {{ e.stopPropagation(); lbMove(1); }});  // click image = next
  document.getElementById('lbClose').addEventListener('click', e => {{ e.stopPropagation(); lbClose(); }});
  lb.addEventListener('click', e => {{ if (e.target === lb) lbClose(); }});
  document.addEventListener('keydown', e => {{
    if (lb.hidden) return;
    if (e.key === 'Escape') lbClose();
    else if (e.key === 'ArrowLeft') lbMove(-1);
    else if (e.key === 'ArrowRight') lbMove(1);
  }});
</script>
<script>
  const q = document.getElementById('q'), diff = document.getElementById('diff'),
        state = document.getElementById('state'), count = document.getElementById('count'),
        noResults = document.getElementById('noResults'),
        tasks = Array.from(document.querySelectorAll('section.task'));
  function apply() {{
    const term = q.value.trim().toLowerCase(), d = diff.value, s = state.value;
    let shown = 0;
    for (const el of tasks) {{
      const ok = (!d || el.dataset.diff === d) && (!s || el.dataset.state === s)
        && (!term || el.dataset.search.includes(term));
      el.classList.toggle('hidden', !ok);
      if (ok) shown++;
    }}
    count.textContent = `showing ${{shown}} of ${{tasks.length}}`;
    noResults.hidden = shown !== 0;
  }}
  q.addEventListener('input', apply); diff.addEventListener('change', apply);
  state.addEventListener('change', apply);
  document.getElementById('reset').addEventListener('click', () => {{
    q.value = ''; diff.value = ''; state.value = ''; apply();
  }});
  apply();
</script>
<script>{review_js}</script>
</body></html>'''

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(page)
    size_mb = OUT.stat().st_size / 1048576
    print(f"wrote {OUT.relative_to(PROJECT_ROOT)}  ({n} tasks, {n_fail} failures, {size_mb:.0f} MB self-contained)")


if __name__ == "__main__":
    main()
