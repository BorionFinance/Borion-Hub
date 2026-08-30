/* Final Desktop-only UI overrides. Loaded after the existing UI modules and before boot. */
(() => {
  if(!window.__BORION_DESKTOP__)return;
  // No account/cloud CTA on the local-first Desktop gate.
  if(typeof window.gateCloudLinkHTML==='function')window.gateCloudLinkHTML=gateCloudLinkHTML=function(){return '';};
  // Browser/PWA remote backup plumbing is not the Desktop backup authority.
  if(window.storageProvider){
    storageProvider.mode=()=> 'offline';
    storageProvider.getStorageStatus=()=>({mode:'desktop',online:navigator.onLine,profileCount:(S.profiles||[]).length,activeProfileId:S.currentProfile?S.currentProfile.id:null,desktopStore:window.BorionDesktopStore?BorionDesktopStore.status():null});
    storageProvider.createBackup=async(reason='manual')=>window.BorionDesktopBridge.invoke('desktop_create_backup',{reason});
  }

  // Profile deletion on Desktop is native-first and fail-closed. The Web/PWA
  // implementation removes UI state before cloud confirmation; Desktop instead
  // flushes SQLite, creates/validates the native pre-delete .borion backup, and
  // only then removes the profile from the in-memory UI.
  if(window.BorionDataActions6401){
    BorionDataActions6401.deleteProfileAndSync=async function(profileId,reason='user_delete'){
      const id=String(profileId||'');
      const profile=(S.profiles||[]).find(p=>p&&String(p.id)===id);
      if(!id||!profile)return {deleted:false,reason:'profile_not_found'};
      const wasCurrent=!!(S.currentProfile&&String(S.currentProfile.id)===id);
      const nativeResult=await BorionDesktopStore.deleteProfileNative(id,reason);
      if(!nativeResult||nativeResult.deleted!==true)throw new Error('Exclusão nativa não foi confirmada.');

      S.profiles=(S.profiles||[]).filter(p=>p&&String(p.id)!==id);
      if(S.config&&Array.isArray(S.config.profileOrder)){
        S.config.profileOrder=S.config.profileOrder.map(String).filter(pid=>pid!==id);
        if(typeof setConfig==='function')setConfig(S.config);
      }
      setProfiles(S.profiles); // omission is metadata-only; native row is already deleted explicitly.
      try{localStorage.removeItem(LS_DATA_PREFIX+id);}catch(_e){}
      try{if(typeof idbDeleteProfileData==='function')await idbDeleteProfileData(id);}catch(_e){}
      try{if(typeof clearExitSavePending==='function')clearExitSavePending(id);}catch(_e){}

      if(wasCurrent){
        if(typeof logout==='function')logout();
        else{S.currentProfile=null;S.data=null;S.gate={mode:'list',error:''};if(typeof renderGate==='function')renderGate();}
      }else if(typeof renderView==='function'&&S.currentProfile)renderView();
      else if(typeof renderGate==='function')renderGate();
      return {deleted:true,profileId:id,profileName:profile.name||'Perfil',wasCurrent,backup:nativeResult.backup||null,nativeResult};
    };
  }
  document.documentElement.dataset.borionRuntime='desktop-prototype';
})();
