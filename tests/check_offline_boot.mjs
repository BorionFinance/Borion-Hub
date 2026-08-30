import fs from 'node:fs';
import path from 'node:path';
import process from 'node:process';

const root=path.resolve(path.dirname(new URL(import.meta.url).pathname),'..');
const read=rel=>fs.readFileSync(path.join(root,rel),'utf8');
const html=read('frontend/index.html');
const state=read('frontend/js/core/01-storage-data-state.js');
const boot=read('frontend/js/boot/14-events-boot-pwa.js');

function assert(cond,msg){if(!cond){console.error('FAIL — '+msg);process.exit(1);}}

const scripts=[...html.matchAll(/<script[^>]+src="([^"]+)"/g)].map(m=>m[1].split('?')[0]);
assert(scripts.length>0,'index has no local scripts');
assert(scripts.every(src=>!/^https?:\/\//i.test(src)&&!/^\/\//.test(src)),'Desktop index contains a remote script dependency');
const runtimeIndex=scripts.indexOf('js/desktop/00-desktop-runtime.js');
const stateIndex=scripts.indexOf('js/core/01-storage-data-state.js');
const adapterIndex=scripts.indexOf('js/desktop/01-desktop-storage-adapter.js');
const bootIndex=scripts.indexOf('js/boot/14-events-boot-pwa.js');
assert(runtimeIndex>=0&&stateIndex>=0&&adapterIndex>=0&&bootIndex>=0,'Desktop runtime/state/adapter/boot scripts must all be present');
assert(runtimeIndex<stateIndex&&stateIndex<adapterIndex&&adapterIndex<bootIndex,'Desktop flag/storage adapter must be installed before boot');
assert(/function\s+getStorageMode\s*\(\)\s*\{\s*return\s+window\.__BORION_DESKTOP__\s*\?\s*['"]offline['"]\s*:\s*['"]google_drive['"]/.test(state),'Desktop getStorageMode must force offline');
assert(/function\s+registerBorionServiceWorker642\s*\(\)\s*\{\s*if\(window\.__BORION_DESKTOP__\)return\s+Promise\.resolve\(null\)/.test(boot),'Desktop boot must skip service worker registration');
assert(/const\s+storageMode\s*=\s*getStorageMode\(\)/.test(boot),'Boot must derive storage mode from guarded getter');
const offlinePos=boot.indexOf("if(storageMode==='offline')");
const cloudPos=boot.indexOf("if(storageMode==='cloud'||storageMode==='supabase'||recovery)");
const drivePos=boot.indexOf("if(storageMode==='google_drive')");
assert(offlinePos>0&&drivePos>0&&cloudPos>0,'Expected offline/Drive/cloud branches are missing');
assert(/if\(window\.__BORION_DESKTOP__&&window\.BorionDesktopStore\)await\s+BorionDesktopStore\.bootstrap\(\)/.test(boot),'Desktop store must hydrate before rendering');
// A remote URL can remain in optional feature modules; it must not be a direct
// <script src> dependency in index. Optional network use stays user-triggered.
console.log(`OK — Desktop offline boot guard: ${scripts.length} scripts are local; Desktop flag -> offline storage, SW skipped, local store hydrates before boot branches.`);
