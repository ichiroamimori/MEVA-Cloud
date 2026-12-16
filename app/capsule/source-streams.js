(()=>{
const element=(tag,text,className)=>{const node=document.createElement(tag);if(text!=null)node.textContent=text;if(className)node.className=className;return node};
const number=value=>Number.isFinite(value)?value.toLocaleString(undefined,{maximumFractionDigits:3}):'—';
window.MevaSourceStreams={async render(capsule,table,count){
 const response=await fetch('/api/sources/capsules/'+encodeURIComponent(capsule)+'/streams');
 const data=await response.json();if(!response.ok)throw Error(data.detail||'Source Dataの取得に失敗しました');
 table.replaceChildren();
 const head=document.createElement('thead'),header=document.createElement('tr');
 for(const title of ['DATA TYPE','SAMPLING RATE','COUNT','DURATION','START TIME','STATUS'])header.append(element('th',title));head.append(header);table.append(head);
 count.textContent=data.recordings.length+' recordings / '+data.stream_count+' streams';
 for(const source of data.recordings){
  const body=document.createElement('tbody'),record=element('tr',null,'stream-recording');
  const type=element('th',source.type);type.scope='row';const name=element('td',source.name);name.colSpan=5;record.append(type,name);body.append(record);
  const note=element('tr',null,'stream-note');const label=element('th','NOTE');label.scope='row';const noteCell=document.createElement('td');noteCell.colSpan=5;const noteText=element('div',source.note);noteText.title=source.note;noteCell.append(noteText);note.append(label,noteCell);body.append(note);
  for(const stream of source.streams){
   const row=element('tr',null,'stream-data'),type=element('td',stream.data_type);
   if(stream.media_type){type.dataset.mediaType=stream.media_type;if(stream.media_number!=null)type.dataset.mediaNumber=stream.media_number}
   row.append(type);
   for(const text of [stream.sampling_rate_hz==null?'—':number(stream.sampling_rate_hz)+' Hz',stream.frame_count==null?'—':number(stream.frame_count)+' frames',stream.duration_seconds==null?'—':number(stream.duration_seconds)+' s',stream.start_time||'—',stream.status==='ready'?'Available':'Not analyzed'])row.append(element('td',text));
   if(stream.error)row.lastChild.title=stream.error;
   body.append(row);
  }
  if(!source.streams.length){const row=document.createElement('tr'),cell=element('td','No displayable source data');cell.colSpan=6;row.append(cell);body.append(row)}
  table.append(body);
 }
 if(!data.recordings.length){const body=document.createElement('tbody'),row=document.createElement('tr'),cell=element('td','No source data');cell.colSpan=6;row.append(cell);body.append(row);table.append(body)}
 window.MevaI18n?.apply(table);
}};
})();
