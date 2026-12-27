#!/bin/sh
# Starts Chrome as the first process the kernel kills when the container runs out of memory. All
# start at 0, so a design too heavy to draw could take server.mjs, and every queued job, with it.
# Raising one's own value needs no privilege, and Chrome's own processes inherit it.
{ echo 1000 > /proc/self/oom_score_adj; } 2>/dev/null
exec "$QUALIFY_CHROME" "$@"
