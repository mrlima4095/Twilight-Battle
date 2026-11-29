"""Logs de ataque legíveis e relatório detalhado no chat."""
from twilight.game import ai
from twilight.game import chat as chat_module
from twilight.game.attack_reports import (
    capture_context,
    create_report,
    get_report,
    render_report_html,
)
from twilight.game.engine import Game
from twilight.state import chat_messages, games


def _user(app, username):
    client = app.test_client()
    r = client.post('/api/register', json={
        'username': username,
        'password': 'pass1234',
    })
    assert r.get_json()['success'] is True
    return client


def _create_game(client, **extra):
    payload = {'max_players': 4, **extra}
    r = client.post('/api/create-game', json=payload)
    assert r.status_code == 200
    return r.get_json()['game_id']


def _make_game(game_id='ATTACKREPORT1', modifiers=None):
    game = Game(game_id, 'report_host', {
        'max_players': 4,
        'modifiers': modifiers or [],
    })
    for username, name in (('alice', 'Alice'), ('bob', 'Bob')):
        game.add_player(f'sid-{username}', username)
        game.player_data[username]['name'] = name
    return game


def test_bot_attack_log_uses_display_name_and_omits_damage(monkeypatch):
    game = _make_game('BOTATTACKLOG1')
    for username, name in (('bot_3', 'Bot 3'), ('bot_4', 'Bot 4')):
        game.add_player(f'sid-{username}', username)
        game.player_data[username]['name'] = name

    monkeypatch.setattr(game, 'attack', lambda attacker, target: {
        'success': True,
        'target': target,
        'target_name': 'Bot 4',
        'total_attack': 350,
        'damage_to_player': 0,
        'cards_destroyed': [],
    })
    broadcast = []
    monkeypatch.setattr(
        ai, 'broadcast_system_message',
        lambda game_id, message, **kwargs: broadcast.append((game_id, message, kwargs)),
    )

    ok, result, log = ai._run_one_action(game, 'bot_3', {
        'action': 'attack',
        'params': {'target_id': 'bot_4'},
    })

    assert ok is True
    assert result['success'] is True
    assert log == '⚔️ Bot 3 atacou Bot 4'
    assert 'bot_3' not in log
    assert 'dano' not in log.lower()
    assert broadcast[0][0] == game.game_id
    assert broadcast[0][1] == log
    assert broadcast[0][2]['detail']['kind'] == 'attack'


def test_chat_keeps_attack_detail_for_history_and_live_messages(monkeypatch):
    game = _make_game('CHATDETAIL1')
    games[game.game_id] = game
    emitted = []
    monkeypatch.setattr(
        chat_module.socketio, 'emit',
        lambda event, data, **kwargs: emitted.append((event, data)),
    )
    detail = {'kind': 'attack', 'report_id': 'relatorio123'}

    chat_module.broadcast_system_message(
        game.game_id, '⚔️ Alice atacou Bob', detail=detail,
    )

    assert chat_messages[game.game_id][-1]['detail'] == detail
    assert emitted[-1][0] == 'chat_message'
    assert emitted[-1][1]['detail'] == detail
    assert 'dano' not in emitted[-1][1]['message'].lower()


def test_attack_report_hides_private_and_fog_data_by_viewer():
    game = _make_game('FOGREPORT1', modifiers=['fog_of_war'])
    alice = game.player_data['alice']
    bob = game.player_data['bob']
    alice['hand'] = [{'name': 'Carta Secreta Alice', 'type': 'creature', 'life': 10}]
    bob['hand'] = [{'name': 'Carta Secreta Bob', 'type': 'creature', 'life': 20}]
    alice['attack_bases'][0] = {'name': 'Atacante Visível', 'type': 'creature', 'life': 30}
    bob['defense_bases'][0] = {
        'name': 'Armadilha Espelho',
        'type': 'trap',
        'original_trap_name': 'Armadilha Espelho',
    }

    result = {
        'success': True,
        'target': 'bob',
        'target_name': 'Bob',
        'total_attack': 500,
        'damage_to_player': 100,
        'target_life': 1100,
        'cards_destroyed': ['Carta Destruída'],
        'log': ['golpe secreto'],
    }
    detail = create_report(game, 'alice', 'bob', result, capture_context(game, 'alice', 'bob'))
    report = get_report(detail['report_id'], game.game_id)
    assert report is not None

    # A mão literal nunca entra no relatório: só o campo (bases) é capturado.
    context = report['context']
    assert 'attacker_hand' not in context
    assert 'target_hand' not in context
    assert 'attacker_bases' in context and 'target_bases' in context

    alice_html = render_report_html(report, 'alice')
    # A mão nunca aparece, nem para o próprio dono: só o campo é exibido.
    assert 'Carta Secreta Alice' not in alice_html
    assert 'Carta Secreta Bob' not in alice_html
    assert 'Mão do' not in alice_html
    assert 'Atacante Visível' in alice_html
    assert 'Armadilha Espelho' not in alice_html

    bob_html = render_report_html(report, 'bob')
    assert 'Carta Secreta Bob' not in bob_html
    assert 'Carta Secreta Alice' not in bob_html
    assert 'Mão do' not in bob_html
    assert 'Armadilha Espelho' in bob_html
    assert 'Atacante Visível' not in bob_html

    spectator_html = render_report_html(report, 'spectator')
    for secret in (
        'Carta Secreta Alice', 'Carta Secreta Bob', 'Atacante Visível',
        'Armadilha Espelho', 'Carta Destruída', 'golpe secreto',
    ):
        assert secret not in spectator_html
    assert 'Mão do' not in spectator_html

    admin_html = render_report_html(report, 'spectator', viewer_is_admin=True)
    assert 'Carta Secreta Alice' not in admin_html
    assert 'Carta Secreta Bob' not in admin_html
    assert 'Mão do' not in admin_html
    assert 'Armadilha Espelho' in admin_html


def test_attack_report_endpoint_requires_room_membership(app, monkeypatch):
    host = _user(app, 'rep_host_5')
    game_id = _create_game(host)
    outsider = _user(app, 'rep_out_5')
    watcher = _user(app, 'rep_watch_5')
    admin = _user(app, 'rep_admin_5')
    game = games[game_id]
    assert game.add_spectator('sid-report-watcher', 'rep_watch_5')[0] is True

    detail = create_report(game, game.creator, game.creator, {
        'success': True,
        'target': game.creator,
        'target_name': 'rep_host_5',
        'total_attack': 1,
    })
    url = f'/api/games/{game_id}/attack-report/{detail["report_id"]}'

    r = outsider.get(url)
    assert r.status_code == 403

    r = watcher.get(url)
    assert r.status_code == 200
    assert r.get_json()['success'] is True

    monkeypatch.setattr(
        'twilight.routes.games.is_admin',
        lambda username: username == 'rep_admin_5',
    )
    r = admin.get(url)
    assert r.status_code == 200
    assert r.get_json()['success'] is True


def test_spectator_template_has_chat_compact_slots_and_separate_piles(app):
    host = _user(app, 'spectate_ui_host')
    game_id = _create_game(host)

    html = host.get(f'/spectate/{game_id}').get_data(as_text=True)
    for marker in (
        'id="chat-container"',
        'id="chat-messages"',
        'id="chat-input"',
        "socket.on('chat_message'",
        "socket.on('chat_history'",
        "socket.emit('get_chat_history'",
        'chat_minimized_${gameId}',
        'chat_pos_${gameId}',
        'card-tooltip',
        'is-inspecting',
        'function showDeckInfo()',
        'onclick="showGraveyard()"',
    ):
        assert marker in html
    assert 'onclick="showGraveyard()"' not in html.split('id="deck-pile"')[1].split('>')[0]
    assert html.index('class="graveyard-info"') < html.index('id="opponents-area"')

    game_html = host.get(f'/game/{game_id}').get_data(as_text=True)
    for marker in (
        'openAttackReport(detail.report_id)',
        'data.detail',
        'chat-message.attack-report',
    ):
        assert marker in game_html
