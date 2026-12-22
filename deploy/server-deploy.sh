#!/usr/bin/env bash
# Pull-based deploy, run ON THE SERVER as the ssh forced command of the CI deploy key
# (docs/plan-sre-devops-produccion.md §5, punto 4). GitHub Actions has already built and
# pushed, tagged with the full commit sha, four images to GHCR: qualify-app, qualify-web,
# qualify-deploy (the commit's deploy/ directory, `--target deploy-bundle`) and
# qualify-render (packages/render). This script never builds and never reads anything from
# the ssh client but the requested sha.
#
# Installed once by the founder (it must NOT live inside a release dir, which the deploy
# itself replaces):
#
#   install -D -m 755 deploy/server-deploy.sh /opt/qualify/bin/server-deploy.sh
#
# and wired in ~deploy/.ssh/authorized_keys, one line:
#
#   command="/opt/qualify/bin/server-deploy.sh",restrict ssh-ed25519 AAAA... qualify-ci-deploy
#
# Requests: `deploy <40-hex sha>`, or `rollback <40-hex sha>` = the same without `migrate`.
# A rollback across a migration needs it: the older image does not know the database's
# newer revision and `alembic upgrade head` fails with "Can't locate revision" (verified).
# Rolling back is only safe because migrations are expand -> contract: the previous code
# must run on the newer schema.
#
# Trust boundary: the key can only ask for one of those two, and the release's compose
# file and scripts come from qualify-deploy:<sha> in GHCR — so the key can only deploy a
# commit that CI published. Publishing to GHCR takes write access to the repository, which
# can already change what production runs.
#
# Steps: prune the images no release below needs -> check the free space
# (QUALIFY_DEPLOY_MIN_FREE_GB, default 10, at most 2 for a rollback; skipped when every image
# is already local) -> pull the images (qualify-render only when COMPOSE_PROFILES enables `render`) ->
# release dir from qualify-deploy (staged, then moved into place) -> `run --rm -T migrate`
# (skipped by `rollback`) -> `up -d` (only if migrate exited 0) -> /opt/qualify/current ->
# render healthy (when on) -> health checks -> record the release as good. A failure BEFORE `up` (pull, bundle, migrate) exits
# non-zero with the running stack and `current` untouched, and discards what it brought (the
# images it pulled, its staging and release dirs). After `up` the new release is
# live and `current` points at it — so `dc` commands match what runs — and a failed health
# check exits non-zero: recover by deploying (or rolling back to) the previous sha.
#
# Images kept, by the links in $ROOT: always the requested sha, `current` (what is serving) and
# `last-good` (the last release that passed the health checks); also `previous-good` (the one
# before it), which is given up only when a pull does not fit otherwise. The last two are
# written after the health checks, so a release that fails them never takes their place.
set -euo pipefail

ROOT=${QUALIFY_REMOTE_ROOT:-/opt/qualify}
ENV_FILE=$ROOT/.env.prod
IMAGE_PREFIX=${QUALIFY_IMAGE_PREFIX:-ghcr.io/attitudefactory/}
KEEP_RELEASES=5
# Free space needed under $ROOT before a pull. A deploy that changes base images needs about
# 7.5 GB; a full disk took Postgres into a crash loop on 2026-12-21 (m-25379838).
MIN_FREE_GB=10
# A rollback must not be blocked in an incident, and it downloads little: the older release
# shares its base layers with the running one.
ROLLBACK_MIN_FREE_GB=2

die() { echo "server-deploy: $*" >&2; exit 1; }

# A root shell over the releases dir, from the web image (Caddy on Alpine: busybox `sh`,
# `rm`) that every deploy pulls anyway. Needed to prune releases that `just deploy` from
# a Mac created: that path logs in as root (the `qualify-prod` alias) and `git archive`
# lands owned by root, which this user cannot remove. First seen 2026-10-09 (deploy
# 3890922): `rm: Permission denied` × every file of two such releases, exit 123, the run
# marked failed with the app already live. No sudo on the host, no extra image.
as_root() {
  docker run --rm --entrypoint /bin/sh -v "$ROOT/releases:/releases" \
    "${IMAGE_PREFIX}qualify-web:$sha" -c "$1"
}

env_value() { (grep -E "^$1=" "$ENV_FILE" || true) | tail -n 1 | cut -d= -f2-; }

# Drops the tags of every qualify-* sha not listed in $1 (one per line), plus the `:latest`
# tags a Mac-side `just deploy` builds on the server. Tagged images are not "dangling", so
# `image prune` alone would keep every sha ever deployed (qualify-app is ~2.9 GB, its /app
# layer ~0.5 GB unique per commit) — 10 GB of images measured 2026-10-24 (m-24852229).
# `docker image rm` without -f refuses an image a container still uses, which is the guard
# for anything running; nothing outside the qualify-* repositories is named here, so
# other products' and the edge proxy's images are never candidates. Volumes are never pruned.
# Best effort: call it with `|| true`.
untag_except() {
  local keep=$1 image tag
  for image in qualify-app qualify-web qualify-deploy qualify-render; do
    docker image ls --format '{{.Tag}}' "$IMAGE_PREFIX$image" | while read -r tag; do
      [[ $tag =~ ^[0-9a-f]{40}$ ]] || continue
      grep -qxF "$tag" <<<"$keep" && continue
      docker image rm "$IMAGE_PREFIX$image:$tag" >/dev/null 2>&1 && echo "    untagged $image:${tag:0:12}" || true
    done
    docker image rm "$image:latest" >/dev/null 2>&1 && echo "    untagged $image:latest" || true
  done
}

# Dangling images and BuildKit cache. CI builds in GitHub, so this cache comes from builds ON
# the server: `just deploy` (5.9 GB measured 2026-10-24) and other products' local images.
# Entries unused for 24 h go; a build from the last day keeps its cache. Best effort.
prune_leftovers() {
  docker image prune -f >/dev/null || true
  docker builder prune -f --filter until=24h >/dev/null 2>&1 || true
}

disk_usage() { df -h "$ROOT" | awk 'NR==2 {print $3 " used, " $4 " free (" $5 ")"}'; }

read_free_kb() {
  free_kb=$(df -Pk "$ROOT" | awk 'NR==2 {print $4}') || free_kb=""
  [[ $free_kb =~ ^[0-9]+$ ]] || die "could not read the free space of $ROOT (df): nothing was pulled"
}

# The sha a link in $ROOT points at (`current`, `last-good`, `previous-good`), or nothing.
link_sha() {
  local target
  target=$(readlink "$ROOT/$1" 2>/dev/null) || return 0
  echo "${target##*/}"
}

# Best effort: a release that cannot be recorded is still live and healthy.
mark() {
  ln -sfn "$ROOT/releases/$2" "$ROOT/$1" || echo "server-deploy: WARN could not write $ROOT/$1" >&2
}

# The newest release other than $1 whose image is on disk (a release dir alone may be one that
# `just deploy` made, or one long pruned).
newest_other_release() {
  local name
  (cd "$ROOT/releases" && ls -1t) | while read -r name; do
    [[ $name =~ ^[0-9a-f]{40}$ && $name != "$1" ]] || continue
    docker image inspect "${IMAGE_PREFIX}qualify-app:$name" >/dev/null 2>&1 || continue
    echo "$name"
    break
  done
}

# Under a forced command the requested command arrives in SSH_ORIGINAL_COMMAND; run by hand,
# it arrives as arguments.
read -r -a request <<<"${SSH_ORIGINAL_COMMAND:-$*}"
[[ ${#request[@]} -eq 2 && ${request[0]} =~ ^(deploy|rollback)$ ]] ||
  die "usage: deploy|rollback <40-hex commit sha>"
action=${request[0]}
sha=${request[1]}
[[ $sha =~ ^[0-9a-f]{40}$ ]] || die "not a full commit sha: $sha"
[[ -f $ENV_FILE ]] || die "$ENV_FILE is missing"
# One CI deploy at a time on this host: the workflow serializes its own runs, this also
# covers a manual run of the forced command. (`just deploy` from the Mac does not take it.)
exec 9>"$ROOT/.deploy.lock"
flock -n 9 || die "another deploy is running on this server"
# Profiles come from .env.prod alone (compose reads COMPOSE_PROFILES from the env file).
# CI publishes qualify-render for every sha since m-24803289; it is pulled — and waited
# for after `up` — only when the profile is on, so a server without it pays nothing.
profiles=$(env_value COMPOSE_PROFILES)
images=(qualify-app qualify-web qualify-deploy)
render=false
if [[ ,$profiles, == *,render,* ]]; then
  render=true
  images+=(qualify-render)
fi
release=$ROOT/releases/$sha
current=$(link_sha current) # empty on a first install
last_good=$(link_sha last-good)
previous_good=$(link_sha previous-good)
# First run of this script on a server: no links yet. What served before this run counts as
# good, and is recorded now so that a deploy that turns out unhealthy cannot take its place.
if [[ -n $current && -z $last_good ]]; then
  last_good=$current
  mark last-good "$last_good"
  if [[ -z $previous_good ]]; then
    previous_good=$(newest_other_release "$current" || true)
    [[ -z $previous_good ]] || mark previous-good "$previous_good"
  fi
fi

# Make room BEFORE pulling.
rm -rf "$ROOT"/releases/.incoming-* || true
echo "==> Making room for $sha"
needed=$sha$'\n'$current$'\n'$last_good
if [[ -n $current ]]; then
  untag_except "$needed"$'\n'"$previous_good" || true
else
  echo "    no $ROOT/current: keeping every image"
fi
prune_leftovers
echo "    disk: $(disk_usage)"

min_free_gb=$MIN_FREE_GB
configured=$(env_value QUALIFY_DEPLOY_MIN_FREE_GB)
if [[ $configured =~ ^[0-9]+$ ]]; then
  min_free_gb=$((10#$configured))
elif [[ -n $configured ]]; then
  echo "server-deploy: WARN QUALIFY_DEPLOY_MIN_FREE_GB must be a whole number, using $MIN_FREE_GB" >&2
fi
if [[ $action == rollback ]] && ((min_free_gb > ROLLBACK_MIN_FREE_GB)); then
  min_free_gb=$ROLLBACK_MIN_FREE_GB
fi

# The images this run will download. None (a rollback to the previous release) needs no free
# space; on a failure they, and only they, are discarded.
missing=()
for image in "${images[@]}"; do
  docker image inspect "$IMAGE_PREFIX$image:$sha" >/dev/null 2>&1 || missing+=("$image")
done
if ((${#missing[@]})); then
  read_free_kb
  if ((free_kb < min_free_gb * 1048576)) && [[ -n $current && -n $previous_good ]] &&
    ! grep -qxF "$previous_good" <<<"$needed"; then
    echo "==> Low on space: giving up the previous release (${previous_good:0:12}) to make room"
    untag_except "$needed" || true
    read_free_kb
  fi
  ((free_kb >= min_free_gb * 1048576)) ||
    die "not enough free disk under $ROOT: $(awk -v kb="$free_kb" 'BEGIN {printf "%.1f", kb / 1048576}') GB" \
      "free, $min_free_gb GB required. Nothing was pulled; the running and last healthy releases are untouched." \
      "Check \`df -h\`, \`docker system df\` and what else fills the disk (other products, logs," \
      "backups); the minimum is QUALIFY_DEPLOY_MIN_FREE_GB in $ENV_FILE"
fi

# A failure before `up` leaves no weight behind: the images this run pulled (unless the sha is
# the running one; `rm` without -f spares whatever a container uses; images already on disk may
# be the rollback copy and stay), the staging dir, and a release dir made by this run, which
# never went live.
staging=""
new_release=""
discard_failed() {
  trap '' PIPE # a dropped ssh session must not cut the cleanup short
  set +e
  local image dirs=() pulled=()
  [[ -n $staging && -d $staging ]] && dirs+=("$staging")
  if [[ $sha != "$current" ]]; then
    [[ -n $new_release ]] && dirs+=("$new_release")
    # The `+` form, here and below: bash 3.2 calls an empty array unbound under `set -u`.
    for image in ${missing[@]+"${missing[@]}"}; do
      docker image inspect "$IMAGE_PREFIX$image:$sha" >/dev/null 2>&1 &&
        pulled+=("$IMAGE_PREFIX$image:$sha")
    done
  fi
  ((${#dirs[@]} + ${#pulled[@]})) || return 0
  echo "==> Deploy failed before start: discarding what this run pulled"
  for image in ${dirs[@]+"${dirs[@]}"}; do rm -rf "$image"; done
  for image in ${pulled[@]+"${pulled[@]}"}; do docker image rm "$image" >/dev/null 2>&1; done
}
trap discard_failed EXIT

echo "==> Pulling ${IMAGE_PREFIX}{$(IFS=,; echo "${images[*]}")}:$sha"
for image in "${images[@]}"; do
  docker pull --quiet "$IMAGE_PREFIX$image:$sha" >/dev/null || {
    [[ $image != qualify-render ]] ||
      die "no ${IMAGE_PREFIX}qualify-render:$sha in GHCR (a commit from before CI published it?):" \
        "deploy a newer sha, or take \`render\` out of COMPOSE_PROFILES first"
    die "could not pull $IMAGE_PREFIX$image:$sha"
  }
done

if [[ -d $release ]]; then
  # Same sha, same bundle: reuse it. Never delete it first — `current` may point at it.
  echo "==> Release $sha already on disk, reusing it"
else
  echo "==> Release $sha"
  staging=$ROOT/releases/.incoming-$sha
  rm -rf "$staging"
  mkdir -p "$staging"
  cid=$(docker create "${IMAGE_PREFIX}qualify-deploy:$sha" /none)
  docker cp "$cid:/deploy" "$staging/deploy" >/dev/null || { docker rm "$cid" >/dev/null; die "no deploy/ in the bundle"; }
  docker rm "$cid" >/dev/null
  [[ -f $staging/deploy/docker-compose.prod.yml ]] || die "the bundle holds no deploy/docker-compose.prod.yml"
  echo "$sha" >"$staging/RELEASE"
  # The release pins its images in deploy/release.env, a SECOND env file (the later one
  # wins) that every compose invocation on this release must pass — deploy.sh and the
  # runbook's `dc` alias do, when it exists. Without it a later `up` would look for
  # qualify-app:latest and build on the server.
  printf 'QUALIFY_IMAGE_PREFIX=%s\nQUALIFY_IMAGE_TAG=%s\n' "$IMAGE_PREFIX" "$sha" \
    >"$staging/deploy/release.env"
  mv "$staging" "$release"
  new_release=$release
fi

dc() {
  (cd "$release" && docker compose --env-file "$ENV_FILE" --env-file deploy/release.env \
    -f deploy/docker-compose.prod.yml "$@")
}

if [[ $action == rollback ]]; then
  echo "==> Rollback: migrate skipped (the schema stays as it is; expand -> contract)"
else
  echo "==> Migrating"
  dc run --rm -T migrate
fi
echo "==> Starting"
trap - EXIT # from here on containers may run the new images: never discard them
dc up -d --no-build --remove-orphans

ln -sfn "$release" "$ROOT/current"
echo "==> $ROOT/current -> $sha"

# Render is healthy only once its Remotion bundle is ready (the image's HEALTHCHECK asks
# /health for bundleReady), so a release whose render cannot start fails the deploy here,
# before the pruning, like any other health check. Its start period plus retries give up
# after ~90 s; wait a bit longer than that.
if $render; then
  echo "==> Waiting for render to be healthy"
  health=missing
  for _ in $(seq 1 60); do
    cid=$(dc ps -q render)
    health=$( [[ -n $cid ]] && docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' "$cid" || echo missing)
    [[ $health == healthy || $health == unhealthy ]] && break
    sleep 2.5
  done
  [[ $health == healthy ]] ||
    die "render is $health after up (see \`dc logs render\`): the release is live without templates"
  echo "    render healthy"
fi

# The verdict of the deploy is the health of what is now serving — so it comes BEFORE
# the housekeeping below, which must never turn a live, healthy release into a red run.
"$release/deploy/healthcheck.sh" "$ENV_FILE"

# Only now is this release known good. A redeploy of the last good one changes nothing, and a
# `last-good` that is no CI sha (a `just deploy` release) never becomes `previous-good`.
if [[ $last_good != "$sha" ]]; then
  if [[ $last_good =~ ^[0-9a-f]{40}$ ]]; then
    previous_good=$last_good
    mark previous-good "$previous_good"
  fi
  last_good=$sha
  mark last-good "$last_good"
fi

# Prune by mtime, keeping the newest KEEP_RELEASES — and never the live one: a rollback
# reuses an old release dir, so its mtime is refreshed first and it is skipped explicitly.
# Through `as_root`: the releases a Mac-side `just deploy` made are owned by root.
# Best effort — a release that will not go is reported, not fatal.
echo "==> Pruning old releases (keeping $KEEP_RELEASES)"
touch "$release"
(cd "$ROOT/releases" && ls -1t | { grep -vxF "$sha" || true; } | tail -n +"$KEEP_RELEASES") \
  | while read -r old; do
    [[ -n $old && $old != .* && $old != "$previous_good" ]] || continue
    as_root "rm -rf /releases/$old" && echo "    pruned $old" \
      || echo "server-deploy: WARN could not prune release $old" >&2
  done
echo "==> Pruning images (keeping the live release and the previous healthy one)"
untag_except "$sha"$'\n'"$last_good"$'\n'"$previous_good" || true
prune_leftovers
echo "==> Disk after pruning: $(disk_usage)"
