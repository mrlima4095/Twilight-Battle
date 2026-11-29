"""Mecânica de dados no combate: um dado por base ocupada."""
import pytest

from twilight.game.engine import (
    ATTACK_DICE_MULTIPLIERS,
    DEFENSE_DICE_SHARES,
    Game,
)


def _game(modifiers=None):
    g = Game('DICETEST', 'alice', {'modifiers': modifiers or []})
    g.add_player('s1', 'alice')
    g.add_player('s2', 'bob')
    g.started = True
    g.current_turn = 0
    g.first_round = False
    g.attacks_blocked = False
    g.player_data['alice']['hand'] = []
    g.player_data['bob']['hand'] = []
    g.player_data['bob']['life'] = 5000
    return g


def _card(instance_id, card_id, attack, life):
    return {
        'instance_id': instance_id,
        'id': card_id,
        'name': card_id,
        'type': 'creature',
        'attack': attack,
        'life': life,
    }


def _trap(instance_id):
    return {
        'instance_id': instance_id,
        'id': 'armadilha_171',
        'name': 'Armadilha 171',
        'type': 'trap',
        'attack': 0,
        'life': 500,
    }


def _rig_dice(monkeypatch, faces):
    values = iter(faces)

    def fake_randint(start, end):
        assert (start, end) == (1, 6)
        return next(values)

    monkeypatch.setattr('twilight.game.engine.random.randint', fake_randint)
    return values


def test_faces_de_ataque_e_defesa_usam_todas_as_bases(monkeypatch):
    g = _game()
    for i in range(3):
        g.player_data['alice']['attack_bases'][i] = _card(f'a{i}', 'orc', 100, 500)
    defenses = []
    for i in range(6):
        card = _card(f'd{i}', 'centauro', 10, 500)
        defenses.append(card)
        g.player_data['bob']['defense_bases'][i] = card

    # Ataque: 3,3,3 (100%). Defesa: 1 (0%), 2 (25%), 3 (25%), 4 (50%), 5 (50%), 6 (100%).
    _rig_dice(monkeypatch, [3, 3, 3, 1, 2, 3, 4, 5, 6])
    result = g.attack('alice', 'bob')

    assert result['success'] is True
    dice = result['dice']
    assert dice['mode'] == 'dice'
    assert [d['face'] for d in dice['attack']] == [3, 3, 3]
    assert [d['percent'] for d in dice['attack']] == [100, 100, 100]
    assert [d['face'] for d in dice['defense']] == [1, 2, 3, 4, 5, 6]
    assert [d['percent'] for d in dice['defense']] == [0, 25, 25, 50, 50, 100]
    assert [d['slot'] for d in dice['attack']] == [1, 2, 3]
    assert [d['slot'] for d in dice['defense']] == [1, 2, 3, 4, 5, 6]
    assert [d['power'] for d in dice['attack']] == [100, 100, 100]
    assert dice['total_attack'] == 300
    assert [d['damage_cap'] for d in dice['defense']] == [0, 75, 75, 150, 150, 300]

    # 300 de ataque: D1 nada, D2 75, D3 75, D4 150 e o resto para D5/D6.
    assert [card['life'] for card in defenses] == [500, 425, 425, 350, 500, 500]
    assert result['total_attack'] == 300
    assert result['damage_to_player'] == 0


def test_faces_de_ataque_multiplicam_a_forca_de_cada_carta(monkeypatch):
    g = _game()
    for i in range(3):
        g.player_data['alice']['attack_bases'][i] = _card(f'a{i}', 'orc', 100, 500)
    for i in range(6):
        g.player_data['bob']['defense_bases'][i] = _card(f'd{i}', 'centauro', 10, 5000)

    _rig_dice(monkeypatch, [1, 2, 3, 4, 5, 6, 6, 6, 6])
    result = g.attack('alice', 'bob')

    assert [d['percent'] for d in result['dice']['attack']] == [50, 75, 100]
    assert [d['percent'] for d in result['dice']['defense']] == [50, 50, 100, 100, 100, 100]
    # 1 metade (50) + 2 75% (75) + 3 100% (100).
    assert result['total_attack'] == 225


def test_bases_incompletas_usam_dano_normal_sem_dados(monkeypatch):
    g = _game()
    g.player_data['alice']['attack_bases'][0] = _card('a0', 'orc', 300, 500)
    defense = _card('d0', 'centauro', 10, 500)
    g.player_data['bob']['defense_bases'][0] = defense

    def fail(*args, **kwargs):
        raise AssertionError('Não deve sortear dados com bases incompletas')

    monkeypatch.setattr('twilight.game.engine.random.randint', fail)
    result = g.attack('alice', 'bob')

    assert result['success'] is True
    assert result.get('dice') is None
    assert defense['life'] == 200


def test_ataque_cheio_tira_dados_mesmo_com_defesa_incompleta(monkeypatch):
    g = _game()
    for i in range(3):
        g.player_data['alice']['attack_bases'][i] = _card(f'a{i}', 'orc', 100, 500)
    defense = _card('d0', 'centauro', 10, 500)
    g.player_data['bob']['defense_bases'][0] = defense

    _rig_dice(monkeypatch, [3, 3, 3])
    result = g.attack('alice', 'bob')

    assert result['success'] is True
    assert [d['face'] for d in result['dice']['attack']] == [3, 3, 3]
    assert result['dice']['defense'] == []
    assert result['dice']['defense_incomplete'] is True
    assert result['total_attack'] == 300
    # Sem dados de defesa, o dano vai normal por sucessão na defesa existente.
    assert defense['life'] == 200
    assert result['damage_to_player'] == 0


def test_defesa_cheia_tira_dados_mesmo_sem_todos_os_ataques(monkeypatch):
    g = _game()
    g.player_data['alice']['attack_bases'][0] = _card('a0', 'orc', 1000, 500)
    defenses = []
    for i in range(6):
        card = _card(f'd{i}', 'centauro', 10, 500)
        defenses.append(card)
        g.player_data['bob']['defense_bases'][i] = card

    _rig_dice(monkeypatch, [6, 6, 6, 6, 6, 6])
    result = g.attack('alice', 'bob')

    assert result['success'] is True
    assert result['dice']['attack'] == []
    assert [d['face'] for d in result['dice']['defense']] == [6] * 6
    assert result['dice']['defense_incomplete'] is False
    assert result['total_attack'] == 1000
    assert g.player_data['bob']['defense_bases'] == [None, None] + defenses[2:]
    assert result['cards_destroyed'] == ['centauro', 'centauro']
    assert result['damage_to_player'] == 0


def test_mods_de_bases_ajustam_a_quantidade_de_dados(monkeypatch):
    g = _game(['war_front', 'open_field'])
    for i in range(5):
        g.player_data['alice']['attack_bases'][i] = _card(f'a{i}', 'orc', 100, 500)
    defense = _card('d0', 'centauro', 10, 5000)
    g.player_data['bob']['defense_bases'][0] = defense

    _rig_dice(monkeypatch, [3, 3, 3, 3, 3, 6])
    result = g.attack('alice', 'bob')

    assert result['success'] is True
    assert len(result['dice']['attack']) == 5
    assert len(result['dice']['defense']) == 1
    assert result['total_attack'] == 500
    assert defense['life'] == 4500


def test_armadilha_em_campo_nao_tira_dados_de_defesa(monkeypatch):
    g = _game()
    for i in range(3):
        g.player_data['alice']['attack_bases'][i] = _card(f'a{i}', 'orc', 100, 500)
    for i in range(1, 6):
        g.player_data['bob']['defense_bases'][i] = _card(f'd{i}', 'centauro', 10, 5000)
    trap = _trap('t0')
    g.player_data['bob']['defense_bases'][0] = trap

    _rig_dice(monkeypatch, [3, 3, 3])
    result = g.attack('alice', 'bob')

    assert result['success'] is True
    assert [d['face'] for d in result['dice']['attack']] == [3, 3, 3]
    assert result['dice']['defense'] == []
    assert result['dice']['trap_skip'] is True
    assert any(e.get('type') == 'steal_card' for e in result['trap_effects'])
    assert trap not in g.player_data['bob']['defense_bases']
    assert trap in g.graveyard
    # Sem dados de defesa, o dano normal por linha segue para a primeira criatura.
    assert g.player_data['bob']['defense_bases'][1]['life'] == 4700


def test_excedente_das_defesas_segue_para_ataque_e_vida(monkeypatch):
    g = _game()
    g.player_data['alice']['attack_bases'][0] = _card('a0', 'orc', 1000, 500)
    defenses = []
    for i in range(6):
        card = _card(f'd{i}', 'centauro', 10, 100)
        defenses.append(card)
        g.player_data['bob']['defense_bases'][i] = card
    attack_card = _card('boss', 'centauro', 10, 200)
    g.player_data['bob']['attack_bases'][0] = attack_card
    g.player_data['bob']['life'] = 1000

    # 6 em todas as defesas: cada uma pode tentar absorver os 1000, mas só a
    # primeira (100 de vida) cai. O excedente vai para a base de ataque e a vida.
    _rig_dice(monkeypatch, [3, 6, 6, 6, 6, 6, 6])
    result = g.attack('alice', 'bob')

    assert result['success'] is True
    assert all(card not in g.player_data['bob']['defense_bases'] for card in defenses)
    assert attack_card not in g.player_data['bob']['attack_bases']
    # 6 defesas de 100 (600) + base de ataque de 200 absorvem 800 de 1000.
    assert result['damage_to_player'] == 200
    assert g.player_data['bob']['life'] == 800


def test_dano_restante_passas_pelas_bases_de_ataque_em_ordem(monkeypatch):
    g = _game()
    g.player_data['alice']['attack_bases'][0] = _card('a0', 'orc', 1000, 500)
    for i in range(6):
        g.player_data['bob']['defense_bases'][i] = _card(f'd{i}', 'centauro', 10, 100)
    attack_cards = [
        _card('boss1', 'centauro', 10, 100),
        _card('boss2', 'centauro', 10, 100),
        _card('boss3', 'centauro', 10, 100),
    ]
    for i, card in enumerate(attack_cards):
        g.player_data['bob']['attack_bases'][i] = card
    g.player_data['bob']['life'] = 1000

    _rig_dice(monkeypatch, [3, 6, 6, 6, 6, 6, 6])
    result = g.attack('alice', 'bob')

    assert result['success'] is True
    assert all(card not in g.player_data['bob']['attack_bases'] for card in attack_cards)
    # 1000 - 600 (defesas) - 300 (ataque #1 → #3) = 100 na vida.
    assert result['damage_to_player'] == 100
    assert g.player_data['bob']['life'] == 900
    assert result['cards_destroyed'][-3:] == [card['name'] for card in attack_cards]


def test_relatorio_de_ataque_guarda_os_dados():
    from twilight.game.attack_reports import create_report, get_report, render_report_html

    g = _game()
    dice = {
        'mode': 'dice',
        'attacker_name': 'Alice',
        'target_name': 'Bob',
        'total_attack': 900,
        'attack': [{'side': 'attack', 'slot': 1, 'label': '⚔️ Ataque 1', 'card_name': 'Orc', 'face': 6, 'percent': 150, 'power': 900}],
        'defense': [{'side': 'defense', 'slot': 1, 'label': '🛡️ Defesa 1', 'card_name': 'Centauro', 'face': 1, 'percent': 0, 'damage_cap': 0}],
        'trap_skip': False,
    }
    detail = create_report(g, 'alice', 'bob', {'success': True, 'dice': dice})
    report = get_report(detail['report_id'], g.game_id)

    assert report['result']['dice'] == dice
    html = render_report_html(report, 'alice')
    assert '🎲 Dados do combate' in html
    assert 'Total a ser levado de dano: 900' in html
    assert 'Orc: 🎲 6 (150%) → 900' in html
    assert 'Centauro: 🎲 1 (0%) → 0' in html


@pytest.mark.parametrize('face,percent', sorted(ATTACK_DICE_MULTIPLIERS.items()))
def test_tabela_de_multiplicadores_de_ataque(face, percent):
    expected = {1: 50, 2: 75, 3: 100, 4: 100, 5: 100, 6: 150}
    assert int(percent * 100) == expected[face]


@pytest.mark.parametrize('face,share', sorted(DEFENSE_DICE_SHARES.items()))
def test_tabela_de_fatias_de_defesa(face, share):
    expected = {1: 0, 2: 25, 3: 25, 4: 50, 5: 50, 6: 100}
    assert int(share * 100) == expected[face]
