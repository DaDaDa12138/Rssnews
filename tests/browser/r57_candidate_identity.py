#!/usr/bin/env python3
"""Verify that the candidate image loaded by the release workflow is the exact
artifact built by this workflow run and that its served static manifest matches
the build manifest. Writes identity.json for the candidate behavior artifact.
"""
import argparse
import hashlib
import json
import os
import pathlib
import subprocess
import sys
import tarfile
import urllib.request

RESULTS = []


def run(cmd, cwd=None):
    return subprocess.check_output(cmd, cwd=cwd, text=True, stderr=subprocess.STDOUT).strip()


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def archive_config_digest(path):
    """The Config blob digest recorded in a docker save archive's manifest.json.

    docker save writes the config object under the OCI layout (blobs/sha256/<d>)
    or as <d>.json. That digest is the image's config digest; with the classic
    image store it also equals 'docker image inspect .Id', while the containerd
    image store reports the manifest digest as the image Id instead.
    """
    with tarfile.open(path, 'r:gz') as archive:
        manifest_members = [m for m in archive.getmembers() if m.name.lstrip('./') == 'manifest.json']
        if not manifest_members:
            raise RuntimeError('manifest.json missing from candidate archive')
        payload = json.loads(archive.extractfile(manifest_members[0]).read())
    config = payload[0]['Config']
    name = config.split('/')[-1]
    if name.startswith('sha256:'):
        name = name[len('sha256:'):]
    if name.endswith('.json'):
        name = name[:-5]
    return 'sha256:' + name


def check(name, actual, expected, detail=None):
    ok = actual == expected
    RESULTS.append({
        'name': name,
        'ok': ok,
        'actual': actual,
        'expected': expected,
        'detail': detail,
    })
    print(('ok' if ok else 'not ok') + ' - ' + name + ': actual=' + repr(actual) + ' expected=' + repr(expected))
    return ok


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--manifest', required=True)
    parser.add_argument('--image', required=True)
    parser.add_argument('--expected-commit', required=True)
    parser.add_argument('--expected-version', required=True)
    parser.add_argument('--archive', required=True)
    parser.add_argument('--served-static-url', required=True)
    parser.add_argument('--output', required=True)
    args = parser.parse_args()

    manifest = json.loads(pathlib.Path(args.manifest).read_text())
    image_tag = args.image.rsplit(':', 1)[1]
    repo_root = pathlib.Path.cwd()

    check('build manifest commit == GITHUB_SHA', manifest.get('commit'), args.expected_commit)
    check('build manifest tree == HEAD^{tree}', manifest.get('tree'), run(['git', 'rev-parse', 'HEAD^{tree}'], cwd=repo_root))
    check('build manifest image == candidate image', manifest.get('image'), args.image)
    check('build manifest app_version == expected version', manifest.get('app_version'), args.expected_version)
    check('build manifest workflow_run == current run', str(manifest.get('workflow_run')), os.environ.get('GITHUB_RUN_ID', str(manifest.get('workflow_run'))))
    check('build manifest archive_sha256 == candidate archive', manifest.get('archive_sha256'), sha256_file(args.archive))

    labels = json.loads(run(['docker', 'image', 'inspect', '-f', '{{json .Config.Labels}}', args.image]))
    check('image label org.opencontainers.image.revision', labels.get('org.opencontainers.image.revision'), args.expected_commit)
    check('image label org.opencontainers.image.version', labels.get('org.opencontainers.image.version'), args.expected_version)
    check('image label org.opencontainers.image.tag', labels.get('org.opencontainers.image.tag'), image_tag)

    env_app_version = run(['docker', 'run', '--rm', args.image, 'python', '-c', 'import os; print(os.environ.get("APP_VERSION", ""))'])
    env_runtime_commit = run(['docker', 'run', '--rm', args.image, 'python', '-c', 'import os; print(os.environ.get("RUNTIME_COMMIT", ""))'])
    check('container ENV APP_VERSION', env_app_version, args.expected_version)
    check('container ENV RUNTIME_COMMIT', env_runtime_commit, args.expected_commit)

    build_info = json.loads(run(['docker', 'run', '--rm', args.image, 'cat', '/srv/newsblur/build-info.json']))
    check('build-info.json app_version', build_info.get('app_version'), args.expected_version)
    check('build-info.json runtime_commit', build_info.get('runtime_commit'), args.expected_commit)

    container_static = run(['docker', 'run', '--rm', args.image, 'sha256sum', '/srv/newsblur/static/staticfiles.json']).split()[0]
    check('container /srv/newsblur/static/staticfiles.json sha256', container_static, manifest.get('staticfiles_manifest_sha256'))
    inspect_id = run(['docker', 'image', 'inspect', '-f', '{{.Id}}', args.image])
    check('build manifest docker_inspect_id == docker image inspect Id', manifest.get('docker_inspect_id'), inspect_id)
    archive_config = archive_config_digest(args.archive)
    check('build manifest image_id == candidate archive config digest', manifest.get('image_id'), archive_config)

    with urllib.request.urlopen(args.served_static_url, timeout=30) as response:
        served_bytes = response.read()
        served_status = response.status
    check('served staticfiles.json HTTP status', served_status, 200)
    check('served /static/staticfiles.json sha256', sha256_bytes(served_bytes), manifest.get('staticfiles_manifest_sha256'), {'url': args.served_static_url, 'bytes': len(served_bytes)})

    failed = [item for item in RESULTS if not item['ok']]
    summary = {
        'image': args.image,
        'expected_commit': args.expected_commit,
        'expected_version': args.expected_version,
        'manifest': args.manifest,
        'served_static_url': args.served_static_url,
        'image_store': {
            'inspect_id': inspect_id,
            'archive_config_digest': archive_config,
            'inspect_id_equals_config_digest': inspect_id == archive_config,
        },
        'passed': len(RESULTS) - len(failed),
        'failed': len(failed),
        'checks': RESULTS,
    }
    pathlib.Path(args.output).write_text(json.dumps(summary, indent=2) + '\n')
    print('CANDIDATE_IDENTITY passed=' + str(summary['passed']) + ' failed=' + str(summary['failed']))
    if failed:
        for item in failed:
            print('CANDIDATE_IDENTITY_FAIL ' + item['name'] + ' actual=' + repr(item['actual']) + ' expected=' + repr(item['expected']))
        return 1
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except Exception as error:
        print('CANDIDATE_IDENTITY_ERROR ' + repr(error))
        raise
