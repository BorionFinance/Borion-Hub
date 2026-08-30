/* Borion Desktop prototype runtime. Isolated from the production 7.12.6 source. */
(() => {
  window.__BORION_DESKTOP__ = true;
  window.BORION_DESKTOP_PROTOTYPE = true;

  const decodeNativeResponse=(value)=>{
    if(value instanceof Uint8Array)return JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(value));
    if(value instanceof ArrayBuffer)return JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(new Uint8Array(value)));
    if(ArrayBuffer.isView(value))return JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(new Uint8Array(value.buffer,value.byteOffset,value.byteLength)));
    return value;
  };
  const rawPayload=(payload)=>new TextEncoder().encode(JSON.stringify(payload&&typeof payload==='object'&&!Array.isArray(payload)?payload:{}));
  const tauriInvoke = async (command, payload={}) => {
    // The Rust host accepts only raw UTF-8 JSON. This avoids framework-side JSON
    // coercions and lets the native strict parser enforce duplicate/unicode/depth
    // rules before any payload reaches SQLite.
    if (window.__TAURI__ && window.__TAURI__.core && typeof window.__TAURI__.core.invoke === 'function') {
      return decodeNativeResponse(await window.__TAURI__.core.invoke(command, rawPayload(payload)));
    }
    if (window.__TAURI_INTERNALS__ && typeof window.__TAURI_INTERNALS__.invoke === 'function') {
      return decodeNativeResponse(await window.__TAURI_INTERNALS__.invoke(command, rawPayload(payload)));
    }
    throw Object.assign(new Error('Tauri IPC indisponível neste preview.'), {code:'DESKTOP_IPC_UNAVAILABLE'});
  };

  const mockKey='borion_desktop_prototype_account_v2';
  const entityPaths={
    transaction:['transacoes'],account:['contas'],card:['cartoes'],fixed_expense:['fixas'],
    boleto:['boletos'],transfer:['transferencias'],goal:['metas'],subscription:['assinaturas'],
    reserve_box:['reservas','boxes'],reserve_move:['reservas','moves'],check:['cheques','items']
  };
  const emptyState=()=>({profiles:[],dataByProfile:{},config:{},__syncMeta640:{schemaVersion:6401},__desktopMeta:{schemaVersion:6,profileRevisions:{}},__desktopDeletedProfiles:[],__desktopRestoreReceipts:{}});
  const readState=()=>{try{return JSON.parse(localStorage.getItem(mockKey)||'null')||emptyState();}catch(_e){return emptyState();}};
  const writeState=s=>localStorage.setItem(mockKey,JSON.stringify(s));
  const pathArray=(data,path)=>{let cur=data;for(let i=0;i<path.length-1;i++){cur[path[i]]=cur[path[i]]&&typeof cur[path[i]]==='object'?cur[path[i]]:{};cur=cur[path[i]];}const k=path[path.length-1];cur[k]=Array.isArray(cur[k])?cur[k]:[];return cur[k];};
  const getRev=(s,id)=>Number(s.__desktopMeta&&s.__desktopMeta.profileRevisions&&s.__desktopMeta.profileRevisions[id]||0);
  const requireId=(value,label='id')=>{
    if(typeof value!=='string'||!value||value.length>256)throw Object.assign(new Error(`${label} must be a non-empty string <= 256 chars`),{code:'DESKTOP_VALIDATION_ERROR'});
    return value;
  };
  const requireRevision=(value)=>{
    if(!Number.isSafeInteger(value)||value<0)throw Object.assign(new Error('expectedRevision must be a non-negative JSON-safe integer'),{code:'DESKTOP_VALIDATION_ERROR'});
    return value;
  };
  const bumpRev=(s,id,expected)=>{
    const current=getRev(s,id),safe=requireRevision(expected);
    if(safe!==current)throw Object.assign(new Error(`Profile revision conflict: expected ${safe}, current ${current}`),{code:'DESKTOP_REVISION_CONFLICT'});
    s.__desktopMeta=s.__desktopMeta||{schemaVersion:6,profileRevisions:{}};s.__desktopMeta.profileRevisions=s.__desktopMeta.profileRevisions||{};
    const next=current+1;s.__desktopMeta.profileRevisions[id]=next;return next;
  };

  const mockInvoke = async (command,payload={}) => {
    if(command==='desktop_load_account')return readState();
    if(command==='desktop_health_check'){
      const s=readState(),profiles=s.profiles||[],deleted=s.__desktopDeletedProfiles||[];
      return {ok:true,mock:true,schemaVersion:6,expectedSchemaVersion:6,integrityCheck:'ok',foreignKeyIssueCount:0,
        profileCount:profiles.length,profiles:profiles.map(p=>({profileId:String(p.id),revision:getRev(s,String(p.id)),canonicalHashOk:true})),
        profileTombstoneCount:deleted.length,entityTombstoneCount:0,compoundOperationCount:0,derivedIndexIntegrity:{ok:true,mock:true}};
    }
    if(command==='desktop_audit_references'){
      const profileId=payload.profileId==null?null:requireId(payload.profileId,'profileId');
      return {profileId,valid:true,issues:[],counts:{issues:0},mock:true};
    }
    if(command==='desktop_save_account'){
      const next=payload.snapshot||emptyState();writeState(next);return {ok:true,mock:true};
    }
    if(command==='desktop_save_profile'){
      const s=readState(),id=requireId(payload.profileId,'profileId'),rev=bumpRev(s,id,payload.expectedRevision);
      s.dataByProfile=s.dataByProfile||{};s.dataByProfile[id]=payload.data;writeState(s);return {ok:true,mock:true,revision:rev};
    }
    if(command==='desktop_save_profiles'){
      const s=readState(),requested=payload.profiles;
      if(!Array.isArray(requested))throw new Error('profiles must be an array');
      const current=Array.isArray(s.profiles)?s.profiles:[],byId=new Map(current.filter(p=>p&&p.id!=null).map((p,i)=>[String(p.id),i])),seen=new Set();
      for(const profile of requested){
        if(!profile||profile.id==null)throw new Error('Profile without id');
        const id=String(profile.id);if(seen.has(id))throw new Error('Duplicate profile id');seen.add(id);
        if(!byId.has(id))throw new Error('Unknown profile in save_profiles; create explicitly first: '+id);
      }
      for(const profile of requested){const id=String(profile.id);current[byId.get(id)]=JSON.parse(JSON.stringify(profile));}
      s.profiles=current;s.config=s.config||{};s.config.profileOrder=requested.map(p=>String(p.id));writeState(s);
      return {ok:true,mock:true,saved:requested.length,preservedDatabaseProfiles:current.length};
    }
    if(command==='desktop_save_config'){
      const s=readState(),next=payload.config&&typeof payload.config==='object'?JSON.parse(JSON.stringify(payload.config)):{};
      const order=Array.isArray(s.config&&s.config.profileOrder)?s.config.profileOrder:(s.profiles||[]).filter(p=>p&&p.id!=null).map(p=>String(p.id));
      next.profileOrder=[...order];s.config=next;writeState(s);return {ok:true,mock:true,config:next};
    }
    if(command==='desktop_create_profile'){
      const s=readState(),profile=payload.profile||{},id=requireId(profile.id,'profile.id');
      if((s.profiles||[]).some(p=>p&&String(p.id)===id))throw new Error('Profile already exists');
      s.profiles=[...(s.profiles||[]),profile];s.dataByProfile=s.dataByProfile||{};s.dataByProfile[id]=payload.data||{};
      s.__desktopMeta=s.__desktopMeta||{schemaVersion:6,profileRevisions:{}};s.__desktopMeta.profileRevisions=s.__desktopMeta.profileRevisions||{};s.__desktopMeta.profileRevisions[id]=1;
      s.config=s.config||{};const order=Array.isArray(s.config.profileOrder)?s.config.profileOrder:[];s.config.profileOrder=[...order.filter(x=>String(x)!==id),id];
      writeState(s);return {ok:true,mock:true,profile,revision:1};
    }
    if(command==='desktop_delete_profile'){
      const s=readState(),id=requireId(payload.profileId,'profileId'),expected=requireRevision(payload.expectedRevision);
      const current=Number((s.__desktopMeta&&s.__desktopMeta.profileRevisions&&s.__desktopMeta.profileRevisions[id])||0);
      if(expected!==current)throw Object.assign(new Error('Profile revision conflict'),{code:'DESKTOP_REVISION_CONFLICT'});
      const profile=(s.profiles||[]).find(p=>p&&String(p.id)===id);if(!profile)throw new Error('Profile not found');
      const reason=payload.reason==null?'user_delete':payload.reason;if(typeof reason!=='string'||reason.length>256)throw new Error('reason must be a string <= 256 chars');
      const tombstoneId=`mock-tombstone-${id}-${current}`;s.__desktopDeletedProfiles=s.__desktopDeletedProfiles||[];
      s.__desktopDeletedProfiles.push({tombstoneId,profileId:id,deletedAt:Date.now(),name:String(profile.name||''),reason,backupAvailable:true,payloadSha256:'mock',profile:JSON.parse(JSON.stringify(profile)),data:JSON.parse(JSON.stringify((s.dataByProfile||{})[id]||{})),revision:current});
      s.profiles=(s.profiles||[]).filter(p=>p&&String(p.id)!==id);if(s.dataByProfile)delete s.dataByProfile[id];
      if(s.__desktopMeta&&s.__desktopMeta.profileRevisions)delete s.__desktopMeta.profileRevisions[id];
      s.config=s.config||{};s.config.profileOrder=(s.config.profileOrder||[]).filter(x=>String(x)!==id);writeState(s);
      return {ok:true,mock:true,deleted:true,profileId:id,backup:'mock-pre-delete.borion'};
    }
    if(command==='desktop_list_deleted_profiles'){
      const s=readState(),live=new Set((s.profiles||[]).map(p=>String(p.id))),items=(s.__desktopDeletedProfiles||[]).filter(t=>!live.has(String(t.profileId))).map(t=>({tombstoneId:t.tombstoneId,profileId:t.profileId,deletedAt:t.deletedAt,name:t.name,reason:t.reason,backupAvailable:true,payloadSha256:t.payloadSha256}));
      return {ok:true,mock:true,items};
    }
    if(command==='desktop_restore_deleted_profile'){
      const s=readState(),tid=requireId(payload.tombstoneId,'tombstoneId'),deleted=s.__desktopDeletedProfiles||[],t=deleted.find(x=>x.tombstoneId===tid);
      if(!t){
        const receipt=s.__desktopRestoreReceipts&&s.__desktopRestoreReceipts[tid];
        if(receipt){const live=(s.profiles||[]).some(p=>p&&String(p.id)===String(receipt.profileId)),rev=getRev(s,String(receipt.profileId));if(live&&rev===Number(receipt.revision||0))return {...receipt,ok:true,mock:true,reconciled:true,tombstoneConsumed:true};}
        throw new Error('Profile tombstone not found');
      }
      if((s.profiles||[]).some(p=>p&&String(p.id)===String(t.profileId)))throw new Error('Profile already exists; refusing duplicate restore');
      const id=String(t.profileId);s.profiles=[...(s.profiles||[]),JSON.parse(JSON.stringify(t.profile))];s.dataByProfile=s.dataByProfile||{};s.dataByProfile[id]=JSON.parse(JSON.stringify(t.data));
      s.__desktopMeta=s.__desktopMeta||{schemaVersion:6,profileRevisions:{}};s.__desktopMeta.profileRevisions=s.__desktopMeta.profileRevisions||{};s.__desktopMeta.profileRevisions[id]=Number(t.revision||0);
      s.config=s.config||{};s.config.profileOrder=[...(s.config.profileOrder||[]).filter(x=>String(x)!==id),id];
      const result={profileId:id,revision:Number(t.revision||0),tombstoneId:tid,backup:'mock-pre-delete.borion',tombstoneConsumed:true};
      s.__desktopRestoreReceipts=s.__desktopRestoreReceipts||{};s.__desktopRestoreReceipts[tid]=result;s.__desktopDeletedProfiles=deleted.filter(x=>x.tombstoneId!==tid);writeState(s);
      return {ok:true,mock:true,...result};
    }
    if(command==='desktop_apply_compound'){
      const s=readState(),id=requireId(payload.profileId,'profileId'),data=s.dataByProfile&&s.dataByProfile[id];
      if(!data)throw Object.assign(new Error('Unknown profile: '+id),{code:'DESKTOP_PROFILE_NOT_FOUND'});
      const ops=payload.operations;if(!Array.isArray(ops)||!ops.length||ops.length>256)throw new Error('Invalid compound operations');
      const allowed=new Set([
        'transacoes','tags','refunds','fixas','fixaPagamentos','estornos','liquidez','bens','contas','cartoes','boletos','transferencias','agenda','metas','notificacoes','assinaturas','assinaturaCobrancas','importBatches','accountMigrationReview',
        'investimentos.emCaixa','investimentos.ativos','moedasEstrangeiras.positions','moedasEstrangeiras.moves','moedasEstrangeiras.rateHistory','reservas.boxes','reservas.moves','reservas.monthlyReports','cheques.items','notes.items'
      ]);
      const rev=bumpRev(s,id,payload.expectedRevision),results=[];
      for(const op of ops){
        const path=String(op&&op.path||'');if(!allowed.has(path))throw new Error('Unsupported compound collection: '+path);
        const arr=pathArray(data,path.split('.')),action=String(op.action||'');
        if(action==='create'){
          const item=op.item;if(!item||item.id==null)throw new Error('Compound create requires id');
          if(arr.some(x=>x&&String(x.id)===String(item.id)))throw new Error('Entity id already exists');
          arr.push(item);results.push({action,path,entityId:String(item.id)});continue;
        }
        const eid=String(op.entityId||''),idx=arr.findIndex(x=>x&&String(x.id)===eid);if(idx<0)throw new Error('Entity not found');
        if(action==='update'){arr[idx]={...arr[idx],...(op.patch||{}),id:eid};results.push({action,path,entityId:eid});continue;}
        if(action==='delete'){arr.splice(idx,1);results.push({action,path,entityId:eid});continue;}
        throw new Error('Unsupported compound action');
      }
      writeState(s);return {ok:true,mock:true,revision:rev,operationCount:ops.length,results};
    }
    if(command==='desktop_list_compound_operations'){requireId(payload.profileId,'profileId');return {ok:true,mock:true,operations:[]};}
    for(const [name,path] of Object.entries(entityPaths)){
      const prefix=`desktop_${name}_`;if(!command.startsWith(prefix))continue;
      const action=command.slice(prefix.length),s=readState(),id=requireId(payload.profileId,'profileId'),data=s.dataByProfile&&s.dataByProfile[id];
      if(!data)throw Object.assign(new Error('Unknown profile: '+id),{code:'DESKTOP_PROFILE_NOT_FOUND'});
      const current=getRev(s,id);
      const expected=requireRevision(payload.expectedRevision);if(expected!==current)throw Object.assign(new Error(`Profile revision conflict: expected ${expected}, current ${current}`),{code:'DESKTOP_REVISION_CONFLICT'});
      const arr=pathArray(data,path);
      if(action==='create'){
        const item=payload.item;if(!item||item.id==null)throw new Error('Mock entity requires id');
        if(arr.some(x=>x&&String(x.id)===String(item.id)))throw new Error('Entity id already exists');
        const rev=bumpRev(s,id,current);arr.push(item);writeState(s);return {ok:true,mock:true,entity:item,revision:rev};
      }
      const entityId=requireId(payload.entityId,'entityId'),idx=arr.findIndex(x=>x&&String(x.id)===entityId);
      if(action==='update'){
        if(idx<0)throw new Error('Entity not found');const rev=bumpRev(s,id,current);arr[idx]={...arr[idx],...(payload.patch||{}),id:entityId};writeState(s);return {ok:true,mock:true,entity:arr[idx],revision:rev};
      }
      if(action==='delete'){
        if(idx<0)return {ok:true,mock:true,deleted:false,revision:current};const rev=bumpRev(s,id,current);arr.splice(idx,1);writeState(s);return {ok:true,mock:true,deleted:true,revision:rev};
      }
    }
    if(command==='desktop_create_backup') return {ok:false,mock:true,reason:'native_backend_required'};
    throw Object.assign(new Error('Comando Desktop desconhecido: '+command),{code:'DESKTOP_UNKNOWN_COMMAND'});
  };

  window.BorionDesktopBridge={
    native: !!((window.__TAURI__&&window.__TAURI__.core)||(window.__TAURI_INTERNALS__&&window.__TAURI_INTERNALS__.invoke)),
    async invoke(command,payload={}){
      try{return await tauriInvoke(command,payload);}catch(e){
        if(e&&e.code!=='DESKTOP_IPC_UNAVAILABLE'&&this.native)throw e;
        return await mockInvoke(command,payload);
      }
    }
  };
})();
