/* Borion Finance — Utilitários gerais, formatação, datas, cores, toast e máscara de dinheiro. */

/* =========================================================
   MULTICAP-STYLE PERSONAL FINANCE APP
   Single-file, offline-first, localStorage-based.
========================================================= */

/* ---------------- Utilities ---------------- */
function $(sel,root){return (root||document).querySelector(sel);}
function el(html){const t=document.createElement('template');t.innerHTML=html.trim();return t.content.firstElementChild;}
/* V6.46.23 — selo fixo com a versão rodando, no canto inferior direito das telas
   de entrada (login, escolha de pasta, reconexão, bloqueio estrito). Pedido
   depois do loop de "sessão expirada": sem isso não dava pra saber, olhando
   só a tela, se um deploy novo realmente tinha chegado ao navegador ou se
   ainda era cache antigo do GitHub Pages/service worker. Fica fora de #root
   (anexado direto no body) pra sobreviver a qualquer renderGate()/render()
   que troque o conteúdo de #root por baixo dele. */
function ensureBorionVersionBadge(){
  if(typeof document==='undefined')return;
  const releaseVersion=(window.BORION_RELEASE&&BORION_RELEASE.version)?String(BORION_RELEASE.version):'';
  const fallbackVersion=(typeof BORION_APP_VERSION!=='undefined'&&BORION_APP_VERSION)?String(BORION_APP_VERSION):'7.0';
  const v=(releaseVersion||fallbackVersion).replace(/^BORION\s+FINANCE\s+/i,'').trim();
  let badge=document.getElementById('borion_version_badge');
  if(!badge){
    badge=document.createElement('div');
    badge.id='borion_version_badge';
    badge.setAttribute('aria-label','Versão do Borion');
    (document.body||document.documentElement).appendChild(badge);
  }
  // A versão fica visível somente em carregamento, login, escolha de perfil e erro.
  badge.textContent=v;
  badge.hidden=false;
  badge.style.display='block';
}

function hideBorionVersionBadge(){
  if(typeof document==='undefined')return;
  const badge=document.getElementById('borion_version_badge');
  if(!badge)return;
  badge.hidden=true;
  badge.style.display='none';
}
function borionEntryScreenHTML({title='',subtitle='',bodyHTML='',messageHTML='',cardClass='gate-card cloud-card gate-card-auth',wrapClass='gate-wrap cloud-login-wrap',titleTag='p',subtitleTag='p'}={}){
  const safeTitleTag=/^h[1-6]$/i.test(String(titleTag))?String(titleTag).toLowerCase():'p';
  const safeSubtitleTag=/^h[1-6]$/i.test(String(subtitleTag))?String(subtitleTag).toLowerCase():'p';
  return `<div class="${wrapClass}"><div class="gate-box"><div class="gate-logo"><img src="borion-emblem.png?v=logo4k" alt="Borion Finance"/><div class="appname">Borion Finance</div></div><div class="${cardClass}"><${safeTitleTag} class="gate-title gate-title-center">${title}</${safeTitleTag}><${safeSubtitleTag} class="gate-sub gate-sub-center">${subtitle}</${safeSubtitleTag}>${messageHTML||''}${bodyHTML||''}</div></div></div>`;
}
function borionAuthFeedbackHTML(errorText='',infoText=''){
  return `${errorText?`<p class="gate-error gate-error-center">${esc(errorText)}</p>`:''}${infoText?`<p class="gate-info gate-info-center">${esc(infoText)}</p>`:''}`;
}
/* Clone profundo único do Borion. O estado persistido do app é JSON-compatible,
   então objetos/arrays simples seguem um caminho recursivo leve, sem serializar
   tudo para texto. Tipos especiais continuam com structuredClone/fallback JSON. */
function borionClone(value){
  function cloneValue(v){
    if(v===null || typeof v!=='object') return v;
    if(Array.isArray(v)){
      const out=new Array(v.length);
      for(let i=0;i<v.length;i++) if(i in v) out[i]=cloneValue(v[i]);
      return out;
    }
    const proto=Object.getPrototypeOf(v);
    if(proto===Object.prototype || proto===null){
      const out=proto===null?Object.create(null):{};
      for(const key of Object.keys(v)){
        const cloned=cloneValue(v[key]);
        if(key==='__proto__') Object.defineProperty(out,key,{value:cloned,enumerable:true,writable:true,configurable:true});
        else out[key]=cloned;
      }
      return out;
    }
    if(typeof structuredClone==='function') return structuredClone(v);
    return JSON.parse(JSON.stringify(v));
  }
  try{ return cloneValue(value); }catch(_e){
    if(typeof structuredClone==='function'){
      try{ return structuredClone(value); }catch(_e2){}
    }
    try{ return JSON.parse(JSON.stringify(value)); }catch(_e3){ return value; }
  }
}
function borionCloneForUndo(data){ return borionClone(data); }

/* Primitivas compartilhadas usadas por mais de um módulo. Mantê-las aqui reduz
   duplicação de regra financeira/criptográfica e o risco de dois módulos passarem
   a calcular a mesma coisa de formas diferentes. */
function borionTransactionAccountDelta(tx){
  if(!tx||!tx.accountId) return 0;
  if(tx.tipo==='receita') return (Number(tx.valor)||0)-(Number(tx.reservaValor)||0);
  if(tx.tipo==='variavel'&&tx.statusPagamento!=='Em aberto'&&tx.origemPagamento!=='reserva'&&tx.formaPagamento!=='Crédito') return -(Number(tx.valor)||0);
  return 0;
}
function borionVariablePaymentStatus(tx){ return tx&&tx.statusPagamento==='Em aberto'?'Em aberto':'Pago'; }
async function borionSha256Hex(str){
  const enc=new TextEncoder().encode(str);
  const buf=await crypto.subtle.digest('SHA-256',enc);
  return Array.from(new Uint8Array(buf)).map(b=>b.toString(16).padStart(2,'0')).join('');
}
/* V5.34.2 — uid() agora gera um UUID v4 de verdade. Isso é obrigatório porque
   este id pode virar profile_id (coluna uuid) no Supabase; o formato antigo
   ('id_'+timestamp+random) não é um UUID válido e o Postgres rejeitava com
   "invalid input syntax for type uuid". Todo lugar do app que chamava uid()
   passa a receber automaticamente um UUID válido, sem precisar editar cada
   call-site (transações, contas, cartões, metas, reservas, perfis locais, etc.).
   crypto.randomUUID() é usado quando disponível (HTTPS/localhost); no fallback
   (contexto não seguro / navegador muito antigo) geramos um UUID v4 manualmente
   com crypto.getRandomValues quando possível. */
function uid(){
  if(typeof crypto!=='undefined' && typeof crypto.randomUUID==='function'){
    return crypto.randomUUID();
  }
  return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, function(c){
    const rnd = (typeof crypto!=='undefined' && crypto.getRandomValues) ? crypto.getRandomValues(new Uint8Array(1))[0] % 16 : Math.floor(Math.random()*16);
    const v = c==='x' ? rnd : (rnd & 0x3 | 0x8);
    return v.toString(16);
  });
}
/* Valida se uma string é um UUID (v1-v5) no formato que o Postgres aceita para
   colunas uuid. Usado antes de qualquer gravação no Supabase que dependa de
   profile_id/id, para nunca mais deixar um valor inválido chegar à API. */
function isValidUUID(str){
  return typeof str==='string' && /^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i.test(str);
}
function esc(s){return (s==null?'':String(s)).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));}
const BORION_NUMBER_FORMATTER_CACHE=new Map();
function borionNumberFormatter(options={}){
  const key=Object.keys(options).sort().map(k=>k+'='+String(options[k])).join('&');
  let formatter=BORION_NUMBER_FORMATTER_CACHE.get(key);
  if(!formatter){
    formatter=new Intl.NumberFormat('pt-BR',options);
    BORION_NUMBER_FORMATTER_CACHE.set(key,formatter);
  }
  return formatter;
}
function borionFormatNumber(value,options={}){ return borionNumberFormatter(options).format(Number(value)); }
const BORION_NUMBER_2_FORMATTER=borionNumberFormatter({minimumFractionDigits:2,maximumFractionDigits:2});
const BORION_PERCENT_FORMATTER=borionNumberFormatter({maximumFractionDigits:1});
const BORION_BRL_CURRENCY_FORMATTER=borionNumberFormatter({style:'currency',currency:'BRL'});
function formatFixed2(n){ return BORION_NUMBER_2_FORMATTER.format(Number(n)||0); }
function brlPlain(n){
  n=Number(n)||0;
  const sign=n<0?'-':'';
  return sign+'R$ '+formatFixed2(Math.abs(n));
}
function brlText(n){
  return (typeof S!=='undefined' && S.valuesHidden) ? '$' : brlPlain(n);
}
function brl(n){
  const plain=brlPlain(n);
  const hidden=typeof S!=='undefined' && S.valuesHidden;
  return `<span class="borion-money${hidden?' value-mask':''}" data-borion-money="${encodeURIComponent(plain)}">${hidden?'$':esc(plain)}</span>`;
}
function applyBorionValuePrivacyDOM(){
  const hidden=!!(typeof S!=='undefined'&&S.valuesHidden);
  document.documentElement.classList.toggle('borion-values-hidden',hidden);
  document.querySelectorAll('[data-borion-money],[data-borion-money-value]').forEach(node=>{
    if(node.hasAttribute('data-borion-money')){
      let plain='';
      try{plain=decodeURIComponent(node.getAttribute('data-borion-money')||'');}catch(_e){plain=node.getAttribute('data-borion-money')||'';}
      const prev=node.previousSibling;
      if(hidden&&prev&&prev.nodeType===Node.TEXT_NODE){
        const txt=prev.nodeValue||'',m=txt.match(/([+\-−]\s*)$/);
        if(m){node.dataset.borionPrefix=m[1];prev.nodeValue=txt.slice(0,-m[1].length);}
      }else if(!hidden&&node.dataset.borionPrefix&&prev&&prev.nodeType===Node.TEXT_NODE){
        prev.nodeValue=(prev.nodeValue||'')+node.dataset.borionPrefix;
        delete node.dataset.borionPrefix;
      }
      node.textContent=hidden?'$':plain;
      node.classList.toggle('value-mask',hidden);
    }
    if(node.hasAttribute('data-borion-money-value')){
      let plain='';
      try{plain=decodeURIComponent(node.getAttribute('data-borion-money-value')||'');}catch(_e){plain=node.getAttribute('data-borion-money-value')||'';}
      node.setAttribute('data-value',hidden?'$':plain);
    }
  });
}
function pct(n){return BORION_PERCENT_FORMATTER.format(Number(n)||0)+'%';}
const MONTHS = ['Janeiro','Fevereiro','Março','Abril','Maio','Junho','Julho','Agosto','Setembro','Outubro','Novembro','Dezembro'];
function pad2(n){ return String(n).padStart(2,'0'); }
function monthLabel(y,m){return MONTHS[m]+' de '+y;}
function shortMonthLabel(ym){ const [y,m]=ym.split('-').map(Number); return MONTHS[m-1].slice(0,3)+'/'+y; }
function monthKey(y,m){return y+'-'+pad2(m+1);}
function todayYM(){const d=new Date();return {y:d.getFullYear(),m:d.getMonth()};}
function greeting(){
  const h = new Date().getHours();
  if(h>=5 && h<12) return 'Bom dia';
  if(h>=12 && h<18) return 'Boa tarde';
  return 'Boa noite';
}
function todayISO(){
  const d = new Date();
  return d.getFullYear()+'-'+pad2(d.getMonth()+1)+'-'+pad2(d.getDate());
}
/* V6.1 — período rápido reutilizado pelos filtros de Lançamentos e do extrato de cada
   reserva. opt='todos' significa "sem restrição de período" ({de:'',ate:''}). */
function computePeriodoRange(opt, customDe, customAte){
  const t = new Date(); t.setHours(0,0,0,0);
  const y = t.getFullYear(), m = t.getMonth();
  function iso(dt){ return dt.getFullYear()+'-'+pad2(dt.getMonth()+1)+'-'+pad2(dt.getDate()); }
  if(opt==='hoje'){ const s=todayISO(); return {de:s, ate:s}; }
  if(opt==='semana'){
    const dow = t.getDay();
    const diffToMonday = (dow===0?6:dow-1);
    const mon = new Date(t); mon.setDate(t.getDate()-diffToMonday);
    const sun = new Date(mon); sun.setDate(mon.getDate()+6);
    return {de:iso(mon), ate:iso(sun)};
  }
  if(opt==='mes'){
    const first = new Date(y,m,1), last = new Date(y,m+1,0);
    return {de:iso(first), ate:iso(last)};
  }
  if(opt==='mes_anterior'){
    const first = new Date(y,m-1,1), last = new Date(y,m,0);
    return {de:iso(first), ate:iso(last)};
  }
  if(opt==='30dias'){
    const start = new Date(t); start.setDate(t.getDate()-29);
    return {de:iso(start), ate:iso(t)};
  }
  if(opt==='ano') return {de:y+'-01-01', ate:y+'-12-31'};
  if(opt==='personalizado') return {de:customDe||'', ate:customAte||''};
  return {de:'', ate:''};
}
const PERIODO_QUICK_OPTIONS = [
  {v:'todos', l:'Todos'},
  {v:'hoje', l:'Hoje'},
  {v:'semana', l:'Esta semana'},
  {v:'mes', l:'Este mês'},
  {v:'mes_anterior', l:'Mês anterior'},
  {v:'30dias', l:'Últimos 30 dias'},
  {v:'ano', l:'Este ano'},
  {v:'personalizado', l:'Personalizado'}
];
function dateDiffDays(isoA, isoB){
  const a = new Date(isoA+'T00:00:00'), b = new Date(isoB+'T00:00:00');
  return Math.round((a-b)/86400000);
}
function shiftYM(ym, n){
  let [y,m] = ym.split('-').map(Number);
  m += n;
  while(m>12){ m-=12; y++; }
  while(m<1){ m+=12; y--; }
  return y+'-'+pad2(m);
}
function monthBeforeKey(ym){ return shiftYM(ym,-1); }
function monthDiffYM(ymA, ymB){
  const [ya,ma]=ymA.split('-').map(Number), [yb,mb]=ymB.split('-').map(Number);
  return (ya-yb)*12+(ma-mb);
}

const PALETTE = ['#3b82f6','#22c55e','#a855f7','#ec4899','#ef4444','#14b8a6','#f59e0b','#6366f1','#84cc16','#06b6d4','#f43f5e','#eab308'];
function hashStr(s){let h=0;for(let i=0;i<s.length;i++){h=(h*31+s.charCodeAt(i))>>>0;}return h;}
function baseCatColor(name){return PALETTE[hashStr(String(name))%PALETTE.length];}
function normalizeHexColor(val, fallback){
  const v=String(val||'').trim();
  if(/^#[0-9a-f]{6}$/i.test(v)) return v;
  if(/^#[0-9a-f]{3}$/i.test(v)) return '#'+v.slice(1).split('').map(c=>c+c).join('');
  return fallback || baseCatColor('Outro');
}
function ensureCategoryColors(){
  if(typeof S==='undefined' || !S.data) return null;
  if(!S.data.categoryColors) S.data.categoryColors={};
  ['receita','fixa','variavel'].forEach(k=>{
    if(!S.data.categoryColors[k]) S.data.categoryColors[k]={};
    ((S.data.categorias&&S.data.categorias[k])||[]).forEach(c=>{ if(!S.data.categoryColors[k][c]) S.data.categoryColors[k][c]=baseCatColor(c); });
  });
  return S.data.categoryColors;
}
function categoryColor(typeKey,name){
  const colors=(typeof S!=='undefined'&&S.data&&S.data.categoryColors&&typeof S.data.categoryColors==='object')?S.data.categoryColors:null;
  if(colors&&typeKey&&colors[typeKey]&&colors[typeKey][name]) return normalizeHexColor(colors[typeKey][name],baseCatColor(name));
  if(colors){
    for(const k of ['receita','fixa','variavel']) if(colors[k]&&colors[k][name]) return normalizeHexColor(colors[k][name],baseCatColor(name));
  }
  return baseCatColor(name);
}
function setCategoryColor(typeKey, name, color){
  const colors=ensureCategoryColors();
  if(!colors || !typeKey || !name) return;
  if(!colors[typeKey]) colors[typeKey]={};
  colors[typeKey][name]=normalizeHexColor(color, baseCatColor(name));
}
function moveCategoryColor(typeKey, oldName, newName, color){
  const colors=ensureCategoryColors();
  if(!colors || !typeKey || !oldName || !newName) return;
  if(!colors[typeKey]) colors[typeKey]={};
  const next=normalizeHexColor(color || colors[typeKey][oldName], baseCatColor(newName));
  delete colors[typeKey][oldName];
  colors[typeKey][newName]=next;
}
function catColor(name){return categoryColor(null, name);}
function jsArg(v){return JSON.stringify(v).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');}
function passwordEyeSVG(hidden){
  return hidden
    ? `<svg viewBox="0 0 24 24" width="17" height="17" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 3l18 18M10.6 10.6a3 3 0 0 0 4.24 4.24M9.88 5.14A10.9 10.9 0 0 1 12 5c6 0 10 7 10 7a15.6 15.6 0 0 1-3.22 3.9M6.6 6.6C3.9 8.3 2 12 2 12a15.9 15.9 0 0 0 5.06 5.94"/></svg>`
    : `<svg viewBox="0 0 24 24" width="17" height="17" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M2 12s4-7 10-7 10 7 10 7-4 7-10 7-10-7-10-7z"/><circle cx="12" cy="12" r="3"/></svg>`;
}
function passwordInputWrapHTML({id,label,value='',autocomplete='',placeholder=''}){
  const ac = autocomplete ? ` autocomplete="${esc(autocomplete)}"` : '';
  return `<div class="field"><label>${esc(label||'Senha')}</label><div class="password-wrap"><input type="password" id="${esc(id)}" value="${esc(value||'')}"${ac} placeholder="${esc(placeholder||'')}"/><button class="password-toggle" type="button" onclick="togglePasswordInput('${esc(id)}',this)" aria-label="Mostrar senha" title="Mostrar/ocultar senha">${passwordEyeSVG(true)}</button></div></div>`;
}
function togglePasswordInput(id, btn){
  const input=document.getElementById(id); if(!input) return;
  const show=input.type==='password';
  input.type=show?'text':'password';
  if(btn){ btn.innerHTML=passwordEyeSVG(!show); btn.setAttribute('aria-label', show?'Ocultar senha':'Mostrar senha'); }
  input.focus();
}

function wireSegmentedControl(groupRef,inputRef,onChange){
  const group=typeof groupRef==='string'?$(groupRef):groupRef;
  const hidden=typeof inputRef==='string'?$(inputRef):inputRef;
  if(!group||!hidden)return;
  group.querySelectorAll('.seg-btn:not([disabled])').forEach(btn=>{
    btn.onclick=()=>{
      group.querySelectorAll('.seg-btn').forEach(item=>item.classList.remove('active'));
      btn.classList.add('active');
      hidden.value=btn.dataset.value;
      if(onChange)onChange(hidden.value);
    };
  });
}
window.togglePasswordInput = togglePasswordInput;
function bankColor(name){
  const n=(name||'').toLowerCase();
  if(n.includes('nubank')) return '#8a05be';
  if(n.includes('mercado')) return '#2452c0';
  if(n.includes('inter')) return '#ff7a00';
  if(n.includes('itau')||n.includes('itaú')) return '#ec7000';
  if(n.includes('bradesco')) return '#cc092f';
  if(n.includes('santander')) return '#ec0000';
  if(n.includes('caixa')) return '#005ca9';
  if(n.includes('banco do brasil')||n.includes('bb ')) return '#f7ec13';
  return '#3b6bf0';
}
function initials(name){
  if(!name) return '?';
  const parts=name.trim().split(/\s+/);
  return (parts[0][0]+(parts[1]?parts[1][0]:'')).toUpperCase();
}
function avatarColor(name){return PALETTE[hashStr(String(name))%PALETTE.length];}

function toast(msg){
  const root = $('#toast-root');
  root.innerHTML = '<div class="toast">'+esc(msg)+'</div>';
  setTimeout(()=>{root.innerHTML='';},2600);
}
let _undoTimer=null;
function showUndoToast(label, undoFn){
  const root = $('#toast-root');
  if(_undoTimer) clearTimeout(_undoTimer);
  root.innerHTML = '<div class="toast toast-undo"><span>'+esc(label||'Item excluído.')+'</span><button id="toast_undo_btn">Desfazer</button></div>';
  const btn = document.getElementById('toast_undo_btn');
  if(btn) btn.onclick = ()=>{
    root.innerHTML='';
    if(_undoTimer){ clearTimeout(_undoTimer); _undoTimer=null; }
    undoFn();
  };
  _undoTimer = setTimeout(()=>{ root.innerHTML=''; _undoTimer=null; }, 5000);
}

/* ---------------- Money input mask (0,00 -> fills from cents) ---------------- */
function attachMoneyMask(input, initialValue){
  if(!input) return;
  let cents = Math.round((Number(initialValue)||0)*100);
  function render(){
    input.value = formatFixed2(cents/100);
    input.dataset.cents = String(cents);
  }
  render();
  input.addEventListener('input', ()=>{
    const digits = input.value.replace(/\D/g,'');
    cents = digits ? parseInt(digits,10) : 0;
    render();
    requestAnimationFrame(()=>{ try{ input.setSelectionRange(input.value.length, input.value.length); }catch(e){} });
  });
  input.addEventListener('focus', ()=>{
    requestAnimationFrame(()=>{ try{ input.setSelectionRange(input.value.length, input.value.length); }catch(e){} });
  });
}
