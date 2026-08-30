import fs from 'node:fs';
import vm from 'node:vm';
import assert from 'node:assert/strict';

function makeSandbox({failDelete=false}={}){
  const calls=[];
  const sandbox={
    window:null,__BORION_DESKTOP__:true,navigator:{onLine:false},localStorage:{removeItem(k){calls.push(['local-remove',k]);}},
    document:{documentElement:{dataset:{}}},
    S:{profiles:[{id:'p1',name:'Pedro'},{id:'p2',name:'Amanda'}],currentProfile:{id:'p1'},data:{},config:{profileOrder:['p1','p2']}},
    BorionDataActions6401:{},
    BorionDesktopStore:{async deleteProfileNative(id,reason){calls.push(['native-delete',id,reason]);if(failDelete)throw new Error('pre-delete backup failed');return {deleted:true,profileId:id,backup:'pre-delete.borion'};},status(){return {}}},
    setProfiles(list){calls.push(['setProfiles',list.map(x=>x.id)]);},setConfig(){calls.push(['setConfig']);},
    async idbDeleteProfileData(id){calls.push(['cache-delete',id]);},clearExitSavePending(id){calls.push(['clear-pending',id]);},
    renderView(){calls.push(['renderView']);},renderGate(){calls.push(['renderGate']);},
    LS_DATA_PREFIX:'borion_profile_',console,
  };
  sandbox.window=sandbox;
  vm.createContext(sandbox);
  const file=new URL('../frontend/js/desktop/99-desktop-ui-overrides.js',import.meta.url);
  vm.runInContext(fs.readFileSync(file,'utf8'),sandbox,{filename:'99-desktop-ui-overrides.js'});
  return {sandbox,calls};
}

{
  const {sandbox,calls}=makeSandbox();
  const result=await sandbox.BorionDataActions6401.deleteProfileAndSync('p2','unit-test');
  assert.equal(result.deleted,true);assert.equal(result.backup,'pre-delete.borion');
  assert.deepEqual(sandbox.S.profiles.map(x=>x.id),['p1']);
  assert.equal(calls[0][0],'native-delete','native backup/delete must happen before UI removal');
  assert.ok(calls.some(x=>x[0]==='setProfiles'));
}
{
  const {sandbox,calls}=makeSandbox({failDelete:true});
  await assert.rejects(()=>sandbox.BorionDataActions6401.deleteProfileAndSync('p2','unit-test'),/backup failed/);
  assert.deepEqual(sandbox.S.profiles.map(x=>x.id),['p1','p2'],'UI must remain intact if native pre-delete backup fails');
  assert.equal(calls.filter(x=>x[0]==='setProfiles').length,0);
}
console.log('OK — Desktop profile lifecycle: native-first pre-delete backup, UI mutation only after success, failure preserves UI.');
