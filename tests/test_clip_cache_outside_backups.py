"""The clip cache lives under .cache/, which Supervisor backups skip.

It used to be ``<config>/aidot_clips``: up to 512 MiB of regenerable video in
every backup. It now lives under ``<config>/.cache/aidot/clips``, and setup
clears the clips this integration left in the old directory - only those.
"""

import os
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.aidot import DOMAIN, async_setup_entry
from custom_components.aidot.proxy import (
    CACHE_DIRNAME,
    LEGACY_CACHE_DIRNAME,
    AidotVideoProxyView,
    ensure_dir,
    finalize_clip,
    remove_legacy_clip_cache,
)
from custom_components.aidot.sd_proxy import AidotSdPlaybackView

# What the cache has written, across versions: unversioned and versioned event
# clips, their HEVC variants and temps; card captures, audio, MP4s, temps and
# the marker beside a partial capture.
CACHE_FILES = [
    "v1_0f1e2d3c-aaaa.mp4",
    "v1_0f1e2d3c-aaaa_hevc.mp4",
    "v1_0f1e2d3c-bbbb_v3.mp4",
    "v1_0f1e2d3c-bbbb_v3_hevc.mp4",
    "v1_0f1e2d3c-cccc_v3.mp4.part",
    "sd_dev1_sd-20261027T214720-0_v1.ts",
    "sd_dev1_sd-20261027T214720-0_v1.part.ts",
    "sd_dev1_sd-20261027T214720-0_v1.ts.alaw",
    "sd_dev1_sd-20261027T214720-0_v1.ts.alaw.part",
    "sd_dev1_sd-20261027T214720-0_v1.incomplete",
    "sd_dev1_sd-20261027T214720-0_v1_any.mp4",
    "sd_dev1_sd-20261027T214720-0_v1_webkit.mp4.part",
]

# Anything else must survive.
OTHER_FILES = ["notes.txt", "recording.ts", "sd_readme.txt", "clip.mkv"]


def _hass(root):
    return SimpleNamespace(
        config=SimpleNamespace(path=lambda *a: os.path.join(str(root), *a))
    )


def test_the_cache_lives_under_dot_cache(tmp_path):
    hass = _hass(tmp_path)
    want = os.path.join(str(tmp_path), ".cache", "aidot", "clips")
    assert AidotVideoProxyView(hass)._cache_dir == want
    assert AidotSdPlaybackView(hass)._cache_dir == want
    assert CACHE_DIRNAME.split(os.sep)[0] == ".cache"


def test_a_clip_is_cached_in_the_new_directory(tmp_path):
    """The nested directory is created on demand and a clip lands in it."""
    cache_dir = AidotVideoProxyView(_hass(tmp_path))._cache_dir
    ensure_dir(cache_dir)
    tmp = os.path.join(cache_dir, "e_v3.mp4.part")
    with open(tmp, "wb") as f:
        f.write(b"x")
    finalize_clip(tmp, os.path.join(cache_dir, "e_v3.mp4"), cache_dir, 1 << 20, 3600)
    assert os.listdir(cache_dir) == ["e_v3.mp4"]


def _populate(legacy):
    legacy.mkdir()
    for name in CACHE_FILES + OTHER_FILES:
        (legacy / name).write_bytes(b"x")


def test_only_the_old_caches_files_are_removed(tmp_path):
    legacy = tmp_path / LEGACY_CACHE_DIRNAME
    _populate(legacy)
    # A subdirectory and a symlink with cache-like names are not ours to touch.
    (legacy / "nested.mp4").mkdir()
    (legacy / "nested.mp4" / "inner.mp4").write_bytes(b"x")
    outside = tmp_path / "elsewhere.mp4"
    outside.write_bytes(b"keep")
    (legacy / "link.mp4").symlink_to(outside)

    assert remove_legacy_clip_cache(str(legacy)) == len(CACHE_FILES)

    assert sorted(os.listdir(legacy)) == sorted(
        [*OTHER_FILES, "nested.mp4", "link.mp4"]
    )
    assert (legacy / "nested.mp4" / "inner.mp4").exists()
    assert outside.read_bytes() == b"keep"


def test_the_old_directory_goes_once_it_is_empty(tmp_path):
    legacy = tmp_path / LEGACY_CACHE_DIRNAME
    legacy.mkdir()
    for name in CACHE_FILES:
        (legacy / name).write_bytes(b"x")
    assert remove_legacy_clip_cache(str(legacy)) == len(CACHE_FILES)
    assert not legacy.exists()


def test_no_old_directory_is_a_no_op(tmp_path):
    assert remove_legacy_clip_cache(str(tmp_path / LEGACY_CACHE_DIRNAME)) == 0
    # A symlinked old directory is not followed.
    target = tmp_path / "target"
    target.mkdir()
    (target / "a.mp4").write_bytes(b"x")
    (tmp_path / LEGACY_CACHE_DIRNAME).symlink_to(target)
    assert remove_legacy_clip_cache(str(tmp_path / LEGACY_CACHE_DIRNAME)) == 0
    assert (target / "a.mp4").exists()


async def test_setup_clears_the_old_cache_and_nothing_else(hass, tmp_path):
    original = hass.config.config_dir
    hass.config.config_dir = str(tmp_path)
    legacy = tmp_path / LEGACY_CACHE_DIRNAME
    _populate(legacy)
    beside = tmp_path / "configuration.yaml"
    beside.write_text("default_config:\n")
    # Segments of a card recording that was playing when Home Assistant died.
    segments = tmp_path / CACHE_DIRNAME / "hls" / "old"
    segments.mkdir(parents=True)
    hass.http = MagicMock()

    entry = MockConfigEntry(domain=DOMAIN, data={"id": "u"}, options={})
    entry.add_to_hass(hass)
    manager = MagicMock()
    manager.async_config_entry_first_refresh = AsyncMock()
    sprop = os.environ.pop("AIDOT_SPROP_DIR", None)
    try:
        with (
            patch(
                "custom_components.aidot.AidotDeviceManagerCoordinator",
                return_value=manager,
            ),
            patch("custom_components.aidot.AidotMotionNotifier"),
            patch.object(
                hass.config_entries, "async_forward_entry_setups", AsyncMock()
            ),
        ):
            assert await async_setup_entry(hass, entry) is True
            await hass.async_block_till_done()
    finally:
        hass.config.config_dir = original
        os.environ.pop("AIDOT_SPROP_DIR", None)
        if sprop is not None:
            os.environ["AIDOT_SPROP_DIR"] = sprop

    assert sorted(os.listdir(legacy)) == sorted(OTHER_FILES)
    assert beside.read_text() == "default_config:\n"
    assert not segments.exists() and segments.parent.exists()
    views = {c.args[0].url for c in hass.http.register_view.call_args_list}
    assert {
        "/api/aidot/sd",
        "/api/aidot/sd/index.m3u8",
        "/api/aidot/sd/{token}/{name}",
    } <= views
