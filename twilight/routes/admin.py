"""Painel e APIs administrativas."""
import os
import random
import time
import uuid

from flask import Blueprint, jsonify, redirect, render_template, request

from twilight.auth import avatars as avatar_utils
from twilight.auth import email_verification
from twilight.auth.admin import admin_required, is_admin, is_super_admin
from twilight.auth.service import (
    clear_user_game,
    delete_account,
    get_account,
    is_account_active,
    load_accounts,
    login_required,
    update_account,
)
from twilight.cards.definitions import CARDS
from twilight.config import now_sp_iso
from twilight.mailer import send_admin_email
from twilight.extensions import socketio
from twilight.game.session import close_game
from twilight.state import games
from twilight.storage.story_saves import get_user_save_file
from twilight.game.chat import broadcast_system_message

bp = Blueprint('admin', __name__)


def _emit_admin_private(game, target_username, payload):
    """Avisa só o jogador-alvo (sem chat e sem broadcast da sala)."""
    try:
        sid = game.get_socket_id(target_username) if hasattr(game, 'get_socket_id') else None
        if not sid:
            for s, u in (getattr(game, 'socket_to_username', {}) or {}).items():
                if u == target_username:
                    sid = s
                    break
        if sid:
            socketio.emit('admin_action', payload, room=sid)
    except Exception:
        pass


def _resolve_card(card_id):
    """Aceita ID canônico ou nome amigável de carta (como em 'dar carta')."""
    card_id = str(card_id or '').strip()
    if card_id in CARDS:
        return card_id, CARDS[card_id]
    for cid, info in CARDS.items():
        if info['name'].lower() == card_id.lower():
            return cid, info
    return None, None


def _new_card_instance(card_info):
    """Cópia independente com instance_id novo, igual à criação do deck."""
    card = card_info.copy()
    card['instance_id'] = str(uuid.uuid4())[:8]
    return card


def _deck_index(deck, position, *, insert=False):
    """
    Converte posição visível (1 = próxima carta) para índice real da lista.

    O motor compra com deck.pop(), então a próxima carta é o último elemento.
    Para inserir antes de uma posição, usa-se o índice seguinte.
    """
    position = int(position)
    if not 1 <= position <= len(deck) + (1 if insert else 0):
        raise ValueError(f'Posição inválida: {position}')
    return len(deck) - position + (1 if insert else 0)


@bp.route('/admin')
@login_required
def admin_panel(username):
    """Painel administrativo web"""
    if not is_admin(username):
        return redirect('/')
    account = get_account(username) or {}
    return render_template(
        'security/admin.html',
        username=username,
        is_super=is_super_admin(username),
        avatar_url=avatar_utils.public_url(username, account),
    )

def _account_summary(uname, data):
    """Dados públicos de uma conta para o painel (nunca expõe senha/token)."""
    current_game = data.get('current_game')
    game_info = None
    if current_game and current_game in games:
        game = games[current_game]
        if uname in game.player_data:
            player = game.player_data[uname]
            game_info = {
                'game_id': current_game,
                'started': game.started,
                'is_dead': player.get('dead', False),
                'life': player.get('life', 0),
                'hand_count': len(player.get('hand', [])),
            }

    return {
        'username': uname,
        'created_at': data.get('created_at', 'Desconhecido'),
        'admin_level': data.get('admin_level', 0),
        'current_game': current_game,
        'game_info': game_info,
        'email': data.get('email') or data.get('oidc_email') or '',
        'email_verified': bool(data.get('email_verified', False)),
        'auth_provider': data.get('auth_provider') or 'internal',
        'oidc_sub': data.get('oidc_sub') or '',
        'oidc_issuer': data.get('oidc_issuer') or '',
        'active': is_account_active(data),
        'account_status': data.get('account_status') or ('active' if is_account_active(data) else 'disabled'),
        'deactivated_at': data.get('deactivated_at') or '',
    }


@bp.route('/api/admin/users')
@admin_required
def api_admin_users(username):
    """Lista todos os usuários cadastrados"""
    accounts = load_accounts()
    users = []
    for uname, data in accounts.items():
        users.append(_account_summary(uname, data))
    return jsonify({'success': True, 'users': users})


@bp.route('/api/admin/user/<target_username>', methods=['GET'])
@admin_required
def api_admin_user_detail(admin_username, target_username):
    """Detalhes de uma conta (inclui vínculo Lucy), sem dados sensíveis."""
    account = get_account(target_username)
    if not account:
        return jsonify({'success': False, 'message': 'Usuário não encontrado'}), 404
    return jsonify({'success': True, 'user': _account_summary(target_username, account)})


@bp.route('/api/admin/user/<target_username>/status', methods=['PUT'])
@admin_required
def api_admin_set_user_status(admin_username, target_username):
    """Ativa/desativa uma conta. Conta desativada não consegue entrar nem usar JWT antigo."""
    if not is_super_admin(admin_username):
        return jsonify({'success': False, 'message': 'Apenas super admin pode alterar status'}), 403
    if target_username == admin_username:
        return jsonify({'success': False, 'message': 'Não pode alterar a si mesmo'}), 400

    data = request.json or {}
    active = data.get('active')
    if not isinstance(active, bool):
        status = str(data.get('status') or '').strip().lower()
        if status not in ('active', 'disabled'):
            return jsonify({'success': False, 'message': 'Status inválido (active/disabled)'}), 400
        active = status == 'active'

    account = get_account(target_username)
    if not account:
        return jsonify({'success': False, 'message': 'Usuário não encontrado'}), 404

    updates = {
        'active': active,
        'account_status': 'active' if active else 'disabled',
    }
    if active:
        updates['deactivated_at'] = None
        updates['deactivated_by'] = None
    else:
        updates['deactivated_at'] = now_sp_iso()
        updates['deactivated_by'] = admin_username
        # Remove da partida e derruba a sessão atual imediatamente.
        game_id = account.get('current_game')
        if game_id and game_id in games:
            game = games[game_id]
            if target_username in game.player_data:
                game.remove_player(target_username)
            sid = game.get_socket_id(target_username)
            if sid:
                socketio.emit(
                    'force_redirect',
                    {'message': 'Sua conta foi desativada por um administrador.', 'url': '/'},
                    room=sid,
                )
        clear_user_game(target_username)

    update_account(target_username, updates)
    return jsonify({
        'success': True,
        'message': f'Conta de {target_username} '
                   + ('ativada' if active else 'desativada'),
        'active': active,
    })


@bp.route('/api/admin/user/<target_username>/email', methods=['POST'])
@admin_required
def api_admin_send_user_email(admin_username, target_username):
    """Envia email direto ao usuário com remetente admin@game.opentty.fun."""
    if not is_admin(admin_username):
        return jsonify({'success': False, 'message': 'Acesso negado'}), 403

    account = get_account(target_username)
    if not account:
        return jsonify({'success': False, 'message': 'Usuário não encontrado'}), 404

    data = request.json or {}
    to = email_verification.normalize_email(data.get('to') or account.get('email')
                                            or account.get('oidc_email'))
    if not email_verification.valid_email(to):
        return jsonify({'success': False, 'message': 'Email inválido'}), 400

    subject = str(data.get('subject') or '').strip()[:200]
    body = str(data.get('body') or '').strip()[:8000]
    if not subject or not body:
        return jsonify({'success': False, 'message': 'Assunto e mensagem são obrigatórios'}), 400

    if not send_admin_email(to, subject, body):
        return jsonify({
            'success': False,
            'message': 'Envio indisponível (SMTP não configurado ou falha no envio)',
        }), 503

    return jsonify({'success': True, 'message': f'Email enviado para {to}'})

@bp.route('/api/admin/user/<target_username>', methods=['DELETE'])
@admin_required
def api_admin_delete_user(admin_username, target_username):
    """Deleta um usuário (super admin only)"""
    if not is_super_admin(admin_username):
        return jsonify({'success': False, 'message': 'Apenas super admin pode deletar usuários'}), 403
    
    if target_username == admin_username:
        return jsonify({'success': False, 'message': 'Não pode deletar a si mesmo'}), 400
    
    target_account = get_account(target_username)
    if not target_account:
        return jsonify({'success': False, 'message': 'Usuário não encontrado'}), 404

    # Remover usuário de qualquer jogo ativo
    game_id = target_account.get('current_game')
    if game_id and game_id in games:
        game = games[game_id]
        if target_username in game.player_data:
            game.remove_player(target_username)
    
    # Deletar arquivo de save se existir
    save_file = get_user_save_file(target_username)
    if os.path.exists(save_file):
        os.remove(save_file)
    
    delete_account(target_username)
    
    return jsonify({'success': True, 'message': f'Usuário {target_username} deletado'})

@bp.route('/api/admin/user/<target_username>/admin-level', methods=['PUT'])
@admin_required
def api_admin_set_level(admin_username, target_username):
    """Define nível de admin de um usuário (super admin only)"""
    if not is_super_admin(admin_username):
        return jsonify({'success': False, 'message': 'Apenas super admin pode definir níveis de admin'}), 403
    
    data = request.json
    level = data.get('level', 0)
    
    if not isinstance(level, int) or level < 0 or level > 5:
        return jsonify({'success': False, 'message': 'Nível inválido (0-5)'}), 400
    
    if not get_account(target_username):
        return jsonify({'success': False, 'message': 'Usuário não encontrado'}), 404

    update_account(target_username, {'admin_level': level})
    
    return jsonify({'success': True, 'message': f'Nível de admin de {target_username} alterado para {level}'})

@bp.route('/api/admin/games')
@admin_required
def api_admin_games(username):
    """Lista todos os jogos ativos"""
    games_list = []
    for game_id, game in games.items():
        players_info = []
        for p in game.players:
            if p in game.player_data:
                player = game.player_data[p]
                players_info.append({
                    'username': p,
                    'name': player.get('name', p),
                    'life': player.get('life', 0),
                    'dead': player.get('dead', False),
                    'hand_count': len(player.get('hand', []))
                })
        
        spectators = [uname for uname, data in game.player_data.items() if data.get('spectator', False)]
        
        games_list.append({
            'id': game_id,
            'creator': game.creator,
            'started': game.started,
            'players': players_info,
            'player_count': len(game.players),
            'max_players': game.max_players,
            'spectators': spectators,
            'time_of_day': game.time_of_day,
            'current_turn': game.players[game.current_turn] if game.players else None,
            'deck_count': len(game.deck),
            'graveyard_count': len(game.graveyard),
            'private': game.private,
            'modifiers': game.modifiers
        })
    
    return jsonify({'success': True, 'games': games_list})

@bp.route('/api/admin/game/<game_id>/force-end', methods=['POST'])
@admin_required
def api_admin_force_end(admin_username, game_id):
    """Força o fim de um jogo (admin apenas)"""
    if game_id not in games:
        return jsonify({'success': False, 'message': 'Jogo não encontrado'}), 404
    
    # Notificar todos os jogadores
    socketio.emit('game_force_ended', {
        'message': f'Admin {admin_username} encerrou o jogo',
        'admin': admin_username
    }, room=game_id)
    
    # Remove sala, chat, agendamentos e current_game de todos de uma vez.
    close_game(game_id, message=f'Admin {admin_username} encerrou o jogo')

    return jsonify({'success': True, 'message': f'Jogo {game_id} encerrado'})

def _visible_bases(game, cards, viewer_username, owner_username):
    """Bases como o visualizador pode vê-las (armadilhas disfarçadas)."""
    return [
        game.get_card_for_player(card, viewer_username, owner_username) if card else None
        for card in (cards or [])
    ]


def _game_state_for_player(game, username):
    """Monta o estado individual reenviado pelo evento 'game_state'."""
    current_turn_username = None
    if game.players and game.current_turn < len(game.players):
        current_turn_username = game.players[game.current_turn]

    state = {
        'game_id': game.game_id,
        'started': game.started,
        'time_of_day': game.time_of_day,
        'time_cycle': game.time_cycle,
        'current_turn': current_turn_username,
        'players': {},
        'deck_count': len(game.deck),
        'graveyard_count': len(game.graveyard),
        'current_player_dead': game.player_data[username].get('dead', False),
    }

    for uname in game.players:
        if uname not in game.player_data:
            continue
        p = game.player_data[uname]
        player_info = {
            'name': p['name'],
            'username': uname,
            'life': p['life'] if not p.get('dead', False) else 0,
            'gold': int(p.get('gold', 0) or 0),
            'attack_bases': _visible_bases(game, p['attack_bases'], username, uname),
            'defense_bases': _visible_bases(game, p['defense_bases'], username, uname),
            'talisman_count': len(p['talismans']),
            'runes': p.get('runes', 0),
            'dead': p.get('dead', False),
            'observer': p.get('observer', False),
        }
        if uname == username and not player_info.get('dead', False):
            player_info['hand'] = p['hand']
            player_info['equipment'] = p['equipment']
            player_info['talismans'] = p['talismans']
            player_info['flash_offers'] = game.get_flash_offers(uname)
        state['players'][uname] = player_info
    return state


def _broadcast_game_state(game):
    """Reenvia 'game_state' para cada jogador conectado; retorna o total."""
    synced = 0
    for username in game.players:
        socket_id = game.get_socket_id(username)
        if socket_id and username in game.player_data:
            socketio.emit('game_state', _game_state_for_player(game, username), room=socket_id)
            synced += 1
    return synced


@bp.route('/api/admin/game/<game_id>/sync')
@admin_required
def api_admin_sync_game(admin_username, game_id):
    """Força sincronização de um jogo"""
    if game_id not in games:
        return jsonify({'success': False, 'message': 'Jogo não encontrado'}), 404

    game = games[game_id]
    synced = _broadcast_game_state(game)

    socketio.emit('admin_sync_complete', {
        'message': f'Admin {admin_username} forçou sincronização do jogo'
    }, room=game_id)

    return jsonify({'success': True, 'synced': synced, 'message': f'{synced} jogadores sincronizados'})

@bp.route('/api/admin/game/<game_id>/kick/<target_username>', methods=['POST'])
@admin_required
def api_admin_kick_player(admin_username, game_id, target_username):
    """Remove um jogador de um jogo (admin only)"""
    if game_id not in games:
        return jsonify({'success': False, 'message': 'Jogo não encontrado'}), 404
    
    game = games[game_id]
    
    if target_username not in game.player_data:
        return jsonify({'success': False, 'message': 'Jogador não encontrado no jogo'}), 404
    
    # Remover jogador
    success, was_creator, winner = game.remove_player(target_username)
    
    # Limpar jogo atual da conta
    clear_user_game(target_username, game_id)
    
    # Notificar sala
    socketio.emit('player_kicked', {
        'username': target_username,
        'kicked_by': admin_username,
        'message': f'Jogador {target_username} foi removido pelo admin {admin_username}'
    }, room=game_id)
    
    if was_creator and game_id in games:
        # Criador foi removido, fechar jogo
        close_game(game_id, message='O criador foi removido pelo admin. A sala foi fechada.')
        return jsonify({'success': True, 'message': f'Jogador {target_username} removido e sala fechada'})
    
    return jsonify({'success': True, 'message': f'Jogador {target_username} removido do jogo'})

# ==================== ADMIN GAME CONTROL ====================

@bp.route('/api/admin/game/<game_id>/state')
@admin_required
def api_admin_game_state(admin_username, game_id):
    """Retorna estado completo de um jogo para o admin"""
    if game_id not in games:
        return jsonify({'success': False, 'message': 'Jogo não encontrado'}), 404
    
    game = games[game_id]
    
    # Construir estado completo para admin (vê tudo)
    players_data = {}
    for username in game.players:
        if username in game.player_data:
            p = game.player_data[username]
            players_data[username] = {
                'name': p.get('name', username),
                'life': p.get('life', 0),
                'gold': int(p.get('gold', 0) or 0),
                'dead': p.get('dead', False),
                'hand': p.get('hand', []),
                'attack_bases': p.get('attack_bases', [None, None, None]),
                'defense_bases': p.get('defense_bases', [None, None, None, None, None, None]),
                'equipment': p.get('equipment', {}),
                'talismans': p.get('talismans', []),
                'runes': sum(1 for c in p.get('hand', []) if c.get('type') in ['rune', 'ritual'] or c.get('id') == 'runa'),
                'active_effects': p.get('active_effects', [])
            }
    
    spectators = [uname for uname, data in game.player_data.items() if data.get('spectator', False)]
    
    return jsonify({
        'success': True,
        'game': {
            'id': game_id,
            'started': game.started,
            'time_of_day': game.time_of_day,
            'current_turn': game.players[game.current_turn] if game.players else None,
            'players': game.players,
            'player_data': players_data,
            'spectators': spectators,
            'deck_count': len(game.deck),
            'graveyard_count': len(game.graveyard),
            'graveyard': [{'instance_id': c.get('instance_id'), 'name': c.get('name'), 'type': c.get('type')} for c in game.graveyard],
            'max_players': game.max_players,
            'modifiers': game.modifiers,
            'first_round': game.first_round,
            'attacks_blocked': game.attacks_blocked
        }
    })

@bp.route('/api/admin/game/<game_id>/player/<target_username>/give-card', methods=['POST'])
@admin_required
def api_admin_give_card(admin_username, game_id, target_username):
    """Dá uma carta específica para um jogador"""
    data = request.json
    card_id = data.get('card_id')
    quantity = data.get('quantity', 1)
    
    if not card_id:
        return jsonify({'success': False, 'message': 'ID da carta é obrigatório'}), 400
    
    if game_id not in games:
        return jsonify({'success': False, 'message': 'Jogo não encontrado'}), 404
    
    game = games[game_id]
    
    if target_username not in game.player_data:
        return jsonify({'success': False, 'message': 'Jogador não encontrado'}), 404
    
    # Encontrar a carta
    card_id, card_info = _resolve_card(card_id)
    if not card_info:
        return jsonify({'success': False, 'message': f'Carta "{data.get("card_id")}" não encontrada'}), 404
    
    player = game.player_data[target_username]
    cards_given = []
    
    for _ in range(min(quantity, 50)):  # Máximo 50 cartas por vez
        new_card = _new_card_instance(card_info)
        player['hand'].append(new_card)
        cards_given.append(new_card['name'])
    
    # Silencioso: sem chat / sem aviso na sala (só o alvo, se quiser UI)
    _emit_admin_private(game, target_username, {
        'type': 'cards_given',
        'cards': cards_given,
        'quantity': len(cards_given),
        'silent': True,
        'message': f'Você recebeu {len(cards_given)}x {card_info["name"]}',
    })
    
    return jsonify({
        'success': True,
        'cards_given': len(cards_given),
        'card_name': card_info['name'],
        'message': f'{len(cards_given)}x {card_info["name"]} dada para {target_username}'
    })

@bp.route('/api/admin/game/<game_id>/player/<target_username>/remove-card', methods=['POST'])
@admin_required
def api_admin_remove_card(admin_username, game_id, target_username):
    """Remove uma carta específica da mão do jogador"""
    data = request.json
    card_instance_id = data.get('card_instance_id')
    card_name = data.get('card_name')
    quantity = data.get('quantity', 1)
    
    if not card_instance_id and not card_name:
        return jsonify({'success': False, 'message': 'ID da carta ou nome é obrigatório'}), 400
    
    if game_id not in games:
        return jsonify({'success': False, 'message': 'Jogo não encontrado'}), 404
    
    game = games[game_id]
    
    if target_username not in game.player_data:
        return jsonify({'success': False, 'message': 'Jogador não encontrado'}), 404
    
    player = game.player_data[target_username]
    cards_removed = []
    
    if card_instance_id:
        # Remover por instance_id
        for i, card in enumerate(player['hand']):
            if card.get('instance_id') == card_instance_id:
                cards_removed.append(player['hand'].pop(i))
                break
    else:
        # Remover por nome
        to_remove = []
        for card in player['hand']:
            if card['name'].lower() == card_name.lower() and len(to_remove) < quantity:
                to_remove.append(card)
        
        for card in to_remove:
            player['hand'].remove(card)
            cards_removed.append(card)
    
    if cards_removed:
        # Silencioso no chat / sala
        _emit_admin_private(game, target_username, {
            'type': 'cards_removed',
            'cards': [c['name'] for c in cards_removed],
            'silent': True,
            'message': f'{len(cards_removed)} carta(s) removida(s) da sua mão',
        })
    
    return jsonify({
        'success': True,
        'cards_removed': len(cards_removed),
        'removed_cards': [c['name'] for c in cards_removed]
    })

@bp.route('/api/admin/game/<game_id>/player/<target_username>/modify-life', methods=['POST'])
@admin_required
def api_admin_modify_life(admin_username, game_id, target_username):
    """Modifica a vida de um jogador"""
    data = request.json
    delta = data.get('delta', 0)  # pode ser positivo (cura) ou negativo (dano)
    new_life = data.get('new_life')
    
    if game_id not in games:
        return jsonify({'success': False, 'message': 'Jogo não encontrado'}), 404
    
    game = games[game_id]
    
    if target_username not in game.player_data:
        return jsonify({'success': False, 'message': 'Jogador não encontrado'}), 404
    
    player = game.player_data[target_username]
    old_life = player['life']
    
    if new_life is not None:
        player['life'] = max(0, int(new_life))
        message = f'Admin alterou vida de {target_username}: {old_life} → {player["life"]}'
    else:
        player['life'] = max(0, player['life'] + delta)
        if delta < 0:
            message = f'Admin causou {abs(delta)} de dano a {target_username}: {old_life} → {player["life"]}'
        else:
            message = f'Admin curou {delta} de {target_username}: {old_life} → {player["life"]}'
    
    # Verificar morte
    if player['life'] <= 0 and not player.get('dead', False):
        game.process_player_death(target_username)
        message += f' 💀 {target_username} MORREU!'
    
    # Vida: sem chat público (só o alvo)
    _emit_admin_private(game, target_username, {
        'type': 'life_change',
        'target': target_username,
        'old_life': old_life,
        'new_life': player['life'],
        'silent': True,
        'message': message,
    })
    
    return jsonify({
        'success': True,
        'old_life': old_life,
        'new_life': player['life'],
        'dead': player.get('dead', False)
    })

@bp.route('/api/admin/game/<game_id>/player/<target_username>/modify-gold', methods=['POST'])
@admin_required
def api_admin_modify_gold(admin_username, game_id, target_username):
    """Ajusta o ouro de um jogador (economia da sala)."""
    data = request.get_json(silent=True) or {}
    delta = data.get('delta', 0)
    new_gold = data.get('new_gold')

    if game_id not in games:
        return jsonify({'success': False, 'message': 'Jogo não encontrado'}), 404

    game = games[game_id]

    if target_username not in game.player_data:
        return jsonify({'success': False, 'message': 'Jogador não encontrado'}), 404

    player = game.player_data[target_username]
    old_gold = int(player.get('gold', 0) or 0)

    try:
        if new_gold is not None:
            gold = max(0, int(new_gold))
            message = f'Admin definiu o ouro de {target_username}: {old_gold} → {gold}'
        else:
            gold = max(0, old_gold + int(delta))
            if int(delta) < 0:
                message = (
                    f'Admin removeu {abs(int(delta))} de ouro de {target_username}: '
                    f'{old_gold} → {gold}'
                )
            else:
                message = (
                    f'Admin deu {int(delta)} de ouro a {target_username}: '
                    f'{old_gold} → {gold}'
                )
    except (TypeError, ValueError):
        return jsonify({'success': False, 'message': 'Valor de ouro inválido'}), 400

    player['gold'] = gold

    # O ouro é público: atualiza a sala inteira com o novo estado.
    _broadcast_game_state(game)
    _emit_admin_private(game, target_username, {
        'type': 'gold_change',
        'target': target_username,
        'old_gold': old_gold,
        'new_gold': gold,
        'silent': True,
        'message': message,
    })

    return jsonify({
        'success': True,
        'old_gold': old_gold,
        'new_gold': gold,
        'message': message,
    })

@bp.route('/api/admin/game/<game_id>/player/<target_username>/modify-hand', methods=['POST'])
@admin_required
def api_admin_modify_hand(admin_username, game_id, target_username):
    """Adiciona ou remove cartas da mão (operação completa)"""
    data = request.json
    action = data.get('action')  # 'add', 'remove', 'clear', 'set'
    cards = data.get('cards', [])  # lista de card_ids para adicionar
    
    if game_id not in games:
        return jsonify({'success': False, 'message': 'Jogo não encontrado'}), 404
    
    game = games[game_id]
    
    if target_username not in game.player_data:
        return jsonify({'success': False, 'message': 'Jogador não encontrado'}), 404
    
    player = game.player_data[target_username]
    
    if action == 'clear':
        player['hand'] = []
        message = f'Admin limpou toda a mão de {target_username}'
    elif action == 'add':
        for card_id in cards:
            if card_id in CARDS:
                new_card = CARDS[card_id].copy()
                new_card['instance_id'] = str(uuid.uuid4())[:8]
                player['hand'].append(new_card)
        message = f'Admin adicionou {len(cards)} carta(s) para {target_username}'
    elif action == 'set':
        player['hand'] = []
        for card_id in cards:
            if card_id in CARDS:
                new_card = CARDS[card_id].copy()
                new_card['instance_id'] = str(uuid.uuid4())[:8]
                player['hand'].append(new_card)
        message = f'Admin definiu a mão de {target_username} com {len(cards)} carta(s)'
    else:
        return jsonify({'success': False, 'message': 'Ação inválida'}), 400
    
    _emit_admin_private(game, target_username, {
        'type': 'hand_modified',
        'target': target_username,
        'hand_count': len(player['hand']),
        'silent': True,
        'message': message,
    })
    
    return jsonify({
        'success': True,
        'hand_count': len(player['hand']),
        'message': message
    })

@bp.route('/api/admin/game/<game_id>/player/<target_username>/field', methods=['POST'])
@admin_required
def api_admin_modify_field(admin_username, game_id, target_username):
    """Modifica o campo (adiciona/remove cartas em ataque/defesa)"""
    data = request.get_json(silent=True) or {}
    position_type = data.get('position_type')  # 'attack' ou 'defense'
    position_index = data.get('position_index')
    card_id = data.get('card_id')
    action = data.get('action')  # 'set', 'remove'

    if isinstance(position_index, bool) or not isinstance(position_index, int):
        return jsonify({'success': False, 'message': 'Posição inválida'}), 400

    if game_id not in games:
        return jsonify({'success': False, 'message': 'Jogo não encontrado'}), 404
    
    game = games[game_id]
    
    if target_username not in game.player_data:
        return jsonify({'success': False, 'message': 'Jogador não encontrado'}), 404
    
    player = game.player_data[target_username]

    # Sempre definida: remover um slot vazio também é uma operação válida.
    message = f'Posição {position_index} de {position_type} já estava vazia'

    if action == 'remove':
        if position_type == 'attack' and 0 <= position_index < len(player['attack_bases']):
            card = player['attack_bases'][position_index]
            if card:
                player['attack_bases'][position_index] = None
                game.graveyard.append(card)
                message = f'Admin removeu {card["name"]} da posição de ataque {position_index} de {target_username}'
        elif position_type == 'defense' and 0 <= position_index < len(player['defense_bases']):
            card = player['defense_bases'][position_index]
            if card:
                player['defense_bases'][position_index] = None
                game.graveyard.append(card)
                message = f'Admin removeu {card["name"]} da posição de defesa {position_index} de {target_username}'
        else:
            return jsonify({'success': False, 'message': 'Posição inválida'}), 400
    
    elif action == 'set':
        if not card_id or card_id not in CARDS:
            return jsonify({'success': False, 'message': 'Carta inválida'}), 400
        
        new_card = CARDS[card_id].copy()
        new_card['instance_id'] = str(uuid.uuid4())[:8]
        
        if position_type == 'attack' and 0 <= position_index < len(player['attack_bases']):
            # Se já tem carta, vai pro cemitério
            if player['attack_bases'][position_index]:
                game.graveyard.append(player['attack_bases'][position_index])
            player['attack_bases'][position_index] = new_card
            message = f'Admin colocou {new_card["name"]} na posição de ataque {position_index} de {target_username}'
        elif position_type == 'defense' and 0 <= position_index < len(player['defense_bases']):
            if player['defense_bases'][position_index]:
                game.graveyard.append(player['defense_bases'][position_index])
            player['defense_bases'][position_index] = new_card
            message = f'Admin colocou {new_card["name"]} na posição de defesa {position_index} de {target_username}'
        else:
            return jsonify({'success': False, 'message': 'Posição inválida'}), 400
    else:
        return jsonify({'success': False, 'message': 'Ação inválida'}), 400
    
    # Campo: sem anúncio no chat (evita denunciar buffs secretos)
    _emit_admin_private(game, target_username, {
        'type': 'field_modified',
        'target': target_username,
        'silent': True,
        'message': message,
    })
    
    return jsonify({'success': True, 'message': message})

@bp.route('/api/admin/game/<game_id>/set-turn', methods=['POST'])
@admin_required
def api_admin_set_turn(admin_username, game_id):
    """Define o turno atual do jogo (e agenda o bot, se for o caso)."""
    data = request.json or {}
    target_username = data.get('target_username')
    
    if game_id not in games:
        return jsonify({'success': False, 'message': 'Jogo não encontrado'}), 404
    
    game = games[game_id]
    
    if target_username not in game.players:
        return jsonify({'success': False, 'message': 'Jogador não encontrado no jogo'}), 404
    
    target_data = game.player_data.get(target_username) or {}
    if target_data.get('dead', False):
        return jsonify({'success': False, 'message': 'Jogador morto não pode receber o turno'}), 400

    # Encontrar índice do jogador
    for i, p in enumerate(game.players):
        if p == target_username:
            game.current_turn = i
            break

    # Forçar turno equivale a um turno novo para o alvo: limpa as ações que
    # já tinham sido gastas, senão o bot roda e todas as jogadas falham.
    game.turn_actions_used[target_username] = {}
    game.turn_extra_actions[target_username] = {}
    for flag in ('free_swap_used', 'first_hit_reduced', 'attacked_this_turn'):
        target_data[flag] = False
    game.last_action_at = time.time()

    broadcast_system_message(game_id, f'👑 Admin alterou o turno para {target_username}')

    socketio.emit('turn_changed', {
        'new_turn': target_username,
        'message': f'Turno alterado pelo admin para {target_username}',
        'forced': True,
    }, room=game_id)

    # A IA interna só joga quando alguém chama schedule_bot_turn (o fluxo
    # normal chama no end_turn; o set-turn não chamava → bot ficava parado).
    from twilight.game.ai import is_ai_controlled, schedule_bot_turn
    if is_ai_controlled(game, target_username):
        schedule_bot_turn(game_id, delay=0.8)

    return jsonify({'success': True, 'current_turn': target_username})

@bp.route('/api/admin/game/<game_id>/set-time', methods=['POST'])
@admin_required
def api_admin_set_time(admin_username, game_id):
    """Define o ciclo de dia/noite"""
    data = request.json
    time_of_day = data.get('time_of_day')  # 'day' ou 'night'
    
    if game_id not in games:
        return jsonify({'success': False, 'message': 'Jogo não encontrado'}), 404
    
    game = games[game_id]
    
    if time_of_day not in ['day', 'night']:
        return jsonify({'success': False, 'message': 'Valor inválido'}), 400
    
    old_time = game.time_of_day
    game.time_of_day = time_of_day
    
    if time_of_day == 'day':
        game.apply_day_effects()
    
    broadcast_system_message(game_id, f'🌓 Admin alterou o ciclo: {old_time.upper()} → {time_of_day.upper()}')
    
    socketio.emit('time_changed', {
        'new_time': time_of_day,
        'old_time': old_time,
        'message': f'Ciclo alterado pelo admin para {time_of_day.upper()}'
    }, room=game_id)
    
    return jsonify({'success': True, 'time_of_day': time_of_day})

@bp.route('/api/admin/game/<game_id>/deck/shuffle', methods=['POST'])
@admin_required
def api_admin_shuffle_deck(admin_username, game_id):
    """Embaralha o deck do jogo"""
    if game_id not in games:
        return jsonify({'success': False, 'message': 'Jogo não encontrado'}), 404
    
    game = games[game_id]
    random.shuffle(game.deck)
    # Embaralhar é silencioso (não denuncia no chat)
    
    return jsonify({'success': True, 'deck_count': len(game.deck)})

@bp.route('/api/admin/game/<game_id>/deck/peek', methods=['GET'])
@admin_required
def api_admin_peek_deck(admin_username, game_id):
    """
    Vê as próximas N cartas do deck na ordem real de compra.
    draw_card usa deck.pop() → tira do FIM da lista. Próxima = deck[-1].
    """
    quantity = int(request.args.get('quantity', 10))
    
    if game_id not in games:
        return jsonify({'success': False, 'message': 'Jogo não encontrado'}), 404
    
    game = games[game_id]
    deck = game.deck or []
    n = min(max(1, quantity), len(deck))

    # Ordem de compra: último da lista primeiro (pop)
    # deck[-1], deck[-2], ... → reversed(deck[-n:])
    next_slice = deck[-n:] if n else []
    draw_order = list(reversed(next_slice))

    peek_cards = []
    for i, card in enumerate(draw_order):
        peek_cards.append({
            'position': i + 1,  # 1 = próxima a ser comprada
            'instance_id': card.get('instance_id'),
            'id': card.get('id'),
            'name': card.get('name'),
            'type': card.get('type'),
            'attack': card.get('attack'),
            'life': card.get('life'),
            'description': (card.get('description') or '')[:120],
        })
    
    return jsonify({
        'success': True,
        'deck_count': len(deck),
        'peek_count': len(peek_cards),
        'draw_from': 'end',  # documenta a convenção do motor
        'cards': peek_cards
    })


@bp.route('/api/admin/game/<game_id>/deck/edit', methods=['POST'])
@admin_required
def api_admin_edit_deck(admin_username, game_id):
    """
    Edita as próximas cartas na ordem real de compra (1 = próxima).

    ações:
      replace -> { position, card_id }
      insert  -> { position, card_id }  (posição = onde a carta passa a ficar)
      remove  -> { position }
      move    -> { from, to }
    Tudo é silencioso: nenhuma mensagem vai para o chat da sala.
    """
    if game_id not in games:
        return jsonify({'success': False, 'message': 'Jogo não encontrado'}), 404

    data = request.get_json(silent=True) or {}
    action = str(data.get('action') or '').strip().lower()
    game = games[game_id]
    deck = getattr(game, 'deck', None)
    if deck is None:
        return jsonify({'success': False, 'message': 'Jogo sem deck'}), 400

    def _int(value, label):
        try:
            return int(value)
        except (TypeError, ValueError):
            raise ValueError(f'{label} inválida')

    try:
        if action in ('replace', 'insert'):
            card_id, card_info = _resolve_card(data.get('card_id'))
            if not card_info:
                return jsonify({
                    'success': False,
                    'message': f'Carta "{data.get("card_id")}" não encontrada'
                }), 404

            position = _int(data.get('position', 1), 'Posição')
            index = _deck_index(deck, position, insert=(action == 'insert'))
            new_card = _new_card_instance(card_info)

            if action == 'replace':
                old_card = deck[index]
                deck[index] = new_card
                message = f'Carta {position} ({old_card.get("name", "?")}) trocada por {new_card["name"]}'
            else:
                deck.insert(index, new_card)
                message = f'{new_card["name"]} inserida na posição {position}'

            return jsonify({
                'success': True,
                'action': action,
                'position': position,
                'deck_count': len(deck),
                'card': {
                    'position': position,
                    'instance_id': new_card['instance_id'],
                    'id': new_card['id'],
                    'name': new_card['name'],
                    'type': new_card['type'],
                },
                'message': message,
            })

        if action == 'remove':
            position = _int(data.get('position', 1), 'Posição')
            index = _deck_index(deck, position)
            card = deck.pop(index)
            return jsonify({
                'success': True,
                'action': action,
                'position': position,
                'deck_count': len(deck),
                'card': {'id': card.get('id'), 'name': card.get('name')},
                'message': f'{card.get("name", "Carta")} removida da posição {position}',
            })

        if action == 'move':
            from_position = _int(
                data.get('from') if data.get('from') is not None else data.get('from_position'),
                'Posição de origem'
            )
            to_position = _int(
                data.get('to') if data.get('to') is not None else data.get('to_position'),
                'Posição de destino'
            )
            from_index = _deck_index(deck, from_position)
            to_index = _deck_index(deck, to_position)
            card = deck.pop(from_index)
            deck.insert(to_index, card)
            return jsonify({
                'success': True,
                'action': action,
                'position': to_position,
                'deck_count': len(deck),
                'card': {'id': card.get('id'), 'name': card.get('name')},
                'message': f'{card.get("name", "Carta")} movida da posição {from_position} para {to_position}',
            })

        return jsonify({'success': False, 'message': 'Ação inválida'}), 400

    except ValueError as exc:
        return jsonify({'success': False, 'message': str(exc)}), 400


@bp.route('/api/admin/game/<game_id>/graveyard/revive', methods=['POST'])
@admin_required
def api_admin_revive_card(admin_username, game_id):
    """Revive uma carta do cemitério para a mão de um jogador"""
    data = request.json
    target_username = data.get('target_username')
    card_index = data.get('card_index')
    
    if game_id not in games:
        return jsonify({'success': False, 'message': 'Jogo não encontrado'}), 404
    
    game = games[game_id]
    
    if target_username not in game.player_data:
        return jsonify({'success': False, 'message': 'Jogador não encontrado'}), 404
    
    if card_index is None or card_index < 0 or card_index >= len(game.graveyard):
        return jsonify({'success': False, 'message': 'Índice de carta inválido'}), 400
    
    card = game.graveyard.pop(card_index)
    game.player_data[target_username]['hand'].append(card)
    
    # Se for criatura, restaurar vida original
    if card.get('type') == 'creature' and card.get('id') in CARDS:
        card['life'] = CARDS[card['id']].get('life', card.get('life', 512))
    
    # Silencioso no chat (beneficia o jogador sem avisar a sala)
    _emit_admin_private(game, target_username, {
        'type': 'card_revived',
        'silent': True,
        'message': f'Uma carta voltou à sua mão: {card.get("name")}',
    })
    
    return jsonify({
        'success': True,
        'card': card['name'],
        'target': target_username
    })

@bp.route('/api/admin/game/<game_id>/player/<target_username>/kill', methods=['POST'])
@admin_required
def api_admin_kill_player(admin_username, game_id, target_username):
    """Mata um jogador instantaneamente"""
    if game_id not in games:
        return jsonify({'success': False, 'message': 'Jogo não encontrado'}), 404
    
    game = games[game_id]
    
    if target_username not in game.player_data:
        return jsonify({'success': False, 'message': 'Jogador não encontrado'}), 404
    
    if game.player_data[target_username].get('dead', False):
        return jsonify({'success': False, 'message': 'Jogador já está morto'}), 400
    
    game.process_player_death(target_username)
    
    broadcast_system_message(game_id, f'💀 Admin matou {target_username}!')
    
    return jsonify({'success': True, 'message': f'{target_username} foi morto'})

@bp.route('/api/admin/game/<game_id>/player/<target_username>/revive', methods=['POST'])
@admin_required
def api_admin_revive_player(admin_username, game_id, target_username):
    """Revive um jogador morto"""
    if game_id not in games:
        return jsonify({'success': False, 'message': 'Jogo não encontrado'}), 404
    
    game = games[game_id]
    
    if target_username not in game.player_data:
        return jsonify({'success': False, 'message': 'Jogador não encontrado'}), 404
    
    player = game.player_data[target_username]
    
    if not player.get('dead', False):
        return jsonify({'success': False, 'message': 'Jogador não está morto'}), 400
    
    player['dead'] = False
    player['observer'] = False
    player['life'] = 5000
    
    broadcast_system_message(game_id, f'✨ Admin reviveu {target_username}!')
    
    return jsonify({'success': True, 'message': f'{target_username} foi revivido'})

@bp.route('/api/admin/cards/list')
@admin_required
def api_admin_cards_list(admin_username):
    """Lista todas as cartas disponíveis"""
    cards_list = []
    for card_id, card_info in CARDS.items():
        cards_list.append({
            'id': card_id,
            'name': card_info['name'],
            'type': card_info['type'],
            'attack': card_info.get('attack', ''),
            'life': card_info.get('life', ''),
            'protection': card_info.get('protection', ''),
            'bounty': card_info.get('bounty', 0),
            'description': card_info.get('description', '')[:100]
        })
    
    # Ordenar por tipo e nome
    cards_list.sort(key=lambda x: (x['type'], x['name']))
    
    return jsonify({
        'success': True,
        'count': len(cards_list),
        'cards': cards_list
    })


