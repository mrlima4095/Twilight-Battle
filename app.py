"""
Ponto de entrada do Twilight Battle.

Gunicorn/Coolify:  app:app
Local:             python app.py
Desktop:           python app.py --app  (ou python desktop.py)
"""
import os
import sys

from twilight import create_app
from twilight.extensions import socketio

# Mesmo estilo do --app do Lucy Device Bridge. Precisa vir antes do
# create_app() para não iniciar o jogo duas vezes (aqui e no subprocesso).
if __name__ == '__main__' and '--app' in sys.argv[1:]:
    from desktop import main as desktop_main

    raise SystemExit(desktop_main([arg for arg in sys.argv[1:] if arg != '--app']))

app = create_app()

if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5000))
    # Padrão 0.0.0.0 para Docker/Coolify; o app desktop usa HOST=127.0.0.1.
    host = os.environ.get('HOST', '0.0.0.0')
    # async_mode=gevent: não repassar opções do servidor Werkzeug (o
    # Flask-SocketIO as encaminha ao WSGIServer do gevent e quebra o handler).
    socketio.run(app, host=host, debug=False, port=port)
