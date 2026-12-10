# Hosting the site

Target: `https://marobo.vonallmen.co`. Static files only, no build step, served by the Caddy container of the Atrekos server on Hetzner.

- How the server hosts static sites, the one-time Atrekos change, and the step-by-step setup: [server/README.md](server/README.md)
- Caddy config for this site: [server/marobo.caddy](server/marobo.caddy), shared settings in [server/_static.caddy](server/_static.caddy)
- Workflow that uploads `site/` to `/srv/sites/marobo`: [deploy.yml](../.github/workflows/deploy.yml)

## Status, 10 Dec 2026

- Live since 25 Nov 2026, deployed by `.github/workflows/deploy.yml` on every push to `main` that touches `site/`.
- Renamed on 10 Dec 2026: the site was `oscar.vonallmen.co` and is now `marobo.vonallmen.co`. The old address forwards (`server/oscar-redirect.caddy`). Server steps: "Rename from oscar to marobo" in [server/README.md](server/README.md).
- DNS: Cloudflare zone `vonallmen.co`, proxied `A` and `AAAA` records for `marobo` and, for the redirect, `oscar`.

Cloudflare caches CSS, JavaScript, fonts and images at its edge. `_static.caddy` sends `Cache-Control` headers so a changed stylesheet is served right after a deploy.

Publishing or changing the public site needs Alex's go-ahead each time.
