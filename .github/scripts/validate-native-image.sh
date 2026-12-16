#!/usr/bin/env bash
set -euo pipefail

revision=${1:?Git revision is required}
build_log="${RUNNER_TEMP:?Runner temporary directory is required}/iptv-native-image-build.log"
# Every base image is public. Do not inherit stale registry credentials or a
# builder context from the runner; failed logins also trigger IP rate limits.
build_config=$(mktemp -d "$RUNNER_TEMP/iptv-docker.XXXXXX")
trap 'rm -rf -- "$build_config"' EXIT
export DOCKER_CONFIG="$build_config"

for attempt in 1 2 3; do
  if docker build --build-arg VCS_REF="$revision" -f deploy/libreelec/Dockerfile -t iptv-thuis-tv:ci . 2>&1 | tee "$build_log"; then
    exit 0
  fi
  # Preserve the actual build failure in check annotations, including when
  # detailed Actions logs are unavailable to repository visitors.
  python3 - "$build_log" "$attempt" <<'PY'
from pathlib import Path
import sys

message = '\n'.join(Path(sys.argv[1]).read_text(errors='replace').splitlines()[-25:])
message = message.replace('%', '%25').replace('\r', '%0D').replace('\n', '%0A')
level = 'error' if sys.argv[2] == '3' else 'warning'
print(f'::{level}::Native image build failed (attempt {sys.argv[2]}/3): {message}')
PY
  if [[ "$attempt" != 3 ]]; then
    sleep 10
  fi
done

exit 1
