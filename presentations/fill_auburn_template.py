from pptx import Presentation
from pptx.oxml.ns import qn
from pptx.chart.data import CategoryChartData
from pptx.util import Inches, Pt
from pptx.dml.color import RGBColor

prs = Presentation("auburn.pptx")
slides = list(prs.slides)

def runs_fill(tf, items):
    tf.clear()
    for i, it in enumerate(items):
        text, opts = (it, {}) if isinstance(it, str) else it
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        r = p.add_run(); r.text = text
        if opts.get("bold"): r.font.bold = True

def by_name(slide):
    return {sh.name: sh for sh in slide.shapes}

ARROW = "→"

# 0 TITLE
n = by_name(slides[0])
runs_fill(n["Title 1"].text_frame, ["Self-Healing Web Agents"])
runs_fill(n["Subtitle 2"].text_frame, ["Automatic failure classification and cause-matched recovery for browser agents"])

# 1 MOTIVATION
n = by_name(slides[1])
runs_fill(n["Title"].text_frame, ["Motivation"])
runs_fill(n["Subtitle Column 1"].text_frame, ["The problem"])
runs_fill(n["Body Copy Paragraph Column 1"].text_frame, [
    "Web agents fail on roughly half of realistic tasks — site blocks, misread requirements, wrong clicks, running out of steps.",
    "In a deployed system, no human watches each run.",
    "Can the system diagnose WHY a run failed and recover automatically, with no human in the loop?"])
runs_fill(n["Subtitle Column 2"].text_frame, ["By the numbers"])
runs_fill(n["Body Copy Paragraph Column 2"].text_frame, [
    "42% — baseline task success.",
    "58% — fail: the target for automatic recovery.",
    "Built on Browser-Use and WebJudge, evaluated on Online-Mind2Web."])

# 2 PIPELINE (6 events: 5 steps + result)
n = by_name(slides[2])
runs_fill(n["Title"].text_frame, ["Approach: a self-healing pipeline"])
events = [("Step 1","Baseline","Browser-Use agent runs the task (15 steps)"),
          ("Step 2","Judge","WebJudge scores pass / fail"),
          ("Step 3","Classify","On fail, a 5-class model predicts the cause"),
          ("Step 4","Recover","Apply the bounded method matched to that cause"),
          ("Step 5","Re-judge","Score the recovery attempt"),
          ("Result", f"42% {ARROW} 72%","Automatic recovery nearly doubles success")]
for i,(d,t,det) in enumerate(events, 1):
    runs_fill(n[f"Date of Event Text {i}"].text_frame, [d])
    runs_fill(n[f"Title of Event Text {i}"].text_frame, [t])
    runs_fill(n[f"Details of Event Text {i}"].text_frame, [det])

# 3 STUDY 1 chart
n = by_name(slides[3])
runs_fill(n["Title"].text_frame, ["Study 1 — 91-task cohort: oracle recovery by cause (34% overall)"])
chart = next(sh.chart for sh in slides[3].shapes if sh.has_chart)
cd = CategoryChartData(); cd.categories = ["Environment","Grounding","Reasoning","Insufficient Budget"]
cd.add_series("Recovered (%)", (50,38,33,20)); chart.replace_data(cd)
if chart.has_title: chart.chart_title.text_frame.text = "Recovery rate by failure cause"
# Study 1 finding: shrink chart, add a note band on the Reasoning/budget overlap.
next(sh for sh in slides[3].shapes if sh.has_chart).height = Inches(4.25)
_note = slides[3].shapes.add_textbox(Inches(0.92), Inches(6.35), Inches(11.5), Inches(0.95))
_note.text_frame.word_wrap = True
_r = _note.text_frame.paragraphs[0].add_run()
_r.text = ("Finding: several “Reasoning” failures were actually budget-limited — the "
           "agent's plan was fine but it ran out of its 15-step budget — which is why we split "
           "out Insufficient Budget as its own cause, recovered by raising the budget to 30 steps.")
_r.font.size = Pt(13); _r.font.italic = True; _r.font.color.rgb = RGBColor(0x0C,0x23,0x40)

# 4 POLICY table (trim 12x8 -> 6x3, widen columns)
n = by_name(slides[4])
runs_fill(n["Title"].text_frame, ["The recovery policy — one method per cause"])
tblshape = next(sh for sh in slides[4].shapes if sh.has_table); t = tblshape.table._tbl
NROWS, NCOLS = 6, 3
for gc in t.find(qn('a:tblGrid')).findall(qn('a:gridCol'))[NCOLS:]: gc.getparent().remove(gc)
for tr in t.findall(qn('a:tr')):
    for tc in tr.findall(qn('a:tc'))[NCOLS:]: tr.remove(tc)
for tr in t.findall(qn('a:tr'))[NROWS:]: t.remove(tr)
tbl = tblshape.table
for i,w in enumerate((Inches(2.7), Inches(7.0), Inches(1.6))): tbl.columns[i].width = w
rows = [["Cause","Recovery method","Budget"],
        ["Environment","Reload once; never bypass a block","15"],
        ["Reasoning","Requirement checklist; require visible evidence","15"],
        ["Grounding","Verify page-state; retarget by role / name / label","15"],
        ["Insufficient Budget","Rerun with the step ceiling raised to 30","30"],
        ["Task / Judge","Hand off to a human (no automatic rerun)","—"]]
for r in range(NROWS):
    for c in range(NCOLS):
        runs_fill(tbl.cell(r,c).text_frame, [(rows[r][c], {"bold": r==0})])

# 5 CONDITIONS (keep layout circle images)
n = by_name(slides[5])
runs_fill(n["Title"].text_frame, ["Study 2 — 50 held-out tasks, three conditions"])
conds = [("Subtitle Column 1","Body Copy Paragraph Column 1","Baseline","One agent run. No recovery."),
         ("Subtitle Column 2","Body Copy Paragraph Column 2","Random retry","Rerun once with no diagnosis — controls for the 'second attempt'."),
         ("Subtitle 3","Body Copy Paragraph Column 3","Our Method","Classify the failure, then apply the matched bounded recovery.")]
for sub,body,title,desc in conds:
    runs_fill(n[sub].text_frame, [title]); runs_fill(n[body].text_frame, [desc])

# 6 RESULTS chart
n = by_name(slides[6])
runs_fill(n["Title 1"].text_frame, [f"Result: automatic recovery nearly doubles success (42% {ARROW} 72%)"])
chart = next(sh.chart for sh in slides[6].shapes if sh.has_chart)
cd = CategoryChartData(); cd.categories = ["Baseline","Random retry","Our Method"]
cd.add_series("Success rate (%)", (42,56,72)); chart.replace_data(cd)
if chart.has_title: chart.chart_title.text_frame.text = "Task success rate (n = 50)"

# 7 CONCLUSIONS
n = by_name(slides[7])
runs_fill(n["Title"].text_frame, ["Conclusions"])
runs_fill(n["Content Placeholder"].text_frame, [
    f"Automatic self-healing nearly doubles held-out success: 42% {ARROW} 72% (a 30-point gain), and it replicates on fresh tasks.",
    "Guided recovery beats blind retry by 16 points — value beyond a second attempt.",
    f"The cause {ARROW} method policy from Study 1 transfers to unseen tasks.",
    "It works without human labels (tolerates a ~36% classifier) — diagnosis is the main remaining lever."])

# 8 NEXT STEPS (short accolades)
n = by_name(slides[8])
runs_fill(n["Title"].text_frame, ["Next steps"])
runs_fill(n["Accolade Text 1"].text_frame, ["Add the oracle condition"])
runs_fill(n["Accolade Text 2"].text_frame, ["Improve diagnosis and routing"])
runs_fill(n["Accolade 3"].text_frame, [f"Ladder: 42 {ARROW} 56 {ARROW} 72 {ARROW} ?"])

prs.save("auburn_filled.pptx")
print("saved")
