import fs from 'node:fs';
import vm from 'node:vm';
import assert from 'node:assert/strict';

const calls=[];
const enc=new TextEncoder();
const sandbox={console,TextEncoder,TextDecoder,Uint8Array,ArrayBuffer,structuredClone,localStorage:{getItem(){return null},setItem(){},removeItem(){}},window:null};
sandbox.window=sandbox;
sandbox.__TAURI__={core:{async invoke(command,raw){calls.push({command,raw});assert.ok(raw instanceof Uint8Array);const payload=JSON.parse(new TextDecoder().decode(raw));return enc.encode(JSON.stringify({ok:true,echo:payload,command}));}}};
vm.createContext(sandbox);
const runtime=new URL('../frontend/js/desktop/00-desktop-runtime.js',import.meta.url);
vm.runInContext(fs.readFileSync(runtime,'utf8'),sandbox,{filename:'00-desktop-runtime.js'});
const result=await sandbox.BorionDesktopBridge.invoke('desktop_health_check',{nested:{value:'São Paulo'},n:7});
assert.equal(calls.length,1);
assert.equal(calls[0].command,'desktop_health_check');
assert.equal(JSON.stringify(result),JSON.stringify({ok:true,echo:{nested:{value:'São Paulo'},n:7},command:'desktop_health_check'}));
assert.equal(sandbox.BorionDesktopBridge.native,true);
console.log('OK — Tauri transport uses raw UTF-8 JSON request/response bytes with strict decode.');
