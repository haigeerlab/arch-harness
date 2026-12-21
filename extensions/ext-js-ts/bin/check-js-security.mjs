#!/usr/bin/env node
import fs from 'node:fs';
import path from 'node:path';
import {
  EXIT_NA,
  MANIFEST_REL_PATH,
  buildReport,
  emitReport,
  isFileWithinRepo,
  loadManifestIfPresent,
  makeFinding,
  parseCliArgs,
  protocolErrorReport,
  readTextWithinRepo,
  resolveBaseRef,
  runGit,
  safeResolveWithin
} from '../lib/common.mjs';
import { parseJsDiff, parsePnpmWorkspacePackages } from '../lib/parsers.mjs';
import {
  DIST_TEXT_FILE_RE,
  IGNORED_SCAN_DIRS,
  LOCKFILE_MANAGERS,
  SECURITY_SOURCE_FILE_RE,
  evaluateSupplyChain,
  hasParentOrInvalidPath,
  isRealEnvFile,
  normalizeRelPath,
  scanHtmlInlineScripts,
  scanSourceSecurity,
  scanTextForSecrets
} from '../lib/security_rules.mjs';

const TOOL = 'ext-js-ts/check-js-security';
const VALID_SCOPES = new Set(['all', 'static', 'source', 'supply-chain', 'dist']);
const VALID_SCAN_MODES = new Set(['diff', 'full']);
const STATIC_LIMITATION_NOTE =
  'dynamic runtime security, CSP HTTP headers, dependency CVE advisories, install-script source review, and full AST dataflow analysis are not executed by this static check';

function failProtocol(code, file, message, fixHint, asJson) {
  process.exit(emitReport(protocolErrorReport(TOOL, code, file, message, fixHint), asJson));
}

function inspectDistDir(repoRoot, rawDist) {
  if (hasParentOrInvalidPath(rawDist)) {
    return { state: 'ESCAPE', resolved: null, error: `Dist path '${rawDist}' must be a clean relative path without '..'` };
  }
  const normalized = normalizeRelPath(rawDist);
  if (!normalized) {
    return { state: 'ESCAPE', resolved: null, error: `Dist path '${rawDist}' is empty after normalization` };
  }
  const resolved = safeResolveWithin(repoRoot, normalized);
  if (resolved === null) {
    return { state: 'ESCAPE', resolved: null, error: `Dist path '${rawDist}' escapes repository root or crosses a dangling symlink` };
  }
  let stat;
  try {
    stat = fs.statSync(resolved);
  } catch (err) {
    if (err && err.code === 'ENOENT') {
      return { state: 'MISSING', resolved, relPath: normalized, error: null };
    }
    if (err && err.code === 'ENOTDIR') {
      return {
        state: 'NOT_A_DIRECTORY',
        resolved,
        relPath: normalized,
        error: `Dist path '${rawDist}' traverses a non-directory path component`
      };
    }
    return {
      state: 'ACCESS_ERROR',
      resolved,
      relPath: normalized,
      error: `Unable to stat dist path '${rawDist}': ${err ? err.message : 'unknown error'}`
    };
  }
  if (!stat.isDirectory()) {
    return {
      state: 'NOT_A_DIRECTORY',
      resolved,
      relPath: normalized,
      error: `Dist path '${rawDist}' exists but is not a directory`
    };
  }
  return { state: 'EXISTS_DIR', resolved, relPath: normalized, error: null };
}

function parseAllowHtmlSink(rawCsv, repoRoot, asJson) {
  const allowSet = new Set();
  const missingFindings = [];
  if (!rawCsv) {
    return { allowSet, missingFindings };
  }
  const parts = rawCsv.split(',');
  for (const part of parts) {
    const trimmed = part.trim();
    if (!trimmed) {
      failProtocol(
        'JS_PROTO_INVALID_ARG',
        '.',
        '--allow-html-sink contains an empty path entry',
        'Pass comma-separated in-repo relative file paths without empty entries',
        asJson
      );
    }
    if (hasParentOrInvalidPath(trimmed)) {
      failProtocol(
        'JS_PROTO_PATH_ESCAPE',
        trimmed,
        `Allowlist path '${trimmed}' must be a clean in-repo relative path without '..'`,
        'Pass an in-repo relative file path to --allow-html-sink',
        asJson
      );
    }
    const normalized = normalizeRelPath(trimmed);
    const resolved = safeResolveWithin(repoRoot, normalized);
    if (resolved === null) {
      failProtocol(
        'JS_PROTO_PATH_ESCAPE',
        trimmed,
        `Allowlist path '${trimmed}' escapes repository root or crosses a dangling symlink`,
        'Pass a safe in-repo relative file path to --allow-html-sink',
        asJson
      );
    }
    if (!isFileWithinRepo(repoRoot, normalized)) {
      missingFindings.push(
        makeFinding(
          'JS_SEC_ALLOWLIST_MISSING',
          'blocking',
          'B',
          normalized,
          1,
          `--allow-html-sink entry '${normalized}' does not exist as a regular file inside repository`,
          `Restore '${normalized}' or remove the stale entry from --allow-html-sink`,
          'PLAN_UPDATE'
        )
      );
      continue;
    }
    allowSet.add(normalized);
  }
  return { allowSet, missingFindings };
}

function readTextOrFail(repoRoot, relPath, asJson) {
  try {
    return readTextWithinRepo(repoRoot, relPath);
  } catch (err) {
    failProtocol(
      'JS_PROTO_INVALID_ARG',
      relPath,
      `Unable to read file '${relPath}': ${err ? err.message : 'unknown error'}`,
      `Verify read permissions for '${relPath}'`,
      asJson
    );
  }
}

function validateRepoRoot(repoRoot, rawRepo, asJson) {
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
}

function walkFilesWithinRepo(repoRoot, startRel, options = {}) {
  const skipDirs = options.skipDirs ?? new Set();
  const onReadError = options.onReadError ?? null;
  const collected = [];
  const startAbs = safeResolveWithin(repoRoot, startRel);
  if (startAbs === null) {
    return collected;
  }
  const visit = (absDir, relDir) => {
    let entries;
    try {
      entries = fs.readdirSync(absDir, { withFileTypes: true });
    } catch (err) {
      if (onReadError) {
        onReadError(relDir, err);
      }
      return;
    }
    entries.sort((a, b) => a.name.localeCompare(b.name));
    for (const entry of entries) {
      const childRel = relDir === '.' ? entry.name : `${relDir}/${entry.name}`;
      if (entry.isDirectory()) {
        if (skipDirs.has(entry.name)) {
          continue;
        }
        const childAbs = safeResolveWithin(repoRoot, childRel);
        if (childAbs === null) {
          continue;
        }
        visit(childAbs, childRel);
      } else if (entry.isFile()) {
        const childAbs = safeResolveWithin(repoRoot, childRel);
        if (childAbs !== null) {
          collected.push({ relPath: childRel, absPath: childAbs });
        }
      }
    }
  };
  visit(startAbs, normalizeRelPath(startRel) || '.');
  return collected;
}

function loadWorkspaceUnitPrefixes(repoRoot, rootPkg) {
  const prefixes = [];
  const pnpmWs = readTextWithinRepo(repoRoot, 'pnpm-workspace.yaml');
  let rawPatterns = [];
  if (pnpmWs !== null) {
    rawPatterns = parsePnpmWorkspacePackages(pnpmWs);
  } else if (Array.isArray(rootPkg?.workspaces)) {
    rawPatterns = rootPkg.workspaces.filter((item) => typeof item === 'string');
  } else if (rootPkg?.workspaces && Array.isArray(rootPkg.workspaces.packages)) {
    rawPatterns = rootPkg.workspaces.packages.filter((item) => typeof item === 'string');
  }
  for (const raw of rawPatterns) {
    const cleaned = raw.replace(/^\.\//, '').replace(/\/+$/, '');
    if (cleaned.endsWith('/*')) {
      prefixes.push({ kind: 'prefix', value: cleaned.slice(0, -2) });
    } else if (cleaned && !/[*?{}[\]]/.test(cleaned)) {
      prefixes.push({ kind: 'exact', value: cleaned });
    }
  }
  return prefixes;
}

function isCoveredByWorkspace(unitPath, wsRules) {
  return wsRules.some((rule) => {
    if (rule.kind === 'exact') {
      return unitPath === rule.value;
    }
    return unitPath.startsWith(`${rule.value}/`);
  });
}

function runSourceScan(repoRoot, values, allowSet, findings, unverified) {
  if (values['scan-mode'] === 'diff') {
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
      '--unified=3',
      '--no-color',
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
    const { changedLines } = parseJsDiff(diffRes.stdout);
    const touchedAllowlisted = new Set();
    for (const [file, lineSet] of changedLines.entries()) {
      const normalized = normalizeRelPath(file);
      if (allowSet.has(normalized)) {
        touchedAllowlisted.add(normalized);
      }
      if (!SECURITY_SOURCE_FILE_RE.test(normalized)) {
        continue;
      }
      const text = readTextOrFail(repoRoot, normalized, values.json);
      if (text === null) {
        continue;
      }
      const res = scanSourceSecurity(normalized, text, {
        allowedHtmlSinks: allowSet,
        onlyLines: lineSet
      });
      findings.push(...res.findings);
      if (res.allowlistedHtmlSinkHit) {
        unverified.push(`HTML sink allowlist applied to '${normalized}'; verify allowlist sanitizer manually`);
      }
    }
    for (const file of touchedAllowlisted) {
      unverified.push(`HTML sink allowlist file '${file}' was modified in diff; re-review required`);
    }
    return;
  }

  // Full scan mode: scan registered units if manifest exists, otherwise scan repo root.
  const scanRoots = [];
  const manifestRes = loadManifestIfPresent(repoRoot);
  if (manifestRes.error) {
    failProtocol(
      'PROTO_MANIFEST_INVALID',
      MANIFEST_REL_PATH,
      manifestRes.error,
      `Fix ${MANIFEST_REL_PATH} before running --scan-mode full`,
      values.json
    );
  }
  if (manifestRes.exists && manifestRes.data && Array.isArray(manifestRes.data.units) && manifestRes.data.units.length > 0) {
    for (const unit of manifestRes.data.units) {
      if (unit && typeof unit.path === 'string' && !hasParentOrInvalidPath(unit.path)) {
        scanRoots.push(normalizeRelPath(unit.path) || '.');
      }
    }
  }
  if (scanRoots.length === 0) {
    scanRoots.push('.');
  }
  const seenFiles = new Set();
  const onReadError = (relDir, err) => {
    failProtocol(
      'JS_PROTO_INVALID_ARG',
      relDir,
      `Unable to list directory '${relDir}': ${err ? err.message : 'unknown error'}`,
      `Verify read permissions for '${relDir}'`,
      values.json
    );
  };
  for (const rootRel of scanRoots) {
    const files = walkFilesWithinRepo(repoRoot, rootRel, { skipDirs: IGNORED_SCAN_DIRS, onReadError });
    for (const { relPath } of files) {
      if (seenFiles.has(relPath) || !SECURITY_SOURCE_FILE_RE.test(relPath)) {
        continue;
      }
      seenFiles.add(relPath);
      const text = readTextOrFail(repoRoot, relPath, values.json);
      if (text === null) {
        continue;
      }
      const res = scanSourceSecurity(relPath, text, { allowedHtmlSinks: allowSet });
      findings.push(...res.findings);
      if (res.allowlistedHtmlSinkHit) {
        unverified.push(`HTML sink allowlist applied to '${relPath}'; verify allowlist sanitizer manually`);
      }
    }
  }
}

function runSupplyChainScan(repoRoot, values, findings, unverified) {
  const workTree = runGit(repoRoot, ['rev-parse', '--is-inside-work-tree']);
  if (!workTree.ok || workTree.stdout.trim() !== 'true') {
    failProtocol(
      'PROTO_GIT_MISSING',
      '.',
      `Path '${repoRoot}' is not inside a valid git work tree`,
      'Run supply-chain check inside a valid git repository',
      values.json
    );
  }

  const lockfilesPresent = Object.keys(LOCKFILE_MANAGERS).filter((lf) => isFileWithinRepo(repoRoot, lf));
  let packageJsonObj = null;
  const pkgText = readTextWithinRepo(repoRoot, 'package.json');
  if (pkgText !== null) {
    try {
      packageJsonObj = JSON.parse(pkgText);
    } catch {
      packageJsonObj = null;
    }
  }

  const lsRes = runGit(repoRoot, ['-c', 'core.quotepath=false', 'ls-files']);
  if (!lsRes.ok) {
    failProtocol(
      'PROTO_GIT_MISSING',
      '.',
      lsRes.stderr.trim() || 'git ls-files failed',
      'Ensure git ls-files succeeds inside the repository',
      values.json
    );
  }
  const trackedFiles = lsRes.stdout
    .split('\n')
    .map((line) => line.trim())
    .filter((line) => line.length > 0);
  const trackedEnvFiles = trackedFiles.filter((file) => isRealEnvFile(file));

  const untrackedRootEnvFiles = [];
  let rootEntries = [];
  try {
    rootEntries = fs.readdirSync(repoRoot, { withFileTypes: true });
  } catch {
    rootEntries = [];
  }
  const trackedSet = new Set(trackedFiles);
  for (const entry of rootEntries) {
    if (!entry.isFile() || !isRealEnvFile(entry.name) || trackedSet.has(entry.name)) {
      continue;
    }
    const ignoreRes = runGit(repoRoot, ['check-ignore', '--quiet', '--', entry.name]);
    if (!ignoreRes.ok) {
      untrackedRootEnvFiles.push(entry.name);
    }
  }

  const gitignoreExists = isFileWithinRepo(repoRoot, '.gitignore');
  const gitignoreText = gitignoreExists ? readTextWithinRepo(repoRoot, '.gitignore') ?? '' : '';

  findings.push(
    ...evaluateSupplyChain({
      lockfilesPresent,
      packageJsonObj,
      trackedEnvFiles,
      untrackedRootEnvFiles,
      gitignoreExists,
      gitignoreText
    })
  );

  unverified.push("Supply-chain boundary checked: '.'");

  // Surface registered workspace units that live outside root workspaces with their own lockfile.
  const manifestRes = loadManifestIfPresent(repoRoot);
  if (manifestRes.error) {
    unverified.push(`Unable to inspect workspace units from ${MANIFEST_REL_PATH}: ${manifestRes.error}`);
  } else if (manifestRes.exists && manifestRes.data && manifestRes.data.repoShape === 'workspace') {
    const wsRules = loadWorkspaceUnitPrefixes(repoRoot, packageJsonObj);
    for (const unit of manifestRes.data.units ?? []) {
      if (!unit || typeof unit.path !== 'string' || unit.path === '.' || hasParentOrInvalidPath(unit.path)) {
        continue;
      }
      const unitPath = normalizeRelPath(unit.path);
      if (isCoveredByWorkspace(unitPath, wsRules)) {
        continue;
      }
      const unitLockfiles = Object.keys(LOCKFILE_MANAGERS).filter((lf) =>
        isFileWithinRepo(repoRoot, `${unitPath}/${lf}`)
      );
      if (unitLockfiles.length > 0) {
        unverified.push(
          `Independent install boundary '${unitPath}' has lockfile(s) (${unitLockfiles.join(', ')}); run --repo ${unitPath} --scope supply-chain separately`
        );
      }
    }
  }
}

function runDistScan(repoRoot, distInfo, values, findings, unverified) {
  const maxBytes = values['max-dist-file-kb'] * 1024;
  const distSkipDirs = distInfo.relPath === '.' ? new Set(['.git', 'node_modules']) : new Set();
  const files = walkFilesWithinRepo(repoRoot, distInfo.relPath, {
    skipDirs: distSkipDirs,
    onReadError: (relDir, err) => {
      failProtocol(
        'JS_PROTO_INVALID_ARG',
        relDir,
        `Unable to list dist directory '${relDir}': ${err ? err.message : 'unknown error'}`,
        `Verify read permissions for '${relDir}'`,
        values.json
      );
    }
  });
  let sawAllowSourcemap = false;
  for (const { relPath, absPath } of files) {
    if (relPath.toLowerCase().endsWith('.map')) {
      if (values['allow-sourcemap']) {
        sawAllowSourcemap = true;
      } else {
        findings.push(
          makeFinding(
            'JS_SEC_SOURCEMAP_LEAK',
            'blocking',
            'C',
            relPath,
            1,
            `Source map artifact '${relPath}' found in built output`,
            'Disable production sourcemap emission or strip *.map before publishing (or pass --allow-sourcemap only when intentionally managed)',
            'AUTO_FIXABLE'
          )
        );
      }
      continue;
    }

    if (!DIST_TEXT_FILE_RE.test(relPath)) {
      continue;
    }

    let stat;
    try {
      stat = fs.statSync(absPath);
    } catch {
      unverified.push(`Unable to stat dist artifact '${relPath}'; skipped`);
      continue;
    }
    if (stat.size > maxBytes) {
      const sizeKb = Math.ceil(stat.size / 1024);
      unverified.push(
        `Skipped oversized dist artifact '${relPath}' (${sizeKb}KB > ${values['max-dist-file-kb']}KB)`
      );
      continue;
    }

    const text = readTextOrFail(repoRoot, relPath, values.json);
    if (text === null) {
      continue;
    }
    if (relPath.toLowerCase().endsWith('.html')) {
      findings.push(...scanHtmlInlineScripts(relPath, text, values['strict-csp']));
    }
    findings.push(...scanTextForSecrets(relPath, text));
  }
  if (sawAllowSourcemap) {
    unverified.push('Source map files exempted via --allow-sourcemap; ensure maps are not publicly served');
  }
}

function main() {
  const rawArgv = process.argv.slice(2);
  const asJsonFallback = rawArgv.includes('--json');
  const { values, error } = parseCliArgs(rawArgv, {
    repo: { type: 'string', default: '.' },
    scope: { type: 'string', default: 'all' },
    'scan-mode': { type: 'string', default: 'diff' },
    base: { type: 'string', default: null },
    dist: { type: 'string', default: null },
    'allow-html-sink': { type: 'string', default: null },
    'allow-sourcemap': { type: 'boolean', default: false },
    'strict-csp': { type: 'boolean', default: false },
    'max-dist-file-kb': { type: 'number', default: 5120, min: 64, max: 51200 },
    deferred: { type: 'boolean', default: false },
    json: { type: 'boolean', default: false }
  });
  if (error) {
    failProtocol('JS_PROTO_INVALID_ARG', '.', error, 'Pass valid CLI flags', asJsonFallback);
  }
  if (!VALID_SCOPES.has(values.scope)) {
    failProtocol(
      'JS_PROTO_INVALID_ARG',
      '.',
      `Invalid --scope value '${values.scope}'`,
      'Use one of: all, static, source, supply-chain, dist',
      values.json
    );
  }
  if (!VALID_SCAN_MODES.has(values['scan-mode'])) {
    failProtocol(
      'JS_PROTO_INVALID_ARG',
      '.',
      `Invalid --scan-mode value '${values['scan-mode']}'`,
      'Use one of: diff, full',
      values.json
    );
  }
  if (!Number.isInteger(values['max-dist-file-kb'])) {
    failProtocol(
      'JS_PROTO_INVALID_ARG',
      '.',
      `--max-dist-file-kb must be an integer between 64 and 51200, got '${values['max-dist-file-kb']}'`,
      'Pass an integer value to --max-dist-file-kb',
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
  if (values.scope === 'dist' && values.dist === null) {
    failProtocol(
      'JS_PROTO_INVALID_ARG',
      '.',
      '--scope dist requires --dist <relDir>',
      'Pass --dist <relDir> (for example --dist dist)',
      values.json
    );
  }

  const repoRoot = path.resolve(values.repo);
  validateRepoRoot(repoRoot, values.repo, values.json);
  const findings = [];
  const unverified = [];

  const { allowSet, missingFindings } = parseAllowHtmlSink(values['allow-html-sink'], repoRoot, values.json);
  findings.push(...missingFindings);

  const shouldRunSource = values.scope === 'all' || values.scope === 'static' || values.scope === 'source';
  const shouldRunSupplyChain =
    values.scope === 'all' || values.scope === 'static' || values.scope === 'supply-chain';
  const shouldRunDist = values.scope === 'dist' || (values.scope === 'all' && values.dist !== null);

  let distInfo = null;
  if (shouldRunDist) {
    distInfo = inspectDistDir(repoRoot, values.dist);
    if (distInfo.state === 'ESCAPE') {
      failProtocol(
        'JS_PROTO_PATH_ESCAPE',
        values.dist,
        distInfo.error,
        'Pass a safe in-repo relative directory path to --dist',
        values.json
      );
    }
    if (distInfo.state === 'NOT_A_DIRECTORY' || distInfo.state === 'ACCESS_ERROR') {
      failProtocol(
        'JS_PROTO_INVALID_ARG',
        values.dist,
        distInfo.error,
        'Fix --dist to point to a readable build output directory',
        values.json
      );
    }
  }

  if (shouldRunSource) {
    runSourceScan(repoRoot, values, allowSet, findings, unverified);
  }
  if (shouldRunSupplyChain) {
    runSupplyChainScan(repoRoot, values, findings, unverified);
  }

  let distDeferredMissing = false;
  if (shouldRunDist && distInfo) {
    if (distInfo.state === 'MISSING') {
      if (values.deferred) {
        distDeferredMissing = true;
        unverified.push(`dist scan deferred: directory '${distInfo.relPath}' does not exist`);
      } else {
        findings.push(
          makeFinding(
            'JS_SEC_DIST_MISSING',
            'blocking',
            'C',
            distInfo.relPath,
            1,
            `Built artifact directory '${distInfo.relPath}' does not exist`,
            'Run the production build before executing the dist security check (or pass --deferred only while the gate status is deferred)',
            'AUTO_FIXABLE'
          )
        );
      }
    } else if (distInfo.state === 'EXISTS_DIR') {
      runDistScan(repoRoot, distInfo, values, findings, unverified);
    }
  } else if (values.scope === 'all' && values.dist === null) {
    unverified.push('dist scan skipped (--dist not provided)');
  }

  unverified.push(STATIC_LIMITATION_NOTE);

  const hasBlocking = findings.some((item) => item.severity === 'blocking');
  if (hasBlocking) {
    process.exit(emitReport(buildReport(TOOL, findings, { unverified }), values.json));
  }
  if (distDeferredMissing) {
    process.exit(
      emitReport(
        buildReport(TOOL, findings, {
          status: 'SKIPPED',
          exitCode: EXIT_NA,
          skipped: 1,
          unverified
        }),
        values.json
      )
    );
  }
  process.exit(emitReport(buildReport(TOOL, findings, { unverified }), values.json));
}

main();
