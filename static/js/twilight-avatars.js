// Fotos de perfil: cache do mapa username -> URL e helpers de render.
// Nenhum HTML do servidor é interpolado aqui: imagem e texto via DOM API.
(function () {
  'use strict';

  var map = Object.create(null);
  var requested = false;
  var loaded = false;
  var pending = [];

  function keyOf(username) {
    return String(username || '').trim().toLowerCase();
  }

  function initialOf(username) {
    return (String(username || '?').trim().charAt(0) || '?').toUpperCase();
  }

  function load() {
    if (requested) return Promise.resolve(map);
    requested = true;
    return fetch('/api/avatars', { credentials: 'same-origin' })
      .then(function (response) {
        if (!response.ok) return { avatars: {} };
        return response.json();
      })
      .then(function (data) {
        var incoming = data && typeof data.avatars === 'object' && data.avatars ? data.avatars : {};
        Object.keys(incoming).forEach(function (name) { map[keyOf(name)] = incoming[name]; });
        loaded = true;
        flush();
        return map;
      })
      .catch(function () {
        loaded = true;
        flush();
        return map;
      });
  }

  function set(username, url) {
    var key = keyOf(username);
    if (!key) return;
    map[key] = url || '';
    if (loaded) flush();
  }

  function urlFor(username) {
    return map[keyOf(username)] || '';
  }

  function applyImage(entry) {
    if (!entry || !entry.wrap) return;
    var url = urlFor(entry.username);
    if (!url || entry.wrap.querySelector('img')) return;

    var img = document.createElement('img');
    img.className = 'avatar-img';
    img.src = url;
    img.alt = '';
    img.loading = 'lazy';
    img.referrerPolicy = 'no-referrer';
    img.onerror = function () {
      if (img.parentNode) img.parentNode.removeChild(img);
      entry.initial.style.display = '';
    };
    entry.wrap.insertBefore(img, entry.initial);
    // A imagem cobre a inicial: nunca mostra as duas juntas (nem em PNG com
    // transparência). Se falhar, o onerror acima devolve a letra.
    entry.initial.style.display = 'none';
  }

  function flush() {
    var waiting = pending.slice();
    pending = [];
    waiting.forEach(applyImage);
  }

  function create(username, size) {
    var wrap = document.createElement('span');
    wrap.className = 'avatar-shell';
    if (size) {
      wrap.style.width = size + 'px';
      wrap.style.height = size + 'px';
    }

    var initial = document.createElement('span');
    initial.className = 'avatar-initial';
    initial.textContent = initialOf(username);
    wrap.appendChild(initial);

    var entry = { wrap: wrap, initial: initial, username: username };
    if (loaded) applyImage(entry);
    else pending.push(entry);
    return wrap;
  }

  function apply(element, username, size) {
    if (!element) return;
    element.innerHTML = '';
    element.appendChild(create(username, size));
  }

  function preview(element, url, username) {
    if (!element) return;
    element.innerHTML = '';
    if (!url) {
      var empty = document.createElement('span');
      empty.className = 'avatar-initial';
      empty.textContent = initialOf(username);
      element.appendChild(empty);
      return;
    }
    var img = document.createElement('img');
    img.className = 'avatar-img';
    img.src = url;
    img.alt = '';
    img.onerror = function () {
      element.innerHTML = '';
      var initial = document.createElement('span');
      initial.className = 'avatar-initial';
      initial.textContent = initialOf(username);
      element.appendChild(initial);
    };
    element.appendChild(img);
  }

  window.TwilightAvatars = {
    load: load,
    set: set,
    urlFor: urlFor,
    create: create,
    apply: apply,
    preview: preview,
  };

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', load, { once: true });
  } else {
    load();
  }
})();
