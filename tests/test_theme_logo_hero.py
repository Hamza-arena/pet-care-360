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


def test_teal_coral_theme_tokens_and_coral_discipline(app, client):
    with open(os.path.join(app.static_folder, 'css/theme.css')) as fh:
        css = fh.read()
    for token in ('--brand-ink:#12332F', '--brand-teal:#0B6B5C',
                  '--brand-mint:#EEF7F4', '--brand-line:#DCE9E5',
                  '--brand-coral:#F26B4E', '--brand-muted:#3F5B56',
                  '--brand-error:#B3261E'):
        assert token in css
    # Coral is a filled booking action with ink text, never white text.
    assert '.btn-book-coral' in css
    assert 'background-color:var(--brand-coral);border-color:var(--brand-coral);color:var(--brand-ink)' in css
    assert '.clinic-marker-selected .clinic-pin-img' in css  # chibi pin, coral glow on select
    with open(os.path.join(app.static_folder, 'js/find-clinic.js')) as fh:
        js = fh.read()
    assert 'clinic-pin-img' in js  # chibi image pins, not plain dots
    assert 'clinic-marker-selected' in js
    for path in ('/find-a-clinic', '/clinics/demo-greenpaws-f7'):
        resp = client.get(path)
        assert resp.status_code == 200, path
        assert 'btn-book-coral' in resp.get_data(as_text=True), path


def test_status_badge_colours_keep_labels(app):
    with app.test_request_context():
        from flask import render_template_string
        html = render_template_string(
            '{% from "macros/ui.html" import status_badge %}'
            '{{ status_badge("Requested") }}{{ status_badge("Scheduled") }}'
            '{{ status_badge("Confirmed") }}{{ status_badge("Checked-In") }}'
            '{{ status_badge("In-Consultation") }}{{ status_badge("Completed") }}'
            '{{ status_badge("Cancelled") }}{{ status_badge("No-Show") }}'
        )
    assert 'tone-warning">Requested' in html
    assert 'tone-warning">Scheduled' in html
    assert 'tone-success">Confirmed' in html
    assert 'tone-success">Checked-In' in html
    assert 'tone-success">In-Consultation' in html
    assert 'tone-success">Completed' in html
    assert 'tone-neutral">Cancelled' in html
    assert 'tone-neutral">No-Show' in html
