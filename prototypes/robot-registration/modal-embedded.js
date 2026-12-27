if(new URLSearchParams(location.search).get('embedded')==='1'){
 document.documentElement.classList.add('modal-embedded');
 const notify=action=>parent.postMessage({type:'robot-prototype-view',action,expanded:!document.querySelector('#cards')},'*');
 window.addEventListener('message',e=>{if(e.source!==parent||e.data?.type!=='robot-prototype-host')return;const {action,locale}=e.data;if(action==='language')window.dispatchEvent(new CustomEvent('meva:language-changed',{detail:{locale}}));if(action==='list')list();if(action==='new'){list();document.querySelector('[data-action="new"]').click()}});
 document.addEventListener('keydown',e=>{if(e.key==='Escape'){e.preventDefault();notify('close')}});
 new MutationObserver(()=>notify('view')).observe(document.querySelector('#app'),{childList:true});
 // Confirmation stays inline within the current modal; no nested dialog.
 confirmAction=function(text){return new Promise(resolve=>{const box=document.createElement('section');box.className='inline-confirm';box.setAttribute('role','group');const p=document.createElement('p');p.textContent=text;const yes=document.createElement('button'),no=document.createElement('button');yes.textContent='続ける';no.textContent='キャンセル';yes.className='primary';box.append(p,no,yes);document.querySelector('#app').prepend(box);const finish=v=>{box.remove();resolve(v)};yes.onclick=()=>finish(true);no.onclick=()=>finish(false);no.focus()})};
 notify('ready');
}
