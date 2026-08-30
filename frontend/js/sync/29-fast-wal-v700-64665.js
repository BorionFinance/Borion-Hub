/* Borion Finance v7.10.19 — WAL somente em memória de sessão.
   Nenhum payload financeiro é persistido em IndexedDB/localStorage. A durabilidade real
   entre sessões é fornecida exclusivamente pelo journal/current.json no Google Drive. */
(function(global){
'use strict';
const RELEASE=global.BORION_RELEASE||{label:'7.11.23',releaseId:'borion-7.11.23-correcoes'};
const records=new Map();let sequenceSeed=0;
function clone(v){return borionClone(v);}
function folderId(){try{return String(global.GoogleDriveProvider&&GoogleDriveProvider.folderId||'');}catch(_){return '';}}
function capture(options={}){
  if(typeof S==='undefined'||!S||!S.currentProfile||!S.data)return null;
  const f=String(options.folderId||folderId()||'');if(!f)return null;
  return {folderId:f,profileId:String(S.currentProfile.id||''),profiles:clone(S.profiles||[]),data:clone(S.data),config:clone(S.config||{}),profileTombstones:typeof getProfileTombstones==='function'?clone(getProfileTombstones()):{},reason:String(options.reason||'data_change'),operationId:String(options.operationId||'')||null,sequence:++sequenceSeed,capturedAt:Date.now()};
}
async function persistCurrent(options={}){const rec=capture(options);if(!rec)return {saved:false,reason:'missing_current_profile_or_folder'};records.set(rec.folderId,rec);return {saved:true,folderId:rec.folderId,sequence:rec.sequence,memoryOnly:true};}
async function waitForCurrent(reason='wait'){await persistCurrent({reason});return true;}
async function recover(id,remoteSnapshot){const f=String(id||folderId()||'');const rec=records.get(f);if(!rec||!remoteSnapshot)return null;const payload=clone(remoteSnapshot);const remoteProfiles=Array.isArray(payload.profiles)?payload.profiles:[];const localIds=new Set((rec.profiles||[]).filter(Boolean).map(p=>String(p.id)));payload.profiles=(rec.profiles||[]).concat(remoteProfiles.filter(p=>p&&!localIds.has(String(p.id))));payload.dataByProfile=Object.assign({},payload.dataByProfile||{});if(rec.profileId&&rec.data)payload.dataByProfile[rec.profileId]=clone(rec.data);payload.config=Object.assign({},payload.config||{},clone(rec.config||{}));payload.__syncMeta640=Object.assign({},payload.__syncMeta640||{});payload.__syncMeta640.profileTombstones=Object.assign({},payload.__syncMeta640.profileTombstones||{},clone(rec.profileTombstones||{}));return {payload,record:rec};}
async function bindOperation(id,operationId,sequence){const f=String(id||folderId()||'');const rec=records.get(f);if(!rec)return false;if(sequence&&Number(rec.sequence)!==Number(sequence))return false;rec.operationId=String(operationId||'')||null;return true;}
async function sequence(id){const rec=records.get(String(id||folderId()||''));return Number(rec&&rec.sequence)||0;}
async function confirm(id,operationId,confirmedSequence){const f=String(id||folderId()||'');const rec=records.get(f);if(!rec)return true;if(confirmedSequence&&Number(rec.sequence)>Number(confirmedSequence))return false;if(operationId&&rec.operationId&&String(rec.operationId)!==String(operationId))return false;records.delete(f);return true;}
async function status(id){const f=String(id||folderId()||'');const rec=records.get(f);return {release:RELEASE,folderId:f,pending:!!rec,memoryOnly:true,record:rec?{profileId:rec.profileId,reason:rec.reason,operationId:rec.operationId,sequence:rec.sequence,capturedAt:rec.capturedAt}:null};}
try{if(global.indexedDB){indexedDB.deleteDatabase('borion_fast_wal_v700_64665');indexedDB.deleteDatabase('borion_fast_wal_v700');}}catch(_){}
global.BorionFastWal700={release:RELEASE,persistCurrent,waitForCurrent,recover,bindOperation,sequence,confirm,status,_test:{capture}};
})(window);
