/* Input adapters only: no timing ownership or IK calculations. */
(()=>{
"use strict";
function fromJSON(value){
  if(!value?.header||!value?.arrays)throw Error('Motion render data is unavailable');
  return {header:value.header,arrays:Object.fromEntries(Object.entries(value.arrays).map(([key,data])=>[key,key==='body_parent_index'?Int32Array.from(data):Float32Array.from(data)]))};
}
function fromMevaCsv(text,fps){
  const lines=text.replace(/^\uFEFF/,'').split(/\r?\n/);
  const fields=line=>line.split(',').map(v=>v.trim().replace(/^"|"$/g,''));
  const hi=lines.findIndex(line=>fields(line).includes('Pelvis_q_gs_w'));
  if(hi<0)throw Error('MEVA CSV header is missing');
  const header=fields(lines[hi]),index=new Map(header.map((name,i)=>[name,i]));
  const names=header.filter(n=>n.endsWith('_q_gs_w')).map(n=>n.slice(0,-7)).filter(n=>['x','y','z'].every(a=>index.has(n+'_g_'+a)));
  const jointNames=[...new Set(window.MevaMotionDefinition.edges.flat().filter(([type])=>type==='joint').map(([,name])=>name))].filter(n=>['x','y','z'].every(a=>index.has(n+'_g_'+a)));
  const rows=lines.slice(hi+1).filter(line=>line.trim()).map(fields);
  function values(columns){return Float32Array.from(rows.flatMap(row=>columns.map(name=>{const value=Number(row[index.get(name)]);if(row[index.get(name)]==null||row[index.get(name)]===''||!Number.isFinite(value))throw Error('Invalid MEVA value: '+name);return value})));}
  if(!names.includes('Head')||!names.includes('Pelvis'))throw Error('MEVA pose columns are incomplete');
  const arrays={segment_pos:values(names.flatMap(n=>['x','y','z'].map(a=>n+'_g_'+a))),segment_quat:values(names.flatMap(n=>['w','x','y','z'].map(a=>n+'_q_gs_'+a))),joint_pos:values(jointNames.flatMap(n=>['x','y','z'].map(a=>n+'_g_'+a)))};
  return {header:{kind:'meva',segment_names:names,joint_names:jointNames,frame_count:rows.length,fps,source_frame_start:0,source_frame_step:1,source_frame_stop:rows.length},arrays};
}
function slerp(a,b,t){
  let dot=a.reduce((s,v,i)=>s+v*b[i],0);
  if(dot<0){b=b.map(v=>-v);dot=-dot}
  let q;
  if(dot>.9995)q=a.map((v,i)=>v+(b[i]-v)*t);
  else{const angle=Math.acos(Math.max(-1,Math.min(1,dot))),den=Math.sin(angle);q=a.map((v,i)=>(Math.sin((1-t)*angle)*v+Math.sin(t*angle)*b[i])/den)}
  const norm=Math.hypot(...q);return q.map(v=>v/norm);
}
function sample(bin,frames,value){
  if(!frames?.length||value<frames[0]-1e-6||value>frames.at(-1)+1e-6)return null;
  value=Math.max(frames[0],Math.min(frames.at(-1),value));
  let lo=0,hi=frames.length-1;while(lo<hi){const mid=(lo+hi)>>1;if(frames[mid]<value)lo=mid+1;else hi=mid}
  const b=lo,a=Math.max(0,b-1),t=a===b?0:(value-frames[a])/(frames[b]-frames[a]);
  const arrays={};
  for(const [key,source] of Object.entries(bin.arrays)){
    if(key==='body_parent_index'){arrays[key]=source;continue}
    const stride=source.length/bin.header.frame_count;if(!Number.isInteger(stride))throw Error('Invalid render block: '+key);
    const data=Float32Array.from({length:stride},(_,i)=>source[a*stride+i]*(1-t)+source[b*stride+i]*t);
    if(key.endsWith('_quat'))for(let i=0;i<stride;i+=4)data.set(slerp(Array.from(source.slice(a*stride+i,a*stride+i+4)),Array.from(source.slice(b*stride+i,b*stride+i+4)),t),i);
    arrays[key]=data;
  }
  return {header:{...bin.header,frame_count:1},arrays};
}
window.MevaMotionData={fromJSON,fromMevaCsv,sample};
})();
