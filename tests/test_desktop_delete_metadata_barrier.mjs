import fs from 'node:fs';import vm from 'node:vm';import assert from 'node:assert/strict';
const file=new URL('../frontend/js/desktop/01-desktop-storage-adapter.js',import.meta.url);
const calls=[];let releaseProfiles;const profilesGate=new Promise(resolve=>{releaseProfiles=resolve;});
const profile={id:'p1',name:'Pedro'},data={transacoes:[]};
const sandbox={console:{...console,error(){}},structuredClone,setTimeout,clearTimeout,TextEncoder,TextDecoder,ArrayBuffer,window:null,S:{profiles:[],config:{},currentProfile:null,data:null}};sandbox.window=sandbox;sandbox.__BORION_DESKTOP__=true;sandbox.__TAURI__={window:{getCurrentWindow(){return {async onCloseRequested(){},async close(){}};}}};
sandbox.BorionDesktopBridge={native:true,async invoke(command,payload={}){
  calls.push(command);
  if(command==='desktop_load_account')return {profiles:[profile],dataByProfile:{p1:data},config:{profileOrder:['p1']},__desktopMeta:{profileRevisions:{p1:3}}};
  if(command==='desktop_save_profiles'){await profilesGate;return {ok:true};}
  if(command==='desktop_save_config')return {ok:true,config:payload.config};
  if(command==='desktop_delete_profile')return {ok:true,deleted:true,profileId:'p1',backup:'b'};
  return {ok:true};
}};
vm.createContext(sandbox);vm.runInContext(fs.readFileSync(file,'utf8'),sandbox);await sandbox.BorionDesktopStore.bootstrap();
// Simulate a profile metadata edit that is still in flight when delete is requested.
sandbox.BorionDesktopStore.profiles=[{id:'p1',name:'Renamed'}];
const metadataSave=sandbox.BorionDesktopStore.queueProfilesSync(sandbox.BorionDesktopStore.profiles);
const deleting=sandbox.BorionDesktopStore.deleteProfileNative('p1');
await new Promise(r=>setTimeout(r,15));
assert.equal(calls.includes('desktop_delete_profile'),false,'native delete must wait for profile metadata queue');
releaseProfiles();await metadataSave;const result=await deleting;
assert.equal(result.deleted,true);
assert.ok(calls.indexOf('desktop_save_profiles')<calls.indexOf('desktop_delete_profile'),'save_profiles must complete before delete');
assert.ok(calls.indexOf('desktop_save_config')<calls.indexOf('desktop_delete_profile'),'config barrier must complete before delete');
console.log('OK — profile delete lifecycle barrier drains profile data, profile-list metadata and config before native delete.');
