"""API de provedores LLM do jogador."""
from __future__ import annotations

from flask import Blueprint, jsonify, request

from twilight.auth.service import get_current_user
from twilight.game.llm import LLMError, fetch_models
from twilight.storage.llm import (
    all_models,
    delete_provider,
    get_provider,
    list_providers,
    public_provider,
    save_provider,
)

bp = Blueprint('llm', __name__)


def _auth():
    username = get_current_user()
    if not username:
        return None, (jsonify({'success': False, 'message': 'Não autenticado'}), 401)
    return username, None


@bp.route('/api/llm/providers')
def providers_list():
    username, err = _auth()
    if err:
        return err
    return jsonify({
        'success': True,
        'providers': [public_provider(p) for p in list_providers(username)],
    })


@bp.route('/api/llm/providers', methods=['POST'])
def providers_save():
    username, err = _auth()
    if err:
        return err
    data = request.json or {}
    provider_id = data.get('id') or None
    if provider_id:
        provider_id = str(provider_id)
    try:
        provider = save_provider(username, data, provider_id)
    except ValueError as exc:
        return jsonify({'success': False, 'message': str(exc)}), 400
    except LookupError as exc:
        return jsonify({'success': False, 'message': str(exc)}), 404
    return jsonify({
        'success': True,
        'provider': public_provider(provider),
        'providers': [public_provider(p) for p in list_providers(username)],
    })


@bp.route('/api/llm/providers/<provider_id>', methods=['DELETE'])
def providers_delete(provider_id):
    username, err = _auth()
    if err:
        return err
    if not delete_provider(username, provider_id):
        return jsonify({'success': False, 'message': 'Provedor não encontrado'}), 404
    return jsonify({
        'success': True,
        'providers': [public_provider(p) for p in list_providers(username)],
    })


@bp.route('/api/llm/providers/<provider_id>/models', methods=['POST'])
def providers_models(provider_id):
    """Busca modelos no provedor e já salva a lista retornada."""
    username, err = _auth()
    if err:
        return err
    provider = get_provider(username, provider_id)
    if not provider:
        return jsonify({'success': False, 'message': 'Provedor não encontrado'}), 404
    try:
        models = fetch_models(provider)
    except LLMError as exc:
        return jsonify({'success': False, 'message': str(exc)}), 502
    provider = save_provider(username, {'models': models}, provider_id)
    return jsonify({'success': True, 'provider': public_provider(provider)})


@bp.route('/api/llm/models')
def models_list():
    """Modelos disponíveis para configurar os bots da sala."""
    username, err = _auth()
    if err:
        return err
    return jsonify({'success': True, 'models': all_models(username)})
