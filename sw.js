/* Online only: no page or price is kept on the device. This also deletes what older versions stored. */
self.addEventListener("install",()=>self.skipWaiting());
self.addEventListener("activate",e=>e.waitUntil(caches.keys().then(k=>Promise.all(k.map(x=>caches.delete(x)))).then(()=>self.clients.claim())));
const OFF=`<!doctype html><html lang="en"><meta name="viewport" content="width=device-width"><title>Offline</title><body style="font:17px/1.5 system-ui;display:grid;place-content:center;min-height:90vh;padding:24px;color:#08243a"><h1>You are offline</h1><p>Puccetti Capital shows market prices, so it only works with an internet connection.</p><p><a href="./">Try again</a></p>`;
self.addEventListener("fetch",e=>{if(e.request.mode==="navigate")e.respondWith(fetch(e.request,{cache:"no-store"}).catch(()=>new Response(OFF,{status:503,headers:{"Content-Type":"text/html; charset=utf-8"}})))});
