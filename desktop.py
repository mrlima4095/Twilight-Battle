"""Twilight Battle no desktop (janela nativa com pywebview).

Por padrão sobe um servidor local em 127.0.0.1 e abre o jogo numa janela
nativa. Também aceita ``--url`` para abrir uma instância que já está rodando.

Uso:
    python desktop.py
    python desktop.py --port 5050
    python desktop.py --url https://game.opentty.fun
    python desktop.py --debug

O servidor local é encerrado quando a janela fecha. O modo web/Docker não é
afetado: o ``app.py`` continua sendo o entrypoint de produção.
"""
from __future__ import annotations

import argparse
import http.client
import ipaddress
import os
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

APP_TITLE = 'Twilight Battle'
PROJECT_ROOT = Path(__file__).resolve().parent
APP_ENTRY = PROJECT_ROOT / 'app.py'
ICON_PATH = PROJECT_ROOT / 'static' / 'icons' / 'icon-512.png'

DEFAULT_HOST = '127.0.0.1'
DEFAULT_PORT = 5000
DEFAULT_WIDTH = 1280
DEFAULT_HEIGHT = 820
STARTUP_TIMEOUT = 40.0
POLL_INTERVAL = 0.2

# Não usa proxy do ambiente para falar com o servidor local.
_HTTP_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def gui_available() -> tuple[bool, str]:
    """Confere se o pywebview está instalado (sem abrir a janela)."""
    try:
        import webview  # noqa: F401
    except ImportError:
        return False, 'pywebview não está instalado'
    return True, 'pywebview'


def _is_local_host(hostname: str) -> bool:
    host = (hostname or '').strip('[]').lower()
    if not host or host in {'localhost', '0.0.0.0', '::'} or host.endswith('.local'):
        return True
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    return address.is_private or address.is_loopback


def normalize_url(value: str) -> str:
    """Aceita ``host:porta``, ``http://...`` e ``ws(s)://...``."""
    raw = (value or '').strip()
    if not raw:
        raise ValueError('URL vazia')

    if not raw.startswith(('http://', 'https://', 'ws://', 'wss://')):
        host = raw.split('/', 1)[0]
        if host.startswith('[') and ']' in host:
            hostname = host[1:host.index(']')]
        else:
            hostname = host.split(':', 1)[0]
        raw = ('http://' if _is_local_host(hostname) else 'https://') + raw

    if raw.startswith('ws://'):
        raw = 'http://' + raw[len('ws://'):]
    elif raw.startswith('wss://'):
        raw = 'https://' + raw[len('wss://'):]
    return raw.rstrip('/')


def default_log_path() -> Path:
    """Log do servidor local (dentro de DATA_DIR, que é ignorado pelo git)."""
    data_dir = Path(os.environ.get('DATA_DIR') or 'data').expanduser()
    if not data_dir.is_absolute():
        data_dir = PROJECT_ROOT / data_dir
    return data_dir / 'desktop-server.log'


def _socket_family(host: str) -> int:
    return socket.AF_INET6 if ':' in (host or '') else socket.AF_INET


def port_available(host: str, port: int) -> bool:
    """True se dá para escutar em host:port agora."""
    if not 1 <= int(port) <= 65535:
        return False
    try:
        with socket.socket(_socket_family(host), socket.SOCK_STREAM) as sock:
            sock.bind((host, int(port)))
    except OSError:
        return False
    return True


def resolve_port(host: str, requested: int) -> tuple[int, bool]:
    """Usa a porta pedida ou escolhe uma livre; devolve (porta, trocou?)."""
    if requested:
        if port_available(host, requested):
            return requested, False
        print(
            f'Porta {requested} ocupada em {host}; escolhendo uma porta livre.',
            file=sys.stderr,
        )
    with socket.socket(_socket_family(host), socket.SOCK_STREAM) as sock:
        sock.bind((host, 0))
        return int(sock.getsockname()[1]), bool(requested)


def window_host(bind_host: str) -> str:
    """Endereço que a janela usa para falar com um servidor escutando em bind_host."""
    host = (bind_host or '').strip() or DEFAULT_HOST
    if host in ('0.0.0.0', '*'):
        return '127.0.0.1'
    if host in ('::', '[::]'):
        return '[::1]'
    if ':' in host and not host.startswith('['):
        return f'[{host}]'
    return host


def build_server_env(
    host: str,
    port: int,
    *,
    base: dict | None = None,
    extra: dict | None = None,
) -> dict:
    """Ambiente do servidor local, sem alterar o processo da janela."""
    env = dict(os.environ if base is None else base)
    env['HOST'] = str(host)
    env['PORT'] = str(port)
    # A janela fala HTTP em loopback; cookie Secure não seria enviado.
    env['SECURE_COOKIES'] = 'false'
    # Facilita o primeiro cadastro no desktop. Quem define explicitamente
    # EMAIL_VERIFICATION_REQUIRED=true continua com a verificação ligada.
    env.setdefault('EMAIL_VERIFICATION_REQUIRED', 'false')
    env.setdefault('TRUST_PROXY_HEADERS', 'false')
    env.setdefault('PYTHONUNBUFFERED', '1')
    if extra:
        env.update({str(key): str(value) for key, value in extra.items()})
    return env


def start_server(
    host: str,
    port: int,
    log_path: Path | None,
    *,
    extra_env: dict | None = None,
):
    """Sobe ``app.py`` como subprocesso; devolve (processo, arquivo de log)."""
    log_file = None
    stdout = subprocess.DEVNULL
    if log_path is not None:
        log_path = Path(log_path)
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_file = open(log_path, 'w', encoding='utf-8', buffering=1)
        stdout = log_file

    kwargs = {
        'cwd': str(PROJECT_ROOT),
        'env': build_server_env(host, port, extra=extra_env),
        'stdin': subprocess.DEVNULL,
        'stdout': stdout,
        'stderr': subprocess.STDOUT,
    }
    if os.name == 'nt':
        kwargs['creationflags'] = getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0)
    else:
        kwargs['start_new_session'] = True

    try:
        proc = subprocess.Popen([sys.executable, str(APP_ENTRY)], **kwargs)
    except Exception:
        if log_file is not None:
            log_file.close()
        raise
    return proc, log_file


def stop_server(proc, *, timeout: float = 6.0) -> None:
    """Encerra o servidor local, matando o grupo se ele não sair sozinho."""
    if proc is None or proc.poll() is not None:
        return

    try:
        if os.name != 'nt':
            os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
        else:
            proc.terminate()
    except (OSError, ProcessLookupError):
        try:
            proc.terminate()
        except OSError:
            pass

    try:
        proc.wait(timeout=timeout)
        return
    except subprocess.TimeoutExpired:
        pass

    try:
        if os.name != 'nt':
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        else:
            proc.kill()
    except (OSError, ProcessLookupError):
        try:
            proc.kill()
        except OSError:
            pass
    try:
        proc.wait(timeout=3)
    except subprocess.TimeoutExpired:
        pass


def wait_for_server(url: str, proc, *, timeout: float = STARTUP_TIMEOUT) -> None:
    """Espera o servidor responder ou encerrar, com mensagem útil no erro."""
    deadline = time.monotonic() + timeout
    last_error = None
    target = url.rstrip('/') + '/'

    while time.monotonic() < deadline:
        code = proc.poll() if proc is not None else None
        if code is not None:
            raise RuntimeError(
                f'o servidor local encerrou durante a inicialização (código {code})'
            )
        try:
            with _HTTP_OPENER.open(target, timeout=2) as response:
                if response.status < 500:
                    return
                last_error = f'HTTP {response.status}'
        except (urllib.error.URLError, http.client.HTTPException, OSError) as exc:
            last_error = exc
        time.sleep(POLL_INTERVAL)

    raise RuntimeError(
        f'o servidor local não respondeu em {timeout:.0f}s ({last_error})'
    )


def read_log_tail(log_path: Path | None, lines: int = 40) -> str:
    if log_path is None:
        return ''
    try:
        with open(log_path, 'r', encoding='utf-8', errors='replace') as handle:
            data = handle.readlines()
    except OSError:
        return ''
    return ''.join(data[-lines:]).rstrip()


def open_window(
    url: str,
    *,
    width: int = DEFAULT_WIDTH,
    height: int = DEFAULT_HEIGHT,
    fullscreen: bool = False,
    debug: bool = False,
) -> None:
    """Cria a janela nativa e bloqueia até ela fechar."""
    import webview

    kwargs = {
        'width': width,
        'height': height,
        'min_size': (900, 600),
        'resizable': True,
        'fullscreen': fullscreen,
        'text_select': True,
        'background_color': '#07060f',
    }
    try:
        window = webview.create_window(APP_TITLE, url, **kwargs)
    except TypeError as exc:
        # Compatibilidade com pywebview antigo (sem background_color).
        if 'background_color' not in str(exc):
            raise
        kwargs.pop('background_color', None)
        window = webview.create_window(APP_TITLE, url, **kwargs)

    if window is None:
        raise RuntimeError('não foi possível criar a janela')

    start_kwargs = {
        'debug': debug,
        # Mantém cookies/sessão entre aberturas do app.
        'private_mode': False,
    }
    if ICON_PATH.is_file():
        start_kwargs['icon'] = str(ICON_PATH)
    try:
        webview.start(**start_kwargs)
    except TypeError as exc:
        if 'icon' not in str(exc):
            raise
        start_kwargs.pop('icon', None)
        webview.start(**start_kwargs)


def _parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description='Abre o Twilight Battle numa janela nativa (pywebview).',
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument(
        '--url',
        help='Abre uma instância já em execução (ex.: https://game.opentty.fun) '
             'em vez de subir um servidor local.',
    )
    parser.add_argument(
        '--host',
        default=DEFAULT_HOST,
        help='Interface do servidor local. Use 0.0.0.0 para expor na rede local.',
    )
    parser.add_argument(
        '--port',
        type=int,
        default=DEFAULT_PORT,
        help='Porta do servidor local (0 = escolhe uma livre).',
    )
    parser.add_argument('--width', type=int, default=DEFAULT_WIDTH, help='Largura da janela.')
    parser.add_argument('--height', type=int, default=DEFAULT_HEIGHT, help='Altura da janela.')
    parser.add_argument('--fullscreen', action='store_true', help='Abre em tela cheia.')
    parser.add_argument('--debug', action='store_true', help='Abre o inspetor do webview.')
    parser.add_argument(
        '--log',
        help=f'Log do servidor local (padrão: {default_log_path()}).',
    )
    parser.add_argument('--no-log', action='store_true', help='Não grava log do servidor.')
    return parser.parse_args(argv)


def main(argv=None) -> int:
    args = _parse_args(argv)

    ok, detail = gui_available()
    if not ok:
        print(f'App desktop indisponível: {detail}.', file=sys.stderr)
        print('Instale com: pip install -r requirements-desktop.txt', file=sys.stderr)
        print('No Linux, o pacote já inclui o backend Qt/WebEngine.', file=sys.stderr)
        return 2

    proc = None
    log_file = None
    log_path = None
    url = ''

    def cleanup():
        nonlocal log_file
        stop_server(proc)
        if log_file is not None:
            try:
                log_file.close()
            except OSError:
                pass
            log_file = None

    def handle_signal(signum, _frame):
        cleanup()
        os._exit(128 + signum)

    try:
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                signal.signal(sig, handle_signal)
            except (ValueError, OSError):
                pass

        if args.url:
            url = normalize_url(args.url)
            print(f'{APP_TITLE} — abrindo {url}')
        else:
            host = (args.host or DEFAULT_HOST).strip()
            port, changed = resolve_port(host, args.port)
            url = f'http://{window_host(host)}:{port}'
            log_path = None if args.no_log else (
                Path(args.log).expanduser() if args.log else default_log_path()
            )

            print(f'{APP_TITLE} — servidor local em {url}')
            if changed and args.port:
                print(f'Dica: use --port {port} para fixar esta porta.')
            if log_path is not None:
                print(f'Log do servidor: {log_path}')

            proc, log_file = start_server(host, port, log_path)
            try:
                wait_for_server(url, proc)
            except Exception as exc:
                print(f'Erro ao iniciar o servidor local: {exc}', file=sys.stderr)
                tail = read_log_tail(log_path)
                if tail:
                    print('\n--- log do servidor ---', file=sys.stderr)
                    print(tail, file=sys.stderr)
                return 1

        open_window(
            url,
            width=args.width,
            height=args.height,
            fullscreen=args.fullscreen,
            debug=args.debug,
        )
        return 0
    except KeyboardInterrupt:
        return 130
    except Exception as exc:
        print(f'Não foi possível abrir o app: {exc}', file=sys.stderr)
        return 1
    finally:
        cleanup()


if __name__ == '__main__':
    raise SystemExit(main())
