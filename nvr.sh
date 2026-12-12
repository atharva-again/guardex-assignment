#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"

pod=guardex-nvr
image=localhost/guardex-nvr:dev
server=docker.io/bluenviron/mediamtx:1.22.1

case "${1:-}" in
  up)
    count=${2:-16}
    if [[ ! $count =~ ^([2-9]|1[0-6])$ ]]; then
      echo 'Camera count must be an integer between 2 and 16.' >&2
      exit 2
    fi
    if podman pod exists "$pod"; then
      echo "Pod already exists. Run bash nvr.sh down first." >&2
      exit 1
    fi
    tailnet_ip=
    tailnet_ports=()
    if [[ ${NVR_TAILNET:-0} == 1 ]]; then
      tailnet_ip=$(tailscale ip -4)
      if [[ ! $tailnet_ip =~ ^100\.[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
        echo "No Tailscale IPv4 address found on this VM." >&2
        exit 1
      fi
      tailnet_ports=(
        -p "$tailnet_ip:8080:8080/tcp"
        -p "$tailnet_ip:8889:8889/tcp"
        -p "$tailnet_ip:8189:8189/udp"
      )
    fi
    recording=${NVR_RECORD:-1}
    if [[ $recording != 0 && $recording != 1 ]]; then
      echo 'NVR_RECORD must be 0 or 1.' >&2
      exit 2
    fi
    mkdir -p clips recordings
    hardware=()
    if [[ ${NVR_HW:-auto} != off ]]; then
      render=${NVR_RENDER_DEVICE:-}
      if [[ -z $render ]]; then
        for node in /dev/dri/renderD*; do
          if [[ -c $node && -r $node && -w $node ]]; then render=$node; break; fi
        done
      fi
      if [[ -n $render && -c $render && -r $render && -w $render ]]; then
        hardware=(--device "$render" --group-add keep-groups -e "NVR_RENDER_DEVICE=$render")
      fi
    fi
    podman build -t "$image" .
    podman pull "$server"
    podman pod create --name "$pod" \
      -p 127.0.0.1:8080:8080/tcp \
      -p 127.0.0.1:8554:8554/tcp \
      -p 127.0.0.1:8889:8889/tcp \
      -p 127.0.0.1:8189:8189/udp \
      -p 127.0.0.1:9998:9998/tcp \
      "${tailnet_ports[@]}"
    trap 'podman pod rm -f "$pod" >/dev/null || true' ERR
    podman run -d --name "$pod-media" --pod "$pod" \
      -e "MTX_WEBRTCADDITIONALHOSTS=127.0.0.1${tailnet_ip:+,$tailnet_ip}" \
      -e "MTX_PATHDEFAULTS_RECORD=$([[ $recording == 1 ]] && echo yes || echo no)" \
      -v "$PWD/recordings:/recordings:rw,z" \
      -v "$PWD/mediamtx.yml:/mediamtx.yml:ro,Z" "$server"
    podman run -d --name "$pod-cameras" --pod "$pod" \
      "${hardware[@]}" -e "CAMERA_COUNT=$count" -e "NVR_RECORD=$recording" \
      -v "$PWD/recordings:/recordings:ro,z" -v "$PWD/clips:/clips:ro,Z" "$image"
    trap - ERR
    echo "Dashboard: http://127.0.0.1:8080/"
    if [[ -n $tailnet_ip ]]; then
      echo "Tailnet WebRTC: http://$tailnet_ip:8080/?transport=webrtc"
    fi
    ;;
  down)
    podman pod stop --time 8 "$pod" >/dev/null
    podman pod rm "$pod"
    ;;
  status) podman pod ps --filter "name=$pod" ;;
  logs) podman logs --tail 80 -f "$pod-${2:-cameras}" ;;
  *) echo "Usage: bash nvr.sh {up [2-16]|down|status|logs [cameras|media]}"; exit 2 ;;
esac
