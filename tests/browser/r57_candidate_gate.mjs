#!/usr/bin/env node
// R57 candidate image behavior gate.
//
// Runs the required browser behavior contracts against the candidate image and
// records executed / failed / skipped / NOT_RUN counts. Any SKIP, missing file,
// empty test, or non-zero exit fails the gate. The caller (release-image.yml)
// makes this job a hard dependency of the final artifact upload.
import { spawn } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
const OUT_DIR = process.env.CANDIDATE_BEHAVIOR_DIR || path.join(ROOT, 'candidate-behavior');
const LOG_DIR = path.join(OUT_DIR, 'logs');
fs.mkdirSync(LOG_DIR, { recursive: true });

const REQUIRED_TESTS = [
    'tests/browser/r42_behavior.mjs',
    'tests/browser/r43_behavior.mjs',
    'tests/browser/r53_behavior.mjs',
    'tests/browser/r54_reader_behavior.mjs',
    'tests/browser/r54_digest_behavior.mjs',
    'tests/browser/r55_workbench_behavior.mjs',
    'tests/browser/r55_continue_behavior.mjs',
    'tests/browser/r55_digest_receipt_behavior.mjs',
    'tests/browser/r56_digest_zh_behavior.mjs',
    'tests/browser/r56_mobile_table_behavior.mjs',
    'tests/browser/r56_zoom_behavior.mjs',
    'tests/browser/r57_continue_grid_behavior.mjs',
    'tests/browser/r57_reader_workbench_behavior.mjs',
    'tests/browser/r57_digest_priority_behavior.mjs',
    'tests/browser/r57_zoom_behavior.mjs'
];

let tests = REQUIRED_TESTS;
const testsArg = process.argv.find((arg) => arg.startsWith('--tests='));
if (testsArg) {
    // Local smoke-testing aid only. The workflow never passes --tests, so the
    // required list above is the release gate.
    tests = testsArg.slice('--tests='.length).split(',').map((item) => item.trim()).filter(Boolean);
}

function now() {
    return new Date().toISOString();
}

function parseSummary(text, exitCode, exists) {
    const ok = (text.match(/^(?:ok \d+ - |ok - )/gm) || []).length;
    const notOk = (text.match(/^(?:not ok \d+ - |not ok - )/gm) || []).length;
    const checksMatch = text.match(/^# checks: (\d+)/m);
    const passedMatch = text.match(/^[^\n]*behaviou?r: (\d+) checks passed$/m) || text.match(/^PASS (\d+) checks$/m);
    const execMatch = text.match(/^# executed=(\d+) failed=(\d+) skipped=(\d+) not_run=(\d+)/m);
    const skipLines = text.split(/\r?\n/).filter((line) => /^(SKIP|BLOCKED)\b/.test(line.trim()) || /^SKIP - /.test(line.trim()));
    const checks = checksMatch ? Number(checksMatch[1]) : (passedMatch ? Number(passedMatch[1]) : ok + notOk);
    const executed = execMatch ? Number(execMatch[1]) : checks;
    const failed = execMatch ? Number(execMatch[2]) : notOk;
    const skipped = execMatch ? Number(execMatch[3]) : skipLines.length;
    const notRun = execMatch ? Number(execMatch[4]) : 0;
    let status = 'PASSED';
    let reason = '';
    if (!exists) {
        status = 'NOT_RUN';
        reason = 'test file is missing';
    } else if (exitCode !== 0) {
        status = 'FAILED';
        reason = 'exit code ' + exitCode;
    } else if (skipLines.length > 0) {
        status = 'FAILED';
        reason = 'SKIP/BLOCKED output is not allowed: ' + skipLines[0].slice(0, 180);
    } else if (skipped > 0) {
        status = 'FAILED';
        reason = 'test reported skipped=' + skipped;
    } else if (checks === 0 || executed === 0) {
        status = 'FAILED';
        reason = 'test executed no checks';
    } else if (failed > 0 || notOk > 0) {
        status = 'FAILED';
        reason = 'test reported failed=' + failed;
    }
    return { status, reason, checks, executed, failed, skipped, not_run: notRun, checks_ok: ok, checks_not_ok: notOk };
}

function runOne(relativeFile) {
    return new Promise((resolve) => {
        const started = now();
        const absolute = path.join(ROOT, relativeFile);
        const exists = fs.existsSync(absolute);
        const logPath = path.join(LOG_DIR, relativeFile.replace(/[\/]/g, '__') + '.log');
        if (!exists) {
            fs.writeFileSync(logPath, 'NOT_RUN: file is missing: ' + absolute + '\n');
            resolve({
                file: relativeFile,
                exists,
                exit_code: null,
                started_at: started,
                finished_at: now(),
                duration_ms: 0,
                log: path.relative(OUT_DIR, logPath),
                ...parseSummary('', null, false)
            });
            return;
        }
        const out = fs.createWriteStream(logPath);
        let stdout = '';
        let stderr = '';
        let child;
        try {
            child = spawn(process.execPath, [absolute], { cwd: ROOT, env: process.env, stdio: ['ignore', 'pipe', 'pipe'] });
        } catch (error) {
            out.end();
            fs.appendFileSync(logPath, 'spawn failed: ' + (error && error.stack ? error.stack : String(error)) + '\n');
            resolve({
                file: relativeFile,
                exists,
                exit_code: null,
                started_at: started,
                finished_at: now(),
                duration_ms: 0,
                log: path.relative(OUT_DIR, logPath),
                ...parseSummary('', null, true),
                status: 'FAILED',
                reason: 'spawn failed: ' + String(error)
            });
            return;
        }
        child.stdout.on('data', (chunk) => {
            stdout += chunk.toString();
            out.write(chunk);
        });
        child.stderr.on('data', (chunk) => {
            stderr += chunk.toString();
            out.write(chunk);
        });
        child.on('error', (error) => {
            stderr += 'child error: ' + (error && error.stack ? error.stack : String(error)) + '\n';
        });
        child.on('close', (code, signal) => {
            out.end();
            if (stderr) {
                fs.appendFileSync(logPath, '\n[stderr]\n' + stderr);
            }
            const combined = stdout + '\n' + stderr;
            const result = parseSummary(combined, code, true);
            if (signal) {
                result.status = 'FAILED';
                result.reason = 'killed by signal ' + signal;
            }
            resolve({
                file: relativeFile,
                exists,
                exit_code: code,
                signal: signal || null,
                started_at: started,
                finished_at: now(),
                duration_ms: Date.now() - new Date(started).getTime(),
                log: path.relative(OUT_DIR, logPath),
                ...result
            });
        });
    });
}

const meta = {
    product_commit: process.env.GITHUB_SHA || process.env.R57_PRODUCT_COMMIT || 'local',
    workflow_run_id: process.env.GITHUB_RUN_ID || null,
    workflow_run_attempt: process.env.GITHUB_RUN_ATTEMPT || null,
    workflow_job: process.env.GITHUB_JOB || null,
    runner: process.env.RUNNER_NAME || null,
    candidate_image: process.env.CANDIDATE_IMAGE || null,
    candidate_image_id: process.env.CANDIDATE_IMAGE_ID || null,
    app_version: process.env.CANDIDATE_APP_VERSION || null,
    started_at: now()
};

const results = [];
for (const test of tests) {
    process.stdout.write('CANDIDATE_GATE start ' + test + '\n');
    const result = await runOne(test);
    results.push(result);
    process.stdout.write(
        'CANDIDATE_GATE test=' + test +
        ' status=' + result.status +
        ' exit=' + result.exit_code +
        ' checks=' + result.checks +
        ' executed=' + result.executed +
        ' failed=' + result.failed +
        ' skipped=' + result.skipped +
        ' not_run=' + result.not_run +
        (result.reason ? ' reason=' + result.reason : '') + '\n'
    );
    if (result.status !== 'PASSED') {
        process.stdout.write('CANDIDATE_GATE failure log: ' + result.log + '\n');
    }
}

const totals = {
    tests_total: results.length,
    tests_passed: results.filter((item) => item.status === 'PASSED').length,
    tests_failed: results.filter((item) => item.status === 'FAILED').length,
    tests_not_run: results.filter((item) => item.status === 'NOT_RUN').length,
    checks_ok: results.reduce((sum, item) => sum + (item.checks_ok || 0), 0),
    checks_failed: results.reduce((sum, item) => sum + (item.checks_not_ok || 0), 0),
    executed: results.reduce((sum, item) => sum + (item.executed || 0), 0),
    failed: results.reduce((sum, item) => sum + (item.failed || 0), 0),
    skipped: results.reduce((sum, item) => sum + (item.skipped || 0), 0),
    not_run: results.reduce((sum, item) => sum + (item.not_run || 0), 0)
};
const summary = { ...meta, finished_at: now(), required_tests: REQUIRED_TESTS, tests_run: tests, totals, tests: results };
fs.writeFileSync(path.join(OUT_DIR, 'behavior-summary.json'), JSON.stringify(summary, null, 2) + '\n');
fs.writeFileSync(path.join(OUT_DIR, 'behavior-summary.txt'),
    'candidate behavior gate\n' +
    'commit=' + meta.product_commit + ' image=' + meta.candidate_image + ' version=' + meta.app_version + '\n' +
    'tests=' + totals.tests_total + ' passed=' + totals.tests_passed + ' failed=' + totals.tests_failed +
    ' not_run=' + totals.tests_not_run + ' checks_ok=' + totals.checks_ok +
    ' executed=' + totals.executed + ' failed_checks=' + totals.failed +
    ' skipped=' + totals.skipped + ' not_run_checks=' + totals.not_run + '\n' +
    results.map((item) => item.status + ' ' + item.file + ' checks=' + item.checks + ' executed=' + item.executed).join('\n') + '\n');

process.stdout.write('CANDIDATE_GATE_TOTALS tests=' + totals.tests_total + ' passed=' + totals.tests_passed +
    ' failed=' + totals.tests_failed + ' not_run=' + totals.tests_not_run +
    ' executed=' + totals.executed + ' failed_checks=' + totals.failed +
    ' skipped=' + totals.skipped + ' not_run_checks=' + totals.not_run + '\n');

if (process.env.GITHUB_STEP_SUMMARY) {
    const lines = [
        '### Candidate image behavior gate',
        '',
        '- commit: `' + meta.product_commit + '`',
        '- image: `' + meta.candidate_image + '`',
        '- app version: `' + meta.app_version + '`',
        '- tests: ' + totals.tests_total + ' (passed ' + totals.tests_passed + ', failed ' + totals.tests_failed + ', NOT_RUN ' + totals.tests_not_run + ')',
        '- checks: executed ' + totals.executed + ', failed ' + totals.failed + ', skipped ' + totals.skipped + ', NOT_RUN ' + totals.not_run,
        '',
        '| Test | Status | Executed | Failed | Skipped | NOT_RUN |',
        '| --- | --- | ---: | ---: | ---: | ---: |'
    ];
    for (const item of results) {
        lines.push('| ' + item.file + ' | ' + item.status + ' | ' + item.executed + ' | ' + item.failed + ' | ' + item.skipped + ' | ' + item.not_run + ' |');
    }
    fs.appendFileSync(process.env.GITHUB_STEP_SUMMARY, lines.join('\n') + '\n');
}

const bad = results.some((item) => item.status !== 'PASSED') || totals.failed > 0 || totals.skipped > 0 || totals.not_run > 0;
process.exit(bad ? 1 : 0);
