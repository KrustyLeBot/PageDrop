# PageDrop

Self-hosted static HTML page hosting with an admin login. Upload a `.html` file (or a `.zip` of a whole site), give
it a name, and it is served at `/public/<name>/` for anyone or at `/private/<name>/` for logged-in users only.

```
https://hosting.example.com/                       admin: log in, upload, list and edit the pages
https://hosting.example.com/public/taiwan-voyage/  a public page
https://hosting.example.com/private/budget-2027/   a private page (login required)
```

One screen, no build step, no database: the pages are plain folders in the `/data` volume.

## Features

- **Login** from an Apache `htpasswd` file (bcrypt). Server-side sessions, revoked on
  logout or when the password changes. Brute-force throttle (5 failures per address, 30 in total, 15 minutes).
- **Upload** by drag and drop or file picker, with progress. A `.html` becomes the site's `index.html`; a `.zip` is
  unpacked (a single top folder is stripped, `__MACOSX` and `.DS_Store` are skipped, path traversal and symlinks are
  refused, the unpacked size is capped).
- **Edit** a page in place: rename it, switch it between public and private, replace its content, or delete it.
- **Optional password per page**: set it when publishing or in the edit panel (a *Générer* button makes a random one).
  Visitors who are not logged in get a password form before any file of the page is served; pages without a
  password stay open. Stored in `/data/state/passwords.json` (a 600 file, kept as typed so the admin page can show and
  copy it), wrong guesses are throttled per address and page. Only meaningful for public pages: private ones already
  need the login.
- Uploads are unpacked aside and swapped in with one rename: visitors never see half a site.

## Run it

`docker-compose.example.yml` and `.env.example` are ready for a Docker host behind a Cloudflare tunnel.

```sh
mkdir -p pagedrop/data pagedrop/auth && cd pagedrop
# copy docker-compose.example.yml to docker-compose.yml and .env.example to .env, then fill in .env
docker run --rm -i httpd:2.4-alpine htpasswd -inB -C 10 user > auth/htpasswd   # type the password, then Enter
sudo chown -R 1000:1000 data            # the PUID:PGID of .env
docker-compose up -d
```

The image is `ghcr.io/krustylebot/pagedrop:latest`, built by GitHub Actions on every push to `main`.

### Volumes

| Path    | What                                                                     |
|---------|--------------------------------------------------------------------------|
| `/data` | `sites/public/<name>/`, `sites/private/<name>/`, `state/` (secret, sessions), `tmp/` |
| `/auth` | `htpasswd`, read only. Re-read when it changes: no restart needed.       |

A page can also be added by hand: drop a folder with an `index.html` into `data/sites/public/` or
`data/sites/private/`. Names are lowercase letters, digits and dashes.

### Settings (`.env`)

| Variable                   | Default  | What                                                                  |
|----------------------------|----------|-----------------------------------------------------------------------|
| `PAGEDROP_TRUST_PROXY`     | `true`   | Read `CF-Connecting-IP` and `X-Forwarded-Proto` from the tunnel        |
| `PAGEDROP_TRUSTED_PROXIES` | (any)    | Only these networks may set those headers, e.g. `172.18.0.0/16`        |
| `PAGEDROP_COOKIE_SECURE`   | `auto`   | `auto`: Secure cookie over https; `true` or `false` to force it       |
| `PAGEDROP_SESSION_DAYS`    | `30`     | Session lifetime from the login, never extended                        |
| `PAGEDROP_MAX_UPLOAD_MB`   | `200`    | Largest upload (a zip may unpack to 4 times this)                     |
| `PAGEDROP_SANDBOX_PUBLIC`  | `false`  | Serve public pages in a CSP sandbox (see Security notes)              |
| `PAGEDROP_TITLE`           | PageDrop | Name shown in the admin page                                          |
| `PAGEDROP_SESSION_SECRET`  | (file)   | Signs sessions and CSRF tokens; generated into `/data/state/secret`   |

## Cloudflare

1. **Tunnel** (Zero Trust > Networks > Tunnels > your tunnel > Public hostnames): `hosting.example.com` to
   `http://pagedrop:8080`.
2. **Access** (Zero Trust > Access > Applications), two self-hosted applications on the same hostname:
   - `hosting.example.com` (the whole site) with your usual policy, e.g. allow your email with a 2FA identity
     provider.
   - `hosting.example.com/public/*` with a single **Bypass** policy for **Everyone**.

   Access applies the most specific path, so `/public/...` is open to anyone and everything else, the admin and
   `/private/...` included, sits behind Access first and then the app's own login.

## Security notes

- Only `/public/...` is reachable without Access. Those routes only read files under `data/sites/public/<name>/`:
  names are checked, `..`, encoded separators, dotfiles and symlinks out of the folder answer 404. A private page
  never answers on a public URL, and a missing private page asks for the login like an existing one.
- Zip uploads refuse absolute paths, `..`, and symlinks; the unpacked size and the file count are capped.
- The session cookie is HttpOnly, SameSite=Lax and, over https, `__Host-` prefixed (a sibling subdomain cannot plant
  it). Admin calls need a CSRF token and a same-origin request. The login is throttled and compared in constant time.
- Uploaded pages are served from the same origin as the admin page, so their JavaScript runs with the logged-in
  user's rights. Only upload pages you trust (yours). `PAGEDROP_SANDBOX_PUBLIC=true` serves public pages in a CSP
  sandbox (their scripts run, but cannot reach the admin); pages that use `localStorage` or cookies then break.
- The admin page sends a strict Content-Security-Policy and cannot be framed. `robots.txt` asks search engines to
  index nothing.
- On the LAN the published port skips Cloudflare Access (the app's login still applies): remove `ports:` from the
  compose file if the tunnel is the only way in you need.

## Development

```sh
python -m venv .venv && .venv/bin/pip install -r requirements.txt -r tests/requirements.txt
.venv/bin/python -m pytest -q
PAGEDROP_DATA=./data PAGEDROP_HTPASSWD=./auth/htpasswd PAGEDROP_COOKIE_SECURE=false .venv/bin/python -m pagedrop
```

Python 3.12, Starlette and uvicorn. The UI (French) is server-rendered HTML with a little vanilla JavaScript in
`pagedrop/pages.py`.
