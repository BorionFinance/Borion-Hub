// Borion Finance 7.12.6 — Request Saver para Cloudflare Pages + abertura instantânea.
// Estratégia:
//   • JS/CSS/imagens versionados: cache-first real, sem revalidar cada arquivo a cada abertura;
//   • navegação: abre do cache imediatamente quando possível;
//   • atualização: uma única sonda leve de release, no máximo a cada 15 minutos;
//   • dados financeiros, autenticação e Google Drive continuam fora deste cache.
const VERSION='borion-7.12.6-modal-guard-fix';
const RELEASE_VERSION='7.12.6';
const STATIC_CACHE=`borion-static-${VERSION}`;
const STATIC_EXT=/\.(?:js|css|png|webp|svg|ico|woff2?)$/i;
const UPDATE_PROBE_INTERVAL_MS=15*60*1000;
const PROBE_CACHE_KEY=new URL('./__borion_internal__/last-release-probe',self.location.href).href;

self.addEventListener('install',event=>{event.waitUntil(self.skipWaiting());});
self.addEventListener('activate',event=>{
  event.waitUntil((async()=>{
    const keys=await caches.keys();
    await Promise.all(keys.filter(key=>key.startsWith('borion-static-')&&key!==STATIC_CACHE).map(key=>caches.delete(key)));
    await self.clients.claim();
  })());
});

function cacheableStatic(request,url){
  if(request.method!=='GET'||url.origin!==self.location.origin)return false;
  if(url.pathname.endsWith('/sw.js')||url.pathname.endsWith('/release.json')||url.pathname.endsWith('/index.html'))return false;
  if(url.pathname.includes('/current.json')||url.pathname.includes('/operations/')||url.pathname.includes('/snapshots/')||url.pathname.includes('/applied/'))return false;
  return STATIC_EXT.test(url.pathname)||url.pathname.endsWith('/manifest.json');
}

async function readProbeStamp(cache){
  try{
    const response=await cache.match(PROBE_CACHE_KEY);
    if(!response)return 0;
    return Number(await response.text())||0;
  }catch(_){return 0;}
}
async function writeProbeStamp(cache,stamp){
  try{await cache.put(PROBE_CACHE_KEY,new Response(String(stamp),{headers:{'Content-Type':'text/plain','Cache-Control':'no-store'}}));}catch(_){}
}

async function notifyUpdateAvailable(version){
  try{
    const clients=await self.clients.matchAll({type:'window',includeUncontrolled:true});
    clients.forEach(client=>{try{client.postMessage({type:'BORION_UPDATE_AVAILABLE',version:String(version||'')});}catch(_){}});
  }catch(_){}
}

async function maybeRefreshNavigation(cache,navigationRequest){
  const now=Date.now();
  const last=await readProbeStamp(cache);
  if(last&&now-last<UPDATE_PROBE_INTERVAL_MS)return false;
  // Grava antes da rede para coalescer várias abas/navegações simultâneas.
  await writeProbeStamp(cache,now);
  try{
    const releaseUrl=new URL('./release.json?probe=1',self.location.href);
    const releaseResponse=await fetch(releaseUrl.href,{cache:'no-store',headers:{Accept:'application/json'}});
    if(!releaseResponse.ok)return false;
    const release=await releaseResponse.json();
    const remoteVersion=String(release&&release.version||'');
    if(!remoteVersion||remoteVersion===RELEASE_VERSION)return false;

    // Há uma versão nova. Atualiza somente o shell HTML agora; os assets novos serão
    // buscados uma única vez por seus URLs versionados quando a próxima navegação ocorrer.
    const fresh=await fetch(navigationRequest,{cache:'no-store'});
    if(fresh&&fresh.ok){
      await cache.put(navigationRequest,fresh.clone());
      await notifyUpdateAvailable(remoteVersion);
      return true;
    }
  }catch(_){/* offline/erro temporário: a cópia local continua abrindo normalmente */}
  return false;
}

self.addEventListener('fetch',event=>{
  const request=event.request;
  const url=new URL(request.url);

  if(request.mode==='navigate'&&url.origin===self.location.origin){
    event.respondWith((async()=>{
      const cache=await caches.open(STATIC_CACHE);
      const cached=await cache.match(request)||await cache.match('./index.html');
      if(cached){
        event.waitUntil(maybeRefreshNavigation(cache,request));
        return cached;
      }
      try{
        const response=await fetch(request,{cache:'no-store'});
        if(response&&response.ok)await cache.put(request,response.clone());
        return response;
      }catch(_){
        return (await cache.match('./index.html'))||Response.error();
      }
    })());
    return;
  }

  if(!cacheableStatic(request,url))return;
  event.respondWith((async()=>{
    const cache=await caches.open(STATIC_CACHE);
    const cached=await cache.match(request);
    if(cached)return cached;
    const response=await fetch(request);
    if(response&&response.ok&&response.type==='basic')await cache.put(request,response.clone());
    return response;
  })());
});
