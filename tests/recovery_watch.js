// Evaluate in a foreground dashboard tab before running camera_fault.py.
// Then evaluate guardedRecovery.finish(<JSON from camera_fault.py>) in that tab.
(() => {
  window.guardedRecovery?.stop();
  const wall = [...document.querySelectorAll("#wall .camera")];
  if (wall.length !== 16 || wall.some(card => card.dataset.state !== "live" || !card.querySelector("video"))) {
    throw new Error("Start with all 16 WebRTC tiles live.");
  }
  const cameras = new Map(wall.map(card => {
    const video = card.querySelector("video");
    const sample = { video, states: [], frames: [] };
    const tick = now => {
      sample.frames.push(performance.timeOrigin + now);
      sample.callback = video.requestVideoFrameCallback(tick);
    };
    sample.callback = video.requestVideoFrameCallback(tick);
    return [card, sample];
  }));
  const observer = new MutationObserver(changes => {
    const now = Date.now();
    for (const { target } of changes) cameras.get(target).states.push([now, target.dataset.state]);
  });
  for (const card of cameras.keys()) observer.observe(card, { attributes: true, attributeFilter: ["data-state"] });
  function stop() {
    observer.disconnect();
    for (const sample of cameras.values()) sample.video.cancelVideoFrameCallback(sample.callback);
  }
  window.guardedRecovery = {
    stop,
    async finish({ camera, pid, faultMs, resumeMs }) {
      const [targetCard, target] = [...cameras].find(([card]) => card.dataset.camera === camera);
      const deadline = Date.now() + 15000;
      while (Date.now() < deadline && (targetCard.dataset.state !== "live" || !target.frames.some(at => at >= resumeMs))) {
        await new Promise(resolve => setTimeout(resolve, 100));
      }
      const finished = Date.now();
      const offline = target.states.find(([at, state]) => at >= faultMs && state === "retrying")?.[0];
      const live = target.states.find(([at, state]) => at >= resumeMs && state === "live")?.[0];
      const first = offline && target.frames.find(at => at >= Math.max(resumeMs, offline));
      const others = [...cameras].filter(([card]) => card !== targetCard).map(([card, sample]) => {
        const inWindow = sample.frames.filter(at => at >= faultMs && at <= resumeMs);
        const boundaries = [faultMs, ...inWindow, resumeMs];
        const maxGapMs = Math.round(Math.max(...boundaries.slice(1).map((at, i) => at - boundaries[i])));
        const stayedLive = !sample.states.some(([at, state]) => at >= faultMs && at <= finished && state !== "live");
        return { id: card.dataset.camera, frames: inWindow.length, maxGapMs, stayedLive };
      });
      stop();
      return {
        camera, pid,
        pauseMs: Math.round(resumeMs - faultMs),
        offlineMs: offline === undefined ? null : Math.round(offline - faultMs),
        firstFrameMs: first ? Math.round(first - resumeMs) : null,
        liveMs: live === undefined ? null : Math.round(live - resumeMs),
        otherTilesLive: others.filter(item => item.stayedLive).length,
        otherTilesWithFrames: others.filter(item => item.frames > 0).length,
        otherMaxGapMs: Math.max(...others.map(item => item.maxGapMs)),
        finalState: document.querySelector("#health").textContent,
      };
    },
  };
  return "Watching 16 WebRTC tiles";
})();
