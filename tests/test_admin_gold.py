"""Controle administrativo do ouro (economia da sala)."""

from twilight.auth.service import update_account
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


def _gold(client, game_id, target, body):
    return client.post(f'/api/admin/game/{game_id}/player/{target}/modify-gold', json=body)


def test_admin_da_e_remove_ouro_por_delta(client):
    game = _setup(client, 'gold_admin_delta', 'gold_host_delta', 'GOLDDELTA')
    host = 'gold_host_delta'
    game.player_data[host]['gold'] = 100

    r = _gold(client, 'GOLDDELTA', host, {'delta': 40})
    assert r.status_code == 200
    assert r.get_json()['new_gold'] == 140
    assert game.player_data[host]['gold'] == 140

    r = _gold(client, 'GOLDDELTA', host, {'delta': -90})
    assert r.status_code == 200
    assert r.get_json()['new_gold'] == 50
    assert game.player_data[host]['gold'] == 50


def test_admin_define_ouro_exato_e_nao_fica_negativo(client):
    game = _setup(client, 'gold_admin_set', 'gold_host_set', 'GOLDSET')
    host = 'gold_host_set'

    r = _gold(client, 'GOLDSET', host, {'new_gold': 777})
    assert r.status_code == 200
    assert game.player_data[host]['gold'] == 777

    r = _gold(client, 'GOLDSET', host, {'new_gold': -10})
    assert r.status_code == 200
    assert game.player_data[host]['gold'] == 0


def test_admin_rejeita_ouro_invalido(client):
    game = _setup(client, 'gold_admin_bad', 'gold_host_bad', 'GOLDBAD')
    host = 'gold_host_bad'

    r = _gold(client, 'GOLDBAD', host, {'new_gold': 'muito'})
    assert r.status_code == 400
    assert r.get_json()['success'] is False
    assert game.player_data[host]['gold'] == 100


def test_admin_estado_do_jogo_expoe_ouro(client):
    game = _setup(client, 'gold_admin_state', 'gold_host_state', 'GOLDSTATE')
    host = 'gold_host_state'
    game.player_data[host]['gold'] = 321

    r = client.get('/api/admin/game/GOLDSTATE/state')
    assert r.status_code == 200
    data = r.get_json()
    assert data['game']['player_data'][host]['gold'] == 321


def test_admin_lista_cartas_expoe_recompensa(client):
    _setup(client, 'gold_admin_cards', 'gold_host_cards', 'GOLDCARDS')

    r = client.get('/api/admin/cards/list')
    assert r.status_code == 200
    cards = {c['id']: c for c in r.get_json()['cards']}
    assert cards['dragao']['bounty'] == 40
    assert cards['elfo']['bounty'] == 0


def test_painel_admin_e_clique_no_ouro_estao_ligados():
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    admin = (root / 'templates' / 'security' / 'admin.html').read_text()
    assert 'id="modify-gold-modal"' in admin
    assert 'openModifyGoldModal(' in admin
    assert 'submitModifyGold()' in admin
    assert 'modify-gold' in admin

    game_html = (root / 'templates' / 'game' / 'game.html').read_text()
    assert 'id="player-gold-stat"' in game_html
    assert 'onclick="openGoldTransferModal()"' in game_html
    assert 'id="transfer-gold-btn"' not in game_html
