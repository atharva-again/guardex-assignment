"""Sample MediaMTX media counters with WebRTC dashboards open and no extra RTSP clients."""

import argparse
from collections import Counter
import math
import re
import time
from urllib.request import urlopen


METRICS = "http://127.0.0.1:9998/metrics"
LINE = re.compile(r"(\w+)\{([^}]*)\}\s+(\d+)")
LABEL = re.compile(r'(\w+)="([^"]*)"')


def sample():
    with urlopen(METRICS, timeout=4) as response:
        report = response.read().decode()
    captured = time.monotonic()
    counters = {}
    for line in report.splitlines():
        match = LINE.fullmatch(line)
        if not match:
            continue
        name, raw_labels, value = match.groups()
        labels = dict(LABEL.findall(raw_labels))
        path = labels.get("path", labels.get("name", ""))
        if not re.fullmatch(r"cam-\d\d(-view)?", path):
            continue
        is_view = path.endswith("-view")
        if name == "paths_inbound_bytes" and labels["state"] == "ready":
            leg = "Viewing-copy publish" if is_view else "Camera → server"
        elif name == "paths_outbound_bytes" and not is_view and int(path[-2:]) % 2 == 0:
            leg = "Server → transcoder"
        elif name == "webrtc_sessions_outbound_bytes" and labels["state"] == "read":
            leg = "Server → browser"
        else:
            continue
        counters[leg, path, labels.get("id")] = int(value)
    return captured, counters


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds", type=float, default=15)
    parser.add_argument("--viewers", type=int, default=1, help="number of complete 16-tile WebRTC dashboards")
    args = parser.parse_args()
    if not math.isfinite(args.seconds) or args.seconds <= 0 or args.viewers < 1:
        parser.error("--seconds and --viewers must be positive")
    first, start = sample()
    time.sleep(args.seconds)
    last, end = sample()
    counts = {"Camera → server": 16, "Server → transcoder": 8,
              "Viewing-copy publish": 8, "Server → browser": 16 * args.viewers}
    viewing = {f"cam-{i:02}" + ("-view" if i % 2 == 0 else ""): args.viewers for i in range(1, 17)}
    if (set(start) != set(end) or any(end[key] < start[key] for key in start)
            or Counter(key[0] for key in start) != counts
            or Counter(path for leg, path, _ in start if leg == "Server → browser") != viewing):
        raise SystemExit(f"Expected 16 stable cameras and {args.viewers} complete WebRTC wall(s). "
                         "Set --viewers to match the active dashboards and retry.")
    total = 0
    for leg in counts:
        rate = 8 * sum(end[key] - start[key] for key in start if key[0] == leg) / (last - first) / 1e6
        total += rate
        print(f"{leg:24s} {rate:6.2f} Mb/s")
    print(f"{'Total across media legs':24s} {total:6.2f} Mb/s ({last - first:.1f} s window)")


if __name__ == "__main__":
    main()
