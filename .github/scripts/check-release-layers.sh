#!/usr/bin/env bash
# What one release adds on the production server (m-25381468): the layers after the last
# stable one must stay small, or every deploy leaves gigabytes on a 38 GB disk.
#   check-release-layers.sh <image> <text in the last stable step> <max MB after it>
set -euo pipefail
image=$1 marker=$2 max_mb=$3
history=$(docker history --no-trunc --human=false --format '{{.Size}}	{{.CreatedBy}}' "$image")
echo "$history" | awk -F'\t' '{printf "%8.1f MB  %s\n", $1 / 1e6, substr($2, 1, 110)}'
# Layer digests: two runs of this check show which layers a change really replaced.
docker image inspect -f '{{range .RootFS.Layers}}{{println .}}{{end}}' "$image"
# `docker history` lists the newest step first.
echo "$history" | awk -F'\t' -v marker="$marker" -v max="$max_mb" '
  !found && index($2, marker) { found = 1 }
  !found { bytes += $1 }
  END {
    if (!found) { print "::error::no step contains: " marker; exit 1 }
    printf "after \"%s\": %.1f MB (max %d)\n", marker, bytes / 1e6, max
    if (bytes / 1e6 > max) { print "::error::a release would add too much to the server"; exit 1 }
  }'
