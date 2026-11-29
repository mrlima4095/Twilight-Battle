"""Fotos de perfil: upload local, URL e sincronização com a Lucy."""
import base64
from pathlib import Path

from twilight.auth.service import update_account

ROOT = Path(__file__).resolve().parents[1]

# PNG 1x1 transparente — suficiente para validar assinatura e roundtrip.
PNG_DATA_URL = (
    'data:image/png;base64,'
    'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8DwHwAFAAH/q842iQAAAABJRU5ErkJggg=='
)


def _register(client, username):
    response = client.post('/api/register', json={'username': username, 'password': 'pass1234'})
    assert response.get_json()['success'] is True


def test_internal_upload_is_served_and_exposed(client):
    _register(client, 'avatar_upload')

    saved = client.post('/api/account/avatar', json={'data_url': PNG_DATA_URL})
    assert saved.status_code == 200
    assert saved.get_json()['success'] is True

    account = client.get('/api/account').get_json()['account']
    avatar = account['avatar']
    assert avatar['editable'] is True
    assert avatar['source'] == 'upload'
    assert avatar['url'].startswith('/api/avatar/avatar_upload?v=')

    image = client.get(avatar['url'])
    assert image.status_code == 200
    assert image.mimetype == 'image/png'
    assert image.data.startswith(base64.b64decode(PNG_DATA_URL.split(',', 1)[1])[:8])

    directory = client.get('/api/avatars').get_json()['avatars']
    assert directory['avatar_upload'] == avatar['url']


def test_internal_url_and_remove(client):
    _register(client, 'avatar_urluser')

    response = client.post('/api/account/avatar', json={'url': 'https://example.com/photo.png'})
    assert response.status_code == 200
    assert response.get_json()['avatar']['url'] == 'https://example.com/photo.png'
    assert response.get_json()['avatar']['source'] == 'url'

    removed = client.delete('/api/account/avatar')
    assert removed.status_code == 200
    assert removed.get_json()['avatar']['url'] == ''
    assert 'avatar_urluser' not in client.get('/api/avatars').get_json()['avatars']


def test_invalid_avatars_are_rejected(client):
    _register(client, 'avatar_invalid')

    for payload in (
        {'url': 'javascript:alert(1)'},
        {'url': '/relative.png'},
        {'data_url': 'data:text/html;base64,PHNjcmlwdD4='},
        {'data_url': PNG_DATA_URL, 'url': 'https://example.com/other.png'},
        {},
    ):
        response = client.post('/api/account/avatar', json=payload)
        assert response.status_code == 400


def test_lucy_account_avatar_is_not_editable(client):
    _register(client, 'avatar_lucy')
    update_account('avatar_lucy', {'auth_provider': 'lucy', 'avatar_source': 'lucy'})

    response = client.post('/api/account/avatar', json={'url': 'https://example.com/x.png'})
    assert response.status_code == 400
    assert 'Lucy' in response.get_json()['message']
    assert client.get('/api/account').get_json()['account']['avatar']['editable'] is False


def test_profile_pages_and_game_expose_avatar_ui(client):
    _register(client, 'avatar_ui')

    settings = client.get('/settings').get_data(as_text=True)
    for needle in (
        'id="avatarPreview"', 'id="avatarFile"', 'id="avatarUrl"',
        'id="saveAvatarBtn"', 'id="removeAvatarBtn"', 'id="avatarLucyNote"',
    ):
        assert needle in settings

    landing = client.get('/').get_data(as_text=True)
    assert 'id="loggedAvatar"' in landing

    journal = client.get('/journal').get_data(as_text=True)
    assert 'TwilightAvatars.apply' in journal

    game = (ROOT / 'templates' / 'game' / 'game.html').read_text()
    spectate = (ROOT / 'templates' / 'game' / 'spectate.html').read_text()
    assert 'id="current-avatar"' in game
    assert 'class="chat-avatar"' in game
    assert 'TwilightAvatars.create(playerId, 30)' in game
    assert 'TwilightAvatars.create(playerId, 30)' in spectate
    assert 'class="chat-avatar"' in spectate

    css = (ROOT / 'static' / 'css' / 'avatars.css').read_text()
    js = (ROOT / 'static' / 'js' / 'twilight-avatars.js').read_text()
    assert '.avatar-shell .avatar-img' in css
    assert 'position: absolute;' in css
    assert "entry.initial.style.display = 'none'" in js
