/* Video export uses persisted server jobs; closing the dialog does not cancel. */
(() => {
  const dialog = document.createElement("dialog");
  dialog.className = "video-export";
  dialog.setAttribute("aria-labelledby", "veTitle");
  dialog.innerHTML = `
    <header><h2 id="veTitle">Video export</h2><button class="btn" type="button" id="veClose" aria-label="動画出力を閉じる">閉じる</button></header>
    <p id="veContext"></p>
    <form id="veForm">
      <fieldset id="veFields" disabled>
        <label>Stage<select id="veStage"><option value="primary">Primary</option><option value="main">Main</option><option value="post">Post</option></select></label>
        <label>Result ID<select id="veResult" required></select></label>
        <label>Start frame<input id="veStart" type="number" min="0" step="1" value="0" required></label>
        <label>End frame（含む）<input id="veEnd" type="number" min="0" step="1" required></label>
        <label>出力FPS<input id="veFps" type="text" value="30" required placeholder="30 または 30000/1001"></label>
        <label>解像度<select id="veResolution"><option value="1080p">1080p · 1920 × 1080</option><option value="720p">720p · 1280 × 720</option></select></label>
        <label class="ve-wide">カメラ<select id="veCamera"><option value="follow_xy">XY追随 · 斜めから</option><option value="world_fixed">World fixed · 固定</option></select></label>
      </fieldset>
      <p id="veTiming">完成済みの結果を読み込んでいます。</p>
      <p>フレームは選択した結果の0始まりです。FPSを変えても元の動作時間を維持します。<br>MP4・音声なし。画面を閉じても生成は続きます。</p>
      <progress id="veProgress" max="1" value="0" hidden aria-label="動画生成の進捗"></progress>
      <p id="veStatus" role="status" aria-live="polite"></p>
      <p id="veError" class="ve-error" role="alert" hidden></p>
      <footer>
        <a id="veDownload" class="btn" hidden download>Download MP4</a>
        <button id="veCancel" class="btn" type="button" hidden>Cancel</button>
        <button id="veSubmit" class="btn" type="submit" disabled>VIDEO EXPORT</button>
      </footer>
    </form>`;
  document.body.append(dialog);
  const el = id => dialog.querySelector(`#ve${id}`);
  const activeStates = new Set(["queued", "running", "cancelling"]);
  let sources = [], context = null, job = null, pending = null, busy = false, epoch = 0, timer;
  let storageKey = "";

  function error(message = "") {
    el("Error").textContent = message;
    el("Error").hidden = !message;
  }
  async function json(url, options) {
    const response = await fetch(url, {cache: "no-store", ...options});
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      const failure = new Error(typeof data.detail === "string" ? data.detail : `処理に失敗しました (${response.status})`);
      failure.status = response.status;
      throw failure;
    }
    return data;
  }
  function save(value) {
    try { if (value) localStorage.setItem(storageKey, JSON.stringify(value)); else localStorage.removeItem(storageKey); } catch {}
  }
  function selected() { return el("Result").value === "" ? undefined : sources[Number(el("Result").value)]; }
  function fpsValue() {
    const match = el("Fps").value.trim().match(/^(\d+(?:\.\d+)?)(?:\/(\d+))?$/);
    return match ? Number(match[1]) / Number(match[2] || 1) : NaN;
  }
  function timing() {
    const source = selected(), start = Number(el("Start").value), end = Number(el("End").value), fps = fpsValue();
    const valid = source && el("Start").value !== "" && el("End").value !== "" &&
      Number.isInteger(start) && Number.isInteger(end) && start >= 0 && end >= start && end < source.frame_count &&
      Number.isFinite(fps) && fps >= 1 && fps <= 120;
    el("Submit").disabled = busy || (!pending && !valid);
    if (!source) el("Timing").textContent = "出力可能な完成済み結果がありません。";
    else if (!valid) el("Timing").textContent = `範囲は0〜${source.frame_count - 1}、FPSは1〜120で指定してください。`;
    else {
      const duration = (end - start + 1) / source.input_fps;
      const frames = Math.ceil(duration * fps - 1e-10);
      el("Timing").textContent = `元データ ${source.input_fps} fps / ${source.frame_count} frames · 出力 約${(frames / fps).toFixed(3)}秒 / ${frames} frames`;
    }
  }
  function setBusy(value) {
    busy = value;
    el("Fields").disabled = value || Boolean(pending) || !sources.length;
    el("Cancel").hidden = !value || !job;
    el("Cancel").disabled = job?.status === "cancelling";
    timing();
  }
  function resultChanged() {
    const source = selected();
    el("Start").value = "0";
    el("End").value = source ? String(source.frame_count - 1) : "";
    el("Start").max = el("End").max = source ? String(source.frame_count - 1) : "0";
    timing();
  }
  function chooseStage(preferred) {
    el("Result").replaceChildren();
    sources.forEach((source, index) => {
      if (source.stage !== el("Stage").value) return;
      el("Result").add(new Option(source.result_id, String(index)));
    });
    const match = sources.findIndex(source => source.stage === el("Stage").value &&
      source.run_id === preferred?.run_id && source.main_id === preferred?.main_id && source.post_id === preferred?.post_id);
    if (match >= 0) el("Result").value = String(match);
    resultChanged();
  }
  function showJob(value) {
    const first = job?.job_id !== value.job_id;
    job = value;
    pending = null;
    if (first && value.request && value.status !== "done") restoreSettings(value.request);
    save({job_id: value.job_id});
    el("Progress").hidden = false;
    el("Progress").value = Number(value.progress) || 0;
    const stage = value.request?.stage || "";
    const result = value.request?.post_id !== "new" && stage === "post" ? value.request.post_id :
      stage === "main" ? value.request.main_id : value.request?.run_id;
    el("Status").textContent = `${stage.toUpperCase()} ${result || ""} · ${value.message || value.status}`;
    error(value.error || "");
    el("Submit").textContent = ["failed", "cancelled"].includes(value.status) ? "Retry" : "VIDEO EXPORT";
    el("Download").hidden = !(value.status === "done" && value.download_url);
    if (!el("Download").hidden) el("Download").href = value.download_url;
    setBusy(activeStates.has(value.status));
  }
  function restoreSettings(request) {
    el("Stage").value = request.stage;
    chooseStage(request);
    el("Start").value = request.start_frame;
    el("End").value = request.end_frame;
    el("Fps").value = request.fps;
    el("Resolution").value = request.resolution;
    el("Camera").value = request.camera;
  }
  function poll(id, currentEpoch) {
    clearTimeout(timer);
    timer = setTimeout(async () => {
      if (currentEpoch !== epoch) return;
      try {
        const value = await json(`/api/retarget/job/${encodeURIComponent(id)}`);
        if (currentEpoch !== epoch) return;
        showJob(value);
        if (activeStates.has(value.status)) poll(id, currentEpoch);
      } catch (err) {
        if (currentEpoch !== epoch) return;
        if (err.status === 404) {
          job = null; save(null); setBusy(false);
          error("Jobが見つかりません。保存期間が過ぎている場合は再生成してください。");
        } else {
          error("進捗を取得できません。接続の回復後に再確認します。");
          poll(id, currentEpoch);
        }
      }
    }, 1000);
  }
  el("Close").addEventListener("click", () => dialog.close());
  dialog.addEventListener("keydown", event => { if (event.key === "Escape") event.stopPropagation(); });
  el("Stage").addEventListener("change", () => chooseStage());
  el("Result").addEventListener("change", resultChanged);
  for (const id of ["Start", "End", "Fps"]) el(id).addEventListener("input", timing);
  el("Cancel").addEventListener("click", async () => {
    if (!job) return;
    const id = job.job_id, currentEpoch = epoch;
    el("Cancel").disabled = true;
    try {
      const value = await json(`/api/retarget/job/${encodeURIComponent(id)}/cancel`, {method: "POST"});
      if (currentEpoch !== epoch) return;
      showJob(value);
      if (activeStates.has(value.status)) poll(id, currentEpoch);
    } catch (err) { if (currentEpoch === epoch) { error(err.message); el("Cancel").disabled = false; } }
  });
  el("Form").addEventListener("submit", async event => {
    event.preventDefault();
    if (busy || el("Submit").disabled) return;
    const source = selected(), currentEpoch = epoch;
    const request = pending || {
      capsule_id: context.capsule_id, robot_variant: context.robot_variant, stage: source.stage,
      run_id: source.run_id, main_id: source.main_id, post_id: source.post_id,
      start_frame: Number(el("Start").value), end_frame: Number(el("End").value), fps: el("Fps").value.trim(),
      resolution: el("Resolution").value, camera: el("Camera").value,
      request_id: crypto.randomUUID().replaceAll("-", ""),
    };
    pending = request; job = null; save({pending: request});
    error(); setBusy(true); el("Download").hidden = true;
    el("Status").textContent = "動画生成を開始しています…";
    try {
      const value = await json("/api/retarget/video/jobs", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(request)});
      if (currentEpoch !== epoch) return;
      showJob(value);
      if (activeStates.has(value.status)) poll(value.job_id, currentEpoch);
    } catch (err) {
      if (currentEpoch !== epoch) return;
      if (err.status && err.status < 500) { pending = null; save(null); }
      setBusy(false); error(err.message);
      el("Status").textContent = pending ? "開始結果を確認できません。Retryで同じ要求を確認できます。" : "設定を確認して再実行してください。";
      el("Submit").textContent = "Retry";
    }
  });
  window.openVideoExport = async selection => {
    const currentEpoch = ++epoch;
    clearTimeout(timer);
    context = selection; job = null; pending = null; sources = [];
    storageKey = `mevaCloud.videoExport.${selection.capsule_id}.${selection.robot_variant}`;
    el("Context").textContent = `Capsule ${selection.capsule_id} · ${selection.robot_variant}`;
    el("Status").textContent = "完成済みの結果を読み込んでいます…";
    el("Download").hidden = el("Progress").hidden = true;
    el("Submit").textContent = "VIDEO EXPORT";
    error(); setBusy(true);
    if (!dialog.open) dialog.showModal();
    try {
      const query = new URLSearchParams({capsule_id: selection.capsule_id, robot_variant: selection.robot_variant});
      const data = await json(`/api/retarget/video/sources?${query}`);
      if (currentEpoch !== epoch) return;
      sources = data.sources;
      for (const option of el("Stage").options) option.disabled = !sources.some(s => s.stage === option.value);
      el("Stage").value = sources.some(s => s.stage === selection.stage) ? selection.stage : (sources[0]?.stage || "primary");
      chooseStage(selection);
      el("Status").textContent = data.unavailable_count ? "未完成・旧形式など、動画出力に必要なデータがない結果は一覧に含みません。" : "";
      setBusy(false);
      let saved;
      try { saved = JSON.parse(localStorage.getItem(storageKey)); } catch {}
      if (saved?.pending) {
        pending = saved.pending;
        restoreSettings(pending);
        setBusy(false);
        el("Status").textContent = "前回の開始結果が未確認です。Retryで同じ要求を確認できます。";
        el("Submit").textContent = "Retry";
      }
      if (saved?.job_id) {
        const value = await json(`/api/retarget/job/${encodeURIComponent(saved.job_id)}`);
        if (currentEpoch !== epoch) return;
        showJob(value);
        if (activeStates.has(value.status)) poll(value.job_id, currentEpoch);
      }
    } catch (err) {
      if (currentEpoch !== epoch) return;
      if (err.status === 404) save(null);
      error(err.message); setBusy(false);
    }
  };
})();
