// Injected inside the existing Retarget closure on the isolated preview server.
// Reuses its mapping renderer, selectors, weights and config application.
(async () => {
  const bar = document.createElement('section');
  bar.className = 'panel'; bar.style.cssText = 'position:sticky;top:0;z-index:100;background:#fff;margin:12px;padding:16px';
  const title = document.createElement('strong');
  const message = document.createElement('span'); message.setAttribute('role', 'status');
  const save = document.createElement('button'); save.className = 'btn primary'; save.disabled = true;
  const back = document.createElement('a'); back.href = '/'; back.textContent = 'Robot Management'; back.style.margin = '0 16px';
  bar.append(title, back, save, message); document.body.prepend(bar);
  const en = () => (localStorage.getItem('mevaCloud.language') || 'en') !== 'ja';
  let editVersion = 0;
  function language() {
    title.textContent = en() ? 'G1 candidate · Mapping / Offset (unapproved)' : '候補G1 · 対応付け／Offset（未承認）';
    save.textContent = en() ? 'Save mapping & recalculate Offset' : '対応付けを保存してOffsetを再計算';
  }
  language(); window.addEventListener('meva:language-changed', language);
  const review = document.createElement('details'); review.hidden = true;
  message.textContent = en() ? ' Loading candidate…' : ' 候補を読み込んでいます…';
  bar.append(review);
  function showOffsets(rows) {
    review.hidden = false;
    review.replaceChildren();
    const summary = document.createElement('summary'); summary.textContent = 'Offset · WXYZ · ' + (en() ? 'unapproved' : '未承認');
    const table = document.createElement('table'); table.style.cssText = 'width:100%;font-size:12px';
    for (const row of rows || []) {
      const tr = document.createElement('tr');
      for (const value of [row.source, row.target, row.mode, row.quaternion_wxyz.map(n=>Number(n).toFixed(6)).join(', ')]) {
        const td = document.createElement('td'); td.textContent = value; tr.append(td);
      }
      table.append(tr);
    }
    review.append(summary, table);
  }
  try {
    const response = await fetch('/api/preview/meva', {cache:'no-store'});
    const data = await response.json(); if (!response.ok) throw new Error(JSON.stringify(data.detail));
    loadedConfig = deepClone(data.config); workingConfig = deepClone(data.config);
    setupModelDrivenUi(data.robot_model); applyConfig(data.config, {updateBaseline:true});
    showOffsets(data.offset_review);
    // Hide controls whose actions depend on a Capsule or solver job.
    document.querySelector('#dataListBtn')?.closest('section')?.setAttribute('hidden','');
    document.querySelector('#primaryRunNote')?.closest('.run-note')?.setAttribute('hidden','');
    const viewer = document.createElement('a');
    viewer.textContent = 'MuJoCo Viewer ↗'; viewer.target = '_blank'; viewer.rel = 'noopener'; viewer.style.margin = '0 12px';
    viewer.href = '/robot-viewer/?' + new URLSearchParams({manufacturer:data.config.robot.manufacturer,robot_id:data.config.robot.model,robot_variant:data.config.robot.variant});
    bar.insertBefore(viewer, message);
    save.disabled = false;
    message.textContent = en() ? ' Edit the mapping below. No motion is loaded.' : ' 下の対応付けを編集できます。動作データは未選択です。';
    save.onclick = async () => {
      save.disabled = true;
      const savingVersion = editVersion;
      try {
        const mappings = editableRows().map(mappingForRow).filter(Boolean);
        const response = await fetch('/api/preview/meva/save', {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({mappings})});
        const result = await response.json(); if (!response.ok) throw new Error(JSON.stringify(result.detail));
        message.textContent = `${result.mapping_count} mappings · ${result.revision} · ${en() ? 'Saved / unapproved' : '保存済み／未承認'}`;
        if (editVersion === savingVersion) showOffsets(result.offset_review);
        else message.textContent = en() ? 'Earlier snapshot saved. New edits remain unsaved.' : '保存開始時の内容を保存しました。その後の編集は未保存です。';
      } catch(error) { message.textContent = error.message; }
      finally { save.disabled = false; }
    };
    document.querySelector('#tab-mapping')?.addEventListener('input', () => {
      editVersion++;
      review.replaceChildren();
      review.hidden = true;
      message.textContent = en() ? 'Unsaved changes — save to recalculate Offset.' : '未保存の変更があります。保存するとOffsetを再計算します。';
    });
  } catch(error) { message.textContent = error.message; }
})();
