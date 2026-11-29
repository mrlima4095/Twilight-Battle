/* Twilight Battle — service worker (somente assets locais) */
const CACHE = 'twilight-battle-v5';
const SHELL = [
  '/static/cards/elfo.svg',
  '/static/cards/dragao.svg',
  '/static/cards/fenix.svg',
  '/static/cards/katana.svg',
  '/static/cards/capacete_sentinela.svg',
  '/static/cards/talisma_imortalidade.svg',
  '/static/manifest.webmanifest',
  '/static/css/avatars.css',
  '/static/js/twilight-avatars.js',
  '/static/icons/icon-192.png',
  '/static/icons/icon-512.png',
  '/static/js/story/quests.js',
  '/static/js/story/systems.js',
  '/static/js/story/survival.js',
  '/static/js/story/mining.js',
];

self.addEventListener('install', (event) => {
  // Cada asset é independente: se um proxy anti-bot (Anubis) devolver um
  // desafio HTML para algum deles, o service worker ainda instala.
  event.waitUntil(
    caches.open(CACHE)
      .then((cache) => Promise.all(SHELL.map((url) => cache.add(url).catch(() => null))))
      .then(() => self.skipWaiting())
  );
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((key) => key !== CACHE).map((key) => caches.delete(key))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener('fetch', (event) => {
  const request = event.request;
  if (request.method !== 'GET') return;

  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;
  // Páginas dinâmicas (salas, Spectate, Perfil) precisam de dados frescos do servidor.
  if (request.mode === 'navigate') return;
  if (url.pathname !== '/sw.js' && !url.pathname.startsWith('/static/')) return;

  event.respondWith(
    caches.match(request).then((cached) => cached || fetch(request).then((response) => {
      if (response && response.ok && response.type === 'basic') {
        const copy = response.clone();
        caches.open(CACHE).then((cache) => cache.put(request, copy));
      }
      return response;
    }))
  );
});
