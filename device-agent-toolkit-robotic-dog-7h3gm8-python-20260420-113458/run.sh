#!/usr/bin/env bash
# Start the robotic-dog device agent inside the PuppyPi ROS1 Noetic container.
#
# Sources the ROS Noetic + puppypi overlays (so rospy / action_group_control /
# /ros_robot_controller/battery resolve), loads .env from this directory, and
# launches src/main.py. On a dev laptop without ROS, the overlay sources are
# no-ops and the toolkit falls back to simulated mode.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$HERE"

# ROS setup.bash scripts reference variables like ROS_MASTER_URI without
# defaulting first; temporarily drop `set -u` so sourcing them doesn't abort.
set +u
for overlay in \
  /opt/ros/noetic/setup.bash \
  /home/ubuntu/puppypi/devel/setup.bash; do
  # shellcheck disable=SC1090
  [ -f "$overlay" ] && source "$overlay"
done
set -u

# action_group_control.py lives next to puppy_responder.py on the PuppyPi
# image rather than as an installed package. Put that directory on
# PYTHONPATH so `import action_group_control` resolves from our own process.
# Override with PUPPYPI_CONTROL_DIR if your install path differs.
PUPPYPI_CONTROL_DIR="${PUPPYPI_CONTROL_DIR:-/home/ubuntu/software/puppypi_control}"
if [ -d "$PUPPYPI_CONTROL_DIR" ]; then
  export PYTHONPATH="$PUPPYPI_CONTROL_DIR${PYTHONPATH:+:$PYTHONPATH}"
fi

if [ -f .env ]; then
  set -a
  # shellcheck disable=SC1091
  . ./.env
  set +a
fi

# Ensure broker hostnames resolve. Docker regenerates /etc/hosts on every
# container start (even with host networking), wiping any manual edits, so we
# re-apply aliases at each launch. Configure in .env as a semicolon- or
# newline-separated list of "IP HOSTNAME" lines, e.g.:
#   MQTT_HOST_ALIASES=192.168.1.125 tenant-a.localdev.com
# Multiple entries:
#   MQTT_HOST_ALIASES=192.168.1.125 tenant-a.localdev.com;10.0.0.2 emqx.internal
if [ -n "${MQTT_HOST_ALIASES:-}" ]; then
  # Managed marker section: rewrite every launch so stale entries (e.g. a
  # previous IP for the same hostname) don't shadow the current value. Without
  # this, getent returns whichever matching line appears first in /etc/hosts.
  tmpfile=$(mktemp)
  awk '/^# BEGIN MQTT_HOST_ALIASES$/{skip=1; next} /^# END MQTT_HOST_ALIASES$/{skip=0; next} !skip' /etc/hosts > "$tmpfile"
  {
    printf "# BEGIN MQTT_HOST_ALIASES\n"
    while IFS= read -r line; do
      line="${line#"${line%%[![:space:]]*}"}"  # ltrim
      line="${line%"${line##*[![:space:]]}"}"  # rtrim
      [ -z "$line" ] && continue
      printf "%s\n" "$line"
    done <<< "${MQTT_HOST_ALIASES//;/$'\n'}"
    printf "# END MQTT_HOST_ALIASES\n"
  } >> "$tmpfile"
  if cat "$tmpfile" > /etc/hosts 2>/dev/null; then
    echo "[run.sh] /etc/hosts MQTT_HOST_ALIASES section rewritten"
  else
    echo "[run.sh] WARN could not write /etc/hosts (not root?)"
  fi
  rm -f "$tmpfile"
fi

# PYTHONUNBUFFERED so journald sees output live instead of after stdout's
# 4KB block buffer fills (which makes the service look silent under systemd).
export PYTHONUNBUFFERED=1
exec python3 src/main.py "$@"
