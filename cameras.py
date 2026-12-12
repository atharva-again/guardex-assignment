"""Publish simulated RTSP cameras and serve the static operator dashboard."""

import functools
import http.server
import json
import os
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import signal
import socket
import subprocess
import struct
import threading
import time

from clips import CATALOG
from nvr_ops import Recordings, SystemStats, send_json

RTSP = "rtsp://127.0.0.1:8554"
SIZE = "480x270"
FPS = 30
NORMALIZE = ("scale=480:270:force_original_aspect_ratio=decrease:force_divisible_by=2,"
             f"pad=480:270:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={FPS}")
FFMPEG = ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "warning", "-filter_threads", "1"]
X264 = ["-c:v", "libx264", "-preset", "ultrafast", "-tune", "zerolatency", "-profile:v", "baseline"]
X265 = ["-c:v", "libx265", "-preset", "ultrafast", "-tune", "zerolatency",
        "-x265-params", "pools=none:frame-threads=1:log-level=error"]
SOFTWARE = {"h264": X264, "hevc": X265}
VAAPI = {
    "h264": ["-c:v", "h264_vaapi", "-profile:v", "constrained_baseline", "-coder", "cavlc", "-async_depth", "1"],
    "hevc": ["-c:v", "hevc_vaapi", "-profile:v", "main", "-async_depth", "1"],
}
RATE = ["-g", str(FPS), "-bf", "0", "-b:v", "240k", "-maxrate", "320k", "-bufsize", "320k"]
STOP = threading.Event()
PREVIEW = ["-map", "0:v:0", "-an", "-vf", f"scale=320:180:flags=fast_bilinear,fps={FPS}",
           "-c:v", "mjpeg", "-threads", "1", "-q:v", "12", "-flush_packets", "1",
           "-f", "image2pipe", "pipe:1"]
FRAMES = {}
FRAME_LOCK = threading.Lock()
PREVIEW_UNTIL = 0.0


def probe_hardware(device):
    supported = set()
    if not device:
        return supported
    for codec, encoder in VAAPI.items():
        try:
            subprocess.run([*FFMPEG, "-vaapi_device", device, "-f", "lavfi", "-i",
                            f"testsrc2=size={SIZE}:rate={FPS}", "-vf", "format=nv12,hwupload",
                            *encoder, *RATE, "-frames:v", "3", "-f", "null", "-"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=8, check=True)
            supported.add(codec)
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
            print(f"{codec}: VA-API probe failed; using software", flush=True)
    return supported


def publisher(path, source, codec, video_filter="", device=None):
    filters = [video_filter] if video_filter else []
    if device:
        filters += ["format=nv12", "hwupload"]
    return [
        *(["-vaapi_device", device] if device else []), *source, "-map", "0:v:0",
        *(["-vf", ",".join(filters)] if filters else []),
        *(VAAPI[codec] if device else SOFTWARE[codec]),
        "-threads", "1", "-pix_fmt", "vaapi" if device else "yuv420p", "-an",
        "-r", str(FPS), "-fps_mode", "cfr", *RATE,
        "-f", "rtsp", "-rtsp_transport", "tcp", f"{RTSP}/{path}",
    ]


def normalize_clip(number):
    camera = f"cam-{number:02}"
    source = Path("/clips") / f"{camera}.source"
    if not source.is_file():
        return None
    _, _, trim, _ = CATALOG[number - 1]
    start, duration = trim or (0, 45)
    normalized = Path("/tmp") / f"{camera}.mp4"
    subprocess.run([*FFMPEG, "-y", "-ss", str(start), "-threads", "1", "-i", str(source),
                    "-t", str(duration), "-map", "0:v:0", "-an", "-vf", NORMALIZE, *X264,
                    "-threads", "1", "-crf", "20", "-pix_fmt", "yuv420p", str(normalized)], check=True)
    return normalized


def camera_input(number, name, clip):
    if clip is not None:
        args = ["-threads", "1", "-stream_loop", "-1", "-re", "-i", str(clip)]
    else:
        pattern = "testsrc2" if number % 2 else "smptehdbars"
        args = ["-re", "-f", "lavfi", "-i", f"{pattern}=size={SIZE}:rate={FPS}"]
    # Draw at simulated capture time, before the first encoder. The UTC clock
    # has millisecond text precision, though sampling is limited by frame rate.
    utc = r"%{localtime\:%H\\\:%M\\\:%S.%3N}"
    overlay = (
        "drawtext=fontfile=/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf:"
        f"text='{name}  {utc} UTC':fontsize=21:fontcolor=white:box=1:"
        "boxcolor=black@0.8:boxborderw=5:x=9:y=9"
    )
    return args, overlay


def read_previews(label, pipe):
    """Read JPEGs from one publisher. No clients can back up the encoder pipe."""
    pending = bytearray()
    while chunk := pipe.read1(65536):
        pending.extend(chunk)
        while (end := pending.find(b"\xff\xd9")) >= 0:
            start = pending.find(b"\xff\xd8")
            if 0 <= start < end:
                with FRAME_LOCK:
                    previous = FRAMES.get(label, (0, 0, b""))
                    FRAMES[label] = (previous[0] + 1, time.monotonic(), bytes(pending[start:end + 2]))
            del pending[:end + 2]
        if len(pending) > 1_000_000:
            pending.clear()


def supervise(label, args, preview=False, fallback=None, encoders=None):
    failures = 0
    while not STOP.is_set():
        if preview and time.monotonic() >= PREVIEW_UNTIL:
            STOP.wait(0.25)
            continue
        process = subprocess.Popen([*FFMPEG, *args], stdout=subprocess.PIPE if preview else None)
        started = time.monotonic()
        if preview:
            reader = threading.Thread(target=read_previews, args=(label, process.stdout))
            reader.start()
        try:
            while not STOP.wait(0.25):
                if preview and time.monotonic() >= PREVIEW_UNTIL:
                    break
                if process.poll() is not None:
                    print(f"{label}: FFmpeg exited ({process.returncode}); retrying", flush=True)
                    if fallback is not None:
                        failures = failures + 1 if time.monotonic() - started < 20 else 1
                        if failures >= 3:
                            print(f"{label}: switching to software encoder", flush=True)
                            args, fallback = fallback, None
                            encoders[label] = "Software"
                    break
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
            if preview:
                reader.join()
                process.stdout.close()
        STOP.wait(1)


def wait_rtsp(timeout=30):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline and not STOP.is_set():
        try:
            with socket.create_connection(("127.0.0.1", 8554), timeout=0.5):
                return
        except OSError:
            STOP.wait(0.25)
    raise RuntimeError("MediaMTX didn't open the RTSP port")


def main():
    signal.signal(signal.SIGTERM, lambda *_: STOP.set())
    signal.signal(signal.SIGINT, lambda *_: STOP.set())
    wait_rtsp()
    count = int(os.getenv("CAMERA_COUNT", "16"))
    if not 2 <= count <= 16:
        raise ValueError("CAMERA_COUNT must be between 2 and 16")

    catalog = []
    workers = []
    device = os.getenv("NVR_RENDER_DEVICE")
    accelerated = probe_hardware(device)
    encoders = {}
    recording = os.getenv("NVR_RECORD", "1") == "1"
    stats = SystemStats(recording, device, encoders)
    # Decode and normalize the original stock footage once before starting
    # real-time workers; a high-resolution VP9/WebM source can't stall a loop.
    with ThreadPoolExecutor(max_workers=4) as pool:
        clips = list(pool.map(normalize_clip, range(1, count + 1)))

    def spawn(label, args, preview=False, fallback=None):
        worker = threading.Thread(target=supervise, args=(label, args, preview, fallback, encoders))
        worker.start()
        workers.append(worker)

    def publish(path, source, codec, video_filter=""):
        software = publisher(path, source, codec, video_filter)
        if codec in accelerated:
            encoders[path] = "VA-API"
            spawn(path, publisher(path, source, codec, video_filter, device), fallback=software)
        else:
            encoders[path] = "Software"
            spawn(path, software)

    for index in range(count):
        number = index + 1
        area = CATALOG[index][0]
        clip = clips[index]
        path = f"cam-{number:02}"
        viewing = path if number % 2 else f"{path}-view"
        name = f"CAM-{number:02}"
        catalog.append({"id": name, "area": area if clip is not None else f"Test pattern {number:02}",
                        "codec": "H.264" if number % 2 else "H.265",
                        "view": viewing})
        camera, overlay = camera_input(number, name, clip)
        # Take the preview off the same MediaMTX feed the wall would normally read.
        preview_input = ["-threads", "1", "-rtsp_transport", "tcp", "-analyzeduration", "350000",
                         "-probesize", "32768", "-i", f"{RTSP}/{viewing}"]
        publish(path, camera, "h264" if number % 2 else "hevc", overlay)
        if viewing != path:
            publish(viewing, ["-threads", "1", "-rtsp_transport", "tcp", "-fflags", "nobuffer",
                              "-flags", "low_delay", "-probesize", "65536", "-analyzeduration", "500000",
                              "-i", f"{RTSP}/{path}"], "h264")
        # Lazily start HTTP previews on first use; WebRTC-only runs don't need them.
        catalog[-1]["source"] = path
        catalog[-1]["previewArgs"] = [*preview_input, *PREVIEW]

    payload = json.dumps([{k: v for k, v in camera.items() if k != "previewArgs"} for camera in catalog]).encode()
    archive = Recordings((camera["view"] for camera in catalog), recording)
    preview_lock = threading.Lock()
    preview_started = False

    class Handler(http.server.SimpleHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        timeout = 10

        def do_GET(self):
            route, _, query = self.path.partition("?")
            if route.startswith("/api/recordings/"):
                return archive.serve(self, route.rsplit("/", 1)[-1], query)
            if route == "/api/stats":
                return send_json(self, 200, stats.sample())
            if self.path == "/previews":
                return self.serve_previews()
            if self.path != "/cameras.json":
                return super().do_GET()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(payload)

        def serve_previews(self):
            global PREVIEW_UNTIL
            nonlocal preview_started
            PREVIEW_UNTIL = time.monotonic() + 10
            with preview_lock:
                if not preview_started:
                    for camera in catalog:
                        spawn(camera["source"], camera["previewArgs"], preview=True)
                    preview_started = True
            # One payload for the whole wall, even with an HTTP/1 port forward.
            now = time.monotonic()
            with FRAME_LOCK:
                snapshots = [FRAMES.get(c["source"], (0, 0, b"")) for c in catalog]
            chunks = []
            for sequence, seen, jpeg in snapshots:
                if now - seen > 2.5:
                    jpeg = b""
                chunks.extend([struct.pack(">II", sequence, len(jpeg)), jpeg])
            data = b"".join(chunks)
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            try:
                self.wfile.write(data)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def log_request(self, code="-", size="-"):
            path = getattr(self, "path", "")
            if path not in {"/previews", "/api/stats"}:
                super().log_request(code, size)

        def end_headers(self):
            if self.path.partition("?")[0] in ("/", "/index.html", "/ops.js", "/wall.js", "/wall.css"):
                self.send_header("Cache-Control", "no-cache")
            super().end_headers()

    handler = functools.partial(Handler, directory=str(Path(__file__).parent / "web"))
    try:
        with http.server.ThreadingHTTPServer(("0.0.0.0", 8080), handler) as httpd:
            httpd.timeout = 0.5
            while not STOP.is_set():
                httpd.handle_request()
    finally:
        STOP.set()
        for worker in workers:
            worker.join()


if __name__ == "__main__":
    main()
