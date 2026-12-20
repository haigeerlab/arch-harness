#!/usr/bin/env node
import fs from 'node:fs';
import path from 'node:path';
import {
  EXIT_FAIL,
  MANIFEST_REL_PATH,
  buildReport,
  emitReport,
  loadCapabilitiesRegistry,
  loadManifestIfPresent,
  makeFinding,
  parseCliArgs,
  protocolErrorReport,
  readTextWithinRepo,
  safeResolveWithin
} from '../lib/common.mjs';
import { buildEslintFlatConfig } from '../lib/parsers.mjs';

const TOOL = 'ext-js-ts/generate-eslint-rules';

function main() {
  const { values, error } = parseCliArgs(process.argv.slice(2), {
    repo: { type: 'string', default: '.' },
    out: { type: 'string', default: null },
    check: { type: 'string', default: null },
    scope: { type: 'string', default: null },
    json: { type: 'boolean', default: false }
  });
  if (error) {
    process.exit(emitReport(protocolErrorReport(TOOL, 'JS_PROTO_INVALID_ARG', '.', error, 'Pass valid CLI flags'), process.argv.includes('--json')));
  }
  const repoRoot = path.resolve(values.repo);
  const manifestRes = loadManifestIfPresent(repoRoot);
  if (!manifestRes.exists) {
    process.exit(
      emitReport(
        protocolErrorReport(
          TOOL,
          'PROTO_MANIFEST_MISSING',
          MANIFEST_REL_PATH,
          `Missing ${MANIFEST_REL_PATH}`,
          `Create ${MANIFEST_REL_PATH} before generating ESLint rules`
        ),
        values.json
      )
    );
  }
  if (manifestRes.error) {
    process.exit(
      emitReport(
        protocolErrorReport(TOOL, 'PROTO_MANIFEST_INVALID', MANIFEST_REL_PATH, manifestRes.error, `Fix ${MANIFEST_REL_PATH}`),
        values.json
      )
    );
  }

  const registry = loadCapabilitiesRegistry();
  const { code, unknownCapabilities } = buildEslintFlatConfig(manifestRes.data, registry, { scope: values.scope });
  if (unknownCapabilities.length > 0) {
    const findings = unknownCapabilities.map((item) =>
      makeFinding(
        'JS_CAPABILITY_UNKNOWN',
        'blocking',
        'B',
        MANIFEST_REL_PATH,
        1,
        `Unit '${item.unit}' declares unknown capability tag(s): ${item.capabilities.join(', ')}`,
        `Use supported capabilities from extensions/ext-js-ts/capabilities.json`,
        'PLAN_UPDATE'
      )
    );
    process.exit(emitReport(buildReport(TOOL, findings, { exitCode: EXIT_FAIL }), values.json));
  }

  if (values.check) {
    const resolved = safeResolveWithin(repoRoot, values.check);
    if (resolved === null) {
      process.exit(
        emitReport(
          protocolErrorReport(TOOL, 'JS_PROTO_PATH_ESCAPE', values.check, `--check path '${values.check}' escapes repo`, 'Use an in-repo relative path'),
          values.json
        )
      );
    }
    const existing = readTextWithinRepo(repoRoot, values.check);
    if (existing !== code) {
      const finding = makeFinding(
        'JS_ESLINT_CONFIG_DRIFT',
        'blocking',
        'B',
        values.check,
        1,
        existing === null
          ? `Expected generated ESLint config '${values.check}' is missing`
          : `ESLint config '${values.check}' has drifted from ${MANIFEST_REL_PATH}`,
        `Regenerate via generate-eslint-rules.mjs --repo . --out ${values.check}`,
        'PLAN_UPDATE'
      );
      process.exit(emitReport(buildReport(TOOL, [finding]), values.json));
    }
    process.exit(emitReport(buildReport(TOOL, []), values.json));
  }

  if (values.out) {
    const outPath = safeResolveWithin(repoRoot, values.out);
    if (outPath === null) {
      process.exit(
        emitReport(
          protocolErrorReport(TOOL, 'JS_PROTO_PATH_ESCAPE', values.out, `--out path '${values.out}' escapes repo`, 'Use an in-repo relative path'),
          values.json
        )
      );
    }
    fs.mkdirSync(path.dirname(outPath), { recursive: true });
    fs.writeFileSync(outPath, code, 'utf8');
    process.exit(emitReport(buildReport(TOOL, []), values.json));
  }

  if (values.json) {
    process.exit(emitReport(buildReport(TOOL, []), true));
  }
  process.stdout.write(code);
}

main();
