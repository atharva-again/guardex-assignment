"use strict";

window.nvrOps = (() => {
  const $ = id => document.getElementById(id);
  const dialog = $("archive");
  const camera = $("archive-camera");
  const periods = $("archive-span");
  const offset = $("archive-offset");
  const length = $("archive-length");
  const video = $("archive-video");
  const message = $("archive-status");
  const play = $("archive-play");
  const download = $("archive-download");
  const find = $("find");
  const filter = $("status-filter");
  const matches = $("matches");
  const transportSelect = $("transport");
  let cameras = [];
  let spans = [];
  let request;
  let statsTimer;
  let recording = true;
  let savedFocus;
  const timestamp = value => new Date(value).toISOString().slice(0, 19).replace("T", " ") + " UTC";

  const currentMode = new URLSearchParams(location.search).get("transport");
  transportSelect.value = ["webrtc", "http"].includes(currentMode) ? currentMode : "auto";
  transportSelect.onchange = () => {
    const target = new URL(location.href);
    if (transportSelect.value === "auto") target.searchParams.delete("transport");
    else target.searchParams.set("transport", transportSelect.value);
    location.assign(target.href);
  };

  function updateFilter() {
    const query = find.value.trim().toLowerCase();
    let count = 0;
    for (const card of document.querySelectorAll(".camera")) {
      const match = card.dataset.search.includes(query) && (!filter.value || card.dataset.state === filter.value);
      card.classList.toggle("is-dimmed", !match);
      if (match) count++;
    }
    matches.hidden = !query && !filter.value;
    if (!matches.hidden) matches.textContent = `${count} matching`;
  }
  find.oninput = filter.onchange = updateFilter;

  function updateRange(reset = false) {
    const span = spans[Number(periods.value)];
    const enabled = !!span && span.duration >= 1;
    play.disabled = offset.disabled = !enabled;
    download.hidden = !enabled;
    if (!enabled) {
      $("archive-time").textContent = "";
      download.removeAttribute("href");
      return;
    }
    offset.max = Math.max(0, Math.floor(span.duration) - Number(length.value));
    if (reset) offset.value = offset.max;
    const seconds = Number(offset.value);
    // MediaMTX timestamps can have microsecond precision. Keep the exact
    // segment boundary at offset zero instead of rounding before its start.
    const start = seconds ? new Date(Date.parse(span.start) + seconds * 1000).toISOString() : span.start;
    const duration = Math.min(Number(length.value), Math.floor(span.duration) - seconds);
    $("archive-time").textContent = `${timestamp(start)} · ${duration}s`;
    const query = new URLSearchParams({ path: camera.value, start, duration });
    download.href = `/api/recordings/download?${query}`;
    play.onclick = () => {
      video.src = `/api/recordings/play?${query}`;
      video.play().catch(error => {
        if (error.name !== "AbortError") message.textContent = "Playback didn't start. Try the player controls or download the clip.";
      });
    };
  }

  function stopPlayback() {
    video.pause();
    video.removeAttribute("src");
    video.load();
  }

  async function loadArchive({ keepPlayback = false } = {}) {
    request?.abort();
    request = new AbortController();
    const { signal } = request;
    if (!keepPlayback) stopPlayback();
    periods.replaceChildren();
    spans = [];
    updateRange();
    if (!recording || !camera.value) {
      message.textContent = recording ? "Waiting for cameras…" : "Recording is disabled on this server.";
      return;
    }
    message.textContent = "Loading available recording periods…";
    try {
      const response = await fetch(`/api/recordings/list?${new URLSearchParams({ path: camera.value })}`, { signal });
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || "Couldn't load recordings.");
      if (signal.aborted) return;
      spans = result.filter(span => span.duration >= 1 && Number.isFinite(Date.parse(span.start))).reverse();
      periods.replaceChildren(...spans.map((span, i) => new Option(
        `${timestamp(span.start)} · ${Math.floor(span.duration)}s`, String(i))));
      const fullLength = spans.findIndex(span => span.duration >= Number(length.value));
      if (fullLength >= 0) periods.selectedIndex = fullLength;
      message.textContent = spans.length
        ? `${spans.length} recording period${spans.length === 1 ? "" : "s"} available.`
        : "No footage yet for this camera. Wait a few seconds and refresh.";
      updateRange(true);
    } catch (error) {
      if (!signal.aborted) message.textContent = error.message;
    }
  }

  function openArchive(view) {
    if (!cameras.length) return;
    if (!dialog.open) {
      savedFocus = document.activeElement;
      dialog.showModal();
    }
    if (view) camera.value = view;
    loadArchive();
  }
  $("open-archive").onclick = () => openArchive();
  $("archive-refresh").onclick = () => loadArchive({ keepPlayback: true });
  camera.onchange = () => loadArchive();
  periods.onchange = () => updateRange(true);
  offset.oninput = () => updateRange();
  length.onchange = () => updateRange();
  video.onerror = () => { message.textContent = "This recording couldn't be played. Try refreshing the archive."; };
  dialog.onclose = () => {
    request?.abort();
    stopPlayback();
    savedFocus?.focus();
  };

  async function updateStats() {
    try {
      const response = await fetch("/api/stats", { signal: AbortSignal.timeout(2500) });
      if (!response.ok) throw new Error("Status unavailable");
      const stats = await response.json();
      $("cpu").textContent = `CPU ${stats.cpu === null ? "—" : `${stats.cpu}%`}`;
      $("ram").textContent = `RAM ${stats.memory}%`;
      $("gpu").textContent = stats.gpu !== null ? `GPU ${stats.gpu}%`
        : stats.gpuDevice ? "GPU meter unavailable" : "No GPU encoder device";
      $("encoder").textContent = stats.hardwareEncoders
        ? `VA-API ${stats.hardwareEncoders} · SW ${stats.softwareEncoders}` : "Software encoding";
      $("record-state").textContent = stats.recording
        ? `Archive on · ${(stats.archiveBytes / 1_048_576).toFixed(0)} MiB` : "Archive off";
      $("record-state").classList.toggle("recording", stats.recording);
      recording = stats.recording;
    } catch {
      $("cpu").textContent = "CPU —";
      $("record-state").textContent = "Status unavailable";
      $("record-state").classList.remove("recording");
    }
  }

  window.addEventListener("keydown", event => {
    if (dialog.open || event.ctrlKey || event.metaKey || event.altKey ||
        event.target.closest("input, select, textarea, button, [contenteditable]")) return;
    if (event.key === "/") { event.preventDefault(); find.focus(); }
    if (event.key.toLowerCase() === "r" && !document.fullscreenElement) openArchive();
  });

  window.addEventListener("pagehide", event => {
    if (!event.persisted) { clearInterval(statsTimer); request?.abort(); stopPlayback(); }
  });

  return {
    register(list) {
      cameras = list;
      camera.replaceChildren(...list.map(c => new Option(`${c.id} · ${c.area}`, c.view)));
      updateFilter();
      updateStats();
      statsTimer = setInterval(updateStats, 3000);
    },
    openArchive, updateFilter,
  };
})();
