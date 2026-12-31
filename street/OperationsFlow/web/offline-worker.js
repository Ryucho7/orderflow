// 전용 로컬 운영실의 정적 파일만 저장한다. QR, 손님 정보, 직원 장부와 API 응답은 캐시하지 않는다.
'use strict';
const cacheName='street-ops-static-v1';
const files=['/','/ops.js','/ops.css','/cafe.css','/street.css','/shops.js','/qr.js','/guest.js','/actors.js',
  '/three.js','/scene.js','/finance.js','/street.js','/trace-source.js','/trace.js','/app.js','/PretendardVariable.woff2'];
self.addEventListener('install',e=>e.waitUntil(caches.open(cacheName).then(c=>c.addAll(files)).then(()=>self.skipWaiting())));
self.addEventListener('activate',e=>e.waitUntil(self.clients.claim()));
self.addEventListener('fetch',e=>{
  const u=new URL(e.request.url);
  if(u.origin!==location.origin||e.request.method!=='GET'||!files.includes(u.pathname))return;
  e.respondWith(fetch(e.request).catch(()=>caches.match(u.pathname)));
});
