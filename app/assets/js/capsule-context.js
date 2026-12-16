/* Shared Capsule context: breadcrumb, ID/summary, title and action alignment. */
(()=>{
const params=new URLSearchParams(location.search),cap=params.get('capsule');
class MevaCapsuleContext extends HTMLElement{
 connectedCallback(){
  if(this.dataset.mounted)return;this.dataset.mounted='true';
  this.parentElement.classList.add('capsule-context-page');
  const actions=[...this.childNodes];
  const link=this.hasAttribute('capsule-link')?' capsule-link':'';
  this.innerHTML='<div class="capsule-context-top"><meva-breadcrumb'+link+'></meva-breadcrumb><div class="capsule-context-meta"><span id="capsuleSummary"></span><span id="frameCount"></span></div></div>';
  if(!this.hasAttribute('hide-title')){
   const row=document.createElement('div');row.className='capsule-context-title';
   const identity=document.createElement('div');identity.className='capsule-context-identity';
   const title=document.createElement('h1');title.id='title';title.textContent=this.getAttribute('heading')||params.get('title')||'Capsule';
   const id=document.createElement('span');id.id='capsuleId';id.textContent=cap||'';
   identity.append(title,id);const tools=document.createElement('div');tools.className='capsule-context-actions';tools.append(...actions);row.append(identity,tools);this.append(row);
   new MutationObserver(()=>{for(const child of [...this.children])if(child!==row&&!child.classList.contains('capsule-context-top'))tools.append(child)}).observe(this,{childList:true});
  }
  this.update({id:cap,title:params.get('title')||cap||'Capsule'});
  window.addEventListener('meva:capsule-context',event=>this.update(event.detail));
  if(cap)fetch('/api/sources/capsules/'+encodeURIComponent(cap)).then(r=>r.ok?r.json():null).then(data=>{if(data)this.update(data)}).catch(()=>{});
 }
 update(data){
  this.querySelector('#capsuleSummary').textContent=(data.id||cap||'')+' / '+(data.title||'Capsule');
  const title=this.querySelector('#title');if(title&&!this.hasAttribute('heading'))title.textContent=data.title||'Capsule';
 }
}
customElements.define('meva-capsule-context',MevaCapsuleContext);
})();
