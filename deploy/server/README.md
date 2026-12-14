# Static sites on the Atrekos server

The Hetzner server (CX23, Ubuntu 26.04, `2.31.28.22`) runs Atrekos with Docker. Its Caddy container (`atrekos-caddy-1`) holds ports 80 and 443, so every other site on this server goes through the same Caddy.

The Caddy config and the compose file belong to the Atrekos release bundle and are rewritten on every Atrekos release. Static sites therefore live in a folder of their own, outside the bundle. After one change to Atrekos, adding or changing a site never touches Atrekos again.

| Site | Domain | Web root | Upload user | Caddy file | State |
|---|---|---|---|---|---|
| MaRobo | `marobo.vonallmen.co` | `/srv/sites/marobo` | `marobo-deploy` | `marobo.caddy` | Live. Called `oscar` until 10 Dec 2026; `oscar.vonallmen.co` forwards here (`oscar-redirect.caddy`) |
| Personal website | `www.vonallmen.co`, `vonallmen.co` forwards to it | `/srv/sites/www` | `www-deploy` | `www.caddy` | Live. Its contact form posts to a service of its own, outside `/srv/sites` (see "www.vonallmen.co" below) |

## Layout on the server

```
/srv/sites/                  root, 755. Mounted read-only into Caddy at the same path
├── caddy/                   root, 755. Imported by the Atrekos Caddyfile
│   ├── _static.caddy        shared settings: files, compression, security and cache headers
│   ├── marobo.caddy
│   ├── oscar-redirect.caddy old address, forwards to marobo.vonallmen.co
│   └── www.caddy            personal website, with one route to its contact form service
├── marobo/                  marobo-deploy, 755. Uploaded by GitHub Actions
└── www/                     www-deploy, 755
```

Each upload user can only rsync into its own folder (`rrsync` in its `authorized_keys`). It has no shell and is not in the `docker` group. Only root changes the Caddy files.

## Step 1: one-time change in the Atrekos repository

Make this where the bundle is built, so the next Atrekos release brings it. Two edits:

`docker-compose.yml`, service `caddy`, one more volume:

```yaml
      - /srv/sites:/srv/sites:ro
```

`caddy/Caddyfile`, one line at the end, after all Atrekos site blocks:

```
import /srv/sites/caddy/*.caddy
```

If the folder is empty or missing, Caddy logs a warning and starts normally, so Atrekos does not depend on these sites. The new volume needs the Caddy container recreated, not just reloaded, so atrekos.com is unreachable for a few seconds during that release.

Before the release, run Step 2 so the folder exists. After it:

```
cd /srv/atrekos
docker compose exec caddy caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile
```

## Step 2: prepare the folders and MaRobo

Copy this folder's files to the server, then as root:

```
sudo ./add-site.sh marobo "$(cat marobo_deploy.pub)"
sudo install -m 644 -o root -g root _static.caddy marobo.caddy /srv/sites/caddy/
```

`marobo_deploy.pub` is the public half of the deploy key made on the Mac:

```
ssh-keygen -t ed25519 -f ~/.ssh/marobo_deploy -N "" -C "marobo deploy"
```

## Step 3: secrets in the MaRobo repository

```
gh secret set DEPLOY_HOST --body "2.31.28.22"
gh secret set DEPLOY_USER --body "marobo-deploy"
gh secret set DEPLOY_PATH --body "."
gh secret set DEPLOY_KEY < ~/.ssh/marobo_deploy
ssh-keyscan -t ed25519 2.31.28.22 | gh secret set DEPLOY_KNOWN_HOSTS
```

`DEPLOY_PATH` is `.` because `rrsync` already pins uploads to the site's folder. If the Hetzner firewall allows SSH only from certain addresses, GitHub's runners will be blocked. In that case the workflow needs to run on one of the Atrekos self-hosted runners instead.

## Step 4: reload Caddy after a Caddy file changes

```
cd /srv/atrekos
docker compose exec caddy caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile
docker compose exec caddy caddy reload --config /etc/caddy/Caddyfile --adapter caddyfile
```

A reload does not drop connections. Uploading site files needs no reload.

## Rename from oscar to marobo (10 Dec 2026)

The robot was called Oscar until 10 December 2026. The site moves from `/srv/sites/oscar` and `oscar-deploy` to `/srv/sites/marobo` and `marobo-deploy`. The Cloudflare records for `marobo` exist already; the ones for `oscar` stay for the redirect. Do this before the rename pull request is merged, because the merge deploys.

On the Mac, in the repository folder:

```
ssh-keygen -t ed25519 -f ~/.ssh/marobo_deploy -N "" -C "marobo deploy"
scp deploy/server/add-site.sh deploy/server/marobo.caddy deploy/server/oscar-redirect.caddy ~/.ssh/marobo_deploy.pub <you>@2.31.28.22:~/
```

On the server:

```
sudo ./add-site.sh marobo "$(cat marobo_deploy.pub)"
sudo rsync -a /srv/sites/oscar/ /srv/sites/marobo/
sudo chown -R marobo-deploy:marobo-deploy /srv/sites/marobo
sudo install -m 644 -o root -g root marobo.caddy oscar-redirect.caddy /srv/sites/caddy/
sudo rm /srv/sites/caddy/oscar.caddy
```

Then Step 4 (validate and reload). Check: `curl -sI https://marobo.vonallmen.co` answers 200, `curl -sI https://oscar.vonallmen.co/plan.html` answers 301 with `location: https://marobo.vonallmen.co/plan.html`.

Back on the Mac, the secrets for the new upload user:

```
gh secret set DEPLOY_USER --body "marobo-deploy"
gh secret set DEPLOY_KEY < ~/.ssh/marobo_deploy
```

After the first deploy into `/srv/sites/marobo` has run, remove the old user and folder: `sudo deluser --remove-home oscar-deploy` and `sudo rm -r /srv/sites/oscar`. On the Mac, `~/.ssh/oscar_deploy` can go too.

## www.vonallmen.co

Live. The site's files come from the personal-website repository, uploaded by its own workflow as `www-deploy`. This is how it was set up, and how to set it up again:

1. On the server: `sudo ./add-site.sh www "$(cat www_deploy.pub)"`.
2. Deploy the site once into `/srv/sites/www`, with the same workflow as MaRobo and its own secrets.
3. `sudo install -m 644 -o root -g root www.caddy /srv/sites/caddy/`, then Step 4.
4. Cloudflare, zone `vonallmen.co`: proxied `A` and `AAAA` records for `www` and for the bare domain `vonallmen.co`, pointing at the server. The records for the bare domain do not affect email (iCloud MX and DKIM records stay as they are).
5. Open both addresses. The bare domain should forward to `https://www.vonallmen.co`.

Do step 4 last. Proxied records without a matching Caddy site show a Cloudflare error page.

**The contact form.** `www.caddy` sends one request, `POST /api/contact`, to the contact form service. That service is not a static site and nothing here installs it: it is a container of its own in `/srv/contact`, a compose project called `vonallmen-contact` that is attached to the Atrekos network `atrekos_web` so Caddy can reach it. Its code and the steps are in `contact/` of the personal-website repository. If it does not run, that one path answers 502 and the rest of the site is unaffected. Stop it before the whole Atrekos stack is ever taken down with `docker compose down`, because Docker will not remove a network that is in use.

Keep the site blocks in `www.caddy` here and in `contact/www.caddy` of the personal-website repository the same.

The shared security policy allows nothing from other servers. If the personal site needs something else, give `www.caddy` its own `header` lines instead of changing `_static.caddy`, which MaRobo uses too.

## Cloudflare zone vonallmen.co, settings as of 24 Nov 2026

SSL mode Full (strict), minimum TLS 1.2, email obfuscation off, Always Use HTTPS off (Caddy redirects to HTTPS itself). Records for these sites are proxied, so the server's address stays hidden behind Cloudflare, as it is for atrekos.com.

Since 14 Dec 2026 the zone also holds four DNS-only records under `notify.vonallmen.co` (SPF, DKIM, MX, DMARC). They belong to the sender of the contact form's mail. Deleting one stops that mail.
