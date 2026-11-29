# Deploying HIF for a private pilot

This guide runs the HIF gateway for one organisation: one Docker host, HTTPS through Caddy,
data in a Docker volume, JSON logs with secrets masked, and a daily backup. It is meant for
a pilot, not for a multi-tenant service.

## 1. Configure

```bash
cp .env.example .env
```

In `.env`, set at least:

| Variable | Value |
| --- | --- |
| `HIF_GATEWAY_API_KEY` | A random ASCII secret of at least 32 characters (`python -c "import secrets; print(secrets.token_urlsafe(48))"`) |
| One provider key | `MISTRAL_API_KEY`, `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`… (see [PROVIDERS.md](PROVIDERS.md)) |
| `HIF_SESSION_MAX_TOKENS`, `HIF_SESSION_MAX_CALLS`, `HIF_SESSION_MAX_COST_USD` | Spend limits per session |

Then export the public DNS name that points to the server: `export HIF_DOMAIN=hif.example.com`
(keep `localhost` to try it on your machine).

## 2. Start

```bash
docker compose up -d --build
curl https://$HIF_DOMAIN/healthz
```

- The `hif` container listens only on the internal Docker network. `HIF_GATEWAY_BEHIND_TLS_PROXY=true`
  allows that plain-HTTP bind because Caddy is the only way in.
- Caddy obtains and renews the Let's Encrypt certificate and forwards to `hif:8765`.
- The container runs as a non-root user with a read-only filesystem, no Linux capabilities
  and `no-new-privileges`. Data lives in the `hif-data` volume (`/data/hif.sqlite3`).

## 3. Logs

```bash
docker compose logs -f hif
```

Each line is one JSON object (`time`, `level`, `logger`, `message`, `event`, `session_id`,
`model`, token counts…). API keys, bearer tokens, JWTs and the values of every `*_KEY`,
`*_TOKEN`, `*_SECRET` environment variable are replaced by `[REDACTED]`. HIF never logs
prompts or model answers. Use `HIF_LOG_FORMAT=text` for readable lines and `HIF_LOG_LEVEL`
(`DEBUG`, `INFO`, `WARNING`) to change the level.

Useful events: `run_completed`, `run_failed`, `provider_error`, `provider_exception`,
`spend_guard_tripped`.

## 4. Spend guard

Counters are stored in the same SQLite database, so they survive restarts and are shared
by every HIF process using that file.

```bash
docker compose exec hif hif spend <session-id>           # counters and limits
docker compose exec hif hif spend <session-id> --reset   # lift a stop after review
```

## 5. Backups

```bash
docker compose exec hif python -c "import sqlite3; s=sqlite3.connect('/data/hif.sqlite3'); d=sqlite3.connect('/data/backup.sqlite3'); s.backup(d); d.close()"
docker compose cp hif:/data/backup.sqlite3 ./hif-$(date +%F).sqlite3
```

Schedule it daily (cron) and keep copies off the server. For a local install, use
`scripts/backup-hif-db.sh`, which also checks the copy's integrity and deletes copies older
than 14 days. To restore: `docker compose stop hif`, copy the backup to `/data/hif.sqlite3`
in the volume, `docker compose start hif`.

## 6. Update and roll back

```bash
git pull && docker compose up -d --build     # update
git checkout v0.4.0 && docker compose up -d --build   # roll back to a tagged version
```

Take a backup before every update.

## Limits of this setup

- One organisation per deployment; the gateway uses one shared API key (or OIDC, see
  [GATEWAY.md](GATEWAY.md)). Isolating several customers needs separate deployments.
- SQLite suits a pilot with a few concurrent users. Plan PostgreSQL before scaling out.
- Provider API usage is billed by each provider on your keys.
