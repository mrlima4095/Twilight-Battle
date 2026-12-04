"""Testes das armadilhas que interagem com as bases de ataque."""

from twilight.cards.definitions import CARDS
from twilight.game.engine import Game


def _game():
    g = Game('TTRAP', 'alice')
    g.add_player('s1', 'alice')
    g.add_player('s2', 'bob')
    g.started = True
    g.first_round = False
    g.attacks_blocked = False
    g.time_of_day = 'night'
    g.time_cycle = 1
    g.turn_actions_used = {'alice': {}, 'bob': {}}
    g.player_data['alice']['hand'] = []
    g.player_data['bob']['hand'] = []
    g.player_data['bob']['life'] = 5000
    return g


def _creature(instance_id, attack):
    card = dict(CARDS['orc'])
    card.update(instance_id=instance_id, attack=attack, life=512)
    return card


def _trap():
    return {
        'instance_id': 'trap1',
        'id': 'armadilha_171',
        'name': 'Armadilha 171',
        'type': 'trap',
        'original_trap_id': 'armadilha_171',
        'original_trap_name': 'Armadilha 171',
    }


def test_armadilha_171_rouba_carta_sem_reduzir_slots_de_ataque():
    g = _game()
    weak = _creature('weak', 10)
    strongest = _creature('strong', 500)
    middle = _creature('middle', 100)
    g.player_data['alice']['attack_bases'] = [weak, strongest, middle]
    g.player_data['bob']['defense_bases'][0] = _trap()

    result = g.attack('alice', 'bob')

    assert result['success'] is True
    assert any(e.get('type') == 'steal_card' for e in result['trap_effects'])

    # O slot da carta roubada fica vazio, mas a base continua com 3 posições.
    assert len(g.player_data['alice']['attack_bases']) == 3
    assert g.player_data['alice']['attack_bases'][0] is weak
    assert g.player_data['alice']['attack_bases'][1] is None
    assert g.player_data['alice']['attack_bases'][2] is middle

    assert strongest in g.player_data['bob']['hand']
    assert strongest not in g.player_data['alice']['attack_bases']


def test_carta_disfarcada_nao_vaza_marcadores_de_armadilha():
    g = _game()
    trap = _trap()
    trap.update({
        'type': 'creature',
        'is_disguised': True,
        'disguise': {
            'instance_id': 'trap1',
            'id': 'elfo',
            'name': 'Elfo',
            'type': 'creature',
            'life': 300,
            'attack': 50,
            'is_disguised_trap': True,
            'original_trap_id': 'armadilha_171',
            'original_trap_name': 'Armadilha 171',
        },
    })
    g.player_data['bob']['defense_bases'][0] = trap

    # O dono continua vendo que aquilo é uma armadilha.
    dono = g.get_card_for_player(trap, 'bob', 'bob')
    assert dono['type'] == 'trap'
    assert dono['is_trap'] is True
    assert 'is_disguised' not in dono
    assert 'disguise' not in dono

    # Oponente e espectador veem só a criatura disfarçada, sem pistas.
    for viewer in ('alice', 'spectador'):
        vista = g.get_card_for_player(trap, viewer, 'bob')
        assert vista['id'] == 'elfo'
        assert vista['name'] == 'Elfo'
        assert vista['type'] == 'creature'
        for key in (
            'is_disguised', 'is_disguised_trap', 'is_trap',
            'original_trap_id', 'original_trap_name', 'disguise',
        ):
            assert key not in vista, (viewer, key)


def test_game_state_do_admin_tambem_esconde_armadilha_disfarcada():
    """Sincronizações disparadas pelo admin não podem revelar a armadilha."""
    from twilight.routes.admin import _game_state_for_player

    g = _game()
    trap = _trap()
    trap.update({
        'type': 'creature',
        'is_disguised': True,
        'disguise': {
            'instance_id': 'trap1',
            'id': 'elfo',
            'name': 'Elfo',
            'type': 'creature',
            'life': 300,
            'attack': 50,
            'is_disguised_trap': True,
            'original_trap_id': 'armadilha_171',
            'original_trap_name': 'Armadilha 171',
        },
    })
    g.player_data['bob']['defense_bases'][0] = trap

    # O oponente recebe a criatura disfarçada, sem marcadores de armadilha.
    vista = _game_state_for_player(g, 'alice')['players']['bob']['defense_bases'][0]
    assert vista['id'] == 'elfo'
    assert vista['name'] == 'Elfo'
    assert vista['type'] == 'creature'
    for key in (
        'is_disguised', 'is_disguised_trap', 'is_trap',
        'original_trap_id', 'original_trap_name', 'disguise',
    ):
        assert key not in vista, key

    # O dono continua vendo a armadilha real.
    dono = _game_state_for_player(g, 'bob')['players']['bob']['defense_bases'][0]
    assert dono['type'] == 'trap'
    assert dono['is_trap'] is True
