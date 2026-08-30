import fs from 'node:fs';
import vm from 'node:vm';
import assert from 'node:assert/strict';

const adapterFile=new URL('../frontend/js/desktop/01-desktop-storage-adapter.js',import.meta.url);
function baseSandbox(){
  const sandbox={console:{...console,error(){}},structuredClone,setTimeout,clearTimeout,TextEncoder,TextDecoder,ArrayBuffer,window:null,
    S:{profiles:[],config:{},currentProfile:null,data:null},localStorage:{getItem(){return null},setItem(){},removeItem(){}},alert(){}};
  sandbox.window=sandbox;sandbox.__BORION_DESKTOP__=true;
  // Evaluate in fallback mode so the adapter's eager best-effort registration
  // does not race this focused test. We switch to native explicitly below.
  sandbox.BorionDesktopBridge={native:false,async invoke(){return {profiles:[],dataByProfile:{},config:{},__desktopMeta:{profileRevisions:{}}};}};
  vm.createContext(sandbox);vm.runInContext(fs.readFileSync(adapterFile,'utf8'),sandbox,{filename:'01-desktop-storage-adapter.js'});
  return sandbox;
}

// Tauri window API becomes visible after the first failed registration attempt.
{
  const s=baseSandbox();let handler=null,registrations=0;
  s.BorionDesktopBridge.native=true;s.__TAURI__={};
  setTimeout(()=>{s.__TAURI__.window={getCurrentWindow(){return {
    async onCloseRequested(cb){registrations++;handler=cb;return ()=>{};},
    async close(){}
  };}};},0);
  assert.equal(await s.BorionDesktopStore.ensureCloseGuard(4,0),true);
  assert.equal(s.BorionDesktopStore.closeGuardInstalled,true);
  assert.equal(registrations,1,'guard must register exactly once');
  assert.equal(typeof handler,'function');
  assert.equal(await s.BorionDesktopStore.ensureCloseGuard(2,0),true);
  assert.equal(registrations,1,'idempotent ensure must not double-register close listener');
}

// A real Tauri host without a usable window close API is unsafe to boot.
{
  const s=baseSandbox();s.BorionDesktopBridge.native=true;s.__TAURI__={};
  await assert.rejects(()=>s.BorionDesktopStore.ensureCloseGuard(2,0),e=>e&&e.code==='DESKTOP_CLOSE_GUARD_UNAVAILABLE');
  assert.equal(s.BorionDesktopStore.closeGuardInstalled,false);
}

console.log('OK — V39 close-guard registration retries late Tauri window API, is idempotent, and fails closed when native close durability cannot be installed.');
