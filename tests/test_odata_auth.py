import asyncio
from urllib.parse import parse_qs

import orjson
import pytest
from httpx import AsyncClient, ByteStream, MockTransport, Request, Response

from eometadatatool.odata_auth import ODataAuth, odata_auth_from_env, totp

_TOKEN_URL = 'https://identity.test/token'
_ODATA_URL = 'https://odata.test/Products'


class _Server:
    """Fake Keycloak + OData: records token grants and Authorization headers."""

    def __init__(
        self, *, fail_refresh: bool = False, reject: frozenset[str] = frozenset()
    ):
        self.grants: list[str] = []
        self.forms: list[dict[str, str]] = []
        self.auth_headers: list[str | None] = []
        self.fail_refresh = fail_refresh
        self.reject = reject

    def __call__(self, request: Request) -> Response:
        if str(request.url) == _TOKEN_URL:
            form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
            self.forms.append(form)
            assert form['client_id'] == 'cid'
            grant = form['grant_type']
            self.grants.append(grant)
            if grant == 'refresh_token' and self.fail_refresh:
                return Response(400, json={'error': 'invalid_grant'})
            if grant == 'password':
                assert (form['username'], form['password']) == ('user', 'pass')
            n = len(self.grants)
            # streamed and unread, like a real network response
            return Response(
                200,
                stream=ByteStream(
                    orjson.dumps({
                        'access_token': f'access-{n}',
                        'expires_in': 900,
                        'refresh_token': f'refresh-{n}',
                        'refresh_expires_in': 1800,
                    })
                ),
            )
        header = request.headers.get('Authorization')
        self.auth_headers.append(header)
        if header in self.reject:
            return Response(401)
        return Response(200, json={'value': []})


def _client(server: _Server) -> tuple[AsyncClient, ODataAuth]:
    auth = ODataAuth(
        token_url=_TOKEN_URL,
        client_id='cid',
        username='user',
        password='pass',  # noqa: S106
    )
    return AsyncClient(transport=MockTransport(server), auth=auth), auth


async def test_token_fetched_once_and_reused():
    server = _Server()
    client, _ = _client(server)
    await asyncio.gather(*(client.get(_ODATA_URL) for _ in range(5)))
    assert server.grants == ['password']
    assert server.auth_headers == ['Bearer access-1'] * 5


async def test_expired_token_uses_refresh_grant():
    server = _Server()
    client, auth = _client(server)
    await client.get(_ODATA_URL)
    auth._access_expires = 0
    await client.get(_ODATA_URL)
    assert server.grants == ['password', 'refresh_token']
    assert server.auth_headers[-1] == 'Bearer access-2'


async def test_failed_refresh_falls_back_to_password():
    server = _Server(fail_refresh=True)
    client, auth = _client(server)
    await client.get(_ODATA_URL)
    auth._access_expires = 0
    r = await client.get(_ODATA_URL)
    assert r.status_code == 200
    assert server.grants == ['password', 'refresh_token', 'password']


async def test_expired_refresh_token_uses_password():
    server = _Server()
    client, auth = _client(server)
    await client.get(_ODATA_URL)
    auth._access_expires = auth._refresh_expires = 0
    await client.get(_ODATA_URL)
    assert server.grants == ['password', 'password']


async def test_401_gets_new_token_and_retries_once():
    server = _Server(reject=frozenset({'Bearer access-1', 'Bearer access-2'}))
    client, _ = _client(server)
    r = await client.get(_ODATA_URL)
    assert r.status_code == 401
    assert server.grants == ['password', 'refresh_token']
    assert server.auth_headers == ['Bearer access-1', 'Bearer access-2']


def test_totp_rfc6238_vector():
    # RFC 6238 appendix B: ASCII secret '12345678901234567890', T=59 -> 94287082
    assert totp('GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ', now=59) == '287082'
    assert totp('gezd gnbv gy3t qojq gezd gnbv gy3t qojq', now=59) == '287082'


async def test_totp_sent_on_password_grant_only():
    server = _Server()
    auth = ODataAuth(
        token_url=_TOKEN_URL,
        client_id='cid',
        username='user',
        password='pass',  # noqa: S106
        totp_secret='GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ',  # noqa: S106
    )
    client = AsyncClient(transport=MockTransport(server), auth=auth)
    await client.get(_ODATA_URL)
    auth._access_expires = 0
    await client.get(_ODATA_URL)
    # code value is covered by the RFC vector; comparing here could flake at a 30 s boundary
    assert len(server.forms[0]['totp']) == 6
    assert server.forms[0]['totp'].isdigit()
    assert 'totp' not in server.forms[1]


def test_from_env_rejects_code_as_secret(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv('ODATA_USERNAME', 'user')
    monkeypatch.setenv('ODATA_PASSWORD', 'pass')
    monkeypatch.setenv('ODATA_TOTP_SECRET', '123456')
    with pytest.raises(ValueError, match='not the 6-digit code'):
        odata_auth_from_env()


def test_from_env(monkeypatch: pytest.MonkeyPatch):
    for var in ('ODATA_USERNAME', 'ODATA_PASSWORD'):
        monkeypatch.delenv(var, raising=False)
    assert odata_auth_from_env() is None

    monkeypatch.setenv('ODATA_USERNAME', 'user')
    with pytest.raises(ValueError, match='ODATA_PASSWORD'):
        odata_auth_from_env()

    monkeypatch.setenv('ODATA_PASSWORD', 'pass')
    assert isinstance(odata_auth_from_env(), ODataAuth)
