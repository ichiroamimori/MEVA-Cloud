/* Shared locale registry/dictionaries. No page-wide DOM translation. */
(()=>{
 const base='/assets/languages/',storageKey='mevaCloud.language',cache=new Map();
 const version=new URL(document.currentScript.src).searchParams.get('v');
 let registry,locale,fallback={},dictionary={},revision=0;
 function resolve(preferences,languages,defaultCode){
  const codes=languages.map(item=>item.code);
  for(const preference of preferences){
   const candidate=String(preference||'').replaceAll('_','-').toLowerCase();
   const exact=codes.find(code=>code.toLowerCase()===candidate);if(exact)return exact;
   const primary=candidate.split('-')[0],match=codes.find(code=>code.toLowerCase()===primary);if(match)return match;
  }
  return defaultCode;
 }
 async function resource(file){
  const url=new URL(file,new URL(base,location.origin));
  if(url.origin!==location.origin||!url.pathname.startsWith(base))throw Error('Invalid locale resource');
  if(version)url.searchParams.set('v',version);
  const response=await fetch(url,{cache:'no-cache'});if(!response.ok)throw Error('Locale resource unavailable');return response.json();
 }
 function load(code){
  if(!cache.has(code)){
   const item=registry.languages.find(item=>item.code===code);
   if(!item)return Promise.reject(Error('Unknown locale'));
   const pending=resource(item.file).catch(error=>{cache.delete(code);throw error});cache.set(code,pending);
  }
  return cache.get(code);
 }
 function lookup(table,key){return table[key]??key.split('.').reduce((value,part)=>value?.[part],table)}
 function text(key){const value=lookup(dictionary,key)??lookup(fallback,key);return typeof value==='string'?value:key}
 async function setLocale(code,{persist=true}={}){
  if(!registry.languages.some(item=>item.code===code))throw Error('Unknown locale');
  const request=++revision;const next=await load(code);if(request!==revision)return;
  dictionary=next;locale=code;
  if(persist)try{localStorage.setItem(storageKey,code)}catch{}
  window.dispatchEvent(new CustomEvent('meva:language-changed',{detail:{locale:code}}));
 }
 function mediaLabel(kind,number){return text('media.'+kind)+(number==null?'':' '+number)}
 function apply(root=document){root.querySelectorAll('[data-i18n]').forEach(el=>{el.textContent=text(el.dataset.i18n)});root.querySelectorAll('[data-i18n-aria]').forEach(el=>el.setAttribute('aria-label',text(el.dataset.i18nAria)));root.querySelectorAll('[data-i18n-title]').forEach(el=>el.title=text(el.dataset.i18nTitle));root.querySelectorAll('[data-media-type]').forEach(el=>{el.textContent=mediaLabel(el.dataset.mediaType,el.dataset.mediaNumber)})}
 window.addEventListener('meva:language-changed',()=>apply());
 const ready=(async()=>{
  registry=await resource('locales.json');
  if(!Array.isArray(registry.languages)||!registry.languages.some(item=>item.code===registry.fallback))throw Error('Invalid locale registry');
  fallback=await load(registry.fallback);
  let saved;try{saved=localStorage.getItem(storageKey)}catch{}
  const preferred=resolve([saved||registry.fallback],registry.languages,registry.fallback);
  try{await setLocale(preferred,{persist:false})}catch{await setLocale(registry.fallback,{persist:false})}
 })();
 window.MevaI18n={ready,text,mediaLabel,setLocale,resolve,apply,get locale(){return locale},get languages(){return registry?.languages||[]}};
})();
