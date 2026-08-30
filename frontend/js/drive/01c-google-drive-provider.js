/* Borion Finance — Google Drive Provider (V6.46.35 — Transação exclusiva ao salvar data de corte da integração)

   Arquitetura 6.40.2: current.json é apenas o snapshot consolidado. Toda alteração
   é protegida primeiro como operação imutável, identificada por operationId, e só
   depois consolidada e confirmada por checksum. O carregamento recupera operações
   pendentes antes de apresentar a conta; horários servem apenas para ordenação.

   Modelo "central": cada pessoa entra com a PRÓPRIA conta Google (login e token
   individuais, nada de segredo compartilhado). O Borion localiza automaticamente uma
   base já existente e, se for realmente o primeiro acesso daquela conta, cria a pasta
   "Borion Finance" no Drive e prepara o current.json sem pedir seleção manual.

   Isso É ADITIVO: ninguém que usa modo local ou conta Supabase é afetado. Só entra em
   ação quando a pessoa escolhe "Entrar com Google (Drive)" ou quando STORAGE_MODE já
   salvo for 'google_drive'.

   Arquivo principal por pasta: current.json — o mesmo formato de "backup completo da
   conta" que o app já usa (type: borion-account-backup, profiles[], dataByProfile{}).
   Isso significa que o current.json de qualquer pessoa já é abrível/legível pelo botão
   normal de "Importar backup" do app, mesmo fora do fluxo Google.

   Autenticação: Google Identity Services (token client, OAuth 2.0 implícito) com
   drive.file + openid/email/profile. O app trabalha somente com arquivos/pastas que ele
   próprio criou ou que foram explicitamente abertos para ele; não solicita acesso amplo
   a todos os arquivos do Drive.
*/

const GOOGLE_CLIENT_ID = '946105310952-gp143h81mm3704lrq3877hsie49njgak.apps.googleusercontent.com';
const GOOGLE_API_KEY = 'AIzaSyDhIJJ7XgvJC1i6NzylSZI2vs3RuvuRjn4';
const GOOGLE_PROJECT_NUMBER = '946105310952';
const GOOGLE_DRIVE_SCOPES = 'openid https://www.googleapis.com/auth/userinfo.email https://www.googleapis.com/auth/userinfo.profile https://www.googleapis.com/auth/drive.file';
/* V6.8.0 — teto de tamanho da pasta "backups" no Drive, combinado com você: 10GB.
   Com arquivos de ~1MB cada, dá muito espaço de sobra; o histórico completo continua
   no disco local de qualquer forma, então apagar os mais antigos do Drive é seguro. */
const GOOGLE_DRIVE_BACKUP_MAX_BYTES = 10 * 1024 * 1024 * 1024;
/* V6.20.0 — pedido: trocar os 3 slots girando a cada ~4-5min (90s × 3) por uma janela
   bem mais fina — 1 save por minuto, girando entre 20 slots (autosave-1.json ...
   autosave-20.json). Dá ~20 minutos de histórico curto granular, minuto a minuto. */
const GOOGLE_DRIVE_AUTOSAVE_INTERVAL_MS = 60 * 1000;
const GOOGLE_DRIVE_AUTOSAVE_IDLE_KICK_MS = 3 * 1000;
const GOOGLE_DRIVE_AUTOSAVE_RETRY_MS = 15 * 1000;
const GOOGLE_DRIVE_AUTOSAVE_SLOTS = 20;
/* V6.38.0 — pedido: quando um lançamento é feito num dispositivo (ex.: computador),
   os outros dispositivos já abertos (ex.: celular) devem enxergar a mudança sozinhos,
   sem precisar sair do app e entrar de novo. A cada GOOGLE_DRIVE_LIVE_POLL_MS, se este
   dispositivo NÃO tem nenhuma alteração local pendente, ele confere só os METADADOS do
   current.json (mesma chamada barata já usada pela checagem de conflito do syncNow —
   nenhum conteúdo é baixado à toa). Se o `modifiedTime` mudou, é porque outro
   dispositivo salvou — aí sim busca o conteúdo novo e atualiza a tela sozinho. Ver
   checkForRemoteUpdate() mais abaixo. */
/* V7.10.19 — polling adaptativo mais econômico. O app continua percebendo mudanças
   de outro dispositivo rapidamente enquanto está em uso, mas deixa de consultar o
   Drive centenas/milhares de vezes quando a aba fica parada ou em segundo plano.
   Ao voltar para o app, visibilitychange dispara boostLivePolling() e a conferência
   acontece imediatamente. */
const GOOGLE_DRIVE_LIVE_POLL_ACTIVE_MS = 3000;
const GOOGLE_DRIVE_LIVE_POLL_NORMAL_MS = 12000;
const GOOGLE_DRIVE_LIVE_POLL_IDLE_MS = 60000;
const GOOGLE_DRIVE_LIVE_POLL_HIDDEN_MS = 5 * 60 * 1000;
const GOOGLE_DRIVE_LIVE_ACTIVE_WINDOW_MS = 30 * 1000;
/* V6.46.1 — debounce adaptativo do envio (queueSave). Uma alteração ISOLADA
   (abriu o app, editou 1 lançamento, parou) não deveria pagar o mesmo preço de
   espera que uma rajada de várias alterações seguidas. Por padrão usa uma
   janela curta; só volta pra janela longa (a que agrupa rajadas em poucas
   gravações) quando detecta que a alteração atual chegou pouco tempo depois
   da anterior — sinal de que a pessoa está numa sequência rápida de edições. */
const GOOGLE_DRIVE_QUEUE_DEBOUNCE_SOLO_MS = 120;
const GOOGLE_DRIVE_QUEUE_DEBOUNCE_BURST_MS = 400;
const GOOGLE_DRIVE_QUEUE_BURST_GAP_MS = 700;
/* V6.20.0 — novo: além do autosave automático acima, cada Ctrl+S (forceSyncNow)
   agora também grava num rodízio PRÓPRIO de até 40 slots (forcesave-1.json ...
   forcesave-40.json), separado do autosave normal — histórico só dos momentos em que
   você mesmo decidiu "salvar agora", que tende a ser justamente antes/depois dos
   pontos que você quer poder voltar. Ver forceSyncNow(). */
const GOOGLE_DRIVE_FORCESAVE_SLOTS = 40;

const LS_GDRIVE_FOLDER_PREFIX = 'borion_gdrive_folder_'; // + googleSub -> folderId
const LS_GDRIVE_USER = 'borion_gdrive_user'; // cache do último usuário Google {sub,email,name,picture}

function gdriveReadFolderId(sub){ return localStorage.getItem(LS_GDRIVE_FOLDER_PREFIX + sub) || null; }
function gdriveWriteFolderId(sub, id){ localStorage.setItem(LS_GDRIVE_FOLDER_PREFIX + sub, id); }
function gdriveForgetFolderId(sub){ localStorage.removeItem(LS_GDRIVE_FOLDER_PREFIX + sub); }

/* =====================================================================
   V7.8.1 — VÍNCULO AUTOMÁTICO DA PASTA (fim do "escolher pasta" manual)

   Antes: toda primeira conexão (e todo dispositivo novo, porque o vínculo só
   vivia no localStorage daquele navegador) abria o Picker do Google e obrigava
   a pessoa a achar a pasta certa no meio do Drive dela. Isso já causou erro de
   pasta trocada e o loop de "sessão expirada".

   Agora o app resolve a pasta sozinho, nesta ordem:
     1) vínculo salvo neste navegador (rápido, igual antes);
     2) pasta marcada com appProperties borionApp=borion-finance (marca nossa,
        gravada na primeira vez que a pasta é resolvida — funciona em QUALQUER
        dispositivo, porque a marca vive no Drive da conta, não no navegador);
     3) descoberta: procura os current.json que ESTE app já criou/abriu e usa a
        pasta-mãe deles (é a migração automática de quem já usa o Borion);
     4) nada encontrado -> cria "Borion Finance" no Drive da pessoa e segue.

   O escopo continua sendo só drive.file: a busca enxerga exclusivamente os
   arquivos do próprio Borion, nunca o resto do Drive de ninguém.
   O Picker continua existindo, mas só como escolha manual (relinkFolder).
   ===================================================================== */
const BORION_FOLDER_TAG_KEY = 'borionApp';
const BORION_FOLDER_TAG_VALUE = 'borion-finance';
const BORION_DEFAULT_FOLDER_NAME = 'Borion Finance';

/* Grava a marca na pasta. Falhar aqui não é erro fatal: só significa que na
   próxima vez a resolução vai passar de novo pelo passo 3 (descoberta). */
async function gdriveStampFolderTag(folderId){
  try{
    const res = await GoogleDriveFS.request('https://www.googleapis.com/drive/v3/files/'+folderId+'?fields=id,name,appProperties',{
      method:'PATCH', headers:{'Content-Type':'application/json'},
      body: JSON.stringify({ appProperties: { [BORION_FOLDER_TAG_KEY]: BORION_FOLDER_TAG_VALUE } })
    });
    return !!(res && res.ok);
  }catch(e){ console.warn('[GoogleDriveProvider] não consegui marcar a pasta (não crítico):', e); return false; }
}

async function gdriveFindTaggedFolders(){
  const q = "mimeType='application/vnd.google-apps.folder' and trashed=false and appProperties has { key='"+BORION_FOLDER_TAG_KEY+"' and value='"+BORION_FOLDER_TAG_VALUE+"' }";
  try{
    return await GoogleDriveFS.listQuery(q,{fields:'nextPageToken,files(id,name,modifiedTime,createdTime,mimeType,trashed)',maxPages:5,orderBy:'modifiedTime desc'});
  }catch(e){
    console.warn('[GoogleDriveProvider] busca por pasta marcada falhou:', e);
    throw e;
  }
}

/* Passo 3: quem já usa o Borion tem current.json criado por este app. Como o
   escopo drive.file mantém o acesso a esses arquivos em qualquer dispositivo da
   mesma conta Google, dá pra voltar da base pra pasta sem perguntar nada. */
async function gdriveDiscoverFoldersByCurrentJson(){
  const out = new Map();
  const queries = [
    "name='current.json' and trashed=false",
    "name='current.previous.json' and trashed=false"
  ];
  for(const q of queries){
    let files=[];
    try{ files = await GoogleDriveFS.listQuery(q,{fields:'nextPageToken,files(id,name,modifiedTime,createdTime,parents,size)',maxPages:5,orderBy:'modifiedTime desc'}); }
    catch(e){
      console.warn('[GoogleDriveProvider] descoberta por '+q+' falhou:', e);
      throw e;
    }
    for(const f of files){
      const parent = Array.isArray(f.parents) && f.parents[0];
      if(!parent) continue;
      const prev = out.get(parent);
      const when = String(f.modifiedTime||f.createdTime||'');
      if(!prev || when > prev.lastActivity) out.set(parent, { id: parent, lastActivity: when, size: Number(f.size||0) });
    }
    if(out.size) break; // current.json já basta; só cai pro previous se não achou nada
  }
  const candidates = [];
  for(const item of out.values()){
    let meta = null;
    try{ meta = await GoogleDriveFS.getFileMeta(item.id); }
    catch(e){
      console.warn('[GoogleDriveProvider] não foi possível validar a pasta-mãe da base encontrada:',e);
      throw e;
    }
    if(!meta || !meta.id || meta.trashed || meta.mimeType !== 'application/vnd.google-apps.folder') continue;
    candidates.push({ id: meta.id, name: meta.name || BORION_DEFAULT_FOLDER_NAME, meta, lastActivity: item.lastActivity, size: item.size });
  }
  candidates.sort((a,b)=> String(b.lastActivity||'').localeCompare(String(a.lastActivity||'')) || (b.size-a.size));
  return candidates;
}

/* V7.10.5 — pasta do Drive 100% automática no fluxo normal.
   A pessoa NÃO precisa criar nem escolher uma pasta no primeiro login.
   A regra é deliberadamente segura:
     - vínculo local válido -> usa;
     - uma pasta Borion marcada -> usa;
     - uma base antiga única encontrada -> usa e marca;
     - nenhuma base encontrada com buscas confirmadas -> cria "Borion Finance"
       na raiz do Drive e marca;
     - erro, demora ou múltiplas bases -> NÃO cria uma pasta paralela e NÃO abre
       o Picker automaticamente; a abertura para e oferece recuperação.
   O Picker fica reservado somente para "Trocar pasta" / recuperação manual. */
const BORION_FOLDER_AUTO_BUDGET_MS = 7000;

function gdriveWithBudget(promise, ms, fallback){
  return Promise.race([
    Promise.resolve(promise).catch(e=>{ console.warn('[GoogleDriveProvider] etapa da resolução automática falhou:', e); return fallback; }),
    new Promise(resolve=>setTimeout(()=>resolve(fallback), ms))
  ]);
}

async function gdriveCreateDefaultFolder(){
  if(window.BootProgress)BootProgress.setDetail('Criando sua pasta do Borion no Google Drive');
  const created=await GoogleDriveFS.createFolder('root',BORION_DEFAULT_FOLDER_NAME);
  if(!created||!created.id)throw Object.assign(new Error('O Google Drive não confirmou a criação da pasta do Borion.'),{code:'DRIVE_FOLDER_CREATE_FAILED'});
  await gdriveStampFolderTag(created.id);
  return {
    id:created.id,
    name:created.name||BORION_DEFAULT_FOLDER_NAME,
    meta:Object.assign({mimeType:'application/vnd.google-apps.folder'},created),
    source:'created'
  };
}

/* Resolve a pasta sem intervenção manual.
   Retorna sempre uma pasta inequívoca. Em caso de dúvida, lança erro em vez de
   mandar a pessoa para um seletor de pastas no meio do login. */
const BORION_EMPTY_CURRENT_JSON_MAX_BYTES = 80;
/* Olha só o TAMANHO do current.json de cada pasta candidata (nunca o conteúdo —
   não precisa descriptografar nada aqui), pra separar a pasta "de verdade" de uma
   pasta vazia/abandonada/duplicada por engano. Retorna a única candidata com
   dados reais, ou null se continuar ambíguo (nenhuma ou mais de uma com dados). */
function gdrivePickFolderWithRealData(candidates){
  const withRealData = candidates.filter(c=>c.hasCurrent!==false && Number(c.size||0) > BORION_EMPTY_CURRENT_JSON_MAX_BYTES);
  return withRealData.length===1 ? withRealData[0] : null;
}
async function gdriveInspectFolderCurrentFile(folderId){
  try{
    const files = await GoogleDriveFS.listQuery("'"+folderId+"' in parents and name='current.json' and trashed=false",{fields:'files(id,name,modifiedTime,size)',maxPages:1});
    const file = files && files[0];
    if(!file || !file.id) return { hasCurrent:false, size:0 };
    return { hasCurrent:true, size:Number(file.size||0), modifiedTime:String(file.modifiedTime||'') };
  }catch(e){
    console.warn('[GoogleDriveProvider] não foi possível inspecionar o current.json da pasta '+folderId+':', e);
    return { hasCurrent:false, size:0, inspectFailed:true };
  }
}
async function gdriveResolveFolderAuto(){
  const started = Date.now();
  const left = ()=> Math.max(1200, BORION_FOLDER_AUTO_BUDGET_MS - (Date.now()-started));
  if(window.BootProgress) BootProgress.setDetail('Localizando sua pasta do Borion no Drive');

  const tagged = await gdriveWithBudget(gdriveFindTaggedFolders(), left(), null);
  if(!Array.isArray(tagged)){
    throw Object.assign(new Error('O Google Drive demorou para confirmar a pasta do Borion. Tente novamente.'),{code:'DRIVE_FOLDER_LOOKUP_TIMEOUT'});
  }
  if(tagged.length === 1){
    return { id: tagged[0].id, name: tagged[0].name || BORION_DEFAULT_FOLDER_NAME, meta: tagged[0], source:'tagged' };
  }
  if(tagged.length > 1){
    // V7.11.6 — antes de desistir, tenta reconhecer sozinho qual das pastas marcadas
    // tem dados reais (current.json com conteúdo) e qual é uma pasta vazia/duplicada.
    if(window.BootProgress) BootProgress.setDetail('Mais de uma pasta encontrada — verificando qual tem seus dados');
    const inspected = await gdriveWithBudget(
      Promise.all(tagged.map(async t=>Object.assign({},t,await gdriveInspectFolderCurrentFile(t.id)))),
      left(), null
    );
    const picked = Array.isArray(inspected) ? gdrivePickFolderWithRealData(inspected) : null;
    if(picked){
      if(window.console&&console.warn)console.warn('[GoogleDriveProvider] múltiplas pastas marcadas encontradas; escolhida automaticamente por ser a única com dados reais:', picked.id);
      return { id: picked.id, name: picked.name || BORION_DEFAULT_FOLDER_NAME, meta: picked, source:'tagged-auto-disambiguated' };
    }
    throw Object.assign(new Error('Foram encontradas mais de uma pasta do Borion nesta conta, e mais de uma (ou nenhuma) delas parece ter dados reais. Escolha abaixo qual é a certa.'),{code:'DRIVE_FOLDER_AMBIGUOUS',candidates:(Array.isArray(inspected)?inspected:tagged).map(c=>({id:c.id,name:c.name||BORION_DEFAULT_FOLDER_NAME,modifiedTime:c.modifiedTime||null,size:Number(c.size||0)}))});
  }

  const found = await gdriveWithBudget(gdriveDiscoverFoldersByCurrentJson(), left(), null);
  if(!Array.isArray(found)){
    throw Object.assign(new Error('O Google Drive demorou para localizar sua base. Tente novamente.'),{code:'DRIVE_FOLDER_LOOKUP_TIMEOUT'});
  }
  if(found.length === 1){
    await gdriveStampFolderTag(found[0].id).catch(()=>{});
    return { id: found[0].id, name: found[0].name, meta: found[0].meta, source:'discovered' };
  }
  if(found.length > 1){
    // Aqui a descoberta já trouxe o tamanho do current.json de cada candidata — não
    // precisa de uma nova consulta, só decidir com o que já foi buscado.
    const picked = gdrivePickFolderWithRealData(found.map(f=>Object.assign({hasCurrent:true},f)));
    if(picked){
      await gdriveStampFolderTag(picked.id).catch(()=>{});
      if(window.console&&console.warn)console.warn('[GoogleDriveProvider] múltiplas bases antigas encontradas; escolhida automaticamente por ser a única com dados reais:', picked.id);
      return { id: picked.id, name: picked.name, meta: picked.meta, source:'discovered-auto-disambiguated' };
    }
    throw Object.assign(new Error('Foram encontradas várias bases antigas do Borion nesta conta, e mais de uma (ou nenhuma) delas parece ter dados reais. Escolha abaixo qual é a certa.'),{code:'DRIVE_FOLDER_AMBIGUOUS',candidates:found.map(f=>({id:f.id,name:f.name||BORION_DEFAULT_FOLDER_NAME,modifiedTime:(f.meta&&f.meta.modifiedTime)||f.modifiedTime||null,size:Number(f.size||0)}))});
  }

  // Primeira conta realmente vazia: o Borion cria a própria pasta e segue.
  return await gdriveCreateDefaultFolder();
}

const LS_GDRIVE_CURRENT_FILE_PREFIX='borion_gdrive_current_file_';
function gdriveCurrentFileKey(folderId){return LS_GDRIVE_CURRENT_FILE_PREFIX+folderId;}
function gdriveReadCurrentFileCache(folderId){
  try{const obj=JSON.parse(localStorage.getItem(gdriveCurrentFileKey(folderId))||'null');return obj&&obj.fileId?obj:null;}catch(e){return null;}
}
function gdriveWriteCurrentFileCache(folderId,meta){
  if(!folderId||!meta||!meta.id)return;
  /* V7.10.19 — preserva também size/parents/mimeType. Assim a abertura rápida consegue
     baixar um current.json alterado sem gastar outra chamada só para descobrir o tamanho. */
  try{localStorage.setItem(gdriveCurrentFileKey(folderId),JSON.stringify({
    fileId:meta.id,name:meta.name||'current.json',modifiedTime:meta.modifiedTime||null,createdTime:meta.createdTime||null,
    size:Number(meta.size)||0,parents:Array.isArray(meta.parents)?meta.parents.slice(0,2):undefined,mimeType:meta.mimeType||'application/json',
    confirmedAt:new Date().toISOString()
  }));}catch(e){}
}
function gdriveForgetCurrentFileCache(folderId){try{localStorage.removeItem(gdriveCurrentFileKey(folderId));}catch(e){}}

/* V7.10.19 — GOOGLE DRIVE É A ÚNICA FONTE DE DADOS.
   A antiga cópia cifrada de current.json em IndexedDB foi removida. O cache local
   continua permitido SOMENTE para arquivos estáticos do aplicativo (JS/CSS/imagens),
   nunca para perfis, lançamentos, reservas, patrimônio ou qualquer payload financeiro. */
const BorionFastCurrentCache7100={
  async read(){return null;},
  async write(){return false;},
  async remove(){return true;}
};
window.BorionFastCurrentCache7100=BorionFastCurrentCache7100;
try{if(window.indexedDB)indexedDB.deleteDatabase('borion_fast_current_cache_v7100');}catch(_e){}

/* V6.11.0 — persiste o ID da subpasta "backups", keyed pela pasta principal (não pela
   conta) — assim, qualquer sessão que conecte na mesma pasta principal reaproveita a
   mesma subpasta de backups sem precisar buscar por nome de novo (ver ensureBackupsFolder). */
const LS_GDRIVE_BACKUPS_FOLDER_PREFIX = 'borion_gdrive_backups_folder_';
function gdriveWriteBackupsFolderId(mainFolderId, id){ localStorage.setItem(LS_GDRIVE_BACKUPS_FOLDER_PREFIX + mainFolderId, id); }

/* V6.12.0 — mesma ideia, agora pro arquivo de cada slot de autosave (evita duplicar
   autosave-1.json/2.json/3.json quando duas abas ou sessões calculam o mesmo slot perto
   uma da outra). Keyed por pasta de backups + número do slot. */
/* V6.20.0 — generalizado pra servir os dois rodízios (autosave e forcesave), cada um
   com seu próprio "namespace" de slots — sem isso, "slot 5" do autosave e "slot 5" do
   forcesave colidiriam na mesma chave e um pisaria no ID de arquivo do outro. */
const LS_GDRIVE_AUTOSAVE_FILE_PREFIX = 'borion_gdrive_autosave_file_';
function gdriveReadAutosaveFileId(folderId, kind, slot){ return localStorage.getItem(LS_GDRIVE_AUTOSAVE_FILE_PREFIX + kind + '_' + folderId + '_' + slot) || null; }
function gdriveWriteAutosaveFileId(folderId, kind, slot, id){ localStorage.setItem(LS_GDRIVE_AUTOSAVE_FILE_PREFIX + kind + '_' + folderId + '_' + slot, id); }

/* V6.20.0 — bug real corrigido: o índice de rotação (qual slot é "o próximo") vivia
   só em memória (this.autosaveSlotIndex = 0 sempre no boot). Como o Google Drive não
   é consultado pra descobrir "qual slot foi escrito por último", cada F5/fechar-e-abrir
   aba fazia a rotação recomeçar do slot 1 — o que podia sobrescrever um slot recente
   fora de ordem e deixar, por um tempo, um slot MAIS ANTIGO com "cara" de mais recente
   dentro da pasta (ex: reabrir o app 2x seguidas dava a impressão de "voltar" pra uma
   versão de alguns minutos atrás, até a rotação se realinhar sozinha depois de mais
   alguns ciclos). Agora o índice fica salvo por pasta, sobrevive a reload/fechar aba,
   e cada slot novo é sempre realmente o próximo depois do último gravado nesta pasta,
   nunca o slot 1 de novo por acaso. Mesma lógica serve autosave e forcesave (Ctrl+S),
   com chaves separadas (kind='autosave' | 'forcesave'). */
const LS_GDRIVE_SLOT_INDEX_PREFIX = 'borion_gdrive_slot_index_';
function gdriveReadSlotIndex(folderId, kind){
  const raw = localStorage.getItem(LS_GDRIVE_SLOT_INDEX_PREFIX + kind + '_' + folderId);
  const n = raw != null ? parseInt(raw, 10) : 0;
  return Number.isFinite(n) && n >= 0 ? n : 0;
}
function gdriveWriteSlotIndex(folderId, kind, index){
  try{ localStorage.setItem(LS_GDRIVE_SLOT_INDEX_PREFIX + kind + '_' + folderId, String(index)); }catch(e){}
}

/* V6.16.0 — marcador "existe alteração local ainda não confirmada no Drive",
   persistido (sobrevive a reload/fechar aba) — ver queueSave()/syncNow()/loadFromDrive(). */
const LS_GDRIVE_PENDING_PREFIX = 'borion_gdrive_pending_';
function gdrivePendingKey(folderId){ return LS_GDRIVE_PENDING_PREFIX + folderId; }
/* V7.10.19 — marcador de pendência existe apenas na RAM desta sessão.
   A recuperação entre sessões acontece pelo journal já protegido no Google Drive,
   nunca por estado financeiro local. */
const BORION_SESSION_PENDING_FOLDERS=new Set();
function gdriveMarkPending(folderId){if(folderId)BORION_SESSION_PENDING_FOLDERS.add(String(folderId));}
function gdriveHasPending(folderId){return !!(folderId&&BORION_SESSION_PENDING_FOLDERS.has(String(folderId)));}
function gdriveClearPending(folderId){if(folderId)BORION_SESSION_PENDING_FOLDERS.delete(String(folderId));}
try{Object.keys(localStorage).filter(k=>k.indexOf(LS_GDRIVE_PENDING_PREFIX)===0).forEach(k=>localStorage.removeItem(k));}catch(_e){}
/* Uma operação pode já estar durável no journal e ainda não ter entrado no
   current.json. Esse marcador é separado da edição local pendente para que a
   interface nunca confunda "protegido" com "snapshot confirmado". */
const LS_GDRIVE_CONSOLIDATION_PREFIX = 'borion_gdrive_consolidation_';
function gdriveConsolidationKey(folderId){ return LS_GDRIVE_CONSOLIDATION_PREFIX + folderId; }

/* ---------------- Autenticação (Google Identity Services) ---------------- */
const GoogleDriveAuth = {
  tokenClient:null,accessToken:null,tokenExpiresAt:0,user:null,_gisReady:false,_gapiReady:false,
  _scriptPromises:new Map(),_identityPromise:null,_pickerPromise:null,_tokenPromise:null,
  _loginDepth:0,_interactiveLoginDepth:0,

  loadScript(src,timeoutMs=12000){
    if(this._scriptPromises.has(src)) return this._scriptPromises.get(src);
    const promise=new Promise((resolve,reject)=>{
      const existing=document.querySelector(`script[src="${src}"]`);
      if(existing&&existing.dataset.borionLoaded==='1'){resolve();return;}
      const script=existing||document.createElement('script');
      let settled=false;
      const done=(err)=>{if(settled)return;settled=true;clearTimeout(timer);if(err)reject(err);else{script.dataset.borionLoaded='1';resolve();}};
      const timer=setTimeout(()=>done(Object.assign(new Error('O script do Google demorou além do limite seguro.'),{code:'AUTH_TIMEOUT'})),timeoutMs);
      script.addEventListener('load',()=>done(),{once:true});
      script.addEventListener('error',()=>done(new Error('Falha ao carregar script do Google. Verifique sua internet.')),{once:true});
      if(!existing){script.src=src;script.async=true;script.defer=true;document.head.appendChild(script);}
      else if((src.includes('/gsi/client')&&window.google&&google.accounts)||(src.includes('/js/api.js')&&window.gapi))done();
    });
    this._scriptPromises.set(src,promise);
    promise.catch(()=>this._scriptPromises.delete(src));
    return promise;
  },

  async ensureIdentityLoaded(){
    if(this._gisReady&&window.google&&google.accounts&&google.accounts.oauth2)return true;
    if(!this._identityPromise){
      this._identityPromise=(async()=>{
        if(window.BootProgress)BootProgress.setStage('google_identity');
        if(window.BorionPerf)BorionPerf.startStage('google_identity_script');
        await this.loadScript('https://accounts.google.com/gsi/client',12000);
        if(!(window.google&&google.accounts&&google.accounts.oauth2))throw Object.assign(new Error('Google Identity Services não ficou disponível.'),{code:'AUTH_SCRIPT_INVALID'});
        this._gisReady=true;
        if(window.BorionPerf)BorionPerf.endStage('google_identity_script');
        return true;
      })();
      this._identityPromise.catch(()=>{this._identityPromise=null;});
    }
    return this._identityPromise;
  },

  async ensurePickerLoaded(){
    if(this._gapiReady&&window.google&&google.picker)return true;
    if(!this._pickerPromise){
      this._pickerPromise=(async()=>{
        await this.ensureIdentityLoaded();
        if(window.BorionPerf)BorionPerf.startStage('google_picker_script');
        await this.loadScript('https://apis.google.com/js/api.js',15000);
        await new Promise((resolve,reject)=>{
          let settled=false;
          const timer=setTimeout(()=>{if(!settled){settled=true;reject(Object.assign(new Error('O seletor de pastas do Google demorou além do limite.'),{code:'AUTH_TIMEOUT'}));}},12000);
          try{gapi.load('picker',()=>{if(settled)return;settled=true;clearTimeout(timer);resolve();});}catch(e){clearTimeout(timer);reject(e);}
        });
        this._gapiReady=true;
        if(window.BorionPerf)BorionPerf.endStage('google_picker_script');
        return true;
      })();
      this._pickerPromise.catch(()=>{this._pickerPromise=null;});
    }
    return this._pickerPromise;
  },

  async ensureLoaded(){return this.ensureIdentityLoaded();},

  requestToken(interactive){
    if(this._tokenPromise)return this._tokenPromise;
    this._tokenPromise=new Promise((resolve,reject)=>{
      let settled=false;
      const finish=(err,token)=>{if(settled)return;settled=true;clearTimeout(timeoutId);this._tokenPromise=null;if(err)reject(err);else resolve(token);};
      const timeoutId=setTimeout(()=>finish(Object.assign(new Error('O Google não respondeu à renovação do acesso. Reconecte sua conta.'),{code:'AUTH_TIMEOUT'})),20000);
      try{
        this.tokenClient=google.accounts.oauth2.initTokenClient({
          client_id:GOOGLE_CLIENT_ID,scope:GOOGLE_DRIVE_SCOPES,
          callback:(resp)=>{
            if(resp&&resp.error){finish(Object.assign(new Error('Google recusou o acesso: '+resp.error),{code:'AUTH_REJECTED'}));return;}
            if(!resp||!resp.access_token){finish(Object.assign(new Error('O Google não devolveu um token de acesso válido.'),{code:'AUTH_TOKEN_INVALID'}));return;}
            this.accessToken=resp.access_token;this.tokenExpiresAt=Date.now()+((resp.expires_in||3300)*1000);finish(null,resp.access_token);
          },
          error_callback:(err)=>{
            const type=String(err&&(err.type||err.code)||'').toLowerCase();
            const popupBlocked=/popup.*failed|failed.*popup|popup_failed_to_open/.test(type);
            const popupClosed=/popup.*closed|closed.*popup/.test(type);
            const message=popupBlocked
              ? 'O navegador bloqueou a janela do Google. Permita pop-ups para este site e tente novamente.'
              : popupClosed
                ? 'A janela do Google foi fechada antes de concluir o login.'
                : ((err&&(err.message||err.type))||'Login com Google cancelado ou falhou.');
            finish(Object.assign(new Error(message),{code:popupBlocked?'AUTH_POPUP_BLOCKED':(popupClosed?'AUTH_POPUP_CLOSED':'AUTH_FAILED')}));
          }
        });
        // Não força `consent` em toda reconexão. O próprio Google mostra a tela de
        // autorização quando ela realmente é necessária; nas demais entradas basta
        // escolher/confirmar a conta. Forçar consentimento fazia o aviso de app não
        // verificado reaparecer mesmo após uma autorização concluída.
        this.tokenClient.requestAccessToken({prompt:interactive?'select_account':''});
      }catch(e){finish(e);}
    });
    return this._tokenPromise;
  },

  async login(interactive){
    this._loginDepth++;
    if(interactive)this._interactiveLoginDepth++;
    try{
      if(window.BootProgress)BootProgress.setStage('google_token',{detail:interactive?'Aguardando a confirmação da conta Google':'Renovando o acesso ao Google Drive'});
      if(window.BorionPerf)BorionPerf.startStage('google_token');

      // V6.46.67 — uma autorização já concluída nesta aba é reutilizada. Antes,
      // qualquer nova chamada a connect() solicitava outro token mesmo quando o
      // primeiro continuava válido; se uma etapa posterior do Drive demorasse, o
      // Borion abria novamente o seletor/consentimento e parecia estar em loop.
      if(this.hasUsableToken()){
        const user=this.user||await this.fetchUserInfo();
        if(window.BorionPerf)BorionPerf.endStage('google_token',{reused:true});
        return user;
      }

      let tokenPromise;
      // No clique do usuário, abre o popup antes do primeiro await. Isso preserva a
      // ativação do clique e evita "Failed to open popup window" em navegadores mais rígidos.
      if(interactive&&this._gisReady&&window.google&&google.accounts&&google.accounts.oauth2){
        tokenPromise=this.requestToken(true);
      }else{
        await this.ensureIdentityLoaded();
        tokenPromise=this.requestToken(!!interactive);
      }
      await tokenPromise;
      if(window.BorionPerf)BorionPerf.endStage('google_token',{reused:false});
      return await this.fetchUserInfo();
    }finally{
      this._loginDepth=Math.max(0,this._loginDepth-1);
      if(interactive)this._interactiveLoginDepth=Math.max(0,this._interactiveLoginDepth-1);
    }
  },

  isLoginInProgress(){return this._loginDepth>0;},
  isInteractiveLoginInProgress(){return this._interactiveLoginDepth>0;},

  prepareInteractiveLogin(){
    return this.ensureIdentityLoaded();
  },

  hasUsableToken(){
    return !!(this.accessToken&&Date.now()<this.tokenExpiresAt-60000);
  },

  async ensureFreshToken(interactive=false){
    if(this.hasUsableToken())return this.accessToken;
    await this.ensureIdentityLoaded();
    return await this.requestToken(!!interactive);
  },

  invalidateToken(){this.accessToken=null;this.tokenExpiresAt=0;},

  resetLoginAttempt(){
    this.invalidateToken();
    this._tokenPromise=null;
    this.tokenClient=null;
    this._loginDepth=0;
    this._interactiveLoginDepth=0;
    this.user=null;
    try{localStorage.removeItem(LS_GDRIVE_USER);}catch(e){}
  },

  async fetchUserInfo(){
    if(window.BorionPerf)BorionPerf.startStage('google_userinfo');
    const controller=typeof AbortController!=='undefined'?new AbortController():null;
    const timer=controller?setTimeout(()=>controller.abort(),10000):null;
    let res;
    try{res=await fetch('https://www.googleapis.com/oauth2/v3/userinfo',{headers:{Authorization:'Bearer '+this.accessToken},signal:controller?controller.signal:undefined});}
    catch(e){if(e&&e.name==='AbortError')throw Object.assign(new Error('O Google demorou para confirmar sua conta.'),{code:'AUTH_TIMEOUT'});throw e;}
    finally{if(timer)clearTimeout(timer);}
    if(!res.ok)throw Object.assign(new Error('Não foi possível confirmar a conta Google (status '+res.status+').'),{status:res.status,code:res.status===401?'AUTH_REQUIRED':'AUTH_USERINFO_FAILED'});
    const info=await res.json();
    this.user={sub:info.sub,email:info.email,name:info.name||info.email,picture:info.picture||''};
    writeJSON(LS_GDRIVE_USER,this.user);
    if(window.BorionPerf)BorionPerf.endStage('google_userinfo');
    return this.user;
  },

  signOut(){if(this.accessToken){try{google.accounts.oauth2.revoke(this.accessToken,()=>{});}catch(e){}}this.accessToken=null;this.tokenExpiresAt=0;this.user=null;localStorage.removeItem(LS_GDRIVE_USER);}
};
window.GoogleDriveAuth=GoogleDriveAuth;

/* ---------------- Chamadas cruas à Drive API ---------------- */
function vaultForDriveValue(value){
  if((BorionIntegrationVault.isEnvelope(value)&&value.appId==='borion-ecosystem-integration')||BorionIntegrationVault.isSensitive(value))return BorionIntegrationVault;
  return BorionSecureVault;
}
/* V7.8.2 — abertura de valores vindos do Drive SEM nenhuma caixa de senha para
   arquivos de integração. O bridge/ack pode ter sido cifrado pelo aplicativo de
   ORIGEM (Amanda Estética, Marco Iris) com uma chave que só existe lá; nesse caso
   o Borion não tem como decifrar e perguntar a senha mestra só prendia a pessoa
   numa caixa que nunca abriria. Agora ele devolve um erro claro, com instrução
   real (abrir o app de origem e publicar de novo, já em texto claro). */
async function openDriveValueSafely(parsed){
  const vault=vaultForDriveValue(parsed);
  if(vault!==BorionIntegrationVault)return {vault,value:await vault.open(parsed)};
  if(!vault.isEnvelope(parsed))return {vault,value:await vault.open(parsed)};
  try{return {vault,value:await vault.open(parsed,{interactive:false})};}
  catch(error){
    if(error&&String(error.code||'').startsWith('SECURE_VAULT_')){
      throw Object.assign(new Error('Este arquivo de integração foi criptografado pelo aplicativo de origem e não pode ser aberto aqui. Abra o aplicativo de origem (ele já grava em texto claro nesta versão), faça um salvamento e sincronize de novo. Nenhum dado foi apagado.'),{code:'INTEROP_LEGACY_ENCRYPTED',cause:error});
    }
    throw error;
  }
}
async function protectDriveValue(value){return await vaultForDriveValue(value).protect(value);}

/* ---------------- V7.9.10 — compressão de transporte (gzip) ----------------
   O current.json de quem lança o ano inteiro passa de 3 MB em texto puro, e cada
   segundo de upload/download nesse arquivo é sentido no boot e em cada save. Isso
   NUNCA muda o que é lido/escrito acima desta camada (vault, journal, merge, etc.
   continuam recebendo texto JSON normal) — é só um envelope binário por cima dos
   bytes que já iam para a rede: comprime antes de subir, descomprime antes de
   entregar o texto pro resto do app. Totalmente opcional e auto-detectável pelos
   dois primeiros bytes (assinatura gzip 1f 8b), então:
   - um navegador sem CompressionStream (raro, mas existe) simplesmente não
     comprime e tudo continua funcionando exatamente como antes;
   - um arquivo antigo (gravado antes desta versão) ou gravado por outro app do
     ecossistema (Marco Iris, Amanda Estética, Keyron) que não compacta continua
     sendo lido normalmente, porque a leitura só descomprime quando reconhece a
     assinatura gzip — senão trata os bytes como texto puro, como sempre foi. */
const BORION_GZIP_SUPPORTED=(typeof CompressionStream!=='undefined'&&typeof DecompressionStream!=='undefined');
async function borionGzipCompress(text){
  /* Arquivos pequenos (ex.: cada operação do journal) não ganham nada comprimindo
     — o cabeçalho gzip tem custo fixo — então só vale a pena a partir de uns 4 KB. */
  if(!BORION_GZIP_SUPPORTED||!text||text.length<4096)return null;
  try{
    const stream=new Blob([text]).stream().pipeThrough(new CompressionStream('gzip'));
    const buffer=await new Response(stream).arrayBuffer();
    return new Uint8Array(buffer);
  }catch(e){console.warn('[GoogleDriveProvider] compressão gzip falhou, enviando sem comprimir:',e);return null;}
}
async function borionGzipDecompress(bytes){
  const stream=new Blob([bytes]).stream().pipeThrough(new DecompressionStream('gzip'));
  const buffer=await new Response(stream).arrayBuffer();
  return new TextDecoder('utf-8').decode(buffer);
}
function borionLooksGzipped(bytes){
  return bytes&&bytes.length>=2&&bytes[0]===0x1f&&bytes[1]===0x8b;
}

/* V7.10.1 — MD5 dos bytes que realmente saíram daqui.
   O Google Drive devolve o campo md5Checksum do conteúdo binário que ele guardou.
   Comparando esse valor com o MD5 calculado localmente, o Borion confirma byte a
   byte que o arquivo gravado é exatamente o que foi enviado — sem precisar baixar
   o arquivo inteiro de volta. É isso que permite eliminar as releituras de vários
   MB a cada salvamento (ver _writeCurrentSafely). A WebCrypto do navegador não
   expõe MD5, por isso a implementação local (RFC 1321). Se por qualquer motivo o
   Drive não devolver o md5Checksum, o Borion volta sozinho para a verificação
   antiga por releitura completa — nunca dá um salvamento por confirmado sem prova. */
function borionMd5Hex(bytes){
  const SHIFT=[7,12,17,22,7,12,17,22,7,12,17,22,7,12,17,22,5,9,14,20,5,9,14,20,5,9,14,20,5,9,14,20,4,11,16,23,4,11,16,23,4,11,16,23,4,11,16,23,6,10,15,21,6,10,15,21,6,10,15,21,6,10,15,21];
  if(!borionMd5Hex._K){const K=new Uint32Array(64);for(let i=0;i<64;i++)K[i]=Math.floor(Math.abs(Math.sin(i+1))*4294967296);borionMd5Hex._K=K;}
  const K=borionMd5Hex._K;
  const len=bytes.length,total=(((len+8)>>6)+1)<<6,msg=new Uint8Array(total);
  msg.set(bytes);msg[len]=0x80;
  const dv=new DataView(msg.buffer);
  dv.setUint32(total-8,(len<<3)>>>0,true);dv.setUint32(total-4,Math.floor(len/536870912)>>>0,true);
  let a0=0x67452301,b0=0xefcdab89,c0=0x98badcfe,d0=0x10325476;const M=new Uint32Array(16);
  for(let off=0;off<total;off+=64){
    for(let i=0;i<16;i++)M[i]=dv.getUint32(off+i*4,true);
    let A=a0,B=b0,C=c0,D=d0;
    for(let i=0;i<64;i++){
      let F,g;
      if(i<16){F=(B&C)|(~B&D);g=i;}
      else if(i<32){F=(D&B)|(~D&C);g=(5*i+1)&15;}
      else if(i<48){F=B^C^D;g=(3*i+5)&15;}
      else{F=C^(B|~D);g=(7*i)&15;}
      F=(F+A+K[i]+M[g])>>>0;A=D;D=C;C=B;
      B=(B+(((F<<SHIFT[i])|(F>>>(32-SHIFT[i])))>>>0))>>>0;
    }
    a0=(a0+A)>>>0;b0=(b0+B)>>>0;c0=(c0+C)>>>0;d0=(d0+D)>>>0;
  }
  const out=new Uint8Array(16),odv=new DataView(out.buffer);
  odv.setUint32(0,a0,true);odv.setUint32(4,b0,true);odv.setUint32(8,c0,true);odv.setUint32(12,d0,true);
  let hex='';for(let i=0;i<16;i++)hex+=out[i].toString(16).padStart(2,'0');
  return hex;
}
function borionTextBytes(text){
  if(typeof TextEncoder!=='undefined')return new TextEncoder().encode(String(text));
  const s=String(text),out=new Uint8Array(s.length);
  for(let i=0;i<s.length;i++)out[i]=s.charCodeAt(i)&0xff;
  return out;
}

const GoogleDriveFS = {
  _lastReadMeta:new Map(),
  _rememberReadMeta(fileId,meta){
    if(!fileId||!meta)return;
    this._lastReadMeta.set(String(fileId),Object.assign({fileId:String(fileId),at:Date.now()},meta));
    if(this._lastReadMeta.size>8){
      const first=this._lastReadMeta.keys().next().value;
      if(first)this._lastReadMeta.delete(first);
    }
  },
  consumeReadMeta(fileId){
    const key=String(fileId||''),meta=this._lastReadMeta.get(key)||null;
    if(meta)this._lastReadMeta.delete(key);
    return meta;
  },
  async authHeaders(){
    const token = await GoogleDriveAuth.ensureFreshToken();
    return { Authorization: 'Bearer ' + token };
  },

  /* V6.42.0 — timeout, cancelamento, retry limitado e telemetria local. */
  async request(url,options={}){
    const method=String(options.method||'GET').toUpperCase();
    const isList=/\/drive\/v3\/files\?/.test(url)&&/q=/.test(url);
    const isDownload=/alt=media/.test(url);
    const isUpload=/\/upload\/drive\/v3\//.test(url);
    const isMeta=!isList&&!isDownload&&!isUpload&&method==='GET';
    const kind=options.kind||(isUpload?'upload':isDownload?'download':isList?'list':isMeta?'metadata':'other');
    const timeoutMs=Number(options.timeoutMs)||(kind==='metadata'?15000:kind==='list'?20000:kind==='download'?90000:kind==='upload'?60000:20000);
    const maxAttempts=Math.max(1,Math.min(5,Number(options.maxAttempts)||(kind==='download'?5:3)));
    const retryable=new Set([429,500,502,503,504]);
    const bodyBytes=options.body==null?0:(typeof options.body==='string'?(typeof TextEncoder!=='undefined'?new TextEncoder().encode(options.body).byteLength:options.body.length):(options.body.byteLength||options.body.size||0));
    let response=null,authRetried=false,lastError=null;
    for(let attempt=0;attempt<maxAttempts;attempt++){
      if(window.BorionPerf){BorionPerf.countDriveRequest(kind);if(bodyBytes)BorionPerf.recordPayloadSize('upload',bodyBytes);}
      const headers=Object.assign({},options.headers||{},await this.authHeaders());
      const controller=typeof AbortController!=='undefined'?new AbortController():null;
      const timer=controller?setTimeout(()=>controller.abort(),timeoutMs):null;
      const fetchOptions=Object.assign({},options,{headers});
      delete fetchOptions.timeoutMs;delete fetchOptions.kind;delete fetchOptions.maxAttempts;
      if(controller)fetchOptions.signal=controller.signal;
      try{response=await fetch(url,fetchOptions);lastError=null;}
      catch(e){
        lastError=e;
        if(e&&e.name==='AbortError'){
          const code=kind==='download'?'DOWNLOAD_TIMEOUT':kind==='upload'?'UPLOAD_TIMEOUT':'DRIVE_TIMEOUT';
          lastError=Object.assign(new Error('O Google Drive demorou além do limite desta operação.'),{code,kind,timeoutMs});
        }
      }finally{if(timer)clearTimeout(timer);}
      if(lastError){
        if(attempt===maxAttempts-1)throw lastError;
        if(window.BorionPerf)BorionPerf.count('driveRetries',1);
        await new Promise(r=>setTimeout(r,Math.min(4000,350*Math.pow(2,attempt))));
        continue;
      }
      if(response.status===401&&!authRetried){GoogleDriveAuth.invalidateToken();authRetried=true;if(window.BorionPerf)BorionPerf.count('driveRetries',1);continue;}
      if(!retryable.has(response.status)||attempt===maxAttempts-1){
        const len=Number(response.headers&&response.headers.get&&response.headers.get('Content-Length'))||0;
        if(len&&kind!=='download'&&window.BorionPerf)BorionPerf.recordPayloadSize('download',len);
        return response;
      }
      if(window.BorionPerf)BorionPerf.count('driveRetries',1);
      const retryAfter=Number(response.headers&&response.headers.get&&response.headers.get('Retry-After'))||0;
      await new Promise(r=>setTimeout(r,retryAfter?Math.min(8000,retryAfter*1000):Math.min(4000,450*Math.pow(2,attempt))));
    }
    return response;
  },

  async findChildren(parentId,name,mimeType,options={}){
    const safeName=String(name).replace(/\\/g,"\\\\").replace(/'/g,"\\'");
    let q=`'${parentId}' in parents and name='${safeName}' and trashed=false`;
    if(mimeType) q+=` and mimeType='${mimeType}'`;
    const files=await this.listQuery(q,Object.assign({orderBy:'createdTime,name'},options));
    return files.sort((a,b)=>String(a.createdTime||'').localeCompare(String(b.createdTime||''))||String(a.id).localeCompare(String(b.id)));
  },

  async findChild(parentId,name,mimeType){
    const files=await this.findChildren(parentId,name,mimeType);
    const first=files[0]||null;
    if(first&&files.length>1){try{Object.defineProperty(first,'__borionMatches',{value:files,enumerable:false,configurable:true});}catch(e){first.__borionMatches=files;}}
    return first;
  },

  async createFolder(parentId, name){
    const res = await this.request('https://www.googleapis.com/drive/v3/files?fields=id,name', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name, mimeType: 'application/vnd.google-apps.folder', parents: [parentId] })
    });
    if(!res.ok) throw Object.assign(new Error('Falha ao criar pasta \"' + name + '\" no Google Drive (status ' + res.status + ').'),{status:res.status});
    return await res.json();
  },

  async findOrCreateFolder(parentId, name){
    const existing = await this.findChild(parentId, name, 'application/vnd.google-apps.folder');
    if(existing) return existing;
    return await this.createFolder(parentId, name);
  },

  /* V7.9.5 — download resiliente para bases grandes (o current.json de quem lança o ano
     inteiro passa de 3 MB). No celular, uma única requisição de 3 MB em 4G instável
     estourava o timeout e o boot terminava em "não foi possível baixar". Agora o arquivo
     é baixado em pedaços com Range, cada pedaço com seu próprio timeout e suas próprias
     tentativas — uma queda momentânea refaz só o pedaço, não o arquivo inteiro. Se o
     Google ignorar o Range (responde 200 em vez de 206), o texto completo já recebido é
     aproveitado e o caminho antigo continua valendo. */
  _downloadTimeoutForBytes(bytes){
    const mb=Math.max(0,Number(bytes)||0)/(1024*1024);
    return Math.min(300000,60000+Math.ceil(mb)*45000);
  },
  /* Mantém o timeout ativo até o corpo terminar de chegar. fetch() resolve assim
     que recebe os cabeçalhos; o código antigo limpava o timer nesse momento e uma
     conexão móvel podia ficar parada para sempre durante arrayBuffer()/text(). */
  async _downloadPart(url,options={}){
    const timeoutMs=Math.max(15000,Number(options.timeoutMs)||90000);
    const maxAttempts=Math.max(1,Math.min(6,Number(options.maxAttempts)||5));
    const retryable=new Set([429,500,502,503,504]);
    let authRetried=false,lastError=null;
    for(let attempt=0;attempt<maxAttempts;attempt++){
      const controller=typeof AbortController!=='undefined'?new AbortController():null;
      const timer=controller?setTimeout(()=>controller.abort(),timeoutMs):null;
      try{
        if(window.BorionPerf)BorionPerf.countDriveRequest('download');
        const headers=Object.assign({},options.headers||{},await this.authHeaders());
        const response=await fetch(url,{method:'GET',headers,signal:controller?controller.signal:undefined,cache:'no-store'});
        if(response.status===401&&!authRetried){
          GoogleDriveAuth.invalidateToken();authRetried=true;
          lastError=Object.assign(new Error('A autorização do Google expirou durante o download.'),{status:401,code:'AUTH_REQUIRED'});
        }else if(retryable.has(response.status)){
          lastError=Object.assign(new Error('Falha temporária ao baixar do Google Drive (status '+response.status+').'),{status:response.status,code:'DRIVE_DOWNLOAD_RETRY'});
        }else if(!response.ok&&response.status!==206){
          return {status:response.status,ok:false,buffer:null};
        }else{
          const buffer=await response.arrayBuffer();
          return {status:response.status,ok:true,buffer};
        }
      }catch(error){
        lastError=error&&error.name==='AbortError'
          ?Object.assign(new Error('O download do Google Drive ficou sem responder.'),{code:'DOWNLOAD_TIMEOUT',timeoutMs})
          :error;
      }finally{if(timer)clearTimeout(timer);}
      if(attempt===maxAttempts-1)throw lastError||Object.assign(new Error('Não foi possível baixar o arquivo do Google Drive.'),{code:'DRIVE_DOWNLOAD_FAILED'});
      if(window.BorionPerf)BorionPerf.count('driveRetries',1);
      await new Promise(resolve=>setTimeout(resolve,Math.min(5000,400*Math.pow(2,attempt))));
    }
    throw lastError||Object.assign(new Error('Não foi possível baixar o arquivo do Google Drive.'),{code:'DRIVE_DOWNLOAD_FAILED'});
  },
  async downloadText(fileId,options={}){
    const url='https://www.googleapis.com/drive/v3/files/'+fileId+'?alt=media';
    const progress=typeof options.onProgress==='function'?options.onProgress:null;
    const merge=buffers=>{
      const total=buffers.reduce((sum,b)=>sum+b.byteLength,0);
      const merged=new Uint8Array(total);
      let offset=0;buffers.forEach(b=>{merged.set(new Uint8Array(b),offset);offset+=b.byteLength;});
      return merged;
    };
    /* V7.9.10 — se os bytes recebidos começam com a assinatura gzip, o arquivo foi
       comprimido no upload (ver updateFile/createFile) e precisa ser descomprimido
       antes de virar texto. Qualquer outro arquivo (antigo, ou de outro app do
       ecossistema) continua sendo decodificado direto como sempre foi. */
    const finalize=async merged=>{
      if(borionLooksGzipped(merged)){
        try{return await borionGzipDecompress(merged);}
        catch(e){console.warn('[GoogleDriveProvider] descompressão gzip falhou, tentando como texto puro:',e);}
      }
      if(typeof TextDecoder==='undefined'){const parts=[];for(let i=0;i<merged.length;i+=32768)parts.push(String.fromCharCode.apply(null,merged.subarray(i,i+32768)));return parts.join('');}
      return new TextDecoder('utf-8').decode(merged);
    };
    let size=Number(options.size)||0;
    if(!size){
      try{const meta=await this.getFileMeta(fileId);size=Number(meta&&meta.size)||0;}catch(e){size=0;}
    }
    const CHUNK=768*1024;
    if(!size||size<=CHUNK){
      const part=await this._downloadPart(url,{timeoutMs:this._downloadTimeoutForBytes(size||CHUNK),maxAttempts:5});
      if(!part.ok)throw Object.assign(new Error('Falha ao ler arquivo do Google Drive (status '+part.status+').'),{status:part.status});
      const text=await finalize(merge([part.buffer]));
      if(progress)progress(1);
      return text;
    }
    const buffers=[];
    for(let start=0;start<size;start+=CHUNK){
      const end=Math.min(size-1,start+CHUNK-1);
      const part=await this._downloadPart(url,{
        headers:{Range:'bytes='+start+'-'+end},
        timeoutMs:this._downloadTimeoutForBytes(end-start+1),
        maxAttempts:5
      });
      if(!part.ok&&part.status!==206)throw Object.assign(new Error('Falha ao ler parte do arquivo no Google Drive (status '+part.status+').'),{status:part.status});
      if(part.status!==206){
        const whole=await finalize(merge([part.buffer]));
        if(progress)progress(1);
        return whole;
      }
      buffers.push(part.buffer);
      if(progress)progress(Math.min(1,(end+1)/size));
    }
    return await finalize(merge(buffers));
  },

  async readFile(fileId,options={}){
    const text=await this.downloadText(fileId,options);
    if(window.BorionPerf)BorionPerf.recordPayloadSize('download',typeof TextEncoder!=='undefined'?new TextEncoder().encode(text).byteLength:text.length);
    try{
      const parsed=JSON.parse(text),opened=await openDriveValueSafely(parsed),vault=opened.vault,value=opened.value;
      this._rememberReadMeta(fileId,{rawText:text,rawValue:parsed,value,vaultAppId:vault&&vault.status?vault.status().appId:'',wasEnvelope:!!(vault&&vault.isEnvelope&&vault.isEnvelope(parsed))});
      // V7.8.2 — a migração do canal de integração agora anda no sentido oposto:
      // envelope antigo que ESTE Borion conseguiu abrir é regravado em texto claro
      // e confirmado como texto claro, para o app de origem voltar a ler o ack.
      if(vault===BorionIntegrationVault&&vault.needsMigration()){
        await this.updateFile(fileId,value);
        const confirmed=await this.readRawJson(fileId);
        if(BorionIntegrationVault.isEnvelope(confirmed))throw new Error('A conversão do arquivo de integração não foi confirmada no Google Drive.');
        vault.markMigrated();
      }
      return value;
    }catch(e){if(e&&(String(e.code||'').startsWith('SECURE_VAULT_')||e.code==='INTEROP_LEGACY_ENCRYPTED'))throw e;throw Object.assign(new Error('O arquivo recebido do Google Drive não contém JSON válido.'),{code:'DRIVE_JSON_INVALID',cause:e});}
  },

  async readRawJson(fileId,options={}){
    const text=await this.downloadText(fileId,options);
    try{return JSON.parse(text);}
    catch(e){throw Object.assign(new Error('O arquivo recebido do Google Drive não contém JSON válido.'),{code:'DRIVE_JSON_INVALID',cause:e});}
  },

  async readFileText(fileId,options={}){
    const text=await this.downloadText(fileId,options);
    if(window.BorionPerf)BorionPerf.recordPayloadSize('download',typeof TextEncoder!=='undefined'?new TextEncoder().encode(text).byteLength:text.length);
    try{
      const parsed=JSON.parse(text),opened=await openDriveValueSafely(parsed),vault=opened.vault,value=opened.value;
      this._rememberReadMeta(fileId,{rawText:text,rawValue:parsed,value,vaultAppId:vault&&vault.status?vault.status().appId:'',wasEnvelope:!!(vault&&vault.isEnvelope&&vault.isEnvelope(parsed))});
      // V7.10.19 — evita serializar novamente vários MB. loadFromDrive consome `value` pelo read-meta.
      return text;
    }catch(e){if(e&&String(e.code||'').startsWith('SECURE_VAULT_'))throw e;return text;}
  },

  async getFileMeta(fileId){
    const res = await this.request('https://www.googleapis.com/drive/v3/files/' + fileId + '?fields=id,name,modifiedTime,createdTime,mimeType,trashed,parents,size');
    if(!res.ok){
      const err = new Error('Falha ao consultar metadados do arquivo no Drive (status ' + res.status + ').');
      err.status = res.status;
      throw err;
    }
    return await res.json();
  },

  /* V7.9.10 — monta o corpo multipart como Blob (metadados em texto + conteúdo
     comprimido em binário), em vez de concatenar tudo como string — concatenar
     bytes gzip numa string JS corrompe os bytes que não são texto. O restante do
     formato (boundary, partes) continua idêntico ao que a API do Drive espera. */
  async _multipartBody(boundary,metadata,contentText,mimeType,out){
    const compressed=await borionGzipCompress(contentText);
    /* V7.10.1 — guarda os bytes exatos da parte de conteúdo para que quem chamou
       possa conferir o md5Checksum devolvido pelo Drive sem baixar o arquivo. */
    if(out&&typeof out==='object')out.contentBytes=compressed||borionTextBytes(contentText);
    const head='--'+boundary+'\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n'+JSON.stringify(metadata)+'\r\n'
      +'--'+boundary+'\r\nContent-Type: '+mimeType+(compressed?'':'; charset=UTF-8')+'\r\n\r\n';
    const tail='\r\n--'+boundary+'--';
    return compressed?new Blob([head,compressed,tail]):(head+contentText+tail);
  },

  /* V7.10.1 — carimba no metadado devolvido pelo Drive se a gravação está
     comprovadamente idêntica ao que foi enviado. __borionVerified===true significa
     "o Drive confirmou os mesmos bytes"; false/undefined significa apenas "não deu
     para provar aqui", e o chamador cai no caminho antigo de releitura completa. */
  _stampUploadProof(meta,contentBytes){
    if(!meta||!contentBytes)return meta;
    try{
      const local=borionMd5Hex(contentBytes);
      meta.__borionLocalMd5=local;
      meta.__borionUploadedBytes=contentBytes.length;
      const remote=String(meta.md5Checksum||'').toLowerCase();
      meta.__borionVerified=!!(remote&&remote===local);
      if(remote&&remote!==local)meta.__borionChecksumMismatch=true;
    }catch(e){meta.__borionVerified=false;}
    return meta;
  },
  async createTextFile(parentId,name,text,mimeType='application/json'){
    let protectedText=String(text);
    if(mimeType==='application/json'){
      try{protectedText=JSON.stringify(await protectDriveValue(JSON.parse(protectedText)));}catch(e){if(e&&String(e.code||'').startsWith('SECURE_VAULT_'))throw e;}
    }
    const boundary='borion_'+Date.now()+'_'+Math.random().toString(36).slice(2);
    const metadata={name,parents:[parentId],mimeType};
    const proof={};
    const body=await this._multipartBody(boundary,metadata,protectedText,mimeType,proof);
    const res=await this.request('https://www.googleapis.com/upload/drive/v3/files?uploadType=multipart&fields=id,name,modifiedTime,createdTime,size,md5Checksum',{
      method:'POST',headers:{'Content-Type':'multipart/related; boundary='+boundary},body
    });
    if(!res.ok) throw Object.assign(new Error('Falha ao criar arquivo bruto \"'+name+'\" no Google Drive (status '+res.status+').'),{status:res.status});
    return this._stampUploadProof(await res.json(),proof.contentBytes);
  },

  async createFile(parentId, name, obj){
    const protectedObject=await protectDriveValue(obj);
    const boundary = 'borion_' + Date.now();
    const metadata = { name, parents: [parentId], mimeType: 'application/json' };
    const proof={};
    const body=await this._multipartBody(boundary,metadata,JSON.stringify(protectedObject),'application/json',proof);
    const res = await this.request('https://www.googleapis.com/upload/drive/v3/files?uploadType=multipart&fields=id,name,modifiedTime,size,md5Checksum', {
      method: 'POST',
      headers: { 'Content-Type': 'multipart/related; boundary=' + boundary },
      body
    });
    if(!res.ok) throw Object.assign(new Error('Falha ao criar arquivo \"' + name + '\" no Google Drive (status ' + res.status + ').'),{status:res.status});
    return this._stampUploadProof(await res.json(),proof.contentBytes);
  },

  async updateFile(fileId, obj){
    const vault=vaultForDriveValue(obj);
    const protectedObject=await vault.protect(obj);
    const text=JSON.stringify(protectedObject);
    /* V7.9.10 — comprime o corpo antes de subir pro Drive. Um current.json de ~3 MB
       vira algo em torno de 300-600 KB em gzip (JSON comprime muito bem), o que
       reduz o tempo de upload na mesma proporção — sem mudar em nada o que o Drive
       guarda como JSON "de verdade" (a leitura descomprime antes de devolver texto,
       ver downloadText acima). Se a compressão não estiver disponível no navegador,
       envia texto puro exatamente como antes. */
    const compressed=await borionGzipCompress(text);
    const contentBytes=compressed||borionTextBytes(text);
    const body=compressed?new Blob([compressed]):text;
    /* V7.10.1 — pede size+md5Checksum na mesma resposta do upload. Com isso a
       confirmação da gravação passa a ser gratuita, em vez de custar mais um
       download completo do arquivo. */
    const res = await this.request('https://www.googleapis.com/upload/drive/v3/files/' + fileId + '?uploadType=media&fields=id,name,modifiedTime,size,md5Checksum', {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body
    });
    if(!res.ok) throw Object.assign(new Error('Falha ao salvar no Google Drive (status ' + res.status + ').'),{status:res.status});
    return this._stampUploadProof(await res.json(),contentBytes);
  },

  /* V6.40.2 — paginação completa. Uma falha em qualquer página lança erro;
     o journal não avança parcialmente. */
  async listQuery(q,options={}){
    const pageSize=Math.min(1000,Math.max(1,Number(options.pageSize)||1000));
    const maxPages=Math.max(1,Number(options.maxPages)||1000);
    const maxItems=Math.max(1,Number(options.maxItems)||250000);
    const orderBy=options.orderBy||'name';
    const fields=options.fields||'nextPageToken,files(id,name,modifiedTime,createdTime,mimeType,parents,size)';
    const all=[],seen=new Set(); let pageToken=null,pages=0;
    do{
      if(++pages>maxPages) throw Object.assign(new Error('Limite de segurança de páginas do Google Drive excedido.'),{code:'DRIVE_LIST_LIMIT'});
      let url='https://www.googleapis.com/drive/v3/files?q='+encodeURIComponent(q)+'&pageSize='+pageSize+'&fields='+encodeURIComponent(fields)+'&orderBy='+encodeURIComponent(orderBy);
      if(pageToken) url+='&pageToken='+encodeURIComponent(pageToken);
      const res=await this.request(url);
      if(!res.ok) throw Object.assign(new Error('Falha ao listar página '+pages+' do Google Drive (status '+res.status+').'),{code:'DRIVE_LIST_INCOMPLETE',status:res.status,page:pages});
      const data=await res.json();
      for(const f of (data.files||[])){if(!f||!f.id||seen.has(f.id))continue;seen.add(f.id);all.push(f);if(all.length>maxItems)throw Object.assign(new Error('Limite de segurança de itens do Google Drive excedido.'),{code:'DRIVE_LIST_LIMIT'});}
      pageToken=data.nextPageToken||null;
    }while(pageToken);
    if(window.BorionPerf){
      BorionPerf.count('driveItemsListed',all.length);
      BorionPerf.count('foldersListed',all.reduce((n,item)=>n+(item&&item.mimeType==='application/vnd.google-apps.folder'?1:0),0));
    }
    return all.sort((a,b)=>String(a.name||'').localeCompare(String(b.name||''))||String(a.createdTime||'').localeCompare(String(b.createdTime||''))||String(a.id).localeCompare(String(b.id)));
  },

  async listChildren(parentId,options={}){
    const q=`'${parentId}' in parents and trashed=false`;
    return await this.listQuery(q,options);
  },

  async moveFile(fileId,newParentId,oldParentId){
    let url='https://www.googleapis.com/drive/v3/files/'+fileId+'?addParents='+encodeURIComponent(newParentId)+'&fields=id,parents';
    if(oldParentId) url+='&removeParents='+encodeURIComponent(oldParentId);
    const res=await this.request(url,{method:'PATCH'});
    if(!res.ok) throw Object.assign(new Error('Falha ao mover arquivo no Google Drive (status '+res.status+').'),{status:res.status});
    return await res.json();
  },

  /* V6.40 — move para a lixeira em vez de apagar de forma permanente (DELETE) —
     um arquivo de operação só é limpo bem depois de já estar refletido num
     snapshot consolidado e validado (ver cleanupAppliedOperations), mas mesmo
     assim preferimos "recuperável por 30 dias na lixeira do Drive" a "apagado
     sem volta", como proteção extra contra qualquer bug de limpeza. */
  async trashFile(fileId){
    const res = await this.request('https://www.googleapis.com/drive/v3/files/' + fileId + '?fields=id,trashed', {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ trashed: true })
    });
    if(!res.ok) throw Object.assign(new Error('Falha ao mover arquivo para a lixeira do Google Drive (status ' + res.status + ').'),{status:res.status});
    return await res.json();
  }
};

/* Abre o seletor nativo do Google ("Picker") pra pessoa escolher a pasta que foi
   compartilhada com ela. Só roda na primeira conexão — depois o folderId fica salvo. */
async function openDriveFolderPicker(options={}){
  await GoogleDriveAuth.ensurePickerLoaded();
  return new Promise((resolve, reject)=>{
    const view = new google.picker.DocsView(google.picker.ViewId.FOLDERS)
      .setSelectFolderEnabled(true)
      .setIncludeFolders(true)
      .setMimeTypes('application/vnd.google-apps.folder');
    const picker = new google.picker.PickerBuilder()
      .setTitle(options.expectedFolderName
        ? 'Escolha a pasta “'+String(options.expectedFolderName).slice(0,80)+'” do Borion Finance'
        : 'Escolha a pasta do Borion Finance que contém o current.json')
      .addView(view)
      .setOAuthToken(GoogleDriveAuth.accessToken)
      .setDeveloperKey(GOOGLE_API_KEY)
      .setAppId(GOOGLE_PROJECT_NUMBER)
      .setCallback((data)=>{
        if(data.action === google.picker.Action.PICKED){ resolve(data.docs[0]); }
        else if(data.action === google.picker.Action.CANCEL){ reject(new Error('Nenhuma pasta selecionada.')); }
      })
      .build();
    picker.setVisible(true);
  });
}

/* Aplica um payload de conta (mesmo formato de buildFullBackupPayload) direto no
   estado local, SEM mostrar modal de escolha — é o equivalente, pro Google Drive, do
   que enterCloudUser() faz para o Supabase: carregar e pronto, sem perguntar nada,
   porque é o carregamento normal de entrada, não uma importação manual. */
function cloneAccountValue6401(value){ return borionClone(value); }

/* V6.46.22 — comparação restrita aos campos que formam a identidade do perfil.
   Dados financeiros ficam em dataByProfile e continuam usando o merge normal. */
function profileMetadataComparable64611(profile){
  const p=profile||{};
  return {
    id:p.id==null?'':String(p.id),
    name:p.name||'Perfil',
    email:p.email||'',
    avatarColor:p.avatarColor||p.avatar_color||'',
    avatarImage:p.avatarImage||p.avatar_image||'',
    passwordHash:p.passwordHash||p.password_hash||null,
    salt:p.salt||p.password_salt||null,
    createdAt:p.createdAt||p.created_at||null,
    updatedAt:p.updatedAt||p.updated_at||null,
    cloud:!!p.cloud
  };
}
function sameProfileMetadata64611(a,b){
  try{return JSON.stringify(profileMetadataComparable64611(a))===JSON.stringify(profileMetadataComparable64611(b));}
  catch(_e){return false;}
}

/* Prepara TODA a conta em memória antes de tocar no estado persistido. Assim, uma
   exceção no segundo/terceiro perfil não deixa configurações novas combinadas com
   somente parte dos perfis migrados. Dados órfãos e IDs de perfil duplicados entram
   em recuperação em vez de serem ignorados. */
function prepareAccountPayload6401(obj){
  if(!obj||typeof obj!=='object'||Array.isArray(obj)) throw Object.assign(new Error('Payload de conta inválido.'),{code:'ACCOUNT_PAYLOAD_INVALID'});
  // v7.0 SECURITY — validação semântica de conta antes de qualquer preparo de
  // perfis/dados. Uma conta inicial vazia criada pelo próprio Borion continua
  // permitida (mesma exceção da V6.46.67 na validação básica).
  const allowInitialEmpty=!!(obj.backupType==='initial'&&Number(obj.profileCount||0)===0&&Array.isArray(obj.profiles)&&obj.profiles.length===0&&obj.dataByProfile&&Object.keys(obj.dataByProfile).length===0);
  if(window.BorionAccountIntegrity700){
    const integrityCheck=BorionAccountIntegrity700.validateAccount(obj,{allowEmptyAccount:allowInitialEmpty,skipEntityValidation:true});
    if(!integrityCheck.valid){
      const first=integrityCheck.errors[0]||{code:'ACCOUNT_PAYLOAD_INVALID',message:'Conta inválida.'};
      if(window.BorionDiagnostics700)BorionDiagnostics700.event(first.code,{module:'google-drive-provider',operation:'prepareAccountPayload',error:first.message,context:{errors:integrityCheck.errors}},'error');
      throw Object.assign(new Error(first.message),{code:first.code,validation:integrityCheck});
    }
  }
  const nextConfig=cloneAccountValue6401(obj.config!=null?obj.config:(S.config||{}));
  /* V7.10.4 — uma reordenação feita localmente continua soberana enquanto o Drive
     ainda não confirmou aquela MESMA sequência. Isso fecha o caso de PWA encerrado
     logo depois do arraste e também a corrida com um sync anterior em trânsito. */
  try{
    const folderId=window.GoogleDriveProvider&&GoogleDriveProvider.folderId;
    const pendingOrder=typeof readFinancialProfileOrderPending==='function'?readFinancialProfileOrderPending(folderId):null;
    if(pendingOrder&&pendingOrder.order&&pendingOrder.order.length)nextConfig.profileOrder=pendingOrder.order.slice();
  }catch(_e){}
  const rawProfiles=cloneAccountValue6401(obj.profiles||[]);
  const nextProfiles=(typeof applyFinancialProfileOrder==='function')
    ? applyFinancialProfileOrder(rawProfiles,nextConfig&&nextConfig.profileOrder)
    : rawProfiles;
  const rawData=obj.dataByProfile;
  if(!Array.isArray(nextProfiles)||!rawData||typeof rawData!=='object'||Array.isArray(rawData)) throw Object.assign(new Error('Conta sem índice íntegro de perfis.'),{code:'ACCOUNT_PROFILE_INDEX_INVALID'});
  const ids=new Set();
  for(const profile of nextProfiles){
    const id=profile&&profile.id!=null?String(profile.id):'';
    if(!id) throw Object.assign(new Error('Perfil sem ID; aplicação bloqueada.'),{code:'PROFILE_ID_MISSING'});
    if(ids.has(id)) throw Object.assign(new Error('ID de perfil duplicado: '+id+'.'),{code:'PROFILE_ID_DUPLICATE',profileId:id});
    ids.add(id);
    if(!Object.prototype.hasOwnProperty.call(rawData,id)) throw Object.assign(new Error('Perfil '+id+' sem dados correspondentes.'),{code:'PROFILE_DATA_MISSING',profileId:id});
  }
  const orphanIds=Object.keys(rawData).filter(id=>!ids.has(String(id)));
  if(orphanIds.length) throw Object.assign(new Error('Dados órfãos de perfil detectados: '+orphanIds.join(', ')+'.'),{code:'PROFILE_DATA_ORPHANED',profileIds:orphanIds});
  const nextDataByProfile={};
  for(const profile of nextProfiles){
    const id=String(profile.id);
    const raw=cloneAccountValue6401(rawData[id]);
    nextDataByProfile[id]=migrateData(raw||emptyData(),{profileId:id});
  }
  return {
    config:nextConfig,
    profiles:nextProfiles,
    dataByProfile:nextDataByProfile,
    profileTombstones:cloneAccountValue6401(obj.__syncMeta640&&obj.__syncMeta640.profileTombstones)
  };
}

async function buildMigratedSnapshot6401(obj){
  const prepared=prepareAccountPayload6401(obj);
  const out=cloneAccountValue6401(obj);
  out.config=prepared.config;out.profiles=prepared.profiles;out.dataByProfile=prepared.dataByProfile;
  out.profileCount=prepared.profiles.length;
  out.appVersion=BORION_APP_VERSION;
  const priorHighWater=Number(out.__syncMeta640&&out.__syncMeta640.profileCountHighWater)||0;
  out.__syncMeta640=Object.assign({},out.__syncMeta640||{}, {
    schemaVersion:BorionSyncCore.BORION_DATA_SCHEMA_VERSION,
    profileTombstones:prepared.profileTombstones||((out.__syncMeta640&&out.__syncMeta640.profileTombstones)||{}),
    accountEverHadProfiles:prepared.profiles.length>0||!!(out.__syncMeta640&&out.__syncMeta640.accountEverHadProfiles),
    profileCountHighWater:Math.max(priorHighWater,prepared.profiles.length)
  });
  if(window.BorionAccountIntegrity700){
    const migratedCheck=BorionAccountIntegrity700.validateAccount(out,{allowEmptyAccount:!!(out.backupType==='initial'&&prepared.profiles.length===0)});
    if(!migratedCheck.valid){
      const first=migratedCheck.errors[0]||{code:'ACCOUNT_MIGRATION_INVALID',message:'Snapshot migrado inválido.'};
      throw Object.assign(new Error(first.message),{code:first.code,validation:migratedCheck});
    }
  }
  if(BorionSyncCore&&typeof BorionSyncCore.sanitizeAccountMetadata==='function')BorionSyncCore.sanitizeAccountMetadata(out);
  const canonical=cloneAccountValue6401(out);delete canonical.integrity;
  out.integrity=Object.assign({},out.integrity||{}, {
    algorithm:'SHA-256',checksum:await BorionSyncCore.checksumOf(canonical),
    schemaVersion:BorionSyncCore.BORION_DATA_SCHEMA_VERSION,generatedAt:new Date().toISOString(),
    recordCount:(window.BorionDataGuard?BorionDataGuard.countAccountRecords(out).__total:undefined),
    profileCount:prepared.profiles.length
  });
  return out;
}

function commitPreparedAccountPayload6401(prepared,options={}){
  const previous={
    config:cloneAccountValue6401(S.config||{}),profiles:cloneAccountValue6401(S.profiles||[]),
    currentProfile:cloneAccountValue6401(S.currentProfile),data:cloneAccountValue6401(S.data),
    tombstones:typeof getProfileTombstones6401==='function'?cloneAccountValue6401(getProfileTombstones6401()):null,
    dataByProfile:{}
  };
  for(const p of previous.profiles||[]) if(p&&p.id!=null){const id=String(p.id);const stored=typeof getProfileData==='function'?getProfileData(id):((S.currentProfile&&String(S.currentProfile.id)===id)?S.data:null);previous.dataByProfile[id]=cloneAccountValue6401(stored);}
  const nextIds=new Set((prepared.profiles||[]).map(p=>String(p.id)));
  const metadataProvider=window.GoogleDriveProvider||null;
  let committedProfiles=(prepared.profiles||[]).map(remoteProfile=>{
    const id=String(remoteProfile.id);
    const pending=metadataProvider&&typeof metadataProvider.pendingProfileMetadata==='function'
      ?metadataProvider.pendingProfileMetadata(id):null;
    if(!pending)return remoteProfile;
    if(sameProfileMetadata64611(remoteProfile,pending)){
      metadataProvider.clearPendingProfileMetadata(id);
      return remoteProfile;
    }
    // O Drive ainda confirmou uma fotografia anterior. Mantém localmente nome/foto
    // mais novos; a fila já pendente enviará esta sobreposição na próxima operação.
    return Object.assign({},remoteProfile,pending,{id:remoteProfile.id});
  });
  // V6.46.3 — se o perfil ATIVO tiver uma edição local mais nova do que este
  // snapshot confirmado (ex.: a pessoa excluiu outra coisa enquanto este envio
  // ainda estava em trânsito pro Drive), NÃO sobrescreve S.data com o resultado
  // confirmado — isso apagaria silenciosamente a edição em andamento e faria o
  // item recém-excluído "voltar" na tela. O snapshot confirmado continua sendo
  // gravado normalmente pra todos os OUTROS perfis; só o perfil ativo com
  // edição pendente é poupado, e a sincronização seguinte (já agendada por
  // conta dessa mesma edição) reconcilia tudo com o Drive normalmente.
  const activeId=previous.currentProfile&&previous.currentProfile.id!=null?String(previous.currentProfile.id):null;
  const keepLocalActiveData=!!(options.preserveNewerLocalEdit&&activeId);
  /* V7.10.4 — preserveNewerLocalEdit antes protegia somente S.data. Se a edição
     nova fosse a ORDEM DOS PERFIS, o snapshot antigo confirmado poucos ms depois
     regravava config/profile array e a ordem "voltava". Preserva também essa única
     preferência de conta e reaplica a ordem sobre os metadados remotos já mesclados. */
  const localProfileOrder=typeof normalizeFinancialProfileOrderIds==='function'
    ?normalizeFinancialProfileOrderIds(previous.config&&previous.config.profileOrder)
    :[];
  const keepLocalProfileOrder=!!(options.preserveNewerLocalEdit&&localProfileOrder.length);
  const committedConfig=keepLocalProfileOrder
    ?Object.assign({},prepared.config||{},{profileOrder:localProfileOrder.slice()})
    :prepared.config;
  if(keepLocalProfileOrder&&typeof applyFinancialProfileOrder==='function')committedProfiles=applyFinancialProfileOrder(committedProfiles,localProfileOrder);
  try{
    // Persistência só começa depois que todos os perfis terminaram a migração em memória.
    setConfig(committedConfig);setProfiles(committedProfiles);
    for(const p of prepared.profiles){
      const id=String(p.id);
      if(keepLocalActiveData&&id===activeId) continue; // não grava o snapshot velho por cima da edição em andamento
      setProfileData(id,prepared.dataByProfile[id]);
    }
    if(prepared.profileTombstones&&typeof applyProfileTombstones6401==='function') applyProfileTombstones6401(prepared.profileTombstones);
    // Só apaga o cache de um perfil ausente quando existe tombstone explícito.
    // Assim uma listagem incompleta nunca elimina dados locais, mas uma exclusão
    // confirmada não deixa uma cópia velha disponível para ressurreição.
    for(const oldProfile of previous.profiles||[]){
      const oldId=oldProfile&&oldProfile.id!=null?String(oldProfile.id):'';
      if(!oldId||nextIds.has(oldId)||!(prepared.profileTombstones&&prepared.profileTombstones[oldId])) continue;
      try{localStorage.removeItem('mc_data_'+oldId);}catch(e){}
      try{if(typeof idbDeleteProfileData==='function')idbDeleteProfileData(oldId);}catch(e){}
      try{if(typeof clearExitSavePending==='function')clearExitSavePending(oldId);}catch(e){}
    }
    S.config=committedConfig;S.profiles=committedProfiles;
    if(options.preserveCurrentProfile&&previous.currentProfile){
      const active=committedProfiles.find(p=>String(p.id)===String(previous.currentProfile.id));
      if(active){
        S.currentProfile=active;
        if(!keepLocalActiveData) S.data=prepared.dataByProfile[String(active.id)];
        // keepLocalActiveData: S.data permanece o que já estava em memória (mais novo que este snapshot)
        return {profileRemoved:false};
      }
      S.currentProfile=null;S.data=null;return {profileRemoved:true};
    }
    S.currentProfile=null;S.data=null;return {profileRemoved:false};
  }catch(error){
    // Rollback melhor-esforço: nunca deixa uma conta parcialmente aplicada por uma
    // falha de armazenamento/quota. O snapshot remoto e o journal permanecem intactos.
    try{
      setConfig(previous.config);setProfiles(previous.profiles);
      for(const [id,data] of Object.entries(previous.dataByProfile)) if(data!=null)setProfileData(id,data);
      for(const id of nextIds) if(!Object.prototype.hasOwnProperty.call(previous.dataByProfile,id)){
        try{localStorage.removeItem('mc_data_'+id);}catch(_e){}
        try{if(typeof idbDeleteProfileData==='function')idbDeleteProfileData(id);}catch(_e){}
      }
      if(previous.tombstones&&typeof setProfileTombstones6401==='function')setProfileTombstones6401(previous.tombstones);
      S.config=previous.config;S.profiles=previous.profiles;S.currentProfile=previous.currentProfile;S.data=previous.data;
    }catch(rollbackError){console.error('[GoogleDriveProvider] rollback local da conta falhou:',rollbackError);}
    throw Object.assign(error instanceof Error?error:new Error(String(error)),{code:(error&&error.code)||'ACCOUNT_COMMIT_FAILED'});
  }
}

function applyAccountPayloadSilently(obj){
  const prepared=prepareAccountPayload6401(obj);
  return commitPreparedAccountPayload6401(prepared,{preserveCurrentProfile:false});
}

/* V6.38.0 — versão "gentil" da função acima, usada pela atualização automática em
   segundo plano (checkForRemoteUpdate): atualiza os perfis e os dados de TODOS eles
   (assim como applyAccountPayloadSilently), mas NÃO derruba a pessoa de volta pro
   seletor de perfil — se ela já estava dentro de um perfil, continua nele, só com os
   números atualizados. Só sai do perfil atual no caso raro de ele ter sido apagado
   em outro dispositivo enquanto esta aba estava aberta. */
function applyAccountPayloadForLiveUpdate(obj, options={}){
  const prepared=prepareAccountPayload6401(obj);
  return commitPreparedAccountPayload6401(prepared,Object.assign({preserveCurrentProfile:true},options));
}
function handleRemovedActiveProfile6402(result,source='remote_update'){
  if(!result||!result.profileRemoved) return false;
  try{if(typeof resetImportTransientState==='function')resetImportTransientState();}catch(e){}
  try{if(typeof closeModal==='function')closeModal();}catch(e){}
  S.currentProfile=null;S.data=null;S.gate={mode:'list',selectedProfileId:null,error:''};
  if(window.ExitSaveGuard&&typeof ExitSaveGuard.refresh==='function')ExitSaveGuard.refresh();
  if(typeof renderGate==='function')renderGate();
  if(typeof toast==='function')toast('O perfil que estava aberto foi removido em outro dispositivo.');
  return true;
}

/* V6.38.0 — nunca aplica uma atualização automática em cima de algo que a pessoa
   está digitando ou de um modal aberto (ex.: criando um lançamento) — isso poderia
   apagar o que ela estava preenchendo ou mudar o conteúdo debaixo dela sem aviso.
   Se não for seguro agora, a próxima checagem (poucos segundos depois) tenta de
   novo sozinha — nenhuma atualização é perdida, só adiada. */
function borionLiveUpdateSafeToApplyNow(){
  if(window.BorionEditGuard&&typeof BorionEditGuard.isSafeForRemoteApply==='function')return BorionEditGuard.isSafeForRemoteApply();
  return !document.querySelector('.modal-overlay');
}

/* ---------------- Provider principal ---------------- */
const GoogleDriveProvider = {
  folderId: null,
  currentFileId: null,
  _backupsFolderId:null,_backupsFolderIds:[],_backupsFolderDuplicates:[],_backupsFolderPromise:null,
  _backupEncryptionTimer:null,_backupEncryptionInFlight:false,
  currentFileMeta: null,
  dirty: false,
  syncTimer: null,
  autosaveTimer: null,
  autosaveKickTimer: null,
  liveTimer: null,
  _liveCheckInFlight: false,
  autosaveSlotIndex: 0,
  forcesaveSlotIndex: 0,
  autosaveDirtySinceLast: false,
  lastAutosaveAt: 0,
  _autosaveRevision: 0,
  _autosaveInFlight: false,
  _syncInFlight: false,
  _syncAgain: false,
  _syncRevision: 0,
  _forceRequested: false,
  _forceSavePromise: null,
  syncRetryTimer: null,
  syncRetryAttempt: 0,
  lastSyncAt: 0,
  lastSyncError: '',
  authRequired: false,
  _lastFailureToastAt: 0,
  _strictCommitPromise:null,_strictCommitAgain:false,_strictPendingPayload:null,_strictOverlay:null,_strictAuthTimer:null,
  _strictReconnectPromise:null,_strictReconnectInProgress:false,
  _connecting:false,
  _onboarding:false,
  // V6.46.33 — depois que o shell abriu, nenhuma falha de rede/salvamento pode
  // substituir o aplicativo por uma tela que pareça logout. O estado permanece
  // aberto e a pendência continua sendo confirmada/repetida em segundo plano.
  _appHasOpened:false,_backgroundSavePill:null,_strictFailureSince:0,_watchdogCheckInFlight:false,
  // V6.46.33 — transações críticas de configuração (ex.: salvar a data de
  // corte) suspendem SOMENTE gatilhos de fundo/foco. Erros reais do commit
  // continuam podendo chamar lockStrictCloud normalmente.
  _criticalSaveDepth:0,_criticalSaveReason:'',
  // V6.46.33 — ações iniciadas pelo usuário (Salvar/Sincronizar) mantêm a tela
  // atual viva. Em vez de substituir todo o app por um gate, o Borion mostra uma
  // camada de progresso, força a confirmação e preserva o estado da página.
  _foregroundSaveDepth:0,_foregroundSaveLabel:'',_foregroundSaveSource:'',_foregroundSaveOverlay:null,
  _pendingProfileMetadata:new Map(),
  _backgroundRefreshPromise:null,

  async _canUseFastConfirmedCache(){ return false; },

  async _tryFastConfirmedCache(){ return null; },

  _storeFastConfirmedCache(){ return Promise.resolve(false); },

  _startBackgroundRefreshFromDrive(){ return Promise.resolve(null); },

  markProfileMetadataChanged(profile){
    if(!profile||profile.id==null)return;
    this._pendingProfileMetadata.set(String(profile.id),cloneAccountValue6401(profile));
  },

  pendingProfileMetadata(profileId){
    const value=this._pendingProfileMetadata.get(String(profileId));
    return value?cloneAccountValue6401(value):null;
  },

  clearPendingProfileMetadata(profileId){
    this._pendingProfileMetadata.delete(String(profileId));
  },

  // V6.40 — journal de operações imutáveis + merge de três vias.
  _deviceId: null,
  _lastConsolidatedPayload: null,
  _operationBasePayload: null,
  _queueOperationId: null,
  _consolidateCount: 0,
  pendingMergeConflicts: [],
  _liveActiveUntil:0,_lastUserActivityAt:Date.now(),_livePollBound:false,_livePollStartedAt:0,
  _pendingRemoteSnapshot:null,_lastSyncStartedAt:0,_lastSyncDurationMs:0,_pendingQueueCount:0,

  isConnected(){ return !!(GoogleDriveAuth.user && this.folderId); },

  hasPersistedPending(){
    try{ return !!(this.folderId && (gdriveHasPending(this.folderId)?String(Date.now()):null)); }
    catch(e){ return false; }
  },

  hasPersistedConsolidation(){
    try{ return !!(this.folderId && localStorage.getItem(gdriveConsolidationKey(this.folderId))); }
    catch(e){ return false; }
  },

  _persistConsolidationPending(operationId){
    this._protectedOperationId=operationId||this._protectedOperationId||null;
    try{localStorage.setItem(gdriveConsolidationKey(this.folderId),JSON.stringify({operationId:this._protectedOperationId,createdAt:new Date().toISOString()}));}catch(e){}
  },

  _readPersistedConsolidationOperationId(){
    try{const raw=localStorage.getItem(gdriveConsolidationKey(this.folderId));if(!raw)return this._protectedOperationId||null;const obj=JSON.parse(raw);return obj&&obj.operationId||this._protectedOperationId||null;}catch(e){return this._protectedOperationId||null;}
  },

  _clearConsolidationPending(){
    this._protectedOperationId=null;
    try{if(this.folderId)localStorage.removeItem(gdriveConsolidationKey(this.folderId));}catch(e){}
  },

  _isAuthError(error){
    if(error&&Number(error.status)===401) return true;
    const code=String(error&&error.code||'');
    if(/^AUTH_/i.test(code)) return true;
    const msg = String((error && error.message) || error || '');
    return /status\s*401|oauth|token|google recusou|login com google|renova|popup|access[_ -]?denied|interaction[_ -]?required/i.test(msg);
  },

  // V6.46.26 — "Failed to fetch" e afins são o próprio navegador desistindo de uma
  // requisição por um motivo momentâneo (sinal caindo, aba em segundo plano no
  // celular, rede trocando de wifi pra 4G no meio do caminho) — não tem nada a ver
  // com sessão/autenticação nem com o Drive ter recusado a operação de verdade.
  // Usado pra decidir quando vale a pena tentar de novo sozinho antes de travar a
  // tela inteira pro usuário.
  _looksLikeTransientNetworkError(message){
    return /failed to fetch|network ?error|err_network|err_connection|err_internet|timeout|load failed|fetch failed|temporar|status\s*(408|409|425|429|5\d\d)/i.test(String(message||''));
  },

  // Erros de integridade/autorização não devem ser repetidos silenciosamente.
  // Todo o restante (rede, atraso de consistência do Drive, 429/5xx, arquivo recém-
  // criado ainda não visível) pode e deve ser repetido sem desmontar o aplicativo.
  _isFatalStrictError(error){
    if(this._isAuthError(error))return true;
    const msg=String((error&&error.message)||error||'');
    return /checksum (inv[aá]lido|divergente)|snapshot remoto inv[aá]lido|current\.json atual [ée] inv[aá]lido|opera[cç][aã]o excedeu|tampered|name mismatch|operation[_ -]?too[_ -]?large|salvamento bloqueado por seguran[cç]a|dados desta sess[aã]o parecem menores/i.test(msg);
  },

  _showBackgroundSavePill(title='Salvando no Google Drive…',detail='Aguardando confirmação real do Drive.',state='busy'){
    if(typeof document==='undefined'||!document.body)return;
    const htmlMode=String(document.documentElement?.dataset?.interfaceMode||'').toLowerCase();
    const topbarHost=(htmlMode==='smartphone')?document.querySelector('.topbar'):null;
    const inlineHost=(htmlMode==='pro')?document.querySelector('.pro-sidebar-actions'):null;
    const desiredLayout=topbarHost?'topbar-strip':(inlineHost?'inline-strip':'floating-pill');
    let indicator=document.getElementById('borion_save_top_indicator');
    if(indicator&&indicator.dataset.layout!==desiredLayout){indicator.remove();indicator=null;}
    if(!indicator){
      indicator=document.createElement('div');
      indicator.id='borion_save_top_indicator';
      indicator.dataset.layout=desiredLayout;
      indicator.setAttribute('role','status');
      indicator.setAttribute('aria-live','polite');
      indicator.setAttribute('aria-label','Salvando no Google Drive');
      if(desiredLayout==='inline-strip'){
        indicator.style.cssText='display:block;position:relative;width:100%;margin:0 0 10px;pointer-events:none;';
        indicator.innerHTML='<div class="borion-save-strip-track" aria-hidden="true"><span class="borion-save-strip-fill" data-save-spinner></span></div><span data-save-check aria-hidden="true">✓</span><span data-save-warn aria-hidden="true">!</span><span data-save-sr style="position:absolute;width:1px;height:1px;padding:0;margin:-1px;overflow:hidden;clip:rect(0,0,0,0);white-space:nowrap;border:0"></span>';
      }else if(desiredLayout==='topbar-strip'){
        indicator.style.cssText='display:block;position:absolute;left:12px;right:12px;bottom:1px;height:2px;pointer-events:none;z-index:3;';
        indicator.innerHTML='<div class="borion-save-strip-track" aria-hidden="true"><span class="borion-save-strip-fill" data-save-spinner></span></div><span data-save-check aria-hidden="true">✓</span><span data-save-warn aria-hidden="true">!</span><span data-save-sr style="position:absolute;width:1px;height:1px;padding:0;margin:-1px;overflow:hidden;clip:rect(0,0,0,0);white-space:nowrap;border:0"></span>';
      }else{
        indicator.style.cssText='position:fixed;right:max(14px,calc(env(safe-area-inset-right) + 12px));top:max(10px,calc(env(safe-area-inset-top) + 8px));z-index:2147483200;width:42px;height:42px;border-radius:999px;background:radial-gradient(circle at 30% 30%,rgba(255,255,255,.16),transparent 36%),rgba(10,18,27,.96);border:1px solid rgba(222,179,92,.34);box-shadow:0 12px 30px rgba(0,0,0,.34),0 0 0 1px rgba(255,255,255,.03) inset;display:flex;align-items:center;justify-content:center;pointer-events:none;backdrop-filter:blur(10px);-webkit-backdrop-filter:blur(10px);';
        indicator.innerHTML='<span data-save-spinner style="display:block;width:18px;height:18px;border:2px solid rgba(222,179,92,.2);border-top-color:#deb35c;border-radius:50%;animation:borionForegroundSpin .78s linear infinite"></span><span data-save-check style="display:none;font:800 16px/1 system-ui,sans-serif;color:#6ee7b7">✓</span><span data-save-warn style="display:none;font:900 16px/1 system-ui,sans-serif;color:#f4bf5f">!</span><span data-save-sr style="position:absolute;width:1px;height:1px;padding:0;margin:-1px;overflow:hidden;clip:rect(0,0,0,0);white-space:nowrap;border:0"></span>';
      }
      if(!document.getElementById('borion_save_top_indicator_style')){
        const style=document.createElement('style');
        style.id='borion_save_top_indicator_style';
        style.textContent='@keyframes borionForegroundSpin{to{transform:rotate(360deg)}}@keyframes borionSaveHalo{0%{transform:scale(1);opacity:.55}100%{transform:scale(1.28);opacity:0}}@keyframes borionSaveStripSlide{from{background-position:0 0}to{background-position:120px 0}}#borion_save_top_indicator[data-layout="floating-pill"]::after{content:"";position:absolute;inset:3px;border-radius:inherit;border:1px solid rgba(222,179,92,.14);opacity:0;pointer-events:none}#borion_save_top_indicator[data-layout="floating-pill"][data-state="busy"]::after{animation:borionSaveHalo 1s ease-out infinite}#borion_save_top_indicator[data-layout="floating-pill"][data-state="success"]{border-color:rgba(110,231,183,.4);box-shadow:0 12px 30px rgba(0,0,0,.34),0 0 20px rgba(110,231,183,.12)}#borion_save_top_indicator[data-layout="floating-pill"][data-state="warning"]{border-color:rgba(244,191,95,.4);box-shadow:0 12px 30px rgba(0,0,0,.34),0 0 20px rgba(244,191,95,.12)}#borion_save_top_indicator[data-layout="inline-strip"],#borion_save_top_indicator[data-layout="topbar-strip"]{display:block;position:relative;width:100%;pointer-events:none}#borion_save_top_indicator[data-layout="inline-strip"]{margin:0 0 10px}#borion_save_top_indicator[data-layout="topbar-strip"]{position:absolute;left:12px;right:12px;bottom:1px;height:2px;z-index:3}#borion_save_top_indicator[data-layout="inline-strip"] .borion-save-strip-track,#borion_save_top_indicator[data-layout="topbar-strip"] .borion-save-strip-track{position:relative;height:100%;min-height:2px;border-radius:999px;overflow:hidden;background:rgba(255,255,255,.04);border:1px solid rgba(217,180,107,.16);box-shadow:inset 0 1px 0 rgba(255,255,255,.04)}#borion_save_top_indicator[data-layout="inline-strip"] .borion-save-strip-fill,#borion_save_top_indicator[data-layout="topbar-strip"] .borion-save-strip-fill{position:absolute;inset:0;border-radius:inherit;opacity:.94;transition:opacity .18s ease,background .18s ease,box-shadow .18s ease}#borion_save_top_indicator[data-layout="inline-strip"] [data-save-check],#borion_save_top_indicator[data-layout="inline-strip"] [data-save-warn]{display:none;position:absolute;right:0;top:50%;transform:translateY(-50%);font:800 11px/1 system-ui,sans-serif}#borion_save_top_indicator[data-layout="inline-strip"] [data-save-check]{color:#6ee7b7}#borion_save_top_indicator[data-layout="inline-strip"] [data-save-warn]{color:#f4bf5f}#borion_save_top_indicator[data-layout="topbar-strip"] [data-save-check],#borion_save_top_indicator[data-layout="topbar-strip"] [data-save-warn]{display:none!important}#borion_save_top_indicator[data-layout="inline-strip"][data-state="busy"] .borion-save-strip-fill,#borion_save_top_indicator[data-layout="topbar-strip"][data-state="busy"] .borion-save-strip-fill{background:repeating-linear-gradient(120deg,rgba(217,180,107,.18) 0 10px,rgba(217,180,107,.42) 10px 20px,rgba(217,180,107,.18) 20px 30px);background-size:120px 100%;animation:borionSaveStripSlide .95s linear infinite;box-shadow:0 0 14px rgba(217,180,107,.12)}#borion_save_top_indicator[data-layout="inline-strip"][data-state="success"] .borion-save-strip-fill,#borion_save_top_indicator[data-layout="topbar-strip"][data-state="success"] .borion-save-strip-fill{animation:none;background:linear-gradient(90deg,rgba(110,231,183,.72),rgba(110,231,183,.25));box-shadow:0 0 14px rgba(110,231,183,.14)}#borion_save_top_indicator[data-layout="inline-strip"][data-state="warning"] .borion-save-strip-fill,#borion_save_top_indicator[data-layout="topbar-strip"][data-state="warning"] .borion-save-strip-fill{background:repeating-linear-gradient(120deg,rgba(244,191,95,.18) 0 10px,rgba(244,191,95,.48) 10px 20px,rgba(244,191,95,.18) 20px 30px);background-size:120px 100%;animation:borionSaveStripSlide 1.1s linear infinite;box-shadow:0 0 14px rgba(244,191,95,.14)}#borion_save_top_indicator[data-layout="inline-strip"][data-state="success"] [data-save-check]{display:block}#borion_save_top_indicator[data-layout="inline-strip"][data-state="warning"] [data-save-warn]{display:block}html[data-theme="light"] #borion_save_top_indicator[data-layout="inline-strip"] .borion-save-strip-track,html[data-theme="light"] #borion_save_top_indicator[data-layout="topbar-strip"] .borion-save-strip-track{background:rgba(122,85,29,.045);border-color:rgba(122,85,29,.16)}@media(max-width:768px){#borion_save_top_indicator[data-layout="floating-pill"]{top:max(8px,calc(env(safe-area-inset-top) + 6px));right:max(10px,calc(env(safe-area-inset-right) + 10px));width:40px;height:40px;}#borion_save_top_indicator[data-layout="topbar-strip"]{left:12px;right:12px;bottom:0;height:2px;}}@media(prefers-reduced-motion:reduce){#borion_save_top_indicator[data-layout="inline-strip"] .borion-save-strip-fill,#borion_save_top_indicator[data-layout="topbar-strip"] .borion-save-strip-fill{animation-duration:1.8s}}';
        document.head.appendChild(style);
      }
    }
    indicator.dataset.layout=desiredLayout;
    const host=desiredLayout==='inline-strip'?(inlineHost||document.body):(desiredLayout==='topbar-strip'?(topbarHost||document.body):document.body);
    if(indicator.parentElement!==host){
      if(desiredLayout==='inline-strip')host.prepend(indicator);
      else host.appendChild(indicator);
    }
    this._saveIndicatorSeq=Math.max(0,Number(this._saveIndicatorSeq)||0)+1;
    indicator.dataset.seq=String(this._saveIndicatorSeq);
    indicator.dataset.state=state;
    const label=[String(title||''),String(detail||'')].filter(Boolean).join(' — ');
    indicator.setAttribute('aria-label',label||'Salvando no Google Drive');
    indicator.setAttribute('title',label||'Salvando no Google Drive');
    const sr=indicator.querySelector('[data-save-sr]');
    if(sr)sr.textContent=label||'Salvando no Google Drive';
    const spinner=indicator.querySelector('[data-save-spinner]');
    const check=indicator.querySelector('[data-save-check]');
    const warn=indicator.querySelector('[data-save-warn]');
    if(spinner&&desiredLayout==='floating-pill'){
      spinner.style.display=state==='busy'?'block':'none';
      spinner.style.borderTopColor=state==='warning'?'#f4bf5f':'#deb35c';
      spinner.style.borderColor=state==='warning'?'rgba(244,191,95,.22)':'rgba(222,179,92,.24)';
      spinner.style.borderTopColor=state==='warning'?'#f4bf5f':'#deb35c';
      indicator.style.borderColor=state==='warning'?'rgba(244,191,95,.34)':(state==='success'?'rgba(110,231,183,.34)':'rgba(222,179,92,.34)');
    }
    if(check&&desiredLayout==='floating-pill')check.style.display=state==='success'?'block':'none';
    if(warn&&desiredLayout==='floating-pill')warn.style.display=state==='warning'?'block':'none';
    indicator.onclick=null;indicator.onkeydown=null;
    if(state==='warning'){
      indicator.style.pointerEvents='auto';indicator.style.cursor='pointer';
      indicator.setAttribute('role','button');indicator.setAttribute('tabindex','0');
      const action=()=>this.authRequired?this.reconnectStrictCloud():this.retryStrictCloud();
      indicator.onclick=action;
      indicator.onkeydown=event=>{if(event.key==='Enter'||event.key===' '){event.preventDefault();action();}};
    }else{
      indicator.style.pointerEvents='none';indicator.style.cursor='default';
      indicator.setAttribute('role','status');indicator.removeAttribute('tabindex');
    }
    this._backgroundSavePill=indicator;
  },

  _hideBackgroundSavePill(delay=0){
    const seq=String(this._saveIndicatorSeq||0);
    const remove=()=>{
      const indicator=typeof document!=='undefined'?document.getElementById('borion_save_top_indicator'):null;
      if(!indicator)return;
      if(indicator.dataset.seq!==seq)return;
      if(this.isForegroundSaveInProgress()||this.isNonBlockingSaveInProgress())return;
      indicator.remove();
      this._backgroundSavePill=null;
    };
    if(delay>0)setTimeout(remove,delay);else remove();
  },

  _isStrictMode(){return !!(window.BorionStrictDrive&&BorionStrictDrive.shouldUseMemory());},

  hasUsableToken(){return !!(GoogleDriveAuth.accessToken&&Date.now()<GoogleDriveAuth.tokenExpiresAt-60000);},

  isAuthFlowInProgress(){
    return !!(this._connecting||this._onboarding||this._strictReconnectInProgress||(GoogleDriveAuth&&typeof GoogleDriveAuth.isLoginInProgress==='function'&&GoogleDriveAuth.isLoginInProgress()));
  },

  beginCriticalSave(reason='critical_setting'){
    this._criticalSaveDepth=Math.max(0,Number(this._criticalSaveDepth)||0)+1;
    this._criticalSaveReason=String(reason||'critical_setting');
    return {reason:this._criticalSaveReason,released:false};
  },

  endCriticalSave(token){
    if(token&&token.released)return;
    if(token)token.released=true;
    this._criticalSaveDepth=Math.max(0,(Number(this._criticalSaveDepth)||0)-1);
    if(!this._criticalSaveDepth){
      this._criticalSaveReason='';
      if(this.isConnected()&&(this.dirty||this.hasPersistedPending()||this.hasPersistedConsolidation()))this._scheduleRetry(250);
      else if(this.isConnected())this._scheduleNextLivePoll(250);
    }
  },

  isCriticalSaveInProgress(){return (Number(this._criticalSaveDepth)||0)>0;},

  beginForegroundSave(label='Salvando no Google Drive…',source='user_save'){
    this._foregroundSaveDepth=Math.max(0,Number(this._foregroundSaveDepth)||0)+1;
    this._foregroundSaveLabel=String(label||'Salvando no Google Drive…');
    this._foregroundSaveSource=String(source||'user_save');
    this._renderForegroundSaveOverlay(this._foregroundSaveLabel,'Aguarde a confirmação real do Google Drive.','busy');
    return {released:false,source:this._foregroundSaveSource};
  },

  updateForegroundSave(title,detail,state='busy'){
    if(!this.isForegroundSaveInProgress())return;
    this._renderForegroundSaveOverlay(title||this._foregroundSaveLabel,detail||'',state);
  },

  endForegroundSave(token,{keepError=false}={}){
    if(token&&token.released)return;
    if(token)token.released=true;
    this._foregroundSaveDepth=Math.max(0,(Number(this._foregroundSaveDepth)||0)-1);
    if(!this._foregroundSaveDepth){
      this._foregroundSaveLabel='';this._foregroundSaveSource='';
      if(!keepError)this._hideForegroundSaveOverlay();
    }
  },

  isForegroundSaveInProgress(){return (Number(this._foregroundSaveDepth)||0)>0;},
  isNonBlockingSaveInProgress(){return (Number(this._nonBlockingSaveDepth)||0)>0;},

  _renderForegroundSaveOverlay(title,detail,state='busy'){
    this._showBackgroundSavePill(title,detail,state);
    this._foregroundSaveOverlay=typeof document!=='undefined'?document.getElementById('borion_save_top_indicator'):null;
  },

  _hideForegroundSaveOverlay(){
    this._hideBackgroundSavePill();
    this._foregroundSaveOverlay=null;
  },

  _showStrictRecoveryOverlay(message){
    if(typeof document==='undefined'||!document.body)return false;
    // V6.46.46 — nunca mais cobre nem congela o aplicativo por falha do Drive.
    // Remove uma sobreposição antiga caso ela ainda exista após atualização e
    // converte a pendência em um indicador discreto, clicável e com retry automático.
    const staleOverlay=document.getElementById('borion_strict_recovery_overlay');
    if(staleOverlay)staleOverlay.remove();
    this.lastSyncError=String(message||'O Google Drive ainda não confirmou a operação.');
    const detail=this.authRequired
      ?'Toque para confirmar novamente sua conta Google. O aplicativo continua disponível.'
      :(!navigator.onLine
        ?'Sem internet. O envio continuará automaticamente quando a conexão voltar.'
        :'O Drive demorou para confirmar. Toque para tentar agora ou continue usando o aplicativo.');
    this._showBackgroundSavePill('Salvamento pendente',detail,'warning');
    this._refreshStatusUI();
    this._scheduleRetry(this.authRequired?15000:1200);
    const now=Date.now();
    if(typeof toast==='function'&&now-Number(this._lastNonBlockingSaveToastAt||0)>5000){
      this._lastNonBlockingSaveToastAt=now;
      toast('Salvamento pendente no Drive. O Borion continua aberto e tentará novamente.');
    }
    return true;
  },

  _hideStrictRecoveryOverlay(){
    const overlay=typeof document!=='undefined'?document.getElementById('borion_strict_recovery_overlay'):null;
    if(overlay)overlay.remove();
    if(typeof S!=='undefined'&&S&&S.currentProfile&&S.data&&typeof hideBorionVersionBadge==='function')hideBorionVersionBadge();
  },

  async runForegroundConfirmedSave(options={}){
    const source=String(options.source||'user_save');
    const label=String(options.label||'Salvando no Google Drive…');
    // V6.46.35 — integrações automáticas e ações da tela de Integrações usam a
    // mesma confirmação estrita, porém sem cobrir a interface. O usuário continua
    // navegando enquanto a operação entra na fila, é protegida no journal e depois
    // consolidada no current.json. Até o salvamento manual usa somente o indicador
    // pequeno no topo, sem camada de tela cheia.
    const nonBlocking=options.nonBlocking===true;
    if(nonBlocking)this._nonBlockingSaveDepth=Math.max(0,Number(this._nonBlockingSaveDepth)||0)+1;
    const foregroundToken=nonBlocking?null:this.beginForegroundSave(label,source);
    const criticalToken=this.beginCriticalSave(source);
    let keepError=false;
    const report=(title,detail,state='busy')=>{
      if(nonBlocking)this._showBackgroundSavePill(title,detail,state);
      else this.updateForegroundSave(title,detail,state);
    };
    try{
      if(!this.isConnected()||!this.currentFileId)throw new Error('O Google Drive não está conectado ao arquivo current.json.');
      if(!navigator.onLine)throw new Error('Sem internet. Conecte o dispositivo para confirmar o salvamento.');
      report(label,'Preparando e protegendo a alteração no Google Drive…','busy');
      // Sempre registra ESTA alteração na fila, mesmo quando já existe um commit
      // anterior em andamento. queueSave() marca dirty/revisão e requestStrictCommit()
      // apenas entra na mesma Promise serializada. Assim uma configuração aplicada
      // enquanto outro salvamento termina nunca é considerada salva pelo commit velho.
      let ok=await this.queueSave({source});
      const deadline=Date.now()+Math.max(30000,Number(options.timeoutMs)||90000);
      let attempt=0;
      while((ok!==true||!this._strictCommitIsFullyConfirmed())&&Date.now()<deadline){
        if(this.authRequired)break;
        attempt++;
        report(label,'Confirmando o current.json… tentativa '+attempt,'busy');
        await new Promise(resolve=>setTimeout(resolve,Math.min(1500,250*attempt)));
        if(this.hasPersistedConsolidation())ok=await this.syncNow({source:source+'_consolidation',consolidationOnly:true});
        else if(this.dirty||this.hasPersistedPending())ok=await this.requestStrictCommit(source+'_retry');
        else ok=this._strictCommitIsFullyConfirmed();
      }
      if(ok!==true||!this._strictCommitIsFullyConfirmed())throw new Error(this.lastSyncError||'O Google Drive ainda não confirmou o salvamento.');
      this._hideStrictRecoveryOverlay();
      report('Salvo no Google Drive','Confirmação concluída com sucesso.','success');
      if(nonBlocking)this._hideBackgroundSavePill(650);
      else await new Promise(resolve=>setTimeout(resolve,280));
      return true;
    }catch(error){
      this.lastSyncError=String(error&&error.message||error||'Falha ao confirmar no Google Drive.');
      this.authRequired=this._isAuthError(error);
      if(nonBlocking){
        // Importação/remoção automática nunca toma a tela inteira. A pendência fica
        // visível no selo discreto e no status da nuvem; o journal/retry continua
        // ativo. Até autenticação/offline preservam a tela atual para a pessoa poder
        // concluir o que estava fazendo e reconectar pelo status quando necessário.
        keepError=false;
        this._hideStrictRecoveryOverlay();
        this._deferStrictRetry(source+'_background');
        const detail=this.authRequired
          ?'A sincronização ficou pendente. Toque no status do Drive para reconectar.'
          :(!navigator.onLine?'Sem internet. A sincronização continuará quando a conexão voltar.':'O Drive demorou; o Borion continuará tentando em segundo plano.');
        this._showBackgroundSavePill('Sincronização pendente',detail,'warning');
        this._hideBackgroundSavePill(3500);
      }else if(this.authRequired||!navigator.onLine){
        keepError=true;
        this._showStrictRecoveryOverlay(this.lastSyncError);
      }else{
        keepError=false;
        this._hideStrictRecoveryOverlay();
        this._deferStrictRetry(source+'_foreground');
        if(typeof toast==='function')toast('O Drive demorou para confirmar. O Borion continuará tentando sem fechar esta tela.');
      }
      return false;
    }finally{
      this.endCriticalSave(criticalToken);
      if(foregroundToken)this.endForegroundSave(foregroundToken,{keepError});
      if(nonBlocking)this._nonBlockingSaveDepth=Math.max(0,(Number(this._nonBlockingSaveDepth)||0)-1);
    }
  },

  async waitForCriticalSaveReady(timeoutMs=30000){
    const started=Date.now();
    while(this._syncInFlight||this._forceSavePromise||this._strictCommitPromise||this._liveCheckInFlight||this._autosaveInFlight){
      if(Date.now()-started>=timeoutMs)return false;
      await new Promise(resolve=>setTimeout(resolve,40));
    }
    return true;
  },

  isStrictCloudReady(){return !!(this._isStrictMode()&&this.isConnected()&&this.currentFileId&&navigator.onLine&&!this.authRequired&&this.hasUsableToken());},

  _strictStatusElement(){return typeof document!=='undefined'?document.getElementById('gdrive_strict_status'):null;},

  _showStrictSaving(){
    // Salvamento estrito continua ativo, mas nunca bloqueia a interface.
    // Remove inclusive uma sobreposição antiga que ainda possa estar no DOM.
    if(typeof document==='undefined')return;
    const overlay=document.getElementById('borion_strict_saving_overlay');
    if(overlay)overlay.remove();
    this._strictOverlay=null;
  },

  _hideStrictSaving(){
    const overlay=typeof document!=='undefined'?document.getElementById('borion_strict_saving_overlay'):null;
    if(overlay)overlay.remove();this._strictOverlay=null;
  },

  _isRecoverableSaveLock(source,message=''){
    const src=String(source||'');
    if(this.authRequired||!navigator.onLine||this._isFatalStrictError(message))return false;
    if(/sess[aã]o|login|autentica|token|oauth/i.test(String(message||'')))return false;
    return /^(commit_sync_fail|commit_catch|record_sync_failure|integration_|interop_|foreground_|retry_|strict_)/.test(src);
  },

  _deferStrictRetry(source='recoverable_save'){
    this.dirty=true;
    if(!this._strictFailureSince)this._strictFailureSince=Date.now();
    this._showBackgroundSavePill('Salvamento pendente','O Drive demorou; tentando confirmar novamente…','warning');
    this._refreshStatusUI();
    this._scheduleRetry(1200);
    if(window.console&&console.warn)console.warn('[BORION][STRICT_RETRY] origem='+source+' — tela preservada; nova confirmação agendada.');
  },

  lockStrictCloud(message,payload=null,source=''){
    if(!this._isStrictMode())return false;
    // Durante o popup do Google, Chrome dispara focus/visibilitychange antes do
    // callback OAuth terminar. Re-renderizar o Gate nesse intervalo recriava a
    // mesma tela e podia prender o usuário num loop de reconexão.
    if(this.isAuthFlowInProgress()){
      const status=this._strictStatusElement();
      if(status&&message)status.textContent='Aguardando a confirmação do Google...';
      return false;
    }
    // V6.46.23 — registra no console qual gatilho chamou o bloqueio (pointerdown,
    // watchdog, focus, etc.). A mensagem mostrada pra pessoa é sempre a mesma
    // ("sessão expirada"/"precisa confirmar"), então sem isso não dava pra saber
    // OLHANDO A TELA qual dos vários pontos do código disparou o travamento.
    if(window.console&&console.warn)console.warn('[BORION][STRICT_LOCK] origem='+(source||'desconhecida')+' authRequiredAntes='+this.authRequired+' msg='+String(message||''));
    this._lastLockSource=source||'';
    if(payload)this._strictPendingPayload=payload;
    // V6.46.35 — se o bloqueio foi disparado pela fila de uma integração em
    // segundo plano, autenticação/offline/atraso não podem cobrir a interface.
    // A pendência continua no journal/fila e o status da nuvem passa a indicar a
    // ação necessária. Erros de integridade continuam bloqueantes por segurança.
    const backgroundSource=/^(commit_|record_|integration_|interop_|foreground_|retry_|strict_)/.test(String(source||''));
    if(this.isNonBlockingSaveInProgress()&&backgroundSource&&!this._isFatalStrictError(message)){
      if(!navigator.onLine)this.authRequired=false;
      else if(/sess[aã]o|login|autentica|token|oauth/i.test(String(message||'')))this.authRequired=true;
      this.lastSyncError=String(message||'A sincronização da integração ficou pendente.');
      this._hideStrictSaving();
      this._hideStrictRecoveryOverlay();
      this._showBackgroundSavePill('Sincronização pendente',this.authRequired?'Toque no status do Drive para reconectar.':(!navigator.onLine?'Sem internet; o envio continuará quando a conexão voltar.':'O Drive demorou; tentando novamente em segundo plano.'),'warning');
      this._refreshStatusUI();
      this._scheduleRetry(this.authRequired?15000:1200);
      return false;
    }
    // V6.46.33 — uma falha transitória de commit não desmonta nem cobre o app.
    // A alteração permanece pendente e a fila força nova confirmação no Drive.
    // Somente autenticação expirada, offline real ou integridade suspeita exigem
    // um aviso acionável, mas nunca o bloqueio da interface.
    if(this._isRecoverableSaveLock(source,message)){
      this.lastSyncError=String(message||'O Google Drive ainda não confirmou a operação.');
      this._deferStrictRetry(source||'recoverable_save');
      return false;
    }
    if(!navigator.onLine)this.authRequired=false;
    else if(/sess[aã]o|login|autentica|token|oauth/i.test(String(message||'')))this.authRequired=true;
    this.lastSyncError=String(message||(!navigator.onLine?'Sem internet. O salvamento ficou pendente e será retomado quando a conexão voltar.':'O Google Drive não confirmou a operação; a alteração continua pendente.'));
    this._hideStrictSaving();
    if(typeof document==='undefined')return false;
    // V6.46.33 — com um perfil já aberto, falhas de salvar/sincronizar não
    // destroem mais o DOM do aplicativo nem devolvem a pessoa para a tela de
    // entrada. A alteração continua pendente e uma camada recuperável oferece
    // retry/relogin mantendo exatamente a tela em que o usuário estava.
    const hasOpenProfile=!!(typeof S!=='undefined'&&S&&S.currentProfile&&S.data);
    const hasMountedShell=!!(typeof document!=='undefined'&&document.querySelector('.shell,#view-root'));
    // V6.46.33 — o teste não depende somente de S.currentProfile. Durante uma
    // aplicação/merge remoto o estado pode estar sendo reatribuído por milissegundos,
    // mas o shell ainda está aberto. Nesse intervalo nunca substituímos #root.
    if(hasOpenProfile||hasMountedShell||this._appHasOpened){
      this._appHasOpened=true;
      this._showStrictRecoveryOverlay(this.lastSyncError);
      return false;
    }
    const root=document.getElementById('root');if(!root)return false;
    const online=!!navigator.onLine;
    // V7.11.8 — antes esta tela virava "Reconectar Google"/"Confirmação pendente
    // no Drive", cada uma com botões próprios (Entrar novamente, Voltar pro login,
    // Escolher pasta) — era exatamente o "monte de tela" que prendia a pessoa indo
    // de uma variante pra outra. Sem perfil aberto ainda, não tem nada a proteger:
    // cai direto na tela de login normal, com o motivo escrito ali e o link de
    // limpar cache sempre visível — ver CloudAuth.showFailure.
    const folderAmbiguous=/Foram encontradas (mais de uma pasta|v[aá]rias bases antigas) do Borion/i.test(String(this.lastSyncError||''));
    const failureMessage=online?String(this.lastSyncError||'A sessão do Google precisa ser confirmada antes de usar o app.'):'Você está sem internet no momento. Reconecte e tente novamente.';
    if(window.CloudAuth&&typeof CloudAuth.showFailure==='function'){CloudAuth.showFailure(failureMessage,{folderAmbiguous});return false;}
    if(typeof renderGoogleDriveReconnect==='function')renderGoogleDriveReconnect(failureMessage,{});
    return false;
  },

  async retryStrictCloud(){
    const button=typeof document!=='undefined'?document.getElementById('gdrive_strict_reconnect'):null;
    const status=this._strictStatusElement();
    if(!navigator.onLine){if(status)status.textContent='Ainda sem internet. Conecte o dispositivo e tente novamente.';return false;}
    if(!this.hasUsableToken()){this.authRequired=true;return this.reconnectStrictCloud();}
    if(button){button.disabled=true;button.textContent='Confirmando no Drive...';}
    // V6.46.26 — antes, um "Failed to fetch" passageiro (rede instável, celular
    // trocando de wifi pra dados) já aparecia direto como falha definitiva, exigindo
    // a pessoa clicar em "Tentar salvar novamente" de novo manualmente. Agora esse
    // tipo específico de erro ganha até 2 tentativas silenciosas antes de mostrar
    // qualquer falha — erro real de sessão/Drive continua indo direto pra tela de
    // falha, sem atraso.
    const maxTransientRetries=2;
    for(let attempt=0;;attempt++){
      try{
        const ok=await this.resumePendingSync('strict_manual_retry');
        if(ok!==true&&(this.dirty||this.hasPersistedConsolidation()))throw new Error(this.lastSyncError||'O Google Drive ainda não confirmou a operação.');
        this.authRequired=false;this.lastSyncError='';this._strictPendingPayload=null;
        this._hideStrictRecoveryOverlay();this._hideForegroundSaveOverlay();
        await this._resumeGateAfterRecovery();
        this._refreshStatusUI();return true;
      }catch(e){
        const isAuth=this._isAuthError(e);
        if(!isAuth&&navigator.onLine&&attempt<maxTransientRetries&&this._looksLikeTransientNetworkError(e&&e.message||e)){
          if(status)status.textContent='Rede instável, tentando de novo...';
          await new Promise(resolve=>setTimeout(resolve,1000*(attempt+1)));
          continue;
        }
        this.authRequired=isAuth;this.lastSyncError=String(e&&e.message||e);
        if(this.authRequired)return this.reconnectStrictCloud();
        if(status)status.textContent=this.lastSyncError;
        if(button){button.disabled=false;button.textContent='Tentar salvar novamente';}
        return false;
      }
    }
  },

  async reconnectStrictCloud(){
    if(this._strictReconnectPromise)return this._strictReconnectPromise;
    this._strictReconnectInProgress=true;
    this._strictReconnectPromise=(async()=>{
      const button=typeof document!=='undefined'?document.getElementById('gdrive_strict_reconnect'):null;
      const status=this._strictStatusElement();
      if(!navigator.onLine){if(status)status.textContent='Ainda sem internet. Conecte o dispositivo e tente novamente.';return false;}
      if(button){button.disabled=true;button.textContent='Confirmando conta...';}
      const previousSub=GoogleDriveAuth.user&&GoogleDriveAuth.user.sub;
      try{
        if(status)status.textContent='Aguardando a confirmação do Google...';
        await GoogleDriveAuth.login(true);
        if(previousSub&&GoogleDriveAuth.user&&GoogleDriveAuth.user.sub!==previousSub)throw Object.assign(new Error('Use a mesma conta Google que já está vinculada a esta pasta.'),{code:'AUTH_WRONG_ACCOUNT'});

        // Confirma a pasta e o current.json com o token recém-renovado antes de
        // liberar o aplicativo. Isso impede falso positivo de login concluído.
        if(!this.folderId&&GoogleDriveAuth.user&&GoogleDriveAuth.user.sub){
          this.folderId=gdriveReadFolderId(GoogleDriveAuth.user.sub);
        }
        // V7.11.7 — antes, se este navegador não tinha a pasta vinculada localmente
        // (Firefox separado, PWA reinstalado, "Limpar tudo" usado antes), reconectar
        // simplesmente FALHAVA com uma mensagem mandando "entrar pela tela inicial" —
        // uma tela que os próprios guards de proteção impediam de alcançar, prendendo
        // a pessoa num loop sem saída. Agora, sem pasta local, reconectar tenta a
        // mesma resolução automática do primeiro login (com a escolha automática
        // entre pastas candidatas da v7.11.6) antes de desistir.
        if(!this.folderId){
          if(status)status.textContent='Localizando sua pasta do Borion no Drive...';
          const auto=await gdriveResolveFolderAuto();
          if(!auto||!auto.id)throw Object.assign(new Error('Não foi possível confirmar automaticamente a pasta do Borion.'),{code:'DRIVE_FOLDER_AUTO_FAILED'});
          this.folderId=auto.id;
          this.folderName=auto.name||this.folderName||null;
          gdriveWriteFolderId(GoogleDriveAuth.user.sub,this.folderId);
          this.currentFileId=null;this.currentFileMeta=null;
        }
        if(!this.folderId)throw new Error('A pasta do Borion não está vinculada neste navegador. Entre novamente pela tela inicial e selecione a pasta correta.');
        if(!this.currentFileId){
          const currentMeta=await this._resolveCurrentFile();
          if(!currentMeta)throw new Error('Não foi possível localizar o arquivo current.json da pasta vinculada.');
          this.currentFileId=currentMeta.id;
          this.currentFileMeta=currentMeta;
        }else{
          const currentMeta=await GoogleDriveFS.getFileMeta(this.currentFileId);
          if(!currentMeta||currentMeta.trashed)throw new Error('O arquivo current.json vinculado não está disponível.');
          this.currentFileMeta=currentMeta;
          gdriveWriteCurrentFileCache(this.folderId,currentMeta);
        }

        this.authRequired=false;
        this.lastSyncError='';
        if(this._strictPendingPayload){
          if(status)status.textContent='Login confirmado. Salvando a alteração pendente no Drive...';
          const payload=this._strictPendingPayload;
          const ok=await this.forceSyncNow({payload,reason:'strict_reconnect'});
          if(ok!==true)throw new Error('O Google Drive não confirmou a alteração pendente.');
          this._strictPendingPayload=null;
        }
        this.startStrictAuthWatchdog();
        this._hideStrictRecoveryOverlay();this._hideForegroundSaveOverlay();
        await this._resumeGateAfterRecovery();
        this._refreshStatusUI();
        return true;
      }catch(e){
        // V6.46.23 — antes, QUALQUER falha aqui (mesmo sem nenhuma relação com login/
        // token, como a pasta ainda não ter sido validada ou o current.json ainda não
        // ter sido encontrado logo após ganhar acesso a uma pasta compartilhada) forçava
        // authRequired=true e só oferecia "Entrar novamente com o Google" — obrigando
        // um novo popup de consentimento inteiro a cada tentativa, mesmo que o login em
        // si já tivesse acabado de funcionar segundos antes. Isso prendia a pessoa (ex:
        // um colaborador entrando pela primeira vez numa pasta recém-compartilhada) num
        // loop de "sessão expirada" que nunca se resolvia, porque o problema real nunca
        // era a sessão do Google. Agora só marca authRequired=true quando o erro É
        // mesmo de autenticação (via _isAuthError); qualquer outra falha libera um
        // "Tentar novamente" que reaproveita o token que acabou de ser confirmado.
        const isAuth=this._isAuthError(e);
        this.authRequired=isAuth;
        this.lastSyncError=String(e&&e.message||e);
        const liveStatus=this._strictStatusElement()||status;
        const liveButton=typeof document!=='undefined'?document.getElementById('gdrive_strict_reconnect')||button:null;
        if(liveStatus)liveStatus.textContent=this.lastSyncError;
        if(liveButton){liveButton.disabled=false;liveButton.textContent=isAuth?'Entrar novamente com o Google':'Tentar novamente';}
        return false;
      }
    })();
    try{return await this._strictReconnectPromise;}
    finally{
      this._strictReconnectPromise=null;
      this._strictReconnectInProgress=false;
    }
  },

  startStrictAuthWatchdog(){
    if(!this._isStrictMode())return;
    if(this._strictAuthTimer)clearInterval(this._strictAuthTimer);
    this._strictAuthTimer=setInterval(async()=>{
      if(this._watchdogCheckInFlight||!this._isStrictMode()||document.visibilityState==='hidden'||this.isAuthFlowInProgress()||this.isCriticalSaveInProgress())return;
      if(this.isStrictCloudReady()||this._syncInFlight||this._strictCommitPromise)return;
      this._watchdogCheckInFlight=true;
      try{
        // Token perto do vencimento não é sessão expirada. Primeiro tenta renovar
        // silenciosamente; só pede login quando o Google realmente exigir interação.
        if(navigator.onLine&&this.isConnected()&&!this.authRequired){
          try{await GoogleDriveAuth.ensureFreshToken(false);}catch(e){this.authRequired=this._isAuthError(e);this.lastSyncError=String(e&&e.message||e);}
        }
        if(this.isStrictCloudReady())return;
        if(!navigator.onLine)this.lockStrictCloud('Sem internet. Reconecte para continuar; o Borion não persiste dados financeiros localmente.',null,'watchdog_interval');
        else if(this.authRequired)this.lockStrictCloud('A sessão do Google expirou. Confirme o login para continuar.',null,'watchdog_interval');
        else this._deferStrictRetry('watchdog_retry');
      }finally{this._watchdogCheckInFlight=false;}
    },10000);
  },

  // V6.46.33 — o clique em configurações críticas (especialmente a data de corte)
  // pode acontecer enquanto uma sincronização automática ou uma consolidação antiga
  // ainda está em trânsito. Antes, forceSyncNow() devolvia false nesse caso e o fluxo
  // estrito interpretava a corrida como falha real do Drive, bloqueando a tela
  // imediatamente. Estes helpers serializam a tubulação e só tratam como erro aquilo
  // que continua falhando depois de a operação concorrente terminar.
  async _waitForStrictPipelineIdle(timeoutMs=30000){
    const started=Date.now();
    while(this._syncInFlight||this._forceSavePromise||this._liveCheckInFlight||this._autosaveInFlight){
      if(Date.now()-started>=timeoutMs)return false;
      await new Promise(resolve=>setTimeout(resolve,40));
    }
    return true;
  },

  _strictCommitIsFullyConfirmed(){
    return !!(!this.dirty&&!this.hasPersistedPending()&&!this.hasPersistedConsolidation()&&!this._syncInFlight&&!this._forceSavePromise&&!this.authRequired);
  },

  async _confirmStrictPayload(payload,source='change'){
    // V6.46.33 — uma confirmação real pode levar mais que alguns segundos no
    // celular. O fluxo agora insiste por até 2 minutos, sempre na mesma fila,
    // sem interpretar atraso/429/5xx/consistência eventual como logout.
    const deadline=Date.now()+120000;
    let attempt=0;
    let latestPayload=payload;
    while(Date.now()<deadline){
      if(!this.isStrictCloudReady()){
        if(navigator.onLine&&!this.authRequired&&this.isConnected()){
          try{await GoogleDriveAuth.ensureFreshToken(false);}catch(e){this.authRequired=this._isAuthError(e);this.lastSyncError=String(e&&e.message||e);}
        }
        if(!this.isStrictCloudReady())return false;
      }

      const idle=await this._waitForStrictPipelineIdle(Math.max(1000,Math.min(30000,deadline-Date.now())));
      if(!idle){
        attempt++;
        this._showBackgroundSavePill('Salvando no Google Drive','Aguardando outra sincronização terminar…','busy');
        await new Promise(resolve=>setTimeout(resolve,Math.min(1200,120+attempt*70)));
        continue;
      }

      if(this.hasPersistedConsolidation()){
        const consolidated=await this.syncNow({source:'strict_'+source+'_consolidation',consolidationOnly:true});
        latestPayload=null;
        if(consolidated===true&&this._strictCommitIsFullyConfirmed())return true;
        if(this.authRequired||!navigator.onLine||this._isFatalStrictError(this.lastSyncError))return false;
        attempt++;
        this._showBackgroundSavePill('Confirmando no Google Drive','Consolidando o snapshot… tentativa '+attempt,'busy');
        await new Promise(resolve=>setTimeout(resolve,Math.min(1800,250+attempt*120)));
        continue;
      }

      if(!this.dirty&&!this.hasPersistedPending()&&!this.hasPersistedConsolidation())return true;

      /* V7.10.4 — o payload recebido de requestStrictCommit() já acabou de ser
         construído. A versão anterior descartava esse trabalho e montava o current
         inteiro DE NOVO antes da primeira chamada de rede. Reutiliza a primeira foto;
         só reconstrói nas tentativas seguintes, quando pode ter chegado edição nova. */
      if(!latestPayload){
        try{latestPayload=await buildFullBackupPayload();}
        catch(e){this.lastSyncError='Não foi possível preparar os dados para o Google Drive: '+String(e&&e.message||e);return false;}
      }

      const payloadForAttempt=latestPayload;
      latestPayload=null;
      const ok=await this.syncNow({source:'strict_'+source,payloadOverride:payloadForAttempt,force:false});
      if(ok===true&&this._strictCommitIsFullyConfirmed())return true;
      if(this.authRequired||!navigator.onLine||this._isFatalStrictError(this.lastSyncError))return false;

      attempt++;
      this._showBackgroundSavePill('Confirmando no Google Drive','O Drive ainda está processando… tentativa '+attempt,'busy');
      await new Promise(resolve=>setTimeout(resolve,Math.min(1800,250+attempt*120)));
    }
    this.lastSyncError=this.lastSyncError||'O Google Drive não concluiu a confirmação dentro de 2 minutos. A alteração continua pendente e será tentada novamente.';
    return false;
  },

  requestStrictCommit(source='change'){
    if(!this._isStrictMode())return null;
    this._strictCommitAgain=true;
    if(this._strictCommitPromise)return this._strictCommitPromise;
    this._strictCommitPromise=(async()=>{
      let lastResult=false;
      try{
        do{
          this._strictCommitAgain=false;
          let payload=null;
          try{payload=await buildFullBackupPayload();}
          catch(e){
            this.lastSyncError='Não foi possível preparar os dados para o Google Drive: '+String(e&&e.message||e);
            this.lockStrictCloud(this.lastSyncError,null,'commit_payload_build_fail');
            return false;
          }
          this._strictPendingPayload=payload;

          if(!this.isStrictCloudReady()&&navigator.onLine&&this.isConnected()&&!this.authRequired){
            try{await GoogleDriveAuth.ensureFreshToken(false);}catch(e){this.authRequired=this._isAuthError(e);this.lastSyncError=String(e&&e.message||e);}
          }
          if(!this.isStrictCloudReady()){
            if(this.authRequired||!navigator.onLine){
              this.lockStrictCloud(!navigator.onLine?'Sem internet. Reconecte para continuar. Nenhuma nova alteração será aceita offline.':'A sessão do Google expirou antes do salvamento. Entre novamente para confirmar a alteração.',payload,'commit_not_ready');
            }else this._deferStrictRetry('commit_not_ready');
            return false;
          }

          this._showStrictSaving();
          const ok=await this._confirmStrictPayload(payload,source);
          if(ok!==true){
            // Alterações que chegaram durante o mesmo commit são drenadas na mesma
            // Promise. Não são falha e não criam uma segunda sincronização paralela.
            const newerChangeWaiting=!!this._strictCommitAgain&&this.isStrictCloudReady()&&!this.authRequired;
            if(newerChangeWaiting){lastResult=true;continue;}

            if(this.authRequired||!navigator.onLine||this._isFatalStrictError(this.lastSyncError)){
              this.lockStrictCloud(this.authRequired?'A sessão do Google expirou durante o salvamento. Entre novamente para concluir.':(!navigator.onLine?'Sem internet. Reconecte para continuar; o Borion não persiste dados financeiros localmente.':this.lastSyncError),payload,'commit_sync_fail');
            }else{
              this.lastSyncError=this.lastSyncError||'O Google Drive ainda não confirmou o salvamento.';
              this._deferStrictRetry('commit_sync_fail');
            }
            return false;
          }

          this._strictPendingPayload=null;
          this._hideStrictSaving();
          lastResult=true;
        }while(this._strictCommitAgain);
        return lastResult;
      }catch(e){
        this.lastSyncError='Falha ao confirmar o salvamento no Google Drive: '+String(e&&e.message||e);
        this.authRequired=this._isAuthError(e);
        if(this.authRequired||!navigator.onLine||this._isFatalStrictError(e))this.lockStrictCloud(this.lastSyncError,this._strictPendingPayload,'commit_catch');
        else this._deferStrictRetry('commit_catch');
        return false;
      }finally{this._strictCommitPromise=null;}
    })();
    return this._strictCommitPromise;
  },

  // V6.46.33 — configurações críticas da integração já passam primeiro por
  // saveProfileData(), que chama queueSave() e inicia o commit estrito. O código
  // antigo chamava forceSyncNow() logo em seguida, criando uma segunda revisão no
  // meio da consolidação da primeira. Isso fazia um salvamento válido parecer uma
  // alteração concorrente e abria a tela de falha ao confirmar a data de corte.
  // Este ponto de entrada apenas aguarda o commit que já existe; só inicia um novo
  // quando realmente não há nenhum em andamento.
  joinOrRequestStrictCommit(source='change'){
    if(!this._isStrictMode())return null;
    if(this._strictCommitPromise)return this._strictCommitPromise;
    return this.requestStrictCommit(source);
  },

  async _refreshPendingQueueCount(){
    if(!window.BorionDurableQueue||typeof BorionDurableQueue.pendingOnly!=='function')return this._pendingQueueCount||0;
    try{this._pendingQueueCount=(await BorionDurableQueue.pendingOnly()).length;}catch(e){}
    this._refreshStatusUI();
    return this._pendingQueueCount||0;
  },

  _refreshStatusUI(){
    if(typeof document==='undefined'||typeof document.getElementById!=='function')return;
    const el=document.getElementById('cloud_status_badge');if(!el||!this.isConnected())return;
    el.onclick=()=>this.handleStatusClick();
    const state=(window.BorionSyncState&&BorionSyncState.current)||'';
    if(this.blockedSuspicious){el.className='cloud-status offline';el.textContent='Salvamento bloqueado — ver';el.title=this.blockedSuspicious;return;}
    if(this.pendingMergeConflicts&&this.pendingMergeConflicts.length&&!this.dirty&&!this._syncInFlight){el.className='cloud-status offline';el.textContent='Conflito precisa de revisão';el.title=this.pendingMergeConflicts.length+' conflito(s) preservado(s) para revisão.';return;}
    if(state==='RECOVERY'||state==='JOURNAL_ERROR'){el.className='cloud-status offline';el.textContent=state==='RECOVERY'?'Modo de recuperação':'Erro no journal';el.title=this.lastSyncError||'O último snapshot válido foi preservado.';return;}
    if(this.authRequired||state==='AUTH_REQUIRED'){el.className='cloud-status offline';el.textContent='Google Drive — reconectar';el.title=this.lastSyncError||'Autenticação necessária.';return;}
    if(!navigator.onLine||state==='OFFLINE_PENDING'){el.className='cloud-status offline';el.textContent=this._isStrictMode()?'Internet necessária':'Salvo neste dispositivo';el.title=this._isStrictMode()?'O Borion está bloqueado: este modo depende 100% do Google Drive.':'Offline. A alteração está preservada localmente e será enviada quando a internet voltar.';return;}
    if((window.RemoteUpdateQueue&&RemoteUpdateQueue.hasPending())||state==='REMOTE_CHANGED'){el.className='cloud-status syncing';el.textContent='Aguardando finalizar edição';el.title='Atualização recebida e validada; será aplicada assim que o formulário em edição for finalizado.';return;}
    if(state==='PROTECTING_DRIVE'){el.className='cloud-status syncing';el.textContent='Protegendo alteração no Drive';el.title='Criando a operação imutável no Google Drive.';return;}
    if(state==='DRIVE_PROTECTED'||this.hasPersistedConsolidation()){el.className='cloud-status syncing';el.textContent='Alteração protegida no Drive';el.title='A operação existe no Drive, mas o snapshot ainda precisa ser consolidado.';return;}
    if(state==='MERGING'){el.className='cloud-status syncing';el.textContent='Consolidando dados';el.title='Aplicando operações ao snapshot e validando checksum.';return;}
    if(this.dirty||this._syncInFlight||this.hasPersistedPending()||state==='QUEUED'){const n=this._pendingQueueCount||1;el.className='cloud-status syncing';el.textContent=n===1?'1 alteração pendente':n+' alterações pendentes';el.title='Alteração mantida nesta tela; '+n+' alteração(ões) aguardando proteção e confirmação no Drive.';return;}
    if(this.lastSyncError){el.className='cloud-status offline';el.textContent='Erro de sincronização';el.title=this.lastSyncError;return;}
    el.className='cloud-status local';el.textContent='Sincronizado agora';el.title='Snapshot consolidado, relido e validado'+(this.lastSyncAt?' às '+new Date(this.lastSyncAt).toLocaleTimeString('pt-BR'):'')+(this._lastSyncDurationMs?' em '+Math.round(this._lastSyncDurationMs)+' ms':'')+'.';
  },

  _clearRetry(){
    if(this.syncRetryTimer){ clearTimeout(this.syncRetryTimer); this.syncRetryTimer=null; }
    this.syncRetryAttempt=0;
  },

  _scheduleRetry(delayOverride){
    if(!this.isConnected() || (!this.dirty&&!this.hasPersistedConsolidation()) || this.conflict || this.blockedSuspicious) return;
    if(this.syncRetryTimer) return;
    const delay = Number.isFinite(delayOverride)
      ? Math.max(500, delayOverride)
      : Math.min(30000, 1200 * Math.pow(1.7, Math.min(this.syncRetryAttempt, 7)));
    this.syncRetryAttempt++;
    this.syncRetryTimer=setTimeout(()=>{
      this.syncRetryTimer=null;
      if(!(this.dirty||this.hasPersistedConsolidation()))return;
      // No modo estrito, todo retry volta pela mesma fila serializada. Chamar
      // syncNow solto podia concorrer com um commit já aberto e gerar falso erro.
      if(this._isStrictMode())this.requestStrictCommit('retry_timer');
      else this.syncNow({source:'retry'});
    }, delay);
  },

  _recordSyncFailure(error, options={}){
    const msg = String((error && error.message) || error || 'Falha desconhecida ao acessar o Google Drive.');
    this.lastSyncError = msg;
    this.authRequired = this._isAuthError(error);
    this.dirty = true;
    this._refreshStatusUI();
    this._scheduleRetry(this.authRequired ? 15000 : undefined);
    const now=Date.now();
    if(!options.silent && now-this._lastFailureToastAt>12000){
      this._lastFailureToastAt=now;
      if(this._isStrictMode()){
        if(this.authRequired||!navigator.onLine){
          this.lockStrictCloud((this.authRequired?'A conexão com o Google expirou. ':'Sem internet. ')+'Confirme a conexão para concluir o salvamento.',null,'record_sync_failure');
        }else{
          this._deferStrictRetry('record_sync_failure');
          toast('O Drive demorou para confirmar. O Borion continuará tentando sem fechar esta tela.');
        }
      }else toast((this.authRequired?'A conexão com o Google expirou. Toque no selo para reconectar. ':'Não foi possível confirmar no Google Drive. ')+'Os dados continuam salvos neste dispositivo.');
    }
  },

  _recordSyncSuccess(){
    this.lastSyncAt=Date.now();
    if(this._lastSyncStartedAt)this._lastSyncDurationMs=Math.max(0,Date.now()-this._lastSyncStartedAt);
    if(typeof this.boostLivePolling==='function')this.boostLivePolling();
    this.lastSyncError='';
    this.authRequired=false;
    this._strictFailureSince=0;
    this._hideStrictRecoveryOverlay();
    this._showBackgroundSavePill('Salvo no Google Drive','Confirmação concluída.','success');
    this._hideBackgroundSavePill(650);
    this._clearRetry();
    const fullyConfirmed=!this.dirty&&!this._syncAgain&&!this.hasPersistedPending()&&!this.hasPersistedConsolidation();
    if(fullyConfirmed&&S&&S.currentProfile&&typeof clearExitSavePending==='function')clearExitSavePending(S.currentProfile.id);
    if(fullyConfirmed&&window.BorionStrictPendingRecovery)BorionStrictPendingRecovery.clear(this.folderId);
    this._refreshStatusUI();
  },

  async resumePendingSync(source='resume'){
    if(!this.isConnected()) return false;
    if(this.isCriticalSaveInProgress()&&/^(focus|visibility|online|multitab_|live_|autosave)/.test(String(source||''))){
      this._scheduleRetry(300);
      return {deferred:true,synced:false};
    }
    if(window.BorionMultiTab640&&!BorionMultiTab640.isLeader()){BorionMultiTab640.requestSync({folderId:this.folderId,source});return {delegated:true,synced:false};}
    if(this.hasPersistedPending()) this.dirty=true;
    if(!this.dirty&&this.hasPersistedConsolidation()) return await this.syncNow({source,consolidationOnly:true});
    if(!this.dirty){
      this._refreshStatusUI();
      return await this.checkForRemoteUpdate();
    }
    if(!navigator.onLine){
      this.lastSyncError=this._isStrictMode()?'Sem internet. O Borion está bloqueado até o Google Drive voltar.':'Sem internet. A alteração está salva somente neste dispositivo por enquanto.';
      this.authRequired=false;
      this._refreshStatusUI();
      this._scheduleRetry(5000);
      return false;
    }
    return await this.syncNow({source});
  },

  async handleStatusClick(){
    if(this.blockedSuspicious){ await this.reload(); return false; }
    const foregroundToken=this.beginForegroundSave('Sincronizando com o Google Drive…','status_sync');
    const criticalToken=this.beginCriticalSave('status_sync');
    let keepError=false;
    try{
    if(this.pendingMergeConflicts && this.pendingMergeConflicts.length && !this.dirty){
      // V6.40 — item 24: nenhum dado é apagado por clicar aqui. Isto só
      // mostra um resumo dos campos em conflito (as duas versões já foram
      // preservadas pelo merge) e limpa o indicador visual — uma tela de
      // revisão completa (aceitar local/remoto/duplicar) fica para uma
      // próxima entrega; por enquanto, a revisão manual do current.json e do
      // registro em __syncMeta.conflicts (por perfil) mostra os valores.
      const summary = this.pendingMergeConflicts.slice(0,5).map(c=>{
        if(c.kind==='field_conflict') return `${c.collection}#${c.id}.${c.field}`;
        return `${c.collection}#${c.id} (${c.kind})`;
      }).join(', ');
      toast('Conflito(s) de sincronização preservados sem perda de dados: '+summary+(this.pendingMergeConflicts.length>5?'…':'')+'. Detalhes completos em cada perfil, dataByProfile.<perfil>.__syncMeta.conflicts.');
      this.pendingMergeConflicts = [];
      this._refreshStatusUI();
      return true;
    }
      if(this.authRequired){
        const previousSub=GoogleDriveAuth.user && GoogleDriveAuth.user.sub;
        await GoogleDriveAuth.login(true);
        if(previousSub && GoogleDriveAuth.user && GoogleDriveAuth.user.sub!==previousSub){
          throw new Error('Reconecte usando a mesma conta Google que já estava vinculada a esta pasta.');
        }
        this.lastSyncError=''; this.authRequired=false;
      }
      const ok=await this.resumePendingSync('status_click');
      if(ok || !this.dirty) toast('Google Drive sincronizado e confirmado.');
      return !!ok;
    }catch(e){
      keepError=true;
      this._recordSyncFailure(e);
      return false;
    }finally{
      this.endCriticalSave(criticalToken);
      this.endForegroundSave(foregroundToken,{keepError});
    }
  },

  /* V7.8.1 — troca manual de pasta. A resolução automática cobre o dia a dia;
     isto existe pra quando a pessoa REALMENTE quer apontar pra outra pasta
     (ex: uma pasta compartilhada por outra conta). */
  async relinkFolder(){
    const folder=await openDriveFolderPicker();
    const sub=GoogleDriveAuth.user&&GoogleDriveAuth.user.sub;
    if(!folder||!folder.id)throw new Error('Nenhuma pasta selecionada.');
    if(sub)gdriveWriteFolderId(sub,folder.id);
    await gdriveStampFolderTag(folder.id);
    if(typeof toast==='function')toast('Pasta alterada para \"'+(folder.name||folder.displayName||'')+'\". Recarregando…');
    setTimeout(()=>location.reload(),700);
    return folder.id;
  },

  async getValidatedFolderMeta(folderId){
    try{
      const meta=await GoogleDriveFS.getFileMeta(folderId);
      if(!meta||!meta.id||meta.trashed||meta.mimeType!=='application/vnd.google-apps.folder')return {exists:false,meta:null};
      return {exists:true,meta};
    }catch(e){if(e&&e.status===404)return {exists:false,meta:null};throw e;}
  },

  async _resolveCurrentFile(options={}){
    if(window.BootProgress)BootProgress.setStage('current_meta');
    if(window.BorionPerf)BorionPerf.startStage('current_file_lookup');
    const cached=options.ignoreCache?null:gdriveReadCurrentFileCache(this.folderId);
    if(cached&&cached.fileId){
      const confirmedAt=Date.parse(cached.confirmedAt||'')||0;
      const cacheFresh=confirmedAt>0&&(Date.now()-confirmedAt)<12*60*60*1000;
      if(cacheFresh){
        if(window.BorionPerf)BorionPerf.count('currentFileFastCacheHits',1);
        if(window.BorionPerf)BorionPerf.endStage('current_file_lookup',{cache:'fast-hit'});
        return {id:cached.fileId,name:cached.name||'current.json',modifiedTime:cached.modifiedTime||null,createdTime:cached.createdTime||null,size:Number(cached.size)||0,parents:Array.isArray(cached.parents)?cached.parents:undefined,mimeType:cached.mimeType||'application/json',__borionFastCache:true};
      }
      try{
        const meta=await GoogleDriveFS.getFileMeta(cached.fileId);
        const parentOk=!Array.isArray(meta.parents)||meta.parents.includes(this.folderId);
        if(meta&&meta.id&&meta.name==='current.json'&&!meta.trashed&&parentOk){
          if(window.BorionPerf)BorionPerf.count('currentFileCacheHits',1);
          gdriveWriteCurrentFileCache(this.folderId,meta);
          if(window.BorionPerf)BorionPerf.endStage('current_file_lookup',{cache:'hit'});
          return meta;
        }
        gdriveForgetCurrentFileCache(this.folderId);
      }catch(e){
        if(e&&e.status===404)gdriveForgetCurrentFileCache(this.folderId);
        else throw e;
      }
    }
    if(window.BorionPerf)BorionPerf.count('currentFileCacheMisses',1);
    const first=await GoogleDriveFS.findChild(this.folderId,'current.json');
    if(!first){if(window.BorionPerf)BorionPerf.endStage('current_file_lookup',{cache:'miss',empty:true});return null;}
    const files=(first.__borionMatches&&Array.isArray(first.__borionMatches))?first.__borionMatches:[first];
    const sorted=files.slice().sort((a,b)=>String(a.createdTime||'').localeCompare(String(b.createdTime||''))||String(a.id).localeCompare(String(b.id)));
    const canonical=sorted[0];
    if(sorted.length>1){
      console.warn('[BORION][DRIVE] múltiplos current.json detectados; seleção determinística preservou todos.',sorted.map(x=>({id:x.id,createdTime:x.createdTime})));
      if(window.BorionPerf)BorionPerf.event('duplicate_current_json',{count:sorted.length});
    }
    gdriveWriteCurrentFileCache(this.folderId,canonical);
    if(window.BorionPerf)BorionPerf.endStage('current_file_lookup',{cache:'miss',duplicates:Math.max(0,sorted.length-1)});
    return canonical;
  },

  _driveTrustMigrationMarker(vaultId,revision){
    return 'borion_drive_trust_migration_backup_v755_'+String(this.folderId||'')+'_'+String(vaultId||'')+'_'+String(revision||0);
  },

  async preserveLegacyEncryptedCurrent(rawText,fileMeta){
    let encrypted;
    try{encrypted=JSON.parse(String(rawText||''));}
    catch(error){throw Object.assign(new Error('Não foi possível preservar o JSON criptografado original antes da conversão.'),{code:'DRIVE_TRUST_BACKUP_INVALID',cause:error});}
    if(!BorionSecureVault.isEnvelope(encrypted)||encrypted.appId!=='borion-finance')return {notRequired:true};
    const marker=this._driveTrustMigrationMarker(encrypted.vaultId,encrypted.revision);
    try{
      const prior=JSON.parse(localStorage.getItem(marker)||'null');
      if(prior&&prior.fileId){
        const verified=await GoogleDriveFS.readRawJson(prior.fileId);
        if(BorionSecureVault.isEnvelope(verified)&&verified.appId==='borion-finance'&&verified.vaultId===encrypted.vaultId&&Number(verified.revision)===Number(encrypted.revision))return {alreadyDone:true,fileId:prior.fileId};
      }
    }catch(_error){try{localStorage.removeItem(marker);}catch(_e){}}
    const folderId=await this.ensureBackupsFolder();
    const stamp=new Date().toISOString().replace(/[:.]/g,'-');
    const name='backup_original_criptografado_pre_remocao_senha_'+stamp+'.json';
    const created=await GoogleDriveFS.createTextFile(folderId,name,JSON.stringify(encrypted),'application/json');
    const verified=await GoogleDriveFS.readRawJson(created.id);
    if(!BorionSecureVault.isEnvelope(verified)||verified.appId!=='borion-finance'||verified.vaultId!==encrypted.vaultId||Number(verified.revision)!==Number(encrypted.revision)){
      throw Object.assign(new Error('A cópia criptografada original foi criada, mas não passou na conferência. O current.json não foi alterado.'),{code:'DRIVE_TRUST_BACKUP_VERIFY_FAILED'});
    }
    try{localStorage.setItem(marker,JSON.stringify({fileId:created.id,name,sourceFileId:fileMeta&&fileMeta.id||null,at:Date.now()}));}catch(_error){}
    return {alreadyDone:false,fileId:created.id,name};
  },

  /* V6.46.67 — garante a cópia de recuperação que já existia no fluxo de
     salvamento seguro também para bases recém-importadas/criadas. A ausência de
     current.previous.json não é tratada como corrupção, mas ele é criado assim que
     o current.json válido é confirmado. Arquivo existente nunca é sobrescrito aqui. */
  async ensureCurrentPreviousBaseline(payload=null){
    if(!this.folderId||!this.currentFileId)return null;
    const name='current.previous.json';
    const existing=await GoogleDriveFS.findChild(this.folderId,name,'application/json');
    if(existing)return existing;
    const baseline=payload||await GoogleDriveFS.readFile(this.currentFileId);
    const basicCheck=validateBorionJson(baseline);
    if(!basicCheck.valid)throw new Error('Não foi possível criar current.previous.json porque o current.json não passou na validação: '+basicCheck.errors.join(' '));
    const created=await GoogleDriveFS.createFile(this.folderId,name,baseline);
    const confirmed=await GoogleDriveFS.readFile(created.id);
    const confirmedCheck=validateBorionJson(confirmed);
    if(!confirmedCheck.valid)throw new Error('O current.previous.json foi criado, mas não pôde ser validado.');
    return created;
  },

  async _confirmBootPendingWithRetry(result){
    if(!(result&&result.pending))return true;
    // V7.11.9 — achado real: logo depois que uma pasta é vinculada pela primeira vez
    // (auto-seleção nova, ou "Escolher pasta manualmente"), o Drive pode levar um
    // pouco mais que ~4s pra propagar as pastas do journal recém-criadas/marcadas.
    // A janela antiga (4 tentativas, terminando em ~4.1s) às vezes não era suficiente
    // nesse momento específico, aí a pessoa caía direto no erro "operações pendentes"
    // mesmo sem nada de errado — só precisava de mais um instante. Mais tentativas,
    // com mais tempo entre elas.
    const delays=[0,700,1400,2500,4000];
    let lastResult=false;
    for(let attempt=0;attempt<delays.length;attempt++){
      if(delays[attempt])await new Promise(resolve=>setTimeout(resolve,delays[attempt]));
      lastResult=await this.resumePendingSync('strict_boot_recovery_'+(attempt+1));
      if(lastResult===true||(!this.dirty&&!this.hasPersistedConsolidation()&&!this.hasPersistedPending()))return true;
      if(this.authRequired||!navigator.onLine)break;
    }
    return lastResult===true;
  },

  /* Login + (primeira vez) escolher pasta + carregar/ou perguntar o que fazer. Essa
     função já decide sozinha pra qual tela ir (Gate normal ou onboarding de pasta
     vazia) — quem chama connect() não precisa mais renderizar nada depois. */
  async connect(interactive,options={}){
    // V6.46.23 — antes, o guard isAuthFlowInProgress() (usado pelo watchdog e pelos
    // listeners de pointerdown/submit que travam a tela com "sessão expirada") só
    // ficava "ligado" durante a troca do token OAuth em si — GoogleDriveAuth.login()
    // já tinha terminado (e o guard já desligado) bem ANTES da pessoa escolher a
    // pasta e do loadFromDrive() ler o current.json, que é justamente a parte mais
    // demorada e mais provável de coincidir com um toque impaciente na tela. Um
    // toque nesse meio-tempo (isStrictCloudReady() ainda false porque currentFileId
    // não foi setado) disparava lockStrictCloud() por cima do connect() ainda em
    // andamento, prendendo quem estava entrando pela primeira vez (ex: um
    // colaborador novo numa pasta recém-compartilhada) num loop de "sessão
    // expirada" que nunca era sobre a sessão de verdade. Agora o guard cobre a
    // conexão inteira, do login à leitura do Drive.
    this._connecting=true;
    try{
      if(window.BootProgress)BootProgress.setStage('google_identity');
      await GoogleDriveAuth.login(interactive);
      // V7.11.23 — a animação de 0 a R$1.000.000 só dispara agora, com a conta já
      // escolhida/confirmada pelo Google. Disparo sem "await": a tela de
      // carregamento que já está rodando por baixo (BootProgress) não espera a
      // animação acabar, ela só some por cima quando terminar.
      if(window.BorionIntroSplash&&typeof BorionIntroSplash.play==='function')BorionIntroSplash.play();
      await BorionSecureVault.bindOwner(GoogleDriveAuth.user.sub);
      await BorionIntegrationVault.bindOwner('borion-ecosystem-integration-v1');
      const devicePromise=(async()=>{if(!this._deviceId&&window.BorionDevice640)this._deviceId=await BorionDevice640.getOrCreateDeviceId();if(window.BorionDevice640)BorionDevice640.newSessionId();})();
      if(window.BorionMultiTab640&&!BorionMultiTab640.tabId){
        BorionMultiTab640.init({
          onBecomeLeader:()=>{if(this.dirty||this.hasPersistedPending()||this.hasPersistedConsolidation())this.resumePendingSync('multitab_leader');},
          onPendingFromFollower:()=>{if(this.hasPersistedPending())this.dirty=true;this.resumePendingSync('multitab_follower_notify');},
          onAccountUpdated:meta=>this.applySharedAccountUpdateFromLeader6402(meta)
        });
      }
      const sub=GoogleDriveAuth.user.sub;let folderId=(options.forceFolderPicker||options.forcedFolderId)?null:gdriveReadFolderId(sub),justPicked=false,folderMeta=null;
      if(window.BootProgress)BootProgress.setStage('folder');
      if(folderId){
        const validated=await this.getValidatedFolderMeta(folderId);
        if(!validated.exists){gdriveForgetFolderId(sub);gdriveForgetCurrentFileCache(folderId);folderId=null;}
        else folderMeta=validated.meta;
      }
      let folderSource='cached';
      if(!folderId){
        // V7.11.9 — quando a resolução automática encontrou candidatas (pasta
        // ambígua) e a pessoa escolheu uma delas na própria tela de login (lista
        // com nome + data, sem abrir o seletor geral do Drive), usamos o ID já
        // escolhido direto — sem Picker nenhum.
        if(options.forcedFolderId){
          const forcedId=options.forcedFolderId;
          let meta=options.forcedFolderMeta||null;
          if(!meta||!meta.name){
            const validated=await this.getValidatedFolderMeta(forcedId);
            if(!validated.exists)throw Object.assign(new Error('A pasta escolhida não foi encontrada — pode ter sido movida ou apagada. Tente novamente.'),{code:'DRIVE_FOLDER_NOT_FOUND'});
            meta=validated.meta;
          }
          folderId=forcedId;
          folderMeta={id:forcedId,name:(meta&&meta.name)||BORION_DEFAULT_FOLDER_NAME,mimeType:'application/vnd.google-apps.folder'};
          folderSource='picked-candidate';
          gdriveWriteFolderId(sub,folderId);
          justPicked=true;
          gdriveStampFolderTag(folderId).catch(()=>{});
        }else
        /* V7.12.3 — pedido explícito: sempre precisa existir um jeito de forçar
           "isso é um primeiro acesso de verdade, comece do zero", mesmo quando a
           resolução automática (gdriveResolveFolderAuto) não bate exatamente com
           esse cenário (ex.: a pessoa apagou a pasta inteira do Drive só depois
           de já ter usado o Borion nesse navegador antes, ou a pasta antiga ainda
           existe vazia/marcada mas o app não ofereceu recriar sozinho). Ignora
           qualquer pasta encontrada/marcada e cria uma pasta "Borion Finance" NOVA
           direto na raiz do Drive — nunca mexe ou apaga nada de pastas antigas. */
        if(options.forceCreateNewFolder){
          const created=await gdriveCreateDefaultFolder();
          folderId=created.id;
          folderMeta=created.meta;
          folderSource='created';
          gdriveWriteFolderId(sub,folderId);
          justPicked=true;
        }else
        // V7.10.5 — no fluxo normal a pasta é resolvida/criada automaticamente.
        // O Picker só aparece quando uma ação EXPLÍCITA pede troca manual de pasta.
        if(options.forceFolderPicker){
          const expected=String(options.expectedFolderName||'').trim();
          if(window.BootProgress)BootProgress.setDetail('Selecione '+(expected?'a pasta “'+expected+'”':'a pasta que contém seus dados do Borion'));
          const folder=await openDriveFolderPicker({expectedFolderName:expected});
          folderId=folder.id;
          folderMeta={id:folder.id,name:folder.name||folder.displayName||expected||'Pasta do Borion',mimeType:'application/vnd.google-apps.folder'};
          folderSource='picked';
          gdriveWriteFolderId(sub,folderId);
          justPicked=true;
          gdriveStampFolderTag(folderId).catch(()=>{});
        }else{
          const auto=await gdriveResolveFolderAuto();
          if(!auto||!auto.id)throw Object.assign(new Error('Não foi possível confirmar automaticamente a pasta do Borion.'),{code:'DRIVE_FOLDER_AUTO_FAILED'});
          folderId=auto.id;
          folderMeta=auto.meta||{id:auto.id,name:auto.name||BORION_DEFAULT_FOLDER_NAME,mimeType:'application/vnd.google-apps.folder'};
          folderSource=auto.source||'auto';
          gdriveWriteFolderId(sub,folderId);
          justPicked=true;
        }
      }else{
        // Vínculo antigo (deste navegador) ganha a marca no Drive, pra que os
        // OUTROS dispositivos desta conta já entrem direto, sem escolher pasta.
        gdriveStampFolderTag(folderId).catch(()=>{});
      }
      await devicePromise;
      this.folderId=folderId;this.folderName=folderMeta&&folderMeta.name||null;
      if(justPicked&&typeof toast==='function'){
        if(folderSource==='created')toast('Pasta \"'+(this.folderName||BORION_DEFAULT_FOLDER_NAME)+'\" criada automaticamente no Google Drive.');
        else if(folderSource==='discovered'||folderSource==='tagged')toast('Pasta \"'+(this.folderName||'')+'\" vinculada automaticamente.');
        else if(folderSource==='picked-candidate')toast('Conectado à pasta \"'+(this.folderName||'')+'\". O Borion vai lembrar dessa escolha nas próximas vezes.');
        else toast('Conectado à pasta \"'+(this.folderName||'')+'\" — confira em Configurações → Nuvem.');
      }
      setStorageMode('google_drive');
      this.autosaveSlotIndex=gdriveReadSlotIndex(this.folderId,'autosave');this.forcesaveSlotIndex=gdriveReadSlotIndex(this.folderId,'forcesave');
      const result=await this.loadFromDrive();

      // A criação das pastas do journal no primeiro uso pode sofrer consistência
      // eventual do Drive por alguns instantes. Repetimos a confirmação usando o
      // MESMO token, sem devolver a pessoa ao consentimento Google.
      if(result&&result.pending){
        const recovered=await this._confirmBootPendingWithRetry(result);
        if(recovered!==true&&(this.dirty||this.hasPersistedConsolidation()||this.hasPersistedPending()))throw Object.assign(new Error('O Google Drive ainda não confirmou as operações pendentes. Tente novamente sem trocar de conta; nenhum dado foi apagado.'),{code:'DRIVE_BOOT_PENDING'});
      }
      if(window.BorionStrictDrive)await BorionStrictDrive.activate();
      /* V7.10.5 — quando a pasta acabou de ser criada automaticamente, ela é
         inequivocamente uma conta nova. Criamos o current.json inicial sem exibir
         a antiga tela "Nenhum dado encontrado nesta pasta". Em pastas antigas
         selecionadas manualmente, o onboarding continua existindo por segurança. */
      if(result&&result.empty&&folderSource==='created'){
        if(window.BootProgress)BootProgress.setDetail('Preparando sua conta pela primeira vez');
        await this.createEmptyCurrentFile();
        result.empty=false;
        result.createdAccount=true;
      }
      if(this._isStrictMode()&&(this.dirty||this.hasPersistedConsolidation()||this.hasPersistedPending())){
        const confirmed=await this._confirmBootPendingWithRetry({pending:true});
        if(confirmed!==true&&(this.dirty||this.hasPersistedConsolidation()||this.hasPersistedPending()))throw Object.assign(new Error('O Google Drive ainda está concluindo a validação da base. Tente novamente; a autorização Google já foi preservada.'),{code:'DRIVE_BOOT_CONFIRMATION'});
      }
      // Bases novas podem ter apenas current.json até o primeiro salvamento. Criamos
      // a cópia anterior sem transformar uma eventual demora auxiliar em falha de login.
      if(result&&!result.empty){
        // A cópia anterior é uma proteção auxiliar. Ela não bloqueia mais a abertura:
        // primeiro mostramos o Borion e depois confirmamos a baseline em segundo plano.
        const baselinePayload=this._lastConsolidatedPayload||null;
        setTimeout(()=>this.ensureCurrentPreviousBaseline(baselinePayload).catch(previousError=>console.warn('[GoogleDriveProvider] criação de current.previous.json adiada (não crítico):',previousError)),900);
      }
      this.startAutosaveLoop();this.startLivePollLoop();this.startStrictAuthWatchdog();this._refreshPendingQueueCount().catch(()=>{});
      if(window.BorionDriveJournal640&&BorionDriveJournal640.ensureAppliedFolder)setTimeout(()=>BorionDriveJournal640.ensureAppliedFolder(this.folderId).catch(e=>console.warn('[GoogleDriveProvider] organização gradual do journal foi adiada:',e)),0);
      if(window.BackupFS)BackupFS.maybeDailyDriveSnapshot().catch(e=>console.warn('[GoogleDriveProvider] ponto diário imutável falhou (não crítico):',e));
      if(!options.suppressRender){
        if(result&&result.empty)renderGoogleDriveOnboarding();
        else{S.gate={mode:'list',error:''};renderGate();}
      }
      return result;
    }finally{
      this._connecting=false;
    }
  },

  /* V6.13.0 — bug real corrigido: essa função tratava QUALQUER erro (rede
     instável, token ainda renovando, limite de taxa da API) como "a pasta foi
     apagada" — e o connect() então esquecia o vínculo salvo e forçava escolher a
     pasta nervamente, o que podia levar a pessoa (sem querer) a conectar numa pasta
     diferente/errada e ver "nenhum dado encontrado" mesmo com o perfil intacto na
     pasta certa. Agora só considera "apagada de verdade" quando a API responde 404 —
     qualquer outro erro propaga (o connect() mostra uma mensagem de falha e tenta de
     novo depois, sem mexer no vínculo salvo). */
  async _folderStillExists(folderId){
    const result=await this.getValidatedFolderMeta(folderId);
    return result.exists;
  },

  /* Só localiza e lê o current.json — não cria nada. Retorna {empty:true} se a pasta
     ainda não tiver backup nenhum, pra quem chamou decidir o que mostrar. */
  /* V7.8.2 — RETOMADA CORRETA DEPOIS DE UMA RECONEXÃO.
     Bug real corrigido: retryStrictCloud()/reconnectStrictCloud() chamavam
     renderGate() direto assim que o login era confirmado. Quando a falha tinha
     acontecido ANTES da abertura (boot interrompido, janela fechada sem querer),
     nada tinha sido lido do Drive ainda — S.profiles estava vazio — e o Gate
     desenhava "Bem-vindo! / + Criar meu perfil" como se a conta não tivesse
     nenhum perfil. Só recarregando a página é que o boot lia o current.json de
     novo. Agora, quando a sessão ainda não tem base carregada, a retomada faz a
     leitura do Drive antes de desenhar qualquer tela. */
  async _resumeGateAfterRecovery(){
    if(typeof S==='undefined')return false;
    if(S.currentProfile&&S.data)return true;
    if(!this.driveSnapshotLoaded){
      try{
        const result=await this.connect(false,{suppressRender:true});
        if(result&&result.empty){if(typeof renderGoogleDriveOnboarding==='function')renderGoogleDriveOnboarding();return true;}
      }catch(error){
        console.warn('[GoogleDriveProvider] a retomada após reconexão não conseguiu ler a base ainda:',error);
        this.lastSyncError=String(error&&error.message||error);
        this.authRequired=this._isAuthError(error);
        return false;
      }
    }
    S.gate={mode:'list',error:''};
    if(typeof renderGate==='function')renderGate();
    return true;
  },

  async loadFromDrive(options={}){
    if(typeof navigator!=='undefined'&&navigator.onLine===false)throw Object.assign(new Error('O Borion precisa de conexão com a internet para carregar seus dados do Google Drive.'),{code:'BORION_ONLINE_REQUIRED'});
    /* V7.10.19 — quando o fast-open já acabou de consultar o metadata, reaproveita-o
       aqui. Evita resolver/consultar o mesmo current.json duas vezes em sequência. */
    let file=(options.prefetchedFileMeta&&options.prefetchedFileMeta.id)?options.prefetchedFileMeta:await this._resolveCurrentFile();
    if(!file)return {empty:true};
    this.currentFileId=file.id;this.currentFileMeta=file;gdriveWriteCurrentFileCache(this.folderId,file);
    let contentChanged=!options.cachedModifiedTime||!file.modifiedTime||String(file.modifiedTime)!==String(options.cachedModifiedTime);
    if(!options.background&&window.BootProgress)BootProgress.setStage('current_download');
    if(window.BorionPerf)BorionPerf.startStage('current_download');
    /* V7.9.5 — bases grandes demoram e o usuário só via "Baixando o current.json" parado.
       O progresso real do download agora aparece entre 57% e 73% da barra de abertura. */
    const downloadOptions=fileSource=>({
      size:Number(fileSource&&fileSource.size)||0,
      onProgress(ratio){
        if(options.background||!window.BootProgress)return;
        const pct=Math.max(0,Math.min(1,Number(ratio)||0));
        BootProgress.setProgress(57+pct*16);
        BootProgress.setDetail(pct>=1?'Dados recebidos por completo':'Baixando seus dados com segurança');
      }
    });
    let rawText,currentReadMeta;
    try{
      rawText=await GoogleDriveFS.readFileText(file.id,downloadOptions(file));
      currentReadMeta=GoogleDriveFS.consumeReadMeta(file.id);
    }catch(error){
      if(file.__borionFastCache&&error&&error.status===404){
        gdriveForgetCurrentFileCache(this.folderId);
        file=await this._resolveCurrentFile({ignoreCache:true});
        if(!file)return {empty:true};
        this.currentFileId=file.id;this.currentFileMeta=file;gdriveWriteCurrentFileCache(this.folderId,file);
        rawText=await GoogleDriveFS.readFileText(file.id,downloadOptions(file));
        currentReadMeta=GoogleDriveFS.consumeReadMeta(file.id);
      }else throw error;
    }
    if(window.BorionPerf)BorionPerf.endStage('current_download');
    if(!options.background&&window.BootProgress)BootProgress.setStage('integrity');
    let migrationBackupResult={notRequired:false};
    if(window.BackupFS){
      try{migrationBackupResult=await BackupFS.ensureRawSchemaMigrationBackup({rawText,sourceFileId:file.id});}
      catch(e){
        this.lastSyncError='Migração bloqueada: '+String(e&&e.message||e);this.authRequired=false;
        if(window.BorionSyncState) BorionSyncState.set('RECOVERY',{error:this.lastSyncError});
        this._refreshStatusUI();
        throw e;
      }
    }
    let remoteSnapshot,remoteInvalidRecovery=null,remoteParseError=null;
    if(currentReadMeta&&currentReadMeta.value&&typeof currentReadMeta.value==='object')remoteSnapshot=currentReadMeta.value;
    else try{remoteSnapshot=JSON.parse(rawText);}catch(e){remoteParseError=e;remoteSnapshot=null;}
    let sourceCheck=remoteSnapshot?validateBorionJson(remoteSnapshot):{valid:false,errors:['JSON malformado']};
    // v7.0 SECURITY — um snapshot truncado, semanticamente parcial ou que volte
    // a zero perfis após uma geração confirmada não passa a ser a nova verdade.
    // A última geração local confirmada é recuperada e o arquivo problemático
    // continua preservado no fluxo de escrita segura do Drive.
    if(window.BorionAccountIntegrity700){
      const lastConfirmed=await BorionAccountIntegrity700.getLastConfirmed(this.folderId).catch(()=>null);
      const zeroAfterKnown=!!(remoteSnapshot&&Array.isArray(remoteSnapshot.profiles)&&remoteSnapshot.profiles.length===0&&lastConfirmed&&lastConfirmed.profileCount>0);
      const semantic=remoteSnapshot?BorionAccountIntegrity700.validateAccount(remoteSnapshot,{allowEmptyAccount:!zeroAfterKnown}):{valid:false,errors:[{code:'CURRENT_JSON_INVALID',message:'JSON malformado'}]};
      if(!sourceCheck.valid||!semantic.valid||zeroAfterKnown){
        remoteInvalidRecovery=await BorionAccountIntegrity700.recoverInvalidRemote(this.folderId,remoteSnapshot,zeroAfterKnown?'zero_profiles_after_confirmed_generation':(!sourceCheck.valid?'source_validation_failed':'semantic_validation_failed'));
        if(remoteInvalidRecovery&&remoteInvalidRecovery.payload){
          remoteSnapshot=remoteInvalidRecovery.payload;sourceCheck=validateBorionJson(remoteSnapshot);
          this.dirty=true;try{gdriveMarkPending(this.folderId);}catch(_e){}
        }else if(remoteSnapshot&&sourceCheck.valid&&!semantic.valid){
          const first=semantic.errors&&semantic.errors[0]||{code:'CURRENT_JSON_PARTIAL',message:'O current.json está semanticamente incompleto.'};
          if(window.BorionDiagnostics700)BorionDiagnostics700.event(first.code,{module:'google-drive-provider',operation:'loadFromDrive.semanticValidation',error:first.message,context:{errors:semantic.errors}},'error');
          throw Object.assign(new Error(first.message),{code:first.code,validation:semantic});
        }
      }
    }
    if(!remoteSnapshot)throw new Error('O current.json desta pasta está truncado ou contém JSON malformado.'+(remoteParseError?' '+String(remoteParseError.message||remoteParseError):''));
    if(!sourceCheck.valid) throw new Error('O current.json desta pasta parece corrompido: '+sourceCheck.errors.join(' '));
    if(BorionSecureVault.needsMigration()){
      if(currentReadMeta&&currentReadMeta.wasEnvelope&&currentReadMeta.rawValue&&currentReadMeta.rawValue.appId==='borion-finance'){
        await this.preserveLegacyEncryptedCurrent(currentReadMeta.rawText,file);
      }
      const updated=await GoogleDriveFS.updateFile(file.id,remoteSnapshot);
      const confirmed=await GoogleDriveFS.readRawJson(file.id);
      const confirmedCheck=validateBorionJson(confirmed);
      if(BorionSecureVault.isEnvelope(confirmed)||!confirmedCheck.valid)throw new Error('A remoção da senha mestra não foi confirmada no Google Drive. O JSON criptografado original foi preservado e a abertura foi bloqueada para evitar qualquer perda.');
      BorionSecureVault.markMigrated();
      remoteSnapshot=confirmed;
      sourceCheck=confirmedCheck;
      this.currentFileMeta=updated;
      gdriveWriteCurrentFileCache(this.folderId,updated);
      try{setTimeout(()=>typeof toast==='function'&&toast('Base antiga convertida. A senha mestra não será mais solicitada.'),0);}catch(_error){}
    }
    this.scheduleBackupEncryptionMigration();

    // Captura a base local pendente antes de aplicar qualquer snapshot remoto.
    const pendingSince=(gdriveHasPending(this.folderId)?String(Date.now()):null);
    let pendingProfileOrder=typeof readFinancialProfileOrderPending==='function'?readFinancialProfileOrderPending(this.folderId):null;
    /* Migração suave da 7.10.3: ela já deixava profileOrder no mc_config, mas não
       guardava um marcador dizendo que aquela ordem ainda precisava vencer o remoto.
       Se existe pendência antiga, transforma a ordem local em pendência explícita. */
    if(!pendingProfileOrder&&pendingSince&&S.config&&Array.isArray(S.config.profileOrder)&&S.config.profileOrder.length&&typeof persistFinancialProfileOrderPending==='function'){
      persistFinancialProfileOrderPending(S.config.profileOrder,this.folderId);
      pendingProfileOrder=readFinancialProfileOrderPending(this.folderId);
    }
    if(pendingProfileOrder)this.dirty=true;
    let localPendingPayload=null;
    if(pendingSince){
      // V6.46.9 — bug real corrigido: em boot frio (S.profiles ainda vazio nesta sessão —
      // por exemplo depois de um login que demorou e a sessão expirou, voltando pra tela de
      // login e reiniciando o boot do zero), buildFullBackupPayload() gerava um payload local
      // com profiles:[] (nada carregado ainda), e esse payload vazio era tratado como "a
      // edição pendente mais recente" e mesclado por cima do snapshot remoto. Como o caso mais
      // comum é remote===base (nada novo no Drive desde o último sync), o merge de três vias
      // tomava o lado local vazio por inteiro — apagando nome e foto do perfil. Um boot
      // verdadeiramente frio nunca tem uma edição local real pra proteger por este caminho
      // legado (V6.16.0): qualquer operação genuinamente pendente já é recuperada de forma
      // segura mais abaixo pela fila durável do IndexedDB / journal (V6.40), que guarda a
      // operação em si — não um retrato reconstruído do estado em memória.
      if(Array.isArray(S.profiles)&&S.profiles.length){
        try{localPendingPayload=await buildFullBackupPayload();}
        catch(e){console.warn('[GoogleDriveProvider] não foi possível montar a pendência local no boot:',e);}
      }else{
        console.warn('[GoogleDriveProvider] marcador de pendência encontrado em boot frio (sem perfis carregados ainda nesta sessão) — ignorando payload local reconstruído para não sobrescrever o perfil com um retrato vazio; a fila durável/journal cuidam da recuperação real.');
      }
    }

    let strictRecoveryPayload=null;
    if(window.BorionStrictPendingRecovery){
      const recovery=await BorionStrictPendingRecovery.read(this.folderId);
      if(recovery){
        try{strictRecoveryPayload=BorionStrictPendingRecovery.toAccountPayload(recovery,remoteSnapshot);}
        catch(e){console.warn('[GoogleDriveProvider] falha ao preparar recuperação temporária:',e);}
      }
    }

    let visibleSnapshot=remoteSnapshot,journalPending=false,journalError=null;
    /* V7.9.10 — bug real encontrado: quando a consolidação do journal falhava no
       boot (rede instável, um arquivo demorando a aparecer na listagem do Drive,
       etc.), o app desistia na primeira tentativa e seguia em frente mostrando o
       ÚLTIMO current.json confirmado — ou seja, SEM as alterações/lançamentos
       feitos em outro dispositivo/sessão que ainda só existiam como operação
       pendente no journal. A pessoa entrava no perfil e via dados incompletos,
       sem nenhum aviso de que faltava algo. Uma tentativa isolada de rede é
       comum demais pra tratar como erro definitivo, então agora o boot tenta a
       consolidação até 3 vezes (com uma pequena pausa entre elas) antes de
       aceitar mostrar o snapshot antigo — na prática isso deve fazer a maioria
       dos casos de "entrou sem lançamento" resolver sozinho, sem exigir sair e
       entrar de novo no perfil. */
    const CONSOLIDATE_BOOT_ATTEMPTS=this._readPersistedConsolidationOperationId()?3:1;
    for(let attempt=1;attempt<=CONSOLIDATE_BOOT_ATTEMPTS;attempt++){
      try{
        if(!options.background&&window.BootProgress)BootProgress.setStage('journal');
        if(window.BorionSyncState) BorionSyncState.set('MERGING',{source:'boot',attempt});
        const result=await BorionDriveJournal640.consolidate(this.folderId,remoteSnapshot);
        const migrationRequired=!(migrationBackupResult&&migrationBackupResult.notRequired);
        const metadataRepairRequired=!!(BorionSyncCore&&typeof BorionSyncCore.accountMetaNeedsRepair==='function'&&
          (BorionSyncCore.accountMetaNeedsRepair(remoteSnapshot)||BorionSyncCore.accountMetaNeedsRepair(result.consolidated)));
        if(result.newlyApplied.length||migrationRequired||metadataRepairRequired){
          contentChanged=true;
          // A migração ocorre integralmente em memória, depois do backup bruto e antes
          // de qualquer PATCH. Mesmo sem operação nova, o schema 6401 é persistido uma
          // única vez; assim a base não é remigrada a cada inicialização.
          visibleSnapshot=await buildMigratedSnapshot6401(result.consolidated);
          const precheck=await BorionDriveJournal640.validateSnapshot(visibleSnapshot);
          if(!precheck.valid) throw new Error('Snapshot consolidado/migrado falhou na validação antes da gravação: '+precheck.reason);
          const requiredId=result.newlyApplied.length?result.newlyApplied[result.newlyApplied.length-1].operationId:undefined;
          const safeWrite=await this._writeCurrentSafely(visibleSnapshot,requiredId,{knownCurrent:remoteSnapshot});
          const updated=safeWrite.updated;
          const confirmed=safeWrite.confirmed;
          const confirmCheck=safeWrite.confirmedCheck;
          if(!confirmCheck.valid) throw new Error('Snapshot gravado não confirmou a migração/operação: '+confirmCheck.reason);
          visibleSnapshot=confirmed;this.currentFileMeta=updated;gdriveWriteCurrentFileCache(this.folderId,updated);
          if(result.newlyApplied.length)BorionDriveJournal640.archiveConfirmedOperations(this.folderId,confirmed,result.newlyApplied).catch(e=>console.warn('[GoogleDriveProvider] arquivamento pós-boot adiado:',e));
        }else visibleSnapshot=remoteSnapshot;
        this._lastConsolidatedPayload=visibleSnapshot;
        this._surfaceMergeConflicts(visibleSnapshot);
        const bootRequiredOperationId=this._readPersistedConsolidationOperationId();
        const bootValidation=await BorionDriveJournal640.validateSnapshot(visibleSnapshot,bootRequiredOperationId||undefined);
        if(!bootValidation.valid) throw new Error('O journal foi lido, mas a operação protegida ainda não apareceu no snapshot: '+bootValidation.reason);
        this._clearConsolidationPending();
        if(window.BorionSyncState) BorionSyncState.set('SNAPSHOT_CONFIRMED');
        journalPending=false;journalError=null;
        break;
      }catch(e){
        journalPending=true;journalError=e;
        visibleSnapshot=remoteSnapshot;
        if(attempt<CONSOLIDATE_BOOT_ATTEMPTS){
          console.warn('[GoogleDriveProvider] tentativa '+attempt+'/'+CONSOLIDATE_BOOT_ATTEMPTS+' de consolidar o journal falhou, tentando de novo:',e);
          await new Promise(r=>setTimeout(r,1500*attempt));
          continue;
        }
        this._persistConsolidationPending(this._readPersistedConsolidationOperationId());
        this.lastSyncError='Existem operações no journal aguardando recuperação: '+String(e&&e.message||e);
        if(window.BorionSyncState) BorionSyncState.set('JOURNAL_ERROR',{error:this.lastSyncError});
        console.warn('[GoogleDriveProvider] journal não pôde ser consolidado no boot após '+CONSOLIDATE_BOOT_ATTEMPTS+' tentativas; último snapshot válido carregado:',e);
      }
    }

    /* V7.10.4 — aplica a preferência pendente NO payload visível, não apenas em S.
       Assim o boot de recuperação envia a nova ordem no payloadOverride do syncNow;
       antes ela podia aparecer correta na tela, mas o delta ainda nascia da ordem remota. */
    if(pendingProfileOrder&&pendingProfileOrder.order&&pendingProfileOrder.order.length){
      visibleSnapshot=cloneAccountValue6401(visibleSnapshot);
      visibleSnapshot.config=Object.assign({},visibleSnapshot.config||{},{profileOrder:pendingProfileOrder.order.slice()});
      if(typeof applyFinancialProfileOrder==='function')visibleSnapshot.profiles=applyFinancialProfileOrder(visibleSnapshot.profiles||[],pendingProfileOrder.order);
    }
    if(localPendingPayload){
      visibleSnapshot=BorionSyncCore.mergeAccountPayload(remoteSnapshot,localPendingPayload,visibleSnapshot);
      this.dirty=true;
      try{gdriveMarkPending(this.folderId);}catch(e){}
    }
    if(strictRecoveryPayload){
      visibleSnapshot=BorionSyncCore.mergeAccountPayload(remoteSnapshot,strictRecoveryPayload,visibleSnapshot);
      this.dirty=true;
      try{gdriveMarkPending(this.folderId);}catch(e){}
    }
    if(window.BorionAccountIntegrity700){
      const confirmedLocal=await BorionAccountIntegrity700.getLastConfirmed(this.folderId).catch(()=>null);
      if(confirmedLocal&&confirmedLocal.payload)visibleSnapshot=BorionAccountIntegrity700.repairProfileMetadata(visibleSnapshot,confirmedLocal.payload);
    }
    // v7.0 SECURITY — recupera alterações confirmadas na interface e gravadas
    // no WAL local antes de o navegador fechar ou o perfil ser trocado.
    let fastWalRecovery=null;
    if(window.BorionFastWal700&&typeof BorionFastWal700.recover==='function'){
      try{
        fastWalRecovery=await BorionFastWal700.recover(this.folderId,visibleSnapshot);
        if(fastWalRecovery&&fastWalRecovery.payload){
          visibleSnapshot=fastWalRecovery.payload;
          this.dirty=true;
          if(fastWalRecovery.record&&fastWalRecovery.record.operationId&&!this._queueOperationId)this._queueOperationId=fastWalRecovery.record.operationId;
          try{gdriveMarkPending(this.folderId);}catch(e){}
        }
      }catch(e){console.warn('[GoogleDriveProvider] recuperação rápida local adiada:',e);}
    }
    if(!options.background&&window.BootProgress)BootProgress.setStage('apply');
    if(window.BorionPerf)BorionPerf.startStage('account_apply');
    let appliedResult=null;
    try{
      if(!options.preserveCurrentProfile||contentChanged){
        /* V7.10.1 — segundo caminho do "ghost", específico da abertura rápida da 7.10.0.
           O app abre pelo cache confirmado e sai atualizando do Drive em segundo plano.
           Se a pessoa fizer um lançamento nesses primeiros segundos, este apply chegava
           depois e regravava S.data com o snapshot do Drive — que ainda não tinha o
           lançamento. Agora, havendo qualquer trabalho local pendente, o perfil ATIVO
           é preservado em memória; os demais perfis e a config seguem sendo atualizados
           normalmente, e a alteração local continua na fila até ser confirmada. */
        const preserveLocal=!!(options.preserveCurrentProfile&&this._localWorkIsPending642());
        appliedResult=options.preserveCurrentProfile
          ?applyAccountPayloadForLiveUpdate(visibleSnapshot,{preserveNewerLocalEdit:preserveLocal})
          :applyAccountPayloadSilently(visibleSnapshot);
        if(preserveLocal&&window.BorionPerf)BorionPerf.count('backgroundRefreshPreservedLocalEdit',1);
      }
      if(window.BorionPerf)BorionPerf.endStage('account_apply',{skipped:!!(options.preserveCurrentProfile&&!contentChanged)});
    }
    catch(e){
      this.lastSyncError='Aplicação/migração local bloqueada: '+String(e&&e.message||e);
      if(window.BorionSyncState)BorionSyncState.set('RECOVERY',{error:this.lastSyncError,code:e&&e.code});
      this._refreshStatusUI();
      throw e;
    }
    this.lastKnownProfileCount=(visibleSnapshot.profiles||[]).length;
    this._operationBasePayload=this._isStrictMode()?null:cloneAccountValue6401(this._lastConsolidatedPayload||remoteSnapshot);
    if(window.BorionDataGuard){
      const counts=BorionDataGuard.countAccountRecords(visibleSnapshot);this._lastGoodCounts=counts;BorionDataGuard.writeLastGoodCounts(this.folderId,counts);
    }
    if(window.BorionAccountIntegrity700&&this._lastConsolidatedPayload&&Array.isArray(this._lastConsolidatedPayload.profiles)&&this._lastConsolidatedPayload.profiles.length){
      // A geração já foi validada e aplicada. O registro auxiliar local não precisa
      // bloquear a entrada; ele é atualizado após a interface estar disponível.
      BorionAccountIntegrity700.commitConfirmed(this.folderId,this._lastConsolidatedPayload,'boot_remote_confirmed').catch(e=>console.warn('[GoogleDriveProvider] geração local confirmada será repetida:',e));
    }
    if(localPendingPayload||strictRecoveryPayload||fastWalRecovery||remoteInvalidRecovery||pendingProfileOrder){
      const recoverySource=remoteInvalidRecovery?'boot_invalid_current_recovery':(fastWalRecovery?'boot_fast_wal_recovery':(strictRecoveryPayload?'boot_exit_recovery':(pendingProfileOrder?'boot_profile_order_recovery':'boot_pending')));
      if(!window.BorionMultiTab640||BorionMultiTab640.isLeader()){
        const recoveryOk=await this.syncNow({source:recoverySource,payloadOverride:visibleSnapshot});
        if(recoveryOk===true&&fastWalRecovery&&window.BorionFastWal700){
          await BorionFastWal700.confirm(this.folderId,fastWalRecovery.record&&fastWalRecovery.record.operationId||null,fastWalRecovery.record&&fastWalRecovery.record.sequence||0);
        }
      }else BorionMultiTab640.requestSync({folderId:this.folderId,source:recoverySource});
    }else if(!journalPending){
      this.lastSyncAt=Date.now();this.lastSyncError='';this.authRequired=false;this.dirty=false;
    }
    this._refreshStatusUI();
    // V7.8.2 — marca que a base desta conta já foi realmente lida do Drive nesta
    // sessão. É o sinal que impede o Gate de mostrar "Bem-vindo / Criar meu perfil"
    // quando na verdade a leitura ainda não tinha acontecido.
    this.driveSnapshotLoaded=true;
    this._storeFastConfirmedCache(this._lastConsolidatedPayload||visibleSnapshot,this.currentFileMeta,'boot_drive_confirmed');
    if(options.preserveCurrentProfile&&contentChanged&&appliedResult){
      this._notifyAccountSnapshotApplied6402(appliedResult,'fast_open_background_refresh');
      if(!handleRemovedActiveProfile6402(appliedResult,'fast_open_background_refresh')){
        const editingIntegrationSettings=typeof S!=='undefined'&&S.view==='settings'&&S.settingsTab==='integrations';
        if(S.currentProfile&&S.data&&!editingIntegrationSettings){if(typeof requestAnimationFrame==='function')requestAnimationFrame(()=>renderView());else renderView();}
        else if(typeof document!=='undefined'&&document.querySelector('.gate-wrap')&&typeof renderGate==='function')renderGate();
      }
    }
    return {empty:false,pending:this.dirty||journalPending,journalError:journalError?String(journalError.message||journalError):null,changed:contentChanged};
  },

  /* Cria o current.json inicial vazio (escolha "Começar do zero" no onboarding). */
  async createEmptyCurrentFile(){
    const empty = {
      type: 'borion-account-backup', backupSchema: 5352, app: 'Borion Finance',
      appVersion: BORION_APP_VERSION, backupType: 'initial',
      reason: 'primeira conexão com o Google Drive', source: 'google_drive',
      exportedAt: new Date().toISOString(),
      account: { userId: GoogleDriveAuth.user.sub, email: GoogleDriveAuth.user.email },
      config: {}, profileCount: 0, profiles: [], dataByProfile: {}
    };
    const created = await GoogleDriveFS.createFile(this.folderId, 'current.json', empty);
    this.currentFileId = created.id;gdriveWriteCurrentFileCache(this.folderId,created); this.currentFileMeta = created;
    // Base recém-criada e vazia É a verdade desta conta: o Gate pode mostrar
    // "Criar meu perfil" sem tentar recarregar nada.
    this.driveSnapshotLoaded=true;
    await this.ensureCurrentPreviousBaseline(empty);
    this.lastKnownProfileCount = 0;
    S.profiles = []; setProfiles([]); S.currentProfile = null; S.data = null;
  },

  /* Recarrega o current.json mais recente do Drive, descartando qualquer alteração
     local ainda não sincronizada — usado depois de um conflito detectado. */
  async reload(){
    // V7.9.4 — ao clicar em “Salvamento bloqueado — ver”, descartamos o
    // candidato local suspeito e reconstruímos a sessão a partir do current.json.
    // O bloqueio é transitório e precisa ser limpo antes da leitura; caso contrário
    // o aviso vermelho podia continuar aparecendo mesmo depois de uma carga válida.
    this.dirty = false; this.conflict = false; this.blockedSuspicious=null; this.lastSyncError=''; this.authRequired=false;
    clearTimeout(this.syncTimer);
    this._clearRetry();
    try{ if(this.folderId) gdriveClearPending(this.folderId); }catch(e){}
    this._clearConsolidationPending();
    if(S && S.currentProfile && typeof clearExitSavePending==='function') clearExitSavePending(S.currentProfile.id);
    if(window.BorionStrictPendingRecovery)BorionStrictPendingRecovery.clear(this.folderId);
    const result = await this.loadFromDrive();
    if(result && result.empty){ renderGoogleDriveOnboarding(); }
    else { S.gate = { mode: 'list', error: '' }; renderGate(); }
  },

  /* Chamado de dentro de saveCurrentData() (mesmo gancho que o Supabase usa) — só
     marca como pendente e agenda 1200ms antes de mandar pro Drive, pra não fazer uma
     chamada de rede a cada tecla digitada. Passa a 1200ms (V6.38.1) — a
     V6.40 não muda esse tempo, só o que acontece quando o timer dispara (ver
     syncNow abaixo): em vez de "ler modifiedTime e sobrescrever", agora grava
     uma operação imutável e consolida com merge de três vias. */
  queueSave(options={}){
    if(!this.isConnected()){
      if(this._isStrictMode())this.lockStrictCloud('O Google Drive não está conectado. Entre novamente antes de continuar.',null,'queue_save_not_connected');
      return;
    }
    if(this._isStrictMode()){
      if(!this._queueOperationId&&window.BorionSyncCore)this._queueOperationId=BorionSyncCore.uuid640();
      if(window.BorionStrictPendingRecovery)BorionStrictPendingRecovery.persist(options.source||'queue');
      try{gdriveMarkPending(this.folderId);}catch(e){}
      if(window.BorionDurableQueue&&window.BorionDevice640&&this._queueOperationId){
        BorionDurableQueue.enqueue({
          id:this._queueOperationId,operationId:this._queueOperationId,
          deviceId:this._deviceId||null,sessionId:BorionDevice640.sessionId(),
          profileId:(S.currentProfile&&S.currentProfile.id)||null,
          schemaVersion:BorionSyncCore.BORION_DATA_SCHEMA_VERSION
        }).catch(e=>console.warn('[GoogleDriveProvider] falha ao gravar fila durável estrita:',e));
      }
      this.dirty=true;this._syncRevision++;this.lastSyncError='';
      this._showBackgroundSavePill('Salvando no Google Drive','Protegendo e confirmando a alteração…','busy');
      this._refreshStatusUI();
      return this.requestStrictCommit(options.source||'queue');
    }
    // V6.40 — captura a "base" desta leva de alterações (o último snapshot
    // consolidado conhecido) na TRANSIÇÃO de limpo->sujo, não a cada tecla —
    // é o que permite ao merge de três vias (01e) saber o que realmente mudou
    // neste dispositivo desde a última sincronização, mesmo que a operação só
    // seja de fato enviada bem depois (rede lenta, várias edições seguidas).
    if(!this.dirty && !this._operationBasePayload && this._lastConsolidatedPayload){
      try{ this._operationBasePayload=borionClone(this._lastConsolidatedPayload); }catch(e){ this._operationBasePayload=null; }
    }
    this.dirty = true;
    this._pendingQueueCount=Math.max(1,this._pendingQueueCount||0);
    this.autosaveDirtySinceLast = true;
    this._autosaveRevision++;
    this._syncRevision++;
    this.lastSyncError='';
    this.authRequired=false;
    if(window.BorionSyncState) BorionSyncState.set(navigator.onLine ? 'QUEUED' : 'OFFLINE_PENDING');
    this._refreshStatusUI();
    // V6.16.0 — grava um marcador PERSISTENTE (sobrevive a reload/fechar aba) de que
    // existe uma alteração ainda não confirmada no Drive. Ver loadFromDrive(): se esse
    // marcador ainda estiver presente na próxima conexão, o dado local é tratado como
    // o mais recente, em vez de deixar a leitura do Drive (possivelmente desatualizada)
    // sobrescrever uma alteração que nunca chegou a ser enviada.
    try{ gdriveMarkPending(this.folderId); }catch(e){}
    // V6.40 — fila durável no IndexedDB (item 9 do pedido): a pendência só é
    // removida dali depois de confirmação remota real (ver confirmRemote em
    // syncNow), nunca antes — mesmo que a aba feche entre este ponto e o envio.
    if(window.BorionDurableQueue && window.BorionDevice640){
      if(!this._queueOperationId) this._queueOperationId = BorionSyncCore.uuid640();
      BorionDurableQueue.enqueue({
        id: this._queueOperationId, operationId: this._queueOperationId,
        deviceId: this._deviceId||null, sessionId: BorionDevice640.sessionId(),
        profileId: (S.currentProfile&&S.currentProfile.id)||null,
        schemaVersion: BorionSyncCore.BORION_DATA_SCHEMA_VERSION
      }).catch(e=>console.warn('[GoogleDriveProvider] falha ao gravar fila durável (não bloqueia o salvamento local):', e));
    }
    const _leader=!window.BorionMultiTab640||BorionMultiTab640.isLeader();
    if(!_leader){ BorionMultiTab640.requestSync({folderId:this.folderId,operationId:this._queueOperationId}); clearTimeout(this.syncTimer); }
    else {
      // V6.46.1 — janela de espera adaptativa: se esta chamada chegou pouco
      // tempo depois da anterior, é sinal de rajada (ex.: vários lançamentos
      // seguidos) e mantemos a janela longa, que agrupa tudo numa gravação só
      // quando a rajada terminar. Se chegou isolada, usa a janela curta — a
      // pessoa não deveria esperar o tempo pensado pra rajada por causa de
      // uma única alteração.
      const _now=Date.now();
      const _gap=this._lastQueueSaveAt?(_now-this._lastQueueSaveAt):Infinity;
      this._lastQueueSaveAt=_now;
      this._queueBurstStreak=(_gap<GOOGLE_DRIVE_QUEUE_BURST_GAP_MS)?((this._queueBurstStreak||0)+1):1;
      const _delay=this._queueBurstStreak>=2?GOOGLE_DRIVE_QUEUE_DEBOUNCE_BURST_MS:GOOGLE_DRIVE_QUEUE_DEBOUNCE_SOLO_MS;
      clearTimeout(this.syncTimer); this.syncTimer=setTimeout(()=>this.syncNow({source:'queue'}),_delay);
    }
    this.scheduleAutosaveSoon();
  },

  /* V6.10.0 — rede de segurança extra, além do current.json (que salva após debounce
     depois de qualquer mudança): a cada GOOGLE_DRIVE_AUTOSAVE_INTERVAL_MS, se algo
     mudou desde o último autosave, grava um snapshot completo num rodízio de slots
     fixos (autosave-1 → autosave-2 → ... → autosave-20 → autosave-1 de novo — V6.20.0:
     eram só 3 slots a cada 90s, agora são 20 a cada 1 minuto). Não cria arquivo novo a
     cada vez — só revezam os mesmos slots, então não acumula. Protege contra
     current.json corrompido, conflito mal resolvido, ou qualquer coisa que dê errado
     bem no meio de uma sessão longa de lançamentos. */
  startAutosaveLoop(){
    this.stopAutosaveLoop();
    this.autosaveTimer = setInterval(()=>{ this.runAutosaveTick(); }, GOOGLE_DRIVE_AUTOSAVE_INTERVAL_MS);
    if(this.autosaveDirtySinceLast) this.scheduleAutosaveSoon();
  },

  scheduleAutosaveSoon(delayOverride){
    if(!this.isConnected() || !this.autosaveDirtySinceLast) return;
    clearTimeout(this.autosaveKickTimer);
    const elapsed = this.lastAutosaveAt ? (Date.now() - this.lastAutosaveAt) : GOOGLE_DRIVE_AUTOSAVE_INTERVAL_MS;
    const delay = Number.isFinite(delayOverride)
      ? Math.max(GOOGLE_DRIVE_AUTOSAVE_IDLE_KICK_MS, delayOverride)
      : Math.max(GOOGLE_DRIVE_AUTOSAVE_IDLE_KICK_MS, GOOGLE_DRIVE_AUTOSAVE_INTERVAL_MS - elapsed);
    this.autosaveKickTimer = setTimeout(()=>{ this.autosaveKickTimer=null; this.runAutosaveTick(); }, delay);
  },

  stopAutosaveLoop(){
    if(this.autosaveTimer){ clearInterval(this.autosaveTimer); this.autosaveTimer = null; }
    if(this.autosaveKickTimer){ clearTimeout(this.autosaveKickTimer); this.autosaveKickTimer = null; }
  },

  /* V6.38.0 — "atualização ao vivo": confere a cada poucos segundos se outro
     dispositivo salvou algo novo, e se sim atualiza a tela sozinho, sem precisar
     sair do app e entrar de novo. Ver checkForRemoteUpdate() para os detalhes e
     as travas de segurança (nunca roda por cima de uma alteração local pendente,
     nunca interrompe quem está digitando). */
  applySharedAccountUpdateFromLeader6402(meta={}){
    try{
      const profiles=typeof getProfiles==='function'?getProfiles():(S.profiles||[]);
      const activeId=S.currentProfile&&S.currentProfile.id!=null?String(S.currentProfile.id):null;
      S.profiles=profiles;
      if(activeId&&!profiles.some(p=>p&&String(p.id)===activeId)){
        return handleRemovedActiveProfile6402({profileRemoved:true},'multitab_leader');
      }
      if(activeId){
        const fresh=profiles.find(p=>p&&String(p.id)===activeId);
        const freshData=typeof getProfileData==='function'?getProfileData(activeId):null;
        if(fresh)S.currentProfile=fresh;
        if(freshData)S.data=freshData;
        if(typeof renderView==='function'&&S.data)renderView();
      }else if(typeof document!=='undefined'&&document.querySelector&&document.querySelector('.gate-wrap')&&typeof renderGate==='function'){
        renderGate();
      }
      return true;
    }catch(e){console.warn('[GoogleDriveProvider] aba secundária não aplicou atualização compartilhada:',e);return false;}
  },

  _notifyAccountSnapshotApplied6402(result,source){
    if(window.BorionMultiTab640&&BorionMultiTab640.isLeader&&BorionMultiTab640.isLeader()){
      BorionMultiTab640.notifyAccountUpdated({source:source||'snapshot',profileRemoved:!!(result&&result.profileRemoved)});
    }
  },

  boostLivePolling(durationMs=GOOGLE_DRIVE_LIVE_ACTIVE_WINDOW_MS){
    this._liveActiveUntil=Math.max(this._liveActiveUntil,Date.now()+Math.max(5000,Number(durationMs)||GOOGLE_DRIVE_LIVE_ACTIVE_WINDOW_MS));
    if(this.liveTimer){clearTimeout(this.liveTimer);this.liveTimer=null;}
    this._scheduleNextLivePoll(0);
  },

  _nextLivePollDelay(){
    if(typeof document!=='undefined'&&document.hidden)return GOOGLE_DRIVE_LIVE_POLL_HIDDEN_MS;
    if(Date.now()<this._liveActiveUntil||this.hasPersistedConsolidation()||this.dirty)return GOOGLE_DRIVE_LIVE_POLL_ACTIVE_MS;
    if(Date.now()-this._lastUserActivityAt>2*60*1000)return GOOGLE_DRIVE_LIVE_POLL_IDLE_MS;
    return GOOGLE_DRIVE_LIVE_POLL_NORMAL_MS;
  },

  _scheduleNextLivePoll(delay){
    if(!this.isConnected()||typeof setTimeout!=='function')return;
    if(this.liveTimer)clearTimeout(this.liveTimer);
    this.liveTimer=setTimeout(()=>{this.liveTimer=null;this.checkForRemoteUpdate();},Number.isFinite(delay)?Math.max(0,delay):this._nextLivePollDelay());
  },

  startLivePollLoop(options={}){
    this.stopLivePollLoop();this._livePollStartedAt=Date.now();this._liveActiveUntil=Date.now()+GOOGLE_DRIVE_LIVE_ACTIVE_WINDOW_MS;
    if(window.RemoteUpdateQueue){RemoteUpdateQueue.setApplyHandler((snapshot,meta)=>this._applyRemoteSnapshot642(snapshot,meta,'queued_remote'));RemoteUpdateQueue.setCanApplyHandler(()=>!this.isCriticalSaveInProgress()&&!this.dirty&&!this._syncInFlight&&!this._autosaveInFlight&&!this.hasPersistedPending()&&!this.hasPersistedConsolidation());}
    if(!this._livePollBound&&typeof document!=='undefined'){
      this._livePollBound=true;
      const activity=()=>{const now=Date.now();this._lastUserActivityAt=now;this._liveActiveUntil=Math.max(this._liveActiveUntil,now+15000);};
      ['pointerdown','keydown','touchstart'].forEach(type=>document.addEventListener(type,activity,{passive:true}));
      document.addEventListener('visibilitychange',()=>{if(document.visibilityState==='visible'){this._lastUserActivityAt=Date.now();this.boostLivePolling();}});
      window.addEventListener('online',()=>this.boostLivePolling());
    }
    /* Após o boot acabamos de ler/validar o Drive; não faz sentido pagar outra
       consulta no mesmo milissegundo. O retorno ao app continua disparando boost imediato. */
    const initialDelay=Number(options.initialDelayMs);
    this._scheduleNextLivePoll(Number.isFinite(initialDelay)?Math.max(0,initialDelay):GOOGLE_DRIVE_LIVE_POLL_ACTIVE_MS);
  },
  stopLivePollLoop(){if(this.liveTimer){clearTimeout(this.liveTimer);this.liveTimer=null;}},

  /* V7.10.1 — CAUSA RAIZ DO "GHOST" (lançamento que some depois de atualizar).
     O poll ao vivo baixava o current.json, via que havia edição local pendente
     (this.dirty) e guardava esse snapshot na RemoteUpdateQueue. Só que esse snapshot
     foi lido ANTES da consolidação local — ele não contém o lançamento recém-feito.
     Logo depois, o próprio syncNow, ao terminar com sucesso, chamava
     RemoteUpdateQueue.applyIfSafe(): a fila via que já não havia nada pendente e
     aplicava o snapshot velho por cima de S.data. O lançamento sumia da tela, o
     _lastConsolidatedPayload voltava para a versão anterior e até o cache rápido era
     regravado envenenado — na gravação seguinte a perda virava definitiva.

     A fila nunca conferia a idade do que estava guardando. Agora confere: um snapshot
     só entra se for comprovadamente MAIS NOVO que o current.json que este dispositivo
     já conhece. Um snapshot vencido é descartado (a informação dele já está na base
     atual, por definição), e um snapshot novo que chegue durante um salvamento espera
     na fila em vez de atropelar a edição. */
  _remoteSnapshotIsStale642(freshMeta){
    const incoming=Date.parse((freshMeta&&freshMeta.modifiedTime)||'')||0;
    const known=Date.parse((this.currentFileMeta&&this.currentFileMeta.modifiedTime)||'')||0;
    return !!(incoming&&known&&incoming<=known);
  },

  _localWorkIsPending642(){
    return !!(this.dirty||this._syncInFlight||this._autosaveInFlight||this.hasPersistedPending()||this.hasPersistedConsolidation()||this.isCriticalSaveInProgress());
  },

  async _applyRemoteSnapshot642(data,freshMeta,source='live_remote'){
    if(this._remoteSnapshotIsStale642(freshMeta)){
      console.warn('[GoogleDriveProvider] atualização remota descartada por ser anterior ao current.json já conhecido (origem: '+source+').');
      if(window.BorionPerf)BorionPerf.count('remoteUpdatesDiscardedStale',1);
      return false;
    }
    if(this._localWorkIsPending642()){
      // Há alteração local ainda não confirmada: adia em vez de sobrescrever.
      if(window.RemoteUpdateQueue)RemoteUpdateQueue.enqueue(data,freshMeta);
      if(window.BorionPerf)BorionPerf.count('remoteUpdatesDeferredLocalPending',1);
      return false;
    }
    const result=applyAccountPayloadForLiveUpdate(data);
    this.currentFileMeta=freshMeta||this.currentFileMeta;gdriveWriteCurrentFileCache(this.folderId,this.currentFileMeta);
    this.lastKnownProfileCount=(data.profiles||[]).length;this._lastConsolidatedPayload=data;this._operationBasePayload=null;
    this._storeFastConfirmedCache(data,this.currentFileMeta,source);
    if(window.BorionDataGuard){const counts=BorionDataGuard.countAccountRecords(data);this._lastGoodCounts=counts;BorionDataGuard.writeLastGoodCounts(this.folderId,counts);}
    this._notifyAccountSnapshotApplied6402(result,source);
    if(handleRemovedActiveProfile6402(result,source))return true;
    // V6.44.3 — mesma proteção de js/24-interconnections.js: uma atualização vinda
    // de outro dispositivo não pode repintar a tela por cima de uma edição não
    // salva na aba Integrações (por exemplo, vínculos de categorias e destinos). Os dados já
    // foram aplicados acima; só a repintura fica pendente até a pessoa sair da tela.
    const editingIntegrationSettings=typeof S!=='undefined'&&S.view==='settings'&&S.settingsTab==='integrations';
    if(S.currentProfile&&S.data){if(!editingIntegrationSettings){if(typeof requestAnimationFrame==='function')requestAnimationFrame(()=>renderView());else renderView();}if(typeof toast==='function')toast('Atualizado agora com uma alteração feita em outro dispositivo.');}
    else if(document.querySelector('.gate-wrap')&&(!S.gate||S.gate.mode==='list'))renderGate();
    this.lastSyncAt=Date.now();this.lastSyncError='';this.authRequired=false;
    if(window.BorionSyncState)BorionSyncState.set('SNAPSHOT_CONFIRMED',{source});
    this._refreshStatusUI();this.boostLivePolling(15000);return true;
  },

  async checkForRemoteUpdate(){
    if(this.isCriticalSaveInProgress()){this._scheduleNextLivePoll(500);return false;}
    if(window.BorionMultiTab640&&!BorionMultiTab640.isLeader()){this._scheduleNextLivePoll();return false;}
    if(window.RemoteUpdateQueue&&RemoteUpdateQueue.hasPending()){
      const applied=await RemoteUpdateQueue.applyIfSafe();
      this._scheduleNextLivePoll(applied?GOOGLE_DRIVE_LIVE_POLL_ACTIVE_MS:this._nextLivePollDelay());
      return applied;
    }
    if(this.hasPersistedConsolidation()){const ok=await this.syncNow({source:'live_journal',consolidationOnly:true});this._scheduleNextLivePoll();return ok;}
    if(!this.isConnected()||!this.currentFileId){return false;}
    if(this.dirty||this.conflict||this._liveCheckInFlight||this._syncInFlight||this._autosaveInFlight){this._scheduleNextLivePoll();return false;}
    if(typeof document!=='undefined'&&document.hidden){this._scheduleNextLivePoll();return false;}
    this._liveCheckInFlight=true;
    try{
      const freshMeta=await GoogleDriveFS.getFileMeta(this.currentFileId);
      if(!this.currentFileMeta||!this.currentFileMeta.modifiedTime||!freshMeta.modifiedTime)return false;
      if(freshMeta.modifiedTime===this.currentFileMeta.modifiedTime){if(this.lastSyncError&&!this.dirty){this.lastSyncError='';this.authRequired=false;this._refreshStatusUI();}return false;}
      if(window.BorionSyncState)BorionSyncState.set('REMOTE_CHANGED',{detectedAt:Date.now()});
      if(window.BorionPerf){BorionPerf.count('remoteUpdatesDetected',1);BorionPerf.event('remote_update_detected',{pollMode:this._liveMode||'adaptive'});}
      const data=await GoogleDriveFS.readFile(this.currentFileId,{size:Number(freshMeta&&freshMeta.size)||0});
      const check=validateBorionJson(data);if(!check.valid){console.warn('[GoogleDriveProvider] atualização remota rejeitada pela validação.');return false;}
      if(window.BorionDriveJournal640){const integrity=await BorionDriveJournal640.validateSnapshot(data);if(!integrity.valid){console.warn('[GoogleDriveProvider] atualização remota rejeitada pelo checksum:',integrity.reason);return false;}}
      // V6.46.3 — entre o início desta checagem e aqui, passaram duas idas e
      // vindas de rede (getFileMeta + readFile). Se a pessoa fez uma edição
      // local nesse meio-tempo (this.dirty virou true), aplicar esta atualização
      // remota agora sobrescreveria S.data e apagaria essa edição em andamento —
      // mesma causa da "exclusão que volta". Confere de novo, na hora, e adia
      // pra fila (igual já fazíamos para modal aberto) em vez de aplicar por cima.
      if(!borionLiveUpdateSafeToApplyNow()||this.dirty){
        if(window.RemoteUpdateQueue)RemoteUpdateQueue.enqueue(data,freshMeta);
        this._refreshStatusUI();return false;
      }
      const applied=await this._applyRemoteSnapshot642(data,freshMeta,'live_remote');
      if(applied&&window.BorionPerf)BorionPerf.count('remoteUpdatesApplied',1);
      return applied;
    }catch(e){
      console.warn('[GoogleDriveProvider] checagem de atualização ao vivo falhou (tentativa adaptativa continuará):',e);
      this.lastSyncError=String((e&&e.message)||e||'Falha ao consultar o Google Drive.');this.authRequired=this._isAuthError(e);this._refreshStatusUI();return false;
    }finally{
      this._liveCheckInFlight=false;this._scheduleNextLivePoll();
    }
  },

  /* V6.20.0 — lógica de rodízio compartilhada entre o autosave automático
     ('autosave', 20 slots) e o rodízio de Ctrl+S ('forcesave', 40 slots) — mesma regra
     nos dois: descobre o próximo slot a partir do índice PERSISTIDO desta pasta (nunca
     mais reseta pro slot 1 sozinho por causa de um reload no meio do caminho — ver
     gdriveReadSlotIndex/gdriveWriteSlotIndex), grava o payload nele e avança o índice. */
  async writeRotatingSnapshot(kind, totalSlots, payload){
    const folderId = await this.ensureBackupsFolder();
    const indexProp = kind + 'SlotIndex';
    const slot = (this[indexProp] % totalSlots) + 1;
    const name = kind + '-' + slot + '.json';
    // V6.12.0 — mesma correção da pasta de backups: guarda o ID real do arquivo deste
    // slot assim que descoberto, pra nunca mais precisar buscar por nome de novo (a
    // busca por nome tem consistência eventual + risco de corrida entre abas/sessões,
    // o que gerava arquivo duplicado).
    let fileId = gdriveReadAutosaveFileId(folderId, kind, slot);
    if(fileId && !(await this._folderStillExists(fileId))) fileId = null;
    if(fileId){
      await GoogleDriveFS.updateFile(fileId, payload);
    } else {
      const existing = (await this.findBackupFilesByName(name))[0]||null;
      if(existing){ fileId = existing.id; await GoogleDriveFS.updateFile(fileId, payload); }
      else { fileId = (await GoogleDriveFS.createFile(folderId, name, payload)).id; }
      gdriveWriteAutosaveFileId(folderId, kind, slot, fileId);
    }
    this[indexProp]++;
    gdriveWriteSlotIndex(folderId, kind, this[indexProp]);
  },

  async runAutosaveTick(){
    if(this.isCriticalSaveInProgress()) return false;
    if(!this.isConnected() || !this.autosaveDirtySinceLast) return false;
    if(this._autosaveInFlight) return false;
    this._autosaveInFlight = true;
    const revision = this._autosaveRevision;
    try{
      /* V6.23.4 — corrigido o erro que referenciava `options` e `reason` inexistentes.
         O snapshot agora é construído explicitamente e também pode rodar com a aba em
         segundo plano, evitando que Alt+Tab impeça o arquivo autosave-N.json de nascer. */
      const payload = await buildSharedBackupSnapshot('auto', 'autosave automático do Google Drive');
      // Sempre cria também um ponto de recuperação neste dispositivo. Assim, mesmo
      // que o token do Google expire ou a rede caia, o autosave do minuto não some.
      if(window.storageProvider && typeof storageProvider.createBackup==='function'){
        try{ await storageProvider.createBackup('auto', {payload}); }
        catch(localError){ console.warn('[GoogleDriveProvider] autosave local extra falhou (não crítico):', localError); }
      }
      if(this.dirty && !this._syncInFlight) await this.syncNow({source:'autosave'});
      await this.writeRotatingSnapshot('autosave', GOOGLE_DRIVE_AUTOSAVE_SLOTS, payload);
      this.lastAutosaveAt = Date.now();
      if(revision===this._autosaveRevision) this.autosaveDirtySinceLast = false;
      return true;
    }catch(e){
      console.warn('[GoogleDriveProvider] autosave rotativo falhou (será tentado novamente):', e);
      this.scheduleAutosaveSoon(GOOGLE_DRIVE_AUTOSAVE_RETRY_MS);
      return false;
    }finally{
      this._autosaveInFlight = false;
      if(this.autosaveDirtySinceLast && !this.autosaveKickTimer) this.scheduleAutosaveSoon();
    }
  },

  /* V6.40 — reescrito para eliminar a corrida "last writer wins" descrita no
     pedido: em vez de conferir modifiedTime e sobrescrever current.json
     diretamente, grava uma OPERAÇÃO IMUTÁVEL (arquivo novo, nome único — o
     Drive garante que isso nunca colide) e consolida via merge de três vias
     (js/01e + js/01g). Se a consolidação perder uma corrida contra outro
     dispositivo consolidando ao mesmo tempo, nada se perde: a operação deste
     dispositivo continua existindo como arquivo e entra na próxima
     consolidação (deste ou de qualquer outro dispositivo). */
  /* V7.10.1 — mesma garantia, muito menos rede.
     A versão anterior fazia, a CADA salvamento, cinco downloads e quatro uploads do
     current.json inteiro (ler o atual, subir o backup e reler o backup, subir o
     temporário e reler o temporário, subir o current e reler o current). Num arquivo
     de ~3 MB isso é dezenas de MB de tráfego e vários SHA-256 sobre o texto completo
     só para gravar um lançamento — era daí que vinha a sensação de "salvar demora uma
     eternidade", e piorava exatamente na mesma proporção em que a base cresce.

     Agora:
       1. o conteúdo atual é reaproveitado de quem já o baixou (syncNow acabou de ler
          o current.json para consolidar) em vez de ser baixado de novo;
       2. cada upload é conferido pelo md5Checksum que o próprio Drive devolve na
          resposta do upload — prova byte a byte, custo zero de banda;
       3. sem releitura, o arquivo temporário perde a função: o papel dele era
          garantir que existisse uma cópia íntegra fora do current.json antes de
          sobrescrevê-lo, e o current.previous.json — gravado e comprovado logo acima —
          já é essa cópia.
     Se o Drive não devolver md5Checksum (arquivo antigo, resposta parcial) ou se a
     conferência falhar, o método volta INTEGRALMENTE ao caminho antigo, com temporário
     e releitura. Nenhuma gravação é dada por confirmada sem prova. */
  async _writeCurrentSafely(candidate,requiredOperationId,options={}){
    const backupName='current.previous.json',tempName='current.pending-validation.json';
    const currentBefore=(options&&options.knownCurrent!=null)?options.knownCurrent:await GoogleDriveFS.readFile(this.currentFileId);
    const beforeCheck=await BorionDriveJournal640.validateSnapshot(currentBefore);
    if(!beforeCheck.valid&&!(beforeCheck.reason==='checksum_ausente'&&validateBorionJson(currentBefore).valid))throw new Error('O current.json atual é inválido; substituição bloqueada: '+beforeCheck.reason);

    let backupFile=await GoogleDriveFS.findChild(this.folderId,backupName,'application/json');
    let backupWrite;
    if(backupFile)backupWrite=await GoogleDriveFS.updateFile(backupFile.id,currentBefore);
    else{backupFile=await GoogleDriveFS.createFile(this.folderId,backupName,currentBefore);backupWrite=backupFile;}
    if(backupWrite&&backupWrite.__borionChecksumMismatch)throw new Error('O Google Drive gravou o backup anterior com conteúdo diferente do enviado; gravação cancelada.');
    if(!(backupWrite&&backupWrite.__borionVerified)){
      const backupRead=await GoogleDriveFS.readFile(backupFile.id),backupCheck=await BorionDriveJournal640.validateSnapshot(backupRead);
      if(!backupCheck.valid&&!(backupCheck.reason==='checksum_ausente'&&validateBorionJson(backupRead).valid))throw new Error('Backup anterior do current.json não foi validado; gravação cancelada.');
    }

    // O candidato é validado localmente ANTES de subir, exatamente como o
    // temporário era validado antes de virar current.json.
    const candidateCheck=await BorionDriveJournal640.validateSnapshot(candidate,requiredOperationId||undefined);
    if(!candidateCheck.valid)throw new Error('O snapshot a gravar é inválido: '+candidateCheck.reason);

    const directWrite=await GoogleDriveFS.updateFile(this.currentFileId,candidate);
    if(directWrite&&directWrite.__borionVerified&&!directWrite.__borionChecksumMismatch){
      if(window.BorionPerf)BorionPerf.count('currentWritesVerifiedByChecksum',1);
      return {updated:directWrite,confirmed:candidate,confirmedCheck:candidateCheck,backupFile};
    }

    /* Caminho antigo, preservado como rede de segurança: o Drive não provou a
       gravação, então o Borion confere do jeito caro (temporário + releitura) antes
       de considerar o salvamento concluído. */
    if(window.BorionPerf)BorionPerf.count('currentWritesFellBackToReadback',1);
    let tempFile=await GoogleDriveFS.findChild(this.folderId,tempName,'application/json');
    if(tempFile)await GoogleDriveFS.updateFile(tempFile.id,candidate);else tempFile=await GoogleDriveFS.createFile(this.folderId,tempName,candidate);
    const tempRead=await GoogleDriveFS.readFile(tempFile.id),tempCheck=await BorionDriveJournal640.validateSnapshot(tempRead,requiredOperationId||undefined);
    if(!tempCheck.valid)throw new Error('Arquivo temporário do current.json é inválido: '+tempCheck.reason);
    const updated=await GoogleDriveFS.updateFile(this.currentFileId,tempRead);
    const confirmed=await GoogleDriveFS.readFile(this.currentFileId),confirmedCheck=await BorionDriveJournal640.validateSnapshot(confirmed,requiredOperationId||undefined);
    if(!confirmedCheck.valid)throw new Error('O current.json relido não confirmou a gravação: '+confirmedCheck.reason);
    try{await GoogleDriveFS.trashFile(tempFile.id);}catch(_e){}
    return {updated,confirmed,confirmedCheck,backupFile};
  },
  _scheduleAppliedMaintenance(snapshot){
    const key='borion_journal_maintenance_'+String(this.folderId||''),last=Number(localStorage.getItem(key)||0);if(Date.now()-last<24*60*60*1000)return;
    localStorage.setItem(key,String(Date.now()));
    BorionDriveJournal640.cleanupAppliedOperations(this.folderId,snapshot,{backupValidated:true,deviceGraceSatisfied:true,retentionMs:7*24*60*60*1000,maxKeep:200}).then(result=>{if(result&&result.errors&&result.errors.length)console.warn('[GoogleDriveProvider] manutenção parcial:',result);}).catch(error=>console.warn('[GoogleDriveProvider] manutenção de operações adiada:',error));
  },

  async syncNow(options={}){
    if(!this.isConnected()||!this.currentFileId)return false;
    this._lastSyncStartedAt=Date.now();
    if(window.BorionPerf)BorionPerf.startStage('sync_total',{source:options.source||'unknown'});
    if(!this._isStrictMode()&&window.BorionMultiTab640&&!BorionMultiTab640.isLeader()){
      BorionMultiTab640.requestSync({folderId:this.folderId,source:options.source||'syncNow'});
      return {delegated:true,synced:false};
    }
    if(this.hasPersistedPending()) this.dirty=true;
    if(!this.dirty&&this.hasPersistedConsolidation()) options.consolidationOnly=true;
    if(!this.dirty&&!options.payloadOverride&&!options.consolidationOnly){this._recordSyncSuccess();if(window.BorionSyncState)BorionSyncState.set('SNAPSHOT_CONFIRMED');return true;}
    if(this._syncInFlight){this._syncAgain=true;return false;}
    if(!navigator.onLine){this._recordSyncFailure(new Error(this._isStrictMode()?'Sem internet. O Google Drive não confirmou a alteração.':'Sem internet. Alteração salva somente neste dispositivo.'),{silent:true});if(window.BorionSyncState)BorionSyncState.set('OFFLINE_PENDING');return false;}
    this._syncInFlight=true;
    // V6.46.3 — capturado aqui (antes de qualquer ramo) pra também proteger o
    // caminho de consolidationOnly: se uma edição nova chegar enquanto ESTE
    // syncNow ainda está em trânsito (rede lenta, duas exclusões seguidas...),
    // this._syncRevision muda e os dois caminhos abaixo sabem que não podem
    // sobrescrever S.data do perfil ativo com o resultado que acabaram de
    // confirmar — ver commitPreparedAccountPayload6401.
    const revision=this._syncRevision;
    const fastWalSequenceAtStart=(window.BorionFastWal700&&typeof BorionFastWal700.sequence==='function')
      ?await BorionFastWal700.sequence(this.folderId).catch(()=>0):0;
    if(options.consolidationOnly){
      const requiredOperationId=this._readPersistedConsolidationOperationId();
      try{
        if(window.BorionDurableQueue&&requiredOperationId)await BorionDurableQueue.setState(requiredOperationId,'MERGING').catch(()=>{});
        if(window.BorionSyncState)BorionSyncState.set('MERGING',{operationId:requiredOperationId,source:options.source||'retry'});
        const remoteRaw=await GoogleDriveFS.readFile(this.currentFileId);
        const remoteCheck=validateBorionJson(remoteRaw);if(!remoteCheck.valid)throw new Error('Snapshot remoto inválido: '+remoteCheck.errors.join(' '));
        const result=await BorionDriveJournal640.consolidate(this.folderId,remoteRaw);
        const candidate=await buildMigratedSnapshot6401(result.consolidated);
        const precheck=await BorionDriveJournal640.validateSnapshot(candidate,requiredOperationId||undefined);
        if(!precheck.valid)throw new Error('Consolidação pendente não foi confirmada: '+precheck.reason);
        // Entrou neste ramo porque existe um marcador durável de consolidação/reparo.
        // Portanto grava e relê mesmo quando a operação já constava como aplicada ou
        // quando a pendência era apenas persistir a migração 6401.
        if(window.BorionDurableQueue&&requiredOperationId)await BorionDurableQueue.setState(requiredOperationId,'SNAPSHOT_WRITING').catch(()=>{});
        const safeWrite=await this._writeCurrentSafely(candidate,requiredOperationId||undefined,{knownCurrent:remoteRaw});
        const updated=safeWrite.updated,confirmed=safeWrite.confirmed,confirmedCheck=safeWrite.confirmedCheck;
        this.currentFileMeta=updated||this.currentFileMeta;gdriveWriteCurrentFileCache(this.folderId,this.currentFileMeta);this._lastConsolidatedPayload=confirmed;this._operationBasePayload=this._isStrictMode()?null:cloneAccountValue6401(confirmed);this._storeFastConfirmedCache(confirmed,this.currentFileMeta,'consolidation_confirmed');
        if(window.BorionAccountIntegrity700)await BorionAccountIntegrity700.commitConfirmed(this.folderId,confirmed,'consolidation_readback').catch(e=>{throw Object.assign(e,{code:e&&e.code||'LOCAL_CONFIRMED_GENERATION_FAILED'});});
        if(window.BorionFastWal700&&requiredOperationId&&revision===this._syncRevision)await BorionFastWal700.confirm(this.folderId,requiredOperationId,fastWalSequenceAtStart).catch(()=>{});
        if(window.BorionDurableQueue&&requiredOperationId)await BorionDurableQueue.markSnapshotConfirmed(requiredOperationId).catch(()=>{});
        BorionDriveJournal640.archiveConfirmedOperations(this.folderId,confirmed,result.newlyApplied||[]).then(()=>this._scheduleAppliedMaintenance(confirmed)).catch(e=>console.warn('[GoogleDriveProvider] arquivamento de operação será retomado:',e));
        this._surfaceMergeConflicts(confirmed);try{const staleLocalEdit=revision!==this._syncRevision;const applied=applyAccountPayloadForLiveUpdate(confirmed,{preserveNewerLocalEdit:staleLocalEdit});this._notifyAccountSnapshotApplied6402(applied,'consolidation_retry');handleRemovedActiveProfile6402(applied,'consolidation_retry');}catch(e){console.warn('[GoogleDriveProvider] consolidação confirmada; atualização visual adiada:',e);}
        this._clearConsolidationPending();
        if(typeof clearFinancialProfileOrderPending==='function')clearFinancialProfileOrderPending(this.folderId,confirmed&&confirmed.config&&confirmed.config.profileOrder);
        this.lastSyncError='';this._recordSyncSuccess();
        if(window.BorionSyncState)BorionSyncState.set('SNAPSHOT_CONFIRMED',{operationId:requiredOperationId,checksum:confirmedCheck.checksum});
        return true;
      }catch(e){
        this.lastSyncError='Alteração protegida no Drive, mas ainda não consolidada: '+String(e&&e.message||e);
        this.authRequired=this._isAuthError(e);this._persistConsolidationPending(requiredOperationId);this._scheduleRetry();
        if(window.BorionSyncState)BorionSyncState.set('DRIVE_PROTECTED',{operationId:requiredOperationId,error:this.lastSyncError});
        return false;
      }finally{
        this._syncInFlight=false;this._refreshStatusUI();
      }
    }
    if(window.BorionSyncState)BorionSyncState.set('PROTECTING_DRIVE');
    this._refreshStatusUI();
    let operationProtected=false,operationId=null;
    try{
      const payload=options.payloadOverride||await buildFullBackupPayload();
      const nextCounts=window.BorionDataGuard?BorionDataGuard.countAccountRecords(payload):null;
      const baseline=window.BorionDataGuard?(this._lastGoodCounts||BorionDataGuard.readLastGoodCounts(this.folderId)):null;
      const baselinePayload=this._operationBasePayload||this._lastConsolidatedPayload||null;
      const check=(nextCounts&&baseline)?BorionDataGuard.detectSuspiciousAccountDrop(nextCounts,baseline):{suspicious:false,reasons:[]};
      const tombstoneCovered=check.suspicious&&window.BorionDataGuard?.isSuspiciousDropCoveredByTombstones?.(
        nextCounts,baseline,payload,baselinePayload,check.reasons
      );
      if(check.suspicious&&!tombstoneCovered&&!options.acknowledgeSuspicious){
        const reasonText=BorionDataGuard.describeSuspiciousAccountReasons(check.reasons);this.blockedSuspicious=reasonText;this.lastSyncError='Salvamento bloqueado por segurança: '+reasonText;this.dirty=true;
        if(window.BorionSyncState)BorionSyncState.set('BLOCKED_SUSPICIOUS',{reason:reasonText});this._refreshStatusUI();return false;
      }
      this.blockedSuspicious=null;
      if(window.BorionAccountIntegrity700){
        const previousPayload=this._lastConsolidatedPayload||null;
        const previousProfiles=previousPayload&&Array.isArray(previousPayload.profiles)?previousPayload.profiles:[];
        const deletionCoverage=BorionAccountIntegrity700.profileDeletionCoverage(previousPayload,payload);
        const missingIds=deletionCoverage.missingIds,explicitProfileDeletion=deletionCoverage.explicitProfileDeletion;
        const accountCheck=BorionAccountIntegrity700.validateAccount(payload,{allowEmptyAccount:false,minimumProfileCount:previousProfiles.length,explicitProfileDeletion,activeProfileId:S.currentProfile&&S.currentProfile.id});
        if(!accountCheck.valid){
          const first=accountCheck.errors[0]||{code:'CURRENT_JSON_PARTIAL',message:'Snapshot incompleto.'};
          if(window.BorionDiagnostics700)BorionDiagnostics700.event(first.code,{module:'google-drive-provider',operation:'syncNow.validate',profileId:S.currentProfile&&S.currentProfile.id,error:first.message,context:{errors:accountCheck.errors,warnings:accountCheck.warnings,missingProfileIds:missingIds,uncoveredProfileDeletions:deletionCoverage.uncoveredIds,explicitProfileDeletion}},'error');
          throw Object.assign(new Error(first.message),{code:first.code,validation:accountCheck});
        }
        // O candidato íntegro é salvo localmente antes de qualquer chamada ao Drive.
        await BorionAccountIntegrity700.stageCandidate(this.folderId,payload,options.source||'syncNow');
      }
      operationId=this._queueOperationId||BorionSyncCore.uuid640();this._queueOperationId=operationId;
      if(window.BorionDurableQueue)await BorionDurableQueue.enqueue({id:operationId,operationId,deviceId:this._deviceId||null,sessionId:window.BorionDevice640?BorionDevice640.sessionId():null,profileId:(S.currentProfile&&S.currentProfile.id)||null,schemaVersion:BorionSyncCore.BORION_DATA_SCHEMA_VERSION}).catch(()=>{});
      if(window.BorionFastWal700&&fastWalSequenceAtStart)await BorionFastWal700.bindOperation(this.folderId,operationId,fastWalSequenceAtStart).catch(()=>{});
      const deltaBase=this._operationBasePayload||this._lastConsolidatedPayload||null;
      const delta=BorionSyncCore.createAccountDelta(deltaBase,payload);
      if(!BorionSyncCore.accountDeltaHasChanges(delta)){
        this.dirty=false;this._syncAgain=false;this._queueOperationId=null;
        try{gdriveClearPending(this.folderId);}catch(_e){}
        if(typeof clearFinancialProfileOrderPending==='function')clearFinancialProfileOrderPending(this.folderId,payload&&payload.config&&payload.config.profileOrder);
        this.lastSyncError='';this._recordSyncSuccess();
        if(window.BorionFastWal700&&revision===this._syncRevision)await BorionFastWal700.confirm(this.folderId,operationId||null,fastWalSequenceAtStart).catch(()=>{});
        if(window.BorionSyncState)BorionSyncState.set('SNAPSHOT_CONFIRMED',{unchanged:true});
        return true;
      }
      const operation={
        operationId,deviceId:this._deviceId||null,sessionId:window.BorionDevice640?BorionDevice640.sessionId():null,
        profileId:(S.currentProfile&&S.currentProfile.id)||null,createdAt:new Date().toISOString(),
        schemaVersion:BorionSyncCore.BORION_DATA_SCHEMA_VERSION,format:'account-delta-v2',delta,
        checksum:await BorionSyncCore.checksumOf(delta),forced:!!options.force
      };
      const operationFile=await BorionDriveJournal640.writeOperation(this.folderId,operation);
      operationProtected=true;
      this._persistConsolidationPending(operationId);
      if(window.BorionDurableQueue)await BorionDurableQueue.confirmRemote(operationId,operationFile&&operationFile.id).catch(()=>{});
      if(window.BorionSyncState)BorionSyncState.set('DRIVE_PROTECTED',{operationId});
      this.lastSyncError='Alteração protegida no Drive; aguardando consolidação do snapshot.';
      this._refreshStatusUI();

      if(window.BorionDurableQueue)await BorionDurableQueue.setState(operationId,'MERGING').catch(()=>{});
      if(window.BorionSyncState)BorionSyncState.set('MERGING',{operationId});
      const remoteRaw=await GoogleDriveFS.readFile(this.currentFileId);
      const remoteCheck=validateBorionJson(remoteRaw);if(!remoteCheck.valid)throw new Error('Snapshot remoto inválido: '+remoteCheck.errors.join(' '));
      const result=await BorionDriveJournal640.consolidate(this.folderId,remoteRaw,{requiredOperation:{file:operationFile,op:operation}});
      const precheck=await BorionDriveJournal640.validateSnapshot(result.consolidated,operationId);
      if(!precheck.valid)throw new Error('Consolidação não incorporou a operação '+operationId+': '+precheck.reason);
      if(window.BorionDurableQueue)await BorionDurableQueue.setState(operationId,'SNAPSHOT_WRITING').catch(()=>{});
      const safeWrite=await this._writeCurrentSafely(result.consolidated,operationId,{knownCurrent:remoteRaw});
      const updated=safeWrite.updated,confirmed=safeWrite.confirmed,confirmedCheck=safeWrite.confirmedCheck;

      this.currentFileMeta=updated;gdriveWriteCurrentFileCache(this.folderId,updated);this._lastConsolidatedPayload=confirmed;this._operationBasePayload=this._isStrictMode()?null:cloneAccountValue6401(confirmed);this._storeFastConfirmedCache(confirmed,this.currentFileMeta,'sync_confirmed');
      if(window.BorionAccountIntegrity700)await BorionAccountIntegrity700.commitConfirmed(this.folderId,confirmed,'sync_readback').catch(e=>{throw Object.assign(e,{code:e&&e.code||'LOCAL_CONFIRMED_GENERATION_FAILED'});});
      if(window.BorionDurableQueue)await BorionDurableQueue.markSnapshotConfirmed(operationId).catch(()=>{});
      BorionDriveJournal640.archiveConfirmedOperations(this.folderId,confirmed,result.newlyApplied||[]).then(()=>this._scheduleAppliedMaintenance(confirmed)).catch(e=>console.warn('[GoogleDriveProvider] operação confirmada; arquivamento será retomado:',e));
      this._clearConsolidationPending();
      this._surfaceMergeConflicts(confirmed);
      const staleLocalEdit=revision!==this._syncRevision;
      try{const applied=applyAccountPayloadForLiveUpdate(confirmed,{preserveNewerLocalEdit:staleLocalEdit});this._notifyAccountSnapshotApplied6402(applied,'sync_confirmed');handleRemovedActiveProfile6402(applied,'sync_confirmed');}catch(e){console.warn('[GoogleDriveProvider] snapshot confirmado, mas atualização local da UI foi adiada:',e);}
      this.conflict=false;this.lastKnownProfileCount=(confirmed.profiles||[]).length;
      if(window.BorionDataGuard){const counts=BorionDataGuard.countAccountRecords(confirmed);this._lastGoodCounts=counts;BorionDataGuard.writeLastGoodCounts(this.folderId,counts);}
      this.dirty=staleLocalEdit;this._syncAgain=this.dirty;this._queueOperationId=null;
      if(!this.dirty)try{gdriveClearPending(this.folderId);}catch(e){}
      if(typeof clearFinancialProfileOrderPending==='function')clearFinancialProfileOrderPending(this.folderId,confirmed&&confirmed.config&&confirmed.config.profileOrder);
      this.lastSyncError='';this._recordSyncSuccess();
      if(!staleLocalEdit&&window.BorionFastWal700)await BorionFastWal700.confirm(this.folderId,operationId,fastWalSequenceAtStart).catch(()=>{});
      if(window.RemoteUpdateQueue&&RemoteUpdateQueue.hasPending())setTimeout(()=>RemoteUpdateQueue.applyIfSafe(),0);
      if(window.BorionSyncState)BorionSyncState.set('SNAPSHOT_CONFIRMED',{operationId,checksum:confirmedCheck.checksum});
      return !this.dirty;
    }catch(e){
      this.dirty=true;
      try{gdriveMarkPending(this.folderId);}catch(_e){}
      if(operationProtected){
        const newerLocalEdit=revision!==this._syncRevision;
        this.lastSyncError='Alteração protegida no Drive, mas ainda não consolidada: '+String(e&&e.message||e);
        this.authRequired=this._isAuthError(e);this._persistConsolidationPending(operationId);
        this.dirty=newerLocalEdit;this._queueOperationId=null;
        if(!newerLocalEdit)try{gdriveClearPending(this.folderId);}catch(_e){}
        this._scheduleRetry();
        if(window.BorionSyncState)BorionSyncState.set('DRIVE_PROTECTED',{operationId,error:this.lastSyncError});
        console.warn('[GoogleDriveProvider] operação protegida; consolidação será repetida:',e);
        return !newerLocalEdit;
      }else{
        this._recordSyncFailure(e,{silent:options.source==='retry'});
        if(window.BorionSyncState)BorionSyncState.set(this.authRequired?'AUTH_REQUIRED':'ERROR');
      }
      return false;
    }finally{
      this._syncInFlight=false;this._refreshStatusUI();this._refreshPendingQueueCount().catch(()=>{});
      if(window.BorionPerf)BorionPerf.endStage('sync_total',{durationMs:Date.now()-this._lastSyncStartedAt});
      if(this._syncAgain&&!this._forceRequested){this._syncAgain=false;this.dirty=true;setTimeout(()=>this.syncNow({source:'follow_up'}),0);}
      else if((this.dirty||this.hasPersistedConsolidation())&&!this.conflict&&!this.blockedSuspicious)this._scheduleRetry();
    }
  },

  /* V6.40 — item 24 do pedido (tela de resolução de conflitos): registra os
     conflitos de campo/edição-x-exclusão encontrados pela consolidação mais
     recente em BorionSyncState, sem bloquear nada — os dois lados do conflito
     já foram preservados pelo merge (ver 01e); isto só torna a existência do
     conflito visível para quem for revisar em Configurações → Nuvem. Nenhum
     dado é apagado aqui; é só um índice para leitura humana depois. */
  _surfaceMergeConflicts(consolidated){
    try{
      const all = [];
      Object.keys((consolidated && consolidated.dataByProfile) || {}).forEach(pid=>{
        const meta = consolidated.dataByProfile[pid] && consolidated.dataByProfile[pid].__syncMeta;
        if(meta && Array.isArray(meta.conflicts) && meta.conflicts.length){
          meta.conflicts.forEach(c=>all.push(Object.assign({profileId:pid}, c)));
        }
      });
      this.pendingMergeConflicts = all;
      if(all.length && window.BorionSyncState) BorionSyncState.set('CONFLICT', {conflicts: all});
    }catch(e){ console.warn('[GoogleDriveProvider] falha ao coletar conflitos de merge (não crítico):', e); }
  },

  /* V6.37.0 — mesma checagem de queda suspeita do syncNow(), só que usada pelo
     Ctrl+S/forceSyncNow. Continua bloqueando por padrão mesmo sendo uma ação
     explícita — "forçar" deveria resolver um CONFLITO de versões, não abrir
     uma exceção para gravar uma base vazia por engano. Quem chama pode passar
     options.acknowledgeSuspicious=true depois de confirmar com a pessoa (ex.:
     um diálogo "tem certeza?") para prosseguir mesmo assim. */
  _assertSafeToForceWrite(payload, options={}){
    if(!window.BorionDataGuard || options.acknowledgeSuspicious) return;
    const nextCounts = BorionDataGuard.countAccountRecords(payload);
    const baseline = this._lastGoodCounts || BorionDataGuard.readLastGoodCounts(this.folderId);
    const baselinePayload = this._operationBasePayload || this._lastConsolidatedPayload || null;
    const check = baseline ? BorionDataGuard.detectSuspiciousAccountDrop(nextCounts, baseline) : { suspicious:false, reasons:[] };
    const tombstoneCovered = check.suspicious && BorionDataGuard.isSuspiciousDropCoveredByTombstones?.(
      nextCounts, baseline, payload, baselinePayload, check.reasons
    );
    if(check.suspicious && !tombstoneCovered){
      const reasonText = BorionDataGuard.describeSuspiciousAccountReasons(check.reasons);
      const err = new Error('Salvamento bloqueado por segurança: os dados desta sessão parecem menores que o esperado (' + reasonText + '). Nada foi substituído no Google Drive. Se isso for esperado (ex.: você excluiu bastante coisa de propósito), confirme novamente para continuar.');
      err.code = 'SUSPICIOUS_ACCOUNT_DROP';
      err.reasons = check.reasons;
      throw err;
    }
  },

  /* V6.19.0 — "Ctrl+S": ignora a checagem de conflito de propósito e grava o estado
     local por cima do que estiver no Drive agora — é o botão de escape explícito pra
     quando a pessoa sabe que a versão dela é a certa e só quer resolver o conflito.
     V6.20.0 — além de current.json, cada Ctrl+S agora também grava num rodízio próprio
     de até 40 slots (forcesave-1.json...forcesave-40.json), pra dar um histórico dos
     momentos em que você mesmo pediu pra salvar — ver writeRotatingSnapshot(). Isso é
     redundância de segurança; se falhar (rede, etc.) não desfaz o Ctrl+S em si, que já
     terminou com sucesso no current.json. */
  /* V6.40 — item 16 do pedido: Ctrl+S deixa de significar "sobrescrever a
     versão remota mesmo que outro dispositivo tenha dados mais novos". Agora
     ele grava uma operação imutável (mesmo mecanismo do syncNow normal) e
     consolida com merge de três vias — a única diferença do fluxo automático
     é que Ctrl+S dispara isso IMEDIATAMENTE, sem esperar o debounce de 250ms,
     e sempre grava também no rodízio forcesave (histórico dos momentos em que
     você mesmo pediu pra salvar). Nada aqui decide "minha versão vale mais" —
     quem decide é o merge, como em qualquer outra sincronização. */
  async forceSyncNow(options={}){
    if(!this.isConnected()||!this.currentFileId)return false;
    if(!this._isStrictMode()&&window.BorionMultiTab640&&!BorionMultiTab640.isLeader()){
      BorionMultiTab640.requestSync({folderId:this.folderId,source:'force'});
      return {delegated:true,synced:false};
    }
    if(this._forceSavePromise)return this._forceSavePromise;
    this._forceRequested=true;
    this._forceSavePromise=(async()=>{
      clearTimeout(this.syncTimer);
      const payload=options.payload||await buildFullBackupPayload();
      this._assertSafeToForceWrite(payload,options);
      this.dirty=true;this._syncRevision++;
      const ok=await this.syncNow({source:'force',payloadOverride:payload,force:true,acknowledgeSuspicious:options.acknowledgeSuspicious});
      if(ok===true){
        try{await this.writeRotatingSnapshot('forcesave',GOOGLE_DRIVE_FORCESAVE_SLOTS,payload);}
        catch(backupError){
          // O current.json já foi consolidado, relido e validado. Falha do histórico
          // auxiliar não pode transformar um salvamento confirmado em falha fatal.
          console.warn('[GoogleDriveProvider] current.json confirmado; backup forcesave adiado:',backupError);
        }
      }
      return ok;
    })();
    try{return await this._forceSavePromise;}
    finally{this._forceRequested=false;this._forceSavePromise=null;}
  },

  async ensureBackupsFolder(){
    if(this._backupsFolderPromise) return this._backupsFolderPromise;
    this._backupsFolderPromise=(async()=>{
      let folders=await GoogleDriveFS.findChildren(this.folderId,'backups','application/vnd.google-apps.folder');
      if(!folders.length){
        const created=await GoogleDriveFS.createFolder(this.folderId,'backups');
        const relisted=await GoogleDriveFS.findChildren(this.folderId,'backups','application/vnd.google-apps.folder');
        folders=relisted.slice();
        if(created&&created.id&&!folders.some(f=>f.id===created.id))folders.push(Object.assign({parents:[this.folderId]},created));
      }
      const seen=new Set();folders=folders.filter(f=>f&&f.id&&!seen.has(f.id)&&(seen.add(f.id),true));
      folders.sort((a,b)=>String(a.createdTime||'').localeCompare(String(b.createdTime||''))||String(a.id).localeCompare(String(b.id)));
      if(!folders.length)throw new Error('Não foi possível localizar/criar a pasta de backups.');
      // Canônica determinística em todos os dispositivos. O ID local é apenas cache
      // diagnóstico e é revalidado em cada descoberta, nunca autoridade exclusiva.
      const canonical=folders[0];
      this._backupsFolderId=canonical.id;this._backupsFolderIds=folders.map(f=>f.id);
      this._backupsFolderDuplicates=folders.slice(1).map(f=>f.id);
      gdriveWriteBackupsFolderId(this.folderId,canonical.id);
      if(this._backupsFolderDuplicates.length)console.warn('[GoogleDriveProvider] pastas backups duplicadas detectadas; todas serão consideradas:',this._backupsFolderDuplicates);
      return canonical.id;
    })();
    try{return await this._backupsFolderPromise;}finally{this._backupsFolderPromise=null;}
  },

  async findBackupFilesByName(name){
    await this.ensureBackupsFolder();
    const all=[],seen=new Set();
    for(const folderId of this._backupsFolderIds){
      const files=await GoogleDriveFS.findChildren(folderId,name);
      for(const f of files)if(f&&f.id&&!seen.has(f.id)){seen.add(f.id);all.push(f);}
    }
    return all.sort((a,b)=>String(a.createdTime||'').localeCompare(String(b.createdTime||''))||String(a.id).localeCompare(String(b.id)));
  },

  async createBackup(reason, options={}){
    reason = reason || 'manual';
    const folderId = await this.ensureBackupsFolder();
    const payload = options.payload ? options.payload : await buildSharedBackupSnapshot(reason, reason);
    const ts = String(payload.snapshotBaseDate||payload.exportedAt||new Date().toISOString()).replace(/[:.]/g, '-');
    const name = 'backup_' + ts + '_v' + BORION_APP_VERSION + '_' + reason + '.json';
    const created = await GoogleDriveFS.createFile(folderId, name, payload);
    this.pruneBackupsBySize().catch(e=>console.warn('[GoogleDriveProvider] limpeza automática de backups falhou (não crítico):', e));
    return { id: created.id, name, createdAt: Date.now(), reasonType: reason, snapshotId:payload.snapshotId||null, snapshotChecksum:payload.snapshotChecksum||'' };
  },

  /* Limpeza conservadora: pagina todas as pastas duplicadas, preserva backups
     manuais/pré-migração e move os demais para a lixeira — nunca DELETE definitivo. */
  async pruneBackupsBySize(maxBytes){
    maxBytes=maxBytes||GOOGLE_DRIVE_BACKUP_MAX_BYTES;
    const files=await this.listBackups({includeSize:true});
    files.sort((a,b)=>String(b.modifiedTime||'').localeCompare(String(a.modifiedTime||''))||String(a.id).localeCompare(String(b.id)));
    let cumulative=0;const toTrash=[];
    const protectedReasons=['manual','manual_quick','manual_drive_local','before_import','before_restore','before_schema_migration'];
    for(const f of files){
      cumulative+=Number(f.size||0);
      const name=String(f.name||'');
      const protectedFile=name.includes('backup_original_pre_migracao_')||protectedReasons.some(r=>name.endsWith('_'+r+'.json'));
      if(cumulative>maxBytes&&!protectedFile)toTrash.push(f.id);
    }
    let trashed=0;
    for(const id of toTrash){
      try{await GoogleDriveFS.trashFile(id);trashed++;}
      catch(e){console.warn('[GoogleDriveProvider] falha ao mover backup antigo para a lixeira ('+id+'):',e);break;}
    }
    return {trashed,totalBytes:cumulative,interrupted:trashed<toTrash.length};
  },

  async listBackups(options={}){
    await this.ensureBackupsFolder();
    const all=[],seen=new Set();
    for(const folderId of this._backupsFolderIds){
      const files=await GoogleDriveFS.listChildren(folderId,{maxItems:250000,maxPages:1000,fields:'nextPageToken,files(id,name,modifiedTime,createdTime,size,parents)'});
      for(const f of files)if(f&&f.id&&!seen.has(f.id)){seen.add(f.id);all.push(f);}
    }
    all.sort((a,b)=>String(b.modifiedTime||'').localeCompare(String(a.modifiedTime||''))||String(a.id).localeCompare(String(b.id)));
    return all.map(f=>({id:f.id,name:f.name,modifiedTime:f.modifiedTime,createdTime:f.createdTime,size:options.includeSize?Number(f.size||0):undefined,parents:f.parents||[]}));
  },

  _backupEncryptionMarker(){return 'borion_drive_trust_backups_v1_'+this.folderId;},
  _backupEncryptionQueueKey(){return 'borion_drive_trust_backups_queue_v1_'+this.folderId;},
  _isMobileDevice(){return /Android|iPhone|iPad|iPod/i.test(navigator.userAgent||'')||!!window.matchMedia?.('(pointer: coarse)')?.matches;},

  scheduleBackupEncryptionMigration(delay=15000){
    if(!this.folderId||this._isMobileDevice()||localStorage.getItem(this._backupEncryptionMarker())==='1')return;
    if(!BorionSecureVault.status().unlocked)return;
    if(this._backupEncryptionTimer)clearTimeout(this._backupEncryptionTimer);
    this._backupEncryptionTimer=setTimeout(()=>{
      this._backupEncryptionTimer=null;
      this.migrateBackupEncryption().catch(error=>{
        console.warn('[GoogleDriveProvider] A conversão de um backup antigo será tentada novamente mais tarde, sem bloquear o uso:',error);
        this.scheduleBackupEncryptionMigration(120000);
      });
    },delay);
  },

  async migrateBackupEncryption(){
    if(this._backupEncryptionInFlight||this.dirty||this._syncInFlight||this._autosaveInFlight||this.hasPersistedPending()||this.hasPersistedConsolidation()){
      this.scheduleBackupEncryptionMigration(30000);return 0;
    }
    this._backupEncryptionInFlight=true;
    try{
      let files=null;
      try{files=JSON.parse(localStorage.getItem(this._backupEncryptionQueueKey())||'null');}catch(_error){files=null;}
      if(!Array.isArray(files)){
        files=(await this.listBackups({includeSize:false})).map(file=>({id:file.id,name:file.name}));
        localStorage.setItem(this._backupEncryptionQueueKey(),JSON.stringify(files));
      }
      const file=files[0];
      if(!file){
        localStorage.setItem(this._backupEncryptionMarker(),'1');
        localStorage.removeItem(this._backupEncryptionQueueKey());
        return 0;
      }
      let migrated=0;
      const preserveOriginal=/original_criptografado_pre_remocao_senha/i.test(String(file.name||''));
      const raw=await GoogleDriveFS.readRawJson(file.id);
      if(!preserveOriginal&&BorionSecureVault.isEnvelope(raw)&&raw.appId==='borion-finance'){
        const activeVault=BorionSecureVault.status();
        if(!activeVault.unlocked||activeVault.vaultId!==raw.vaultId){
          files.shift();
          localStorage.setItem(this._backupEncryptionQueueKey(),JSON.stringify(files));
          this.scheduleBackupEncryptionMigration(15000);
          return 0;
        }
        const plain=await BorionSecureVault.open(raw,{interactive:false});
        const plainCheck=validateBorionJson(plain);
        if(!plainCheck.valid)throw new Error('O backup '+file.name+' foi aberto, mas não passou na validação antes da conversão.');
        await GoogleDriveFS.updateFile(file.id,plain);
        const confirmed=await GoogleDriveFS.readRawJson(file.id);
        const confirmedCheck=validateBorionJson(confirmed);
        if(BorionSecureVault.isEnvelope(confirmed)||!confirmedCheck.valid)throw new Error('A conversão do backup '+file.name+' para acesso pelo Google Drive não foi confirmada.');
        BorionSecureVault.markMigrated();
        migrated=1;
      }
      files.shift();
      localStorage.setItem(this._backupEncryptionQueueKey(),JSON.stringify(files));
      this.scheduleBackupEncryptionMigration(15000);
      return migrated;
    }finally{this._backupEncryptionInFlight=false;}
  },

  async restoreBackup(fileId){
    const data = await GoogleDriveFS.readFile(fileId);
    const check = validateBorionJson(data);
    if(!check.valid) throw new Error('Backup corrompido: ' + check.errors.join(' '));
    await this.createBackup('before_restore');
    applyAccountPayloadSilently(data);
    this.lastKnownProfileCount = (data.profiles || []).length;
    this.dirty = true;
    await this.syncNow();
  },

  /* V6.7.0 — grava o JSON de UM perfil específico (não a conta inteira) como arquivo
     separado dentro da pasta "backups" no Drive — pedido pra organizar um arquivo por
     pessoa (perfil-pedro.json, perfil-amanda.json, perfil-marco.json...), redundante
     com o current.json completo, só que mais fácil de identificar de qual pessoa é. */
  async exportSingleProfileToDrive(profileId){
    const p = (S.profiles || []).find(x=>x.id===profileId);
    if(!p) throw new Error('Perfil não encontrado.');
    let data = (S.currentProfile && S.currentProfile.id===profileId && S.data) ? S.data : getProfileData(profileId);
    if(!data && typeof idbGetProfileData === 'function') data = await idbGetProfileData(profileId);
    data = migrateData(data || emptyData(), {profileId});
    const payload = {
      type: 'multicap-profile-backup', version: 2, exportedAt: new Date().toISOString(),
      profile: { id: p.id, name: p.name, email: p.email, passwordHash: p.passwordHash, salt: p.salt, avatarColor: p.avatarColor, avatarImage: p.avatarImage },
      data
    };
    const folderId = await this.ensureBackupsFolder();
    const safeName = (p.name || 'perfil').toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/[^a-z0-9]+/g, '-').replace(/(^-|-$)/g, '');
    const name = 'perfil-' + safeName + '-' + new Date().toISOString().slice(0, 10) + '.json';
    const existing = await GoogleDriveFS.findChild(folderId, name);
    const created = existing ? await GoogleDriveFS.updateFile(existing.id, payload) : await GoogleDriveFS.createFile(folderId, name, payload);
    return { id: created.id, name };
  },

  resetLoginAttempt(){
    GoogleDriveAuth.resetLoginAttempt();
    this.stopAutosaveLoop();
    this.stopLivePollLoop();
    if(this.syncTimer){clearTimeout(this.syncTimer);this.syncTimer=null;}
    if(this.autosaveKickTimer){clearTimeout(this.autosaveKickTimer);this.autosaveKickTimer=null;}
    if(this._backupEncryptionTimer){clearTimeout(this._backupEncryptionTimer);this._backupEncryptionTimer=null;}
    this._backupEncryptionInFlight=false;
    this.folderId=null;this.folderName=null;this.currentFileId=null;this.currentFileMeta=null;
    this._backupsFolderId=null;this._backupsFolderIds=[];this._backupsFolderDuplicates=[];this._backupsFolderPromise=null;
    this.conflict=false;this.dirty=false;this.authRequired=false;this.lastSyncError='';
    this._strictReconnectPromise=null;this._strictReconnectInProgress=false;
    this._syncInFlight=false;this._syncAgain=false;this._forceRequested=false;this._forceSavePromise=null;
    this._lastConsolidatedPayload=null;this._operationBasePayload=null;this._queueOperationId=null;
    this.pendingMergeConflicts=[];this._clearRetry();
    // IDs de pasta, dados locais e alterações pendentes persistidas são mantidos.
    // Só o estado transitório da tentativa de login é descartado.
    return true;
  },

  disconnect(){
    // v7.0 SECURITY — inicia a cópia local antes de descartar pasta/token.
    try{
      if(window.BorionFastWal700&&S&&S.currentProfile&&S.data)BorionFastWal700.persistCurrent({reason:'google_disconnect',folderId:this.folderId});
      if(window.BorionSecurity700&&S&&S.currentProfile&&S.data)BorionSecurity700.captureCurrent('google_disconnect',{immediate:true});
    }catch(e){console.warn('[GoogleDriveProvider] proteção local ao sair foi adiada:',e);}
    GoogleDriveAuth.signOut();
    this.stopAutosaveLoop();
    this.stopLivePollLoop();
    if(this._backupEncryptionTimer){clearTimeout(this._backupEncryptionTimer);this._backupEncryptionTimer=null;}
    this._backupEncryptionInFlight=false;
    this.folderId = null; this.currentFileId = null; this.currentFileMeta = null;
    this._backupsFolderId=null;this._backupsFolderIds=[];this._backupsFolderDuplicates=[]; this.conflict = false; this.dirty = false;
    this.autosaveDirtySinceLast = false; this._forceRequested = false; this._forceSavePromise = null;
    this._lastGoodCounts = null; this.blockedSuspicious = null;
    this._lastConsolidatedPayload = null; this._operationBasePayload = null; this._queueOperationId = null;
    this.pendingMergeConflicts = [];
    this._clearRetry(); this.lastSyncAt=0; this.lastSyncError=''; this.authRequired=false;
    this._strictReconnectPromise=null;this._strictReconnectInProgress=false;
    setStorageMode(null);
  },

  getStatus(){
    return {
      connected: this.isConnected(),
      email: GoogleDriveAuth.user ? GoogleDriveAuth.user.email : null,
      folderId: this.folderId,
      folderName: this.folderName || null,
      folderLink: this.folderId ? ('https://drive.google.com/drive/folders/' + this.folderId) : null,
      pending: this.dirty || this.hasPersistedPending() || this.hasPersistedConsolidation(),
      conflict: this.conflict,
      blockedSuspicious: this.blockedSuspicious || null,
      lastSyncAt:this.lastSyncAt||0,
      lastSyncDurationMs:this._lastSyncDurationMs||0,
      pendingRemoteUpdate:!!(window.RemoteUpdateQueue&&RemoteUpdateQueue.hasPending()),
      livePollMode:Date.now()<this._liveActiveUntil?'active':(Date.now()-this._lastUserActivityAt>2*60*1000?'idle':'normal'),
      lastSyncError:this.lastSyncError||'',
      authRequired:!!this.authRequired
    };
  }
};

window.GoogleDriveProvider = GoogleDriveProvider;

/* V6.38.0 — além do poll de fundo (GOOGLE_DRIVE_LIVE_POLL_MS), confere na hora
   quando a pessoa volta pro app (troca de aba, tira do segundo plano no celular) —
   é exatamente o momento em que mais faz sentido já estar atualizado, sem esperar
   o próximo tick do timer. */
async function borionEnsureStrictReadyFromLifecycle(source){
  const p=window.GoogleDriveProvider;
  if(!p||!p._isStrictMode()||p.isStrictCloudReady())return true;
  if(!navigator.onLine){p.lockStrictCloud('Conexão necessária. O Borion usa o Google Drive como fonte única e não abre nem altera dados offline.',null,source);return false;}
  if(p.isConnected()&&!p.authRequired){
    try{await GoogleDriveAuth.ensureFreshToken(false);}catch(e){p.authRequired=p._isAuthError(e);p.lastSyncError=String(e&&e.message||e);}
  }
  if(p.isStrictCloudReady())return true;
  if(p.authRequired)p.lockStrictCloud('A sessão do Google expirou. Confirme o login para continuar.',null,source);
  else p._deferStrictRetry(source+'_refresh');
  return false;
}

if(typeof document!=='undefined'){
  document.addEventListener('visibilitychange',async()=>{
    if(document.visibilityState==='visible'&&window.GoogleDriveProvider&&GoogleDriveProvider.isConnected()){
      if(GoogleDriveProvider.isAuthFlowInProgress()||GoogleDriveProvider.isCriticalSaveInProgress())return;
      if(!(await borionEnsureStrictReadyFromLifecycle('visibilitychange')))return;
      if(GoogleDriveProvider.dirty||GoogleDriveProvider.hasPersistedPending()||GoogleDriveProvider.hasPersistedConsolidation())GoogleDriveProvider.resumePendingSync('visibility');
      else GoogleDriveProvider.checkForRemoteUpdate();
    }
  });

  document.addEventListener('pointerdown',event=>{
    if(!window.GoogleDriveProvider||!GoogleDriveProvider._isStrictMode()||GoogleDriveProvider.isAuthFlowInProgress()||GoogleDriveProvider.isCriticalSaveInProgress())return;
    const target=event.target&&event.target.closest?event.target.closest('#gdrive_strict_reconnect'):null;
    if(target||GoogleDriveProvider.isStrictCloudReady())return;
    // V7.11.7 — achado real: este guard só liberava o botão #gdrive_strict_reconnect.
    // Todo clique em QUALQUER outro botão de uma tela de login/recuperação (Voltar
    // para o login, Escolher pasta manualmente, Continuar com Google na tela de
    // entrada, Limpar tudo e reconectar) também caía aqui, era bloqueado com
    // preventDefault/stopImmediatePropagation e só re-mostrava a MESMA tela de
    // bloqueio — a pessoa clicava nos botões de saída e "nada acontecia", presa num
    // loop sem nenhuma ação possível. O propósito do guard é proteger a TELA DO APP
    // (impedir lançar algo sem o Drive confirmado); ele nunca deveria interceptar
    // cliques dentro de uma tela de login/gate/recuperação — lá a pessoa já está
    // tentando resolver o problema, e essas telas cuidam da própria lógica.
    /* V7.12.6 — achado real: o mesmo bug do V7.11.7 (guard bloqueando clique
       dentro de telas de login/recuperação) também acontecia com o modal de
       confirmação ("Criar pasta nova?") aberto POR CIMA da tela de login — o
       modal renderiza em #modal-root, um container irmão de .gate-card, não
       dentro dela, então .closest('.gate-card,...') não achava nada e o clique
       em "Criar pasta nova" era bloqueado sem nenhum aviso visível: parecia
       que o botão simplesmente não fazia nada. Agora também libera qualquer
       clique dentro de #modal-root sempre que uma tela de login/gate/boot
       estiver na tela — modais abertos nesse contexto são sempre parte do
       próprio fluxo de recuperação, nunca uma ação dentro do app financeiro. */
    const onGateScreen=(event.target&&event.target.closest&&event.target.closest('.gate-card,.borion-boot-card,#borion-boot,#modal-root'))
      ||!!document.querySelector('.gate-card,.borion-boot-card,#borion-boot');
    if(onGateScreen)return;
    // Token apenas perto do vencimento: renova em paralelo e deixa o clique seguir.
    // queueSave() entra na fila única e só confirma depois do token válido.
    if(navigator.onLine&&GoogleDriveProvider.isConnected()&&!GoogleDriveProvider.authRequired){
      borionEnsureStrictReadyFromLifecycle('pointerdown_refresh');
      return;
    }
    const appOpen=!!(typeof S!=='undefined'&&S&&S.currentProfile&&S.data&&document.querySelector('.shell,#view-root'));
    if(appOpen&&navigator.onLine&&!GoogleDriveProvider.authRequired){borionEnsureStrictReadyFromLifecycle('pointerdown_nonblocking');return;}
    event.preventDefault();event.stopImmediatePropagation();
    GoogleDriveProvider.lockStrictCloud(!navigator.onLine?'Conexão necessária. O Borion não trabalha com dados financeiros offline.':'A sessão do Google precisa ser confirmada antes de usar o app.',null,'pointerdown_guard');
  },true);

  const strictGuardEvent=event=>{
    if(!window.GoogleDriveProvider||!GoogleDriveProvider._isStrictMode()||GoogleDriveProvider.isAuthFlowInProgress()||GoogleDriveProvider.isCriticalSaveInProgress())return;
    const target=event.target&&event.target.closest?event.target.closest('#gdrive_strict_reconnect'):null;
    if(target||GoogleDriveProvider.isStrictCloudReady())return;
    const onGateScreen=(event.target&&event.target.closest&&event.target.closest('.gate-card,.borion-boot-card,#borion-boot,#modal-root'))
      ||!!document.querySelector('.gate-card,.borion-boot-card,#borion-boot');
    if(onGateScreen)return;
    if(navigator.onLine&&GoogleDriveProvider.isConnected()&&!GoogleDriveProvider.authRequired){
      borionEnsureStrictReadyFromLifecycle('input_refresh');
      return;
    }
    const appOpen=!!(typeof S!=='undefined'&&S&&S.currentProfile&&S.data&&document.querySelector('.shell,#view-root'));
    if(appOpen&&navigator.onLine&&!GoogleDriveProvider.authRequired){borionEnsureStrictReadyFromLifecycle('input_nonblocking');return;}
    event.preventDefault();event.stopImmediatePropagation();
    GoogleDriveProvider.lockStrictCloud(!navigator.onLine?'Conexão necessária. O Borion não trabalha com dados financeiros offline.':'A sessão do Google precisa ser confirmada antes de usar o app.',null,'submit_keydown_guard');
  };
  document.addEventListener('submit',strictGuardEvent,true);
  document.addEventListener('keydown',event=>{if(event.key==='Tab')return;strictGuardEvent(event);},true);
}
if(typeof window!=='undefined'){
  window.addEventListener('focus',async()=>{
    if(!window.GoogleDriveProvider||!GoogleDriveProvider.isConnected()||GoogleDriveProvider.isAuthFlowInProgress()||GoogleDriveProvider.isCriticalSaveInProgress())return;
    if(!(await borionEnsureStrictReadyFromLifecycle('window_focus')))return;
    if(GoogleDriveProvider.dirty||GoogleDriveProvider.hasPersistedPending()||GoogleDriveProvider.hasPersistedConsolidation())GoogleDriveProvider.resumePendingSync('focus');
    else GoogleDriveProvider.checkForRemoteUpdate();
  });
  window.addEventListener('online',()=>{
    if(window.GoogleDriveProvider&&GoogleDriveProvider.isConnected())GoogleDriveProvider.requestStrictCommit('online_recovery');
  });
  window.addEventListener('offline',()=>{
    if(window.GoogleDriveProvider&&GoogleDriveProvider.isConnected()&&GoogleDriveProvider._isStrictMode()){
      GoogleDriveProvider.lockStrictCloud('Conexão necessária. O Borion foi pausado porque o Google Drive é a fonte única dos dados.',null,'offline_event');return;
    }
    if(window.GoogleDriveProvider&&GoogleDriveProvider.isConnected()&&(GoogleDriveProvider.dirty||GoogleDriveProvider.hasPersistedPending()||GoogleDriveProvider.hasPersistedConsolidation())){
      GoogleDriveProvider.lastSyncError='Sem internet. A alteração está salva somente neste dispositivo por enquanto.';
      GoogleDriveProvider.authRequired=false;
      GoogleDriveProvider._refreshStatusUI();
    }
  });
}

/* Tela de onboarding pra pasta compartilhada que ainda não tem nenhum current.json —
   pede pra escolher entre importar um JSON antigo (ex: exportado do Supabase) ou
   começar do zero, em vez de criar um arquivo vazio silenciosamente. */
function renderGoogleDriveOnboarding(){
  applyFont(); applyTheme();
  ensureBorionVersionBadge();
  // V6.46.25 — achado real do loop do Marco: quando connect() termina numa
  // pasta vazia, BorionStrictDrive já está ativo (activate() roda antes de
  // decidir qual tela mostrar) mas currentFileId ainda não existe DE PROPÓSITO
  // — é isso que "Começar do zero"/"Importar" vão criar. Os guards de
  // pointerdown/submit/keydown não sabiam disso: viam isStrictCloudReady()
  // false e travavam o PRÓPRIO clique nesses botões antes do onclick deles
  // rodar, mostrando "sessão expirada" sem nenhuma tentativa real de conexão
  // ter falhado. _onboarding avisa esses guards que esse estado é esperado.
  if(window.GoogleDriveProvider)GoogleDriveProvider._onboarding=true;
  const root = document.getElementById('root');
  const body=`
    <div class="gate-auth-note">Não existe um current.json nesta pasta ainda. Escolha como deseja iniciar o Borion.</div>
    <div class="gate-auth-group gate-auth-group-compact">
      <button class="btn btn-primary btn-block" id="gdrive_start_fresh">Começar do zero</button>
      <button class="btn btn-secondary btn-block" id="gdrive_import_old">Importar JSON existente</button>
      <input type="file" id="gdrive_import_file" accept="application/json" style="display:none;">
      <div class="gate-auth-links"><button class="link-btn" id="gdrive_onboarding_back">Voltar para o login</button></div>
    </div>`;
  root.innerHTML = borionEntryScreenHTML({title:'Primeiro acesso ao Google Drive',subtitle:'Ainda não encontramos uma base do Borion nesta pasta.',bodyHTML:body,cardClass:'gate-card gate-card-auth gate-card-issue'});
  document.getElementById('gdrive_start_fresh').onclick = async ()=>{
    try{ await GoogleDriveProvider.createEmptyCurrentFile(); S.gate={mode:'list',error:''}; renderGate(); }
    catch(e){ alert(e.message||String(e)); }
    finally{ GoogleDriveProvider._onboarding=false; }
  };
  document.getElementById('gdrive_import_old').onclick = ()=>{ document.getElementById('gdrive_import_file').click(); };
  document.getElementById('gdrive_import_file').onchange = async (ev)=>{
    const file = ev.target.files[0]; if(!file) return;
    try{
      const text = await file.text();
      const obj = JSON.parse(text);
      const check = validateBorionJson(obj);
      if(!check.valid){ alert(check.errors.join(' ')); return; }
      const created = await GoogleDriveFS.createFile(GoogleDriveProvider.folderId, 'current.json', obj);
      GoogleDriveProvider.currentFileId = created.id;
      GoogleDriveProvider.currentFileMeta = created;
      await GoogleDriveProvider.ensureCurrentPreviousBaseline(obj);
      GoogleDriveProvider.lastKnownProfileCount = (obj.profiles || []).length;
      applyAccountPayloadSilently(obj);
      S.gate = { mode: 'list', error: '' };
      renderGate();
    }catch(e){ alert('Arquivo inválido: ' + (e.message || String(e))); }
    finally{ GoogleDriveProvider._onboarding=false; }
  };
  document.getElementById('gdrive_onboarding_back').onclick = ()=>{
    GoogleDriveProvider._onboarding=false;
    GoogleDriveProvider.disconnect();
    CloudAuth.mode='login'; CloudAuth.error=''; CloudAuth.info=''; CloudAuth.emailExpanded=false;
    CloudAuth.render();
  };
}

/* V7.11.8 — antes esta função montava sua própria tela ("Reconectar Google" /
   "Confirmação pendente no Drive" / "Não foi possível abrir o Borion", cada uma
   com um texto e um conjunto de botões diferente). Isso foi exatamente o "monte
   de tela" que prendia a pessoa indo de uma variante pra outra sem sair do lugar.
   Agora qualquer falha aqui cai direto na tela de login normal, com o motivo
   escrito ali e o link de limpar cache sempre visível e funcionando — ver
   CloudAuth.showFailure em 17-borion-cloud.js. */
function renderGoogleDriveReconnect(errorMessage,options={}){
  const message=String(errorMessage||'O Google Drive não concluiu a abertura.');
  const folderAmbiguous=/DRIVE_FOLDER_AMBIGUOUS/i.test(String(options.code||''))||/Foram encontradas (mais de uma pasta|v[aá]rias bases antigas) do Borion/i.test(message);
  if(errorMessage&&window.console&&console.error)console.error('[BORION][OPEN]',errorMessage);
  if(window.CloudAuth&&typeof CloudAuth.showFailure==='function'){CloudAuth.showFailure(message,{folderAmbiguous});return;}
  // Fallback raro: CloudAuth ainda não carregou nesta página. Recarrega — o
  // próximo boot já encontra tudo pronto e cai na tela de login normal.
  location.reload();
}

