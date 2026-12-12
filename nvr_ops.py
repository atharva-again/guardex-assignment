"""Local recording playback, bounded HTTP proxy, and health metrics."""

from datetime import datetime
import http.client
import json
import os
from pathlib import Path
import shutil
import threading
import time
from urllib.parse import parse_qs, urlencode


def send_json(handler, status, data):
    payload = json.dumps(data).encode()
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json")
    handler.send_header("Content-Length", str(len(payload)))
    handler.send_header("Cache-Control", "no-store")
    handler.end_headers()
    try:
        handler.wfile.write(payload)
    except (BrokenPipeError, ConnectionResetError):
        pass


def recording_query(action, query, paths):
    if action not in {"list", "play", "download"}:
        raise ValueError("Unknown recording action")
    args = parse_qs(query, strict_parsing=True, max_num_fields=3)
    if any(len(values) != 1 for values in args.values()):
        raise ValueError("Duplicate recording parameters")
    values = {key: value[0] for key, value in args.items()}
    if values.get("path") not in paths:
        raise ValueError("Unknown camera")
    if action == "list":
        if set(values) != {"path"}:
            raise ValueError("Expected a camera path")
        return f"/list?{urlencode(values)}"
    if set(values) != {"path", "start", "duration"}:
        raise ValueError("Expected camera, UTC start, and clip length")
    start = datetime.fromisoformat(values["start"])
    if start.tzinfo is None:
        raise ValueError("Start time needs a timezone")
    duration = float(values["duration"])
    if not 1 <= duration <= 300:
        raise ValueError("Clip length must be 1–300 seconds")
    values.update(start=start.isoformat(), duration=str(duration),
                  format="mp4" if action == "download" else "fmp4")
    return f"/get?{urlencode(values)}"


class Recordings:
    def __init__(self, paths, enabled):
        self.paths = frozenset(paths)
        self.enabled = enabled
        self.slots = threading.BoundedSemaphore(4)

    def serve(self, handler, action, query):
        if not self.enabled:
            return send_json(handler, 404, {"error": "Recording is disabled"})
        try:
            route = recording_query(action, query, self.paths)
        except (ValueError, OverflowError) as error:
            return send_json(handler, 400, {"error": str(error)})
        if not self.slots.acquire(blocking=False):
            return send_json(handler, 503, {"error": "Archive is busy; retry shortly"})
        upstream = http.client.HTTPConnection("127.0.0.1", 9996, timeout=10)
        try:
            try:
                upstream.request("GET", route)
                response = upstream.getresponse()
                if action == "list" and response.status == 200:
                    spans = json.loads(response.read(1_000_000))
                    cleaned = [{"start": span["start"], "duration": span["duration"]} for span in spans]
                    return send_json(handler, 200, cleaned)
            except (OSError, http.client.HTTPException, ValueError, TypeError, KeyError):
                return send_json(handler, 502, {"error": "Recording service unavailable"})
            if action == "list" and response.status == 404:
                return send_json(handler, 200, [])
            if response.status != 200:
                return send_json(handler, response.status, {"error": "Recording not available for this time"})
            length = response.getheader("Content-Length")
            handler.send_response(200)
            handler.send_header("Content-Type", "video/mp4")
            if length is not None:
                handler.send_header("Content-Length", length)
            else:
                handler.send_header("Connection", "close")
                handler.close_connection = True
            if action == "download":
                handler.send_header("Content-Disposition", 'attachment; filename="camera-recording.mp4"')
            handler.send_header("Cache-Control", "no-store")
            handler.end_headers()
            try:
                shutil.copyfileobj(response, handler.wfile, length=32_768)
            except (OSError, http.client.HTTPException):
                handler.close_connection = True
        finally:
            upstream.close()
            self.slots.release()


class SystemStats:
    def __init__(self, recording, render, encoders):
        self.recording = recording
        self.render = render
        self.encoders = encoders
        self.lock = threading.Lock()
        self.last = self.cpu_ticks()
        self.cached = None
        self.sampled = 0

    @staticmethod
    def cpu_ticks():
        with open("/proc/stat") as file:
            ticks = list(map(int, file.readline().split()[1:9]))
        return sum(ticks), ticks[3] + ticks[4]

    def sample(self):
        with self.lock:
            now = time.monotonic()
            if self.cached is not None and now - self.sampled < 2:
                return self.cached
            total, idle = self.cpu_ticks()
            dt, di = total - self.last[0], idle - self.last[1]
            self.last = (total, idle)
            mem = {}
            with open("/proc/meminfo") as file:
                for line in file:
                    key, _, value = line.partition(":")
                    if key in {"MemTotal", "MemAvailable"}:
                        mem[key] = int(value.split()[0])
            busy = None
            if self.render:
                try:
                    busy = int((Path("/sys/class/drm") / Path(self.render).name /
                                "device/gpu_busy_percent").read_text().strip())
                except (OSError, ValueError):
                    pass
            used = 0
            if self.recording:
                for file in Path("/recordings").glob("*/*.mp4"):
                    try:
                        used += file.stat().st_size
                    except FileNotFoundError:
                        pass
            encoders = tuple(self.encoders.copy().values())
            self.cached = {
                "cpu": round(max(0, min(100, 100 * (dt - di) / dt))) if dt else None,
                "memory": round(100 * (mem["MemTotal"] - mem["MemAvailable"]) / mem["MemTotal"]),
                "gpu": busy, "gpuDevice": Path(self.render).name if self.render else None,
                "hardwareEncoders": encoders.count("VA-API"),
                "softwareEncoders": encoders.count("Software"),
                "recording": self.recording, "archiveBytes": used,
            }
            self.sampled = now
            return self.cached
