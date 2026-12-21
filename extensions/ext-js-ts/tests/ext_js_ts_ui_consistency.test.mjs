import assert from 'node:assert/strict';
import { execFileSync, spawnSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';

import {
  extractParenArg,
  isTokenFile,
  parseForbidRawUiImports,
  stripCssNoisePreserveLines
} from '../lib/ui_rules.mjs';

const EXT_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const BIN_SCRIPT = path.join(EXT_ROOT, 'bin', 'check-ui-consistency.mjs');

function runUi(args) {
  return spawnSync(process.execPath, [BIN_SCRIPT, ...args], {
    encoding: 'utf8'
  });
}

function parseJsonReport(res) {
  const parsed = JSON.parse(res.stdout);
  assert.equal(parsed.exitCode, res.status);
  return parsed;
}

function makeTempDir(prefix = 'ext-js-ui-') {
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

test('isTokenFile matches exact positive/negative contract including multi-segment and camelCase themes', () => {
  const custom = new Set(['custom/my-palette.css']);
  for (const ok of [
    'src/styles/tokens.css',
    'packages/tokens/colors.ts',
    'src/theme-dark-mobile.css',
    'src/themeDark.ts',
    'src/styles/theme.mjs',
    'app/tokens/index.less',
    'custom/my-palette.css'
  ]) {
    assert.equal(isTokenFile(ok, custom), true, `expected token file: ${ok}`);
  }
  for (const no of [
    'src/components/TokenList.css',
    'src/pages/ThemeSettings.css',
    'src/styles/app.css',
    'src/views/theme-editor.vue'
  ]) {
    assert.equal(isTokenFile(no, custom), false, `expected non-token file: ${no}`);
  }
});

test('extractParenArg and stripCssNoisePreserveLines handle nested parens, SVG data URIs, and line comments', () => {
  const rel = 'rgb(from var(--accent) r g b / 0.2)';
  assert.deepEqual(extractParenArg(rel, 3), { arg: 'from var(--accent) r g b / 0.2', endIdx: rel.length - 1 });

  const scss = [
    '// #112233 comment line',
    '.icon { background: url("data:image/svg+xml,%3Csvg fill=\'%23ff0000\'%3E%3C/svg%3E"); }',
    '.link { background: url(https://example.com/bg.png); }',
    '/* multi\n#abcdef line */',
    '.ok { color: var(--accent); }'
  ].join('\n');
  const cleaned = stripCssNoisePreserveLines(scss, { allowLineComments: true });
  assert.equal(cleaned.split('\n').length, scss.split('\n').length);
  assert.equal(cleaned.includes('#112233'), false);
  assert.equal(cleaned.includes('%23ff0000'), false);
  assert.equal(cleaned.includes('#abcdef'), false);
  assert.equal(cleaned.includes('https://example.com/bg.png'), true);
});

test('CLI protocol checks reject prototype flags, invalid ranges, bad import specs, escapes, and broken workspace manifests', () => {
  const repo = makeTempDir();
  const outside = makeTempDir('ext-js-ui-out-');
  try {
    writeFile(repo, 'src/styles/tokens.css', ':root { --accent: #0ea5e9; }\n');
    writeFile(outside, 'secret.css', '.x { color: #fff; }\n');
    fs.symlinkSync(outside, path.join(repo, 'ext-link'));
    initGitRepo(repo);

    for (const args of [
      ['--repo', repo, '--scan-mode', 'partial', '--json'],
      ['--repo', repo, '--toString', '--json'],
      ['--repo', repo, '--scan-mode', 'full', '--base', 'main', '--json'],
      ['--repo', repo, '--scan-mode', 'full', '--max-css-lines', '49', '--json'],
      ['--repo', repo, '--scan-mode', 'full', '--max-css-lines', '5001', '--json'],
      ['--repo', repo, '--scan-mode', 'full', '--max-css-lines', '120.5', '--json'],
      ['--repo', repo, '--scan-mode', 'full', '--forbid-raw-ui-imports', 'antd', '--json'],
      ['--repo', repo, '--scan-mode', 'full', '--forbid-raw-ui-imports', ':Button', '--json'],
      ['--repo', repo, '--scan-mode', 'full', '--forbid-raw-ui-imports', 'antd:Button;', '--json'],
      ['--repo', repo, '--scan-mode', 'full', '--forbid-raw-ui-imports', 'antd:1Bad', '--json'],
      ['--repo', path.join(repo, 'missing-dir'), '--scan-mode', 'full', '--json']
    ]) {
      const res = runUi(args);
      assert.equal(res.status, 2, `expected exit 2 for ${args.join(' ')}`);
      const report = parseJsonReport(res);
      assert.equal(report.status, 'PROTOCOL_ERROR');
      assert.equal(report.findings[0].code, 'JS_PROTO_INVALID_ARG');
    }

    for (const args of [
      ['--repo', repo, '--scan-mode', 'full', '--tokens-file', 'src/../src/styles/tokens.css', '--json'],
      ['--repo', repo, '--scan-mode', 'full', '--tokens-file', '/etc/passwd', '--json'],
      ['--repo', repo, '--scan-mode', 'full', '--tokens-file', 'ext-link/secret.css', '--json'],
      ['--repo', repo, '--scan-mode', 'full', '--pages-glob', '../outside', '--json']
    ]) {
      const res = runUi(args);
      assert.equal(res.status, 2, `expected exit 2 for ${args.join(' ')}`);
      const report = parseJsonReport(res);
      assert.equal(report.status, 'PROTOCOL_ERROR');
      assert.equal(report.findings[0].code, 'JS_PROTO_PATH_ESCAPE');
    }

    // Broken workspace manifest must fail closed rather than falling back to single.
    writeFile(repo, '.harness/manifest.json', JSON.stringify({ schemaVersion: 1, repoShape: 'workspace' }));
    const badWsRes = runUi(['--repo', repo, '--scan-mode', 'full', '--json']);
    assert.equal(badWsRes.status, 2);
    assert.equal(parseJsonReport(badWsRes).findings[0].code, 'JS_PROTO_INVALID_ARG');

    // Escaping symlink discovered during full walk must trigger PROTOCOL_ERROR (2), not silent skip.
    fs.unlinkSync(path.join(repo, '.harness/manifest.json'));
    const escRes = runUi(['--repo', repo, '--scan-mode', 'full', '--json']);
    assert.equal(escRes.status, 2);
    assert.equal(parseJsonReport(escRes).findings[0].code, 'JS_PROTO_PATH_ESCAPE');
  } finally {
    fs.rmSync(repo, { recursive: true, force: true });
    fs.rmSync(outside, { recursive: true, force: true });
  }
});

test('AC1 frozen fixture matrix verifies TP/FP/FN across all 4 rules with zero false positives', () => {
  const repo = makeTempDir();
  try {
    // Compliant files (expected 0 findings).
    writeFile(repo, 'src/styles/tokens.css', ':root {\n  --accent: #0ea5e9;\n  --surface: #ffffff;\n}\n');
    writeFile(repo, 'src/styles/themeDark.ts', "export const dark = { bg: '#0f172a' };\n");
    writeFile(
      repo,
      'src/styles/compliant.css',
      [
        '/* #ff0000 inside comment */',
        '#app {',
        '  color: var(--accent);',
        '  background: rgb(from var(--accent) r g b / 0.2);',
        '  border-color: var(--surface);',
        '}',
        '.badge::before {',
        '  content: "#123456";',
        '}',
        '.icon {',
        '  background-image: url("data:image/svg+xml,%3Csvg fill=\'%23ff0000\'%3E%3C/svg%3E");',
        '}',
        '.static-box {',
        '  transition: none;',
        '}'
      ].join('\n') + '\n'
    );
    // 400-line stylesheet should NOT trigger bloat.
    writeFile(repo, 'src/styles/exact-400.css', Array.from({ length: 400 }, (_, i) => `.k${i} { color: var(--accent); }`).join('\n') + '\n');
    // Primitive wrapper & type-only & template-string import example should NOT trigger raw import.
    writeFile(repo, 'src/ui/primitives/Button.tsx', "import { Button } from 'antd';\nexport { Button };\n");
    writeFile(
      repo,
      'src/pages-extra/Docs.tsx',
      "import { Button } from 'antd';\nexport const d = Button;\n"
    );
    writeFile(
      repo,
      'src/pages/CleanPage.tsx',
      [
        "import type { ButtonProps } from 'antd';",
        "import { type ModalProps } from 'antd';",
        'export const snippet = `',
        "import { Button, Modal } from 'antd';",
        '`;',
        'export type P = ButtonProps & ModalProps;'
      ].join('\n') + '\n'
    );

    // Non-compliant files (frozen expected hits).
    writeFile(
      repo,
      'src/styles/bad.css',
      [
        '.card {',
        '  color: #3b82f6;',
        '  background: rgba(0, 0, 0, 0.5);',
        '  border-color: var(--accent, #fff);',
        '  outline-color: rgb(from #3b82f6 r g b / 0.2);',
        '  transition: opacity 150ms ease-out;',
        '}'
      ].join('\n') + '\n'
    );
    writeFile(
      repo,
      'src/components/Panel.vue',
      [
        '<template><div class="p">hi</div></template>',
        '<style scoped>',
        '.p { color: #10b981; }',
        '</style>'
      ].join('\n') + '\n'
    );
    writeFile(
      repo,
      'src/pages/Settings.tsx',
      [
        'import {',
        '  Button,',
        '  Modal as AntModal,',
        '  type InputProps',
        "} from 'antd';",
        "import SubBtn from 'antd/es/button';",
        "import * as AntdAll from 'antd';",
        'export function Settings() {',
        "  return <div style={{ color: '#ef4444' }}>{Button && AntModal && SubBtn && AntdAll && (null as unknown as InputProps)}</div>;",
        '}'
      ].join('\n') + '\n'
    );
    writeFile(
      repo,
      'src/styles/bloat.css',
      Array.from({ length: 401 }, (_, i) => `.b${i} { color: var(--accent); }`).join('\n') + '\n'
    );

    // Safe in-repo symlink should be skipped with unverified note (not protocol error).
    fs.symlinkSync(path.join(repo, 'src/styles/tokens.css'), path.join(repo, 'src/styles/tokens-link.css'));
    initGitRepo(repo);

    const parsedSpec = parseForbidRawUiImports('antd:Button;antd:Modal');
    assert.equal(parsedSpec.error, null);
    assert.deepEqual([...parsedSpec.rules.get('antd')].sort(), ['Button', 'Modal']);

    const res = runUi([
      '--repo',
      repo,
      '--scan-mode',
      'full',
      '--strict-tokens',
      '--forbid-raw-ui-imports',
      'antd:Button;antd:Modal',
      '--json'
    ]);
    assert.equal(res.status, 1, res.stdout);
    const report = parseJsonReport(res);
    assert.equal(report.status, 'FAIL');

    const expected = [
      'JS_UI_RAW_COLOR@src/styles/bad.css',
      'JS_UI_RAW_COLOR@src/styles/bad.css',
      'JS_UI_RAW_COLOR@src/styles/bad.css',
      'JS_UI_RAW_COLOR@src/styles/bad.css',
      'JS_UI_RAW_COLOR@src/components/Panel.vue',
      'JS_UI_RAW_COLOR@src/pages/Settings.tsx',
      'JS_UI_STYLESHEET_BLOAT@src/styles/bloat.css',
      'JS_UI_MISSING_REDUCED_MOTION@src/styles/bad.css',
      'JS_UI_RAW_LIB_IMPORT@src/pages/Settings.tsx',
      'JS_UI_RAW_LIB_IMPORT@src/pages/Settings.tsx'
    ].sort();

    const actual = report.findings.map((f) => `${f.code}@${f.file}`).sort();
    assert.deepEqual(actual, expected);

    // Confirm TP/FP/FN per rule = exact match (100% recall, 0 FP).
    const rules = ['JS_UI_RAW_COLOR', 'JS_UI_STYLESHEET_BLOAT', 'JS_UI_MISSING_REDUCED_MOTION', 'JS_UI_RAW_LIB_IMPORT'];
    for (const rule of rules) {
      const expCount = expected.filter((e) => e.startsWith(`${rule}@`)).length;
      const actCount = actual.filter((a) => a.startsWith(`${rule}@`)).length;
      assert.equal(actCount, expCount, `rule ${rule} mismatch`);
    }

    const unv = report.unverified.join('\n');
    assert.match(unv, /SFC inline <style> blocks are excluded/);
    assert.match(unv, /safe in-repo symlink skipped/);
    assert.match(unv, /deep import from 'antd\/es\/button'/);
    assert.match(unv, /namespace import from 'antd'/);
  } finally {
    fs.rmSync(repo, { recursive: true, force: true });
  }
});

test('diff mode handles spaces/unicode, renames, untracked notice, workspace isolation, and deleted reduced-motion file', () => {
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
        unitRoots: ['apps/*'],
        protectedPaths: [],
        units: [
          { path: 'apps/a', capabilities: ['react-spa'], ruleKey: 'app-a' },
          { path: 'apps/b', capabilities: ['react-spa'], ruleKey: 'app-b' }
        ],
        gates: {},
        exemptions: []
      })
    );
    writeFile(repo, 'apps/a/src/motion.css', '.btn { transition: opacity 150ms; }\n');
    writeFile(repo, 'apps/a/src/reduced-motion.css', '@media (prefers-reduced-motion: reduce) { .btn { transition: none; } }\n');
    writeFile(repo, 'apps/b/src/global.css', '@media (prefers-reduced-motion: reduce) { * { transition: none; } }\n');
    writeFile(repo, 'unregistered/dirty.css', '.x { color: #ff0000; }\n');
    initGitRepo(repo);

    // Baseline passes with 0 findings (apps/a has its own reduced-motion query; unregistered is ignored).
    const baseRes = runUi(['--repo', repo, '--scan-mode', 'full', '--strict-tokens', '--json']);
    assert.equal(baseRes.status, 0, baseRes.stdout);
    assert.equal(parseJsonReport(baseRes).findings.length, 0);

    // Delete apps/a reduced-motion.css and add a file with spaces & unicode name.
    fs.unlinkSync(path.join(repo, 'apps/a/src/reduced-motion.css'));
    writeFile(repo, 'apps/a/src/卡片 样式.css', '.c { color: #123456; }\n');
    git(repo, ['add', 'apps/a/src/卡片 样式.css']);
    // Leave an untracked CSS file to verify notice.
    writeFile(repo, 'apps/a/src/untracked.css', '.u { color: #654321; }\n');

    const diffRes = runUi(['--repo', repo, '--scan-mode', 'diff', '--json']);
    assert.equal(diffRes.status, 0, diffRes.stdout);
    const diffReport = parseJsonReport(diffRes);
    const codes = diffReport.findings.map((f) => `${f.code}@${f.file}`).sort();
    assert.deepEqual(codes, [
      'JS_UI_MISSING_REDUCED_MOTION@apps/a/src/motion.css',
      'JS_UI_RAW_COLOR@apps/a/src/卡片 样式.css'
    ]);
    assert.match(diffReport.unverified.join('\n'), /untracked files are not scanned in diff mode/);

    // Replacing a tracked stylesheet with an escaping symlink (git typechange 'T') must fail closed with exit 2.
    const outsideDir = makeTempDir('ext-js-ui-tc-');
    try {
      const outsideCss = path.join(outsideDir, 'escape.css');
      fs.writeFileSync(outsideCss, '.x { color: #000; }\n', 'utf8');
      const targetCss = path.join(repo, 'apps/a/src/motion.css');
      fs.unlinkSync(targetCss);
      fs.symlinkSync(outsideCss, targetCss);
      const tcRes = runUi(['--repo', repo, '--scan-mode', 'diff', '--json']);
      assert.equal(tcRes.status, 2, tcRes.stdout);
      assert.equal(parseJsonReport(tcRes).findings[0].code, 'JS_PROTO_PATH_ESCAPE');
    } finally {
      fs.rmSync(outsideDir, { recursive: true, force: true });
    }
  } finally {
    fs.rmSync(repo, { recursive: true, force: true });
  }
});
