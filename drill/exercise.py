"""Single GitHub-hosted VM. Fixed files only. Never print child output or exceptions."""
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import stat
import subprocess
import sys
import tarfile
import time

M = 1 << 20
DOCKER = '/usr/bin/docker'
HERE = Path(__file__).resolve().parent
P = json.loads((HERE / 'inputs.json').read_bytes())
IMAGES = P['images']
HISTORY = P['historical_runtime_417']
ID = r'sha256:[0-9a-f]{64}'
run_id = os.environ['GITHUB_RUN_ID']
project = 'rc1' + run_id
root = Path(os.environ['RUNNER_TEMP']) / ('rc1-' + run_id)
journal = root.with_suffix('.started')
network = project + '_default'
volumes = {'pg': '/var/lib/postgresql', 'redis': '/data'}
binding = {}
env = {'PATH': '/usr/bin:/bin', 'HOME': str(root), 'TMPDIR': str(root),
       'DOCKER_HOST': 'unix:///var/run/docker.sock', 'COMPOSE_DISABLE_ENV_FILE': '1'}
compose = [DOCKER, 'compose', '--project-name', project, '--env-file', str(root / 'empty.env'), '-f', str(root / 'stack.json')]
targets = {k: 'rssnews/web:' + v['commit'] + '-ci-' + k for k, v in IMAGES.items()}
loaded, infrastructure, members, points = {}, {}, {}, {}
fixture_key = 'RS:' + project
status = 'start'


def emit(event, **fields):
    print(json.dumps(dict(event=event, **fields), sort_keys=True), flush=True)


def check(test):
    if not test:
        raise ValueError()


def unique(pairs):
    result = {}
    for name, value in pairs:
        check(name not in result)
        result[name] = value
    return result


def parse(data):
    return json.loads(data, object_pairs_hook=unique)


def identity(cfg, key):
    p = IMAGES[key]
    variables = unique(row.split('=', 1) for row in cfg['Env'])
    check(variables['RUNTIME_COMMIT'] == p['commit'] and variables['APP_VERSION'] == p['version'])
    labels = cfg['Labels']
    check(labels['org.opencontainers.image.source'] == 'https://github.com/' + P['repository'])
    check([labels['org.opencontainers.image.' + x] for x in ('revision', 'version', 'tag')] ==
          [p['commit'], p['version'], targets[key].split(':')[1]])


def stage(label):
    global status
    status = label
    mem = int(re.search(r'MemAvailable:\s+(\d+)', Path('/proc/meminfo').read_text())[1]) // 1024
    disk = [os.statvfs(x) for x in (root.parent, '/var/lib/docker', HERE)]
    free = min(d.f_bavail * d.f_frsize // M for d in disk)
    emit('stage', name=label, free_mib=free, available_mib=mem)
    check(len(os.sched_getaffinity(0)) >= 4 and mem >= 8192 and free >= 60 * 1024
          and all(d.f_bavail > 0.15 * d.f_blocks and d.f_favail >= 100000 for d in disk))


def sha(data):
    return hashlib.sha256(data).hexdigest()


def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def cmd(*args, extra=None, stdin=None, timeout=180):
    # Do not spool inspect or management-command output to disk or to the runner log.
    result = subprocess.run(args, env=env | (extra or {}), stdin=stdin or subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=timeout, check=True)
    return result.stdout.decode().strip()


def docker(*args):
    return cmd(DOCKER, *args)


def inspect(kind, name):
    obj, = parse(docker(kind, 'inspect', name))
    return obj


def archive(key):
    p = IMAGES[key]
    path = root / (key + '.tar.gz')
    check(path.stat().st_size == p['tar_bytes'] and digest(path) == p['tar_sha'])
    blobs, metadata, seen = {}, {}, set()
    retained = total = 0
    with tarfile.open(path, 'r|gz') as tf:
        for m in tf:
            check(m.name not in seen and len(seen) < 512 and not m.issparse())
            seen.add(m.name)
            if m.isdir():
                check(m.name in ('blobs', 'blobs/sha256'))
                continue
            total += m.size
            check(m.isfile() and 0 < m.size and total <= 2048 * M)
            with tf.extractfile(m) as f:
                if m.size <= 2 * M:
                    retained += m.size
                    check(retained <= 32 * M)
                    data = f.read()
                    metadata[m.name] = data
                    h = sha(data)
                else:
                    h = hashlib.file_digest(f, 'sha256').hexdigest()
            if m.name not in ('index.json', 'manifest.json', 'oci-layout'):
                check(m.name == 'blobs/sha256/' + h)
                blobs['sha256:' + h] = m.size
    used = set()

    oci, v2 = 'application/vnd.oci.image.', 'application/vnd.docker.'
    indexes = (oci + 'index.v1+json', v2 + 'distribution.manifest.list.v2+json')
    leaves = (oci + 'manifest.v1+json', v2 + 'distribution.manifest.v2+json')
    configs = (oci + 'config.v1+json', v2 + 'container.image.v1+json')
    layers = (oci + 'layer.v1.tar', oci + 'layer.v1.tar+gzip', v2 + 'image.rootfs.diff.tar.gzip')

    def platform(d):
        check(d['os'] == 'linux' and d['architecture'] == 'amd64'
              and d.get('variant', '') in ('', 'v1') and not d.get('os.version')
              and not d.get('os.features') and not d.get('features'))

    def blob(d, kinds):
        ident = d['digest']
        check(d['mediaType'] in kinds and type(d['size']) is int and blobs[ident] == d['size']
              and not {'urls', 'data', 'artifactType'} & d.keys())
        if 'platform' in d:
            platform(d['platform'])
        used.add(ident)
        return 'blobs/sha256/' + ident[7:]

    def document(d, kinds):
        obj = parse(metadata[blob(d, kinds)])
        check(obj['schemaVersion'] == 2 and obj['mediaType'] == d['mediaType']
              and not {'artifactType', 'subject'} & obj.keys())
        return obj

    check(parse(metadata['oci-layout']) == {'imageLayoutVersion': '1.0.0'})
    index = parse(metadata['index.json'])
    check(index['schemaVersion'] == 2 and index.get('mediaType', indexes[0]) == indexes[0]
          and not {'artifactType', 'subject'} & index.keys())
    top, = index['manifests']
    check(top['digest'] == p['build_id'])
    leaf = top
    if top['mediaType'] in indexes:
        leaf, = document(top, indexes)['manifests']
    image = document(leaf, leaves)
    save, = parse(metadata['manifest.json'])
    check('manifests' not in image and image['config']['digest'] == p['config']
          and blob(image['config'], configs) == save['Config'])
    check(save['RepoTags'] == [targets[key]] and save['Layers'] == [blob(x, layers) for x in image['layers']]
          and used == blobs.keys())
    config = parse(metadata[save['Config']])
    platform(config)
    identity(config['config'], key)
    diffs = config['rootfs']['diff_ids']
    check(config['rootfs']['type'] == 'layers' and
          len(diffs) == len(save['Layers']) > 0 and all(re.fullmatch(ID, x) for x in diffs))
    emit('archive', key=key, build=p['build_id'], leaf=leaf['digest'], config=p['config'], layers=len(diffs))
    return path, diffs


def load(key):
    p, ref = IMAGES[key], targets[key]
    path, diffs = archive(key)
    check(not docker('image', 'ls', '-q', ref))
    docker('image', 'load', '-i', str(path))
    image = inspect('image', ref)
    actual = image['Id']
    check(re.fullmatch(ID, actual))
    emit('loaded', key=key, ref=ref, actual=actual, build=p['build_id'],
         historical_417_match=(actual == HISTORY) if key == '417' else None)
    loaded[key] = actual
    check(image['Os'] == 'linux' and image['Architecture'] == 'amd64' and image['RootFS']['Layers'] == diffs
          and ref in image['RepoTags'] and not image['Config'].get('Volumes'))
    identity(image['Config'], key)


def inventory():
    # Names catch foreign/unlabelled resources; labels catch nonstandard names.
    label = 'label=com.docker.compose.project=' + project
    nets = docker('network', 'ls', '--format', '{{.Name}}').splitlines()
    vols = docker('volume', 'ls', '-q').splitlines()
    return dict(network=network in nets, volumes=any(project + '_' + s in vols for s in volumes),
                labelled_net=bool(docker('network', 'ls', '-q', '--filter', label)),
                labelled_vol=bool(docker('volume', 'ls', '-q', '--filter', label)),
                containers=bool(docker('ps', '-aq', '--filter', label)), scratch=bool(scratch()))


def empty():
    check(not any(inventory().values()) and not docker('ps', '-aq'))


def resources():
    net = inspect('network', network)
    check(net['Name'] == network and net['Driver'] == 'bridge' and net['Internal'] is True
          and net['Labels']['com.docker.compose.project'] == project
          and net['Labels']['com.docker.compose.network'] == 'default'
          and re.fullmatch('[0-9a-f]{64}', net['Id']))
    observed = {'network': net['Id']}
    for service in volumes:
        name = project + '_' + service
        vol = inspect('volume', name)
        check(vol['Name'] == name and vol['Labels']['com.docker.compose.project'] == project
              and vol['Labels']['com.docker.compose.volume'] == service and vol['Driver'] == 'local'
              and not vol.get('Options') and vol['CreatedAt'] and vol['Mountpoint'])
        observed[service] = dict(name=name, created=vol['CreatedAt'], mount_sha=sha(vol['Mountpoint'].encode()))
    return observed


def owned_stage():
    log = journal.lstat()
    check(stat.S_ISREG(log.st_mode) and log.st_uid == os.getuid() and log.st_nlink == 1)
    current = root.lstat()
    check(stat.S_ISDIR(current.st_mode) and current.st_uid == os.getuid())
    prefix = f'prepare {root.name} {current.st_dev} {current.st_ino}\n'.encode('ascii')
    record = journal.read_bytes()
    check(record in (prefix, prefix + b'stack\n'))
    return record == prefix + b'stack\n'


def services():
    for key, ref in P['services'].items():
        docker('pull', '--platform', 'linux/amd64', ref)
        obj = inspect('image', ref)
        repo = ref.split(':')[0]
        pin, = [x for x in obj['RepoDigests'] if re.fullmatch(r'(?:docker\.io/library/)?' + repo + '@' + ID, x)]
        check(obj['Os'] == 'linux' and obj['Architecture'] == 'amd64' and
              re.fullmatch(ID, obj['Id']) and inspect('image', pin)['Id'] == obj['Id'])
        infrastructure[key] = (pin, obj['Id'])
        emit('dependency', source=ref, pinned=pin, actual=obj['Id'])
    password = secrets.token_hex(32)
    media = root / 'synthetic'
    media.mkdir()
    media.chmod(0o777)  # UID 1000 in web; parent is private on the VM
    stack = {'networks': {'default': {'internal': True}}, 'volumes': {'pg': {}, 'redis': {}}, 'services': {
        'pg': dict(image=infrastructure['pg'][0], mem_limit='384m', cpus=0.45,
                   environment=dict(POSTGRES_PASSWORD=password, POSTGRES_USER='newsblur'),
                   volumes=['pg:/var/lib/postgresql']),
        'redis': dict(image=infrastructure['redis'][0], mem_limit='128m', cpus=0.2,
                      command=['redis-server', '--port', '6579'], volumes=['redis:/data']),
        'web': dict(image='${APP_REF:?required}', mem_limit='1024m', cpus=1.0, user='1000:1000',
                    entrypoint=['/bin/sh', '-c', 'exec newsblur_web/entrypoint.sh'], stop_grace_period='30s',
                    volumes=[str(media) + ':/srv/newsblur/media/rc1-drill'],
                    environment=dict(SECRET_KEY=secrets.token_hex(48), ALLOWED_HOSTS='drill.invalid',
                                     NEWSBLUR_URL='https://drill.invalid', POSTGRES_HOST='pg', REDIS_HOST='redis',
                                     POSTGRES_PASSWORD=password, REDIS_PORT='6579', DOCKERBUILD='True',
                                     DJANGO_SETTINGS_MODULE='newsblur_web.settings_production', ATTACK_BAN_PROXY_HOPS='1',
                                     AI_ENABLED='False', AI_WORKER_ENABLED='False', PUSH_ENABLED='False',
                                     EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
                                     GUNICORN_THREADS='4', GUNICORN_WORKERS='1'),
                    healthcheck=dict(test=['CMD', 'curl', '-fsS', '-o', '/dev/null', '-H', 'Host: drill.invalid',
                                           'http://127.0.0.1:8000/_health/live'], interval='5s', timeout='4s', retries=12))}}
    for service in stack['services'].values():
        service.update(pull_policy='never', restart='no')
    (root / 'empty.env').touch(exist_ok=False)
    (root / 'stack.json').write_text(json.dumps(stack))
    env['APP_REF'] = targets['417']
    empty()
    check(not owned_stage())
    with journal.open('a') as record:
        record.write('stack\n')
    check(owned_stage())
    cmd(*compose, 'up', '-d', '--pull', 'never', 'pg', 'redis')
    binding.update(resources())
    for service in ('pg', 'redis'):
        members[service] = cid(service)
    emit('bound', **binding)
    deadline = time.monotonic() + 90
    while True:
        try:
            docker('exec', members['pg'], 'pg_isready', '-h', '127.0.0.1', '-U', 'newsblur')
            if sql('SELECT 1') == '1' and redis('PING') == 'PONG':
                break
        except subprocess.CalledProcessError:
            pass
        check(time.monotonic() < deadline)
        time.sleep(2)


def cid(service):
    obj = inspect('container', cmd(*compose, 'ps', '-q', service))
    check(obj['Config']['Labels']['com.docker.compose.project'] == project and
          obj['Config']['Labels']['com.docker.compose.service'] == service and
          list(obj['NetworkSettings']['Networks']) == [network] and
          obj['NetworkSettings']['Networks'][network]['NetworkID'] == binding['network'] and
          not obj['HostConfig']['Dns'] and re.fullmatch('[0-9a-f]{64}', obj['Id']) and
          not obj['HostConfig']['PortBindings'] and obj['State']['Running'] and
          not obj['State']['OOMKilled'] and obj['RestartCount'] == 0)
    mount, = obj['Mounts']
    check(mount['RW'] is True)
    if service != 'web':
        check(obj['Image'] == infrastructure[service][1] and mount['Type'] == 'volume'
              and mount['Destination'] == volumes[service] and mount['Name'] == binding[service]['name']
              and sha(mount['Source'].encode()) == binding[service]['mount_sha'])
    else:
        check(mount['Type'] == 'bind' and mount['Source'] == str(root / 'synthetic')
              and mount['Destination'] == '/srv/newsblur/media/rc1-drill')
    return obj['Id']


def discovery(key, rollback):
    # Resolve via Docker's embedded DNS and connect only after exact endpoint comparison.
    code = '''import socket,sys
for name,port,ip in [('pg',5432,sys.argv[1]),('redis',6579,sys.argv[2])]:
    addresses = {a[4][0] for a in socket.getaddrinfo(name, port, type=socket.SOCK_STREAM)}
    if addresses != {ip}:
        raise SystemExit(1)
    with socket.create_connection((ip, port), timeout=5) as conn:
        if conn.getpeername()[:2] != (ip,port):
            raise SystemExit(1)
'''
    endpoints = [inspect('container', members[s])['NetworkSettings']['Networks'][network]['IPAddress']
                 for s in ('pg', 'redis')]
    check(all(endpoints) and len(set(endpoints)) == 2)
    web('python', '-IBS', '-c', code, *endpoints)
    emit('discovery', key=key, rollback=rollback, network=binding['network'], pg=True, redis=True)


def sql(query, db='newsblur'):
    return docker('exec', members['pg'], 'psql', '-X', '-U', 'newsblur', '-d', db, '-v', 'ON_ERROR_STOP=1', '-qAtc', query)


def redis(*args):
    return docker('exec', members['redis'], 'redis-cli', '-p', '6579', '--raw', *args)


def web(*args):
    return docker('exec', members['web'], *args)


def schema():
    applied = parse(web('python', 'manage.py', 'migration_audit', '--schema', '--json'))['applied']
    live = sql("select app||'.'||name from django_migrations order by app,name").splitlines()
    check(applied == live and len(applied) == len(set(applied)) > 0 and
          'profile.0005_rotate_secret_tokens' in live)
    web('python', 'manage.py', 'migrate', '--check', '--noinput')
    return sha('\n'.join(live).encode())


def probe(key):
    check(resources() == binding)
    for service in members:
        check(cid(service) == members[service])
    c = inspect('container', members['web'])
    identity(c['Config'], key)
    check(c['State']['Health']['Status'] == 'healthy' and c['Image'] == loaded[key]
          and inspect('image', targets[key])['Id'] == loaded[key])
    for path in ('_health/live', '_health/ready', '_health/worker', 'welcome'):
        code = web('curl', '--max-time', '5', '-sS', '-H', 'Host: drill.invalid', '-H', 'X-Forwarded-Proto: https',
                   '-o', '/dev/null', '-w', '%{http_code}', 'http://127.0.0.1:8000/' + path)
        check(code == '200' or (path == 'welcome' and code in ('301', '302')))
    check(web('sha256sum', 'static/staticfiles.json').split()[0] == IMAGES[key]['static'])


def switch(key, *, bootstrap=False, rollback=False):
    stage('rollback-417' if rollback else 'start-' + key)
    check(resources() == binding and all(cid(s) == members[s] for s in volumes))
    old = members.get('web')
    if old:
        cmd(*compose, 'stop', 'web')
        state = inspect('container', old)['State']
        check(not state['Running'] and not state['OOMKilled'] and state['ExitCode'] == 0)
    check(inspect('image', targets[key])['Id'] == loaded[key])
    env['APP_REF'] = targets[key]
    manage = [*compose, 'run', '--rm', '-T', '--no-deps', '--entrypoint', 'python', 'web', 'manage.py']
    if not bootstrap:
        pending = parse(cmd(*manage, 'migration_audit', '--pending', '--json'))
        check(pending['pending_only'] is True and pending['migrations'] == [])
        for field in ('pending_count', 'unacknowledged_count', 'irreversible_count', 'destructive_count'):
            check(type(pending[field]) is int and pending[field] == 0)
        emit('pending', key=key, count=0, unacknowledged_count=0, irreversible_count=0, destructive_count=0)
    if not rollback:
        cmd(*manage, 'migrate', '--noinput')
        emit('migrated', key=key)
    else:
        check(key == '417' and old and len(points) == 2)
        cmd(*manage, 'migrate', '--check', '--noinput')
    started = time.time()
    cmd(*compose, 'up', '-d', '--pull', 'never', '--no-deps', '--force-recreate', 'web')
    new = members['web'] = cid('web')
    c = inspect('container', new)
    check(re.fullmatch(ID, c['Image']))
    emit('running', key=key, ref=targets[key], actual=c['Image'], rollback=rollback)
    check(new != old and c['Image'] == loaded[key] and c['Config']['Image'] == targets[key])
    identity(c['Config'], key)
    discovery(key, rollback)
    while True:
        heartbeat = float(redis('GET', 'newsblur:worker:heartbeat') or 0)
        if started <= heartbeat <= time.time() and inspect('container', new)['State']['Health']['Status'] == 'healthy':
            break
        check(time.time() - started < 180)
        time.sleep(3)
    probe(key)
    current = schema()
    emit('healthy', key=key, schema=current, fresh_worker=True, rollback=rollback,
         applied_required='profile.0005_rotate_secret_tokens')
    return current


def marker(key):
    return project + 'ci' + key


def rows(db='newsblur'):
    return sql("SELECT id,name FROM auth_group WHERE name LIKE '" + project + "ci%' ORDER BY name", db).splitlines()


def continuity(samples):
    check(rows() == [f'{samples[k]}|{marker(k)}' for k in sorted(samples)])
    check(sorted(redis('SMEMBERS', fixture_key).splitlines()) == sorted(marker(k) for k in samples))
    for key in IMAGES:
        path = 'media/rc1-drill/' + marker(key)
        if key in samples:
            check(web('sha256sum', path).split()[0] == sha(marker(key).encode()))
        else:
            web('test', '!', '-e', path)
    emit('data_checked', keys=list(samples), stores=['postgres', 'redis', 'synthetic_media'])


def write(key, samples):
    continuity(samples)
    value = marker(key)
    web('python', 'manage.py', 'shell', '-c',
        f'from django.contrib.auth.models import Group; Group.objects.create(name={value!r})')
    pk = int(sql(f"SELECT id FROM auth_group WHERE name='{value}'"))
    check(pk > 0 and pk not in samples.values() and redis('SADD', fixture_key, value) == '1')
    web('python', '-c', f"with open('media/rc1-drill/{value}', 'xb') as f: f.write(b'{value}')")
    samples[key] = pk
    emit('write', key=key, group_pk=pk, redis_added=1, media_sha=sha(value.encode()))
    continuity(samples)


def verify_point(key):
    out = root / ('full-' + key)
    cmd('/usr/bin/python3', '-IBS', str(root / 'backup_verified.py'), 'check', str(out))
    check(digest(out / '.verified') == points[key])


def backup(key, samples, expected_schema):
    stage('pre-rollback-full' if key == '164' else 'pre-upgrade-full')
    probe(key)
    check(schema() == expected_schema)
    continuity(samples)
    out = root / ('full-' + key)
    out.mkdir()
    opts = dict(PATH=str(root / 'bin') + ':/usr/bin:/bin', PG_CONTAINER=members['pg'],
                REDIS_CONTAINER=members['redis'], WEB_CONTAINER=members['web'], CHECK_IMAGE=infrastructure['verifier'][0],
                DRILL_PROJECT=project, CHECK_ID=infrastructure['verifier'][1], PYTHONDONTWRITEBYTECODE='1', BACKUP_DIR=str(out),
                MANIFEST=str(out / 'manifest.json'), REDIS_DUMP=str(out / 'redis.rdb'), MEDIA_TAR=str(out / 'media.tar.gz'))
    started = int(time.time())
    cmd('/bin/bash', str(root / 'backup-all.sh'), str(out), extra=opts, timeout=300)
    check(not (out / '.verified').exists())
    doc = parse((out / 'manifest.json').read_bytes())
    check(doc['manifest_version'] == 4 and doc['source']['runtime_commit'] == IMAGES[key]['commit'] and
          doc['media']['files'] > 0 and doc['postgres']['tables'] > 0)
    result = cmd('/bin/bash', str(root / 'verify-backup.sh'), str(out / 'postgres.dump'), extra=opts, timeout=300)
    check('[verify] gates: postgres=PASS (restore/manifest) redis=PASS media=PASS' in result.splitlines()
          and '[verify] PASS:' in result and not any(x in result for x in ('PARTIAL', 'NOT_VERIFIED', 'FAIL')))
    verified = parse((out / '.verified').read_bytes())
    check(set(verified['files']) == {'postgres.dump', 'redis.rdb', 'media.tar.gz', 'manifest.json',
                                     'redis-dbs.txt', 'redis-dbs.json', 'redis-ttl.json', 'media-members.json'})
    check(all(re.fullmatch('[0-9a-f]{64}', h) for h in verified['files'].values()))
    check(verified['manifest_version'] == 4 and started <= datetime.fromisoformat(doc['created_at']).timestamp()
          <= datetime.fromisoformat(verified['verified_at']).timestamp() <= time.time())
    # Additional direct evidence for our fixtures, including the restored DB, never the active DB.
    db = 'rc1probe' + key
    sql('CREATE DATABASE ' + db, 'postgres')
    try:
        with (out / 'postgres.dump').open('rb') as f:
            cmd(DOCKER, 'exec', '-i', members['pg'], 'pg_restore', '-U', 'newsblur', '-d', db,
                '--exit-on-error', '--no-owner', '--no-privileges', stdin=f)
        check(rows(db) == rows())
    finally:
        sql('DROP DATABASE ' + db, 'postgres')
    rs = '\n'.join('0\0' + fixture_key + '\0' + marker(k) for k in sorted(samples))
    check(doc['redis']['rs_keys'] == 1 and doc['redis']['rs_members_digest'] == sha(rs.encode()))
    restored = root / ('recovered-' + key)
    cmd('/usr/bin/python3', '-IBS', str(root / 'safe_extract_media.py'), str(out / 'media.tar.gz'), str(restored))
    directory = restored / 'media/rc1-drill'
    check(not directory.is_symlink() and sorted(x.name for x in directory.iterdir()) == sorted(marker(k) for k in samples))
    for k in samples:
        file = directory / marker(k)
        check(not file.is_symlink() and file.read_bytes() == marker(k).encode())
    check(not sql("SELECT datname FROM pg_database WHERE datname LIKE 'newsblur_restore_check_%' "
                  "OR datname LIKE 'newsblur_backup_digest_%' OR datname LIKE 'rc1probe%'", 'postgres'))
    check(not scratch())
    probe(key)
    continuity(samples)
    points[key] = digest(out / '.verified')
    check(len(set(points.values())) == len(points))
    for saved in points:
        verify_point(saved)
    emit('restored', source=key, keys=list(samples), marker=points[key], postgres=True, redis=True, media=True)
    emit('full_verified', source=key, commit=doc['source']['runtime_commit'], created=doc['created_at'],
         verified=verified['verified_at'], manifest=verified['manifest_sha256'], sums=verified['sums_sha256'],
         marker=points[key], files=verified['files'])


def scratch():
    return docker('ps', '-aq', '--no-trunc', '--filter', 'label=rc1.scratch=' + project).splitlines()


def clean():
    state = 'UNKNOWN'
    absent = None
    try:
        # Docker CLI must be able to run even when the drill's HOME/TMPDIR has vanished.
        env.update(HOME='/nonexistent', TMPDIR=str(root.parent))
        absent = not any(inventory().values())
        if not os.path.lexists(journal):
            check(absent and not os.path.lexists(root))
            state = 'NEVER_CREATED'
            return
        stack_started = owned_stage()
        if stack_started:
            check((root / 'stack.json').is_file())
            absent = None
            for obj in scratch():
                docker('rm', '-f', '-v', obj)
            cmd(*compose, 'down', '--timeout', '35', '--volumes', extra={'APP_REF': targets['417']})
        absent = not any(inventory().values())
        check(absent and owned_stage() == stack_started)
        shutil.rmtree(root)
        journal.unlink()
        check(not os.path.lexists(root) and not os.path.lexists(journal))
        state = 'CLEARED' if stack_started else 'NEVER_CREATED'
    finally:
        emit('removed', project=project, state=state, resources_absent=absent,
             files_absent=not os.path.lexists(root) and not os.path.lexists(journal))


def exercise():
    stage('input')
    check(not os.environ.get('READ_TOKEN') and not owned_stage())
    for name, expected in P['ops_at_164'].items():
        check(digest(root / name) == expected)
    (root / 'bin').mkdir()
    shutil.copyfile(HERE / 'docker', root / 'bin/docker')
    (root / 'bin/docker').chmod(0o700)
    for key in ('417', '164'):
        stage('archive-load-' + key)
        load(key)
    # Never authorize from metadata/config. A different store cannot silently redefine the target.
    check(loaded['164'] == IMAGES['164']['build_id'] and loaded['417'] in (IMAGES['417']['build_id'], HISTORY))
    if loaded['417'] != HISTORY:
        emit('HOLD', reason='ARCHIVED_PAIR_ONLY', required=HISTORY, observed=loaded['417'])
    stage('dependencies')
    services()
    samples = {}
    baseline = switch('417', bootstrap=True)
    write('417', samples)
    backup('417', samples, baseline)
    check(switch('164') == baseline)
    write('164', samples)
    backup('164', samples, baseline)
    check(switch('417', rollback=True) == baseline)
    continuity(samples)
    for key in ('417', '164'):
        verify_point(key)
    probe('417')
    stage('completed')
    emit('isolated_sequence_completed', actual_417=loaded['417'], actual_164=loaded['164'],
         historical_417_match=loaded['417'] == HISTORY, historical_handoff='UNPROVEN', production='HOLD')
    return 0 if loaded['417'] == HISTORY else 2


if __name__ == '__main__':
    try:
        os.umask(0o077)
        check(os.environ['HOST_KIND'] == 'github-hosted' and os.environ['GITHUB_RUN_ATTEMPT'] == '1'
              and os.environ['GITHUB_REPOSITORY'] == P['repository'] and os.environ['GITHUB_REF'] == 'refs/heads/' + P['branch']
              and re.fullmatch('[0-9]+', run_id) and len(sys.argv) == 2)
        if sys.argv[1] == 'preflight':
            stage('before')
            check(not os.path.lexists(root) and not os.path.lexists(journal))
            env.update(HOME='/nonexistent', TMPDIR=str(root.parent))
            empty()
            emit('empty', project=project, network=network, volumes=[project + '_' + s for s in volumes])
        elif sys.argv[1] == 'exercise':
            sys.exit(exercise())
        elif sys.argv[1] == 'clean':
            clean()
            stage('after')
        else:
            raise ValueError()
    except Exception as exc:
        trace = exc.__traceback__
        while trace.tb_next and trace.tb_next.tb_frame.f_code.co_filename == __file__ and trace.tb_next.tb_frame.f_code.co_name != 'check':
            trace = trace.tb_next
        emit('HOLD', stage=status, error=type(exc).__name__, line=trace.tb_lineno)
        sys.exit(1)
