/* Borion Finance — Eventos dinâmicos, splash, inicialização e PWA/service worker. */

/* ---------------- Wire dynamic view-level events ---------------- */
function wireViewEvents(){
  const fontSel = $('#cfg_font');
  if(fontSel) fontSel.onchange = ()=>{
    S.config.font = fontSel.value;
    setConfig(S.config);
    applyFont();
    toast('Fonte atualizada.');
  };
  const themeSel = $('#cfg_theme');
  if(themeSel) themeSel.onchange = ()=>{
    S.config.theme = themeSel.value;
    setConfig(S.config);
    applyTheme();
    toast('Tema atualizado.');
  };
  const uiModeSel = $('#cfg_ui_mode');
  if(uiModeSel) uiModeSel.onchange = ()=>{
    S.config.uiMode = uiModeSel.value;
    setConfig(S.config);
    applyInterfaceMode();
    renderApp();
    toast(resolvedInterfaceMode()==='smartphone'?'Smartphone Mode ativado.':'Modo Pro ativado.');
  };
  const popupDur = $('#cfg_popup_duration');
  if(popupDur) popupDur.onchange = ()=>{
    if(!S.config.popupNotifs) S.config.popupNotifs={enabled:true,durationMs:40000};
    S.config.popupNotifs.durationMs = Number(popupDur.value)||40000;
    setConfig(S.config);
    toast('Tempo dos popups atualizado.');
  };
  Object.keys(ICON_COLOR_LABELS).forEach(key=>{
    const inp = $('#ic_'+key);
    if(inp) inp.onchange = ()=>{
      if(!S.config.iconColors) S.config.iconColors = Object.assign({}, DEFAULT_ICON_COLORS);
      S.config.iconColors[key] = inp.value;
      setConfig(S.config);
      renderView();
    };
  });
  ['import_file','import_file_backup','import_file_cloud'].forEach(fid=>{
    const input = $('#'+fid);
    if(!input) return;
    input.onchange = (e)=>{
      const file = e.target.files[0];
      if(!file) return;
      const reader = new FileReader();
      reader.onload = ()=>{
        try{
          const obj = JSON.parse(reader.result);
          handleImport(obj);
        }catch(err){ alert('Arquivo inválido ou corrompido.'); }
      };
      reader.readAsText(file);
      input.value='';
    };
  });
}

/* A implementação de handleImport() fica mais abaixo, perto do boot/PWA
   (função única, com o fluxo "logado na nuvem" ciente do perfil ativo). */

/* ---------------- Aviso de salvamento final ao sair ---------------- */
/* V6.19.0 — Ctrl+S: força um salvamento imediato, adaptado ao modo de armazenamento
   atual. No Google Drive, ignora de propósito a checagem de conflito (a pessoa está
   dizendo explicitamente "quero que a minha versão valha"). */
let forceManualSaveInFlight=null;
async function forceManualSave(){
  if(forceManualSaveInFlight) return forceManualSaveInFlight;
  forceManualSaveInFlight=(async()=>{
    try{
      const backupModule = window.Settings || (typeof Settings!=='undefined' ? Settings : null);
      if(backupModule && typeof backupModule.manualBackup==='function'){
        const result=await backupModule.manualBackup({targets:'both',reason:'manual_drive_local',interactive:true});
        if(!result || (!result.driveOk && !result.localOk)) throw new Error('nenhum destino confirmou o backup');
        return result;
      }
      throw new Error('o módulo de backup manual não foi carregado');
    }catch(e){
      toast('Falha ao salvar: '+(e&&e.message?e.message:String(e)));
      return null;
    }finally{
      forceManualSaveInFlight=null;
    }
  })();
  return forceManualSaveInFlight;
}

function hasAnyPendingExitWork(){
  try{
    if(S&&S.currentProfile&&S.data&&typeof hasExitSavePending==='function'&&hasExitSavePending(S.currentProfile.id))return true;
    const provider=window.GoogleDriveProvider||null;
    if(provider&&(provider.dirty||provider._syncInFlight||provider._strictCommitPromise||provider.hasPersistedPending&&provider.hasPersistedPending()||provider.hasPersistedConsolidation&&provider.hasPersistedConsolidation()))return true;
    if(window.BorionStrictPendingRecovery&&provider&&BorionStrictPendingRecovery.has(provider.folderId))return true;
  }catch(e){}
  return false;
}

const ExitSaveGuard = {
  dismissed:false,
  saving:false,
  getEl(){ return document.getElementById('exit-save-banner'); },
  /* V6.16.0 — o banner "Confirme o salvamento" foi removido a pedido: o salvamento já
     é automático e silencioso (ver finalSaveSilently, chamado em beforeunload/
     visibilitychange/pagehide) — não faz sentido também pedir confirmação manual. O
     indicador visual agora é só o selo pequeno no topo do app ("salvando..."). */
  shouldShow(){ return false; },
  refresh(){
    const old = this.getEl();
    if(old) old.remove();
  },
  finalSaveSilently(reason='exit'){
    try{
      // V6.17.0 — bug real corrigido: isso rodava em TODO Alt-Tab (tab ficando
      // oculta), mesmo sem nada pra salvar — forçando uma checagem de token do
      // Google a cada vez, o que podia acabar abrindo/piscando a janela de login do
      // Google. Agora só faz alguma coisa se existir mesmo uma alteração pendente.
      if(!hasAnyPendingExitWork()) return;
      // v7.10.19 — mantém somente uma foto temporária em RAM enquanto solicita a confirmação no Drive.
      // Nenhum payload financeiro é persistido localmente.
      if(window.BorionFastWal700&&S&&S.currentProfile&&S.data)BorionFastWal700.persistCurrent({reason:'exit_'+reason});
      if(window.BorionSecurity700&&S&&S.currentProfile&&S.data)BorionSecurity700.captureCurrent('exit_'+reason,{immediate:true});
      if(window.BorionStrictDrive&&BorionStrictDrive.shouldUseMemory()){
        if(window.BorionStrictPendingRecovery)BorionStrictPendingRecovery.persist('exit_'+reason);
        if(window.GoogleDriveProvider&&GoogleDriveProvider.isConnected()){
          if(typeof GoogleDriveProvider.joinOrRequestStrictCommit==='function')GoogleDriveProvider.joinOrRequestStrictCommit('exit_'+reason);
          else GoogleDriveProvider.syncNow({source:'exit_'+reason});
        }
        return;
      }
      confirmFinalSave(reason);
      if(window.GoogleDriveProvider && GoogleDriveProvider.isConnected()) GoogleDriveProvider.syncNow();
    }catch(e){ console.warn('[BORION_EXIT_SAVE][SILENT_WARN]', e); }
  }
};
window.ExitSaveGuard = ExitSaveGuard;

window.addEventListener('beforeunload', e=>{
  if(!hasAnyPendingExitWork()) return;
  ExitSaveGuard.finalSaveSilently('beforeunload');
  // v7.7.9 — o modo cloud-only (v7.0 Security) não guarda mais uma cópia local de
  // segurança: o salvamento acima depende só da gravação no Google Drive terminar.
  // Sem aviso nenhum aqui, fechar rápido demais podia cortar essa gravação no meio
  // e a mudança feita por último se perdia (ou "voltava" ao reabrir em outro
  // dispositivo). O diálogo nativo do navegador dá tempo real pro salvamento em
  // andamento terminar em segundo plano enquanto a pessoa decide sair ou não.
  e.preventDefault();
  e.returnValue = 'O Borion ainda está confirmando a alteração no Google Drive. Aguarde concluir antes de fechar.';
  return e.returnValue;
});
window.addEventListener('visibilitychange', ()=>{
  if(document.visibilityState==='visible'){
    ExitSaveGuard.refresh();
    if(typeof window.syncGlobalScrollLockState==='function') window.syncGlobalScrollLockState({source:'boot.visibility'});
  }
  if(document.visibilityState==='hidden') ExitSaveGuard.finalSaveSilently('visibilitychange');
});
window.addEventListener('pagehide', ()=> ExitSaveGuard.finalSaveSilently('pagehide'));

/* V6.20.0 — bug real corrigido: "atualizar a página e voltar (botão Voltar do
   navegador) mostra uma versão antiga, atualizar de novo mostra a certa". Causa: o
   navegador pode restaurar a página inteira a partir do bfcache (back-forward cache)
   ao usar o botão Voltar depois de um F5 — isso NÃO reexecuta o boot() abaixo nem
   `loadFromDrive()`, só devolve o DOM/estado congelado de um instante anterior (que
   podia ser de antes do current.json terminar de sincronizar). Um F5 de verdade
   corrige na hora porque aí sim o boot roda de novo do zero e busca o current.json
   mais recente — daí a impressão de "só corrige na segunda vez". O evento `pageshow`
   com `event.persisted===true` é como o navegador avisa "essa página veio do
   bfcache" — usamos isso pra forçar um reload de verdade e garantir que o app sempre
   mostra o estado mais recente, nunca um congelado. */
window.addEventListener('pageshow', (e)=>{
  if(e.persisted) location.reload();
});

/* V7.11.23 — pedido: reduzir pra zero a necessidade de recarregar a página
   2-3 vezes pra pegar uma atualização, principalmente depois de vários dias
   sem abrir o Borion. O Service Worker já troca de versão sozinho em segundo
   plano assim que detecta bytes novos em sw.js (skipWaiting + clients.claim,
   ver sw.js) — o problema é que uma aba JÁ ABERTA continua rodando o JS antigo
   até uma navegação de verdade acontecer; só o "F5 na mão" resolvia isso até
   agora. Este listener ouve exatamente o instante em que o navegador troca o
   controlador desta aba pra um Service Worker mais novo, e recarrega sozinho
   uma única vez — sem esperar o usuário perceber que está numa versão velha.
   Duas proteções: (1) só age se a aba JÁ tinha um controlador antes (nunca
   dispara na primeiríssima instalação do PWA, onde não haveria nada de
   "atualizado" pra mostrar); (2) nunca interrompe uma edição em andamento —
   se algum formulário estiver sujo (BorionEditGuard, o mesmo guarda usado
   pra aplicar alterações remotas do Drive com segurança), espera terminar
   antes de recarregar. */
if('serviceWorker' in navigator){
  const borionHadControllerAtLoad=!!navigator.serviceWorker.controller;
  let borionSWReloadTriggered=false;
  navigator.serviceWorker.addEventListener('controllerchange',()=>{
    if(!borionHadControllerAtLoad||borionSWReloadTriggered)return;
    const reloadWhenSafe=()=>{
      if(borionSWReloadTriggered)return;
      if(window.BorionEditGuard&&!BorionEditGuard.isSafeForRemoteApply()){
        window.addEventListener('borion-edit-guard-change',reloadWhenSafe,{once:true});
        return;
      }
      borionSWReloadTriggered=true;
      /* V7.12.4 — freio contra loop infinito de atualização. Se o cache do
         navegador/CDN ficar inconsistente entre deploys (ex.: deploy seguido de
         rollback rápido), o Service Worker pode trocar de versão a cada
         navegação, e esse listener recarregava a página sem nenhum limite — a
         pessoa ficava presa vendo "Atualizando..." pra sempre, sem saber que
         precisava limpar o navegador na mão. Agora contamos quantas vezes isso
         aconteceu numa janela curta (sessionStorage — sobrevive ao reload, mas
         some ao fechar a aba); na 3ª vez em menos de 2 minutos, em vez de
         recarregar do mesmo jeito, o próprio Borion desregistra o Service
         Worker e limpa os caches deste navegador (sem apagar login/perfil —
         dados financeiros continuam só no Google Drive) e só então recarrega,
         quebrando o ciclo sozinho. */
      const LOOP_KEY='borion_sw_reload_loop',LOOP_WINDOW_MS=120000,LOOP_LIMIT=3;
      let loopState={count:0,firstAt:0};
      try{loopState=JSON.parse(sessionStorage.getItem(LOOP_KEY)||'null')||loopState;}catch(_e){}
      const now=Date.now();
      if(!loopState.firstAt||now-loopState.firstAt>LOOP_WINDOW_MS){loopState={count:0,firstAt:now};}
      loopState.count+=1;
      try{sessionStorage.setItem(LOOP_KEY,JSON.stringify(loopState));}catch(_e){}
      if(loopState.count>=LOOP_LIMIT){
        try{sessionStorage.removeItem(LOOP_KEY);}catch(_e){}
        try{if(typeof toast==='function')toast('Ciclo de atualização detectado — limpando cache deste navegador...');}catch(_e){}
        Promise.resolve().then(async()=>{
          try{
            if(navigator.serviceWorker&&navigator.serviceWorker.getRegistrations){
              const regs=await navigator.serviceWorker.getRegistrations();
              for(const r of regs){await r.unregister();}
            }
            if(window.caches){
              const keys=await caches.keys();
              for(const k of keys){await caches.delete(k);}
            }
          }catch(_e){}
        }).finally(()=>{ setTimeout(()=>location.reload(),300); });
        return;
      }
      try{if(typeof toast==='function')toast('Atualizando o Borion para a versão mais recente...');}catch(_e){}
      setTimeout(()=>location.reload(),500);
    };
    reloadWhenSafe();
  });
}

function borionClearSWReloadLoopCounter(){try{sessionStorage.removeItem('borion_sw_reload_loop');}catch(_e){}}

/* ---------------- BOOT ---------------- */
let borionServiceWorkerPromise=null;
function registerBorionServiceWorker642(){
  if(window.__BORION_DESKTOP__)return Promise.resolve(null);
  if(borionServiceWorkerPromise)return borionServiceWorkerPromise;
  borionServiceWorkerPromise=(async()=>{
    if(!('serviceWorker' in navigator)||!/^https?:$/.test(location.protocol))return null;
    try{
      const releaseId=window.BORION_RELEASE_ID||'borion-7.11.23-correcoes';
      const desiredUrl=new URL(`./sw.js?v=${encodeURIComponent(releaseId)}`,location.href).href;
      let registration=await navigator.serviceWorker.getRegistration('./');
      const currentWorker=registration&&(registration.installing||registration.waiting||registration.active);
      const currentUrl=currentWorker&&currentWorker.scriptURL||'';

      /* V7.10.19 — não refaz register/update em toda abertura.
         Se o release mudou, registra a URL nova imediatamente. Se é a mesma versão,
         uma verificação explícita no máximo a cada 15 min é suficiente; o próprio SW
         também possui a sonda leve de release. Isso corta requests sem atrasar deploys. */
      if(!registration||currentUrl!==desiredUrl){
        registration=await navigator.serviceWorker.register(desiredUrl,{scope:'./',updateViaCache:'none'});
        try{localStorage.setItem('borion_sw_update_checked_at',String(Date.now()));}catch(_e){}
      }else{
        let last=0;try{last=Number(localStorage.getItem('borion_sw_update_checked_at'))||0;}catch(_e){}
        if(Date.now()-last>=15*60*1000){
          try{localStorage.setItem('borion_sw_update_checked_at',String(Date.now()));}catch(_e){}
          registration.update().catch(()=>{});
        }
      }
      return registration;
    }catch(e){
      console.warn('[BORION][PWA] service worker indisponível; o aplicativo segue normalmente:',e);
      return null;
    }
  })();
  return borionServiceWorkerPromise;
}

function borionBootTaskTimeout(promise,timeoutMs,code,message){
  let timer=null;
  return Promise.race([
    Promise.resolve(promise),
    new Promise((_,reject)=>{timer=setTimeout(()=>reject(Object.assign(new Error(message||'Uma etapa local demorou além do limite seguro.'),{code:code||'BOOT_TASK_TIMEOUT'})),timeoutMs);})
  ]).finally(()=>{if(timer)clearTimeout(timer);});
}

let borionBootRunning=false;
/* V7.8.2 — RECUPERAÇÃO SILENCIOSA ANTES DE MOSTRAR A TELA DE FALHA.
   A tela "Não foi possível concluir a abertura" aparecia por causa de falhas
   passageiras que se resolvem sozinhas em 1-2 segundos: janela fechada no meio
   do carregamento, wi-fi trocando para dados, um 429/5xx do Drive, um token
   ainda renovando. Agora esses casos são repetidos em silêncio (até 2 vezes,
   com espera curta) e a tela de falha só aparece quando o problema é real. */
let borionBootSilentRetries=0;
const BORION_BOOT_MAX_SILENT_RETRIES=2;
function borionBootErrorIsTransient642(error){
  const code=String(error&&error.code||'');
  if(['DRIVE_BOOT_PENDING','DRIVE_BOOT_CONFIRMATION','DEVICE_STORAGE_TIMEOUT','DURABLE_QUEUE_TIMEOUT','BOOT_TASK_TIMEOUT'].includes(code))return true;
  const message=String(error&&error.message||error||'').toLowerCase();
  if(/sem internet|offline/.test(message))return false;
  return /failed to fetch|networkerror|load failed|tempo limite|timeout|timed out|status 429|status 5\d\d|conexão|conexao|rede/.test(message);
}
function borionBootCanSilentlyReauth642(error){
  if(!navigator.onLine)return false;
  if(!(window.GoogleDriveAuth&&GoogleDriveAuth.hasUsableToken&&GoogleDriveAuth.hasUsableToken()))return false;
  return !!(window.GoogleDriveProvider&&GoogleDriveProvider._isAuthError&&GoogleDriveProvider._isAuthError(error));
}
async function runBorionBoot642(){
  if(borionBootRunning)return;
  borionBootRunning=true;
  const storageMode=getStorageMode();
  if(window.__BORION_DESKTOP__&&window.BorionDesktopStore)await BorionDesktopStore.bootstrap();
  const retry=()=>runBorionBoot642();
  const reconnect=async()=>{
    // A abertura recomeça do zero (contador de tentativas silenciosas incluso),
    // porque agora é a pessoa quem pediu explicitamente.
    borionBootSilentRetries=0;
    const interactive=!(window.GoogleDriveAuth&&GoogleDriveAuth.hasUsableToken&&GoogleDriveAuth.hasUsableToken());
    const result=await GoogleDriveProvider.connect(interactive,{suppressRender:true});
    if(window.BootProgress)await BootProgress.complete();
    if(result&&result.empty)renderGoogleDriveOnboarding();else{S.gate={mode:'list',error:''};renderGate();}
  };
  const back=()=>{if(window.returnToSimpleGoogleLogin)return window.returnToSimpleGoogleLogin();try{setStorageMode(null);}catch(e){}CloudAuth.mode='login';CloudAuth.error='';CloudAuth.info='';CloudAuth.emailExpanded=false;CloudAuth.render();};
  if(window.BootProgress)BootProgress.start({storageMode,stage:'prepare',retry,reconnect,back});
  try{
    applyFont();applyTheme();applyInterfaceMode();
    if(window.BootProgress)BootProgress.setStage('device');
    // Backup local e atualização do service worker são importantes, porém não
    // bloqueiam login nem seletor. As falhas ficam registradas e são retomadas depois.
    const backupFolderInit=Promise.resolve().then(()=>window.BackupFS&&BackupFS.init?BackupFS.init():null).catch(e=>{if(window.BorionPerf)BorionPerf.event('backup_init_deferred',{error:String(e&&e.message||e)});return null;});
    const swInit=registerBorionServiceWorker642();
    const deviceInit=borionBootTaskTimeout((async()=>{if(window.BorionDevice640){await BorionDevice640.getOrCreateDeviceId();BorionDevice640.newSessionId();}return true;})(),10000,'DEVICE_STORAGE_TIMEOUT','O identificador seguro deste dispositivo demorou além do limite.');
    const queueInit=borionBootTaskTimeout((async()=>{if(window.BorionDurableQueue){const stuck=await BorionDurableQueue.pendingOnly();if(stuck.length&&window.BorionPerf)BorionPerf.event('durable_queue_recovery',{count:stuck.length});}return true;})(),10000,'DURABLE_QUEUE_TIMEOUT','A fila segura de alterações demorou além do limite.');
    const localPrep=Promise.resolve(true);
    // Evita rejeições em tarefas de fundo sem bloquear o caminho crítico.
    backupFolderInit.catch(()=>{});swInit.catch(()=>{});queueInit.catch(()=>{});
    if(window.BootProgress)BootProgress.setStage('storage',{detail:'Preparando armazenamento local e verificando pendências'});

    if(storageMode==='google_drive'){
      if(!navigator.onLine)throw Object.assign(new Error('Sem internet. O Borion usa somente o Google Drive e não abre offline.'),{code:'STRICT_DRIVE_OFFLINE'});
      // Identity, deviceId e IndexedDB são preparados em paralelo. BackupFS e SW
      // continuam em segundo plano e não seguram a conexão com o Google.
      const identity=GoogleDriveAuth.ensureIdentityLoaded();
      const prep=await Promise.allSettled([deviceInit,queueInit,localPrep,identity]);
      const criticalFailure=prep.find(x=>x.status==='rejected');
      if(criticalFailure)throw criticalFailure.reason;
      const result=await GoogleDriveProvider.connect(false,{suppressRender:true});
      if(window.BootProgress){BootProgress.setStage('render');await BootProgress.complete();}
      if(result&&result.empty)renderGoogleDriveOnboarding();else{S.gate={mode:'list',error:''};renderGate();}
      borionClearSWReloadLoopCounter();
      ExitSaveGuard.refresh();
      return;
    }

    if(storageMode==='offline'){
      await Promise.allSettled([deviceInit,localPrep]);
      if(window.BootProgress){BootProgress.setStage('render',{detail:'Preparando seus perfis deste dispositivo'});await BootProgress.complete();}
      // V7.11.23 — modo local não tem escolha de conta, então a animação já
      // dispara aqui, no momento equivalente de "entrada confirmada".
      if(window.BorionIntroSplash&&typeof BorionIntroSplash.play==='function')BorionIntroSplash.play();
      borionClearSWReloadLoopCounter();
      enterLocalMode();return;
    }

    const recovery=/type=recovery|password_recovery|PASSWORD_RECOVERY/i.test(location.hash+location.search);
    if(storageMode==='cloud'||storageMode==='supabase'||recovery){
      await Promise.allSettled([deviceInit,localPrep]);
      if(window.BootProgress)BootProgress.setStage('google_identity',{label:'Conectando à nuvem Borion',detail:'Carregando o acesso à sua conta'});
      await CloudStorage.init({force:true});
      if(window.BootProgress)await BootProgress.complete();
      if(CloudStorage.user&&CloudStorage.recoveryMode){CloudAuth.mode='changePassword';CloudAuth.info='Digite uma nova senha para finalizar a recuperação.';CloudAuth.error='';CloudAuth.render();return;}
      if(CloudStorage.user){
        // V7.11.23 — mesmo gatilho da conta Google: assim que a conta da nuvem
        // Borion é confirmada, mostra a animação de 0 a R$1.000.000 (sem travar
        // a entrada no app, que segue em paralelo).
        if(window.BorionIntroSplash&&typeof BorionIntroSplash.play==='function')BorionIntroSplash.play();
        await enterCloudUser();ExitSaveGuard.refresh();borionClearSWReloadLoopCounter();if(CloudStorage.deleteEmailReturnPending&&window.Settings&&Settings.resumeDeleteAccountFromMagicLink)setTimeout(()=>Settings.resumeDeleteAccountFromMagicLink(),120);return;
      }
      CloudAuth.render();return;
    }

    // Primeira abertura: nenhum SDK remoto é baixado antes da escolha do usuário.
    await Promise.allSettled([deviceInit,localPrep]);
    if(window.BootProgress)await BootProgress.complete();
    borionClearSWReloadLoopCounter();
    CloudAuth.render();
  }catch(error){
    // Antes de qualquer tela de erro: uma tentativa silenciosa para falhas que
    // costumam se resolver sozinhas. A pasta vinculada e os dados nunca são
    // tocados aqui — é apenas uma releitura.
    const transient=borionBootErrorIsTransient642(error);
    const reauth=borionBootCanSilentlyReauth642(error);
    if((transient||reauth)&&borionBootSilentRetries<BORION_BOOT_MAX_SILENT_RETRIES&&navigator.onLine){
      borionBootSilentRetries+=1;
      const attempt=borionBootSilentRetries;
      console.warn(`[BORION][BOOT] falha passageira na abertura (tentativa silenciosa ${attempt}/${BORION_BOOT_MAX_SILENT_RETRIES}):`,error);
      if(window.BootProgress&&BootProgress.setDetail)BootProgress.setDetail('Concluindo a abertura...');
      borionBootRunning=false;
      await new Promise(resolve=>setTimeout(resolve,700*attempt));
      if(reauth){try{await GoogleDriveAuth.ensureFreshToken(false);}catch(refreshError){console.warn('[BORION][BOOT] renovação silenciosa do token não concluiu:',refreshError);}}
      return await runBorionBoot642();
    }
    if(window.BootProgress)BootProgress.fail(error,{retry,reconnect,back,allowBack:true});
    else renderGoogleDriveReconnect(error&&error.message||String(error));
  }finally{borionBootRunning=false;}
}

(function boot(){
  Notifs.closePanelOnOutsideClick();
  BankFilter.closePanelOnOutsideClick();
  document.addEventListener('click',GlobalSearch.outsideClickHandler);
  document.addEventListener('keydown',e=>{if(e.key==='Escape'&&window.MobileMenu)MobileMenu.close();});
  document.addEventListener('keydown',e=>{if((e.ctrlKey||e.metaKey)&&(e.key==='s'||e.key==='S')){e.preventDefault();forceManualSave();}});
  window.addEventListener('resize',()=>{if(window.innerWidth>980&&window.MobileMenu)MobileMenu.close();else if(typeof window.syncGlobalScrollLockState==='function')window.syncGlobalScrollLockState({source:'boot.resize'});});
  if(window.matchMedia){const mq=window.matchMedia('(prefers-color-scheme: light)');const handler=()=>{if(S.config&&S.config.theme==='system')applyTheme();};if(mq.addEventListener)mq.addEventListener('change',handler);else if(mq.addListener)mq.addListener(handler);}
  runBorionBoot642();
})();

/* ---- PWA registrado de forma não bloqueante por registerBorionServiceWorker642(). ---- */

/* V6.9.0 — "Limpar dados deste navegador": zera qualquer perfil/estado salvo só
   neste dispositivo (perfis locais, conta Google/Supabase lembrada, cache do PWA) sem
   precisar de DevTools. NÃO apaga nada que já esteja salvo na nuvem, no Supabase ou no
   Google Drive — só o que está guardado neste navegador específico. Pensado pra
   resolver telas presas (ex: pasta do Drive excluída, sessão antiga confusa) em
   dispositivos de pessoas menos técnicas. */
async function resetDeviceState(options={}){
  try{
    Object.keys(localStorage).forEach(k=>{
      if(k.startsWith('mc_') || k.startsWith('borion_')) localStorage.removeItem(k);
    });
  }catch(e){ console.warn('[resetDeviceState] falha ao limpar localStorage:', e); }
  try{
    if(window.indexedDB && indexedDB.databases){
      const dbs = await indexedDB.databases();
      await Promise.all(dbs.map(db=> db.name ? new Promise(res=>{ const req=indexedDB.deleteDatabase(db.name); req.onsuccess=res; req.onerror=res; req.onblocked=res; }) : Promise.resolve()));
    } else {
      ['borion_findata_v1','borion_local_backups_v1','borion_handles'].forEach(name=>{
        try{ indexedDB.deleteDatabase(name); }catch(e){}
      });
    }
  }catch(e){ console.warn('[resetDeviceState] falha ao limpar IndexedDB:', e); }
  try{
    if('serviceWorker' in navigator){
      const regs = await navigator.serviceWorker.getRegistrations();
      for(const r of regs){ await r.unregister(); }
    }
    if(window.caches){
      const keys = await caches.keys();
      for(const k of keys){ await caches.delete(k); }
    }
  }catch(e){ console.warn('[resetDeviceState] falha ao limpar cache do PWA:', e); }
  if(options.reload!==false) location.reload();
  return true;
}

/* V7.10.0 — recuperação em uma única ação. Mantém o token Google apenas na memória
   da página atual, limpa caches/IndexedDB/localStorage deste navegador e abre o Picker
   para a pessoa escolher novamente a pasta correta. Nada é excluído do Drive. */
async function resetAndRelinkGoogleDrive(button=null){
  const expectedFolder=(window.GoogleDriveProvider&&GoogleDriveProvider.folderName)||'';
  const email=(window.GoogleDriveAuth&&GoogleDriveAuth.user&&GoogleDriveAuth.user.email)||'';
  const detail=document.getElementById('borion-boot-detail')||document.getElementById('gdrive_retry_detail');
  try{
    if(button){button.disabled=true;button.textContent='Limpando este navegador...';}
    if(detail)detail.textContent='Limpando somente os dados locais. Nenhum arquivo do Google Drive será apagado.';
    await resetDeviceState({reload:false});
    if(window.BorionStrictDrive){BorionStrictDrive.profiles=[];BorionStrictDrive.dataByProfile.clear();BorionStrictDrive.profileTombstones={};BorionStrictDrive.active=false;}
    if(window.GoogleDriveProvider){
      GoogleDriveProvider.folderId=null;GoogleDriveProvider.folderName=null;GoogleDriveProvider.currentFileId=null;GoogleDriveProvider.currentFileMeta=null;GoogleDriveProvider.driveSnapshotLoaded=false;GoogleDriveProvider.dirty=false;
    }
    if(button)button.textContent='Escolha a pasta do Borion';
    if(detail)detail.textContent='Agora selecione '+(expectedFolder?'a pasta “'+expectedFolder+'”':'a pasta que contém o current.json')+(email?' da conta '+email:'')+'.';
    const interactive=!(window.GoogleDriveAuth&&GoogleDriveAuth.hasUsableToken&&GoogleDriveAuth.hasUsableToken());
    const result=await GoogleDriveProvider.connect(interactive,{suppressRender:true,forceFolderPicker:true,expectedFolderName:expectedFolder});
    if(window.BootProgress)await BootProgress.complete().catch(()=>{});
    if(result&&result.empty)renderGoogleDriveOnboarding();else{S.gate={mode:'list',error:''};renderGate();}
    return true;
  }catch(error){
    const text=String(error&&error.message||error||'Não foi possível escolher a pasta.');
    if(detail)detail.textContent=text;
    if(button){button.disabled=false;button.textContent='Limpar este navegador e escolher a pasta';}
    if(window.console&&console.error)console.error('[BORION][RESET_RELINK]',error);
    return false;
  }
}
window.resetAndRelinkGoogleDrive=resetAndRelinkGoogleDrive;

/* V7.10.5 — último recurso sem apagar o navegador.
   Só é usado quando o Borion detecta mais de uma base possível e, por segurança,
   não pode adivinhar qual é a correta. A pessoa escolhe a pasta explicitamente e
   a conexão continua na mesma sessão. */
async function manualPickGoogleDriveFolder(button=null){
  const detail=document.getElementById('borion-boot-detail')||document.getElementById('gdrive_retry_detail');
  try{
    if(button){button.disabled=true;button.textContent='Abrindo pastas...';}
    if(detail)detail.textContent='Escolha a pasta correta do Borion. Esta opção só aparece porque foram encontradas várias bases possíveis.';
    const interactive=!(window.GoogleDriveAuth&&GoogleDriveAuth.hasUsableToken&&GoogleDriveAuth.hasUsableToken());
    const result=await GoogleDriveProvider.connect(interactive,{suppressRender:true,forceFolderPicker:true});
    if(window.BootProgress)await BootProgress.complete().catch(()=>{});
    if(result&&result.empty)renderGoogleDriveOnboarding();else{S.gate={mode:'list',error:''};renderGate();}
    return true;
  }catch(error){
    if(detail)detail.textContent=String(error&&error.message||error||'Não foi possível escolher a pasta.');
    if(button){button.disabled=false;button.textContent='Escolher pasta manualmente';}
    if(window.console&&console.error)console.error('[BORION][MANUAL_FOLDER_RECOVERY]',error);
    return false;
  }
}
window.manualPickGoogleDriveFolder=manualPickGoogleDriveFolder;

/* V7.11.9 — quando a pasta ficou ambígua (mais de uma pasta do Borion nesta
   conta), a tela de login agora lista as candidatas encontradas (nome + data da
   última alteração) direto na tela — sem abrir o seletor geral de pastas do
   Drive. A pessoa clica na pasta certa e pronto. Só cai no seletor geral (função
   acima) se nenhuma candidata servir. */
async function pickCandidateGoogleDriveFolder(candidate,button=null){
  const detail=document.getElementById('borion-boot-detail')||document.getElementById('gdrive_retry_detail');
  const name=(candidate&&candidate.name)||'';
  try{
    if(button){button.disabled=true;button.classList.add('is-loading');}
    if(detail)detail.textContent='Conectando à pasta “'+name+'”...';
    const interactive=!(window.GoogleDriveAuth&&GoogleDriveAuth.hasUsableToken&&GoogleDriveAuth.hasUsableToken());
    const result=await GoogleDriveProvider.connect(interactive,{suppressRender:true,forcedFolderId:candidate.id,forcedFolderMeta:{name}});
    if(window.BootProgress)await BootProgress.complete().catch(()=>{});
    if(result&&result.empty)renderGoogleDriveOnboarding();else{S.gate={mode:'list',error:''};renderGate();}
    return true;
  }catch(error){
    if(detail)detail.textContent=String(error&&error.message||error||'Não foi possível conectar a essa pasta.');
    if(button){button.disabled=false;button.classList.remove('is-loading');}
    if(window.console&&console.error)console.error('[BORION][PICK_CANDIDATE_FOLDER]',error);
    return false;
  }
}
window.pickCandidateGoogleDriveFolder=pickCandidateGoogleDriveFolder;

/* V7.11.19 — pedido: trocar a caixa de confirmação "Limpar dados deste
   navegador" (título/texto técnico de exclusão, botão "Limpar e recarregar"
   em vermelho) por uma confirmação leve de atualização — "Atualizar" é o
   mesmo botão de limpar cache de sempre (resetDeviceState) por baixo, só sem
   a cara de "vou apagar seus dados". */
function confirmResetDeviceState(){
  openConfirmModal({
    title: 'Atualizar o Borion',
    text: 'Seus dados na nuvem continuam seguros.',
    confirmLabel: 'Atualizar',
    cancelLabel: 'Cancelar',
    variant: 'gold',
    onConfirm: resetDeviceState
  });
}

/* V7.12.3 — pedido explícito: sempre precisa existir um botão que force
   "trate isso como primeiro acesso, crie uma pasta nova do zero", disponível
   em qualquer tela de falha de login/pasta, sem depender de o app conseguir
   adivinhar sozinho que a pasta antiga sumiu. NUNCA apaga nada no Drive —
   só cria uma pasta "Borion Finance" nova, do lado de qualquer pasta antiga
   que ainda exista (marcada ou não). Pede confirmação porque é uma ação que
   pode confundir quem clicar sem querer achando que é só "tentar de novo". */
function confirmForceNewBorionFolder(button=null){
  openConfirmModal({
    title: 'Criar uma pasta nova do zero?',
    text: 'Use isso só se você apagou a pasta antiga do Borion no Google Drive de propósito e quer começar do zero. Nenhuma pasta ou arquivo antigo é apagado — o Borion só cria e passa a usar uma pasta "Borion Finance" nova.',
    confirmLabel: 'Criar pasta nova',
    cancelLabel: 'Cancelar',
    variant: 'danger',
    onConfirm: ()=>forceNewBorionFolder(button)
  });
}
window.confirmForceNewBorionFolder=confirmForceNewBorionFolder;

async function forceNewBorionFolder(button=null){
  const detail=document.getElementById('borion-boot-detail')||document.getElementById('gdrive_retry_detail');
  try{
    if(button){button.disabled=true;button.textContent='Criando pasta nova...';}
    if(detail)detail.textContent='Criando uma pasta "Borion Finance" nova no Google Drive...';
    const interactive=!(window.GoogleDriveAuth&&GoogleDriveAuth.hasUsableToken&&GoogleDriveAuth.hasUsableToken());
    const result=await GoogleDriveProvider.connect(interactive,{suppressRender:true,forceCreateNewFolder:true});
    if(window.BootProgress)await BootProgress.complete().catch(()=>{});
    if(result&&result.empty)renderGoogleDriveOnboarding();else{S.gate={mode:'list',error:''};renderGate();}
    if(typeof toast==='function')toast('Pasta "Borion Finance" nova criada e conectada.');
    return true;
  }catch(error){
    const text=String(error&&error.message||error||'Não foi possível criar a pasta nova.');
    if(window.CloudAuth&&typeof CloudAuth.showFailure==='function'){CloudAuth.showFailure(text,{});}
    else if(detail)detail.textContent=text;
    if(button){button.disabled=false;button.textContent='Criar uma pasta nova do zero';}
    if(window.console&&console.error)console.error('[BORION][FORCE_NEW_FOLDER]',error);
    return false;
  }
}
window.forceNewBorionFolder=forceNewBorionFolder;

/* ---------- V5.34.1: banner de instalação por plataforma (Android/desktop/iPhone) ---------- */
const PWA_INSTALL_DISMISS_KEY = 'borion_install_banner_dismissed_v1';
function isStandalonePWA(){
  return (window.matchMedia && window.matchMedia('(display-mode: standalone)').matches) || window.navigator.standalone === true;
}
function isIOSDevice(){ return /iphone|ipad|ipod/i.test(navigator.userAgent) && !window.MSStream; }
function isAndroidDevice(){ return /android/i.test(navigator.userAgent); }
function installBannerDismissed(){ return localStorage.getItem(PWA_INSTALL_DISMISS_KEY)==='1'; }
function dismissInstallBanner(){ localStorage.setItem(PWA_INSTALL_DISMISS_KEY,'1'); }

let deferredInstallPrompt = null;

function showAndroidInstallBanner(){
  if(isStandalonePWA() || installBannerDismissed()) return;
  if (document.getElementById('install-banner')) return;
  const label = isAndroidDevice() ? 'no seu celular Android' : 'neste computador';
  const b = document.createElement('div');
  b.id = 'install-banner';
  b.innerHTML = `Instalar o Borion Finance ${label}? <button class="ib-yes">Instalar</button> <button class="ib-no">&times;</button>`;
  document.body.appendChild(b);
  b.querySelector('.ib-yes').onclick = async () => {
    b.remove();
    if (deferredInstallPrompt) { deferredInstallPrompt.prompt(); await deferredInstallPrompt.userChoice; deferredInstallPrompt = null; }
  };
  b.querySelector('.ib-no').onclick = () => { b.remove(); dismissInstallBanner(); };
}
function showIOSInstallBanner(){
  if(isStandalonePWA() || installBannerDismissed()) return;
  if (document.getElementById('install-banner')) return;
  const b = document.createElement('div');
  b.id = 'install-banner';
  b.className = 'install-banner-ios';
  b.innerHTML = 'Adicione o Borion à Tela de Início: toque em <b>Compartilhar</b> <span class="ios-share-ic">⬆</span> e depois em <b>“Adicionar à Tela de Início”</b>. <button class="ib-no">&times;</button>';
  document.body.appendChild(b);
  b.querySelector('.ib-no').onclick = () => { b.remove(); dismissInstallBanner(); };
}

window.addEventListener('beforeinstallprompt', (e) => {
  e.preventDefault();
  deferredInstallPrompt = e;
  showAndroidInstallBanner();
});
window.addEventListener('appinstalled', () => {
  deferredInstallPrompt = null;
  const b = document.getElementById('install-banner'); if (b) b.remove();
  dismissInstallBanner();
});
(function initIOSInstallBanner(){
  // iOS Safari nunca dispara beforeinstallprompt; a instrução manual aparece sozinha.
  if(isIOSDevice()) setTimeout(showIOSInstallBanner, 1800);
})();

/* ---------- V5.34.8: importação JSON ciente de nuvem/perfil ativo ---------- */
/* V6.6.0 — os fluxos de importação abaixo (novo perfil, substituir tudo, mesclar
   tudo) escrevem direto em setProfiles()/setProfileData(), sem passar por
   saveCurrentData() — que é onde normalmente o Google Drive é avisado pra sincronizar.
   Sem isso, um perfil importado só chegaria ao Drive na próxima vez que algo mais
   disparasse um save. Chamado no fim de cada fluxo de importação/mesclagem local. */
async function notifyGoogleDriveAfterImport(options={}){
  if(!(window.GoogleDriveProvider&&GoogleDriveProvider.isConnected())) return null;
  GoogleDriveProvider.queueSave();
  if(!options.authoritative) return null;
  // A redução de registros é esperada quando a pessoa escolheu um backup antigo.
  // Por isso esta sincronização específica confirma conscientemente a queda e usa
  // o marco autoritativo gravado no perfil, sem abrir brecha para saves comuns.
  return await GoogleDriveProvider.syncNow({
    source:'manual_json_authoritative_import',
    acknowledgeSuspicious:true
  });
}
function prepareManualJsonReplacement(rawData,targetProfileId,sourceProfileId,currentData){
  const migrated=migrateData(rawData||emptyData(),{profileId:targetProfileId||sourceProfileId||null});
  // V6.44.3 — mesma proteção de js/23-profile-import-review.js: preserva o estado
  // das integrações (config + registros já reconhecidos como importados) do
  // dispositivo atual, para que a sincronização automática (a cada 15s) não
  // recrie sozinha lançamentos que o JSON corretivo removeu de propósito.
  if(currentData && currentData.interconnections) migrated.interconnections=borionClone(currentData.interconnections);
  if(!window.BorionSyncCore||typeof BorionSyncCore.markAuthoritativeImport!=='function') return migrated;
  let remoteData=null;
  try{
    const snapshot=window.GoogleDriveProvider&&GoogleDriveProvider._lastConsolidatedPayload;
    remoteData=snapshot&&snapshot.dataByProfile&&snapshot.dataByProfile[String(targetProfileId)]||null;
  }catch(_e){}
  return BorionSyncCore.markAuthoritativeImport(migrated,{
    profileId:targetProfileId||null,
    sourceProfileId:sourceProfileId||null,
    previousData:[currentData,remoteData].filter(Boolean),
    source:'manual_json_replace'
  });
}

function handleImport(obj){
  const isCloud = !!(window.CloudStorage && CloudStorage.user);
  if(isCloud){
    if(!S.currentProfile){ alert('Entre em um perfil antes de importar.'); return; }
    if((obj.type==='borion-account-backup' || obj.type==='multicap-full-backup') && obj.profiles && obj.dataByProfile){
      openAccountImportReview(obj,{cloud:true});
      return;
    }
    let incomingData = null;
    let incomingProfile = obj.profile || {};
    if(obj.type==='borion-profile-backup' || obj.type==='multicap-profile-backup'){
      incomingData = obj.data || emptyData();
    } else if(obj.type==='multicap-full-backup' || obj.type==='borion-account-backup'){
      const keys = Object.keys(obj.dataByProfile||{});
      if(keys.length){
        const firstId = keys[0];
        incomingData = obj.dataByProfile[firstId] || emptyData();
        incomingProfile = (obj.profiles||[]).find(p=>p.id===firstId) || incomingProfile || {};
      }
    }
    if(!incomingData){ alert('Formato de backup não reconhecido.'); return; }
    incomingData = migrateData(incomingData, {profileId:(incomingProfile&&incomingProfile.id)||(S.currentProfile&&S.currentProfile.id)||null});
    const activeName = S.currentProfile.name;
    const importedName = (incomingProfile && incomingProfile.name) ? incomingProfile.name : 'Perfil importado';
    const importAsNew = async ()=>{
      try{
        const options={
          avatarColor: incomingProfile.avatarColor || incomingProfile.avatar_color || avatarColor(importedName),
          avatarImage: incomingProfile.avatarImage || incomingProfile.avatar_image || ''
        };
        await CloudStorage.createProfile(importedName, true, incomingData, options);
        closeModal();
        renderApp();
        toast('Perfil JSON importado como novo perfil e confirmado no Supabase.');
      }catch(e){ alert(e.message||String(e)); }
    };
    const replaceActive = async ()=>{
      try{
        if(window.BackupFS) await BackupFS.createCloudBackup('before_import_replace','backup automático antes de substituir perfil por JSON',{silent:true});
        S.data=prepareManualJsonReplacement(incomingData,S.currentProfile&&S.currentProfile.id,incomingProfile&&incomingProfile.id,S.data);
        setProfileData(S.currentProfile.id,S.data);
        saveCurrentData();
        const ok=await CloudStorage.syncNow();
        if(!ok) throw new Error(CloudStorage.pendingReason||'Supabase não confirmou a importação agora.');
        closeModal(); renderView(); toast('Perfil atual substituído pelo JSON e sincronizado.');
      }catch(e){ alert(e.message||String(e)); }
    };
    const mergeActive = async ()=>{
      try{
        if(window.BackupFS) await BackupFS.createCloudBackup('before_import_merge','backup automático antes de mesclar JSON no perfil',{silent:true});
        S.data=cloudMergeData(S.data,incomingData,S.currentProfile&&S.currentProfile.id);
        setProfileData(S.currentProfile.id,S.data);
        saveCurrentData();
        const ok=await CloudStorage.syncNow();
        if(!ok) throw new Error(CloudStorage.pendingReason||'Supabase não confirmou a importação agora.');
        closeModal(); renderView(); toast('JSON mesclado ao perfil atual e sincronizado.');
      }catch(e){ alert(e.message||String(e)); }
    };
    openChoiceModal({
      title:'Importar arquivo JSON',
      sub:'Arquivo: '+importedName+'. Perfil ativo: '+activeName+'. Escolha se cria um perfil novo ou usa o perfil atual.',
      choices:[
        {label:'Importar como novo perfil', desc:'Cria um perfil separado na sua conta e carrega os dados do JSON nele.', onClick:importAsNew},
        {label:'Substituir perfil atual', desc:'Substituição absoluta: o JSON vira a versão oficial e tudo o que não existir nele é removido.', variant:'danger', onClick:replaceActive},
        {label:'Mesclar com perfil atual', desc:'Mantém os dados atuais e adiciona o que veio do backup quando possível.', onClick:mergeActive},
        {label:'Cancelar', onClick:closeModal}
      ]
    });
    return;
  }
  if(obj.type==='multicap-profile-backup' || obj.type==='borion-profile-backup'){
    const incoming = obj.profile || {id:uid(),name:'Perfil importado'};
    const incomingData = migrateData(obj.data || emptyData(), {profileId:incoming.id});
    const existingIdx = S.profiles.findIndex(p=>p.id===incoming.id);
    const doImportAsNew = async ()=>{
      const newId=uid();
      const authoritativeData=prepareManualJsonReplacement(incomingData,newId,incoming.id,null);
      S.profiles.push({...incoming,id:newId,name:(incoming.name||'Perfil')+' (importado)'});
      setProfiles(S.profiles); setProfileData(newId,authoritativeData);
      const driveResult=await notifyGoogleDriveAfterImport({authoritative:true});
      closeModal(); toast(driveResult===false?'Perfil importado neste dispositivo; sincronização com o Drive pendente.':'Perfil importado e definido como versão oficial.'); if(S.currentProfile) renderView(); else renderGate();
    };
    if(existingIdx>-1){
      openChoiceModal({title:'Este perfil já existe', sub:'Já existe um perfil "'+S.profiles[existingIdx].name+'" neste app.', choices:[
        {label:'Substituir dados deste perfil', variant:'danger', onClick:async()=>{
          const targetId=incoming.id;
          const currentData=(S.currentProfile&&S.currentProfile.id===targetId&&S.data)?S.data:getProfileData(targetId);
          const authoritativeData=prepareManualJsonReplacement(incomingData,targetId,incoming.id,currentData);
          S.profiles[existingIdx]={...S.profiles[existingIdx],...incoming}; setProfiles(S.profiles); setProfileData(targetId,authoritativeData);
          if(S.currentProfile&&S.currentProfile.id===targetId) S.data=authoritativeData;
          const driveResult=await notifyGoogleDriveAfterImport({authoritative:true});
          closeModal(); renderView(); toast(driveResult===false?'Perfil substituído neste dispositivo; sincronização com o Drive pendente.':'Perfil substituído. O JSON importado é a versão oficial.');
        }},
        {label:'Importar como novo perfil', onClick:doImportAsNew},
        {label:'Cancelar', onClick:closeModal}
      ]});
    }else doImportAsNew();
  } else if(obj.type==='multicap-full-backup' || obj.type==='borion-account-backup'){
    openAccountImportReview(obj,{cloud:false});
  } else alert('Formato de backup não reconhecido.');
}
