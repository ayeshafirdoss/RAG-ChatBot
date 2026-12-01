# Host IP and database files to update

Use this list when moving this repo from **development** (`172.17.13.141`) to **production** (`localhost` app, `localhost` DB/Redis/Mongo), or the other way.

Do **not** change `172.17.13.199` (median SIP trunk). That IP is shared.

After changing `frontend/.env` or `frontend/.env.example`, rebuild nginx static files:

```bash
cd /var/www/html/livekit/frontend && npm run build
```

Or run everything with prompts / env vars:

```bash
cd /var/www/html/livekit
HOST_IP=localhost \
MYSQL_HOST=localhost \
REDIS_HOST=localhost \
MONGO_HOST=localhost \
bash bootstrap_host.sh all
```

On production, keep **that server’s** LiveKit API keys from `livekit-server.service` (`LIVEKIT_KEYS`). Do not copy development keys.

---

## Value map

| Role | Development | Production |
|---|---|---|
| App / LiveKit / API / UI / Qdrant | `172.17.13.141` | `localhost` |
| MariaDB / Redis / MongoDB | `localhost` | `localhost` |
| Median SIP trunk | `172.17.13.199` | `172.17.13.199` (leave) |

---

## Tracked in git (comes with pull)

These files are rewritten by `bootstrap_host.sh`.

### 1. `config/config.yaml`

Main Python API / agents config.

| Field | Development | Production |
|---|---|---|
| `livekit.http_url` | `http://172.17.13.141:7880` | `http://localhost:7880` |
| `livekit.ws_url` | `ws://172.17.13.141:7880` | `ws://localhost:7880` |
| `livekit.api_key` / `livekit.api_secret` | this host’s keys | production `LIVEKIT_KEYS` |
| `database.host` | `localhost` | `localhost` |
| `database.database` | `convoxcces_atp` | `convoxcces_atp` (same name) |
| `sip_database.host` | `localhost` | `localhost` |
| `sip_database.database` | `convox_sip_integration` | `convox_sip_integration` |
| `mongodb.uri` | `mongodb://localhost:27017` | `mongodb://localhost:27017` |

`sip_trunk.address` stays `172.17.13.199`.

### 2. `config/env_data.env`

Loaded by `livekit-api.service`.

| Field | Development | Production |
|---|---|---|
| `QDRANT_URL` | `http://172.17.13.141:6333` | `http://localhost:6333` |

### 3. `config/livekit.yaml`

| Field | Development | Production |
|---|---|---|
| `redis.address` | `localhost:6379` | `localhost:6379` |
| `keys` | this host’s key | production key |

### 4. `config/livekit-sip.yaml`

| Field | Development | Production |
|---|---|---|
| `ws_url` | `http://172.17.13.141:7880` | `http://localhost:7880` |
| `redis.address` | `localhost:6379` | `localhost:6379` |
| `nat_1_to_1_ip` comment / IP | this host NAT | production NAT if used |

### 5. `livekit.yaml`

Used by `/etc/systemd/system/livekit-server.service`.

| Field | Development | Production |
|---|---|---|
| `redis.address` | `localhost:6379` | `localhost:6379` |

### 6. `livekit-sip.yaml`

Used by `/etc/systemd/system/livekit-sip.service`.

| Field | Development | Production |
|---|---|---|
| `api_key` / `api_secret` | this host’s keys | production keys |
| `ws_url` | `ws://172.17.13.141:7880` | `ws://localhost:7880` |
| `redis.address` | `localhost:6379` | `localhost:6379` |

`outbound_trunk.address` stays `172.17.13.199`.

### 7. `systemd/livekit-egress.yaml`

Repo copy of egress config (running unit may use `/etc/livekit-egress.yaml`).

| Field | Development | Production |
|---|---|---|
| `redis.address` | `localhost:6379` | `localhost:6379` |
| `ws_url` | `ws://127.0.0.1:7880` | production LiveKit WS |

### 8. `frontend/.env.example`

| Field | Development | Production |
|---|---|---|
| `VITE_API_URL` | `http://172.17.13.141:8002` | `http://localhost:8002` |
| `VITE_WS_URL` | `ws://172.17.13.141:9180` | `ws://localhost:9180` |

---

## Not in git (set on each server)

Pull will **not** copy these. Create or edit them on production.

### 9. `Incoming/.env.local`

Used by `livekit-agent` / `livekit-agent-mahalaxmi` / incoming bot.

| Field | Development | Production |
|---|---|---|
| `LIVEKIT_URL` | `ws://172.17.13.141:7880` | `ws://localhost:7880` |
| `LIVEKIT_API_KEY` / `LIVEKIT_API_SECRET` | this host | production keys |
| `EXTERNAL_BOT_WS_URL` | `ws://172.17.13.141:8765` | `ws://localhost:8765` |

### 10. `frontend/.env`

Vite build-time env. Rebuild `frontend/dist` after edits.

| Field | Development | Production |
|---|---|---|
| `VITE_WS_URL` | `ws://172.17.13.141:9180` | `ws://localhost:9180` |
| `VITE_API_URL` | leave unset (same-origin) or production API URL | production API / domain |

---

## Host-only (not in this git repo)

Update on the production machine if those units exist there.

| File | What to change |
|---|---|
| `/etc/nginx/sites-enabled/default` | `server_name` (IP / hostname) |
| `/etc/livekit-egress.yaml` | `ws_url`, `redis.address`, API keys |
| `/etc/systemd/system/livekit-server.service` | `LIVEKIT_KEYS` |

Then: `systemctl daemon-reload` and restart `livekit-server`, `livekit-sip`, `livekit-api`, agents, bot, react.

---

## Do not treat as host-IP files

| File | Why |
|---|---|
| `requirements.txt` | Python pins only |
| `.gitignore` | ignore rules (`venv-user`) |
| `bootstrap_host.sh` | the switcher script itself |
| `Incoming/config/*.yaml` | unused copies; not what systemd runs |

---

## Quick check after switching

```bash
grep -nE '172\.17\.13\.141|172\.21\.22\.118|172\.21\.22\.124|host: |QDRANT_URL|LIVEKIT_URL|VITE_|mongodb://' \
  config/config.yaml \
  config/env_data.env \
  config/livekit.yaml \
  config/livekit-sip.yaml \
  livekit.yaml \
  livekit-sip.yaml \
  systemd/livekit-egress.yaml \
  frontend/.env.example \
  frontend/.env \
  Incoming/.env.local
```

API health: `curl -sS http://127.0.0.1:8002/health`
UI: `http://<HOST_IP>/`
