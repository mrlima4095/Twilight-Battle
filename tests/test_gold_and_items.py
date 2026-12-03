"""Ouro de partida, recompensas de caça e itens consumíveis."""
from twilight.cards.definitions import CARDS, STARTING_GOLD
from twilight.game.engine import Game


def _game():
    g = Game('TGOLD', 'alice')
    g.add_player('s1', 'alice')
    g.add_player('s2', 'bob')
    g.started = True
    g.current_turn = 0
    g.first_round = False
    g.attacks_blocked = False
    g.time_of_day = 'night'
    g.time_cycle = 1
    g.turn_actions_used = {'alice': {}, 'bob': {}}
    g.player_data['alice']['hand'] = []
    g.player_data['bob']['hand'] = []
    g.player_data['bob']['life'] = 5000
    return g


def _card(instance_id, card_id, attack=0, life=1, **extra):
    card = {
        'instance_id': instance_id,
        'id': card_id,
        'name': card_id,
        'type': 'creature',
        'attack': attack,
        'life': life,
    }
    card.update(extra)
    return card


def test_ouro_inicial_do_jogador():
    g = _game()

    assert g.player_data['alice']['gold'] == STARTING_GOLD
    assert g.player_data['bob']['gold'] == STARTING_GOLD


def test_transferencia_de_ouro_move_valor_e_valida_limites():
    g = _game()
    g.player_data['alice']['gold'] = 100
    g.player_data['bob']['gold'] = 0

    result = g.transfer_gold('alice', 'bob', 40)
    assert result['success'] is True
    assert g.player_data['alice']['gold'] == 60
    assert g.player_data['bob']['gold'] == 40

    assert g.transfer_gold('alice', 'bob', 0)['success'] is False
    assert g.transfer_gold('alice', 'bob', 61)['success'] is False
    assert g.transfer_gold('alice', 'alice', 10)['success'] is False
    assert g.transfer_gold('alice', 'fantasma', 10)['success'] is False
    assert g.player_data['alice']['gold'] == 60
    assert g.player_data['bob']['gold'] == 40


def test_transferencia_de_ouro_nao_sai_de_jogador_derrotado():
    g = _game()
    g.player_data['alice']['dead'] = True

    result = g.transfer_gold('alice', 'bob', 10)

    assert result['success'] is False
    assert g.player_data['bob']['gold'] == STARTING_GOLD


def test_abater_dragao_paga_recompensa_em_ouro():
    g = _game()
    g.player_data['alice']['attack_bases'][0] = _card(
        'atk', 'orc', attack=2000, life=512
    )
    g.player_data['bob']['defense_bases'][0] = _card(
        'def', 'dragao', attack=250, life=1, original_life=1500
    )
    initial_gold = g.player_data['alice']['gold']

    result = g.attack('alice', 'bob')

    assert result['success'] is True
    assert g.player_data['bob']['defense_bases'][0] is None
    assert g.player_data['alice']['gold'] == initial_gold + CARDS['dragao']['bounty']


def test_abater_fenix_paga_recompensa_e_deixa_ovo():
    g = _game()
    g.player_data['alice']['attack_bases'][0] = _card(
        'atk', 'orc', attack=1000, life=512
    )
    g.player_data['bob']['defense_bases'][0] = _card(
        'def', 'fenix', attack=1500, life=1, original_life=5000
    )
    initial_gold = g.player_data['alice']['gold']

    result = g.attack('alice', 'bob')

    assert result['success'] is True
    assert g.player_data['alice']['gold'] == initial_gold + CARDS['fenix']['bounty']
    assert any(
        item.get('id') == 'ovo_fenix'
        for item in g.player_data['bob'].get('inventory') or []
    )


def test_carta_sem_recompensa_nao_paga_ouro():
    g = _game()
    g.player_data['alice']['attack_bases'][0] = _card(
        'atk', 'orc', attack=2000, life=512
    )
    g.player_data['bob']['defense_bases'][0] = _card(
        'def', 'elfo', attack=50, life=1, original_life=512
    )
    initial_gold = g.player_data['alice']['gold']

    result = g.attack('alice', 'bob')

    assert result['success'] is True
    assert g.player_data['alice']['gold'] == initial_gold


def test_campo_bounty_da_criatura_define_a_recompensa():
    g = _game()
    g.player_data['alice']['attack_bases'][0] = _card(
        'atk', 'orc', attack=2000, life=512
    )
    g.player_data['bob']['defense_bases'][0] = _card(
        'def', 'dragao', attack=250, life=1, original_life=1500, bounty=999
    )
    initial_gold = g.player_data['alice']['gold']

    result = g.attack('alice', 'bob')

    assert result['success'] is True
    assert g.player_data['alice']['gold'] == initial_gold + 999


def test_ninfa_lorem_paga_o_proprio_bounty_mesmo_com_id_ninfa():
    g = _game()
    lore = dict(CARDS['ninfa_lorem'])
    lore.update(instance_id='lore1', life=1)
    g.player_data['alice']['attack_bases'][0] = _card(
        'atk', 'orc', attack=2000, life=512
    )
    g.player_data['bob']['defense_bases'][0] = lore
    initial_gold = g.player_data['alice']['gold']

    result = g.attack('alice', 'bob')

    assert result['success'] is True
    assert g.player_data['alice']['gold'] == initial_gold + CARDS['ninfa_lorem']['bounty']


def test_kit_medico_e_item_consumivel_de_acao_propria():
    g = _game()
    player = g.player_data['alice']
    player['attack_bases'][0] = _card(
        'alvo1', 'elfo', attack=50, life=100, original_life=512
    )
    player['hand'] = [{
        'instance_id': 'kit1',
        'id': 'kit_medico',
        'name': 'Kit Médico',
        'type': 'item',
        'heal_amount': 512,
    }]

    assert CARDS['kit_medico']['type'] == 'item'

    result = g.use_item('alice', 'kit1', target_card_id='alvo1')

    assert result['success'] is True
    assert player['attack_bases'][0]['life'] == 512
    assert player['hand'] == []
    assert any(card.get('id') == 'kit_medico' for card in g.graveyard)
    assert g.turn_actions_used['alice']['item'] == 1
    assert g.turn_actions_used.get('alice', {}).get('spell', 0) == 0

    # Só um item por turno, mesmo com outro kit na mão.
    player['hand'] = [{
        'instance_id': 'kit2',
        'id': 'kit_medico',
        'name': 'Kit Médico',
        'type': 'item',
    }]
    assert g.use_item('alice', 'kit2', target_card_id='alvo1')['success'] is False
    assert player['hand'][0]['instance_id'] == 'kit2'
