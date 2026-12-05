"""Ofertas relâmpago: catálogo, renovação e compra com ouro."""
import time
from pathlib import Path

from twilight.cards.definitions import CARDS
from twilight.game.engine import Game
from twilight.game.flash_offers import (
    FLASH_OFFER_CATALOG,
    FLASH_OFFER_LIFETIME_SECONDS,
    FLASH_OFFER_SLOT_COUNT,
    eligible_flash_offer_ids,
    make_flash_offer,
    refresh_player_flash_offers,
)


def _game():
    g = Game('TFLASH', 'alice')
    g.add_player('s1', 'alice')
    g.add_player('s2', 'bob')
    g.started = True
    g.current_turn = 0
    g.first_round = False
    g.attacks_blocked = False
    g.turn_actions_used = {'alice': {}, 'bob': {}}
    g.player_data['alice']['hand'] = []
    g.player_data['bob']['hand'] = []
    return g


def test_catalogo_so_referencia_cartas_existentes():
    for card_id in FLASH_OFFER_CATALOG:
        assert card_id in CARDS, f'carta inexistente no catálogo: {card_id}'


def test_catalogo_respeita_modificadores_da_sala():
    ids = eligible_flash_offer_ids([
        'no_runes',
        'no_spells',
        'no_equipment',
        'no_legendaries',
    ])

    assert 'runa' not in ids
    assert 'feitico_cura' not in ids
    assert 'espada_madeira' not in ids
    assert 'mago' in ids
    assert 'zumbi' in ids


def test_loja_so_vende_criaturas_basicas_com_os_precos_definidos():
    esperado = {
        'centauro': 25,
        'elfo': 30,
        'orc': 20,
        'mago': 60,
        'ninfa': 50,
        'zumbi': 10,
    }
    criaturas = {
        card_id: config['price']
        for card_id, config in FLASH_OFFER_CATALOG.items()
        if CARDS[card_id].get('type') == 'creature'
    }

    assert criaturas == esperado
    assert 'dragao' not in FLASH_OFFER_CATALOG
    assert 'lobisomem_crepusculo' not in FLASH_OFFER_CATALOG


def test_loja_nunca_oferece_cartas_especiais():
    # Cartas únicas (contagem 1) são as "especiais" do jogo: vampiros
    # nomeados, Fênix, Apofis, Leviatã, Medusa, talismãs e lâminas.
    especiais = [
        card_id for card_id, card in CARDS.items()
        if int(card.get('count') or 0) <= 1
    ]
    assert 'vampiro_tayler' in especiais
    assert 'vampiro_wers' in especiais

    ids = eligible_flash_offer_ids()
    for card_id in especiais:
        assert card_id not in FLASH_OFFER_CATALOG
        assert card_id not in ids
        assert make_flash_offer(card_id) is None


def test_refresh_descarta_ofertas_antigas_fora_do_catalogo():
    # Ofertas geradas antes da mudança (vampiro nomeado, dragão, lobisomem)
    # somem na primeira renovação, mesmo que ainda estejam dentro do prazo.
    for card_id in ('vampiro_tayler', 'dragao', 'lobisomem_crepusculo'):
        player = {'flash_offers': []}
        offers = refresh_player_flash_offers(player, now=1000)
        antiga = dict(offers[0])
        antiga.update({
            'card_id': card_id,
            'id': card_id,
            'offer_id': f'antiga-{card_id}',
        })
        player['flash_offers'] = [antiga] + offers[1:]

        refreshed = refresh_player_flash_offers(player, now=1001)

        assert card_id not in {offer['card_id'] for offer in refreshed}
        assert len(refreshed) == FLASH_OFFER_SLOT_COUNT


def test_oferta_tem_preco_raridade_e_validade():
    offer = make_flash_offer('kit_medico', now=1000)

    assert offer['card_id'] == 'kit_medico'
    assert offer['id'] == 'kit_medico'
    assert offer['type'] == 'item'
    assert offer['price'] == FLASH_OFFER_CATALOG['kit_medico']['price']
    assert offer['rarity'] == 'common'
    assert offer['rarity_label'] == 'Comum'
    assert offer['expires_at'] == 1000 + FLASH_OFFER_LIFETIME_SECONDS
    assert 'cura' in offer['summary']
    assert make_flash_offer('carta_que_nao_existe') is None


def test_refresh_completa_tres_ofertas_sem_duplicar_cartas():
    player = {'flash_offers': []}

    offers = refresh_player_flash_offers(player, now=1000)

    assert len(offers) == FLASH_OFFER_SLOT_COUNT
    assert len({offer['card_id'] for offer in offers}) == FLASH_OFFER_SLOT_COUNT
    assert all(offer['expires_at'] == 1000 + FLASH_OFFER_LIFETIME_SECONDS for offer in offers)
    assert player['flash_offers'] == offers

    # Enquanto válidas, as ofertas não são sorteadas de novo.
    before = [offer['offer_id'] for offer in offers]
    again = refresh_player_flash_offers(player, now=1001)
    assert [offer['offer_id'] for offer in again] == before


def test_refresh_troca_somente_as_ofertas_vencidas():
    player = {'flash_offers': []}
    offers = refresh_player_flash_offers(player, now=1000)
    expiring = dict(offers[0])
    expiring['expires_at'] = 1005
    valid = [dict(offers[1]), dict(offers[2])]
    player['flash_offers'] = [expiring] + valid

    refreshed = refresh_player_flash_offers(player, now=1010)

    ids = {offer['offer_id'] for offer in refreshed}
    assert expiring['offer_id'] not in ids
    assert {offer['offer_id'] for offer in valid}.issubset(ids)
    assert len(refreshed) == FLASH_OFFER_SLOT_COUNT


def test_compra_entrega_carta_na_mao_e_desconta_ouro():
    g = _game()
    player = g.player_data['alice']
    player['gold'] = 100
    offer = make_flash_offer('runa')
    player['flash_offers'] = [offer]

    result = g.buy_flash_offer('alice', offer['offer_id'])

    assert result['success'] is True
    assert result['card_id'] == 'runa'
    assert result['price'] == FLASH_OFFER_CATALOG['runa']['price']
    assert player['gold'] == 100 - FLASH_OFFER_CATALOG['runa']['price']
    assert len(player['hand']) == 1
    assert player['hand'][0]['id'] == 'runa'
    assert player['hand'][0]['type'] == 'rune'
    assert player['hand'][0]['instance_id']
    assert offer['offer_id'] not in [item.get('offer_id') for item in player['flash_offers']]


def test_compra_funciona_fora_do_turno_e_nao_gasta_acao():
    g = _game()
    g.current_turn = 1
    player = g.player_data['alice']
    player['gold'] = 100
    offer = make_flash_offer('orc')
    player['flash_offers'] = [offer]

    result = g.buy_flash_offer('alice', offer['offer_id'])

    assert result['success'] is True
    assert g.current_turn == 1
    assert g.turn_actions_used.get('alice', {}) == {}
    assert player['gold'] == 100 - FLASH_OFFER_CATALOG['orc']['price']


def test_compra_sem_ouro_nao_altera_mao_nem_carteira():
    g = _game()
    player = g.player_data['alice']
    player['gold'] = 5
    offer = make_flash_offer('espada_madeira')
    player['flash_offers'] = [offer]

    result = g.buy_flash_offer('alice', offer['offer_id'])

    assert result['success'] is False
    assert 'ouro' in result['message']
    assert player['gold'] == 5
    assert player['hand'] == []
    assert offer['offer_id'] in [item.get('offer_id') for item in player['flash_offers']]


def test_compra_de_oferta_expirada_e_rejeitada():
    g = _game()
    player = g.player_data['alice']
    player['gold'] = 100
    offer = make_flash_offer('runa', now=time.time() - FLASH_OFFER_LIFETIME_SECONDS - 10)
    player['flash_offers'] = [offer]

    result = g.buy_flash_offer('alice', offer['offer_id'])

    assert result['success'] is False
    assert 'expirada' in result['message']
    assert player['gold'] == 100
    assert player['hand'] == []


def test_espectador_e_jogador_morto_nao_compram():
    g = _game()
    offer = make_flash_offer('runa')
    spectator = g.player_data['alice']
    spectator['spectator'] = True
    spectator['flash_offers'] = [offer]

    assert g.buy_flash_offer('alice', offer['offer_id'])['success'] is False

    spectator['spectator'] = False
    spectator['dead'] = True
    assert g.buy_flash_offer('alice', offer['offer_id'])['success'] is False


def test_handler_e_game_state_usam_buy_offer_sem_evento_novo():
    root = Path(__file__).resolve().parent.parent
    handlers = (root / 'twilight' / 'sockets' / 'handlers.py').read_text()

    assert "elif action == 'buy_offer':" in handlers
    assert "player_info['flash_offers'] = game.get_flash_offers(uname)" in handlers
    assert "action not in ('transfer_gold', 'buy_offer')" in handlers
    assert "socketio.on('buy_offer')" not in handlers


def test_painel_de_ofertas_e_timer_estao_no_cliente():
    root = Path(__file__).resolve().parent.parent
    html = (root / 'templates' / 'game' / 'game.html').read_text()

    assert 'id="flash-offers"' in html
    assert 'id="flash-offers-list"' in html
    assert 'id="flash-offers-mini"' in html
    assert 'class="flash-offers' in html
    # Minimizado, o painel vira uma bolsinha simples que reabre as ofertas.
    assert '.flash-offers.is-collapsed .flash-offers-mini' in html
    assert "mini.addEventListener('click'" in html
    assert 'function renderFlashOffers()' in html
    assert 'function updateFlashOfferTimers()' in html
    assert "action: 'buy_offer'" in html
    assert 'flash-offer-timer' in html
    assert 'rarity-legendary' in html
    # O painel é arrastável no desktop, com posição salva por sala.
    assert 'function initFlashOffersDrag()' in html
    assert 'function clampFlashOffersToViewport()' in html
    assert 'flash_offers_pos_' in html
    assert "header.addEventListener('pointerdown'" in html
    assert "panel.classList.add('is-dragging')" in html
    # O modal de transferência ganhou respiro próprio.
    assert 'padding: 1.35rem 1.3rem 1.15rem;' in html
    assert '.gold-transfer-popup .swal2-title' in html


def test_documentacao_descreve_as_ofertas_relampago():
    root = Path(__file__).resolve().parent.parent
    rules = (root / 'templates' / 'game' / 'docs' / 'rules.html').read_text()
    help_page = (root / 'templates' / 'game' / 'docs' / 'help.html').read_text()

    assert 'ofertas relâmpago' in rules.lower()
    assert 'Ofertas relâmpago' in help_page
