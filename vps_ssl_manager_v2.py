#!/usr/bin/env python3
"""VPS SSL Manager v2: Ubuntu/Debian, public IPv4, Docker Compose + nginx.
Standard library only. Run as root. Use --help for commands.
"""
import argparse
import datetime as dt
import ipaddress
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import urllib.request


def cmd(argv, capture=False, check=True):
    print('+', ' '.join(map(str, argv)), flush=True)
    return subprocess.run(argv, text=True, capture_output=capture, check=check)


def require_root():
    if os.geteuid() != 0:
        raise RuntimeError('Run with sudo.')


def version_certbot(path):
    p = subprocess.run([str(path), '--version'], capture_output=True, text=True)
    m = re.search(r'certbot\s+(\d+)\.(\d+)', p.stdout + p.stderr)
    return tuple(map(int, m.groups())) if p.returncode == 0 and m else (0, 0)


def certbot():
    for path in ['/snap/bin/certbot', '/usr/local/bin/certbot', '/usr/bin/certbot']:
        if Path(path).exists() and version_certbot(path) >= (5, 4):
            return path
    raise RuntimeError('Certbot >= 5.4 not available. Run install-packages.')


def distro():
    data = {}
    for line in Path('/etc/os-release').read_text().splitlines():
        if '=' in line:
            k, v = line.split('=', 1)
            data[k] = v.strip('"')
    if data.get('ID') not in ('ubuntu', 'debian'):
        raise RuntimeError('Automatic installation supports Ubuntu/Debian only.')
    return data['ID']


def install_packages(a):
    require_root()
    distro()
    print('Installing Python runtime dependencies, OpenSSL, curl and snapd.')
    cmd(['apt-get', 'update'])
    cmd(['apt-get', 'install', '-y', 'ca-certificates', 'curl', 'openssl', 'snapd'])
    cmd(['systemctl', 'enable', '--now', 'snapd.socket'])
    if not Path('/snap/bin/snap').exists() and not shutil.which('snap'):
        raise RuntimeError('snap unavailable. Reboot if snapd requires it, then retry.')
    if not Path('/snap/bin/certbot').exists():
        cmd(['snap', 'install', 'certbot', '--classic'])
    else:
        cmd(['snap', 'refresh', 'certbot'])
    print('Certbot version:', version_certbot('/snap/bin/certbot'))
    if version_certbot('/snap/bin/certbot') < (5, 4):
        raise RuntimeError('Snap Certbot must be at least 5.4.')
    print('Docker is intentionally not installed automatically: it can change firewall and networking behavior.')
    print('Docker must already be installed for Docker mode.')


def context(a):
    require_root()
    ip = ipaddress.ip_address(a.ip)
    if ip.version != 4 or not ip.is_global:
        raise RuntimeError('A globally routable IPv4 address is required.')
    project = Path(a.project).resolve()
    if not project.is_dir():
        raise RuntimeError(f'Project directory does not exist: {project}')
    if not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_.-]*', a.container):
        raise RuntimeError('Invalid container name.')
    return project


def check_docker(a):
    if not shutil.which('docker'):
        raise RuntimeError('Docker CLI missing. Install Docker Engine/Compose separately.')
    cmd(['docker', 'inspect', a.container], capture=True)
    mounts = cmd(['docker', 'inspect', a.container, '--format', '{{range .Mounts}}{{println .Source "|" .Destination}}{{end}}'], capture=True).stdout
    return mounts


def preflight(a):
    project = context(a)
    mounts = check_docker(a)
    print('Container mounts:\n', mounts)
    acme = str(project / 'acme-webroot')
    certs = str(project / 'certs')
    if f'{acme} | /var/www/acme' not in mounts:
        raise RuntimeError(f'Missing ACME bind mount: {acme} -> /var/www/acme. Run prepare and apply Compose change.')
    if f'{certs} | /etc/nginx/certs' not in mounts:
        raise RuntimeError(f'Missing certificate bind mount: {certs} -> /etc/nginx/certs.')
    nginx = cmd(['docker', 'exec', a.container, 'nginx', '-T'], capture=True)
    config = nginx.stdout + nginx.stderr
    if '/.well-known/acme-challenge/' not in config or 'root /var/www/acme;' not in config:
        raise RuntimeError('Nginx ACME location missing. Run prepare and apply nginx change.')
    token = project / 'acme-webroot/.well-known/acme-challenge/health-check'
    token.parent.mkdir(parents=True, exist_ok=True)
    token.write_text('ACME-OK\n')
    url = f'http://{a.ip}/.well-known/acme-challenge/health-check'
    try:
        with urllib.request.urlopen(url, timeout=12) as response:
            content = response.read(64).decode().strip()
            if response.status != 200 or content != 'ACME-OK':
                raise RuntimeError(f'HTTP validation returned {response.status}: {content}')
    except Exception as e:
        raise RuntimeError(f'HTTP-01 preflight failed: {e}') from e
    print('HTTP-01 preflight passed.')


def prepare(a):
    project = context(a)
    token = project / 'acme-webroot/.well-known/acme-challenge/health-check'
    token.parent.mkdir(parents=True, exist_ok=True)
    token.write_text('ACME-OK\n')
    print('One-time Docker Compose web-service volume entry:')
    print(f'      - {project}/acme-webroot:/var/www/acme:ro')
    print('Keep existing certs volume. Add to nginx port-80 server:')
    print('''location ^~ /.well-known/acme-challenge/ {
    root /var/www/acme;
    default_type text/plain;
    try_files $uri =404;
}
location / { return 301 https://$host$request_uri; }''')
    print('Move any server-level return 301 into location /. Preserve other routes.')
    print('Apply Compose and nginx changes, then recreate ONLY web container.')
    print(f'Confirm: curl -fsS http://{a.ip}/.well-known/acme-challenge/health-check')


def issue(a):
    preflight(a)
    c = certbot()
    args = [c, 'certonly', '--non-interactive', '--agree-tos', '--preferred-profile', 'shortlived',
            '--webroot', '--webroot-path', str(Path(a.project).resolve() / 'acme-webroot'),
            '--ip-address', a.ip, '--cert-name', a.ip]
    if a.email:
        args.extend(['--email', a.email])
    else:
        args.append('--register-unsafely-without-email')
    if a.staging:
        args.append('--staging')
    cmd(args)
    print('Staging certificate only, do not deploy.' if a.staging else 'Production certificate requested. Run deploy.')


def check_prod_certificate(ip):
    src = Path('/etc/letsencrypt/live') / ip
    crt, key = src / 'fullchain.pem', src / 'privkey.pem'
    if not crt.exists() or not key.exists():
        raise RuntimeError('Missing certificate files.')
    issuer = cmd(['openssl', 'x509', '-in', str(crt), '-noout', '-issuer'], capture=True).stdout.upper()
    if any(word in issuer for word in ('STAGING', 'FAKE')):
        raise RuntimeError('Refusing to deploy staging certificate.')
    cmd(['openssl', 'x509', '-in', str(crt), '-noout', '-checkend', '3600'])
    details = cmd(['openssl', 'x509', '-in', str(crt), '-noout', '-ext', 'subjectAltName'], capture=True).stdout
    if f'IP Address:{ip}' not in details:
        raise RuntimeError('Certificate does not contain requested IP SAN.')
    return crt, key


def deploy(a):
    project = context(a)
    check_docker(a)
    crt, key = check_prod_certificate(a.ip)
    target = project / 'certs'
    if not target.is_dir():
        raise RuntimeError(f'Missing mounted certificate directory: {target}')
    timestamp = dt.datetime.now().strftime('%Y%m%d-%H%M%S')
    for name in ('server.crt', 'server.key'):
        old = target / name
        if old.exists():
            shutil.copy2(old, target / f'{name}.backup-{timestamp}')
    for source, name, mode in ((crt, 'server.crt', 0o644), (key, 'server.key', 0o600)):
        dest = target / name
        temp = target / f'.{name}.new'
        shutil.copyfile(source, temp)
        os.chmod(temp, mode)
        os.replace(temp, dest)
    cmd(['docker', 'exec', a.container, 'nginx', '-t'])
    cmd(['docker', 'exec', a.container, 'nginx', '-s', 'reload'])
    print('Deployed to Docker Nginx. Check curl -Iv https://' + a.ip)


def install_hook(a):
    project = context(a)
    check_docker(a)
    import shlex
    q = shlex.quote
    src = f'/etc/letsencrypt/live/{a.ip}'
    target = project / 'certs'
    hook = Path('/etc/letsencrypt/renewal-hooks/deploy') / f'vps-ssl-{a.ip}.sh'
    hook.parent.mkdir(parents=True, exist_ok=True)
    if hook.exists():
        shutil.copy2(hook, hook.with_suffix('.sh.bak'))
    body = f'''#!/bin/sh
set -eu
[ "${{RENEWED_LINEAGE:-}}" = {q(src)} ] || exit 0
install -m 644 {q(src + '/fullchain.pem')} {q(str(target / 'server.crt'))}
install -m 600 {q(src + '/privkey.pem')} {q(str(target / 'server.key'))}
docker exec {q(a.container)} nginx -t
docker exec {q(a.container)} nginx -s reload
'''
    hook.write_text(body)
    hook.chmod(0o700)
    cmd(['sh', '-n', str(hook)])
    print('Installed hook:', hook)
    print('WARNING: Remove/disable any older duplicate deploy hook for this same certificate.')
    print(f'Test: sudo {certbot()} renew --dry-run --run-deploy-hooks')


def status(a):
    context(a)
    cmd([certbot(), 'certificates'])
    cmd(['curl', '-Iv', '--max-time', '15', f'https://{a.ip}'])
    cmd(['snap', 'services', 'certbot'], check=False)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('action', choices=['install-packages', 'prepare', 'preflight', 'issue', 'deploy', 'install-hook', 'status'])
    p.add_argument('--ip', default='92.6.127.144')
    p.add_argument('--project', default='/home/ubuntu/cyberquest-365')
    p.add_argument('--container', default='cyberquest-365-web-1')
    p.add_argument('--email', help='Optional ACME registration email')
    p.add_argument('--staging', action='store_true')
    a = p.parse_args()
    try:
        {'install-packages': install_packages, 'prepare': prepare, 'preflight': preflight,
         'issue': issue, 'deploy': deploy, 'install-hook': install_hook, 'status': status}[a.action](a)
    except (RuntimeError, ValueError, OSError, subprocess.CalledProcessError) as e:
        print('ERROR:', e, file=sys.stderr)
        sys.exit(1)


if __name__ == '__main__':
    main()
