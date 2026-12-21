import assert from 'node:assert/strict';
import { execFileSync, spawnSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';

import {
  evaluateSupplyChain,
  hasParentOrInvalidPath,
  isRealEnvFile,
  maskSecret,
  scanHtmlInlineScripts,
  scanSourceSecurity,
  scanTextForSecrets
} from '../lib/security_rules.mjs';

const EXT_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const BIN_SCRIPT = path.join(EXT_ROOT, 'bin', 'check-js-security.mjs');

function runSec(args) {
  return spawnSync(process.execPath, [BIN_SCRIPT, ...args], {
    encoding: 'utf8'
  });
}

function parseJsonReport(res) {
  const parsed = JSON.parse(res.stdout);
  assert.equal(parsed.exitCode, res.status);
  return parsed;
}

function makeTempDir(prefix = 'ext-js-sec-') {
  return fs.mkdtempSync(path.join(os.tmpdir(), prefix));
}

function writeFile(root, relPath, content) {
  const target = path.join(root, relPath);
  fs.mkdirSync(path.dirname(target), { recursive: true });
  fs.writeFileSync(target, content, 'utf8');
}

function git(repo, args) {
  execFileSync('git', ['-C', repo, ...args], { stdio: 'pipe' });
}

function initGitRepo(repo) {
  git(repo, ['init', '-b', 'main']);
  git(repo, ['config', 'user.email', 'test@example.com']);
  git(repo, ['config', 'user.name', 'Test User']);
  git(repo, ['add', '.']);
  git(repo, ['commit', '-m', 'init']);
}

test('hasParentOrInvalidPath rejects absolute, null, and parent segments including normalized a/../b', () => {
  assert.equal(hasParentOrInvalidPath(''), true);
  assert.equal(hasParentOrInvalidPath('/etc/passwd'), true);
  assert.equal(hasParentOrInvalidPath('C:\\dist'), true);
  assert.equal(hasParentOrInvalidPath('dist\0file'), true);
  assert.equal(hasParentOrInvalidPath('../dist'), true);
  assert.equal(hasParentOrInvalidPath('a/../b'), true);
  assert.equal(hasParentOrInvalidPath('a\\..\\b'), true);
  assert.equal(hasParentOrInvalidPath('dist'), false);
  assert.equal(hasParentOrInvalidPath('packages/web/dist'), false);
  assert.equal(hasParentOrInvalidPath('src/ui/..cache.ts'), false);
});

test('CLI protocol validation rejects invalid flags, scopes, integers, and scan-mode/base mismatch', () => {
  const repo = makeTempDir();
  try {
    writeFile(repo, '.gitignore', '.env\n*.pem\n*.key\n');
    writeFile(repo, 'package.json', '{"name":"demo","version":"1.0.0"}\n');
    initGitRepo(repo);

    for (const args of [
      ['--repo', repo, '--scope', 'bogus', '--json'],
      ['--repo', repo, '--scan-mode', 'partial', '--json'],
      ['--repo', repo, '--scope', 'dist', '--json'],
      ['--repo', repo, '--max-dist-file-kb', '128.5', '--json'],
      ['--repo', repo, '--scan-mode', 'full', '--base', 'main', '--json']
    ]) {
      const res = runSec(args);
      assert.equal(res.status, 2, `expected exit 2 for ${args.join(' ')}`);
      const report = parseJsonReport(res);
      assert.equal(report.status, 'PROTOCOL_ERROR');
      assert.equal(report.findings[0].code, 'JS_PROTO_INVALID_ARG');
    }

    const nonexistentRepo = path.join(repo, 'does-not-exist-subdir');
    const missingRepoRes = runSec(['--repo', nonexistentRepo, '--scope', 'source', '--scan-mode', 'full', '--json']);
    assert.equal(missingRepoRes.status, 2);
    const missingRepoReport = parseJsonReport(missingRepoRes);
    assert.equal(missingRepoReport.status, 'PROTOCOL_ERROR');
    assert.equal(missingRepoReport.findings[0].code, 'JS_PROTO_INVALID_ARG');
  } finally {
    fs.rmSync(repo, { recursive: true, force: true });
  }
});

test('path escape checks block a/../b and symlink escapes; missing allowlist fails closed with exit 1', () => {
  const repo = makeTempDir();
  const outside = makeTempDir('ext-js-sec-out-');
  try {
    writeFile(repo, '.gitignore', '.env\n*.pem\n*.key\n');
    writeFile(repo, 'package.json', '{"name":"demo","version":"1.0.0"}\n');
    writeFile(repo, 'src/safe.ts', 'export const ok = 1;\n');
    writeFile(outside, 'secret.txt', 'outside\n');
    fs.symlinkSync(outside, path.join(repo, 'dist-link'));
    initGitRepo(repo);

    const parentSegDist = runSec(['--repo', repo, '--scope', 'dist', '--dist', 'src/../dist', '--json']);
    assert.equal(parentSegDist.status, 2);
    assert.equal(parseJsonReport(parentSegDist).findings[0].code, 'JS_PROTO_PATH_ESCAPE');

    const parentSegAllow = runSec([
      '--repo',
      repo,
      '--scope',
      'source',
      '--scan-mode',
      'full',
      '--allow-html-sink',
      'src/../src/safe.ts',
      '--json'
    ]);
    assert.equal(parentSegAllow.status, 2);
    assert.equal(parseJsonReport(parentSegAllow).findings[0].code, 'JS_PROTO_PATH_ESCAPE');

    const symlinkDist = runSec(['--repo', repo, '--scope', 'dist', '--dist', 'dist-link', '--json']);
    assert.equal(symlinkDist.status, 2);
    assert.equal(parseJsonReport(symlinkDist).findings[0].code, 'JS_PROTO_PATH_ESCAPE');

    const missingAllow = runSec([
      '--repo',
      repo,
      '--scope',
      'source',
      '--scan-mode',
      'full',
      '--allow-html-sink',
      'src/missing.ts',
      '--json'
    ]);
    assert.equal(missingAllow.status, 1);
    const report = parseJsonReport(missingAllow);
    assert.equal(report.status, 'FAIL');
    assert.equal(report.findings[0].code, 'JS_SEC_ALLOWLIST_MISSING');
  } finally {
    fs.rmSync(repo, { recursive: true, force: true });
    fs.rmSync(outside, { recursive: true, force: true });
  }
});

test('inspectDistDir distinguishes ENOENT deferred (77) from non-directory (2) and blocking beats deferred (1)', () => {
  const repo = makeTempDir();
  try {
    writeFile(repo, '.gitignore', '.env\n*.pem\n*.key\n');
    writeFile(repo, 'package.json', '{"name":"demo","version":"1.0.0"}\n');
    writeFile(repo, 'not-a-dir', 'plain file\n');
    writeFile(repo, 'src/app.ts', 'export const clean = true;\n');
    initGitRepo(repo);

    // Non-directory with --deferred must return PROTOCOL_ERROR / 2, never 77.
    const fileAsDist = runSec(['--repo', repo, '--scope', 'dist', '--dist', 'not-a-dir', '--deferred', '--json']);
    assert.equal(fileAsDist.status, 2);
    assert.equal(parseJsonReport(fileAsDist).findings[0].code, 'JS_PROTO_INVALID_ARG');

    // Missing directory without --deferred must fail with JS_SEC_DIST_MISSING / 1.
    const missingHard = runSec(['--repo', repo, '--scope', 'dist', '--dist', 'dist', '--json']);
    assert.equal(missingHard.status, 1);
    assert.equal(parseJsonReport(missingHard).findings[0].code, 'JS_SEC_DIST_MISSING');

    // Missing directory (ENOENT) with --deferred and zero blocking issues returns SKIPPED / 77.
    const deferredOk = runSec(['--repo', repo, '--scope', 'all', '--dist', 'dist', '--deferred', '--json']);
    assert.equal(deferredOk.status, 77);
    const deferredReport = parseJsonReport(deferredOk);
    assert.equal(deferredReport.status, 'SKIPPED');
    assert.equal(deferredReport.exitCode, 77);
    assert.equal(deferredReport.summary.skipped, 1);

    // Unreadable dist directory and unreadable artifact file must fail closed with PROTOCOL_ERROR / 2 (non-root only).
    if (typeof process.getuid === 'function' && process.getuid() !== 0) {
      const lockedDist = path.join(repo, 'dist-locked');
      fs.mkdirSync(lockedDist, { recursive: true });
      fs.writeFileSync(path.join(lockedDist, 'app.js.map'), '{}', 'utf8');
      fs.chmodSync(lockedDist, 0o000);
      try {
        const lockedDistRes = runSec(['--repo', repo, '--scope', 'dist', '--dist', 'dist-locked', '--json']);
        assert.equal(lockedDistRes.status, 2);
        assert.equal(parseJsonReport(lockedDistRes).status, 'PROTOCOL_ERROR');
      } finally {
        fs.chmodSync(lockedDist, 0o755);
      }

      const lockedFileDist = path.join(repo, 'dist-file-locked');
      const lockedFile = path.join(lockedFileDist, 'app.js');
      fs.mkdirSync(lockedFileDist, { recursive: true });
      fs.writeFileSync(lockedFile, 'export const a = 1;\n', 'utf8');
      fs.chmodSync(lockedFile, 0o000);
      try {
        const lockedFileRes = runSec(['--repo', repo, '--scope', 'dist', '--dist', 'dist-file-locked', '--json']);
        assert.equal(lockedFileRes.status, 2);
        assert.equal(parseJsonReport(lockedFileRes).status, 'PROTOCOL_ERROR');
      } finally {
        fs.chmodSync(lockedFile, 0o644);
      }
    }

    // Blocking source finding must override --deferred missing dist and exit 1.
    writeFile(repo, 'src/bad.ts', 'export const run = (s) => eval(s);\n');
    const blockedWins = runSec([
      '--repo',
      repo,
      '--scope',
      'all',
      '--scan-mode',
      'full',
      '--dist',
      'dist',
      '--deferred',
      '--json'
    ]);
    assert.equal(blockedWins.status, 1);
    const blockedReport = parseJsonReport(blockedWins);
    assert.equal(blockedReport.status, 'FAIL');
    assert.ok(blockedReport.findings.some((f) => f.code === 'JS_SEC_DANGEROUS_EVAL'));
  } finally {
    fs.rmSync(repo, { recursive: true, force: true });
  }
});

test('source security rules catch dangerous sinks and avoid comments, strings, tests, and design tokens', () => {
  const badTs = [
    'const a = eval("1+1");',
    'const b = new Function("return 1");',
    'setTimeout("alert(1)", 10);',
    'document.write("<p>x</p>");',
    'el.innerHTML = userInput;',
    'localStorage.setItem("access_token", tok);',
    'location.href = "javascript:alert(1)";'
  ].join('\n');
  const badRes = scanSourceSecurity('src/bad.ts', badTs);
  const codes = new Set(badRes.findings.map((f) => f.code));
  assert.ok(codes.has('JS_SEC_DANGEROUS_EVAL'));
  assert.ok(codes.has('JS_SEC_UNSAFE_HTML_SINK'));
  assert.ok(codes.has('JS_SEC_TOKEN_IN_WEB_STORAGE'));
  assert.ok(codes.has('JS_SEC_JAVASCRIPT_URL'));

  const badVue = [
    '<template>',
    '  <div v-html="rendered"></div>',
    '  <a href="https://example.com" target="_blank">ext</a>',
    '  <!-- <div v-html="commentedOut"></div> -->',
    '</template>'
  ].join('\n');
  const vueRes = scanSourceSecurity('src/Preview.vue', badVue);
  assert.equal(vueRes.findings.filter((f) => f.code === 'JS_SEC_UNSAFE_HTML_SINK').length, 1);
  assert.equal(vueRes.findings.filter((f) => f.code === 'JS_SEC_TABNABBING_TARGET_BLANK').length, 1);

  const badSvelte = '<div class="md">{@html body}</div>';
  assert.equal(scanSourceSecurity('src/Preview.svelte', badSvelte).findings[0].code, 'JS_SEC_UNSAFE_HTML_SINK');

  const safeSrc = [
    '// eval("commented")',
    '/* el.innerHTML = commented */',
    'const doc = "eval(notCode) and innerHTML = 1";',
    'const custom = obj.eval("safeMethod");',
    'localStorage.setItem("theme", "dark");',
    'localStorage.setItem("tokens", "{}");',
    'const link = `<a href="https://example.com" target="_blank" rel="noopener noreferrer">ok</a>`;'
  ].join('\n');
  assert.deepEqual(scanSourceSecurity('src/clean.tsx', safeSrc).findings, []);
  assert.deepEqual(scanSourceSecurity('src/bad.test.ts', badTs).findings, []);

  const allowRes = scanSourceSecurity('src/Preview.vue', badVue, {
    allowedHtmlSinks: new Set(['src/Preview.vue'])
  });
  assert.equal(allowRes.allowlistedHtmlSinkHit, true);
  assert.equal(allowRes.findings.filter((f) => f.code === 'JS_SEC_UNSAFE_HTML_SINK').length, 0);

  // Class/object/function eval declarations must not trigger false positives.
  const evalDeclarations = [
    'class C { async eval(expr) { return expr; } }',
    'class D { eval(expr: string): Promise<void> { return; } }',
    'const o = { eval(x) { return x; } };',
    'function eval(x) { return x; }'
  ].join('\n');
  assert.deepEqual(scanSourceSecurity('src/decl.ts', evalDeclarations).findings, []);

  // Real eval() calls must still trigger even around async/return/if/assignment/ASI/ternary syntax.
  for (const realCall of [
    'eval(expr);',
    'async function run() { await eval(expr); }',
    'function run() { return eval(expr); }',
    'if (eval(expr)) { run(); }',
    'const v = eval(expr);',
    'const o = { a: eval(expr) };',
    'function f(get, p) {\n  get\n  eval(p);\n}',
    'const async = 1;\nasync\neval(p);',
    'const override = 1;\noverride\neval(p);',
    'const r = cond ?\n  eval(expr) : { a: 1 };',
    'const r = cond ?\n  eval(expr) : foo({ a: 1 });',
    'const r = cond ?\n  a,\n  eval(expr) : { a: 1 };',
    'const r = cond ?\n  a,\n  eval(expr) : foo({ a: 1 });'
  ]) {
    const res = scanSourceSecurity('src/call.ts', realCall);
    assert.ok(
      res.findings.some((f) => f.code === 'JS_SEC_DANGEROUS_EVAL'),
      `expected JS_SEC_DANGEROUS_EVAL for: ${realCall}`
    );
  }
});

test('diff mode flags allowlisted HTML sink edits with re-review required in unverified', () => {
  const repo = makeTempDir();
  try {
    writeFile(repo, '.gitignore', '.env\n*.pem\n*.key\n');
    writeFile(repo, 'package.json', '{"name":"demo","version":"1.0.0"}\n');
    writeFile(repo, 'src/Preview.tsx', 'export const Preview = () => <div dangerouslySetInnerHTML={{ __html: clean }} />;\n');
    initGitRepo(repo);

    writeFile(
      repo,
      'src/Preview.tsx',
      'export const Preview = () => <section dangerouslySetInnerHTML={{ __html: clean }} />;\n'
    );
    const res = runSec([
      '--repo',
      repo,
      '--scope',
      'source',
      '--scan-mode',
      'diff',
      '--allow-html-sink',
      'src/Preview.tsx',
      '--json'
    ]);
    assert.equal(res.status, 0);
    const report = parseJsonReport(res);
    assert.equal(report.status, 'PASS');
    assert.ok(report.unverified.some((item) => item.includes('re-review required') && item.includes('src/Preview.tsx')));
  } finally {
    fs.rmSync(repo, { recursive: true, force: true });
  }
});

test('supply-chain rules catch competing lockfiles, manager mismatch, tracked .env, and independent units', () => {
  assert.equal(isRealEnvFile('.env'), true);
  assert.equal(isRealEnvFile('.env.local'), true);
  assert.equal(isRealEnvFile('.env.example'), false);
  assert.equal(isRealEnvFile('.env.template'), false);

  const competing = evaluateSupplyChain({
    lockfilesPresent: ['package-lock.json', 'pnpm-lock.yaml'],
    packageJsonObj: { name: 'demo', dependencies: { vue: '^3.5.0' } },
    trackedEnvFiles: ['.env.production'],
    untrackedRootEnvFiles: [],
    gitignoreExists: true,
    gitignoreText: '.env\n*.pem\n*.key\n'
  });
  assert.ok(competing.some((f) => f.code === 'JS_SEC_COMPETING_LOCKFILES'));
  assert.ok(competing.some((f) => f.code === 'JS_SEC_ENV_TRACKED' && f.tier === 'A'));

  const mismatch = evaluateSupplyChain({
    lockfilesPresent: ['pnpm-lock.yaml'],
    packageJsonObj: { name: 'demo', packageManager: 'npm@10.0.0' },
    gitignoreExists: false
  });
  assert.ok(mismatch.some((f) => f.code === 'JS_SEC_PACKAGE_MANAGER_MISMATCH'));
  assert.ok(mismatch.some((f) => f.code === 'JS_SEC_ENV_NOT_IGNORED'));

  const missingLock = evaluateSupplyChain({
    lockfilesPresent: [],
    packageJsonObj: { name: 'demo', devDependencies: { vitest: '^3.0.0' } },
    gitignoreExists: true,
    gitignoreText: '.env\n*.pem\n*.key\n'
  });
  assert.ok(missingLock.some((f) => f.code === 'JS_SEC_LOCKFILE_MISSING'));

  // Integration: workspace unit outside root workspaces with its own lockfile is surfaced in unverified[].
  const repo = makeTempDir();
  try {
    writeFile(repo, '.gitignore', '.env\n*.pem\n*.key\n');
    writeFile(repo, 'package.json', JSON.stringify({ name: 'ws', workspaces: ['packages/*'] }));
    writeFile(repo, 'pnpm-lock.yaml', 'lockfileVersion: 9.0\n');
    writeFile(
      repo,
      '.harness/manifest.json',
      JSON.stringify({
        schemaVersion: 1,
        repoShape: 'workspace',
        blueprint: 'slgh',
        languages: ['ts'],
        unitRoots: ['packages/*', 'tools/*'],
        protectedPaths: ['CONSTRAINTS.md'],
        units: [
          { path: 'packages/core', capabilities: ['pure-ts'], ruleKey: 'core' },
          { path: 'tools/standalone', capabilities: ['node-cli'], ruleKey: 'standalone' }
        ],
        gates: {},
        exemptions: []
      })
    );
    writeFile(repo, 'packages/core/package.json', '{"name":"core"}');
    writeFile(repo, 'tools/standalone/package.json', '{"name":"standalone"}');
    writeFile(repo, 'tools/standalone/package-lock.json', '{}');
    writeFile(repo, '.env.example', 'API_URL=https://example.com\n');
    initGitRepo(repo);

    const res = runSec(['--repo', repo, '--scope', 'supply-chain', '--json']);
    assert.equal(res.status, 0);
    const report = parseJsonReport(res);
    assert.equal(report.findings.filter((f) => f.code === 'JS_SEC_ENV_TRACKED').length, 0);
    assert.ok(report.unverified.some((u) => u.includes("tools/standalone") && u.includes('Independent install boundary')));

    writeFile(repo, '.env', 'TOP_SECRET=super-secret-value-not-printed\n');
    git(repo, ['add', '-f', '.env']);
    const trackedRes = runSec(['--repo', repo, '--scope', 'supply-chain', '--json']);
    assert.equal(trackedRes.status, 1);
    assert.ok(!trackedRes.stdout.includes('super-secret-value-not-printed'));
    assert.ok(parseJsonReport(trackedRes).findings.some((f) => f.code === 'JS_SEC_ENV_TRACKED'));
  } finally {
    fs.rmSync(repo, { recursive: true, force: true });
  }
});

test('dist scan detects sourcemaps, inline scripts under strict CSP, oversized skips, and masks secrets', () => {
  const html = [
    '<!doctype html><html><head>',
    '<script src="/app.js" type="module"></script>',
    '<script type="application/json" id="boot">{"ok":true}</script>',
    '<script data-src="/fake.js">window.__inline = 1;</script>',
    '</head></html>'
  ].join('\n');
  assert.equal(scanHtmlInlineScripts('dist/index.html', html, false)[0].severity, 'warn');
  assert.equal(scanHtmlInlineScripts('dist/index.html', html, true)[0].severity, 'blocking');

  const fakeAws = 'AKIA' + '1234567890ABCDEF';
  const fakeGh = 'ghp_' + 'AbCdEfGhIjKlMnOpQrStUvWxYz1234';
  const fakePem = '-----BEGIN ' + 'PRIVATE KEY-----';
  assert.ok(!maskSecret(fakeAws).includes(fakeAws));
  const secretFindings = scanTextForSecrets('dist/app.js', `${fakeAws}\n${fakeGh}\n${fakePem}\n`);
  assert.equal(secretFindings.length, 3);
  for (const item of secretFindings) {
    assert.ok(!item.message.includes(fakeAws));
    assert.ok(!item.message.includes(fakeGh));
    assert.ok(!item.message.includes(fakePem));
    assert.ok(item.message.includes('***'));
  }

  const repo = makeTempDir();
  try {
    writeFile(repo, '.gitignore', '.env\n*.pem\n*.key\n');
    writeFile(repo, 'dist/index.html', html);
    writeFile(repo, 'dist/app.js.map', '{"version":3}');
    writeFile(repo, 'dist/app.js', `export const k = "${fakeAws}";\n`);
    writeFile(repo, 'dist/huge.js', 'a'.repeat(70 * 1024));

    const res = runSec([
      '--repo',
      repo,
      '--scope',
      'dist',
      '--dist',
      'dist',
      '--strict-csp',
      '--max-dist-file-kb',
      '64',
      '--json'
    ]);
    assert.equal(res.status, 1);
    assert.ok(!res.stdout.includes(fakeAws));
    const report = parseJsonReport(res);
    const codes = new Set(report.findings.map((f) => f.code));
    assert.ok(codes.has('JS_SEC_SOURCEMAP_LEAK'));
    assert.ok(codes.has('JS_SEC_DIST_INLINE_SCRIPT'));
    assert.ok(codes.has('JS_SEC_DIST_SECRET_LEAK'));
    assert.ok(report.unverified.some((u) => u.includes('dist/huge.js') && u.includes('Skipped oversized')));

    const allowMapRes = runSec([
      '--repo',
      repo,
      '--scope',
      'dist',
      '--dist',
      'dist',
      '--allow-sourcemap',
      '--json'
    ]);
    const allowMapReport = parseJsonReport(allowMapRes);
    assert.equal(allowMapReport.findings.some((f) => f.code === 'JS_SEC_SOURCEMAP_LEAK'), false);
    assert.ok(allowMapReport.unverified.some((u) => u.includes('--allow-sourcemap')));
  } finally {
    fs.rmSync(repo, { recursive: true, force: true });
  }
});

test('check-js-security full scan fails closed with exit 2 when a manifest unit directory is missing', () => {
  const repo = makeTempDir();
  try {
    writeFile(
      repo,
      '.harness/manifest.json',
      JSON.stringify({
        schemaVersion: 1,
        repoShape: 'workspace',
        blueprint: 'slgh',
        languages: ['ts'],
        unitRoots: ['packages/*'],
        protectedPaths: ['CONSTRAINTS.md'],
        units: [{ path: 'packages/missing', capabilities: ['pure-ts'], ruleKey: 'missing' }],
        gates: {},
        exemptions: []
      })
    );
    const res = runSec(['--repo', repo, '--scope', 'source', '--scan-mode', 'full', '--json']);
    assert.equal(res.status, 2);
    const report = parseJsonReport(res);
    assert.equal(report.status, 'PROTOCOL_ERROR');
    assert.ok(report.findings.some((f) => f.code === 'JS_PROTO_INVALID_ARG' && f.file === 'packages/missing'));
  } finally {
    fs.rmSync(repo, { recursive: true, force: true });
  }
});
