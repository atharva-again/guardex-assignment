# Guardex Mini NVR

A local-only 4×4 live camera wall: 16 simulated RTSP cameras (eight H.264 and eight H.265), a MediaMTX server, and a browser dashboard. No Docker, Compose provider, GPU, or host FFmpeg required.

## Run

Requirements: Linux, Podman, and a current Chromium-based browser. Python 3 and `curl` are needed to fetch all 16 clips. The initial container build and asset download require network access.

```sh
bash fetch-clips.sh     # fetch 16 different videos; missing files use labeled test patterns
bash nvr.sh up
```

Open **http://127.0.0.1:8080/** in a browser on the same machine. Allow about 30 seconds for the first startup step (the clips are normalized before the dashboard starts accepting connections), then wait for `16 / 16 live`. If viewing through a tunnel that forwards only the dashboard port, use the same URL with **`?transport=http`** to skip the WebRTC connection attempt. Use `bash nvr.sh up 2` instead for a quick H.264/H.265 smoke test.

```sh
bash nvr.sh status
bash nvr.sh logs cameras
bash nvr.sh logs media
bash nvr.sh down
```

Run `down` before changing the camera count or restarting with freshly downloaded clips. For WebRTC, UDP `8189` and TCP `8889` (signaling) must both reach the browser. When these ports aren't reachable, the dashboard falls back to **320×180 live JPEG previews**, targeting **30 fps** over the dashboard's HTTP connection. That fallback needs only port `8080`; it was verified with all 16 tiles. WebRTC is smoother and is recommended when reachable. Other published ports are `8554` for RTSP and `9998` for metrics. All bind to loopback. This is a single-host demo, not a secured LAN/internet deployment.

### View from another device on your tailnet

On a VM already connected to Tailscale, stop any running NVR first and start with `NVR_TAILNET=1 bash nvr.sh up`. Open the printed **Tailnet WebRTC** URL from a device on the same tailnet. This additionally binds `8080/TCP`, `8889/TCP`, and `8189/UDP` on the VM's Tailscale IPv4 address and advertises that address to WebRTC. Tailnet access rules must allow those ports. RTSP and metrics remain loopback-only, and no public listener or Tailscale Funnel is configured.

## Architecture

```text
Video files / FFmpeg test patterns
  └─ 16 paced FFmpeg publishers; camera ID + UTC timestamp
       └─ RTSP → MediaMTX cam-01 … cam-16
            ├─ Odd cameras: H.264 ───────────────────────────┐
            └─ Even cameras: H.265                          │
                 └─ FFmpeg reads H.265 from MediaMTX         │
                      └─ H.264 → MediaMTX cam-NN-view ───────┤
                                                            └─ WebRTC (WHEP) → 16 browser video elements
```

- Camera feeds are video-only at **480×270, targeting 30 fps** for the RTSP publishers and H.264 viewing copies. H.264 is baseline profile without B-frames. Each camera loops its own clip; preprocessing to a fixed frame rate avoids real-time decoding of larger original files. A loop can still visibly cut back to its first frame, and lower-frame-rate stock clips do not gain new motion detail.
- The browser always receives H.264. The even cameras still publish real H.265 on their original RTSP paths; the dashboard badge indicates the original RTSP codec. MediaMTX routes the streams; FFmpeg does the actual transcoding.
- Each tile has an independent player, recent-frame status, and fullscreen. The MediaMTX browser reader retries failed sessions; the camera service restarts FFmpeg workers that exit. One failed tile doesn't block the others.

## Operator controls and recording

- **Find camera** and **Show** highlight matching tiles without stopping the other streams. The **Transport** selector switches between Auto, WebRTC, and HTTP. Double-click a tile to go fullscreen. The tile FPS badge counts frames presented by the viewer's browser, not the encoder's configured target.
- **Recordings** (or the clock button on any tile) opens the rolling archive. Pick a camera, an available UTC period, a start point, and a clip length. Play the clip in the browser or download a standard MP4. Shortcut: `/` to find a camera, `R` to open the archive, `Esc` to close it.
- MediaMTX records **16 browser-compatible H.264 feeds** as fragmented MP4. It uses approximately 30-second segments and automatically expires segments after 30 minutes. Even-numbered H.265 RTSP sources remain unchanged; their H.264 viewing copies are recorded instead to avoid storing duplicates.
- Recordings are in `recordings/`, persist across pod restarts, and aren't committed to the repo. Allow roughly 1.2 GB of free space for a full rolling archive. Set `NVR_RECORD=0` when starting the pod to disable recording and archived playback; this doesn't manually purge old files. Anyone permitted to open the dashboard can also view/download its archive.
- The dashboard shows VM CPU and RAM usage, archive size and whether FFmpeg is using software or VA-API. GPU utilization is shown when the render device exposes a `gpu_busy_percent` counter; missing telemetry is labeled rather than displayed as `0%`.
- **Hardware encoding:** startup checks for an accessible Linux `/dev/dri/renderD*` node and independently probes H.264 and H.265 VA-API encoding. If a probe fails or a hardware publisher repeatedly crashes, that stream uses software instead. Set `NVR_HW=off` to force software, or `NVR_RENDER_DEVICE=/dev/dri/renderD129` to choose a device. The VM used for this demo has no usable render node, so the software fallback—not GPU encoding—was verified on it.

## Measured on the 16-camera wall

Fedora Linux VM, **6 vCPUs** (Intel Haswell exposed to the guest), approximately **11 GiB RAM**, Podman 5.8.4, and Chrome 153 on the same VM. In the final run, **recording was on and two WebRTC viewers were connected**. All 16 distinct source clips and the eight H.265-to-H.264 viewing copies were active. A short browser sample measured about **22–29 displayed fps per tile**, below a sustained 30 fps on this VM.

| Metric | Result |
| --- | ---: |
| Total media bandwidth across server legs, with two viewers | **14.44 Mb/s** |
| Median simulated capture-to-browser latency | **~0.115 s** |

**Bandwidth:** With one 16-tile dashboard open in WebRTC mode (`?transport=webrtc`), run `python3 bandwidth.py --seconds 20`. Use `--viewers 2` when two full dashboards are open, as in the reported run. Close HTTP preview tabs and wait ten seconds for their workers to stop; don't open extra RTSP players during the sample. The script takes two [MediaMTX metrics](https://mediamtx.org/docs/features/metrics) samples and converts byte deltas to Mb/s. In this run: **3.71 Mb/s** camera ingress, **1.76 Mb/s** MediaMTX → H.265 transcoders, **1.65 Mb/s** transcoders → MediaMTX, and **7.32 Mb/s** MediaMTX → both browsers. The total counts each media hop once; it is not physical NIC traffic and excludes disk writes and transport overhead not tracked by MediaMTX.

**Latency:** The burned-in UTC clock is set immediately before the first encode. Three times, the VM browser copied the frame timestamps from all 16 tiles to a canvas and read its current UTC time immediately after copying. The 48 differences ranged from **0.048 to 0.799 s**; medians were **~0.084 s** for the eight direct cameras and **~0.214 s** for the eight transcoded cameras. This wall-clock comparison is a rough in-browser estimate, not a physical glass-to-glass measurement. The reported metrics are for WebRTC, not the HTTP preview mode.

**Codec check:** On Chrome 153 in this VM, the raw CAM-08 H.265 RTSP feed was available, but its direct WebRTC player presented zero frames and the browser did not advertise H.265 receive capability. The H.264 viewing copy presented 55 frames in the same 1.8-second observation window.

## Footage credits

See [assets.md](assets.md) for all 16 source videos, authors, and licenses. Include the credits with any uploaded demo.

## Tests

```sh
python3 -m unittest test_nvr
```

The [automated browser recovery test](tests/recovery-results.md) paused CAM-08 for eight seconds across three trials. The other 15 tiles kept displaying frames, and all 16 recovered without refresh. The median time from publisher resume to the first displayed CAM-08 frame was **95 ms**.
