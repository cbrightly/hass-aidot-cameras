"""ffmpeg 9 checks certificates; a clip from Home Assistant must still play.

``aidot.talk`` and the speaker media player read Home Assistant's own address
with ffmpeg. That address often has a self-signed certificate, or one for
another name. ffmpeg accepted any up to 8.1 and refuses those from 9.0 on, so
the check is switched off for that address, and for no other.
"""

import datetime
import http.server
import io
import shutil
import ssl
import threading
import wave
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from custom_components.aidot import talk as talk_mod

OWN = "https://ha.example.invalid:8123"
FFMPEG = shutil.which("ffmpeg")


async def _args(hass, url) -> tuple:
    proc = MagicMock(communicate=AsyncMock(return_value=(b"pcm", None)))
    with (
        patch("custom_components.aidot.proxy.get_ffmpeg_binary", return_value="ffmpeg"),
        patch.object(
            talk_mod.asyncio, "create_subprocess_exec", AsyncMock(return_value=proc)
        ) as spawn,
    ):
        assert await talk_mod.decode_pcm_8k(hass, url) == b"pcm"
    return spawn.await_args.args


@pytest.mark.parametrize("setting", ["internal_url", "external_url"])
async def test_home_assistant_s_own_https_address_is_not_checked(hass, setting):
    hass.config.internal_url = hass.config.external_url = None
    setattr(hass.config, setting, OWN)
    args = await _args(hass, f"{OWN}/api/tts_proxy/x.mp3?authSig=y")
    at = args.index("-tls_verify")
    assert args[at + 1] == "0"
    assert at < args.index("-i"), "an option of the input"


@pytest.mark.parametrize(
    "url",
    [
        "https://media.example.invalid/chime.mp3",
        # The same name on another port, and names that only start alike.
        "https://ha.example.invalid/chime.mp3",
        "https://ha.example.invalid:8123.example.invalid/chime.mp3",
        "https://ha.example.invalid:8123@media.example.invalid/chime.mp3",
        "https://media.example.invalid/?u=https://ha.example.invalid:8123/",
        # Plain http: ffmpeg refuses the option there.
        "http://ha.example.invalid:8123/chime.mp3",
    ],
)
async def test_every_other_address_is_left_to_ffmpeg(hass, url):
    hass.config.internal_url = hass.config.external_url = OWN
    assert "-tls_verify" not in await _args(hass, url)


async def test_home_assistant_over_http_gets_no_option(hass):
    hass.config.internal_url = "http://ha.example.invalid:8123"
    args = await _args(hass, "http://ha.example.invalid:8123/chime.mp3")
    assert "-tls_verify" not in args


async def test_an_address_that_cannot_be_judged_is_checked(hass):
    with patch(
        "homeassistant.helpers.network.is_hass_url", side_effect=ValueError
    ) as judged:
        assert "-tls_verify" not in await _args(hass, f"{OWN}/x.mp3")
    judged.assert_called_once()


def _self_signed(path) -> str:
    """A certificate for another name, signed by nobody, with its key."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "other.invalid")])
    now = datetime.datetime.now(datetime.UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(1)
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=1))
        .sign(key, hashes.SHA256())
    )
    path.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
        + cert.public_bytes(serialization.Encoding.PEM)
    )
    return str(path)


@pytest.fixture
def https_clip(socket_enabled, tmp_path):
    """One second of silence on a loopback https server."""
    clip = io.BytesIO()
    with wave.open(clip, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(8000)
        out.writeframes(bytes(16000))

    class _Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Length", str(len(clip.getvalue())))
            self.end_headers()
            self.wfile.write(clip.getvalue())

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(_self_signed(tmp_path / "both.pem"))
    server.socket = context.wrap_socket(server.socket, server_side=True)
    thread = threading.Thread(target=server.serve_forever)
    thread.start()
    yield f"https://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    thread.join()
    server.server_close()


@pytest.mark.skipif(FFMPEG is None, reason="needs ffmpeg")
async def test_the_ffmpeg_here_plays_a_clip_behind_a_self_signed_certificate(
    hass, https_clip
):
    """Whatever version it is: before 9.0 it has to accept the option, from
    then on it needs it."""
    hass.config.internal_url = https_clip
    with patch("custom_components.aidot.proxy.get_ffmpeg_binary", return_value=FFMPEG):
        pcm = await talk_mod.decode_pcm_8k(hass, f"{https_clip}/clip.wav")
    assert len(pcm) == 16000
