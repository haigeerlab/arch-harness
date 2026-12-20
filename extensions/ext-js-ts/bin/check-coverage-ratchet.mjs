#!/usr/bin/env node
import fs from 'node:fs';
import path from 'node:path';
import {
  EXIT_NA,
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
import { JS_CODE_FILE_RE, JS_TEST_FILE_RE, parseCoverageSummary, parseJsDiff, parseLcov } from '../lib/parsers.mjs';

const TOOL = 'ext-js-ts/check-coverage-ratchet';
const NON_SOURCE_CONFIG_RE =
  /(?:^|\/)(?:(?:eslint|vitest|vite|jest|babel|postcss|tailwind|rollup|webpack|tsup|prettier|commitlint|playwright|lighthouse|next|nuxt|svelte|astro)\.config\.[cm]?[jt]s|[^/]+\.generated\.[cm]?[jt]s)$/;

function isUnderRegisteredUnit(file, unitPrefixes) {
  if (unitPrefixes === null) {
    return true;
  }
  return unitPrefixes.some((prefix) => file === prefix || file.startsWith(`${prefix}/`));
}

function isSkippableCodeLine(raw) {
  const trimmed = raw.trim();
  if (!trimmed) return true;
  if (
    trimmed.startsWith('//') ||
    trimmed.startsWith('/*') ||
    trimmed.startsWith('*') ||
    trimmed.startsWith('import ') ||
    trimmed.startsWith('export type ') ||
    trimmed.startsWith('interface ') ||
    trimmed.startsWith('type ') ||
    trimmed === '{' ||
    trimmed === '}'
  ) {
    return true;
  }
  return false;
}

function main() {
  const { values, error } = parseCliArgs(process.argv.slice(2), {
    repo: { type: 'string', default: '.' },
    lcov: { type: 'string', default: 'coverage/lcov.info' },
    summary: { type: 'string', default: 'coverage/coverage-summary.json' },
    baseline: { type: 'string', default: '.coverage-baseline.json' },
    base: { type: 'string', default: null },
    'min-changed': { type: 'number', default: 80, min: 0, max: 100 },
    'max-drop': { type: 'number', default: 0.5, min: 0, max: 100 },
    'update-baseline': { type: 'boolean', default: false },
    deferred: { type: 'boolean', default: false },
    json: { type: 'boolean', default: false }
  });
  if (error) {
    process.exit(emitReport(protocolErrorReport(TOOL, 'JS_PROTO_INVALID_ARG', '.', error, 'Pass valid CLI flags'), process.argv.includes('--json')));
  }

  const repoRoot = path.resolve(values.repo);
  const lcovResolved = safeResolveWithin(repoRoot, values.lcov);
  const summaryResolved = safeResolveWithin(repoRoot, values.summary);
  if (lcovResolved === null) {
    process.exit(
      emitReport(
        protocolErrorReport(TOOL, 'JS_PROTO_PATH_ESCAPE', values.lcov, `LCOV path '${values.lcov}' is invalid or escapes repository root`, 'Pass an in-repo relative path to --lcov'),
        values.json
      )
    );
  }
  if (summaryResolved === null) {
    process.exit(
      emitReport(
        protocolErrorReport(TOOL, 'JS_PROTO_PATH_ESCAPE', values.summary, `Summary path '${values.summary}' is invalid or escapes repository root`, 'Pass an in-repo relative path to --summary'),
        values.json
      )
    );
  }

  const lcovText = readTextWithinRepo(repoRoot, values.lcov);
  const summaryText = lcovText === null ? readTextWithinRepo(repoRoot, values.summary) : null;

  if (lcovText === null && summaryText === null) {
    if (values.deferred) {
      process.exit(emitReport(buildReport(TOOL, [], { status: 'SKIPPED', exitCode: EXIT_NA, skipped: 1 }), values.json));
    }
    const finding = makeFinding(
      'JS_COV_REPORT_MISSING',
      'blocking',
      'C',
      values.lcov,
      1,
      `Missing coverage report ('${values.lcov}' and '${values.summary}' not found)`,
      'Run the test suite with coverage enabled before running check-coverage-ratchet',
      'AUTO_FIXABLE'
    );
    process.exit(emitReport(buildReport(TOOL, [finding]), values.json));
  }

  let lcovMap = null;
  let totalFound = 0;
  let totalHit = 0;
  let overallPct = 100;

  if (lcovText !== null) {
    const parsedLcov = parseLcov(lcovText, repoRoot);
    if (parsedLcov.error || !parsedLcov.map) {
      process.exit(
        emitReport(
          protocolErrorReport(TOOL, 'JS_COV_REPORT_INVALID', values.lcov, parsedLcov.error || 'Invalid LCOV report', 'Regenerate a complete coverage/lcov.info report'),
          values.json
        )
      );
    }
    lcovMap = parsedLcov.map;
    for (const info of lcovMap.values()) {
      totalFound += info.found;
      totalHit += info.hit;
    }
    if (totalFound === 0) {
      process.exit(
        emitReport(
          protocolErrorReport(TOOL, 'JS_COV_REPORT_INVALID', values.lcov, 'LCOV report contains 0 total instrumented lines (LF=0)', 'Ensure tests run against instrumented source files'),
          values.json
        )
      );
    }
    overallPct = (totalHit / totalFound) * 100;
  } else {
    let summaryObj;
    try {
      summaryObj = JSON.parse(summaryText);
    } catch (err) {
      process.exit(
        emitReport(
          protocolErrorReport(TOOL, 'JS_COV_REPORT_INVALID', values.summary, `Invalid JSON in '${values.summary}': ${err.message}`, 'Regenerate coverage-summary.json'),
          values.json
        )
      );
    }
    const parsedSummary = parseCoverageSummary(summaryObj);
    if (parsedSummary.error || !parsedSummary.data) {
      process.exit(
        emitReport(
          protocolErrorReport(TOOL, 'JS_COV_REPORT_INVALID', values.summary, parsedSummary.error || `Missing total.lines metrics in '${values.summary}'`, 'Use standard Vitest/Istanbul json-summary reporter'),
          values.json
        )
      );
    }
    totalFound = parsedSummary.data.totalFound;
    totalHit = parsedSummary.data.totalHit;
    overallPct = parsedSummary.data.overallPct;
  }

  const findings = [];
  const { baseRef, error: baseErr } = resolveBaseRef(repoRoot, values.base);
  if (lcovMap !== null) {
    if (baseErr || !baseRef) {
      process.exit(
        emitReport(
          protocolErrorReport(TOOL, 'PROTO_GIT_MISSING', '.', baseErr || 'Failed to resolve git base ref', 'Ensure --repo is a git repo and --base is valid'),
          values.json
        )
      );
    }
    const diffRes = runGit(repoRoot, ['-c', 'core.quotepath=false', 'diff', '--unified=0', '--no-color', '--find-renames', baseRef]);
    if (!diffRes.ok) {
      process.exit(
        emitReport(
          protocolErrorReport(TOOL, 'PROTO_GIT_MISSING', '.', diffRes.stderr.trim() || 'git diff failed', 'Ensure git diff succeeds against --base'),
          values.json
        )
      );
    }
    const manifestRes = loadManifestIfPresent(repoRoot);
    let unitPrefixes = null;
    if (
      manifestRes.exists &&
      !manifestRes.error &&
      manifestRes.data &&
      manifestRes.data.repoShape === 'workspace' &&
      Array.isArray(manifestRes.data.units) &&
      manifestRes.data.units.length > 0
    ) {
      unitPrefixes = manifestRes.data.units
        .map((u) => (typeof u?.path === 'string' ? u.path.replace(/\/+$/, '') : ''))
        .filter((p) => p && p !== '.');
    }
    const { changedLines } = parseJsDiff(diffRes.stdout);
    let changedExec = 0;
    let changedHit = 0;
    for (const [file, lineSet] of changedLines.entries()) {
      if (
        !JS_CODE_FILE_RE.test(file) ||
        JS_TEST_FILE_RE.test(file) ||
        NON_SOURCE_CONFIG_RE.test(file) ||
        !isUnderRegisteredUnit(file, unitPrefixes)
      ) {
        continue;
      }
      const info = lcovMap.get(file);
      const content = readTextWithinRepo(repoRoot, file);
      const lines = content !== null ? content.split('\n') : null;
      for (const ln of lineSet) {
        if (info && info.lines.has(ln)) {
          changedExec += 1;
          if ((info.lines.get(ln) ?? 0) > 0) {
            changedHit += 1;
          }
        } else if (lines !== null && !isSkippableCodeLine(lines[ln - 1] ?? '')) {
          // Executable changed line missing from LCOV counts as uncovered (0 hits).
          changedExec += 1;
        }
      }
    }
    const changedPct = changedExec > 0 ? (changedHit / changedExec) * 100 : 100;
    if (changedPct < values['min-changed']) {
      findings.push(
        makeFinding(
          'JS_COV_CHANGED_BELOW_MIN',
          'blocking',
          'C',
          values.lcov,
          1,
          `Changed-line coverage ${changedPct.toFixed(2)}% (${changedHit}/${changedExec}) < ${values['min-changed']}%`,
          'Add unit tests covering the newly changed lines before merging',
          'AUTO_FIXABLE'
        )
      );
    }
  }

  const baselineResolved = safeResolveWithin(repoRoot, values.baseline);
  if (baselineResolved === null) {
    process.exit(
      emitReport(
        protocolErrorReport(TOOL, 'JS_PROTO_PATH_ESCAPE', values.baseline, `Baseline path '${values.baseline}' escapes repo`, 'Use an in-repo relative path'),
        values.json
      )
    );
  }

  if (isFileWithinRepo(repoRoot, values.baseline)) {
    let baselineData;
    try {
      baselineData = JSON.parse(fs.readFileSync(baselineResolved, 'utf8'));
    } catch (err) {
      process.exit(
        emitReport(
          protocolErrorReport(TOOL, 'JS_COV_BASELINE_INVALID', values.baseline, `Invalid JSON in '${values.baseline}': ${err.message}`, `Fix or re-initialize '${values.baseline}'`),
          values.json
        )
      );
    }
    const hwm = baselineData?.highWaterMarkPct;
    if (typeof hwm !== 'number' || !Number.isFinite(hwm) || hwm < 0 || hwm > 100) {
      process.exit(
        emitReport(
          protocolErrorReport(TOOL, 'JS_COV_BASELINE_INVALID', values.baseline, `Invalid highWaterMarkPct in '${values.baseline}'`, 'Set highWaterMarkPct to a finite number in [0, 100]'),
          values.json
        )
      );
    }
    if (overallPct + values['max-drop'] < hwm) {
      findings.push(
        makeFinding(
          'JS_COV_RATCHET_DROPPED',
          'blocking',
          'A',
          values.baseline,
          1,
          `Overall coverage ${overallPct.toFixed(2)}% dropped below high-water mark ${hwm}% - ${values['max-drop']}pp`,
          'Restore coverage with targeted tests; do not lower highWaterMarkPct without human approval',
          'STOP_AND_ASK_HUMAN'
        )
      );
    } else if (values['update-baseline'] && overallPct > hwm && findings.length === 0) {
      fs.writeFileSync(
        baselineResolved,
        `${JSON.stringify({ highWaterMarkPct: Number(overallPct.toFixed(2)), updatedAt: new Date().toISOString() }, null, 2)}\n`,
        'utf8'
      );
    }
  } else if (values['update-baseline'] && findings.length === 0) {
    fs.mkdirSync(path.dirname(baselineResolved), { recursive: true });
    fs.writeFileSync(
      baselineResolved,
      `${JSON.stringify({ highWaterMarkPct: Number(overallPct.toFixed(2)), updatedAt: new Date().toISOString() }, null, 2)}\n`,
      'utf8'
    );
  } else {
    findings.push(
      makeFinding(
        'JS_COV_BASELINE_MISSING',
        'blocking',
        'B',
        values.baseline,
        1,
        `Missing coverage baseline file '${values.baseline}'`,
        `Initialize it explicitly with --update-baseline (overall: ${overallPct.toFixed(2)}%)`,
        'PLAN_UPDATE'
      )
    );
  }

  process.exit(emitReport(buildReport(TOOL, findings), values.json));
}

main();
