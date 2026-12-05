"""Responsive workspace interactions against a loopback-only synthetic fixture.

Run: python -m pytest browser_tests/workspace_browser.py -q
Set BROWSER_EXECUTABLE to the installed Microsoft Edge executable.
"""
from http.server import ThreadingHTTPServer
from threading import Thread

import re
import pytest
from playwright.sync_api import expect
from qr_browser import page, ASSETS
from workspace_preview import PreviewHandler, RACE, RACES


@pytest.fixture
def preview():
    server = ThreadingHTTPServer(('127.0.0.1', 0), PreviewHandler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f'http://127.0.0.1:{server.server_port}/dashboard/'
    server.shutdown()
    server.server_close()
    thread.join(timeout=3)


@pytest.mark.parametrize('width,height', [(1440, 1024), (1024, 768), (390, 844), (320, 740)])
def test_admin_layout_navigation_and_evidence(page, preview, width, height):
    page.set_viewport_size({'width': width, 'height': height})
    # The active race is deliberately not first: review must preserve selection.
    page.route('**/races', lambda route: route.fulfill(json=[
        {'id': 'other-race', 'name': 'Other draft race', 'status': 'draft',
         'minimum_speed_mpm': 500, 'maximum_speed_mpm': 3000}, *RACES]))
    page.goto(preview)
    expect(page.locator('#live-rows tr')).to_have_count(7)
    expect(page.locator('.simulated-row')).to_contain_text('Test #6')
    expect(page.locator('.simulated-row')).to_contain_text('Simulated')
    expect(page.locator('.simulated-row')).to_contain_text('Needs review')
    expect(page.locator('#live-rows')).to_contain_text('Too slow to rank')
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), 'Page overflows viewport'
    # A race released days ago shows days and hours, not a 300-hour clock.
    expect(page.locator('#race-elapsed')).to_have_text(re.compile(r'^\d+ d \d+ h$'))
    # While the race runs the podium already shows first place; the banner is only for the winner.
    expect(page.locator('#race-map .race-winner')).to_be_hidden()
    if width <= 390:
        speed_cell = page.locator('#live-rows tr').first.locator('[data-label="Speed"]')
        evidence_cell = page.locator('#live-rows tr').first.locator('[data-label="Evidence"]')
        for cell in (speed_cell, evidence_cell):
            box = cell.bounding_box()
            assert box and box['x'] >= 0 and box['x'] + box['width'] <= width
        expect(page.get_by_role('cell').filter(has_text='Auto reader').first).to_be_visible()
    page.evaluate("renderLive({...insightSnapshot, race_name: 'LongRaceName'.repeat(30)})")
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    page.evaluate('window.scrollTo(0, document.body.scrollHeight)')
    page.get_by_role('button', name='Members', exact=True).click()
    expect(page.get_by_role('heading', name='Club members')).to_be_visible()
    assert page.evaluate('scrollY') == 0
    page.get_by_role('button', name='Live race', exact=True).click()
    expect(page.locator('#live-rows tr')).to_have_count(7)
    page.locator('summary').filter(has_text='Race details and top competitors').click()
    page.locator('#insight-leader-mode').select_option('pigeon')
    expect(page.locator('#insight-leaders')).to_contain_text('PH-26-135701')
    page.locator('summary').filter(has_text='Arrival validation').click()
    expect(page.locator('#validation-rows')).to_contain_text('exceeds maximum speed')
    page.get_by_role('button', name='Review arrival evidence', exact=True).click()
    expect(page.locator('#ops-race')).to_have_value(RACE)
    expect(page.locator('#ops-evidence')).to_be_focused()


@pytest.mark.parametrize('width,height', [(1440, 1024), (390, 844), (320, 740)])
def test_member_details_and_signout(page, preview, width, height):
    page.set_viewport_size({'width': width, 'height': height})
    page.goto(preview + 'member.html')
    expect(page.locator('#race-feed .feed-post')).to_have_count(1)
    page.get_by_role('tab', name='Rankings', exact=True).click()
    expect(page.locator('#member-podium .podium-card')).not_to_have_count(0)
    expect(page.locator('#speed-ranking .leader-main')).to_have_count(6)
    expect(page.locator('#speed-ranking')).to_contain_text('Simulated')
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    first = page.locator('#speed-ranking .leader-main').first
    first.click()
    expect(first).to_have_attribute('aria-expanded', 'true')
    expect(page.locator('#speed-ranking .leader-details').first).to_contain_text('Distance')
    page.get_by_text('Arrival order and below-minimum arrivals', exact=True).click()
    expect(page.locator('#arrival-order .leader-main')).to_have_count(7)
    page.locator('#signout').click()
    expect(page.locator('#workspace')).to_be_hidden()
    expect(page.locator('#speed-ranking')).to_have_text('')


def test_live_error_recovery_and_empty_state(page, preview):
    page.goto(preview)
    expect(page.locator('#live-rows tr')).to_have_count(7)
    page.route('**/races/*/live', lambda route: route.fulfill(status=503, json={'detail': 'Synthetic outage'}))
    expect(page.locator('#live-feed-state')).to_contain_text('Not synchronized', timeout=7000)
    expect(page.locator('#live-rows tr')).to_have_count(7)
    page.unroute('**/races/*/live')
    expect(page.locator('#live-feed-state')).to_contain_text('Connected', timeout=7000)
    page.route('**/races', lambda route: route.fulfill(json=[]))
    page.get_by_role('button', name='Reload races', exact=True).click()
    expect(page.locator('#live-rows tr')).to_have_count(0)
    expect(page.locator('#live-state')).to_contain_text('No races yet')


def test_untrusted_evidence_is_text_and_writes_are_disabled(page, preview):
    page.goto(preview)
    expect(page.locator('#live-rows tr')).to_have_count(7)
    page.evaluate("""() => {
      const sample = {...insightSnapshot, entries: [{...insightSnapshot.entries[0],
        official_ring_number: '<img src=x onerror=alert(1)>', owner_name: '<script>bad()</script>'}]};
      renderLive(sample);
    }""")
    expect(page.locator('#live-rows img, #live-rows script')).to_have_count(0)
    expect(page.locator('#live-rows')).to_contain_text('<img src=x onerror=alert(1)>')
    response = page.request.post(preview.replace('/dashboard/', '/races'), data={})
    assert response.status == 405


def test_command_center_summary_stable_rows_and_stale_state(page, preview):
    page.goto(preview)
    expect(page.locator('#live-rows tr')).to_have_count(7)
    expect(page.locator('#command-pending')).to_have_text('3')
    expect(page.locator('#race-top-speed')).to_have_text('1,284.50')
    expect(page.locator('#command-activity-list li')).to_have_count(3)
    assert page.locator('#live-total').count() == 1
    assert page.locator('.command-kpis article').count() == 5
    page.evaluate("""() => {
        window.originalRaceRow=document.querySelector('#live-rows tr');
        renderLive({...insightSnapshot, pending_reviews:0, pending_flagged_reviews:0, oldest_pending_at:null});
    }""")
    assert page.evaluate("window.originalRaceRow === document.querySelector('#live-rows tr')")
    expect(page.locator('#command-review-age')).to_contain_text('Review queue clear')
    page.evaluate('CommandCenter.connection(false)')
    expect(page.locator('#live-updated')).to_contain_text('Updates delayed')
    page.evaluate('CommandCenter.reset()')
    expect(page.locator('#command-activity-list li')).to_have_count(0)
    expect(page.locator('#command-pending')).to_have_text('—')


def test_new_rows_have_one_time_highlight_and_no_simulator_medal(page, preview):
    page.goto(preview)
    expect(page.locator('#live-rows tr')).to_have_count(7)
    expect(page.locator('#live-rows .recent-arrival')).to_have_count(0)
    page.evaluate("""() => {
        const row={...insightSnapshot.entries[0], entry_id:'new-arrival', rank:1};
        renderLive({...insightSnapshot, entries:[...insightSnapshot.entries,row]});
    }""")
    expect(page.locator('#live-rows .recent-arrival')).to_have_count(1)
    page.evaluate('renderLive(insightSnapshot)')
    expect(page.locator('#live-rows .recent-arrival')).to_have_count(1)
    expect(page.locator('.simulated-row')).not_to_have_class(re.compile('podium-'))


def test_activity_values_are_text_and_unknown_totals_are_not_zero(page, preview):
    page.goto(preview)
    expect(page.locator('#live-rows tr')).to_have_count(7)
    page.evaluate("""() => renderLive({...insightSnapshot, pending_reviews:undefined,
      arrival_rate_per_minute:null, recent_activity:[{activity_id:'unsafe',kind:'review',decision:'approve',
      occurred_at:'2026-11-17T00:00:00Z',reviewer:'<img src=x onerror=alert(1)>',official_ring_number:'<script>bad()</script>'}]})""")
    expect(page.locator('#command-pending')).to_have_text('—')
    expect(page.locator('#command-rate')).to_contain_text('unavailable')
    expect(page.locator('#command-activity-list img, #command-activity-list script')).to_have_count(0)
    expect(page.locator('#command-activity-list')).to_contain_text('<script>bad()</script>')


def test_map_pin_tooltip_shows_loft_names_as_text(page, preview):
    # Loft names are typed by people registering themselves; the tooltip must not render them as HTML.
    from workspace_preview import map_data
    data = map_data()
    for loft in data['lofts']:
        loft['loft_name'] = '<img src=x class=injected><b>Bold loft</b>'
    page.route(f'**/races/{RACE}/map', lambda route: route.fulfill(json=data))
    page.goto(preview)
    expect(page.locator('#live-rows tr')).to_have_count(7)
    pin = page.locator('#race-map .loft-pin').first
    expect(pin).to_be_visible()
    pin.hover()
    tooltip = page.locator('.leaflet-tooltip')
    expect(tooltip).to_be_visible()
    expect(tooltip).to_contain_text('<img src=x class=injected><b>Bold loft</b>')
    expect(page.locator('.leaflet-tooltip img, .leaflet-tooltip b, img.injected')).to_have_count(0)


def test_member_scans_an_arrival_without_signing_in_again(page, preview):
    calls = []
    entry, claim = '11111111-2222-4333-8444-555555555555', '99999999-2222-4333-8444-555555555555'

    def claims(route):
        calls.append((route.request.method, route.request.url.split('/clocking/qr/claims')[1], route.request.post_data_json))
        if route.request.url.endswith('/pending'):
            route.fulfill(json=[])
        elif route.request.url.endswith('/confirm'):
            route.fulfill(json={'claim_id': claim, 'status': 'confirmed', 'event_id': claim})
        else:
            route.fulfill(status=202, json={'claim_id': claim, 'entry_id': entry, 'status': 'pending',
                                            'received_at': '2026-11-17T00:30:05+00:00', 'confirm_by': '2026-11-17T00:40:05+00:00',
                                            'server_time': '2026-11-17T00:30:05+00:00', 'event_id': None, 'official_result_created': False})
    page.route('**/clocking/qr/claims**', claims)
    page.goto(preview + 'member.html')
    # Tabs are the first thing on the signed-in page; scanning is one round camera button.
    assert page.evaluate("document.querySelector('#workspace').firstElementChild.classList.contains('member-tabs')")
    expect(page.locator('#quick-scan')).to_be_hidden()
    page.get_by_role('button', name='Scan arrival', exact=True).click()
    expect(page.get_by_role('dialog', name='Scan an arrival')).to_be_visible()
    page.get_by_text('Use a USB scanner or paste the code', exact=True).click()
    box = page.get_by_label('Clocking QR text')
    box.fill('not a code')
    box.press('Enter')
    expect(page.locator('.quick-scan-status')).to_contain_text('Scan the full QR code')
    box.fill('{"version":1,"entry_id":"%s","token":"%s"}' % (entry, 'a' * 40))
    box.press('Enter')
    expect(page.locator('.quick-scan-status')).to_contain_text('Arrival recorded and confirmed at 08:30:05')
    posts = [c for c in calls if c[0] == 'POST']
    assert posts[0][1] == '' and posts[0][2]['entry_id'] == entry and posts[0][2]['capture_source'] == 'usb_qr'
    assert posts[1][1] == f'/{claim}/confirm'
    assert page.evaluate('localStorage.length + sessionStorage.length') == 0
    page.get_by_role('button', name='Close', exact=True).click()
    expect(page.locator('#quick-scan')).to_be_hidden()
    expect(page.get_by_role('button', name='Scan arrival', exact=True)).to_be_focused()


@pytest.mark.parametrize('width', [320, 390, 1366])
def test_sign_up_sends_a_join_request(page, preview, width):
    page.set_viewport_size({'width': width, 'height': 900})
    sent = []
    page.route('**/auth/register/clubs', lambda r: r.fulfill(json=[{'id': 'club-demo', 'name': 'Demo racing club'}]))
    def register(route):
        sent.append(route.request.post_data_json)
        route.fulfill(status=202, json={'status': 'pending', 'message': 'Request sent. You can sign in once your club approves it.'})
    page.route('**/auth/register', register)
    page.goto(preview + 'register.html')
    expect(page.locator('#register-club')).to_have_value('club-demo')  # the only club is preselected
    page.get_by_label('Full name').fill('New Flyer')
    page.get_by_label('Email address').fill('new@example.test')
    page.get_by_label('Password', exact=True).fill('short')
    page.get_by_label('Loft name').fill('Hilltop Loft')
    page.get_by_role('button', name='Send request').click()
    expect(page.locator('#register-error')).to_have_text('Use a password of at least 12 characters.')
    assert sent == []
    page.get_by_label('Password', exact=True).fill('A-long-enough-password')
    page.get_by_label('Message to the chairman (optional)').fill('I race from Placer')
    page.get_by_role('button', name='Send request').click()
    expect(page.get_by_role('heading', name='Request sent')).to_be_visible()
    expect(page.locator('#register-done-text')).to_contain_text('Demo racing club')
    assert sent[0]['club_id'] == 'club-demo' and sent[0]['loft_name'] == 'Hilltop Loft' and sent[0]['latitude'] is None
    assert sent[0]['message'] == 'I race from Placer'
    assert page.evaluate('localStorage.length + sessionStorage.length') == 0
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')


def test_chairman_approves_a_join_request_from_the_members_page(page, preview):
    rows = [{'id': 'jr-1', 'full_name': 'New Flyer', 'email': 'new@example.test', 'phone': None, 'loft_name': 'Hilltop Loft',
             'loft_address': None, 'latitude': 9.79, 'longitude': 125.49, 'message': 'I race from Placer',
             'created_at': '2026-12-02T01:00:00+00:00'}]
    decided = []
    page.route('**/clubs/club-demo/join-requests', lambda r: r.fulfill(json=rows))
    def approve(route):
        decided.append((route.request.url.rsplit('/', 1)[-1], route.request.post_data_json))
        rows.clear()
        route.fulfill(json={'id': 'jr-1', 'status': 'approved', 'role': 'guest', 'user_id': 'u', 'loft_id': 'l'})
    page.route('**/clubs/club-demo/join-requests/jr-1/approve', approve)
    page.goto(preview)
    page.get_by_role('button', name='Members', exact=True).click()
    panel = page.locator('#join-requests')
    expect(panel).to_be_visible()
    expect(panel).to_contain_text('New Flyer')
    expect(panel).to_contain_text('I race from Placer')
    expect(panel.locator('#join-requests-heading .count')).to_have_text('1')
    panel.get_by_label('Approve New Flyer as').select_option('guest')
    panel.get_by_role('button', name='Approve', exact=True).click()
    expect(panel).to_be_hidden()
    assert decided == [('approve', {'role': 'guest'})]
    expect(page.locator('#notice')).to_contain_text('New Flyer approved as guest')


@pytest.mark.parametrize('width', [320, 390, 1366])
def test_admin_live_header_leads_with_time_remaining(page, preview, width):
    page.set_viewport_size({'width': width, 'height': 900})
    page.goto(preview)
    expect(page.locator('#live-rows tr')).to_have_count(7)
    clock = page.locator('.race-clock')
    expect(clock.locator('#race-countdown')).to_contain_text('Clocking closes in')
    expect(clock.locator('#race-elapsed')).to_have_text(re.compile(r'^\d+ d \d+ h$'))
    countdown = clock.locator('#race-countdown').bounding_box()
    elapsed = clock.locator('#race-elapsed').bounding_box()
    assert countdown['y'] < elapsed['y'], 'Time remaining comes before elapsed time'
    # Navigation keeps its full accessible names but never wraps.
    for name in ('Members', 'Race operations', 'Live race'):
        assert page.get_by_role('button', name=name, exact=True).bounding_box()['height'] <= 60
    if width < 760:
        notice = page.locator('#race-schedule-notice').bounding_box()
        assert countdown['y'] < notice['y'], 'On phones, time remaining comes before the schedule change'
        select = page.locator('#live-race').bounding_box()
        card = page.locator('.command-hero').bounding_box()
        assert select['width'] >= card['width'] - 80, 'Race selector gets its own full-width line'
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')


@pytest.mark.parametrize('width', [390, 1366])
def test_member_page_has_one_race_card_and_a_clear_reading_column(page, preview, width):
    page.set_viewport_size({'width': width, 'height': 844})
    page.route('**/clocking/qr/claims/pending', lambda r: r.fulfill(json=[]))
    page.goto(preview + 'member.html')
    hero = page.locator('#workspace > .member-race-hero')
    # The race switcher, refresh and the welcome/updated line all live in the race card.
    for selector in ('#standings-race', '#refresh', '#welcome', '#sync-status'):
        expect(hero.locator(selector)).to_have_count(1)
    expect(page.locator('#workspace .toolbar')).to_have_count(0)
    expect(hero).to_contain_text('Welcome, Demo member')
    assert page.locator('#workspace').bounding_box()['width'] <= 722, 'Content stays in a reading column on desktop'
    # At the end of the page, the floating camera button never covers the last post.
    page.evaluate('window.scrollTo(0, document.body.scrollHeight)')
    fab = page.locator('.scan-fab').bounding_box()
    last = page.locator('#race-feed .feed-card').last.bounding_box()
    assert last['y'] + last['height'] <= fab['y'] or last['x'] + last['width'] <= fab['x']
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')


TYPE_SCALE = {12, 13, 14, 16, 20, 28, 40}


@pytest.mark.parametrize('width', [390, 1366])
@pytest.mark.parametrize('target', ['', 'member.html', 'help.html', 'register.html',
                                    'raw:index.html', 'raw:member.html', 'raw:scan.html'])
def test_text_stays_on_the_type_scale(page, preview, target, width):
    """Step 4: every visible text uses the scale (12/13/14/16/20/28/40 px), nothing smaller than 12 px."""
    page.set_viewport_size({'width': width, 'height': 900})
    page.route('**/clocking/qr/claims/pending', lambda r: r.fulfill(json=[]))
    page.route('**/auth/register/clubs', lambda r: r.fulfill(json=[{'id': 'club-demo', 'name': 'Demo racing club'}]))
    name = target.removeprefix('raw:')
    if target.startswith('raw:'):  # the signed-out screen, without the preview's sign-in shortcut
        page.route('**/dashboard/' + name, lambda r: r.fulfill(path=str(ASSETS / name)))
    page.goto(preview + name)
    page.wait_for_timeout(1200)
    sizes = page.evaluate("""() => { const out = {}; for (const e of document.querySelectorAll('body *')) {
        const r = e.getBoundingClientRect(), s = getComputedStyle(e);
        if (!r.width || !r.height || s.display === 'none' || s.visibility === 'hidden') continue;
        if (e.closest('.leaflet-control-attribution')) continue;
        if (![...e.childNodes].some(n => n.nodeType === 3 && n.textContent.trim())) continue;
        const size = Math.round(parseFloat(s.fontSize) * 100) / 100;
        (out[size] = out[size] || []).push(e.tagName.toLowerCase() + '.' + String(e.className).trim().split(/\\s+/)[0]); }
      return out; }""")
    off_scale = {size: names[:3] for size, names in sizes.items() if float(size) not in TYPE_SCALE}
    assert not off_scale, f'Text off the type scale: {off_scale}'
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')


def test_empty_states_explain_what_to_do(page, preview):
    # Club with no races yet: officials are told where to create one, with no broken clock.
    page.route('**/races', lambda route: route.fulfill(json=[]))
    page.goto(preview)
    expect(page.locator('#live-state')).to_contain_text('Create one in Race operations')
    expect(page.locator('#live-state')).not_to_contain_text('API')
    expect(page.locator('#race-elapsed')).to_have_text('—')
    expect(page.locator('#live-updated')).to_have_text('Waiting for a race')
    expect(page.locator('#live-updated')).to_have_class(re.compile(r'\bis-idle\b'))
    expect(page.locator('.sidebar-bottom')).not_to_contain_text('API documentation')


def test_member_without_races_sees_a_clear_empty_race_list(page, preview):
    page.route('**/member/overview', lambda route: route.fulfill(json={'full_name': 'New member', 'pigeons': [], 'race_entries': [], 'races': []}))
    page.route('**/clocking/qr/claims/pending', lambda route: route.fulfill(json=[]))
    page.goto(preview + 'member.html')
    select = page.locator('#standings-race')
    expect(select).to_be_disabled()
    expect(select.locator('option')).to_have_text(['No races yet'])
    assert page.evaluate("document.querySelector('#standings-race').selectedIndex") == 0, 'The empty-list message is the visible choice'
    expect(page).to_have_title('Race day · Pigeon Racing')


def test_reader_monitor_shows_labelled_values_in_philippine_time(page, preview):
    page.route(re.compile(r'.*/devices$'), lambda route: route.fulfill(json=[{
        'id': 'd1', 'device_identifier': 'Amihan Loft reader', 'reader_adapter': 'serial', 'reader_protocol': 'rdm582-em4100',
        'gateway_status': 'recent', 'credential_status': 'provisioned', 'enrollment_status': 'redeemed',
        'heartbeat_at': '2026-12-03T03:59:30Z', 'reported_reader_state': 'waiting', 'reported_pending_count': 0,
        'reported_rejected_count': 0, 'last_seen_at': '2026-11-17T00:27:10Z'}]))
    page.goto(preview)
    page.get_by_role('button', name='Race operations', exact=True).click()
    card = page.locator('#reader-list .verification-box').first
    expect(card.locator('.reader-state')).to_have_text('Gateway: recent')
    expect(card.locator('.reader-facts')).to_contain_text('Last arrival')
    expect(card.locator('.reader-facts')).to_contain_text('Nov 17, 08:27:10 PHT')
    expect(card).not_to_contain_text('|')


def test_rejecting_a_registration_asks_for_a_reason_in_page(page, preview):
    page.route('**/registration-requests', lambda r: r.fulfill(json={'pigeon_registrations': [
        {'id': 'pr1', 'ring_number': 'PH-26-0004', 'pigeon_name': 'Habagat', 'owner_name': 'Maria Santos', 'loft_name': 'Northern Loft',
         'loft_verified': True, 'rfid_uid': None, 'requested_at': '2026-12-03T01:10:00Z'}], 'entry_requests': []}))
    page.route(re.compile(r'.*/rings$'), lambda r: r.fulfill(json=[]))
    rejected = []
    page.route('**/registration-requests/pigeons/pr1/reject', lambda r: (rejected.append(r.request.post_data_json), r.fulfill(json={'status': 'rejected'})))
    browser_dialogs = []
    page.on('dialog', lambda d: (browser_dialogs.append(d.message), d.dismiss()))
    page.goto(preview)
    page.get_by_role('button', name='Race operations', exact=True).click()
    page.evaluate('window.RingsAdmin.load()')
    page.locator('#reg-queue').get_by_role('button', name='Reject', exact=True).click()
    dialog = page.get_by_role('dialog', name='Reject this request?')
    expect(dialog).to_be_visible()
    dialog.get_by_role('button', name='Reject', exact=True).click()
    expect(dialog.get_by_role('alert')).to_have_text('Please enter a reason.')
    dialog.get_by_label('Reason (shown to the owner)').fill('Ring belongs to another loft')
    dialog.get_by_role('button', name='Reject', exact=True).click()
    expect(dialog).to_be_hidden()
    expect(page.locator('#notice')).to_contain_text('Request rejected.')
    expect(page.locator('#notice')).to_have_class(re.compile(r'\bsuccess\b'))
    assert rejected == [{'reason': 'Ring belongs to another loft'}]
    assert browser_dialogs == [], 'No browser pop-ups'
    # Cancel leaves everything as it was.
    page.locator('#reg-queue').get_by_role('button', name='Reject', exact=True).click()
    page.get_by_role('dialog').get_by_role('button', name='Cancel', exact=True).click()
    assert len(rejected) == 1


def test_race_operations_groups_race_day_first_with_a_pinned_section_bar(page, preview):
    page.goto(preview)
    page.get_by_role('button', name='Race operations', exact=True).click()
    groups = page.locator('#operations-view .ops-group')
    expect(groups).to_have_count(2)
    expect(groups.nth(0)).to_have_attribute('aria-label', 'Race day')
    for card_id in ('ops-registration', 'ops-evidence', 'ops-qr-panel'):
        expect(groups.nth(0).locator('#' + card_id)).to_have_count(1)
    for card_id in ('rings-panel', 'ops-pigeon-panel', 'ops-race-panel', 'reader-setup', 'ops-simulator-panel'):
        expect(groups.nth(1).locator('#' + card_id)).to_have_count(1)
    nav = page.locator('.ops-sections-nav')
    expect(nav.locator('a')).to_have_count(8)
    page.evaluate("window.scrollTo(0, document.querySelector('#reader-setup').getBoundingClientRect().top + scrollY - 60)")
    page.wait_for_timeout(400)
    assert nav.bounding_box()['y'] <= 1, 'Section bar stays pinned at the top'
    expect(nav.locator('a[aria-current]')).to_have_text('Readers')
    page.evaluate("window.scrollTo(0, document.querySelector('#rings-panel').getBoundingClientRect().top + scrollY - 60)")
    expect(nav.locator('a[aria-current]')).to_have_text('Rings & registrations')
