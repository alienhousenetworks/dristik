#!/bin/sh
# Start the API as the unprivileged "app" user.
# Volumes created by older (root) containers are handed to "app" once, then root is dropped.
set -e
if [ "$(id -u)" = "0" ]; then
  for dir in /app/data "${HF_HOME:-/home/app/.cache/huggingface}"; do
    mkdir -p "$dir"
    if [ "$(stat -c %U "$dir")" != "app" ]; then
      chown -R app:app "$dir"
    fi
  done
  exec setpriv --reuid=app --regid=app --init-groups -- "$@"
fi
exec "$@"
