"""Integração com provedores LLM (OpenAI-compatible / Anthropic) para bots da sala.

Toda a comunicação é feita com ``urllib`` da stdlib — o projeto não depende de
SDKs externos. As ferramentas abaixo moldam as ações que o motor já executa em
``twilight.game.ai._run_one_action``; nenhuma ação nova é inventada aqui.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

TIMEOUT_SECONDS = 20
MAX_TOOL_CALLS = 8


class LLMError(Exception):
    """Falha ao falar com o provedor configurado."""


def _obj(properties: dict, required: list[str] | None = None) -> dict:
    return {
        'type': 'object',
        'properties': properties,
        'additionalProperties': False,
        **({'required': required} if required else {}),
    }


_STR = {'type': 'string'}
_INT = {'type': 'integer'}
_POS = {
    'position_type': {'type': 'string', 'enum': ['attack', 'defense'],
                      'description': 'attack = base de ataque, defense = base de defesa'},
    'position_index': {'type': 'integer', 'minimum': 0},
}

# Formato OpenAI. Anthropic converte via _anthropic_tools().
GAME_TOOLS: list[dict] = [
    {'type': 'function', 'function': {
        'name': 'draw', 'description': 'Comprar 1 carta do deck (1 vez por turno).',
        'parameters': _obj({}),
    }},
    {'type': 'function', 'function': {
        'name': 'play_card',
        'description': 'Jogar uma carta da mão num slot livre de ataque ou defesa (1 vez por turno).',
        'parameters': _obj({
            'card_id': {**_STR, 'description': 'instance_id da carta na sua mão'},
            **_POS,
        }, ['card_id', 'position_type', 'position_index']),
    }},
    {'type': 'function', 'function': {
        'name': 'equip_item',
        'description': 'Equipar arma/armadura da mão em uma criatura em campo (não gasta a jogada).',
        'parameters': _obj({
            'item_card_id': {**_STR, 'description': 'instance_id do item na mão'},
            'creature_card_id': {**_STR, 'description': 'instance_id da criatura em campo'},
        }, ['item_card_id', 'creature_card_id']),
    }},
    {'type': 'function', 'function': {
        'name': 'swap_positions',
        'description': 'Trocar duas cartas de posição (ex.: criatura forte da defesa para o ataque).',
        'parameters': _obj({
            'pos1_type': {'type': 'string', 'enum': ['attack', 'defense']},
            'pos1_index': _INT,
            'pos2_type': {'type': 'string', 'enum': ['attack', 'defense']},
            'pos2_index': _INT,
        }, ['pos1_type', 'pos1_index', 'pos2_type', 'pos2_index']),
    }},
    {'type': 'function', 'function': {
        'name': 'attack',
        'description': 'Atacar um oponente com as criaturas em ataque (1 vez por turno).',
        'parameters': _obj({
            'target_id': {**_STR, 'description': 'username do oponente'},
        }, ['target_id']),
    }},
    {'type': 'function', 'function': {
        'name': 'cast_spell',
        'description': 'Lançar feitiço da mão. Requer Mago/Rei Mago/Mago Negro em campo.',
        'parameters': _obj({
            'spell_id': {**_STR, 'description': 'id ou instance_id do feitiço'},
            'target_player_id': _STR,
            'target_card_id': _STR,
        }, ['spell_id']),
    }},
    {'type': 'function', 'function': {
        'name': 'ritual',
        'description': 'Realizar ritual da mão (ou com Mago Negro em campo).',
        'parameters': _obj({
            'ritual_id': {'type': 'string', 'enum': ['ritual_157', 'ritual_amor']},
            'target_player_id': _STR,
        }, ['ritual_id', 'target_player_id']),
    }},
    {'type': 'function', 'function': {
        'name': 'revive',
        'description': 'Reviver uma carta do cemitério usando 4 runas na mão.',
        'parameters': _obj({
            'card_id': {**_STR, 'description': 'instance_id da carta no cemitério'},
        }, ['card_id']),
    }},
    {'type': 'function', 'function': {
        'name': 'toggle_time', 'description': 'Fênix: alternar dia/noite (1 vez por turno).',
        'parameters': _obj({}),
    }},
    {'type': 'function', 'function': {
        'name': 'call_centaurs',
        'description': 'Super Centauro: trazer centauros do campo para a mão.',
        'parameters': _obj({}),
    }},
    {'type': 'function', 'function': {
        'name': 'prophet_curse',
        'description': 'Profeta: amaldiçoar a carta de um oponente.',
        'parameters': _obj({
            'target_player_id': _STR, 'target_card_id': _STR,
        }, ['target_player_id', 'target_card_id']),
    }},
    {'type': 'function', 'function': {
        'name': 'oracle',
        'description': 'Oráculo: bloquear Talismã da Imortalidade de um oponente.',
        'parameters': _obj({
            'target_id': {**_STR, 'description': 'username do oponente'},
        }, ['target_id']),
    }},
    {'type': 'function', 'function': {
        'name': 'flip_card',
        'description': 'Revelar uma armadilha disfarçada sua em campo.',
        'parameters': _obj(_POS, ['position_type', 'position_index']),
    }},
    {'type': 'function', 'function': {
        'name': 'end_turn', 'description': 'Encerrar o seu turno. Sempre chame esta ferramenta por último.',
        'parameters': _obj({}),
    }},
]

_TOOL_NAMES = frozenset(t['function']['name'] for t in GAME_TOOLS)


def anthropic_tools() -> list[dict]:
    return [
        {
            'name': t['function']['name'],
            'description': t['function']['description'],
            'input_schema': t['function']['parameters'],
        }
        for t in GAME_TOOLS
    ]


def normalize_base_url(base_url: str, kind: str) -> str:
    """Garante o prefixo /v1 para URLs de host (OpenAI e Anthropic usam /v1)."""
    url = (base_url or '').strip().rstrip('/')
    if not url:
        url = 'https://api.anthropic.com' if kind == 'anthropic' else 'https://api.openai.com'
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ('http', 'https'):
        raise LLMError('URL do provedor inválida (use http:// ou https://)')
    if parsed.path in ('', '/'):
        url = url.rstrip('/') + '/v1'
    return url


def _request(url: str, payload: dict | None, headers: dict, method: str = 'POST') -> dict:
    data = json.dumps(payload).encode('utf-8') if payload is not None else None
    hdrs = {'Accept': 'application/json', **headers}
    if data is not None:
        hdrs['Content-Type'] = 'application/json'
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_SECONDS) as resp:
            raw = resp.read().decode('utf-8', errors='replace')
    except urllib.error.HTTPError as exc:
        body = exc.read().decode('utf-8', errors='replace')[:500]
        raise LLMError(f'HTTP {exc.code}: {body}') from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise LLMError(f'Não foi possível contatar o provedor: {exc}') from exc
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise LLMError('Resposta inválida do provedor') from exc


def _auth_headers(provider: dict, kind: str) -> dict:
    api_key = str(provider.get('api_key') or '').strip()
    if kind == 'anthropic':
        return {
            'x-api-key': api_key,
            'anthropic-version': '2023-06-01',
        }
    return {'Authorization': f'Bearer {api_key}'}


def fetch_models(provider: dict) -> list[str]:
    """Lista modelos disponíveis no endpoint /models do provedor."""
    kind = str(provider.get('kind') or 'openai').strip().lower()
    if kind not in ('openai', 'anthropic'):
        raise LLMError('Tipo de provedor desconhecido')
    url = normalize_base_url(str(provider.get('base_url') or ''), kind) + '/models'
    data = _request(url, None, _auth_headers(provider, kind), method='GET')
    rows = data.get('data') if isinstance(data, dict) else None
    if not isinstance(rows, list):
        raise LLMError('O provedor não devolveu uma lista de modelos')
    models = []
    for row in rows:
        mid = row.get('id') if isinstance(row, dict) else row
        if isinstance(mid, str) and mid.strip() and mid not in models:
            models.append(mid.strip())
    return models


def call_llm(provider: dict, model: str, messages: list[dict]) -> dict:
    """Chama o provedor e devolve {'text': str, 'tool_calls': [...]}."""
    kind = str(provider.get('kind') or 'openai').strip().lower()
    model = (model or '').strip()
    if not model:
        raise LLMError('Modelo não configurado')
    if kind == 'anthropic':
        system = '\n'.join(
            str(m.get('content') or '') for m in messages if m.get('role') == 'system'
        )
        conversation = [
            {'role': m['role'], 'content': str(m.get('content') or '')}
            for m in messages if m.get('role') in ('user', 'assistant')
        ]
        payload = {
            'model': model,
            'max_tokens': 1536,
            'system': system,
            'messages': conversation,
            'tools': anthropic_tools(),
        }
        url = normalize_base_url(str(provider.get('base_url') or ''), kind) + '/messages'
        data = _request(url, payload, _auth_headers(provider, kind))
        content = data.get('content') or []
        text_parts: list[str] = []
        calls: list[dict] = []
        for block in content:
            if not isinstance(block, dict):
                continue
            if block.get('type') == 'text':
                text_parts.append(str(block.get('text') or ''))
            elif block.get('type') == 'tool_use':
                calls.append({
                    'name': str(block.get('name') or ''),
                    'arguments': block.get('input') if isinstance(block.get('input'), dict) else {},
                })
        return {'text': '\n'.join(text_parts), 'tool_calls': calls}

    if kind != 'openai':
        raise LLMError('Tipo de provedor desconhecido')
    payload = {
        'model': model,
        'messages': messages,
        'tools': GAME_TOOLS,
        'tool_choice': 'auto',
        'temperature': 0.7,
    }
    url = normalize_base_url(str(provider.get('base_url') or ''), kind) + '/chat/completions'
    data = _request(url, payload, _auth_headers(provider, kind))
    try:
        msg = data['choices'][0]['message']
    except (KeyError, IndexError, TypeError) as exc:
        raise LLMError('Resposta inesperada do provedor') from exc
    text = str(msg.get('content') or '')
    calls: list[dict] = []
    for raw_call in msg.get('tool_calls') or []:
        fn = (raw_call or {}).get('function') or {}
        name = str(fn.get('name') or '')
        args = fn.get('arguments')
        if isinstance(args, str):
            try:
                args = json.loads(args or '{}')
            except json.JSONDecodeError:
                args = {}
        calls.append({'name': name, 'arguments': args if isinstance(args, dict) else {}})
    return {'text': text, 'tool_calls': calls}


# ---------------------------------------------------------------------------
# Contexto do jogo enviado ao modelo
# ---------------------------------------------------------------------------

_CARD_KEYS = (
    'instance_id', 'id', 'name', 'type', 'attack', 'life', 'protection',
    'ability', 'description', 'blocked', 'petrified', 'is_disguised', 'fog',
)


def _card(card: dict | None, include_items: bool = True) -> dict:
    if not card:
        return {}
    out = {k: card[k] for k in _CARD_KEYS if k in card}
    if include_items:
        items = card.get('equipped_items') or []
        if items:
            out['equipped_items'] = [_card(eq, include_items=False) for eq in items if eq]
    return out


def build_game_context(game, bot: str) -> dict:
    """Estado completo e honesto para o bot (privacidade preservada)."""
    pdata = game.player_data.get(bot) or {}

    def bases(username: str, base: str, own: bool) -> list:
        cards = (game.player_data.get(username) or {}).get(base) or []
        result = []
        for card in cards:
            if not card:
                result.append(None)
            elif own:
                result.append(_card(card))
            else:
                result.append(_card(game.get_card_for_player(card, bot, username)))
        return result

    enemies = []
    for username in (game.players or []):
        if username == bot:
            continue
        data = game.player_data.get(username) or {}
        if data.get('observer') or data.get('spectator'):
            continue
        enemies.append({
            'username': username,
            'name': data.get('name') or username,
            'life': 0 if data.get('dead') else int(data.get('life') or 0),
            'dead': bool(data.get('dead')),
            'is_bot': bool(data.get('is_bot')),
            'hand_count': len(data.get('hand') or []),
            'talisman_count': game.get_player_talismans_count(username),
            'runes': game.get_player_runes_count(username),
            'attack_bases': bases(username, 'attack_bases', False),
            'defense_bases': bases(username, 'defense_bases', False),
        })

    return {
        'bot': bot,
        'bot_name': pdata.get('name') or bot,
        'current_turn': game.players[game.current_turn] if game.players else None,
        'round': getattr(game, 'round', None),
        'time_of_day': getattr(game, 'time_of_day', 'night'),
        'time_cycle': getattr(game, 'time_cycle', 1),
        'modifiers': list(game.modifiers or []),
        'first_round': bool(getattr(game, 'first_round', False)),
        'attacks_blocked': bool(getattr(game, 'attacks_blocked', False)),
        'day_cycle_length': getattr(game, 'day_cycle_length', 24),
        'players_acted': len(getattr(game, 'players_acted', ()) or ()),
        'slots': {
            'attack': getattr(game, 'attack_slot_count', 3),
            'defense': getattr(game, 'defense_slot_count', 6),
        },
        'action_limits': (
            game.get_max_actions(bot) if hasattr(game, 'get_max_actions') else {}
        ),
        'deck_count': len(game.deck or []),
        'graveyard_count': len(game.graveyard or []),
        'graveyard': [
            {'instance_id': c.get('instance_id'), 'name': c.get('name'), 'type': c.get('type')}
            for c in (game.graveyard or []) if c
        ][-20:],
        'actions_used': dict((game.turn_actions_used or {}).get(bot) or {}),
        'you': {
            'life': 0 if pdata.get('dead') else int(pdata.get('life') or 0),
            'dead': bool(pdata.get('dead')),
            'talisman_count': game.get_player_talismans_count(bot),
            'runes': game.get_player_runes_count(bot),
            'hand': [_card(c) for c in (pdata.get('hand') or []) if c],
            'attack_bases': bases(bot, 'attack_bases', True),
            'defense_bases': bases(bot, 'defense_bases', True),
            'equipment': pdata.get('equipment') or {},
            'talismans': [_card(c) for c in (pdata.get('talismans') or []) if c],
            'inventory': [_card(c) for c in (pdata.get('inventory') or []) if c],
        },
        'opponents': enemies,
    }


SYSTEM_PROMPT = (
    'Você é um jogador experiente de Twilight Battle e está jogando o turno de um bot. '
    'Use as ferramentas disponíveis para agir. Respeite os limites: no máximo 1 compra, '
    '1 carta jogada, 1 ataque, 1 feitiço e 1 ritual por turno (alguns efeitos permitem mais). '
    'Analise vida, cartas em campo, dia/noite, modificadores, talismãs e runas antes de decidir. '
    'Use os instance_id exatos que aparecem no estado. Chame end_turn por último.'
)


def plan_with_llm(game, bot: str, provider: dict, model: str) -> list[dict[str, Any]]:
    """Pergunta ao modelo como jogar e devolve ações no formato do motor."""
    context = build_game_context(game, bot)
    answer = call_llm(provider, model, [
        {'role': 'system', 'content': SYSTEM_PROMPT},
        {'role': 'user', 'content': json.dumps(context, ensure_ascii=False)},
    ])
    return sanitize_steps(game, bot, answer.get('tool_calls') or [])


def sanitize_steps(game, bot: str, calls: list[dict]) -> list[dict[str, Any]]:
    """Filtra alucinações: só ações válidas para o estado atual do bot."""
    pdata = game.player_data.get(bot) or {}
    hand_ids = {c.get('instance_id') for c in (pdata.get('hand') or []) if c}
    field: dict[str, dict] = {}
    for base in ('attack_bases', 'defense_bases'):
        for card in (pdata.get(base) or []):
            if card and card.get('instance_id'):
                field[card['instance_id']] = card
    grave_ids = {
        c.get('instance_id') for c in (game.graveyard or []) if c and c.get('instance_id')
    }
    enemies = {
        u for u in (game.players or [])
        if u != bot
        and not (game.player_data.get(u) or {}).get('dead')
        and not (game.player_data.get(u) or {}).get('observer')
        and not (game.player_data.get(u) or {}).get('spectator')
    }
    enemy_cards = set()
    for u in enemies:
        for base in ('attack_bases', 'defense_bases'):
            for card in (game.player_data.get(u, {}).get(base) or []):
                if card and card.get('instance_id'):
                    enemy_cards.add(card['instance_id'])

    def text(params: dict, key: str) -> str | None:
        value = params.get(key)
        return value.strip() if isinstance(value, str) and value.strip() else None

    def index(params: dict, key: str, limit: int) -> int | None:
        try:
            value = int(params.get(key))
        except (TypeError, ValueError):
            return None
        return value if 0 <= value < limit else None

    steps: list[dict[str, Any]] = []
    for call in calls[:MAX_TOOL_CALLS]:
        name = str(call.get('name') or '')
        raw = call.get('arguments') or {}
        params = raw if isinstance(raw, dict) else {}
        step: dict[str, Any] | None = None

        if name == 'draw':
            step = {'action': 'draw', 'params': {}}
        elif name == 'play_card':
            card_id = text(params, 'card_id')
            ptype = params.get('position_type')
            limit = len(pdata.get(f'{ptype}_bases') or []) if ptype in ('attack', 'defense') else 0
            idx = index(params, 'position_index', limit)
            if card_id in hand_ids and idx is not None:
                step = {'action': 'play_card', 'params': {
                    'card_id': card_id, 'position_type': ptype, 'position_index': idx,
                }}
        elif name == 'equip_item':
            item_id, creature_id = text(params, 'item_card_id'), text(params, 'creature_card_id')
            if item_id in hand_ids and creature_id in field:
                step = {'action': 'equip_item', 'params': {
                    'item_card_id': item_id, 'creature_card_id': creature_id,
                }}
        elif name == 'swap_positions':
            t1, t2 = params.get('pos1_type'), params.get('pos2_type')
            l1 = len(pdata.get(f'{t1}_bases') or []) if t1 in ('attack', 'defense') else 0
            l2 = len(pdata.get(f'{t2}_bases') or []) if t2 in ('attack', 'defense') else 0
            i1, i2 = index(params, 'pos1_index', l1), index(params, 'pos2_index', l2)
            if i1 is not None and i2 is not None:
                step = {'action': 'swap_positions', 'params': {
                    'pos1_type': t1, 'pos1_index': i1,
                    'pos2_type': t2, 'pos2_index': i2,
                }}
        elif name == 'attack':
            target = text(params, 'target_id')
            if target in enemies:
                step = {'action': 'attack', 'params': {'target_id': target}}
        elif name == 'cast_spell':
            spell_id = text(params, 'spell_id')
            if spell_id:
                p = {'spell_id': spell_id}
                for key in ('target_player_id', 'target_card_id'):
                    value = text(params, key)
                    if value:
                        p[key] = value
                step = {'action': 'cast_spell', 'params': p}
        elif name == 'ritual':
            ritual_id = params.get('ritual_id')
            target = text(params, 'target_player_id')
            if ritual_id in ('ritual_157', 'ritual_amor') and target in enemies:
                step = {'action': 'ritual', 'params': {
                    'ritual_id': ritual_id, 'target_player_id': target,
                }}
        elif name == 'revive':
            card_id = text(params, 'card_id')
            if card_id in grave_ids:
                step = {'action': 'revive', 'params': {'card_id': card_id}}
        elif name == 'toggle_time':
            step = {'action': 'toggle_time', 'params': {}}
        elif name == 'call_centaurs':
            step = {'action': 'call_centaurs', 'params': {}}
        elif name == 'prophet_curse':
            target, card_id = text(params, 'target_player_id'), text(params, 'target_card_id')
            if target in enemies and card_id in enemy_cards:
                step = {'action': 'prophet_curse', 'params': {
                    'target_player_id': target, 'target_card_id': card_id,
                }}
        elif name == 'oracle':
            target = text(params, 'target_id')
            if target in enemies:
                step = {'action': 'oracle', 'params': {'target_id': target}}
        elif name == 'flip_card':
            ptype = params.get('position_type')
            limit = len(pdata.get(f'{ptype}_bases') or []) if ptype in ('attack', 'defense') else 0
            idx = index(params, 'position_index', limit)
            if idx is not None:
                step = {'action': 'flip_card', 'params': {
                    'position_type': ptype, 'position_index': idx,
                }}
        elif name == 'end_turn':
            step = {'action': 'end_turn', 'params': {}}
        # Ações desconhecidas / alucinadas são descartadas em silêncio.

        if step is not None:
            steps.append(step)

    if not any(s['action'] == 'end_turn' for s in steps):
        steps.append({'action': 'end_turn', 'params': {}})
    return steps
