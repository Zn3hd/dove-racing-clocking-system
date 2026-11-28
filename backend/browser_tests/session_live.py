"""Real browser password change and revocation of a second browser session."""
import os

import pytest
from playwright.sync_api import expect, sync_playwright
from qr_live import live_server, login_ui, ok

pytestmark = pytest.mark.skipif(not os.getenv('QR_AUDIT_DATABASE_URL'),
                              reason='Disposable localhost browser database required')


def test_password_change_signs_out_other_browser(live_server):
    server = live_server
    email = 'chairman@qr-audit.example.test'
    password = 'Audit-chairman-password-2026'
    access = ok(server['api'].post('/auth/login', json={
        'email': email, 'password': password}))['access_token']
    ok(server['api'].post('/clubs', headers={'Authorization': 'Bearer ' + access},
                         json={'name': 'Session Revocation Test Club'}), 201)
    with sync_playwright() as tool:
        options = {'headless': True}
        if os.getenv('BROWSER_EXECUTABLE'):
            options['executable_path'] = os.environ['BROWSER_EXECUTABLE']
        browser = tool.chromium.launch(**options)
        try:
            first, second = browser.new_context(), browser.new_context()
            a, b = first.new_page(), second.new_page()
            for page in (a, b):
                page.goto(server['origin'] + '/dashboard/')
                login_ui(page, '#login-form', email, password)
                expect(page.locator('#refresh-button')).to_be_visible()
            a.locator('#password-button').click()
            form = a.locator('#password-form')
            form.locator('[name=current_password]').fill(password)
            form.locator('[name=new_password]').fill('Browser-replacement-password-2026')
            form.locator('[name=confirmation]').fill('Browser-replacement-password-2026')
            form.get_by_role('button', name='Change password', exact=True).click()
            expect(a.locator('#login-form')).to_be_visible()
            with b.expect_response(lambda response: response.url.endswith('/clubs')) as revoked:
                b.locator('#refresh-button').click()
            assert revoked.value.status == 401
            expect(b.locator('#login-form')).to_be_visible()
            login_ui(b, '#login-form', email, 'Browser-replacement-password-2026')
            expect(b.locator('#refresh-button')).to_be_visible()
        finally:
            browser.close()


SHORT_LIFETIME_SECONDS = 31  # Renewal fires at max(30, lifetime - 300) = 30 s.


def _sign_in_with_short_token(server, page, email, password):
    """Real login, but report a 31-second lifetime so renewal timing is testable."""
    def shorten(route):
        response = route.fetch()
        body = response.json()
        body['expires_in'] = SHORT_LIFETIME_SECONDS
        route.fulfill(response=response, json=body)
    page.route('**/auth/login', shorten)
    page.goto(server['origin'] + '/dashboard/')
    login_ui(page, '#login-form', email, password)
    expect(page.locator('#refresh-button')).to_be_visible()


def _chairman_with_club(server, name):
    email, password = 'chairman@qr-audit.example.test', 'Audit-chairman-password-2026'
    access = ok(server['api'].post('/auth/login', json={
        'email': email, 'password': password}))['access_token']
    ok(server['api'].post('/clubs', headers={'Authorization': 'Bearer ' + access},
                         json={'name': name}), 201)
    return email, password


def _browser(tool):
    options = {'headless': True}
    if os.getenv('BROWSER_EXECUTABLE'):
        options['executable_path'] = os.environ['BROWSER_EXECUTABLE']
    return tool.chromium.launch(**options)


def test_dashboard_renews_token_and_stays_signed_in(live_server):
    server = live_server
    email, password = _chairman_with_club(server, 'Session Renewal Test Club')
    with sync_playwright() as tool:
        browser = _browser(tool)
        try:
            page = browser.new_page()
            _sign_in_with_short_token(server, page, email, password)
            with page.expect_response(lambda r: r.url.endswith('/auth/refresh'),
                                      timeout=45000) as renewal:
                pass
            assert renewal.value.status == 200
            # Past the original 31-second expiry: still signed in, API calls succeed.
            page.wait_for_timeout(5000)
            expect(page.locator('#login-form')).to_be_hidden()
            with page.expect_response(lambda r: r.url.endswith('/clubs')) as clubs:
                page.locator('#refresh-button').click()
            assert clubs.value.status == 200
        finally:
            browser.close()


def test_dashboard_signs_out_at_expiry_when_renewal_fails(live_server):
    server = live_server
    email, password = _chairman_with_club(server, 'Session Renewal Failure Club')
    with sync_playwright() as tool:
        browser = _browser(tool)
        try:
            page = browser.new_page()
            page.route('**/auth/refresh', lambda route: route.fulfill(status=503, json={'detail': 'down'}))
            _sign_in_with_short_token(server, page, email, password)
            expect(page.locator('#login-form')).to_be_visible(timeout=45000)
            expect(page.locator('#login-error')).to_contain_text('session has expired')
        finally:
            browser.close()
