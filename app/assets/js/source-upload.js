(() => {
const dialog=document.createElement('dialog');dialog.style.cssText='border:1px solid #cbdbe5;border-radius:18px;width:min(600px,92vw);padding:25px;color:#19334b';document.body.append(dialog);
let busy=false,files=[],capsule=null,mode='create';
async function api(url,body,method='POST'){const r=await fetch(url,{method,headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});const data=await r.json();if(!r.ok)throw Error(typeof data.detail==='string'?data.detail:JSON.stringify(data.detail));return data}
function field(tag,props={}){return Object.assign(document.createElement(tag),props)}
function open(cap){if(busy)return;capsule=cap;mode=cap?'data':'create';files=[];dialog.replaceChildren();const form=field('form');form.style.cssText='display:grid;gap:12px';dialog.append(form);
form.append(field('h2',{textContent:cap?'Add Data':'ADD CAPSULE'}));
const name=field('input',{value:cap?.title||'',placeholder:'CAPSULE NAME',required:true,readOnly:!!cap,maxLength:200});name.setAttribute('aria-label','CAPSULE NAME');form.append(name);
const note=field('textarea',{value:cap?.note||'',placeholder:'CAPSULE NOTE',readOnly:!!cap,maxLength:2000});note.setAttribute('aria-label','CAPSULE NOTE');form.append(note);
const sourceNote=field('textarea',{placeholder:'データのNOTE',maxLength:2000});sourceNote.setAttribute('aria-label','データのNOTE');
const source=field('select');source.setAttribute('aria-label','Source');for(const type of ['MEVA','NEON','VIDEO'])source.add(new Option(type,type));
const input=field('input',{type:'file',multiple:true});input.hidden=true;const folder=field('input',{type:'file',multiple:true});folder.setAttribute('webkitdirectory','');folder.hidden=true;
const list=field('div');list.style.cssText='max-height:120px;overflow:auto;font-size:12px';
function add(items){for(const item of items)files.push(item);list.textContent=files.map(x=>x.path).join(' / ')}
input.onchange=()=>add([...input.files].map(file=>({file,path:file.name})));folder.onchange=()=>add([...folder.files].map(file=>({file,path:file.webkitRelativePath||file.name})));
const drop=field('div',{textContent:'ファイル／フォルダをドロップ'});drop.style.cssText='padding:28px;border:2px dashed #bfd2e0;text-align:center;border-radius:10px';drop.ondragover=e=>e.preventDefault();
async function walk(entry,path=''){if(entry.isFile){const file=await new Promise((r,j)=>entry.file(r,j));return [{file,path:path+file.name}]}const reader=entry.createReader();let children=[],batch;do{batch=await new Promise((r,j)=>reader.readEntries(r,j));children.push(...batch)}while(batch.length);return (await Promise.all(children.map(child=>walk(child,path+entry.name+'/')))).flat()}
drop.ondrop=async e=>{e.preventDefault();if(busy)return;try{const entries=[...e.dataTransfer.items].map(i=>i.webkitGetAsEntry?.()).filter(Boolean);add(entries.length?(await Promise.all(entries.map(x=>walk(x)))).flat():[...e.dataTransfer.files].map(file=>({file,path:file.name})))}catch(e){status.textContent=e.message}};
const buttons=field('div');for(const [label,handler] of [['ファイルを選択',()=>input.click()],['フォルダを選択',()=>folder.click()],['選択をクリア',()=>{files=[];list.textContent=''}]]){const b=field('button',{type:'button',textContent:label,onclick:handler});buttons.append(b)}
if(cap){const row=field('label',{textContent:'Source '});row.style.cssText='display:flex;justify-content:space-between';row.append(source);form.append(sourceNote,row,drop,buttons,input,folder,list)}
const status=field('div');status.setAttribute('role','status');const actions=field('div');actions.style.cssText='display:flex;justify-content:flex-end;gap:12px';const cancel=field('button',{type:'button',textContent:'CANCEL',onclick:()=>{if(!busy)dialog.close()}});const submit=field('button',{type:'submit',textContent:cap?'UPLOAD':'CREATE'});actions.append(cancel,submit);form.append(status,actions);
form.onsubmit=async e=>{e.preventDefault();if(busy)return;busy=true;form.querySelectorAll('button,input,select,textarea').forEach(x=>x.disabled=true);try{
if(!cap){await api('/api/sources/capsules',{title:name.value,note:note.value})}
else{if(!files.length)throw Error('ファイルを選択してください');const session=await api('/api/sources/uploads',{capsule_id:cap.id,type:source.value,note:sourceNote.value,files:files.map(x=>({path:x.path,size:x.file.size}))});let sent=0,total=files.reduce((a,x)=>a+x.file.size,0);
for(let i=0;i<files.length;i++){const item=files[i];await new Promise((resolve,reject)=>{const xhr=new XMLHttpRequest();xhr.open('PUT',`/api/sources/uploads/${session.id}/${i}`);xhr.upload.onprogress=e=>status.textContent=`送信中 ${Math.round((sent+e.loaded)/Math.max(1,total)*100)}%`;xhr.onload=()=>xhr.status<300?resolve():reject(Error(xhr.responseText));xhr.onerror=()=>reject(Error('送信に失敗しました'));xhr.send(item.file)});sent+=item.file.size}
status.textContent=source.value==='NEON'?'NEON CSVを生成・検証中…':'登録中…';await api(`/api/sources/uploads/${session.id}/complete`,{})}
location.reload();
}catch(e){status.textContent=e.message;busy=false;form.querySelectorAll('button,input,select,textarea').forEach(x=>x.disabled=false)}};
dialog.showModal();name.focus();}
dialog.addEventListener('cancel',e=>{if(busy)e.preventDefault()});window.openSourceData=cap=>open(cap);
document.addEventListener('click',e=>{if(e.target.closest('#dataUploadBtn')){e.preventDefault();e.stopImmediatePropagation();open(null)}},true);
})();