(() => {
  const $ = id => document.getElementById(id);
  const capsule = new URLSearchParams(location.search).get('capsule');
  if (!capsule) return;
  const url = '/api/capsule-delivery/' + encodeURIComponent(capsule);
  const form = $('quick-retarget');
  const robot = $('quick-robot');
  const rate = $('quick-fps');
  const status = $('quick-status');
  const start = $('quick-start');
  const cancel = $('quick-cancel');
  let context, catalog, pending;

  async function json(path, options) {
    const response = await fetch(path, options);
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail?.message || (typeof data.detail === 'string' ? data.detail : response.statusText));
    return data;
  }

  function updateRange() {
    const timeline = context?.retarget_timeline;
    const count = timeline && Math.ceil(timeline.frame_count * rate.valueAsNumber / timeline.sampling_rate_hz - 1e-12);
    $('quick-end-frame').value = rate.validity.valid && Number.isSafeInteger(count) && count > 0 ? String(count - 1) : '—';
  }

  function renderResults(results) {
    $('quick-empty').hidden = results.length > 0;
    $('quick-results').hidden = results.length === 0;
    const robotNames = new Map(Array.from(robot.options, option => [option.dataset.variantId, option.textContent]));
    $('quick-results-body').replaceChildren(...results.map(result => {
      const row = document.createElement('tr');
      const robotName = robotNames.get(result.robot_variant) || context.target_robot?.name || result.robot_variant;
      for (const [index, value] of [robotName, result.stage === 'main' ? 'Main' : 'Post', result.result_id, `${result.input_fps} fps`, result.note || '—'].entries()) {
        const cell = row.insertCell();
        if (index === 4) {
          const note = document.createElement('div');
          note.className = 'main-result-note';
          note.textContent = value;
          cell.append(note);
        } else {
          cell.textContent = value;
          if (index === 2 && result.stage === 'post') {
            const parent = document.createElement('small');
            parent.textContent = `Main ${result.main_id}`;
            cell.append(parent);
          }
        }
      }
      return row;
    }));
  }

  async function refresh(first = false) {
    context = await json(url);
    window.dispatchEvent(new CustomEvent('meva:delivery-context', {detail: context}));
    const available = MevaRobotCatalog.render(robot, catalog, context.target_robot?.variant);
    const timeline = context.retarget_timeline;
    if (first && timeline) rate.value = Math.max(1, Math.round(timeline.sampling_rate_hz));
    rate.disabled = !timeline;
    start.disabled = !available || !timeline;
    updateRange();
    renderResults(context.results);
    return context.quick_job;
  }

  async function track(job) {
    pending = job.job_id;
    start.disabled = true;
    robot.disabled = true;
    rate.disabled = true;
    cancel.hidden = false;
    try {
      while (['queued', 'running', 'cancelling'].includes(job.status)) {
        status.textContent = job.message;
        await new Promise(resolve => setTimeout(resolve, 700));
        job = await json('/api/retarget/job/' + encodeURIComponent(pending));
      }
      status.textContent = job.message;
    } finally {
      pending = null;
      cancel.hidden = true;
      await refresh();
    }
  }

  rate.addEventListener('input', updateRange);
  cancel.addEventListener('click', async () => {
    if (!pending) return;
    try { await json('/api/retarget/job/' + encodeURIComponent(pending) + '/cancel', {method: 'POST'}); }
    catch (error) { status.textContent = error.message; }
  });
  form.addEventListener('submit', async event => {
    event.preventDefault();
    if (start.disabled) return;
    const selected = robot.selectedOptions[0];
    if (!selected?.dataset.variantId) return;
    start.disabled = true;
    status.textContent = 'Starting…';
    try {
      const request = {
        robot_variant: selected.dataset.variantId, calculation_fps: rate.valueAsNumber,
        request_id: Array.from(crypto.getRandomValues(new Uint8Array(16)), byte => byte.toString(16).padStart(2, '0')).join(''),
        backend: document.querySelector('[name="computeBackend"]:checked')?.value || null,
      };
      const job = await json(url + '/retarget', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(request)});
      await track(job);
    } catch (error) {
      status.textContent = error.message;
      if (!pending) start.disabled = !context?.retarget_timeline;
    }
  });

  (async () => {
    catalog = await MevaRobotCatalog.load();
    const job = await refresh(true);
    if (job && ['queued', 'running', 'cancelling'].includes(job.status)) await track(job);
    else status.textContent = job?.message || (context.retarget_timeline ? 'Ready' : context.retarget_error || 'MEVAデータを追加するか、Capsuleを同期してください。');
  })().catch(error => { status.textContent = error.message; });
})();
