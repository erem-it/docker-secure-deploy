# docker-secure-deploy

A small real service — a web view of my [ssh-log-analyzer](https://github.com/erem-it/ssh-log-analyzer)
report — packaged and deployed in Docker **with the defaults tightened**: non-root,
read-only filesystem, no capabilities, secrets as files, localhost-only port,
resource limits, image scanned with Trivy. Every claim below is checked from inside
the running container — output in [`verify.txt`](verify.txt).

> RU: деплой приложения в Docker с базовой защитой: не root, файловая система только
> для чтения, без capabilities, секреты файлами, порт только на localhost, лимиты,
> скан образа Trivy. Всё проверено изнутри контейнера.

## The service

`GET /` returns the masked SSH brute-force report for the logs mounted into the
container (Bearer token required), `GET /health` is for the healthcheck.
Flask + gunicorn, ~50 lines: [`app/main.py`](app/main.py).

## What is hardened and why

| Measure | Where | Why |
|---|---|---|
| Multi-stage build | `Dockerfile` | `git`, pip caches and build deps stay in the build stage; the runtime image has no compiler, no git, no pip. |
| `apt-get upgrade` + `pip uninstall pip` in runtime stage | `Dockerfile` | Base images lag behind Debian security fixes. Trivy: **60 → 49 HIGH**, the rest have no fix upstream yet. |
| Pinned versions | `requirements.txt` | Reproducible builds; an upstream release can't silently change the app. |
| Non-root user `app` (uid 999, no shell) | `Dockerfile`, compose `user:` | An RCE in the app gives an unprivileged user, not root. |
| App code owned by root, mode 0444 | `Dockerfile` | Even the app user can't modify its own code. |
| `read_only: true` + small `tmpfs /tmp` (noexec) | compose | Attacker can't drop files/binaries; `/tmp` can't execute. |
| `cap_drop: [ALL]` | compose | No Linux capabilities (CapEff = 0): no raw sockets, no chown, no bind <1024. |
| `no-new-privileges` | compose | setuid binaries can't raise privileges. |
| Logs mounted `:ro` | compose | The service needs to read `auth.log`, never to change it (an attacker would love to). |
| Secret via Docker secret file | compose `secrets:` | Not in the image, not in `docker inspect` env, not in git (`secrets/` is ignored). |
| Constant-time token compare | `app/main.py` | `hmac.compare_digest` — no timing leak. |
| Port on `127.0.0.1` only | compose `ports:` | Docker publishes ports *around* ufw. Binding to localhost keeps it private; access via SSH tunnel or a TLS reverse proxy. |
| `mem_limit`, `cpus`, `pids_limit` | compose | A bug or fork bomb can't take the whole host down. |
| Security headers (CSP `default-src 'none'`, `X-Frame-Options`, `nosniff`) | `app/main.py` | Defence in depth for the HTML page. |
| Healthcheck + `restart: unless-stopped` + log rotation | Dockerfile / compose | Recovers by itself and doesn't fill the disk with logs. |

> The ufw note matters: on a server with `ufw default deny incoming` (see
> [server-hardening](https://github.com/erem-it/server-hardening)), `-p 8000:8000`
> would **still be reachable from the internet**, because Docker writes its own
> iptables rules before ufw's. `127.0.0.1:8000:8000` avoids that.

## Verification (from `verify.txt`)

```
$ whoami                         -> app
$ touch /srv/x                   -> Read-only file system
$ touch /logs/x                  -> Read-only file system
$ env | grep -i token            -> (none)
$ grep CapEff /proc/1/status     -> 0000000000000000
$ grep NoNewPrivs /proc/1/status -> 1
$ command -v gcc git pip         -> (none)
Memory=128MiB NanoCpus=0.5 PidsLimit=64 ReadonlyRootfs=true CapDrop=[ALL]
127.0.0.1:8000->8000/tcp  (healthy)
GET / without token              -> 401
```

## Image scan

```bash
docker run --rm -v /var/run/docker.sock:/var/run/docker.sock aquasec/trivy \
  image --severity HIGH,CRITICAL ssh-report:1.0
```

| | HIGH | CRITICAL | Python packages |
|---|---:|---:|---:|
| `python:3.12-slim` as is | 60 | 0 | 0 |
| + `apt-get upgrade`, pip removed | **49** | 0 | 0 |

Full output: [`trivy_before.txt`](trivy_before.txt), [`trivy_after.txt`](trivy_after.txt).
The remaining 49 are in Debian base packages marked *affected* with no fixed version
yet — the next steps would be a distroless base or rebuilding weekly in CI.

## Run

```bash
mkdir -p secrets
python3 -c "import secrets;print(secrets.token_urlsafe(32))" > secrets/report_token.txt
docker compose up -d --build                    # reads /var/log on the host
LOG_DIR=./testlogs docker compose up -d --build # demo with sample logs

curl -H "Authorization: Bearer $(cat secrets/report_token.txt)" http://127.0.0.1:8000/
# from your laptop:  ssh -L 8000:127.0.0.1:8000 user@server  -> http://localhost:8000
```

On Ubuntu `auth.log` is `root:adm 0640`; run with `user: "999:4"` (group `adm`) or
grant read via ACL — don't run the container as root just to read logs.

## Next steps

- [ ] Distroless / `python:3.12-alpine` base to cut the remaining CVEs
- [ ] CI: build + Trivy on every push, weekly rebuild
- [ ] Caddy reverse proxy with automatic TLS in the same compose file
- [ ] Docker rootless mode on the host

## License

MIT
