"""Only this step receives github.token. No docker, git, subprocess or tar extraction."""
from contextlib import closing
from datetime import datetime, timezone
from hashlib import sha256
from http.client import HTTPSConnection
import json
import os
from pathlib import Path
import re
import stat
from urllib.parse import urlsplit
from zipfile import ZipFile


def check(value):
    if not value:
        raise ValueError()


def api(path, *, archive=False, raw=False):
    with closing(HTTPSConnection('api.github.com', timeout=25)) as c:
        c.request('GET', '/repos/' + pins['repository'] + '/' + path, headers={
            'Authorization': 'Bearer ' + token, 'User-Agent': 'rc1-minimal',
            'Accept': 'application/vnd.github.raw+json' if raw else 'application/vnd.github+json',
            'X-GitHub-Api-Version': '2022-11-28'})
        with c.getresponse() as r:
            if archive:
                check(r.status == 302)
                location, = r.headers.get_all('Location')
                check(re.fullmatch(r'[!-~]{1,16384}', location))
                u = urlsplit(location)
                check(u.scheme == 'https' and u.path.startswith('/') and not u.path.startswith('//')
                      and u.query and not u.fragment and re.fullmatch(
                          r'[a-z0-9-]+\.(blob\.core\.windows\.net|actions\.githubusercontent\.com)', u.netloc))
                return u
            check(r.status == 200 and not r.getheader('Content-Encoding'))
            data = r.read(1048577)
            check(0 < len(data) <= 1048576)
            return data if raw else json.loads(data)


def source(p, name):
    run = api('actions/runs/' + str(p['run']))
    rid = pins['repository_id']
    for origin in [run['repository'], run['head_repository']]:
        check(origin['id'] == rid and origin['full_name'] == pins['repository'] and not origin['fork'])
    check((run['id'], run['event'], run['path'], run['run_attempt'], run['status'], run['conclusion'],
           run['head_branch'], run['head_sha'], run['head_commit']['id'], run['head_commit']['tree_id']) ==
          (p['run'], 'workflow_dispatch', '.github/workflows/release-image.yml', 1, 'completed', 'success',
           'main', p['commit'], p['commit'], p['tree']))
    art = api('actions/artifacts/' + str(p['artifact']))
    link = art['workflow_run']
    check((link['id'], link['repository_id'], link['head_repository_id'], link['head_branch'], link['head_sha'])
          == (p['run'], rid, rid, 'main', p['commit']))
    check(art['expired'] is False and datetime.now(timezone.utc) < datetime.fromisoformat(p['expires']))
    check((art['id'], art['name'], art['size_in_bytes'], art['digest'], art['expires_at']) ==
          (p['artifact'], name, p['zip_bytes'], 'sha256:' + p['zip_sha'], p['expires']))


def copy(src, path, length, expected):
    h = sha256()
    with path.open('xb') as dst:
        while length:
            block = src.read(min(length, 1048576))
            check(block and dst.write(block) == len(block))
            h.update(block)
            length -= len(block)
        check(not src.read(1) and h.hexdigest() == expected)


def prepare(key, p):
    tag = p['commit'] + '-ci-' + key
    name = 'rssnews-web-' + tag
    inner = name + '.tar.gz'
    source(p, name)
    print('SOURCE_OK', key, p['run'], p['artifact'], flush=True)
    u = api(f"actions/artifacts/{p['artifact']}/zip", archive=True)
    archive = root / (key + '.zip')
    with closing(HTTPSConnection(u.netloc, timeout=40)) as c:
        c.request('GET', u.path + '?' + u.query)  # no API token at the signed host
        with c.getresponse() as r:
            check(r.status == 200 and not r.getheader('Content-Encoding') and not r.getheader('Content-Range'))
            check((r.headers.get_all('Content-Length'), r.headers.get_all('Transfer-Encoding')) in
                  (([str(p['zip_bytes'])], None), (None, ['chunked'])))
            copy(r, archive, p['zip_bytes'], p['zip_sha'])
    print('ZIP_OK', key, p['zip_bytes'], p['zip_sha'], flush=True)
    with ZipFile(archive) as z:
        check(len(z.infolist()) == 3 and set(z.namelist()) == {'SHA256SUMS', 'build-manifest.json', inner})
        for entry in z.infolist():
            check(entry.orig_filename == entry.filename and entry.compress_type == 8 and not entry.flag_bits & 1
                  and stat.S_IFMT(entry.external_attr >> 16) in (0, stat.S_IFREG)
                  and (entry.file_size == p['tar_bytes'] if entry.filename == inner else 0 < entry.file_size <= 65536))
        check(z.read('SHA256SUMS') == f"{p['tar_sha']}  {inner}\n".encode())
        m = json.loads(z.read('build-manifest.json'))
        expected = dict(commit=p['commit'], tree=p['tree'], app_version=p['version'],
                        image='rssnews/web:' + tag, workflow_run=str(p['run']), workflow_job='image',
                        os='linux', architecture='amd64', archive_sha256=p['tar_sha'], image_id=p['config'],
                        docker_inspect_id=p['build_id'], staticfiles_manifest_sha256=p['static'],
                        manifest_digest='N/A (local docker archive; no registry manifest)')
        check(all(m[k] == v for k, v in expected.items()))
        with z.open(inner) as src:
            copy(src, root / (key + '.tar.gz'), p['tar_bytes'], p['tar_sha'])
    source(p, name)
    print('INNER_OK', key, p['tar_bytes'], p['tar_sha'], flush=True)


if __name__ == '__main__':
    try:
        os.umask(0o077)
        pins = json.loads(Path('drill/inputs.json').read_bytes())
        check(os.environ['HOST_KIND'] == 'github-hosted' and os.environ['GITHUB_RUN_ATTEMPT'] == '1'
              and os.environ['GITHUB_REPOSITORY'] == pins['repository'] and os.environ['GITHUB_REF'] == 'refs/heads/' + pins['branch'])
        token = os.environ.pop('READ_TOKEN')
        root = Path(os.environ['RUNNER_TEMP']) / ('rc1-' + os.environ['GITHUB_RUN_ID'])
        with root.with_suffix('.started').open('x') as journal:
            # A reservation alone never authorizes cleanup of a pre-existing directory.
            root.mkdir(mode=0o700)
            created = root.lstat()
            check(stat.S_ISDIR(created.st_mode) and created.st_uid == os.getuid())
            journal.write(f'prepare {root.name} {created.st_dev} {created.st_ino}\n')
        for key in ('417', '164'):
            prepare(key, pins['images'][key])
        for name, expected in pins['ops_at_164'].items():
            body = api('contents/deploy/ops/' + name + '?ref=' + pins['images']['164']['commit'], raw=True)
            check(sha256(body).hexdigest() == expected)
            (root / name).write_bytes(body)
        print('OPS_HASHES_OK', len(pins['ops_at_164']))
    except Exception as exc:
        print('PREPARE_HOLD', type(exc).__name__)
        raise SystemExit(1) from None
