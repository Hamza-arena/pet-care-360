"""Split-screen login: form left, marketing slider right (60s)."""
import os


def test_login_split_layout_and_form_preserved(client):
    resp = client.get('/auth/login')
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    # Split layout: left login panel, right slider
    assert 'login-split' in html and 'login-panel' in html
    assert 'login-slider' in html and 'id="loginSlider"' in html
    assert html.index('login-panel') < html.index('login-slider')
    # Existing form behavior preserved
    assert 'name="email"' in html and 'name="password"' in html
    assert 'name="remember_me"' in html and 'name="submit"' in html
    assert 'action="/auth/login"' in html
    assert '/auth/register' in html
    # Logo + theme toggle still present
    assert 'pc-logo' in html and 'data-theme-toggle' in html
    # Slider JS wired
    assert 'js/login-slider.js' in html


def test_login_slider_slides_dots_and_60s_timer(client):
    html = client.get('/auth/login').get_data(as_text=True)
    assert 'data-interval="60000"' in html  # 60 second auto-advance
    assert html.count('data-slide') >= 3
    assert html.count('data-slider-dot') >= 3
    assert 'data-slider-prev' in html and 'data-slider-next' in html
    for img in ('img/hero-clinic.jpg', 'img/about-clinic.jpg', 'img/facility-exam.jpg'):
        assert img in html
    # Honest marketing topics: find clinic, doctors, for clinics
    assert 'vet clinic near you' in html
    assert 'Know your doctor before you visit' in html
    assert 'without the register book' in html


def test_login_slider_assets_exist(app):
    static = app.static_folder
    js_path = os.path.join(static, 'js/login-slider.js')
    assert os.path.isfile(js_path)
    with open(js_path) as fh:
        js = fh.read()
    assert '60000' in js
    assert 'prefers-reduced-motion' in js
    assert 'mouseenter' in js and 'focusin' in js  # pause on hover/focus
    with open(os.path.join(static, 'css/theme.css')) as fh:
        css = fh.read()
    assert '.login-split' in css and '.login-slider' in css
    assert '[data-theme="dark"] .login-panel' in css


def test_register_page_still_loads(client):
    resp = client.get('/auth/register')
    assert resp.status_code == 200
