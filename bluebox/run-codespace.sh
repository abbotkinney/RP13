#!/usr/bin/env bash
# Starts the BlueBox map inside a GitHub Codespace (simulated demo traffic).
# The forwarded port is private to your GitHub account unless you change it.
cd "$(dirname "$0")"
EXTRA=()
if [ -n "${CODESPACE_NAME:-}" ] && [ -n "${GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN:-}" ]; then
  EXTRA=(--allow-host "${CODESPACE_NAME}-8767.${GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN}")
fi
exec python3 -m bluebox.scout --demo --http-port 8767 --udp-port 9150 "${EXTRA[@]}"
