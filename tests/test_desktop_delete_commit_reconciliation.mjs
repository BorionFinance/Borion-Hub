import fs from 'node:fs';import vm from 'node:vm';import assert from 'node:assert/strict';
const file=new URL('../frontend/js/desktop/01-desktop-storage-adapter.js',import.meta.url);
async function make({committed,backupAvailable=true}){
  const calls=[];let nativePresent=true;
  const profile={id:'p1',name:'Pedro'},data={transacoes:[]};
  const sandbox={console:{...console,error(){}},structuredClone,setTimeout,clearTimeout,TextEncoder,TextDecoder,ArrayBuffer,window:null,S:{profiles:[],config:{},currentProfile:null,data:null}};sandbox.window=sandbox;sandbox.__BORION_DESKTOP__=true;sandbox.__TAURI__={window:{getCurrentWindow(){return {async onCloseRequested(){},async close(){}};}}};
  sandbox.BorionDesktopBridge={native:true,async invoke(command,payload={}){
    calls.push({command,payload:structuredClone(payload)});
    if(command==='desktop_load_account')return {profiles:nativePresent?[profile]:[],dataByProfile:nativePresent?{p1:data}:{},config:{},__desktopMeta:{profileRevisions:nativePresent?{p1:3}:{}}};
    if(command==='desktop_delete_profile'){
      if(committed)nativePresent=false;
      throw Object.assign(new Error(committed?'response lost after delete commit':'delete failed before commit'),{code:'DESKTOP_IPC_UNAVAILABLE'});
    }
    if(command==='desktop_list_deleted_profiles')return {ok:true,items:(!nativePresent&&committed)?[{profileId:'p1',tombstoneId:'pt1',backupAvailable,backupVerified:backupAvailable}]:[]};
    if(command==='desktop_save_profiles')return {ok:true};if(command==='desktop_save_config')return {ok:true,config:payload.config};return {ok:true};
  }};
  vm.createContext(sandbox);vm.runInContext(fs.readFileSync(file,'utf8'),sandbox);await sandbox.BorionDesktopStore.bootstrap();return {sandbox,calls};
}
{
  const h=await make({committed:true});const result=await h.sandbox.BorionDesktopStore.deleteProfileNative('p1');
  assert.equal(result.deleted,true);assert.equal(result.reconciled,true);assert.equal(result.tombstoneId,'pt1');assert.equal(h.sandbox.BorionDesktopStore.dataByProfile.has('p1'),false);assert.equal(h.sandbox.BorionDesktopStore.revisions.has('p1'),false);
}
{
  const h=await make({committed:false});await assert.rejects(()=>h.sandbox.BorionDesktopStore.deleteProfileNative('p1'));assert.equal(h.sandbox.BorionDesktopStore.dataByProfile.has('p1'),true,'failed delete must retain cache');
}
{
  const h=await make({committed:true,backupAvailable:false});await assert.rejects(()=>h.sandbox.BorionDesktopStore.deleteProfileNative('p1'));assert.equal(h.sandbox.BorionDesktopStore.dataByProfile.has('p1'),true,'absence without restorable backup evidence is not enough to reconcile');
}
console.log('OK — delete commit reconciliation: lost delete responses recover only with profile absence + restorable tombstone evidence; uncertain deletes stay fail-closed.');
