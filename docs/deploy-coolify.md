# Deploy BlackBox on Coolify (Raw Compose, per-service credentials)

Target: Coolify v4.7.10, domain `https://blackbox.ello.my.id`, existing data kept.
Nothing here runs automatically. Run the server commands over SSH on the Coolify
host. None of them prints a secret value.

## Why

In normal mode Coolify writes every resource variable to one `.env` and adds
`env_file: .env` to every service ([#7655](https://github.com/coollabsio/coolify/issues/7655),
[#8219](https://github.com/coollabsio/coolify/issues/8219); env files are also
rewritten, [#11162](https://github.com/coollabsio/coolify/issues/11162)). Coolify's
docs say raw mode applies the file "without most Coolify modifications" and that
the file must then supply its own proxy labels and networks
([Docker Compose docs](https://coolify.io/docs/knowledge-base/docker/compose)).
`docker-compose.coolify.yml` does that, and Coolify's `.env` is then used only for
`${VAR}` interpolation.

| Service | Variables it receives |
|---|---|
| `db` | `POSTGRES_USER`, `POSTGRES_DB`, `POSTGRES_PASSWORD` (from `BLACKBOX_DB_PASSWORD`) |
| `api` | `BLACKBOX_DATABASE_URL`, bootstrap name/flag/keys, `BLACKBOX_REPLAY_ENABLED`, `BLACKBOX_LLM_*` |
| `checkout-demo` | `SDK_PROJECT_KEY` and fixed demo settings |
| `dashboard` | `DASHBOARD_API_READ_KEY` and fixed dashboard settings |
| `replay-sandbox` | none (`network_mode: none`, no `environment`, no `env_file`) |

Image layers: no Dockerfile declares `ARG`, so build arguments cannot reach a
layer, and the root `.dockerignore` keeps any `.env` out of the build context.

## 1. Record the current state (before changing anything)

```sh
# Container names of the running resource
docker ps --format '{{.Names}}' | grep -E 'db-|replay-sandbox-|dashboard-'

DB=<db container name>; SB=<replay-sandbox container name>; DASH=<dashboard container name>

# Volume names to reuse (names only); must match docker-compose.coolify.yml
docker inspect "$DB" -f '{{range .Mounts}}{{.Name}} -> {{.Destination}}{{println}}{{end}}'
docker inspect "$SB" -f '{{range .Mounts}}{{.Name}} -> {{.Destination}}{{println}}{{end}}'

# Proxy network name (usually "coolify")
docker inspect "$DASH" -f '{{range $k, $v := .NetworkSettings.Networks}}{{$k}}{{println}}{{end}}'

# Is Basic Auth active? Prints a count, not the hash
docker inspect "$DASH" -f '{{json .Config.Labels}}' | grep -c basicauth

# Backup the database
docker exec "$DB" pg_dump -U blackbox blackbox | gzip > /root/blackbox-$(date +%F-%H%M).sql.gz
```

## 2. Coolify settings

On the BlackBox resource:

1. **Stop** the resource. Do not select any option that deletes volumes.
2. **General**: Docker Compose Location `/docker-compose.coolify.yml`. Clear the
   domain fields; routing now comes from the file's labels.
3. **Advanced**:
   - Compose deployment: **Raw (deploy file as-is)**
   - Build arguments: **Managed manually in Dockerfile**
   - Predefined network: **off** (the file joins the proxy network itself)
4. **Environment Variables** (untick "Build Variable" on every secret):
   - keep: `BLACKBOX_DB_PASSWORD`, `BLACKBOX_DATABASE_URL`,
     `BLACKBOX_BOOTSTRAP_PROJECT_KEY`, `BLACKBOX_BOOTSTRAP_READ_KEY`,
     `SDK_PROJECT_KEY`, `DASHBOARD_API_READ_KEY`, `BLACKBOX_LLM_BASE_URL`,
     `BLACKBOX_LLM_API_KEY`, `BLACKBOX_LLM_MODEL`
   - add `DASHBOARD_TRUST_PROXY=true` (defaults to `false`; Traefik is the one
     trusted proxy in front of the dashboard)
   - no volume or network variables: Raw Compose rejects interpolated external
     names ("Invalid external Docker Compose volume"), so the file names them
     literally: `sonqvm6q9zegcsfaxfznceg5_db-data`,
     `sonqvm6q9zegcsfaxfznceg5_replay-inbox`,
     `sonqvm6q9zegcsfaxfznceg5_replay-outbox` and network `coolify`. If step 1
     shows other names, edit the file before deploying.
   - optional: `BLACKBOX_DOMAIN` (default `blackbox.ello.my.id`)
   - `BLACKBOX_REPLAY_ENABLED`: unset or `false`
   - Basic Auth, only if step 1 printed a non-zero count:
     `BLACKBOX_BASIC_AUTH_USERS` = htpasswd lines (`htpasswd -nbB <user> <password>`,
     comma-separated, no `$$` escaping) and
     `BLACKBOX_DASHBOARD_MIDDLEWARES=blackbox-auth,blackbox-compress`
5. **Deploy**. Missing variables stop the deploy (`:?`) instead of starting with
   empty values. External volumes that do not exist stop it instead of creating
   an empty database.

## 3. Verify (replay still disabled)

```sh
SB=$(docker ps --format '{{.Names}}' | grep replay-sandbox)
# Container configuration: variable NAMES only. Expect only GPG_KEY HOME HOSTNAME
# LANG PATH PIP_NO_CACHE_DIR PYTHON* entries.
docker inspect "$SB" -f '{{range .Config.Env}}{{println .}}{{end}}' | cut -d= -f1
# The runner's own fail-closed check; expect []
docker exec "$SB" python -c "import replay; print(replay.isolation_problems())"
# Interfaces; expect ['lo']
docker exec "$SB" python -c "import socket; print(sorted(n for _, n in socket.if_nameindex()))"
# Mounts; expect only the two replay volumes
docker inspect "$SB" -f '{{range .Mounts}}{{.Name}} -> {{.Destination}}{{println}}{{end}}'
# Image layers: expect 0
docker history --no-trunc --format '{{.CreatedBy}}' "$(docker inspect "$SB" -f '{{.Config.Image}}')" | grep -cE 'bb[kr]_|sk-|postgres(ql)?(\+[a-z]+)?://' || true
# Other services keep their own keys (names only)
for s in api- dashboard- checkout-demo-; do c=$(docker ps --format '{{.Names}}' | grep "$s"); echo "$c"; docker inspect "$c" -f '{{range .Config.Env}}{{println .}}{{end}}' | cut -d= -f1 | grep -E 'KEY|PASSWORD|DATABASE_URL'; done
# No host port anywhere
docker ps --format '{{.Names}} {{.Ports}}' | grep -E 'blackbox|replay|checkout|dashboard'
```

Then open `https://blackbox.ello.my.id/demo` (Basic Auth prompt if configured),
run a checkout and Analyze. Verify should still say replay is disabled.

From a checkout of this repository on the server, with Docker access, the full
isolation suite also runs against the live containers: point it at the deployed
project with `COMPOSE_PROJECT_NAME=<project>` and
`COMPOSE_FILE=docker-compose.coolify.yml` and run
`pytest tests/e2e/test_compose_isolation.py`.

## 4. Enable replay (only after step 3 is clean)

Set `BLACKBOX_REPLAY_ENABLED=true` and redeploy. If anything is ever injected
into the sandbox later, every verify run comes back INCONCLUSIVE with
`isolation_failed` and the failing check names; nothing executes.

## Rollback

1. Set `BLACKBOX_REPLAY_ENABLED=false` (or unset) and **Stop** the resource,
   keeping volumes.
2. General: Docker Compose Location back to `/docker-compose.yml`, restore the
   dashboard domain `https://blackbox.ello.my.id:3000`; Advanced: Compose
   deployment back to the default; re-enable Basic Auth in the UI if you used it.
3. Deploy. Normal mode reuses the same `<uuid>_...` volumes it created, so data
   is unchanged. If the database is damaged, restore the step 1 dump:
   `gunzip -c /root/blackbox-<stamp>.sql.gz | docker exec -i "$DB" psql -U blackbox blackbox`.
4. Normal mode injects every variable into the sandbox again, so keep replay
   disabled while rolled back; the sandbox's fail-closed check will also refuse
   jobs.

## Not verified here

This repository was tested with Docker Compose locally, not on Coolify. Three
Coolify behaviours are taken from its docs and issues and must be confirmed by
step 3: that raw mode adds no `env_file`, that it passes its `.env` for
interpolation, and that its Traefik uses entry points `http`/`https` and the
`letsencrypt` resolver. Coolify may show the resource status less precisely in
raw mode because it adds no `coolify.*` labels.
