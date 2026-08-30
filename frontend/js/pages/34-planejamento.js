/* Borion Finance 7.11.0 — Aba "Planejamento": simuladores financeiros (Simulador de Metas,
   Independência Financeira, Reserva de Emergência, Quanto Sobra no Mês, Financiamento SAC x Price
   e Consumo x Investimento). Módulo autocontido: lê taxas oficiais do Banco Central (Selic, CDI,
   Poupança, IPCA) com cache local e substituição manual, e usa os mesmos utilitários/estética já
   existentes no app (panel-box, tabs, renderLineChart/renderBarChart, brl/esc/toast). Nenhum dado
   entra como receita/despesa/patrimônio: é só simulação, tudo em memória (S.planejView), exceto o
   cache de taxas (S.data.planejamentoRates), guardado para funcionar offline depois da 1ª busca. */

/* =========================================================================================
   1) CONSTANTES E TABELA DE ÍNDICES
   ========================================================================================= */
const PLANEJ_BCB_TIMEOUT_MS = 9000;
/* Séries do SGS/Banco Central (todas retornam nº anualizado, exceto poupança que vem ao mês). */
const PLANEJ_BCB_SERIES = {
  selic:   {code:432,  unit:'annual'},  // Meta Selic definida pelo Copom, % a.a.
  cdi:     {code:4389, unit:'annual'},  // CDI anualizado (base 252), % a.a.
  poupanca:{code:195,  unit:'monthly'}, // Rendimento da poupança, % a.m.
  ipca:    {code:13522,unit:'annual'}   // IPCA acumulado em 12 meses, % a.a.
};
/* Valores de referência usados só se a busca ao BCB falhar e ainda não existir nada em cache —
   assim o simulador nunca fica vazio. Ficam marcados como "valor de referência" na tela. */
const PLANEJ_FALLBACK_RATES = { selic:14.75, cdi:14.65, poupanca:8.02, ipca:4.5 };
const PLANEJ_INDEX_CATALOG = [
  {key:'poupanca',   label:'Poupança',            short:'POUP',  color:'#4d82ff', isento:true},
  {key:'cdi',        label:'CDI',                 short:'CDI',   color:'#c9a45c', isento:false},
  {key:'selic',      label:'Selic (Tesouro Selic)',short:'SELIC',color:'#22c55e', isento:false},
  {key:'ipca',       label:'IPCA+ (Tesouro IPCA+)',short:'IPCA+',color:'#a855f7', isento:false},
  {key:'personalizada',label:'Taxa personalizada', short:'PERS',  color:'#ec4899', isento:false}
];
function planejIndexDef(key){ return PLANEJ_INDEX_CATALOG.find(i=>i.key===key) || PLANEJ_INDEX_CATALOG[0]; }

/* =========================================================================================
   2) MOTOR DE TAXAS — busca no BCB, cache em S.data.planejamentoRates, override manual
   ========================================================================================= */
function ensurePlanejRatesStore(){
  if(!S.data) return {selic:null,cdi:null,poupanca:null,ipca:null};
  if(!S.data.planejamentoRates || typeof S.data.planejamentoRates!=='object') S.data.planejamentoRates={};
  const store=S.data.planejamentoRates;
  ['selic','cdi','poupanca','ipca'].forEach(k=>{ if(!store[k]) store[k]=null; });
  return store;
}
const PlanejRates = {
  _inFlight:Object.create(null),
  /* Normaliza o valor cru do BCB para %a.a., já pronto pra virar taxa mensal depois. */
  normalizeAnnual(rawValue, unit){
    const v=Number(rawValue);
    if(!Number.isFinite(v)) return null;
    if(unit==='monthly') return (Math.pow(1+v/100,12)-1)*100;
    return v;
  },
  async fetchOne(key, {force=false}={}){
    const meta=PLANEJ_BCB_SERIES[key]; if(!meta) return null;
    const store=ensurePlanejRatesStore();
    const cur=store[key];
    if(cur && cur.manual && !force) return cur;
    if(!force && cur && cur.fetchedAt && (Date.now()-cur.fetchedAt) < 6*60*60*1000) return cur;
    if(this._inFlight[key]) return this._inFlight[key];
    const controller=new AbortController();
    const timer=setTimeout(()=>controller.abort(), PLANEJ_BCB_TIMEOUT_MS);
    this._inFlight[key]=(async()=>{
      try{
        const url=`https://api.bcb.gov.br/dados/serie/bcdata.sgs.${meta.code}/dados/ultimos/1?formato=json`;
        const response=await fetch(url,{cache:'no-store',signal:controller.signal,headers:{Accept:'application/json'}});
        if(!response.ok) throw new Error('HTTP '+response.status);
        const data=await response.json();
        const row=Array.isArray(data)&&data.length?data[data.length-1]:null;
        const raw=row&&String(row.valor||'').replace(',', '.');
        const annual=this.normalizeAnnual(raw, meta.unit);
        if(!Number.isFinite(annual)) throw new Error('valor inválido');
        const entry={value:Math.round(annual*100)/100, rawValue:Number(raw), rawDate:row&&row.data||'', unit:meta.unit, manual:false, fetchedAt:Date.now(), source:'BCB SGS '+meta.code};
        store[key]=entry;
        if(typeof saveCurrentData==='function') saveCurrentData();
        return entry;
      }catch(err){
        console.warn('[BORION][PLANEJAMENTO][RATE_FETCH_FAIL]', key, err&&err.message);
        if(store[key]) return store[key];
        const fallback={value:PLANEJ_FALLBACK_RATES[key], manual:false, fetchedAt:0, isFallback:true, source:'Valor de referência (sem conexão com o BCB)'};
        store[key]=fallback;
        return fallback;
      }finally{
        clearTimeout(timer);
        delete this._inFlight[key];
      }
    })();
    return this._inFlight[key];
  },
  async fetchAll({force=false}={}){
    return Promise.all(Object.keys(PLANEJ_BCB_SERIES).map(k=>this.fetchOne(k,{force})));
  },
  get(key){
    const store=ensurePlanejRatesStore();
    return store[key] || {value:PLANEJ_FALLBACK_RATES[key]||0, manual:false, fetchedAt:0, isFallback:true, source:'Ainda não atualizado'};
  },
  setManual(key, annualPct){
    const store=ensurePlanejRatesStore();
    const v=Number(annualPct);
    if(!Number.isFinite(v)) return false;
    store[key]={value:Math.round(v*100)/100, manual:true, fetchedAt:Date.now(), source:'Definido manualmente por você'};
    if(typeof saveCurrentData==='function') saveCurrentData();
    return true;
  },
  clearManual(key){
    const store=ensurePlanejRatesStore();
    if(store[key]) store[key].manual=false;
    this.fetchOne(key,{force:true});
  },
  /* Taxa anual (%a.a.) final de uma seleção de índice já considerando %CDI, spread do IPCA+
     ou taxa livre da "Taxa personalizada". */
  annualRateForSelection(sel){
    if(!sel) return 0;
    if(sel.key==='personalizada') return Number(sel.customRate)||0;
    const base=this.get(sel.key);
    if(sel.key==='cdi') return (Number(base.value)||0) * ((Number(sel.pct)||100)/100);
    if(sel.key==='ipca') return (Number(base.value)||0) + (Number(sel.spread)||0);
    return Number(base.value)||0;
  },
  labelForSelection(sel){
    const def=planejIndexDef(sel.key);
    if(sel.key==='cdi') return `${planejPctFmt(Number(sel.pct)||100,0)}% do CDI`;
    if(sel.key==='ipca') return `IPCA + ${planejPctFmt(Number(sel.spread)||0,1)}% a.a.`;
    if(sel.key==='personalizada') return sel.customLabel? sel.customLabel : 'Taxa personalizada';
    return def.label;
  }
};
window.PlanejRates=PlanejRates;

/* =========================================================================================
   3) FORMATAÇÃO E PARSE NUMÉRICO (reaproveita foreignParseNumber, já global no app)
   ========================================================================================= */
function planejParseNum(v){ return typeof foreignParseNumber==='function' ? foreignParseNumber(v) : (Number(String(v||'').replace(/\./g,'').replace(',','.'))||0); }
function planejPctFmt(n, decimals=2){
  const v=Number(n)||0;
  return borionFormatNumber(v,{minimumFractionDigits:decimals,maximumFractionDigits:decimals});
}
function planejPctInputValue(n, decimals=2){
  const v=Number(n);
  if(!Number.isFinite(v)) return '';
  return borionFormatNumber(v,{minimumFractionDigits:0,maximumFractionDigits:decimals});
}
function planejMoneyInputValue(n){
  const v=Number(n);
  if(!Number.isFinite(v)||v===0) return '';
  return formatFixed2(v);
}
/* Liga a máscara de dinheiro padrão do Borion (attachMoneyMask, já usada nos outros modais do
   app: digita da direita pra esquerda empurrando os centavos — 00,00 -> 00,10 -> 01,00 -> 10,00)
   num campo de valor do Planejamento, e chama onChange(valorFormatado) a cada dígito digitado. */
function planejMountMoneyMask(input, initialValue, onChange){
  if(!input || typeof attachMoneyMask!=='function') return;
  attachMoneyMask(input, initialValue);
  input.addEventListener('input', ()=>onChange(input.value));
}
/* Campos de contagem (anos, meses, parcelas): só dígitos, sem as setinhas de cima/baixo do
   type="number" — é campo pra digitar, não pra ficar clicando. */
function planejMountIntField(input, onChange){
  if(!input) return;
  input.addEventListener('input', ()=>{
    const digits=input.value.replace(/\D/g,'');
    if(digits!==input.value) input.value=digits;
    onChange(input.value);
  });
}
function planejMonthsHuman(totalMonths){
  const n=Math.max(0,Math.round(Number(totalMonths)||0));
  const years=Math.floor(n/12), months=n%12;
  if(n===0) return 'já alcançado';
  const parts=[];
  if(years>0) parts.push(years+(years===1?' ano':' anos'));
  if(months>0) parts.push(months+(months===1?' mês':' meses'));
  return parts.join(' e ')||'menos de 1 mês';
}
function planejDateAddMonths(months){
  const d=new Date(); d.setDate(1); d.setMonth(d.getMonth()+Math.round(months));
  return MONTHS[d.getMonth()].slice(0,3)+'/'+d.getFullYear();
}
/* Leem o histórico real de lançamentos do Borion (só leitura, nunca alteram nada) pra sugerir
   valores nos simuladores — sempre por um botão explícito, nunca preenchidas sozinhas. */
function planejAverageMonthly(fn, months){
  if(!S.data) return 0;
  const {y,m}=todayYM();
  let sum=0;
  for(let i=0;i<months;i++){
    const ym=shiftYM(monthKey(y,m),-i);
    const parts=ym.split('-').map(Number);
    sum+=fn(parts[0], parts[1]-1);
  }
  return months?sum/months:0;
}
function planejAverageCategoryVariable(categoria, months){
  if(!S.data||!categoria) return 0;
  const {y,m}=todayYM();
  let sum=0;
  for(let i=0;i<months;i++){
    const ym=shiftYM(monthKey(y,m),-i);
    const parts=ym.split('-').map(Number);
    const list=txInMonth(S.data.transacoes.filter(t=>t.tipo==='variavel'&&t.categoria===categoria&&bankMatches(t.banco,t.accountId)), parts[0], parts[1]-1);
    sum+=sumBy(list,'valor');
  }
  return months?sum/months:0;
}

/* =========================================================================================
   4) MOTOR FINANCEIRO — juros compostos, metas reversas, IR regressivo, SAC x Price
   ========================================================================================= */
const PlanejMath = {
  /* Converte %a.a. -> %a.m. equivalente (juros compostos, não proporcional). */
  monthlyRate(annualPct){ return (Math.pow(1+(Number(annualPct)||0)/100, 1/12) - 1) * 100; },

  /* Projeta a evolução mês a mês. Retorna a série completa (pra tabela/IR) e os totais finais. */
  projectSeries({initial=0, monthly=0, annualPct=0, months=0}){
    const i = this.monthlyRate(annualPct)/100;
    const pts=[{m:0, saldo:initial, aportado:initial}];
    let saldo=initial, aportado=initial;
    for(let m=1; m<=months; m++){
      saldo = saldo*(1+i) + monthly;
      aportado += monthly;
      pts.push({m, saldo:Math.round(saldo*100)/100, aportado:Math.round(aportado*100)/100});
    }
    const last=pts[pts.length-1]||{saldo:initial,aportado:initial};
    return { points:pts, finalSaldo:last.saldo, totalAportado:last.aportado, totalRendimento:Math.round((last.saldo-last.aportado)*100)/100 };
  },

  /* Modo B (por valor): aporte mensal necessário pra bater `goal` em `months` meses. */
  requiredMonthly({initial=0, goal=0, annualPct=0, months=0}){
    if(months<=0) return Math.max(0, goal-initial);
    const i = this.monthlyRate(annualPct)/100;
    const fvInitial = initial*Math.pow(1+i,months);
    const remaining = goal - fvInitial;
    if(remaining<=0) return 0;
    const factor = i===0 ? months : (Math.pow(1+i,months)-1)/i;
    return factor>0 ? Math.max(0, remaining/factor) : remaining;
  },

  /* Modo B (por prazo): quantos meses até bater `goal`, simulando mês a mês (evita log de soma). */
  requiredMonths({initial=0, monthly=0, goal=0, annualPct=0, maxMonths=1200}){
    if(initial>=goal) return 0;
    if(monthly<=0 && annualPct<=0) return null; // nunca alcança
    const i = this.monthlyRate(annualPct)/100;
    let saldo=initial;
    for(let m=1; m<=maxMonths; m++){
      saldo = saldo*(1+i) + monthly;
      if(saldo>=goal) return m;
    }
    return null; // não alcançável dentro do limite (100 anos)
  },

  /* Tabela regressiva de IR sobre renda fixa (aplicada só ao ganho, nunca ao principal). */
  irRatePct(days){
    if(days<=180) return 22.5;
    if(days<=360) return 20;
    if(days<=720) return 17.5;
    return 15;
  },
  applyIR({grossFinal, totalPrincipal, months, isento}){
    const gain=Math.max(0, grossFinal-totalPrincipal);
    if(isento) return {gain, taxRatePct:0, tax:0, net:grossFinal};
    const days=Math.max(1, Math.round(months*30));
    const taxRatePct=this.irRatePct(days);
    const tax=Math.round(gain*taxRatePct)/100;
    return {gain, taxRatePct, tax, net:Math.round((grossFinal-tax)*100)/100};
  },

  /* SAC — amortização constante. */
  buildSAC({principal=0, annualPct=0, months=0}){
    const i=this.monthlyRate(annualPct)/100;
    const amort=months>0?principal/months:0;
    let saldo=principal, totalJuros=0;
    const rows=[];
    for(let m=1; m<=months; m++){
      const juros=saldo*i;
      const parcela=amort+juros;
      saldo=Math.max(0, saldo-amort);
      totalJuros+=juros;
      rows.push({m, amort:Math.round(amort*100)/100, juros:Math.round(juros*100)/100, parcela:Math.round(parcela*100)/100, saldo:Math.round(saldo*100)/100});
    }
    return {rows, totalJuros:Math.round(totalJuros*100)/100, totalPago:Math.round((principal+totalJuros)*100)/100, primeira:rows[0]?rows[0].parcela:0, ultima:rows[rows.length-1]?rows[rows.length-1].parcela:0};
  },
  /* Price — parcela fixa. */
  buildPRICE({principal=0, annualPct=0, months=0}){
    const i=this.monthlyRate(annualPct)/100;
    const parcela = i===0 ? (months>0?principal/months:0) : principal*(i*Math.pow(1+i,months))/(Math.pow(1+i,months)-1);
    let saldo=principal, totalJuros=0;
    const rows=[];
    for(let m=1; m<=months; m++){
      const juros=saldo*i;
      const amort=parcela-juros;
      saldo=Math.max(0, saldo-amort);
      totalJuros+=juros;
      rows.push({m, amort:Math.round(amort*100)/100, juros:Math.round(juros*100)/100, parcela:Math.round(parcela*100)/100, saldo:Math.round(saldo*100)/100});
    }
    return {rows, totalJuros:Math.round(totalJuros*100)/100, totalPago:Math.round((principal+totalJuros)*100)/100, primeira:rows[0]?rows[0].parcela:0, ultima:rows[rows.length-1]?rows[rows.length-1].parcela:0};
  },

  /* Reamostra uma série longa (ex.: 360 meses) pra no máximo `maxPoints` pontos, preservando
     o primeiro e o último — usado só para o gráfico, os cálculos usam sempre a série completa. */
  resample(points, maxPoints=48){
    if(points.length<=maxPoints) return points;
    const step=(points.length-1)/(maxPoints-1);
    const out=[];
    for(let k=0;k<maxPoints;k++) out.push(points[Math.round(k*step)]);
    return out;
  }
};
window.PlanejMath=PlanejMath;

/* =========================================================================================
   5) ESTADO DE TELA (efêmero, não é salvo no perfil — só o cache de taxas é salvo)
   ========================================================================================= */
function ensurePlanejView(){
  if(S.planejView) return S.planejView;
  S.planejView = {
    tool:'metas',
    metas:{
      mode:'terei', // 'terei' | 'preciso_valor' | 'preciso_prazo'
      inicial:1000, aporte:200, meta:50000, anos:5, meses:0, showIR:false,
      /* Array fixo, sempre na mesma ordem do PLANEJ_INDEX_CATALOG — cada item pode ser
         ligado/desligado no comparador sem precisar de UI de adicionar/remover linha. */
      selecionados:PLANEJ_INDEX_CATALOG.map(d=>({key:d.key, enabled:(d.key==='poupanca'||d.key==='cdi'||d.key==='selic'), pct:100, spread:6, customRate:12}))
    },
    fi:{ patrimonioAtual:0, aporte:500, indice:{key:'cdi', pct:100}, gastoMensalDesejado:4000, taxaRetirada:4, anos:20 },
    re:{ despesaMensal:0, mesesCobertura:6, valorAtual:0, aporte:300, indice:{key:'cdi', pct:100} },
    qs:{ janelaMeses:3, corteCategoria:'', cortePct:30 },
    fin:{ valor:100000, taxaModo:'anual', taxa:12, meses:60 },
    ci:{ origem:'manual', valorManual:150, categoria:'', corte:100, indice:{key:'cdi', pct:100}, anos:5 }
  };
  return S.planejView;
}

/* =========================================================================================
   6) COMPONENTES DE UI COMPARTILHADOS
   ========================================================================================= */
function planejToolTabsHTML(active){
  const tools=[
    {key:'metas', label:'Simulador de Metas'},
    {key:'fi', label:'Independência Financeira'},
    {key:'re', label:'Reserva de Emergência'},
    {key:'qs', label:'Quanto Sobra no Mês'},
    {key:'fin', label:'Financiamento SAC x Price'},
    {key:'ci', label:'Consumo x Investimento'}
  ];
  return `<div class="tabs pj-tool-tabs">${tools.map(t=>`<button class="tab-btn ${active===t.key?'active':''}" onclick="Planejamento.setTool('${t.key}')">${esc(t.label)}</button>`).join('')}</div>`;
}
/* Chips com as taxas atuais (Selic/CDI/Poupança/IPCA), com botão de atualizar. Aparece no topo
   de qualquer ferramenta que dependa de índice de rendimento. */
function planejRatesStripHTML(){
  const keys=['selic','cdi','poupanca','ipca'];
  const chips=keys.map(k=>{
    const r=PlanejRates.get(k), def=planejIndexDef(k==='ipca'?'ipca':k);
    const label=k==='ipca'?'IPCA (12m)':(k==='poupanca'?'Poupança':k.toUpperCase());
    const tag=r.manual?'manual':(r.isFallback?'referência':'BCB');
    return `<button type="button" class="pj-rate-chip pj-rate-tag-${esc(tag)}" onclick="Planejamento.editRate('${k}')" title="Clique para ajustar manualmente"><b>${esc(label)}</b><span>${planejPctFmt(r.value,2)}% a.a.</span><small>${tag==='manual'?'manual':(tag==='referência'?'referência':'oficial')}</small></button>`;
  }).join('');
  return `<div class="pj-rates-strip"><div class="pj-rates-chips">${chips}</div><button class="btn-outline btn-sm" onclick="Planejamento.refreshRates()">↻ Atualizar taxas</button></div>`;
}
function planejStatTile(label, value, extra=''){
  return `<div class="pj-stat"><span>${esc(label)}</span><b>${value}</b>${extra?`<small>${extra}</small>`:''}</div>`;
}
function planejStatRow(tiles){ return `<div class="pj-stat-row">${tiles.join('')}</div>`; }
/* Checkbox de seleção de índice, usado no Simulador de Metas e no Consumo x Investimento
   (comparador multi-índice). Mostra campos extras (%CDI, spread do IPCA+, taxa livre). */
function planejIndexCheckRow(sel, idxInList){
  const def=planejIndexDef(sel.key);
  const rate=PlanejRates.annualRateForSelection(sel);
  let extra='';
  if(sel.key==='cdi') extra=`<span class="pj-index-extra">a <input type="text" inputmode="decimal" class="pj-mini-input" value="${planejPctInputValue(sel.pct,0)}" oninput="Planejamento.updateSelIndexField(${idxInList},'pct',this.value)"> % do CDI</span>`;
  else if(sel.key==='ipca') extra=`<span class="pj-index-extra">IPCA + <input type="text" inputmode="decimal" class="pj-mini-input" value="${planejPctInputValue(sel.spread!=null?sel.spread:6,1)}" oninput="Planejamento.updateSelIndexField(${idxInList},'spread',this.value)"> % a.a.</span>`;
  else if(sel.key==='personalizada') extra=`<span class="pj-index-extra"><input type="text" inputmode="decimal" class="pj-mini-input" value="${planejPctInputValue(sel.customRate,2)}" oninput="Planejamento.updateSelIndexField(${idxInList},'customRate',this.value)"> % a.a.</span>`;
  return `<label class="pj-index-row" style="--pj-color:${def.color}"><input type="checkbox" ${sel.enabled?'checked':''} onchange="Planejamento.toggleSelIndex(${idxInList},this.checked)"><span class="pj-index-dot"></span><span class="pj-index-name">${esc(def.label)}</span>${extra}<span class="pj-index-rate">${planejPctFmt(rate,2)}% a.a.</span></label>`;
}
function planejSingleIndexSelectHTML(id, sel, selectChangeFn, valueChangeFn){
  const opts=PLANEJ_INDEX_CATALOG.map(d=>`<option value="${d.key}" ${sel.key===d.key?'selected':''}>${esc(d.label)}</option>`).join('');
  valueChangeFn = valueChangeFn || selectChangeFn;
  let extra='';
  if(sel.key==='cdi') extra=`<div class="field"><label>% do CDI</label><input type="text" inputmode="decimal" id="${id}_pct" value="${planejPctInputValue(sel.pct,0)}" oninput="${valueChangeFn}"></div>`;
  else if(sel.key==='ipca') extra=`<div class="field"><label>Spread acima do IPCA (% a.a.)</label><input type="text" inputmode="decimal" id="${id}_spread" value="${planejPctInputValue(sel.spread!=null?sel.spread:6,1)}" oninput="${valueChangeFn}"></div>`;
  else if(sel.key==='personalizada') extra=`<div class="field"><label>Taxa livre (% a.a.)</label><input type="text" inputmode="decimal" id="${id}_custom" value="${planejPctInputValue(sel.customRate,2)}" oninput="${valueChangeFn}"></div>`;
  return `<div class="field"><label>Índice de rendimento</label><select id="${id}_key" onchange="${selectChangeFn}">${opts}</select></div>${extra}`;
}
function planejChartCard(title, sub, innerHTML){
  return `<div class="panel-box pj-chart-card"><p class="panel-title">${esc(title)}</p>${sub?`<p class="desc" style="margin:-2px 0 10px;">${esc(sub)}</p>`:''}${innerHTML}</div>`;
}

/* =========================================================================================
   7) CONTROLADOR PRINCIPAL
   ========================================================================================= */
const Planejamento = {
  render(){
    ensurePlanejView();
    setTimeout(()=>Planejamento.ensureRatesLoaded(), 0);
    const tool=S.planejView.tool;
    setTimeout(()=>Planejamento.mountToolInputs(tool), 0);
    return `<div class="pj-page">
      ${planejToolTabsHTML(tool)}
      <div id="pj_tool_root">${this.renderToolBody(tool)}</div>
    </div>`;
  },
  renderToolBody(tool){
    const fn={metas:'renderMetas',fi:'renderFI',re:'renderRE',qs:'renderQS',fin:'renderFin',ci:'renderCI'}[tool]||'renderMetas';
    return this[fn]();
  },
  setTool(key){ ensurePlanejView().tool=key; renderView(); },
  renderTool(){
    const root=document.getElementById('pj_tool_root');
    if(!root){ renderView(); return; }
    root.innerHTML=this.renderToolBody(S.planejView.tool);
    this.mountToolInputs(S.planejView.tool);
  },
  /* Liga a máscara de dinheiro padrão e a limpeza das setinhas de number nos campos de valor
     de cada ferramenta, depois que o HTML já está no DOM (os campos não são recriados a cada
     letra digitada — só o bloco de resultados é, então a máscara fica presa ao campo). */
  mountToolInputs(tool){
    const fn={metas:'mountMetasInputs',fi:'mountFIInputs',re:'mountREInputs',qs:null,fin:'mountFinInputs',ci:'mountCIInputs'}[tool];
    if(fn && this[fn]) this[fn]();
  },
  mountMetasInputs(){
    const v=ensurePlanejView().metas;
    planejMountMoneyMask(document.getElementById('pj_metas_inicial'), v.inicial, val=>{ v.inicial=planejParseNum(val); this.refreshMetasResults(); });
    planejMountMoneyMask(document.getElementById('pj_metas_aporte'), v.aporte, val=>{ v.aporte=planejParseNum(val); this.refreshMetasResults(); });
    planejMountMoneyMask(document.getElementById('pj_metas_meta'), v.meta, val=>{ v.meta=planejParseNum(val); this.refreshMetasResults(); });
    planejMountIntField(document.getElementById('pj_metas_anos'), val=>{ v.anos=Math.max(0,Math.round(Number(val)||0)); this.refreshMetasResults(); });
    planejMountIntField(document.getElementById('pj_metas_meses'), val=>{ v.meses=Math.max(0,Math.round(Number(val)||0)); this.refreshMetasResults(); });
  },
  mountFIInputs(){
    const v=ensurePlanejView().fi;
    planejMountMoneyMask(document.getElementById('pj_fi_patrimonio'), v.patrimonioAtual, val=>{ v.patrimonioAtual=planejParseNum(val); this.refreshFI(); });
    planejMountMoneyMask(document.getElementById('pj_fi_aporte'), v.aporte, val=>{ v.aporte=planejParseNum(val); this.refreshFI(); });
    planejMountMoneyMask(document.getElementById('pj_fi_gasto'), v.gastoMensalDesejado, val=>{ v.gastoMensalDesejado=planejParseNum(val); this.refreshFI(); });
    planejMountIntField(document.getElementById('pj_fi_anos'), val=>{ v.anos=Math.max(1,Math.round(Number(val)||1)); this.refreshFI(); });
  },
  mountREInputs(){
    const v=ensurePlanejView().re;
    planejMountMoneyMask(document.getElementById('pj_re_despesa'), v.despesaMensal, val=>{ v.despesaMensal=planejParseNum(val); this.refreshRE(); });
    planejMountMoneyMask(document.getElementById('pj_re_valor_atual'), v.valorAtual, val=>{ v.valorAtual=planejParseNum(val); this.refreshRE(); });
    planejMountMoneyMask(document.getElementById('pj_re_aporte'), v.aporte, val=>{ v.aporte=planejParseNum(val); this.refreshRE(); });
    planejMountIntField(document.getElementById('pj_re_meses_cobertura'), val=>{ v.mesesCobertura=Math.max(1,Math.round(Number(val)||1)); this.refreshRE(); });
  },
  mountFinInputs(){
    const v=ensurePlanejView().fin;
    planejMountMoneyMask(document.getElementById('pj_fin_valor'), v.valor, val=>{ v.valor=planejParseNum(val); this.refreshFin(); });
    planejMountIntField(document.getElementById('pj_fin_meses'), val=>{ v.meses=Math.max(1,Math.round(Number(val)||1)); this.refreshFin(); });
  },
  mountCIInputs(){
    const v=ensurePlanejView().ci;
    planejMountMoneyMask(document.getElementById('pj_ci_valor_manual'), v.valorManual, val=>{ v.valorManual=planejParseNum(val); this.refreshCI(); });
    planejMountIntField(document.getElementById('pj_ci_anos'), val=>{ v.anos=Math.max(1,Math.round(Number(val)||1)); this.refreshCI(); });
  },
  ensureRatesLoaded(){
    const store=ensurePlanejRatesStore();
    const stale=['selic','cdi','poupanca','ipca'].some(k=>!store[k]||(!store[k].manual&&(Date.now()-(store[k].fetchedAt||0))>6*60*60*1000));
    if(!stale) return;
    PlanejRates.fetchAll().then(()=>{ if(S.view==='planejamento') Planejamento.renderTool(); });
  },
  refreshRates(){ toast('Atualizando taxas do Banco Central...'); PlanejRates.fetchAll({force:true}).then(()=>{ Planejamento.renderTool(); toast('Taxas atualizadas.'); }); },
  editRate(key){
    const cur=PlanejRates.get(key);
    const labels={selic:'Selic (Meta Copom)',cdi:'CDI anualizado',poupanca:'Poupança (equivalente anual)',ipca:'IPCA acumulado 12 meses'};
    openModal({
      title:'Ajustar '+(labels[key]||key),
      sub:'Por padrão o Borion busca esse valor no Banco Central. Defina um valor manual só se quiser simular um cenário diferente do oficial.',
      fields:[{key:'valor', label:'Taxa (% ao ano)', type:'text', default:planejPctInputValue(cur.value,2)}],
      saveLabel:'Salvar taxa manual',
      onSave(v){
        const num=planejParseNum(v.valor);
        if(num<=0 && num!==0){ toast('Informe um valor de taxa válido.'); return; }
        PlanejRates.setManual(key,num);
        closeModal();
        Planejamento.renderTool();
        const strip=document.getElementById('pj_rates_strip'); if(strip) strip.outerHTML=planejRatesStripHTML();
        toast('Taxa definida manualmente. Toque em "Atualizar taxas" quando quiser voltar ao valor oficial.');
      },
      extraHTML:(cur.manual?`<button type="button" class="btn-outline btn-sm btn-block" style="margin-top:8px;" onclick="PlanejRates.clearManual('${key}'); closeModal(); Planejamento.renderTool();">Voltar a usar o valor oficial do BCB</button>`:'')
    });
  },

  /* =======================================================================================
     FERRAMENTA 1 — SIMULADOR DE METAS
     ======================================================================================= */
  computeMetas(){
    const v=ensurePlanejView().metas;
    const enabled=v.selecionados.filter(s=>s.enabled);
    let displayMonths;
    if(v.mode==='preciso_prazo'){
      const needed=enabled.map(s=>PlanejMath.requiredMonths({initial:v.inicial, monthly:v.aporte, goal:v.meta, annualPct:PlanejRates.annualRateForSelection(s)}));
      const finite=needed.filter(n=>n!=null);
      displayMonths=finite.length?Math.max(...finite):120;
    } else {
      displayMonths=(Number(v.anos)||0)*12+(Number(v.meses)||0);
    }
    displayMonths=Math.min(Math.max(displayMonths,1),1200);
    const results=enabled.map(s=>{
      const rate=PlanejRates.annualRateForSelection(s), def=planejIndexDef(s.key);
      let monthlyForProjection=v.aporte, neededMonths=null, neededMonthly=null;
      if(v.mode==='preciso_valor'){
        neededMonthly=PlanejMath.requiredMonthly({initial:v.inicial, goal:v.meta, annualPct:rate, months:displayMonths});
        monthlyForProjection=neededMonthly;
      } else if(v.mode==='preciso_prazo'){
        neededMonths=PlanejMath.requiredMonths({initial:v.inicial, monthly:v.aporte, goal:v.meta, annualPct:rate});
      }
      const proj=PlanejMath.projectSeries({initial:v.inicial, monthly:monthlyForProjection, annualPct:rate, months:displayMonths});
      const ir=PlanejMath.applyIR({grossFinal:proj.finalSaldo, totalPrincipal:proj.totalAportado, months:displayMonths, isento:def.isento});
      return {sel:s, def, rate, proj, ir, neededMonths, neededMonthly};
    });
    return {displayMonths, results, mode:v.mode};
  },
  renderMetas(){
    const v=ensurePlanejView().metas;
    const {displayMonths, results, mode}=this.computeMetas();
    const showMeta=mode!=='terei', showAporteInput=mode!=='preciso_valor', showPrazoInput=mode!=='preciso_prazo';
    const indexRows=v.selecionados.map((s,i)=>planejIndexCheckRow(s,i)).join('');
    return `
    <div class="panel-box pj-intro"><p class="panel-title">🎯 Simulador de Metas</p><p class="desc">Descubra quanto vai ter guardando por mês, ou quanto precisa guardar (e por quanto tempo) pra bater uma meta — comparando Poupança, CDI, Selic, IPCA+ ou uma taxa livre, lado a lado.</p></div>
    <div class="panel-box">
      <div class="segmented-toggle pj-mode-toggle">
        <button class="seg-btn ${mode==='terei'?'active':''}" onclick="Planejamento.setMetasMode('terei')">Quanto vou ter</button>
        <button class="seg-btn ${mode==='preciso_valor'?'active':''}" onclick="Planejamento.setMetasMode('preciso_valor')">Quanto preciso guardar (por valor)</button>
        <button class="seg-btn ${mode==='preciso_prazo'?'active':''}" onclick="Planejamento.setMetasMode('preciso_prazo')">Em quanto tempo bato a meta</button>
      </div>
      <div class="grid2 pj-grid" style="margin-top:16px;">
        <div>
          <div class="field"><label>Valor inicial</label><input type="text" inputmode="decimal" class="money-input" id="pj_metas_inicial"></div>
          ${showAporteInput?`<div class="field"><label>Aporte mensal</label><input type="text" inputmode="decimal" class="money-input" id="pj_metas_aporte"></div>`:`<div class="info-box">O aporte mensal necessário é calculado por índice na coluna de resultados — cada um rende diferente, então cada um pede um valor diferente.</div>`}
          ${showMeta?`<div class="field"><label>Valor da meta</label><input type="text" inputmode="decimal" class="money-input" id="pj_metas_meta"></div>`:''}
          ${showPrazoInput?`<div class="field"><label>Prazo</label><div class="pj-prazo-row"><input type="text" inputmode="numeric" id="pj_metas_anos" value="${v.anos}"><span>anos</span><input type="text" inputmode="numeric" id="pj_metas_meses" value="${v.meses}"><span>meses</span></div></div>`:''}
          <div class="field-check"><input type="checkbox" id="pj_metas_ir" ${v.showIR?'checked':''} onchange="Planejamento.toggleMetasIR(this.checked)"> <label for="pj_metas_ir" style="margin:0;">Mostrar Imposto de Renda (avançado)</label></div>
        </div>
        <div>
          <p class="panel-title" style="font-size:12px;">Comparar índices</p>
          <div class="pj-index-list">${indexRows}</div>
        </div>
      </div>
    </div>
    <div id="pj_metas_results">${this.renderMetasResults({displayMonths,results,mode},v.showIR)}</div>`;
  },
  renderMetasResults(computed, showIR){
    const {displayMonths, results, mode}=computed;
    if(!results.length) return `<div class="panel-box"><p class="empty-note">Marque ao menos um índice para comparar.</p></div>`;
    /* No modo "em quanto tempo" o melhor é quem chega primeiro na meta (menos meses);
       nos outros dois modos, o melhor é quem termina com mais dinheiro. */
    const sorted=results.slice().sort((a,b)=>{
      if(mode==='preciso_prazo'){
        const am=a.neededMonths==null?Infinity:a.neededMonths, bm=b.neededMonths==null?Infinity:b.neededMonths;
        return am-bm;
      }
      return (showIR?b.ir.net:b.proj.finalSaldo)-(showIR?a.ir.net:a.proj.finalSaldo);
    });
    const best=sorted[0];
    const headline = mode==='preciso_prazo'
      ? planejStatRow([
          planejStatTile('Mais rápido pra bater a meta', best.neededMonths!=null?planejMonthsHuman(best.neededMonths):'não alcançável', PlanejRates.labelForSelection(best.sel)),
          planejStatTile('Chega em', best.neededMonths!=null?planejDateAddMonths(best.neededMonths):'—'),
          planejStatTile('Índice comparado no gráfico até', planejMonthsHuman(displayMonths))
        ])
      : planejStatRow([
          planejStatTile('Melhor opção', PlanejRates.labelForSelection(best.sel)),
          planejStatTile('Valor final'+(showIR?' líquido':''), brl(showIR?best.ir.net:best.proj.finalSaldo)),
          planejStatTile('Total investido', brl(best.proj.totalAportado)),
          planejStatTile('Rendimento'+(showIR?' líquido':' bruto'), brl(showIR?(best.ir.net-best.proj.totalAportado):best.proj.totalRendimento))
        ]);
    const rows=sorted.map(r=>{
      const label=PlanejRates.labelForSelection(r.sel);
      const valorFinal=showIR?r.ir.net:r.proj.finalSaldo;
      const rendimento=showIR?(r.ir.net-r.proj.totalAportado):r.proj.totalRendimento;
      const extra=mode==='preciso_prazo'?(r.neededMonths!=null?planejMonthsHuman(r.neededMonths):'não alcançável nesse ritmo'):(mode==='preciso_valor'?('aporte: '+brlText(r.neededMonthly)+'/mês'):'');
      return `<tr><td><span class="pj-legend-dot" style="background:${r.def.color}"></span>${esc(label)}</td><td class="cs-cell-value">${brl(valorFinal)}</td><td class="cs-cell-value">${brl(r.proj.totalAportado)}</td><td class="cs-cell-value ${rendimento>=0?'val-pos':'val-neg'}">${brl(rendimento)}</td>${showIR?`<td class="cs-cell-value">${brl(r.ir.tax)} <small>(${planejPctFmt(r.ir.taxRatePct,1)}%)</small></td>`:''}<td class="pj-extra-col">${esc(extra)}</td></tr>`;
    }).join('');
    const table=`<div class="panel-box"><p class="panel-title">Comparativo entre índices</p><div class="table-scroll"><table><thead><tr><th>Índice</th><th style="text-align:right;">Valor final${showIR?' líquido':''}</th><th style="text-align:right;">Total investido</th><th style="text-align:right;">Rendimento</th>${showIR?'<th style="text-align:right;">IR pago</th>':''}<th>${mode==='preciso_prazo'?'Tempo até a meta':(mode==='preciso_valor'?'Aporte necessário':'')}</th></tr></thead><tbody>${rows}</tbody></table></div></div>`;
    const chartSeries=results.map(r=>({name:PlanejRates.labelForSelection(r.sel), color:r.def.color, values:PlanejMath.resample(r.proj.points,48).map(p=>p.saldo)}));
    const chartLabels=PlanejMath.resample(results[0].proj.points,48).map(p=>p.m===0?'Início':(p.m%12===0?(p.m/12)+'a':p.m+'m'));
    const evolChart=planejChartCard('Evolução do saldo', 'Quanto cada índice acumula mês a mês, considerando os aportes.', renderLineChart({series:chartSeries, labels:chartLabels, height:220}));
    const barSeries=[
      {name:'Total investido', color:'#96a3b1', values:results.map(r=>r.proj.totalAportado)},
      {name:'Rendimento', color:'#c9a45c', values:results.map(r=>showIR?(r.ir.net-r.proj.totalAportado):r.proj.totalRendimento)}
    ];
    const barLabels=results.map(r=>r.def.short);
    const barChart=planejChartCard('Investido x Rendimento', 'Quanto do valor final é dinheiro seu e quanto é juros, por índice.', renderBarChart({series:barSeries, labels:barLabels, height:200}));
    return `${headline}${table}<div class="grid2">${evolChart}${barChart}</div>`;
  },
  refreshMetasResults(){
    const el=document.getElementById('pj_metas_results');
    if(!el) return;
    const v=ensurePlanejView().metas;
    el.innerHTML=this.renderMetasResults(this.computeMetas(), v.showIR);
  },
  setMetasMode(mode){ ensurePlanejView().metas.mode=mode; this.renderTool(); },
  updateMetasNumber(field,value){ ensurePlanejView().metas[field]=planejParseNum(value); this.refreshMetasResults(); },
  updateMetasPrazo(field,value){ ensurePlanejView().metas[field]=Math.max(0,Math.round(Number(value)||0)); this.refreshMetasResults(); },
  toggleMetasIR(checked){ ensurePlanejView().metas.showIR=checked; this.refreshMetasResults(); },
  toggleSelIndex(idx,checked){ ensurePlanejView().metas.selecionados[idx].enabled=checked; this.renderTool(); },
  updateSelIndexField(idx,field,value){ ensurePlanejView().metas.selecionados[idx][field]=planejParseNum(value); this.refreshMetasResults(); const row=document.querySelectorAll('.pj-index-row')[idx]; if(row){const rateEl=row.querySelector('.pj-index-rate'); if(rateEl)rateEl.textContent=planejPctFmt(PlanejRates.annualRateForSelection(ensurePlanejView().metas.selecionados[idx]),2)+'% a.a.';} },

  /* =======================================================================================
     FERRAMENTA 2 — INDEPENDÊNCIA FINANCEIRA / APOSENTADORIA
     ======================================================================================= */
  computeFI(){
    const v=ensurePlanejView().fi;
    const rate=PlanejRates.annualRateForSelection(v.indice);
    const patrimonioNecessario=v.taxaRetirada>0?(v.gastoMensalDesejado*12)/(v.taxaRetirada/100):0;
    const mesesNecessarios=PlanejMath.requiredMonths({initial:v.patrimonioAtual, monthly:v.aporte, goal:patrimonioNecessario, annualPct:rate});
    const aporteParaPrazo=PlanejMath.requiredMonthly({initial:v.patrimonioAtual, goal:patrimonioNecessario, annualPct:rate, months:Math.max(1,v.anos*12)});
    const rendaHoje=(v.patrimonioAtual*(v.taxaRetirada/100))/12;
    const displayMonths=Math.min(Math.max(mesesNecessarios||v.anos*12, v.anos*12, 12),1200);
    const proj=PlanejMath.projectSeries({initial:v.patrimonioAtual, monthly:v.aporte, annualPct:rate, months:displayMonths});
    return {rate, patrimonioNecessario, mesesNecessarios, aporteParaPrazo, rendaHoje, displayMonths, proj};
  },
  renderFI(){
    const v=ensurePlanejView().fi;
    return `
    <div class="panel-box pj-intro"><p class="panel-title">🧭 Independência Financeira</p><p class="desc">Quanto patrimônio você precisa acumular pra viver de renda, quanto tempo falta no seu ritmo atual, e quanto precisaria aportar pra chegar num prazo que você escolher.</p></div>
    <div class="panel-box">
      <div class="grid2 pj-grid">
        <div>
          <div class="field"><label>Patrimônio já investido hoje</label><input type="text" inputmode="decimal" class="money-input" id="pj_fi_patrimonio"></div>
          <div class="field"><label>Aporte mensal atual</label><input type="text" inputmode="decimal" class="money-input" id="pj_fi_aporte"></div>
          ${planejSingleIndexSelectHTML('pj_fi_idx', v.indice, "Planejamento.updateFIIndexKey()", "Planejamento.updateFIIndexValue()")}
        </div>
        <div>
          <div class="field"><label>Renda mensal desejada na aposentadoria</label><input type="text" inputmode="decimal" class="money-input" id="pj_fi_gasto"></div>
          <div class="field"><label>Taxa de retirada segura (% ao ano)</label><input type="text" inputmode="decimal" value="${planejPctInputValue(v.taxaRetirada,1)}" oninput="Planejamento.updateFI('taxaRetirada',this.value)"><small class="modal-sub">A "regra dos 4%" é a mais usada como referência internacional.</small></div>
          <div class="field"><label>Prazo desejado para se aposentar (anos)</label><input type="text" inputmode="numeric" id="pj_fi_anos" value="${v.anos}"></div>
        </div>
      </div>
    </div>
    <div id="pj_fi_results">${this.renderFIResults(this.computeFI())}</div>`;
  },
  renderFIResults(c){
    const stats=planejStatRow([
      planejStatTile('Patrimônio necessário', brl(c.patrimonioNecessario), 'para gerar a renda mensal desejada'),
      planejStatTile('Tempo no ritmo atual', c.mesesNecessarios!=null?planejMonthsHuman(c.mesesNecessarios):'não alcançável nesse ritmo'),
      planejStatTile('Aporte p/ chegar no prazo escolhido', brl(Math.max(0,c.aporteParaPrazo))+'/mês'),
      planejStatTile('Renda mensal hoje, parando de aportar', brl(Math.max(0,c.rendaHoje)))
    ]);
    const labels=PlanejMath.resample(c.proj.points,48).map(p=>p.m===0?'Início':(p.m%12===0?(p.m/12)+'a':p.m+'m'));
    const series=[
      {name:'Patrimônio projetado', color:'#c9a45c', values:PlanejMath.resample(c.proj.points,48).map(p=>p.saldo)},
      {name:'Meta de independência', color:'#4d82ff', values:labels.map(()=>c.patrimonioNecessario)}
    ];
    const chart=planejChartCard('Evolução até a independência financeira', 'A linha azul é o patrimônio necessário; a dourada é sua projeção real.', renderLineChart({series, labels, height:230}));
    return `${stats}${chart}`;
  },
  refreshFI(){ const el=document.getElementById('pj_fi_results'); if(el) el.innerHTML=this.renderFIResults(this.computeFI()); },
  updateFI(field,value){ ensurePlanejView().fi[field]=field==='anos'?Math.max(1,Math.round(Number(value)||1)):planejParseNum(value); this.refreshFI(); },
  updateFIIndex(){
    const v=ensurePlanejView().fi;
    const key=document.getElementById('pj_fi_idx_key').value;
    v.indice={key, pct:v.indice.pct||100, spread:v.indice.spread!=null?v.indice.spread:6, customRate:v.indice.customRate||12};
    this.renderTool();
  },
  updateFIIndexKey(){ this.updateFIIndex(); },
  updateFIIndexValue(){
    const v=ensurePlanejView().fi;
    const pctEl=document.getElementById('pj_fi_idx_pct'); if(pctEl) v.indice.pct=planejParseNum(pctEl.value);
    const spreadEl=document.getElementById('pj_fi_idx_spread'); if(spreadEl) v.indice.spread=planejParseNum(spreadEl.value);
    const customEl=document.getElementById('pj_fi_idx_custom'); if(customEl) v.indice.customRate=planejParseNum(customEl.value);
    this.refreshFI();
  },

  /* =======================================================================================
     FERRAMENTA 3 — RESERVA DE EMERGÊNCIA
     ======================================================================================= */
  computeRE(){
    const v=ensurePlanejView().re;
    const rate=PlanejRates.annualRateForSelection(v.indice);
    const reservaIdeal=Math.max(0,v.despesaMensal*v.mesesCobertura);
    const falta=Math.max(0, reservaIdeal-v.valorAtual);
    const coberturaAtualMeses=v.despesaMensal>0?(v.valorAtual/v.despesaMensal):0;
    const mesesParaCompletar=falta>0?PlanejMath.requiredMonths({initial:v.valorAtual, monthly:v.aporte, goal:reservaIdeal, annualPct:rate}):0;
    const displayMonths=Math.min(Math.max(mesesParaCompletar||6,6),360);
    const proj=PlanejMath.projectSeries({initial:v.valorAtual, monthly:v.aporte, annualPct:rate, months:displayMonths});
    return {rate, reservaIdeal, falta, coberturaAtualMeses, mesesParaCompletar, displayMonths, proj};
  },
  renderRE(){
    const v=ensurePlanejView().re;
    return `
    <div class="panel-box pj-intro"><p class="panel-title">🛟 Reserva de Emergência</p><p class="desc">Baseado nas suas despesas mensais, quanto vale sua reserva ideal, quanto falta guardar e em quanto tempo você completa no aporte atual.</p></div>
    <div class="panel-box">
      <div class="grid2 pj-grid">
        <div>
          <div class="field"><label>Despesa mensal a cobrir</label><input type="text" inputmode="decimal" class="money-input" id="pj_re_despesa"></div>
          <button type="button" class="btn-outline btn-sm" onclick="Planejamento.useRealExpenseAverage()">Usar minha média real de despesas (últimos 6 meses)</button>
          <div class="field" style="margin-top:14px;"><label>Meses de cobertura desejados</label><div class="segmented-toggle">
            ${[3,6,12].map(n=>`<button type="button" class="seg-btn ${v.mesesCobertura===n?'active':''}" onclick="Planejamento.setRECobertura(${n})">${n} meses</button>`).join('')}
          </div><input type="text" inputmode="numeric" id="pj_re_meses_cobertura" style="margin-top:8px;" value="${v.mesesCobertura}"></div>
        </div>
        <div>
          <div class="field"><label>Valor já guardado para emergência hoje</label><input type="text" inputmode="decimal" class="money-input" id="pj_re_valor_atual"></div>
          <div class="field"><label>Aporte mensal para completar</label><input type="text" inputmode="decimal" class="money-input" id="pj_re_aporte"></div>
          ${planejSingleIndexSelectHTML('pj_re_idx', v.indice, "Planejamento.updateREIndexKey()", "Planejamento.updateREIndexValue()")}
        </div>
      </div>
    </div>
    <div id="pj_re_results">${this.renderREResults(this.computeRE())}</div>`;
  },
  renderREResults(c){
    const v=ensurePlanejView().re;
    const pctCoberta=v.mesesCobertura>0?Math.min(100,(c.coberturaAtualMeses/v.mesesCobertura)*100):0;
    const gauge=`<div class="panel-box"><p class="panel-title">Cobertura atual</p><div class="pj-gauge-track"><div class="pj-gauge-fill" style="width:${pctCoberta.toFixed(1)}%"></div></div><div class="pj-gauge-labels"><span>${planejPctFmt(c.coberturaAtualMeses,1)} meses guardados</span><span>meta: ${v.mesesCobertura} meses</span></div></div>`;
    const stats=planejStatRow([
      planejStatTile('Reserva ideal', brl(c.reservaIdeal)),
      planejStatTile('Falta guardar', brl(c.falta)),
      planejStatTile('Tempo para completar', c.falta<=0?'reserva completa':(c.mesesParaCompletar!=null?planejMonthsHuman(c.mesesParaCompletar):'não alcançável nesse ritmo')),
      planejStatTile('Rende ao ano', planejPctFmt(c.rate,2)+'%')
    ]);
    const labels=PlanejMath.resample(c.proj.points,36).map(p=>p.m===0?'Início':(p.m%12===0?(p.m/12)+'a':p.m+'m'));
    const series=[
      {name:'Guardado', color:'#4d82ff', values:PlanejMath.resample(c.proj.points,36).map(p=>p.saldo)},
      {name:'Reserva ideal', color:'#c9a45c', values:labels.map(()=>c.reservaIdeal)}
    ];
    const chart=planejChartCard('Caminho até a reserva ideal', '', renderLineChart({series, labels, height:210}));
    return `${gauge}${stats}${chart}`;
  },
  refreshRE(){ const el=document.getElementById('pj_re_results'); if(el) el.innerHTML=this.renderREResults(this.computeRE()); },
  updateRE(field,value){ ensurePlanejView().re[field]=planejParseNum(value); this.refreshRE(); },
  setRECobertura(n){ ensurePlanejView().re.mesesCobertura=n; this.renderTool(); },
  useRealExpenseAverage(){
    const avg=planejAverageMonthly(despesasMes,6);
    if(!avg){ toast('Não encontrei despesas lançadas nos últimos meses.'); return; }
    ensurePlanejView().re.despesaMensal=Math.round(avg*100)/100;
    this.renderTool();
    toast('Preenchido com a média real dos últimos 6 meses.');
  },
  updateREIndexKey(){
    const v=ensurePlanejView().re;
    const key=document.getElementById('pj_re_idx_key').value;
    v.indice={key, pct:v.indice.pct||100, spread:v.indice.spread!=null?v.indice.spread:6, customRate:v.indice.customRate||12};
    this.renderTool();
  },
  updateREIndexValue(){
    const v=ensurePlanejView().re;
    const pctEl=document.getElementById('pj_re_idx_pct'); if(pctEl) v.indice.pct=planejParseNum(pctEl.value);
    const spreadEl=document.getElementById('pj_re_idx_spread'); if(spreadEl) v.indice.spread=planejParseNum(spreadEl.value);
    const customEl=document.getElementById('pj_re_idx_custom'); if(customEl) v.indice.customRate=planejParseNum(customEl.value);
    this.refreshRE();
  },

  /* =======================================================================================
     FERRAMENTA 4 — QUANTO SOBRA NO FIM DO MÊS
     ======================================================================================= */
  computeQS(){
    const v=ensurePlanejView().qs;
    const janela=v.janelaMeses;
    const mediaReceita=planejAverageMonthly(receitaMes,janela);
    const mediaDespesa=planejAverageMonthly(despesasMes,janela);
    const saldoMedio=mediaReceita-mediaDespesa;
    const mediaCategoria=v.corteCategoria?planejAverageCategoryVariable(v.corteCategoria,janela):0;
    const corteValor=mediaCategoria*(v.cortePct/100);
    const novoSaldoMedio=saldoMedio+corteValor;
    const economiaAno=corteValor*12;
    const rateRef=PlanejRates.get('cdi').value;
    const projInvestindo=corteValor>0?PlanejMath.projectSeries({initial:0, monthly:corteValor, annualPct:rateRef, months:60}):null;
    return {mediaReceita, mediaDespesa, saldoMedio, mediaCategoria, corteValor, novoSaldoMedio, economiaAno, rateRef, projInvestindo};
  },
  renderQS(){
    const v=ensurePlanejView().qs;
    const categorias=(S.data&&S.data.categorias&&S.data.categorias.variavel)||[];
    const catOpts=`<option value="">Nenhuma — só projetar o saldo</option>`+categorias.map(c=>`<option value="${esc(c)}" ${v.corteCategoria===c?'selected':''}>${esc(c)}</option>`).join('');
    return `
    <div class="panel-box pj-intro"><p class="panel-title">📉 Quanto Sobra no Fim do Mês</p><p class="desc">Projeção baseada na sua média real de receitas e despesas lançadas no Borion — e o que muda se você cortar uma categoria específica.</p></div>
    <div class="panel-box">
      <div class="grid2 pj-grid">
        <div>
          <div class="field"><label>Média calculada sobre</label><div class="segmented-toggle">${[3,6,12].map(n=>`<button type="button" class="seg-btn ${v.janelaMeses===n?'active':''}" onclick="Planejamento.setQSJanela(${n})">${n} meses</button>`).join('')}</div></div>
        </div>
        <div>
          <div class="field"><label>Simular corte em uma categoria (opcional)</label><select id="pj_qs_cat" onchange="Planejamento.updateQSCategoria()">${catOpts}</select></div>
          <div class="field"><label>Corte na categoria (%)</label><input type="range" min="0" max="100" step="5" id="pj_qs_pct" value="${v.cortePct}" oninput="Planejamento.updateQSCortePct(this.value)"><small class="modal-sub">${v.cortePct}% de corte</small></div>
        </div>
      </div>
    </div>
    <div id="pj_qs_results">${this.renderQSResults(this.computeQS())}</div>`;
  },
  renderQSResults(c){
    const v=ensurePlanejView().qs;
    const stats=planejStatRow([
      planejStatTile('Receita média', brl(c.mediaReceita)),
      planejStatTile('Despesa média', brl(c.mediaDespesa)),
      planejStatTile('Sobra média hoje', brl(c.saldoMedio)),
      planejStatTile(v.corteCategoria?'Sobra média com o corte':'—', v.corteCategoria?brl(c.novoSaldoMedio):'—')
    ]);
    let cortePanel='';
    if(v.corteCategoria && c.corteValor>0){
      cortePanel=`<div class="info-box">Cortando ${v.cortePct}% de <b>${esc(v.corteCategoria)}</b> (média de ${brlText(c.mediaCategoria)}/mês) libera <b>${brlText(c.corteValor)}/mês</b> — ${brlText(c.economiaAno)} por ano. Investindo essa diferença ao CDI (${planejPctFmt(c.rateRef,2)}% a.a.), em 5 anos viraria <b>${brlText(c.projInvestindo.finalSaldo)}</b>.</div>`;
    }
    const barSeries=[{name:'Média mensal', color:'#c9a45c', values:[c.mediaReceita, c.mediaDespesa, v.corteCategoria?c.mediaDespesa-c.corteValor:c.mediaDespesa]}];
    const barLabels=['Receita','Despesa','Despesa com corte'];
    const barChart=planejChartCard('Receita x Despesa', '', renderBarChart({series:barSeries, labels:barLabels, height:190}));
    let lineChart='';
    if(c.projInvestindo){
      const labels=PlanejMath.resample(c.projInvestindo.points,24).map(p=>p.m===0?'Início':(p.m%12===0?(p.m/12)+'a':p.m+'m'));
      const series=[{name:'Se investir a diferença', color:'#22c55e', values:PlanejMath.resample(c.projInvestindo.points,24).map(p=>p.saldo)}];
      lineChart=planejChartCard('Se você investisse o valor cortado (CDI)', 'Projeção de 5 anos.', renderLineChart({series, labels, height:190}));
    }
    return `${stats}${cortePanel}<div class="grid2">${barChart}${lineChart||'<div></div>'}</div>`;
  },
  refreshQS(){ const el=document.getElementById('pj_qs_results'); if(el) el.innerHTML=this.renderQSResults(this.computeQS()); },
  setQSJanela(n){ ensurePlanejView().qs.janelaMeses=n; this.renderTool(); },
  updateQSCategoria(){ ensurePlanejView().qs.corteCategoria=document.getElementById('pj_qs_cat').value; this.refreshQS(); },
  updateQSCortePct(value){ const v=ensurePlanejView().qs; v.cortePct=Number(value)||0; const small=document.querySelector('#pj_qs_pct+small,#pj_qs_pct ~ small'); if(small) small.textContent=v.cortePct+'% de corte'; this.refreshQS(); },

  /* =======================================================================================
     FERRAMENTA 5 — COMPARADOR DE FINANCIAMENTO (SAC x PRICE)
     ======================================================================================= */
  computeFin(){
    const v=ensurePlanejView().fin;
    const annualPct=v.taxaModo==='anual'?v.taxa:((Math.pow(1+v.taxa/100,12)-1)*100);
    const sac=PlanejMath.buildSAC({principal:v.valor, annualPct, months:v.meses});
    const price=PlanejMath.buildPRICE({principal:v.valor, annualPct, months:v.meses});
    return {annualPct, sac, price};
  },
  renderFin(){
    const v=ensurePlanejView().fin;
    return `
    <div class="panel-box pj-intro"><p class="panel-title">🏠 Financiamento SAC x Price</p><p class="desc">Compare os dois sistemas de amortização lado a lado: parcelas, juros totais e evolução do saldo devedor.</p></div>
    <div class="panel-box">
      <div class="grid2 pj-grid">
        <div>
          <div class="field"><label>Valor financiado</label><input type="text" inputmode="decimal" class="money-input" id="pj_fin_valor"></div>
          <div class="field"><label>Número de parcelas (meses)</label><input type="text" inputmode="numeric" id="pj_fin_meses" value="${v.meses}"></div>
        </div>
        <div>
          <div class="field"><label>Taxa de juros</label><div class="pj-prazo-row"><input type="text" inputmode="decimal" value="${planejPctInputValue(v.taxa,2)}" oninput="Planejamento.updateFin('taxa',this.value)"><div class="segmented-toggle" style="flex:1;"><button type="button" class="seg-btn ${v.taxaModo==='mensal'?'active':''}" onclick="Planejamento.setFinTaxaModo('mensal')">% a.m.</button><button type="button" class="seg-btn ${v.taxaModo==='anual'?'active':''}" onclick="Planejamento.setFinTaxaModo('anual')">% a.a.</button></div></div></div>
        </div>
      </div>
    </div>
    <div id="pj_fin_results">${this.renderFinResults(this.computeFin())}</div>`;
  },
  renderFinResults(c){
    const v=ensurePlanejView().fin;
    const diff=c.sac.totalJuros-c.price.totalJuros;
    const stats=planejStatRow([
      planejStatTile('Total de juros — SAC', brl(c.sac.totalJuros)),
      planejStatTile('Total de juros — Price', brl(c.price.totalJuros)),
      planejStatTile('SAC economiza', brl(Math.abs(diff)), diff<0?'Price sai mais barato aqui':'em juros comparado ao Price'),
      planejStatTile('1ª parcela SAC / Price', brlText(c.sac.primeira)+' / '+brlText(c.price.primeira))
    ]);
    const labels=c.sac.rows.map(r=>r.m+'m');
    const parcelaChart=planejChartCard('Evolução da parcela', 'SAC começa maior e cai; Price é sempre igual.', renderLineChart({series:[{name:'SAC',color:'#c9a45c',values:c.sac.rows.map(r=>r.parcela)},{name:'Price',color:'#4d82ff',values:c.price.rows.map(r=>r.parcela)}], labels, height:200}));
    const saldoChart=planejChartCard('Saldo devedor', 'SAC quita a dívida mais rápido no início.', renderLineChart({series:[{name:'SAC',color:'#c9a45c',values:c.sac.rows.map(r=>r.saldo)},{name:'Price',color:'#4d82ff',values:c.price.rows.map(r=>r.saldo)}], labels, height:200}));
    const showFull=!!v._showTable;
    const tableRows=(showFull?c.sac.rows:c.sac.rows.slice(0,12)).map((r,i)=>{
      const p=c.price.rows[i];
      return `<tr><td>${r.m}</td><td class="cs-cell-value">${brl(r.amort)}</td><td class="cs-cell-value">${brl(r.juros)}</td><td class="cs-cell-value">${brl(r.parcela)}</td><td class="cs-cell-value">${brl(r.saldo)}</td><td class="cs-cell-value">${brl(p.amort)}</td><td class="cs-cell-value">${brl(p.juros)}</td><td class="cs-cell-value">${brl(p.parcela)}</td><td class="cs-cell-value">${brl(p.saldo)}</td></tr>`;
    }).join('');
    const table=`<div class="panel-box"><div class="toolbar"><div class="toolbar-left">Tabela de amortização completa</div><button class="btn-outline btn-sm" onclick="Planejamento.toggleFinTable()">${showFull?'Mostrar só as 12 primeiras':'Ver todas as '+c.sac.rows.length+' parcelas'}</button></div><div class="table-scroll" style="max-height:440px;"><table><thead><tr><th>Mês</th><th colspan="4" style="text-align:center;">SAC</th><th colspan="4" style="text-align:center;">Price</th></tr><tr><th></th><th style="text-align:right;">Amort.</th><th style="text-align:right;">Juros</th><th style="text-align:right;">Parcela</th><th style="text-align:right;">Saldo</th><th style="text-align:right;">Amort.</th><th style="text-align:right;">Juros</th><th style="text-align:right;">Parcela</th><th style="text-align:right;">Saldo</th></tr></thead><tbody>${tableRows}</tbody></table></div></div>`;
    return `${stats}<div class="grid2">${parcelaChart}${saldoChart}</div>${table}`;
  },
  refreshFin(){ const el=document.getElementById('pj_fin_results'); if(el) el.innerHTML=this.renderFinResults(this.computeFin()); },
  updateFin(field,value){ ensurePlanejView().fin[field]=field==='meses'?Math.max(1,Math.round(Number(value)||1)):planejParseNum(value); this.refreshFin(); },
  setFinTaxaModo(modo){ ensurePlanejView().fin.taxaModo=modo; this.renderTool(); },
  toggleFinTable(){ const v=ensurePlanejView().fin; v._showTable=!v._showTable; this.refreshFin(); },

  /* =======================================================================================
     FERRAMENTA 6 — CONSUMO x INVESTIMENTO
     ======================================================================================= */
  computeCI(){
    const v=ensurePlanejView().ci;
    const rate=PlanejRates.annualRateForSelection(v.indice);
    const monthlyValue=v.origem==='categoria'?(planejAverageCategoryVariable(v.categoria,3)*(v.corte/100)):v.valorManual;
    const months=Math.max(1,v.anos*12);
    const proj=PlanejMath.projectSeries({initial:0, monthly:monthlyValue, annualPct:rate, months});
    return {rate, monthlyValue, months, proj};
  },
  renderCI(){
    const v=ensurePlanejView().ci;
    const categorias=(S.data&&S.data.categorias&&S.data.categorias.variavel)||[];
    const catOpts=categorias.map(c=>`<option value="${esc(c)}" ${v.categoria===c?'selected':''}>${esc(c)}</option>`).join('');
    return `
    <div class="panel-box pj-intro"><p class="panel-title">🔄 Consumo x Investimento</p><p class="desc">Um gasto recorrente, transformado em aporte mensal: quanto você teria se investisse esse valor em vez de gastar.</p></div>
    <div class="panel-box">
      <div class="segmented-toggle pj-mode-toggle">
        <button class="seg-btn ${v.origem==='manual'?'active':''}" onclick="Planejamento.setCIOrigem('manual')">Valor manual</button>
        <button class="seg-btn ${v.origem==='categoria'?'active':''}" onclick="Planejamento.setCIOrigem('categoria')">Categoria real do Borion</button>
      </div>
      <div class="grid2 pj-grid" style="margin-top:16px;">
        <div>
          ${v.origem==='manual'
            ?`<div class="field"><label>Valor gasto por mês</label><input type="text" inputmode="decimal" class="money-input" id="pj_ci_valor_manual"></div>`
            :`<div class="field"><label>Categoria</label><select id="pj_ci_cat" onchange="Planejamento.updateCICategoria()"><option value="">Selecione...</option>${catOpts}</select></div><div class="field"><label>Corte (%)</label><input type="range" min="5" max="100" step="5" id="pj_ci_pct" value="${v.corte}" oninput="Planejamento.updateCICorte(this.value)"><small class="modal-sub">${v.corte}% do gasto médio (últimos 3 meses)</small></div>`}
          <div class="field"><label>Por quantos anos</label><input type="text" inputmode="numeric" id="pj_ci_anos" value="${v.anos}"></div>
        </div>
        <div>
          ${planejSingleIndexSelectHTML('pj_ci_idx', v.indice, "Planejamento.updateCIIndexKey()", "Planejamento.updateCIIndexValue()")}
        </div>
      </div>
    </div>
    <div id="pj_ci_results">${this.renderCIResults(this.computeCI())}</div>`;
  },
  renderCIResults(c){
    if(c.monthlyValue<=0) return `<div class="panel-box"><p class="empty-note">Informe um valor ou escolha uma categoria com gastos nos últimos meses.</p></div>`;
    const stats=planejStatRow([
      planejStatTile('Valor mensal considerado', brl(c.monthlyValue)),
      planejStatTile('Total que gastaria em '+Math.round(c.months/12)+' anos', brl(c.proj.totalAportado)),
      planejStatTile('Se investir em vez de gastar', brl(c.proj.finalSaldo)),
      planejStatTile('Diferença a seu favor', brl(c.proj.totalRendimento))
    ]);
    const labels=PlanejMath.resample(c.proj.points,36).map(p=>p.m===0?'Início':(p.m%12===0?(p.m/12)+'a':p.m+'m'));
    const series=[
      {name:'Investindo', color:'#22c55e', values:PlanejMath.resample(c.proj.points,36).map(p=>p.saldo)},
      {name:'Total gasto (se não investir)', color:'#96a3b1', values:PlanejMath.resample(c.proj.points,36).map(p=>p.aportado)}
    ];
    const chart=planejChartCard('Gastar x Investir', 'A diferença entre as duas linhas é só o rendimento composto.', renderLineChart({series, labels, height:220}));
    const callout=`<div class="info-box">Gastando ${brlText(c.monthlyValue)} por mês, esse dinheiro simplesmente some. Investindo o mesmo valor, em ${Math.round(c.months/12)} anos você teria <b>${brlText(c.proj.finalSaldo)}</b> — sendo <b>${brlText(c.proj.totalRendimento)}</b> só de rendimento, sem contar mais nada do seu bolso.</div>`;
    return `${stats}${callout}${chart}`;
  },
  refreshCI(){ const el=document.getElementById('pj_ci_results'); if(el) el.innerHTML=this.renderCIResults(this.computeCI()); },
  setCIOrigem(origem){ ensurePlanejView().ci.origem=origem; this.renderTool(); },
  updateCI(field,value){ ensurePlanejView().ci[field]=field==='anos'?Math.max(1,Math.round(Number(value)||1)):planejParseNum(value); this.refreshCI(); },
  updateCICategoria(){ ensurePlanejView().ci.categoria=document.getElementById('pj_ci_cat').value; this.refreshCI(); },
  updateCICorte(value){ const v=ensurePlanejView().ci; v.corte=Number(value)||0; const small=document.querySelector('#pj_ci_pct+small'); if(small) small.textContent=v.corte+'% do gasto médio (últimos 3 meses)'; this.refreshCI(); },
  updateCIIndexKey(){
    const v=ensurePlanejView().ci;
    const key=document.getElementById('pj_ci_idx_key').value;
    v.indice={key, pct:v.indice.pct||100, spread:v.indice.spread!=null?v.indice.spread:6, customRate:v.indice.customRate||12};
    this.renderTool();
  },
  updateCIIndexValue(){
    const v=ensurePlanejView().ci;
    const pctEl=document.getElementById('pj_ci_idx_pct'); if(pctEl) v.indice.pct=planejParseNum(pctEl.value);
    const spreadEl=document.getElementById('pj_ci_idx_spread'); if(spreadEl) v.indice.spread=planejParseNum(spreadEl.value);
    const customEl=document.getElementById('pj_ci_idx_custom'); if(customEl) v.indice.customRate=planejParseNum(customEl.value);
    this.refreshCI();
  }
};
window.Planejamento=Planejamento;
