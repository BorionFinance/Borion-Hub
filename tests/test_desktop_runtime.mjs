import fs from 'node:fs';
import vm from 'node:vm';
import assert from 'node:assert/strict';

const storage=new Map();
const localStorage={
  getItem(k){return storage.has(String(k))?storage.get(String(k)):null;},
  setItem(k,v){storage.set(String(k),String(v));},
  removeItem(k){storage.delete(String(k));}
};
const key='borion_desktop_prototype_account_v2';
const initial={
  profiles:[{id:'p1',name:'Pedro'}],
  dataByProfile:{p1:{transacoes:[{id:'t1',valor:10}],contas:[]}},
  config:{theme:'dark',profileOrder:['p1']},
  __syncMeta640:{schemaVersion:6401},
  __desktopMeta:{schemaVersion:6,profileRevisions:{p1:5}}
};
localStorage.setItem(key,JSON.stringify(initial));
const sandbox={console,localStorage,window:null,structuredClone,JSON,Promise,setTimeout,clearTimeout};
sandbox.window=sandbox;
vm.createContext(sandbox);
const file=new URL('../frontend/js/desktop/00-desktop-runtime.js', import.meta.url);
vm.runInContext(fs.readFileSync(file,'utf8'),sandbox,{filename:'00-desktop-runtime.js'});
const invoke=(command,payload={})=>sandbox.BorionDesktopBridge.invoke(command,payload);
const state=()=>JSON.parse(localStorage.getItem(key));

assert.equal((await invoke('desktop_load_account')).__desktopMeta.profileRevisions.p1,5);

// Contract v4: preview/mock must reject the same coercion-ambiguous IPC types as
// the native host instead of silently Number()/String() coercing them.
for (const badRevision of ['5', true, 5.0 + 0.5, -1, Number.MAX_SAFE_INTEGER + 1]) {
  await assert.rejects(
    invoke('desktop_transaction_delete',{profileId:'p1',entityId:'t1',expectedRevision:badRevision}),
    /expectedRevision/
  );
}
await assert.rejects(
  invoke('desktop_transaction_delete',{profileId:1,entityId:'t1',expectedRevision:5}),
  /profileId must be/
);
await assert.rejects(
  invoke('desktop_transaction_delete',{profileId:'p1',entityId:1,expectedRevision:5}),
  /entityId must be/
);
assert.equal(state().__desktopMeta.profileRevisions.p1,5,'invalid IPC types must not mutate revision');

// Missing delete is a no-op in the Python core and therefore must not fabricate a
// revision increment in preview/mock mode.
const missingDelete=await invoke('desktop_transaction_delete',{profileId:'p1',entityId:'missing',expectedRevision:5});
assert.equal(missingDelete.deleted,false);
assert.equal(missingDelete.revision,5);
assert.equal(state().__desktopMeta.profileRevisions.p1,5);

await assert.rejects(
  invoke('desktop_transaction_update',{profileId:'p1',entityId:'missing',patch:{valor:99},expectedRevision:5}),
  /Entity not found/
);
assert.equal(state().__desktopMeta.profileRevisions.p1,5,'failed update must not consume revision');

const created=await invoke('desktop_transaction_create',{profileId:'p1',item:{id:'t2',valor:20},expectedRevision:5});
assert.equal(created.revision,6);
assert.equal(state().__desktopMeta.profileRevisions.p1,6);

await assert.rejects(
  invoke('desktop_transaction_create',{profileId:'p1',item:{id:'t2',valor:21},expectedRevision:6}),
  /already exists/
);
assert.equal(state().__desktopMeta.profileRevisions.p1,6,'duplicate create must not consume revision');

// Failed compound mutation may edit an in-memory temporary state, but must never
// commit a partial operation or a revision bump to durable mock storage.
const beforeCompound=JSON.stringify(state());
await assert.rejects(invoke('desktop_apply_compound',{
  profileId:'p1',expectedRevision:6,operations:[
    {action:'create',path:'contas',item:{id:'a1',nome:'Conta'}},
    {action:'update',path:'transacoes',entityId:'does-not-exist',patch:{valor:1}}
  ]
}),/Entity not found/);
assert.equal(JSON.stringify(state()),beforeCompound,'compound failure must be atomic');

// Fixed-command preview parity for diagnostics and recoverable profile lifecycle.
const health=await invoke('desktop_health_check');
assert.equal(health.ok,true);assert.equal(health.schemaVersion,6);assert.equal(health.profileCount,1);
const audit=await invoke('desktop_audit_references',{profileId:'p1'});
assert.equal(audit.valid,true);assert.deepEqual(Array.from(audit.issues),[]);
const p2=await invoke('desktop_create_profile',{profile:{id:'p2',name:'Amanda'},data:{transacoes:[],contas:[]}});
assert.equal(p2.revision,1);assert.deepEqual(state().config.profileOrder,['p1','p2']);
const p2del=await invoke('desktop_delete_profile',{profileId:'p2',expectedRevision:1,reason:'runtime-test'});
assert.equal(p2del.deleted,true);assert.deepEqual(state().config.profileOrder,['p1']);
const deleted=await invoke('desktop_list_deleted_profiles',{});
assert.equal(deleted.items.length,1);assert.equal(deleted.items[0].profileId,'p2');
const restored=await invoke('desktop_restore_deleted_profile',{tombstoneId:deleted.items[0].tombstoneId});
assert.equal(restored.profileId,'p2');assert.equal(restored.revision,1);assert.deepEqual(state().config.profileOrder,['p1','p2']);
assert.equal((await invoke('desktop_list_deleted_profiles',{})).items.length,0,'restored tombstone must not appear while profile is live');

await invoke('desktop_save_profiles',{profiles:[{id:'p1',name:'Pedro'},{id:'p2',name:'Amanda'}]});
assert.deepEqual(state().config.profileOrder,['p1','p2']);
const cfg=await invoke('desktop_save_config',{config:{theme:'light',font:'compact',profileOrder:['p2','p1']}});
assert.equal(cfg.config.theme,'light');
assert.deepEqual(Array.from(cfg.config.profileOrder),['p1','p2'],'stale config must not reorder profiles');
assert.deepEqual(state().config.profileOrder,['p1','p2']);

const backup=await invoke('desktop_create_backup',{reason:'manual',path:'/must/not/be/used'});
assert.equal(backup.ok,false);
assert.equal(backup.reason,'native_backend_required');

console.log('OK — Desktop mock runtime: strict v4 IPC types, diagnostics, recoverable profile lifecycle, no phantom revisions, atomic failure, config order authority, no filesystem backup path.');
