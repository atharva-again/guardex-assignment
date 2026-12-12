"use strict";

const wall = document.querySelector("#wall");
const health = document.querySelector("#health");
const notice = document.querySelector("#notice");
const clock = document.querySelector("#clock");
const media = new URL(location.origin);
media.port = "8889";
const transport = new URLSearchParams(location.search).get("transport") || "auto";
const previewInterval = 1000 / 30;
const tiles = [];
let clockTimer;
let previewLoop = false;
let closing = false;

function updateClock() {
  clock.textContent = new Date().toISOString().slice(11, 23) + " UTC";
}
updateClock();
clockTimer = setInterval(updateClock, 100);

function loadScript(url, timeoutMs = 4500) {
  return new Promise((resolve, reject) => {
    const script = document.createElement("script");
    const finish = (error) => {
      clearTimeout(timeout);
      if (error) {
        script.remove();
        reject(new Error(`Couldn't load ${url}.`));
      } else resolve();
    };
    const timeout = setTimeout(() => finish(true), timeoutMs);
    script.src = url;
    script.onload = () => finish(false);
    script.onerror = () => finish(true);
    document.head.append(script);
  });
}

function playVideo(video) {
  video.play().catch((error) => {
    if (error.name !== "NotAllowedError") return;
    notice.hidden = false;
    notice.textContent = "Autoplay was blocked. Click here to start the feeds.";
    notice.onclick = () => {
      for (const { video } of tiles) video.play().catch(console.warn);
      notice.hidden = true;
    };
  });
}

function startPreview(tile) {
  const { video, camera } = tile;
  tile.reader?.close();
  tile.reader = undefined;
  tile.mode = "HTTP";
  tile.error = false;
  tile.lastFrame = 0;
  video.srcObject = null;
  if (tile.callback !== undefined) video.cancelVideoFrameCallback(tile.callback);
  const preview = document.createElement("canvas");
  preview.width = 320;
  preview.height = 180;
  preview.setAttribute("role", "img");
  preview.setAttribute("aria-label", `${camera.id} ${camera.area}`);
  tile.preview = preview;
  tile.context = preview.getContext("2d", { alpha: false });
  video.replaceWith(preview);
  if (!previewLoop) {
    previewLoop = true;
    pollPreviews();
  }
}

async function drawPreview(tile, jpeg, sequence) {
  tile.decoding = true;
  try {
    const image = await createImageBitmap(jpeg);
    try {
      tile.context.drawImage(image, 0, 0);
    } finally {
      image.close();
    }
    tile.sequence = sequence;
    tile.lastFrame = performance.now();
    tile.frames++;
    tile.error = false;
  } catch {
    tile.error = true;
  } finally {
    tile.decoding = false;
  }
}

async function pollPreviews() {
  while (!closing) {
    const started = performance.now();
    try {
      const response = await fetch("/previews", { signal: AbortSignal.timeout(3000) });
      if (!response.ok) throw new Error("HTTP previews unavailable.");
      const data = await response.arrayBuffer();
      const view = new DataView(data);
      let offset = 0;
      for (const tile of tiles) {
        const sequence = view.getUint32(offset);
        const length = view.getUint32(offset + 4);
        offset += 8;
        if (offset + length > data.byteLength) throw new Error("Incomplete preview packet.");
        if (tile.preview && length && sequence !== tile.sequence && !tile.decoding) {
          drawPreview(tile, new Blob([new Uint8Array(data, offset, length)], { type: "image/jpeg" }), sequence);
        }
        offset += length;
      }
    } catch {
      for (const tile of tiles) if (tile.preview) tile.error = true;
    }
    await new Promise(resolve => setTimeout(resolve, Math.max(0, previewInterval - (performance.now() - started))));
  }
}

function addCamera(camera, preferRtc) {
  const card = document.createElement("article");
  card.className = "camera";
  card.dataset.camera = camera.id;
  card.dataset.state = "connecting";
  card.dataset.search = `${camera.id} ${camera.area} ${camera.codec}`.toLowerCase();
  const video = document.createElement("video");
  video.muted = true;
  video.autoplay = true;
  video.playsInline = true;
  video.setAttribute("aria-label", `${camera.id} ${camera.area}`);
  const tag = document.createElement("div");
  tag.className = "tag";
  const title = document.createElement("strong");
  title.textContent = `${camera.id} · ${camera.area}`;
  const codec = document.createElement("span");
  codec.className = "codec";
  codec.textContent = camera.codec;
  codec.title = "Original RTSP camera codec";
  const state = document.createElement("span");
  state.className = "state";
  state.textContent = "Connecting";
  const full = document.createElement("button");
  full.type = "button";
  full.textContent = "⛶";
  full.title = "Fullscreen";
  full.setAttribute("aria-label", `Toggle fullscreen for ${camera.id}`);
  full.onclick = async () => {
    try {
      if (document.fullscreenElement) await document.exitFullscreen();
      else await card.requestFullscreen();
    } catch (error) {
      notice.hidden = false;
      notice.textContent = error.message;
    }
  };
  const archive = document.createElement("button");
  archive.type = "button";
  archive.textContent = "◷";
  archive.title = "Recordings";
  archive.setAttribute("aria-label", `Recordings for ${camera.id}`);
  archive.onclick = () => window.nvrOps.openArchive(camera.view);
  const fps = document.createElement("span");
  fps.className = "frame-rate";
  fps.title = "Frames presented by this browser per second";
  fps.textContent = "— fps";
  tag.append(title, codec, state, archive, full);
  card.append(video, fps, tag);
  card.ondblclick = event => { if (!event.target.closest("button")) full.click(); };
  wall.append(card);

  const tile = { card, video, state, camera, fps, frames: 0, lastFrame: 0, error: false, mode: "WebRTC" };
  tiles.push(tile);
  if ("requestVideoFrameCallback" in video) {
    const onFrame = (now) => {
      tile.lastFrame = now;
      tile.frames++;
      tile.callback = video.requestVideoFrameCallback(onFrame);
    };
    tile.callback = video.requestVideoFrameCallback(onFrame);
  }

  if (!preferRtc) {
    startPreview(tile);
    return;
  }
  tile.reader = new MediaMTXWebRTCReader({
    url: new URL(`/${encodeURIComponent(camera.view)}/whep`, media).href,
    onTrack: (event) => {
      video.srcObject = event.streams[0];
      tile.error = false;
      playVideo(video);
    },
    onError: () => { tile.error = true; },
  });
  if (transport === "auto") {
    tile.fallback = setTimeout(() => {
      if (!tile.lastFrame && !video.videoWidth) startPreview(tile);
    }, 8000);
  }
}

function updateHealth() {
  let live = 0;
  let changed = false;
  for (const tile of tiles) {
    const recent = tile.preview || "requestVideoFrameCallback" in tile.video
      ? tile.lastFrame > 0 && performance.now() - tile.lastFrame < 2500
      : !tile.video.paused && tile.video.readyState >= 3;
    const next = recent ? "live" : tile.error || tile.lastFrame ? "retrying" : "connecting";
    if (next === "live") live++;
    const label = { live: `Live · ${tile.mode}`, retrying: "Offline", connecting: "Connecting" }[next];
    if (tile.card.dataset.state !== next) {
      tile.card.dataset.state = next;
      changed = true;
    }
    if (tile.state.textContent !== label) tile.state.textContent = label;
  }
  const label = `${live} / ${tiles.length} live`;
  if (health.textContent !== label) health.textContent = label;
  if (changed) window.nvrOps.updateFilter();
}

function updateRates() {
  const now = performance.now();
  for (const tile of tiles) {
    const frames = tile.preview || "requestVideoFrameCallback" in tile.video
      ? tile.frames
      : (tile.video.getVideoPlaybackQuality?.().totalVideoFrames ?? 0);
    const fps = tile.fpsAt && tile.card.dataset.state === "live"
      ? Math.round((frames - tile.fpsCount) * 1000 / (now - tile.fpsAt))
      : null;
    tile.fpsAt = now;
    tile.fpsCount = frames;
    tile.fps.textContent = fps === null ? "— fps" : `${fps} fps`;
  }
}

let timer;
let rateTimer;
async function start() {
  try {
    const response = await fetch("/cameras.json");
    if (!response.ok) throw new Error("Couldn't load the camera list.");
    const cameras = await response.json();
    let preferRtc = transport !== "http";
    if (preferRtc) {
      try {
        await loadScript(new URL("/reader.js", media));
        if (typeof MediaMTXWebRTCReader !== "function") throw new Error("MediaMTX reader unavailable.");
      } catch (error) {
        if (transport === "webrtc") throw error;
        preferRtc = false;
      }
    }
    cameras.forEach(camera => addCamera(camera, preferRtc));
    window.nvrOps.register(cameras);
    updateHealth();
    updateRates();
    timer = setInterval(updateHealth, 500);
    rateTimer = setInterval(updateRates, 2000);
  } catch (error) {
    health.textContent = "Unavailable";
    notice.hidden = false;
    notice.textContent = error.message;
  }
}
start();

window.addEventListener("pagehide", (event) => {
  if (event.persisted) return;
  closing = true;
  clearInterval(timer);
  clearInterval(rateTimer);
  clearInterval(clockTimer);
  for (const { reader, video, callback, fallback } of tiles) {
    if (callback !== undefined) video.cancelVideoFrameCallback(callback);
    clearTimeout(fallback);
    reader?.close();
  }
});
