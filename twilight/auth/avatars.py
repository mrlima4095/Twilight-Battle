"""Fotos de perfil: validação, armazenamento e URLs públicas.

A imagem enviada pelo usuário fica em ``meta_json`` como data URL (o projeto já
persiste metadados da conta lá, sem migração de schema). A foto da Lucy vem do
claim ``picture`` do OIDC e é sincronizada a cada login.
"""
from __future__ import annotations

import base64
import binascii
import re
from urllib.parse import quote, urlsplit

from twilight.auth.service import get_account, load_accounts

MAX_AVATAR_BYTES = 1024 * 1024  # 1 MB depois de decodificar

_DATA_URL_RE = re.compile(
    r'^data:image/(png|jpeg|jpg|webp|gif);base64,([A-Za-z0-9+/=]+)$',
    re.IGNORECASE,
)


def normalize_url(value) -> str:
    """Aceita só http(s) absoluto — nunca javascript:, data: ou relative."""
    text = str(value or '').strip()
    if not text or len(text) > 500 or any(ord(ch) < 32 for ch in text):
        return ''
    parts = urlsplit(text)
    if parts.scheme.lower() not in ('http', 'https') or not parts.netloc:
        return ''
    return text


def parse_data_url(value):
    """Devolve ``(mime, bytes)`` para uma imagem válida, ou ``None``."""
    match = _DATA_URL_RE.fullmatch(str(value or '').strip())
    if not match:
        return None
    declared = 'image/' + match.group(1).lower()
    try:
        raw = base64.b64decode(match.group(2), validate=True)
    except (binascii.Error, ValueError):
        return None
    if not raw or len(raw) > MAX_AVATAR_BYTES:
        return None

    if raw.startswith(b'\x89PNG\r\n\x1a\n'):
        detected = 'image/png'
    elif raw.startswith(b'\xff\xd8\xff'):
        detected = 'image/jpeg'
    elif raw.startswith((b'GIF87a', b'GIF89a')):
        detected = 'image/gif'
    elif raw.startswith(b'RIFF') and raw[8:12] == b'WEBP':
        detected = 'image/webp'
    else:
        return None

    expected = 'image/jpeg' if declared == 'image/jpg' else declared
    if expected != detected:
        return None
    return detected, raw


def clean_data_url(value) -> str:
    """Recodifica a imagem com o MIME detectado (dropa lixo no data URL)."""
    parsed = parse_data_url(value)
    if not parsed:
        return ''
    mime, raw = parsed
    payload = base64.b64encode(raw).decode('ascii')
    return f'data:{mime};base64,{payload}'


def public_url(username, account=None) -> str:
    """URL que o front usa no ``<img>`` (curta para uploads, externa na Lucy)."""
    account = account if account is not None else get_account(username)
    if not account:
        return ''

    external = normalize_url(account.get('avatar_url'))
    if external:
        return external

    if account.get('avatar_data'):
        name = quote(str(username or '?'), safe='')
        stamp = quote(str(account.get('avatar_updated_at') or ''), safe='')
        suffix = f'?v={stamp}' if stamp else ''
        return f'/api/avatar/{name}{suffix}'
    return ''


def avatar_info(username, account=None) -> dict:
    """Campos enviados ao front; nunca devolve o base64 da imagem."""
    account = account if account is not None else (get_account(username) or {})
    source = account.get('avatar_source') or ''
    if not source and account.get('auth_provider') == 'lucy':
        source = 'lucy'
    if not source and account.get('avatar_data'):
        source = 'upload'
    if not source and account.get('avatar_url'):
        source = 'url'
    return {
        'url': public_url(username, account),
        'source': source,
        'editable': account.get('auth_provider') != 'lucy',
    }


def collect(usernames=None) -> dict:
    """Mapa ``username -> url`` para os avatares existentes."""
    if usernames is None:
        accounts = load_accounts()
    else:
        accounts = {}
        for raw in usernames:
            name = str(raw or '').strip()
            if name:
                account = get_account(name)
                if account:
                    accounts[name.lower()] = account

    result = {}
    for name, account in accounts.items():
        url = public_url(name, account)
        if url:
            result[str(name).strip().lower()] = url
    return result
