export LC_ALL=C
export S=/private/tmp/claude-501/s/066287968443/scratchpad/m25384399 W=/Users/herwin/dev/Qualify/.claude/worktrees/agent-afa2870dd4743e447 PY=/Users/herwin/dev/Qualify/.venv/bin/python
export PYTHONPATH="/Users/herwin/dev/Qualify/.claude/worktrees/agent-afa2870dd4743e447/packages/api/src:/Users/herwin/dev/Qualify/.claude/worktrees/agent-afa2870dd4743e447/packages/shared/src:/Users/herwin/dev/Qualify/.claude/worktrees/agent-afa2870dd4743e447/packages/creative/src:/Users/herwin/dev/Qualify/.claude/worktrees/agent-afa2870dd4743e447/packages/scraper/src:/Users/herwin/dev/Qualify/.claude/worktrees/agent-afa2870dd4743e447/packages/models/src:/Users/herwin/dev/Qualify/.claude/worktrees/agent-afa2870dd4743e447"
for p in APP:qualify_app:app_dev ADMIN:qualify_admin:admin_dev CREDENTIAL:qualify_credential:credential_dev WEBHOOK:qualify_webhook:webhook_dev WEBHOOK_WORKER:qualify_webhook_worker:webhook_worker_dev CREATIVE_WORKER:qualify_creative_worker:creative_worker_dev REELS_WORKER:qualify_reels_worker:reels_worker_dev CONNECTION_PURGE:qualify_connection_purge:connection_purge_dev MIGRATION:qualify_owner:dev_only; do
 k=${p%%:*}; r=${p#*:}; export QUALIFY_${k}_DSN="postgresql+psycopg://$r@127.0.0.1:55999/qualify_test"; done
export QUALIFY_REDIS_URL=redis://127.0.0.1:6499/15 QUALIFY_AUTH_FAKE=1 QUALIFY_SIGNUP_OPEN=1 REFLEX_TELEMETRY_ENABLED=false REFLEX_CHECK_LATEST_VERSION=false
export QUALIFY_OBJECT_STORE_DIR=/private/tmp/claude-501/s/066287968443/scratchpad/m25384399/objects QUALIFY_COPY_FAKE=1 QUALIFY_CALENDAR_WORKER=off QUALIFY_CONVERSATIONS_DM_CHANNEL=memory QUALIFY_VENDOR_RECOVERY=off QUALIFY_E2E_FAKE_CAPTION_HASHTAGS=1
export PATH=/Users/herwin/dev/Qualify/.venv/bin:$PATH
export PYTHONPATH=$S/stub:$PYTHONPATH
export QTRACE=$S/trace.log
