/* Shared translated help. Computation and page labels remain untouched. */
(()=>{
"use strict";
const i18n=window.MevaI18n;if(!i18n)return;
let active=null,pinned=false,timer,sequence=0;
const popup=document.createElement('div');popup.id='meva-help-popover';popup.className='help-popover';popup.hidden=true;popup.setAttribute('role','tooltip');
if(typeof popup.showPopover==='function')popup.setAttribute('popover','manual');
const heading=document.createElement('strong'),body=document.createElement('p');popup.append(heading,body);document.body.append(popup);
function term(button){return i18n.text(button.dataset.help+'.label')}
function label(button){return i18n.text('common.help')+': '+term(button)}
function refresh(root=document){
 const buttons=[...(root.matches?.('button[data-help]')?[root]:[]),...root.querySelectorAll('button[data-help]')];
 for(const button of buttons){button.setAttribute('aria-label',label(button));button.setAttribute('aria-controls',popup.id);if(button!==active)button.setAttribute('aria-expanded','false')}
}
function position(){
 if(!active||popup.hidden)return;
 const rect=active.getBoundingClientRect();
 if(!active.isConnected||!active.getClientRects().length){close();return}
 const width=popup.offsetWidth,height=popup.offsetHeight,gap=8,pad=12;
 const left=Math.max(pad,Math.min(rect.left,window.innerWidth-width-pad));
 let top=rect.bottom+gap;if(top+height>window.innerHeight-pad)top=rect.top-height-gap;
 popup.style.left=left+'px';popup.style.top=Math.max(pad,Math.min(top,window.innerHeight-height-pad))+'px';
}
function paint(){
 if(!active)return;
 heading.textContent=term(active);body.textContent=i18n.text(active.dataset.help+'.help');popup.lang=i18n.locale||'en';active.setAttribute('aria-label',label(active));position();
}
function close(){
 clearTimeout(timer);++sequence;
 if(active){active.setAttribute('aria-expanded','false');active.removeAttribute('aria-describedby')}
 if(popup.matches(':popover-open'))popup.hidePopover();popup.hidden=true;active=null;pinned=false;
}
function open(button,pin=false){
 clearTimeout(timer);if(button.disabled||button.getAttribute('aria-disabled')==='true')return;
 if(pinned&&!pin&&active!==button)return;
 if(active&&active!==button){active.setAttribute('aria-expanded','false');active.removeAttribute('aria-describedby')}
 active=button;pinned=pin||pinned;const token=++sequence;
 i18n.ready.then(()=>{
  if(token!==sequence||active!==button)return;
  popup.hidden=false;if(popup.hasAttribute('popover')&&!popup.matches(':popover-open'))popup.showPopover();
  button.setAttribute('aria-expanded','true');button.setAttribute('aria-describedby',popup.id);paint();
 }).catch(()=>{close()});
}
function scheduleClose(){clearTimeout(timer);if(!pinned)timer=setTimeout(close,160)}
document.addEventListener('pointerover',event=>{const button=event.target.closest?.('button[data-help]');if(button&&event.relatedTarget?.closest?.('button[data-help]')!==button)open(button)});
document.addEventListener('pointerout',event=>{const button=event.target.closest?.('button[data-help]');if(button&&button===active&&!button.contains(event.relatedTarget))scheduleClose()});
popup.addEventListener('pointerenter',()=>clearTimeout(timer));popup.addEventListener('pointerleave',scheduleClose);
document.addEventListener('focusin',event=>{const button=event.target.closest?.('button[data-help]');if(button)open(button)});
document.addEventListener('focusout',event=>{if(event.target===active&&!popup.contains(event.relatedTarget))scheduleClose()});
document.addEventListener('click',event=>{
 const button=event.target.closest?.('button[data-help]');
 if(button){event.preventDefault();event.stopPropagation();if(active===button&&pinned)close();else open(button,true)}
 else if(!popup.contains(event.target))close();
},true);
// Close help before a page-level Escape handler can interpret it as another action.
window.addEventListener('keydown',event=>{if(event.key==='Escape'&&active){event.preventDefault();event.stopPropagation();close()}},true);
window.addEventListener('resize',position);window.addEventListener('scroll',position,true);
window.addEventListener('meva:language-changed',()=>{refresh();paint()});
i18n.ready.then(()=>refresh()).catch(()=>{});
new MutationObserver(records=>{for(const record of records)for(const node of record.addedNodes)if(node.nodeType===1&&!popup.contains(node))refresh(node);if(active&&(!active.isConnected||!active.getClientRects().length))close()}).observe(document.body,{childList:true,subtree:true});
})();
