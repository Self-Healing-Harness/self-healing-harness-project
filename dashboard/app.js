const $ = (selector) => document.querySelector(selector);
const escapeHtml = (value = '') => String(value).replace(/[&<>'"]/g, char => ({'&':'&amp;','<':'&lt;','>':'&gt;',"'":'&#39;','"':'&quot;'}[char]));
let researchData = null;
let recoveryData = [];
let runDataById = new Map();
let activeStepOverlay = null;

const recorded = (value, fallback = 'Not recorded for this run') => {
  if (value === null || value === undefined || value === '') return fallback;
  return String(value);
};

function modelCallMarkup(calls = []) {
  if (!calls.length) return '<div class="not-recorded">Exact model prompts were not captured for this legacy run. Future runs will show every generation and grounding prompt here.</div>';
  return calls.map((call, index) => `<details class="model-call" ${index === 0 ? 'open' : ''}>
    <summary>MODEL CALL ${index + 1} · ${escapeHtml(String(call.stage || 'unknown').replaceAll('_', ' ').toUpperCase())}</summary>
    <dl>
      <div><dt>SCREENSHOT INPUT</dt><dd>${escapeHtml(recorded(call.screenshot))}</dd></div>
      <div><dt>MAX TOKENS</dt><dd>${escapeHtml(recorded(call.max_tokens))}</dd></div>
    </dl>
    <h5>SYSTEM PROMPT</h5><pre>${escapeHtml(recorded(call.system_prompt))}</pre>
    <h5>USER / STAGE PROMPT</h5><pre>${escapeHtml(recorded(call.user_prompt))}</pre>
    ${call.prior_model_output ? `<h5>PRIOR MODEL OUTPUT</h5><pre>${escapeHtml(call.prior_model_output)}</pre>` : ''}
    <h5>MODEL RESPONSE</h5><pre>${escapeHtml(recorded(call.response, call.error || 'No response recorded'))}</pre>
    ${call.error ? `<div class="model-error">${escapeHtml(call.error)}</div>` : ''}
  </details>`).join('');
}

function openStepOverlay(runId, stepIndex) {
  const run = runDataById.get(runId);
  const step = run?.stepDetails?.[stepIndex];
  if (!run || !step) return;
  activeStepOverlay = {runId, stepIndex};
  const modal = $('#step-modal');
  $('#step-modal-kicker').textContent = `TRAJECTORY STEP ${step.step}`;
  $('#step-modal-title').textContent = step.step === 0 ? 'Initial browser state' : recorded(step.executedAction, 'Agent step');
  $('#step-modal-position').textContent = `${stepIndex + 1} / ${run.stepDetails.length}`;
  $('#step-modal-previous').disabled = stepIndex === 0;
  $('#step-modal-next').disabled = stepIndex === run.stepDetails.length - 1;
  const previous = step.previousActions?.length
    ? `<ol>${step.previousActions.map(action => `<li>${escapeHtml(action)}</li>`).join('')}</ol>`
    : '<span class="not-recorded">No prior actions—the agent started here.</span>';
  $('#step-modal-body').innerHTML = `
    <div class="step-visual">
      <span>SCREENSHOT OBSERVED BY AGENT</span>
      ${step.observedScreenshot ? `<div class="screenshot-stage"><img src="${escapeHtml(step.observedScreenshot)}" alt="Screenshot observed before step ${step.step}"><div class="screenshot-overlay"><b>STEP ${escapeHtml(step.step)}</b><span>${escapeHtml(recorded(step.executedAction, 'Initial browser state'))}</span><em>${escapeHtml(recorded(step.actionStatus, 'OBSERVED'))}</em></div></div>` : '<div class="not-recorded">No input screenshot recorded.</div>'}
      ${step.resultScreenshot && step.resultScreenshot !== step.observedScreenshot ? `<span>PAGE AFTER ACTION</span><div class="screenshot-stage"><img src="${escapeHtml(step.resultScreenshot)}" alt="Page after step ${step.step}"><div class="screenshot-overlay result"><b>RESULT</b><span>${escapeHtml(recorded(step.executedAction, 'Agent step'))}</span><em>${escapeHtml(recorded(step.actionStatus, 'RECORDED'))}</em></div></div>` : ''}
    </div>
    <div class="step-inspector">
      <section><h3>Inputs to SeeAct</h3><dl class="io-grid">
        <div><dt>TASK</dt><dd>${escapeHtml(recorded(run.task))}</dd></div>
        <div><dt>START WEBSITE</dt><dd>${escapeHtml(recorded(run.website))}</dd></div>
        <div><dt>CURRENT URL</dt><dd>${escapeHtml(recorded(step.url))}</dd></div>
        <div><dt>MODEL</dt><dd>${escapeHtml(recorded(run.model))}</dd></div>
        <div><dt>GROUNDING</dt><dd>${escapeHtml(recorded(run.groundingStrategy))}</dd></div>
        <div><dt>RUN CONFIG</dt><dd>${escapeHtml(Object.keys(run.runConfig || {}).length ? JSON.stringify(run.runConfig) : 'Not recorded for this run')}</dd></div>
      </dl><h4>Previous action context</h4><div class="io-block">${previous}</div></section>
      <section><h3>Agent output and execution</h3><dl class="io-grid">
        <div><dt>REQUESTED ACTION</dt><dd>${escapeHtml(recorded(step.requestedAction))}</dd></div>
        <div><dt>VALUE</dt><dd>${escapeHtml(recorded(step.requestedValue))}</dd></div>
        <div><dt>EXECUTED ACTION</dt><dd>${escapeHtml(recorded(step.executedAction))}</dd></div>
        <div><dt>STATUS</dt><dd>${escapeHtml(recorded(step.actionStatus))}</dd></div>
      </dl><h4>Action-generation reasoning</h4><pre class="io-block">${escapeHtml(recorded(step.thought))}</pre><h4>Grounding output</h4><pre class="io-block">${escapeHtml(recorded(step.grounding))}</pre></section>
      <section class="full-model-trace"><h3>Exact model input/output trace</h3>${modelCallMarkup(step.modelCalls)}</section>
    </div>`;
  if (!modal.open) modal.showModal();
  modal.querySelectorAll('.step-visual, .step-inspector').forEach(panel => { panel.scrollTop = 0; });
}

function moveStepOverlay(direction) {
  if (!activeStepOverlay) return;
  const run = runDataById.get(activeStepOverlay.runId);
  const nextIndex = activeStepOverlay.stepIndex + direction;
  if (!run || nextIndex < 0 || nextIndex >= run.stepDetails.length) return;
  openStepOverlay(activeStepOverlay.runId, nextIndex);
}

function render(data) {
  const { overall, phases, tasks, results, implementation, blockers, nextSteps, verification, runControl, experimentalMethods, recoveryRules, researchOutline } = data;
  researchData = researchOutline;
  researchData.baselineCandidates.sort((a, b) => Number(b.tag.startsWith('SELECTED')) - Number(a.tag.startsWith('SELECTED')));
  recoveryData = recoveryRules;
  $('#overall-percent').textContent = `${overall.percent}%`;
  $('#checklist-metric').textContent = `${overall.completed}/${overall.total}`;
  const phaseOneTasks = runControl?.readiness?.tasks?.length || 0;
  $('#tasks-metric').textContent = tasks.runnable || phaseOneTasks;
  $('#tasks-detail').textContent = tasks.runnable ? `of ${tasks.total} benchmark tasks` : `${phaseOneTasks} Phase 1 samples · full set blocked`;
  $('#runs-metric').textContent = results.trajectories;
  $('#pass-metric').textContent = results.passRate === null ? '—' : `${results.passRate}%`;
  $('#pass-detail').textContent = results.evaluated ? `${results.passed} passed · ${results.failed} failed` : 'not measured';
  $('#updated').textContent = `updated ${new Date(data.generatedAt).toLocaleTimeString([], {hour: '2-digit', minute: '2-digit', second: '2-digit'})}`;

  const circumference = 2 * Math.PI * 58;
  $('#progress-ring').style.strokeDashoffset = circumference * (1 - overall.percent / 100);

  $('#methods').innerHTML = experimentalMethods.map(method => `
    <article class="method-card ${escapeHtml(method.id)}">
      <div class="method-head"><span class="method-role">${escapeHtml(method.role)}</span><span class="method-status ${escapeHtml(method.status)}">${escapeHtml(method.status)}</span></div>
      <h3>${escapeHtml(method.name)}</h3>
      <p class="method-description">${escapeHtml(method.description)}</p>
      <dl class="method-specs">
        <div><dt>MODEL</dt><dd>${escapeHtml(method.model)}</dd></div>
        <div><dt>DRIVER</dt><dd>${escapeHtml(method.automation)}</dd></div>
        <div><dt>STRATEGY</dt><dd>${escapeHtml(method.strategy)}</dd></div>
        <div><dt>REPAIR</dt><dd>${escapeHtml(method.repair)}</dd></div>
      </dl>
      <p class="method-measure"><strong>WHAT IT MEASURES</strong>${escapeHtml(method.measures)}</p>
    </article>`).join('');

  $('#recovery-rules').innerHTML = recoveryRules.map(rule => `
    <article class="recovery-rule"><div class="cause-cell ${escapeHtml(rule.tone)}"><h4>${escapeHtml(rule.cause)}</h4><span>${escapeHtml(rule.signal)}</span></div><p>${escapeHtml(rule.rule)}</p></article>`
  ).join('');

  const renderOptions = (options, track) => options.map((option, index) => `
    <details class="option-card">
      <summary><span class="option-name">${escapeHtml(option.name)}</span><span class="option-tag">${escapeHtml(option.tag)}</span></summary>
      <div class="option-body">
        <p>${escapeHtml(option.summary)}</p>
        <dl><div><dt>STRENGTHS</dt><dd>${escapeHtml(option.strengths)}</dd></div><div><dt>LIMITS</dt><dd>${escapeHtml(option.limits)}</dd></div><div><dt>PROJECT DECISION</dt><dd>${escapeHtml(option.decision)}</dd></div></dl>
        <ol class="source-list">${option.sources.map(source => `<li><a href="${escapeHtml(source.url)}" target="_blank" rel="noreferrer">${escapeHtml(source.label)}</a></li>`).join('')}</ol>
        <button class="option-copy" data-track="${track}" data-index="${index}" type="button">COPY OPTION</button>
      </div>
    </details>`).join('');
  $('#baseline-options').innerHTML = renderOptions(researchOutline.baselineCandidates, 'baseline');
  $('#healing-options').innerHTML = renderOptions(researchOutline.healingCandidates, 'healing');
  $('#research-recommendation').textContent = researchOutline.recommendation;

  const phaseRoot = $('#phases');
  phaseRoot.innerHTML = '';
  phases.forEach(phase => {
    const node = $('#phase-template').content.cloneNode(true);
    const card = node.querySelector('.phase-card');
    card.classList.add(phase.status);
    node.querySelector('.phase-number').textContent = `PHASE ${String(phase.number).padStart(2, '0')}`;
    node.querySelector('.phase-status').textContent = phase.status;
    node.querySelector('h3').textContent = phase.name;
    const percent = phase.total ? Math.round(phase.completed / phase.total * 100) : 0;
    node.querySelector('.bar i').style.width = `${percent}%`;
    node.querySelector('.phase-count').textContent = `${phase.completed} / ${phase.total} MILESTONES`;
    const list = node.querySelector('ul');
    phase.items.forEach((item, itemIndex) => {
      const li = document.createElement('li');
      li.className = `requirement-row ${item.done ? 'done' : 'pending'}`;
      li.innerHTML = `<input class="roadmap-checkbox" type="checkbox" data-phase="${phase.number}" data-item-index="${itemIndex}" ${item.done ? 'checked' : ''} aria-label="Mark requirement complete"><span class="requirement-text">${escapeHtml(item.label)}</span><button class="copy-requirement" type="button" title="Copy requirement" aria-label="Copy requirement">COPY</button>`;
      list.appendChild(li);
    });
    phaseRoot.appendChild(node);
  });

  $('#verification').innerHTML = verification.map((phase, index) => {
    const automated = phase.automated.map(check => `
      <div class="check-row ${check.passed ? 'passed' : ''}">
        <span class="check-icon">${check.passed ? '✓' : '!'}</span>
        <div class="check-content">
          <strong>${escapeHtml(check.label)}</strong>
          <small class="check-meta"><b>WHAT THIS PROVES</b>${escapeHtml(check.proves || (check.passed ? 'Required evidence was found.' : 'Required evidence is still missing.'))}</small>
          ${check.pass_condition ? `<small class="check-meta"><b>PASS CONDITION</b>${escapeHtml(check.pass_condition)}</small>` : ''}
          ${check.evidence?.length ? `<details class="evidence-detail"><summary>VIEW ${check.evidence.length} EVIDENCE ITEM${check.evidence.length === 1 ? '' : 'S'}</summary><dl>${check.evidence.map(item => `<div><dt>${escapeHtml(item.label)}</dt><dd>${item.href ? `<a href="${escapeHtml(item.href)}" ${item.href.startsWith('/artifacts/') ? 'target="_blank"' : ''}>${escapeHtml(item.value)}</a>` : escapeHtml(item.value)}</dd></div>`).join('')}</dl></details>` : ''}
        </div>
      </div>`).join('');
    const human = phase.human.map(check => `
      <label class="check-row human-check ${check.passed ? 'passed' : ''}">
        <input type="checkbox" data-phase="${phase.phase}" data-check="${escapeHtml(check.id)}" ${check.passed ? 'checked' : ''}>
        <span class="check-icon">✓</span><span>${escapeHtml(check.label)}<small class="check-meta">${escapeHtml(check.instructions)}</small></span>
        <input class="review-note" data-phase="${phase.phase}" data-check="${escapeHtml(check.id)}" value="${escapeHtml(check.note)}" placeholder="Optional review note…" aria-label="Review note for ${escapeHtml(check.label)}">
      </label>`).join('');
    const acceptance = phase.acceptance ? `<section class="acceptance-card">
      <div class="acceptance-heading"><div><span>PHASE 1 ACCEPTANCE RULE</span><h4>Is this task “good”?</h4></div><span class="acceptance-badge ${phase.acceptance.sampleSuitable ? 'suitable' : 'review'}">${phase.acceptance.sampleSuitable ? 'SUITABLE SAMPLE' : 'WORKFLOW OK · SAMPLE REVIEW'}</span></div>
      <p>${escapeHtml(phase.acceptance.summary)}</p>
      <div class="acceptance-grid">${phase.acceptance.criteria.map(item => `<div class="acceptance-item ${item.passed ? 'pass' : 'review'}"><i>${item.passed ? '✓' : '!'}</i><span>${escapeHtml(item.label)}</span></div>`).join('')}</div>
      <p class="acceptance-note"><strong>DECISION:</strong> ${escapeHtml(phase.acceptance.note)}</p>
    </section>` : '';
    return `<details class="verify-phase" ${index === 0 ? 'open' : ''}>
      <summary><span class="verify-label">PHASE ${String(phase.phase).padStart(2, '0')}</span><span class="verify-objective">${escapeHtml(phase.objective)}</span><span class="verify-score ${phase.passed === phase.total ? 'complete' : ''}">${phase.passed} / ${phase.total} VERIFIED</span></summary>
      ${acceptance}
      <div class="verify-body"><div class="verify-group"><h4>AUTOMATED EVIDENCE · EXPAND EACH CHECK</h4>${automated}</div><div class="verify-group"><h4>HUMAN INSPECTION · CLICK TO SIGN OFF</h4>${human || '<p class="empty-checks">No additional human sign-off is required for this phase.</p>'}</div></div>
    </details>`;
  }).join('');

  $('#blockers').innerHTML = blockers.length
    ? blockers.map(item => `<article class="alert ${escapeHtml(item.level)}"><i class="alert-dot"></i><div><strong>${escapeHtml(item.title)}</strong><p>${escapeHtml(item.detail)}</p></div></article>`).join('')
    : '<article class="alert"><i class="alert-dot"></i><div><strong>No active blockers</strong><p>The path to the next milestone is clear.</p></div></article>';

  $('#next-steps').innerHTML = nextSteps.map(item => `<li><div><strong>${escapeHtml(item.title)}</strong><p>${escapeHtml(item.detail)}</p><code>${escapeHtml(item.command)}</code></div></li>`).join('');

  $('#implementation').innerHTML = Object.entries(implementation).map(([name, value]) =>
    `<article class="module"><span>${escapeHtml(name.toUpperCase())}</span><strong>${value.files}</strong><small>${value.lines.toLocaleString()} lines · ${value.files === 1 ? 'module' : 'modules'}</small></article>`
  ).join('');
  renderRunControl(runControl);
}

function renderRunControl(runControl) {
  const { readiness, state } = runControl;
  const badge = $('#ready-badge');
  badge.textContent = readiness.ready ? 'READY' : 'BLOCKED';
  badge.className = readiness.ready ? 'ready' : 'blocked';
  $('#readiness-checks').innerHTML = readiness.checks.map(check =>
    `<div class="readiness-item ${check.passed ? 'pass' : 'fail'}"><i>${check.passed ? '✓' : '!'}</i><span>${escapeHtml(check.label)}</span></div>`
  ).join('');
  const picker = $('#run-task');
  const selected = picker.value;
  picker.innerHTML = readiness.tasks.length
    ? readiness.tasks.map(task => `<option value="${escapeHtml(task.taskId)}">${escapeHtml(task.difficulty)} · ${escapeHtml(task.description)}</option>`).join('')
    : '<option value="">No runnable tasks available</option>';
  if ([...picker.options].some(option => option.value === selected)) picker.value = selected;
  $('#start-run').disabled = !readiness.ready || state.status === 'running';
  updateLiveRun(state);
}

function updateLiveRun(state) {
  const badge = $('#run-state');
  badge.textContent = state.status === 'completed' ? 'RUN SAVED' : state.status.toUpperCase();
  badge.className = state.status;
  $('#live-task').textContent = state.taskId || 'No active task';
  $('#live-time').textContent = state.startedAt ? new Date(state.startedAt).toLocaleTimeString() : '—';
  const output = $('#run-output');
  const nextOutput = state.output?.length ? state.output.join('\n') : 'Waiting for a baseline run…';
  if (output.textContent !== nextOutput) {
    const wasAtBottom = output.scrollHeight - output.scrollTop - output.clientHeight <= 2;
    const previousScrollTop = output.scrollTop;
    output.textContent = nextOutput;
    output.scrollTop = wasAtBottom ? output.scrollHeight : previousScrollTop;
  }
  $('#start-run').disabled = $('#ready-badge').textContent !== 'READY' || state.status === 'running';
}

let lastRunStatus = null;
async function refreshRunStatus() {
  try {
    const response = await fetch('/api/run-status', {cache: 'no-store'});
    const state = await response.json();
    updateLiveRun(state);
    const justFinished = ['completed', 'failed'].includes(state.status) && state.status !== lastRunStatus;
    lastRunStatus = state.status;
    if (justFinished) {
      await loadPastRuns();
      await loadStatus();
    }
  } catch (_) { /* Main status refresh displays connection failures. */ }
}

$('#past-runs').addEventListener('click', event => {
  const trigger = event.target.closest('.shot-trigger');
  if (!trigger) return;
  openStepOverlay(trigger.dataset.runId, Number(trigger.dataset.stepIndex));
});

$('#step-modal-previous').addEventListener('click', () => moveStepOverlay(-1));
$('#step-modal-next').addEventListener('click', () => moveStepOverlay(1));
$('#step-modal-close').addEventListener('click', () => $('#step-modal').close());
$('#step-modal').addEventListener('click', event => {
  if (event.target === event.currentTarget) event.currentTarget.close();
});
$('#step-modal').addEventListener('close', () => { activeStepOverlay = null; });
document.addEventListener('keydown', event => {
  if (!$('#step-modal').open || event.altKey || event.ctrlKey || event.metaKey) return;
  if (event.key === 'ArrowLeft') {
    event.preventDefault();
    moveStepOverlay(-1);
  } else if (event.key === 'ArrowRight') {
    event.preventDefault();
    moveStepOverlay(1);
  }
});

async function loadPastRuns() {
  try {
    const response = await fetch('/api/runs', {cache: 'no-store'});
    const { runs } = await response.json();
    const normalizedRuns = runs.map(run => ({
      ...run,
      screenshots: run.screenshots || [],
      stepDetails: run.stepDetails?.length ? run.stepDetails : (run.screenshots || []).map((src, index) => ({
        step: index,
        observedScreenshot: src,
        resultScreenshot: src,
        executedAction: run.actions?.[index] || (index === 0 ? 'Initial browser state' : 'Recorded agent step'),
        actionStatus: 'recorded',
        previousActions: (run.actions || []).slice(0, index),
        modelCalls: [],
      })),
    }));
    runDataById = new Map(normalizedRuns.map(run => [run.taskId, run]));
    $('#past-runs').innerHTML = normalizedRuns.length ? normalizedRuns.map(run => {
      const outcome = run.passed === true ? ['PASS', 'pass'] : run.passed === false ? ['FAIL', 'fail'] : ['NOT EVALUATED', 'pending'];
      const agentState = run.agentStatus === 'error' ? ['AGENT ERROR', 'fail'] : [String(run.agentStatus || 'unknown').toUpperCase(), 'pass'];
      const shots = run.stepDetails.slice(0, 15).map((step, index) => {
        const src = step.resultScreenshot || step.observedScreenshot;
        if (!src) return '';
        return `<button class="shot-trigger" type="button" data-run-id="${escapeHtml(run.taskId)}" data-step-index="${index}" aria-label="Open step ${escapeHtml(step.step)} screenshot with action overlay"><img src="${escapeHtml(src)}" loading="lazy" alt="Step ${escapeHtml(step.step)} screenshot"><span><b>STEP ${escapeHtml(step.step)}</b> VIEW WITH OVERLAY</span></button>`;
      }).join('');
      const actions = run.actions.map(action => `<li>${escapeHtml(action)}</li>`).join('');
      return `<details class="run-card" id="${escapeHtml(run.taskId)}"><summary><span class="outcome ${outcome[1]}">${outcome[0]}</span><span class="run-title">${escapeHtml(run.task || run.taskId)}</span><span class="run-stats">${run.steps} STEPS · ${new Date(run.updatedAt).toLocaleString()}</span><span class="review-run">REVIEW RUN <b>+</b></span></summary><div class="run-details">
        <div class="run-review-header"><div><span>FINISHED RUN</span><h3>${escapeHtml(run.task || run.taskId)}</h3><p class="run-id">${escapeHtml(run.taskId)}</p></div><div class="run-badges"><span class="outcome ${outcome[1]}">WEBJUDGE ${outcome[0]}</span><span class="outcome ${agentState[1]}">${agentState[0]}</span></div></div>
        <div class="run-proof"><div><span>AGENT</span><strong>${escapeHtml(recorded(run.agent, 'SeeAct'))} ${escapeHtml(recorded(run.agentVersion, 'version not recorded'))}</strong></div><div><span>AGENT MODEL</span><strong>${escapeHtml(recorded(run.model))}</strong></div><div><span>BASELINE METHOD</span><strong>${escapeHtml(recorded(run.baselineMethod || run.condition))}</strong></div><div><span>HEALING</span><strong>${run.healingEnabled === false ? 'OFF' : escapeHtml(recorded(run.healingEnabled))}</strong></div><div><span>EVALUATOR</span><strong>${escapeHtml(recorded(run.evaluator, 'WebJudge'))}</strong></div><div><span>JUDGE MODEL</span><strong>${escapeHtml(recorded(run.judgeModel))}</strong></div><div><span>SCHEMA</span><strong>${escapeHtml(recorded(run.schemaVersion))}</strong></div></div>
        ${run.error ? `<div class="run-warning"><strong>WHY THE AGENT STOPPED</strong><p>${escapeHtml(run.error)}</p></div>` : ''}
        <p class="review-help"><strong>HOW TO REVIEW:</strong> Confirm screenshots match the actions, inspect the stopping point, then compare WebJudge’s reasoning with the visible final state. A FAIL is valid Phase 1 evidence; it does not mean the workflow failed.</p>
        <h4>1 · Trajectory screenshots</h4><div class="shot-strip">${shots || 'No screenshots saved'}</div><h4>2 · Actions taken</h4><ol class="action-list">${actions || '<li>No actions saved</li>'}</ol><h4>3 · WebJudge reasoning</h4><div class="judge-text">${escapeHtml(run.reasoning || 'No evaluation has been saved yet.')}</div></div></details>`;
    }).join('') : '<div class="empty-runs"><strong>No past runs yet.</strong><p>Your first baseline trajectory will appear here.</p></div>';
    const requestedRun = location.hash ? document.getElementById(location.hash.slice(1)) : null;
    if (requestedRun) {
      requestedRun.open = true;
      requestedRun.scrollIntoView({behavior: 'smooth', block: 'start'});
    }
  } catch (error) {
    $('#past-runs').innerHTML = `<div class="error-state">Could not load past runs: ${escapeHtml(error.message)}</div>`;
  }
}

function formatResearchOption(option) {
  return `${option.name} [${option.tag}]\n\n${option.summary}\n\nStrengths: ${option.strengths}\n\nLimits: ${option.limits}\n\nProject decision: ${option.decision}\n\nSources:\n${option.sources.map(source => `- ${source.label}: ${source.url}`).join('\n')}`;
}

async function copyText(text, button) {
  await navigator.clipboard.writeText(text);
  const original = button.textContent;
  button.textContent = 'COPIED';
  setTimeout(() => { button.textContent = original; }, 1200);
}

$('#research').addEventListener('click', async event => {
  const button = event.target.closest('.option-copy');
  if (!button || !researchData) return;
  const options = button.dataset.track === 'baseline' ? researchData.baselineCandidates : researchData.healingCandidates;
  try { await copyText(formatResearchOption(options[Number(button.dataset.index)]), button); }
  catch (error) { alert(`Copy failed: ${error.message}`); }
});

$('#copy-recovery').addEventListener('click', async event => {
  const policy = recoveryData.map(rule => `${rule.cause} — ${rule.signal}\n${rule.rule}`).join('\n\n');
  try { await copyText(`CAUSE-AWARE DETERMINISTIC RECOVERY POLICY\n\n${policy}`, event.currentTarget); }
  catch (error) { alert(`Copy failed: ${error.message}`); }
});

$('#copy-research').addEventListener('click', async event => {
  if (!researchData) return;
  const baseline = researchData.baselineCandidates.map(formatResearchOption).join('\n\n---\n\n');
  const healing = researchData.healingCandidates.map(formatResearchOption).join('\n\n---\n\n');
  const outline = `BASELINE OPTIONS\n\n${baseline}\n\n====================\n\nSELF-HEALING OPTIONS\n\n${healing}\n\n====================\n\nRECOMMENDATION\n\n${researchData.recommendation}`;
  try { await copyText(outline, event.currentTarget); }
  catch (error) { alert(`Copy failed: ${error.message}`); }
});

async function saveRoadmapCheck(phase, itemIndex, done) {
  const response = await fetch('/api/roadmap-check', {
    method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({phase, itemIndex, done})
  });
  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    throw new Error(data.error || 'Could not save roadmap requirement');
  }
}

$('#phases').addEventListener('change', async event => {
  const checkbox = event.target.closest('.roadmap-checkbox');
  if (!checkbox) return;
  checkbox.disabled = true;
  try {
    await saveRoadmapCheck(Number(checkbox.dataset.phase), Number(checkbox.dataset.itemIndex), checkbox.checked);
    await loadStatus();
  } catch (error) {
    checkbox.checked = !checkbox.checked;
    checkbox.disabled = false;
    alert(error.message);
  }
});

$('#phases').addEventListener('click', async event => {
  const button = event.target.closest('.copy-requirement');
  if (!button) return;
  const text = button.closest('.requirement-row').querySelector('.requirement-text').textContent;
  try {
    await navigator.clipboard.writeText(text);
    button.textContent = 'COPIED';
    setTimeout(() => { button.textContent = 'COPY'; }, 1200);
  } catch (_) {
    const selection = window.getSelection();
    const range = document.createRange();
    range.selectNodeContents(button.closest('.requirement-row').querySelector('.requirement-text'));
    selection.removeAllRanges();
    selection.addRange(range);
  }
});

async function saveHumanCheck(phase, checkId, passed, note) {
  const response = await fetch('/api/human-check', {
    method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({phase, checkId, passed, note})
  });
  if (!response.ok) throw new Error('Could not save human review');
}

$('#verification').addEventListener('change', async event => {
  const checkbox = event.target.closest('input[type="checkbox"]');
  if (!checkbox) return;
  const note = $(`.review-note[data-phase="${checkbox.dataset.phase}"][data-check="${checkbox.dataset.check}"]`).value;
  try {
    await saveHumanCheck(Number(checkbox.dataset.phase), checkbox.dataset.check, checkbox.checked, note);
    const row = checkbox.closest('.check-row');
    row.classList.toggle('passed', checkbox.checked);
    const panel = checkbox.closest('.verify-phase');
    const passed = panel.querySelectorAll('.check-row.passed').length;
    const total = panel.querySelectorAll('.check-row').length;
    const score = panel.querySelector('.verify-score');
    score.textContent = `${passed} / ${total} VERIFIED`;
    score.classList.toggle('complete', passed === total);
  } catch (error) {
    checkbox.checked = !checkbox.checked;
    alert(error.message);
  }
});

$('#verification').addEventListener('focusout', async event => {
  if (!event.target.classList.contains('review-note')) return;
  const note = event.target;
  const checkbox = $(`input[type="checkbox"][data-phase="${note.dataset.phase}"][data-check="${note.dataset.check}"]`);
  try { await saveHumanCheck(Number(note.dataset.phase), note.dataset.check, checkbox.checked, note.value); }
  catch (error) { alert(error.message); }
});

async function loadStatus() {
  const button = $('#refresh');
  button.disabled = true;
  try {
    const response = await fetch('/api/status', {cache: 'no-store'});
    if (!response.ok) throw new Error(`Server returned ${response.status}`);
    render(await response.json());
  } catch (error) {
    $('#phases').innerHTML = `<div class="error-state">Dashboard data unavailable: ${escapeHtml(error.message)}</div>`;
    $('#updated').textContent = 'connection lost';
  } finally {
    button.disabled = false;
  }
}

$('#start-run').addEventListener('click', async () => {
  const taskId = $('#run-task').value;
  if (!taskId || !confirm('Run this baseline task now? This will use the OpenAI API.')) return;
  $('#start-run').disabled = true;
  try {
    const response = await fetch('/api/start-run', {
      method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({taskId})
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || 'Could not start run');
    updateLiveRun(data);
  } catch (error) { alert(error.message); }
});

let currentView = new URLSearchParams(location.search).get('view') === 'runs' ? 'runs' : 'overview';
function setView(view, updateHistory = true) {
  currentView = view === 'runs' ? 'runs' : 'overview';
  document.body.classList.toggle('runs-mode', currentView === 'runs');
  document.body.classList.toggle('overview-mode', currentView === 'overview');
  if (updateHistory) history.pushState({view: currentView}, '', currentView === 'runs' ? '/?view=runs' : '/');
  if (currentView === 'runs') {
    loadPastRuns();
    refreshRunStatus();
  }
  window.scrollTo({top: 0, behavior: 'smooth'});
}

document.querySelectorAll('[data-view]').forEach(link => link.addEventListener('click', event => {
  event.preventDefault();
  setView(link.dataset.view);
}));
window.addEventListener('popstate', () => setView(new URLSearchParams(location.search).get('view') === 'runs' ? 'runs' : 'overview', false));
setView(currentView, false);
$('#refresh').addEventListener('click', loadStatus);
loadStatus();
setInterval(loadStatus, 30 * 60 * 1000);
setInterval(() => { if (currentView === 'runs') refreshRunStatus(); }, 1500);
