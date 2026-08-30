import fs from 'node:fs';import vm from 'node:vm';import assert from 'node:assert/strict';
const file=new URL('../frontend/js/desktop/01-desktop-storage-adapter.js',import.meta.url);const sleep=ms=>new Promise(r=>setTimeout(r,ms));
async function make(mode){
  let revision=3,nativeData={transacoes:[{id:'t1',valor:1}],contas:[]};const calls=[];
  const profile={id:'p1',name:'Pedro'};
  const sandbox={console:{...console,error(){}},structuredClone,setTimeout,clearTimeout,TextEncoder,TextDecoder,ArrayBuffer,window:null,S:{profiles:[],config:{},currentProfile:null,data:null}};sandbox.window=sandbox;sandbox.__BORION_DESKTOP__=true;sandbox.__TAURI__={window:{getCurrentWindow(){return {async onCloseRequested(){},async close(){}};}}};
  sandbox.BorionDesktopBridge={native:true,async invoke(command,payload={}){
    calls.push({command,payload:structuredClone(payload)});
    if(command==='desktop_load_account')return {profiles:[profile],dataByProfile:{p1:structuredClone(nativeData)},config:{},__desktopMeta:{profileRevisions:{p1:revision}}};
    if(command==='desktop_transaction_update'){
      if(mode==='narrow-lost-response'){nativeData={...structuredClone(nativeData),transacoes:[structuredClone(payload.patch)]};revision++;throw Object.assign(new Error('response lost'),{code:'DESKTOP_IPC_UNAVAILABLE'});}
      throw Object.assign(new Error('real conflict'),{code:'DESKTOP_REVISION_CONFLICT'});
    }
    if(command==='desktop_save_profile'){
      if(mode==='full-lost-response'){nativeData=structuredClone(payload.data);revision++;throw Object.assign(new Error('response lost'),{code:'DESKTOP_IPC_UNAVAILABLE'});}
      throw Object.assign(new Error('real conflict'),{code:'DESKTOP_REVISION_CONFLICT'});
    }
    if(command==='desktop_save_profiles')return {ok:true};if(command==='desktop_save_config')return {ok:true,config:payload.config};return {ok:true};
  }};
  vm.createContext(sandbox);vm.runInContext(fs.readFileSync(file,'utf8'),sandbox);await sandbox.BorionDesktopStore.bootstrap();return {sandbox,calls,get rev(){return revision;},setNative(v){nativeData=structuredClone(v);}};
}
{
  const h=await make('narrow-lost-response'),s=h.sandbox;const d=s.getProfileData('p1');d.transacoes[0].valor=2;s.setProfileData('p1',d);await sleep(25);await s.BorionDesktopStore.drain('p1');
  assert.equal(s.BorionDesktopStore.status().desynced.length,0);assert.equal(s.BorionDesktopStore._expectedRevision('p1'),h.rev);assert.equal(s.BorionDesktopStore.status().pending,0);
}
{
  const h=await make('full-lost-response'),s=h.sandbox;const d=s.getProfileData('p1');d.future={x:1};s.setProfileData('p1',d);await sleep(150);await s.BorionDesktopStore.drain('p1');
  assert.equal(s.BorionDesktopStore.status().desynced.length,0);assert.equal(s.BorionDesktopStore._expectedRevision('p1'),h.rev);assert.equal(s.BorionDesktopStore.status().pending,0);
}
{
  const h=await make('real-conflict'),s=h.sandbox;h.setNative({transacoes:[{id:'t1',valor:99}],contas:[]});const d=s.getProfileData('p1');d.transacoes[0].valor=2;s.setProfileData('p1',d);await sleep(25);
  await assert.rejects(()=>s.BorionDesktopStore.drain('p1'));assert.ok(s.BorionDesktopStore.status().desynced.includes('p1'),'different native data must stay fail-closed');
}
console.log('OK — exact commit reconciliation: lost IPC responses recover only when native SQLite exactly matches desired profile; real conflicts remain fail-closed.');
