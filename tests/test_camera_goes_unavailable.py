"""A camera whose cloud refresh keeps failing must eventually go unavailable.

The coordinator swallowed every refresh error and returned the last known
status, so `last_update_success` could never go False. During a cloud outage
each battery / wifi / SD-card sensor and the occupancy binary_sensor kept
serving frozen values and stayed green, indefinitely, while the manifest
declares quality_scale platinum and the quality scale claims
entity-unavailable: done.

Two ways in, and a fix that closes only one leaves the other frozen:
  - the request raised
  - the request returned nothing (falsy device), which used to fall through to
    the same "return the old status" line

A single failure must NOT flap the fleet - these cameras are on a flaky cloud
and one blip is normal - so it takes several consecutive failures before the
entities drop, and any success resets the count.
"""

import pytest
from homeassistant.helpers.update_coordinator import UpdateFailed

from custom_components.aidot.coordinator import CONSECUTIVE_FAILURES_BEFORE_UNAVAILABLE


class _Client:
    device_id = "cam1"

    def __init__(self):
        self.status = object()
        self.updated_with = []

    def update_status_from_device(self, device):
        self.updated_with.append(device)


class _Manager:
    def __init__(self, behaviour):
        self.behaviour = behaviour

    async def async_get_camera_device(self, device_id):
        b = self.behaviour
        if isinstance(b, Exception):
            raise b
        return b


def _coordinator(behaviour):
    from custom_components.aidot.coordinator import AidotCameraUpdateCoordinator

    c = AidotCameraUpdateCoordinator.__new__(AidotCameraUpdateCoordinator)
    c.device_client = _Client()
    c._manager = _Manager(behaviour)
    c._consecutive_failures = 0
    return c


async def _drive(c, times):
    last = None
    for _ in range(times):
        last = await c._async_update_data()
    return last


async def test_one_blip_does_not_take_the_camera_offline():
    c = _coordinator(RuntimeError("cloud hiccup"))
    assert await c._async_update_data() is c.device_client.status


async def test_sustained_failure_finally_raises():
    c = _coordinator(RuntimeError("cloud is down"))
    with pytest.raises(UpdateFailed):
        await _drive(c, CONSECUTIVE_FAILURES_BEFORE_UNAVAILABLE)


async def test_an_empty_reply_counts_as_a_failure_too():
    """The falsy-device path used to fall through and freeze silently."""
    c = _coordinator(None)
    with pytest.raises(UpdateFailed):
        await _drive(c, CONSECUTIVE_FAILURES_BEFORE_UNAVAILABLE)


async def test_a_success_resets_the_run():
    c = _coordinator(RuntimeError("blip"))
    for _ in range(CONSECUTIVE_FAILURES_BEFORE_UNAVAILABLE - 1):
        await c._async_update_data()
    c._manager.behaviour = {"id": "cam1"}
    await c._async_update_data()
    assert c._consecutive_failures == 0
    c._manager.behaviour = RuntimeError("blip again")
    assert await c._async_update_data() is c.device_client.status


async def test_a_good_reply_still_updates_status():
    c = _coordinator({"id": "cam1"})
    await c._async_update_data()
    assert c.device_client.updated_with == [{"id": "cam1"}]


class _AuthThenAnswer(_Manager):
    """Refuses the token until the client has signed in again."""

    def __init__(self, device, *, relogin_works=True, still_refused=False):
        super().__init__(device)
        self.signed_in = False
        self.calls = 0
        self.relogin_works = relogin_works
        self.still_refused = still_refused

        async def _ensure_token():
            self.signed_in = self.relogin_works
            return self.relogin_works

        from unittest.mock import AsyncMock

        self.client = type("C", (), {})()
        self.client.async_ensure_token = AsyncMock(side_effect=_ensure_token)

    async def async_get_camera_device(self, device_id):
        from aidot_cameras.exceptions import AidotAuthFailed

        self.calls += 1
        if not self.signed_in or self.still_refused:
            raise AidotAuthFailed("token refused")
        return self.behaviour


async def test_an_auth_failure_tries_the_stored_login_and_polls_again():
    # A refused token used to go straight to a reauth prompt, though the
    # stored login could still get a new one.
    c = _coordinator(None)
    c._manager = _AuthThenAnswer({"id": "cam1"})
    assert await c._async_update_data() is c.device_client.status
    c._manager.client.async_ensure_token.assert_awaited_once()
    assert c._manager.calls == 2
    assert c.device_client.updated_with == [{"id": "cam1"}]
    assert c._consecutive_failures == 0


async def test_an_auth_failure_the_stored_login_cannot_fix_starts_reauth():
    from homeassistant.exceptions import ConfigEntryAuthFailed

    c = _coordinator(None)
    c._manager = _AuthThenAnswer({"id": "cam1"}, relogin_works=False)
    with pytest.raises(ConfigEntryAuthFailed):
        await c._async_update_data()
    # No second poll when there is no new token to poll with.
    assert c._manager.calls == 1


async def test_a_token_refused_again_after_the_retry_starts_reauth():
    from homeassistant.exceptions import ConfigEntryAuthFailed

    c = _coordinator(None)
    c._manager = _AuthThenAnswer({"id": "cam1"}, still_refused=True)
    with pytest.raises(ConfigEntryAuthFailed):
        await c._async_update_data()
    assert c._manager.calls == 2
    c._manager.client.async_ensure_token.assert_awaited_once()


async def test_a_retry_that_fails_otherwise_counts_as_an_ordinary_miss():
    # Once signed in, a cloud error on the retry is a miss like any other,
    # not a reason to ask the user to sign in.
    c = _coordinator(None)
    m = _AuthThenAnswer(RuntimeError("cloud hiccup"))

    async def _get(device_id):
        from aidot_cameras.exceptions import AidotAuthFailed

        m.calls += 1
        if m.calls == 1:
            raise AidotAuthFailed("token refused")
        raise RuntimeError("cloud hiccup")

    m.async_get_camera_device = _get
    c._manager = m
    assert await c._async_update_data() is c.device_client.status
    assert c._consecutive_failures == 1
