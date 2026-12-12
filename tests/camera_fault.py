"""Run inside the camera container to temporarily pause exactly one RTSP publisher."""

import argparse
import json
import os
from pathlib import Path
import signal
import time


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("camera", type=int, choices=range(1, 17))
    parser.add_argument("--hold", type=float, default=8)
    args = parser.parse_args()
    if not 3 <= args.hold <= 20:
        parser.error("--hold must be 3–20 seconds")
    camera = f"cam-{args.camera:02}"
    url = f"rtsp://127.0.0.1:8554/{camera}".encode()
    matches = []
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            command = (entry / "cmdline").read_bytes().rstrip(b"\0").split(b"\0")
        except OSError:
            continue
        if os.path.basename(command[0]) == b"ffmpeg" and command[-1] == url:
            matches.append(int(entry.name))
    if len(matches) != 1:
        raise SystemExit(f"Expected one publisher for {camera}; found {matches}")

    def interrupt(*_):
        raise SystemExit("Interrupted; restoring the publisher")

    signal.signal(signal.SIGTERM, interrupt)
    signal.signal(signal.SIGINT, interrupt)
    fd = os.pidfd_open(matches[0])
    try:
        fault_ms = time.time_ns() / 1e6
        signal.pidfd_send_signal(fd, signal.SIGSTOP)
        try:
            time.sleep(args.hold)
        finally:
            resume_ms = time.time_ns() / 1e6
            signal.pidfd_send_signal(fd, signal.SIGCONT)
    finally:
        os.close(fd)
    print(json.dumps({"camera": camera.upper(), "pid": matches[0], "faultMs": fault_ms, "resumeMs": resume_ms}))


if __name__ == "__main__":
    main()
