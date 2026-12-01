/* Twilight Battle — service worker (somente assets locais) */
const CACHE = 'twilight-battle-v8';
const SHELL = [
  '/static/cards/adaga_crepusculo.jpg',
  '/static/cards/apofis.jpg',
  '/static/cards/apollo.jpg',
  '/static/cards/armadilha_171.jpg',
  '/static/cards/armadilha_cheat.jpg',
  '/static/cards/armadilha_espelho.jpg',
  '/static/cards/armadilha_poco.jpg',
  '/static/cards/blade_dragons.jpg',
  '/static/cards/blade_vampires.jpg',
  '/static/cards/botas_andarilho.jpg',
  '/static/cards/botas_crepusculo.jpg',
  '/static/cards/botas_ferro.jpg',
  '/static/cards/botas_guerra.jpg',
  '/static/cards/cajado_mago_negro.jpg',
  '/static/cards/calcas_crepusculo.jpg',
  '/static/cards/calcas_ferro.jpg',
  '/static/cards/calcas_marcha.jpg',
  '/static/cards/capacete_crepusculo.jpg',
  '/static/cards/capacete_ferro.jpg',
  '/static/cards/capacete_sentinela.jpg',
  '/static/cards/capacete_trevas.jpg',
  '/static/cards/centauro.jpg',
  '/static/cards/clava_orc.jpg',
  '/static/cards/dragao.jpg',
  '/static/cards/elfo.jpg',
  '/static/cards/espada_ferro.jpg',
  '/static/cards/espada_madeira.jpg',
  '/static/cards/feitico_capitalista.jpg',
  '/static/cards/feitico_clareira_lua.jpg',
  '/static/cards/feitico_comunista.jpg',
  '/static/cards/feitico_cortes.jpg',
  '/static/cards/feitico_cura.jpg',
  '/static/cards/feitico_duro_matar.jpg',
  '/static/cards/feitico_eco_grimorio.jpg',
  '/static/cards/feitico_julgamento_aurora.jpg',
  '/static/cards/feitico_para_sempre.jpg',
  '/static/cards/feitico_selo_silencio.jpg',
  '/static/cards/feitico_silencio.jpg',
  '/static/cards/feitico_troca.jpg',
  '/static/cards/fenix.jpg',
  '/static/cards/katana.jpg',
  '/static/cards/kit_medico.jpg',
  '/static/cards/lamina_almas.jpg',
  '/static/cards/leviatan.jpg',
  '/static/cards/lobisomem_crepusculo.jpg',
  '/static/cards/mago.jpg',
  '/static/cards/mago_negro.jpg',
  '/static/cards/manto_eclipse.jpg',
  '/static/cards/medusa.jpg',
  '/static/cards/ninfa.jpg',
  '/static/cards/ninfa_lorem.jpg',
  '/static/cards/oraculo_imortalidade.jpg',
  '/static/cards/orc.jpg',
  '/static/cards/peitoral_carvalho.jpg',
  '/static/cards/peitoral_crepusculo.jpg',
  '/static/cards/peitoral_ferro.jpg',
  '/static/cards/profeta.jpg',
  '/static/cards/rei_mago.jpg',
  '/static/cards/ritual_157.jpg',
  '/static/cards/ritual_amor.jpg',
  '/static/cards/ritual_chaos.jpg',
  '/static/cards/runa.jpg',
  '/static/cards/super_centauro.jpg',
  '/static/cards/talisma_guerreiro.jpg',
  '/static/cards/talisma_imortalidade.jpg',
  '/static/cards/talisma_ordem.jpg',
  '/static/cards/talisma_sabedoria.jpg',
  '/static/cards/talisma_verdade.jpg',
  '/static/cards/vampiro.jpg',
  '/static/cards/vampiro_tayler.jpg',
  '/static/cards/vampiro_wers.jpg',
  '/static/cards/zumbi.jpg',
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
