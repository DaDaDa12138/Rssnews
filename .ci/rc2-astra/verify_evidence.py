#!/usr/bin/env python3
"""Fail unless critical sanitized evidence, JSON and screenshots are present.

This script only reads files under --evidence-dir.  It never reads or uploads
raw /tmp logs.  Missing critical JSON, missing/unsafe sanitized logs, missing
screenshots, or a failed sanitization/run gate makes the step fail.
"""
import argparse
import hashlib
import json
import os
import pathlib
import re
import struct
import sys
from urllib.parse import urlsplit, parse_qs

REQUIRED_SCREENSHOTS = [
    "list-text-open.png",
    "list-text-back.png",
    "list-dot-light.png",
    "list-dot-dark.png",
    "list-grid-390.png",
    "list-paginate-success.png",
    "list-more-800.png",
    "list-feed-800.png",
    "list-text-800.png",
    "list-grid-800.png",
    "list-split-text-1200.png",
    "magazine-text-open.png",
    "magazine-text-back.png",
    "magazine-dot-light.png",
    "magazine-dot-dark.png",
    "paginate-ok.png",
    "paginate-cancel.png",
    "rtl-text-open.png",
    "rtl-text-back.png",
    "rtl-dot-light.png",
    "rtl-dot-dark.png",
]
EXPECTED_FEED_LABELS = ["list", "magazine", "paginate_ok", "paginate_cancel", "rtl"]
EXPECTED_PAGE2_LABELS = ["list", "paginate_ok", "paginate_cancel"]
RESIZES = [(label, stage, width, f'{label}-resize-{stage}-{width}.png')
           for label in ('list','magazine') for stage,width in [('before',750),('wide',800),('return',750)]]
REQUIRED_SCREENSHOTS.extend(row[3] for row in RESIZES)
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def load_json(path, errors, name):
    if not path.is_file():
        errors.append("missing_json:%s" % name)
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError('object required')
        return data
    except Exception as error:  # noqa: BLE001
        errors.append("invalid_json:%s:%s" % (name, type(error).__name__))
        return None


def check_png(path, errors):
    if not path.is_file():
        errors.append("missing_screenshot:%s" % path.name)
        return
    try:
        raw = path.read_bytes()
    except OSError as error:
        errors.append("unreadable_screenshot:%s:%s" % (path.name, type(error).__name__))
        return
    if len(raw) < 64 or not raw.startswith(PNG_SIGNATURE) or raw[12:16] != b'IHDR' or raw[-8:-4] != b'IEND':
        errors.append("invalid_png:%s" % path.name)


def cleanup_ok(record, phase, never_created=False):
    if never_created and phase != 'host':
        return False
    expected = {'phase':phase, 'state':'not_created' if never_created else 'cleaned',
                'rc2net_processes_after':None if never_created else 0, 'remaining_paths':0,
                'checked_paths':8 if phase == 'boundary' else 9, 'errors':0}
    return record == expected and all(type(record[k]) is type(v) for k,v in expected.items())


def cleanup_contract():
    host = dict(phase='host',state='cleaned',rc2net_processes_after=0,remaining_paths=0,checked_paths=9,errors=0)
    absent = dict(host,state='not_created',rc2net_processes_after=None)
    boundary = dict(host,phase='boundary',checked_paths=8)
    cases = {
        'created_cleaned':cleanup_ok(host,'host') and cleanup_ok(boundary,'boundary'),
        'skipped_not_created':cleanup_ok(absent,'host',True),
        'unknown_rejected':not cleanup_ok(dict(host,state='unknown'),'host'),
        'missing_rejected':not cleanup_ok(None,'host',True),
        'absent_after_start_rejected':not cleanup_ok(absent,'host'),
        'invented_zero_rejected':not cleanup_ok(dict(absent,rc2net_processes_after=0),'host',True),
        'process_leak_rejected':not cleanup_ok(dict(host,rc2net_processes_after=1),'host'),
        'path_leak_rejected':not cleanup_ok(dict(absent,remaining_paths=1),'host',True),
        'error_rejected':not cleanup_ok(dict(boundary,errors=1),'boundary'),
    }
    print(json.dumps(dict(ok=all(cases.values()), cases=cases)))
    return 0 if all(cases.values()) else 1


def dependencies_ok(record, run_id, attempt):
    if (record.get('ok') is not True or record.get('stage') != 'ready' or
            record.get('run_id') != run_id or record.get('run_attempt') != attempt or
            record.get('host_install') is not False or record.get('host_service') is not False or
            not re.fullmatch(r'[78]\.\d+\.\d+', record.get('version',''))):
        return False
    if not all(re.fullmatch('[a-f0-9]{64}',record.get('sha256',{}).get(name,'')) for name in ('redis-server','redis-cli')):
        return False
    tries = record.get('attempts',[])
    if record.get('redis') == 'runner':
        return tries == []
    if record.get('redis') != 'download-extract-only' or len(tries) not in (1,2):
        return False
    last = tries[-1]
    packages = last.get('packages',{})
    return (last.get('ok') is True and last.get('stage') == 'validate' and last.get('number') == len(tries)
            and bool(packages.get('redis-server')) and packages['redis-server'] == packages.get('redis-tools'))


def controls_ok(controls):
    for name in ('back', 'next'):
        button = controls[name]
        if (button['usable'] is not True or button['displayed'] is not True or button['enabled'] is not True or
                min(button['width'],button['height']) < 44 or len(button['points']) != 5 or
                not all(point['owned'] is True and point['hit'] for point in button['points'])):
            return False
    return True


def gate_ok(g, case):
    feed, hashes = case['feed_id'], case['hashes']
    if not isinstance(feed, int) or feed <= 0 or len(hashes) != 12 or len(set(hashes)) != 12:
        return False
    src, dst = hashes[5:7]
    def exact(url):
        u = urlsplit(url)
        return not u.scheme and not u.netloc and u.path in (f'/reader/feed/{feed}', f'/reader/feed/{feed}/') and parse_qs(u.query, keep_blank_values=True).get('page') == ['2']
    before, waiting, response, after = (g[k] for k in ('before','waiting','response','after'))
    if not (g['feed_id'] == feed and g['label'] == case['label'] and g['page'] == 2 and g['hits'] >= 1 and
            g['released'] is True and exact(g['url']) and exact(response['url']) and response['status'] == 200 and
            g['source_hash'] == src and g['target_hash'] == dst and g['page_hashes'] == hashes[6:] and
            g['initial'] == [{'story_hash':h, 'read_status':0} for h in hashes[6:]] and
            response['hashes'] == hashes[6:] and response['read_status'] == [0]*6 and
            before == {'hash':src,'loaded':False,'count':6,'pending':False} and
            waiting == {'hash':src,'focus':src,'from':src,'pending':True,'loaded':False,'held':True} and
            after['hash'] == dst and after['pending'] is False and after['same_element'] is True and after['mark_code'] == 1):
        return False
    if case['label'] == 'paginate_cancel':
        c = g['cancelled']
        return (c['held'] is True and c['hash'] == src and c['pending'] is False and c['loaded'] is False and
                c['reason'] in ('user_input','focus_moved') and after['reason'] == c['reason'] and
                after['bar'] is False and after['tag'] == 'A' and after['focus'] == c['focus'] == hashes[1])
    return (after['reason'] == 'completed' and after['visible'] is True and after['actionable'] is True and after['bar'] is True and
            after['tag'] == 'BUTTON' and after['focus'] == dst and controls_ok(after['controls']) and
            after['controls']['next']['focused'] is True)


def verify_scenarios(result, evidence, errors):
    scenarios = result['scenarios']
    if [s['label'] for s in scenarios] != EXPECTED_FEED_LABELS or len({s['feed_id'] for s in scenarios}) != 5:
        errors.append('incomplete_scenarios')
    for case in scenarios:
        label = case['label']
        if label not in EXPECTED_FEED_LABELS:
            errors.append('invalid_label')
            continue
        if case.get('ok') is not True:
            name = f'failure-{label}.png'
            errors.append('scenario_failed:' + label)
            if case.get('failure_shot') != name: errors.append('missing_failure_record:' + label)
            check_png(evidence / name, errors)
        assets = [a for a in result['assets'] if a['label'] == label]
        required = {'js/common.js','css/common.css'}
        if label == 'rtl': required.add('css/rtl.css')
        if (len(assets) != 1 or assets[0].get('ok') is not True or
            {b['name'] for b in assets[0]['bundles'] if b['ok'] and b['matches'] and b['status']==200} != required or
            len([f for f in assets[0]['icon_fetches'] if f['ok'] and f['matches'] and f['status']==200]) != 2):
            errors.append('invalid_assets:' + label)
        if assets:
            t = assets[0].get('typography') or {}
            language, direction = ('ar','rtl') if label == 'rtl' else ('zh-Hans','ltr')
            if (t.get('ok') is not True or t.get('status') != 200 or t.get('catalog_status') != 200 or
                any(t.get(k) != language for k in ('lang','preference','language','detected','resolved','catalog_language')) or
                language not in t.get('registered',[]) or t.get('code') != 1 or
                not re.fullmatch(r'/jsi18n/'+language+r'/[a-f0-9]{16}/',t.get('catalog','')) or
                t.get('dir') != direction or t.get('direction') != direction or
                not any(re.search('Noto.*CJK',f['familyName'],re.I) and f['glyphCount']>1 for f in t.get('fonts',[]))):
                errors.append('invalid_typography:'+label)
            if label=='rtl' and not any(re.fullmatch(r'/rtl/common/[a-f0-9]{16}\.css',url) for url in assets[0]['static_css']):
                errors.append('missing_mirrored_css')
        if not case.get('media') or any(i['status'] != 200 or i['url'].startswith('/media//') for i in case['media']):
            errors.append('invalid_media:'+label)
        if label in EXPECTED_PAGE2_LABELS:
            matches = [g for g in result['page2_gates'] if g['label'] == label]
            try:
                valid = len(matches) == 1 and gate_ok(matches[0], case)
            except (KeyError, TypeError, ValueError):
                valid = False
            if not valid: errors.append('invalid_page2_gate:' + label)
    media = {i['url'] for s in scenarios for i in s.get('media',[]) if i['status']==200}
    if '/media/img/icons/nouns/nav-left.svg' not in media or not any(p.startswith('/media/embed/') for p in media):
        errors.append('missing_image_routes')
    sheet = result.get('sheet800') or {}
    box = sheet.get('box')
    if (not box or box != sheet.get('previous') or sheet['sheetFeedVisible800'] < 1 or
        not (box['width'] > 1 and box['height'] > 1 and min(box['x'],box['y']) >= -0.5 and
             box['x'] + box['width'] <= 801 and box['y'] + box['height'] <= 845)):
        errors.append('bad_settled_sheet_800')
    rtl = result.get('rtl') or {}
    if (rtl.get('dir') != 'rtl' or not rtl.get('drawer') or rtl['drawer']['x'] < rtl['open']['viewport']['w'] or
        not controls_ok(rtl['open']['controls'])):
        errors.append('bad_rtl_drawer_or_controls')
    trace = result.get('magazine_return') or {}
    mag = next((s for s in scenarios if s['label']=='magazine'),None)
    if (not mag or trace.get('ok') is not True or trace['restored']['hash'] != mag['hashes'][4] or
        not trace['restored']['titleHit'] or not trace['restored']['safe'] or not trace['restored']['rowVisible'] or
        not all(trace['immediate'][k] for k in ('titleHit','safe','rowVisible')) or
        any(abs(trace['immediate'][k]-trace['restored'][k]) > 2 for k in ('rowTop','rowBottom','scrollerTop')) or
        trace['afterNext']['selected_hash'] != mag['hashes'][4] or trace['nextCard']['hash'] != mag['hashes'][4] or
        abs(trace['restored']['scrollTop'] - trace['afterNext']['scroll_top']) > 80 or
        abs(trace['restored']['scrollTop'] - trace['immediate']['scrollTop']) > 2 or
        not controls_ok(trace['afterNext']['controls']) or max(trace['nextOffset']['error'],trace['backOffset']['error']) > 2):
        errors.append('bad_magazine_return')
    tap = result.get('pagination_touch') or {}
    pag = next((s for s in scenarios if s['label']=='paginate_ok'),None)
    if (not pag or tap.get('ok') is not True or tap['from'] != pag['hashes'][6] or tap['target'] != pag['hashes'][7] or
        tap['mark_code'] != 1 or not controls_ok(tap['controls'])):
        errors.append('missing_pagination_touch')
    for label, stage, width, name in RESIZES:
        entries = [r for r in result['resize'] if r['file'] == name]
        raw = (evidence / name).read_bytes() if (evidence / name).is_file() else b''
        hashes = {r['hash'] for r in result['resize'] if r['label'] == label}
        if (len(entries) != 1 or len(hashes) != 1 or entries[0]['label'] != label or entries[0]['stage'] != stage or
            entries[0]['width'] != width or entries[0]['ok'] is not True or raw[16:24] != struct.pack('>II',width,844) or
            hashlib.sha256(raw).hexdigest() != entries[0]['sha256']):
            errors.append('invalid_resize:' + name)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--evidence-dir", default=os.environ.get("RC2_ASTRA_EVIDENCE_DIR", "/tmp/rc2-astra-evidence"))
    args = parser.parse_args()
    evidence = pathlib.Path(args.evidence_dir)
    errors = []
    if not evidence.is_dir():
        errors.append("missing_evidence_dir")
        print(json.dumps({"ok": False, "errors": errors}, indent=2, sort_keys=True))
        return 1

    run_id = os.environ.get("GITHUB_RUN_ID") or os.environ.get("RC2_ASTRA_RUN_ID", "")
    run_attempt = os.environ.get("GITHUB_RUN_ATTEMPT") or os.environ.get("RC2_ASTRA_RUN_ATTEMPT", "")
    event_sha = os.environ.get("RC2_ASTRA_EVENT_SHA", "")
    ref = os.environ.get("RC2_ASTRA_REF", "")

    identity = load_json(evidence / "run-identity.json", errors, "run-identity.json")
    if identity is not None:
        if identity.get("ok") is not True:
            errors.append("run_identity_not_ok")
        for key, expected in (("run_id", run_id), ("run_attempt", run_attempt), ("event_sha", event_sha), ("ref", ref)):
            if str(identity.get(key, "")) != str(expected):
                errors.append("run_identity_mismatch:%s" % key)

    skipped = os.environ.get('BOUNDARY_OUTCOME') == 'skipped'
    never_created = skipped and os.environ.get('PREPARE_OUTCOME') == 'skipped'
    host = load_json(evidence / 'host-cleanup.json', errors, 'host-cleanup.json')
    host_ok = cleanup_ok(host, 'host', never_created)
    if not host_ok: errors.append('cleanup_failed:host')
    if load_json(evidence / 'log-cleanup.json', errors, 'log-cleanup.json') != {'ok':True,'remaining_paths':0}:
        errors.append('cleanup_failed:raw_logs')
    deps = load_json(evidence / 'dependencies.json', errors, 'dependencies.json') or {}
    if not dependencies_ok(deps,run_id,run_attempt): errors.append('failed:dependencies.json')
    if not re.fullmatch('[a-f0-9]{64}',deps.get('font_sha256','')): errors.append('missing_font_digest')
    for name in ('format-contract.json','cleanup-contract.json'):
        if (load_json(evidence / name, errors, name) or {}).get('ok') is not True: errors.append('failed:'+name)
    if skipped:
        # A clean pre-start failure is still a failed run. Do not invent a boundary
        # cleanup, zero process observation, browser results or sanitized logs.
        if (evidence / 'boundary-cleanup.json').exists() or (evidence / 'rc2-astra-mobile-reader.json').exists():
            errors.append('contradictory_boundary_evidence')
        payload = dict(schema='rc2-astra.evidence_verification.v1',ok=False,browser='NOT_RUN',
                       host_cleanup=(host['state'] if host_ok else 'unknown'),boundary_cleanup='not_started',
                       errors=errors+['boundary_skipped'],screenshots_required=REQUIRED_SCREENSHOTS)
        (evidence / 'evidence-verification.json').write_text(json.dumps(payload,indent=2)+'\n')
        print(json.dumps(payload))
        return 1

    result = load_json(evidence / "rc2-astra-mobile-reader.json", errors, "rc2-astra-mobile-reader.json")
    if result is not None:
        if result.get("schema") != "rc2-astra.mobile_reader_behavior.v1":
            errors.append("browser_result_bad_schema")
        for key, expected in (("run_id", run_id), ("run_attempt", run_attempt), ("event_sha", event_sha), ("ref", ref)):
            if str(result.get(key, "")) != str(expected):
                errors.append("browser_result_mismatch:%s" % key)
        if result.get("failed") != 0:
            errors.append("browser_result_failed:%r" % result.get("failed"))
        if not result.get('checks') or any(c.get('pass') is not True and not c.get('optional') for c in result['checks']):
            errors.append('missing_or_failed_browser_checks')
        if result.get("external_requests"):
            errors.append("browser_result_external_requests")
        if result.get("unexpected_failures") or result.get('failures'):
            errors.append("browser_result_unexpected_failures")
        mark = result.get("mark_read_responses") or []
        for label in EXPECTED_FEED_LABELS:
            if not any(r.get("label") == label and r.get("status") == 200 and r.get("response_code") == 1 for r in mark):
                errors.append("missing_mark_read_code1:%s" % label)
        feeds = result.get("feed_responses") or []
        for label in EXPECTED_FEED_LABELS:
            if not any(r.get("label") == label and r.get("status") == 200 and r.get("stories") for r in feeds):
                errors.append("missing_feed_response:%s" % label)
        try:
            verify_scenarios(result, evidence, errors)
        except (KeyError, TypeError, ValueError, OSError) as error:
            errors.append('bad_scenario_evidence:' + type(error).__name__)

    if not cleanup_ok(load_json(evidence / 'boundary-cleanup.json', errors, 'boundary-cleanup.json'), 'boundary'):
        errors.append('cleanup_failed:boundary')
    for name in ('isolation-preflight.json','isolation-endpoints.json'):
        record = load_json(evidence / name, errors, name) or {}
        if record.get('ok') is not True: errors.append('failed:' + name)
        if name.startswith('isolation-') and (record.get('run_id') != run_id or record.get('run_attempt') != run_attempt or
                record.get('phase') != name[10:-5] or record.get('non_root') is not True):
            errors.append('invalid_isolation:' + name)

    startup = load_json(evidence / "server-startup.json", errors, "server-startup.json")
    if startup is not None:
        if (startup.get("ok") is not True or startup.get('stage') != 'health' or startup.get('health') != '1'
                or startup.get('exit_code') != '0' or not str(startup.get('pid','')).isdigit()
                or int(startup['pid']) <= 0 or startup.get('run_id') != run_id):
            errors.append("server_startup_not_ok")
        if startup.get('test_rc') != '0':
            errors.append('browser_test_exit_nonzero_or_missing')
        if startup.get("status_parse_errors"):
            errors.append("server_startup_status_parse_errors")
        if startup.get("log_present") is not True:
            errors.append("server_startup_log_missing")

    sanitize = load_json(evidence / "log-sanitization.json", errors, "log-sanitization.json")
    if sanitize is not None:
        if sanitize.get("ok") is not True:
            errors.append("log_sanitization_not_ok")
        if sanitize.get("failures"):
            errors.append("log_sanitization_failures")
        logs = sanitize.get("logs") or []
        if len(logs) < 6 or any(entry.get("present") is not True for entry in logs):
            errors.append("missing_sanitized_logs")
        test_stdout = sanitize.get("test_stdout") or {}
        if test_stdout.get("present") is not True:
            errors.append("missing_sanitized_test_stdout")
        for name in ('app.log','boundary.log','postgres.log','prep.log','redis.log','server.log','test-stdout.log'):
            path = evidence / name
            rows = [item for item in logs + [test_stdout] if pathlib.Path(item.get('output','')).name == name]
            if len(rows) != 1 or not path.is_file() or path.is_symlink() or rows[0].get('bytes') != path.stat().st_size:
                errors.append('invalid_log:' + name)

    for name in REQUIRED_SCREENSHOTS:
        check_png(evidence / name, errors)

    if (evidence / "log-sanitization-error.json").exists():
        errors.append("log_sanitization_error_marker_present")

    payload = {"schema": "rc2-astra.evidence_verification.v1", "ok": not errors, "errors": errors, "screenshots_required": REQUIRED_SCREENSHOTS}
    (evidence / "evidence-verification.json").write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(payload, indent=2, sort_keys=True))
    return 0 if not errors else 1


if __name__ == "__main__":
    if sys.argv[1:] == ['--cleanup-contract']:
        raise SystemExit(cleanup_contract())
    raise SystemExit(main())
