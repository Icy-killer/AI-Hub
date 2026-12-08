#!/usr/bin/env bash
# Download a large file with parallel curl range requests.
#
# The npm/GitHub CDNs throttle single connections badly from this network but
# serve range requests instantly, so we split the file into chunks and fetch
# them concurrently.
#
# usage: parallel_fetch.sh <url> <dest> [workers] [chunk_bytes]

set -uo pipefail

URL="${1:?url required}"
DEST="${2:?dest required}"
WORKERS="${3:-12}"
CHUNK="${4:-2097152}"

mkdir -p "$(dirname "$DEST")"
TMPDIR_F="$(mktemp -d)"
trap 'rm -rf "$TMPDIR_F"' EXIT

# --- discover size -------------------------------------------------------
SIZE=$(curl -sI --max-time 60 "$URL" | tr -d '\r' | awk 'tolower($1)=="content-length:"{print $2}' | tail -1)
if [[ -z "${SIZE:-}" ]]; then
  echo "no content-length; single GET" >&2
  curl -sL --max-time 1800 -o "$DEST" "$URL"
  exit $?
fi
echo "size: $SIZE bytes"

TOTAL=$(( (SIZE + CHUNK - 1) / CHUNK ))
echo "chunks: $TOTAL (${WORKERS} workers)"

# --- fetch chunks in parallel -------------------------------------------
fetch_chunk() {
  local i="$1"
  local start=$(( i * CHUNK ))
  local end=$(( start + CHUNK - 1 ))
  (( end >= SIZE )) && end=$(( SIZE - 1 ))
  local want=$(( end - start + 1 ))
  local part="$TMPDIR_F/part.$(printf '%06d' "$i")"

  for attempt in 1 2 3 4 5; do
    if curl -s --max-time 180 --retry 2 --retry-delay 2 \
            -H "Range: bytes=${start}-${end}" \
            -H "Accept-Encoding: identity" \
            -o "$part" "$URL" 2>/dev/null; then
      local got
      got=$(wc -c < "$part" 2>/dev/null || echo 0)
      if [[ "$got" == "$want" ]]; then
        return 0
      fi
    fi
    sleep $(( attempt * 2 ))
  done
  echo "chunk $i failed" >&2
  return 1
}
export -f fetch_chunk
export URL TMPDIR_F CHUNK SIZE

seq 0 $(( TOTAL - 1 )) | xargs -P "$WORKERS" -I{} bash -c 'fetch_chunk {}' || {
  echo "parallel fetch failed" >&2
  exit 1
}

# --- stitch --------------------------------------------------------------
cat "$TMPDIR_F"/part.* > "$DEST"
ACTUAL=$(wc -c < "$DEST")
if [[ "$ACTUAL" != "$SIZE" ]]; then
  echo "size mismatch: got $ACTUAL want $SIZE" >&2
  exit 1
fi
echo "wrote $DEST ($ACTUAL bytes)"
