const pptxgen = require("pptxgenjs");
const pres = new pptxgen();
pres.layout = "LAYOUT_WIDE"; // 13.33 x 7.5
pres.theme = { headFontFace: "Cambria", bodyFontFace: "Calibri" };

// ---- Auburn palette ----
const NAVY = "0C2340", ORANGE = "E87722", GRAY = "5B6770", MUTE = "8A94A0";
const LIGHT = "EEF1F5", INK = "1A1C20", WHITE = "FFFFFF", GREEN = "2E7D32";
const HEAD = "Cambria", BODY = "Calibri";
const W = 13.33;

function monogram(objects, x, y, d, big) {
  objects.push({ rect: { x, y, w: d, h: d, fill: { color: ORANGE }, rectRadius: d / 2, shape: pres.ShapeType.roundRect } });
  objects.push({ text: { text: "AU", options: { x, y, w: d, h: d, align: "center", valign: "middle", fontFace: HEAD, bold: true, color: WHITE, fontSize: big ? 18 : 12, margin: 0 } } });
}

// ---- Layouts ----
const contentObjects = [];
monogram(contentObjects, 12.5, 0.4, 0.5, false);
contentObjects.push({ placeholder: { options: { name: "title", type: "title", x: 0.6, y: 0.4, w: 11.6, h: 0.95, fontFace: HEAD, fontSize: 29, bold: true, color: NAVY, align: "left", valign: "middle" }, text: "" } });
contentObjects.push({ text: { text: "Self-Healing Web Agents  ·  Auburn University", options: { x: 0.6, y: 7.05, w: 9, h: 0.3, fontFace: BODY, fontSize: 9, color: MUTE, align: "left", margin: 0 } } });
pres.defineSlideMaster({ title: "CONTENT", background: { color: WHITE }, objects: contentObjects,
  slideNumber: { x: 12.7, y: 7.05, w: 0.5, h: 0.3, fontFace: BODY, fontSize: 9, color: MUTE, align: "right" } });

const titleObjects = [];
monogram(titleObjects, 0.6, 0.6, 0.85, true);
pres.defineSlideMaster({ title: "TITLE_DARK", background: { color: NAVY }, objects: titleObjects });
pres.defineSlideMaster({ title: "CLOSING_DARK", background: { color: NAVY }, objects: [] });

// ---- helpers ----
function card(slide, x, y, w, h, fill, objectName) {
  slide.addShape(pres.ShapeType.roundRect, { x, y, w, h, rectRadius: 0.08, fill: { color: fill },
    line: { color: "E2E6EC", width: 1 }, shadow: { type: "outer", color: "C8CDD4", blur: 6, offset: 2, angle: 90, opacity: 0.45 }, objectName });
}
function tx(slide, text, opts) { slide.addText(text, Object.assign({ isTextBox: true, fontFace: BODY, color: INK, margin: 0 }, opts)); }

// ================= Slide 1 — Title =================
let s = pres.addSlide({ masterName: "TITLE_DARK" });
tx(s, "STUDY — SELF-HEALING BROWSER AGENTS", { x: 0.65, y: 2.05, w: 11, h: 0.4, fontFace: BODY, fontSize: 13, bold: true, color: ORANGE, charSpacing: 2 });
tx(s, "Self-Healing Web Agents", { x: 0.6, y: 2.45, w: 12, h: 1.2, fontFace: HEAD, fontSize: 48, bold: true, color: WHITE });
tx(s, "Automatic failure classification and cause-matched recovery for browser agents", { x: 0.62, y: 3.75, w: 11.2, h: 0.8, fontFace: BODY, fontSize: 20, color: "C7D0DB" });
tx(s, "Online-Mind2Web benchmark  ·  Browser-Use + WebJudge", { x: 0.62, y: 6.5, w: 11, h: 0.4, fontFace: BODY, fontSize: 13, color: MUTE });

// ================= Slide 2 — Motivation =================
s = pres.addSlide({ masterName: "CONTENT" });
s.addText("Motivation", { placeholder: "title" });
tx(s, [
  { text: "Web agents fail on roughly half of realistic tasks", options: { bold: true, color: NAVY, fontSize: 17, breakLine: true, paraSpaceAfter: 8 } },
  { text: "They hit site blocks, mis-read a requirement, click the wrong element, or run out of steps.", options: { fontSize: 15, color: GRAY, breakLine: true, paraSpaceAfter: 14 } },
  { text: "In a deployed system, no human watches each run.", options: { fontSize: 15, color: INK, breakLine: true, paraSpaceAfter: 8 } },
], { x: 0.6, y: 1.7, w: 6.5, h: 2.6, valign: "top" });
tx(s, "When an agent fails, can the system diagnose WHY and recover automatically — with no human in the loop?", { x: 0.6, y: 4.5, w: 6.6, h: 1.6, fontFace: HEAD, italic: true, fontSize: 19, color: NAVY });
// right: stat callouts
card(s, 7.7, 1.7, 5.0, 2.0, LIGHT, "stat1");
tx(s, "42%", { x: 7.7, y: 1.85, w: 5.0, h: 1.0, align: "center", fontFace: HEAD, bold: true, fontSize: 54, color: NAVY });
tx(s, "baseline task success", { x: 7.7, y: 2.95, w: 5.0, h: 0.5, align: "center", fontSize: 14, color: GRAY });
card(s, 7.7, 3.95, 5.0, 2.0, NAVY, "stat2");
tx(s, "58%", { x: 7.7, y: 4.1, w: 5.0, h: 1.0, align: "center", fontFace: HEAD, bold: true, fontSize: 54, color: ORANGE });
tx(s, "fail — the target for automatic recovery", { x: 7.7, y: 5.2, w: 5.0, h: 0.5, align: "center", fontSize: 14, color: "C7D0DB" });

// ================= Slide 3 — Approach (pipeline) =================
s = pres.addSlide({ masterName: "CONTENT" });
s.addText("Approach: a self-healing pipeline", { placeholder: "title" });
const steps = [
  ["1", "Baseline", "Browser-Use agent runs the task (15 steps)"],
  ["2", "Judge", "WebJudge scores pass / fail"],
  ["3", "Classify", "On fail, a 5-class model predicts the cause"],
  ["4", "Recover", "Apply the bounded method matched to that cause"],
  ["5", "Re-judge", "Score the recovery attempt"],
];
const cw = 2.3, gap = 0.2, startX = 0.6, cy = 2.5, ch = 2.4;
steps.forEach((st, i) => {
  const x = startX + i * (cw + gap);
  card(s, x, cy, cw, ch, i === 2 || i === 3 ? NAVY : LIGHT, "step" + i);
  const dark = i === 2 || i === 3;
  s.addShape(pres.ShapeType.roundRect, { x: x + cw / 2 - 0.3, y: cy + 0.25, w: 0.6, h: 0.6, rectRadius: 0.3, fill: { color: ORANGE } });
  tx(s, st[0], { x: x + cw / 2 - 0.3, y: cy + 0.25, w: 0.6, h: 0.6, align: "center", valign: "middle", fontFace: HEAD, bold: true, color: WHITE, fontSize: 20 });
  tx(s, st[1], { x: x + 0.1, y: cy + 1.0, w: cw - 0.2, h: 0.4, align: "center", fontFace: HEAD, bold: true, fontSize: 16, color: dark ? WHITE : NAVY });
  tx(s, st[2], { x: x + 0.12, y: cy + 1.42, w: cw - 0.24, h: 0.9, align: "center", fontSize: 12, color: dark ? "C7D0DB" : GRAY });
  if (i < steps.length - 1) s.addShape(pres.ShapeType.rightArrow, { x: x + cw + 0.0, y: cy + ch / 2 - 0.08, w: gap, h: 0.16, fill: { color: ORANGE } });
});
tx(s, "The human label used in Study 1 is replaced by an automatic classifier — the only change needed to deploy.", { x: 0.6, y: 5.4, w: 12.1, h: 0.5, fontSize: 13, italic: true, color: GRAY });

// ================= Slide 4 — Study 1 =================
s = pres.addSlide({ masterName: "CONTENT" });
s.addText("Study 1 — 91-task cohort: does cause-matched recovery help?", { placeholder: "title" });
tx(s, [
  { text: "Baseline passed ~55% and failed 41 tasks.", options: { fontSize: 15, color: INK, breakLine: true, paraSpaceAfter: 10 } },
  { text: "Each failure was hand-labeled into five causes.", options: { fontSize: 15, color: INK, breakLine: true, paraSpaceAfter: 10 } },
  { text: "Oracle recovery = one bounded retry with the method matched to the correct label.", options: { fontSize: 15, color: INK, breakLine: true, paraSpaceAfter: 10 } },
], { x: 0.6, y: 1.75, w: 5.1, h: 2.4, valign: "top" });
card(s, 0.6, 4.35, 5.1, 1.5, LIGHT, "s1stat");
tx(s, "34%", { x: 0.7, y: 4.5, w: 1.9, h: 1.2, align: "center", valign: "middle", fontFace: HEAD, bold: true, fontSize: 46, color: ORANGE });
tx(s, "of failures recovered with a correct label (12 / 35) — enough signal to build the pipeline", { x: 2.6, y: 4.5, w: 3.0, h: 1.2, valign: "middle", fontSize: 13, color: GRAY });
// right: horizontal bar chart recovery by cause
s.addChart(pres.ChartType.bar, [{ name: "Recovered", labels: ["Environment", "Grounding", "Reasoning", "Insufficient Budget"], values: [50, 38, 33, 20] }], {
  x: 6.2, y: 1.75, w: 6.5, h: 4.1, barDir: "bar", chartColors: [NAVY], showValue: true, dataLabelPosition: "outEnd",
  dataLabelFormatCode: '0"%"', dataLabelColor: NAVY, dataLabelFontFace: BODY, dataLabelFontSize: 12,
  catAxisLabelColor: INK, catAxisLabelFontFace: BODY, catAxisLabelFontSize: 12, valAxisHidden: true, valAxisMaxVal: 60,
  catGridLine: { style: "none" }, valGridLine: { style: "none" }, showLegend: false, showTitle: true, title: "Oracle recovery by cause", titleColor: GRAY, titleFontFace: HEAD, titleFontSize: 13, barGapWidthPct: 55 });

// ================= Slide 5 — Recovery policy =================
s = pres.addSlide({ masterName: "CONTENT" });
s.addText("The recovery policy — one method per cause", { placeholder: "title" });
const policy = [
  ["Environment", "Reload once; if a block (CAPTCHA / 403 / login) persists, stop — never bypass it."],
  ["Reasoning", "Turn every task requirement into a checklist; finish only with visible evidence."],
  ["Grounding", "Verify page-state after each action; retarget by role / name / label, not a stale index."],
  ["Insufficient Budget", "Rerun with the step ceiling raised from 15 to 30."],
  ["Task / Judge", "Hand off to a human — not an automatic rerun."],
];
let ry = 1.7;
policy.forEach((row, i) => {
  const rh = 0.92;
  card(s, 0.6, ry, 12.1, rh, i === 4 ? LIGHT : WHITE, "pol" + i);
  s.addShape(pres.ShapeType.roundRect, { x: 0.85, y: ry + 0.21, w: 0.5, h: 0.5, rectRadius: 0.25, fill: { color: i === 4 ? GRAY : ORANGE } });
  tx(s, String(i + 1), { x: 0.85, y: ry + 0.21, w: 0.5, h: 0.5, align: "center", valign: "middle", fontFace: HEAD, bold: true, color: WHITE, fontSize: 18 });
  tx(s, row[0], { x: 1.6, y: ry + 0.12, w: 3.1, h: rh - 0.24, valign: "middle", fontFace: HEAD, bold: true, fontSize: 16, color: NAVY });
  tx(s, row[1], { x: 4.8, y: ry + 0.12, w: 7.7, h: rh - 0.24, valign: "middle", fontSize: 13.5, color: GRAY });
  ry += rh + 0.1;
});

// ================= Slide 6 — Study 2 setup =================
s = pres.addSlide({ masterName: "CONTENT" });
s.addText("Study 2 — 50 held-out tasks, three conditions", { placeholder: "title" });
tx(s, "Fresh OMW tasks (30 + 20 more), none used in the 91 cohort · temperature 0.0 · seed 0", { x: 0.6, y: 1.55, w: 12, h: 0.4, fontSize: 14, italic: true, color: GRAY });
const conds = [
  ["Baseline", "One agent run. No recovery.", LIGHT, NAVY],
  ["Random retry", "On a failure, rerun once with no diagnosis or guidance — controls for the 'second attempt'.", LIGHT, NAVY],
  ["Our Method", "Classify the failure, then apply the matched bounded recovery.", NAVY, ORANGE],
];
const ccw = 3.95, cstart = 0.6, ccy = 2.3, cch = 3.1;
conds.forEach((c, i) => {
  const x = cstart + i * (ccw + 0.25);
  const dark = i === 2;
  card(s, x, ccy, ccw, cch, c[2], "cond" + i);
  tx(s, "CONDITION " + (i + 1), { x: x + 0.3, y: ccy + 0.3, w: ccw - 0.6, h: 0.3, fontSize: 11, bold: true, color: dark ? ORANGE : MUTE, charSpacing: 2 });
  tx(s, c[0], { x: x + 0.3, y: ccy + 0.7, w: ccw - 0.6, h: 0.6, fontFace: HEAD, bold: true, fontSize: 22, color: dark ? WHITE : NAVY });
  tx(s, c[1], { x: x + 0.3, y: ccy + 1.5, w: ccw - 0.6, h: 1.4, fontSize: 14, color: dark ? "C7D0DB" : GRAY });
});
tx(s, "All three run on the identical 50 tasks, so the conditions are directly comparable.", { x: 0.6, y: 5.75, w: 12, h: 0.4, fontSize: 13, italic: true, color: GRAY });

// ================= Slide 7 — Results =================
s = pres.addSlide({ masterName: "CONTENT" });
s.addText("Result: automatic recovery nearly doubles success", { placeholder: "title" });
s.addChart(pres.ChartType.bar, [{ name: "Success rate", labels: ["Baseline", "Random retry", "Our Method"], values: [42, 56, 72] }], {
  x: 0.6, y: 1.7, w: 7.4, h: 4.6, barDir: "col", chartColors: [NAVY, "9AA6B2", ORANGE], showValue: true,
  dataLabelPosition: "outEnd", dataLabelFormatCode: '0"%"', dataLabelColor: INK, dataLabelFontFace: BODY, dataLabelFontSize: 16, dataLabelFontBold: true,
  catAxisLabelColor: INK, catAxisLabelFontFace: BODY, catAxisLabelFontSize: 14, valAxisHidden: true, valAxisMaxVal: 80,
  catGridLine: { style: "none" }, valGridLine: { style: "none" }, showLegend: false, showTitle: false, barGapWidthPct: 60 });
card(s, 8.3, 1.9, 4.4, 1.7, NAVY, "lift");
tx(s, "+30 pts", { x: 8.3, y: 2.05, w: 4.4, h: 0.9, align: "center", fontFace: HEAD, bold: true, fontSize: 40, color: ORANGE });
tx(s, "42% → 72% end-to-end", { x: 8.3, y: 2.95, w: 4.4, h: 0.5, align: "center", fontSize: 14, color: "C7D0DB" });
tx(s, [
  { text: "Lift decomposition", options: { bold: true, color: NAVY, fontSize: 15, breakLine: true, paraSpaceAfter: 8 } },
  { text: "+14 pts  retrying alone (transient failures clear)", options: { fontSize: 14, color: GRAY, bullet: { code: "2022" }, breakLine: true, paraSpaceAfter: 6 } },
  { text: "+16 pts  guided recovery on top of retry", options: { fontSize: 14, color: INK, bullet: { code: "2022" }, breakLine: true, paraSpaceAfter: 6 } },
  { text: "15 vs 7 failures recovered, head-to-head", options: { fontSize: 14, color: GRAY, bullet: { code: "2022" } } },
], { x: 8.4, y: 3.95, w: 4.3, h: 2.3, valign: "top" });

// ================= Slide 8 — Where the lift lands =================
s = pres.addSlide({ masterName: "CONTENT" });
s.addText("Where the lift lands", { placeholder: "title" });
// by difficulty table
tx(s, "By difficulty (baseline → Our Method passed)", { x: 0.6, y: 1.65, w: 6, h: 0.35, fontFace: HEAD, bold: true, fontSize: 15, color: NAVY });
const diffRows = [["", "n", "Base", "Ours"], ["Easy", "14", "9", "11"], ["Medium", "24", "9", "19"], ["Hard", "12", "3", "6"]];
s.addTable(diffRows.map((r, ri) => r.map((cElem, ci) => ({
  text: cElem,
  options: { fontFace: BODY, fontSize: 14, align: ci === 0 ? "left" : "center", color: ri === 0 ? WHITE : (ri === 2 ? NAVY : INK),
    bold: ri === 0 || ci === 3, fill: { color: ri === 0 ? NAVY : (ri === 2 ? "FDEBDD" : WHITE) }, valign: "middle" } }))),
  { x: 0.6, y: 2.1, w: 5.6, colW: [2.0, 1.0, 1.3, 1.3], rowH: 0.5, border: { type: "solid", color: "E2E6EC", pt: 1 } });
tx(s, "Gain concentrates in medium tasks (9 → 19).", { x: 0.6, y: 4.35, w: 5.6, h: 0.4, fontSize: 12.5, italic: true, color: GRAY });
// by cause
tx(s, "Recovery by predicted cause (Our Method)", { x: 6.7, y: 1.65, w: 6, h: 0.35, fontFace: HEAD, bold: true, fontSize: 15, color: NAVY });
const causeRows = [["Environment", "9 / 17"], ["Grounding", "3 / 5"], ["Insufficient Budget", "2 / 3"], ["Reasoning", "1 / 4"]];
let yy = 2.15;
causeRows.forEach((r, i) => {
  card(s, 6.7, yy, 6.0, 0.5, i % 2 ? WHITE : LIGHT, "cz" + i);
  tx(s, r[0], { x: 6.9, y: yy, w: 4.3, h: 0.5, valign: "middle", fontSize: 13.5, color: INK });
  tx(s, r[1], { x: 11.2, y: yy, w: 1.3, h: 0.5, valign: "middle", align: "right", fontFace: HEAD, bold: true, fontSize: 14, color: NAVY });
  yy += 0.56;
});
// bottom note band
card(s, 0.6, 5.2, 12.1, 1.3, NAVY, "note");
tx(s, [
  { text: "Robust & replicable.  ", options: { bold: true, color: ORANGE, fontSize: 15 } },
  { text: "The classifier agrees with human labels only ~36% of the time, yet the lift holds — a mis-routed method is still a guided rerun. The effect reproduced on the fresh 20 tasks alone (45% → 75%, the same +30).", options: { color: WHITE, fontSize: 14.5 } },
], { x: 0.95, y: 5.35, w: 11.4, h: 1.0, valign: "middle" });

// ================= Slide 9 — Conclusions =================
s = pres.addSlide({ masterName: "CLOSING_DARK" });
monogram([], 0, 0, 0, false); // noop keep
tx(s, "Conclusions", { x: 0.6, y: 0.7, w: 11, h: 0.9, fontFace: HEAD, bold: true, fontSize: 34, color: WHITE });
const concl = [
  ["Nearly doubles held-out success", "42% → 72% (+30 pts), and it replicates on unseen tasks."],
  ["Guidance beats blind retry by +16 pts", "Classification + matched methods add value beyond a second attempt."],
  ["The cause → method policy transfers", "Methods tuned on the labeled cohort hold up on fresh tasks."],
  ["Works without human labels", "The method tolerates a ~36% classifier — diagnosis is the main remaining lever."],
];
let cyy = 1.9;
concl.forEach((c, i) => {
  s.addShape(pres.ShapeType.roundRect, { x: 0.7, y: cyy + 0.05, w: 0.14, h: 1.0, rectRadius: 0.07, fill: { color: ORANGE } });
  tx(s, c[0], { x: 1.05, y: cyy, w: 11.4, h: 0.5, fontFace: HEAD, bold: true, fontSize: 19, color: WHITE });
  tx(s, c[1], { x: 1.05, y: cyy + 0.5, w: 11.4, h: 0.5, fontSize: 14.5, color: "C7D0DB" });
  cyy += 1.2;
});

// ================= Slide 10 — Next steps =================
s = pres.addSlide({ masterName: "CONTENT" });
s.addText("Next steps", { placeholder: "title" });
tx(s, [
  { text: "Add the human-label (oracle) condition", options: { bold: true, color: NAVY, fontSize: 16, bullet: { code: "2022" }, breakLine: true, paraSpaceAfter: 4 } },
  { text: "Recovery with human labels on the same 50 tasks → measures exactly what the classifier costs. Labeling tooling is ready.", options: { fontSize: 14, color: GRAY, indentLevel: 1, breakLine: true, paraSpaceAfter: 12 } },
  { text: "Improve diagnosis — the real lever", options: { bold: true, color: NAVY, fontSize: 16, bullet: { code: "2022" }, breakLine: true, paraSpaceAfter: 4 } },
  { text: "A stronger router / classifier, since the methods already work when correctly routed.", options: { fontSize: 14, color: GRAY, indentLevel: 1, breakLine: true } },
], { x: 0.6, y: 1.7, w: 6.4, h: 3.2, valign: "top" });
// ladder table on right
tx(s, "The condition ladder", { x: 7.3, y: 1.7, w: 5.4, h: 0.35, fontFace: HEAD, bold: true, fontSize: 15, color: NAVY });
const ladder = [["Baseline", "42%"], ["Random retry", "56%"], ["Our Method (auto)", "72%"], ["Our Method + human labels", "to add"]];
let ly = 2.2;
ladder.forEach((r, i) => {
  const last = i === 3;
  card(s, 7.3, ly, 5.4, 0.72, last ? "FDEBDD" : LIGHT, "ld" + i);
  tx(s, r[0], { x: 7.55, y: ly, w: 3.6, h: 0.72, valign: "middle", fontSize: 14, color: INK, bold: last });
  tx(s, r[1], { x: 11.0, y: ly, w: 1.5, h: 0.72, valign: "middle", align: "right", fontFace: HEAD, bold: true, fontSize: 17, color: last ? ORANGE : NAVY });
  ly += 0.82;
});

pres.writeFile({ fileName: "auburn_self_healing.pptx" }).then(f => console.log("wrote", f));
