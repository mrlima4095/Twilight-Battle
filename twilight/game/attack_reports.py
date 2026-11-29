"""Relatórios detalhados dos ataques exibidos no chat.

O chat continua usando apenas os eventos existentes (``chat_message`` e
``chat_history``). Cada mensagem de ataque leva só um ``report_id``; o conteúdo
do relatório é servido por HTTP e filtrado conforme quem está perguntando,
para não vazar mãos/armadilhas/névoa para terceiros.
"""
import uuid

from markupsafe import escape

from twilight.config import now_sp_str

_MAX_REPORTS = 200
_REPORTS = {}


def display_name(game, username):
    """Nome de exibição (Bot 3) em vez do identificador interno (bot_3)."""
    data = (getattr(game, 'player_data', {}) or {}).get(username) or {}
    return data.get('name') or username


def _card_summary(card):
    if not isinstance(card, dict):
        return None

    equipped = []
    for item in card.get('equipped_items') or []:
        if isinstance(item, dict):
            equipped.append(item.get('name') or item.get('id') or 'item')
        else:
            equipped.append(str(item))

    disguised = bool(card.get('is_disguised'))
    trap_name = card.get('original_trap_name')
    name = trap_name if disguised and trap_name else card.get('name') or 'Carta'
    card_type = 'trap' if disguised and trap_name else card.get('type') or '—'

    return {
        'name': name,
        'type': card_type,
        'life': card.get('life'),
        'attack': card.get('attack'),
        'protection': card.get('protection'),
        'blocked': bool(card.get('blocked')),
        'oracle_blocked': bool(card.get('oracle_blocked')),
        'petrified': bool(card.get('petrified')),
        'disguised': disguised,
        'equipped': equipped,
    }


def capture_context(game, attacker, target):
    """Snapshot do estado no momento do ataque (antes de resolver dano)."""
    attacker_data = (getattr(game, 'player_data', {}) or {}).get(attacker) or {}
    target_data = (getattr(game, 'player_data', {}) or {}).get(target) or {}

    traps = []
    for card in target_data.get('defense_bases') or []:
        if not isinstance(card, dict):
            continue
        if (
            card.get('type') == 'trap'
            or card.get('is_trap')
            or card.get('original_trap_id')
            or card.get('original_trap_name')
        ):
            traps.append(_card_summary(card))

    # A mão (hand) nunca entra no relatório: o usuário pediu para ver o CAMPO
    # dos jogadores (bases de ataque/defesa), não as cartas na mão.
    return {
        'attacker_bases': [_card_summary(c) for c in attacker_data.get('attack_bases') or [] if c],
        'target_bases': [_card_summary(c) for c in target_data.get('defense_bases') or [] if c],
        'active_traps': traps,
        'attacker_life': attacker_data.get('life'),
        'target_life': target_data.get('life'),
    }


def create_report(game, attacker, target, result, context=None):
    """Cria o relatório e devolve o ``detail`` leve que vai no chat."""
    report_id = uuid.uuid4().hex[:12]
    context = context or capture_context(game, attacker, target)
    final_target = result.get('target') or target

    report = {
        'id': report_id,
        'game_id': getattr(game, 'game_id', None),
        'creator': getattr(game, 'creator', None),
        'attacker': attacker,
        'target': final_target,
        'original_target': target,
        'attacker_name': display_name(game, attacker),
        'target_name': display_name(game, final_target),
        'fog': 'fog_of_war' in (getattr(game, 'modifiers', []) or []),
        'time': now_sp_str('%H:%M:%S'),
        'context': context,
        'result': {
            'total_attack': result.get('total_attack'),
            'damage_to_player': result.get('damage_to_player'),
            'damage_absorbed': result.get('damage_absorbed'),
            'target_life': result.get('target_life'),
            'attack_cancelled': bool(result.get('attack_cancelled')),
            'damage_reflected': bool(result.get('damage_reflected')),
            'cheat_transferred': bool(result.get('cheat_transferred')),
            'player_killed': bool(result.get('player_killed')),
            'oracle_activated': bool(result.get('oracle_activated')),
            'immortality_activated': bool(result.get('immortality_activated')),
            'cards_destroyed': list(result.get('cards_destroyed') or []),
            'cards_damaged': list(result.get('cards_damaged') or []),
            'cards_healed': list(result.get('cards_healed') or []),
            'trap_effects': list(result.get('trap_effects') or []),
            'creature_effects': list(result.get('creature_effects') or []),
            'dice': result.get('dice'),
            'log': list(result.get('log') or []),
        },
    }

    _REPORTS[report_id] = report
    if len(_REPORTS) > _MAX_REPORTS:
        for old_id in list(_REPORTS)[:len(_REPORTS) - _MAX_REPORTS]:
            _REPORTS.pop(old_id, None)

    return {
        'kind': 'attack',
        'report_id': report_id,
        'attacker': report['attacker_name'],
        'target': report['target_name'],
    }


def get_report(report_id, game_id):
    report = _REPORTS.get(report_id)
    if not report or report.get('game_id') != game_id:
        return None
    return report


def can_view_full(report, viewer, viewer_is_admin=False):
    """Admin vê tudo; as demais permissões são granularizadas na renderização."""
    return bool(viewer and viewer_is_admin)


_FRIENDLY_TYPES = {
    'creature': 'Criatura',
    'trap': 'Armadilha',
    'weapon': 'Arma',
    'armor': 'Armadura',
    'spell': 'Feitiço',
    'rune': 'Runa',
    'talisman': 'Talismã',
    'ritual': 'Ritual',
    'item': 'Item',
    'equipment': 'Equipamento',
}


def _friendly_type(value):
    return _FRIENDLY_TYPES.get(str(value or '').lower(), 'Carta')


def _e(value):
    return str(escape('' if value is None else value))


def _section(title, body):
    return (
        '<details open style="margin:10px 0;padding:10px;background:rgba(255,255,255,.04);'
        'border-radius:10px;">'
        f'<summary style="cursor:pointer;font-weight:700;color:#ffd700;">{title}</summary>'
        f'<div style="margin-top:8px;color:#d8d0eb;font-size:.86rem;line-height:1.5;">{body}</div>'
        '</details>'
    )


def _list_items(items, show_details, empty='Nenhuma', hidden='Detalhes ocultos'):
    if not items:
        return empty
    if not show_details:
        return f'{len(items)} item(ns) — {hidden}'

    rendered = []
    for item in items:
        if isinstance(item, dict):
            if item.get('disguised'):
                rendered.append('🎭 Carta disfarçada')
                continue
            stats = []
            if item.get('life') is not None:
                stats.append(f"❤️ {_e(item['life'])}")
            if item.get('attack') is not None:
                stats.append(f"⚔️ {_e(item['attack'])}")
            if item.get('protection') is not None:
                stats.append(f"🛡️ {_e(item['protection'])}")
            if item.get('equipped'):
                stats.append('🎒 ' + _e(', '.join(str(i) for i in item['equipped'])))
            flags = []
            if item.get('blocked'):
                flags.append('🚫 bloqueada')
            if item.get('oracle_blocked'):
                flags.append('👁️ bloqueada pelo Oráculo')
            if item.get('petrified'):
                flags.append('🪨 petrificada')
            suffix = ' · '.join(stats + flags)
            rendered.append(
                f"<strong>{_e(item.get('name'))}</strong> ({_e(_friendly_type(item.get('type')))})"
                + (f' — {suffix}' if suffix else '')
            )
        else:
            rendered.append(_e(item))
    return '<br>'.join(rendered)


def _dice_section(dice):
    if not isinstance(dice, dict) or dice.get('mode') != 'dice':
        return ''
    lines = []
    if dice.get('total_attack') is not None:
        lines.append(f"<strong>💥 Total a ser levado de dano: {_e(dice['total_attack'])}</strong>")
    for side, label in (('attack', '⚔️ Ataque'), ('defense', '🛡️ Defesa')):
        faces = dice.get(side) or []
        if not faces:
            continue
        rendered = []
        for item in faces:
            if not isinstance(item, dict):
                continue
            value = item.get('power') if side == 'attack' else item.get('damage_cap')
            suffix = f" → {_e(value)}" if value is not None else ''
            rendered.append(
                f"{_e(item.get('card_name') or item.get('label'))}: 🎲 {_e(item.get('face'))} "
                f"({_e(item.get('percent'))}%){suffix}"
            )
        if rendered:
            lines.append(f"<strong>{label}</strong><br>" + '<br>'.join(rendered))
    if dice.get('trap_skip'):
        lines.append('🪤 Armadilha ativa: sem dados de defesa; efeito da armadilha usado.')
    if dice.get('trap_silenced'):
        lines.append('🔇 Armadilha silenciada: sem dados de defesa e sem efeito.')
    if dice.get('defense_incomplete'):
        lines.append('🛡️ Defesa incompleta: dano normal por sucessão.')
    return _section('🎲 Dados do combate', '<br>'.join(lines)) if lines else ''


def _effects(items, show_details, hidden='Detalhes ocultos pela névoa'):
    if not items:
        return 'Nenhum'
    if not show_details:
        return f'{len(items)} efeito(s) — {hidden}'
    lines = []
    for item in items:
        if isinstance(item, dict):
            text = item.get('message') or item.get('type') or str(item)
        else:
            text = str(item)
        lines.append(_e(text))
    return '<br>'.join(lines)


def render_report_html(report, viewer, viewer_is_admin=False):
    admin = bool(viewer and viewer_is_admin)
    fog = bool(report.get('fog'))
    viewer = viewer or ''
    is_attacker = viewer == report.get('attacker')
    is_target = viewer == report.get('target')

    # Cartas em campo são públicas, mas a névoa esconde a identidade do adversário.
    show_attacker_bases = admin or not fog or is_attacker
    show_target_bases = admin or not fog or is_target
    # Armadilhas só são conhecidas por quem as colocou (e admins).
    show_traps = admin or is_target
    # Números/efeitos do combate são públicos, exceto sob névoa.
    show_result = admin or not fog

    result = report.get('result') or {}
    context = report.get('context') or {}

    def stat(label, value):
        text = 'oculto pela névoa' if not show_result or value is None else value
        return (
            f'<span style="display:inline-block;margin:4px 12px 4px 0;">{label}: '
            f'<strong>{_e(text)}</strong></span>'
        )

    statuses = []
    if result.get('attack_cancelled'):
        statuses.append('🚫 ataque cancelado')
    if result.get('damage_reflected'):
        statuses.append('🪞 dano refletido')
    if result.get('cheat_transferred'):
        statuses.append('⚡ dano transferido')
    if result.get('oracle_activated'):
        statuses.append('📜 Oráculo ativado')
    if result.get('immortality_activated'):
        statuses.append('💎 Imortalidade ativada')
    if result.get('player_killed'):
        statuses.append('💀 jogador derrotado')

    trap_note = 'Identidade revelada só para quem armou e para admins.'
    fog_note = 'detalhes ocultos pela névoa'

    html = (
        '<div style="text-align:left;">'
        f'<p style="color:#a39bb8;font-size:.82rem;">⏱️ {_e(report.get("time"))}</p>'
        + (
            '<p style="color:#ffb347;font-size:.82rem;">'
            '⚡ O dano foi transferido para outro jogador.</p>'
            if result.get('cheat_transferred') else ''
        )
        + _section(
            '📊 Resumo',
            stat('Ataque', result.get('total_attack'))
            + stat('Dano ao jogador', result.get('damage_to_player'))
            + stat('Absorvido', result.get('damage_absorbed'))
            + stat('Vida final do alvo', result.get('target_life'))
            + (
                f'<div style="margin-top:6px;color:#ffb347;">'
                f'{" · ".join(_e(s) for s in statuses)}</div>'
                if statuses else ''
            ),
        )
        + _dice_section(result.get('dice'))
        + _section(
            '⚔️ Cartas de ataque',
            _list_items(context.get('attacker_bases'), show_attacker_bases, 'Nenhuma carta em ataque', fog_note),
        )
        + _section(
            '🛡️ Cartas de defesa',
            _list_items(context.get('target_bases'), show_target_bases, 'Nenhuma carta em defesa', fog_note),
        )
        + _section(
            '⚠️ Armadilhas ativas',
            _list_items(context.get('active_traps'), show_traps, 'Nenhuma', 'identidade oculta')
            if show_traps else trap_note,
        )
        + _section(
            '💀 Cartas destruídas',
            _list_items(result.get('cards_destroyed'), show_result, 'Nenhuma', fog_note),
        )
        + _section(
            '❤️ Cartas danificadas',
            _list_items(result.get('cards_damaged'), show_result, 'Nenhuma', fog_note),
        )
        + _section(
            '✨ Cartas curadas',
            _list_items(result.get('cards_healed'), show_result, 'Nenhuma', fog_note),
        )
        + _section(
            '🔥 Efeitos e armadilhas',
            _effects(
                (result.get('trap_effects') or []) + (result.get('creature_effects') or []),
                show_result,
            ),
        )
        + _section(
            '📜 Log do combate',
            _effects(result.get('log'), show_result),
        )
        + '</div>'
    )
    return html
