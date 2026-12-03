"""Testes do entrypoint desktop (sem abrir janela)."""
import socket
import subprocess
import sys
import urllib.request

import pytest

import desktop


def test_normalize_url_defaults_and_schemes():
    assert desktop.normalize_url('localhost:5000') == 'http://localhost:5000'
    assert desktop.normalize_url('127.0.0.1:8000/') == 'http://127.0.0.1:8000'
    assert desktop.normalize_url('game.opentty.fun') == 'https://game.opentty.fun'
    assert desktop.normalize_url('https://game.opentty.fun/') == 'https://game.opentty.fun'
    assert desktop.normalize_url('wss://example.com/socket') == 'https://example.com/socket'
    assert desktop.normalize_url('192.168.0.10:5000') == 'http://192.168.0.10:5000'


def test_normalize_url_rejects_empty():
    with pytest.raises(ValueError):
        desktop.normalize_url('   ')


def test_window_host_maps_wildcards():
    assert desktop.window_host('127.0.0.1') == '127.0.0.1'
    assert desktop.window_host('0.0.0.0') == '127.0.0.1'
    assert desktop.window_host('::') == '[::1]'
    assert desktop.window_host('::1') == '[::1]'


def test_server_env_forces_loopback_defaults():
    env = desktop.build_server_env(
        '127.0.0.1',
        5123,
        base={'SECURE_COOKIES': 'true', 'EMAIL_VERIFICATION_REQUIRED': 'true'},
    )
    assert env['HOST'] == '127.0.0.1'
    assert env['PORT'] == '5123'
    assert env['SECURE_COOKIES'] == 'false'
    # Variável definida explicitamente pelo usuário é preservada.
    assert env['EMAIL_VERIFICATION_REQUIRED'] == 'true'
    assert env['TRUST_PROXY_HEADERS'] == 'false'


def test_server_env_enables_local_registration_by_default():
    env = desktop.build_server_env('127.0.0.1', 5000, base={})
    assert env['EMAIL_VERIFICATION_REQUIRED'] == 'false'
    assert env['PYTHONUNBUFFERED'] == '1'


def test_resolve_port_falls_back_when_busy():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(('127.0.0.1', 0))
        sock.listen(1)
        busy = sock.getsockname()[1]

        port, changed = desktop.resolve_port('127.0.0.1', busy)

    assert changed is True
    assert port != busy
    assert 1 <= port <= 65535


def test_resolve_port_keeps_free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(('127.0.0.1', 0))
        free = sock.getsockname()[1]

    port, changed = desktop.resolve_port('127.0.0.1', free)

    assert port == free
    assert changed is False


def test_default_log_path_uses_data_dir(monkeypatch, tmp_path):
    monkeypatch.setenv('DATA_DIR', str(tmp_path / 'dados'))
    assert desktop.default_log_path() == tmp_path / 'dados' / 'desktop-server.log'


def test_wait_for_server_detects_early_exit():
    proc = subprocess.Popen([sys.executable, '-c', 'pass'])
    proc.wait(timeout=10)

    with pytest.raises(RuntimeError, match='encerrou'):
        desktop.wait_for_server('http://127.0.0.1:9', proc, timeout=0.5)


def test_local_server_starts_and_serves(tmp_path):
    port, _ = desktop.resolve_port('127.0.0.1', 0)
    url = f'http://127.0.0.1:{port}'
    log_path = tmp_path / 'server.log'
    data_dir = tmp_path / 'data'

    proc, log_file = desktop.start_server(
        '127.0.0.1',
        port,
        log_path,
        extra_env={
            'DATA_DIR': str(data_dir),
            'DATABASE_URL': '',
            'DATABASE_PATH': str(data_dir / 'database.db'),
            'DISABLE_REAPER': '1',
            'SECRET_KEY': 'test-secret-key',
            'JWT_SECRET': 'test-jwt-secret',
        },
    )
    try:
        desktop.wait_for_server(url, proc, timeout=30)
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(
            url + '/', timeout=5
        ) as response:
            assert response.status == 200
    finally:
        desktop.stop_server(proc)
        if log_file is not None:
            log_file.close()

    assert proc.poll() is not None, desktop.read_log_tail(log_path)
