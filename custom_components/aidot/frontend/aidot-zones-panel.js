// AiDot Cameras: draws a camera's privacy and detection zones on its picture.
// Opened from the camera's device page at /aidot-zones/<device id>. Reads and
// saves through the aidot.get_zones, aidot.set_privacy_zones and
// aidot.set_detection_zones actions. Zones are in whole per cent of the picture,
// which is as fine as the camera keeps them.
const MIN_SIZE = 5;
const KINDS = {
  privacy: {
    title: "Privacy zones",
    help: "The camera blacks these parts out, in the live view and in what it records.",
    empty: "No privacy zones: the whole picture is shown.",
  },
  detection: {
    title: "Detection zones",
    help: "The camera looks for people, pets and vehicles only in these parts of the picture.",
    empty: "No detection zones: the camera watches the whole picture.",
  },
};

class AidotZonesPanel extends HTMLElement {
  set hass(hass) {
    this._hass = hass;
    this._start();
  }

  set route(route) {
    this._route = route;
    this._start();
  }

  set narrow(_narrow) {}

  set panel(_panel) {}

  // The camera entity of the AiDot device the path names.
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

  _start() {
    // The registries can come after the first hass, on a page that is reloaded.
    if (!this._hass || !this._route || !this._hass.devices || !this._hass.entities) return;
    const device = decodeURIComponent((this._route.path || "").split("/").filter((p) => p)[0] || "");
    if (device === this._device) return;
    this._device = device;
    this._entity = this._cameraEntity(device);
    this._kind = "privacy";
    this._zones = { privacy: null, detection: null };
    this._kept = {};
    this._max = 4;
    this._selected = -1;
    this._changed = { privacy: false, detection: false };
    // Kinds whose last save failed: what the camera has is not known, so it can
    // be saved again without a change.
    this._unsaved = { privacy: false, detection: false };
    this._busy = false;
    this._build();
    if (!this._entity) {
      this._say("This link does not name one of your AiDot cameras.", true);
      this._draw();
      return;
    }
    this._load();
  }

  _build() {
    this.innerHTML = `
      <style>
        aidot-zones-panel { display: block; min-height: 100%; background: var(--primary-background-color);
          color: var(--primary-text-color); font-family: var(--paper-font-body1_-_font-family, sans-serif); }
        aidot-zones-panel [hidden] { display: none !important; }
        aidot-zones-panel .page { max-width: 1100px; margin: 0 auto; padding: 12px 16px 32px; }
        aidot-zones-panel .bar { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; margin: 8px 0; }
        aidot-zones-panel h1 { font-size: 20px; font-weight: 500; margin: 0; }
        aidot-zones-panel button { font: inherit; padding: 8px 14px; border-radius: 8px; cursor: pointer;
          border: 1px solid var(--divider-color); background: var(--card-background-color); color: var(--primary-text-color); }
        aidot-zones-panel button[aria-pressed="true"], aidot-zones-panel button.main {
          background: var(--primary-color); border-color: var(--primary-color); color: var(--text-primary-color, #fff); }
        aidot-zones-panel button:disabled { opacity: 0.5; cursor: default; }
        aidot-zones-panel .stage { position: relative; background: #222; touch-action: none; user-select: none;
          -webkit-user-select: none; overflow: hidden; border-radius: 8px; aspect-ratio: 16 / 9; cursor: crosshair; }
        aidot-zones-panel .stage.loaded { aspect-ratio: auto; }
        aidot-zones-panel .stage img { display: block; width: 100%; pointer-events: none; }
        aidot-zones-panel .zone { position: absolute; box-sizing: border-box; border: 2px solid #fff; cursor: move;
          background: rgba(33, 150, 243, 0.3); }
        aidot-zones-panel .privacy .zone { background: rgba(0, 0, 0, 0.7); }
        aidot-zones-panel .zone:focus-visible, aidot-zones-panel .zone.selected { border-color: #ff9800; outline: none; z-index: 1; }
        aidot-zones-panel .zone span { position: absolute; left: 6px; top: 4px; color: #fff; font-size: 13px;
          text-shadow: 0 0 3px #000; }
        aidot-zones-panel .grip { position: absolute; width: 28px; height: 28px; margin: -14px; }
        aidot-zones-panel .grip::after { content: ""; position: absolute; inset: 8px; border-radius: 50%;
          background: #ff9800; border: 1px solid #fff; }
        aidot-zones-panel #status { min-height: 1.4em; }
        aidot-zones-panel #status.error { color: var(--error-color, #db4437); }
        aidot-zones-panel .hint { color: var(--secondary-text-color); margin: 6px 0; }
      </style>
      <div class="page">
        <div class="bar"><button id="back">Back</button><h1 id="name"></h1></div>
        <div class="bar" id="kinds"></div>
        <div class="stage" id="stage"><img id="picture" alt="The camera's latest picture" hidden></div>
        <!-- Below the picture: text above it that changes would move it under a drag. -->
        <p class="hint" id="help"></p>
        <p class="hint">Drag on the picture to draw a zone. Drag a zone to move it, or a corner to resize it.</p>
        <div class="bar">
          <button id="add">Add zone</button>
          <button id="delete">Delete zone</button>
          <button id="save" class="main">Save</button>
          <button id="reload">Undo changes</button>
        </div>
        <div id="status" role="status"></div>
      </div>`;
    const $ = (id) => this.querySelector("#" + id);
    this._el = Object.fromEntries(
      ["name", "kinds", "help", "stage", "picture", "add", "delete", "save", "reload", "status"].map((id) => [id, $(id)])
    );
    const state = this._entity && this._hass.states[this._entity];
    this._el.name.textContent = (state && state.attributes.friendly_name) || "Camera zones";
    for (const kind of Object.keys(KINDS)) {
      const button = document.createElement("button");
      button.dataset.kind = kind;
      button.textContent = KINDS[kind].title;
      button.addEventListener("click", () => {
        this._kind = kind;
        this._selected = -1;
        this._draw();
      });
      this._el.kinds.append(button);
    }
    $("back").addEventListener("click", () => {
      if (history.length > 1) history.back();
      else location.assign("/");
    });
    this._el.add.addEventListener("click", () => {
      // Each a little lower, so that a second one does not hide the first.
      const at = 25 + 8 * ((this._zones[this._kind] || []).length % 4);
      this._add({ left: at, top: at, right: at + 30, bottom: at + 30 });
    });
    this._el.delete.addEventListener("click", () => this._delete());
    this._el.save.addEventListener("click", () => this._save());
    this._el.reload.addEventListener("click", () => this._undo());
    this._el.picture.addEventListener("load", () => {
      this._el.picture.hidden = false;
      this._el.stage.classList.add("loaded");
    });
    this._el.stage.addEventListener("pointerdown", (ev) => this._grab(ev));
    if (state && state.attributes.entity_picture) {
      this._el.picture.src = this._hass.hassUrl(state.attributes.entity_picture);
    }
  }

  _say(text, error) {
    this._el.status.textContent = text;
    this._el.status.classList.toggle("error", !!error);
  }

  _touch() {
    this._changed[this._kind] = true;
    this._say("Not saved yet.");
    this._draw();
  }

  _call(service, data, returnResponse) {
    return this._hass.callWS({
      type: "call_service",
      domain: "aidot",
      service,
      service_data: data,
      target: { entity_id: this._entity },
      return_response: returnResponse,
    });
  }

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

  async _load() {
    const device = this._device;
    this._busy = true;
    this._say("Asking the camera for its zones. A battery camera is woken for this, which takes a moment.");
    this._draw();
    try {
      const answer = await this._call("get_zones", {}, true);
      if (this._device !== device) return;
      const zones = answer.response[this._entity];
      this._zones = { privacy: zones.privacy_zones, detection: zones.detection_zones };
      this._max = zones.max_zones;
      Object.keys(KINDS).forEach((kind) => this._keep(kind));
      this._selected = -1;
      this._say("");
    } catch (err) {
      if (this._device !== device) return;
      this._say(await this._errorText(err), true);
    }
    this._busy = false;
    this._draw();
  }

  // Back to what was read or saved last, without asking the camera again: each
  // time it is asked, it uncovers its privacy zones for a moment. Asked only
  // when it has not answered yet.
  _undo() {
    if (!this._zones[this._kind]) {
      this._load();
      return;
    }
    this._zones[this._kind] = this._kept[this._kind].map((z) => ({ ...z }));
    this._changed[this._kind] = false;
    this._selected = -1;
    this._say("");
    this._draw();
  }

  _keep(kind) {
    this._kept[kind] = this._zones[kind].map((z) => ({ ...z }));
    this._changed[kind] = false;
    this._unsaved[kind] = false;
  }

  async _save() {
    const kind = this._kind;
    const zones = this._zones[kind];
    this._busy = true;
    this._say("Saving...");
    this._draw();
    try {
      await this._call(`set_${kind}_zones`, { zones }, false);
      this._keep(kind);
      this._say("Saved.");
    } catch (err) {
      this._unsaved[kind] = true;
      this._say(await this._errorText(err), true);
    }
    this._busy = false;
    this._draw();
  }

  _add(zone) {
    const zones = this._zones[this._kind];
    if (!zones || this._busy) return -1;
    if (zones.length >= this._max) {
      this._say(`The camera keeps at most ${this._max} zones.`, true);
      return -1;
    }
    zones.push(zone);
    this._selected = zones.length - 1;
    this._touch();
    return this._selected;
  }

  _delete() {
    const zones = this._zones[this._kind];
    if (!zones || this._selected < 0 || this._busy) return;
    zones.splice(this._selected, 1);
    this._selected = -1;
    this._touch();
  }

  // Where a pointer is on the picture, in whole per cent.
  _at(ev) {
    const box = this._el.stage.getBoundingClientRect();
    const part = (v, from, size) => Math.round(Math.min(Math.max((v - from) / size, 0), 1) * 100);
    return { x: part(ev.clientX, box.left, box.width), y: part(ev.clientY, box.top, box.height) };
  }

  _grab(ev) {
    const zones = this._zones[this._kind];
    if (!zones || this._busy || ev.button) return;
    ev.preventDefault();
    const from = this._at(ev);
    const holder = ev.target.closest(".zone");
    const corner = ev.target.dataset.corner;
    let index = holder ? Number(holder.dataset.index) : -1;
    const start = index >= 0 ? { ...zones[index] } : null;
    if (index >= 0 && index !== this._selected) {
      this._selected = index;
      this._draw();
    }
    const move = (e) => {
      const to = this._at(e);
      if (index < 0) {
        // A new zone, once it is big enough to be meant.
        const zone = this._between(from, to);
        if (zone.right - zone.left < MIN_SIZE || zone.bottom - zone.top < MIN_SIZE) return;
        index = this._add(zone);
        if (index < 0) end();
        return;
      }
      if (!start) zones[index] = this._sized(from, to);
      else if (corner) zones[index] = this._sized(
        { x: corner.includes("w") ? start.right : start.left, y: corner.includes("n") ? start.bottom : start.top },
        to
      );
      else {
        const dx = Math.min(Math.max(to.x - from.x, -start.left), 100 - start.right);
        const dy = Math.min(Math.max(to.y - from.y, -start.top), 100 - start.bottom);
        zones[index] = { left: start.left + dx, right: start.right + dx, top: start.top + dy, bottom: start.bottom + dy };
      }
      this._touch();
    };
    const end = () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", end);
      window.removeEventListener("pointercancel", end);
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", end);
    window.addEventListener("pointercancel", end);
  }

  _between(a, b) {
    return { left: Math.min(a.x, b.x), top: Math.min(a.y, b.y), right: Math.max(a.x, b.x), bottom: Math.max(a.y, b.y) };
  }

  // The zone between a fixed corner and the pointer, never thinner than MIN_SIZE.
  _sized(fixed, to) {
    const side = (f, t) => {
      if (Math.abs(t - f) >= MIN_SIZE) return t;
      const wanted = t < f ? f - MIN_SIZE : f + MIN_SIZE;
      return wanted > 100 ? f - MIN_SIZE : wanted < 0 ? f + MIN_SIZE : wanted;
    };
    return this._between(fixed, { x: side(fixed.x, to.x), y: side(fixed.y, to.y) });
  }

  _draw() {
    const el = this._el;
    const zones = this._zones[this._kind];
    const ready = !!zones && !this._busy;
    for (const button of el.kinds.children) {
      button.setAttribute("aria-pressed", String(button.dataset.kind === this._kind));
      button.disabled = this._busy;
    }
    el.help.textContent = KINDS[this._kind].help + (zones && !zones.length ? " " + KINDS[this._kind].empty : "");
    el.stage.classList.toggle("privacy", this._kind === "privacy");
    el.add.disabled = !ready || zones.length >= this._max;
    el.delete.disabled = !ready || this._selected < 0;
    el.save.disabled = !ready || !(this._changed[this._kind] || this._unsaved[this._kind]);
    el.reload.disabled = this._busy || !this._entity || (!!zones && !this._changed[this._kind]);
    el.reload.textContent = zones || this._busy ? "Undo changes" : "Ask again";
    for (const old of el.stage.querySelectorAll(".zone")) old.remove();
    (zones || []).forEach((zone, index) => {
      const box = document.createElement("div");
      box.className = "zone" + (index === this._selected ? " selected" : "");
      box.dataset.index = String(index);
      box.style.left = zone.left + "%";
      box.style.top = zone.top + "%";
      box.style.width = zone.right - zone.left + "%";
      box.style.height = zone.bottom - zone.top + "%";
      const label = document.createElement("span");
      label.textContent = `Zone ${index + 1}`;
      box.append(label);
      if (index === this._selected) {
        for (const corner of ["nw", "ne", "sw", "se"]) {
          const grip = document.createElement("div");
          grip.className = "grip";
          grip.dataset.corner = corner;
          grip.style[corner.includes("n") ? "top" : "bottom"] = "0";
          grip.style[corner.includes("w") ? "left" : "right"] = "0";
          grip.style.cursor = corner === "nw" || corner === "se" ? "nwse-resize" : "nesw-resize";
          box.append(grip);
        }
      }
      el.stage.append(box);
    });
  }
}

if (!customElements.get("aidot-zones-panel")) {
  customElements.define("aidot-zones-panel", AidotZonesPanel);
}
