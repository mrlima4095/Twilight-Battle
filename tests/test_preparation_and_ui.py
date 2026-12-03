"""Preparação por turno completo e ajustes de UI/textos amigáveis."""
from pathlib import Path

from flask import request

from twilight.cards.definitions import CARDS
from twilight.game.attack_reports import _friendly_type
from twilight.game.engine import Game
from twilight.sockets import handlers
from twilight.state import games

ROOT = Path(__file__).resolve().parents[1]


def _user(app, username):
    client = app.test_client()
    r = client.post('/api/register', json={
        'username': username, 'password': 'pass1234',
    })
    assert r.get_json()['success'] is True
    return client


def _create_game(client, **extra):
    payload = {'max_players': 2, **extra}
    r = client.post('/api/create-game', json=payload)
    assert r.status_code == 200
    return r.get_json()['game_id']


def test_preparation_ends_only_after_every_player_ends_a_turn():
    game = Game('PREPTEST1', 'host', {'max_players': 2})
    game.add_player('sid-host', 'host')
    game.add_player('sid-bot', 'bot')

    # Comprar/jogar uma carta isolada não conclui a preparação.
    assert game.register_action('host', 'draw') is False
    assert game.first_round is True

    # Passar o turno conta mesmo sem nenhuma ação.
    assert game.register_action('host', 'end_turn') is False
    assert game.players_acted == {'host'}
    assert game.first_round is True

    assert game.register_action('bot', 'end_turn') is True
    assert game.first_round is False
    assert game.attacks_blocked is False


def test_socket_end_turn_advances_preparation_without_any_action(app, monkeypatch):
    client = _user(app, 'prep_host_9')
    host = 'prep_host_9'
    bot = 'prep_bot_9'
    _user(app, bot)
    game_id = _create_game(client)
    game = games[game_id]
    game.add_player('sid-prep-host', host)
    game.add_player('sid-prep-bot', bot)
    game.socket_to_username['sid-prep-host'] = host
    game.socket_to_username['sid-prep-bot'] = bot
    monkeypatch.setattr('twilight.routes.games.schedule_bot_turn', lambda *a, **k: None)
    monkeypatch.setattr('twilight.game.ai.schedule_bot_turn', lambda *a, **k: None)
    assert client.post(f'/start-game/{game_id}').get_json()['success'] is True

    emitted = {}
    users = iter([host, bot])

    def fake_emit(event, data=None, **kwargs):
        emitted.setdefault(event, []).append(data)

    monkeypatch.setattr(handlers, 'get_current_user', lambda: next(users))
    monkeypatch.setattr(handlers, 'emit', fake_emit)
    monkeypatch.setattr(handlers, 'join_room', lambda *a, **k: None)
    monkeypatch.setattr(handlers, 'leave_room', lambda *a, **k: None)
    monkeypatch.setattr(handlers, 'update_user_game', lambda *a, **k: None)
    monkeypatch.setattr(handlers, 'clear_user_game', lambda *a, **k: None)
    monkeypatch.setattr(handlers, 'broadcast_system_message', lambda *a, **k: None)

    for sid in ('sid-prep-host', 'sid-prep-bot'):
        with app.test_request_context('/'):
            request.sid = sid
            handlers.handle_player_action({'game_id': game_id, 'action': 'end_turn'})

    assert game.first_round is False
    assert game.attacks_blocked is False
    assert game.players_acted == {host, bot}
    assert emitted['first_round_ended'][0]['message'].startswith('🎉 PREPARAÇÃO CONCLUÍDA')


def test_equipment_descriptions_do_not_mention_player_slots():
    for card_id in (
        'capacete_sentinela', 'calcas_marcha', 'botas_andarilho',
        'botas_guerra', 'manto_eclipse', 'espada_madeira', 'espada_ferro',
        'katana', 'centauro',
    ):
        description = CARDS[card_id]['description'].lower()
        assert 'jogador' not in description, card_id
    assert '+180 vida' in CARDS['capacete_sentinela']['description']


def test_create_room_menu_has_no_spectator_toggle_and_better_layout():
    html = (ROOT / 'templates' / 'index.html').read_text()
    assert 'create-creator-spectator' not in html
    assert 'creator_spectator' not in html
    assert 'config-section-title' in html
    assert 'config-card' in html
    assert 'grid-template-columns: repeat(2, minmax(0, 1fr))' in html


def test_pwa_assets_are_served_and_injected_into_pages(app):
    client = app.test_client()

    sw = client.get('/sw.js')
    sw_text = sw.get_data(as_text=True)
    assert sw.status_code == 200
    assert 'twilight-battle-v8' in sw_text
    assert sw.headers['Service-Worker-Allowed'] == '/'
    # Não trava a instalação se um assets for barrado pelo proxy anti-bot.
    assert 'cache.add(url).catch(() => null)' in sw_text
    assert "  '/',\n" not in sw_text

    manifest = client.get('/static/manifest.webmanifest')
    assert manifest.status_code == 200
    data = manifest.get_json()
    assert data['id'] == '/'
    assert data['lang'] == 'pt-BR'
    assert data['display'] == 'standalone'
    sizes = {icon['sizes'] for icon in data['icons']}
    assert {'192x192', '512x512'} <= sizes
    assert all(icon['type'] == 'image/png' for icon in data['icons'])

    for icon in ('icon-192.png', 'icon-512.png'):
        response = client.get(f'/static/icons/{icon}')
        assert response.status_code == 200
        assert response.content_type == 'image/png'

    for card_id in ('elfo', 'dragao', 'fenix', 'katana',
                    'capacete_sentinela', 'talisma_imortalidade'):
        response = client.get(f'/static/cards/{card_id}.jpg')
        assert response.status_code == 200
        assert response.content_type.startswith('image/jpeg')

    for path in ('/', '/rules', '/help', '/lore', '/login'):
        html = client.get(path).get_data(as_text=True)
        assert '/static/manifest.webmanifest' in html
        assert 'responsive.css' not in html
        assert html.count('/static/js/twilight-pwa.js') == 1
        assert html.count('/static/js/twilight-avatars.js') == 1
        assert html.count('/static/css/avatars.css') == 1
        assert '<meta name="mobile-web-app-capable" content="yes">' in html
        assert '<meta name="apple-mobile-web-app-capable" content="yes">' in html
        assert '<link rel="apple-touch-icon" href="/static/icons/icon-192.png">' in html


def test_spectator_cards_show_real_art_or_emoji_instead_of_person():
    html = (ROOT / 'templates' / 'game' / 'spectate.html').read_text()
    assert '👤' not in html
    assert 'function getSpectatorCardEmoji(card)' in html
    assert '<div class="slot-emoji">${art}</div>' in html
    assert 'const emoji = getSpectatorCardEmoji(card);' in html
    assert 'card.is_disguised' not in html
    assert 'friendlyType(card.type)' in html


def test_armadilha_disfarcada_nao_aparece_como_armadilha_na_ui():
    game = (ROOT / 'templates' / 'game' / 'game.html').read_text()
    spectate = (ROOT / 'templates' / 'game' / 'spectate.html').read_text()

    # Esses marcadores são internos: usá-los na UI delata a armadilha.
    assert 'card.is_disguised' not in game
    assert 'card.is_disguised_trap' not in game
    assert 'card.is_disguised' not in spectate
    assert 'card.is_disguised_trap' not in spectate

    # Só o dono recebe type='trap'/is_trap; o oponente vê a criatura normal.
    assert game.count("card.type === 'trap' || card.is_trap") >= 3
    assert "flags.push('🕳️ Armadilha');" in game
    assert "flags.push('⚠️ Identidade oculta');" in game


def test_chat_is_draggable_overlay_again():
    for name in ('game', 'spectate'):
        html = (ROOT / 'templates' / 'game' / f'{name}.html').read_text()
        assert 'overlay arrastável' in html
        assert 'cursor: grab; user-select: none; touch-action: none;' in html
        assert 'chat_pos_${gameId}' in html
        assert 'pointerdown' in html
        assert 'initChatDrag' in html or 'initSpectatorChatDrag' in html
        assert 'matchMedia(\'(max-width: 768px)\').matches' in html
        assert '.chat-container.chat-footer-collapsed' in html
        assert 'chatContainer.classList.toggle(\'chat-footer-collapsed\', isChatMinimized)' in html
        assert 'window.matchMedia(\'(max-width: 768px)\').matches) {\n                if (!isChatMinimized)' in html
        assert 'transform: translate(-50%, -50%);' not in html


def test_card_interactions_have_safe_fallbacks():
    html = (ROOT / 'templates' / 'game' / 'game.html').read_text()

    # Clique inválido no modo equipar encerra o modo (inclui carta de oponente).
    assert html.count('cancelEquipMode();') >= 4
    assert 'function hasMageForSpell(cardId)' in html
    assert 'function ritualRequirement(cardId)' in html

    # Fora do turno, clicar na carta abre os detalhes em modo somente leitura.
    assert "showCardDetails(card, currentUsername, 'hand', index, false, true);" in html
    assert 'function showCardDetails(card, ownerName, baseType, index, isOpponent, readOnly)' in html
    assert 'const canUnequip = !readOnly && !isOpponent' in html

    # Ações de feitiço/ritual dentro da ficha da carta.
    assert "onclick=\"selectSpell('${cardKey}')\"" in html
    assert "onclick=\"selectRitual('${cardKey}')\"" in html
    assert 'window.selectSpell = function(spellId, needsTarget)' in html
    assert "const targetSpells = ['feitico_cortes', 'feitico_troca', 'feitico_capitalista', 'feitico_cura'];" in html

    # Arraste da mão para as bases próprias (mouse e toque), sem novos eventos.
    assert 'function makeHandCardDraggable(element, card, handIndex)' in html
    assert 'function canDropCardOnBase(card, baseType)' in html
    assert 'function playDraggedCardToBase(card, baseType, index, handIndex)' in html
    assert "closest('#player-area .base-slot')" in html
    assert 'pointerup' in html and 'pointercancel' in html
    assert '.card.draggable-card { cursor: grab; touch-action: none; }' in html
    assert '.base-slot.drag-over {' in html

    # Troca de posições agora é arraste direto entre bases próprias — sem botão.
    assert 'id="move-mode-btn"' not in html
    assert 'id="move-mode-indicator"' not in html
    assert 'function makeBaseSlotDraggable(slot, card, baseType, baseIndex)' in html
    assert 'function swapCardsByDrag(source, target)' in html
    assert "action: 'swap_positions'" in html
    assert 'evt.stopImmediatePropagation();' in html


def test_arraste_limpa_fantasma_quando_ponteiro_sai():
    html = (ROOT / 'templates' / 'game' / 'game.html').read_text()
    assert 'function cancelAllDrags()' in html
    assert "window.addEventListener('pointerup'" in html
    assert "window.addEventListener('pointercancel'" in html
    assert "window.addEventListener('lostpointercapture'" in html
    assert "window.addEventListener('pointerout'" in html
    assert "window.addEventListener('blur', cancelAllDrags)" in html
    assert "if (document.hidden) cancelAllDrags();" in html
    assert 'if (state.ghost) state.ghost.remove();' in html
    assert 'cancelAllDrags();' in html


def test_equipar_por_arraste_e_saida_do_modo():
    html = (ROOT / 'templates' / 'game' / 'game.html').read_text()
    help_html = (ROOT / 'templates' / 'game' / 'docs' / 'help.html').read_text()
    rules_html = (ROOT / 'templates' / 'game' / 'docs' / 'rules.html').read_text()
    ai_py = (ROOT / 'twilight' / 'game' / 'ai.py').read_text()

    # Arrastar item da mão até uma criatura em campo tenta equipar.
    assert 'function getOwnBaseCard(slot)' in html
    assert 'function canDropCardOnSlot(card, slot)' in html
    assert 'function equipDraggedItemToCreature(itemCard, creatureCard)' in html
    assert 'if (isEquippableCard(card)) {' in html
    assert 'const valid = canDropCardOnSlot(state.card, slot);' in html
    assert 'equipDraggedItemToCreature(state.card, target);' in html
    assert "action: 'equip_item'" in html

    # Restrição de equipamento (ex.: forma bestial) é toast, não modal.
    assert 'function showEquipRestrictionToast(restriction)' in html
    assert "showActionToast(`Não dá para equipar: ${restriction" in html
    assert html.count('showEquipRestrictionToast(restriction);') >= 2
    assert "title: 'Não dá para equipar'" not in html
    assert '/não equipa itens|forma bestial/i.test(message)' in html

    # ESC e finalizar turno saem do modo equipar.
    assert 'Modo equipar: ESC cancela a seleção' in html
    assert html.index('Modo equipar: ESC cancela') < html.index('Nada aberto: ESC finaliza')
    cancel_equip = html.split('window.cancelEquipMode = function() {', 1)[1].split('};', 1)[0]
    assert 'pendingSoulEquip = null;' in cancel_equip
    end_handler = html.split(
        "document.getElementById('end-turn-btn').addEventListener('click', function() {", 1
    )[1].split('socket.emit(', 1)[0]
    assert 'cancelEquipMode();' in end_handler
    assert 'cancelAllDrags();' in end_handler

    assert 'arraste o item da mão até uma criatura' in help_html
    assert 'Arraste o item da mão até a criatura' in rules_html
    assert 'ESC cancela o modo equipar' in help_html
    assert 'ESC cancela' in rules_html
    assert 'arraste o item da mão até ela' in ai_py
    assert 'Arraste um item da mão até uma criatura' in html


def test_ataque_ja_usado_nao_abre_modal_e_sem_botao_de_equipar():
    html = (ROOT / 'templates' / 'game' / 'game.html').read_text()
    handlers_py = (ROOT / 'twilight' / 'sockets' / 'handlers.py').read_text()

    # O botão "Modo Equipar" saiu; o clique no item já entra no modo.
    assert 'id="equip-mode-btn"' not in html
    assert "document.getElementById('equip-mode-btn')" not in html
    assert "card.type === 'trap' || isEquippableCard(card)" in html
    assert "cardElement.onclick = () => selectEquippableFromHand(card, index);" in html

    # Ataque repetido nem chega ao modal de confirmação.
    assert 'Ataque já usado no turno: nem abre o modal de confirmação.' in html
    select_target = html.split('function selectTarget(targetUsername) {', 1)[1]
    select_target = select_target.split('const targetData', 1)[0]
    guard = select_target.split('// Ataque já usado no turno', 1)[1]
    assert 'if (meData.attacked_this_turn) {' in guard
    assert "showActionToast('Você já atacou neste turno', 'info');" in guard
    assert 'Swal.fire(' not in guard
    assert "gameState.current_turn !== currentUsername || jaAtacou ? 'disabled' : ''" in html
    assert 'Você já atacou neste turno' in html
    assert "player_info['attacked_this_turn']" in handlers_py


def test_repeated_play_and_draw_errors_are_toasts():
    html = (ROOT / 'templates' / 'game' / 'game.html').read_text()
    assert 'function showActionToast(message, icon)' in html
    assert "position: 'top-end'" in html
    assert 'timerProgressBar: true' in html
    assert 'function isToastableActionError(message)' in html
    assert "/já (usou|usado|jogou|comprou|atacou|realizou|fez)/i.test(message)" in html
    assert "/neste turno|por turno|por rodada|limite de ações/i.test(message)" in html
    assert "/usos restantes|esgotado/i.test(message)" in html
    assert "/só pode ser usada por/i.test(message)" in html
    assert "/já tem um item no slot/i.test(message)" in html
    assert "/slot de .* já está ocupado/i.test(message)" in html
    assert "if (isToastableActionError(message))" in html
    assert "showActionToast(message, 'warning');\n                return;" in html


def test_alertas_informativos_viram_toasts():
    html = (ROOT / 'templates' / 'game' / 'game.html').read_text()

    assert 'function showNotice(title, text, icon)' in html
    assert "showActionToast(text ? `${title} — ${text}` : title, icon || 'info');" in html

    avisos = (
        "showNotice('💀 Cemitério vazio'",
        "🔄 Posições trocadas!",
        "showNotice('Não é seu turno!'",
        "showNotice('Sem magos!'",
        "showNotice('Sem feitiços'",
        "showNotice('Sem rituais disponíveis'",
        "showNotice('Carta inválida'",
        "showNotice('Slot vazio'",
        "showNotice('Runas insuficientes'",
        "showNotice('💀 JOGADOR MORTO'",
        "showNotice('✅ Item equipado!'",
        "showNotice('✅ Item desequipado!'",
        "🔥 Ciclo alterado",
        "showNotice('Modo AFK'",
        "showNotice('🛡️ Primeira Rodada'",
        "showNotice('🥚 Ovo de Fênix'",
        "showNotice('Profeta não encontrado'",
        "Sem criaturas válidas",
    )
    for aviso in avisos:
        assert aviso in html

    assert "title: '💀 Cemitério vazio'" not in html
    assert "title: '🔄 Posições trocadas!'" not in html

    # Modais que pedem decisão ou mostram detalhes continuam existindo.
    assert "title: 'Sair do jogo?'" in html
    assert "input: 'radio'" in html
    assert "confirmButtonText: '⚔️ Atacar!'" in html
    assert 'showCancelButton: true' in html


def test_sistema_de_llm_dos_bots_foi_removido():
    game_html = (ROOT / 'templates' / 'game' / 'game.html').read_text()
    settings_html = (ROOT / 'templates' / 'web' / 'settings.html').read_text()
    routes_init = (ROOT / 'twilight' / 'routes' / '__init__.py').read_text()

    assert 'bot-llm-select' not in game_html
    assert '/api/llm/models' not in game_html
    assert 'selectedBotLlm' not in game_html
    assert 'llmPanel' not in settings_html
    assert '/api/llm/providers' not in settings_html
    assert 'llm' not in routes_init
    assert not (ROOT / 'twilight' / 'game' / 'llm.py').exists()
    assert not (ROOT / 'twilight' / 'storage' / 'llm.py').exists()
    assert not (ROOT / 'twilight' / 'routes' / 'llm.py').exists()


def test_clicking_non_creature_cards_out_of_turn_shows_details():
    html = (ROOT / 'templates' / 'game' / 'game.html').read_text()

    # Itens equipáveis (armas/armaduras) abrem a ficha quando não é meu turno.
    assert 'selectEquippableFromHand(card, index)' in html
    assert 'window.selectEquippableFromHand = function(card, index)' in html
    assert (
        "showCardDetails(card, currentUsername, 'hand', index || 0, false, true);" in html
    )

    # Feitiços/rituais já usam selectCard, que passa readOnly fora do turno.
    assert "showCardDetails(card, currentUsername, 'hand', index, false, !myTurn)" in html
    assert (
        "if (gameState.current_turn !== currentUsername) {\n"
        "                // Fora do turno o clique serve para inspecionar a carta, não para jogá-la.\n"
        "                showCardDetails(card, currentUsername, 'hand', index, false, true);" in html
    )

    # Cartas em campo e cemitério também ficam somente leitura fora do turno.
    assert "const readOnly = !gameState || gameState.current_turn !== currentUsername;" in html
    assert "showCardDetails(card, currentUsername, 'graveyard', 0, false, true);" in html
    assert "baseType === 'graveyard' ? '💀 Cemitério'" in html


def test_lamina_das_almas_abre_modal_do_cemiterio():
    html = (ROOT / 'templates' / 'game' / 'game.html').read_text()

    assert "itemCard.id === 'lamina_almas'" in html
    assert 'window.openSoulSelection = function(itemCard, creatureCard)' in html
    assert "socket.emit('get_graveyard', { game_id: gameId, silent: true });" in html
    assert 'window.showSoulSelectionModal = function(itemCard, creatureCard)' in html
    assert 'name="soul-card"' in html
    assert "if (soulCardId) params.soul_card_id = soulCardId;" in html
    assert '💀 Absorveu ${esc(itemData.absorbed_card_name)}' in html
    assert "data.silent" in html


def test_spell_button_aparece_com_rei_mago_ou_mago_negro_sozinho():
    html = (ROOT / 'templates' / 'game' / 'game.html').read_text()

    assert 'let hasGrandMage = false;' in html
    assert "if (card.id === 'rei_mago' || card.id === 'mago_negro') hasGrandMage = true;" in html
    assert 'isMyTurn && (hasGrandMage || (hasMage && hasWitch))' in html


def test_armor_durability_labels_are_accurate():
    html = (ROOT / 'templates' / 'game' / 'game.html').read_text()

    # "Desgastada" apenas para dano parcial; zerada é quebrada e libera o slot.
    assert "const broken = isArmor && hasDurability && durability <= 0;" in html
    assert "const worn = isArmor && hasDurability && durability > 0 && durability < maxDurability;" in html
    assert "(worn ? ' (desgastada)' : ' (quebrada)')" in html
    assert 'const canUnequip = !readOnly && !isOpponent && (!isArmor || pristine || broken);' in html
    assert 'const isArmor = e && (e.type === \'armor\' || e.id === \'capacete_trevas\');' in html


def test_game_header_is_compact():
    for name in ('game', 'spectate'):
        html = (ROOT / 'templates' / 'game' / f'{name}.html').read_text()
        assert 'padding: 6px 10px; margin-bottom: 8px;' in html
        assert 'gap: 6px;' in html
        assert 'padding: 4px 8px; border-radius: 999px; font-size: .74rem;' in html
    game = (ROOT / 'templates' / 'game' / 'game.html').read_text()
    assert 'min-height: 26px;' in game
    assert 'min-height: 28px;' in game
    spectate = (ROOT / 'templates' / 'game' / 'spectate.html').read_text()
    assert 'padding: 2px 7px; border-radius: 999px;' in spectate
    assert 'margin-left: auto; padding: 5px 10px;' in spectate


def test_game_header_tem_altura_fixa_mesmo_com_muitos_oponentes():
    for name in ('game', 'spectate'):
        html = (ROOT / 'templates' / 'game' / f'{name}.html').read_text()
        assert '--header-h: 48px;' in html
        assert (
            'height: var(--header-h); min-height: var(--header-h); '
            'max-height: var(--header-h);'
        ) in html
        assert 'flex-wrap: nowrap; gap: 6px; flex-shrink: 0;' in html
        assert '.game-header > * { flex-shrink: 0; min-width: 0; }' in html
        assert 'white-space: nowrap; flex-shrink: 0;' in html
        assert 'min-height: 22px; flex-shrink: 0;' in html


def test_mobile_header_quebra_sem_empurrar_controles_para_fora():
    for name in ('game', 'spectate'):
        html = (ROOT / 'templates' / 'game' / f'{name}.html').read_text()
        assert 'height: auto; min-height: var(--header-h); max-height: none;' in html
        assert 'flex-wrap: wrap; align-content: center; row-gap: 4px; align-items: center;' in html
        assert 'order: 3;' in html

    game = (ROOT / 'templates' / 'game' / 'game.html').read_text()
    assert '.game-title { flex: 1 1 calc(100% - 92px); font-size: .95rem; gap: 4px; }' in game
    assert '.header-actions { order: 2; }' in game

    spectate = (ROOT / 'templates' / 'game' / 'spectate.html').read_text()
    assert '.game-title { flex: 1 1 calc(100% - 88px); }' in spectate
    assert '.exit-btn { margin-left: auto; flex-shrink: 0; order: 2; }' in spectate


def test_index_mobile_nao_vaza_para_as_laterais():
    html = (ROOT / 'templates' / 'index.html').read_text()

    assert 'flex-wrap: wrap; min-width: 0;' in html
    assert 'flex: 1 1 200px; min-width: 0; flex-wrap: wrap; overflow-wrap: anywhere;' in html
    assert '.game-modifiers { min-width: 0; overflow-wrap: anywhere; }' in html
    assert 'white-space: nowrap;' in html

    assert '.user-chip { flex-wrap: nowrap; align-items: center; gap: 8px; padding: 9px 10px; }' in html
    assert '.user-chip .who-label { display: none; }' in html
    assert '<span class="who-label">Logado como</span>' in html
    assert '.game-info, .game-actions { flex-basis: 100%; width: 100%; }' in html


def test_descricoes_das_mecanicas_estao_atualizadas():
    help_html = (ROOT / 'templates' / 'game' / 'docs' / 'help.html').read_text()
    rules_html = (ROOT / 'templates' / 'game' / 'docs' / 'rules.html').read_text()
    tutorial_html = (ROOT / 'templates' / 'game' / 'docs' / 'tutorial.html').read_text()
    game_html = (ROOT / 'templates' / 'game' / 'game.html').read_text()
    ai_py = (ROOT / 'twilight' / 'game' / 'ai.py').read_text()

    for html in (help_html, rules_html):
        assert '🎲 Dados de combate' in html
        assert '<td>1</td><td>50%</td><td>0%</td>' in html
        assert '<td>6</td><td>150%</td><td>100%</td>' in html
        assert 'arraste' in html.lower()

    assert 'arraste uma carta que já está em campo' in help_html
    assert 'Arraste a carta em campo para outra base sua' in rules_html
    assert 'sem IA generativa' in tutorial_html
    assert 'Arraste cartas da mão para o campo' in tutorial_html

    assert '"id": "swap_drag"' in ai_py
    assert '"id": "dice"' in ai_py
    assert "id: 'swap_drag'" in game_html
    assert "id: 'dice'" in game_html

    assert 'quantas vezes quiser no mesmo turno' in help_html
    assert 'Ilimitada (sem custo de ação)' in rules_html
    assert 'quantas vezes quiser no mesmo turno' in ai_py
    assert 'quantas vezes quiser no mesmo turno' in game_html


def test_atalhos_q_w_e_b_t_compram_abrem_cemiterio_escolhem_alvo_alternam_afk_e_alternam_chat():
    html = (ROOT / 'templates' / 'game' / 'game.html').read_text()
    help_html = (ROOT / 'templates' / 'game' / 'docs' / 'help.html').read_text()
    rules_html = (ROOT / 'templates' / 'game' / 'docs' / 'rules.html').read_text()

    assert "if (key === 'q') { evt.preventDefault(); if (gameState) drawCard(); return; }" in html
    assert "if (key === 'w') { evt.preventDefault(); showGraveyard(); return; }" in html
    assert "if (key === 'e') { evt.preventDefault(); showAttackTargetMenu(); return; }" in html
    assert "if (key === 'b') { evt.preventDefault(); toggleAfkMode(); return; }" in html
    assert "if (key === 't') { evt.preventDefault(); toggleChatMinimize(); return; }" in html
    assert "['INPUT', 'TEXTAREA', 'SELECT'].includes(focused.tagName)" in html
    assert "swal2-popup:not(.swal2-toast)" in html
    assert "!evt.ctrlKey && !evt.altKey && !evt.metaKey" in html
    assert "!evt.repeat" in html
    assert 'title="Atalho: Q"' in html
    assert 'title="Atalho: W"' in html
    assert 'title="Atalho: T"' in html
    assert "· Atalho: E" in html
    assert "· Atalho: B" in html
    assert '<kbd>Q</kbd> compra carta' in help_html
    assert '<kbd>W</kbd> abre o cemitério' in help_html
    assert '<kbd>E</kbd> escolhe o alvo do ataque' in help_html
    assert '<kbd>B</kbd> alterna o modo AFK' in help_html
    assert '<kbd>T</kbd> abre/oculta o chat' in help_html
    assert '<code>E</code> abre a lista de oponentes vivos' in rules_html
    assert '<code>B</code>' in rules_html

    afk = html.split('function canUseAfkButton() {', 1)[1]
    afk = afk.split('function setAfkMode(enabled) {', 1)[0]
    assert 'gameState.started && !gameState.finished' in afk
    assert '!me.dead && !me.is_bot && !gameState.is_spectator' in afk
    assert 'function toggleAfkMode() {' in html
    assert 'if (btn && btn.disabled) return;' in html
    assert 'setAfkMode(!currentPlayerIsAfk());' in html
    assert "getElementById('afk-btn').addEventListener('click', toggleAfkMode);" in html

    menu = html.split('function showAttackTargetMenu() {', 1)[1]
    menu = menu.split('function selectTarget(targetUsername) {', 1)[0]
    assert 'if (currentPlayerIsAfk()) {' in menu
    assert 'if (gameState.attacks_blocked || gameState.first_round) {' in menu
    assert "targetId !== currentUsername && data && !data.dead" in menu
    assert "input: 'radio'" in menu
    assert "inputValidator: (value) => !value && 'Escolha um oponente'" in menu
    assert "customClass: { popup: 'attack-target-popup' }" in menu
    assert 'if (result.isConfirmed && result.value) selectTarget(result.value);' in menu
    assert '.attack-target-popup .swal2-radio label {' in html
    assert 'grid-template-columns: 1fr !important;' in html
    assert 'background: rgba(255, 255, 255, .07) !important;' in html
    assert '.attack-target-popup .swal2-label { color: #fff !important; }' in html

    select_target = html.split('function selectTarget(targetUsername) {', 1)[1]
    assert 'if (currentPlayerIsAfk()) {' in select_target.split('const targetData', 1)[0]


def test_dados_de_defesa_ficam_visiveis_por_mais_tempo():
    html = (ROOT / 'templates' / 'game' / 'game.html').read_text()
    assert 'const defenseRolls = Array.isArray(dice.defense) ? dice.defense.length : 0;' in html
    assert '// Defesa entra depois do ataque e fica visível por mais tempo.' in html
    assert 'const delay = (index + (isDefense ? 2 : 0)) * 110;' in html
    assert 'timer: defenseRolls ? 9000 : 6500,' in html
    assert 'timerProgressBar: true,' in html


def test_cartas_tem_arte_jpg_com_fallback_para_emoji():
    card_ids = tuple(sorted(CARDS))
    cards_dir = ROOT / 'static' / 'cards'
    for card_id in card_ids:
        jpg = cards_dir / f'{card_id}.jpg'
        assert jpg.exists(), f'falta arte: {jpg}'
        content = jpg.read_bytes()
        assert content[:3] == b'\xff\xd8\xff'
        assert len(content) > 20_000
        assert not (cards_dir / f'{card_id}.svg').exists()

    game = (ROOT / 'templates' / 'game' / 'game.html').read_text()
    spectate = (ROOT / 'templates' / 'game' / 'spectate.html').read_text()
    sw = (ROOT / 'static' / 'sw.js').read_text()

    # Todas as artes entram no cache versionado (inclusive as armadilhas).
    assert "const CACHE = 'twilight-battle-v8';" in sw

    assert "function getCardArtHtml(card, extraClass = '')" in game
    assert '<div class="slot-emoji">${art}</div>' in game
    assert '<div class="card-emoji">${art}</div>' in game
    assert "function getSpectatorArtHtml(card)" in spectate
    assert '<div class="slot-emoji">${art}</div>' in spectate
    assert 'const icon = getSpectatorArtHtml(card);' in spectate

    # Sem lista fixa: qualquer carta com JPEG disponível já renderiza arte.
    assert 'CARD_ART_IDS' not in game
    assert 'SPECTATOR_CARD_ART_IDS' not in spectate
    assert 'if (!card || !id || card.fog || card.name === \'???\')' in game
    assert 'if (!card || !id || card.fog || card.name === \'???\')' in spectate
    assert 'this.nextElementSibling.hidden=false' in game
    assert 'this.nextElementSibling.hidden=false' in spectate

    assert 'src="/static/cards/${id}.jpg"' in game
    assert 'src="/static/cards/${id}.jpg"' in spectate
    for card_id in card_ids:
        assert f"'/static/cards/{card_id}.jpg'" in sw

    # A arte nunca inicia o drag nativo: quem arrasta é a carta inteira.
    assert 'draggable="false"' in game
    assert '-webkit-user-drag: none;' in game
    assert "if (evt.target && evt.target.tagName === 'IMG') evt.preventDefault();" in game
    assert "const modalArt = getCardArtHtml(card, 'card-art-modal');" in game
    assert '<div style="text-align:center;margin:4px 0 10px;">${modalArt}</div>' in game
    assert '.card-art.card-art-modal {' in game


def test_trocas_de_posicao_sao_ilimitadas_no_mesmo_turno():
    game = Game('TSW', 'alice')
    game.add_player('s1', 'alice')
    game.add_player('s2', 'bob')
    game.started = True
    game.current_turn = 'alice'
    game.turn_actions_used = {'alice': {}, 'bob': {}}

    atk = dict(CARDS['elfo'])
    atk['instance_id'] = 'atk1'
    dfn = dict(CARDS['orc'])
    dfn['instance_id'] = 'dfn1'
    player = game.player_data['alice']
    player['attack_bases'][0] = atk
    player['defense_bases'][0] = dfn

    for i in range(5):
        result = game.swap_positions('alice', 'attack', 0, 'defense', 0)
        assert result['success'] is True
        esperado = 'dfn1' if i % 2 == 0 else 'atk1'
        assert player['attack_bases'][0]['instance_id'] == esperado

    assert 'swap' not in game.get_max_actions('alice')
    assert game.turn_actions_used['alice'].get('swap', 0) == 0
    assert player['free_swap_used'] is False


def test_tabuleiro_bloqueia_selecao_de_texto_no_toque():
    for name in ('game', 'spectate'):
        html = (ROOT / 'templates' / 'game' / f'{name}.html').read_text()
        assert '.game-container, .game-container * {' in html
        assert '-webkit-user-select: none;' in html
        assert 'user-select: none;' in html
        assert '-webkit-touch-callout: none;' in html
        assert '.game-container .chat-messages' in html
        assert 'user-select: text;' in html


def test_area_dos_oponentes_e_mais_cheia():
    for name in ('game', 'spectate'):
        html = (ROOT / 'templates' / 'game' / f'{name}.html').read_text()
        assert 'padding: 16px 18px;' in html
        assert 'border-radius: 18px;' in html
        assert 'width: 74px;' in html
        assert 'min-height: 92px;' in html


def test_esc_fecha_modal_e_finaliza_turno_sem_nada_aberto():
    html = (ROOT / 'templates' / 'game' / 'game.html').read_text()
    assert "if (evt.key !== 'Escape') return;" in html
    assert "cardMenu.style.display === 'block'" in html
    assert "document.querySelector('.swal2-modal')" in html
    assert 'Swal.close();' in html
    assert 'active.blur();' in html
    assert 'endTurnBtn.click();' in html


def test_mobile_layout_reserves_space_and_compacts_cards():
    for name in ('game', 'spectate'):
        html = (ROOT / 'templates' / 'game' / f'{name}.html').read_text()
        assert 'calc(76px + ' in html
        assert 'max-height: min(62dvh, 520px);' in html
        assert 'max-height: calc(64px + env(safe-area-inset-bottom, 0px));' in html
        assert 'font-size: 16px;' in html
        assert 'grid-template-columns: 1fr;' in html


def test_desktop_allows_scroll_and_spectator_notice_is_out_of_the_board():
    html = (ROOT / 'templates' / 'game' / 'game.html').read_text()
    assert 'html, body { height: auto; min-height: 100%; overflow-x: hidden; overflow-y: auto; }' in html
    assert 'grid-template-rows: auto auto minmax(0, 1fr);' in html
    assert '.player-area .hand-area { flex: 1 1 auto; min-height: 0; }' in html
    assert '#spectator-message.waiting-room {' in html
    assert 'grid-row: 4; z-index: 1;' in html
    assert 'min-width: 0; min-height: 0; overflow: visible;' in html


def test_lobby_modifier_edits_survive_lobby_updates():
    html = (ROOT / 'templates' / 'game' / 'game.html').read_text()
    for marker in (
        'let lobbyModifiersDirty',
        'function applyLobbyModifiers(data)',
        "checkbox.addEventListener('change'",
        "typeof data.is_creator === 'boolean'",
        'data.creator === currentUsername',
    ):
        assert marker in html


def test_friendly_type_labels_reach_ui_and_reports():
    assert _friendly_type('creature') == 'Criatura'
    assert _friendly_type('trap') == 'Armadilha'
    assert _friendly_type('weapon') == 'Arma'
    assert _friendly_type(None) == 'Carta'

    for name in ('game.html', 'spectate.html'):
        html = (ROOT / 'templates' / 'game' / name).read_text()
        assert 'creature: \'Criatura\'' in html
        assert 'function friendlyType(type)' in html


def test_kit_medico_usa_player_action_sem_mago_e_sem_novo_evento():
    html = (ROOT / 'templates' / 'game' / 'game.html').read_text()

    assert "if (card.type === 'item')" in html
    assert "action: 'use_item'" in html
    assert "card_id: cardId" in html
    assert "hasMageForSpell(card.id)" in html
    assert "if (spellId === 'kit_medico') {" in html
    assert 'window.selectKitMedicoTarget = function(spellId)' in html
    assert 'window.selectKitMedicoCreature = function(spellId, instanceId)' in html
    assert 'function isKitMedicoCard(card)' in html
    assert 'function isKitMedicoValidTarget(card)' in html
    assert 'if (isKitMedicoCard(card))' in html
    assert 'emitKitMedicoSpell(state.card.instance_id || state.card.id, target)' in html
    assert "target_card_id: creatureCard.instance_id" in html
    assert "action: 'cast_spell'" in html
    assert "'lobisomem_crepusculo', 'zumbi', 'vampiro'," in html
    assert "socket.on('action_success'" in html
    assert "socket.on('action_error'" in html


def test_ouro_visivel_e_transferencia_usa_player_action():
    html = (ROOT / 'templates' / 'game' / 'game.html').read_text()
    assert 'id="player-gold"' in html
    assert 'id="player-gold-stat"' in html
    assert "onclick=\"openGoldTransferModal()\"" in html
    assert 'id="transfer-gold-btn"' not in html
    assert 'gold-transfer-popup' in html
    assert 'class="gold-transfer"' in html
    assert 'id="gold-amount"' in html
    assert 'function openGoldTransferModal()' in html
    assert "action: 'transfer_gold'" in html

    spectate = (ROOT / 'templates' / 'game' / 'spectate.html').read_text()
    assert 'playerData.gold' in spectate

    handlers = (ROOT / 'twilight' / 'sockets' / 'handlers.py').read_text()
    assert "'gold': int(player_data.get('gold', 0) or 0)" in handlers
    assert "elif action == 'transfer_gold':" in handlers


def test_ficha_da_carta_mostra_recompensa_de_caca():
    html = (ROOT / 'templates' / 'game' / 'game.html').read_text()
    assert "const bounty = Number(card.bounty) || 0;" in html
    assert '🪙 Recompensa' in html
    assert 'ao ser abatida em combate' in html

    admin = (ROOT / 'templates' / 'security' / 'admin.html').read_text()
    assert "c.bounty ? ' · 🪙' + c.bounty : ''" in admin


def test_mobile_evita_redesenho_repetido_e_blur_pesado():
    html = (ROOT / 'templates' / 'game' / 'game.html').read_text()
    # Polling não pode recriar mão/bases/oponentes quando o snapshot é igual.
    assert 'lastRenderedGameStateKey' in html
    assert 'const stateKey = JSON.stringify(gameState);' in html
    assert 'lastPlayerAreaKey' in html
    assert 'lastOpponentsAreaKey' in html
    # Sem timer de 0ms para montar as bases dos oponentes.
    assert 'setTimeout(() => {\n                const attackRow' not in html
    # Imagens decodificam sem bloquear a thread principal.
    assert 'decoding="async"' in html
    # No mobile, superfícies sólidas e menos animações contínuas.
    assert 'backdrop-filter: none !important;' in html
    assert 'body::before { display: none; }' in html
    # Histórico do chat não cresce sem limite.
    assert 'MAX_CHAT_MESSAGES' in html
