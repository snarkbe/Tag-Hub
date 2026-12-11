# tag-hub

Trigger automations by scanning NFC stickers with an Android phone.

MacroDroid reads the tag and sends `POST /scan/{tag_id}` to tag-hub. tag-hub runs the tag's
handlers in order (log, Apprise notification, ...), records the scan in SQLite, and answers with
one line of plain text, ready to show in an Android notification.

```
NFC tag ──► MacroDroid ──HTTP──► tag-hub ──► handlers (log, notify → Apprise → Discord, ...)
                                    │
                                    └──► SQLite (/data/tag-hub.db)
```

## API

Every endpoint except `/health` requires `Authorization: Bearer <token>`. Each device has its own
token. The device name is recorded with every scan. All responses are `text/plain`.

| Method | Path | Description |
|---|---|---|
| `POST` | `/scan/{tag_id}` | Runs the tag's handlers and records the scan. Optional JSON body, validated against the tag's `fields`. |
| `GET` | `/last/{tag_id}` | `Last scan: 2026-12-11 07:40 (gilles)` |
| `GET` | `/stats/{tag_id}?period=week\|month\|year` | Scan count, plus the sum and average of each numeric payload field. The default period is `month`. |
| `GET` | `/health` | `OK`, no auth. Used by the Docker healthcheck. |

Responses from `/scan`:

| Case | Status | Body |
|---|---|---|
| Success | 200 | `c5_fuel: Logged (liters=42.5, amount=74.8, km=121800) \| Notified` |
| A handler failed | 200 | `c5_fuel: Logged (...) \| notify failed: Apprise returned HTTP 424` |
| In cooldown | 200 | `Ignored (cooldown)`. Not recorded. |
| Missing or invalid token | 401 | `Unauthorized: missing or invalid token` |
| Unknown tag | 404 | `Unknown tag: foo` |
| Invalid body | 422 | `Invalid payload: km: Field required` |

Notes:

- **Periods** are calendar periods in `TIMEZONE`. `week` starts on Monday at 00:00, `month` on the
  1st, and `year` on January 1st.
- **Cooldown**: a scan less than `cooldown` seconds after the previous recorded scan of the same tag
  is ignored. The check is atomic, so two simultaneous scans record only one. Scans whose handlers
  failed still count.
- **Scan status**, stored in the database: `ok` (all handlers succeeded), `partial` (some failed),
  or `error` (all failed).
- **Timestamps** are stored in UTC and displayed in `TIMEZONE`.

## Configuration

### `.env`

See [.env.example](.env.example).

| Variable | Default | Description |
|---|---|---|
| `DEVICE_TOKENS` | (empty) | `gilles:xxx,partner:yyy`. Generate tokens with `python3 -c "import secrets; print(secrets.token_urlsafe(32))"` |
| `DEFAULT_COOLDOWN` | `30` | Seconds. Can be overridden per tag. |
| `APPRISE_URL` | (empty) | Base URL of the Apprise API instance, e.g. `http://192.168.0.8:8000` |
| `APPRISE_KEY` | (empty) | Key of the saved Apprise configuration. |
| `APPRISE_TAG` | (empty) | Optional. Without a tag, Apprise only notifies URLs that have no tag. |
| `TIMEZONE` | `Europe/Brussels` | Used for display and for stats periods. |
| `TAGS_FILE` | `/config/tags.yaml` | |
| `DB_PATH` | `/data/tag-hub.db` | |
| `LOG_LEVEL` | `INFO` | |
| `HTTP_TIMEOUT` | `10` | Seconds, for calls to external APIs. |

### `tags.yaml`

See [config/tags.example.yaml](config/tags.example.yaml). The file is **reloaded automatically**
when it changes. If the new version is invalid, an error is logged and the previous version stays
active.

```yaml
tags:
  c5_fuel:
    handlers: [log, notify]       # run in this order
    cooldown: 30                  # optional, seconds
    fields: {liters: float, amount: float, km: int}   # int, float, str or bool; all required
```

A body with unknown keys is rejected. Numeric strings such as `"42.5"` are accepted and converted,
which helps because MacroDroid variables are often sent as text.

### Handlers

| Name | Status | Description |
|---|---|---|
| `log` | ✅ | Records the scan. That happens for every tag anyway. Returns `Logged` and the payload. |
| `notify` | ✅ | `POST {APPRISE_URL}/notify/{APPRISE_KEY}`. The title is the tag id. The body is the results of the previous handlers plus the device. The type is `warning` if a previous handler failed. |
| `volvo_climate` | Phase 2 | Volvo Connected Vehicle API v2, climatization start. |
| `unraid_status` | Phase 3 | Array, disks and stopped containers. |

## Installation on Unraid

### 1. Build the image

The image is not published to a registry. Build it on the server:

```bash
cd /mnt/user/appdata
git clone https://github.com/snarkbe/tag-hub.git tag-hub-src
cd tag-hub-src
docker build -t tag-hub:latest .
```

To update later, run `git pull && docker build -t tag-hub:latest .`, then click **Force update**
on the container (or **Apply** in the template).

### 2. Prepare appdata

The container runs as `99:100` (nobody:users), so these folders must be writable by that user:

```bash
mkdir -p /mnt/user/appdata/tag-hub/{data,config}
cp /mnt/user/appdata/tag-hub-src/config/tags.example.yaml /mnt/user/appdata/tag-hub/config/tags.yaml
chown -R 99:100 /mnt/user/appdata/tag-hub
```

### 3. Install the template

```bash
cp /mnt/user/appdata/tag-hub-src/unraid/tag-hub.xml \
   /boot/config/plugins/dockerMan/templates-user/my-tag-hub.xml
```

Then go to **Docker → Add Container**, choose **tag-hub** under *Template*, fill in `DEVICE_TOKENS`
and `APPRISE_KEY`, and click **Apply**.

The template runs the container with `--user 99:100` (under *Extra Parameters*, advanced view).
The image does not read `PUID`/`PGID`: it starts directly as an unprivileged user and never runs as
root. To use a different user, change `--user` and the ownership of the appdata folders.

### 4. Check

```bash
curl http://192.168.0.8:8080/health                       # OK
curl -X POST -H "Authorization: Bearer <token>" http://192.168.0.8:8080/scan/pillbox
```

### docker compose (outside Unraid)

```bash
cp .env.example .env                              # then edit DEVICE_TOKENS, APPRISE_*
cp config/tags.example.yaml config/tags.yaml
docker compose up -d --build
curl http://localhost:8080/health
```

The SQLite database is stored in the named volume `tag-hub-data`.

## Exposure

### Option A: Tailscale only (recommended)

The Tailscale subnet router already advertises `192.168.0.0/24`, so the phone reaches
`http://192.168.0.8:8080` whenever Tailscale is active on it, at home or away.

- No port is open on the Internet, and nothing new is added to NPMPlus.
- The Bearer token is a second layer on top of Tailscale.
- Traffic is plain HTTP inside the tunnel, which WireGuard already encrypts.
- MacroDroid URL: `http://192.168.0.8:8080/scan/<tag_id>`.

Downside: if Tailscale is off on the phone, the scan fails. MacroDroid shows the error in the
notification, so you notice it right away.

### Option B: NPMPlus subdomain

Use this if you want the scan to work without Tailscale.

1. Create a proxy host, e.g. `tags.example.com` → `http://192.168.0.8:8080`, with a Let's Encrypt
   certificate and *Force SSL*.
2. **No oauth2-proxy / forward auth on `/scan`**: MacroDroid cannot complete an interactive login.
   The Bearer token is the authentication.
3. Add **rate limiting**. `limit_req_zone` must be declared in nginx's `http` context, before any
   server block. **Check the NPMPlus documentation for the custom include file loaded in the `http`
   context**; I could not verify its exact path. The directive:

   ```nginx
   limit_req_zone $binary_remote_addr zone=taghub:1m rate=10r/m;
   ```

   Then, in the proxy host's *Advanced* tab:

   ```nginx
   location / {
       limit_req zone=taghub burst=5 nodelay;
       limit_req_status 429;
       proxy_pass http://192.168.0.8:8080;
   }
   ```

4. Optional: don't expose `/stats` and `/last` publicly, and use them only through Tailscale.

With this option, use long random tokens (32+ bytes) and rotate them if a phone is lost: edit
`DEVICE_TOKENS` and restart the container.

## MacroDroid recipe

> Labels may differ slightly between MacroDroid versions. Reference:
> [Action: HTTP Request](https://wiki.macrodroid.com/wiki/index.php?title=Action%3A_HTTP_Request).

### Simple tag (pillbox, office_day, ...)

1. **Trigger**: *NFC Tag*. Scan the sticker to register it.
2. **Action**: *HTTP Request*
   - Method: `POST`
   - URL: `http://192.168.0.8:8080/scan/pillbox`
   - Header Params: key `Authorization`, value `Bearer <your token>`
   - Save the response body into a local string variable, e.g. `response`.
   - Block the next actions until the request completes.
3. **Action**: *Display Notification*, with the variable `response` as its text (insert it through
   the variables / magic text button).

The `response` variable will hold `pillbox: Logged`, `Ignored (cooldown)`, or the error message.
On a network failure, MacroDroid puts the error text in the variable.

### Variant with input: refuel (`c5_fuel`)

1. **Trigger**: *NFC Tag*.
2. Three **numeric input dialogs**, one per value (e.g. a variable action with *prompt for value*),
   storing into the local variables `liters`, `amount` and `km`.
3. **Action**: *HTTP Request*, as above, with the URL `.../scan/c5_fuel` and:
   - Content Body: type `application/json`
   - Body: `{"liters": "…", "amount": "…", "km": "…"}`, replacing each `…` with the matching
     variable through the magic text button. Quoted values are accepted: tag-hub converts them.
4. **Action**: *Display Notification* with `response`.

If a field is missing or invalid, the notification shows, for example,
`Invalid payload: km: Field required`, and nothing is recorded.

Monthly fuel total:
`GET http://192.168.0.8:8080/stats/c5_fuel?period=month` with the same `Authorization` header,
e.g. as a MacroDroid widget or shortcut:

```
c5_fuel, month since 2026-12-01: 2 scans | liters: sum 82.5, avg 41.25 | amount: sum 144.8, avg 72.4 | km: sum 242800, avg 121400
```

## Development

```bash
uv sync
uv run pytest
uv run uvicorn tag_hub.main:create_app --factory --reload --port 8080   # needs .env + TAGS_FILE
```

The tests never make real network calls: external APIs are mocked with respx.

To build behind a mirror (for example when Docker Hub rate-limits you), override the base image:
`docker build --build-arg PYTHON_IMAGE=mirror.gcr.io/library/python:3.12-slim -t tag-hub .`

## Layout

```
tag_hub/
  main.py        FastAPI app and routes
  config.py      settings (.env) and tags.yaml (auto-reload)
  auth.py        Bearer token per device
  db.py          SQLite schema and queries
  stats.py       calendar periods and aggregates
  handlers/      registry + one module per handler
tests/
config/tags.example.yaml
unraid/tag-hub.xml
```
