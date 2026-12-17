# VPS SSL Manager v2

A Python CLI for managing Let's Encrypt **public IPv4** certificates on Ubuntu/Debian VPS hosts running **Docker + Nginx**. Developed from the CyberQuest 365 setup, but configurable for other projects.

> **Scope:** This is an operator-assisted deployment tool, **not** a fully unattended one-command installer. It installs host packages, validates ACME routing, requests certificates, deploys them to a mounted Docker-Nginx directory, and installs a renewal hook. It does **not** install Docker, edit your Compose/Nginx files automatically, manage DNS names, or guarantee compatibility with every Nginx image.

## Requirements

- Ubuntu/Debian host, Python 3.9+, root/sudo access
- Publicly routable IPv4 controlled by the operator
- Inbound TCP 80 for HTTP-01 validation and TCP 443 for HTTPS
- Running Docker Engine with an Nginx container and a bind-mounted certificate directory
- Certbot >= 5.4 (installed via Snap by `install-packages`)
- No third-party Python packages

## Quick start

```bash
python3 -m py_compile vps_ssl_manager_v2.py
sudo python3 vps_ssl_manager_v2.py install-packages
sudo python3 vps_ssl_manager_v2.py prepare --ip YOUR_PUBLIC_IP --project /path/to/project --container your-nginx-container
```

Apply the displayed Compose volume and Nginx HTTP-01 location changes manually. Recreate the **web service only** if necessary, then:

```bash
sudo python3 vps_ssl_manager_v2.py preflight --ip YOUR_PUBLIC_IP --project /path/to/project --container your-nginx-container
sudo python3 vps_ssl_manager_v2.py issue --staging --ip YOUR_PUBLIC_IP --project /path/to/project --container your-nginx-container
sudo python3 vps_ssl_manager_v2.py issue --ip YOUR_PUBLIC_IP --project /path/to/project --container your-nginx-container
sudo python3 vps_ssl_manager_v2.py deploy --ip YOUR_PUBLIC_IP --project /path/to/project --container your-nginx-container
sudo python3 vps_ssl_manager_v2.py install-hook --ip YOUR_PUBLIC_IP --project /path/to/project --container your-nginx-container
sudo /snap/bin/certbot renew --dry-run --run-deploy-hooks
```

For ACME registration notices, optionally add `--email you@example.org` to `issue`.

## CyberQuest 365 example

Defaults are `--ip 92.6.127.144`, `--project /home/ubuntu/cyberquest-365`, and `--container cyberquest-365-web-1`.

**This VPS already has a working production certificate and renewal hook.** Do **not** rerun `issue` or `install-hook` there just to inspect status. Use:

```bash
sudo python3 vps_ssl_manager_v2.py status
sudo /snap/bin/certbot renew --dry-run --run-deploy-hooks
```

## Commands

| Command | Effect |
| --- | --- |
| `install-packages` | `apt-get update`, install ca-certificates/curl/openssl/snapd, enable snapd socket, install/refresh Certbot snap |
| `prepare` | Create ACME health-check file; print required manual Compose/Nginx edits |
| `preflight` | Check Docker mounts, Nginx ACME location, and public HTTP challenge response |
| `issue --staging` | Obtain untrusted test IP certificate |
| `issue` | Obtain production short-lived IP certificate |
| `deploy` | Back up old cert/key, copy current production cert/key to bind mount, test/reload Nginx |
| `install-hook` | Install renewal deploy hook for copy and reload |
| `status` | Show Certbot certificates, curl TLS response, snap timer |

Use `python3 vps_ssl_manager_v2.py --help` for arguments.

## Expected Docker/Nginx layout

The container must have these bind mounts (adjust host paths to your project):

```yaml
services:
  web:
    volumes:
      - ./certs:/etc/nginx/certs:ro
      - ./acme-webroot:/var/www/acme:ro
```

Inside the port 80 Nginx `server` block:

```nginx
location ^~ /.well-known/acme-challenge/ {
    root /var/www/acme;
    default_type text/plain;
    try_files $uri =404;
}
location / { return 301 https://$host$request_uri; }
```

Do not leave an unconditional `return 301` at the `server` level. Your HTTPS server should reference `/etc/nginx/certs/server.crt` and `/etc/nginx/certs/server.key`. Preserve existing `/api/` proxy routes.

## Renewal

Let's Encrypt IP certificates are short-lived (approximately six days). Certbot Snap schedules renewals; the deploy hook must copy renewed files and reload the container. Test with `renew --dry-run --run-deploy-hooks`. A successful simulation is **not** proof of a future unattended renewal. Monitor expiry and renewal logs.

**Existing hook:** If you already installed `cyberquest-nginx.sh`, do not install a second hook for the same certificate. Use the existing working hook or disable it before switching.

## Safety and limitations

- Review any `apt`/`snap` package changes before running on production. Snap availability can vary by VPS provider.
- The script does not install Docker or change firewall rules. Do not expose databases or backend services unnecessarily.
- `deploy` overwrites `certs/server.crt` and `certs/server.key` after backing them up. Keep private keys and backups out of Git.
- `issue` is intended for initial issuance, not repeated forced renewal. Use Certbot's renewal mechanism for existing certificates.
- `install-hook` writes an executable root-owned script; inspect before use. Check for duplicate hooks.
- Current deploy workflow assumes the Nginx container reads cert files from the specified bind mount and runs `nginx -t`/`nginx -s reload`.
- For a different server architecture (host Nginx, Apache, Traefik, IPv6, domains), adapt the integration rather than using these defaults unchanged.
- Avoid sharing `docker compose config` output publicly: it can include database passwords and JWT secrets. Rotate secrets if exposed.

## Troubleshooting

- **Certbot 2.x still shown:** use `/snap/bin/certbot --version` to bypass the older APT binary.
- **HTTP 301 instead of ACME-OK:** verify location precedence and remove server-level redirect.
- **HTTP 404:** check bind mount, webroot path, and Nginx config.
- **AuthorizationError:** inspect `/var/log/letsencrypt/letsencrypt.log` and confirm port 80 is reachable externally.
- **Nginx fails reload:** inspect `docker exec CONTAINER nginx -t`, restore certificate backup if necessary.
- **Staging certificate:** do not deploy it; request a production certificate after successful validation.

## Testing

```bash
python3 -m py_compile vps_ssl_manager_v2.py
python3 -m unittest discover -s tests -v
```

CI validates Python syntax and CLI parsing only. **No production VPS integration test has been run on this packaged release.**
