import asyncio
import base64
import hmac
import logging
from os import environ
from time import monotonic, time
from typing import TYPE_CHECKING, Any

from httpx import Auth, Request, Response

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator

_DEFAULT_TOKEN_URL = 'https://identity.cloudferro.com/auth/realms/Creodias-new/protocol/openid-connect/token'
_EXPIRY_MARGIN = 30  # seconds before expiry when a token is treated as stale


class ODataAuth(Auth):
    """Bearer auth with a cached Keycloak token: refresh grant while possible, else password grant."""

    def __init__(
        self,
        *,
        token_url: str,
        client_id: str,
        username: str,
        password: str,
        totp_secret: str | None = None,
    ) -> None:
        self._token_url = token_url
        self._client_id = client_id
        self._username = username
        self._password = password
        self._totp_secret = totp_secret
        self._lock = asyncio.Lock()
        self._access_token: str | None = None
        self._access_expires = 0.0
        self._refresh_token: str | None = None
        self._refresh_expires = 0.0

    async def async_auth_flow(
        self, request: Request
    ) -> AsyncGenerator[Request, Response]:
        rejected: str | None = None
        for _ in range(2):
            async with self._lock:
                if self._access_token in (None, rejected) or (
                    monotonic() >= self._access_expires
                ):
                    use_refresh = monotonic() < self._refresh_expires
                    response = yield self._token_request(refresh=use_refresh)
                    if use_refresh and response.is_error:
                        logging.info(
                            'OData token refresh failed (%d), logging in again',
                            response.status_code,
                        )
                        response = yield self._token_request(refresh=False)
                    response.raise_for_status()
                    # overriding async_auth_flow skips httpx's requires_response_body read
                    await response.aread()
                    self._store(response.json())
                token = self._access_token

            request.headers['Authorization'] = f'Bearer {token}'
            response = yield request
            if response.status_code != 401:
                return
            # a token revoked server-side: get a new one and retry once
            rejected = token

    def _token_request(self, *, refresh: bool) -> Request:
        grant = (
            {'grant_type': 'refresh_token', 'refresh_token': self._refresh_token}
            if refresh
            else {
                'grant_type': 'password',
                'username': self._username,
                'password': self._password,
            }
        )
        if not refresh and self._totp_secret:
            grant['totp'] = totp(self._totp_secret)
        return Request(
            'POST', self._token_url, data={'client_id': self._client_id, **grant}
        )

    def _store(self, data: dict[str, Any]) -> None:
        now = monotonic()
        self._access_token = data['access_token']
        self._access_expires = now + data['expires_in'] - _EXPIRY_MARGIN
        self._refresh_token = data.get('refresh_token')
        self._refresh_expires = (
            now + data.get('refresh_expires_in', 0) - _EXPIRY_MARGIN
            if self._refresh_token
            else 0.0
        )
        logging.debug('Acquired OData access token')


def totp(secret: str, now: float | None = None) -> str:
    """RFC 6238 code (SHA-1, 30 s, 6 digits) for a base32 secret, as authenticator apps use."""
    secret = secret.replace(' ', '').upper()
    key = base64.b32decode(secret + '=' * (-len(secret) % 8))
    counter = int(time() if now is None else now) // 30
    digest = hmac.digest(key, counter.to_bytes(8), 'sha1')
    offset = digest[-1] & 0x0F
    code = int.from_bytes(digest[offset : offset + 4]) & 0x7FFFFFFF
    return f'{code % 1_000_000:06d}'


def odata_auth_from_env() -> ODataAuth | None:
    """ODataAuth from ODATA_* env vars, or None for anonymous requests."""
    username = environ.get('ODATA_USERNAME')
    password = environ.get('ODATA_PASSWORD')
    if not username and not password:
        return None
    if not username or not password:
        raise ValueError('Set both ODATA_USERNAME and ODATA_PASSWORD, or neither')
    if totp_secret := environ.get('ODATA_TOTP_SECRET'):
        try:
            totp(totp_secret)
        except ValueError:
            raise ValueError(
                'ODATA_TOTP_SECRET must be the base32 secret behind the 2FA QR code'
                ' (letters A-Z and digits 2-7), not the 6-digit code'
            ) from None
    return ODataAuth(
        token_url=environ.get('ODATA_TOKEN_URL', _DEFAULT_TOKEN_URL),
        client_id=environ.get('ODATA_CLIENT_ID', 'CLOUDFERRO_PUBLIC'),
        username=username,
        password=password,
        totp_secret=totp_secret or None,
    )


ODATA_AUTH = odata_auth_from_env()
