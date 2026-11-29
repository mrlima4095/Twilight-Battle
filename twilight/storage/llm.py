"""Provedores LLM configurados por conta.

Guardamos junto do ``meta_json`` da conta (mesmo mecanismo das preferências de sala),
o que evita migrar schema e funciona igual em SQLite e PostgreSQL.
"""
from __future__ import annotations

import uuid

from twilight.storage.db import get_account, update_account

_META_KEY = 'llm_providers'
_KINDS = ('openai', 'anthropic')


def _all_providers(username: str) -> list[dict]:
    account = get_account(username) or {}
    rows = account.get(_META_KEY)
    if not isinstance(rows, list):
        return []
    return [row for row in rows if isinstance(row, dict)]


def list_providers(username: str) -> list[dict]:
    return list(_all_providers(username))


def get_provider(username: str, provider_id: str) -> dict | None:
    return next(
        (p for p in _all_providers(username) if p.get('id') == provider_id), None
    )


def normalize_provider(data: dict, existing: dict | None = None) -> dict:
    """Valida e monta o registro persistido (api_key nunca é mascarada aqui)."""
    base = dict(existing or {})
    name = str(data.get('name') or base.get('name') or '').strip()[:60]
    kind = str(data.get('kind') or base.get('kind') or 'openai').strip().lower()
    base_url = str(data.get('base_url') or base.get('base_url') or '').strip()[:300]
    raw_key = data.get('api_key')
    # api_key vazia no formulário = manter a atual.
    api_key = str(raw_key).strip()[:500] if raw_key not in (None, '') else str(base.get('api_key') or '')
    models_raw = data.get('models')
    if models_raw is None:
        models = list(base.get('models') or [])
    elif isinstance(models_raw, str):
        models = [m.strip() for m in models_raw.replace('\n', ',').split(',') if m.strip()]
    elif isinstance(models_raw, list):
        models = [str(m).strip() for m in models_raw if str(m).strip()]
    else:
        models = []
    models = list(dict.fromkeys(models))[:100]

    if not name:
        raise ValueError('Informe um nome para o provedor')
    if kind not in _KINDS:
        raise ValueError('Tipo de provedor inválido')
    if not base_url:
        base_url = 'https://api.anthropic.com' if kind == 'anthropic' else 'https://api.openai.com'

    result = dict(base)
    result.update({
        'id': str(base.get('id') or uuid.uuid4().hex[:12]),
        'name': name,
        'kind': kind,
        'base_url': base_url,
        'api_key': api_key,
        'models': models,
    })
    return result


def save_provider(username: str, data: dict, provider_id: str | None = None) -> dict:
    rows = _all_providers(username)
    existing = None
    if provider_id:
        existing = next((p for p in rows if p.get('id') == provider_id), None)
        if existing is None:
            raise LookupError('Provedor não encontrado')
    provider = normalize_provider(data, existing)
    rows = [p for p in rows if p.get('id') != provider['id']]
    rows.append(provider)
    if not update_account(username, {_META_KEY: rows}):
        raise LookupError('Conta não encontrada')
    return provider


def delete_provider(username: str, provider_id: str) -> bool:
    rows = _all_providers(username)
    remaining = [p for p in rows if p.get('id') != provider_id]
    if len(remaining) == len(rows):
        return False
    return bool(update_account(username, {_META_KEY: remaining}))


def public_provider(provider: dict) -> dict:
    """Nunca expõe a chave completa na API/UI."""
    key = str(provider.get('api_key') or '')
    masked = (key[:6] + '…' + key[-4:]) if len(key) > 12 else ('••••' if key else '')
    return {
        'id': provider.get('id'),
        'name': provider.get('name'),
        'kind': provider.get('kind'),
        'base_url': provider.get('base_url'),
        'api_key_masked': masked,
        'models': list(provider.get('models') or []),
    }


def all_models(username: str) -> list[dict]:
    """Opções para o seletor de modelo nos bots da sala."""
    options: list[dict] = []
    for provider in _all_providers(username):
        for model in provider.get('models') or []:
            options.append({
                'provider_id': provider.get('id'),
                'provider_name': provider.get('name'),
                'kind': provider.get('kind'),
                'model': model,
                'label': f"{provider.get('name')} · {model}",
            })
    return options
