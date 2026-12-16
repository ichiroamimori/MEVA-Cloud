(() => {
  const $ = id => document.getElementById(id);
  const capsule = new URLSearchParams(location.search).get('capsule');
  const url = '/api/capsule-delivery/' + encodeURIComponent(capsule || '');
  const status = $('export-status');
  const resultSelect = $('motion-result');
  const button = $('export-button');
  let results = [];
  let zipName;

  function addAsset(type, filename, number) {
    const row = document.createElement('li');
    const heading = document.createElement('strong');
    const label = document.createElement('span');
    const name = document.createElement('span');
    const kind = document.createElement('span');
    label.dataset.i18n = 'media.' + type;
    const suffix = filename.slice(filename.lastIndexOf('_') + 1, filename.lastIndexOf('.'));
    label.textContent = suffix.replace(/\d+$/, '').replace(/([a-z])([A-Z])/g, '$1 $2');
    heading.append(label);
    if (number != null) heading.append(' ' + number);
    const descriptionType = type.replace(/_(right|left)$/, '');
    if (type !== 'metadata') heading.dataset.i18nTitle = 'media.descriptions.' + descriptionType;
    name.textContent = filename;
    name.className = 'delivery-hint';
    kind.textContent = filename.split('.').at(-1).toUpperCase();
    kind.className = 'delivery-format';
    row.append(heading, name, kind);
    $('export-assets').append(row);
  }

  function timestamp(seconds) {
    return String(Math.floor(seconds / 60)).padStart(2, '0') + ':' + (seconds % 60).toFixed(3).padStart(6, '0');
  }

  async function load() {
    if (!capsule) throw new Error('Capsuleを選択してください。');
    const response = await fetch(url);
    const context = await response.json();
    if (!response.ok) throw new Error(context.detail || response.statusText);
    const robot = context.target_robot;
    zipName = context.zip_name;
    if (robot) $('target-robot').textContent = `${robot.name} / ${robot.variant_name}`;
    const timeline = context.timeline;
    $('capsule-status').textContent = context.synchronized ? 'Synchronized' : context.legacy_meva ? 'MEVA only' : 'Not synchronized';
    if (timeline) {
      $('capsule-rate').textContent = `${timeline.sampling_rate_hz} fps`;
      $('capsule-range').textContent = '00:00.000 – ' + timestamp(timeline.duration_seconds);
      $('capsule-frames').textContent = timeline.frame_count.toLocaleString();
    }
    results = robot ? context.results : [];
    $('motion-output').hidden = !results.length;
    $('motion-name').textContent = context.motion_name;
    results.forEach((result, index) => {
      const stage = result.stage === 'main' ? 'Main' : 'Post';
      const option = new Option(`${stage} ${result.result_id} · ${result.input_fps} fps`, String(index));
      option.title = result.note || '';
      resultSelect.add(option);
    });
    for (const asset of context.assets) {
      addAsset(asset.type, asset.name, asset.number);
    }
    if (results.length) addAsset('metadata', context.metadata_name);
    window.MevaI18n.ready.then(() => window.MevaI18n.apply($('export-assets')), () => {});
    resultSelect.disabled = results.length === 0;
    button.disabled = !robot || !results.length || Boolean(context.asset_error) || !(context.synchronized || context.legacy_meva);
    if (context.asset_error) status.textContent = context.asset_error;
    else if (!robot) status.textContent = 'リターゲットを実行するとTARGET ROBOTが確定します。';
    else if (!results.length) status.textContent = '書き出せるリターゲット結果がありません。';
  }

  button.addEventListener('click', async () => {
    const result = results[Number(resultSelect.value)];
    if (!result || button.disabled) return;
    const params = new URLSearchParams({stage: result.stage, run_id: result.run_id, main_id: result.main_id, post_id: result.post_id});
    const download = `${url}/zip?${params}`;
    const suggestedName = zipName;
    if (!window.showSaveFilePicker) {
      const link = document.createElement('a');
      link.href = download;
      link.download = suggestedName;
      link.click();
      return;
    }
    button.disabled = true;
    try {
      const handle = await window.showSaveFilePicker({suggestedName, types: [{description: 'ZIP', accept: {'application/zip': ['.zip']}}]});
      status.textContent = 'ZIPを準備しています…';
      const response = await fetch(download);
      if (!response.ok) throw new Error((await response.json()).detail || response.statusText);
      await response.body.pipeTo(await handle.createWritable());
      status.textContent = `${handle.name} を保存しました。`;
    } catch (error) {
      status.textContent = error.name === 'AbortError' ? '' : error.message;
    } finally {
      button.disabled = false;
    }
  });
  load().catch(error => { status.textContent = error.message; });
})();
