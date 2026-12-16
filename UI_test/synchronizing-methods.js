/* UI-only pairwise synchronization study. No processing or persistence. */
(()=>{
"use strict";
const $=id=>document.getElementById(id);
const devices=[{id:'neon',name:'NEON · 2026-10-23-11-34-22',short:'NEON',imu:true,video:true},{id:'meva',name:'MEVA · Neon_Amimori_231026_113411',short:'MEVA',imu:true},{id:'video0',name:'外部カメラ① · 00041',short:'外部カメラ①',video:true},{id:'video1',name:'外部カメラ② · サンプル',short:'外部カメラ②',video:true}];
const device=id=>devices.find(d=>d.id===id);
const methods=[['imu','IMU Method'],['mp','MP Method'],['led','LED Method · 未実装'],['manual','Manual']];
const parts=[['upper_arm','上腕'],['forearm','前腕'],['upper_leg','大腿'],['lower_leg','下腿'],['spine','Spine']];
const row=(left,right,method)=>({left,right,method,acc:false,gyro:true,parts:[],done:false});
const rows=[row('neon','meva','imu'),row('meva','video0','mp')];
function supports(method,left,right){const a=device(left),b=device(right);if(!a||!b||left===right)return false;if(method==='imu')return !!(a.imu&&b.imu);if(method==='mp')return (left==='meva'&&right.startsWith('video'))||(right==='meva'&&left.startsWith('video'));if(method==='led')return !!(a.video&&b.video);return true;}
function connectedBefore(index){const connected=new Set([rows[0].left]);for(let i=0;i<index;i++){if(!rows[i].done)break;connected.add(rows[i].right);}return connected;}
function invalidate(index){for(let i=index;i<rows.length;i++)rows[i].done=false;}
function option(select,value,label,disabled=false){const el=document.createElement('option');el.value=value;el.textContent=label;el.disabled=disabled;select.append(el);}
function selector(label,cls){const wrap=document.createElement('label');const title=document.createElement('span');title.textContent=label;const select=document.createElement('select');select.className=cls;wrap.append(title,select);return [wrap,select];}
function checkbox(container,label,checked,onChange){const wrap=document.createElement('label'),input=document.createElement('input');input.type='checkbox';input.checked=checked;input.addEventListener('change',()=>onChange(input.checked));wrap.append(input,document.createTextNode(label));container.append(wrap);}
function notify(text){$('study-notice').textContent=text;}
function render(){
 $('time-reference').textContent=device(rows[0].left).short+(rows[0].left==='neon'?' · UTC':' · MEVAの時刻');
 $('pairs').replaceChildren();
 rows.forEach((r,index)=>{
  const connected=connectedBefore(index),ready=index===0||rows.slice(0,index).every(x=>x.done);
  const card=document.createElement('section');card.className='pair-card';
  card.innerHTML='<div class="pair-heading"><span class="step-number"></span><h3></h3><span class="pair-status"></span></div><div class="pair-fields"></div><div class="pair-settings"></div><p class="pair-hint"></p>';
  card.querySelector('.step-number').textContent=index+1;card.querySelector('h3').textContent='PAIR '+(index+1);
  const status=card.querySelector('.pair-status');status.textContent=r.done?'同期済み（サンプル）':ready?'未同期':'先の行の同期待ち';status.classList.toggle('done',r.done);
  if(index){const remove=document.createElement('button');remove.type='button';remove.className='remove-pair';remove.textContent='REMOVE';remove.addEventListener('click',()=>{rows.splice(index,1);invalidate(index);render();});card.querySelector('.pair-heading').append(remove);}
  const fields=card.querySelector('.pair-fields');const [lw,ls]=selector('REFERENCE DEVICE · 基準側','reference-select');
  for(const d of devices){if(index===0&&!['meva','neon'].includes(d.id))continue;const waiting=index>0&&!connected.has(d.id);if(index>0&&!connected.has(d.id)&&!rows.slice(0,index).some(x=>x.right===d.id))continue;option(ls,d.id,d.name+(waiting?'（同期待ち）':''),waiting);}
  ls.value=r.left;ls.disabled=!ready;
  const arrow=document.createElement('span');arrow.className='pair-arrow';arrow.textContent='→';arrow.setAttribute('aria-hidden','true');
  const [rw,rs]=selector('TARGET DEVICE · 同期する側','target-select');
  for(const d of devices)option(rs,d.id,d.name,d.id===r.left||connected.has(d.id)||rows.slice(0,index).some(x=>x.right===d.id));
  option(rs,'umi','UMI（YUBI） · データなし',true);rs.value=r.right;
  const [mw,ms]=selector('METHOD','method-select');for(const [id,label] of methods)option(ms,id,label,!supports(id,r.left,r.right));ms.value=r.method;
  const button=document.createElement('button');button.type='button';button.className='primary sync-button';button.textContent='SYNC NOW';
  const validSignal=r.method==='imu'?(r.acc||r.gyro):r.method==='mp'?r.parts.length>0:true;
  button.disabled=!ready||!connected.has(r.left)||connected.has(r.right)||!supports(r.method,r.left,r.right)||!validSignal;
  fields.append(lw,arrow,rw,mw,button);
  const settings=card.querySelector('.pair-settings');
  if(r.method==='imu'||r.method==='mp'){
   const group=document.createElement('fieldset'),legend=document.createElement('legend');legend.textContent=r.method==='imu'?'SIGNALS':'SEGMENTS · 最大3種類';group.append(legend);settings.append(group);
   if(r.method==='imu')for(const [key,label] of [['acc','Acc'],['gyro','Gyro']])checkbox(group,label,r[key],checked=>{r[key]=checked;invalidate(index);render();});
   else for(const [id,label] of parts)checkbox(group,label,r.parts.includes(id),checked=>{if(checked&&r.parts.length===3){notify('MP法は最大3種類まで選択できます。');render();return;}r.parts=checked?[...r.parts,id]:r.parts.filter(p=>p!==id);invalidate(index);notify('');render();});
  }else{const note=document.createElement('span');note.className='settings-note';note.textContent=r.method==='manual'?'SYNC NOWから手動同期モーダルを開きます。':'動画内の同じLEDフラッシュで同期します。位置指定などの詳細設定は今後検討。';settings.append(note);}
  const hint=card.querySelector('.pair-hint');hint.textContent=!ready?'先の行を同期済みにすると、この行を実行できます。':r.done?'サンプル結果です。時刻オフセットの計算は実行していません。':r.method==='mp'&&!r.parts.length?'比較する部位を1〜3種類選択してください。':r.method==='imu'&&!validSignal?'AccまたはGyroを選択してください。':index>0&&r.left==='meva'?'参照：preprocessingの同期済みMEVA。全体の時刻基準は維持されます。':index===0?'この行の基準側が、全体の時刻基準になります。':'';
  function change(){invalidate(index);if(!supports(r.method,r.left,r.right))r.method=methods.find(([m])=>supports(m,r.left,r.right))[0];notify('');render();}
  ls.addEventListener('change',()=>{const previous=r.left;r.left=ls.value;if(r.right===r.left)r.right=previous;change();});
  rs.addEventListener('change',()=>{r.right=rs.value;change();});ms.addEventListener('change',()=>{r.method=ms.value;change();});
  button.addEventListener('click',()=>{if(r.method==='manual'){$('manual-pair').textContent=device(r.left).short+' → '+device(r.right).short;$('manual-dialog').showModal();return;}if(r.method==='led'){notify('LED Methodは未実装です。この画面では選択と実行入口のみ確認できます。');return;}r.done=true;notify('PAIR '+(index+1)+'を同期済みにした表示例です。実際の計算・保存は行っていません。');render();});
  $('pairs').append(card);
 });
 const used=new Set([rows[0].left,...rows.map(r=>r.right)]);$('add-pair').disabled=devices.every(d=>used.has(d.id));
}
$('add-pair').addEventListener('click',()=>{const used=new Set([rows[0].left,...rows.map(r=>r.right)]);const next=devices.find(d=>!used.has(d.id));if(!next)return;const left=used.has('meva')?'meva':rows[0].left;rows.push(row(left,next.id,supports('mp',left,next.id)?'mp':'manual'));render();});
window.MevaBreadcrumb.render($('study-crumb'),[{label:'My Capsules',href:'capsule-data.html'},{label:'NEON + MEVA take5',href:'capsule-source-streams.html'},{label:'Synchronizing'}]);
const header=document.querySelector('meva-header');header.querySelector('.brand-mark').src='../app/assets/images/meva-mark.png';header.querySelector('.brand').addEventListener('click',e=>e.preventDefault());
const trigger=header.querySelector('#userMenuTrigger'),menu=header.querySelector('#userMenu');trigger.addEventListener('click',()=>{menu.hidden=!menu.hidden;trigger.setAttribute('aria-expanded',String(!menu.hidden));});document.addEventListener('keydown',e=>{if(e.key==='Escape'){menu.hidden=true;trigger.setAttribute('aria-expanded','false');}});
render();
})();
