"""Logo, dashboard hero and dark/light theme toggle markup."""
import os


def test_public_pages_have_logo_toggle_and_theme_bootstrap(client):
    for path in ('/', '/find-a-clinic', '/auth/login'):
        resp = client.get(path)
        assert resp.status_code == 200, path
        html = resp.get_data(as_text=True)
        assert 'pc-logo' in html, path                     # supplied logo
        assert 'img/logo-full.png' in html, path           # light variant
        assert 'img/logo-full-dark.png' in html, path      # dark variant
        assert 'alt="PetCare360 logo"' in html, path
        assert 'data-theme-toggle' in html, path           # sun/moon toggle
        assert "pc360.theme" in html, path                 # pre-paint script
        assert 'prefers-color-scheme: dark' in html, path
        assert 'css/theme.css' in html, path
        assert 'js/theme.js' in html, path
        assert 'img/favicon.ico' in html, path             # favicon
        assert 'img/logo-icon-32.png' in html, path


def test_admin_dashboard_hero_and_toggle(auth_client):
    resp = auth_client.get('/dashboard')
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert 'dash-hero' in html
    assert 'img/hero-clinic.jpg' in html
    assert 'dash-hero-chip' in html
    assert 'New appointment' in html and 'Add pet' in html and 'Add staff' in html
    assert 'data-theme-toggle' in html
    assert 'img/logo-full-dark.png' in html  # sidebar logo (dark background)
    assert 'img/logo-icon-dark.png' in html  # hero corner icon


def test_logo_and_theme_assets_exist(app):
    static = app.static_folder
    for rel in ('img/logo-full.png', 'img/logo-full-dark.png',
                'img/logo-icon.png', 'img/logo-icon-dark.png',
                'img/logo-icon-32.png', 'img/logo-icon-192.png',
                'img/favicon.ico',
                'css/theme.css', 'js/theme.js', 'img/hero-clinic.jpg'):
        assert os.path.isfile(os.path.join(static, rel)), rel
    with open(os.path.join(static, 'css/theme.css')) as fh:
        css = fh.read()
    assert '[data-theme="dark"]' in css
    assert '.pc-logo-tone-auto .pc-logo-dark' in css  # theme logo switching
    assert '@media print' in css  # print stays light
    with open(os.path.join(static, 'js/theme.js')) as fh:
        js = fh.read()
    assert 'localStorage' in js and 'data-bs-theme' in js
