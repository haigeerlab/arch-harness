#!/usr/bin/env node
import path from 'node:path';
import {
  buildReport,
  emitReport,
  makeFinding,
  parseCliArgs,
  protocolErrorReport,
  readTextWithinRepo,
  resolveBaseRef,
  runGit
} from '../lib/common.mjs';
import { JS_CODE_FILE_RE, JS_TEST_FILE_RE, countJsAssertionsInLine, parseJsDiff } from '../lib/parsers.mjs';

const TOOL = 'ext-js-ts/check-js-floor';

const EMPTY_CATCH_RE = /\bcatch\s*(?:\([^)]*\))?\s*\{\s*\}/;
const STUB_RE = /throw\s+new\s+Error\(\s*['"]Not implemented['"]\s*\)/i;
const SKIP_ONLY_RE = /\b(?:it|describe|test)\.(?:skip|only)\s*\(|\b(?:xit|xtest|xdescribe|fit|fdescribe)\s*\(/;
const SELF_IGNORE_RE = /(?:^|\/)extensions\/ext-js-ts\/(?:bin|lib|tests)\//;

function main() {
  const { values, error } = parseCliArgs(process.argv.slice(2), {
    repo: { type: 'string', default: '.' },
    base: { type: 'string', default: null },
    json: { type: 'boolean', default: false }
  });
  if (error) {
    process.exit(emitReport(protocolErrorReport(TOOL, 'JS_PROTO_INVALID_ARG', '.', error, 'Pass valid CLI flags'), process.argv.includes('--json')));
  }

  const repoRoot = path.resolve(values.repo);
  const { baseRef, error: baseErr } = resolveBaseRef(repoRoot, values.base);
  if (baseErr || !baseRef) {
    process.exit(
      emitReport(
        protocolErrorReport(TOOL, 'PROTO_GIT_MISSING', '.', baseErr || 'Failed to resolve git base ref', 'Pass a valid git repo and --base ref'),
        values.json
      )
    );
  }

  const diffRes = runGit(repoRoot, ['-c', 'core.quotepath=false', 'diff', '--unified=3', '--no-color', '--find-renames', baseRef]);
  if (!diffRes.ok) {
    process.exit(
      emitReport(
        protocolErrorReport(TOOL, 'PROTO_GIT_MISSING', '.', diffRes.stderr.trim() || 'git diff failed', 'Ensure git diff succeeds against --base'),
        values.json
      )
    );
  }

  const { entries, hunks } = parseJsDiff(diffRes.stdout);
  const findings = [];
  const testStats = new Map();

  function getStats(file) {
    if (!testStats.has(file)) {
      testStats.set(file, { added: 0, removed: 0 });
    }
    return testStats.get(file);
  }

  const seenEmptyCatchFiles = new Set();
  for (const hunk of hunks) {
    if (!JS_CODE_FILE_RE.test(hunk.file) || SELF_IGNORE_RE.test(hunk.file)) {
      continue;
    }
    if (EMPTY_CATCH_RE.test(hunk.text) && !seenEmptyCatchFiles.has(hunk.file)) {
      seenEmptyCatchFiles.add(hunk.file);
      findings.push(
        makeFinding(
          'JS_EMPTY_CATCH',
          'blocking',
          'C',
          hunk.file,
          hunk.startLine,
          `Empty catch block added in '${hunk.file}'`,
          'Handle, log, or rethrow the error instead of swallowing it silently',
          'AUTO_FIXABLE'
        )
      );
    }
  }

  // Also detect empty catch blocks created by deleting statements inside an existing catch body.
  const modifiedCodeFiles = new Set(entries.filter((e) => JS_CODE_FILE_RE.test(e.file) && !SELF_IGNORE_RE.test(e.file)).map((e) => e.file));
  for (const file of modifiedCodeFiles) {
    if (seenEmptyCatchFiles.has(file)) continue;
    const afterText = readTextWithinRepo(repoRoot, file);
    if (afterText === null) continue;
    if (EMPTY_CATCH_RE.test(afterText)) {
      const m = EMPTY_CATCH_RE.exec(afterText);
      const lineNo = m ? afterText.slice(0, m.index).split('\n').length : 1;
      seenEmptyCatchFiles.add(file);
      findings.push(
        makeFinding(
          'JS_EMPTY_CATCH',
          'blocking',
          'C',
          file,
          lineNo,
          `Empty catch block present after edit in '${file}'`,
          'Handle, log, or rethrow the error instead of swallowing it silently',
          'AUTO_FIXABLE'
        )
      );
    }
  }

  for (const entry of entries) {
    if (!JS_CODE_FILE_RE.test(entry.file) || SELF_IGNORE_RE.test(entry.file)) {
      continue;
    }
    if (entry.kind === 'added') {
      if (STUB_RE.test(entry.text)) {
        findings.push(
          makeFinding(
            'JS_UNIMPLEMENTED_STUB',
            'blocking',
            'C',
            entry.file,
            entry.line,
            `Unimplemented stub thrown in '${entry.file}'`,
            'Implement the real behavior or remove the placeholder stub',
            'AUTO_FIXABLE'
          )
        );
      }
      if (JS_TEST_FILE_RE.test(entry.file)) {
        if (SKIP_ONLY_RE.test(entry.text)) {
          findings.push(
            makeFinding(
              'JS_TEST_SKIP_OR_ONLY',
              'blocking',
              'C',
              entry.file,
              entry.line,
              `Skipped or focused test modifier added in '${entry.file}'`,
              'Remove .skip/.only/xit/fit modifiers so the full test suite runs',
              'AUTO_FIXABLE'
            )
          );
        }
        const addedAssertions = countJsAssertionsInLine(entry.text);
        if (addedAssertions > 0) {
          getStats(entry.file).added += addedAssertions;
        }
      }
    } else if (entry.kind === 'removed' && JS_TEST_FILE_RE.test(entry.file)) {
      const removedAssertions = countJsAssertionsInLine(entry.text);
      if (removedAssertions > 0) {
        getStats(entry.file).removed += removedAssertions;
      }
    }
  }

  for (const [file, stats] of testStats.entries()) {
    if (stats.removed > stats.added) {
      findings.push(
        makeFinding(
          'JS_ASSERTION_DROPPED',
          'blocking',
          'A',
          file,
          1,
          `Net test assertions decreased in '${file}' (added ${stats.added} < removed ${stats.removed})`,
          'Restore assertions or stop and obtain explicit human approval for a feature removal',
          'STOP_AND_ASK_HUMAN'
        )
      );
    }
  }

  process.exit(emitReport(buildReport(TOOL, findings), values.json));
}

main();
