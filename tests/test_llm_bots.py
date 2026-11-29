"""Provedores LLM e bots da sala jogando via tool calls."""
from twilight.game import ai
from twilight.game import llm as llm_mod
from twilight.game.engine import Game
from twilight.game.lobby import lobby_payload
from twilight.state import games


def _user(app, username):
    client = app.test_client()
    r = client.post('/api/register', json={
        'username': username, 'password': 'pass1234',
    })
    assert r.get_json()['success'] is True
    return client


def _provider(client, name='Meu provedor', models='gpt-4o-mini\ngpt-4o'):
    r = client.post('/api/llm/providers', json={
        'name': name,
        'kind': 'openai',
        'base_url': 'https://api.openai.com/v1',
        'api_key': 'sk-super-secreto-123456',
        'models': models,
    })
    assert r.status_code == 200, r.get_json()
    return r.get_json()['provider']


def _game_with_bot(bot_llm=None):
    game = Game('LLM-TEST', 'humano')
    game.add_player('sid-human', 'humano')
    ai.add_bot(game, name='bot_llm', difficulty='normal', llm=bot_llm)
    game.started = True
    game.first_round = False
    game.attacks_blocked = False
    game.current_turn = game.players.index('bot_llm')
    return game


# ------------------------------------------------------------------ conta/API

def test_provider_crud_masks_api_key(app):
    client = _user(app, 'llm_provider_crud')
    provider = _provider(client)
    assert provider['api_key_masked'] != 'sk-super-secreto-123456'
    assert 'sk-super-secreto' not in provider['api_key_masked']
    assert provider['models'] == ['gpt-4o-mini', 'gpt-4o']

    listed = client.get('/api/llm/providers').get_json()
    assert listed['success'] is True
    assert listed['providers'][0]['id'] == provider['id']

    updated = client.post('/api/llm/providers', json={
        'id': provider['id'], 'name': 'Renomeado', 'api_key': '',
        'models': ['modelo-unico'],
    }).get_json()
    assert updated['success'] is True
    assert updated['provider']['name'] == 'Renomeado'
    assert updated['provider']['models'] == ['modelo-unico']
    # api_key vazia preserva a chave antiga (e o mask continua o mesmo).
    assert updated['provider']['api_key_masked'] == provider['api_key_masked']

    deleted = client.delete(f"/api/llm/providers/{provider['id']}").get_json()
    assert deleted['success'] is True
    assert deleted['providers'] == []


def test_provider_requires_auth(client):
    assert client.get('/api/llm/providers').status_code == 401
    assert client.get('/api/llm/models').status_code == 401


def test_fetch_models_saves_returned_list(app, monkeypatch):
    from twilight.routes import llm as llm_routes

    client = _user(app, 'llm_fetch_models')
    provider = _provider(client, models='')
    monkeypatch.setattr(
        llm_routes, 'fetch_models', lambda p: ['modelo-a', 'modelo-b'],
    )
    r = client.post(f"/api/llm/providers/{provider['id']}/models")
    data = r.get_json()
    assert r.status_code == 200
    assert data['success'] is True
    assert data['provider']['models'] == ['modelo-a', 'modelo-b']

    options = client.get('/api/llm/models').get_json()['models']
    assert len(options) == 2
    assert options[0]['provider_id'] == provider['id']
    assert options[0]['model'] == 'modelo-a'


def test_settings_page_exposes_llm_panel(app):
    client = _user(app, 'llm_settings_page')
    body = client.get('/settings').get_data(as_text=True)
    for marker in ('id="llmPanel"', 'id="llmName"', 'id="saveLlmBtn"'):
        assert marker in body


# --------------------------------------------------------------------- lobby

def test_game_page_exposes_llm_selector(app):
    client = _user(app, 'llm_game_page')
    r = client.post('/api/create-game', json={'max_players': 4})
    game_id = r.get_json()['game_id']
    body = client.get(f'/game/{game_id}').get_data(as_text=True)
    for marker in (
        'id="bot-llm-select"', 'id="set-bot-llm-btn"',
        "fetch('/api/llm/models')", "action: 'llm'",
    ):
        assert marker in body


def test_fill_bots_attaches_llm_and_lobby_hides_key(app):
    client = _user(app, 'llm_lobby_host')
    provider = _provider(client)
    r = client.post('/api/create-game', json={'max_players': 4})
    game_id = r.get_json()['game_id']
    games[game_id].add_player('sid-llm-host', 'llm_lobby_host')

    added = client.post(f'/api/games/{game_id}/bots', json={
        'action': 'fill', 'difficulty': 'normal', 'count': 2,
        'llm_provider_id': provider['id'], 'llm_model': 'gpt-4o-mini',
    }).get_json()
    assert added['success'] is True

    game = games[game_id]
    for username in (p['username'] for p in added['added']):
        config = game.player_data[username]['llm']
        assert config['model'] == 'gpt-4o-mini'
        assert config['api_key'] == 'sk-super-secreto-123456'
    assert game.bot_llm['model'] == 'gpt-4o-mini'

    payload = lobby_payload(game)
    bot_names = {p['username'] for p in added['added']}
    bot_rows = [p for p in payload['players'] if p['username'] in bot_names]
    assert len(bot_rows) == 2
    summary = bot_rows[0]['llm']
    assert summary['model'] == 'gpt-4o-mini'
    assert 'api_key' not in summary
    assert 'sk-super-secreto' not in str(payload)

    # Aplicar outro modelo a todos os bots existentes.
    changed = client.post(f'/api/games/{game_id}/bots', json={
        'action': 'llm', 'llm_provider_id': provider['id'], 'llm_model': 'gpt-4o',
    }).get_json()
    assert changed['success'] is True
    for username in (p['username'] for p in added['added']):
        assert game.player_data[username]['llm']['model'] == 'gpt-4o'

    # Limpar LLM de todos os bots.
    cleared = client.post(f'/api/games/{game_id}/bots', json={
        'action': 'llm', 'llm_provider_id': '',
    }).get_json()
    assert cleared['success'] is True
    assert all('llm' not in game.player_data[p] for p in game.players
               if game.player_data[p].get('is_bot'))
    assert game.bot_llm is None


def test_llm_preservada_ao_reconfigurar_e_rematch():
    config = {
        'provider_id': 'p1', 'name': 'Local', 'kind': 'openai',
        'base_url': 'http://localhost:11434/v1', 'api_key': '', 'model': 'llama3',
    }
    game = _game_with_bot(config)
    game.apply_room_config(max_players=4, modifiers=['war_front'])
    assert game.player_data['bot_llm']['llm']['model'] == 'llama3'

    game.reset_to_lobby(last_winner='humano')
    assert game.player_data['bot_llm']['llm']['model'] == 'llama3'


# -------------------------------------------------------------- tool calling

def test_contexto_e_tools_sao_serializaveis():
    game = _game_with_bot({
        'provider_id': 'p1', 'name': 'Local', 'kind': 'openai',
        'base_url': 'http://localhost/v1', 'api_key': '', 'model': 'llama3',
    })
    game.player_data['bot_llm']['hand'] = [{
        'instance_id': 'carta-1', 'id': 'elfo', 'name': 'Elfo',
        'type': 'creature', 'attack': 512, 'life': 100,
    }]
    game.player_data['humano']['defense_bases'][0] = {
        'instance_id': 'def-1', 'id': 'zumbi', 'name': 'Zumbi',
        'type': 'creature', 'attack': 128, 'life': 100,
    }
    game.modifiers = ['fog_of_war']
    game.time_of_day = 'night'

    context = llm_mod.build_game_context(game, 'bot_llm')
    assert context['you']['hand'][0]['instance_id'] == 'carta-1'
    assert context['time_of_day'] == 'night'
    assert context['modifiers'] == ['fog_of_war']
    assert context['opponents'][0]['defense_bases'][0]['fog'] is True
    import json
    json.dumps(context)  # precisa ser serializável para virar prompt

    names = {t['function']['name'] for t in llm_mod.GAME_TOOLS}
    assert {'draw', 'play_card', 'attack', 'end_turn'} <= names


def test_plan_with_llm_sanitiza_tool_calls(monkeypatch):
    game = _game_with_bot({
        'provider_id': 'p1', 'name': 'Local', 'kind': 'openai',
        'base_url': 'http://localhost/v1', 'api_key': '', 'model': 'llama3',
    })
    game.player_data['bot_llm']['hand'] = [{
        'instance_id': 'carta-1', 'id': 'elfo', 'name': 'Elfo', 'type': 'creature',
    }]
    captured = {}

    def fake_call(provider, model, messages):
        captured['model'] = model
        captured['prompt'] = messages[-1]['content']
        return {'text': '', 'tool_calls': [
            {'name': 'draw', 'arguments': {}},
            {'name': 'play_card', 'arguments': {
                'card_id': 'carta-1', 'position_type': 'attack', 'position_index': 0,
            }},
            {'name': 'play_card', 'arguments': {
                'card_id': 'carta-alucinada', 'position_type': 'attack', 'position_index': 0,
            }},
            {'name': 'end_turn', 'arguments': {}},
        ]}

    monkeypatch.setattr(llm_mod, 'call_llm', fake_call)
    plan = llm_mod.plan_with_llm(game, 'bot_llm', {}, 'llama3')

    assert captured['model'] == 'llama3'
    assert 'carta-1' in captured['prompt']
    assert [s['action'] for s in plan] == ['draw', 'play_card', 'end_turn']
    assert plan[1]['params']['card_id'] == 'carta-1'


def test_payloads_forcam_tool_calling(monkeypatch):
    captured = {}

    def fake_request(url, payload, headers, method='POST'):
        captured['url'] = url
        captured['payload'] = payload
        if '/messages' in url:
            return {'content': [{'type': 'tool_use', 'name': 'draw', 'input': {}}]}
        return {'choices': [{'message': {
            'content': '',
            'tool_calls': [{'function': {'name': 'draw', 'arguments': '{}'}}],
        }}]}

    monkeypatch.setattr(llm_mod, '_request', fake_request)

    openai_answer = llm_mod.call_llm(
        {'kind': 'openai', 'base_url': 'https://api.openai.com', 'api_key': 'k'},
        'gpt-4o-mini', [{'role': 'user', 'content': 'jogue'}],
    )
    assert captured['payload']['tool_choice'] == 'required'
    assert openai_answer['tool_calls'][0]['name'] == 'draw'

    anthropic_answer = llm_mod.call_llm(
        {'kind': 'anthropic', 'base_url': 'https://api.anthropic.com', 'api_key': 'k'},
        'claude-3-5-haiku-latest', [{'role': 'user', 'content': 'jogue'}],
    )
    assert captured['payload']['tool_choice'] == {'type': 'any'}
    assert anthropic_answer['tool_calls'][0]['name'] == 'draw'


def test_sanitizador_preserva_alma_da_lamina_no_cemiterio():
    game = _game_with_bot()
    game.player_data['bot_llm']['hand'] = [{
        'instance_id': 'blade-1', 'id': 'lamina_almas', 'name': 'Lâmina das Almas',
        'type': 'weapon', 'attack': 0,
    }]
    game.player_data['bot_llm']['attack_bases'][0] = {
        'instance_id': 'elfo-1', 'id': 'elfo', 'name': 'Elfo',
        'type': 'creature', 'attack': 100, 'life': 100,
    }
    game.graveyard = [{
        'instance_id': 'soul-dragon', 'id': 'dragao', 'name': 'Dragão',
        'type': 'creature', 'attack': 250, 'ability': 'dragon_burn',
    }]

    plan = llm_mod.sanitize_steps(game, 'bot_llm', [{
        'name': 'equip_item',
        'arguments': {
            'item_card_id': 'Lâmina das Almas',
            'creature_card_id': 'Elfo',
            'soul_card_id': 'Dragão',
        },
    }])

    assert plan[0]['params'] == {
        'item_card_id': 'blade-1',
        'creature_card_id': 'elfo-1',
        'soul_card_id': 'soul-dragon',
    }


def test_sanitizador_aceita_nome_da_carta_e_display_name():
    game = _game_with_bot()
    game.player_data['bot_llm']['hand'] = [{
        'instance_id': 'carta-1', 'id': 'elfo', 'name': 'Elfo', 'type': 'creature',
    }]
    game.player_data['humano']['name'] = 'Jogador Humano'

    plan = llm_mod.sanitize_steps(game, 'bot_llm', [
        {'name': 'play_card', 'arguments': {
            'card_id': 'Elfo', 'position_type': 'attack', 'position_index': 0,
        }},
        {'name': 'attack', 'arguments': {'target_id': 'Jogador Humano'}},
        {'name': 'end_turn', 'arguments': {}},
    ])

    assert plan[0]['params']['card_id'] == 'carta-1'
    assert plan[1]['params']['target_id'] == 'humano'
    assert plan[-1]['action'] == 'end_turn'


def test_plan_with_llm_insiste_ate_receber_uma_tool(monkeypatch):
    game = _game_with_bot()
    tentativas = []

    def fake_call(provider, model, messages):
        tentativas.append(messages[-1]['content'])
        if len(tentativas) == 1:
            return {'text': 'Vou pensar melhor', 'tool_calls': []}
        return {'text': '', 'tool_calls': [
            {'name': 'draw', 'arguments': {}},
            {'name': 'end_turn', 'arguments': {}},
        ]}

    monkeypatch.setattr(llm_mod, 'call_llm', fake_call)
    plan = llm_mod.plan_with_llm(game, 'bot_llm', {}, 'modelo')

    assert len(tentativas) == 2
    assert 'NÃO CHAMOU NENHUMA FERRAMENTA' in tentativas[1]
    assert [step['action'] for step in plan] == ['draw', 'end_turn']


def test_turno_do_bot_executa_plano_do_llm(monkeypatch):
    game = _game_with_bot({
        'provider_id': 'p1', 'name': 'Local', 'kind': 'openai',
        'base_url': 'http://localhost/v1', 'api_key': '', 'model': 'llama3',
    })
    games[game.game_id] = game
    monkeypatch.setattr(ai.socketio, 'sleep', lambda *a, **k: None)
    monkeypatch.setattr(ai.socketio, 'emit', lambda *a, **k: None)
    monkeypatch.setattr(ai, 'schedule_bot_turn', lambda *a, **k: None)
    monkeypatch.setattr(ai, '_persist_turn', lambda *a, **k: None)

    chamadas = []

    def fake_plan(g, bot, provider, model):
        chamadas.append((bot, model))
        return [
            {'action': 'draw', 'params': {}},
            {'action': 'end_turn', 'params': {}},
        ]

    monkeypatch.setattr(llm_mod, 'plan_with_llm', fake_plan)
    try:
        ai.run_bot_turn(game.game_id)
    finally:
        games.pop(game.game_id, None)

    assert chamadas == [('bot_llm', 'llama3')]
    assert game.players[game.current_turn] == 'humano'


def test_erro_do_llm_cai_para_ia_local(monkeypatch):
    game = _game_with_bot({
        'provider_id': 'p1', 'name': 'Local', 'kind': 'openai',
        'base_url': 'http://localhost/v1', 'api_key': '', 'model': 'llama3',
    })
    games[game.game_id] = game
    monkeypatch.setattr(ai.socketio, 'sleep', lambda *a, **k: None)
    monkeypatch.setattr(ai.socketio, 'emit', lambda *a, **k: None)
    monkeypatch.setattr(ai, 'schedule_bot_turn', lambda *a, **k: None)
    monkeypatch.setattr(ai, '_persist_turn', lambda *a, **k: None)

    def explode(*args, **kwargs):
        raise llm_mod.LLMError('servidor fora do ar')

    monkeypatch.setattr(llm_mod, 'plan_with_llm', explode)
    fallback = []

    def fake_local(g, bot, diff):
        fallback.append(diff)
        return [{'action': 'end_turn', 'params': {}}]

    monkeypatch.setattr(ai, 'plan_bot_actions', fake_local)
    try:
        ai.run_bot_turn(game.game_id)
    finally:
        games.pop(game.game_id, None)

    assert fallback == ['normal']
    assert game.players[game.current_turn] == 'humano'
