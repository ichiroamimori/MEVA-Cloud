const {fromMevaCsv,fromJSON,sample}=window.MevaMotionData;
const render=window.MevaMotionViewer.draw;
const $=id=>document.getElementById(id),cap=new URLSearchParams(location.search).get('capsule')||'2610230001';
let manifest,display,mevaMotion,robots=[],frame=0,count=2,playing=false,panels=[],kinds=['neon','meva','external','retarget'],robotIds=[],resultIds=[],externalIds=[],sequence=0,seekChain=Promise.resolve(),animation=0,buildSequence=0,playSequence=0;
const motionCache=new Map();
const t=(key,fallback)=>{const value=window.MevaI18n?.text('viewer.'+key);return value&&value!=='viewer.'+key?value:fallback};
const mediaLabel=(kind,number)=>window.MevaI18n.mediaLabel(kind,number);
const wristViews=['wrist_view_right','wrist_view_left'];
function titles(){
 const files=manifest.files||{};
 const sources={};
 if(files.video)sources.neon=mediaLabel('egovision');
 if(files.meva)sources.meva=t('meva','MEVA Motion');
 for(const kind of wristViews)if(files[kind])sources[kind]=mediaLabel(kind);
 if(manifest.external_videos?.length)sources.external=mediaLabel('external_camera');
 if(robots.some(robot=>robot.results.length))sources.retarget=t('retarget','Retargeting');
 return {...sources,empty:t('empty','None')};
}
$('capsuleId').textContent=cap;
async function json(url,options){const r=await fetch(url,options);if(!r.ok){let e=await r.json().catch(()=>({}));throw Error(e.detail||r.statusText)}return r.json()}
function notice(s){$('notice').textContent=s}function file(name){return `/api/multimodal/${cap}/file/${encodeURIComponent(name)}`}
function fps(){return manifest.timeline.sampling_rate_hz}function max(){return manifest.timeline.frame_count-1}
function stamp(t){return `${String(Math.floor(t/60)).padStart(2,'0')}:${(t%60).toFixed(3).padStart(6,'0')}`}
function pause(){playing=false;++playSequence;cancelAnimationFrame(animation);$('play').textContent='▶';$('play').setAttribute('aria-label',t('play',"Play"));panels.forEach(p=>{if(p.video&&p.synced)p.video.pause()})}
function draw(){
 $('timeline').value=$('frame').value=frame;$('time').textContent=stamp(frame/fps());
 for(const p of panels){
  if(p.kind==='meva')render(p.canvas,mevaMotion,frame,'meva','#169d98',{angle:p.angle});
  if(p.kind==='retarget'&&p.motion){const bin=sample(p.motion.viewer,p.motion.source_frame,display.meva_source_frame[frame]);if(bin)render(p.canvas,bin,0,'retarget','#d2851b',{angle:p.angle});else p.canvas.getContext('2d').clearRect(0,0,p.canvas.width,p.canvas.height);p.state.textContent=bin?'':t('outOfRange',"Outside the result range")}
  if(p.marker){
   const gaze=display.gaze[frame];p.marker.hidden=!gaze||!p.showGaze.checked;
   if(gaze){const w=p.view.clientWidth,h=p.view.clientHeight,scale=Math.min(w/manifest.video.width,h/manifest.video.height);p.marker.style.left=((w-manifest.video.width*scale)/2+gaze[0]*scale)+'px';p.marker.style.top=((h-manifest.video.height*scale)/2+gaze[1]*scale)+'px';p.marker.hidden ||= gaze[0]<0||gaze[1]<0||gaze[0]>manifest.video.width||gaze[1]>manifest.video.height}
  }
 }
}
function ready(video){if(video.readyState>=1)return Promise.resolve();return new Promise((resolve,reject)=>{const timer=setTimeout(()=>done(Error(t('videoTimeout',"Video load timed out"))),15000);function done(e){clearTimeout(timer);video.removeEventListener('loadedmetadata',ok);video.removeEventListener('error',bad);e?reject(e):resolve()}const ok=()=>done(),bad=()=>done(Error(t('videoError',"Unable to load video")));video.addEventListener('loadedmetadata',ok,{once:true});video.addEventListener('error',bad,{once:true})})}
async function seekVideo(video,time){await ready(video);if(Math.abs(video.currentTime-time)<.00001&&video.readyState>=2)return;await new Promise((resolve,reject)=>{const timer=setTimeout(()=>finish(Error(t('seekTimeout',"Video seek timed out"))),10000);function finish(e){clearTimeout(timer);video.removeEventListener('seeked',ok);e?reject(e):resolve()}const ok=()=>finish();video.addEventListener('seeked',ok,{once:true});video.currentTime=time})}
function seek(value){pause();const token=++sequence;const target=Math.max(0,Math.min(max(),Math.round(+value)||0));notice(t('loading',"Loading\u2026"));seekChain=seekChain.catch(()=>{}).then(async()=>{if(token!==sequence)return;await Promise.all(panels.filter(p=>p.synced).map(p=>seekVideo(p.video,(target+.1)/fps())));if(token!==sequence)return;frame=target;draw();notice('')}).catch(e=>notice(e.message));return seekChain}
async function play(){if(playing){pause();return}await seek(frame===max()?0:frame);playing=true;const playback=++playSequence;$('play').textContent='Ⅱ';$('play').setAttribute('aria-label',t('pause',"Pause"));const videos=panels.filter(p=>p.synced).map(p=>p.video);const master=videos[0];const started=performance.now(),initial=frame;
 try{await Promise.all(videos.map(v=>v.play()))}catch(e){pause();notice(e.message);return}
 function update(now,metadata){if(!playing||playback!==playSequence)return;const time=metadata?.mediaTime??(master?master.currentTime:initial/fps()+(now-started)/1000);frame=Math.max(0,Math.min(max(),Math.floor(time*fps()+.001)));for(const video of videos){if(video!==master&&Math.abs(video.currentTime-time)>1.5/fps())video.currentTime=time}draw();if(frame>=max()||master?.ended){pause();return}if(master?.requestVideoFrameCallback)master.requestVideoFrameCallback(update);else animation=requestAnimationFrame(update)}
 if(master?.requestVideoFrameCallback)master.requestVideoFrameCallback(update);else animation=requestAnimationFrame(update);
}
function select(label,options,value,onchange){const el=document.createElement('select');el.setAttribute('aria-label',label);for(const [id,name] of options)el.add(new Option(name,id,false,id===value));el.onchange=()=>onchange(el.value);return el}
async function build(){pause();++sequence;const buildToken=++buildSequence;for(const p of panels){if(p.video){p.video.pause();p.video.removeAttribute('src');p.video.load()}}panels=[];$('grid').replaceChildren();$('grid').className='grid'+(count===4?' four':'');
 const sources=titles();
 for(let i=0;i<count;i++){
  const box=document.createElement('section');box.className='panel';const bar=document.createElement('div');bar.className='panelbar';const view=document.createElement('div');view.className='scene';const p={kind:sources[kinds[i]]?kinds[i]:'empty',view,angle:.25};panels.push(p);
  bar.append(select(t('displayTarget',"Display source"),Object.entries(sources),p.kind,v=>{kinds[i]=v;build().catch(e=>notice(e.message))}));
  if(p.kind==='retarget'){
   const available=robots.filter(robot=>robot.results.length);if(!available.some(robot=>robot.id===robotIds[i]))robotIds[i]=available[0]?.id;const robot=available.find(r=>r.id===robotIds[i]);const rs=select(t('robot',"Robot"),available.map(r=>[r.id,r.name]),robotIds[i],v=>{robotIds[i]=v;resultIds[i]='';build().catch(e=>notice(e.message))});rs.className='robot';bar.append(rs);
   const entries=robot?.results||[];if(!entries.some(r=>r.key===resultIds[i]))resultIds[i]=entries[0]?.key;
   const results=document.createElement('select');results.className='result';results.setAttribute('aria-label',t('resultId',"Retargeting result ID"));
   for(const stage of ['Primary','Main','Post']){const rows=entries.filter(r=>r.stage===stage);if(!rows.length)continue;const group=document.createElement('optgroup');group.label=stage;for(const r of rows)group.append(new Option(`${stage} · ${r.id}`,r.key,false,r.key===resultIds[i]));results.append(group)}
   if(!entries.length){results.add(new Option(t('noResults',"No results"),''));results.disabled=true}results.onchange=()=>{resultIds[i]=results.value;build().catch(e=>notice(e.message))};bar.append(results);
   p.canvas=document.createElement('canvas');view.append(p.canvas);p.state=document.createElement('span');p.state.className='state';view.append(p.state);
   if(resultIds[i]){const key=resultIds[i];if(!motionCache.has(key))motionCache.set(key,json(`/api/multimodal/${cap}/motion?key=${encodeURIComponent(key)}`));motionCache.get(key).then(m=>{if(buildToken!==buildSequence)return;m.viewer=fromJSON(m.viewer);p.motion=m;draw()}).catch(e=>{p.state.textContent=e.message})}else p.state.textContent=t('createResults',"Create a retargeting result first.");
  }else if(p.kind==='meva'){p.canvas=document.createElement('canvas');view.append(p.canvas)}
  else if(p.kind==='neon'||p.kind==='external'||wristViews.includes(p.kind)){
   p.video=document.createElement('video');p.video.playsInline=true;p.video.preload='auto';p.video.muted=true;
   if(p.kind==='external'){
    const files=manifest.external_videos;
    if(!files.some(video=>video.file===externalIds[i]))externalIds[i]=files[0].file;
    const selected=files.find(video=>video.file===externalIds[i]);
    bar.append(select(mediaLabel('external_camera'),files.map((video,index)=>[
     video.file,mediaLabel('external_camera',(video.index??index)+1),
    ]),selected.file,v=>{externalIds[i]=v;build().catch(e=>notice(e.message))}));
    p.synced=!!selected.synchronized;p.video.controls=!p.synced;p.video.src=file(selected.file);view.append(p.video);
    if(!p.synced){const state=document.createElement('span');state.className='state';state.style.top='8px';state.style.bottom='auto';state.textContent=t('unsynced',"Not synchronized · independent playback");view.append(state)}
   }else{
    p.synced=true;p.video.src=file(manifest.files[p.kind==='neon'?'video':p.kind]);view.append(p.video);
    if(p.kind==='neon'&&manifest.files.gaze&&display.gaze?.some(Boolean)){
     p.marker=document.createElement('div');p.marker.className='gaze';p.showGaze=document.createElement('input');p.showGaze.type='checkbox';p.showGaze.checked=true;
     const label=document.createElement('label');label.style.fontSize='11px';label.append(p.showGaze,' '+mediaLabel('gaze'));bar.append(label);p.showGaze.onchange=draw;view.append(p.marker);
    }
   }
   p.video.onerror=()=>notice(t('videoError',"Unable to load video"));
  }
  if(p.canvas){let x;view.onpointerdown=e=>{x=e.clientX;view.setPointerCapture(e.pointerId)};view.onpointermove=e=>{if(x===undefined)return;p.angle+=(e.clientX-x)*.01;x=e.clientX;draw()};view.onpointerup=()=>x=undefined}
  box.append(bar,view);$('grid').append(box);
 }
 draw();await seek(frame);
}
async function load(){manifest=await json(`/api/multimodal/${cap}/manifest`);$('title').textContent=manifest.title;const ready=!!manifest.timeline&&manifest.preparation_status!=='sources_changed';$('grid').hidden=!ready;if(!ready){$('rate').textContent=t('notGenerated',"Not generated");notice('上部のSynchronizingから同期データを生成してください');return}display=await json(file(manifest.files.display));const motionResponse=await fetch(file(manifest.files.meva),{cache:'no-store'});if(!motionResponse.ok)throw Error(t('motionError',"Unable to load MEVA display data"));mevaMotion=fromMevaCsv(await motionResponse.text(),fps());if(mevaMotion.header.frame_count!==manifest.timeline.frame_count)throw Error(t('frameMismatch',"MEVA and timeline frame counts do not match"));robots=await json(`/api/multimodal/${cap}/results`);$('rate').textContent=`${fps()} fps`;$('timeline').max=$('frame').max=max();$('total').textContent='/ '+max();for(const id of ['play','timeline','frame'])$(id).disabled=false;await build()}
$('play').onclick=()=>play().catch(e=>{pause();notice(e.message)});$('timeline').oninput=()=>seek($('timeline').value);$('frame').onchange=()=>seek($('frame').value);
document.querySelectorAll('[data-count]').forEach(b=>b.onclick=()=>{count=+b.dataset.count;document.querySelectorAll('[data-count]').forEach(x=>x.classList.toggle('active',x===b));if(manifest?.timeline)build().catch(e=>notice(e.message))});
document.addEventListener('keydown',e=>{if(!manifest?.timeline||e.ctrlKey||e.altKey||e.metaKey)return;if(['INPUT','SELECT','TEXTAREA'].includes(e.target.tagName)&&e.target!==$('timeline'))return;if(e.code==='Space'&&e.target.tagName!=='BUTTON'){e.preventDefault();$('play').click()}if(['ArrowLeft','ArrowRight'].includes(e.code)){e.preventDefault();if(!playing)seek(frame+(e.code==='ArrowRight'?1:-1))}});
window.addEventListener('meva:language-changed',()=>{if(display)build().catch(e=>notice(e.message));});
new ResizeObserver(()=>{if(display)draw()}).observe($('grid'));load().catch(e=>notice(e.message));

$('frame').onkeydown=e=>{if(e.code==='Enter'){e.preventDefault();seek($('frame').value)}};
