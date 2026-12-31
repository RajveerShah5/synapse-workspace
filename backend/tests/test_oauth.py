import pytest
from synapse.connectors.oauth import (
    DEVICE_PATH,
    TOKEN_PATH,
    VERIFY,
    DeviceGrant,
    GrantError,
)

DEVICE = {
    "device_code": "d" * 40,
    "user_code": "ABCD-1234",
    "verification_uri": VERIFY,
    "expires_in": 900,
    "interval": 5,
}
TOKEN = {
    "token_type": "bearer",
    "access_token": "ghu_synthetic",
    "refresh_token": "ghr_synthetic",
    "expires_in": 28800,
    "refresh_token_expires_in": 15897600,
}


def setup(responses):
    calls = []
    now = [0]

    def post(path, fields):
        calls.append((path, fields, now[0]))
        return responses.pop(0)

    grant = DeviceGrant(
        "test-app",
        post=post,
        clock=lambda: now[0],
        sleep=lambda n: now.__setitem__(0, now[0] + n),
    )
    return grant, calls, now


def test_refresh_rotation_and_poll_budget():
    rotated = dict(
        TOKEN, access_token="ghu_renewed_token", refresh_token="ghr_renewed_token"
    )
    grant, calls, now = setup(
        [
            DEVICE,
            {"error": "authorization_pending"},
            {"error": "slow_down"},
            TOKEN,
            rotated,
            {"error": "bad_refresh_token"},
        ]
    )
    prompts = []
    grant.authorize(lambda *a: prompts.append(a))
    assert prompts == [(VERIFY, "ABCD-1234")]
    assert calls[0][0] == DEVICE_PATH and all(c[0] == TOKEN_PATH for c in calls[1:])
    assert [c[2] for c in calls] == [0, 5, 10, 20]
    assert grant.token() == TOKEN["access_token"]
    now[0] += 28700
    assert grant.token() == rotated["access_token"]
    assert calls[-1][1]["refresh_token"] == TOKEN["refresh_token"]
    now[0] += 28700
    with pytest.raises(GrantError):
        grant.token()
    assert calls[-1][1]["refresh_token"] == rotated["refresh_token"]
    with pytest.raises(GrantError):
        grant.token()


@pytest.mark.parametrize(
    "responses",
    [
        [dict(DEVICE, verification_uri="https://untrusted.invalid")],
        [dict(DEVICE, expires_in=3)],
        [DEVICE, {"error": "access_denied", "error_description": "hidden"}],
        [DEVICE, dict(TOKEN, refresh_token=None)],
        [DEVICE, dict(TOKEN, expires_in=-1)],
    ],
)
def test_refuse_invalid_grants(responses):
    grant, _, _ = setup(responses)
    with pytest.raises(GrantError) as error:
        grant.authorize(lambda *_: None)
    assert "hidden" not in str(error.value)
    with pytest.raises(GrantError):
        grant.token()
