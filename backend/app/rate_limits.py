"""Shared PostgreSQL fixed-minute budgets. Raw IPs/emails are never stored."""
import hashlib
import hmac
import ipaddress
import os

from fastapi import Depends, HTTPException, Request
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from .database import get_engine
from .auth import require_bearer, signing_key


def identity_digest(identity):
    return hmac.new(signing_key().encode('utf-8'), str(identity).encode('utf-8'), hashlib.sha256).hexdigest()


def consume(scope, identity, default):
    try:
        limit = int(os.getenv(scope.upper() + '_LIMIT', str(default)))
        if not 1 <= limit <= 100000:
            raise ValueError()
    except ValueError as exc:
        raise HTTPException(503, 'Invalid rate-limit configuration') from exc
    identity_hash = identity_digest(identity)
    try:
        with get_engine().begin() as connection:
            second = int(connection.execute(text('SELECT extract(epoch FROM clock_timestamp())')).scalar_one())
            bucket = second // 60
            count = connection.execute(text('''INSERT INTO request_rate_buckets(scope,identity_hash,bucket,attempts)
                VALUES (:scope,:identity,:bucket,1) ON CONFLICT(scope,identity_hash,bucket)
                DO UPDATE SET attempts=request_rate_buckets.attempts+1 RETURNING attempts'''),
                {'scope':scope,'identity':identity_hash,'bucket':bucket}).scalar_one()
            connection.execute(text('DELETE FROM request_rate_buckets WHERE bucket<:old'), {'old':bucket-2})
    except SQLAlchemyError as exc:
        raise HTTPException(503, 'Request protection temporarily unavailable') from exc
    if count > limit:
        raise HTTPException(429, 'Too many requests. Retry with the same submission ID.',
                            headers={'Retry-After': str(60-second % 60)})


MAX_TRUSTED_PROXY_HOPS = 5


def trusted_proxy_hops() -> int:
    """Number of reverse proxies in front of the API that append to X-Forwarded-For.

    0 (default) ignores the header entirely. Set it to the exact number of proxies
    you control: a value that is too high lets clients choose their own address.
    """
    try:
        hops = int(os.getenv('TRUSTED_PROXY_HOPS', '0'))
        if not 0 <= hops <= MAX_TRUSTED_PROXY_HOPS:
            raise ValueError()
    except ValueError as exc:
        raise HTTPException(503, 'Invalid proxy configuration') from exc
    return hops


def client_address(request: Request) -> str:
    """The address rate limits key on.

    Each trusted proxy appends the address it received the request from, so the
    entry `hops` places from the right was written by our outermost proxy. Entries
    to its left are client-supplied and can be forged; they are never used.
    """
    peer = request.client.host if request.client else 'unknown'
    hops = trusted_proxy_hops()
    if hops == 0:
        return peer
    # Several X-Forwarded-For headers are equivalent to one comma-joined header.
    chain = [entry.strip() for header in request.headers.getlist('x-forwarded-for')
             for entry in header.split(',') if entry.strip()]
    if len(chain) < hops:
        return peer  # Request did not pass through every expected proxy.
    candidate = chain[-hops]
    try:
        return str(ipaddress.ip_address(candidate))
    except ValueError:
        return peer


def login_ip(request: Request):
    consume('login_ip', client_address(request), 120)


def scan_ip(request: Request, credentials=Depends(require_bearer)):
    consume('qr_scan_ip', client_address(request), 600)


def device_ip(request: Request):
    consume('device_scan_ip', client_address(request), 1200)
