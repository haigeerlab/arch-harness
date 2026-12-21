import fs from 'node:fs';
import path from 'node:path';
import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';

export const REPORT_SCHEMA_VERSION = 1;
export const EXIT_PASS = 0;
export const EXIT_FAIL = 1;
export const EXIT_PROTOCOL_ERROR = 2;
export const EXIT_NA = 77;
export const MANIFEST_REL_PATH = '.harness/manifest.json';

const VALID_STATUSES = new Set(['PASS', 'FAIL', 'SKIPPED', 'PROTOCOL_ERROR']);
const EXT_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');

export function loadCapabilitiesRegistry() {
  const registryPath = path.join(EXT_ROOT, 'capabilities.json');
  const raw = fs.readFileSync(registryPath, 'utf8');
  return JSON.parse(raw);
}

/**
 * Resolve relPath inside repoRoot and reject traversal or symlink escapes.
 * Returns null if relPath is invalid, escapes repoRoot, or triggers resolution errors.
 */
export function safeResolveWithin(repoRoot, relPath) {
  if (typeof relPath !== 'string' || relPath.length === 0 || relPath.includes('\0')) {
    return null;
  }
  if (path.isAbsolute(relPath)) {
    return null;
  }
  let rootReal;
  try {
    rootReal = fs.realpathSync(repoRoot);
  } catch {
    return null;
  }
  const joined = path.resolve(rootReal, relPath);
  const initialRel = path.relative(rootReal, joined);
  if (initialRel.startsWith('..') || path.isAbsolute(initialRel)) {
    return null;
  }
  // Walk upward to the deepest existing ancestor so dangling or parent symlinks cannot escape.
  let probe = joined;
  const missingTail = [];
  while (!fs.existsSync(probe)) {
    const parent = path.dirname(probe);
    if (parent === probe) {
      return null;
    }
    try {
      const lstat = fs.lstatSync(probe);
      if (lstat.isSymbolicLink()) {
        // Dangling symlink: reject fail-closed rather than writing through it.
        return null;
      }
    } catch {
      // Truly nonexistent component.
    }
    missingTail.unshift(path.basename(probe));
    probe = parent;
  }
  let ancestorReal;
  try {
    ancestorReal = fs.realpathSync(probe);
  } catch {
    return null;
  }
  const targetReal = missingTail.length > 0 ? path.join(ancestorReal, ...missingTail) : ancestorReal;
  const realRel = path.relative(rootReal, targetReal);
  if (realRel.startsWith('..') || path.isAbsolute(realRel)) {
    return null;
  }
  return targetReal;
}

/**
 * Return true strictly when targetPath exists inside repoRoot after realpath resolution.
 */
export function existsWithinRepo(repoRoot, relPath) {
  const resolved = safeResolveWithin(repoRoot, relPath);
  if (resolved === null) {
    return false;
  }
  try {
    return fs.existsSync(resolved);
  } catch {
    return false;
  }
}

export function isDirWithinRepo(repoRoot, relPath) {
  const resolved = safeResolveWithin(repoRoot, relPath);
  if (resolved === null) {
    return false;
  }
  try {
    return fs.statSync(resolved).isDirectory();
  } catch {
    return false;
  }
}

export function isFileWithinRepo(repoRoot, relPath) {
  const resolved = safeResolveWithin(repoRoot, relPath);
  if (resolved === null) {
    return false;
  }
  try {
    return fs.statSync(resolved).isFile();
  } catch {
    return false;
  }
}

export function readTextWithinRepo(repoRoot, relPath) {
  if (!isFileWithinRepo(repoRoot, relPath)) {
    return null;
  }
  const resolved = safeResolveWithin(repoRoot, relPath);
  if (resolved === null) {
    return null;
  }
  return fs.readFileSync(resolved, 'utf8');
}

export function loadManifestIfPresent(repoRoot) {
  const resolved = safeResolveWithin(repoRoot, MANIFEST_REL_PATH);
  if (resolved === null) {
    return { exists: true, data: null, error: `${MANIFEST_REL_PATH} escapes repository root` };
  }
  if (!fs.existsSync(resolved)) {
    return { exists: false, data: null, error: null };
  }
  let stat;
  try {
    stat = fs.statSync(resolved);
  } catch (err) {
    return { exists: true, data: null, error: `Failed to stat ${MANIFEST_REL_PATH}: ${err.message}` };
  }
  if (!stat.isFile()) {
    return { exists: true, data: null, error: `${MANIFEST_REL_PATH} is not a regular file` };
  }
  try {
    const raw = fs.readFileSync(resolved, 'utf8');
    const data = JSON.parse(raw);
    if (!data || typeof data !== 'object' || Array.isArray(data)) {
      return { exists: true, data: null, error: `${MANIFEST_REL_PATH} root must be a JSON object` };
    }
    return { exists: true, data, error: null };
  } catch (err) {
    return { exists: true, data: null, error: `Invalid JSON in ${MANIFEST_REL_PATH}: ${err.message}` };
  }
}

export function makeFinding(code, severity, tier, file, line, message, fixHint, action) {
  return {
    code,
    severity,
    tier,
    file,
    line: Math.max(1, Number.isInteger(line) ? line : 1),
    message,
    fixHint,
    action
  };
}

export function buildReport(tool, findings, options = {}) {
  const blocking = findings.filter((item) => item.severity === 'blocking').length;
  const warn = findings.filter((item) => item.severity === 'warn').length;
  const skipped = Number.isInteger(options.skipped) ? options.skipped : 0;
  const status = options.status ?? (blocking > 0 ? 'FAIL' : 'PASS');
  if (!VALID_STATUSES.has(status)) {
    throw new Error(`Invalid status: ${status}`);
  }
  let exitCode = options.exitCode;
  if (exitCode === undefined) {
    if (status === 'PROTOCOL_ERROR') {
      exitCode = EXIT_PROTOCOL_ERROR;
    } else if (status === 'FAIL') {
      exitCode = EXIT_FAIL;
    } else {
      exitCode = EXIT_PASS;
    }
  }
  return {
    schemaVersion: REPORT_SCHEMA_VERSION,
    tool,
    status,
    exitCode,
    findings,
    summary: { blocking, warn, skipped },
    unverified: options.unverified ?? []
  };
}

export function protocolErrorReport(tool, code, file, message, fixHint) {
  return buildReport(
    tool,
    [makeFinding(code, 'blocking', 'B', file, 1, message, fixHint, 'PLAN_UPDATE')],
    { status: 'PROTOCOL_ERROR', exitCode: EXIT_PROTOCOL_ERROR }
  );
}

export function emitReport(report, asJson) {
  if (asJson) {
    process.stdout.write(`${JSON.stringify(report, null, 2)}\n`);
  } else {
    const { blocking, warn, skipped } = report.summary;
    const lines = [
      `[${report.tool}] status=${report.status} exitCode=${report.exitCode} blocking=${blocking} warn=${warn} skipped=${skipped}`
    ];
    for (const item of report.findings) {
      lines.push(
        `  [${item.severity.toUpperCase()}][tier:${item.tier}][${item.action}] ${item.code} ${item.file}:${item.line} - ${item.message}`
      );
      lines.push(`    fixHint: ${item.fixHint}`);
    }
    for (const note of report.unverified) {
      lines.push(`  [unverified] ${note}`);
    }
    process.stdout.write(`${lines.join('\n')}\n`);
  }
  return report.exitCode;
}

export function parseCliArgs(argv, schema) {
  const result = {};
  for (const [key, def] of Object.entries(schema)) {
    result[key] = def.default;
  }
  for (let i = 0; i < argv.length; i += 1) {
    const token = argv[i];
    if (!token.startsWith('--')) {
      return { values: null, error: `Unexpected positional argument: ${token}` };
    }
    const name = token.slice(2);
    if (!Object.hasOwn(schema, name)) {
      return { values: null, error: `Unknown option: --${name}` };
    }
    const spec = schema[name];
    if (spec.type === 'boolean') {
      result[name] = true;
      continue;
    }
    const next = argv[i + 1];
    if (next === undefined || next.startsWith('--')) {
      return { values: null, error: `Option --${name} requires a value` };
    }
    i += 1;
    if (spec.type === 'number') {
      const parsed = Number(next);
      if (!Number.isFinite(parsed)) {
        return { values: null, error: `Option --${name} must be a finite number, got '${next}'` };
      }
      if (spec.min !== undefined && parsed < spec.min) {
        return { values: null, error: `Option --${name} must be >= ${spec.min}, got ${parsed}` };
      }
      if (spec.max !== undefined && parsed > spec.max) {
        return { values: null, error: `Option --${name} must be <= ${spec.max}, got ${parsed}` };
      }
      result[name] = parsed;
    } else {
      if (next.trim() === '') {
        return { values: null, error: `Option --${name} must be a non-empty string` };
      }
      result[name] = next;
    }
  }
  return { values: result, error: null };
}

export function validateRepoDir(rawRepo) {
  const repoRoot = path.resolve(rawRepo);
  let stat;
  try {
    stat = fs.statSync(repoRoot);
  } catch (err) {
    return {
      repoRoot: null,
      error: `Repository path '${rawRepo}' is missing or unreadable: ${err ? err.message : 'unknown error'}`,
      fixHint: 'Pass an existing readable repository directory to --repo'
    };
  }
  if (!stat.isDirectory()) {
    return {
      repoRoot: null,
      error: `Repository path '${rawRepo}' is not a directory`,
      fixHint: 'Pass a directory path to --repo'
    };
  }
  return { repoRoot, error: null, fixHint: null };
}

export function walkRepoEntries(repoRoot, startRel, options = {}) {
  const skipDirs = options.skipDirs ?? null;
  const skipPath = options.skipPath ?? null;
  const matchFile = options.matchFile ?? null;
  const onReadError = options.onReadError ?? null;
  const onInspectError = options.onInspectError ?? null;
  const onSymlinkEscape = options.onSymlinkEscape ?? null;
  const onInRepoSymlink = options.onInRepoSymlink ?? null;
  const sortEntries = options.sortEntries ?? false;
  const useLstat = options.useLstat ?? false;
  const allowMissingStart = options.allowMissingStart ?? false;
  const collected = [];
  const startAbs = safeResolveWithin(repoRoot, startRel);
  if (startAbs === null || (allowMissingStart && !fs.existsSync(startAbs))) {
    return collected;
  }
  const normStart = startRel.replace(/\\/g, '/').replace(/^\.\//, '').replace(/\/+$/, '') || '.';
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
    if (sortEntries) {
      entries.sort((a, b) => a.name.localeCompare(b.name));
    }
    for (const entry of entries) {
      const childRel = relDir === '.' ? entry.name : `${relDir}/${entry.name}`;
      if (skipPath && skipPath(childRel, entry.name)) {
        continue;
      }
      if (!useLstat) {
        if (entry.isDirectory()) {
          if (skipDirs && skipDirs.has(entry.name)) {
            continue;
          }
          const childAbs = safeResolveWithin(repoRoot, childRel);
          if (childAbs === null) {
            continue;
          }
          visit(childAbs, childRel);
        } else if (entry.isFile()) {
          const childAbs = safeResolveWithin(repoRoot, childRel);
          if (childAbs !== null && (!matchFile || matchFile(childRel))) {
            collected.push({ relPath: childRel, absPath: childAbs });
          }
        }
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
        if (onInspectError) {
          onInspectError(childRel, err);
        }
        continue;
      }
      if (lstat.isSymbolicLink()) {
        if (safeResolveWithin(repoRoot, childRel) === null) {
          if (onSymlinkEscape) {
            onSymlinkEscape(childRel);
          }
        } else if (onInRepoSymlink) {
          onInRepoSymlink(childRel);
        }
        continue;
      }
      if (lstat.isDirectory()) {
        if (skipDirs && skipDirs.has(entry.name)) {
          continue;
        }
        visit(childAbs, childRel);
      } else if (lstat.isFile() && (!matchFile || matchFile(childRel))) {
        collected.push({ relPath: childRel, absPath: childAbs });
      }
    }
  };
  visit(startAbs, normStart);
  return collected;
}

export function runGit(repoRoot, args) {
  try {
    const stdout = execFileSync('git', ['-C', repoRoot, ...args], {
      encoding: 'utf8',
      stdio: ['ignore', 'pipe', 'pipe']
    });
    return { ok: true, stdout, stderr: '' };
  } catch (err) {
    return {
      ok: false,
      stdout: typeof err.stdout === 'string' ? err.stdout : '',
      stderr: typeof err.stderr === 'string' ? err.stderr : err.message
    };
  }
}

export function resolveBaseRef(repoRoot, explicitBase) {
  const workTree = runGit(repoRoot, ['rev-parse', '--is-inside-work-tree']);
  if (!workTree.ok || workTree.stdout.trim() !== 'true') {
    return { baseRef: null, error: `Path '${repoRoot}' is not inside a valid git work tree` };
  }
  if (explicitBase !== null && explicitBase !== undefined) {
    const verify = runGit(repoRoot, ['rev-parse', '--verify', '--quiet', explicitBase]);
    if (!verify.ok) {
      return { baseRef: null, error: `Invalid or unknown git base ref: '${explicitBase}'` };
    }
    return { baseRef: explicitBase, error: null };
  }
  const branch = runGit(repoRoot, ['rev-parse', '--abbrev-ref', 'HEAD']);
  const currentBranch = branch.ok ? branch.stdout.trim() : '';
  if (currentBranch && currentBranch !== 'main') {
    const hasMain = runGit(repoRoot, ['rev-parse', '--verify', '--quiet', 'main']);
    if (hasMain.ok) {
      return { baseRef: 'main', error: null };
    }
  }
  const hasHead = runGit(repoRoot, ['rev-parse', '--verify', '--quiet', 'HEAD']);
  if (hasHead.ok) {
    return { baseRef: 'HEAD', error: null };
  }
  const emptyTree = runGit(repoRoot, ['hash-object', '-t', 'tree', '/dev/null']);
  if (emptyTree.ok && emptyTree.stdout.trim()) {
    return { baseRef: emptyTree.stdout.trim(), error: null };
  }
  return { baseRef: null, error: 'Unable to determine git base ref' };
}
