/* Borion Finance 7.0 — Notas completas.
   Módulo separado de Anotações flutuantes: múltiplas abas, editor formatado,
   emojis e salvamento dentro do perfil/Google Drive. */
(function(global){
  'use strict';

  const FONT_CHOICES = [
    {value:'',label:'Fonte padrão'},
    {value:'Arial',label:'Arial'},
    {value:'Arial Black',label:'Arial Black'},
    {value:'Aptos',label:'Aptos'},
    {value:'Baskerville',label:'Baskerville'},
    {value:'Book Antiqua',label:'Book Antiqua'},
    {value:'Calibri',label:'Calibri'},
    {value:'Cambria',label:'Cambria'},
    {value:'Candara',label:'Candara'},
    {value:'Century Gothic',label:'Century Gothic'},
    {value:'Comic Sans MS',label:'Comic Sans MS'},
    {value:'Consolas',label:'Consolas'},
    {value:'Courier New',label:'Courier New'},
    {value:'Franklin Gothic Medium',label:'Franklin Gothic'},
    {value:'Futura',label:'Futura'},
    {value:'Garamond',label:'Garamond'},
    {value:'Georgia',label:'Georgia'},
    {value:'Gill Sans',label:'Gill Sans'},
    {value:'Helvetica',label:'Helvetica'},
    {value:'Impact',label:'Impact'},
    {value:'Lucida Console',label:'Lucida Console'},
    {value:'Lucida Sans Unicode',label:'Lucida Sans'},
    {value:'Monaco',label:'Monaco'},
    {value:'Optima',label:'Optima'},
    {value:'Palatino Linotype',label:'Palatino'},
    {value:'Rockwell',label:'Rockwell'},
    {value:'Segoe UI',label:'Segoe UI'},
    {value:'Tahoma',label:'Tahoma'},
    {value:'Times New Roman',label:'Times New Roman'},
    {value:'Trebuchet MS',label:'Trebuchet MS'},
    {value:'Verdana',label:'Verdana'}
  ];
  const FONT_SIZES = [
    {value:'2',label:'Pequena'},
    {value:'3',label:'Normal'},
    {value:'4',label:'Média'},
    {value:'5',label:'Grande'},
    {value:'6',label:'Título'}
  ];
  const EMOJI_CATEGORIES = [
    {key:'smileys',icon:'😀',label:'Rostos',items:['😀','😃','😄','😁','😆','😅','😂','🤣','🥲','😊','😇','🙂','🙃','😉','😌','😍','🥰','😘','😗','😙','😚','😋','😛','😝','😜','🤪','🤨','🧐','🤓','😎','🥸','🤩','🥳','😏','😒','😞','😔','😟','😕','🙁','☹️','😣','😖','😫','😩','🥺','😢','😭','😤','😠','😡','🤬','🤯','😳','🥵','🥶','😱','😨','😰','😥','😓','🤗','🤔','🫣','🤭','🫢','🫡','🤫','🫠','🤥','😶','🫥','😐','🫤','😑','🫨','😬','🙄','😯','😦','😧','😮','😲','🥱','😴','🤤','😪','😵','😵‍💫','🤐','🥴','🤢','🤮','🤧','😷','🤒','🤕','🤑','🤠','😈','👿','👹','👺','🤡','💩','👻','💀','☠️','👽','👾','🤖','🎃']},
    {key:'gestures',icon:'👍',label:'Gestos',items:['👋','🤚','🖐️','✋','🖖','🫱','🫲','🫳','🫴','👌','🤌','🤏','✌️','🤞','🫰','🤟','🤘','🤙','👈','👉','👆','👇','☝️','🫵','👍','👎','✊','👊','🤛','🤜','👏','🙌','🫶','👐','🤲','🤝','🙏','✍️','💅','🤳','💪','🦾','🦵','🦿','🦶','👂','👃','🧠','🫀','🫁','🦷','🦴','👀','👁️','👅','👄','🫦','💋','🩸']},
    {key:'people',icon:'🧑',label:'Pessoas',items:['👶','🧒','👦','👧','🧑','👱','👨','🧔','👩','🧓','👴','👵','🙍','🙎','🙅','🙆','💁','🙋','🧏','🙇','🤦','🤷','👮','👷','💂','🕵️','👩‍⚕️','👨‍⚕️','👩‍🌾','👨‍🌾','👩‍🍳','👨‍🍳','👩‍🎓','👨‍🎓','👩‍🎤','👨‍🎤','👩‍🏫','👨‍🏫','👩‍🏭','👨‍🏭','👩‍💻','👨‍💻','👩‍💼','👨‍💼','👩‍🔧','👨‍🔧','👩‍🔬','👨‍🔬','👩‍🎨','👨‍🎨','👩‍🚒','👨‍🚒','👩‍✈️','👨‍✈️','👩‍🚀','👨‍🚀','👩‍⚖️','👨‍⚖️','👰','🤵','👸','🤴','🥷','🦸','🦹','🧙','🧚','🧛','🧜','🧝','🧞','🧟','💆','💇','🚶','🧍','🧎','🏃','💃','🕺','👯','🧖','🧗','🤺','🏇','⛷️','🏂','🏌️','🏄','🚣','🏊','⛹️','🏋️','🚴','🚵','🤸','🤼','🤽','🤾','🤹','🧘','🛀','🛌','👭','👫','👬','💏','💑','👪']},
    {key:'animals',icon:'🐶',label:'Animais',items:['🐶','🐱','🐭','🐹','🐰','🦊','🐻','🐼','🐻‍❄️','🐨','🐯','🦁','🐮','🐷','🐽','🐸','🐵','🙈','🙉','🙊','🐒','🐔','🐧','🐦','🐤','🐣','🐥','🦆','🦅','🦉','🦇','🐺','🐗','🐴','🦄','🐝','🪱','🐛','🦋','🐌','🐞','🐜','🪰','🪲','🪳','🦟','🦗','🕷️','🕸️','🦂','🐢','🐍','🦎','🦖','🦕','🐙','🦑','🦐','🦞','🦀','🐡','🐠','🐟','🐬','🐳','🐋','🦈','🦭','🐊','🐅','🐆','🦓','🦍','🦧','🦣','🐘','🦛','🦏','🐪','🐫','🦒','🦘','🦬','🐃','🐂','🐄','🐎','🐖','🐏','🐑','🦙','🐐','🦌','🐕','🐩','🦮','🐕‍🦺','🐈','🐈‍⬛','🪶','🐓','🦃','🦤','🦚','🦜','🦢','🦩','🕊️','🐇','🦝','🦨','🦡','🦫','🦦','🦥','🐁','🐀','🐿️','🦔']},
    {key:'food',icon:'🍕',label:'Comidas',items:['🍏','🍎','🍐','🍊','🍋','🍌','🍉','🍇','🍓','🫐','🍈','🍒','🍑','🥭','🍍','🥥','🥝','🍅','🍆','🥑','🥦','🥬','🥒','🌶️','🫑','🌽','🥕','🫒','🧄','🧅','🥔','🍠','🥐','🥯','🍞','🥖','🥨','🧀','🥚','🍳','🧈','🥞','🧇','🥓','🥩','🍗','🍖','🦴','🌭','🍔','🍟','🍕','🫓','🥪','🥙','🧆','🌮','🌯','🫔','🥗','🥘','🫕','🥫','🍝','🍜','🍲','🍛','🍣','🍱','🥟','🦪','🍤','🍙','🍚','🍘','🍥','🥠','🥮','🍢','🍡','🍧','🍨','🍦','🥧','🧁','🍰','🎂','🍮','🍭','🍬','🍫','🍿','🍩','🍪','🌰','🥜','🍯','🥛','🍼','☕','🫖','🍵','🧃','🥤','🧋','🍶','🍺','🍻','🥂','🍷','🥃','🍸','🍹','🧉','🍾','🧊','🥄','🍴','🍽️']},
    {key:'activities',icon:'⚽',label:'Atividades',items:['⚽','🏀','🏈','⚾','🥎','🎾','🏐','🏉','🥏','🎱','🪀','🏓','🏸','🏒','🏑','🥍','🏏','🪃','🥅','⛳','🪁','🏹','🎣','🤿','🥊','🥋','🎽','🛹','🛼','🛷','⛸️','🥌','🎿','⛷️','🏂','🪂','🏋️','🤼','🤸','⛹️','🤾','🏌️','🏇','🧘','🏄','🏊','🤽','🚣','🧗','🚵','🚴','🏆','🥇','🥈','🥉','🏅','🎖️','🏵️','🎗️','🎫','🎟️','🎪','🤹','🎭','🩰','🎨','🎬','🎤','🎧','🎼','🎹','🥁','🪘','🎷','🎺','🪗','🎸','🪕','🎻','🎲','♟️','🎯','🎳','🎮','🎰','🧩']},
    {key:'travel',icon:'🚗',label:'Viagens',items:['🚗','🚕','🚙','🚌','🚎','🏎️','🚓','🚑','🚒','🚐','🛻','🚚','🚛','🚜','🏍️','🛵','🚲','🛴','🛹','🛼','🚨','🚔','🚍','🚘','🚖','🛞','🚡','🚠','🚟','🚃','🚋','🚞','🚝','🚄','🚅','🚈','🚂','🚆','🚇','🚊','🚉','✈️','🛫','🛬','🛩️','💺','🛰️','🚀','🛸','🚁','🛶','⛵','🚤','🛥️','🛳️','⛴️','🚢','⚓','🛟','⛽','🚧','🚦','🚥','🗺️','🗿','🗽','🗼','🏰','🏯','🏟️','🎡','🎢','🎠','⛲','⛱️','🏖️','🏝️','🏜️','🌋','⛰️','🏔️','🗻','🏕️','⛺','🛖','🏠','🏡','🏘️','🏚️','🏗️','🏭','🏢','🏬','🏣','🏤','🏥','🏦','🏨','🏪','🏫','🏩','💒','🏛️','⛪','🕌','🕍','🛕','🕋','⛩️','🛤️','🛣️','🌅','🌄','🌠','🎇','🎆','🌇','🌆','🏙️','🌃','🌌','🌉']},
    {key:'objects',icon:'💡',label:'Objetos',items:['⌚','📱','📲','💻','⌨️','🖥️','🖨️','🖱️','🖲️','🕹️','🗜️','💽','💾','💿','📀','📼','📷','📸','📹','🎥','📽️','🎞️','📞','☎️','📟','📠','📺','📻','🎙️','🎚️','🎛️','🧭','⏱️','⏲️','⏰','🕰️','⌛','⏳','📡','🔋','🪫','🔌','💡','🔦','🕯️','🪔','🧯','🛢️','💸','💵','💴','💶','💷','🪙','💰','💳','💎','⚖️','🪜','🧰','🪛','🔧','🔨','⚒️','🛠️','⛏️','🪓','🪚','🔩','⚙️','🪤','🧱','⛓️','🧲','🔫','💣','🧨','🪓','🔪','🗡️','⚔️','🛡️','🚬','⚰️','🪦','⚱️','🏺','🔮','📿','🧿','💈','⚗️','🔭','🔬','🕳️','🩹','🩺','💊','💉','🩸','🧬','🦠','🧫','🧪','🌡️','🧹','🪠','🧺','🧻','🚽','🚿','🛁','🪥','🪒','🧴','🧷','🧹','🧼','🫧','🧽','🧯','🛒','🎁','🎈','🎀','🪄','🪅','🎊','🎉','🪆','🖼️','🪞','🪟','🛏️','🛋️','🪑','🚪','🧳','🌂','☂️','🧵','🪡','🧶','👓','🕶️','🥽','🥼','🦺','👔','👕','👖','🧣','🧤','🧥','🧦','👗','👘','🥻','🩱','🩲','🩳','👙','👚','👛','👜','👝','🛍️','🎒','👞','👟','🥾','🥿','👠','👡','🩰','👢','👑','👒','🎩','🎓','🧢','🪖','⛑️','📌','📍','📎','🖇️','📏','📐','✂️','🗃️','🗄️','🗑️','🔒','🔓','🔐','🔑','🗝️','🔔','🔕','📣','📢','📯','📝','✏️','✒️','🖋️','🖊️','🖌️','🖍️','📚','📖','🔖','🧾','📦','📫','📬','📭','📮','📅','📆','🗓️','📈','📉','📊','📋','📁','📂','🗂️']},
    {key:'symbols',icon:'❤️',label:'Símbolos',items:['❤️','🧡','💛','💚','💙','💜','🖤','🤍','🤎','💔','❤️‍🔥','❤️‍🩹','❣️','💕','💞','💓','💗','💖','💘','💝','💟','☮️','✝️','☪️','🕉️','☸️','✡️','🔯','🕎','☯️','☦️','🛐','⛎','♈','♉','♊','♋','♌','♍','♎','♏','♐','♑','♒','♓','🆔','⚛️','☢️','☣️','📴','📳','🈶','🈚','🈸','🈺','🈷️','✴️','🆚','💮','🉐','㊙️','㊗️','🈴','🈵','🈹','🈲','🅰️','🅱️','🆎','🆑','🅾️','🆘','❌','⭕','🛑','⛔','📛','🚫','💯','💢','♨️','🚷','🚯','🚳','🚱','🔞','📵','🚭','❗','❕','❓','❔','‼️','⁉️','🔅','🔆','〽️','⚠️','🚸','🔱','⚜️','🔰','♻️','✅','🈯','💹','❇️','✳️','❎','🌐','💠','Ⓜ️','🌀','💤','🏧','🚾','♿','🅿️','🛗','🈳','🈂️','🛂','🛃','🛄','🛅','🚹','🚺','🚼','⚧️','🚻','🚮','🎦','📶','🈁','🔣','ℹ️','🔤','🔡','🔠','🆖','🆗','🆙','🆒','🆕','🆓','0️⃣','1️⃣','2️⃣','3️⃣','4️⃣','5️⃣','6️⃣','7️⃣','8️⃣','9️⃣','🔟','#️⃣','*️⃣','⏏️','▶️','⏸️','⏯️','⏹️','⏺️','⏭️','⏮️','⏩','⏪','🔀','🔁','🔂','◀️','🔼','🔽','⏫','⏬','➡️','⬅️','⬆️','⬇️','↗️','↘️','↙️','↖️','↕️','↔️','↪️','↩️','⤴️','⤵️','🔃','🔄','🎵','🎶','➕','➖','➗','✖️','🟰','♾️','💲','💱','™️','©️','®️','👁️‍🗨️','🔚','🔙','🔛','🔝','🔜','〰️','➰','➿','✔️','☑️','🔘','🔴','🟠','🟡','🟢','🔵','🟣','⚫','⚪','🟤','🔺','🔻','🔸','🔹','🔶','🔷','🔳','🔲','▪️','▫️','◾','◽','◼️','◻️','🟥','🟧','🟨','🟩','🟦','🟪','⬛','⬜','🟫','🔈','🔇','🔉','🔊','🔔','🔕','📣','📢','💬','💭','🗯️','♠️','♣️','♥️','♦️','🃏','🎴','🀄']},
    {key:'flags',icon:'🇧🇷',label:'Bandeiras',items:['🏁','🚩','🎌','🏴','🏳️','🏳️‍🌈','🏳️‍⚧️','🏴‍☠️','🇧🇷','🇦🇷','🇺🇾','🇵🇾','🇨🇱','🇵🇪','🇨🇴','🇻🇪','🇧🇴','🇪🇨','🇲🇽','🇺🇸','🇨🇦','🇵🇹','🇪🇸','🇫🇷','🇮🇹','🇩🇪','🇬🇧','🇮🇪','🇳🇱','🇧🇪','🇨🇭','🇦🇹','🇸🇪','🇳🇴','🇩🇰','🇫🇮','🇮🇸','🇵🇱','🇨🇿','🇬🇷','🇹🇷','🇺🇦','🇷🇺','🇯🇵','🇨🇳','🇰🇷','🇮🇳','🇹🇭','🇻🇳','🇸🇬','🇮🇩','🇦🇺','🇳🇿','🇿🇦','🇪🇬','🇲🇦','🇦🇪','🇸🇦','🇮🇱']}
  ];
  const EMOJIS = EMOJI_CATEGORIES.flatMap(cat=>cat.items);
  const IS_WINDOWS = /Windows/i.test((global.navigator&&global.navigator.userAgent)||'');
  const WINDOWS_EMOJI_BLOCKLIST = new Set(['🥲','🥸','🫣','🫢','🫡','🫠','🫥','🫤','🫨','🫖','🫧','🟰','❤️‍🔥','❤️‍🩹','🏳️‍⚧️']);
  function emojiSupportedForUI(value){
    if(!IS_WINDOWS)return true;
    if(WINDOWS_EMOJI_BLOCKLIST.has(value))return false;
    const cps=Array.from(String(value||'')).map(ch=>ch.codePointAt(0));
    // Windows 10's Segoe UI Emoji does not contain the later Symbols & Pictographs
    // additions. Hiding those entries is better than showing empty square glyphs.
    if(cps.some(cp=>cp>=0x1FA70&&cp<=0x1FAFF))return false;
    return true;
  }
  const ALLOWED_TAGS = new Set(['DIV','P','BR','B','STRONG','I','EM','U','S','STRIKE','UL','OL','LI','BLOCKQUOTE','SPAN','FONT','H1','H2','H3']);
  const ALLOWED_FONTS = new Set(FONT_CHOICES.map(x=>x.value).filter(Boolean));
  const NOTES_FAST_DRAFT_PREFIX = 'borion_notes_fast_draft_v700_';
  const NOTES_FULL_SAVE_INTERVAL_MS = 160;

  function now(){ return Date.now(); }
  function notesEnabled(){ return !!(typeof S!=='undefined'&&S.data&&S.data.modules&&S.data.modules.notes!==false); }
  function blankNote(title='Nova nota'){
    return {id:typeof uid==='function'?uid():'note_'+Date.now()+'_'+Math.random().toString(36).slice(2),title,content:'',createdAt:now(),updatedAt:now(),pinned:false,order:0,pinOrder:null};
  }
  function cleanTitle(value){
    const text=String(value||'').replace(/\s+/g,' ').trim().slice(0,120);
    return text||'Sem título';
  }
  function safeColor(value){ return /^#[0-9a-f]{6}$/i.test(String(value||''))?String(value):''; }
  function sanitizeStyle(styleText){
    const safe=[];
    String(styleText||'').split(';').forEach(part=>{
      const idx=part.indexOf(':'); if(idx<0)return;
      const prop=part.slice(0,idx).trim().toLowerCase();
      const value=part.slice(idx+1).trim();
      if(!value || /url\s*\(|expression\s*\(|javascript:/i.test(value))return;
      if((prop==='color'||prop==='background-color') && (/^#[0-9a-f]{3,8}$/i.test(value)||/^rgba?\([\d\s.,%]+\)$/i.test(value))) safe.push(prop+':'+value);
      else if(prop==='font-family'){
        const normalized=value.replace(/["']/g,'').split(',')[0].trim();
        if(ALLOWED_FONTS.has(normalized))safe.push('font-family:'+normalized);
      }else if(prop==='font-size' && /^(?:[8-9]|[1-3]\d|40)px$/.test(value)) safe.push('font-size:'+value);
      else if(prop==='text-align' && /^(left|center|right|justify)$/.test(value)) safe.push('text-align:'+value);
      else if(prop==='font-weight' && /^(bold|[5-9]00)$/.test(value)) safe.push('font-weight:'+value);
      else if(prop==='font-style' && value==='italic') safe.push('font-style:italic');
      else if(prop==='text-decoration' && /^(underline|line-through)$/.test(value)) safe.push('text-decoration:'+value);
    });
    return safe.join(';');
  }
  function sanitizeHTML(html){
    const template=document.createElement('template');
    template.innerHTML=String(html||'');
    Array.from(template.content.querySelectorAll('*')).forEach(node=>{
      if(!ALLOWED_TAGS.has(node.tagName)){
        node.replaceWith(...Array.from(node.childNodes));
        return;
      }
      Array.from(node.attributes).forEach(attr=>{
        const name=attr.name.toLowerCase();
        let keep=false;
        if(name==='style'){
          const cleaned=sanitizeStyle(attr.value);
          if(cleaned){node.setAttribute('style',cleaned);keep=true;}
        }else if(node.tagName==='FONT'&&name==='color'){
          const c=safeColor(attr.value);if(c){node.setAttribute('color',c);keep=true;}
        }else if(node.tagName==='FONT'&&name==='face'){
          const f=String(attr.value||'').replace(/["']/g,'').split(',')[0].trim();if(ALLOWED_FONTS.has(f)){node.setAttribute('face',f);keep=true;}
        }else if(node.tagName==='FONT'&&name==='size'){
          if(/^[1-7]$/.test(String(attr.value||''))){node.setAttribute('size',attr.value);keep=true;}
        }
        if(!keep)node.removeAttribute(attr.name);
      });
    });
    return template.innerHTML;
  }
  function plainText(html){
    const div=document.createElement('div');div.innerHTML=sanitizeHTML(html);return (div.textContent||'').replace(/\s+/g,' ').trim();
  }
  const notesDateFormatter=new Intl.DateTimeFormat('pt-BR',{day:'2-digit',month:'2-digit',year:'numeric',hour:'2-digit',minute:'2-digit'});
  function formatDate(ts){
    if(!ts)return 'Agora';
    try{return notesDateFormatter.format(new Date(ts));}catch(_){return 'Agora';}
  }

  const Notes={
    _saveTimer:null,
    _savedRange:null,
    _createdScheduled:false,
    _lastFullSaveAt:0,
    _lastFullSaveProfileId:null,
    _dirty:false,
    _draftAppliedProfileId:null,
    _fontPreviewSnapshot:null,
    _fontPreviewSelection:null,
    _fontPreviewCommitted:false,
    profileId(){
      try{return S&&S.currentProfile&&S.currentProfile.id!=null?String(S.currentProfile.id):'';}catch(_){return '';}
    },
    draftKey(profileId=this.profileId()){return NOTES_FAST_DRAFT_PREFIX+encodeURIComponent(String(profileId||''));},
    writeFastDraft(note,reason='notes_input'){
      this.clearFastDraft();
      return false;
    },
    readFastDraft(profileId=this.profileId()){
      this.clearFastDraft(profileId);
      return null;
    },
    clearFastDraft(profileId=this.profileId()){
      if(!profileId)return;
      try{localStorage.removeItem(this.draftKey(profileId));}catch(_){ }
    },
    applyFastDraft(store){
      return false;
    },
    ensureStore(){
      if(!S.data.notes||typeof S.data.notes!=='object'||Array.isArray(S.data.notes))S.data.notes={items:[],activeId:null};
      if(!Array.isArray(S.data.notes.items))S.data.notes.items=[];
      let changed=false;
      S.data.notes.items=S.data.notes.items.filter(Boolean).map((note,index)=>{
        const normalized={
          id:String(note.id||(typeof uid==='function'?uid():'note_'+now()+'_'+index)),
          title:cleanTitle(note.title||'Nota'),
          content:sanitizeHTML(note.content||''),
          createdAt:Number(note.createdAt)||now(),
          updatedAt:Number(note.updatedAt)||Number(note.createdAt)||now(),
          pinned:note.pinned===true,
          order:Number.isFinite(Number(note.order))?Number(note.order):null,
          pinOrder:note.pinOrder!=null&&Number.isFinite(Number(note.pinOrder))?Number(note.pinOrder):null
        };
        if(!note.id||note.title!==normalized.title||note.content!==normalized.content||note.pinned!==normalized.pinned||note.order!==normalized.order||note.pinOrder!==normalized.pinOrder)changed=true;
        return normalized;
      });
      if(S.data.notes.items.some(note=>note.order==null)){
        S.data.notes.items.slice().sort((a,b)=>(Number(b.updatedAt)||0)-(Number(a.updatedAt)||0)).forEach((note,index)=>{note.order=index;});
        changed=true;
      }
      const pinned=S.data.notes.items.filter(note=>note.pinned).sort((a,b)=>(a.pinOrder??a.order??0)-(b.pinOrder??b.order??0));
      pinned.forEach((note,index)=>{if(note.pinOrder!==index){note.pinOrder=index;changed=true;}});
      if(!S.data.notes.items.length){
        S.data.notes.items.push(blankNote('Primeira nota'));
        changed=true;
      }
      if(this.applyFastDraft(S.data.notes))changed=true;
      if(!S.data.notes.items.some(n=>String(n.id)===String(S.data.notes.activeId))){S.data.notes.activeId=S.data.notes.items[0].id;changed=true;}
      if(changed&&!this._createdScheduled){
        this._createdScheduled=true;
        setTimeout(()=>{
          this._createdScheduled=false;
          try{
            const accepted=saveCurrentData({skipPatrimonioSnapshot:true});
            if(accepted!==false){this._lastFullSaveAt=now();this._lastFullSaveProfileId=this.profileId();this._dirty=false;this.clearFastDraft();}
          }catch(_){ }
        },0);
      }
      return S.data.notes;
    },
    active(){
      const store=this.ensureStore();
      return store.items.find(n=>String(n.id)===String(store.activeId))||store.items[0];
    },
    orderedItems(){
      const store=this.ensureStore();
      return store.items.slice().sort((a,b)=>{
        if(!!a.pinned!==!!b.pinned)return a.pinned?-1:1;
        if(a.pinned&&b.pinned)return (Number(a.pinOrder)||0)-(Number(b.pinOrder)||0) || (Number(a.order)||0)-(Number(b.order)||0);
        return (Number(a.order)||0)-(Number(b.order)||0);
      });
    },
    render(){
      if(!notesEnabled())return `<div class="panel-box"><h3 class="panel-title">Notas</h3><p class="empty-note">O módulo de Notas está desativado. Ative em Configurações para usar esta área.</p><button class="btn btn-primary btn-sm" onclick="Nav.go('settings')">Abrir Configurações</button></div>`;
      const store=this.ensureStore();
      const active=this.active();
      const tabs=this.orderedItems().map(note=>{
        const preview=plainText(note.content).slice(0,62)||'Nota vazia';
        return `<div class="notes-tab ${String(note.id)===String(active.id)?'active':''} ${note.pinned?'is-pinned':''}" data-note-id="${esc(note.id)}" ondragover="BorionNotes.dragOver(event)" ondragleave="event.currentTarget.classList.remove('is-drag-over')" ondrop="BorionNotes.drop(event,'${esc(note.id)}')">
          <button type="button" class="notes-tab-main" onclick="BorionNotes.select('${esc(note.id)}')">
            <span class="notes-tab-title">${esc(note.title)}</span>
            <span class="notes-tab-preview">${esc(preview)}</span>
          </button>
          <div class="notes-tab-controls">
            <button type="button" class="notes-pin-btn ${note.pinned?'active':''}" onclick="event.stopPropagation();BorionNotes.togglePin('${esc(note.id)}')" title="${note.pinned?'Desafixar nota':'Fixar nota'}" aria-label="${note.pinned?'Desafixar nota':'Fixar nota'}">📌</button>
            <span class="notes-drag-handle" draggable="true" ondragstart="BorionNotes.dragStart(event,'${esc(note.id)}')" ondragend="BorionNotes.dragEnd(event)" title="Arrastar para ordenar" aria-label="Arrastar para ordenar">⠿</span>
          </div>
        </div>`;
      }).join('');
      const fontButtons=FONT_CHOICES.filter(x=>x.value).map(x=>`<button type="button" class="notes-font-option" data-font-value="${esc(x.value)}" style="font-family:'${esc(x.value)}',sans-serif" onmousedown="event.preventDefault()" onmouseenter="BorionNotes.previewFont('${x.value}')" onclick="BorionNotes.commitFont('${x.value}')">${esc(x.label)}</button>`).join('');
      const sizeOptions=`<option value="__mixed" disabled>Misto</option>`+FONT_SIZES.map(x=>`<option value="${esc(x.value)}" ${x.value==='3'?'selected':''}>${esc(x.label)}</option>`).join('');
      const emojiCatalog=EMOJI_CATEGORIES.map(cat=>({cat,items:cat.items.filter(emojiSupportedForUI)})).filter(group=>group.items.length);
      const emojiCategories=emojiCatalog.map((group,index)=>`<button type="button" class="notes-emoji-category ${index===0?'active':''}" title="${esc(group.cat.label)}" aria-label="${esc(group.cat.label)}" onmousedown="event.preventDefault()" onclick="BorionNotes.emojiCategory('${esc(group.cat.key)}',this)">${group.cat.icon}</button>`).join('');
      const emojiPanels=emojiCatalog.map((group,index)=>`<div class="notes-emoji-grid ${index===0?'active':''}" data-emoji-category="${esc(group.cat.key)}">${group.items.map(e=>`<button type="button" onmousedown="event.preventDefault()" onclick="BorionNotes.insertEmoji('${e}')" aria-label="Inserir ${e}">${e}</button>`).join('')}</div>`).join('');
      const emojiButtons=`<div class="notes-emoji-categories">${emojiCategories}</div><div class="notes-emoji-panels">${emojiPanels}</div>`;
      return `<div class="notes-shell">
        <aside class="notes-sidebar">
          <div class="notes-sidebar-head"><div><strong>Minhas notas</strong><span>${store.items.length} aba${store.items.length===1?'':'s'}</span></div><button type="button" class="notes-add-btn" onclick="BorionNotes.create()" title="Criar nova nota">+</button></div>
          <div class="notes-tabs">${tabs}</div>
        </aside>
        <section class="notes-editor-card" data-borion-form-id="notes_editor">
          <div class="notes-document-head">
            <input class="notes-title-input" maxlength="120" value="${esc(active.title)}" oninput="BorionNotes.renameInput(this.value)" onblur="BorionNotes.flush()" aria-label="Título da nota"/>
            <div class="notes-document-actions"><span id="borion_notes_save_state">Salvo em ${esc(formatDate(active.updatedAt))}</span><button type="button" class="btn-outline btn-sm" onclick="BorionNotes.duplicate()">Duplicar</button><button type="button" class="btn-outline btn-sm danger-text" onclick="BorionNotes.remove()">Excluir</button></div>
          </div>
          <div class="notes-toolbar" role="toolbar" aria-label="Formatação da nota">
            <div class="notes-tool-group">
              <button type="button" onmousedown="event.preventDefault()" onclick="BorionNotes.command('undo')" title="Desfazer">↶</button>
              <button type="button" onmousedown="event.preventDefault()" onclick="BorionNotes.command('redo')" title="Refazer">↷</button>
            </div>
            <div class="notes-tool-group">
              <button type="button" id="borion_notes_cmd_bold" class="notes-tool-bold" data-notes-command="bold" onmousedown="event.preventDefault()" onclick="BorionNotes.command('bold')" title="Negrito"><b>B</b></button>
              <button type="button" id="borion_notes_cmd_italic" data-notes-command="italic" onmousedown="event.preventDefault()" onclick="BorionNotes.command('italic')" title="Itálico"><i>I</i></button>
              <button type="button" id="borion_notes_cmd_underline" data-notes-command="underline" onmousedown="event.preventDefault()" onclick="BorionNotes.command('underline')" title="Sublinhado"><u>U</u></button>
              <button type="button" id="borion_notes_cmd_strikeThrough" data-notes-command="strikeThrough" onmousedown="event.preventDefault()" onclick="BorionNotes.command('strikeThrough')" title="Tachado"><s>S</s></button>
            </div>
            <div class="notes-tool-group notes-tool-selects">
              <div class="notes-font-picker">
                <button type="button" id="borion_notes_font_button" class="notes-font-button" aria-haspopup="listbox" aria-expanded="false" onmousedown="event.preventDefault()" onclick="BorionNotes.toggleFontMenu(event)"><span id="borion_notes_font_label">Fonte padrão</span><span class="notes-font-chevron">⌄</span></button>
                <div id="borion_notes_font_menu" class="notes-font-menu" role="listbox" onmouseleave="BorionNotes.leaveFontMenu()">${fontButtons}</div>
              </div>
              <select id="borion_notes_size" aria-label="Tamanho" onchange="if(this.value!=='__mixed')BorionNotes.command('fontSize',this.value)">${sizeOptions}</select>
            </div>
            <div class="notes-tool-group notes-color-tools">
              <label title="Cor da letra"><span id="borion_notes_forecolor_indicator">A</span><input id="borion_notes_forecolor" type="color" value="#e7ebef" oninput="BorionNotes.color('foreColor',this.value)"/></label>
              <label title="Marca-texto"><span id="borion_notes_hilite_indicator" class="notes-highlight-icon">A</span><input id="borion_notes_hilite" type="color" value="#d9b46b" oninput="BorionNotes.color('hiliteColor',this.value)"/></label>
            </div>
            <div class="notes-tool-group">
              <button type="button" data-notes-command="justifyLeft" onmousedown="event.preventDefault()" onclick="BorionNotes.command('justifyLeft')" title="Alinhar à esquerda">≡</button>
              <button type="button" data-notes-command="justifyCenter" onmousedown="event.preventDefault()" onclick="BorionNotes.command('justifyCenter')" title="Centralizar">≣</button>
              <button type="button" data-notes-command="justifyRight" onmousedown="event.preventDefault()" onclick="BorionNotes.command('justifyRight')" title="Alinhar à direita">≡</button>
              <button type="button" onmousedown="event.preventDefault()" onclick="BorionNotes.command('insertUnorderedList')" title="Lista com marcadores">•☰</button>
              <button type="button" onmousedown="event.preventDefault()" onclick="BorionNotes.command('insertOrderedList')" title="Lista numerada">1☰</button>
            </div>
            <div class="notes-tool-group notes-emoji-wrap">
              <button type="button" onmousedown="event.preventDefault()" onclick="BorionNotes.toggleEmoji(event)" title="Inserir emoji">😊</button>
              <div class="notes-emoji-menu" id="borion_notes_emoji_menu">${emojiButtons}</div>
            </div>
            <div class="notes-tool-group">
              <button type="button" onmousedown="event.preventDefault()" onclick="BorionNotes.command('removeFormat')" title="Limpar formatação">Tx</button>
            </div>
          </div>
          <div id="borion_notes_editor" class="notes-editor" contenteditable="true" role="textbox" aria-multiline="true" data-placeholder="Escreva sua nota..." oninput="BorionNotes.editorInput(this)" onkeyup="BorionNotes.captureSelection()" onmouseup="BorionNotes.captureSelection()" onfocus="BorionNotes.captureSelection()" onpaste="BorionNotes.paste(event)" onblur="BorionNotes.flush()">${sanitizeHTML(active.content)}</div>
          <div class="notes-footer"><span>Salvamento automático no perfil atual</span><span>${esc(formatDate(active.updatedAt))}</span></div>
        </section>
      </div>`;
    },
    editor(){return document.getElementById('borion_notes_editor');},
    isEditorFocused(){
      const active=document.activeElement;
      if(!active)return false;
      return active.id==='borion_notes_editor'||!!(active.classList&&active.classList.contains('notes-title-input'));
    },
    // v7.0 NOTAS ESTÁVEL — enquanto a pessoa está digitando, o card fica marcado
    // como "sujo" pro BorionEditGuard (mesma proteção que já existia para modais
    // de lançamento e para a aba Configurações > Integrações). Isso impede que uma
    // atualização remota (outro dispositivo, ou o poll de sincronização ao vivo)
    // repinte a tela por cima da nota e apague o que ainda não foi confirmado.
    // Só libera a trava quando o foco sai do título/editor, deixando a atualização
    // pendente ser aplicada com segurança logo em seguida.
    releaseGuardIfIdle(){
      try{if(!this.isEditorFocused()&&window.BorionEditGuard)BorionEditGuard.markClean('notes_editor');}catch(_){ }
    },
    current(){return this.active();},
    markSaving(){const el=document.getElementById('borion_notes_save_state');if(el){el.textContent='Salvando…';el.classList.add('is-saving');}},
    markSaved(){const note=this.current();const el=document.getElementById('borion_notes_save_state');if(el){el.textContent='Salvo em '+formatDate(note.updatedAt);el.classList.remove('is-saving');}},
    scheduleSave(reason='notes_input'){
      const note=this.current();
      if(!note)return;
      this._dirty=true;
      this.markSaving();
      this.writeFastDraft(note,reason);
      clearTimeout(this._saveTimer);
      const profileId=this.profileId();
      if(this._lastFullSaveProfileId!==profileId)this._lastFullSaveAt=0;
      const elapsed=now()-Number(this._lastFullSaveAt||0);
      if(elapsed>=NOTES_FULL_SAVE_INTERVAL_MS){
        this.flush({reason,keepFocus:true});
        return;
      }
      this._saveTimer=setTimeout(()=>this.flush({reason:'notes_trailing',keepFocus:true}),Math.max(0,NOTES_FULL_SAVE_INTERVAL_MS-elapsed));
    },
    editorInput(el){
      const note=this.current(); if(!note)return;
      note.content=sanitizeHTML(el.innerHTML); note.updatedAt=now(); this.captureSelection(); this.scheduleSave('notes_editor_input');
    },
    paste(event){
      if(!event||!event.clipboardData)return;
      event.preventDefault();
      const html=event.clipboardData.getData('text/html');
      const text=event.clipboardData.getData('text/plain');
      const payload=html?sanitizeHTML(html):String(text||'').replace(/[&<>]/g,ch=>({'&':'&amp;','<':'&lt;','>':'&gt;'}[ch])).replace(/\r?\n/g,'<br>');
      this.restoreSelection();
      try{document.execCommand('insertHTML',false,payload);}catch(_){document.execCommand('insertText',false,text||'');}
      const editor=this.editor();if(editor)this.editorInput(editor);
    },
    renameInput(value){
      const note=this.current();if(!note)return;
      note.title=cleanTitle(value);note.updatedAt=now();this.scheduleSave('notes_title_input');
    },
    flush(options={}){
      clearTimeout(this._saveTimer);this._saveTimer=null;
      const editor=this.editor(),note=this.current();
      // V7.1.3 — options.skipCapture evita reler o innerHTML do editor. Usado pela 2ª chamada de
      // flush() dentro de create()/duplicate()/remove(): nesse ponto o DOM do editor ainda mostra
      // a nota QUE ESTAVA ativa antes da troca (a tela só re-renderiza depois), então capturar
      // aqui sobrescreveria o conteúdo da nota recém-criada/ativada com o conteúdo antigo.
      if(note&&editor&&!options.skipCapture)note.content=sanitizeHTML(editor.innerHTML);
      if(note)note.updatedAt=Number(note.updatedAt)||now();
      if(!note)return false;
      if(this._dirty)this.writeFastDraft(note,options.reason||'notes_flush');
      try{
        const accepted=saveCurrentData({skipPatrimonioSnapshot:true});
        if(accepted===false)throw new Error('O salvamento oficial não foi aceito.');
        this._lastFullSaveAt=now();
        this._lastFullSaveProfileId=this.profileId();
        this._dirty=false;
        this.clearFastDraft();
        this.markSaved();
        this.releaseGuardIfIdle();
        return true;
      }catch(error){
        console.error('[BORION_NOTES][SAVE]',error);
        const el=document.getElementById('borion_notes_save_state');
        if(el){el.textContent='Protegido neste dispositivo — Drive pendente';el.classList.add('is-saving');}
        return false;
      }
    },
    select(id){
      this.flush();
      const store=this.ensureStore();if(!store.items.some(n=>String(n.id)===String(id)))return;
      store.activeId=id;
      try{const accepted=saveCurrentData({skipPatrimonioSnapshot:true});if(accepted!==false)this.clearFastDraft();}catch(_){ }
      renderView();
    },
    create(){
      this.flush();
      const store=this.ensureStore(),note=blankNote('Nova nota');note.order=store.items.reduce((max,n)=>Math.max(max,Number(n.order)||0),-1)+1;store.items.push(note);store.activeId=note.id;this._dirty=true;this.writeFastDraft(note,'notes_create');this.flush({reason:'notes_create',skipCapture:true});renderView();
      setTimeout(()=>document.querySelector('.notes-title-input')?.select(),0);
    },
    duplicate(){
      this.flush();
      const store=this.ensureStore(),source=this.current();if(!source)return;
      const note=blankNote(cleanTitle(source.title+' — cópia'));note.content=sanitizeHTML(source.content);note.order=store.items.reduce((max,n)=>Math.max(max,Number(n.order)||0),-1)+1;store.items.push(note);store.activeId=note.id;this._dirty=true;this.writeFastDraft(note,'notes_duplicate');this.flush({reason:'notes_duplicate',skipCapture:true});renderView();
    },
    remove(){
      const store=this.ensureStore(),note=this.current();if(!note)return;
      const perform=()=>{
        this.clearFastDraft();
        store.items=store.items.filter(n=>String(n.id)!==String(note.id));
        if(!store.items.length)store.items.push(blankNote('Nova nota'));
        store.activeId=store.items[0].id;
        this._dirty=true;
        this.writeFastDraft(store.items[0],'notes_delete');
        this.flush({reason:'notes_delete',skipCapture:true});
        renderView();toast('Nota excluída.');
      };
      if(typeof openConfirmModal==='function')openConfirmModal({title:'Excluir nota?',text:'A nota “'+note.title+'” será removida deste perfil.',confirmLabel:'Excluir nota',variant:'danger',onConfirm:perform});
      else perform();
    },
    captureSelection(){
      const editor=this.editor(),selection=global.getSelection&&global.getSelection();
      if(!editor||!selection||!selection.rangeCount)return;
      const range=selection.getRangeAt(0);if(editor.contains(range.commonAncestorContainer))this._savedRange=range.cloneRange();
    },
    restoreSelection(){
      const editor=this.editor();if(!editor)return false;
      editor.focus({preventScroll:true});
      const selection=global.getSelection&&global.getSelection();
      if(!selection)return false;
      selection.removeAllRanges();
      if(this._savedRange&&editor.contains(this._savedRange.commonAncestorContainer))selection.addRange(this._savedRange);
      else{const range=document.createRange();range.selectNodeContents(editor);range.collapse(false);selection.addRange(range);}
      return true;
    },
    selectionOffsets(){
      const editor=this.editor(),sel=global.getSelection&&global.getSelection();
      if(!editor||!sel||!sel.rangeCount)return null;
      const range=sel.getRangeAt(0);if(!editor.contains(range.commonAncestorContainer))return null;
      const beforeStart=range.cloneRange();beforeStart.selectNodeContents(editor);beforeStart.setEnd(range.startContainer,range.startOffset);
      const beforeEnd=range.cloneRange();beforeEnd.selectNodeContents(editor);beforeEnd.setEnd(range.endContainer,range.endOffset);
      return {start:beforeStart.toString().length,end:beforeEnd.toString().length};
    },
    restoreSelectionOffsets(offsets){
      const editor=this.editor();if(!editor||!offsets)return false;
      const walker=document.createTreeWalker(editor,NodeFilter.SHOW_TEXT);
      const nodes=[];let node,total=0;while((node=walker.nextNode())){nodes.push({node,start:total,end:total+node.nodeValue.length});total+=node.nodeValue.length;}
      const locate=pos=>{
        const p=Math.max(0,Math.min(total,Number(pos)||0));
        for(const item of nodes){if(p<=item.end)return {node:item.node,offset:Math.max(0,Math.min(item.node.nodeValue.length,p-item.start))};}
        if(nodes.length){const last=nodes[nodes.length-1];return {node:last.node,offset:last.node.nodeValue.length};}
        return {node:editor,offset:0};
      };
      const a=locate(offsets.start),b=locate(offsets.end),range=document.createRange();
      try{range.setStart(a.node,a.offset);range.setEnd(b.node,b.offset);}catch(_){return false;}
      const sel=global.getSelection&&global.getSelection();if(!sel)return false;sel.removeAllRanges();sel.addRange(range);this._savedRange=range.cloneRange();return true;
    },
    beginFontPreview(){
      const editor=this.editor();if(!editor)return false;
      this.captureSelection();
      const offsets=this.selectionOffsets();
      if(!offsets)return false;
      this._fontPreviewSnapshot=editor.innerHTML;
      this._fontPreviewSelection=offsets;
      this._fontPreviewCommitted=false;
      return true;
    },
    resetFontPreview(){
      const editor=this.editor();
      if(!editor||this._fontPreviewSnapshot==null||!this._fontPreviewSelection)return false;
      editor.innerHTML=this._fontPreviewSnapshot;
      this.restoreSelectionOffsets(this._fontPreviewSelection);
      return true;
    },
    toggleFontMenu(event){
      if(event){event.preventDefault();event.stopPropagation();}
      const menu=document.getElementById('borion_notes_font_menu'),button=document.getElementById('borion_notes_font_button');if(!menu)return;
      if(menu.classList.contains('open')){this.closeFontMenu(true);return;}
      document.getElementById('borion_notes_emoji_menu')?.classList.remove('open');
      if(!this.beginFontPreview())return;
      menu.classList.add('open');if(button)button.setAttribute('aria-expanded','true');
    },
    previewFont(value){
      const menu=document.getElementById('borion_notes_font_menu');if(!menu||!menu.classList.contains('open')||!value)return;
      if(!this.resetFontPreview())return;
      const offsets=this._fontPreviewSelection;if(!offsets||offsets.start===offsets.end)return;
      try{document.execCommand('fontName',false,value);}catch(_){ }
      menu.querySelectorAll('.notes-font-option').forEach(btn=>btn.classList.toggle('is-preview',btn.dataset.fontValue===value));
    },
    commitFont(value){
      if(!value)return;
      this.previewFont(value);
      this._fontPreviewCommitted=true;
      this._fontPreviewSnapshot=null;this._fontPreviewSelection=null;
      const menu=document.getElementById('borion_notes_font_menu'),button=document.getElementById('borion_notes_font_button');
      if(menu)menu.classList.remove('open');if(button)button.setAttribute('aria-expanded','false');
      const editor=this.editor();if(editor)this.editorInput(editor);
      this.captureSelection();setTimeout(()=>this.syncToolbarState(),0);
    },
    closeFontMenu(restore=true){
      const menu=document.getElementById('borion_notes_font_menu'),button=document.getElementById('borion_notes_font_button');
      if(!menu||!menu.classList.contains('open'))return;
      if(restore&&!this._fontPreviewCommitted)this.resetFontPreview();
      menu.classList.remove('open');menu.querySelectorAll('.notes-font-option').forEach(btn=>btn.classList.remove('is-preview'));
      if(button)button.setAttribute('aria-expanded','false');
      this._fontPreviewSnapshot=null;this._fontPreviewSelection=null;this._fontPreviewCommitted=false;
      this.captureSelection();setTimeout(()=>this.syncToolbarState(),0);
    },
    leaveFontMenu(){
      // Mantém a última prévia enquanto o menu estiver aberto; ao clicar fora o HTML original
      // é restaurado, e só o clique em uma fonte confirma a alteração.
    },
    selectedTextNodes(){
      const editor=this.editor(),sel=global.getSelection&&global.getSelection();if(!editor||!sel||!sel.rangeCount)return [];
      const range=sel.getRangeAt(0);if(!editor.contains(range.commonAncestorContainer))return [];
      if(range.collapsed){const n=range.startContainer;return n.nodeType===Node.TEXT_NODE?[n]:[];}
      const walker=document.createTreeWalker(editor,NodeFilter.SHOW_TEXT),out=[];let n;
      while((n=walker.nextNode())){if(!n.nodeValue||!n.nodeValue.trim())continue;try{if(range.intersectsNode(n))out.push(n);}catch(_){ }}
      return out;
    },
    fontStateFromSelection(){
      const nodes=this.selectedTextNodes();if(!nodes.length)return {value:'',mixed:false};
      const fonts=new Set();
      nodes.forEach(node=>{const el=node.parentElement||this.editor();let raw='';try{raw=getComputedStyle(el).fontFamily||'';}catch(_){ }const norm=this.normalizeFontValue(raw);const match=FONT_CHOICES.find(x=>x.value&&x.value.toLowerCase()===norm.toLowerCase());fonts.add(match?match.value:'');});
      return fonts.size>1?{value:'',mixed:true}:{value:Array.from(fonts)[0]||'',mixed:false};
    },
    sizeStateFromSelection(){
      const nodes=this.selectedTextNodes();if(!nodes.length)return {value:'3',mixed:false};
      const sizes=new Set();
      nodes.forEach(node=>{let el=node.parentElement,value='3';while(el&&el!==this.editor()){if(el.tagName==='FONT'&&/^[1-7]$/.test(el.getAttribute('size')||'')){value=el.getAttribute('size');break;}el=el.parentElement;}sizes.add(value);});
      return sizes.size>1?{value:'3',mixed:true}:{value:Array.from(sizes)[0]||'3',mixed:false};
    },
    normalizeFontValue(value){return String(value||'').replace(/["']/g,'').split(',')[0].trim();},
    colorToHex(value){
      const raw=String(value||'').trim();
      if(/^#[0-9a-f]{6}$/i.test(raw))return raw.toLowerCase();
      const m=raw.match(/rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)/i);
      if(m)return '#'+[m[1],m[2],m[3]].map(x=>Math.max(0,Math.min(255,Number(x))).toString(16).padStart(2,'0')).join('');
      const n=Number(raw);
      if(Number.isFinite(n)&&n>=0){const b=n&255,g=(n>>8)&255,r=(n>>16)&255;return '#'+[r,g,b].map(x=>x.toString(16).padStart(2,'0')).join('');}
      return '';
    },
    syncToolbarState(){
      const editor=this.editor(),sel=global.getSelection&&global.getSelection();
      if(!editor||!sel||!sel.rangeCount)return;
      const range=sel.getRangeAt(0);
      if(!editor.contains(range.commonAncestorContainer))return;
      const setState=(cmd)=>{const btn=document.querySelector(`.notes-toolbar [data-notes-command="${cmd}"]`);if(btn){let active=false;try{active=!!document.queryCommandState(cmd);}catch(_){ }btn.classList.toggle('active',active);btn.setAttribute('aria-pressed',active?'true':'false');}};
      ['bold','italic','underline','strikeThrough','justifyLeft','justifyCenter','justifyRight'].forEach(setState);
      const fontButton=document.getElementById('borion_notes_font_button'),fontLabel=document.getElementById('borion_notes_font_label');
      if(fontButton&&fontLabel){
        const state=this.fontStateFromSelection(),match=FONT_CHOICES.find(x=>x.value===state.value);
        fontLabel.textContent=state.mixed?'Misto':(match?match.label:'Fonte padrão');
        fontButton.dataset.fontValue=state.mixed?'__mixed':(state.value||'');
        const menu=document.getElementById('borion_notes_font_menu');if(menu)menu.querySelectorAll('.notes-font-option').forEach(btn=>btn.classList.toggle('active',!state.mixed&&!!state.value&&btn.dataset.fontValue===state.value));
      }
      const sizeSelect=document.getElementById('borion_notes_size');
      if(sizeSelect){const state=this.sizeStateFromSelection();sizeSelect.value=state.mixed?'__mixed':(FONT_SIZES.some(x=>x.value===state.value)?state.value:'3');}
      const fore=document.getElementById('borion_notes_forecolor');
      if(fore){let c='';try{c=this.colorToHex(document.queryCommandValue('foreColor'));}catch(_){ }if(c){fore.value=c;const indicator=document.getElementById('borion_notes_forecolor_indicator');if(indicator)indicator.style.textDecorationColor=c;}}
      const hi=document.getElementById('borion_notes_hilite');
      if(hi){let c='';try{c=this.colorToHex(document.queryCommandValue('hiliteColor')||document.queryCommandValue('backColor'));}catch(_){ }if(c&&c!=='#000000'){hi.value=c;const indicator=document.getElementById('borion_notes_hilite_indicator');if(indicator)indicator.style.backgroundColor=c;}}
    },
    command(command,value=null){
      if(!this.restoreSelection())return;
      try{document.execCommand(command,false,value);}catch(error){console.warn('[BORION_NOTES][FORMAT]',command,error);}
      const editor=this.editor();if(editor)this.editorInput(editor);
      setTimeout(()=>this.syncToolbarState(),0);
    },
    font(value){if(value&&value!=='__mixed')this.command('fontName',value);},
    color(command,value){if(safeColor(value))this.command(command,value);},
    toggleEmoji(event){
      if(event){event.preventDefault();event.stopPropagation();}
      const menu=document.getElementById('borion_notes_emoji_menu');if(menu)menu.classList.toggle('open');
    },
    emojiCategory(key,button){
      document.querySelectorAll('#borion_notes_emoji_menu .notes-emoji-category').forEach(el=>el.classList.toggle('active',el===button));
      document.querySelectorAll('#borion_notes_emoji_menu .notes-emoji-grid').forEach(el=>el.classList.toggle('active',el.dataset.emojiCategory===String(key)));
    },
    insertEmoji(emoji){
      this.command('insertText',emoji);
    },
    togglePin(id){
      this.flush();
      const store=this.ensureStore(),note=store.items.find(n=>String(n.id)===String(id));if(!note)return;
      if(!note.pinned){
        const pinned=store.items.filter(n=>n.pinned);
        if(pinned.length>=3){toast('Você pode fixar até 3 notas. Desafixe uma para fixar outra.');return;}
        note.pinned=true;note.pinOrder=pinned.length;
      }else{
        note.pinned=false;note.pinOrder=null;
      }
      this.orderedItems().filter(n=>n.pinned).forEach((n,index)=>n.pinOrder=index);
      note.updatedAt=now();this._dirty=true;this.flush({reason:'notes_pin',skipCapture:true});renderView();
    },
    dragStart(event,id){
      this.flush();
      this._dragNoteId=String(id);
      const tab=event.currentTarget&&event.currentTarget.closest?event.currentTarget.closest('.notes-tab'):null; if(tab)tab.classList.add('is-dragging');
      try{event.dataTransfer.effectAllowed='move';event.dataTransfer.setData('text/plain',String(id));}catch(_){ }
    },
    dragOver(event){
      event.preventDefault();
      try{event.dataTransfer.dropEffect='move';}catch(_){ }
      const tab=event.currentTarget;if(tab)tab.classList.add('is-drag-over');
    },
    drop(event,targetId){
      event.preventDefault();
      document.querySelectorAll('.notes-tab.is-drag-over').forEach(el=>el.classList.remove('is-drag-over'));
      const sourceId=this._dragNoteId||(()=>{try{return event.dataTransfer.getData('text/plain');}catch(_){return '';}})();
      if(!sourceId||String(sourceId)===String(targetId))return;
      const ordered=this.orderedItems(),from=ordered.findIndex(n=>String(n.id)===String(sourceId)),to=ordered.findIndex(n=>String(n.id)===String(targetId));
      if(from<0||to<0)return;
      const moved=ordered[from],target=ordered[to];
      if(!!moved.pinned!==!!target.pinned){toast('Notas fixadas ficam no topo. Desafixe ou fixe a nota antes de mover entre os grupos.');return;}
      ordered.splice(from,1);ordered.splice(to,0,moved);
      ordered.forEach((note,index)=>note.order=index);
      ordered.filter(note=>note.pinned).forEach((note,index)=>note.pinOrder=index);
      this._dirty=true;this.flush({reason:'notes_reorder',skipCapture:true});renderView();
    },
    dragEnd(event){
      this._dragNoteId=null;
      document.querySelectorAll('.notes-tab.is-dragging,.notes-tab.is-drag-over').forEach(el=>el.classList.remove('is-dragging','is-drag-over'));
    }
  };

  const flushPendingNotes=(reason)=>{
    try{
      if(Notes._dirty||Notes._saveTimer||Notes.readFastDraft())Notes.flush({reason:'notes_'+reason});
      if(window.BorionEditGuard)BorionEditGuard.markClean('notes_editor');
    }catch(error){console.warn('[BORION_NOTES][LIFECYCLE_FLUSH_WARN]',error);}
  };
  window.addEventListener('beforeunload',()=>flushPendingNotes('beforeunload'));
  window.addEventListener('pagehide',()=>flushPendingNotes('pagehide'));
  document.addEventListener('visibilitychange',()=>{if(document.visibilityState==='hidden')flushPendingNotes('visibilitychange');});
  document.addEventListener('selectionchange',()=>{try{if(S&&S.view==='notes'){Notes.captureSelection();Notes.syncToolbarState();}}catch(_){ }});
  document.addEventListener('click',event=>{
    const menu=document.getElementById('borion_notes_emoji_menu');
    if(menu&&!event.target.closest('.notes-emoji-wrap'))menu.classList.remove('open');
    if(!event.target.closest('.notes-font-picker'))Notes.closeFontMenu(true);
  });
  document.addEventListener('keydown',event=>{if(event.key==='Escape'){document.getElementById('borion_notes_emoji_menu')?.classList.remove('open');Notes.closeFontMenu(true);}});
  global.BorionNotes=Notes;
  global.renderNotes=()=>Notes.render();
})(window);
