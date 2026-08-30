import fs from 'node:fs';
import vm from 'node:vm';
import assert from 'node:assert/strict';

const calls=[];
let nativeRevision=5;
const initial={
  profiles:[{id:'p1',name:'Pedro'}],
  dataByProfile:{p1:{transacoes:[{id:'t1',valor:1,nome:'A'}],contas:[{id:'a1',nome:'Conta',saldo:10}]}},
  config:{theme:'light',font:'compact',profileOrder:['p1']},
  __desktopMeta:{schemaVersion:6,profileRevisions:{p1:nativeRevision}}
};
const testConsole={...console,error(){}};
const sandbox={console:testConsole,structuredClone,setTimeout,clearTimeout,window:null,S:{profiles:[],config:{theme:'stale'},currentProfile:null,data:null},localStorage:{getItem(){return null},setItem(){},removeItem(){}}};
sandbox.window=sandbox;sandbox.__BORION_DESKTOP__=true;
sandbox.BorionDesktopBridge={native:true,async invoke(command,payload={}){
  calls.push({command,payload:structuredClone(payload)});
  if(command==='desktop_load_account')return structuredClone(initial);
  if(command==='desktop_create_profile'){nativeRevision=1;return {ok:true,profile:structuredClone(payload.profile),revision:1};}
  if(command==='desktop_delete_profile')return {ok:true,deleted:true,profileId:String(payload.profileId),backup:'pre-delete.borion'};
  if(command==='desktop_save_profiles')return {ok:true};
  if(command==='desktop_save_config')return {ok:true,config:structuredClone(payload.config)};
  if(command==='desktop_apply_compound'||command==='desktop_save_profile'||/^desktop_(transaction|account|card|fixed_expense|boleto|transfer|goal|subscription|reserve_box|reserve_move|check)_(create|update|delete)$/.test(command)){
    if(Number(payload.expectedRevision)!==nativeRevision){
      throw Object.assign(new Error(`Profile revision conflict: expected ${payload.expectedRevision}, current ${nativeRevision}`),{code:'DESKTOP_REVISION_CONFLICT'});
    }
    nativeRevision++;
    return {ok:true,revision:nativeRevision,entity:payload.patch||payload.item||null,deleted:command.endsWith('_delete')};
  }
  return {ok:true};
}};
vm.createContext(sandbox);
const file=new URL('../frontend/js/desktop/01-desktop-storage-adapter.js', import.meta.url);
vm.runInContext(fs.readFileSync(file,'utf8'),sandbox,{filename:'01-desktop-storage-adapter.js'});

await sandbox.BorionDesktopStore.bootstrap();
assert.equal(sandbox.getProfiles().length,1);
assert.equal(sandbox.getProfileData('p1').transacoes[0].id,'t1');
assert.equal(sandbox.BorionDesktopStore._expectedRevision('p1'),5);
assert.equal(sandbox.S.profiles.length,1,'SQLite snapshot must hydrate legacy UI global state');
assert.equal(sandbox.S.config.theme,'light','SQLite config must replace stale browser config before render');

const copy=sandbox.getProfileData('p1');copy.transacoes[0].valor=999;
assert.equal(sandbox.getProfileData('p1').transacoes[0].valor,1,'read must clone cache');

// Isolated single-entity edit -> narrow IPC command, no whole-profile save.
const one=sandbox.getProfileData('p1');one.transacoes[0].valor=2;
sandbox.setProfileData('p1',one);
await new Promise(r=>setTimeout(r,10));
assert.ok(calls.some(x=>x.command==='desktop_transaction_update'&&x.payload.entityId==='t1'));
assert.equal(sandbox.BorionDesktopStore._expectedRevision('p1'),6);
assert.equal(calls.filter(x=>x.command==='desktop_save_profile').length,0);

// Two recognized collections changed together -> one bounded native compound transaction.
const multi=sandbox.getProfileData('p1');multi.transacoes[0].nome='B';multi.contas[0].saldo=20;
sandbox.setProfileData('p1',multi);
await sandbox.BorionDesktopStore.drain('p1');
const compoundCall=calls.find(x=>x.command==='desktop_apply_compound'&&x.payload.expectedRevision===6);
assert.ok(compoundCall);
assert.equal(compoundCall.payload.operations.length,2);
assert.ok(compoundCall.payload.operations.some(op=>op.path==='transacoes'&&op.action==='update'));
assert.ok(compoundCall.payload.operations.some(op=>op.path==='contas'&&op.action==='update'));
assert.equal(calls.filter(x=>x.command==='desktop_save_profile').length,0);
assert.equal(sandbox.BorionDesktopStore._expectedRevision('p1'),7);

// The detector covers every one of the 29 canonical syncable collection paths.
const allPaths=[
  ['transacoes'],['tags'],['refunds'],['fixas'],['fixaPagamentos'],['estornos'],['liquidez'],['bens'],['contas'],['cartoes'],
  ['boletos'],['transferencias'],['agenda'],['metas'],['notificacoes'],['assinaturas'],['assinaturaCobrancas'],['importBatches'],['accountMigrationReview'],
  ['investimentos','emCaixa'],['investimentos','ativos'],['moedasEstrangeiras','positions'],['moedasEstrangeiras','moves'],['moedasEstrangeiras','rateHistory'],
  ['reservas','boxes'],['reservas','moves'],['reservas','monthlyReports'],['cheques','items'],['notes','items']
];
function setPath(obj,path,value){let cur=obj;for(let i=0;i<path.length-1;i++){cur[path[i]]??={};cur=cur[path[i]];}cur[path.at(-1)]=value;}
const fullBefore={},fullAfter={};
allPaths.forEach((path,i)=>{setPath(fullBefore,path,[{id:`e${i}`,value:1}]);setPath(fullAfter,path,[{id:`e${i}`,value:2}]);});
const allOps=sandbox.BorionDesktopDetectCompoundEntityMutations(fullBefore,fullAfter);
assert.equal(allPaths.length,29);
assert.equal(allOps.length,29);
assert.equal(new Set(allOps.map(op=>op.path)).size,29);

// More than the bounded native limit fails back instead of constructing a giant IPC transaction.
const hugeBefore=structuredClone(fullBefore), hugeAfter=structuredClone(fullBefore);
setPath(hugeBefore,['transacoes'],[]);
setPath(hugeAfter,['transacoes'],Array.from({length:257},(_,i)=>({id:`bulk${i}`,value:i})));
assert.equal(sandbox.BorionDesktopDetectCompoundEntityMutations(hugeBefore,hugeAfter),null);

// A financial entity edit plus an unknown/config change must preserve legacy atomic semantics
// through the whole-profile fallback, never a partial compound save.
const fallback=sandbox.getProfileData('p1');
fallback.transacoes[0].nome='Fallback-safe';
fallback.unknownFutureModule={preserve:true};
const fallbackCallStart=calls.length;
sandbox.setProfileData('p1',fallback);
await sandbox.BorionDesktopStore.drain('p1');
const fallbackCalls=calls.slice(fallbackCallStart);
assert.ok(fallbackCalls.some(x=>x.command==='desktop_save_profile'&&x.payload.expectedRevision===7));
assert.equal(fallbackCalls.filter(x=>x.command==='desktop_apply_compound').length,0);
assert.equal(sandbox.BorionDesktopStore._expectedRevision('p1'),8);

// A stale UI revision is fail-closed: native state is not overwritten and profile is marked desynced.
sandbox.BorionDesktopStore.revisions.set('p1',1);
const stale=sandbox.getProfileData('p1');stale.transacoes[0].valor=33;
sandbox.setProfileData('p1',stale);
await new Promise(r=>setTimeout(r,20));
assert.ok(sandbox.BorionDesktopStore.status().desynced.includes('p1'));
assert.match(String(sandbox.BorionDesktopStore.status().lastError),/revision conflict/i);

// New profiles are created explicitly before metadata-list persistence.
const callCountBeforeProfileAdd=calls.length;
sandbox.setProfiles([{id:'p1',name:'P'},{id:'p2',name:'A'}]);
await new Promise(r=>setTimeout(r,20));
assert.equal(sandbox.getProfiles().length,2);
const addCalls=calls.slice(callCountBeforeProfileAdd).map(x=>x.command);
assert.ok(addCalls.includes('desktop_create_profile'));
assert.ok(addCalls.includes('desktop_save_profiles'));
assert.ok(addCalls.indexOf('desktop_create_profile')<addCalls.indexOf('desktop_save_profiles'),'create must precede list save');
assert.equal(sandbox.BorionDesktopStore._expectedRevision('p2'),1);

// A stale theme/config save cannot roll profileOrder back after profile metadata changed.
sandbox.setConfig({theme:'dark',profileOrder:['p2','p1']});
await sandbox.BorionDesktopStore.configQueue;
const configCall=[...calls].reverse().find(x=>x.command==='desktop_save_config');
assert.ok(configCall);
assert.deepEqual(Array.from(configCall.payload.config.profileOrder),['p1','p2']);
assert.equal(sandbox.getConfig().theme,'dark');

assert.equal(sandbox.hasExitSavePending('p1'),false);
console.log('OK — Desktop adapter v5: revision CAS, narrow entity IPC, bounded compound IPC, whole-profile fallback, clone isolation, desync fail-closed.');
