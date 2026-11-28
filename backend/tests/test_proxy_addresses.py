"""Rate-limit client addresses behind trusted proxies: forged entries must never count."""
import os
import random
from uuid import uuid4

import pytest
from fastapi import HTTPException
from starlette.requests import Request

from app.rate_limits import client_address


def make_request(peer='10.0.0.9', forwarded=()):
    headers = [(b'x-forwarded-for', value.encode()) for value in forwarded]
    return Request({'type': 'http', 'method': 'POST', 'path': '/auth/login',
                    'headers': headers, 'client': (peer, 443)})


def test_default_ignores_forwarded_header(monkeypatch):
    monkeypatch.delenv('TRUSTED_PROXY_HOPS', raising=False)
    assert client_address(make_request(forwarded=['198.51.100.7'])) == '10.0.0.9'


def test_one_hop_uses_rightmost_entry_not_client_supplied_ones(monkeypatch):
    monkeypatch.setenv('TRUSTED_PROXY_HOPS', '1')
    # The client forged two entries; the proxy appended the real address last.
    request = make_request(forwarded=['1.1.1.1, 2.2.2.2, 203.0.113.50'])
    assert client_address(request) == '203.0.113.50'


def test_two_hops_and_multiple_headers(monkeypatch):
    monkeypatch.setenv('TRUSTED_PROXY_HOPS', '2')
    request = make_request(forwarded=['6.6.6.6, 203.0.113.50', '192.0.2.10'])
    assert client_address(request) == '203.0.113.50'


@pytest.mark.parametrize('forwarded', [[], [''], ['not-an-ip'], [' , ']])
def test_missing_or_invalid_chain_falls_back_to_peer(monkeypatch, forwarded):
    monkeypatch.setenv('TRUSTED_PROXY_HOPS', '1')
    assert client_address(make_request(forwarded=forwarded)) == '10.0.0.9'


def test_chain_shorter_than_configured_hops_falls_back_to_peer(monkeypatch):
    monkeypatch.setenv('TRUSTED_PROXY_HOPS', '2')
    assert client_address(make_request(forwarded=['203.0.113.50'])) == '10.0.0.9'


def test_ipv6_is_normalized(monkeypatch):
    monkeypatch.setenv('TRUSTED_PROXY_HOPS', '1')
    request = make_request(forwarded=['2001:DB8:0:0::1'])
    assert client_address(request) == '2001:db8::1'


@pytest.mark.parametrize('value', ['-1', '6', 'one', '1.5'])
def test_invalid_configuration_fails_closed(monkeypatch, value):
    monkeypatch.setenv('TRUSTED_PROXY_HOPS', value)
    with pytest.raises(HTTPException) as error:
        client_address(make_request())
    assert error.value.status_code == 503


@pytest.mark.skipif(not os.getenv('TEST_DATABASE_URL'), reason='Disposable PostgreSQL required')
def test_forged_entries_cannot_escape_login_ip_budget(monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import app
    monkeypatch.setenv('TRUSTED_PROXY_HOPS', '1')
    monkeypatch.setenv('LOGIN_IP_LIMIT', '2')
    client = TestClient(app)
    # Unique per run so earlier runs within the same minute cannot share the bucket.
    real = f'203.0.113.{random.randint(1, 254)}'
    other = f'198.51.100.{random.randint(1, 254)}'

    def attempt(forwarded):
        return client.post('/auth/login', headers={'X-Forwarded-For': forwarded},
                           json={'email': f'{uuid4()}@example.test', 'password': 'wrong-password'})

    # Budgets are per database-clock minute; never let the attempts straddle a boundary.
    import time
    from sqlalchemy import text
    from app.database import get_engine
    with get_engine().connect() as connection:
        second = float(connection.execute(text('SELECT extract(second FROM clock_timestamp())')).scalar_one())
    if second >= 50:
        time.sleep(61 - second)

    statuses = [attempt(f'9.9.9.{n}, {real}').status_code for n in range(3)]
    assert statuses == [401, 401, 429]
    assert attempt(f'9.9.9.9, {other}').status_code == 401  # A different visitor has its own budget.
