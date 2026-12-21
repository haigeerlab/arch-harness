#!/usr/bin/env node
import fs from 'node:fs';
import path from 'node:path';
import {
  buildReport,
  emitReport,
  loadManifestIfPresent,
  makeFinding,
  parseCliArgs,
  protocolErrorReport,
  resolveBaseRef,
  runGit,
  safeResolveWithin
} from '../lib/common.mjs';
import { JS_TEST_FILE_RE } from '../lib/parsers.mjs';
import {
  IGNORED_SCAN_DIRS,
  MAX_UI_FILE_BYTES,
  SELF_IGNORE_RE,
  UI_CODE_FILE_RE,
  UI_JSX_FILE_RE,
  UI_SFC_FILE_RE,
  UI_STYLE_FILE_RE,
  checkStylesheetBloat,
  extractStyleBlocks,
  findFirstValidMotionLine,
  hasParentOrInvalidPath,
  hasReducedMotionQuery,
  isTokenFile,
  normalizeRelPath,
  parseForbidRawUiImports,
  scanCssDeclarationsForRawColors,
  scanJsxInlineRawColors,
  scanRawUiLibImports,
  stripCssNoisePreserveLines
} from '../lib/ui_rules.mjs';

const TOOL = 'ext-js-ts/check-ui-consistency';
const VALID_SCAN_MODES = new Set(['diff', 'full']);
const DEFAULT_PAGES_GLOB = 'src/pages/,src/views/,apps/';
const STATIC_LIMITATION_NOTE =
  'dynamic runtime styles, Tailwind arbitrary color classes, and CSS selector-level reduced-motion coverage are not verified by this static check';

const CLI_SCHEMA = {
  repo: { type: 'string', default: '.' },
  'scan-mode': { type: 'string', default: 'diff' },
  base: { type: 'string', default: null },
  'tokens-file': { type: 'string', default: null },
  'max-css-lines': { type: 'number', default: 400, min: 50, max: 5000 },
  'strict-tokens': { type: 'boolean', default: false },
  'forbid-raw-ui-imports': { type: 'string', default: null },
  'pages-glob': { type: 'string', default: DEFAULT_PAGES_GLOB },
  json: { type: 'boolean', default: false }
};

function failProtocol(code, file, message, fixHint, asJson) {
  process.exit(emitReport(protocolErrorReport(TOOL, code, file, message, fixHint), asJson));
}

function precheckOwnSchemaFlags(rawArgv, asJson) {
  for (let i = 0; i < rawArgv.length; i += 1) {
    const token = rawArgv[i];
    if (!token.startsWith('--')) {
      continue;
    }
    const name = token.slice(2);
    if (!Object.hasOwn(CLI_SCHEMA, name)) {
      failProtocol(
        'JS_PROTO_INVALID_ARG',
        '.',
        `Unknown option: --${name}`,
        'Pass only documented CLI flags',
        asJson
      );
    }
    if (CLI_SCHEMA[name].type !== 'boolean') {
      i += 1;
    }
  }
}

function validateRepoRoot(rawRepo, asJson) {
  const repoRoot = path.resolve(rawRepo);
  let stat;
  try {
    stat = fs.statSync(repoRoot);
  } catch (err) {
    failProtocol(
      'JS_PROTO_INVALID_ARG',
      rawRepo,
      `Repository path '${rawRepo}' is missing or unreadable: ${err ? err.message : 'unknown error'}`,
      'Pass an existing readable repository directory to --repo',
      asJson
    );
  }
  if (!stat.isDirectory()) {
    failProtocol(
      'JS_PROTO_INVALID_ARG',
      rawRepo,
      `Repository path '${rawRepo}' is not a directory`,
      'Pass a directory path to --repo',
      asJson
    );
  }
  return repoRoot;
}

function parsePathList(rawCsv, optionName, repoRoot, asJson) {
  const set = new Set();
  if (!rawCsv) {
    return set;
  }
  for (const part of rawCsv.split(',')) {
    const trimmed = part.trim();
    if (!trimmed) {
      failProtocol(
        'JS_PROTO_INVALID_ARG',
        '.',
        `${optionName} contains an empty path entry`,
        `Pass comma-separated in-repo relative paths to ${optionName}`,
        asJson
      );
    }
    if (hasParentOrInvalidPath(trimmed)) {
      failProtocol(
        'JS_PROTO_PATH_ESCAPE',
        trimmed,
        `${optionName} entry '${trimmed}' must be a clean in-repo relative path without '..'`,
        `Pass an in-repo relative path to ${optionName}`,
        asJson
      );
    }
    const normalized = normalizeRelPath(trimmed);
    const resolved = safeResolveWithin(repoRoot, normalized);
    if (resolved === null) {
      failProtocol(
        'JS_PROTO_PATH_ESCAPE',
        trimmed,
        `${optionName} entry '${trimmed}' escapes repository root or crosses a dangling symlink`,
        `Pass a safe in-repo relative path to ${optionName}`,
        asJson
      );
    }
    set.add(normalized);
  }
  return set;
}

function loadAndValidateScope(repoRoot, asJson) {
  const loaded = loadManifestIfPresent(repoRoot);
  if (!loaded.exists) {
    return { mode: 'root', roots: ['.'] };
  }
  if (loaded.error || !loaded.data) {
    const isEscape = typeof loaded.error === 'string' && /escapes repository root/i.test(loaded.error);
    failProtocol(
      isEscape ? 'JS_PROTO_PATH_ESCAPE' : 'JS_PROTO_INVALID_ARG',
      '.harness/manifest.json',
      loaded.error || 'Invalid .harness/manifest.json',
      'Fix .harness/manifest.json before running check-ui-consistency',
      asJson
    );
  }
  const shape = loaded.data.repoShape;
  if (shape === 'single') {
    return { mode: 'single', roots: ['.'] };
  }
  if (shape !== 'workspace') {
    failProtocol(
      'JS_PROTO_INVALID_ARG',
      '.harness/manifest.json',
      `Invalid repoShape '${String(shape)}' in .harness/manifest.json (expected 'single' or 'workspace')`,
      'Set repoShape to "single" or "workspace"',
      asJson
    );
  }
  const units = loaded.data.units;
  if (!Array.isArray(units) || units.length === 0) {
    failProtocol(
      'JS_PROTO_INVALID_ARG',
      '.harness/manifest.json',
      'Workspace manifest must contain a non-empty units[] array',
      'Register valid workspace units in .harness/manifest.json',
      asJson
    );
  }
  const rootSet = new Set();
  for (const unit of units) {
    if (!unit || typeof unit !== 'object' || typeof unit.path !== 'string' || unit.path.trim() === '') {
      failProtocol(
        'JS_PROTO_INVALID_ARG',
        '.harness/manifest.json',
        'Every entry in workspace units[] must be an object with a non-empty string path',
        'Fix units[].path in .harness/manifest.json',
        asJson
      );
    }
    if (hasParentOrInvalidPath(unit.path)) {
      failProtocol(
        'JS_PROTO_PATH_ESCAPE',
        unit.path,
        `Workspace unit path '${unit.path}' escapes repository root`,
        'Use a clean in-repo relative path for units[].path',
        asJson
      );
    }
    const normUnit = normalizeRelPath(unit.path) || '.';
    if (normUnit !== '.' && safeResolveWithin(repoRoot, normUnit) === null) {
      failProtocol(
        'JS_PROTO_PATH_ESCAPE',
        unit.path,
        `Workspace unit path '${unit.path}' escapes repository root or crosses a dangling symlink`,
        'Ensure units[].path resolves inside repository root',
        asJson
      );
    }
    rootSet.add(normUnit);
  }
  return { mode: 'workspace', roots: [...rootSet] };
}

function unitOfPath(relPath, scope) {
  const norm = normalizeRelPath(relPath);
  if (scope.mode !== 'workspace') {
    return '.';
  }
  let best = null;
  for (const root of scope.roots) {
    if (root === '.' || norm === root || norm.startsWith(`${root}/`)) {
      if (best === null || root.length > best.length) {
        best = root;
      }
    }
  }
  return best;
}

function isIgnoredPath(relPath) {
  const norm = normalizeRelPath(relPath);
  if (SELF_IGNORE_RE.test(norm)) {
    return true;
  }
  return norm.split('/').some((seg) => IGNORED_SCAN_DIRS.has(seg));
}

function isTargetUiFile(relPath) {
  return UI_STYLE_FILE_RE.test(relPath) || UI_CODE_FILE_RE.test(relPath);
}

function readCandidateFile(repoRoot, relPath, unverified, asJson) {
  const norm = normalizeRelPath(relPath);
  if (hasParentOrInvalidPath(norm)) {
    failProtocol(
      'JS_PROTO_PATH_ESCAPE',
      relPath,
      `Path '${relPath}' escapes repository root`,
      'Ensure all candidate paths remain inside repository root',
      asJson
    );
  }
  const absCandidate = path.join(repoRoot, norm);
  let lstat;
  try {
    lstat = fs.lstatSync(absCandidate);
  } catch (err) {
    if (err && err.code === 'ENOENT') {
      return null;
    }
    unverified.push(`${norm}: unable to inspect file (${err ? err.message : 'unknown error'})`);
    return null;
  }
  if (lstat.isSymbolicLink()) {
    const resolved = safeResolveWithin(repoRoot, norm);
    if (resolved === null) {
      failProtocol(
        'JS_PROTO_PATH_ESCAPE',
        norm,
        `Symlink '${norm}' escapes repository root or is dangling`,
        'Remove escaping or dangling symlink',
        asJson
      );
    }
    unverified.push(`${norm}: safe in-repo symlink skipped`);
    return null;
  }
  if (!lstat.isFile()) {
    return null;
  }
  if (safeResolveWithin(repoRoot, norm) === null) {
    failProtocol(
      'JS_PROTO_PATH_ESCAPE',
      norm,
      `Path '${norm}' escapes repository root`,
      'Ensure candidate file resolves inside repository root',
      asJson
    );
  }
  if (lstat.size > MAX_UI_FILE_BYTES) {
    unverified.push(`${norm}: skipped (${lstat.size} bytes exceeds ${MAX_UI_FILE_BYTES} byte limit)`);
    return null;
  }
  try {
    return fs.readFileSync(absCandidate, 'utf8');
  } catch (err) {
    unverified.push(`${norm}: unreadable file skipped (${err ? err.message : 'unknown error'})`);
    return null;
  }
}

function walkUnitFiles(repoRoot, unitRoot, unverified, asJson) {
  const results = [];
  const startAbs = unitRoot === '.' ? repoRoot : path.join(repoRoot, unitRoot);
  if (!fs.existsSync(startAbs)) {
    return results;
  }
  function visit(dirRel) {
    const dirAbs = dirRel === '.' ? repoRoot : path.join(repoRoot, dirRel);
    let entries;
    try {
      entries = fs.readdirSync(dirAbs, { withFileTypes: true });
    } catch (err) {
      unverified.push(`${dirRel}: unreadable directory skipped (${err ? err.message : 'unknown error'})`);
      return;
    }
    for (const entry of entries) {
      const childRel = dirRel === '.' ? entry.name : `${dirRel}/${entry.name}`;
      if (isIgnoredPath(childRel)) {
        continue;
      }
      const childAbs = path.join(repoRoot, childRel);
      let lstat;
      try {
        lstat = fs.lstatSync(childAbs);
      } catch (err) {
        if (err && err.code === 'ENOENT') {
          continue;
        }
        unverified.push(`${childRel}: unable to inspect entry (${err ? err.message : 'unknown error'})`);
        continue;
      }
      if (lstat.isSymbolicLink()) {
        if (safeResolveWithin(repoRoot, childRel) === null) {
          failProtocol(
            'JS_PROTO_PATH_ESCAPE',
            childRel,
            `Symlink '${childRel}' escapes repository root or is dangling`,
            'Remove escaping or dangling symlink',
            asJson
          );
        }
        unverified.push(`${childRel}: safe in-repo symlink skipped`);
        continue;
      }
      if (lstat.isDirectory()) {
        visit(childRel);
      } else if (lstat.isFile() && isTargetUiFile(childRel)) {
        results.push(normalizeRelPath(childRel));
      }
    }
  }
  visit(unitRoot);
  return results;
}

function parseGitDiffZ(stdout) {
  const tokens = stdout.split('\0');
  const changed = new Set();
  const deletedOrRenamedOld = [];
  for (let i = 0; i < tokens.length; ) {
    const status = tokens[i];
    if (!status) {
      i += 1;
      continue;
    }
    const code = status[0];
    if (code === 'R' || code === 'C') {
      const oldPath = tokens[i + 1];
      const newPath = tokens[i + 2];
      if (oldPath) {
        deletedOrRenamedOld.push(normalizeRelPath(oldPath));
      }
      if (newPath) {
        changed.add(normalizeRelPath(newPath));
      }
      i += 3;
    } else if (code === 'D') {
      const oldPath = tokens[i + 1];
      if (oldPath) {
        deletedOrRenamedOld.push(normalizeRelPath(oldPath));
      }
      i += 2;
    } else {
      const filePath = tokens[i + 1];
      if (filePath) {
        changed.add(normalizeRelPath(filePath));
      }
      i += 2;
    }
  }
  return { changed: [...changed], deletedOrRenamedOld };
}

function collectStyleSources(relPath, rawText) {
  const sources = [];
  const unverifiedNotes = [];
  if (UI_STYLE_FILE_RE.test(relPath)) {
    const allowLineComments = /\.(?:scss|less)$/i.test(relPath);
    sources.push({ cleaned: stripCssNoisePreserveLines(rawText, { allowLineComments }), startLine: 1 });
  } else if (UI_SFC_FILE_RE.test(relPath)) {
    const extracted = extractStyleBlocks(rawText);
    unverifiedNotes.push(...extracted.unverifiedNotes);
    for (const block of extracted.blocks) {
      const allowLineComments = block.lang === 'scss' || block.lang === 'less';
      sources.push({
        cleaned: stripCssNoisePreserveLines(block.content, { allowLineComments }),
        startLine: block.startLine
      });
    }
  }
  return { sources, unverifiedNotes };
}

function main() {
  const rawArgv = process.argv.slice(2);
  const asJsonHint = rawArgv.includes('--json');
  precheckOwnSchemaFlags(rawArgv, asJsonHint);

  const { values, error } = parseCliArgs(rawArgv, CLI_SCHEMA);
  if (error) {
    failProtocol('JS_PROTO_INVALID_ARG', '.', error, 'Pass valid CLI flags', asJsonHint);
  }
  if (!VALID_SCAN_MODES.has(values['scan-mode'])) {
    failProtocol(
      'JS_PROTO_INVALID_ARG',
      '.',
      `Invalid --scan-mode '${values['scan-mode']}' (expected 'diff' or 'full')`,
      'Pass --scan-mode diff or --scan-mode full',
      values.json
    );
  }
  if (!Number.isInteger(values['max-css-lines'])) {
    failProtocol(
      'JS_PROTO_INVALID_ARG',
      '.',
      `Option --max-css-lines must be an integer between 50 and 5000, got '${values['max-css-lines']}'`,
      'Pass an integer in range 50..5000 to --max-css-lines',
      values.json
    );
  }
  if (values['scan-mode'] === 'full' && values.base !== null) {
    failProtocol(
      'JS_PROTO_INVALID_ARG',
      '.',
      '--base cannot be used with --scan-mode full',
      'Remove --base or switch to --scan-mode diff',
      values.json
    );
  }

  let forbidRules = new Map();
  if (values['forbid-raw-ui-imports'] !== null) {
    const parsed = parseForbidRawUiImports(values['forbid-raw-ui-imports']);
    if (parsed.error || !parsed.rules) {
      failProtocol(
        'JS_PROTO_INVALID_ARG',
        '.',
        parsed.error || 'Invalid --forbid-raw-ui-imports',
        'Use format pkg:Comp1,Comp2;pkg2:Comp3',
        values.json
      );
    }
    forbidRules = parsed.rules;
  }

  const repoRoot = validateRepoRoot(values.repo, values.json);
  const customTokenSet = parsePathList(values['tokens-file'], '--tokens-file', repoRoot, values.json);
  const pagePrefixes = [...parsePathList(values['pages-glob'], '--pages-glob', repoRoot, values.json)];
  const scope = loadAndValidateScope(repoRoot, values.json);

  const findings = [];
  const unverified = [STATIC_LIMITATION_NOTE];
  const candidateSet = new Set();
  const deletedStyleUnits = new Set();

  if (values['scan-mode'] === 'full') {
    for (const root of scope.roots) {
      for (const rel of walkUnitFiles(repoRoot, root, unverified, values.json)) {
        candidateSet.add(rel);
      }
    }
  } else {
    unverified.push('untracked files are not scanned in diff mode; run --scan-mode full or stage files');
    const { baseRef, error: baseErr } = resolveBaseRef(repoRoot, values.base);
    if (baseErr || !baseRef) {
      failProtocol(
        'PROTO_GIT_MISSING',
        '.',
        baseErr || 'Failed to resolve git base ref',
        'Pass a valid git repository and --base ref',
        values.json
      );
    }
    const diffRes = runGit(repoRoot, [
      '-c',
      'core.quotepath=false',
      'diff',
      '-z',
      '--name-status',
      '--diff-filter=AMRDT',
      '--find-renames',
      baseRef
    ]);
    if (!diffRes.ok) {
      failProtocol(
        'PROTO_GIT_MISSING',
        '.',
        diffRes.stderr.trim() || 'git diff failed',
        'Ensure git diff succeeds against --base',
        values.json
      );
    }
    const { changed, deletedOrRenamedOld } = parseGitDiffZ(diffRes.stdout);
    for (const oldRel of deletedOrRenamedOld) {
      if (isIgnoredPath(oldRel) || !(UI_STYLE_FILE_RE.test(oldRel) || UI_SFC_FILE_RE.test(oldRel))) {
        continue;
      }
      const unit = unitOfPath(oldRel, scope);
      if (unit !== null) {
        deletedStyleUnits.add(unit);
      }
    }
    for (const rel of changed) {
      if (isIgnoredPath(rel) || !isTargetUiFile(rel)) {
        continue;
      }
      if (unitOfPath(rel, scope) === null) {
        continue;
      }
      candidateSet.add(rel);
    }
  }

  let sawSfcFile = false;
  const unitMotionHits = new Map();
  const fileCache = new Map();
  const sortedCandidates = [...candidateSet].sort();

  for (const relPath of sortedCandidates) {
    const rawText = readCandidateFile(repoRoot, relPath, unverified, values.json);
    if (rawText === null) {
      continue;
    }
    fileCache.set(relPath, rawText);
    const unit = unitOfPath(relPath, scope) ?? '.';
    const isTest = JS_TEST_FILE_RE.test(relPath);
    const isToken = isTokenFile(relPath, customTokenSet);

    if (UI_SFC_FILE_RE.test(relPath)) {
      sawSfcFile = true;
    }

    if (UI_STYLE_FILE_RE.test(relPath)) {
      const bloat = checkStylesheetBloat(relPath, rawText, values['max-css-lines'], customTokenSet);
      if (bloat) {
        findings.push(bloat);
      }
    }

    if (UI_STYLE_FILE_RE.test(relPath) || UI_SFC_FILE_RE.test(relPath)) {
      const { sources, unverifiedNotes } = collectStyleSources(relPath, rawText);
      unverified.push(...unverifiedNotes);
      for (const src of sources) {
        if (!isTest && !isToken) {
          findings.push(
            ...scanCssDeclarationsForRawColors(relPath, src.cleaned, {
              strictTokens: values['strict-tokens'],
              baseLine: src.startLine
            })
          );
        }
        if (!unitMotionHits.has(unit)) {
          const motionLine = findFirstValidMotionLine(src.cleaned, src.startLine);
          if (motionLine !== null) {
            unitMotionHits.set(unit, { file: relPath, line: motionLine });
          }
        }
      }
    }

    if (UI_JSX_FILE_RE.test(relPath)) {
      const jsxRes = scanJsxInlineRawColors(relPath, rawText, {
        strictTokens: values['strict-tokens'],
        customTokenSet
      });
      findings.push(...jsxRes.findings);
      unverified.push(...jsxRes.unverifiedNotes);
    }

    if (UI_CODE_FILE_RE.test(relPath) && forbidRules.size > 0) {
      const impRes = scanRawUiLibImports(relPath, rawText, forbidRules, pagePrefixes);
      findings.push(...impRes.findings);
      unverified.push(...impRes.unverifiedNotes);
    }
  }

  if (sawSfcFile) {
    unverified.push('SFC inline <style> blocks are excluded from stylesheet bloat checks in v1');
  }

  // Evaluate prefers-reduced-motion presence per unit for units with active motion or deleted/renamed style files.
  const unitsToCheckMotion = new Set([...unitMotionHits.keys(), ...deletedStyleUnits]);
  for (const unit of [...unitsToCheckMotion].sort()) {
    const unitFiles =
      values['scan-mode'] === 'full'
        ? sortedCandidates.filter((f) => (unitOfPath(f, scope) ?? '.') === unit)
        : walkUnitFiles(repoRoot, unit, unverified, values.json).filter(
            (f) => (unitOfPath(f, scope) ?? '.') === unit
          );

    let hasReduced = false;
    let firstMotion = unitMotionHits.get(unit) ?? null;

    for (const relPath of unitFiles) {
      if (!(UI_STYLE_FILE_RE.test(relPath) || UI_SFC_FILE_RE.test(relPath))) {
        continue;
      }
      const rawText = fileCache.has(relPath)
        ? fileCache.get(relPath)
        : readCandidateFile(repoRoot, relPath, unverified, values.json);
      if (rawText === null) {
        continue;
      }
      const { sources } = collectStyleSources(relPath, rawText);
      for (const src of sources) {
        if (hasReducedMotionQuery(src.cleaned)) {
          hasReduced = true;
          break;
        }
        if (firstMotion === null) {
          const motionLine = findFirstValidMotionLine(src.cleaned, src.startLine);
          if (motionLine !== null) {
            firstMotion = { file: relPath, line: motionLine };
          }
        }
      }
      if (hasReduced) {
        break;
      }
    }

    if (firstMotion !== null && !hasReduced) {
      findings.push(
        makeFinding(
          'JS_UI_MISSING_REDUCED_MOTION',
          'warn',
          'B',
          firstMotion.file,
          firstMotion.line,
          `Unit '${unit}' defines transition/animation without any prefers-reduced-motion media query`,
          'Add a @media (prefers-reduced-motion: reduce) fallback inside the same unit/app stylesheet',
          'AUTO_FIXABLE'
        )
      );
    }
  }

  process.exit(emitReport(buildReport(TOOL, findings, { unverified: [...new Set(unverified)] }), values.json));
}

main();
