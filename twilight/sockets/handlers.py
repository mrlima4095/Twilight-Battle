"""Handlers Socket.IO da partida multiplayer."""
import time

from flask import request
from flask_socketio import emit, join_room, leave_room

from twilight.config import now_sp_str
from twilight.auth.service import (
    clear_user_game,
    get_current_user,
    update_user_game,
)
from twilight.extensions import socketio
from twilight.game.attack_reports import capture_context, create_report, display_name
from twilight.game.chat import add_chat_message, broadcast_system_message
from twilight.game.lobby import emit_lobby_update, lobby_payload, lobby_players
from twilight.game.session import close_game
from twilight.state import chat_messages, games


def _emit_game_over_and_rematch(game_id, game, winner, winner_name):
    """Emite vitória e reabre a mesma sala em lobby (mesmo id/mods)."""
    # limpa ponteiros só se alguém não for ficar — aqui mantemos current_game
    broadcast_system_message(game_id, f'🏆 {winner_name} VENCEU O JOGO! 🏆')
    emit('game_over', {
        'winner': winner,
        'winner_name': winner_name,
        'message': f'🏆 {winner_name} VENCEU O JOGO!',
        'rematch': True,
        'same_room': True,
        'game_id': game_id,
    }, room=game_id)

    lobby = game.reset_to_lobby(last_winner=winner)
    players_list = lobby_players(game)
    broadcast_system_message(
        game_id,
        f'🔄 Sala reaberta para nova partida! (mesmo código {game_id}) — o criador pode iniciar de novo.'
    )
    socketio.emit('lobby_reset', {
        'game_id': game_id,
        'last_winner': winner,
        'last_winner_name': winner_name,
        'players': players_list,
        'modifiers': lobby.get('modifiers', []),
        'creator': game.creator,
        'message': 'Sala pronta para jogar de novo. Aguardando o criador iniciar.',
    }, room=game_id)
    emit_lobby_update(game, 'Sala pronta para jogar de novo. Aguardando o criador iniciar.')

@socketio.on('connect')
def handle_connect(): pass

@socketio.on('disconnect')
def handle_disconnect():
    # Encontrar jogo e jogador
    for game_id, game in games.items():
        username = game.get_player_by_socket(request.sid)
        if username:
            # Remover mapeamento socket
            if request.sid in game.socket_to_username:
                del game.socket_to_username[request.sid]
            
            # Não remover o jogador automaticamente, apenas marcar como offline
            # O jogador pode reconectar depois
            emit('player_disconnected', {
                'username': username
            }, room=game_id)
            break

@socketio.on('join_game')
def handle_join_game(data):
    game_id = (data or {}).get('game_id')
    username = get_current_user()
    if not username:
        emit('error', {'message': 'Usuário não autenticado'})
        return
    if game_id not in games:
        emit('error', {'message': 'Jogo não encontrado'})
        return
    game = games[game_id]
    game.last_action_at = time.time()

    # Partida iniciada e usuário de fora: entra como espectador (sem evento novo).
    if game.started and username not in game.player_data:
        if getattr(game, 'allow_spectators', True):
            success, message = game.add_spectator(request.sid, username)
            if success:
                join_room(game_id)
                update_user_game(username, game_id)
                broadcast_system_message(game_id, f'👁️ {username} entrou como espectador')
                emit('spectator_joined', {
                    **lobby_payload(game),
                    'username': username,
                    'players': lobby_players(game),
                    'spectator': True,
                }, room=game_id)
                emit('spectate_success', {
                    'username': username,
                    'game_started': True,
                    'spectator': True,
                })
                return
        emit('error', {'message': 'Jogo já começou. Use espectador se quiser assistir.'})
        return

    # Dono da sala escolheu assistir: cria o estado de espectador antes do
    # reconnect, sem ocupar vaga nem entrar na ordem de turnos.
    if (
        username == game.creator
        and getattr(game, 'creator_spectator', False)
        and username not in game.player_data
        and not game.started
    ):
        game.set_creator_spectator(True)

    # Caso 1: jogador já existe (reconexão) — também no lobby pós-rematch
    if username in game.player_data:
        result = game.reconnect_player(request.sid, username)
        if result['success']:
            join_room(game_id)
            update_user_game(username, game_id)
            if not game.started:
                broadcast_system_message(game_id, f'{username} entrou na sala')
            else:
                broadcast_system_message(game_id, f'{username} reconectou ao jogo')
            payload = dict(result) if isinstance(result, dict) else {'success': True}
            payload.update({
                'username': username,
                'game_started': game.started,
                'finished': bool(getattr(game, 'finished', False)),
                'winner': getattr(game, 'winner', None),
                'winner_name': None,
                'creator_spectator': bool(getattr(game, 'creator_spectator', False)),
            })
            emit('reconnect_success', payload)
            # avisa lista de jogadores no lobby
            if not game.started:
                emit('player_joined', {
                    **lobby_payload(game),
                    'username': username,
                }, room=game_id)
        else:
            emit('error', {'message': result['message']})
        return

    # Caso 2: novo jogador (apenas se jogo não começou)
    if game.started:
        emit('error', {'message': 'Jogo já começou. Use espectador se quiser assistir.'})
        return

    if game.add_player(request.sid, username):
        join_room(game_id)
        update_user_game(username, game_id)
        broadcast_system_message(game_id, f'{username} entrou na sala')
        # Tutorial: humano joga primeiro
        if getattr(game, 'tutorial', False) and username in game.players:
            try:
                game.players.remove(username)
                game.players.insert(0, username)
                game.current_turn = 0
            except ValueError:
                pass
        emit('player_joined', {
            **lobby_payload(game),
            'username': username,
            'tutorial': bool(getattr(game, 'tutorial', False)),
        }, room=game_id)

        # Tutorial: auto-inicia com 2 jogadores (humano + mentor)
        if (
            getattr(game, 'tutorial', False)
            and not game.started
            and len(game.players) >= 2
        ):
            game.started = True
            game.finished = False
            game.finished_at = None
            game.winner = None
            game._game_over_emitted = False
            broadcast_system_message(
                game_id,
                '🎓 Tutorial iniciado! Você treina contra o Mentor (fácil). Veja as dicas no painel.',
            )
            socketio.emit('game_started', {
                'game_id': game_id,
                'tutorial': True,
            }, room=game_id)
            from twilight.game.ai import schedule_bot_turn
            schedule_bot_turn(game_id, delay=1.2)
    else:
        emit('error', {'message': 'Não foi possível entrar no jogo'})

@socketio.on('leave_game')
def handle_leave_game(data):
    """Jogador sai voluntariamente do jogo"""
    game_id = (data or {}).get('game_id')
    
    # Obter username do token
    username = get_current_user()
    if not username:
        emit('error', {'message': 'Usuário não autenticado'})
        return
    
    if game_id not in games:
        emit('error', {'message': 'Jogo não encontrado'})
        return
    
    game = games[game_id]

    if username not in game.player_data:
        # ainda limpa ponteiro da conta se sobrou
        clear_user_game(username, game_id)
        emit('error', {'message': 'Jogador não encontrado'})
        return

    # Criador-espectador não está em game.players: remove_player() não o vê.
    if (
        username == game.creator
        and username not in game.players
        and (game.player_data.get(username) or {}).get('spectator')
    ):
        game.remove_spectator(username)
        broadcast_system_message(game_id, f'{username} saiu da sala')
        clear_user_game(username, game_id)
        close_game(
            game_id,
            message=f'O criador da sala saiu. A sala {game_id} foi fechada.',
            notify=True,
        )
        emit('force_redirect', {
            'url': '/',
            'message': 'A sala foi fechada porque o criador saiu.'
        }, room=game_id)
        leave_room(game_id)
        return

    # Remover jogador
    success, was_creator, winner = game.remove_player(username)
    broadcast_system_message(game_id, f'{username} saiu da sala')
    
    # Limpar jogo atual da conta do usuário
    clear_user_game(username, game_id)
    
    if was_creator:
        close_game(
            game_id,
            message=f'O criador da sala saiu. A sala {game_id} foi fechada.',
            notify=True,
        )
        emit('force_redirect', {
            'url': '/',
            'message': 'A sala foi fechada porque o criador saiu.'
        }, room=game_id)
    else:
        emit('player_left', {
            **lobby_payload(game),
            'username': username,
            'message': f'{username} saiu do jogo'
        }, room=game_id)

        # Último em pé por desistência → vitória + rematch na mesma sala
        if winner:
            already = getattr(game, '_game_over_emitted', False)
            game.end_game(winner)
            if not already:
                game._game_over_emitted = True
                winner_name = game.player_data.get(winner, {}).get('name', winner)
                _emit_game_over_and_rematch(game_id, game, winner, winner_name)

        # Sala vazia (ninguém restou) → fecha
        if game_id in games and len(games[game_id].players) == 0:
            close_game(game_id, message=f'Sala {game_id} vazia — fechada.', notify=False)
    
    # Remover da sala
    leave_room(game_id)

@socketio.on('get_game_state')
def handle_get_game_state(data):
    game_id = (data or {}).get('game_id')
    
    if game_id not in games:
        emit('error', {'message': 'Jogo não encontrado'})
        return
    
    game = games[game_id]
    username = game.get_player_by_socket(request.sid)
    
    if not username:
        emit('error', {'message': 'Jogador não encontrado'})
        return
    
    # Determinar o jogador da vez
    current_turn_username = None
    if game.players and game.current_turn < len(game.players):
        current_turn_username = game.players[game.current_turn]
    
    # Verificar se é espectador
    is_spectator = game.player_data[username].get('spectator', False)
    
    # Filtrar informações para o jogador
    state = {
        'game_id': game_id,
        'started': game.started,
        'finished': bool(getattr(game, 'finished', False)),
        'winner': getattr(game, 'winner', None),
        'winner_name': (
            game.player_data.get(game.winner, {}).get('name')
            if getattr(game, 'winner', None) and game.winner in game.player_data
            else getattr(game, 'winner', None)
        ),
        'time_of_day': game.time_of_day,
        'time_cycle': game.time_cycle,
        'current_turn': current_turn_username,
        'players': {},
        'deck_count': len(game.deck),
        'graveyard_count': len(game.graveyard),
        'is_spectator': is_spectator,
        'spectators': [],
        'modifiers': list(game.modifiers or []),
        'attack_slot_count': getattr(game, 'attack_slot_count', 3),
        'defense_slot_count': getattr(game, 'defense_slot_count', 6),
        'tutorial': bool(getattr(game, 'tutorial', False)),
        'starting_life': getattr(game, 'starting_life', 1200),
        'day_cycle_length': getattr(game, 'day_cycle_length', 24),
        'first_round': bool(getattr(game, 'first_round', False)),
        # Inteiro: o cliente mostra "Preparação (x/total)" no badge de turno.
        'players_acted': len(getattr(game, 'players_acted', ()) or ()),
        'attacks_blocked': bool(getattr(game, 'attacks_blocked', False)),
    }
    
    # Coletar lista de espectadores
    for uname, data in game.player_data.items():
        if data.get('spectator', False) and uname != username:
            state['spectators'].append({
                'username': uname,
                'name': data['name']
            })
    
    # Informações de todos os jogadores
    for uname in game.players:
        if uname in game.player_data:
            player_data = game.player_data[uname]
            
            # Para cada carta em campo, verificar se precisa ofuscar
            attack_bases = []
            for card in player_data['attack_bases']:
                if card:
                    attack_bases.append(game.get_card_for_player(card, username, uname))
                else:
                    attack_bases.append(None)
            
            defense_bases = []
            for card in player_data['defense_bases']:
                if card:
                    defense_bases.append(game.get_card_for_player(card, username, uname))
                else:
                    defense_bases.append(None)
            
            player_info = {
                'name': player_data['name'],
                'username': uname,
                'life': player_data['life'] if not player_data.get('dead', False) else 0,
                'attack_bases': attack_bases,
                'defense_bases': defense_bases,
                'talisman_count': game.get_player_talismans_count(uname),
                'runes': game.get_player_runes_count(uname),
                'gold': int(player_data.get('gold', 0) or 0),
                'dead': player_data.get('dead', False),
                'observer': player_data.get('observer', False),
                'afk': bool(player_data.get('afk', False)),
                'is_bot': bool(player_data.get('is_bot', False)),
                'bot_difficulty': (
                    (player_data.get('bot_difficulty') or 'normal')
                    if player_data.get('is_bot') else None
                ),
            }
            
            # Informações privadas apenas para o próprio jogador (não para espectadores)
            if uname == username and not is_spectator and not player_info.get('dead', False):
                player_info['hand'] = player_data['hand']
                player_info['equipment'] = player_data['equipment']
                player_info['talismans'] = player_data['talismans']
                player_info['inventory'] = player_data.get('inventory', [])
                player_info['attacked_this_turn'] = bool(
                    player_data.get('attacked_this_turn', False)
                )
                # Ofertas relâmpago são privadas: cada jogador só vê as suas.
                player_info['flash_offers'] = game.get_flash_offers(uname)
            
            state['players'][uname] = player_info
    
    emit('game_state', state)

@socketio.on('get_graveyard')
def handle_get_graveyard(data):
    """Retorna lista de cartas no cemitério"""
    game_id = (data or {}).get('game_id')

    if game_id not in games:
        emit('error', {'message': 'Jogo não encontrado'})
        return
    
    game = games[game_id]
    username = game.get_player_by_socket(request.sid)
    
    if not username:
        emit('error', {'message': 'Jogador não encontrado'})
        return
    
    graveyard_cards = game.get_graveyard_cards()
    
    emit('graveyard_list', {
        'cards': graveyard_cards,
        'count': len(graveyard_cards),
        'silent': bool((data or {}).get('silent')),
    })

@socketio.on('get_spells')
def handle_get_spells(data):
    """Retorna lista de feitiços disponíveis para o jogador"""
    game_id = (data or {}).get('game_id')
    
    if game_id not in games:
        emit('error', {'message': 'Jogo não encontrado'})
        return
    
    game = games[game_id]
    username = game.get_player_by_socket(request.sid)
    
    if not username:
        emit('error', {'message': 'Jogador não encontrado'})
        return
    
    spells_data = game.get_available_spells(username)
    
    emit('spells_list', spells_data)

@socketio.on('get_rituals')
def handle_get_rituals(data):
    """Retorna lista de rituais disponíveis para o jogador"""
    game_id = (data or {}).get('game_id')
    
    if game_id not in games:
        emit('error', {'message': 'Jogo não encontrado'})
        return
    
    game = games[game_id]
    # player_data é indexado por username (não pelo socket id)
    username = game.get_player_by_socket(request.sid) or get_current_user()
    
    if not username or username not in game.player_data:
        emit('error', {'message': 'Jogador não encontrado'})
        return
    
    rituals = game.get_available_rituals(username) or []
    
    emit('rituals_list', {
        'rituals': rituals,
        'count': len(rituals)
    })

@socketio.on('spectate_game')
def handle_spectate_game(data):
    """Entrar como espectador em um jogo em andamento"""
    game_id = (data or {}).get('game_id')
    
    # Obter username do token
    username = get_current_user()
    if not username:
        emit('error', {'message': 'Usuário não autenticado'})
        return
    
    if game_id not in games:
        emit('error', {'message': 'Jogo não encontrado'})
        return
    
    game = games[game_id]
    
    # Verificar se já está como jogador
    if username in game.players:
        # Já é jogador, fazer reconnect normal
        socketio.emit('reconnect_game', {'game_id': game_id})
        return
    
    # Verificar se já é espectador
    if username in game.player_data and game.player_data[username].get('spectator', False):
        # Atualizar socket
        game.reconnect_player(request.sid, username)
        join_room(game_id)
        emit('spectate_success', {
            'username': username,
            'game_started': game.started,
            'spectator': True
        })
        return
    
    # Adicionar como novo espectador
    success, message = game.add_spectator(request.sid, username)
    
    if success:
        join_room(game_id)
        broadcast_system_message(game_id, f'👁️ {username} entrou como espectador')
        
        # Atualizar jogo atual na conta (opcional para espectadores)
        update_user_game(username, game_id)
        
        # Lista de jogadores para o espectador
        players_list = lobby_players(game)
        
        # Notificar todos que um espectador entrou
        emit('spectator_joined', {
            **lobby_payload(game),
            'username': username,
            'players': players_list,
            'spectator': True
        }, room=game_id)
        
        # Notificar o espectador
        emit('spectate_success', {
            'username': username,
            'game_started': game.started,
            'spectator': True
        })
    else:
        emit('error', {'message': message})

@socketio.on('reconnect_game')
def handle_reconnect_game(data):
    """Gerencia reconexão de jogadores"""
    game_id = (data or {}).get('game_id')
    
    # Obter username do token
    username = get_current_user()
    if not username:
        emit('error', {'message': 'Usuário não autenticado'})
        return

    if game_id not in games:
        emit('error', {'message': 'Jogo não encontrado'})
        return
    
    game = games[game_id]
    game.last_action_at = time.time()

    # Mesmo tratamento do join_game: dono-espectador não entra em players[].
    if (
        username == game.creator
        and getattr(game, 'creator_spectator', False)
        and username not in game.player_data
        and not game.started
    ):
        game.set_creator_spectator(True)

    # Tentar reconectar
    result = game.reconnect_player(request.sid, username)
    
    if result['success']:
        # Adicionar à sala
        join_room(game_id)
        update_user_game(username, game_id)

        emit('player_joined', {
            **lobby_payload(game),
            'username': username,
            'reconnected': True
        }, room=game_id)
        if game.started:
            broadcast_system_message(game_id, f'{username} reconectou ao jogo')
        else:
            broadcast_system_message(game_id, f'{username} entrou na sala')
        
        emit('reconnect_success', {
            'username': username,
            'game_started': game.started,
            'finished': bool(getattr(game, 'finished', False)),
            'winner': getattr(game, 'winner', None),
            'winner_name': None,
            'spectator': bool(result.get('spectator')),
            'creator_spectator': bool(getattr(game, 'creator_spectator', False)),
        })
    else:
        # Se não estava na partida mas a sala está em lobby, tenta entrar
        if not game.started and username not in game.player_data:
            joined = (
                game.set_creator_spectator(True)[0]
                if username == game.creator and getattr(game, 'creator_spectator', False)
                else game.add_player(request.sid, username)
            )
            if joined:
                join_room(game_id)
                update_user_game(username, game_id)
                broadcast_system_message(game_id, f'{username} entrou na sala')
                emit('player_joined', {
                    **lobby_payload(game),
                    'username': username,
                }, room=game_id)
                emit('reconnect_success', {
                    'username': username,
                    'game_started': False,
                    'finished': False,
                    'spectator': bool((game.player_data.get(username) or {}).get('spectator')),
                    'creator_spectator': bool(getattr(game, 'creator_spectator', False)),
                })
                return
        emit('error', {'message': result['message']})

@socketio.on('ping_game')
def handle_ping_game(data):
    """Mantém a conexão ativa e verifica se jogador ainda está no jogo"""
    game_id = (data or {}).get('game_id')
    player_id = (data or {}).get('player_id')
    
    if game_id in games:
        game = games[game_id]
        if player_id in game.player_data:
            # Jogador ainda está no jogo
            emit('pong_game', {'status': 'ok'})
        else:
            emit('pong_game', {'status': 'player_not_found'})

@socketio.on('send_chat_message')
def handle_send_chat_message(data):
    """Envia mensagem de chat para a sala"""
    game_id = (data or {}).get('game_id')
    message = (data or {}).get('message', '').strip()
    
    if not game_id or not message:
        emit('chat_error', {'message': 'Mensagem vazia'})
        return
    
    # Sala precisa existir ANTES de acessar atributos dela
    if game_id not in games:
        emit('chat_error', {'message': 'Sala não encontrada'})
        return
    
    game = games[game_id]
    
    if not game.chat_enabled:
        emit('chat_error', {'message': 'Chat desabilitado nesta sala'})
        return
    
    username = get_current_user() or game.get_player_by_socket(request.sid)
    if not username:
        emit('chat_error', {'message': 'Usuário não identificado'})
        return
    
    # Só quem está na sala (jogador ou espectador) pode conversar
    if username not in game.player_data:
        emit('chat_error', {'message': 'Você não está nesta sala'})
        return
    
    # Limitar tamanho da mensagem
    if len(message) > 500:
        emit('chat_error', {'message': 'Mensagem muito longa (máx. 500 caracteres)'})
        return
    
    # Adicionar mensagem ao histórico
    censored_message = add_chat_message(game_id, username, message, is_system=False)
    
    # Emitir para toda a sala
    emit('chat_message', {
        'username': username,
        'message': censored_message,
        'timestamp': now_sp_str('%H:%M:%S'),
        'is_system': False
    }, room=game_id)

@socketio.on('get_chat_history')
def handle_get_chat_history(data):
    """Retorna o histórico de mensagens do chat (só para quem está na sala)"""
    game_id = (data or {}).get('game_id')
    
    if not game_id:
        emit('chat_history', {'messages': []})
        return
    
    username = get_current_user()
    if not username:
        emit('chat_history', {'messages': []})
        return
    
    game = games.get(game_id)
    if not game or username not in game.player_data:
        emit('chat_history', {'messages': []})
        return
    
    messages = list(chat_messages.get(game_id, []))
    emit('chat_history', {'messages': messages})

@socketio.on('player_action')
def handle_player_action(data):
    game_id = (data or {}).get('game_id')
    action = (data or {}).get('action')
    params = (data or {}).get('params', {}) or {}
    
    # Verificar autenticação
    username = get_current_user()
    if not username:
        emit('error', {'message': 'Usuário não autenticado'})
        return
    
    if game_id not in games:
        emit('error', {'message': 'Jogo não encontrado'})
        return
    
    game = games[game_id]
    
    # Verificar se o socket corresponde ao username
    socket_username = game.get_player_by_socket(request.sid)
    if socket_username != username:
        emit('error', {'message': 'Sessão inválida'})
        return
    
    if not game.started:
        emit('error', {'message': 'O jogo ainda não começou'})
        return

    # Partida já acabou — não processar mais ações (evita spam de game_over)
    if getattr(game, 'finished', False):
        emit('action_error', {
            'message': 'A partida já terminou.',
            'player_name': username,
            'action': action,
            'timestamp': now_sp_str('%H:%M:%S'),
            'game_finished': True,
            'winner': getattr(game, 'winner', None),
        })
        return
    
    if username not in game.player_data:
        emit('error', {'message': 'Jogador não encontrado'})
        return
    
    if game.player_data[username].get('dead', False):
        emit('error', {'message': 'Você está morto e não pode mais realizar ações.'})
        return

    if game.player_data[username].get('afk', False):
        emit('action_error', {
            'message': 'Você está AFK. Clique em "Retomar controle" para jogar.',
            'player_name': username,
            'action': action,
            'timestamp': now_sp_str('%H:%M:%S'),
        })
        return

    # Transferir ouro e comprar ofertas são ações sociais: podem ocorrer
    # fora do seu turno.
    if action not in ('transfer_gold', 'buy_offer') and game.players[game.current_turn] != username:
        emit('error', {'message': 'Não é o seu turno'})
        return

    result = None
    player_name = username
    timestamp = now_sp_str('%H:%M:%S')
    log_message = ""
    fog = bool(getattr(game, 'has_fog', lambda: False)()) if hasattr(game, 'has_fog') else (
        'fog_of_war' in (game.modifiers or [])
    )
    
    try:
        if action == 'draw':
            result = game.draw_card(player_name)
            if result and result.get('success'):
                log_message = f"📥 {player_name} comprou uma carta"

        elif action == 'transfer_gold':
            result = game.transfer_gold(
                player_name,
                params.get('target_id') or params.get('target_player_id'),
                params.get('amount'),
            )
            if result and result.get('success'):
                log_message = result.get('message') or f"💰 {player_name} transferiu ouro"

        elif action == 'buy_offer':
            result = game.buy_flash_offer(
                player_name,
                params.get('offer_id') or params.get('id'),
            )
            if result and result.get('success'):
                log_message = result.get('message') or f"⚡ {player_name} comprou uma oferta"

        elif action == 'play_card':
            result = game.play_card(player_name, params['card_id'], params['position_type'], params['position_index'])
            if result and result.get('success'):
                card_name = result.get('card', {}).get('name', 'uma carta')
                pos = params.get('position_type') or 'campo'
                if fog:
                    # não revela nome/tipo da carta jogada
                    where = {
                        'attack': 'no ataque',
                        'defense': 'na defesa',
                        'equipment': 'no equipamento',
                    }.get(pos, 'no campo')
                    log_message = f"🎴 {player_name} jogou uma carta {where} (névoa)"
                else:
                    log_message = f"🎴 {player_name} jogou {card_name}"

        elif action == 'attack':
            target_id = params['target_id']
            context = capture_context(game, player_name, target_id)
            result = game.attack(player_name, target_id)
            if result and result.get('success'):
                attacker_name = display_name(game, player_name)
                target_name = result.get('target_name') or display_name(game, target_id) or 'um oponente'
                # Dados públicos só para a animação de dano na carta do alvo.
                # Mesmo sob névoa todos precisam saber quem mudou de vida.
                result['visual_damage'] = result.get('damage_to_player', 0)
                result['visual_target'] = result.get('target')
                result['visual_target_name'] = target_name
                if result.get('attack_cancelled'):
                    log_message = f"⚔️ {attacker_name} atacou {target_name}, mas o ataque foi cancelado!"
                elif result.get('damage_reflected'):
                    log_message = f"⚔️ {attacker_name} atacou {target_name} e o dano foi refletido!"
                elif fog:
                    log_message = f"⚔️ {attacker_name} atacou {target_name} sob a névoa"
                else:
                    log_message = f"⚔️ {attacker_name} atacou {target_name}"
                detail = create_report(game, player_name, target_id, result, context=context)
                # Sempre no chat da sala (todos veem sem Swal); detalhes vão por HTTP.
                broadcast_system_message(game_id, log_message, detail=detail)

        elif action == 'equip_item':
            result = game.equip_item_to_creature(
                player_name,
                params['item_card_id'],
                params['creature_card_id'],
                params.get('soul_card_id'),
            )
            if result and result.get('success'):
                if fog:
                    log_message = f"🔰 {player_name} equipou um item (névoa)"
                else:
                    log_message = f"🔰 {player_name} equipou {result.get('item', 'um item')} em {result.get('creature', 'uma criatura')}"

        elif action == 'unequip_item':
            result = game.unequip_item_from_creature(
                player_name, params['item_card_id'], params['creature_card_id']
            )
            if result and result.get('success'):
                if fog:
                    log_message = f"🔰 {player_name} desequipou um item (névoa)"
                    result = dict(result)
                    result.pop('item', None)
                    result.pop('creature', None)
                    result['message'] = 'Item desequipado e devolvido à mão (névoa)'
                else:
                    log_message = (
                        f"🔰 {player_name} desequipou {result.get('item', 'um item')} "
                        f"de {result.get('creature', 'uma criatura')}"
                    )

        elif action == 'cast_spell':
            result = game.cast_spell(player_name, params['spell_id'], params.get('target_player_id'), params.get('target_card_id'))
            if result and result.get('success'):
                spell_name = result.get('spell', {}).get('name', 'um feitiço')
                if fog:
                    log_message = f"✨ {player_name} usou um feitiço (névoa)"
                else:
                    log_message = f"✨ {player_name} usou {spell_name}"

        elif action == 'use_item':
            result = game.use_item(
                player_name,
                params.get('card_id') or params.get('item_id'),
                params.get('target_card_id'),
            )
            if result and result.get('success'):
                if fog:
                    log_message = f"🩹 {player_name} usou um item (névoa)"
                else:
                    log_message = (
                        f"🩹 {player_name} usou {result.get('item', 'um item')} "
                        f"em {result.get('target', 'uma criatura')}"
                    )

        elif action == 'call_centaurs':
            result = game.call_centaurs(player_name)
            if result and result.get('success'):
                if fog:
                    log_message = f"🐎 {player_name} usou CHAMAR CENTAUROS"
                else:
                    log_message = f"🐎 {player_name} usou CHAMAR CENTAUROS e coletou {result.get('centaurs_collected', 0)} centauro(s)"

        elif action == 'ritual':
            result = game.perform_ritual(player_name, params['ritual_id'], params.get('target_player_id'))
            if result and result.get('success'):
                log_message = f"📿 {player_name} realizou um ritual" if fog else (
                    f"📿 {player_name} realizou {result.get('message', 'um ritual')}"
                )

        elif action == 'swap_positions':
            result = game.swap_positions(
                player_name, 
                params['pos1_type'], 
                params['pos1_index'], 
                params['pos2_type'], 
                params['pos2_index']
            )
            if result and result.get('success'):
                log_message = f"🔄 {player_name} trocou posições das cartas"

        elif action == 'move_card':
            result = game.move_card(player_name, params['from_type'], params['from_index'], params['to_type'], params['to_index'])
            if result and result.get('success'):
                log_message = f"↔️ {player_name} moveu uma carta"

        elif action == 'prophet_curse':
            result = game.prophet_curse(
                player_name, 
                params['target_player_id'], 
                params['target_card_id']
            )
            if result and result.get('success'):
                if fog:
                    log_message = (
                        f"🔮 {player_name} amaldiçoou uma criatura de "
                        f"{result.get('target_player', 'um oponente')} (morre em 2 rodadas)"
                    )
                else:
                    log_message = f"🔮 {player_name} amaldiçou {result.get('target_card', 'uma carta')} de {result.get('target_player', 'um oponente')} (morre em 2 rodadas)"

        elif action == 'revive':
            # Verificar se params['card_id'] existe
            card_id = params.get('card_id') or params.get('target_card_id')
            if not card_id:
                emit('action_error', {
                    'message': 'ID da carta não fornecido',
                    'player_name': player_name,
                    'action': action,
                    'timestamp': timestamp
                })
                return
            
            result = game.revive_from_graveyard(player_name, card_id)
            if result and result.get('success'):
                card_name = result.get('card', {}).get('name', 'uma carta')
                log_message = (
                    f"🔄 {player_name} reviveu uma carta do cemitério"
                    if fog else f"🔄 {player_name} reviveu {card_name} do cemitério"
                )

        elif action == 'flip_card':
            result = game.flip_card(player_name, params['position_type'], params['position_index'])
            if result and result.get('success'):
                log_message = f"🔄 {player_name} desvirou uma carta"

        elif action == 'oracle':
            result = game.perform_oracle(player_name, params['target_id'])
            if result and result.get('success'):
                log_message = f"👁️ {player_name} realizou um oráculo"

        elif action == 'toggle_time':
            result = game.toggle_time_of_day(player_name)
            if result and result.get('success'):
                log_message = f"🔥 {player_name} usou a habilidade da Fênix para mudar o ciclo para {result['new_time'].upper()}"

        elif action == 'end_turn':
            game.next_turn()
            next_player_name = game.players[game.current_turn]
            next_player_name = game.player_data[next_player_name]['name']
            result = {'success': True, 'next_turn': next_player_name}
        
        if result and result.get('success'):
            # Atividade: alimenta o timeout de turno do reaper
            game.last_action_at = time.time()
            # A preparação termina quando cada jogador conclui um turno,
            # inclusive quem não fez nenhuma jogada.
            first_round_ended = game.register_action(player_name, action)
            
            if first_round_ended:
                result['first_round_ended'] = True
                # Notificar todos que a primeira rodada terminou
                emit('first_round_ended', {
                    'message': '🎉 PREPARAÇÃO CONCLUÍDA! Todos terminaram o turno, ataques liberados!'
                }, room=game_id)
            
            # Resultado público sob névoa: os detalhes de combate (poder, dano,
            # vida, cartas destruídas) só vão para quem atacou e quem foi
            # atacado. O restante da sala recebe uma versão sem esses dados —
            # antes o payload completo era emitido para todos (vazamento real,
            # não só de UI).
            base_payload = {
                'player_id': player_name,
                'player_name': player_name,
                'action': action,
                'log_message': log_message,
                'timestamp': timestamp,
                'fog': fog,
            }
            if fog and action == 'attack' and isinstance(result, dict):
                sensitive = (
                    'total_attack', 'damage_to_player', 'target_life',
                    'cards_destroyed', 'cards_damaged', 'cards_healed',
                    'creature_effects', 'trap_effects', 'reflected_damage',
                )
                stripped = {k: v for k, v in result.items() if k not in sensitive}
                stripped['fog'] = True

                target_name = (
                    result.get('target')
                    or result.get('target_name')
                    or result.get('original_target')
                )
                target_sid = game.get_socket_id(target_name) if target_name else None
                involved_sids = [sid for sid in (request.sid, target_sid) if sid]

                socketio.emit(
                    'action_success',
                    dict(base_payload, result=stripped),
                    room=game_id,
                    skip_sid=involved_sids,
                )
                for sid in involved_sids:
                    socketio.emit('action_success', dict(base_payload, result=result), to=sid)
            else:
                emit('action_success', dict(base_payload, result=result), room=game_id)
            
            # Só emite game_over UMA vez por partida
            already_emitted = getattr(game, '_game_over_emitted', False)
            winner = game.check_winner()
            if winner and not already_emitted and getattr(game, 'finished', False):
                game._game_over_emitted = True
                winner_name = game.player_data[winner]['name']
                # Mantém a sala: modal de vitória + reset para lobby (mesmo id/mods)
                _emit_game_over_and_rematch(game_id, game, winner, winner_name)
            elif action == 'end_turn':
                # se o próximo for bot (tutorial / IA), agenda o turno
                from twilight.game.ai import schedule_bot_turn
                schedule_bot_turn(game_id, delay=0.8)

            # Persiste imediatamente: um redeploy logo após a jogada não perde
            # mão, deck, efeitos, turno nem chat.
            try:
                from twilight.game.persistence import snapshot_game
                snapshot_game(game_id)
            except Exception:
                pass
        else:
            error_msg = result['message'] if result else 'Ação inválida'
            emit('action_error', {
                'message': error_msg,
                'player_name': player_name,
                'action': action,
                'timestamp': timestamp
            })
            
    except Exception as e:
        import traceback
        traceback.print_exc()
        emit('action_error', {
            'message': f'Erro interno: {str(e)}',
            'player_name': player_name,
            'action': action,
            'timestamp': timestamp
        })



