"""A diagnostics download must not carry the user's IP addresses.

Diagnostics is the file a maintainer asks a reporter to attach to a PUBLIC
issue. `stream_health` embeds the nominated ICE pair, and the library builds
each candidate as "host:port" (python-aidot-cameras camera/webrtc.py), so an
unredacted dump publishes the reporter's LAN address and the WAN address of
whatever relay or peer they reached.

What must survive redaction is the diagnostic signal itself: `local_type` /
`remote_type` / `transport` are what say relay-vs-direct, which is the whole
reason the block exists. Redacting those would trade a privacy leak for a
useless report.
"""

from custom_components.aidot.diagnostics import _redact_stream_health


def _health():
    return {
        "nominated": {
            "local_type": "host",
            "local": "192.0.2.109:54321",
            "remote_type": "relay",
            "remote": "203.0.113.7:3478",
            "transport": "udp",
        },
        "inbound_rtp": {"packets_received": 481, "jitter": 0.004},
    }


def test_the_addresses_are_gone():
    out = _redact_stream_health(_health())
    flat = repr(out)
    assert "192.0.2.109" not in flat
    assert "203.0.113.7" not in flat
    assert "54321" not in flat
    assert "3478" not in flat


def test_the_signal_that_matters_survives():
    """relay-vs-direct is why anyone reads this block."""
    out = _redact_stream_health(_health())
    nom = out["nominated"]
    assert nom["local_type"] == "host"
    assert nom["remote_type"] == "relay"
    assert nom["transport"] == "udp"
    assert out["inbound_rtp"]["packets_received"] == 481


def test_none_and_junk_pass_through_without_raising():
    """Diagnostics must never raise - a broken shape is not worth a 500."""
    assert _redact_stream_health(None) is None
    assert _redact_stream_health({"nominated": None})["nominated"] is None
    assert _redact_stream_health("unexpected") == "unexpected"


def test_redaction_does_not_mutate_the_live_session_stats():
    original = _health()
    _redact_stream_health(original)
    assert original["nominated"]["local"] == "192.0.2.109:54321", (
        "redaction must copy, not edit the object the session still owns"
    )


def test_the_ice_candidate_list_is_redacted_too():
    """Redacting only `nominated` published four LAN addresses in a real dump.

    `stream_health.ice` is a list of candidate pairs carrying the same
    `host:port` strings. Diagnostics is the file a reporter attaches to a
    PUBLIC issue, so every pair has to be covered, not just the chosen one.
    """
    from custom_components.aidot.diagnostics import _redact_stream_health

    health = {
        "nominated": {
            "local": "192.0.2.9:36206",
            "remote": "203.0.113.7:50097",
            "local_type": "host",
            "remote_type": "relay",
        },
        "ice": [
            {
                "local": "192.0.2.9:36206",
                "remote": "192.0.2.120:50097",
                "local_type": "host",
                "remote_type": "host",
            },
            {"local": "192.0.2.9:55776", "remote": "198.51.100.4:58724"},
        ],
        "transport": "dtls",
    }
    out = _redact_stream_health(health)
    blob = repr(out)
    assert "192.0.2.9" not in blob and "192.0.2.120" not in blob, (
        f"an address survived redaction: {blob}"
    )
    assert "198.51.100.4" not in blob and "203.0.113.7" not in blob
    # the diagnostic value must survive - types and transport are the point
    assert out["ice"][0]["local_type"] == "host"
    assert out["nominated"]["remote_type"] == "relay"
    assert out["transport"] == "dtls"
    # and the original object is untouched: it belongs to a live session
    assert health["ice"][0]["local"] == "192.0.2.9:36206"


def test_a_non_pair_in_a_candidate_list_passes_through():
    out = _redact_stream_health({"ice": ["not a pair", None]})
    assert out["ice"] == ["not a pair", None]


async def test_a_live_sessions_stats_reach_the_download_redacted(hass):
    from types import SimpleNamespace

    from custom_components.aidot.diagnostics import (
        async_get_config_entry_diagnostics,
    )

    async def _get_stats():
        return _health()

    cam = SimpleNamespace(
        device_id="cam1",
        is_sdes_camera=False,
        stream_rtsp_url="rtsp://127.0.0.1:8554/x",
        _stream_session=SimpleNamespace(get_stats=_get_stats),
    )
    camera = SimpleNamespace(
        device_client=cam,
        camera_info=SimpleNamespace(
            model_id="A000088",
            hw_version="1",
            ptz_directions=[],
            declared_properties=(),
            firmware_version="2.0",
        ),
        camera_data=None,
    )
    light = SimpleNamespace(
        device_client=SimpleNamespace(
            info=SimpleNamespace(model_id="light.model", hw_version="3")
        ),
        data=SimpleNamespace(online=True),
    )
    dark = SimpleNamespace(
        device_client=SimpleNamespace(
            info=SimpleNamespace(model_id="light.model", hw_version=None)
        ),
        data=None,
    )
    entry = SimpleNamespace(
        runtime_data=SimpleNamespace(
            device_coordinators={"l1": light, "l2": dark},
            camera_coordinators={"cam1": camera},
        )
    )
    diag = await async_get_config_entry_diagnostics(hass, entry)
    health = diag["cameras"][0]["stream_health"]
    assert health["nominated"]["remote_type"] == "relay"
    assert "203.0.113.7" not in repr(health)
    assert diag["cameras"][0]["streaming"] is True
    # A light reports its model and whether it is online, and nothing that
    # says which light it is; one with no data yet says unknown.
    assert diag["lights"] == [
        {"model_id": "light.model", "hw_version": "3", "online": True},
        {"model_id": "light.model", "hw_version": None, "online": None},
    ]
