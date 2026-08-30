import fs from 'node:fs';
import path from 'node:path';
import {spawnSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';

const root=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'..');
const read=(p)=>fs.readFileSync(path.join(root,p),'utf8');
const release=JSON.parse(read('release.json'));
const manifest=JSON.parse(read('manifest.json'));
const html=read('index.html');
const errors=[];

function walk(dir){
  return fs.readdirSync(dir,{withFileTypes:true}).flatMap(entry=>{
    const p=path.join(dir,entry.name);
    return entry.isDirectory()?walk(p):[p];
  });
}

const jsFiles=walk(path.join(root,'js')).filter(p=>p.endsWith('.js'));
for(const file of [...jsFiles,path.join(root,'sw.js')]){
  const r=spawnSync(process.execPath,['--check',file],{encoding:'utf8'});
  if(r.status!==0) errors.push(`Sintaxe inválida: ${path.relative(root,file)}\n${r.stderr||r.stdout}`);
}

const scriptRefs=[...html.matchAll(/<script[^>]+src="([^"]+\.js(?:\?[^\"]*)?)"/g)].map(m=>m[1]);
for(const ref of scriptRefs){
  const [local,query='']=ref.split('?');
  if(!fs.existsSync(path.join(root,local))) errors.push(`Script ausente: ${local}`);
  if(query && !query.includes(release.releaseId)) errors.push(`Cache-buster divergente: ${ref}`);
}

const linkRefs=[...html.matchAll(/<link[^>]+href=\"([^\"]+)\"/g)].map(m=>m[1]).filter(ref=>!/^https?:/i.test(ref));
for(const ref of linkRefs){
  const [local,query='']=ref.split('?');
  if(!fs.existsSync(path.join(root,local))) errors.push(`Recurso do index ausente: ${local}`);
  if(query && /^(?:manifest\.json|css\/)/.test(local) && !query.includes(release.releaseId)) errors.push(`Cache-buster de recurso divergente: ${ref}`);
}
for(const icon of manifest.icons||[]){
  if(icon?.src){ const local=String(icon.src).split('?')[0]; if(!fs.existsSync(path.join(root,local))) errors.push(`Ícone do manifest ausente: ${icon.src}`); }
}

if(String(manifest.version)!==String(release.version)) errors.push(`manifest ${manifest.version} != release ${release.version}`);
if(!html.includes(`>${release.version}</div>`)) errors.push('Badge do index não corresponde à release.');
for(const f of ['js/core/00-release.js','sw.js']){
  const text=read(f);
  if(!text.includes(release.version)) errors.push(`${f} não contém a versão ${release.version}`);
  if(!text.includes(release.releaseId)) errors.push(`${f} não contém releaseId ${release.releaseId}`);
}

const oldId='borion-7.11.13-layout-perfis-desktop';
for(const rel of ['index.html','manifest.json','release.json','sw.js',...jsFiles.map(f=>path.relative(root,f))]){
  if(read(rel).includes(oldId)) errors.push(`Release antiga residual em ${rel}`);
}

if(errors.length){
  console.error(`FALHOU (${errors.length})`);
  for(const err of errors) console.error(`- ${err}`);
  process.exit(1);
}
console.log(`OK — Borion ${release.version}: ${jsFiles.length} JS, ${scriptRefs.length} scripts do index, ${linkRefs.length} links locais e ${(manifest.icons||[]).length} ícones validados; release/cache consistentes.`);
