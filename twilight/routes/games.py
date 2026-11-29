"""Listagem, criação e start de partidas."""
import random
import string
import time

from flask import Blueprint, jsonify, request

from twilight.auth.admin import is_admin
from twilight.auth.service import get_current_user, login_required
from twilight.cards.definitions import MODIFIERS
from twilight.extensions import socketio
from twilight.game.ai import (
    TUTORIAL_BOT_NAME,
    TUTORIAL_TIPS,
    add_tutorial_bot,
    fill_bots,
    remove_all_bots,
    schedule_bot_turn,
)
from twilight.game.attack_reports import get_report, render_report_html
from twilight.game.chat import broadcast_system_message
from twilight.game.engine import Game
from twilight.game.lobby import (
    BOT_DIFFICULTY_LABELS,
    emit_lobby_update,
    lobby_payload,
    normalize_bot_difficulty,
)
from twilight.state import games
from twilight.storage.llm import get_provider

bp = Blueprint('games', __name__)


def _as_bool(value, default=False):
    """Interpreta flags vindas do formulário/JSON sem aceitar lixo como True."""
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    return str(value).strip().lower() in ('1', 'true', 'yes', 'on')


@bp.route('/api/games')
def get_games():
    games_list = []
    for game_id, game in games.items():
        if game.private:
            continue
        # Não listar só se finished sem ter resetado (estado inválido)
        if getattr(game, 'finished', False) and game.started:
            continue
            
        games_list.append({
            'id': game_id,
            'players': len(game.players),
            'max_players': game.max_players,
            'started': game.started,
            'allow_spectators': game.allow_spectators,
            'modifiers': game.modifiers
        })
    return jsonify(games_list)



@bp.route('/api/modifiers')
def get_modifiers():
    return jsonify({'modifiers': MODIFIERS})


@bp.route('/api/create-game', methods=['POST'])
def create_game():
    username = get_current_user()
    if not username:
        return jsonify({'success': False, 'message': 'Usuário não autenticado'}), 401
    
    data = request.json or {}
    config = {
        'max_players': max(2, min(int(data.get('max_players', 6)), 12)),
        'private': data.get('private', False),
        'allow_spectators': data.get('allow_spectators', True),
        'creator_spectator': _as_bool(data.get('creator_spectator'), False),
        'chat_enabled': data.get('chat_enabled', True),
        'bot_difficulty': normalize_bot_difficulty(data.get('bot_difficulty')),
        'modifiers': data.get('modifiers', [])
    }
    
    game_id = ''.join(random.choices(string.ascii_uppercase + string.digits, k=6))
    games[game_id] = Game(game_id, username, config)
    try:
        from twilight.game.persistence import snapshot_game
        snapshot_game(game_id)
    except Exception:
        pass

    return jsonify({'game_id': game_id, 'config': config})


@bp.route('/api/tutorial/start', methods=['POST'])
def start_tutorial():
    """
    Cria partida privada 1v1 de treino com o Mentor (IA fácil).
    O jogador entra na sala; o bot já está presente e a partida inicia ao entrar.
    """
    username = get_current_user()
    if not username:
        return jsonify({'success': False, 'message': 'Usuário não autenticado'}), 401

    # evita colisão com o nome reservado do bot
    if username.lower() == TUTORIAL_BOT_NAME:
        return jsonify({
            'success': False,
            'message': f'Use outra conta (nome "{TUTORIAL_BOT_NAME}" é reservado ao tutorial).',
        }), 400

    config = {
        'max_players': 2,
        'private': True,
        'allow_spectators': False,
        'chat_enabled': True,
        # ciclo mais curto para treinar dia/noite sem partidas eternas
        'modifiers': ['fast_cycle'],
        'tutorial': True,
    }
    game_id = ''.join(random.choices(string.ascii_uppercase + string.digits, k=6))
    game = Game(game_id, username, config)
    game.tutorial = True
    add_tutorial_bot(game, TUTORIAL_BOT_NAME)
    games[game_id] = game
    try:
        from twilight.game.persistence import snapshot_game
        snapshot_game(game_id)
    except Exception:
        pass

    return jsonify({
        'success': True,
        'game_id': game_id,
        'tutorial': True,
        'bot': TUTORIAL_BOT_NAME,
        'tips': TUTORIAL_TIPS,
        'message': 'Tutorial criado. Entre na sala e pratique contra o Mentor.',
    })


@bp.route('/api/tutorial/tips')
def tutorial_tips():
    return jsonify({'tips': TUTORIAL_TIPS})



@bp.route('/start-game/<game_id>', methods=['POST'])
def start_game(game_id):
    username = get_current_user()
    
    if not username:
        return jsonify({'success': False, 'message': 'Usuário não autenticado'}), 401
    
    if game_id not in games:
        return jsonify({'success': False, 'message': 'Jogo não encontrado'}), 404
    
    game = games[game_id]
    
    # Verificar se o usuário é o criador
    if game.creator != username:
        return jsonify({'success': False, 'message': 'Apenas o criador da sala pode iniciar o jogo'}), 401

    # Se ainda estiver "finished" por algum motivo, reabre lobby
    if getattr(game, 'finished', False):
        game.reset_to_lobby(last_winner=getattr(game, 'winner', None))

    if game.started:
        return jsonify({'success': False, 'message': 'O jogo já está em andamento'}), 400

    # Garante que o criador espectador não apareça na lista de turnos.
    if getattr(game, 'creator_spectator', False):
        game.set_creator_spectator(True)

    if len(game.players) >= 2:  # Mínimo 2 jogadores
        game.started = True
        game.finished = False
        game.finished_at = None
        game.winner = None
        game._game_over_emitted = False
        game.last_action_at = time.time()
        if getattr(game, 'tutorial', False):
            broadcast_system_message(
                game_id,
                '🎓 Tutorial: você treina contra o Mentor (fácil). Siga as dicas no painel!',
            )
        else:
            broadcast_system_message(game_id, '🎮 O jogo começou! Que comece a batalha! ⚔️')
        socketio.emit('game_started', {
            'game_id': game_id,
            'tutorial': bool(getattr(game, 'tutorial', False)),
        }, room=game_id)
        # se o primeiro turno for do bot, joga
        schedule_bot_turn(game_id, delay=1.0)
        return jsonify({'success': True})
    
    return jsonify({'success': False, 'message': 'Mínimo de 2 jogadores para começar'}), 400



def _host_game(game_id):
    """Retorna (game, None) ou (None, resposta de erro) para ações do dono."""
    username = get_current_user()
    if not username:
        return None, (jsonify({'success': False, 'message': 'Usuário não autenticado'}), 401)
    game = games.get(game_id)
    if not game:
        return None, (jsonify({'success': False, 'message': 'Jogo não encontrado'}), 404)
    if game.creator != username:
        return None, (
            jsonify({'success': False, 'message': 'Apenas o criador da sala pode configurar os bots'}),
            401,
        )
    return game, None


def _resolve_bot_llm(game, data: dict, current: dict | None = None):
    """Valida o LLM escolhido pelo dono e devolve o config a guardar no bot."""
    if 'llm_provider_id' not in data:
        return (dict(current) if isinstance(current, dict) else None), None

    provider_id = str(data.get('llm_provider_id') or '').strip()
    if not provider_id:
        return None, None  # dono escolheu "sem LLM"

    provider = get_provider(game.creator, provider_id)
    if not provider:
        return None, (
            jsonify({'success': False, 'message': 'Provedor LLM não encontrado na sua conta'}),
            400,
        )

    model = str(data.get('llm_model') or '').strip()
    if not model and current and current.get('provider_id') == provider_id:
        model = str(current.get('model') or '').strip()
    if not model:
        models = provider.get('models') or []
        model = str(models[0]).strip() if models else ''
    if not model:
        return None, (
            jsonify({
                'success': False,
                'message': 'Cadastre pelo menos um modelo no provedor antes de usá-lo',
            }),
            400,
        )

    return {
        'provider_id': provider_id,
        'name': provider.get('name') or 'LLM',
        'kind': provider.get('kind') or 'openai',
        'base_url': provider.get('base_url') or '',
        'api_key': provider.get('api_key') or '',
        'model': model,
    }, None


@bp.route('/api/games/<game_id>/bots', methods=['POST'])
def manage_bots(game_id):
    """Dono da sala: preencher vagas com bots, remover bots ou mudar dificuldade."""
    game, error = _host_game(game_id)
    if error:
        return error

    if getattr(game, 'started', False) or getattr(game, 'finished', False):
        return jsonify({
            'success': False,
            'message': 'Só é possível configurar bots antes do início da partida',
        }), 400

    data = request.json or {}
    action = str(data.get('action') or 'fill').strip().lower()
    difficulty = normalize_bot_difficulty(data.get('difficulty') or game.bot_difficulty)
    llm_provided = 'llm_provider_id' in data
    llm_config, llm_error = _resolve_bot_llm(game, data, getattr(game, 'bot_llm', None))
    if llm_error:
        return llm_error
    added: list = []
    removed: list = []

    if action == 'fill':
        raw_count = data.get('count')
        count = None
        if raw_count not in (None, ''):
            try:
                count = int(raw_count)
            except (TypeError, ValueError):
                return jsonify({'success': False, 'message': 'Quantidade inválida'}), 400
            if count < 1:
                return jsonify({'success': False, 'message': 'Escolha ao menos 1 bot'}), 400
        # Nunca ocupar a última vaga: o dono precisa conseguir entrar na sala.
        # Se ele escolheu assistir, a vaga dele pode virar bot normalmente.
        if llm_provided and llm_config is None:
            game.bot_llm = None
        added = fill_bots(
            game,
            count=count,
            difficulty=difficulty,
            reserve_creator_slot=not getattr(game, 'creator_spectator', False),
            llm=llm_config,
        )
        if not added:
            return jsonify({
                'success': False,
                'message': 'Não há vagas livres nesta sala',
                **lobby_payload(game),
            }), 400
        label = BOT_DIFFICULTY_LABELS[difficulty]
        message = (
            f'🤖 {len(added)} bot(s) ({label}) entrou(ram) na sala. '
            f'{len(game.players)}/{game.max_players} jogadores.'
        )

    elif action == 'remove':
        removed = remove_all_bots(game)
        if not removed:
            return jsonify({
                'success': False,
                'message': 'Não há bots na sala',
                **lobby_payload(game),
            }), 400
        message = f'🤖 {len(removed)} bot(s) removido(s) da sala.'

    elif action == 'difficulty':
        game.bot_difficulty = difficulty
        changed = 0
        for player in game.players:
            if (game.player_data.get(player) or {}).get('is_bot'):
                game.player_data[player]['bot_difficulty'] = difficulty
                changed += 1
        label = BOT_DIFFICULTY_LABELS[difficulty]
        message = (
            f'🎚️ Dificuldade dos bots alterada para {label}'
            + (f' ({changed} bot(s) atualizado(s)).' if changed else '.')
        )

    elif action == 'llm':
        if not llm_provided:
            return jsonify({
                'success': False,
                'message': 'Escolha um provedor/modelo ou selecione "Sem LLM"',
            }), 400
        game.bot_llm = dict(llm_config) if llm_config else None
        changed = 0
        for player in game.players:
            if (game.player_data.get(player) or {}).get('is_bot'):
                if llm_config:
                    game.player_data[player]['llm'] = dict(llm_config)
                else:
                    game.player_data[player].pop('llm', None)
                changed += 1
        if llm_config:
            label = f"{llm_config['name']} · {llm_config['model']}"
            message = (
                f'🧠 LLM {label} aplicado a {changed} bot(s).'
                if changed else f'🧠 LLM {label} definido para novos bots.'
            )
        else:
            message = (
                f'🧠 LLM removido de {changed} bot(s).'
                if changed else '🧠 LLM removido dos bots.'
            )

    else:
        return jsonify({'success': False, 'message': 'Ação desconhecida'}), 400

    broadcast_system_message(game_id, message)
    payload = emit_lobby_update(game, message)
    return jsonify({
        'success': True,
        'message': message,
        'added': added,
        'removed': removed,
        **payload,
    })


@bp.route('/api/games/<game_id>/creator-spectator', methods=['POST'])
def set_creator_spectator(game_id):
    """O dono da sala escolhe assistir à partida em vez de jogar."""
    game, error = _host_game(game_id)
    if error:
        return error

    data = request.json or {}
    raw = data.get('spectator', data.get('creator_spectator', data.get('enabled')))
    enabled = _as_bool(raw, not getattr(game, 'creator_spectator', False))
    ok, message = game.set_creator_spectator(enabled)
    if not ok:
        return jsonify({
            'success': False,
            'message': message,
            **lobby_payload(game),
        }), 400

    broadcast_system_message(game_id, f'👁️ {message}')
    payload = emit_lobby_update(game, message)
    return jsonify({'success': True, 'message': message, **payload})


@bp.route('/api/games/<game_id>/config', methods=['POST'])
def update_game_config(game_id):
    """Dono da sala altera vagas e modificadores antes do início."""
    game, error = _host_game(game_id)
    if error:
        return error

    if getattr(game, 'started', False) or getattr(game, 'finished', False):
        return jsonify({
            'success': False,
            'message': 'Só é possível alterar configs antes do início da partida',
        }), 400

    data = request.json or {}
    try:
        new_max = int(data.get('max_players', game.max_players))
    except (TypeError, ValueError):
        return jsonify({'success': False, 'message': 'Limite de jogadores inválido'}), 400
    if not 2 <= new_max <= 12:
        return jsonify({
            'success': False,
            'message': 'O limite deve estar entre 2 e 12 jogadores',
        }), 400
    if new_max < len(game.players):
        return jsonify({
            'success': False,
            'message': 'Remova bots/jogadores antes de reduzir o limite',
        }), 400

    raw_mods = data.get('modifiers')
    if raw_mods is None:
        mods = list(getattr(game, 'modifiers', []) or [])
    elif isinstance(raw_mods, list):
        mods = list(dict.fromkeys(str(m).strip() for m in raw_mods if str(m).strip()))
    else:
        return jsonify({'success': False, 'message': 'Modificadores inválidos'}), 400

    valid_ids = {m['id'] for m in MODIFIERS if m.get('enabled', True)}
    unknown = [m for m in mods if m not in valid_ids]
    if unknown:
        return jsonify({
            'success': False,
            'message': f'Modificador desconhecido: {unknown[0]}',
        }), 400

    ok, message = game.apply_room_config(max_players=new_max, modifiers=mods)
    if not ok:
        return jsonify({'success': False, 'message': message, **lobby_payload(game)}), 400

    message = f'⚙️ Sala configurada: {new_max} jogadores, {len(mods)} mod(s).'
    broadcast_system_message(game_id, message)
    payload = emit_lobby_update(game, message)
    return jsonify({'success': True, 'message': message, **payload})


@bp.route('/api/games/<game_id>/attack-report/<report_id>')
def attack_report(game_id, report_id):
    """Detalhes do ataque, filtrados para quem está perguntando."""
    username = get_current_user()
    if not username:
        return jsonify({'success': False, 'message': 'Usuário não autenticado'}), 401

    game = games.get(game_id)
    if not game:
        return jsonify({'success': False, 'message': 'Sala não encontrada'}), 404

    if username not in (getattr(game, 'player_data', {}) or {}) and not is_admin(username):
        return jsonify({'success': False, 'message': 'Você não está nesta sala'}), 403

    report = get_report(report_id, game_id)
    if not report:
        return jsonify({'success': False, 'message': 'Relatório não encontrado'}), 404

    return jsonify({
        'success': True,
        'attacker': report['attacker_name'],
        'target': report['target_name'],
        'html': render_report_html(report, username, is_admin(username)),
    })


@bp.route('/api/check-start-permission/<game_id>')
def check_start_permission(game_id):
    username = get_current_user()
    
    if not username:
        return jsonify({'can_start': False, 'message': 'Usuário não autenticado'}), 401
    
    if game_id not in games:
        return jsonify({'can_start': False, 'message': 'Jogo não encontrado'}), 404
    
    game = games[game_id]
    can_start = (game.creator == username and len(game.players) >= 2)
    payload = {
        **lobby_payload(game),
        'is_creator': game.creator == username,
        'can_start': can_start,
    }

    if not can_start:
        payload['message'] = (
            'Apenas o criador da sala pode iniciar o jogo (mínimo 2 jogadores)'
        )
        return jsonify(payload), 401

    payload['message'] = 'Você pode iniciar o jogo'
    return jsonify(payload)



@bp.route('/api/cleanup-games', methods=['POST'])
@login_required
def cleanup_games(username):
    """Remove salas finished/vazias. Exige login (não é mais público)."""
    from twilight.game.session import cleanup_stale_games
    result = cleanup_stale_games()
    return jsonify({'success': True, **result})
