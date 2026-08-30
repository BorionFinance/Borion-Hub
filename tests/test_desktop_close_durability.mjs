import fs from 'node:fs';
import vm from 'node:vm';
import assert from 'node:assert/strict';

const adapterFile=new URL('../frontend/js/desktop/01-desktop-storage-adapter.js',import.meta.url);

async function makeHarness({permanentProfileFailure=false}={}){
  const calls=[];let revision=5, closeHandler=null, closeCalls=0, closed=false, alerts=[];
  let failEntityOnce=true,failConfigOnce=true,failCreateOnce=true;
  const initial={profiles:[{id:'p1',name:'Pedro'}],dataByProfile:{p1:{transacoes:[{id:'t1',valor:1}],contas:[]}},config:{theme:'light',profileOrder:['p1']},__desktopMeta:{schemaVersion:6,profileRevisions:{p1:revision}}};
  const appWindow={
    async onCloseRequested(cb){closeHandler=cb;return ()=>{};},
    async close(){closeCalls++;const event={prevented:false,preventDefault(){this.prevented=true;}};await closeHandler(event);if(!event.prevented)closed=true;}
  };
  const sandbox={console:{...console,error(){}},structuredClone,setTimeout,clearTimeout,TextEncoder,TextDecoder,ArrayBuffer,window:null,
    S:{profiles:[],config:{},currentProfile:null,data:null},localStorage:{getItem(){return null},setItem(){},removeItem(){}},alert(msg){alerts.push(String(msg));}};
  sandbox.window=sandbox;sandbox.__BORION_DESKTOP__=true;sandbox.__TAURI__={window:{getCurrentWindow(){return appWindow;}}};
  sandbox.BorionDesktopBridge={native:true,async invoke(command,payload={}){
    calls.push({command,payload:structuredClone(payload)});
    if(command==='desktop_load_account')return structuredClone(initial);
    if(command==='desktop_transaction_update'){
      if(failEntityOnce){failEntityOnce=false;throw Object.assign(new Error('transient entity transport failure'),{code:'DESKTOP_IPC_UNAVAILABLE'});} revision++;return {ok:true,revision};
    }
    if(command==='desktop_save_profile'){
      if(permanentProfileFailure)throw Object.assign(new Error('persistent profile save failure'),{code:'DESKTOP_IPC_UNAVAILABLE'});
      if(Number(payload.expectedRevision)!==revision)throw Object.assign(new Error('Profile revision conflict'),{code:'DESKTOP_REVISION_CONFLICT'});
      revision++;return {ok:true,revision};
    }
    if(command==='desktop_save_config'){
      if(failConfigOnce){failConfigOnce=false;throw new Error('transient config failure');}
      return {ok:true,config:structuredClone(payload.config)};
    }
    if(command==='desktop_create_profile'){
      if(failCreateOnce){failCreateOnce=false;throw new Error('transient create failure');}
      return {ok:true,profile:structuredClone(payload.profile),revision:1};
    }
    if(command==='desktop_save_profiles')return {ok:true};
    return {ok:true};
  }};
  vm.createContext(sandbox);vm.runInContext(fs.readFileSync(adapterFile,'utf8'),sandbox,{filename:'01-desktop-storage-adapter.js'});
  await sandbox.BorionDesktopStore.bootstrap();await new Promise(r=>setTimeout(r,0));
  assert.equal(typeof closeHandler,'function','Tauri close guard must register');
  const requestClose=async()=>{const event={prevented:false,preventDefault(){this.prevented=true;}};await closeHandler(event);return event;};
  return {sandbox,calls,requestClose,get closeCalls(){return closeCalls;},get closed(){return closed;},alerts};
}

// Transient failures from all three persistence surfaces must be retried and
// become durable before the close is re-issued.
{
  const h=await makeHarness();const {sandbox}=h;
  sandbox.setConfig({theme:'dark'}); // first config attempt fails but generation remains pending
  sandbox.setProfiles([{id:'p1',name:'Pedro'},{id:'p2',name:'Amanda'}]); // first create attempt fails
  const data=sandbox.getProfileData('p1');data.transacoes[0].valor=2;sandbox.setProfileData('p1',data); // narrow mutation fails -> whole-profile fallback
  await new Promise(r=>setTimeout(r,20));
  const event=await h.requestClose();
  assert.equal(event.prevented,true,'first close request must be held while persistence drains');
  assert.equal(h.closed,true,'window must close only after successful drain');
  assert.equal(h.closeCalls,1,'close must be re-issued exactly once');
  assert.equal(h.calls.filter(x=>x.command==='desktop_transaction_update').length,1);
  assert.equal(h.calls.filter(x=>x.command==='desktop_save_profile').length,1,'failed narrow mutation must fall back to full profile save');
  assert.equal(h.calls.filter(x=>x.command==='desktop_save_config').length,2,'failed config write must retry on close');
  assert.equal(h.calls.filter(x=>x.command==='desktop_create_profile').length,2,'failed profile create must retry from last durable profile snapshot');
  assert.equal(h.calls.filter(x=>x.command==='desktop_save_profiles').length,1);
  const status=sandbox.BorionDesktopStore.status();
  assert.equal(status.pending,0);assert.equal(status.inFlight,0);assert.equal(status.desynced.length,0);
}

// A real persistence failure must keep the window open and retain the pending
// snapshot instead of pretending that close succeeded.
{
  const h=await makeHarness({permanentProfileFailure:true});const {sandbox}=h;
  const data=sandbox.getProfileData('p1');data.unknownFutureModule={mustPersist:true};sandbox.setProfileData('p1',data);
  const event=await h.requestClose();
  assert.equal(event.prevented,true);
  assert.equal(h.closed,false,'window must remain open when durable save fails');
  assert.equal(h.closeCalls,0,'programmatic close must not run after failed drain');
  assert.ok(sandbox.BorionDesktopStore.status().pending>=1,'failed profile snapshot must stay pending');
  assert.equal(h.alerts.length,1,'user must receive a visible close-blocked warning');
}

console.log('OK — Desktop close durability: transient entity/config/profile-list failures retry before close; persistent save failure keeps window open with pending data intact.');
