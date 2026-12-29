"""Tests for the Aidot config flow."""

from unittest.mock import AsyncMock, patch

from aiohttp import ClientError

from homeassistant.config_entries import SOURCE_USER
from homeassistant.const import CONF_COUNTRY_CODE, CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from pytest_homeassistant_custom_component.common import MockConfigEntry

from aidot_cameras.exceptions import AidotUserOrPassIncorrect

from custom_components.aidot.const import CONF_NOTIFICATIONS

DOMAIN = "aidot"

USER_INPUT = {
    CONF_COUNTRY_CODE: "US",
    CONF_USERNAME: "test@example.com",
    CONF_PASSWORD: "correct-password",
}

MOCK_LOGIN_INFO = {
    "id": "test-user-id-123",
    "username": "test@example.com",
    "password": "correct-password",
    "country_code": "US",
    "accessToken": "fake-token",
    "mqttPassword": "fake-mqtt-pw",
}


def _patch_client(return_value=MOCK_LOGIN_INFO, side_effect=None):
    mock = AsyncMock()
    mock.async_post_login = AsyncMock(
        return_value=return_value, side_effect=side_effect
    )
    return patch("custom_components.aidot.config_flow.AidotClient", return_value=mock)


async def test_form_shows(hass: HomeAssistant) -> None:
    """Initial step renders the user form with no errors."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] == FlowResultType.FORM
    assert result["step_id"] == "user"
    assert result["errors"] == {}


async def test_create_entry_on_success(hass: HomeAssistant, mock_setup_entry) -> None:
    """Successful login creates a config entry with the expected title and data."""
    with _patch_client():
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_USER}, data=USER_INPUT
        )

    assert result["type"] == FlowResultType.CREATE_ENTRY
    assert result["title"] == "test@example.com US"
    assert result["data"]["id"] == "test-user-id-123"
    assert mock_setup_entry.call_count == 1


async def test_invalid_auth_error(hass: HomeAssistant) -> None:
    """Bad credentials surface the invalid_auth error on the form."""
    with _patch_client(side_effect=AidotUserOrPassIncorrect):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_USER}, data=USER_INPUT
        )

    assert result["type"] == FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_auth"}


async def test_cannot_connect_error(hass: HomeAssistant) -> None:
    """Network error surfaces the cannot_connect error on the form."""
    with _patch_client(side_effect=ClientError):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_USER}, data=USER_INPUT
        )

    assert result["type"] == FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}


async def test_abort_if_already_configured(
    hass: HomeAssistant, mock_setup_entry
) -> None:
    """Duplicate unique ID aborts with already_configured."""
    existing = MockConfigEntry(
        domain=DOMAIN,
        unique_id="test-user-id-123",
        data=MOCK_LOGIN_INFO,
    )
    existing.add_to_hass(hass)

    with _patch_client():
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_USER}, data=USER_INPUT
        )

    assert result["type"] == FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_reauth_success(hass: HomeAssistant, mock_setup_entry) -> None:
    """Reauth with correct credentials updates the entry and reloads."""
    existing = MockConfigEntry(
        domain=DOMAIN,
        unique_id="test-user-id-123",
        data={
            **MOCK_LOGIN_INFO,
            CONF_COUNTRY_CODE: "US",
            CONF_USERNAME: "test@example.com",
        },
    )
    existing.add_to_hass(hass)

    result = await existing.start_reauth_flow(hass)
    assert result["type"] == FlowResultType.FORM
    assert result["step_id"] == "reauth_confirm"

    with _patch_client():
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_PASSWORD: "correct-password"}
        )
    # The reload runs in the background; finish it while setup is patched.
    await hass.async_block_till_done()

    assert result["type"] == FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert mock_setup_entry.call_count == 1


async def test_reauth_invalid_auth(hass: HomeAssistant) -> None:
    """Reauth with bad password shows invalid_auth on the reauth form."""
    existing = MockConfigEntry(
        domain=DOMAIN,
        unique_id="test-user-id-123",
        data={
            **MOCK_LOGIN_INFO,
            CONF_COUNTRY_CODE: "US",
            CONF_USERNAME: "test@example.com",
        },
    )
    existing.add_to_hass(hass)

    result = await existing.start_reauth_flow(hass)

    with _patch_client(side_effect=AidotUserOrPassIncorrect):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_PASSWORD: "wrong-password"}
        )

    assert result["type"] == FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_auth"}


async def test_options_flow_opens_a_menu(hass: HomeAssistant, mock_setup_entry) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN, data={"id": "u"}, options={"serve_port_base": 18600}
    )
    entry.add_to_hass(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] == FlowResultType.MENU
    assert result["step_id"] == "init"
    assert set(result["menu_options"]) == {
        "streaming",
        "audio",
        "notifications",
        "camera_notifications",
    }


async def test_audio_and_recording_options_have_their_own_step(
    hass: HomeAssistant, mock_setup_entry
) -> None:
    # Twelve fields on one page, several of them experimental, is where the
    # audio and recording options got lost. They have a page of their own;
    # the streaming page keeps the live-view and connection settings.
    entry = MockConfigEntry(domain=DOMAIN, data={"id": "u"}, options={})
    entry.add_to_hass(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "streaming"}
    )
    streaming = {str(k) for k in result["data_schema"].schema}
    assert {"connection_mode", "serve_port_base", "motion_prewarm"} <= streaming
    # Opt-in: the card listing over a battery camera's view starts off.
    listing = next(
        k for k in result["data_schema"].schema if str(k) == "sd_list_on_view"
    )
    assert listing.default() is False
    # Retired: the H.264 pin is always on.
    assert "sdes_pin_h264" not in streaming
    assert "publish_mode" not in streaming
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "audio"}
    )
    assert result["type"] == FlowResultType.FORM and result["step_id"] == "audio"
    audio = {str(k) for k in result["data_schema"].schema}
    # One publish mode in place of direct_publish, hls_audio and
    # hls_direct_ts; the global sdes_audio gave way to the per-camera switch.
    assert audio == {"sdes_audio_gain_db", "publish_mode"}
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], user_input={"publish_mode": "go2rtc"}
    )
    assert result["type"] == FlowResultType.CREATE_ENTRY
    assert entry.options["publish_mode"] == "go2rtc"


async def test_streaming_step_saves_and_keeps_other_options(
    hass: HomeAssistant, mock_setup_entry
) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"id": "u"},
        options={"serve_port_base": 18600, CONF_NOTIFICATIONS: {"targets": ["phone"]}},
    )
    entry.add_to_hass(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "streaming"}
    )
    assert result["type"] == FlowResultType.FORM
    assert result["step_id"] == "streaming"
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], user_input={"serve_port_base": 19000}
    )
    assert result["type"] == FlowResultType.CREATE_ENTRY
    assert entry.options["serve_port_base"] == 19000
    assert entry.options[CONF_NOTIFICATIONS] == {"targets": ["phone"]}


async def test_notifications_step_saves_global_settings(
    hass: HomeAssistant, mock_setup_entry
) -> None:
    hass.services.async_register("notify", "mobile_app_phone", lambda call: None)
    entry = MockConfigEntry(
        domain=DOMAIN, data={"id": "u"}, options={"serve_port_base": 18600}
    )
    entry.add_to_hass(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "notifications"}
    )
    assert result["type"] == FlowResultType.FORM
    assert result["step_id"] == "notifications"
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        user_input={
            "targets": ["mobile_app_phone", "typed_in_service"],
            "cooldown_s": 30,
            "title": "{camera}!",
            "message": "{event_title} at {time}",
        },
    )
    assert result["type"] == FlowResultType.CREATE_ENTRY
    assert entry.options["serve_port_base"] == 18600
    assert entry.options[CONF_NOTIFICATIONS] == {
        "targets": ["mobile_app_phone", "typed_in_service"],
        "cooldown_s": 30,
        "title": "{camera}!",
        "message": "{event_title} at {time}",
        "open_in_app": False,
    }


async def test_notifications_step_keeps_per_camera_settings(
    hass: HomeAssistant, mock_setup_entry
) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"id": "u"},
        options={
            CONF_NOTIFICATIONS: {"cameras": {"dev1": {"events": "all", "targets": []}}}
        },
    )
    entry.add_to_hass(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "notifications"}
    )
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        user_input={"targets": ["p"], "cooldown_s": 0, "title": "t", "message": "m"},
    )
    assert result["type"] == FlowResultType.CREATE_ENTRY
    assert entry.options[CONF_NOTIFICATIONS]["cameras"] == {
        "dev1": {"events": "all", "targets": []}
    }
    assert entry.options[CONF_NOTIFICATIONS]["targets"] == ["p"]


async def test_notifications_step_lists_notify_services_but_not_meta_ones(
    hass: HomeAssistant, mock_setup_entry
) -> None:
    hass.services.async_register("notify", "mobile_app_phone", lambda call: None)
    hass.services.async_register("notify", "notify", lambda call: None)
    hass.services.async_register("notify", "send_message", lambda call: None)
    hass.services.async_register("notify", "persistent_notification", lambda call: None)
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"id": "u"},
        options={CONF_NOTIFICATIONS: {"targets": ["stored_one"]}},
    )
    entry.add_to_hass(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "notifications"}
    )
    schema = result["data_schema"].schema
    targets_key = next(k for k in schema if k == "targets")
    options = schema[targets_key].config["options"]
    assert "mobile_app_phone" in options
    assert "stored_one" in options  # stored values render as chips
    assert "notify" in options  # legacy group target is a legitimate choice
    assert "send_message" not in options
    assert "persistent_notification" not in options
    assert schema[targets_key].config["custom_value"] is True
    assert schema[targets_key].config["multiple"] is True


def _loaded_cameras(entry, cams: dict[str, str]) -> None:
    """Pretend the entry is loaded with these cameras (dev_id -> name)."""
    from types import SimpleNamespace

    coords = {
        dev_id: SimpleNamespace(
            device_client=SimpleNamespace(info=SimpleNamespace(name=name))
        )
        for dev_id, name in cams.items()
    }
    entry.runtime_data = SimpleNamespace(camera_coordinators=coords)


async def test_camera_step_aborts_when_nothing_is_loaded(
    hass: HomeAssistant, mock_setup_entry
) -> None:
    entry = MockConfigEntry(domain=DOMAIN, data={"id": "u"}, options={})
    entry.add_to_hass(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "camera_notifications"}
    )
    assert result["type"] == FlowResultType.ABORT
    assert result["reason"] == "no_cameras"


async def test_camera_step_lists_cameras_by_name(
    hass: HomeAssistant, mock_setup_entry
) -> None:
    entry = MockConfigEntry(domain=DOMAIN, data={"id": "u"}, options={})
    entry.add_to_hass(hass)
    _loaded_cameras(entry, {"dev2": "Porch", "dev1": "Garage"})
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "camera_notifications"}
    )
    assert result["type"] == FlowResultType.FORM
    assert result["step_id"] == "camera_notifications"
    schema = result["data_schema"].schema
    key = next(k for k in schema if k == "camera")
    assert schema[key].config["options"] == [
        {"value": "dev1", "label": "Garage"},
        {"value": "dev2", "label": "Porch"},
    ]


async def test_camera_notify_step_saves_that_camera_only(
    hass: HomeAssistant, mock_setup_entry
) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"id": "u"},
        options={
            CONF_NOTIFICATIONS: {
                "targets": ["g"],
                "cameras": {"dev1": {"events": "all", "targets": []}},
            }
        },
    )
    entry.add_to_hass(hass)
    _loaded_cameras(entry, {"dev1": "Garage", "dev2": "Porch"})
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "camera_notifications"}
    )
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], user_input={"camera": "dev2"}
    )
    assert result["type"] == FlowResultType.FORM
    assert result["step_id"] == "camera_notify"
    assert result["description_placeholders"] == {"camera": "Porch"}
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], user_input={"events": "person", "targets": ["phone"]}
    )
    assert result["type"] == FlowResultType.CREATE_ENTRY
    assert entry.options[CONF_NOTIFICATIONS] == {
        "targets": ["g"],
        "cameras": {
            "dev1": {"events": "all", "targets": []},
            "dev2": {"events": "person", "targets": ["phone"]},
        },
    }


async def test_camera_notify_step_defaults_to_off_and_shows_stored_values(
    hass: HomeAssistant, mock_setup_entry
) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"id": "u"},
        options={
            CONF_NOTIFICATIONS: {
                "cameras": {"dev1": {"events": "person", "targets": ["p"]}}
            }
        },
    )
    entry.add_to_hass(hass)
    _loaded_cameras(entry, {"dev1": "Garage", "dev2": "Porch"})
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "camera_notifications"}
    )
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], user_input={"camera": "dev2"}
    )
    defaults = {str(k): k.default() for k in result["data_schema"].schema}
    assert defaults == {"events": "off", "targets": []}

    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "camera_notifications"}
    )
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], user_input={"camera": "dev1"}
    )
    defaults = {str(k): k.default() for k in result["data_schema"].schema}
    assert defaults == {"events": "person", "targets": ["p"]}


async def test_camera_notify_without_a_selection_goes_back_to_the_picker(
    hass: HomeAssistant, mock_setup_entry
) -> None:
    from custom_components.aidot.config_flow import AidotOptionsFlow

    entry = MockConfigEntry(domain=DOMAIN, data={"id": "u"}, options={})
    entry.add_to_hass(hass)
    _loaded_cameras(entry, {"dev1": "Garage"})

    flow = AidotOptionsFlow()
    flow.hass = hass
    flow.handler = entry.entry_id
    result = await flow.async_step_camera_notify()
    assert result["type"] == FlowResultType.FORM
    assert result["step_id"] == "camera_notifications"


# --------------------------------------------------------------------------- #
# Login errors the library does not map, and the throwaway client
# --------------------------------------------------------------------------- #


async def test_an_unmapped_login_error_reads_as_rejected_credentials(
    hass: HomeAssistant,
) -> None:
    """The server's other bad-credential codes arrive as a bare Exception."""
    with _patch_client(side_effect=Exception("code 1003")) as client_cls:
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_USER}, data=USER_INPUT
        )

    assert result["type"] == FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_auth"}
    # The validation client is closed even though the login raised.
    client_cls.return_value.async_close.assert_awaited_once()


async def test_the_validation_client_is_closed_after_a_good_login(
    hass: HomeAssistant, mock_setup_entry
) -> None:
    with _patch_client() as client_cls:
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_USER}, data=USER_INPUT
        )
    assert result["type"] == FlowResultType.CREATE_ENTRY
    client_cls.return_value.async_close.assert_awaited_once()


# --------------------------------------------------------------------------- #
# DHCP discovery
# --------------------------------------------------------------------------- #


def _dhcp(ip: str = "192.0.2.10", mac: str = "02:00:00:00:00:01"):
    from homeassistant.helpers.service_info.dhcp import DhcpServiceInfo

    return DhcpServiceInfo(ip=ip, hostname="aidot", macaddress=mac.replace(":", ""))


async def test_a_discovered_device_offers_the_account_form(
    hass: HomeAssistant,
) -> None:
    from homeassistant.config_entries import SOURCE_DHCP

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_DHCP}, data=_dhcp()
    )
    assert result["type"] == FlowResultType.FORM
    assert result["step_id"] == "user"


async def test_a_second_discovered_device_joins_the_first_discovery(
    hass: HomeAssistant,
) -> None:
    """Every device announces the same hostname: one Discovered card, not many."""
    from homeassistant.config_entries import SOURCE_DHCP

    first = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_DHCP}, data=_dhcp()
    )
    assert first["type"] == FlowResultType.FORM
    second = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_DHCP},
        data=_dhcp("192.0.2.11", "02:00:00:00:00:02"),
    )
    assert second["type"] == FlowResultType.ABORT
    assert second["reason"] == "already_in_progress"


async def test_discovery_with_an_account_already_set_up_is_silent(
    hass: HomeAssistant,
) -> None:
    from homeassistant.config_entries import SOURCE_DHCP

    MockConfigEntry(
        domain=DOMAIN, unique_id="test-user-id-123", data=MOCK_LOGIN_INFO
    ).add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_DHCP}, data=_dhcp()
    )
    assert result["type"] == FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert not hass.config_entries.flow.async_progress()


async def test_a_discovered_device_can_be_set_up_from_its_card(
    hass: HomeAssistant, mock_setup_entry
) -> None:
    from homeassistant.config_entries import SOURCE_DHCP

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_DHCP}, data=_dhcp()
    )
    with _patch_client():
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], USER_INPUT
        )
    assert result["type"] == FlowResultType.CREATE_ENTRY
    # The entry is keyed by the account, not by the discovery placeholder.
    assert result["result"].unique_id == "test-user-id-123"


# --------------------------------------------------------------------------- #
# Reconfigure
# --------------------------------------------------------------------------- #


def _account_entry(hass: HomeAssistant, uid: str = "test-user-id-123", **data):
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=uid,
        title="test@example.com US",
        data={
            **MOCK_LOGIN_INFO,
            "id": uid,
            CONF_COUNTRY_CODE: "US",
            CONF_USERNAME: "test@example.com",
            **data,
        },
    )
    entry.add_to_hass(hass)
    return entry


def _default(result, key):
    for field in result["data_schema"].schema:
        if field == key:
            return field.default()
    raise AssertionError(f"{key} not in the form")


async def test_reconfigure_shows_the_entry_s_current_account(
    hass: HomeAssistant,
) -> None:
    entry = _account_entry(hass, **{CONF_COUNTRY_CODE: "GB"})
    result = await entry.start_reconfigure_flow(hass)
    assert result["type"] == FlowResultType.FORM
    assert result["step_id"] == "reconfigure"
    assert result["errors"] == {}
    assert _default(result, CONF_COUNTRY_CODE) == "GB"
    assert _default(result, CONF_USERNAME) == "test@example.com"
    assert result["description_placeholders"] == {"username": "test@example.com"}


async def test_reconfigure_with_the_same_account_updates_it_and_reloads(
    hass: HomeAssistant, mock_setup_entry
) -> None:
    entry = _account_entry(hass)
    result = await entry.start_reconfigure_flow(hass)
    new_input = {**USER_INPUT, CONF_COUNTRY_CODE: "DE", CONF_PASSWORD: "new-pass"}
    with _patch_client():
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], new_input
        )
    await hass.async_block_till_done()

    assert result["type"] == FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert entry.title == "test@example.com DE"
    assert entry.data[CONF_COUNTRY_CODE] == "DE"
    assert entry.data[CONF_PASSWORD] == "new-pass"
    assert entry.unique_id == "test-user-id-123"
    # Reloaded with the new credentials.
    assert mock_setup_entry.call_count == 1


async def test_reconfigure_onto_another_new_account_rekeys_the_entry(
    hass: HomeAssistant, mock_setup_entry
) -> None:
    entry = _account_entry(hass)
    result = await entry.start_reconfigure_flow(hass)
    other = {**MOCK_LOGIN_INFO, "id": "other-user-id-456"}
    with _patch_client(return_value=other):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {**USER_INPUT, CONF_USERNAME: "other@example.com"}
        )
    await hass.async_block_till_done()

    assert result["type"] == FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert entry.unique_id == "other-user-id-456"
    assert entry.title == "other@example.com US"


async def test_reconfigure_onto_an_account_set_up_elsewhere_is_refused(
    hass: HomeAssistant, mock_setup_entry
) -> None:
    entry = _account_entry(hass)
    _account_entry(hass, uid="other-user-id-456")
    result = await entry.start_reconfigure_flow(hass)
    other = {**MOCK_LOGIN_INFO, "id": "other-user-id-456"}
    with _patch_client(return_value=other):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {**USER_INPUT, CONF_USERNAME: "other@example.com"}
        )

    assert result["type"] == FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    # The entry being reconfigured is left as it was.
    assert entry.unique_id == "test-user-id-123"
    assert entry.title == "test@example.com US"
    assert mock_setup_entry.call_count == 0


async def test_reconfigure_with_bad_credentials_shows_the_error(
    hass: HomeAssistant,
) -> None:
    entry = _account_entry(hass)
    result = await entry.start_reconfigure_flow(hass)
    with _patch_client(side_effect=AidotUserOrPassIncorrect):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], USER_INPUT
        )
    assert result["type"] == FlowResultType.FORM
    assert result["step_id"] == "reconfigure"
    assert result["errors"] == {"base": "invalid_auth"}
    assert entry.data[CONF_PASSWORD] == "correct-password"


async def test_reauth_reloads_once_and_leaves_no_warning(hass, caplog) -> None:
    """Home Assistant warns about a flow that leaves the reload of an entry with
    an update listener to it."""
    existing = MockConfigEntry(
        domain=DOMAIN,
        unique_id="test-user-id-123",
        data={
            **MOCK_LOGIN_INFO,
            CONF_COUNTRY_CODE: "US",
            CONF_USERNAME: "test@example.com",
        },
    )
    existing.add_to_hass(hass)

    async def _updated(_hass, _entry):
        pass

    existing.add_update_listener(_updated)
    result = await existing.start_reauth_flow(hass)
    with (
        _patch_client(),
        patch.object(hass.config_entries, "async_schedule_reload") as reload,
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_PASSWORD: "correct-password"}
        )
        await hass.async_block_till_done()
    assert result["reason"] == "reauth_successful"
    reload.assert_called_once_with(existing.entry_id)
    assert "update listener" not in caplog.text
