// Registro do service worker e metadados PWA (assets locais apenas).
(function () {
  'use strict';
  if (!('serviceWorker' in navigator)) return;

  if (!window.isSecureContext) {
    // Service workers exigem HTTPS (ou localhost). Em IP de LAN por HTTP,
    // o celular nem chega a registrar /sw.js.
    console.warn('[PWA] Service worker exige HTTPS ou localhost.');
    return;
  }

  const register = function () {
    navigator.serviceWorker.register('/sw.js', { scope: '/' }).catch(function (error) {
      // Falha comum quando o Anubis devolve HTML para /sw.js em vez do script.
      console.warn('[PWA] Falha ao registrar service worker:', error);
    });
  };

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', register, { once: true });
  } else {
    register();
  }
})();
