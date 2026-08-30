/*
  Borion Desktop storage adapter — local-first prototype.

  The legacy UI expects getProfileData()/setProfileData() to be synchronous, so
  render state stays in memory. Durability is asynchronous through a narrow IPC
  bridge. v5 keeps optimistic profile revisions, uses purpose-specific IPC for
  isolated entity edits, and emits a bounded multi-collection compound bundle when
  a financial action changes only recognized Borion entity collections. Unknown
  shape/config changes still fall back to one whole-profile save.
*/
(() => {
  if(!window.__BORION_DESKTOP__)return;
  const clone=v=>v==null?v:(typeof structuredClone==='function'?structuredClone(v):JSON.parse(JSON.stringify(v)));
  const isObject=v=>v&&typeof v==='object'&&!Array.isArray(v);
  const canonical=v=>{
    if(Array.isArray(v))return '['+v.map(canonical).join(',')+']';
    if(isObject(v))return '{'+Object.keys(v).sort().map(k=>JSON.stringify(k)+':'+canonical(v[k])).join(',')+'}';
    return JSON.stringify(v);
  };
  const same=(a,b)=>canonical(a)===canonical(b);
  const pathGet=(obj,path)=>path.reduce((cur,key)=>cur&&typeof cur==='object'?cur[key]:undefined,obj);
  const pathSet=(obj,path,value)=>{let cur=obj;for(let i=0;i<path.length-1;i++){if(!isObject(cur[path[i]]))cur[path[i]]={};cur=cur[path[i]];}cur[path[path.length-1]]=value;};

  const COMPOUND_COLLECTION_PATHS=[
    ['transacoes'],['tags'],['refunds'],['fixas'],['fixaPagamentos'],['estornos'],['liquidez'],['bens'],['contas'],['cartoes'],
    ['boletos'],['transferencias'],['agenda'],['metas'],['notificacoes'],['assinaturas'],['assinaturaCobrancas'],['importBatches'],['accountMigrationReview'],
    ['investimentos','emCaixa'],['investimentos','ativos'],['moedasEstrangeiras','positions'],['moedasEstrangeiras','moves'],['moedasEstrangeiras','rateHistory'],
    ['reservas','boxes'],['reservas','moves'],['reservas','monthlyReports'],['cheques','items'],['notes','items']
  ];
  const SAFE_ENTITY_COLLECTIONS=[
    {path:['transacoes'],name:'transaction'},
    {path:['contas'],name:'account'},
    {path:['cartoes'],name:'card'},
    {path:['fixas'],name:'fixed_expense'},
    {path:['boletos'],name:'boleto'},
    {path:['transferencias'],name:'transfer'},
    {path:['metas'],name:'goal'},
    {path:['assinaturas'],name:'subscription'},
    {path:['reservas','boxes'],name:'reserve_box'},
    {path:['reservas','moves'],name:'reserve_move'},
    {path:['cheques','items'],name:'check'},
  ];

  function entityMap(arr){
    if(!Array.isArray(arr))return null;
    const map=new Map();
    for(const item of arr){
      if(!isObject(item)||item.id==null)return null;
      const id=String(item.id);if(map.has(id))return null;map.set(id,item);
    }
    return map;
  }

  function detectSingleEntityMutation(before,after){
    if(!isObject(before)||!isObject(after))return null;
    let changed=null;
    for(const spec of SAFE_ENTITY_COLLECTIONS){
      const b=pathGet(before,spec.path),a=pathGet(after,spec.path);
      if(same(b,a))continue;
      if(changed)return null; // more than one indexed collection changed
      const bm=entityMap(b),am=entityMap(a);if(!bm||!am)return null;
      const created=[...am.keys()].filter(id=>!bm.has(id));
      const deleted=[...bm.keys()].filter(id=>!am.has(id));
      const modified=[...am.keys()].filter(id=>bm.has(id)&&!same(bm.get(id),am.get(id)));
      if(created.length===1&&deleted.length===0&&modified.length===0){
        changed={spec,action:'create',item:clone(am.get(created[0]))};
      }else if(created.length===0&&deleted.length===1&&modified.length===0){
        changed={spec,action:'delete',entityId:deleted[0]};
      }else if(created.length===0&&deleted.length===0&&modified.length===1){
        const id=modified[0];changed={spec,action:'update',entityId:id,patch:clone(am.get(id))};
      }else return null;
    }
    if(!changed)return null;
    // Prove no config/sync/other collection changed alongside this entity. If it
    // did, preserve atomicity by falling back to desktop_save_profile.
    const normalizedAfter=clone(after);
    pathSet(normalizedAfter,changed.spec.path,clone(pathGet(before,changed.spec.path)));
    if(!same(before,normalizedAfter))return null;
    return changed;
  }

  function detectCompoundEntityMutations(before,after){
    if(!isObject(before)||!isObject(after))return null;
    const operations=[], normalizedAfter=clone(after);
    let touched=0;
    for(const path of COMPOUND_COLLECTION_PATHS){
      const b=pathGet(before,path),a=pathGet(after,path);
      if(same(b,a))continue;
      touched++;
      const bm=entityMap(b),am=entityMap(a);if(!bm||!am)return null;
      for(const [id,item] of am){
        if(!bm.has(id))operations.push({action:'create',path:path.join('.'),item:clone(item)});
        else if(!same(bm.get(id),item))operations.push({action:'update',path:path.join('.'),entityId:id,patch:clone(item)});
      }
      for(const id of bm.keys())if(!am.has(id))operations.push({action:'delete',path:path.join('.'),entityId:id});
      pathSet(normalizedAfter,path,clone(b));
      if(operations.length>256)return null;
    }
    if(!touched||!operations.length)return null;
    // Config, sync metadata, categories, or any non-inventory field changed too:
    // preserve legacy atomic semantics with the whole-profile fallback.
    if(!same(before,normalizedAfter))return null;
    return operations;
  }

  const store={
    bootstrapped:false,
    bootPromise:null,
    profiles:[], persistedProfiles:[], dataByProfile:new Map(), config:{}, syncMeta:{schemaVersion:6401},
    revisions:new Map(), queues:new Map(), desynced:new Set(),
    pending:new Map(), flushTimer:null,
    configQueue:Promise.resolve(), configGeneration:0, configPersistedGeneration:0,
    profilesQueue:Promise.resolve(), profilesGeneration:0, profilesPersistedGeneration:0,
    closeGuardInstalled:false, closeGuardPromise:null, closeGuardUnlisten:null, lastError:null,
    async bootstrap(){
      if(this.bootstrapped)return true;
      if(this.bootPromise)return this.bootPromise;
      this.bootPromise=(async()=>{
        // In a real Tauri host, durability on close is part of safe boot, not a
        // best-effort enhancement. Retry registration because the global window
        // API can become visible a tick after the storage adapter itself loads.
        if(window.BorionDesktopBridge&&window.BorionDesktopBridge.native&&window.__TAURI__)await this.ensureCloseGuard();
        const snapshot=await window.BorionDesktopBridge.invoke('desktop_load_account');
        this.profiles=clone(snapshot&&snapshot.profiles||[]);
        this.persistedProfiles=clone(this.profiles);
        this.profilesGeneration=0;this.profilesPersistedGeneration=0;
        this.configGeneration=0;this.configPersistedGeneration=0;
        this.dataByProfile.clear();
        Object.entries(snapshot&&snapshot.dataByProfile||{}).forEach(([id,data])=>this.dataByProfile.set(String(id),clone(data)));
        this.config=clone(snapshot&&snapshot.config||{});
        if(typeof applyFinancialProfileOrder==='function')this.profiles=applyFinancialProfileOrder(this.profiles,this.config&&this.config.profileOrder);
        this.syncMeta=clone(snapshot&&snapshot.__syncMeta640||{schemaVersion:6401});
        this.revisions.clear();
        const revs=snapshot&&snapshot.__desktopMeta&&snapshot.__desktopMeta.profileRevisions||{};
        Object.entries(revs).forEach(([id,rev])=>this.revisions.set(String(id),Number(rev)||0));
        // The native SQLite snapshot is authoritative. The legacy UI renders from
        // the global S object, so hydrate that object before the boot flow renders
        // the profile gate. This prevents stale/empty browser localStorage from
        // hiding profiles that are present in SQLite.
        if(typeof S!=='undefined'&&S){
          S.profiles=clone(this.profiles);
          S.config=clone(this.config);
          if(S.currentProfile&&S.currentProfile.id!=null){
            const id=String(S.currentProfile.id);
            S.currentProfile=S.profiles.find(p=>p&&String(p.id)===id)||null;
            S.data=S.currentProfile?clone(this.dataByProfile.get(id)||null):null;
          }else{
            S.currentProfile=null;
            S.data=null;
          }
        }
        this.bootstrapped=true;
        return true;
      })().catch(e=>{this.lastError=e;this.bootPromise=null;throw e;});
      return this.bootPromise;
    },
    _queue(profileId,operation){
      const id=String(profileId);
      const previous=this.queues.get(id)||Promise.resolve();
      const run=previous.catch(()=>{}).then(async()=>{
        if(this.desynced.has(id))throw Object.assign(new Error('Perfil requer recarga antes de novos salvamentos.'),{code:'DESKTOP_PROFILE_DESYNC'});
        try{return await operation();}
        catch(e){
          this.lastError=e;
          const code=String(e&&e.code||'');
          const msg=String(e&&e.message||e||'');
          if(code.includes('CONFLICT')||/revision conflict/i.test(msg))this.desynced.add(id);
          throw e;
        }
      });
      // Keep the internal tail rejection-safe so a handled persistence error does
      // not become an unhandled Promise rejection in Chromium/Node. `run` still
      // rejects to the caller, while the queue tail resolves after cleanup.
      const tracked=run.then(()=>undefined,()=>undefined).finally(()=>{if(this.queues.get(id)===tracked)this.queues.delete(id);});
      this.queues.set(id,tracked);
      return run;
    },
    _expectedRevision(profileId){return Number(this.revisions.get(String(profileId))||0);},
    _acceptRevision(profileId,result){if(result&&Number.isFinite(Number(result.revision)))this.revisions.set(String(profileId),Number(result.revision));return result;},
    async _reconcileExactProfile(profileId,desiredData,originalError){
      const id=String(profileId);
      try{
        const snapshot=await window.BorionDesktopBridge.invoke('desktop_load_account');
        const nativeData=snapshot&&snapshot.dataByProfile&&snapshot.dataByProfile[id];
        const rev=snapshot&&snapshot.__desktopMeta&&snapshot.__desktopMeta.profileRevisions&&Number(snapshot.__desktopMeta.profileRevisions[id]);
        if(nativeData!=null&&same(nativeData,desiredData)&&Number.isFinite(rev)&&rev>=0){
          this.revisions.set(id,rev);
          return {ok:true,reconciled:true,revision:rev};
        }
      }catch(reconcileError){this.lastError=reconcileError;}
      throw originalError;
    },
    queueEntityMutation(profileId,mutation,desiredData){
      const id=String(profileId), command=`desktop_${mutation.spec.name}_${mutation.action}`;
      return this._queue(id,async()=>{
        const payload={profileId:id,expectedRevision:this._expectedRevision(id)};
        if(mutation.action==='create')payload.item=clone(mutation.item);
        else if(mutation.action==='update'){payload.entityId=mutation.entityId;payload.patch=clone(mutation.patch);}
        else payload.entityId=mutation.entityId;
        try{return this._acceptRevision(id,await window.BorionDesktopBridge.invoke(command,payload));}
        catch(error){return this._acceptRevision(id,await this._reconcileExactProfile(id,desiredData,error));}
      });
    },
    queueCompoundMutation(profileId,operations,desiredData){
      const id=String(profileId);
      return this._queue(id,async()=>{
        try{
          const result=await window.BorionDesktopBridge.invoke('desktop_apply_compound',{
            profileId:id,expectedRevision:this._expectedRevision(id),kind:'ui_financial_mutation',operations:clone(operations)
          });
          return this._acceptRevision(id,result);
        }catch(error){return this._acceptRevision(id,await this._reconcileExactProfile(id,desiredData,error));}
      });
    },
    _scheduleFullProfileFallback(profileId,data,{preserveNewer=true}={}){
      const id=String(profileId);
      // A failed narrow/older write must never replace a newer snapshot already
      // queued by the UI. When possible always fall back to the current cache,
      // which contains every edit observed after the failed mutation was queued.
      const current=this.dataByProfile.get(id);
      const candidate=current!=null?clone(current):clone(data);
      if(!preserveNewer||!this.pending.has(id))this.pending.set(id,candidate);
      if(this.flushTimer)clearTimeout(this.flushTimer);
      this.flushTimer=setTimeout(()=>this.flush().catch(e=>{this.lastError=e;console.error('[BORION_DESKTOP][SAVE]',e);}),120);
    },
    scheduleProfile(profileId,data,before){
      const id=String(profileId);
      const mutation=detectSingleEntityMutation(before,data);
      if(mutation&&!this.pending.has(id)){
        this.queueEntityMutation(id,mutation,clone(data)).catch(e=>{
          this.lastError=e;console.error('[BORION_DESKTOP][ENTITY_SAVE]',e);
          // A transport/native failure after a narrow mutation must never leave the
          // in-memory snapshot as the only copy. Conflicts stay fail-closed; every
          // other failure is retried as a revision-CAS whole-profile save.
          if(!this.desynced.has(id))this._scheduleFullProfileFallback(id,data);
        });
        return {mode:'entity',mutation};
      }
      const compound=!this.pending.has(id)?detectCompoundEntityMutations(before,data):null;
      if(compound){
        this.queueCompoundMutation(id,compound,clone(data)).catch(e=>{
          this.lastError=e;console.error('[BORION_DESKTOP][COMPOUND_SAVE]',e);
          if(!this.desynced.has(id))this._scheduleFullProfileFallback(id,data);
        });
        return {mode:'compound',operations:compound};
      }
      this._scheduleFullProfileFallback(id,data);
      return {mode:'profile'};
    },
    async flush(){
      if(this.flushTimer){clearTimeout(this.flushTimer);this.flushTimer=null;}
      const items=Array.from(this.pending.entries());this.pending.clear();
      const jobs=items.map(([profileId,data])=>this._queue(profileId,async()=>{
        try{
          const result=await window.BorionDesktopBridge.invoke('desktop_save_profile',{profileId,data:clone(data),expectedRevision:this._expectedRevision(profileId)});
          return this._acceptRevision(profileId,result);
        }catch(error){return this._acceptRevision(profileId,await this._reconcileExactProfile(profileId,data,error));}
      }).catch(e=>{
        // If a newer snapshot arrived while this older save was in flight, keep
        // the newer one. Re-inserting `data` here used to roll pending state back.
        if(!this.pending.has(profileId)){
          const current=this.dataByProfile.get(String(profileId));
          this.pending.set(profileId,current!=null?clone(current):data);
        }
        throw e;
      }));
      await Promise.all(jobs);
      return {saved:items.length};
    },
    async _ensureProfileCreated(profile){
      const id=String(profile&&profile.id);
      // A successful create followed by a failed save_profiles leaves revision
      // evidence in this session. Retrying must not issue a duplicate create.
      if(this.revisions.has(id))return {ok:true,reconciled:true,revision:this._expectedRevision(id)};
      try{
        const result=await window.BorionDesktopBridge.invoke('desktop_create_profile',{profile:clone(profile)});
        return this._acceptRevision(id,result);
      }catch(originalError){
        // The native commit may have succeeded even if the IPC response was lost.
        // Reconcile against the authoritative SQLite snapshot before deciding that
        // create failed. Only the exact requested metadata is accepted.
        try{
          const snapshot=await window.BorionDesktopBridge.invoke('desktop_load_account');
          const existing=(snapshot&&snapshot.profiles||[]).find(p=>p&&String(p.id)===id);
          const rev=snapshot&&snapshot.__desktopMeta&&snapshot.__desktopMeta.profileRevisions&&Number(snapshot.__desktopMeta.profileRevisions[id]);
          if(existing&&same(existing,profile)&&Number.isFinite(rev)&&rev>=1){
            this.revisions.set(id,rev);
            if(snapshot.dataByProfile&&Object.prototype.hasOwnProperty.call(snapshot.dataByProfile,id))this.dataByProfile.set(id,clone(snapshot.dataByProfile[id]));
            return {ok:true,reconciled:true,revision:rev,profile:clone(existing)};
          }
        }catch(reconcileError){
          this.lastError=reconcileError;
        }
        throw originalError;
      }
    },
    async syncProfiles(previousProfiles,nextProfiles){
      const before=new Map((previousProfiles||[]).filter(p=>p&&p.id!=null).map(p=>[String(p.id),p]));
      const additions=(nextProfiles||[]).filter(p=>p&&p.id!=null&&!before.has(String(p.id)));
      const creates=additions.map(profile=>this._queue(String(profile.id),()=>this._ensureProfileCreated(profile)));
      if(creates.length)await Promise.all(creates);
      // Omission is never deletion in the native core; explicit profile deletion
      // is handled by the Desktop-only UI override after a pre-delete backup.
      return await window.BorionDesktopBridge.invoke('desktop_save_profiles',{profiles:clone(nextProfiles||[])});
    },
    queueProfilesSync(nextProfiles){
      const next=clone(nextProfiles||[]),generation=++this.profilesGeneration;
      const run=this.profilesQueue.catch(()=>{}).then(async()=>{
        const result=await this.syncProfiles(this.persistedProfiles,next);
        this.persistedProfiles=clone(next);
        this.profilesPersistedGeneration=Math.max(this.profilesPersistedGeneration,generation);
        return result;
      });
      this.profilesQueue=run.then(()=>undefined,()=>undefined);
      run.catch(e=>{this.lastError=e;console.error('[BORION_DESKTOP][PROFILES]',e);});
      return run;
    },
    async flushProfiles(){
      await this.profilesQueue;
      if(this.profilesPersistedGeneration>=this.profilesGeneration)return true;
      const generation=this.profilesGeneration,next=clone(this.profiles||[]);
      const result=await this.syncProfiles(this.persistedProfiles,next);
      this.persistedProfiles=clone(next);this.profilesPersistedGeneration=generation;
      return result;
    },
    async saveProfiles(){return await this.queueProfilesSync(this.profiles);},
    saveConfig(config){
      const next=clone(config||{});
      // profileOrder belongs to the explicit profile flow. A delayed theme/font
      // write must never resurrect a stale order captured before setProfiles().
      if(Array.isArray(this.config&&this.config.profileOrder))next.profileOrder=clone(this.config.profileOrder);
      this.config=next;const generation=++this.configGeneration;
      const run=this.configQueue.catch(()=>{}).then(async()=>{
        const result=await window.BorionDesktopBridge.invoke('desktop_save_config',{config:clone(next)});
        this.configPersistedGeneration=Math.max(this.configPersistedGeneration,generation);
        if(result&&result.config&&generation===this.configGeneration)this.config=clone(result.config);
        return result;
      });
      this.configQueue=run.then(()=>undefined,()=>undefined);
      run.catch(e=>{this.lastError=e;console.error('[BORION_DESKTOP][CONFIG]',e);});
      return true;
    },
    async flushConfig(){
      await this.configQueue;
      if(this.configPersistedGeneration>=this.configGeneration)return true;
      const generation=this.configGeneration;
      const result=await window.BorionDesktopBridge.invoke('desktop_save_config',{config:clone(this.config||{})});
      this.configPersistedGeneration=generation;if(result&&result.config)this.config=clone(result.config);return result;
    },
    async drain(profileId){
      const id=String(profileId);
      if(this.pending.has(id))await this.flush();
      const q=this.queues.get(id);if(q)await q;
      await Promise.resolve();
      if(this.pending.has(id))await this.flush();
      if(this.desynced.has(id))throw Object.assign(new Error('Perfil dessincronizado; recarregue antes da operação crítica.'),{code:'DESKTOP_PROFILE_DESYNC'});
      return true;
    },
    async drainForClose(){
      // A close request is the last chance to turn the synchronous legacy UI
      // cache into durable SQLite state. Keep the window alive until every
      // profile/config/profile-list write is either durable or explicitly failed.
      for(let round=0;round<4;round++){
        if(this.pending.size)await this.flush();
        const tails=Array.from(this.queues.values());if(tails.length)await Promise.all(tails);
        await Promise.resolve();
        await this.flushProfiles();
        await this.flushConfig();
        if(this.desynced.size)throw Object.assign(new Error('Existem perfis dessincronizados; o Borion não será fechado até recarregar/salvar com segurança.'),{code:'DESKTOP_PROFILE_DESYNC'});
        if(this.pending.size===0&&this.queues.size===0&&this.profilesPersistedGeneration>=this.profilesGeneration&&this.configPersistedGeneration>=this.configGeneration)return true;
      }
      throw Object.assign(new Error('Persistência pendente não drenou antes do fechamento.'),{code:'DESKTOP_CLOSE_DRAIN_INCOMPLETE'});
    },
    async installCloseGuard(){
      if(this.closeGuardInstalled)return true;
      if(this.closeGuardPromise)return this.closeGuardPromise;
      this.closeGuardPromise=(async()=>{
        const api=window.__TAURI__&&window.__TAURI__.window;
        if(!api||typeof api.getCurrentWindow!=='function')return false;
        const appWindow=api.getCurrentWindow();
        if(!appWindow||typeof appWindow.onCloseRequested!=='function'||typeof appWindow.close!=='function')return false;
        let allowClose=false,draining=false;
        const unlisten=await appWindow.onCloseRequested(async(event)=>{
          if(allowClose)return;
          if(event&&typeof event.preventDefault==='function')event.preventDefault();
          if(draining)return;
          draining=true;
          try{
            await this.drainForClose();
            allowClose=true;
            await appWindow.close();
          }catch(e){
            this.lastError=e;console.error('[BORION_DESKTOP][CLOSE_DRAIN]',e);
            if(typeof window.alert==='function')window.alert('O Borion não fechou porque ainda não conseguiu salvar tudo com segurança. Tente novamente após a sincronização terminar.');
          }finally{draining=false;}
        });
        this.closeGuardUnlisten=typeof unlisten==='function'?unlisten:null;
        this.closeGuardInstalled=true;
        return true;
      })();
      try{return await this.closeGuardPromise;}
      finally{if(!this.closeGuardInstalled)this.closeGuardPromise=null;}
    },
    async ensureCloseGuard(attempts=20,delayMs=25){
      if(!(window.BorionDesktopBridge&&window.BorionDesktopBridge.native&&window.__TAURI__))return true;
      const total=Math.max(1,Number(attempts)||1),delay=Math.max(0,Number(delayMs)||0);
      let lastError=null;
      for(let attempt=0;attempt<total;attempt++){
        try{if(await this.installCloseGuard())return true;}
        catch(e){lastError=e;this.closeGuardPromise=null;}
        if(attempt+1<total)await new Promise(resolve=>setTimeout(resolve,delay));
      }
      const error=Object.assign(new Error('Não foi possível instalar a proteção de fechamento seguro do Borion Desktop.'),{code:'DESKTOP_CLOSE_GUARD_UNAVAILABLE',cause:lastError||undefined});
      this.lastError=error;
      throw error;
    },
    async drainForProfileDelete(profileId){
      const id=String(profileId);
      // Profile deletion is a lifecycle barrier, not just a payload mutation.
      // A pending save_profiles/save_config captured before deletion must never
      // cross the native delete and later try to resurrect stale metadata/order.
      for(let round=0;round<4;round++){
        await this.drain(id);
        await this.flushProfiles();
        await this.flushConfig();
        await Promise.resolve();
        const profileBusy=this.pending.has(id)||this.queues.has(id);
        const metadataBusy=this.profilesPersistedGeneration<this.profilesGeneration||this.configPersistedGeneration<this.configGeneration;
        if(!profileBusy&&!metadataBusy)return true;
      }
      throw Object.assign(new Error('Metadados do perfil não drenaram antes da exclusão.'),{code:'DESKTOP_PROFILE_DELETE_DRAIN_INCOMPLETE'});
    },
    async deleteProfileNative(profileId,reason='user_delete'){
      const id=String(profileId);
      await this.drainForProfileDelete(id);
      let result;
      try{
        result=await this._queue(id,()=>window.BorionDesktopBridge.invoke('desktop_delete_profile',{profileId:id,reason,expectedRevision:this._expectedRevision(id)}));
      }catch(originalError){
        // A delete can commit together with its pre-delete backup/tombstone and
        // still lose the IPC response. Reconcile only from two independent native
        // facts: the profile is absent AND a restorable tombstone with backup exists.
        try{
          const [snapshot,deleted]=await Promise.all([
            window.BorionDesktopBridge.invoke('desktop_load_account'),
            window.BorionDesktopBridge.invoke('desktop_list_deleted_profiles',{limit:500,verifyProfileId:id})
          ]);
          const stillPresent=(snapshot&&snapshot.profiles||[]).some(p=>p&&String(p.id)===id);
          const tombstone=(deleted&&deleted.items||[]).find(item=>item&&String(item.profileId)===id&&item.backupAvailable===true&&item.backupVerified===true);
          if(!stillPresent&&tombstone){
            result={deleted:true,ok:true,reconciled:true,profileId:id,tombstoneId:tombstone.tombstoneId||null};
          }else throw originalError;
        }catch(reconcileError){
          if(reconcileError!==originalError)this.lastError=reconcileError;
          throw originalError;
        }
      }
      this.dataByProfile.delete(id);this.pending.delete(id);this.revisions.delete(id);this.desynced.delete(id);
      return result;
    },
    status(){return {bootstrapped:this.bootstrapped,pending:this.pending.size,inFlight:this.queues.size,native:!!window.BorionDesktopBridge.native,desynced:[...this.desynced],lastError:this.lastError?String(this.lastError.message||this.lastError):null};}
  };
  window.BorionDesktopStore=store;
  window.BorionDesktopDetectSingleEntityMutation=detectSingleEntityMutation;
  window.BorionDesktopDetectCompoundEntityMutations=detectCompoundEntityMutations;

  // Rebind the current synchronous data surface to the hydrated Desktop cache.
  window.getProfiles=getProfiles=function(){return clone(store.profiles||[]);};
  window.setProfiles=setProfiles=function(list){
    const next=clone(list||[]);store.profiles=next;
    store.config=clone(store.config||{});store.config.profileOrder=next.filter(p=>p&&p.id!=null).map(p=>String(p.id));
    store.queueProfilesSync(next).catch(e=>{store.lastError=e;console.error('[BORION_DESKTOP][PROFILES]',e);});return true;
  };
  window.getConfig=getConfig=function(){return clone(store.config||{});};
  window.setConfig=setConfig=function(cfg){return store.saveConfig(cfg);};
  window.getProfileData=getProfileData=function(id){return clone(store.dataByProfile.get(String(id))||null);};
  window.setProfileData=setProfileData=function(id,data){const key=String(id),before=clone(store.dataByProfile.get(key)||null);store.dataByProfile.set(key,clone(data));store.scheduleProfile(key,data,before);return true;};
  window.idbGetProfileData=idbGetProfileData=async function(id){return getProfileData(id);};
  window.idbSetProfileData=idbSetProfileData=async function(id,data){setProfileData(id,data);return true;};
  window.idbDeleteProfileData=idbDeleteProfileData=async function(id){store.dataByProfile.delete(String(id));store.pending.delete(String(id));store.revisions.delete(String(id));return true;};
  window.hydrateProfileDataFromIDB=hydrateProfileDataFromIDB=async function(id){const d=getProfileData(id);return d?(typeof migrateData==='function'?migrateData(d,{profileId:id}):d):null;};

  // Desktop does not use the browser exit-save warning as durability authority.
  // Tauri close-request interception above is the durable authority instead.
  window.markExitSavePending=markExitSavePending=function(){return false;};
  window.clearExitSavePending=clearExitSavePending=function(){return true;};
  window.hasExitSavePending=hasExitSavePending=function(){return false;};
  store.ensureCloseGuard(4,25).catch(e=>{store.lastError=e;console.error('[BORION_DESKTOP][CLOSE_GUARD]',e);});
})();
