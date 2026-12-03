# App desktop (pywebview)

O `desktop.py` abre o Twilight Battle numa janela nativa, no estilo do modo
`--app` do Lucy Device Bridge. Ele sobe um servidor local em `127.0.0.1` e
aponta a janela para ele; ao fechar a janela, o servidor é encerrado. O modo
web/Docker continua igual (`app.py`/Gunicorn).

## Instalação

```bash
python -m venv .venv
. .venv/bin/activate
pip install -r requirements-desktop.txt
```

O `requirements-desktop.txt` inclui o `requirements.txt` do jogo e, no Linux,
instala o backend Qt (`PyQt6` + `QtWebEngine`). No Windows e no macOS o
pywebview usa o WebView2/WKWebView nativo do sistema.

Se o ambiente do jogo já está funcionando (`.venv` com Flask/SocketIO/gevent),
não precisa reinstalar tudo: instale só a janela.

```bash
# Linux
pip install "pywebview[qt]==6.2.1"
# Windows/macOS
pip install "pywebview==6.2.1"
```

Se preferir o backend GTK no Linux, instale o pywebview sem o extra Qt e
garanta o WebKitGTK do sistema:

```bash
# Exemplo Debian/Ubuntu (o nome do pacote varia por distro/versão)
sudo apt install python3-gi gir1.2-webkit2-4.1
pip install pywebview
```

O app precisa de sessão gráfica (X11/Wayland). Em servidor headless, use o
modo web normal.

## Uso

Com o servidor local embutido:

```bash
python desktop.py
# equivalente ao estilo do Lucy:
python app.py --app
```

Abrindo uma instância que já está rodando:

```bash
python desktop.py --url https://game.opentty.fun
```

Opções úteis:

```bash
python desktop.py --port 5050          # fixa a porta local
python desktop.py --port 0             # escolhe qualquer porta livre
python desktop.py --host 0.0.0.0       # expõe o servidor na rede local
python desktop.py --width 1440 --height 900
python desktop.py --fullscreen
python desktop.py --debug              # inspetor do webview
python desktop.py --log /tmp/twilight.log
python desktop.py --no-log
```

Por padrão a porta é `5000`; se estiver ocupada, o app escolhe outra livre e
mostra a porta usada. Use `--port <porta>` para fixar.

## O que o modo local ajusta

O servidor embutido roda como subprocesso do `app.py` com:

- `HOST=127.0.0.1` (a janela não fica exposta na rede sem `--host`);
- `PORT=<porta escolhida>`;
- `SECURE_COOKIES=false`, porque a janela fala HTTP em loopback;
- `EMAIL_VERIFICATION_REQUIRED=false` **se você não tiver definido** essa
  variável, para facilitar o primeiro cadastro local. Defina
  `EMAIL_VERIFICATION_REQUIRED=true` no ambiente para manter a verificação;
- `TRUST_PROXY_HEADERS=false`, a menos que você defina o contrário.

O log do servidor local fica em `data/desktop-server.log` (ignorado pelo git).
Cookies e sessão são persistidos entre aberturas (`private_mode=False`).

As demais variáveis de ambiente (`DATABASE_URL`, `AUTH_MODE`, SMTP etc.) são
herdadas normalmente. Se você usa um banco de produção no ambiente, o app
desktop também vai usá-lo — para testes locais, aponte `DATABASE_PATH` ou
`DATA_DIR` para uma pasta separada.

## Atalho no Linux

Exemplo de `~/.local/share/applications/twilight-battle.desktop` (ajuste os
caminhos):

```ini
[Desktop Entry]
Type=Application
Name=Twilight Battle
Comment=Abrir o Twilight Battle numa janela nativa
Exec=/home/SEU_USUARIO/Twilight-Battle/.venv/bin/python /home/SEU_USUARIO/Twilight-Battle/desktop.py
Path=/home/SEU_USUARIO/Twilight-Battle
Icon=/home/SEU_USUARIO/Twilight-Battle/static/icons/icon-512.png
Terminal=false
Categories=Game;
```

## Solução de problemas

- **`pywebview não está instalado`**: rode
  `pip install -r requirements-desktop.txt` no mesmo Python usado para o
  `desktop.py`.
- **A janela não abre / erro de backend no Linux**: confirme que há sessão
  gráfica e que o Qt/WebEngine está instalado. Em ambientes sem display, use o
  navegador (`python app.py`). Se o Qt reclamar de `libxcb-cursor0`, instale o
  pacote do sistema correspondente.
- **Login não persiste**: o app usa `private_mode=False`; confirme que o
  diretório de dados do pywebview tem permissão de escrita.
- **Porta ocupada**: o app tenta outra automaticamente; veja a mensagem no
  terminal ou fixe com `--port`.
- **Servidor não sobe**: veja as últimas linhas de `data/desktop-server.log`
  (ou rode com `--log` em outro caminho).
