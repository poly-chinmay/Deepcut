(async()=>{try{
const e=(await WebAssembly.instantiate(await(await fetch("pick.wasm")).arrayBuffer(),{})).instance.exports;
e.__wasm_call_ctors?.();
const all=[];(function w(o){if(Array.isArray(o))o.forEach(w);else if(o&&typeof o=="object"){if(o.id&&o.title&&o.secs&&o.views)all.push({id:o.id,title:o.title,views:o.views,secs:o.secs});else Object.values(o).forEach(w)}})(await(await fetch("saved-feed.json")).json());
const b=new TextEncoder().encode(JSON.stringify(all)),t=performance.now();
const p=e.blood_alloc(b.length,16)>>>0,q=e.blood_alloc(all.length*4,16)>>>0;
new Uint8Array(e.memory.buffer).set(b,p);
const n=e.pick(p,b.length,20000n,1800n,q,all.length),ms=performance.now()-t;
const got=[...new Uint32Array(e.memory.buffer,q,n)],want=all.map((v,i)=>v.views<=20000&&v.secs>=1800?i:-1).filter(i=>i>=0);
document.title=JSON.stringify({videos:all.length,picked:n,same:JSON.stringify(got)==JSON.stringify(want),ms:+ms.toFixed(1)});
}catch(x){document.title="ERR "+x}})()
