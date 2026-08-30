import fs from 'node:fs';
import vm from 'node:vm';
import assert from 'node:assert/strict';
const adapterFile=new URL('../frontend/js/desktop/01-desktop-storage-adapter.js',import.meta.url);
const sleep=ms=>new Promise(r=>setTimeout(r,ms));

async function boot(mode){
  const calls=[];let createCommitted=false,saveProfilesCount=0;
  const p1={id:'p1',name:'Pedro'},p2={id:'p2',name:'Amanda'};
  const base={profiles:[p1],dataByProfile:{p1:{transacoes:[]}},config:{profileOrder:['p1']},__desktopMeta:{profileRevisions:{p1:4}}};
  const sandbox={console:{...console,error(){}},structuredClone,setTimeout,clearTimeout,TextEncoder,TextDecoder,ArrayBuffer,window:null,S:{profiles:[],config:{},currentProfile:null,data:null}};sandbox.window=sandbox;sandbox.__BORION_DESKTOP__=true;
  sandbox.__TAURI__={window:{getCurrentWindow(){return {async onCloseRequested(){},async close(){}};}}};
  sandbox.BorionDesktopBridge={native:true,async invoke(command,payload={}){
    calls.push({command,payload:structuredClone(payload)});
    if(command==='desktop_load_account'){
      if(createCommitted)return {profiles:[p1,p2],dataByProfile:{p1:{transacoes:[]},p2:{}},config:{profileOrder:['p1','p2']},__desktopMeta:{profileRevisions:{p1:4,p2:1}}};
      return structuredClone(base);
    }
    if(command==='desktop_create_profile'){
      if(createCommitted)throw Object.assign(new Error('Profile id already exists'),{code:'VALIDATION'});
      createCommitted=true;
      if(mode==='lost-create-response')throw Object.assign(new Error('IPC response lost after native commit'),{code:'DESKTOP_IPC_UNAVAILABLE'});
      return {ok:true,profile:structuredClone(payload.profile),revision:1};
    }
    if(command==='desktop_save_profiles'){
      saveProfilesCount++;
      if(mode==='save-profiles-fails-once'&&saveProfilesCount===1)throw new Error('metadata save failed after create commit');
      return {ok:true};
    }
    if(command==='desktop_save_config')return {ok:true,config:payload.config};
    return {ok:true};
  }};
  vm.createContext(sandbox);vm.runInContext(fs.readFileSync(adapterFile,'utf8'),sandbox);await sandbox.BorionDesktopStore.bootstrap();return {sandbox,calls,p2};
}

// create_profile succeeds but save_profiles fails: retry must not create p2 twice.
{
  const h=await boot('save-profiles-fails-once');h.sandbox.setProfiles([{id:'p1',name:'Pedro'},h.p2]);await sleep(20);
  await h.sandbox.BorionDesktopStore.flushProfiles();
  assert.equal(h.calls.filter(x=>x.command==='desktop_create_profile').length,1,'retry after partial success must reuse revision evidence');
  assert.equal(h.calls.filter(x=>x.command==='desktop_save_profiles').length,2);
}

// Native create commits but IPC response is lost: reconcile load_account must
// prove exact metadata + revision and continue without duplicate create.
{
  const h=await boot('lost-create-response');h.sandbox.setProfiles([{id:'p1',name:'Pedro'},h.p2]);await sleep(20);
  await h.sandbox.BorionDesktopStore.flushProfiles();
  assert.equal(h.calls.filter(x=>x.command==='desktop_create_profile').length,1);
  assert.ok(h.calls.filter(x=>x.command==='desktop_load_account').length>=2,'ambiguous create must reconcile against native authority');
  assert.equal(h.sandbox.BorionDesktopStore._expectedRevision('p2'),1);
}

console.log('OK — profile-create recovery: partial success and lost create responses reconcile without duplicate native create.');
