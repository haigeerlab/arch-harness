import assert from 'node:assert/strict';
import { execFileSync, spawnSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';

import { safeResolveWithin } from '../lib/common.mjs';
import { pathToFileURL } from 'node:url';
import {
  buildEslintFlatConfig,
  countJsAssertionsInLine,
  countJsAssertionsInSource,
  extractEslintConcreteUnits,
  parseCoverageSummary,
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

test('pnpm workspace and ESLint concrete unit parsers handle wildcards and JSON-quoted files', () => {
  const yaml = `packages:\n  - "packages/*"\n  - 'apps/*'\n  - "!**/dist"\n`;
  assert.deepEqual(parsePnpmWorkspacePackages(yaml), ['packages/*', 'apps/*']);
  const eslintSrc = `export default [
    // { files: ['packages/ghost-in-comment/src/**/*.ts'] },
    { files: ['packages/*/src/**/*.ts'] },
    { "files": ["packages/core/src/**/*.ts", "apps/web/src/**/*.tsx"] }
  ];`;
  const units = extractEslintConcreteUnits(eslintSrc, ['packages', 'apps']);
  assert.deepEqual(
    units.map((u) => u.unitPath).sort(),
    ['apps/web', 'packages/core']
  );
});

test('LCOV and coverage-summary parsers validate integrity strictly', () => {
  const lcov = 'SF:/repo/src/a.ts\nDA:1,2\nDA:2,0\nLF:2\nLH:1\nend_of_record\n';
  const parsed = parseLcov(lcov, '/repo');
  assert.equal(parsed.error, null);
  assert.equal(parsed.map.get('src/a.ts').found, 2);
  assert.equal(parsed.map.get('src/a.ts').hit, 1);

  assert.ok(parseLcov('', '/repo').error);
  assert.ok(parseLcov('SF:a.ts\nLF:2\nLH:1\n', '/repo').error);
  assert.ok(parseLcov('SF:a.ts\nLF:2\nLH:3\nend_of_record\n', '/repo').error);
  assert.ok(parseCoverageSummary({ total: { lines: { total: 10, covered: 12 } } }).error);
  assert.ok(parseCoverageSummary({ total: { lines: { total: 0, covered: 0 } } }).error);
});

test('countJsAssertionsInLine and countJsAssertionsInSource ignore comments and strings', () => {
  assert.equal(countJsAssertionsInLine('expect(a).toBe(1); expect(b).toBe(2); // expect(c)'), 2);
  assert.equal(countJsAssertionsInLine('// assert.equal(1, 1)'), 0);
  const src = [
    '/* multi-line comment',
    '   expect(fake).toBe(0);',
    '   assert.equal(1, 2);',
    '*/',
    'const msg = "expect(notAnAssertion)";',
    'const tpl = `assert(alsoFake)`;',
    'expect(real).toBe(1);',
    'assert.equal(2, 2);'
  ].join('\n');
  assert.equal(countJsAssertionsInSource(src), 2);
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
  assert.ok(wsRes.code.includes('"jsx-a11y/alt-text": "error"'));
});

test('generated ESLint config factory binds jsx-a11y plugin only when passed and works with ghost-config', async () => {
  const dir = makeTempDir();
  try {
    fs.cpSync(path.join(EXAMPLES_DIR, 'workspace-mix'), dir, { recursive: true });
    const genPath = path.join(dir, 'eslint.config.mjs');
    const gen = runTool('generate-eslint-rules.mjs', ['--repo', dir, '--out', 'eslint.config.mjs', '--json']);
    assert.equal(gen.status, 0, gen.stdout);

    const mod = await import(`${pathToFileURL(genPath).href}?t=${Date.now()}`);
    assert.ok(Array.isArray(mod.default));
    for (const block of mod.default) {
      assert.equal(block.plugins, undefined);
      assert.equal(block.rules['jsx-a11y/alt-text'], undefined);
    }
    const fakePlugin = { rules: {} };
    const withA11y = mod.createExtJsTsConfig({ jsxA11yPlugin: fakePlugin });
    const uiBlock = withA11y.find((b) => b.name.endsWith('/ui'));
    const coreBlock = withA11y.find((b) => b.name.endsWith('/core'));
    assert.equal(uiBlock.plugins['jsx-a11y'], fakePlugin);
    assert.equal(uiBlock.rules['jsx-a11y/alt-text'], 'error');
    assert.equal(coreBlock.plugins, undefined);

    const okRes = runTool('check-js-ghost-config.mjs', ['--repo', dir, '--json']);
    assert.equal(okRes.status, 0, okRes.stdout);

    fs.rmSync(path.join(dir, 'packages/ui'), { recursive: true, force: true });
    const failRes = runTool('check-js-ghost-config.mjs', ['--repo', dir, '--json']);
    assert.equal(failRes.status, 1, failRes.stdout);
    const codes = new Set(JSON.parse(failRes.stdout).findings.map((f) => f.code));
    assert.ok(codes.has('JS_GHOST_ESLINT_UNIT'));
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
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

    // Deleting body inside an existing catch block creates an empty catch.
    fs.writeFileSync(
      path.join(dir, 'src/index.ts'),
      'export function run() {\n  try {\n    work();\n  } catch (err) {\n    log(err);\n  }\n}\n',
      'utf8'
    );
    git(dir, ['add', 'src/index.ts']);
    git(dir, ['commit', '-m', 'add catch handler']);
    fs.writeFileSync(
      path.join(dir, 'src/index.ts'),
      'export function run() {\n  try {\n    work();\n  } catch (err) {\n  }\n}\n',
      'utf8'
    );
    const delCatchRes = runTool('check-js-floor.mjs', ['--repo', dir, '--json']);
    assert.equal(delCatchRes.status, 1, delCatchRes.stdout);
    assert.ok(new Set(JSON.parse(delCatchRes.stdout).findings.map((f) => f.code)).has('JS_EMPTY_CATCH'));

    // Refactoring line wrap / merging assertions without net loss must pass.
    git(dir, ['checkout', '--', '.']);
    fs.writeFileSync(
      path.join(dir, 'tests/index.test.ts'),
      `import assert from 'node:assert/strict';\nimport { greet } from '../src/index.ts';\nassert.equal(\n  greet('world'),\n  'hello world'\n);\n`,
      'utf8'
    );
    const wrapRes = runTool('check-js-floor.mjs', ['--repo', dir, '--json']);
    assert.equal(wrapRes.status, 0, wrapRes.stdout);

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

    const baselinePath = path.join(dir, '.coverage-baseline.json');
    const beforeBaseline = fs.readFileSync(baselinePath, 'utf8');
    const okRes = runTool('check-coverage-ratchet.mjs', ['--repo', dir, '--json']);
    assert.equal(okRes.status, 0, okRes.stdout);
    assert.equal(fs.readFileSync(baselinePath, 'utf8'), beforeBaseline);

    // Explicit --update-baseline raises high-water mark when coverage improves.
    const upRes = runTool('check-coverage-ratchet.mjs', ['--repo', dir, '--update-baseline', '--json']);
    assert.equal(upRes.status, 0, upRes.stdout);
    assert.equal(JSON.parse(fs.readFileSync(baselinePath, 'utf8')).highWaterMarkPct, 100);

    // Invalid git --base fails closed with exit 2.
    const badBaseRes = runTool('check-coverage-ratchet.mjs', ['--repo', dir, '--base', 'no-such-ref', '--json']);
    assert.equal(badBaseRes.status, 2, badBaseRes.stdout);
    assert.equal(JSON.parse(badBaseRes.stdout).status, 'PROTOCOL_ERROR');

    // Escaping --lcov path fails closed with exit 2 even when --deferred is set.
    const escLcovRes = runTool('check-coverage-ratchet.mjs', ['--repo', dir, '--lcov', '../outside.info', '--deferred', '--json']);
    assert.equal(escLcovRes.status, 2, escLcovRes.stdout);
    assert.equal(JSON.parse(escLcovRes.stdout).status, 'PROTOCOL_ERROR');

    // New executable line missing from LCOV in an already-tracked file reduces changed-line coverage.
    fs.writeFileSync(
      path.join(dir, 'src/index.ts'),
      'export function greet(name: string): string {\n  const msg = `hello ${name}`;\n  const tag = "!";\n  const out = `${msg}${tag}`;\n  return out;\n}\n',
      'utf8'
    );
    const missLineRes = runTool('check-coverage-ratchet.mjs', ['--repo', dir, '--json']);
    assert.equal(missLineRes.status, 1, missLineRes.stdout);
    assert.ok(new Set(JSON.parse(missLineRes.stdout).findings.map((f) => f.code)).has('JS_COV_CHANGED_BELOW_MIN'));
    git(dir, ['checkout', '--', 'src/index.ts']);

    // Lower overall coverage below baseline high-water mark without modifying baseline.
    const hwmBeforeDrop = fs.readFileSync(baselinePath, 'utf8');
    fs.writeFileSync(path.join(dir, 'coverage/lcov.info'), 'SF:src/index.ts\nDA:1,1\nDA:2,0\nLF:2\nLH:1\nend_of_record\n', 'utf8');
    const dropRes = runTool('check-coverage-ratchet.mjs', ['--repo', dir, '--update-baseline', '--json']);
    assert.equal(dropRes.status, 1, dropRes.stdout);
    assert.equal(JSON.parse(dropRes.stdout).findings[0].code, 'JS_COV_RATCHET_DROPPED');
    assert.equal(fs.readFileSync(baselinePath, 'utf8'), hwmBeforeDrop);

    // Summary JSON fallback works when lcov is absent (100% satisfies raised HWM).
    fs.rmSync(path.join(dir, 'coverage/lcov.info'));
    fs.writeFileSync(
      path.join(dir, 'coverage/coverage-summary.json'),
      JSON.stringify({ total: { lines: { total: 100, covered: 100 } } }),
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

    // Invalid JSONC tsconfig.json returns PROTOCOL_ERROR (exit 2).
    fs.writeFileSync(path.join(dir, 'tsconfig.json'), '{ invalid jsonc', 'utf8');
    const badTsRes = runTool('check-js-ghost-config.mjs', ['--repo', dir, '--json']);
    assert.equal(badTsRes.status, 2, badTsRes.stdout);
    assert.equal(JSON.parse(badTsRes.stdout).status, 'PROTOCOL_ERROR');
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test('safeResolveWithin blocks traversal, existing symlinks, parent symlinks, and dangling symlinks', () => {
  const repo = makeTempDir('repo-');
  const outside = makeTempDir('out-');
  try {
    const secretFile = path.join(outside, 'secret.txt');
    fs.writeFileSync(secretFile, 'secret', 'utf8');
    fs.symlinkSync(secretFile, path.join(repo, 'escape.txt'));
    fs.symlinkSync(outside, path.join(repo, 'escape-dir'));
    fs.symlinkSync(path.join(outside, 'nonexistent.txt'), path.join(repo, 'dangling.txt'));
    assert.equal(safeResolveWithin(repo, '../outside.txt'), null);
    assert.equal(safeResolveWithin(repo, 'escape.txt'), null);
    assert.equal(safeResolveWithin(repo, 'escape-dir/new-file.txt'), null);
    assert.equal(safeResolveWithin(repo, 'dangling.txt'), null);
    assert.equal(safeResolveWithin(repo, '/etc/passwd'), null);
  } finally {
    fs.rmSync(repo, { recursive: true, force: true });
    fs.rmSync(outside, { recursive: true, force: true });
  }
});

test('generate-eslint-rules blocks sibling app relative imports and deep relative src imports', () => {
  const dir = makeTempDir();
  try {
    const manifestPath = path.join(dir, '.harness', 'manifest.json');
    fs.mkdirSync(path.dirname(manifestPath), { recursive: true });
    fs.writeFileSync(
      manifestPath,
      JSON.stringify({
        schemaVersion: 1,
        repoShape: 'workspace',
        blueprint: 'slgh',
        languages: ['ts'],
        unitRoots: ['packages/*', 'apps/*'],
        protectedPaths: ['CONSTRAINTS.md'],
        units: [
          { path: 'packages/utils', capabilities: ['pure-ts'], ruleKey: 'utils' },
          { path: 'apps/web', capabilities: ['react-spa'], ruleKey: 'web' },
          { path: 'apps/admin', capabilities: ['react-spa'], ruleKey: 'admin' }
        ],
        gates: {},
        exemptions: []
      }),
      'utf8'
    );
    const res = runTool('generate-eslint-rules.mjs', ['--repo', dir, '--out', 'eslint.generated.mjs', '--json']);
    assert.equal(res.status, 0, res.stdout);
    const generated = fs.readFileSync(path.join(dir, 'eslint.generated.mjs'), 'utf8');
    assert.ok(generated.includes('"../../admin/**"'));
    assert.ok(generated.includes('"../admin/**"'));
    assert.ok(generated.includes('"../../web/**"'));
    assert.ok(generated.includes('"../../*/src/**"'));
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test('check-coverage-ratchet ignores root config and generated files in changed-line denominator', () => {
  const dir = makeTempDir();
  try {
    fs.mkdirSync(path.join(dir, '.harness'), { recursive: true });
    fs.writeFileSync(
      path.join(dir, '.harness', 'manifest.json'),
      JSON.stringify({
        schemaVersion: 1,
        repoShape: 'workspace',
        blueprint: 'slgh',
        languages: ['ts'],
        unitRoots: ['apps/*'],
        protectedPaths: ['CONSTRAINTS.md'],
        units: [{ path: 'apps/web', capabilities: ['react-spa'], ruleKey: 'web' }],
        gates: {},
        exemptions: []
      }),
      'utf8'
    );
    fs.mkdirSync(path.join(dir, 'apps/web/src'), { recursive: true });
    fs.writeFileSync(path.join(dir, 'apps/web/src/index.ts'), 'export const ok = 1;\n', 'utf8');
    initGitRepo(dir);

    // Modify registered source (covered) plus unexecuted root configs, unit-level generated file, and unregistered unit file.
    fs.writeFileSync(path.join(dir, 'apps/web/src/index.ts'), 'export const ok = 1;\nexport const two = 2;\n', 'utf8');
    fs.writeFileSync(path.join(dir, 'apps/web/src/helper.generated.ts'), 'export const gen = 1;\nexport const gen2 = 2;\n', 'utf8');
    fs.writeFileSync(path.join(dir, 'eslint.config.mjs'), 'export default [{ rules: { semi: "error" } }];\n', 'utf8');
    fs.writeFileSync(path.join(dir, 'eslint.generated.mjs'), 'export const rules = [{ a: 1 }, { b: 2 }];\n', 'utf8');
    fs.writeFileSync(path.join(dir, 'vitest.config.ts'), 'export const cfg = { test: true };\n', 'utf8');
    fs.mkdirSync(path.join(dir, 'scripts'), { recursive: true });
    fs.writeFileSync(path.join(dir, 'scripts/helper.mjs'), 'export const util = 1;\nexport const util2 = 2;\n', 'utf8');
    execFileSync('git', ['add', '.'], { cwd: dir });
    fs.mkdirSync(path.join(dir, 'coverage'), { recursive: true });
    fs.writeFileSync(
      path.join(dir, 'coverage/lcov.info'),
      'TN:\nSF:apps/web/src/index.ts\nDA:1,1\nDA:2,1\nLF:2\nLH:2\nend_of_record\n',
      'utf8'
    );
    fs.writeFileSync(
      path.join(dir, '.coverage-baseline.json'),
      JSON.stringify({ highWaterMarkPct: 100 }),
      'utf8'
    );
    const res = runTool('check-coverage-ratchet.mjs', ['--repo', dir, '--json']);
    assert.equal(res.status, 0, res.stdout);
    assert.equal(JSON.parse(res.stdout).status, 'PASS');

    // Negative check: uncovered changed line inside registered business source must still fail.
    fs.writeFileSync(path.join(dir, 'apps/web/src/index.ts'), 'export const ok = 1;\nexport const two = 2;\nexport const three = 3;\n', 'utf8');
    execFileSync('git', ['add', 'apps/web/src/index.ts'], { cwd: dir });
    const failRes = runTool('check-coverage-ratchet.mjs', ['--repo', dir, '--json']);
    assert.equal(failRes.status, 1, failRes.stdout);
    assert.ok(JSON.parse(failRes.stdout).findings.some((f) => f.code === 'JS_COV_CHANGED_BELOW_MIN'));
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});
