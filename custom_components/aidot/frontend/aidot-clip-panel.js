// AiDot Cameras: plays one event clip inside the Home Assistant app.
// Opened from a motion notification at /aidot-clip/<device id>/<event uuid>,
// or for a recording on the camera's SD card at /aidot-clip/<device id>/sd-...,
// which plays while it is still being fetched where the browser itself plays HLS.
// An administrator can also delete a card recording here, through the
// aidot.delete_sd_recording service.
class AidotClipPanel extends HTMLElement {
  set hass(hass) {
    this._hass = hass;
    this._render();
  }

  set route(route) {
    this._route = route;
    this._render();
  }

  set narrow(_narrow) {}

  set panel(_panel) {}

  disconnectedCallback() {
    this._stopPendingFetch();
  }

  // Leaving while a card recording is still loading would leave the camera's
  // live view held for the rest of the fetch: stop that recording's fetch. Not
  // once it plays: somebody else may be watching it, and what was stopped is
  // all that opening it again would show for the next ten minutes.
  _stopPendingFetch() {
    const url = this._playing ? null : this._pendingStopUrl;
    this._pendingStopUrl = null;
    if (url) fetch(url, { method: "POST", keepalive: true }).catch(() => {});
  }

  // The camera entity of the AiDot device the path names: the delete service
  // targets an entity, and the path carries the AiDot device id, which is the
  // device's identifier in the registry.
  _cameraEntity(device) {
    const hass = this._hass;
    const entry = Object.values(hass.devices || {}).find((d) =>
      (d.identifiers || []).some((i) => i[0] === "aidot" && i[1] === device)
    );
    if (!entry) return null;
    const entity = Object.values(hass.entities || {}).find(
      (e) =>
        e.device_id === entry.id &&
        e.platform === "aidot" &&
        e.entity_id.startsWith("camera.")
    );
    return entity ? entity.entity_id : null;
  }

  // The service's own error, in the user's language when the frontend can
  // translate it, else the message the server sent with it.
  async _errorText(err) {
    const hass = this._hass;
    if (err && err.translation_key && err.translation_domain && hass.loadBackendTranslation) {
      try {
        const localize = await hass.loadBackendTranslation("exceptions", err.translation_domain);
        const text = localize(
          `component.${err.translation_domain}.exceptions.${err.translation_key}.message`,
          err.translation_placeholders || {}
        );
        if (text) return text;
      } catch (_e) {
        // Fall through to the server's message.
      }
    }
    return (err && (err.message || err.code)) || String(err);
  }

  _render() {
    if (!this._hass || !this._route) return;
    const parts = (this._route.path || "")
      .split("/")
      .filter((p) => p)
      .map((p) => decodeURIComponent(p));
    const key = parts.join("/");
    if (key === this._shown) return;
    this._stopPendingFetch();
    this._shown = key;
    this.innerHTML = `
      <style>
        :host, aidot-clip-panel { display: block; height: 100%; background: var(--primary-background-color); }
        .bar { display: flex; flex-wrap: wrap; align-items: center; gap: 12px; padding: 12px 16px;
               color: var(--primary-text-color); font-family: var(--paper-font-body1_-_font-family, sans-serif); }
        .bar button { font: inherit; padding: 6px 12px; border-radius: 8px;
                      border: 1px solid var(--divider-color); background: var(--card-background-color);
                      color: var(--primary-text-color); }
        .bar button.danger { border-color: var(--error-color, #db4437); color: var(--error-color, #db4437); }
        .bar button.danger.solid { background: var(--error-color, #db4437); color: #fff; }
        .bar button:disabled { opacity: 0.5; }
        .bar a.button { font: inherit; padding: 6px 12px; border-radius: 8px; text-decoration: none;
                        border: 1px solid var(--divider-color); background: var(--card-background-color);
                        color: var(--primary-text-color); }
        .bar.confirm { padding-top: 0; }
        aidot-clip-panel [hidden] { display: none !important; }
        .bar .error { color: var(--error-color, #db4437); }
        video { display: block; width: 100%; max-height: calc(100vh - 80px); background: #000; }
      </style>
      <div class="bar"><button id="back">Back</button><span id="status">Loading the clip...</span>
        <button id="stop" hidden>Stop fetching</button>
        <a id="download" class="button" hidden download
           title="An H.264 MP4, which plays on any phone, computer or player">Download</a>
        <button id="delete" class="danger" hidden>Delete from card</button></div>
      <div class="bar confirm" id="confirm" hidden>
        <span>Delete this recording from the camera's SD card? This cannot be undone.</span>
        <button id="confirm-delete" class="danger solid">Delete permanently</button>
        <button id="cancel-delete">Cancel</button></div>
      <div class="bar confirm" id="delete-error" role="alert" hidden><span class="error"></span></div>
      <video id="video" controls playsinline></video>`;
    this.querySelector("#back").addEventListener("click", () => {
      if (history.length > 1) history.back();
      else location.assign("/");
    });
    const status = this.querySelector("#status");
    if (parts.length !== 2) {
      status.textContent = "This link does not name a clip.";
      return;
    }
    const [device, event] = parts;
    const fromCard = event.startsWith("sd-");
    // Set once the recording is deleted: nothing may then load or relabel it.
    const view = { deleted: false };
    if (fromCard) this._offerDelete(device, event, view);
    const video = this.querySelector("#video");
    const stop = this.querySelector("#stop");
    // Still the clip this page shows: an answer can come a minute later.
    const here = () => !view.deleted && this._shown === key && this.isConnected;
    // Where a clip is played from: { url, mime_type }. With "/mp4" a card
    // recording is always its finished MP4. Without, one that is not cached is
    // an HLS playlist, which plays while it is fetched. This page has no HLS
    // player of its own and Home Assistant's cannot be counted on to be loaded
    // here, so it asks for that only where the browser says it plays HLS.
    const resolve = (form) =>
      this._hass.callWS({
        type: "media_source/resolve_media",
        media_content_id: `media-source://aidot/${device}/${event}${form}`,
      });
    const failed = (err) => {
      if (!here()) return;
      this._pendingStopUrl = null;
      stop.hidden = true;
      status.textContent = `Could not load the clip: ${err && (err.message || err.code) ? err.message || err.code : err}`;
    };
    let playUrl = "";
    let playlist = false;
    // The recording is all there: nothing is left to stop, and it can be saved.
    const fetched = (url) => {
      if (!here()) return;
      this._pendingStopUrl = null;
      stop.hidden = true;
      this._offerDownload(url, view);
    };
    const play = async (res) => {
      if (!here()) return;
      playUrl = res.url;
      const url = this._hass.hassUrl(res.url);
      playlist = res.mime_type === "application/x-mpegURL";
      if (fromCard) {
        // A first play fetches the recording off the card, which takes about
        // as long as the clip and holds the camera's live view; a replay is
        // served from the cache at once. The panel cannot tell which, so it
        // says what a wait means rather than claiming a fetch is running.
        status.textContent = playlist
          ? "Fetching the recording from the camera's SD card. It starts as soon as there is something to play; the live view is paused meanwhile."
          : "Loading the recording. If it has not been played before, it is fetched from the camera's SD card first - about as long as the clip - and the live view is paused meanwhile.";
        // The play URL's own signature authorises the stop, for this
        // recording only.
        this._pendingStopUrl = url;
        this._playing = false;
        stop.hidden = false;
      } else {
        // The clip is converted for the phone on first play, which can take
        // 10-20 s on a small box: say so until the player has data.
        status.textContent = "Preparing the clip...";
      }
      if (playlist) {
        // Answered once there is something to play, or with why there is not,
        // which the video element would not say.
        const answer = await fetch(url);
        if (!answer.ok) throw new Error((await answer.text()) || answer.status);
        if (!here()) return;
      }
      video.src = url;
      const playing = video.play();
      if (playing && playing.catch) playing.catch(() => {});
    };
    stop.addEventListener("click", () => {
      if (stop.disabled || !this._pendingStopUrl) return;
      stop.disabled = true;
      fetch(this._pendingStopUrl, { method: "POST" })
        .then((r) => {
          if (r.ok) {
            this._pendingStopUrl = null;
            status.textContent = "Stopped - playing what was fetched...";
          } else if (r.status === 409) {
            this._pendingStopUrl = null;
            stop.hidden = true;
            status.textContent = "Nothing is being fetched for this recording.";
          } else {
            stop.disabled = false;
            status.textContent = `Could not stop the fetch (${r.status}).`;
          }
        })
        .catch(() => { stop.disabled = false; });
    });
    // A playlist has no length until its last part is in it.
    const whole = () => {
      if (!here() || !playlist || !Number.isFinite(video.duration)) return;
      video.removeEventListener("durationchange", whole);
      status.textContent = "Recording";
      resolve("/mp4").then((res) => fetched(res.url)).catch(() => { stop.hidden = true; });
    };
    video.addEventListener("loadeddata", () => {
      if (!here()) return;
      this._playing = true;
      if (playlist) {
        status.textContent = "Recording - the rest is still being fetched from the card.";
        whole();
        return;
      }
      status.textContent = "Recording";
      // The play is whatever this device decodes fastest (HEVC on an
      // Apple device); the download is always the H.264 MP4, so the file
      // opens wherever it ends up. Offered once the clip has played: a
      // card recording is then cached, and a download never fetches one
      // from the card (an expired one answers 409 - play it again).
      fetched(playUrl);
    });
    video.addEventListener("durationchange", whole);
    video.addEventListener("error", () => {
      if (!here() || !video.getAttribute("src")) return;
      if (playlist) {
        // It said it plays HLS and does not play this: the file, then.
        playlist = false;
        resolve("/mp4").then(play).catch(failed);
        return;
      }
      this._pendingStopUrl = null;
      stop.hidden = true;
      // A cloud clip this device could not play may still download: the
      // download is the H.264 file, made separately. A card recording
      // that failed here was never fetched, and a download never fetches.
      if (!fromCard) this._offerDownload(playUrl, view);
      status.textContent = fromCard
        ? "The recording could not be fetched from the card. The camera may be offline or busy - try again."
        : "The clip could not be played. It may not be uploaded yet - try again in a minute.";
    });
    const hls = video.canPlayType("application/vnd.apple.mpegurl") !== "";
    resolve(fromCard && !hls ? "/mp4" : "").then(play).catch(failed);
  }

  // The Download control. The link is a real one (dl=1: always the H.264
  // MP4, as an attachment), but a click fetches it here instead, so the page
  // can say what is happening - an Apple device played the HEVC copy, so the
  // first download waits for a transcode - and show the server's words when
  // there is nothing to save (not uploaded yet, no longer cached), instead of
  // the browser saving that text as a file. The clip is short, so holding it
  // in memory once is fine.
  _offerDownload(playUrl, view) {
    const download = this.querySelector("#download");
    if (!download || !download.hidden) return;
    const status = this.querySelector("#status");
    const url = `${this._hass.hassUrl(playUrl)}&dl=1`;
    download.href = url;
    download.hidden = false;
    let busy = false;
    download.addEventListener("click", (ev) => {
      ev.preventDefault();
      if (busy || view.deleted) return;
      busy = true;
      download.setAttribute("aria-disabled", "true");
      const before = status.textContent;
      status.textContent = "Preparing the download (an MP4 that plays on any device). The first one can take a little while...";
      fetch(url)
        .then(async (r) => {
          if (!r.ok) {
            const text = (await r.text().catch(() => "")).trim();
            throw new Error(text || `the server answered ${r.status}`);
          }
          const disposition = r.headers.get("Content-Disposition") || "";
          const m = /filename="([A-Za-z0-9_.-]+)"/.exec(disposition);
          const blob = await r.blob();
          const objectUrl = URL.createObjectURL(blob);
          const a = document.createElement("a");
          a.href = objectUrl;
          a.download = m ? m[1] : "clip.mp4";
          document.body.appendChild(a);
          a.click();
          a.remove();
          setTimeout(() => URL.revokeObjectURL(objectUrl), 60000);
          status.textContent = before;
        })
        .catch((err) => {
          status.textContent = `Could not download the clip: ${err && err.message ? err.message : err}`;
        })
        .finally(() => {
          busy = false;
          download.removeAttribute("aria-disabled");
        });
    });
  }

  // The delete control of a card recording: a destructive button, then a
  // confirmation, then the aidot.delete_sd_recording service with the key the
  // path already carries. Cloud clips never get here. Shown to administrators
  // only; the service applies its own check to whoever calls it.
  _offerDelete(device, key, view) {
    const hass = this._hass;
    if (!hass.user || !hass.user.is_admin) return;
    const shown = this._shown;
    const current = () => this._shown === shown && this.isConnected;
    const button = this.querySelector("#delete");
    const confirm = this.querySelector("#confirm");
    const confirmButton = this.querySelector("#confirm-delete");
    const cancel = this.querySelector("#cancel-delete");
    const errorRow = this.querySelector("#delete-error");
    const showError = (text) => {
      errorRow.querySelector("span").textContent = text;
      errorRow.hidden = !text;
    };
    button.hidden = false;
    button.addEventListener("click", () => {
      showError("");
      confirm.hidden = false;
      button.disabled = true;
    });
    cancel.addEventListener("click", () => {
      confirm.hidden = true;
      button.disabled = false;
    });
    confirmButton.addEventListener("click", () => {
      if (confirmButton.disabled) return;
      const entityId = this._cameraEntity(device);
      if (!entityId) {
        confirm.hidden = true;
        button.disabled = false;
        showError("Could not delete: this camera has no enabled camera entity in Home Assistant.");
        return;
      }
      confirmButton.disabled = true;
      cancel.disabled = true;
      // Through the websocket rather than hass.callService, which would also
      // raise its own toast for an error this panel shows itself.
      hass
        .callWS({
          type: "call_service",
          domain: "aidot",
          service: "delete_sd_recording",
          service_data: { key },
          target: { entity_id: entityId },
        })
        .then(() => {
          if (!current()) return;
          view.deleted = true;
          this._pendingStopUrl = null;
          const video = this.querySelector("#video");
          video.pause();
          video.removeAttribute("src");
          video.load();
          video.hidden = true;
          confirm.hidden = true;
          button.hidden = true;
          this.querySelector("#stop").hidden = true;
          this.querySelector("#status").textContent =
            "Deleted from the camera's SD card.";
        })
        .catch(async (err) => {
          const text = await this._errorText(err);
          if (!current()) return;
          confirmButton.disabled = false;
          cancel.disabled = false;
          confirm.hidden = true;
          button.disabled = false;
          showError(`Could not delete the recording: ${text}`);
        });
    });
  }
}

if (!customElements.get("aidot-clip-panel")) {
  customElements.define("aidot-clip-panel", AidotClipPanel);
}
