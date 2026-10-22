const $ = (selector) => document.querySelector(selector);
const escapeHtml = (value = '') => String(value).replace(/[&<>'"]/g, char => ({'&':'&amp;','<':'&lt;','>':'&gt;',"'":'&#39;','"':'&quot;'}[char]));
let researchData = null;
let recoveryData = [];
let runDataById = new Map();
let batchRunIdsById = new Map();
let activeStepOverlay = null;
let runControlData = null;
let analyticsData = {runs: [], batches: []};
const FALLBACK_MODEL_CHOICES = [
  {id: 'openai/gpt-4o-mini', label: 'GPT-4o mini'},
  {id: 'openai/gpt-4.1-mini', label: 'GPT-4.1 mini'},
  {id: 'google/gemini-2.5-flash', label: 'Gemini 2.5 Flash'},
  {id: 'google/gemini-3-flash-preview', label: 'Gemini 3 Flash Preview'},
  {id: 'google/gemini-3.1-flash-lite', label: 'Gemini 3.1 Flash Lite'},
  {id: 'google/gemini-3.5-flash-lite', label: 'Gemini 3.5 Flash Lite'},
  {id: 'google/gemini-3.5-flash', label: 'Gemini 3.5 Flash'},
  {id: 'google/gemini-3.6-flash', label: 'Gemini 3.6 Flash'},
  {id: 'google/gemini-3.7-flash', label: 'Gemini 3.7 Flash'},
  {id: 'google/gemini-3.8-flash', label: 'Gemini 3.8 Flash'},
  {id: 'anthropic/claude-sonnet-4.5', label: 'Claude Sonnet 4.5'},
  {id: 'openai/gpt-4.1', label: 'GPT-4.1'},
];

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

function domGroundingMarkup(step) {
  const elements = step.domElements || [];
  if (!elements.length) return '';
  return `<div class="dom-grounding-layer" aria-label="Recorded DOM grounding overlay">${elements.map((element, index) => {
    const bounds = element.bounds || {};
    const label = element.accessibleName || element.attributes?.['aria-label'] || element.attributes?.placeholder || element.tag || `DOM ${index + 1}`;
    return `<div class="dom-grounding-box" data-x="${Number(bounds.x) || 0}" data-y="${Number(bounds.y) || 0}" data-width="${Number(bounds.width) || 0}" data-height="${Number(bounds.height) || 0}" title="${escapeHtml(`${element.tag || 'ELEMENT'} · ${label}${element.xpath ? ` · ${element.xpath}` : ''}`)}"><span>DOM ${index + 1} · ${escapeHtml(label)}</span></div>`;
  }).join('')}</div>`;
}

function positionDomGrounding(container) {
  container.querySelectorAll('.screenshot-stage').forEach(stage => {
    const image = stage.querySelector('img');
    const layer = stage.querySelector('.dom-grounding-layer');
    if (!image || !layer || !image.naturalWidth || !image.naturalHeight) return;
    // Browser Use recorded DOM coordinates in a 1280-CSS-pixel viewport while
    // screenshots were stored at device-pixel resolution. Infer CSS height
    // from the image aspect ratio so DPR does not affect overlay placement.
    const coordinateWidth = 1280;
    const coordinateHeight = image.naturalHeight * coordinateWidth / image.naturalWidth;
    layer.querySelectorAll('.dom-grounding-box').forEach(box => {
      const x = Number(box.dataset.x);
      const y = Number(box.dataset.y);
      const width = Number(box.dataset.width);
      const height = Number(box.dataset.height);
      box.style.left = `${x / coordinateWidth * 100}%`;
      box.style.top = `${y / coordinateHeight * 100}%`;
      box.style.width = `${width / coordinateWidth * 100}%`;
      box.style.height = `${height / coordinateHeight * 100}%`;
      box.classList.toggle('outside-viewport', y >= coordinateHeight || x >= coordinateWidth);
    });
  });
}

function openStepOverlay(runId, stepIndex) {
  const run = runDataById.get(runId);
  const step = run?.stepDetails?.[stepIndex];
  if (!run || !step) return;
  const agentLabel = String(run.agent || '').toLowerCase() === 'browser_use'
    ? 'Browser Use'
    : String(run.agent || '').toLowerCase().startsWith('seeact') ? 'SeeAct' : recorded(run.agent, 'Agent');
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
       ${step.observedScreenshot ? `<div class="screenshot-stage"><img src="${escapeHtml(step.observedScreenshot)}" alt="Screenshot observed before step ${step.step}">${domGroundingMarkup(step)}<div class="screenshot-overlay"><b>STEP ${escapeHtml(step.step)}</b><span>${escapeHtml(recorded(step.executedAction, 'Initial browser state'))}</span><em>${escapeHtml(recorded(step.actionStatus, 'OBSERVED'))}</em></div></div>` : '<div class="not-recorded">No input screenshot recorded.</div>'}
      ${step.resultScreenshot && step.resultScreenshot !== step.observedScreenshot ? `<span>PAGE AFTER ACTION</span><div class="screenshot-stage"><img src="${escapeHtml(step.resultScreenshot)}" alt="Page after step ${step.step}"><div class="screenshot-overlay result"><b>RESULT</b><span>${escapeHtml(recorded(step.executedAction, 'Agent step'))}</span><em>${escapeHtml(recorded(step.actionStatus, 'RECORDED'))}</em></div></div>` : ''}
    </div>
    <div class="step-inspector">
      <section><h3>Inputs to ${escapeHtml(agentLabel)}</h3><dl class="io-grid">
        <div><dt>TASK</dt><dd>${escapeHtml(recorded(run.task))}</dd></div>
        <div><dt>START WEBSITE</dt><dd>${escapeHtml(recorded(run.website))}</dd></div>
        <div><dt>CURRENT URL</dt><dd>${escapeHtml(recorded(step.url))}</dd></div>
        <div><dt>MODEL</dt><dd>${escapeHtml(recorded(run.model))}</dd></div>
        <div><dt>GROUNDING</dt><dd>${escapeHtml(recorded(run.groundingStrategy))}</dd></div>
        <div><dt>DOM OVERLAY</dt><dd>${step.domElements?.length ? `${step.domElements.length} bounded target${step.domElements.length === 1 ? '' : 's'} recorded` : 'No bounded DOM target recorded for this action'}</dd></div>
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
  modal.querySelectorAll('.screenshot-stage img').forEach(image => {
    if (image.complete) positionDomGrounding(modal);
    else image.addEventListener('load', () => positionDomGrounding(modal), {once: true});
  });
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
  runControlData = runControl;
  refreshRunSelectionUI();
  updateLiveRun(state);
}

const TASK_DEFAULT_KEY = 'self-healing-harness.task-default.v2';
const BUILTIN_TASK_DEFAULT = {
  name: 'HUMAN FAILURES 40',
  preset: 'human_failures',
  agent: 'browser_use',
  seed: '42',
  selection: {
    easy: {enabled: true, count: '11'},
    medium: {enabled: true, count: '12'},
    hard: {enabled: true, count: '17'},
  },
};
let activeTaskPreset = 'human_failures';

function currentTaskSelection() {
  return Object.fromEntries(['easy', 'medium', 'hard'].map(level => [level, {
    enabled: $(`.run-level[data-level="${level}"]`).checked,
    count: $(`.run-level-count[data-level="${level}"]`).value,
  }]));
}

function applyTaskSelection(selection, preset = 'custom') {
  activeTaskPreset = preset;
  ['easy', 'medium', 'hard'].forEach(level => {
    const setting = selection[level];
    if (!setting) return;
    const checkbox = $(`.run-level[data-level="${level}"]`);
    const select = $(`.run-level-count[data-level="${level}"]`);
    checkbox.checked = setting.enabled !== false;
    if ([...select.options].some(option => option.value === String(setting.count))) select.value = String(setting.count);
  });
  updateTaskPresetState();
  refreshRunSelectionUI();
}

function updateTaskPresetState() {
  $('#pilot-preset').classList.toggle('active', activeTaskPreset === 'pilot');
  $('#all-tasks-preset').classList.toggle('active', activeTaskPreset === 'all');
  $('#human-failures-preset').classList.toggle('active', activeTaskPreset === 'human_failures');
}

function restoreTaskDefault() {
  try {
    const saved = JSON.parse(localStorage.getItem(TASK_DEFAULT_KEY)) || BUILTIN_TASK_DEFAULT;
    if (saved?.selection) {
      $('#run-agent').value = saved.agent || 'browser_use';
      if (saved.seed !== undefined) $('#run-seed').value = String(saved.seed);
      applyTaskSelection(saved.selection, saved.preset || 'custom');
      const harness = $('#run-agent').value === 'browser_use' ? 'BROWSER USE' : 'SEEACT';
      $('#task-default-label').textContent = `DEFAULT: ${saved.name || 'CUSTOM'} · ${harness} · SEED ${$('#run-seed').value || '42'}`;
    }
  } catch (_) {
    localStorage.removeItem(TASK_DEFAULT_KEY);
    $('#run-agent').value = BUILTIN_TASK_DEFAULT.agent;
    $('#run-seed').value = BUILTIN_TASK_DEFAULT.seed;
    applyTaskSelection(BUILTIN_TASK_DEFAULT.selection, BUILTIN_TASK_DEFAULT.preset);
  }
}

function deterministicTaskOrder(tasks, level) {
  const seed = $('#run-seed').value.trim() || '42';
  const rank = task => {
    const value = `${seed}:${level}:${task.taskId}`;
    let hash = 2166136261;
    for (let index = 0; index < value.length; index += 1) {
      hash ^= value.charCodeAt(index);
      hash = Math.imul(hash, 16777619);
    }
    return hash >>> 0;
  };
  return [...tasks].sort((left, right) => rank(left) - rank(right) || left.taskId.localeCompare(right.taskId));
}

function selectedRunTasks() {
  if (!runControlData) return [];
  const allTasks = runControlData.readiness.tasks;
  if (activeTaskPreset === 'human_failures') {
    const taskById = new Map(allTasks.map(task => [task.taskId, task]));
    return (runControlData.readiness.humanFailureTaskIds || []).map(taskId => taskById.get(taskId)).filter(Boolean);
  }
  return ['easy', 'medium', 'hard'].flatMap(level => {
    const enabled = $(`.run-level[data-level="${level}"]`).checked;
    if (!enabled) return [];
    const matching = deterministicTaskOrder(allTasks.filter(task => task.difficulty === level), level);
    const count = $(`.run-level-count[data-level="${level}"]`).value;
    return count === 'all' ? matching : matching.slice(0, Number(count));
  });
}

function formatDuration(seconds) {
  const total = Math.max(0, Math.round(Number(seconds) || 0));
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const remainder = total % 60;
  return hours ? `${hours}h ${minutes}m ${remainder}s` : minutes ? `${minutes}m ${remainder}s` : `${remainder}s`;
}

function formatRecordedRunCost(estimate) {
  if (!estimate || !Number.isFinite(Number(estimate.minimumUsd)) || !Number.isFinite(Number(estimate.maximumUsd))) return 'cost unavailable';
  const maximum = Number(estimate.maximumUsd);
  const digits = maximum < 0.01 ? 4 : 2;
  return `$${Number(estimate.minimumUsd).toFixed(digits)}–$${maximum.toFixed(digits)} estimated`;
}

function formatClassificationCost(range) {
  if (!range) return 'pricing unavailable';
  if (range[0] === 0 && range[1] === 0) return 'No OpenRouter API charge';
  const digits = range[1] < 0.01 ? 4 : 2;
  return `$${range[0].toFixed(digits)}–$${range[1].toFixed(digits)}`;
}

function classificationCostForCount(count, model, engine = $('#classification-engine').value || 'pi_jev') {
  const readiness = runControlData?.readiness;
  if (engine === 'pi') return [0, 0];
  const usage = readiness?.tokenEstimates?.classifier;
  if (!usage) return null;
  const jevRate = Number(readiness.jevInputPerMillion || 0.042) / 1_000_000;
  const jev = [count * usage.input[0] * jevRate, count * usage.input[1] * jevRate];
  if (engine === 'jev') return jev;
  const price = readiness?.openRouterPricing?.models?.[model];
  if (!price) return null;
  const chat = [
    count * (usage.input[0] * price.promptPerToken + usage.output[0] * price.completionPerToken),
    count * (usage.input[1] * price.promptPerToken + usage.output[1] * price.completionPerToken),
  ];
  return engine === 'pi_jev' ? [chat[0] + jev[0], chat[1] + jev[1]] : chat;
}

function refreshRunSelectionUI() {
  if (!runControlData) return;
  const { readiness, state } = runControlData;
  const agent = $('#run-agent').value;
  const harness = readiness.harnesses?.[agent] || readiness;
  const badge = $('#ready-badge');
  badge.textContent = harness.ready ? 'READY' : 'BLOCKED';
  badge.className = harness.ready ? 'ready' : 'blocked';
  $('#readiness-checks').innerHTML = harness.checks.map(check =>
    `<div class="readiness-item ${check.passed ? 'pass' : 'fail'}"><i>${check.passed ? '✓' : '!'}</i><span>${escapeHtml(check.label)}</span></div>`
  ).join('');
  const tasks = selectedRunTasks();
  const agentLabel = agent === 'browser_use' ? 'Browser Use' : 'SeeAct';
  const levelCounts = tasks.reduce((counts, task) => ({...counts, [task.difficulty]: (counts[task.difficulty] || 0) + 1}), {});
  const split = ['easy', 'medium', 'hard'].filter(level => levelCounts[level]).map(level => `${levelCounts[level]} ${level}`).join(' · ');
  const seed = $('#run-seed').value.trim() || '42';
  $('#selection-summary').textContent = `${tasks.length} task${tasks.length === 1 ? '' : 's'}${split ? ` · ${split}` : ''} · seed ${seed}`;
  $('#selection-preview').innerHTML = tasks.length
    ? tasks.map((task, index) => `<div><b>${index + 1}</b><span class="task-level ${escapeHtml(task.difficulty)}">${escapeHtml(task.difficulty)}</span><code>${escapeHtml(task.taskId)}</code><p>${escapeHtml(task.description)}</p></div>`).join('')
    : '<p>No tasks match this selection.</p>';

  const models = readiness.models || {};
  const configuredModels = [models[agent], models.judge, models.classifier].filter(Boolean);
  const choices = readiness.modelChoices?.length ? [...readiness.modelChoices] : [...FALLBACK_MODEL_CHOICES];
  configuredModels.forEach(model => {
    if (!choices.some(choice => choice.id === model)) choices.unshift({id: model, label: model});
  });
  const configureModelSelect = (selector, configured) => {
    const select = $(selector);
    const needsInitialValue = !select.options.length;
    if (needsInitialValue) select.innerHTML = choices.map(choice => {
      const price = readiness.openRouterPricing?.models?.[choice.id];
      const rate = price ? ` · $${price.promptPerMillion.toFixed(2)}/M in · $${price.completionPerMillion.toFixed(2)}/M out` : '';
      return `<option value="${escapeHtml(choice.id)}">${escapeHtml(choice.label)} · ${escapeHtml(choice.id)}${escapeHtml(rate)}</option>`;
    }).join('');
    if (needsInitialValue && configured) select.value = configured;
  };
  configureModelSelect('#agent-model', models[agent]);
  configureModelSelect('#judge-model', models.judge);
  configureModelSelect('#classifier-model', models.classifier || models.judge);
  const piModelSelect = $('#pi-classifier-model');
  if (!piModelSelect.options.length) {
    piModelSelect.innerHTML = (readiness.piClassifierModels || ['gpt-5.6-sol']).map(model => `<option value="${escapeHtml(model)}">openai-codex/${escapeHtml(model)}</option>`).join('');
    piModelSelect.value = readiness.piClassifierModel || 'gpt-5.6-sol';
  }
  const engineSelect = $('#classification-engine');
  if (!engineSelect.options.length) {
    engineSelect.innerHTML = (readiness.classificationEngines || [
      {id: 'pi', label: 'Pi coding-agent · Codex only (no JEV)', available: true},
      {id: 'pi_jev', label: 'Pi coding-agent session + JEV 1.13', available: true},
      {id: 'jev', label: 'TypeSafe JEV 1.13 · direct', available: true},
      {id: 'llm', label: 'Direct chat-model classifier', available: true},
    ]).map(engine => `<option value="${escapeHtml(engine.id)}" ${engine.available === false ? 'disabled' : ''}>${escapeHtml(engine.label)}${engine.available === false ? ' · unavailable' : ''}</option>`).join('');
    engineSelect.value = readiness.classificationEngine || 'pi_jev';
  }
  const classificationEngine = engineSelect.value;
  const piOnly = classificationEngine === 'pi';
  $('#pi-classifier-model-row').hidden = !piOnly;
  $('#classifier-model-row').hidden = piOnly;
  $('#classifier-model').disabled = classificationEngine === 'jev';
  $('#classifier-model-row').classList.toggle('disabled', classificationEngine === 'jev');
  $('#classifier-model-label').textContent = classificationEngine === 'pi_jev' ? 'PI CODING AGENT MODEL' : classificationEngine === 'jev' ? 'JEV MODEL · FIXED' : 'CLASSIFIER CHAT MODEL';

  const pricing = readiness.openRouterPricing || {};
  const tokenEstimates = readiness.tokenEstimates || {};
  $('#pricing-source').textContent = pricing.error
    ? `OpenRouter pricing unavailable: ${pricing.error}`
    : pricing.fetchedAt ? `Prices pulled from OpenRouter at ${new Date(pricing.fetchedAt).toLocaleTimeString()}.` : 'Restart the dashboard to fetch current OpenRouter prices.';
  const priceFor = model => pricing.models?.[model];
  const estimateRole = (role, model) => {
    const price = priceFor(model);
    if (!price) return null;
    return tasks.reduce((total, task) => {
      const usage = tokenEstimates[role]?.[task.difficulty];
      if (!usage) return total;
      total[0] += usage.input[0] * price.promptPerToken + usage.output[0] * price.completionPerToken;
      total[1] += usage.input[1] * price.promptPerToken + usage.output[1] * price.completionPerToken;
      return total;
    }, [0, 0]);
  };
  const agentEstimate = estimateRole('agent', $('#agent-model').value);
  const judgeEstimate = estimateRole('judge', $('#judge-model').value);
  const classificationModel = classificationEngine === 'pi' ? $('#pi-classifier-model').value : $('#classifier-model').value;
  const classifierEstimate = classificationCostForCount(tasks.length, classificationModel, classificationEngine);
  const allPricesAvailable = agentEstimate && judgeEstimate && classifierEstimate;
  if (allPricesAvailable) {
    const runEstimate = [agentEstimate[0] + judgeEstimate[0], agentEstimate[1] + judgeEstimate[1]];
    $('#cost-estimate').textContent = tasks.length ? `$${runEstimate[0].toFixed(2)}–$${runEstimate[1].toFixed(2)}` : '$0.00';
    $('#cost-detail').textContent = `Agent (${ $('#agent-model').value }) $${agentEstimate[0].toFixed(2)}–$${agentEstimate[1].toFixed(2)} · WebJudge (${ $('#judge-model').value }) $${judgeEstimate[0].toFixed(2)}–$${judgeEstimate[1].toFixed(2)}`;
    $('#classification-cost').textContent = tasks.length ? formatClassificationCost(classifierEstimate) : '$0.00';
    const pipelineLabel = classificationEngine === 'pi' ? `Pi session (openai-codex/${classificationModel}) · no JEV or OpenRouter call` : classificationEngine === 'pi_jev' ? `Pi session (${classificationModel}) + ${readiness.jevModel || 'typesafe/jev-1.13'}` : classificationEngine === 'jev' ? (readiness.jevModel || 'typesafe/jev-1.13') : classificationModel;
    $('#classification-cost-detail').textContent = `Separate maximum for ${tasks.length} task${tasks.length === 1 ? '' : 's'} using ${pipelineLabel}; actual cost applies only to failed tasks you classify later.`;
  } else {
    $('#cost-estimate').textContent = 'Pricing unavailable';
    $('#classification-cost').textContent = 'Pricing unavailable';
    $('#cost-detail').textContent = pricing.error || 'Restart the dashboard to fetch current OpenRouter pricing.';
    $('#classification-cost-detail').textContent = 'Classification is never included in the run cost.';
  }
  $('#start-run').textContent = `Run ${tasks.length} task${tasks.length === 1 ? '' : 's'} with ${agentLabel}`;
  $('#start-run').disabled = !harness.ready || !tasks.length || ['running', 'stopping'].includes(state.status);
}

function updateLiveRun(state) {
  const badge = $('#run-state');
  badge.textContent = state.status === 'completed' ? 'RUN SAVED' : state.status.toUpperCase();
  badge.className = state.status;
  const activeTasks = state.activeTaskIds || [];
  $('#live-task').textContent = state.totalTasks > 1
    ? `${state.completedTasks || 0}/${state.totalTasks} complete · ${activeTasks.length ? `${activeTasks.length} active: ${activeTasks.join(', ')}` : state.taskId || 'preparing'}`
    : state.taskId || 'No active task';
  const stopButton = $('#stop-run');
  stopButton.hidden = !['running', 'stopping'].includes(state.status);
  stopButton.disabled = state.status === 'stopping';
  stopButton.textContent = state.status === 'stopping' ? 'STOPPING WORKERS…' : 'STOP RUN · SAVE CHECKPOINTS';
  const elapsedSeconds = state.startedAt ? (new Date(state.finishedAt || Date.now()).getTime() - new Date(state.startedAt).getTime()) / 1000 : 0;
  $('#live-time').textContent = state.startedAt ? `started ${new Date(state.startedAt).toLocaleTimeString()} · ${formatDuration(elapsedSeconds)} elapsed` : '—';
  const output = $('#run-output');
  const nextOutput = state.output?.length ? state.output.join('\n') : 'Waiting for a baseline run…';
  if (output.textContent !== nextOutput) {
    const wasAtBottom = output.scrollHeight - output.scrollTop - output.clientHeight <= 2;
    const previousScrollTop = output.scrollTop;
    output.textContent = nextOutput;
    output.scrollTop = wasAtBottom ? output.scrollHeight : previousScrollTop;
  }
  if (runControlData) {
    runControlData.state = state;
    $('#start-run').disabled = ['running', 'stopping'].includes(state.status) || !selectedRunTasks().length;
  }
}

let lastRunStatus = null;
async function refreshRunStatus() {
  try {
    const response = await fetch('/api/run-status', {cache: 'no-store'});
    const state = await response.json();
    updateLiveRun(state);
    const justFinished = ['completed', 'failed', 'stopped'].includes(state.status) && state.status !== lastRunStatus;
    lastRunStatus = state.status;
    if (justFinished) {
      await loadPastRuns();
      await loadStatus();
    }
  } catch (_) { /* Main status refresh displays connection failures. */ }
}

$('#past-runs').addEventListener('click', async event => {
  const resumeBatch = event.target.closest('.resume-batch');
  if (resumeBatch) {
    if (!confirm(`Resume batch ${resumeBatch.dataset.batchId} from its saved checkpoints with ${$('#run-workers').value} workers?`)) return;
    resumeBatch.disabled = true;
    resumeBatch.textContent = 'RESUMING…';
    try {
      const response = await fetch('/api/resume-batch', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({batchId: resumeBatch.dataset.batchId, workers: Number($('#run-workers').value)}),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || 'Could not resume batch');
      updateLiveRun(data);
    } catch (error) {
      resumeBatch.disabled = false;
      resumeBatch.textContent = 'RESUME FROM CHECKPOINT';
      alert(error.message);
    }
    return;
  }
  const classifyBatch = event.target.closest('.classify-batch');
  if (classifyBatch) {
    const runIds = batchRunIdsById.get(classifyBatch.dataset.batchId) || [];
    const replaceExisting = classifyBatch.dataset.reclassify === 'true';
    const failedRuns = runIds.map(id => runDataById.get(id)).filter(run => run?.passed === false && (replaceExisting || !run.classification));
    if (!failedRuns.length) return;
    const engine = $('#classification-engine').value;
    const model = engine === 'pi' ? $('#pi-classifier-model').value : $('#classifier-model').value;
    const engineLabel = $('#classification-engine option:checked').textContent;
    const cost = classificationCostForCount(failedRuns.length, model, engine);
    const costText = formatClassificationCost(cost);
    if (!confirm(`Classify ${failedRuns.length} failed task${failedRuns.length === 1 ? '' : 's'} with ${engineLabel}?\n\nEstimated classification cost: ${costText}`)) return;
    classifyBatch.disabled = true;
    try {
      for (let index = 0; index < failedRuns.length; index += 1) {
        classifyBatch.textContent = `CLASSIFYING ${index + 1}/${failedRuns.length}…`;
        const response = await fetch('/api/classify-run', {
          method: 'POST', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({runId: failedRuns[index].taskId, model, engine}),
        });
        const data = await response.json();
        if (!response.ok) throw new Error(data.error || `Classification failed for ${failedRuns[index].taskId}`);
      }
      await loadPastRuns();
    } catch (error) {
      classifyBatch.disabled = false;
      classifyBatch.textContent = 'RETRY BATCH CLASSIFICATION';
      alert(error.message);
    }
    return;
  }
  const classify = event.target.closest('.classify-run');
  if (classify) {
    classify.disabled = true;
    classify.textContent = 'CLASSIFYING…';
    fetch('/api/classify-run', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({
        runId: classify.dataset.runId,
        engine: $('#classification-engine').value,
        model: $('#classification-engine').value === 'pi' ? $('#pi-classifier-model').value : $('#classifier-model').value,
      })
    }).then(async response => {
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || 'Classification failed');
      await loadPastRuns();
    }).catch(error => {
      classify.disabled = false;
      classify.textContent = 'CLASSIFY FAILURE';
      alert(error.message);
    });
    return;
  }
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
    const { runs, batches = [], recoveryStrategies = [] } = await response.json();
    if (recoveryStrategies.length) recoveryData = recoveryStrategies;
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
    const taskCard = run => {
      const outcome = run.passed === true ? ['PASS', 'pass'] : run.passed === false ? ['FAIL', 'fail'] : ['NOT EVALUATED', 'pending'];
      const agentState = run.agentStatus === 'error' ? ['AGENT ERROR', 'fail'] : [String(run.agentStatus || 'unknown').toUpperCase(), 'pass'];
      const shots = run.stepDetails.slice(0, 15).map((step, index) => {
        const src = step.resultScreenshot || step.observedScreenshot;
        if (!src) return '';
        return `<button class="shot-trigger" type="button" data-run-id="${escapeHtml(run.taskId)}" data-step-index="${index}" aria-label="Open step ${escapeHtml(step.step)} screenshot with action overlay"><img src="${escapeHtml(src)}" loading="lazy" alt="Step ${escapeHtml(step.step)} screenshot"><span><b>STEP ${escapeHtml(step.step)}</b> VIEW WITH OVERLAY</span></button>`;
      }).join('');
      const actions = run.actions.map(action => `<li>${escapeHtml(action)}</li>`).join('');
      const classification = run.classification;
      const gptRecovery = recoveryStrategyForCause(classification?.failure_type);
      const classificationMarkup = classification
        ? `<section class="classification-card"><div><span>LLM FAILURE CLASSIFICATION</span><strong>${escapeHtml(classification.failure_type)}</strong><em>${Math.round(Number(classification.confidence || 0) * 100)}% confidence · ${escapeHtml(classification.classifier || 'classifier not recorded')}${classification.classifier_model ? ` · ${escapeHtml(classification.classifier_model)}` : ''}</em></div><p>${escapeHtml(classification.summary || 'No summary returned.')}</p><ul>${(classification.evidence || []).map(item => `<li>${escapeHtml(item)}</li>`).join('')}</ul><p><b>RECOMMENDED RESPONSE</b>${escapeHtml(classification.recommended_action || 'Review manually.')}</p>${gptRecovery ? `<p><b>CAUSE RECOVERY STRATEGY</b>${escapeHtml(gptRecovery.rule)}</p>` : ''}</section>`
        : run.passed === false ? `<button class="classify-run" data-run-id="${escapeHtml(run.taskId)}" type="button">CLASSIFY FAILURE WITH LLM</button>` : '';
      const human = run.humanAnnotation;
      const humanRecovery = recoveryStrategyForCause(human?.humanLabel);
      const humanMarkup = human ? `<section class="classification-card human-classification"><div><span>HUMAN FAILURE LABEL</span><strong>${escapeHtml(human.humanLabel)}</strong><em>GPT label: ${escapeHtml(human.originalLabel)}${human.originalLabel === human.humanLabel ? ' · AGREEMENT' : ' · DISAGREEMENT'}</em></div><p>${escapeHtml(human.evidence || 'No evidence note recorded.')}</p><ul><li>${escapeHtml(human.rootCause || 'No root cause recorded')}</li><li>Failure step: ${escapeHtml(human.failureStep || 'not recorded')}</li></ul><p><b>HUMAN-RECOMMENDED RECOVERY</b>${escapeHtml(human.recovery || 'No recovery recorded.')}</p>${humanRecovery ? `<p><b>CAUSE RECOVERY STRATEGY</b>${escapeHtml(humanRecovery.rule)}</p>` : ''}</section>` : '';
      return `<details class="run-card" id="${escapeHtml(run.taskId)}"><summary><span class="outcome ${outcome[1]}">${outcome[0]}</span><span class="run-title"><b>${escapeHtml(String(run.difficulty || 'unknown').toUpperCase())}</b> · ${escapeHtml(run.task || run.taskId)}</span><span class="run-stats">${run.steps} STEPS · ${new Date(run.updatedAt).toLocaleString()}</span><span class="review-run">INSPECT TASK <b>+</b></span></summary><div class="run-details">
        <div class="run-review-header"><div><span>FINISHED RUN</span><h3>${escapeHtml(run.task || run.taskId)}</h3><p class="run-id">${escapeHtml(run.taskId)}</p></div><div class="run-badges"><span class="outcome ${outcome[1]}">WEBJUDGE ${outcome[0]}</span><span class="outcome ${agentState[1]}">${agentState[0]}</span>${human ? `<span class="outcome human-label">HUMAN ${escapeHtml(human.humanLabel)}</span>` : ''}</div></div>
        <div class="run-proof"><div><span>AGENT</span><strong>${escapeHtml(recorded(run.agent, 'SeeAct'))} ${escapeHtml(recorded(run.agentVersion, 'version not recorded'))}</strong></div><div><span>AGENT MODEL</span><strong>${escapeHtml(recorded(run.model))}</strong></div><div><span>BASELINE METHOD</span><strong>${escapeHtml(recorded(run.baselineMethod || run.condition))}</strong></div><div><span>HEALING</span><strong>${run.healingEnabled === false ? 'OFF' : escapeHtml(recorded(run.healingEnabled))}</strong></div><div><span>EVALUATOR</span><strong>${escapeHtml(recorded(run.evaluator, 'WebJudge'))}</strong></div><div><span>JUDGE MODEL</span><strong>${escapeHtml(recorded(run.judgeModel))}</strong></div><div><span>SCHEMA</span><strong>${escapeHtml(recorded(run.schemaVersion))}</strong></div></div>
        ${run.error ? `<div class="run-warning"><strong>WHY THE AGENT STOPPED</strong><p>${escapeHtml(run.error)}</p></div>` : ''}
        ${classificationMarkup}
        ${humanMarkup}
        <p class="review-help"><strong>HOW TO REVIEW:</strong> Confirm screenshots match the actions, inspect the stopping point, then compare WebJudge’s reasoning with the visible final state. A FAIL is valid Phase 1 evidence; it does not mean the workflow failed.</p>
        <h4>1 · Trajectory screenshots</h4><div class="shot-strip">${shots || 'No screenshots saved'}</div><h4>2 · Actions taken</h4><ol class="action-list">${actions || '<li>No actions saved</li>'}</ol><h4>3 · WebJudge reasoning</h4><div class="judge-text">${escapeHtml(run.reasoning || 'No evaluation has been saved yet.')}</div></div></details>`;
    };
    const runMap = new Map(normalizedRuns.map(run => [run.taskId, run]));
    batchRunIdsById = new Map(batches.map(batch => [batch.batchId, batch.runIds || []]));
    $('#past-runs').innerHTML = batches.length ? batches.map(batch => {
      const batchRuns = (batch.runIds || []).map(id => runMap.get(id)).filter(Boolean);
      const statusTone = batch.status === 'failed' ? 'fail' : ['running', 'stopping', 'stopped'].includes(batch.status) ? 'pending' : 'pass';
      const displayStatus = batch.orphaned ? 'INTERRUPTED' : String(batch.status || 'unknown').toUpperCase();
      const label = batch.legacy ? 'Earlier individual runs' : `${batch.agent === 'browser_use' ? 'Browser Use' : batch.agent === 'mixed' ? 'Mixed harnesses' : 'SeeAct'} · ${batch.difficulty || 'all'}`;
      const batchModels = `${batch.selectionSeed ? ` · Seed: ${batch.selectionSeed}` : ''}${batch.workers ? ` · Workers: ${batch.workers}` : ''}${batch.models ? ` · Agent: ${batch.models.agent} · Judge: ${batch.models.judge}` : ''}`;
      const batchCost = formatRecordedRunCost(batch.costEstimate);
      const batchDuration = formatDuration(batch.durationSeconds);
      const unclassifiedFailures = batchRuns.filter(run => run.passed === false && !run.classification);
      const humanLabeledFailures = batchRuns.filter(run => run.passed === false && run.humanAnnotation?.humanLabel);
      const humanCounts = humanLabeledFailures.reduce((counts, run) => ({...counts, [run.humanAnnotation.humanLabel]: (counts[run.humanAnnotation.humanLabel] || 0) + 1}), {});
      const humanSummary = humanLabeledFailures.length ? `<div class="batch-human-summary"><div><span>HUMAN LABELS</span><strong>${humanLabeledFailures.length} reviewed failures</strong></div>${['Environment', 'Reasoning', 'Grounding', 'Task/Judge'].filter(label => humanCounts[label]).map(label => `<span><b>${humanCounts[label]}</b> ${escapeHtml(label)}</span>`).join('')}</div>` : '';
      const batchCauses = [...new Set(batchRuns.filter(run => run.passed === false).flatMap(run => [analyticsGptLabel(run), run.humanAnnotation?.humanLabel]).filter(Boolean))];
      const batchRecovery = batchCauses.length ? `<div class="batch-recovery-summary"><strong>RECOVERY STRATEGIES USED BY CAUSE</strong>${batchCauses.map(cause => { const strategy = recoveryStrategyForCause(cause); return strategy ? `<div><span>${escapeHtml(cause)}</span><p>${escapeHtml(strategy.rule)}</p></div>` : ''; }).join('')}</div>` : '';
      const checkpointIncomplete = batchRuns.length < (batch.totalTasks || batchRuns.length) || batchRuns.some(run => !String(run.reasoning || '').trim());
      const canResume = !batch.legacy && (batch.orphaned || !['running', 'stopping'].includes(batch.status)) && (checkpointIncomplete || batch.orphaned || ['stopped', 'failed'].includes(batch.status));
      const resumeTool = canResume ? `<div class="batch-classification checkpoint"><div><span>RESUMABLE CHECKPOINT</span><strong>Continue missing tasks or WebJudge reasoning</strong><small>Completed task checkpoints will not run again.</small></div><button class="resume-batch" data-batch-id="${escapeHtml(batch.batchId)}" type="button">RESUME FROM CHECKPOINT</button></div>` : '';
      const classificationEngine = $('#classification-engine').value;
      const classifierModel = classificationEngine === 'pi' ? $('#pi-classifier-model').value : $('#classifier-model').value;
      const classificationEngineLabel = $('#classification-engine option:checked').textContent;
      const classifierCost = classificationCostForCount(unclassifiedFailures.length, classifierModel, classificationEngine);
      const classifierCostText = formatClassificationCost(classifierCost);
      const classificationTool = unclassifiedFailures.length
        ? `<div class="batch-classification"><div><span>SEPARATE CLASSIFICATION STEP</span><strong>${unclassifiedFailures.length} failed task${unclassifiedFailures.length === 1 ? '' : 's'} ready</strong><small>${escapeHtml(classificationEngineLabel)} · estimated ${classifierCostText}</small></div><button class="classify-batch" data-batch-id="${escapeHtml(batch.batchId)}" type="button">CLASSIFY FAILED TASKS</button></div>`
        : batch.failedTasks ? `<div class="batch-classification complete"><div><span>CLASSIFICATION</span><strong>All failed tasks classified</strong><small>Use the selected pipeline to replace existing classifications.</small></div><button class="classify-batch" data-batch-id="${escapeHtml(batch.batchId)}" data-reclassify="true" type="button">RECLASSIFY FAILED TASKS</button></div>` : '';
      return `<details class="batch-card"><summary><span class="batch-icon">${batch.totalTasks || batchRuns.length}</span><span><strong>${escapeHtml(label)}</strong><small>${new Date(batch.startedAt).toLocaleString()} · ${batch.completedTasks || 0}/${batch.totalTasks || batchRuns.length} complete · TIME: ${escapeHtml(batchDuration)} · RUN COST: ${escapeHtml(batchCost)}${batch.costEstimate?.retrospective ? ' (retrospective)' : ''}${escapeHtml(batchModels)}</small></span><span class="batch-results">${batch.passedTasks || 0} PASS · ${batch.failedTasks || 0} FAIL · ${batch.classifiedFailures || 0} GPT · ${humanLabeledFailures.length} HUMAN</span><span class="outcome ${statusTone}">${escapeHtml(displayStatus)}</span></summary><div class="batch-task-list">${humanSummary}${batchRecovery}${resumeTool}${classificationTool}${batchRuns.map(taskCard).join('') || '<div class="empty-runs">Task artifacts will appear here as this batch runs.</div>'}</div></details>`;
    }).join('') : '<div class="empty-runs"><strong>No past runs yet.</strong><p>Your first batch will appear here.</p></div>';
    const requestedRunId = location.hash ? decodeURIComponent(location.hash.slice(1)) : '';
    const requestedRun = requestedRunId ? document.getElementById(requestedRunId) : null;
    if (requestedRun) {
      requestedRun.closest('.batch-card').open = true;
      requestedRun.open = true;
      requestedRun.scrollIntoView({behavior: 'smooth', block: 'start'});
    }
  } catch (error) {
    $('#past-runs').innerHTML = `<div class="error-state">Could not load past runs: ${escapeHtml(error.message)}</div>`;
  }
}

function analyticsClassification(run) {
  if (run.classification?.failure_type) return run.classification.failure_type;
  return run.passed === false ? 'Unclassified' : 'Not applicable';
}

function recoveryStrategyForCause(cause) {
  const normalized = String(cause || '').toLowerCase().replaceAll(' ', '').replace('or', '/');
  return recoveryData.find(strategy => {
    const candidate = String(strategy.cause || '').toLowerCase().replaceAll(' ', '').replace('or', '/');
    return candidate === normalized || (normalized.startsWith('task/judge') && candidate.startsWith('task/judge'));
  }) || null;
}

function renderRecoveryStrategies(runs) {
  const failedRuns = runs.filter(run => run.passed === false);
  const gptCounts = failedRuns.reduce((counts, run) => ({...counts, [analyticsGptLabel(run)]: (counts[analyticsGptLabel(run)] || 0) + 1}), {});
  const humanCounts = failedRuns.filter(run => run.humanAnnotation?.humanLabel).reduce((counts, run) => ({...counts, [run.humanAnnotation.humanLabel]: (counts[run.humanAnnotation.humanLabel] || 0) + 1}), {});
  return recoveryData.map(strategy => {
    const label = strategy.cause === 'Task or Judge' ? 'Task/Judge' : strategy.cause;
    return `<article class="recovery-strategy-card ${escapeHtml(strategy.tone || '')}"><div><span>${escapeHtml(label)}</span><small>${gptCounts[label] || 0} GPT · ${humanCounts[label] || 0} HUMAN</small></div><strong>${escapeHtml(strategy.signal || '')}</strong><p>${escapeHtml(strategy.rule || '')}</p></article>`;
  }).join('') || '<div class="analytics-empty">Recovery policy is unavailable.</div>';
}

function analyticsGptLabel(run) {
  return run.humanAnnotation?.originalLabel || analyticsClassification(run);
}

function analyticsHumanLabel(run) {
  return run.humanAnnotation?.humanLabel || 'Not annotated';
}

function failureBarsMarkup(runs, labelForRun, emptyMessage) {
  const labels = runs.map(labelForRun).filter(label => !['Not applicable', 'Not annotated'].includes(label));
  const counts = labels.reduce((result, label) => ({...result, [label]: (result[label] || 0) + 1}), {});
  const causeOrder = ['Environment', 'Reasoning', 'Grounding', 'Task/Judge', 'Unclassified'];
  const bars = causeOrder.filter(cause => counts[cause]).map(cause => {
    const count = counts[cause];
    return `<div class="failure-bar"><div><strong>${escapeHtml(cause)}</strong><span>${count}</span></div><i><b style="width:${labels.length ? count / labels.length * 100 : 0}%"></b></i></div>`;
  }).join('');
  return bars ? `${bars}<p class="failure-coverage">${labels.length} labeled failure${labels.length === 1 ? '' : 's'}</p>` : `<div class="analytics-empty">${escapeHtml(emptyMessage)}</div>`;
}

function agreementMarkup(runs) {
  const annotated = runs.filter(run => run.passed === false && run.humanAnnotation?.humanLabel && run.humanAnnotation?.originalLabel);
  if (!annotated.length) return '<div class="analytics-empty">No human annotations match the current filters.</div>';
  const labels = ['Environment', 'Reasoning', 'Grounding', 'Task/Judge'];
  const agreements = annotated.filter(run => analyticsGptLabel(run) === analyticsHumanLabel(run));
  const disagreements = annotated.filter(run => analyticsGptLabel(run) !== analyticsHumanLabel(run));
  const expected = labels.reduce((sum, label) => {
    const gpt = annotated.filter(run => analyticsGptLabel(run) === label).length;
    const human = annotated.filter(run => analyticsHumanLabel(run) === label).length;
    return sum + (gpt * human) / (annotated.length * annotated.length);
  }, 0);
  const observed = agreements.length / annotated.length;
  const kappa = expected < 1 ? (observed - expected) / (1 - expected) : 1;
  const rows = disagreements.map(run => `<a class="agreement-row" href="/?view=runs#${encodeURIComponent(run.taskId)}"><span><strong>${escapeHtml(run.task || run.benchmarkTaskId)}</strong><small>${escapeHtml(run.benchmarkTaskId)}</small></span><span class="label-change"><b>${escapeHtml(analyticsGptLabel(run))}</b><i>→</i><b>${escapeHtml(analyticsHumanLabel(run))}</b></span><span>${escapeHtml(run.humanAnnotation.rootCause || 'No root cause recorded')}</span></a>`).join('');
  return `<div class="agreement-metrics"><article><span>ANNOTATED</span><strong>${annotated.length}</strong></article><article><span>EXACT AGREEMENT</span><strong>${agreements.length}/${annotated.length}</strong><small>${(observed * 100).toFixed(1)}%</small></article><article><span>COHEN’S κ</span><strong>${kappa.toFixed(3)}</strong><small>chance-corrected</small></article><article class="disagreement"><span>DISAGREEMENTS</span><strong>${disagreements.length}</strong></article></div><div class="agreement-head"><span>TASK</span><span>GPT → HUMAN</span><span>HUMAN ROOT CAUSE</span></div>${rows || '<div class="analytics-empty">No label disagreements under the current filters.</div>'}`;
}

function populateAnalyticsFilter(selector, values, allLabel) {
  const select = $(selector);
  const previous = select.value;
  select.innerHTML = `<option value="all">${escapeHtml(allLabel)}</option>${values.map(value => `<option value="${escapeHtml(value)}">${escapeHtml(value)}</option>`).join('')}`;
  if ([...select.options].some(option => option.value === previous)) select.value = previous;
}

function renderAnalytics() {
  const model = $('#analytics-model').value;
  const harness = $('#analytics-harness').value;
  const batchId = $('#analytics-batch').value;
  const classification = $('#analytics-classification').value;
  const humanClassification = $('#analytics-human-classification').value;
  const selectedBatch = batchId === 'all' ? null : analyticsData.batches.find(batch => batch.batchId === batchId);
  const selectedRunIds = selectedBatch ? new Set(selectedBatch.runIds || []) : null;
  const runMatches = run => {
    const runHarness = String(run.agent || 'unknown');
    return (!selectedRunIds || selectedRunIds.has(run.taskId))
      && (model === 'all' || run.model === model)
      && (harness === 'all' || runHarness === harness)
      && (classification === 'all' || analyticsGptLabel(run) === classification)
      && (humanClassification === 'all' || analyticsHumanLabel(run) === humanClassification);
  };
  const filtered = analyticsData.runs.filter(runMatches);
  const passed = filtered.filter(run => run.passed === true).length;
  const failed = filtered.filter(run => run.passed === false).length;
  const pending = filtered.length - passed - failed;
  $('#analytics-total').textContent = filtered.length;
  $('#analytics-passed').textContent = passed;
  $('#analytics-failed').textContent = failed;
  $('#analytics-pending').textContent = pending;
  $('#analytics-rate').textContent = passed + failed ? `${Math.round(passed / (passed + failed) * 100)}%` : '—';

  const runMap = new Map(analyticsData.runs.map(run => [run.taskId, run]));
  const batchRows = analyticsData.batches.filter(batch => batchId === 'all' || batch.batchId === batchId).map(batch => {
    const runs = (batch.runIds || []).map(id => runMap.get(id)).filter(run => run && runMatches(run));
    if (!runs.length) return '';
    const batchPassed = runs.filter(run => run.passed === true).length;
    const batchFailed = runs.filter(run => run.passed === false).length;
    const batchPending = runs.length - batchPassed - batchFailed;
    const percent = value => `${value / runs.length * 100}%`;
    const harnessLabel = batch.agent === 'browser_use' ? 'Browser Use' : batch.agent === 'seeact' ? 'SeeAct' : 'Mixed';
    const models = [...new Set(runs.map(run => run.model).filter(Boolean))].join(', ') || 'Model not recorded';
    const batchCost = formatRecordedRunCost(batch.costEstimate);
    const batchDuration = formatDuration(batch.durationSeconds);
    return `<article class="analytics-batch-row">
      <div class="analytics-batch-meta"><strong>${escapeHtml(harnessLabel)} · ${escapeHtml(batch.difficulty || 'mixed')}</strong><small>${new Date(batch.startedAt).toLocaleString()} · ${escapeHtml(models)} · ${runs.length} filtered task${runs.length === 1 ? '' : 's'}</small><div class="analytics-batch-facts"><span>TIME <b>${escapeHtml(batchDuration)}</b></span><span>RUN COST <b>${escapeHtml(batchCost)}</b>${batch.costEstimate?.retrospective ? ' · retrospective' : ''}</span></div></div>
      <div class="outcome-bar" aria-label="${batchPassed} successful, ${batchFailed} failed, ${batchPending} pending"><i class="pass" style="width:${percent(batchPassed)}"></i><i class="fail" style="width:${percent(batchFailed)}"></i><i class="pending" style="width:${percent(batchPending)}"></i></div>
      <div class="outcome-legend"><span class="pass">${batchPassed} SUCCESS</span><span class="fail">${batchFailed} FAIL</span><span>${batchPending} PENDING</span></div>
    </article>`;
  }).join('');
  $('#analytics-batches').innerHTML = batchRows || '<div class="analytics-empty">No run batches match these filters.</div>';

  const failedRuns = filtered.filter(run => run.passed === false);
  $('#analytics-gpt-failures').innerHTML = failureBarsMarkup(failedRuns, analyticsGptLabel, 'No GPT-labeled failures match these filters.');
  $('#analytics-human-failures').innerHTML = failureBarsMarkup(failedRuns, analyticsHumanLabel, 'No human-labeled failures match these filters.');
  $('#analytics-agreement').innerHTML = agreementMarkup(filtered);
  $('#analytics-recovery-strategies').innerHTML = renderRecoveryStrategies(filtered);

  $('#analytics-tasks').innerHTML = filtered.length ? `<div class="analytics-task-head"><span>OUTCOME</span><span>TASK</span><span>HARNESS / MODEL</span><span>GPT LABEL</span><span>HUMAN LABEL</span></div>${filtered.map(run => {
    const outcome = run.passed === true ? ['PASS', 'pass'] : run.passed === false ? ['FAIL', 'fail'] : ['PENDING', 'pending'];
    return `<a class="analytics-task-row" href="/?view=runs#${encodeURIComponent(run.taskId)}"><span class="outcome ${outcome[1]}">${outcome[0]}</span><span><strong>${escapeHtml(run.task || run.taskId)}</strong><small>${escapeHtml(String(run.difficulty || 'unknown').toUpperCase())} · ${escapeHtml(run.taskId)}</small></span><span><strong>${escapeHtml(run.agent || 'unknown')}</strong><small>${escapeHtml(run.model || 'model not recorded')}</small></span><span>${escapeHtml(analyticsGptLabel(run))}</span><span>${escapeHtml(analyticsHumanLabel(run))}</span></a>`;
  }).join('')}` : '<div class="analytics-empty">No task results match these filters.</div>';
}

async function loadAnalytics() {
  try {
    const response = await fetch('/api/runs', {cache: 'no-store'});
    if (!response.ok) throw new Error(`Server returned ${response.status}`);
    analyticsData = await response.json();
    if (analyticsData.recoveryStrategies?.length) recoveryData = analyticsData.recoveryStrategies;
    populateAnalyticsFilter('#analytics-model', [...new Set(analyticsData.runs.map(run => run.model).filter(Boolean))].sort(), 'All models');
    populateAnalyticsFilter('#analytics-harness', [...new Set(analyticsData.runs.map(run => String(run.agent || 'unknown')))].sort(), 'All harnesses');
    const batchSelect = $('#analytics-batch');
    const previousBatch = batchSelect.value;
    batchSelect.innerHTML = '<option value="all">All run batches</option>' + analyticsData.batches.map(batch => {
      const harnessLabel = batch.agent === 'browser_use' ? 'Browser Use' : batch.agent === 'seeact' ? 'SeeAct' : 'Mixed';
      const started = batch.startedAt ? new Date(batch.startedAt).toLocaleString() : 'date unavailable';
      const count = (batch.runIds || []).length;
      return `<option value="${escapeHtml(batch.batchId)}">${escapeHtml(harnessLabel)} · ${escapeHtml(started)} · ${count} task${count === 1 ? '' : 's'} · ${escapeHtml(batch.batchId)}</option>`;
    }).join('');
    if ([...batchSelect.options].some(option => option.value === previousBatch)) batchSelect.value = previousBatch;
    populateAnalyticsFilter('#analytics-classification', [...new Set(analyticsData.runs.map(analyticsGptLabel).filter(value => value !== 'Not applicable'))].sort(), 'All GPT labels');
    populateAnalyticsFilter('#analytics-human-classification', [...new Set(analyticsData.runs.map(analyticsHumanLabel).filter(value => value !== 'Not annotated'))].sort(), 'All human labels');
    renderAnalytics();
  } catch (error) {
    $('#analytics-batches').innerHTML = `<div class="error-state">Could not load run visualization: ${escapeHtml(error.message)}</div>`;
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
    if (currentView === 'runs') await loadPastRuns();
  } catch (error) {
    $('#phases').innerHTML = `<div class="error-state">Dashboard data unavailable: ${escapeHtml(error.message)}</div>`;
    $('#updated').textContent = 'connection lost';
  } finally {
    button.disabled = false;
  }
}

$('#start-run').addEventListener('click', async () => {
  const agent = $('#run-agent').value;
  const tasks = selectedRunTasks();
  const agentLabel = agent === 'browser_use' ? 'Browser Use' : 'SeeAct';
  const cost = $('#cost-estimate').textContent;
  const costBreakdown = $('#cost-detail').textContent;
  const groups = $('#selection-summary').textContent;
  if (!tasks.length || !confirm(`Run ${groups} with ${agentLabel}?\n\nEstimated Agent + WebJudge cost: ${cost}\n${costBreakdown}\n\nThis estimate will be recorded with the run batch. Failure classification is separate and will not run now.`)) return;
  $('#start-run').disabled = true;
  try {
    const response = await fetch('/api/start-run', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({
        agent,
        seed: $('#run-seed').value.trim() || '42',
        taskIds: tasks.map(task => task.taskId),
        models: {
          agent: $('#agent-model').value,
          judge: $('#judge-model').value,
          classifier: $('#classifier-model').value,
        },
        resume: $('#run-resume').checked,
        workers: Number($('#run-workers').value),
        classify: false,
      })
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || 'Could not start run');
    updateLiveRun(data);
  } catch (error) { alert(error.message); }
});

$('#stop-run').addEventListener('click', async event => {
  if (!confirm('Stop all active workers? Completed task and WebJudge checkpoints will be preserved.')) return;
  event.currentTarget.disabled = true;
  try {
    const response = await fetch('/api/stop-run', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: '{}'});
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || 'Could not stop run');
    updateLiveRun(data);
  } catch (error) {
    event.currentTarget.disabled = false;
    alert(error.message);
  }
});

['#run-agent', '#run-resume', '#run-workers'].forEach(selector => {
  $(selector).addEventListener('change', refreshRunSelectionUI);
});
document.querySelectorAll('#agent-model, #judge-model, #classifier-model, #pi-classifier-model, #classification-engine').forEach(control => {
  control.addEventListener('change', refreshRunSelectionUI);
});

$('#save-model-defaults').addEventListener('click', async event => {
  const button = event.currentTarget;
  button.disabled = true;
  try {
    const response = await fetch('/api/model-defaults', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({
        agent: $('#agent-model').value,
        judge: $('#judge-model').value,
        classifier: $('#classifier-model').value,
        classificationEngine: $('#classification-engine').value,
        piClassifierModel: $('#pi-classifier-model').value,
      }),
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || 'Could not save model defaults');
    button.textContent = 'DEFAULTS SAVED';
    setTimeout(() => { button.textContent = 'SAVE AS DEFAULTS'; }, 1400);
  } catch (error) {
    alert(error.message);
  } finally {
    button.disabled = false;
  }
});

$('#pilot-preset').addEventListener('click', () => applyTaskSelection(Object.fromEntries(['easy', 'medium', 'hard'].map(level => [level, {enabled: true, count: '2'}])), 'pilot'));
$('#all-tasks-preset').addEventListener('click', () => applyTaskSelection(Object.fromEntries(['easy', 'medium', 'hard'].map(level => [level, {enabled: true, count: 'all'}])), 'all'));
$('#human-failures-preset').addEventListener('click', () => applyTaskSelection(BUILTIN_TASK_DEFAULT.selection, 'human_failures'));
$('#save-task-default').addEventListener('click', event => {
  const selection = currentTaskSelection();
  const name = activeTaskPreset === 'human_failures' ? 'HUMAN FAILURES 40' : activeTaskPreset === 'pilot' ? 'PILOT' : activeTaskPreset === 'all' ? 'ALL 90' : 'CUSTOM';
  const seed = $('#run-seed').value.trim() || '42';
  const agent = $('#run-agent').value;
  localStorage.setItem(TASK_DEFAULT_KEY, JSON.stringify({name, preset: activeTaskPreset, selection, seed, agent}));
  $('#task-default-label').textContent = `DEFAULT: ${name} · ${agent === 'browser_use' ? 'BROWSER USE' : 'SEEACT'} · SEED ${seed}`;
  const button = event.currentTarget;
  button.textContent = 'DEFAULT SAVED';
  setTimeout(() => { button.textContent = 'SAVE CURRENT AS DEFAULT'; }, 1400);
});

$('#run-seed').addEventListener('input', refreshRunSelectionUI);

document.querySelectorAll('.run-level, .run-level-count').forEach(control => {
  control.addEventListener('change', event => {
    activeTaskPreset = 'custom';
    if (event.target.classList.contains('run-level-count')) {
      $(`.run-level[data-level="${event.target.dataset.level}"]`).checked = true;
    }
    updateTaskPresetState();
    refreshRunSelectionUI();
  });
});

$('#expand-runs').addEventListener('click', () => {
  document.querySelectorAll('#past-runs .batch-card, #past-runs .run-card').forEach(details => { details.open = true; });
});
$('#collapse-runs').addEventListener('click', () => {
  document.querySelectorAll('#past-runs .batch-card, #past-runs .run-card').forEach(details => { details.open = false; });
});

['#analytics-model', '#analytics-harness', '#analytics-batch', '#analytics-classification', '#analytics-human-classification'].forEach(selector => {
  $(selector).addEventListener('change', renderAnalytics);
});
$('#analytics-reset').addEventListener('click', () => {
  ['#analytics-model', '#analytics-harness', '#analytics-batch', '#analytics-classification', '#analytics-human-classification'].forEach(selector => { $(selector).value = 'all'; });
  renderAnalytics();
});

const requestedView = new URLSearchParams(location.search).get('view');
let currentView = ['runs', 'analytics'].includes(requestedView) ? requestedView : 'overview';
function setView(view, updateHistory = true) {
  currentView = ['runs', 'analytics'].includes(view) ? view : 'overview';
  document.body.classList.toggle('runs-mode', currentView === 'runs');
  document.body.classList.toggle('analytics-mode', currentView === 'analytics');
  document.body.classList.toggle('overview-mode', currentView === 'overview');
  if (updateHistory) history.pushState({view: currentView}, '', currentView === 'overview' ? '/' : `/?view=${currentView}`);
  if (currentView === 'runs') {
    loadPastRuns();
    refreshRunStatus();
  } else if (currentView === 'analytics') {
    loadAnalytics();
  }
  window.scrollTo({top: 0, behavior: 'smooth'});
}

document.querySelectorAll('[data-view]').forEach(link => link.addEventListener('click', event => {
  event.preventDefault();
  setView(link.dataset.view);
}));
window.addEventListener('popstate', () => setView(new URLSearchParams(location.search).get('view') || 'overview', false));
restoreTaskDefault();
setView(currentView, false);
$('#refresh').addEventListener('click', loadStatus);
loadStatus();
setInterval(loadStatus, 30 * 60 * 1000);
// Poll only the lightweight live state. Past-run cards refresh once when a run
// finishes, so expanded inspectors and scroll position are no longer replaced.
setInterval(() => { if (currentView === 'runs') refreshRunStatus(); }, 2000);
