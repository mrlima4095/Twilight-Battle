"""Configuração do lobby pelo dono e chat/estado para espectadores."""
from flask import request

from twilight.game.chat import add_chat_message
from twilight.sockets import handlers
from twilight.state import chat_messages, games


def _user(app, username):
    client = app.test_client()
    r = client.post('/api/register', json={
        'username': username, 'password': 'pass1234',
    })
    assert r.get_json()['success'] is True
    return client


def _create_game(client, **extra):
    payload = {'max_players': 6, **extra}
    r = client.post('/api/create-game', json=payload)
    assert r.status_code == 200
    return r.get_json()['game_id']


def _capture(monkeypatch, username, sid):
    emitted = {}

    def fake_emit(event, data=None, **kwargs):
        emitted.setdefault(event, []).append(data)

    monkeypatch.setattr(handlers, 'get_current_user', lambda: username)
    monkeypatch.setattr(handlers, 'emit', fake_emit)
    monkeypatch.setattr(handlers, 'join_room', lambda *a, **k: None)
    monkeypatch.setattr(handlers, 'leave_room', lambda *a, **k: None)
    monkeypatch.setattr(handlers, 'update_user_game', lambda *a, **k: None)
    monkeypatch.setattr(handlers, 'clear_user_game', lambda *a, **k: None)
    monkeypatch.setattr(handlers, 'broadcast_system_message', lambda *a, **k: None)
    return emitted


def test_lobby_config_is_host_only_lobby_only_and_validated(app, monkeypatch):
    host = _user(app, 'cfg_host_1')
    other = _user(app, 'cfg_other_1')
    game_id = _create_game(host)
    url = f'/api/games/{game_id}/config'

    assert other.post(url, json={'max_players': 4}).status_code == 401

    r = host.post(url, json={
        'max_players': 4,
        'modifiers': ['hardcore', 'war_front', 'fast_cycle', 'no_first_round'],
    })
    assert r.status_code == 200
    data = r.get_json()
    assert data['success'] is True
    assert data['max_players'] == 4
    assert set(data['modifiers']) == {'hardcore', 'war_front', 'fast_cycle', 'no_first_round'}

    game = games[game_id]
    assert game.max_players == 4
    assert game.starting_life == 600
    assert game.attack_slot_count == 5
    assert game.day_cycle_length == 6
    assert game.first_round is False
    assert game.attacks_blocked is False

    assert host.post(url, json={'modifiers': ['mod_inexistente']}).status_code == 400
    assert host.post(url, json={'max_players': 1}).status_code == 400
    assert host.post(url, json={'max_players': 13}).status_code == 400
    assert host.post(url, json={'max_players': 'abc'}).status_code == 400

    for index in range(3):
        game.add_player(f'sid-cfg-{index}', f'cfg_player_{index}')
    r = host.post(url, json={'max_players': 2})
    assert r.status_code == 400
    assert 'Remova' in r.get_json()['message']

    monkeypatch.setattr('twilight.routes.games.schedule_bot_turn', lambda *a, **k: None)
    assert host.post(f'/start-game/{game_id}').get_json()['success'] is True
    assert host.post(url, json={'max_players': 12}).status_code == 400


def test_slot_modifiers_reach_game_state(app, monkeypatch):
    username = 'cfg_host_slots'
    host = _user(app, username)
    game_id = _create_game(host)
    game = games[game_id]
    game.add_player('sid-cfg-host-slots', username)
    game.add_player('sid-cfg-bot-slots', 'cfg_bot_slots')

    r = host.post(f'/api/games/{game_id}/config', json={
        'max_players': 2,
        'modifiers': ['war_front', 'open_field'],
    })
    assert r.status_code == 200

    emitted = _capture(monkeypatch, username, 'sid-cfg-host-slots')
    with app.test_request_context('/'):
        request.sid = 'sid-cfg-host-slots'
        handlers.handle_get_game_state({'game_id': game_id})

    state = emitted['game_state'][0]
    assert state['attack_slot_count'] == 5
    assert state['defense_slot_count'] == 1
    player = state['players'][username]
    assert len(player['attack_bases']) == 5
    assert len(player['defense_bases']) == 1


def test_lobby_config_redeals_hands_and_preserves_bots_and_spectator(app):
    host = _user(app, 'cfg_host_2')
    game_id = _create_game(host, creator_spectator=True)
    url = f'/api/games/{game_id}/config'

    r = host.post(f'/api/games/{game_id}/bots', json={
        'action': 'fill', 'difficulty': 'hard', 'count': 2,
    })
    assert r.get_json()['success'] is True

    r = host.post(url, json={'max_players': 5, 'modifiers': ['big_hand']})
    assert r.status_code == 200
    game = games[game_id]
    assert game.max_players == 5
    assert game.starting_hand_size == 8
    assert len(game.players) == 2
    for player in game.players:
        assert game.player_data[player]['is_bot'] is True
        assert game.player_data[player]['name'].startswith('Bot ')
        assert game.player_data[player]['bot_difficulty'] == 'hard'
        assert len(game.player_data[player]['hand']) == 8

    assert 'cfg_host_2' not in game.players
    assert game.player_data['cfg_host_2']['spectator'] is True
    assert game.player_data['cfg_host_2']['hand'] == []
    assert r.get_json()['spectators'][0]['username'] == 'cfg_host_2'


def test_game_state_reports_players_acted(app, monkeypatch):
    host = _user(app, 'cfg_host_3')
    game_id = _create_game(host, max_players=3)
    game = games[game_id]
    game.add_player('sid-cfg-host', 'cfg_host_3')
    game.add_player('sid-cfg-bot', 'cfg_bot_3')
    monkeypatch.setattr('twilight.routes.games.schedule_bot_turn', lambda *a, **k: None)
    assert host.post(f'/start-game/{game_id}').get_json()['success'] is True

    # Uma ação isolada não conta como turno completo.
    assert game.register_action('cfg_host_3', 'draw_card') is False
    assert game.first_round is True
    game.register_action('cfg_host_3', 'end_turn')
    emitted = _capture(monkeypatch, 'cfg_host_3', 'sid-cfg-host')
    with app.test_request_context('/'):
        request.sid = 'sid-cfg-host'
        handlers.handle_get_game_state({'game_id': game_id})

    state = emitted['game_state'][0]
    assert state['players_acted'] == 1
    assert state['first_round'] is True

    game.register_action('cfg_bot_3', 'end_turn')
    with app.test_request_context('/'):
        request.sid = 'sid-cfg-host'
        handlers.handle_get_game_state({'game_id': game_id})
    assert emitted['game_state'][1]['first_round'] is False
    assert emitted['game_state'][1]['players_acted'] == 2


def test_join_game_auto_spectator_can_use_chat(app, monkeypatch):
    host = _user(app, 'cfg_host_4')
    other = _user(app, 'cfg_player_4')
    watcher = _user(app, 'cfg_watch_4')
    game_id = _create_game(host, max_players=3)
    games[game_id].add_player('sid-cfg-host', 'cfg_host_4')
    games[game_id].add_player('sid-cfg-player', 'cfg_player_4')
    monkeypatch.setattr('twilight.routes.games.schedule_bot_turn', lambda *a, **k: None)
    assert host.post(f'/start-game/{game_id}').get_json()['success'] is True
    add_chat_message(game_id, 'cfg_host_4', 'mensagem antes do espectador')

    emitted = _capture(monkeypatch, 'cfg_watch_4', 'sid-cfg-watch')
    with app.test_request_context('/'):
        request.sid = 'sid-cfg-watch'
        handlers.handle_join_game({'game_id': game_id})

    game = games[game_id]
    assert 'cfg_watch_4' not in game.players
    assert game.player_data['cfg_watch_4']['spectator'] is True
    assert emitted['spectate_success'][0]['spectator'] is True
    assert emitted['spectator_joined'][0]['username'] == 'cfg_watch_4'

    with app.test_request_context('/'):
        request.sid = 'sid-cfg-watch'
        handlers.handle_get_chat_history({'game_id': game_id})
    history = emitted['chat_history'][0]['messages']
    assert any(msg['message'] == 'mensagem antes do espectador' for msg in history)

    with app.test_request_context('/'):
        request.sid = 'sid-cfg-watch'
        handlers.handle_send_chat_message({
            'game_id': game_id, 'message': 'olá da arquibancada',
        })
    assert emitted['chat_message'][0]['username'] == 'cfg_watch_4'
    assert emitted['chat_message'][0]['message'] == 'olá da arquibancada'

    chat_messages[game_id].clear()


def test_templates_expose_lobby_config_and_spectator_chat(app):
    host = _user(app, 'cfg_host_ui')
    game_id = _create_game(host)
    html = host.get(f'/game/{game_id}').get_data(as_text=True)
    for marker in (
        'id="waiting-room"',
        'class="waiting-room-columns"',
        'id="player-names"',
        'id="lobby-max-players"',
        'id="lobby-modifiers-list"',
        'id="lobby-save-config-btn"',
        'requestChatHistory()',
        "socket.on('spectate_success'",
        'players_acted',
        '!viewingAsSpectator',
    ):
        assert marker in html
