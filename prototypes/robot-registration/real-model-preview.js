(() => {
  const host = document.querySelector('#app');
  let locale = document.documentElement.lang || 'en';
  const words = {
    ja: ['生成ManifestのG1 · 実モデル', 'Manifestから実モデルを表示します。MEVA連携は未設定です。', '3D表示を開く', '← ロボット一覧', '読込中…', '確認用サーバーから開いてください（README参照）。'],
    en: ['G1 from generated Manifest', 'View the actual model through its Manifest. MEVA integration is not configured.', 'Open 3D viewer', '← Robot list', 'Loading…', 'Open through the preview server (see README).']
  };
  const text = () => words[locale === 'en' ? 'en' : 'ja'];
  function offer() {
    if (!host.querySelector('#cards') || host.querySelector('#real-model-entry')) return;
    const panel = document.createElement('section');
    panel.className = 'panel'; panel.id = 'real-model-entry'; panel.dataset.userContent = 'true';
    const title = document.createElement('h2'), note = document.createElement('p'), button = document.createElement('button');
    [title.textContent, note.textContent, button.textContent] = text();
    button.className = 'primary'; button.onclick = open;
    const mapping = document.createElement('a'); mapping.href = '/retarget/?capsule=g1-preview';
    mapping.target = '_blank'; mapping.rel = 'noopener'; mapping.style.marginLeft = '16px';
    mapping.textContent = locale === 'en' ? 'MEVA mapping / Offset ↗' : 'MEVA対応付け・Offset ↗';
    panel.append(title, note, button, mapping); host.querySelector('#cards').before(panel);
  }
  async function open() {
    const section = document.createElement('section'); section.id = 'real-model-view'; section.dataset.userContent = 'true';
    const back = document.createElement('button'); back.textContent = text()[3]; back.onclick = () => list();
    const heading = document.createElement('h2'); heading.textContent = text()[0];
    const status = document.createElement('p'); status.textContent = text()[4]; status.setAttribute('role', 'status');
    section.append(back, heading, status); host.replaceChildren(section);
    try {
      if (location.protocol === 'file:') throw new Error(text()[5]);
      const response = await fetch('/api/preview/candidate', {cache: 'no-store'});
      if (!response.ok) throw new Error(`${text()[5]} HTTP ${response.status}`);
      const record = await response.json();
      if (!section.isConnected) return;
      const params = new URLSearchParams({manufacturer: record.manufacturer, robot_id: record.robot_id, robot_variant: record.robot_variant});
      status.textContent = `${record.manifest} · ${record.dof} DoF · ${text()[1]}`;
      const viewer = document.createElement('iframe'); viewer.title = 'G1 · MuJoCo 3D Viewer';
      viewer.style.cssText = 'width:100%;height:650px;border:1px solid #d1dfeb;border-radius:12px;background:white';
      viewer.src = '/robot-viewer/?' + params + '&preview_layout=2';
      const full = document.createElement('a'); full.href = viewer.src; full.target = '_blank'; full.rel = 'noopener';
      full.textContent = locale === 'en' ? 'Open in a separate tab ↗' : '別タブで大きく表示 ↗';
      section.append(full, viewer);
    } catch (error) { if (section.isConnected) status.textContent = error.message; }
  }
  window.addEventListener('meva:language-changed', event => {
    locale = event.detail?.locale || 'ja';
    host.querySelector('#real-model-entry')?.remove(); offer();
    const section = host.querySelector('#real-model-view');
    if (section) { section.querySelector('button').textContent = text()[3]; section.querySelector('h2').textContent = text()[0]; }
  });
  new MutationObserver(offer).observe(host, {childList: true}); offer();
})();
