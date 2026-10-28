#!/usr/bin/env python3
"""Build a browsable HTML gallery of the held-out task trajectories.

Emits trajectories/index.html: one collapsible section per task showing the full
baseline step screenshots at native resolution (1280x720), with the task, its
baseline outcome, predicted cause, and recovery result. Images are referenced by
relative path from the committed screenshots, so the page works opened locally or
served by GitHub Pages.

    .venv/bin/python scripts/build_trajectory_gallery.py --set 50

Run after the pipeline experiment(s). The referenced PNGs must be committed
(results/ is otherwise gitignored, so force-add the baseline trajectories).
"""
from __future__ import annotations

import argparse
import html
import json
from pathlib import Path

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


def main() -> None:
    parser = argparse.ArgumentParser(description="Build the trajectory HTML gallery")
    parser.add_argument("--set", dest="which", choices=["30", "50"], default="50")
    args = parser.parse_args()
    records = _records(args.which)
    if not records:
        raise SystemExit("No records - run the pipeline experiment first.")

    esc = html.escape
    n = len(records)
    n_fail = sum(1 for r in records if not r.get("baseline_pass"))
    toc, sections = [], []

    for i, r in enumerate(records, 1):
        group = r.get("_group", "experiment_30")
        task_id = r.get("task_id", "")
        shots = sorted((RESULTS / group / task_id / "baseline" / "trajectory").glob("*.png"))
        passed = bool(r.get("baseline_pass"))
        anchor = f"t{i}"
        state = "pass" if passed else "fail"
        badge = "PASS" if passed else "FAIL"
        cause = r.get("predicted_cause")
        if passed:
            tail = "baseline passed"
        elif r.get("needs_human"):
            tail = f"{cause} → human handoff"
        else:
            recovered = r.get("recovered") is True
            tail = f"{cause} → {'RECOVERED' if recovered else 'not recovered'}"
        set_tag = "first 30" if group == "experiment_30" else "extra 20"

        toc.append(
            f'<li class="{state}"><a href="#{anchor}"><span class="badge {state}">{badge}</span>'
            f'<span class="diff {esc(r.get("difficulty",""))}">{esc(r.get("difficulty",""))}</span>'
            f'<span class="t">#{i} {esc(r.get("task",""))}</span>'
            f'<span class="meta">{esc(tail)}</span></a></li>')

        figs = "".join(
            f'<figure><a href="{rel}" target="_blank" rel="noreferrer">'
            f'<img loading="lazy" src="{rel}" width="1280" height="720" '
            f'alt="Step {s} of task {i}"></a><figcaption>Step {s}</figcaption></figure>'
            for s, path in enumerate(shots, 1)
            if (rel := esc(f"../{path.relative_to(PROJECT_ROOT).as_posix()}")))
        if not shots:
            figs = '<p class="empty">No screenshots recorded.</p>'

        sections.append(f'''
    <section class="task {state}" id="{anchor}">
      <header>
        <span class="badge {state}">{badge}</span>
        <span class="diff {esc(r.get("difficulty",""))}">{esc(r.get("difficulty",""))}</span>
        <span class="set">{esc(set_tag)}</span>
        <h2>#{i} {esc(r.get("task",""))}</h2>
        <a class="back" href="#top">↑ top</a>
      </header>
      <p class="sub"><a href="{esc(r.get("website",""))}" target="_blank" rel="noreferrer">{esc(r.get("website",""))}</a>
         · {esc(task_id)} · {len(shots)} steps · {esc(tail)}</p>
      <div class="strip">{figs}</div>
    </section>''')

    page = f'''<!doctype html>
<html lang="en"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Held-out trajectories (n={n})</title>
<style>
  :root {{ --ink:#1a1c18; --mute:#6e746b; --line:#d8d6cc; --paper:#f4f2ea; --blue:#2f5bea;
          --green:#2e7d32; --red:#b84e2d; }}
  * {{ box-sizing:border-box; }}
  body {{ margin:0; background:var(--paper); color:var(--ink);
    font:15px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif; }}
  header.page {{ padding:22px 20px; border-bottom:1px solid var(--line); background:#fff; }}
  header.page h1 {{ margin:0 0 4px; font-size:22px; }}
  header.page p {{ margin:0; color:var(--mute); font-size:13px; }}
  .wrap {{ max-width:1180px; margin:0 auto; padding:16px 20px 60px; }}
  .badge {{ display:inline-block; padding:2px 7px; border-radius:6px; font:11px/1.4 monospace;
    font-weight:700; color:#fff; }}
  .badge.pass {{ background:var(--green); }} .badge.fail {{ background:var(--red); }}
  .diff {{ display:inline-block; padding:2px 7px; border-radius:10px; font:10px/1.4 monospace;
    text-transform:uppercase; color:#fff; background:#5475ff; }}
  .diff.medium {{ background:#a47519; }} .diff.hard {{ background:#b84e2d; }} .diff.easy {{ background:#3f7f52; }}
  ol.toc {{ list-style:none; margin:0 0 30px; padding:0; border:1px solid var(--line);
    border-radius:10px; overflow:hidden; background:#fff; }}
  ol.toc li a {{ display:flex; gap:10px; align-items:center; padding:7px 12px; text-decoration:none;
    color:var(--ink); border-bottom:1px solid var(--line); }}
  ol.toc li:last-child a {{ border-bottom:0; }}
  ol.toc li a:hover {{ background:#eef1ff; }}
  ol.toc .t {{ flex:1; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }}
  ol.toc .meta {{ color:var(--mute); font:11px monospace; white-space:nowrap; }}
  section.task {{ margin:0 0 26px; padding:14px; background:#fff; border:1px solid var(--line);
    border-left:4px solid var(--mute); border-radius:10px; scroll-margin-top:12px; }}
  section.task.pass {{ border-left-color:var(--green); }}
  section.task.fail {{ border-left-color:var(--red); }}
  section.task header {{ display:flex; gap:9px; align-items:center; flex-wrap:wrap; }}
  section.task h2 {{ margin:0; font-size:16px; flex:1; min-width:240px; }}
  .set {{ font:10px monospace; color:var(--mute); }}
  .back {{ font:11px monospace; color:var(--blue); text-decoration:none; }}
  p.sub {{ margin:6px 0 10px; color:var(--mute); font:12px monospace; }}
  p.sub a {{ color:var(--blue); }}
  .strip {{ display:flex; gap:10px; overflow-x:auto; padding-bottom:8px; }}
  .strip figure {{ margin:0; flex:0 0 auto; width:360px; }}
  .strip img {{ display:block; width:360px; height:auto; border:1px solid var(--line);
    border-radius:6px; background:#111; }}
  .strip figcaption {{ margin-top:4px; color:var(--mute); font:11px monospace; }}
  .empty {{ color:var(--mute); font-style:italic; }}
  @media (prefers-color-scheme: dark) {{
    :root {{ --ink:#e9e7df; --mute:#9a9f95; --line:#33362f; --paper:#16180f; }}
    header.page, ol.toc, section.task {{ background:#1e2017; }}
    ol.toc li a:hover {{ background:#232a1a; }}
  }}
</style></head>
<body><a id="top"></a>
<header class="page">
  <h1>Held-out OMW trajectories · {n} tasks</h1>
  <p>Baseline Browser-Use trajectories (1280×720, native). {n_fail} baseline failures ·
     click any screenshot to open full size. Generated by scripts/build_trajectory_gallery.py.</p>
</header>
<div class="wrap">
  <ol class="toc">{''.join(toc)}</ol>
  {''.join(sections)}
</div></body></html>'''

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(page)
    print(f"wrote {OUT.relative_to(PROJECT_ROOT)}  ({n} tasks, {n_fail} failures)")


if __name__ == "__main__":
    main()
