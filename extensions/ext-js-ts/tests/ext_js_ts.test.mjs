import assert from 'node:assert/strict';
import { execFileSync, spawnSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';

import { safeResolveWithin } from '../lib/common.mjs';
import {
  buildEslintFlatConfig,
  extractEslintConcreteUnits,
  parseLcov,
  parsePnpmWorkspacePackages,
  stripJsonCommentsAndTrailingCommas
} from '../lib/parsers.mjs';

const EXT_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const BIN_DIR = path.join(EXT_ROOT, 'bin');
const EXAMPLES_DIR = path.join(EXT_ROOT, 'examples');
const CAPABILITIES = JSON.parse(fs.readFileSync(path.join(EXT_ROOT, 'capabilities.json'), 'utf8'));

function runTool(script, args) {
  return spawnSync(process.execPath, [path.join(BIN_DIR, script), ...args], {
    encoding: 'utf8'
  });
}

function makeTempDir(prefix = 'ext-js-ts-') {
  return fs.mkdtempSync(path.join(os.tmpdir(), prefix));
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

test('JSONC parser preserves URLs while stripping comments and trailing commas', () => {
  const raw = `{
    // comment line
    "homepage": "https://example.com/a/*b*/",
    /* block comment */
    "references": [
      { "path": "./packages/core", },
    ],
  }`;
  const parsed = JSON.parse(stripJsonCommentsAndTrailingCommas(raw));
  assert.equal(parsed.homepage, 'https://example.com/a/*b*/');
  assert.deepEqual(parsed.references, [{ path: './packages/core' }]);
});

test('pnpm workspace and ESLint concrete unit parsers handle wildcards safely', () => {
  const yaml = `packages:\n  - "packages/*"\n  - 'apps/*'\n  - "!**/dist"\n`;
  assert.deepEqual(parsePnpmWorkspacePackages(yaml), ['packages/*', 'apps/*']);
  const eslintSrc = `export default [
    // { files: ['packages/ghost-in-comment/src/**/*.ts'] },
    { files: ['packages/*/src/**/*.ts'] },
    { files: ['packages/core/src/**/*.ts', 'apps/web/src/**/*.tsx'] }
  ];`;
  const units = extractEslintConcreteUnits(eslintSrc, ['packages', 'apps']);
  assert.deepEqual(
    units.map((u) => u.unitPath).sort(),
    ['apps/web', 'packages/core']
  );
});

test('LCOV parser normalizes absolute repo-prefixed SF paths', () => {
  const lcov = 'SF:/repo/src/a.ts\nDA:1,2\nDA:2,0\nLF:2\nLH:1\nend_of_record\n';
  const map = parseLcov(lcov, '/repo');
  assert.equal(map.get('src/a.ts').found, 2);
  assert.equal(map.get('src/a.ts').hit, 1);
});

test('buildEslintFlatConfig supports single and mixed workspace capabilities', () => {
  const singleManifest = {
    repoShape: 'single',
    blueprint: 'contract-core',
    units: [{ path: '.', capabilities: ['node-cli'], ruleKey: 'cli' }]
  };
  const singleRes = buildEslintFlatConfig(singleManifest, CAPABILITIES);
  assert.deepEqual(singleRes.unknownCapabilities, []);
  assert.ok(singleRes.code.includes('src/**/*.{ts,tsx,js,jsx,mjs,cjs}'));

  const wsManifest = {
    repoShape: 'workspace',
    blueprint: 'slgh',
    units: [
      { path: 'packages/core', capabilities: ['pure-ts'], ruleKey: 'core' },
      { path: 'apps/web', capabilities: ['react-spa'], ruleKey: 'web' }
    ]
  };
  const wsRes = buildEslintFlatConfig(wsManifest, CAPABILITIES, { scope: '@acme' });
  assert.deepEqual(wsRes.unknownCapabilities, []);
  assert.ok(wsRes.code.includes('packages/core/src/**'));
  assert.ok(wsRes.code.includes('apps/web/src/**'));
  assert.ok(wsRes.code.includes('@acme/*/src'));
  assert.ok(wsRes.code.includes('jsxA11y=true'));
});

test('generate-eslint-rules writes config and detects drift with --check', () => {
  const dir = makeTempDir();
  try {
    fs.cpSync(path.join(EXAMPLES_DIR, 'workspace-mix'), dir, { recursive: true });
    const gen = runTool('generate-eslint-rules.mjs', ['--repo', dir, '--out', 'generated.eslint.mjs', '--json']);
    assert.equal(gen.status, 0, gen.stdout);

    const checkOk = runTool('generate-eslint-rules.mjs', ['--repo', dir, '--check', 'generated.eslint.mjs', '--json']);
    assert.equal(checkOk.status, 0, checkOk.stdout);

    fs.writeFileSync(path.join(dir, 'generated.eslint.mjs'), '// drifted\n', 'utf8');
    const checkDrift = runTool('generate-eslint-rules.mjs', ['--repo', dir, '--check', 'generated.eslint.mjs', '--json']);
    assert.equal(checkDrift.status, 1, checkDrift.stdout);
    const payload = JSON.parse(checkDrift.stdout);
    assert.equal(payload.findings[0].code, 'JS_ESLINT_CONFIG_DRIFT');
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test('check-js-floor detects dropped assertions, skip/only, multiline empty catch, and stubs', () => {
  const dir = makeTempDir();
  try {
    fs.cpSync(path.join(EXAMPLES_DIR, 'single-cli'), dir, { recursive: true });
    initGitRepo(dir);

    fs.writeFileSync(
      path.join(dir, 'src/index.ts'),
      [
        'export function broken(): void {',
        '  try {',
        '    run();',
        '  } catch (err) {',
        '  }',
        '  throw new Error("Not implemented");',
        '}'
      ].join('\n') + '\n',
      'utf8'
    );
    fs.writeFileSync(
      path.join(dir, 'tests/index.test.ts'),
      `it.skip('disabled', () => {});\n`,
      'utf8'
    );

    const res = runTool('check-js-floor.mjs', ['--repo', dir, '--json']);
    assert.equal(res.status, 1, res.stdout);
    const codes = new Set(JSON.parse(res.stdout).findings.map((f) => f.code));
    assert.ok(codes.has('JS_EMPTY_CATCH'));
    assert.ok(codes.has('JS_UNIMPLEMENTED_STUB'));
    assert.ok(codes.has('JS_TEST_SKIP_OR_ONLY'));
    assert.ok(codes.has('JS_ASSERTION_DROPPED'));

    // Full test file deletion also triggers JS_ASSERTION_DROPPED.
    git(dir, ['checkout', '--', '.']);
    fs.rmSync(path.join(dir, 'tests/index.test.ts'));
    const delRes = runTool('check-js-floor.mjs', ['--repo', dir, '--json']);
    assert.equal(delRes.status, 1, delRes.stdout);
    assert.equal(JSON.parse(delRes.stdout).findings[0].code, 'JS_ASSERTION_DROPPED');
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test('check-coverage-ratchet handles lcov, summary, ratchet drop, deferred 77, and invalid args', () => {
  const dir = makeTempDir();
  try {
    fs.cpSync(path.join(EXAMPLES_DIR, 'single-cli'), dir, { recursive: true });
    initGitRepo(dir);

    const okRes = runTool('check-coverage-ratchet.mjs', ['--repo', dir, '--json']);
    assert.equal(okRes.status, 0, okRes.stdout);

    // Lower overall coverage below baseline high-water mark.
    fs.writeFileSync(path.join(dir, 'coverage/lcov.info'), 'SF:src/index.ts\nDA:1,1\nDA:2,0\nLF:2\nLH:1\nend_of_record\n', 'utf8');
    const dropRes = runTool('check-coverage-ratchet.mjs', ['--repo', dir, '--json']);
    assert.equal(dropRes.status, 1, dropRes.stdout);
    assert.equal(JSON.parse(dropRes.stdout).findings[0].code, 'JS_COV_RATCHET_DROPPED');

    // Summary JSON fallback works when lcov is absent.
    fs.rmSync(path.join(dir, 'coverage/lcov.info'));
    fs.writeFileSync(
      path.join(dir, 'coverage/coverage-summary.json'),
      JSON.stringify({ total: { lines: { total: 100, covered: 98 } } }),
      'utf8'
    );
    const sumRes = runTool('check-coverage-ratchet.mjs', ['--repo', dir, '--json']);
    assert.equal(sumRes.status, 0, sumRes.stdout);

    // Missing coverage with --deferred exits 77.
    fs.rmSync(path.join(dir, 'coverage/coverage-summary.json'));
    const defRes = runTool('check-coverage-ratchet.mjs', ['--repo', dir, '--deferred', '--json']);
    assert.equal(defRes.status, 77, defRes.stdout);
    assert.equal(JSON.parse(defRes.stdout).status, 'SKIPPED');

    // Non-finite / negative number args exit 2.
    for (const bad of ['nan', 'inf', '-1', '101']) {
      const badRes = runTool('check-coverage-ratchet.mjs', ['--repo', dir, '--min-changed', bad, '--json']);
      assert.equal(badRes.status, 2, `${bad}: ${badRes.stdout}`);
      assert.equal(JSON.parse(badRes.stdout).status, 'PROTOCOL_ERROR');
    }
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test('check-js-ghost-config detects ghost tsconfig refs, workspace entries, eslint units, missing pkg, and unknown cap', () => {
  const dir = makeTempDir();
  try {
    fs.cpSync(path.join(EXAMPLES_DIR, 'workspace-mix'), dir, { recursive: true });
    const okRes = runTool('check-js-ghost-config.mjs', ['--repo', dir, '--json']);
    assert.equal(okRes.status, 0, okRes.stdout);

    fs.writeFileSync(
      path.join(dir, 'tsconfig.json'),
      JSON.stringify({ files: [], references: [{ path: './packages/ghost' }] }),
      'utf8'
    );
    fs.writeFileSync(path.join(dir, 'pnpm-workspace.yaml'), 'packages:\n  - "packages/*"\n  - "missing/*"\n', 'utf8');
    fs.writeFileSync(
      path.join(dir, 'eslint.config.mjs'),
      `export default [{ files: ['packages/deleted/src/**/*.ts'] }];\n`,
      'utf8'
    );
    fs.rmSync(path.join(dir, 'packages/core/package.json'));
    const manifestPath = path.join(dir, '.harness/manifest.json');
    const manifest = JSON.parse(fs.readFileSync(manifestPath, 'utf8'));
    manifest.units[0].capabilities = ['unknown-cap'];
    fs.writeFileSync(manifestPath, JSON.stringify(manifest), 'utf8');

    const failRes = runTool('check-js-ghost-config.mjs', ['--repo', dir, '--json']);
    assert.equal(failRes.status, 1, failRes.stdout);
    const codes = new Set(JSON.parse(failRes.stdout).findings.map((f) => f.code));
    assert.ok(codes.has('JS_GHOST_TSCONFIG_REF'));
    assert.ok(codes.has('JS_GHOST_WORKSPACE_ENTRY'));
    assert.ok(codes.has('JS_GHOST_ESLINT_UNIT'));
    assert.ok(codes.has('JS_UNIT_PACKAGE_MISSING'));
    assert.ok(codes.has('JS_CAPABILITY_UNKNOWN'));
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test('safeResolveWithin blocks traversal and symlink escapes', () => {
  const repo = makeTempDir('repo-');
  const outside = makeTempDir('out-');
  try {
    const secretFile = path.join(outside, 'secret.txt');
    fs.writeFileSync(secretFile, 'secret', 'utf8');
    fs.symlinkSync(secretFile, path.join(repo, 'escape.txt'));
    assert.equal(safeResolveWithin(repo, '../outside.txt'), null);
    assert.equal(safeResolveWithin(repo, 'escape.txt'), null);
    assert.equal(safeResolveWithin(repo, '/etc/passwd'), null);
  } finally {
    fs.rmSync(repo, { recursive: true, force: true });
    fs.rmSync(outside, { recursive: true, force: true });
  }
});
