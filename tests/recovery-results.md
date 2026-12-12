# CAM-08 outage and recovery test

**Run:** 12 December 2026, approximately 18:32 UTC. Fedora VM, Chrome on the same VM, one WebRTC wall open via the VM's tailnet address, all 16 prerecorded feeds live, recording enabled, and software encoding. The observer did not reload the dashboard between trials.

| Trial | Publisher paused | Pause → Offline | Resume → first displayed frame | Resume → Live badge | Other cameras stayed Live and kept presenting frames | Largest frame gap on the other cameras during pause |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 8.000 s | 3.355 s | 33 ms | 334 ms | 15/15 | 267 ms |
| 2 | 8.000 s | 2.565 s | 95 ms | 563 ms | 15/15 | 217 ms |
| 3 | 8.002 s | 2.884 s | 245 ms | 381 ms | 15/15 | 167 ms |
| Median | 8.000 s | **2.884 s** | **95 ms** | **381 ms** | **15/15** | **217 ms** |

All three trials ended with **16/16 Live**. The UI deliberately waits for 2.5 seconds without a frame before marking a tile Offline, and rechecks status every 0.5 seconds. The test checked the first compositor frame callback after resume separately from the status badge. The other 15 tiles never entered an offline state and kept displaying frames; this is not a claim of zero frame drops.

## Reproduce

1. Use a foreground Chrome tab on the VM, with all 16 tiles playing over WebRTC. For accurate absolute timing, run the browser and fault injector on the same clock.
2. Evaluate [`recovery_watch.js`](recovery_watch.js) in the dashboard tab's developer console. It installs a frame and status observer.
3. From the project directory on the VM, run:

   ```sh
   podman exec -i guardex-nvr-cameras python - 8 --hold 8 < tests/camera_fault.py
   ```

4. Pass the emitted JSON to `guardedRecovery.finish(...)` in the same tab. Repeat steps 2–4 after all tiles are live again.

The injector sends `SIGSTOP` and then `SIGCONT` to the original H.265 `cam-08` publisher only, not its H.264 viewing copy. This simulates a short camera stream stall and measures recovery from that stall. It does **not** measure a hard process crash, a longer network outage, or a MediaMTX restart.
