/* Borion Finance — TAGs contextuais (V7.12.1)
   TAG não substitui categoria: categoria classifica o que é; TAG conecta lançamentos
   ao mesmo contexto (viagem, projeto, evento etc.). IDs estáveis permitem renomear,
   arquivar/restaurar e filtrar o histórico sem reescrever os lançamentos. */
(function(){
  'use strict';

  function data(){ return (typeof S!=='undefined'&&S.data)?S.data:null; }
  function now(){ return Date.now(); }
  let tagIndexRef=null,tagIndexLen=-1,tagIndexMap=null;
  function normalizeName(value){
    return String(value==null?'':value).trim().replace(/\s+/g,' ').toLocaleLowerCase('pt-BR');
  }
  function cleanDisplayName(value){ return String(value==null?'':value).trim().replace(/\s+/g,' '); }
  function cleanIds(ids){
    const seen=new Set(),out=[];
    (Array.isArray(ids)?ids:[]).forEach(id=>{ const v=String(id||'').trim(); if(v&&!seen.has(v)){seen.add(v);out.push(v);} });
    return out;
  }
  function ensure(){
    const d=data(); if(!d)return [];
    if(!Array.isArray(d.tags))d.tags=[];
    const list=d.tags;
    const seenNames=new Set(),seenIds=new Set();
    let normalized=true;
    for(let i=0;i<list.length;i++){
      const raw=list[i];
      if(!raw||typeof raw!=='object'){normalized=false;break;}
      const name=cleanDisplayName(raw.name||raw.nome||'');
      const id=String(raw.id||'').trim();
      const normalizedName=normalizeName(name);
      if(!name||!id||seenIds.has(id)||seenNames.has(normalizedName)||raw.name!==name||raw.normalizedName!==normalizedName||typeof raw.archived!=='boolean'){
        normalized=false;break;
      }
      seenIds.add(id);seenNames.add(normalizedName);
    }
    if(normalized)return list;

    const out=[],outNames=new Set(),outIds=new Set();
    list.forEach((raw,index)=>{
      if(!raw||typeof raw!=='object')return;
      const name=cleanDisplayName(raw.name||raw.nome||'');
      if(!name)return;
      const normalizedName=normalizeName(name);
      if(outNames.has(normalizedName))return;
      let id=String(raw.id||'').trim();
      if(!id||outIds.has(id))id='tag_'+(typeof uid==='function'?uid():String(now())+'_'+index);
      const createdAt=Number(raw.createdAt)||now(),updatedAt=Number(raw.updatedAt)||createdAt;
      const tag=Object.assign({},raw,{id,name,normalizedName,archived:raw.archived===true,createdAt,updatedAt});
      if(tag.archived&&!tag.archivedAt)tag.archivedAt=updatedAt;
      if(!tag.archived)delete tag.archivedAt;
      outIds.add(id);outNames.add(normalizedName);out.push(tag);
    });
    d.tags=out;
    tagIndexRef=null;tagIndexLen=-1;tagIndexMap=null;
    return out;
  }
  function all(){ return ensure().slice(); }
  function byId(){
    const list=ensure();
    if(tagIndexRef!==list||tagIndexLen!==list.length||!tagIndexMap){tagIndexRef=list;tagIndexLen=list.length;tagIndexMap=new Map(list.map(tag=>[String(tag.id),tag]));}
    return tagIndexMap;
  }
  function get(id){ return byId().get(String(id||''))||null; }
  function getMany(ids){ const map=byId(); return cleanIds(ids).map(id=>map.get(id)).filter(Boolean); }
  function findByName(name){ const key=normalizeName(name); return ensure().find(tag=>tag.normalizedName===key)||null; }
  function active(){ return ensure().filter(tag=>!tag.archived).sort((a,b)=>a.name.localeCompare(b.name,'pt-BR',{sensitivity:'base'})); }
  function archived(){ return ensure().filter(tag=>tag.archived).sort((a,b)=>a.name.localeCompare(b.name,'pt-BR',{sensitivity:'base'})); }
  function persist(source){
    if(typeof saveCurrentData==='function')saveCurrentData({source:source||'tags_change'});
  }
  function create(name,options={}){
    const display=cleanDisplayName(name); if(!display)return {ok:false,error:'Digite um nome para a TAG.'};
    const existing=findByName(display);
    if(existing){
      if(existing.archived&&options.restore===true){ existing.archived=false;delete existing.archivedAt;existing.updatedAt=now(); if(options.persist!==false)persist('tag_restore_inline'); return {ok:true,tag:existing,restored:true,existing:true}; }
      return {ok:true,tag:existing,existing:true,archived:existing.archived};
    }
    const tag={id:'tag_'+(typeof uid==='function'?uid():String(now())),name:display,normalizedName:normalizeName(display),archived:false,createdAt:now(),updatedAt:now()};
    ensure().push(tag);tagIndexLen=-1;
    if(options.persist!==false)persist(options.source||'tag_create');
    return {ok:true,tag,created:true};
  }
  function rename(id,newName){
    const list=ensure(),tag=list.find(item=>String(item.id)===String(id||''));if(!tag)return {ok:false,error:'TAG não encontrada.'};
    const display=cleanDisplayName(newName);if(!display)return {ok:false,error:'Digite um nome para a TAG.'};
    const normalized=normalizeName(display),collision=list.find(item=>item.normalizedName===normalized&&String(item.id)!==String(tag.id));
    if(collision)return {ok:false,error:'Já existe uma TAG com esse nome.'};
    tag.name=display;tag.normalizedName=normalized;tag.updatedAt=now();persist('tag_rename');return {ok:true,tag};
  }
  function archiveTag(id){ const tag=get(id);if(!tag)return false;tag.archived=true;tag.archivedAt=now();tag.updatedAt=tag.archivedAt;persist('tag_archive');return true; }
  function restoreTag(id){ const tag=get(id);if(!tag)return false;tag.archived=false;delete tag.archivedAt;tag.updatedAt=now();persist('tag_restore');return true; }
  function entityIds(entity){ return cleanIds(entity&&entity.tagIds); }
  function setEntityIds(entity,ids){ if(entity&&typeof entity==='object')entity.tagIds=cleanIds(ids); return entity&&entity.tagIds||[]; }
  function entityMatches(entity,selectedIds,mode='any'){
    const selected=cleanIds(selectedIds);if(!selected.length)return true;
    const own=new Set(entityIds(entity));
    return mode==='all'?selected.every(id=>own.has(id)):selected.some(id=>own.has(id));
  }
  function namesForEntity(entity){ return getMany(entityIds(entity)).map(tag=>tag.name); }
  function searchMatches(entity,query){
    const q=normalizeName(query);if(!q)return true;
    const name=normalizeName(entity&&entity.nome||entity&&entity.descricao||'');
    if(name.includes(q))return true;
    return namesForEntity(entity).some(name=>normalizeName(name).includes(q));
  }
  function usageDetails(tagId){
    const id=String(tagId||''),d=data()||{};let total=0;const parts=[];
    const add=(label,n)=>{n=Number(n)||0;if(n>0){total+=n;parts.push(`${n} ${label}`);}};
    add('receita(s)',(d.transacoes||[]).filter(x=>x&&x.tipo==='receita'&&entityIds(x).includes(id)).length);
    add('despesa(s) variável(is)',(d.transacoes||[]).filter(x=>x&&x.tipo==='variavel'&&entityIds(x).includes(id)).length);
    add('despesa(s) fixa(s)',(d.fixas||[]).filter(x=>x&&entityIds(x).includes(id)).length);
    const cardRefs=(d.cartoes||[]).reduce((n,c)=>n+(c.parcelas||[]).filter(p=>p&&entityIds(p).includes(id)).length,0);
    const boletoRefs=(d.boletos||[]).filter(b=>b&&entityIds(b).includes(id)).length;
    return {total,parts,cardRefs,boletoRefs,allReferences:total+cardRefs+boletoRefs};
  }
  function stripFromAll(tagId){
    const id=String(tagId||''),d=data()||{};
    const strip=entity=>{if(!entity)return;const next=entityIds(entity).filter(x=>x!==id);if(next.length!==entityIds(entity).length)entity.tagIds=next;};
    (d.transacoes||[]).forEach(strip);(d.fixas||[]).forEach(strip);
    (d.cartoes||[]).forEach(c=>(c.parcelas||[]).forEach(strip));(d.boletos||[]).forEach(strip);
  }
  function deleteTag(id){
    const tag=get(id);if(!tag)return false;
    stripFromAll(id);
    if(window.BorionDataActions6401&&typeof BorionDataActions6401.deleteEntity==='function'){
      return BorionDataActions6401.deleteEntity({collection:'tags',entityId:String(id),reason:'tag_delete'});
    }
    const d=data();d.tags=(d.tags||[]).filter(t=>String(t.id)!==String(id));persist('tag_delete');return true;
  }
  function tagNames(ids){ return getMany(ids).map(tag=>tag.name); }

  function pendingIds(root){
    return cleanIds(String(root&&root.dataset&&root.dataset.pendingTagIds||'').split(','));
  }
  function addPending(root,id){
    if(!root)return;const ids=pendingIds(root);const value=String(id||'');if(value&&!ids.includes(value)){ids.push(value);root.dataset.pendingTagIds=ids.join(',');}
  }
  function cleanupPending(root){
    if(!root)return;
    const ids=pendingIds(root);if(!ids.length)return;
    const d=data();if(!d)return;
    ids.forEach(id=>{const usage=usageDetails(id);if(usage.allReferences===0)d.tags=(d.tags||[]).filter(tag=>String(tag&&tag.id)!==id);});
    root.dataset.pendingTagIds='';tagIndexRef=null;tagIndexLen=-1;tagIndexMap=null;
  }
  function selectorHTML(prefix,initialIds=[],options={}){
    const ids=cleanIds(initialIds);const value=ids.join(',');
    const helper=options.helper===false?'':`<small class="borion-tag-helper">Agrupe por viagem, projeto ou contexto sem alterar a categoria.</small>`;
    return `<div class="field borion-tag-field" id="${esc(prefix)}_tag_field" data-borion-tag-selector="${esc(prefix)}">
      <label for="${esc(prefix)}_tag_search">Tags <span class="borion-tag-optional">opcional</span></label>
      ${helper}
      <div class="borion-tag-control" id="${esc(prefix)}_tag_control">
        <div class="borion-tag-selected" id="${esc(prefix)}_tag_chips"></div>
        <input type="search" id="${esc(prefix)}_tag_search" autocomplete="off" placeholder="Buscar ou criar TAG…" aria-label="Buscar ou criar TAG"/>
        <button type="button" class="borion-tag-chevron" id="${esc(prefix)}_tag_toggle" aria-label="Abrir TAGs">⌄</button>
      </div>
      <input type="hidden" id="${esc(prefix)}_tag_ids" value="${esc(value)}"/>
      <div class="borion-tag-menu hidden" id="${esc(prefix)}_tag_menu"></div>
    </div>`;
  }
  function readSelector(prefix){ const el=document.getElementById(prefix+'_tag_ids');return cleanIds(String(el&&el.value||'').split(',')); }
  function writeSelector(prefix,ids){ const el=document.getElementById(prefix+'_tag_ids');if(el)el.value=cleanIds(ids).join(','); }
  function renderSelector(prefix){
    const root=document.getElementById(prefix+'_tag_field');if(!root)return;
    const chips=document.getElementById(prefix+'_tag_chips'),menu=document.getElementById(prefix+'_tag_menu'),input=document.getElementById(prefix+'_tag_search');
    if(!chips||!menu||!input)return;
    const selected=readSelector(prefix),selectedSet=new Set(selected),map=byId();
    chips.innerHTML=selected.map(id=>{const tag=map.get(id);if(!tag)return '';return `<span class="borion-tag-chip ${tag.archived?'is-archived':''}" title="${tag.archived?'TAG arquivada':''}"><span>${esc(tag.name)}</span>${tag.archived?'<i>arquivada</i>':''}<button type="button" data-tag-remove="${esc(id)}" aria-label="Remover ${esc(tag.name)}">×</button></span>`;}).join('');
    chips.querySelectorAll('[data-tag-remove]').forEach(btn=>btn.onclick=e=>{e.stopPropagation();writeSelector(prefix,selected.filter(id=>id!==btn.dataset.tagRemove));renderSelector(prefix);input.focus();});
    const q=normalizeName(input.value),options=active().filter(tag=>!selectedSet.has(String(tag.id))&&(!q||tag.normalizedName.includes(q)));
    const exact=findByName(input.value);
    const rows=options.map(tag=>`<button type="button" class="borion-tag-option" data-tag-pick="${esc(tag.id)}"><span class="borion-tag-option-dot"></span><span>${esc(tag.name)}</span></button>`).join('');
    let action='';
    const display=cleanDisplayName(input.value);
    if(display){
      if(exact&&exact.archived&&!selectedSet.has(String(exact.id))) action=`<button type="button" class="borion-tag-create" data-tag-restore="${esc(exact.id)}"><b>↺</b><span>Restaurar e usar <strong>${esc(exact.name)}</strong></span></button>`;
      else if(!exact) action=`<button type="button" class="borion-tag-create" data-tag-create="1"><b>+</b><span>Criar <strong>${esc(display)}</strong></span></button>`;
    }
    menu.innerHTML=(rows||(!action?'<div class="borion-tag-empty">Nenhuma TAG ativa encontrada.</div>':''))+action;
    menu.querySelectorAll('[data-tag-pick]').forEach(btn=>btn.onclick=()=>{writeSelector(prefix,selected.concat(btn.dataset.tagPick));input.value='';renderSelector(prefix);menu.classList.remove('hidden');input.focus();});
    const createBtn=menu.querySelector('[data-tag-create]');if(createBtn)createBtn.onclick=()=>{const result=create(input.value,{persist:false,source:'tag_create_inline'});if(!result.ok){toast(result.error);return;}if(result.created)addPending(root,result.tag.id);writeSelector(prefix,selected.concat(result.tag.id));input.value='';renderSelector(prefix);menu.classList.remove('hidden');input.focus();toast('TAG criada.');};
    const restoreBtn=menu.querySelector('[data-tag-restore]');if(restoreBtn)restoreBtn.onclick=()=>{const tag=get(restoreBtn.dataset.tagRestore);if(tag){restoreTag(tag.id);writeSelector(prefix,selected.concat(tag.id));input.value='';renderSelector(prefix);menu.classList.remove('hidden');input.focus();toast('TAG restaurada e selecionada.');}};
  }
  function mountSelector(prefix){
    const root=document.getElementById(prefix+'_tag_field');if(!root||root.dataset.tagMounted==='1')return;
    root.dataset.tagMounted='1';const input=document.getElementById(prefix+'_tag_search'),menu=document.getElementById(prefix+'_tag_menu'),toggle=document.getElementById(prefix+'_tag_toggle'),control=document.getElementById(prefix+'_tag_control');
    const overlay=root.closest('.modal-overlay');if(overlay&&!root.dataset.tagCleanupBound){root.dataset.tagCleanupBound='1';overlay.addEventListener('borion:modal-closing',()=>cleanupPending(root),{once:true});}
    const open=()=>{renderSelector(prefix);menu.classList.remove('hidden');};
    input.addEventListener('focus',open);input.addEventListener('input',open);input.addEventListener('keydown',event=>{
      if(event.key==='Escape'){menu.classList.add('hidden');input.blur();return;}
      if(event.key==='Enter'){
        event.preventDefault();const exact=findByName(input.value);const selected=readSelector(prefix);
        if(exact){if(exact.archived)restoreTag(exact.id);if(!selected.includes(String(exact.id)))writeSelector(prefix,selected.concat(String(exact.id)));input.value='';renderSelector(prefix);menu.classList.remove('hidden');return;}
        const display=cleanDisplayName(input.value);if(display){const result=create(display,{persist:false,source:'tag_create_inline'});if(result.ok){if(result.created)addPending(root,result.tag.id);writeSelector(prefix,selected.concat(result.tag.id));input.value='';renderSelector(prefix);menu.classList.remove('hidden');toast('TAG criada.');}}
      }
    });
    toggle.onclick=event=>{event.stopPropagation();if(menu.classList.contains('hidden')){open();input.focus();}else menu.classList.add('hidden');};
    control.onclick=()=>{input.focus();open();};
    renderSelector(prefix);
    if(!window.__borionTagOutsideBound){
      window.__borionTagOutsideBound=true;document.addEventListener('click',event=>{document.querySelectorAll('[data-borion-tag-selector]').forEach(node=>{if(!node.contains(event.target)){const m=node.querySelector('.borion-tag-menu');if(m)m.classList.add('hidden');}});});
    }
  }

  function settingsRows(view){
    const list=view==='archived'?archived():active();
    return list.map(tag=>{const usage=usageDetails(tag.id);return `<div class="borion-tag-settings-item" data-tag-settings-name="${esc(tag.normalizedName)}">
      <div class="borion-tag-settings-main"><span class="borion-tag-settings-icon">#</span><div><strong>${esc(tag.name)}</strong><small>${usage.total} lançamento${usage.total===1?'':'s'}${tag.archived?' · arquivada':''}</small></div></div>
      <div class="borion-tag-settings-actions">${tag.archived?`<button class="btn-outline btn-sm" onclick="BorionTags.settingsRestore('${esc(tag.id)}')">Restaurar</button>`:`<button class="btn-outline btn-sm" onclick="BorionTags.settingsRename('${esc(tag.id)}')">Renomear</button><button class="btn-outline btn-sm" onclick="BorionTags.settingsArchive('${esc(tag.id)}')">Arquivar</button>`}<button class="cat-mini-btn danger" onclick="BorionTags.settingsDelete('${esc(tag.id)}')" title="Excluir definitivamente">×</button></div>
    </div>`;}).join('');
  }
  function renderSettings(){
    ensure();const view=(typeof S!=='undefined'&&S.tagSettingsView)==='archived'?'archived':'active';
    const activeCount=active().length,archivedCount=archived().length;
    return `<div class="settings-section settings-hero-section borion-tags-hero"><div class="borion-tags-settings-head"><div><h3>Tags</h3><p class="desc">Use TAGs para viagens, projetos e eventos. Arquivar tira da rotina sem apagar o histórico.</p></div><button class="btn btn-primary btn-sm" onclick="BorionTags.settingsCreate()">+ Nova TAG</button></div></div>
      <div class="settings-section borion-tags-settings-panel">
        <div class="borion-tags-settings-toolbar"><div class="segmented-toggle borion-tags-segment"><button type="button" class="${view==='active'?'active':''}" onclick="BorionTags.setSettingsView('active')">Ativas <span>${activeCount}</span></button><button type="button" class="${view==='archived'?'active':''}" onclick="BorionTags.setSettingsView('archived')">Arquivadas <span>${archivedCount}</span></button></div><input type="search" class="borion-tags-settings-search" placeholder="Pesquisar TAGs…" oninput="BorionTags.filterSettingsRows(this.value)"/></div>
        <div class="borion-tag-settings-list">${settingsRows(view)||`<div class="empty-note">${view==='archived'?'Nenhuma TAG arquivada.':'Nenhuma TAG criada ainda.'}</div>`}</div>
        <div class="borion-tags-settings-foot"><span>TAG arquivada continua disponível nos filtros históricos e nos lançamentos antigos.</span></div>
      </div>`;
  }

  const api={
    ensure,all,active,archived,get,getMany,findByName,normalizeName,cleanIds,create,rename,archive:archiveTag,restore:restoreTag,deleteTag,entityIds,setEntityIds,entityMatches,namesForEntity,searchMatches,usageDetails,tagNames,selectorHTML,readSelector,writeSelector,mountSelector,renderSelector,cleanupPending,renderSettings,
    setSettingsView(view){S.tagSettingsView=view==='archived'?'archived':'active';renderView();},
    filterSettingsRows(value){const q=normalizeName(value);document.querySelectorAll('.borion-tag-settings-item').forEach(row=>{row.style.display=!q||String(row.dataset.tagSettingsName||'').includes(q)?'':'none';});},
    settingsCreate(){openModal({title:'Nova TAG',sub:'Crie um contexto reutilizável. Você poderá arquivar depois sem perder o histórico.',fields:[{key:'nome',label:'Nome da TAG',type:'text',placeholder:'Ex.: Viagem Barretos 2026'}],saveLabel:'Criar TAG',onSave(v){const result=create(v.nome,{persist:true,source:'tag_create_settings'});if(!result.ok){toast(result.error);return;}if(result.existing){toast(result.archived?'Essa TAG já existe e está arquivada.':'Essa TAG já existe.');return;}closeModal();renderView();toast('TAG criada.');}});},
    settingsRename(id){const tag=get(id);if(!tag)return;openModal({title:'Renomear TAG',sub:'Os lançamentos continuam vinculados pelo ID; o histórico não é reescrito.',fields:[{key:'nome',label:'Nome da TAG',type:'text',default:tag.name}],saveLabel:'Salvar TAG',onSave(v){const result=rename(id,v.nome);if(!result.ok){toast(result.error);return;}closeModal();renderView();toast('TAG renomeada.');}});},
    settingsArchive(id){const tag=get(id);if(!tag)return;openConfirmModal({title:'Arquivar TAG?',text:`“${tag.name}” deixará de aparecer na lista padrão de novos lançamentos, mas continuará nos lançamentos antigos e nos filtros históricos.`,confirmLabel:'Arquivar TAG',cancelLabel:'Cancelar',onConfirm(){archiveTag(id);renderView();toast('TAG arquivada.');}});},
    settingsRestore(id){const tag=get(id);if(!tag)return;restoreTag(id);renderView();toast('TAG restaurada.');},
    settingsDelete(id){const tag=get(id);if(!tag)return;const usage=usageDetails(id);if(usage.allReferences>0){openConfirmModal({title:'Excluir TAG definitivamente?',text:`“${tag.name}” está vinculada a ${usage.total} lançamento${usage.total===1?'':'s'}. O recomendado é arquivar. Se continuar, somente a TAG será removida dos vínculos; nenhum lançamento financeiro será excluído.`,confirmLabel:'Remover vínculos e excluir',cancelLabel:'Cancelar',variant:'danger',onConfirm(){deleteTag(id);renderView();toast('TAG excluída. Os lançamentos foram preservados.');}});}else{openConfirmModal({title:'Excluir TAG?',text:`“${tag.name}” não está vinculada a nenhum lançamento.`,confirmLabel:'Excluir TAG',cancelLabel:'Cancelar',variant:'danger',onConfirm(){deleteTag(id);renderView();toast('TAG excluída.');}});}}
  };
  window.BorionTags=api;
  window.renderSettingsTags=renderSettings;
})();
