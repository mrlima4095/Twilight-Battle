"""Ofertas relâmpago: catálogo, geração e validade por jogador.

As ofertas são sorteios individuais de cartas comuns, incomuns, raras e
lendárias. Cada jogador vê até três ofertas por vez, com preço em ouro e
tempo limitado. A compra é uma ação social: não gasta o turno e entrega a
carta direto na mão do comprador.

Este módulo não conhece o motor da partida. Ele apenas manipula a lista
`player['flash_offers']`, o que mantém a lógica fácil de testar e de
serializar nos snapshots.
"""
import random
import time
import uuid

from twilight.cards.definitions import CARDS


# Quantidade de ofertas simultâneas e duração de cada uma.
FLASH_OFFER_SLOT_COUNT = 3
FLASH_OFFER_LIFETIME_SECONDS = 120

# Raridade → rótulo exibido no cliente.
FLASH_OFFER_RARITY_LABELS = {
    'common': 'Comum',
    'uncommon': 'Incomum',
    'rare': 'Rara',
    'legendary': 'Lendária',
}

# Catálogo curado: não oferecemos armadilhas, rituais ou oráculos, que
# dependem de contexto demais para uma compra por impulso. `weight` controla
# a frequência do sorteio; `price` é o custo em ouro.
FLASH_OFFER_CATALOG = {
    # ── Comuns ──
    'runa': {'price': 20, 'rarity': 'common', 'weight': 14},
    'elfo': {'price': 25, 'rarity': 'common', 'weight': 13},
    'zumbi': {'price': 22, 'rarity': 'common', 'weight': 12},
    'orc': {'price': 30, 'rarity': 'common', 'weight': 11},
    'espada_madeira': {'price': 30, 'rarity': 'common', 'weight': 12},
    'capacete_ferro': {'price': 40, 'rarity': 'common', 'weight': 8},
    'peitoral_ferro': {'price': 45, 'rarity': 'common', 'weight': 8},
    'calcas_ferro': {'price': 35, 'rarity': 'common', 'weight': 8},
    'botas_ferro': {'price': 30, 'rarity': 'common', 'weight': 8},
    'kit_medico': {'price': 40, 'rarity': 'common', 'weight': 11},

    # ── Incomuns ──
    'mago': {'price': 45, 'rarity': 'uncommon', 'weight': 7},
    'centauro': {'price': 45, 'rarity': 'uncommon', 'weight': 7},
    'ninfa': {'price': 50, 'rarity': 'uncommon', 'weight': 6},
    'espada_ferro': {'price': 60, 'rarity': 'uncommon', 'weight': 6},
    'katana': {'price': 90, 'rarity': 'uncommon', 'weight': 4},
    'clava_orc': {'price': 80, 'rarity': 'uncommon', 'weight': 4},
    'capacete_sentinela': {'price': 60, 'rarity': 'uncommon', 'weight': 5},
    'calcas_marcha': {'price': 55, 'rarity': 'uncommon', 'weight': 5},
    'botas_guerra': {'price': 60, 'rarity': 'uncommon', 'weight': 5},
    'feitico_cura': {'price': 65, 'rarity': 'uncommon', 'weight': 5},
    'feitico_clareira_lua': {'price': 55, 'rarity': 'uncommon', 'weight': 5},
    'lobisomem_crepusculo': {'price': 85, 'rarity': 'uncommon', 'weight': 4},
    'adaga_crepusculo': {'price': 100, 'rarity': 'uncommon', 'weight': 3},
    'manto_eclipse': {'price': 90, 'rarity': 'uncommon', 'weight': 3},
    'capacete_trevas': {'price': 90, 'rarity': 'uncommon', 'weight': 3},

    # ── Raras ──
    'vampiro': {'price': 110, 'rarity': 'rare', 'weight': 3},
    'dragao': {'price': 150, 'rarity': 'rare', 'weight': 2},
    'profeta': {'price': 140, 'rarity': 'rare', 'weight': 2},
    'super_centauro': {'price': 160, 'rarity': 'rare', 'weight': 2},
    'vampiro_tayler': {'price': 170, 'rarity': 'rare', 'weight': 2},
    'vampiro_wers': {'price': 180, 'rarity': 'rare', 'weight': 2},
    'apollo': {'price': 180, 'rarity': 'rare', 'weight': 2},
    'medusa': {'price': 220, 'rarity': 'rare', 'weight': 1},
    'rei_mago': {'price': 220, 'rarity': 'rare', 'weight': 1},
    'mago_negro': {'price': 220, 'rarity': 'rare', 'weight': 1},
    'talisma_ordem': {'price': 150, 'rarity': 'rare', 'weight': 1},
    'talisma_guerreiro': {'price': 180, 'rarity': 'rare', 'weight': 1},

    # ── Lendárias ──
    'fenix': {'price': 450, 'rarity': 'legendary', 'weight': 1},
    'leviatan': {'price': 500, 'rarity': 'legendary', 'weight': 1},
    'apofis': {'price': 450, 'rarity': 'legendary', 'weight': 1},
    'blade_vampires': {'price': 320, 'rarity': 'legendary', 'weight': 1},
    'blade_dragons': {'price': 320, 'rarity': 'legendary', 'weight': 1},
}


def _card_allowed(card_id, modifiers=None):
    """Respeita os modificadores da sala (runas, feitiços, equipamentos etc.)."""
    card = CARDS.get(card_id)
    if not card:
        return False

    modifiers = set(modifiers or [])
    card_type = card.get('type')
    if 'no_runes' in modifiers and card_type == 'rune':
        return False
    if 'no_spells' in modifiers and card_type == 'spell':
        return False
    if 'no_equipment' in modifiers and card_type in ('weapon', 'armor'):
        return False
    if 'no_legendaries' in modifiers and card.get('count', 0) == 1:
        return False
    if 'disable_traps' in modifiers and card_type == 'trap':
        return False
    return True


def eligible_flash_offer_ids(modifiers=None):
    """IDs do catálogo que podem aparecer nesta sala, em ordem estável."""
    return [
        card_id for card_id in FLASH_OFFER_CATALOG
        if _card_allowed(card_id, modifiers)
    ]


def card_summary(card):
    """Resumo curto para o card da oferta (ex.: 250⚔️ · 1500❤️)."""
    if not card:
        return ''
    card_type = card.get('type')
    parts = []
    if card_type == 'creature':
        if card.get('attack'):
            parts.append(f"{int(card['attack'])}⚔️")
        if card.get('life'):
            parts.append(f"{int(card['life'])}❤️")
    elif card_type == 'weapon':
        if card.get('attack'):
            parts.append(f"+{int(card['attack'])}⚔️")
    elif card_type == 'armor':
        if card.get('protection'):
            parts.append(f"+{int(card['protection'])}❤️")
    elif card_type == 'item':
        if card.get('heal_amount'):
            parts.append(f"cura {int(card['heal_amount'])}❤️")
    elif card_type == 'rune':
        parts.append('recurso de invocação')
    return ' · '.join(parts)


def make_flash_offer(card_id, now=None):
    """Monta o payload de uma oferta. Retorna None para carta desconhecida."""
    card = CARDS.get(card_id)
    config = FLASH_OFFER_CATALOG.get(card_id)
    if not card or not config:
        return None

    now = time.time() if now is None else float(now)
    rarity = config['rarity']
    return {
        'offer_id': uuid.uuid4().hex[:10],
        'id': card_id,
        'card_id': card_id,
        'name': card.get('name') or card_id,
        'type': card.get('type') or 'card',
        'description': card.get('description') or '',
        'summary': card_summary(card),
        'rarity': rarity,
        'rarity_label': FLASH_OFFER_RARITY_LABELS.get(rarity, 'Comum'),
        'price': int(config['price']),
        'expires_at': now + FLASH_OFFER_LIFETIME_SECONDS,
    }


def _valid_offer(offer, now, modifiers=None):
    if not isinstance(offer, dict):
        return False
    card_id = offer.get('card_id')
    if not card_id or not _card_allowed(card_id, modifiers):
        return False
    try:
        return float(offer.get('expires_at') or 0) > now
    except (TypeError, ValueError):
        return False


def refresh_player_flash_offers(player, modifiers=None, now=None):
    """Remove ofertas vencidas e completa os espaços vazios com novas ofertas.

    A lista é mantida no próprio jogador, então cada jogador tem ofertas
    privadas. A função é idempotente enquanto as ofertas estão válidas.
    """
    if not isinstance(player, dict):
        return []

    now = time.time() if now is None else float(now)
    offers = [
        offer for offer in (player.get('flash_offers') or [])
        if _valid_offer(offer, now, modifiers)
    ]

    existing_ids = {offer.get('card_id') for offer in offers}
    candidates = [
        card_id for card_id in eligible_flash_offer_ids(modifiers)
        if card_id not in existing_ids
    ]
    while len(offers) < FLASH_OFFER_SLOT_COUNT and candidates:
        weights = [FLASH_OFFER_CATALOG[card_id]['weight'] for card_id in candidates]
        card_id = random.choices(candidates, weights=weights, k=1)[0]
        candidates.remove(card_id)
        offer = make_flash_offer(card_id, now=now)
        if offer:
            offers.append(offer)

    player['flash_offers'] = offers
    return offers
