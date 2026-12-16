(()=>{
'use strict';
const $=id=>document.getElementById(id),cap=new URLSearchParams(location.search).get('capsule');
let devices=[],segments=[],rows=[],busy=false,locked=false,overlap=null;
const api='/api/multimodal/'+encodeURIComponent(cap||'');
const t=(key,fallback)=>{const value=window.MevaI18n?.text(key);return value&&value!==key?value:fallback;};
const name=id=>{
 const d=devices.find(d=>d.id===id);
 if(!d)return id;
 if(d.type==='VIDEO')return window.MevaI18n.mediaLabel('external_camera',d.media_number)+' · '+d.name;
 if(d.type==='NEON'&&d.video)return window.MevaI18n.mediaLabel('egovision')+' · '+d.name;
 return d.type+' · '+d.name;
};
async function json(url,options){const response=await fetch(url,options),data=await response.json();if(!response.ok)throw Error(typeof data.detail==='string'?data.detail:JSON.stringify(data.detail));return data;}
function note(message){$('notice').textContent=message;}
function makeRow(reference,target,method){return {reference,target,method,signals:['gyro'],segments:[]};}
function invalidate(index){for(let i=index;i<rows.length;i++)delete rows[i].result;overlap=null;$('overlap').textContent='';$('end').value='';}
function supports(method,a,b){if(!a||!b||a.id===b.id)return false;const kinds=[a.type,b.type];if(method==='imu')return kinds.includes('MEVA')&&kinds.includes('NEON')&&a.imu&&b.imu;if(method==='mp')return a.type==='MEVA'&&b.type==='VIDEO';if(method==='led')return a.video&&b.video;return true;}
const methods=[['imu','IMU Method'],['mp','MP Method'],['led','LED Method'],['manual','Manual']];
function fallbackMethod(row){const a=devices.find(d=>d.id===row.reference),b=devices.find(d=>d.id===row.target);if(!supports(row.method,a,b))row.method=methods.find(([id])=>supports(id,a,b))[0];}
function connectedBefore(index){const ids=new Set([rows[0]?.reference]);for(let i=0;i<index;i++){if(!rows[i].result)break;ids.add(rows[i].target);}return ids;}
function option(select,value,label,disabled=false){const item=new Option(label,value);item.disabled=disabled;select.add(item);}
function field(title){const label=document.createElement('label'),span=document.createElement('span'),select=document.createElement('select');span.textContent=title;label.append(span,select);return [label,select];}
function check(container,title,checked,change){const label=document.createElement('label'),input=document.createElement('input');input.type='checkbox';input.checked=checked;input.disabled=busy;input.onchange=()=>change(input.checked);label.append(input,document.createTextNode(title));container.append(label);}
function render(){
 const root=devices.find(d=>d.id===rows[0]?.reference);$('referenceTitle').textContent=root?root.type+(root.type==='NEON'?' · UTC':' · Device time'):'—';
 $('pairs').replaceChildren();
 rows.forEach((row,index)=>{
  const connected=connectedBefore(index),ready=index===0||rows.slice(0,index).every(r=>r.result);
  const card=document.createElement('section');card.className='pair-card';card.innerHTML='<div class="pair-heading"><span class="pair-number"></span><h3></h3><span class="pair-status"></span></div><div class="pair-fields"></div><div class="pair-settings"></div><p class="pair-hint"></p>';
  card.querySelector('.pair-number').textContent=index+1;card.querySelector('h3').textContent='PAIR '+(index+1);
  const status=card.querySelector('.pair-status');status.textContent=row.result?t('sync.synchronized','Synchronized'):ready?t('sync.notSynchronized','Not synchronized'):t('sync.waiting','Waiting for the preceding pair');status.classList.toggle('done',!!row.result);
  if(index){const remove=document.createElement('button');remove.className='remove';remove.type='button';remove.textContent='REMOVE';remove.disabled=busy;remove.onclick=()=>{rows.splice(index,1);invalidate(index);render();};card.querySelector('.pair-heading').append(remove);}
  const fields=card.querySelector('.pair-fields'),[left,reference]=field('REFERENCE DEVICE'),[right,target]=field('TARGET DEVICE'),[methodLabel,method]=field('METHOD');
  for(const d of devices){if(index===0&&!['MEVA','NEON'].includes(d.type))continue;if(index>0&&!connected.has(d.id)&&!rows.slice(0,index).some(r=>r.target===d.id))continue;option(reference,d.id,name(d.id),index>0&&!connected.has(d.id));}
  reference.value=row.reference;reference.disabled=busy||!ready;
  for(const d of devices)option(target,d.id,name(d.id),d.id===row.reference||connected.has(d.id)||rows.slice(0,index).some(r=>r.target===d.id));
  target.value=row.target;target.disabled=busy;
  const a=devices.find(d=>d.id===row.reference),b=devices.find(d=>d.id===row.target);
  for(const [id,label] of methods)option(method,id,label+(id==='led'?' · Not implemented':''),!supports(id,a,b));method.value=row.method;method.disabled=busy;
  const arrow=document.createElement('span');arrow.className='pair-arrow';arrow.textContent='→';arrow.setAttribute('aria-hidden','true');
  const run=document.createElement('button');run.type='button';run.className='primary';run.textContent='SYNC NOW';run.disabled=busy||!ready||!connected.has(row.reference)||connected.has(row.target)||!supports(row.method,a,b)||(row.method==='imu'&&!row.signals?.length)||(row.method==='mp'&&!row.segments?.length);
  fields.append(left,arrow,right,methodLabel,run);
  const settings=card.querySelector('.pair-settings');
  if(['imu','mp'].includes(row.method)){
   const group=document.createElement('fieldset'),legend=document.createElement('legend');legend.textContent=row.method==='imu'?'SIGNALS':'SEGMENTS · MAX 3';group.append(legend);settings.append(group);
   if(row.method==='imu')for(const [id,title] of [['acc','Acc'],['gyro','Gyro']])check(group,title,row.signals?.includes(id),checked=>{row.signals=checked?[...(row.signals||[]),id]:(row.signals||[]).filter(x=>x!==id);invalidate(index);render();});
   else for(const id of segments)check(group,id,row.segments?.includes(id),checked=>{if(checked&&row.segments.length>=3){note('Choose at most three segments.');render();return;}row.segments=checked?[...row.segments,id]:row.segments.filter(x=>x!==id);invalidate(index);render();});
  }else{const text=document.createElement('span');text.className='muted';text.textContent=row.method==='manual'?'SYNC NOW opens the manual synchronization dialog.':'Matches the same LED flash in both videos. Not implemented.';settings.append(text);}
  const hint=card.querySelector('.pair-hint');hint.textContent=row.result?'Target start offset: '+(row.result.offset_seconds>=0?'+':'')+row.result.offset_seconds.toFixed(3)+' s · '+(row.result.report?.median_correlation!=null?'Correlation: '+row.result.report.median_correlation.toFixed(3):'Correlation: '+(row.result.report?.combined_score??0).toFixed(3)):!ready?'Complete the preceding pair first.':row.method==='mp'?'Select 1–3 visible segments. The synchronized MEVA in preprocessing is used as the reference.':row.method==='imu'?'Select Gyro and/or Acc. Long gaps are excluded from the offset estimate.':'';
  function changed(){invalidate(index);fallbackMethod(row);note('');render();}
  reference.onchange=()=>{const old=row.reference;row.reference=reference.value;if(row.target===row.reference)row.target=old;changed();};target.onchange=()=>{row.target=target.value;changed();};method.onchange=()=>{row.method=method.value;changed();};
  run.onclick=async()=>{if(row.method==='manual'){$('manualPair').textContent=name(row.reference)+' → '+name(row.target);$('manualDialog').showModal();return;}if(row.method==='led'){note('LED Method is not implemented.');return;}try{busy=true;render();note('Starting PAIR '+(index+1)+'…');const job=await json(api+'/pairs',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({pairs:rows.map(({result,...r})=>r),index})});await poll(job.id);await load(false);note('PAIR '+(index+1)+' synchronized. Existing Capsule output is unchanged.');}catch(error){note(error.message);}finally{busy=false;render();}};
  $('pairs').append(card);
 });
 const used=new Set([rows[0]?.reference,...rows.map(r=>r.target)]);$('addPair').disabled=busy||devices.every(d=>used.has(d.id));
 const complete=rows.length>0&&rows.every(r=>r.result);$('inspect').disabled=busy||!complete;$('prepare').disabled=busy||locked||!complete||!overlap;
 for(const id of ['outputFps','start','end'])$(id).disabled=busy||locked;
}
async function poll(id){while(true){const state=await json('/api/multimodal/jobs/'+id+'/status');note(state.message);if(state.status==='failed')throw Error(state.message);if(state.status==='complete')return;await new Promise(resolve=>setTimeout(resolve,1500));}}
async function load(initial=true){
 const [data,inventory]=await Promise.all([json(api+'/pairs'),json('/api/sources/capsules/'+encodeURIComponent(cap))]);devices=data.devices;segments=data.segments;
 if(data.state)rows=data.state.pairs.map(row=>({...row,signals:row.signals||['gyro'],segments:row.segments||[]}));
 else if(initial){const neon=devices.find(d=>d.type==='NEON'),meva=devices.find(d=>d.type==='MEVA');rows=[];if(neon&&meva){rows.push(makeRow(neon.id,meva.id,'imu'));for(const video of devices.filter(d=>d.type==='VIDEO'))rows.push(makeRow(meva.id,video.id,'mp'));}else if(meva){for(const video of devices.filter(d=>d.type==='VIDEO'))rows.push(makeRow(meva.id,video.id,'mp'));}}
 locked=!!inventory.timeline;if(locked){$('outputFps').value=inventory.timeline.sampling_rate_hz;$('outputNote').textContent='This Capsule already has fixed output. Duplicate it on the Capsule page to generate a different rate or range. Pair estimates do not replace existing output.';}
 $('back').href='/capsule/?'+new URLSearchParams({capsule:cap});render();
 if(initial&&data.active_job){busy=true;render();try{await poll(data.active_job);await load(false);}finally{busy=false;render();}}
 if(!rows.length)note('Add MEVA and NEON, or MEVA and an external camera, before synchronization.');
}
$('addPair').onclick=()=>{const used=new Set([rows[0]?.reference,...rows.map(r=>r.target)]),next=devices.find(d=>!used.has(d.id));if(!next)return;const reference=devices.find(d=>d.type==='MEVA'&&used.has(d.id))?.id||rows[0]?.reference;if(!reference)return;const row=makeRow(reference,next.id,'mp');fallbackMethod(row);rows.push(row);render();};
$('inspect').onclick=async()=>{try{busy=true;render();const data=await json(api+'/inspect?pair_plan=true');overlap=data;$('start').value=0;$('end').value=data.duration_seconds.toFixed(9);$('overlap').textContent='Common overlap: '+data.duration_seconds.toFixed(3)+' s';note('Overlap ready. Start and end are relative to the overlap start.');}catch(error){overlap=null;note(error.message);}finally{busy=false;render();}};
$('prepare').onclick=async()=>{const start=+$('start').value,end=+$('end').value;if(!overlap||!(start>=0&&start<end&&end<=overlap.duration_seconds+1e-9)){note('Choose a valid range within the common overlap.');return;}try{busy=true;render();const job=await json(api+'/prepare',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({fps:+$('outputFps').value,start_seconds:start,end_seconds:end,pair_plan:true})});await poll(job.id);await load(false);note('Capsule generated.');}catch(error){note(error.message);}finally{busy=false;render();}};
window.addEventListener('beforeunload',event=>{if(busy){event.preventDefault();event.returnValue='';}});
window.addEventListener('meva:language-changed',()=>render());
load().catch(error=>note(error.message));
})();
