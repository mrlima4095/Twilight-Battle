"""Dono da sala pode assistir à partida sem jogar."""
from flask import request

from twilight.sockets import handlers
from twilight.state import games


def _user(app, username):
    client = app.test_client()
    r = client.post('/api/register', json={
        'username': username, 'password': 'pass1234',
    })
    assert r.get_json()['success'] is True
    return client


def _create_game(client, max_players=4, **extra):
    payload = {'max_players': max_players, **extra}
    r = client.post('/api/create-game', json=payload)
    assert r.status_code == 200
    return r.get_json()['game_id']


def _capture_sockets(monkeypatch, username, sid='sid-host-spec'):
    """Isola os handlers Socket.IO para chamada direta em teste."""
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

    return emitted, type('Ctx', (), {'sid': sid})()


def test_create_game_accepts_creator_spectator(app):
    host = _user(app, 'spec_create_host')
    game_id = _create_game(host, creator_spectator=True)
    game = games[game_id]
    assert game.creator_spectator is True
    assert game.config['creator_spectator'] is True
    assert game.players == []
    assert 'spec_create_host' not in game.players


def test_toggle_creator_spectator_is_host_only_and_lobby_only(app, monkeypatch):
    host = _user(app, 'spec_toggle_host')
    other = _user(app, 'spec_toggle_other')
    game_id = _create_game(host)

    r = other.post(f'/api/games/{game_id}/creator-spectator', json={'spectator': True})
    assert r.status_code == 401

    r = host.post(f'/api/games/{game_id}/creator-spectator', json={'spectator': True})
    assert r.status_code == 200
    data = r.get_json()
    assert data['success'] is True
    assert data['creator_spectator'] is True
    game = games[game_id]
    assert 'spec_toggle_host' not in game.players
    assert game.player_data['spec_toggle_host']['spectator'] is True
    assert game.player_data['spec_toggle_host']['observer'] is True
    assert game.player_data['spec_toggle_host']['hand'] == []

    r = host.post(f'/api/games/{game_id}/creator-spectator', json={'spectator': False})
    assert r.status_code == 200
    assert games[game_id].creator_spectator is False
    assert 'spec_toggle_host' in games[game_id].players

    monkeypatch.setattr('twilight.routes.games.schedule_bot_turn', lambda *a, **k: None)
    games[game_id].add_player('sid-bot', 'spec_toggle_bot')
    assert host.post(f'/start-game/{game_id}').get_json()['success'] is True
    r = host.post(f'/api/games/{game_id}/creator-spectator', json={'spectator': True})
    assert r.status_code == 400
    assert 'antes' in r.get_json()['message']


def test_creator_spectator_lets_bots_fill_every_slot_and_start(app, monkeypatch):
    host = _user(app, 'spec_bots_host')
    game_id = _create_game(host, creator_spectator=True)
    monkeypatch.setattr('twilight.routes.games.schedule_bot_turn', lambda *a, **k: None)

    r = host.post(f'/api/games/{game_id}/bots', json={
        'action': 'fill', 'difficulty': 'hard', 'count': 99,
    })
    data = r.get_json()
    assert data['success'] is True
    assert data['players_count'] == 4
    assert data['bots_count'] == 4

    r = host.post(f'/start-game/{game_id}')
    assert r.get_json()['success'] is True
    game = games[game_id]
    assert game.started is True
    assert 'spec_bots_host' not in game.players
    assert game.player_data['spec_bots_host']['spectator'] is True
    assert game.current_turn < len(game.players)
    assert game.players[game.current_turn] != 'spec_bots_host'

    game.reset_to_lobby(last_winner=game.players[0])
    assert game.creator_spectator is True
    assert 'spec_bots_host' not in game.players
    assert game.player_data['spec_bots_host']['spectator'] is True


def test_join_game_registers_creator_as_spectator(app, monkeypatch):
    host = _user(app, 'spec_join_host')
    game_id = _create_game(host, creator_spectator=True)
    emitted, ctx = _capture_sockets(monkeypatch, 'spec_join_host')

    with app.test_request_context('/'):
        request.sid = ctx.sid
        handlers.handle_join_game({'game_id': game_id})

    game = games[game_id]
    assert 'spec_join_host' not in game.players
    assert game.player_data['spec_join_host']['spectator'] is True
    assert emitted['reconnect_success'][0]['spectator'] is True
    lobby = emitted['player_joined'][0]
    assert lobby['creator_spectator'] is True
    assert any(s['username'] == 'spec_join_host' for s in lobby['spectators'])


def test_creator_spectator_get_game_state_has_no_private_data(app, monkeypatch):
    host = _user(app, 'spec_state_host')
    game_id = _create_game(host, creator_spectator=True)
    monkeypatch.setattr('twilight.routes.games.schedule_bot_turn', lambda *a, **k: None)
    host.post(f'/api/games/{game_id}/bots', json={
        'action': 'fill', 'difficulty': 'easy', 'count': 2,
    })
    host.post(f'/start-game/{game_id}')
    game = games[game_id]
    game.socket_to_username['sid-spec-state'] = 'spec_state_host'
    game.player_data['spec_state_host']['socket_id'] = 'sid-spec-state'

    emitted, ctx = _capture_sockets(monkeypatch, 'spec_state_host', 'sid-spec-state')
    with app.test_request_context('/'):
        request.sid = ctx.sid
        handlers.handle_get_game_state({'game_id': game_id})

    state = emitted['game_state'][0]
    assert state['is_spectator'] is True
    assert 'spec_state_host' not in state['players']
    assert state['current_turn'] in game.players
    for player in state['players'].values():
        assert 'hand' not in player
        assert 'equipment' not in player
        assert 'inventory' not in player


def test_creator_spectator_leaving_closes_room(app, monkeypatch):
    host = _user(app, 'spec_leave_host')
    game_id = _create_game(host, creator_spectator=True)
    game = games[game_id]
    game.set_creator_spectator(True)
    game.socket_to_username['sid-spec-leave'] = 'spec_leave_host'
    game.player_data['spec_leave_host']['socket_id'] = 'sid-spec-leave'

    emitted, ctx = _capture_sockets(monkeypatch, 'spec_leave_host', 'sid-spec-leave')
    closed = []
    monkeypatch.setattr(handlers, 'close_game', lambda gid, **kw: closed.append((gid, kw)))

    with app.test_request_context('/'):
        request.sid = ctx.sid
        handlers.handle_leave_game({'game_id': game_id})

    assert closed and closed[0][0] == game_id
    assert emitted['force_redirect'][0]['url'] == '/'
    assert 'spec_leave_host' not in game.player_data


def test_templates_expose_creator_spectator_controls(app):
    host = _user(app, 'spec_ui_host')
    game_id = _create_game(host)

    game_html = host.get(f'/game/{game_id}').get_data(as_text=True)
    for marker in (
        'id="creator-spectator-toggle"',
        '/creator-spectator`',
        'creator_spectator',
        'gameState.is_spectator',
    ):
        assert marker in game_html

    # A escolha de assistir sem jogar agora é feita só dentro da sala.
    index_html = host.get('/').get_data(as_text=True)
    assert 'id="create-creator-spectator"' not in index_html
