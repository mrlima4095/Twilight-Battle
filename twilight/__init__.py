"""Twilight Battle — factory da aplicação Flask + SocketIO."""
import os

from twilight.config import (
    AUTH_MODE,
    CORS_ALLOWED_ORIGINS,
    JWT_EXPIRATION_HOURS,
    JWT_SECRET,
    SECURE_COOKIES,
    SECRET_KEY,
    TIMEZONE_NAME,
    auth_allows_internal,
    auth_allows_lucy,
    ensure_data_dirs,
)
from twilight.extensions import socketio

# Raiz do projeto (onde ficam templates/, data/, etc.)
_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

_UNSAFE_METHODS = {'POST', 'PUT', 'PATCH', 'DELETE'}


def _install_game_persistence_hook(app):
    """Salva mudanças feitas por rotas HTTP que tenham ``game_id`` na URL."""
    @app.after_request
    def _snapshot_mutating_request(response):
        from flask import request
        if request.method not in _UNSAFE_METHODS:
            return response
        game_id = (request.view_args or {}).get('game_id')
        if game_id:
            try:
                from twilight.game.persistence import snapshot_game
                snapshot_game(game_id)
            except Exception:
                pass
        return response


def _install_pwa_response_headers(app):
    """Expõe o service worker na raiz e injeta manifest/meta nas páginas HTML."""
    from flask import send_from_directory

    @app.route('/sw.js')
    def service_worker():
        response = send_from_directory(app.static_folder, 'sw.js')
        response.headers['Cache-Control'] = 'no-cache'
        response.headers['Service-Worker-Allowed'] = '/'
        return response

    @app.after_request
    def _inject_pwa_head(response):
        if (
            response.status_code == 200
            and response.mimetype == 'text/html'
            and b'<head>' in response.data
            and b'rel="manifest"' not in response.data
            and b'/static/js/twilight-pwa.js' not in response.data
        ):
            html = response.get_data(as_text=True)
            head = (
                '<link rel="manifest" href="/static/manifest.webmanifest">'
                '<meta name="application-name" content="Twilight Battle">'
                '<meta name="theme-color" content="#0e0b1a">'
                '<meta name="mobile-web-app-capable" content="yes">'
                '<meta name="apple-mobile-web-app-capable" content="yes">'
                '<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">'
                '<link rel="apple-touch-icon" href="/static/icons/icon-192.png">'
                '<link rel="icon" type="image/png" sizes="192x192" href="/static/icons/icon-192.png">'
                '<link rel="stylesheet" href="/static/css/avatars.css">'
                '<script src="/static/js/twilight-avatars.js"></script>'
                '<script src="/static/js/twilight-pwa.js"></script>'
            )
            response.set_data(html.replace('<head>', '<head>' + head, 1))
        return response


def _install_csrf_origin_guard(app):
    """
    Mitigação de CSRF sem reescrever o frontend: para métodos que mudam estado,
    se a requisição trouxer Origin, ela precisa bater com o host do servidor
    (ou estar em CORS_ALLOWED_ORIGINS). Requisições sem Origin (webhooks,
    curl, same-origin antigos) seguem normalmente.
    """
    from urllib.parse import urlparse

    allowed = {origin.rstrip('/') for origin in CORS_ALLOWED_ORIGINS}

    @app.before_request
    def _check_origin():
        from flask import jsonify, request

        if request.method not in _UNSAFE_METHODS:
            return None
        origin = request.headers.get('Origin')
        if not origin:
            return None
        origin = origin.rstrip('/')
        if origin in allowed:
            return None
        parsed = urlparse(origin)
        if parsed.netloc and parsed.netloc == request.host:
            return None
        return jsonify({'success': False, 'message': 'Origem não permitida'}), 403


def create_app():
    """Cria e configura a app Flask com rotas e sockets."""
    from flask import Flask

    from twilight.routes import register_blueprints
    from twilight.sockets import register_socket_handlers

    # Fuso São Paulo (GMT-3) — reforça no processo (Docker já seta TZ)
    os.environ.setdefault('TZ', TIMEZONE_NAME)
    try:
        import time as _time
        if hasattr(_time, 'tzset'):
            _time.tzset()
    except Exception:
        pass

    ensure_data_dirs()

    # Banco principal: Postgres (DATABASE_URL) ou SQLite de fallback.
    from twilight.storage.db import init_db
    init_db()

    app = Flask(
        __name__,
        template_folder=os.path.join(_PROJECT_ROOT, 'templates'),
        static_folder=os.path.join(_PROJECT_ROOT, 'static'),
        static_url_path='/static',
    )
    app.config['SECRET_KEY'] = SECRET_KEY
    app.config['JWT_SECRET'] = JWT_SECRET
    app.config['JWT_EXPIRATION_HOURS'] = JWT_EXPIRATION_HOURS
    app.config['TIMEZONE'] = TIMEZONE_NAME
    app.config['SESSION_COOKIE_HTTPONLY'] = True
    app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'
    # A sessão Flask só guarda state/PKCE do OIDC. Em HTTPS o cookie precisa
    # ser Secure para sobreviver ao redirect vindo da Lucy.
    app.config['SESSION_COOKIE_SECURE'] = SECURE_COOKIES

    # Disponível nos templates para mostrar/esconder formulários e botões
    # conforme a política de login escolhida por quem roda a instância.
    app.config['AUTH_MODE'] = AUTH_MODE
    app.jinja_env.globals['auth_mode'] = AUTH_MODE
    app.jinja_env.globals['auth_allows_internal'] = auth_allows_internal
    app.jinja_env.globals['auth_allows_lucy'] = auth_allows_lucy

    _install_csrf_origin_guard(app)
    _install_game_persistence_hook(app)
    _install_pwa_response_headers(app)

    socketio.init_app(app)
    register_blueprints(app)
    register_socket_handlers()

    # Restaura partidas antes do reaper (senão ele pode apagar a sala no boot).
    from twilight.game.persistence import restore_games, start_snapshot_loop
    restore_games(schedule_bots=not os.environ.get('DISABLE_REAPER'))

    # Reaper de salas abandonadas / turnos travados (desligável em testes)
    if not os.environ.get('DISABLE_REAPER'):
        from twilight.game.session import start_reaper
        import atexit
        from twilight.game.persistence import snapshot_all_games
        atexit.register(snapshot_all_games)
        start_snapshot_loop(interval_seconds=5)
        start_reaper()

    return app
