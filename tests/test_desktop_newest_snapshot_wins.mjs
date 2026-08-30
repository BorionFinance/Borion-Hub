import fs from 'node:fs';
import vm from 'node:vm';
import assert from 'node:assert/strict';

const adapterFile=new URL('../frontend/js/desktop/01-desktop-storage-adapter.js',import.meta.url);
const sleep=ms=>new Promise(r=>setTimeout(r,ms));

async function harness(){
  let revision=7,firstEntityResolve,firstEntityReject,entityCount=0;
  const calls=[];
  const initial={profiles:[{id:'p1',name:'Pedro'}],dataByProfile:{p1:{transacoes:[{id:'t1',valor:1,note:'base'}],contas:[]}},config:{},__desktopMeta:{profileRevisions:{p1:revision}}};
  const sandbox={console:{...console,error(){}},structuredClone,setTimeout,clearTimeout,TextEncoder,TextDecoder,ArrayBuffer,window:null,S:{profiles:[],config:{},currentProfile:null,data:null}};sandbox.window=sandbox;sandbox.__BORION_DESKTOP__=true;
  sandbox.__TAURI__={window:{getCurrentWindow(){return {async onCloseRequested(){},async close(){}};}}};
  sandbox.BorionDesktopBridge={native:true,async invoke(command,payload={}){
    calls.push({command,payload:structuredClone(payload)});
    if(command==='desktop_load_account')return structuredClone(initial);
    if(command==='desktop_transaction_update'){entityCount++;if(entityCount===1)return await new Promise((resolve,reject)=>{firstEntityResolve=resolve;firstEntityReject=reject;});revision++;return {ok:true,revision};}
    if(command==='desktop_save_profile'){
      assert.equal(payload.data.transacoes[0].valor,3,'fallback must persist newest value');
      assert.equal(payload.data.transacoes[0].note,'newest','fallback must persist newest sibling edit');
      assert.equal(payload.expectedRevision,revision);revision++;return {ok:true,revision};
    }
    if(command==='desktop_save_profiles')return {ok:true};
    if(command==='desktop_save_config')return {ok:true,config:payload.config};
    return {ok:true};
  }};
  vm.createContext(sandbox);vm.runInContext(fs.readFileSync(adapterFile,'utf8'),sandbox,{filename:'01-desktop-storage-adapter.js'});await sandbox.BorionDesktopStore.bootstrap();return {sandbox,calls,rejectFirst:e=>firstEntityReject(e),resolveFirst:v=>firstEntityResolve(v)};
}

// Failed narrow mutation A must not enqueue snapshot A if the user has already
// advanced the cache to B. The whole-profile fallback must use B.
{
  const h=await harness(),s=h.sandbox;
  const a=s.getProfileData('p1');a.transacoes[0].valor=2;s.setProfileData('p1',a);
  await sleep(0);
  const b=s.getProfileData('p1');b.transacoes[0].valor=3;b.transacoes[0].note='newest';s.setProfileData('p1',b);
  h.rejectFirst(Object.assign(new Error('transport failed'),{code:'DESKTOP_IPC_UNAVAILABLE'}));
  await sleep(160);await s.BorionDesktopStore.drain('p1');
  const full=h.calls.filter(x=>x.command==='desktop_save_profile');
  assert.equal(full.length,1);assert.equal(full[0].payload.data.transacoes[0].valor,3);assert.equal(full[0].payload.data.transacoes[0].note,'newest');
  assert.equal(s.BorionDesktopStore.status().pending,0);
}

// An older whole-profile save that fails after a newer snapshot was queued must
// preserve the newer pending snapshot instead of writing the stale one back.
{
  let revision=2,releaseOld,rejectOld;const calls=[];
  const initial={profiles:[{id:'p1'}],dataByProfile:{p1:{unknown:{value:'base'}}},config:{},__desktopMeta:{profileRevisions:{p1:revision}}};
  const sandbox={console:{...console,error(){}},structuredClone,setTimeout,clearTimeout,TextEncoder,TextDecoder,ArrayBuffer,window:null,S:{profiles:[],config:{},currentProfile:null,data:null}};sandbox.window=sandbox;sandbox.__BORION_DESKTOP__=true;
  sandbox.__TAURI__={window:{getCurrentWindow(){return {async onCloseRequested(){},async close(){}};}}};
  let saveCount=0;
  sandbox.BorionDesktopBridge={native:true,async invoke(command,payload={}){
    calls.push({command,payload:structuredClone(payload)});if(command==='desktop_load_account')return structuredClone(initial);
    if(command==='desktop_save_profile'){
      saveCount++;if(saveCount===1)return await new Promise((res,rej)=>{releaseOld=res;rejectOld=rej;});
      assert.equal(payload.data.unknown.value,'newest');revision++;return {ok:true,revision};
    }
    if(command==='desktop_save_profiles')return {ok:true};if(command==='desktop_save_config')return {ok:true,config:payload.config};return {ok:true};
  }};
  vm.createContext(sandbox);vm.runInContext(fs.readFileSync(adapterFile,'utf8'),sandbox);await sandbox.BorionDesktopStore.bootstrap();
  const old=sandbox.getProfileData('p1');old.unknown.value='old';sandbox.setProfileData('p1',old);await sleep(130); // first full save is now in flight
  const newest=sandbox.getProfileData('p1');newest.unknown.value='newest';sandbox.setProfileData('p1',newest);
  rejectOld(new Error('old save failed'));await sleep(0);
  assert.equal(sandbox.BorionDesktopStore.pending.get('p1').unknown.value,'newest','stale failure must not overwrite newer pending snapshot');
  await sleep(140);await sandbox.BorionDesktopStore.drain('p1');assert.equal(sandbox.BorionDesktopStore.status().pending,0);
}
console.log('OK — newest-snapshot-wins: stale narrow/full-save failures cannot overwrite newer pending Desktop state.');
