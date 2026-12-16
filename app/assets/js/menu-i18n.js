/* Localize only the existing user menu; keep its DOM and compute handlers. */
(()=>{
 const menu=document.getElementById('userMenu'),i18n=window.MevaI18n;if(!menu||!i18n)return;
 const section=menu.querySelector('.user-menu-section'),heading=section?.querySelector('.user-menu-label');
 if(!section)return;
 const block=document.createElement('div');block.className='user-menu-section menu-language-section';
 const label=document.createElement('label');label.className='user-menu-label';label.htmlFor='menuLanguage';label.textContent='Language';
 const select=document.createElement('select');select.id='menuLanguage';select.className='menu-language-select';select.disabled=true;
 const status=document.createElement('div');status.className='menu-language-status';status.setAttribute('role','status');
 block.append(label,select,status);menu.append(block);
 const role=document.getElementById('userMenuRole'),roleKeys={Admin:'role.admin',User:'role.user',Worker:'role.worker',Supervisor:'role.supervisor','System Admin':'role.system_admin'};
 let roleKey,lastRole;
 function renderRole(){
  if(!role)return;
  const current=role.textContent.trim();
  if(roleKeys[current])roleKey=roleKeys[current];else if(current!==lastRole)roleKey=null;
  if(roleKey){lastRole=i18n.text(roleKey);if(role.textContent!==lastRole)role.textContent=lastRole}
 }
 function render(){
  menu.lang=i18n.locale;
  if(heading)heading.textContent=i18n.text('menu.compute');
  for(const [value,key] of [['local_python','menu.local'],['remote_python','menu.remote']]){
   const span=menu.querySelector(`input[name="computeBackend"][value="${value}"]`)?.closest('label')?.querySelector('span');
   if(span)span.textContent=i18n.text(key);
  }
  label.textContent=i18n.text('menu.language');select.setAttribute('aria-label',label.textContent);select.value=i18n.locale;renderRole();
 }
 select.addEventListener('change',async()=>{
  select.disabled=true;status.textContent='';
  try{await i18n.setLocale(select.value)}catch{select.value=i18n.locale;status.textContent=i18n.text('menu.languageError')}
  finally{select.disabled=false}
 });
 i18n.ready.then(()=>{
  for(const item of i18n.languages)select.add(new Option(item.label,item.code));
  select.disabled=false;render();window.addEventListener('meva:language-changed',render);
  if(role)new MutationObserver(renderRole).observe(role,{childList:true,characterData:true,subtree:true});
 }).catch(()=>{block.hidden=true});
})();
