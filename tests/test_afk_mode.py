"""Modo AFK: um bot joga no lugar do humano até ele retomar o controle."""
from pathlib import Path

from flask import request

from twilight.game import ai
from twilight.game.engine import Game
from twilight.sockets import handlers
from twilight.state import games

ROOT = Path(__file__).resolve().parents[1]


def _user(app, username):
    client = app.test_client()
    r = client.post('/api/register', json={
        'username': username, 'password': 'pass1234',
    })
    assert r.get_json()['success'] is True
    return client


def _create_game(client, **extra):
    payload = {'max_players': 2, **extra}
    r = client.post('/api/create-game', json=payload)
    assert r.status_code == 200
    return r.get_json()['game_id']


def test_afk_toggle_requires_started_game_and_schedules_ai(app, monkeypatch):
    host = _user(app, 'afk_route_host')
    other = _user(app, 'afk_route_other')
    game_id = _create_game(host)
    game = games[game_id]

    # Antes de começar, ninguém tem turno para a IA assumir.
    r = host.post(f'/api/games/{game_id}/afk', json={'enabled': True})
    assert r.status_code == 400

    game.add_player('sid-afk-host', 'afk_route_host')
    game.add_player('sid-afk-guest', 'afk_route_guest')

    calls = []
    monkeypatch.setattr(
        'twilight.routes.games.schedule_bot_turn',
        lambda gid, delay=0.4, **kwargs: calls.append((gid, delay)),
    )
    assert host.post(f'/start-game/{game_id}').get_json()['success'] is True
    game.current_turn = game.players.index('afk_route_host')
    calls.clear()

    r = host.post(f'/api/games/{game_id}/afk', json={'enabled': True})
    assert r.status_code == 200
    data = r.get_json()
    assert data['success'] is True
    assert data['afk'] is True
    assert game.player_data['afk_route_host']['afk'] is True
    assert calls and calls[0][0] == game_id

    # Desligar não deve agendar outro turno de IA.
    r = host.post(f'/api/games/{game_id}/afk', json={'enabled': False})
    assert r.status_code == 200
    assert r.get_json()['afk'] is False
    assert game.player_data['afk_route_host']['afk'] is False
    assert len(calls) == 1

    # Quem não é jogador da partida não pode mexer no AFK dos outros.
    r = other.post(f'/api/games/{game_id}/afk', json={'enabled': True})
    assert r.status_code == 403

    games.pop(game_id, None)


def test_afk_player_cannot_act_manually(app, monkeypatch):
    game_id = 'AFK-ACT'
    game = Game(game_id, 'afk_actor')
    game.add_player('sid-afk-actor', 'afk_actor')
    game.add_player('sid-afk-other', 'afk_other')
    game.started = True
    game.current_turn = 0
    game.player_data['afk_actor']['afk'] = True
    game.player_data['afk_actor']['hand'] = []
    game.socket_to_username['sid-afk-actor'] = 'afk_actor'
    games[game_id] = game

    emitted = {}

    def fake_emit(event, data=None, **kwargs):
        emitted.setdefault(event, []).append(data)

    monkeypatch.setattr(handlers, 'get_current_user', lambda: 'afk_actor')
    monkeypatch.setattr(handlers, 'emit', fake_emit)

    try:
        with app.test_request_context('/'):
            request.sid = 'sid-afk-actor'
            handlers.handle_player_action({
                'game_id': game_id,
                'action': 'draw',
                'params': {},
            })
    finally:
        games.pop(game_id, None)

    assert 'action_error' in emitted
    assert 'AFK' in emitted['action_error'][0]['message']
    assert game.player_data['afk_actor']['hand'] == []


def test_game_state_exposes_afk_flag(app, monkeypatch):
    game_id = 'AFK-STATE'
    game = Game(game_id, 'afk_state')
    game.add_player('sid-afk-state', 'afk_state')
    game.add_player('sid-afk-state-other', 'afk_state_other')
    game.started = True
    game.current_turn = 0
    game.player_data['afk_state']['afk'] = True
    game.socket_to_username['sid-afk-state'] = 'afk_state'
    games[game_id] = game

    emitted = {}

    def fake_emit(event, data=None, **kwargs):
        emitted.setdefault(event, []).append(data)

    monkeypatch.setattr(handlers, 'get_current_user', lambda: 'afk_state')
    monkeypatch.setattr(handlers, 'emit', fake_emit)

    try:
        with app.test_request_context('/'):
            request.sid = 'sid-afk-state'
            handlers.handle_get_game_state({'game_id': game_id})
    finally:
        games.pop(game_id, None)

    player = emitted['game_state'][0]['players']['afk_state']
    assert player['afk'] is True
    assert emitted['game_state'][0]['players']['afk_state_other']['afk'] is False


def test_run_bot_turn_plays_for_afk_human(monkeypatch):
    game_id = 'AFK-RUN'
    game = Game(game_id, 'afk_runner')
    game.add_player('sid-afk-runner', 'afk_runner')
    game.add_player('sid-afk-rival', 'afk_rival')
    game.started = True
    game.first_round = False
    game.attacks_blocked = False
    game.current_turn = game.players.index('afk_runner')
    game.player_data['afk_runner']['afk'] = True
    game.player_data['afk_runner']['hand'] = []
    games[game_id] = game

    monkeypatch.setattr(ai.socketio, 'sleep', lambda *a, **k: None)
    monkeypatch.setattr(ai.socketio, 'emit', lambda *a, **k: None)
    monkeypatch.setattr(ai, 'schedule_bot_turn', lambda *a, **k: None)
    monkeypatch.setattr(ai, '_persist_turn', lambda *a, **k: None)
    monkeypatch.setattr(ai.random, 'random', lambda: 0.0)

    try:
        ai.run_bot_turn(game_id)
    finally:
        games.pop(game_id, None)

    assert game.current_turn == game.players.index('afk_rival')
    assert len(game.player_data['afk_runner']['hand']) == 1
    assert getattr(game, '_ai_turn_running', False) is False


def test_run_bot_turn_stops_when_player_returns_mid_turn(monkeypatch):
    game_id = 'AFK-RETURN'
    game = Game(game_id, 'afk_return')
    game.add_player('sid-afk-return', 'afk_return')
    game.add_player('sid-afk-next', 'afk_next')
    game.started = True
    game.first_round = False
    game.attacks_blocked = False
    game.current_turn = 0
    game.player_data['afk_return']['afk'] = True
    game.player_data['afk_return']['hand'] = []
    games[game_id] = game

    monkeypatch.setattr(ai.socketio, 'sleep', lambda *a, **k: None)
    monkeypatch.setattr(ai.socketio, 'emit', lambda *a, **k: None)
    monkeypatch.setattr(ai, 'schedule_bot_turn', lambda *a, **k: None)
    monkeypatch.setattr(ai, '_persist_turn', lambda *a, **k: None)
    monkeypatch.setattr(ai.random, 'random', lambda: 0.0)

    original = ai._run_one_action
    actions = []

    def spy(game_obj, bot, step):
        result = original(game_obj, bot, step)
        actions.append(step['action'])
        # Jogador clicou em "Retomar controle" logo após a primeira ação.
        game_obj.player_data[bot]['afk'] = False
        return result

    monkeypatch.setattr(ai, '_run_one_action', spy)

    try:
        ai.run_bot_turn(game_id)
    finally:
        games.pop(game_id, None)

    assert actions == ['draw']
    assert game.current_turn == 0
    assert getattr(game, '_ai_turn_running', False) is False


def test_run_bot_turn_does_nothing_when_player_is_not_afk(monkeypatch):
    game_id = 'AFK-IDLE'
    game = Game(game_id, 'afk_idle')
    game.add_player('sid-afk-idle', 'afk_idle')
    game.add_player('sid-afk-wait', 'afk_wait')
    game.started = True
    game.current_turn = 0
    games[game_id] = game

    monkeypatch.setattr(ai.socketio, 'sleep', lambda *a, **k: None)
    monkeypatch.setattr(ai.socketio, 'emit', lambda *a, **k: None)
    monkeypatch.setattr(ai, 'schedule_bot_turn', lambda *a, **k: None)
    monkeypatch.setattr(ai, '_persist_turn', lambda *a, **k: None)

    try:
        ai.run_bot_turn(game_id)
    finally:
        games.pop(game_id, None)

    assert game.current_turn == 0


def test_afk_ui_and_help_are_exposed(app):
    host = _user(app, 'afk_ui_host')
    game_id = _create_game(host)

    try:
        html = host.get(f'/game/{game_id}').get_data(as_text=True)
        for marker in (
            'id="afk-btn"',
            '/api/games/${gameId}/afk',
            'Retomar controle',
            'currentPlayerIsAfk',
            'setAfkMode',
        ):
            assert marker in html
    finally:
        games.pop(game_id, None)

    help_html = (ROOT / 'templates' / 'game' / 'docs' / 'help.html').read_text()
    rules_html = (ROOT / 'templates' / 'game' / 'docs' / 'rules.html').read_text()
    assert '😴 Ficar AFK' in help_html
    assert '🎮 Retomar controle' in help_html
    assert '😴 Ficar AFK' in rules_html
