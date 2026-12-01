"""Testes do motor: jogadas inválidas não podem consumir cartas."""
import time

from twilight.cards.definitions import CARDS
from twilight.game.engine import Game
from twilight.game import session as session_mod
from twilight.state import games


def _game():
    g = Game('TGAME1', 'alice')
    g.add_player('s1', 'alice')
    g.add_player('s2', 'bob')
    g.started = True
    g.current_turn = 0
    return g


def _creature(instance_id):
    return {
        'instance_id': instance_id,
        'id': 'dragao',
        'name': 'Dragão',
        'type': 'creature',
        'attack': 5,
        'life': 5,
    }


def test_mao_inicial_garante_uma_criatura_mesmo_com_topo_sem_criaturas():
    """Mão inicial não pode começar sem criatura por azar de draw."""
    g = Game('TGAME-INIT', 'alice')
    g.starting_hand_size = 5
    criaturas = [_creature(f'c{i}') for i in range(3)]
    runas = [
        {'instance_id': f'r{i}', 'id': 'runa', 'name': 'Runa', 'type': 'rune'}
        for i in range(20)
    ]
    # deck.pop() tira do fim: sem a garantia a mão seria só runas.
    g.deck = criaturas + runas

    g.add_player('s1', 'alice')

    hand = g.player_data['alice']['hand']
    assert len(hand) == 5
    assert sum(card['type'] == 'creature' for card in hand) == 1
    assert len(g.deck) == 18
    assert any(card['type'] == 'creature' for card in g.deck)


def test_mao_inicial_sem_criatura_no_baralho_nao_quebra():
    g = Game('TGAME-NOCRIT', 'alice')
    g.deck = [
        {'instance_id': f'r{i}', 'id': 'runa', 'name': 'Runa', 'type': 'rune'}
        for i in range(10)
    ]

    g.add_player('s1', 'alice')

    hand = g.player_data['alice']['hand']
    assert len(hand) == 5
    assert all(card['type'] == 'rune' for card in hand)


def test_modificadores_de_mao_respeitam_tamanho_e_garantia():
    vazia = Game('TGAME-EMPTY', 'empty_host', config={'modifiers': ['empty_hand']})
    vazia.add_player('s-empty', 'empty_host')
    assert vazia.player_data['empty_host']['hand'] == []

    grande = Game('TGAME-BIG', 'big_host', config={'modifiers': ['big_hand']})
    grande.add_player('s-big', 'big_host')
    hand = grande.player_data['big_host']['hand']
    assert len(hand) == 8
    assert any(card['type'] == 'creature' for card in hand)


def test_play_card_occupied_position_keeps_card():
    """Jogada para posição ocupada falha SEM perder a carta da mão."""
    g = _game()
    alice = g.player_data['alice']
    alice['attack_bases'][0] = {'instance_id': 'x', 'id': 'x', 'type': 'creature', 'name': 'Ocupante'}
    alice['hand'] = [_creature('c1')]

    res = g.play_card('alice', 'c1', 'attack', 0)
    assert res['success'] is False
    assert any(c['instance_id'] == 'c1' for c in alice['hand']), 'carta foi perdida!'

    # Agora a posição está livre: jogada válida consome a carta
    alice['attack_bases'][0] = None
    res = g.play_card('alice', 'c1', 'attack', 0)
    assert res['success'] is True
    assert not any(c['instance_id'] == 'c1' for c in alice['hand'])
    assert alice['attack_bases'][0] is not None


def test_play_card_out_of_bounds_keeps_card():
    g = _game()
    alice = g.player_data['alice']
    alice['hand'] = [_creature('c1')]
    res = g.play_card('alice', 'c1', 'attack', 99)
    assert res['success'] is False
    assert any(c['instance_id'] == 'c1' for c in alice['hand'])


def test_perform_ritual_failed_keeps_card():
    """Ritual que falha as condições não pode consumir a carta."""
    g = _game()
    alice = g.player_data['alice']
    # sem Apofis/Mago Negro -> Ritual 157 sempre falha
    alice['hand'] = [{'instance_id': 'r1', 'id': 'ritual_157', 'type': 'ritual', 'name': 'Ritual 157'}]

    res = g.perform_ritual('alice', 'ritual_157', target_username='bob')
    assert res['success'] is False
    assert any(c['instance_id'] == 'r1' for c in alice['hand']), 'ritual foi perdido!'


def test_get_available_rituals_returns_list_not_none():
    """O bug era retornar None (sem `return`), derrubando o handler."""
    g = _game()
    result = g.get_available_rituals('alice')
    assert isinstance(result, list)


def test_reaper_closes_abandoned_lobby(monkeypatch):
    """Lobby sem nenhum socket humano há muito tempo deve ser removido."""
    monkeypatch.setattr(session_mod, 'ABANDONED_LOBBY_TTL_SECONDS', 3600)
    monkeypatch.setattr(session_mod, 'FINISHED_ROOM_TTL_SECONDS', 900)
    g = Game('ABAND-TEST', 'alice')
    g.created_at = time.time() - 999999
    g.empty_since = time.time() - 999999
    games['ABAND-TEST'] = g
    try:
        session_mod.cleanup_stale_games()
        assert 'ABAND-TEST' not in games
    finally:
        games.pop('ABAND-TEST', None)


def test_reaper_times_out_stuck_turn(monkeypatch):
    """Turno humano parado além do limite avança automaticamente."""
    monkeypatch.setattr(session_mod, 'TURN_TIMEOUT_SECONDS', 60)
    g = _game()
    g.last_action_at = time.time() - 999999
    games['TGAME1'] = g
    try:
        acted = session_mod.enforce_turn_timeout()
        assert any(a['player'] == 'alice' for a in acted)
        assert g.current_turn == 1
    finally:
        games.pop('TGAME1', None)


def _kit_game(field_card_id, life=100):
    g = _game()
    player = g.player_data['alice']
    player['attack_bases'][0] = {
        'instance_id': 'alvo1',
        'id': field_card_id,
        'name': field_card_id,
        'type': 'creature',
        'attack': 50,
        'life': life,
        'original_life': CARDS.get(field_card_id, {}).get('life', 512),
    }
    player['hand'] = [{
        'instance_id': 'kit1',
        'id': 'kit_medico',
        'name': 'Kit Médico',
        'type': 'item',
    }]
    return g


def test_kit_medico_cura_criatura_viva_sem_exigir_mago():
    g = _kit_game('elfo')
    player = g.player_data['alice']

    result = g.use_item('alice', 'kit1', target_card_id='alvo1')

    assert result['success'] is True
    assert result['effect']['amount'] == 412
    assert player['attack_bases'][0]['life'] == 512
    assert all(card['id'] != 'kit_medico' for card in player['hand'])
    assert g.turn_actions_used['alice']['item'] == 1
    assert g.turn_actions_used.get('alice', {}).get('spell', 0) == 0


def test_kit_medico_cast_spell_delegado_para_item_legado():
    g = _kit_game('elfo')

    result = g.cast_spell('alice', 'kit_medico', target_card_id='alvo1')

    assert result['success'] is True
    assert g.turn_actions_used['alice']['item'] == 1
    assert g.turn_actions_used.get('alice', {}).get('spell', 0) == 0


def test_kit_medico_nao_cura_bestas_nem_mortos_vivos_e_nao_gasta_carta():
    for card_id in ('dragao', 'fenix', 'apofis', 'leviatan',
                    'zumbi', 'lobisomem_crepusculo', 'vampiro'):
        g = _kit_game(card_id)
        player = g.player_data['alice']

        result = g.use_item('alice', 'kit1', target_card_id='alvo1')

        assert result['success'] is False, card_id
        assert player['attack_bases'][0]['life'] == 100, card_id
        assert any(card['id'] == 'kit_medico' for card in player['hand']), card_id
        assert g.turn_actions_used.get('alice', {}).get('item', 0) == 0, card_id


def test_conjuntos_de_armadura_estao_completos():
    expected = {
        'ferro': {'capacete_ferro', 'peitoral_ferro', 'calcas_ferro', 'botas_ferro'},
        'crepusculo': {
            'capacete_crepusculo', 'peitoral_crepusculo',
            'calcas_crepusculo', 'botas_crepusculo',
        },
    }
    for armor_set, card_ids in expected.items():
        for card_id in card_ids:
            card = CARDS[card_id]
            assert card['type'] == 'armor'
            assert card['armor_set'] == armor_set

        for slot in ('helmet', 'armor', 'pants', 'boots'):
            matches = [
                card_id for card_id in card_ids
                if CARDS[card_id].get('slot') == slot
            ]
            assert len(matches) == 1, f'{armor_set}/{slot}: {matches}'

    assert CARDS['kit_medico']['count'] == 60
    assert all(CARDS[card_id].get('daylight_protect')
               for card_id in expected['crepusculo'])


def test_nenhuma_armadura_da_poder_de_ataque():
    for card_id, card in CARDS.items():
        if card.get('type') != 'armor':
            continue
        assert not card.get('attack'), card_id
        assert not card.get('attack_bonus'), card_id
        assert card.get('ability') != 'charge_bonus', card_id
