// File:// compatible adapter: same setting key and event as app/assets/js/i18n.js.
// No shared app file is changed and no production API is called.
(()=>{
 const dict=window.PrototypeTranslations,key='mevaCloud.language',records=new WeakMap();
 let locale='en';try{locale=localStorage.getItem(key)||'en'}catch{}if(!['ja','en'].includes(locale))locale='en';
 const entries=Object.entries(dict).sort((a,b)=>b[0].length-a[0].length);
 const pattern=new RegExp(entries.map(([k])=>k.replace(/[.*+?^${}()|[\]\\]/g,'\\$&')).join('|'),'g');
 const translate=s=>locale==='ja'?s:s.replace(pattern,k=>dict[k]);
 function update(node,attr){const value=attr?node.getAttribute(attr):node.nodeValue;if(!value)return;let r=records.get(node);if(!r){r={};records.set(node,r)}const k=attr||'text';if(!r[k]||r[k].last!==value)r[k]={source:value,last:value};const out=translate(r[k].source);if(out!==value){if(attr)node.setAttribute(attr,out);else node.nodeValue=out}r[k].last=out}
 function apply(){document.documentElement.lang=locale;const w=document.createTreeWalker(document.body,NodeFilter.SHOW_TEXT);let n;while(n=w.nextNode()){if(!n.parentElement.closest('script,style,textarea,[data-user-content]'))update(n)}document.querySelectorAll('[placeholder],[aria-label],[title]').forEach(el=>['placeholder','aria-label','title'].forEach(a=>update(el,a)));document.querySelector('#prototype-language').value=locale}
 const select=document.createElement('select');select.id='prototype-language';select.setAttribute('aria-label','言語');select.innerHTML='<option value="ja">日本語</option><option value="en">English</option>';document.querySelector('.header-right').prepend(select);
 function setLocale(code){locale=code;try{localStorage.setItem(key,code)}catch{}window.dispatchEvent(new CustomEvent('meva:language-changed',{detail:{locale:code}}))}
 select.onchange=()=>setLocale(select.value);window.addEventListener('meva:language-changed',e=>{locale=e.detail.locale;apply()});window.addEventListener('storage',e=>{if(e.key===key&&['ja','en'].includes(e.newValue)){locale=e.newValue;apply()}});
 new MutationObserver(()=>apply()).observe(document.body,{childList:true,subtree:true,characterData:true});apply();
})();
