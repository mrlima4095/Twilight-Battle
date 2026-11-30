"""Edição administrativa das bases de ataque/defesa."""

from twilight.auth.service import update_account
from twilight.cards.definitions import CARDS
from twilight.game.engine import Game
from twilight.state import games


def _setup(client, admin, host, game_id):
    r = client.post('/api/register', json={'username': admin, 'password': 'pass1234'})
    assert r.get_json()['success'] is True, r.get_json()
    update_account(admin, {'admin_level': 1})
    game = Game(game_id, host)
    game.add_player(f'sid-{host}', host)
    games[game_id] = game
    return game


def _field(client, game_id, target, body):
    return client.post(f'/api/admin/game/{game_id}/player/{target}/field', json=body)


def test_admin_coloca_carta_em_campo(client):
    game = _setup(client, 'field_admin_set', 'field_host_set', 'FIELDSET')
    host = 'field_host_set'

    r = _field(client, 'FIELDSET', host, {
        'action': 'set', 'position_type': 'attack', 'position_index': 0,
        'card_id': 'orc',
    })
    assert r.status_code == 200
    data = r.get_json()
    assert data['success'] is True
    assert game.player_data[host]['attack_bases'][0]['id'] == 'orc'


def test_admin_remove_carta_de_campo(client):
    game = _setup(client, 'field_admin_remove', 'field_host_remove', 'FIELDREM')
    host = 'field_host_remove'
    game.player_data[host]['defense_bases'][0] = dict(CARDS['elfo'])

    r = _field(client, 'FIELDREM', host, {
        'action': 'remove', 'position_type': 'defense', 'position_index': 0,
    })
    assert r.status_code == 200
    data = r.get_json()
    assert data['success'] is True
    assert game.player_data[host]['defense_bases'][0] is None
    assert game.graveyard


def test_admin_remove_slot_vazio_nao_da_500(client):
    _setup(client, 'field_admin_empty', 'field_host_empty', 'FIELDEMPTY')
    host = 'field_host_empty'

    r = _field(client, 'FIELDEMPTY', host, {
        'action': 'remove', 'position_type': 'attack', 'position_index': 0,
    })
    assert r.status_code == 200
    data = r.get_json()
    assert data['success'] is True
    assert 'vazia' in data['message'].lower()


def test_admin_rejeita_posicao_nao_inteira(client):
    _setup(client, 'field_admin_badpos', 'field_host_badpos', 'FIELDBAD')
    host = 'field_host_badpos'

    r = _field(client, 'FIELDBAD', host, {
        'action': 'remove', 'position_type': 'attack', 'position_index': '0',
    })
    assert r.status_code == 400
    assert r.get_json()['success'] is False
