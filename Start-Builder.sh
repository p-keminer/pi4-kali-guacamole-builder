#!/bin/sh
set -eu
cd -- "$(dirname -- "$0")"

# Mounting and editing the image requires root. Open the printed loopback URL
# in the normal desktop browser instead of launching a browser as root.
if [ "$(id -u)" -eq 0 ]; then
    exec python3 -m builder.web --no-browser
fi
exec sudo -- python3 -m builder.web --no-browser
