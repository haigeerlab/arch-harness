#!/usr/bin/env node
import path from 'node:path';
import {
  MANIFEST_REL_PATH,
  buildReport,
  emitReport,
  existsWithinRepo,
  isDirWithinRepo,
  isFileWithinRepo,
  loadCapabilitiesRegistry,
  loadManifestIfPresent,
  makeFinding,
  parseCliArgs,
  protocolErrorReport,
  readTextWithinRepo
} from '../lib/common.mjs';
import {
  extractEslintConcreteUnits,
  parsePnpmWorkspacePackages,
  stripJsonCommentsAndTrailingCommas
} from '../lib/parsers.mjs';

const TOOL = 'ext-js-ts/check-js-ghost-config';

function main() {
  const { values, error } = parseCliArgs(process.argv.slice(2), {
    repo: { type: 'string', default: '.' },
    standalone: { type: 'boolean', default: false },
    json: { type: 'boolean', default: false }
  });
  if (error) {
    process.exit(emitReport(protocolErrorReport(TOOL, 'JS_PROTO_INVALID_ARG', '.', error, 'Pass valid CLI flags'), process.argv.includes('--json')));
  }

  const repoRoot = path.resolve(values.repo);
  const findings = [];
  const rootPrefixes = new Set();

  // 1. Check tsconfig.json references[].path
  const tsconfigText = readTextWithinRepo(repoRoot, 'tsconfig.json');
  if (tsconfigText !== null) {
    try {
      const tsconfig = JSON.parse(stripJsonCommentsAndTrailingCommas(tsconfigText));
      if (Array.isArray(tsconfig.references)) {
        for (const ref of tsconfig.references) {
          const refPath = ref && typeof ref.path === 'string' ? ref.path.trim() : null;
          if (!refPath) continue;
          const normalized = refPath.replace(/^\.\//, '').replace(/\/+$/, '');
          if (!existsWithinRepo(repoRoot, normalized)) {
            findings.push(
              makeFinding(
                'JS_GHOST_TSCONFIG_REF',
                'blocking',
                'B',
                'tsconfig.json',
                1,
                `tsconfig.json reference '${refPath}' does not exist inside repository`,
                `Remove ghost reference '${refPath}' from tsconfig.json or restore the directory`,
                'PLAN_UPDATE'
              )
            );
          }
        }
      }
    } catch (err) {
      process.exit(
        emitReport(
          protocolErrorReport(
            TOOL,
            'JS_TSCONFIG_INVALID',
            'tsconfig.json',
            `Failed to parse tsconfig.json: ${err.message}`,
            'Fix JSONC syntax errors in tsconfig.json'
          ),
          values.json
        )
      );
    }
  }

  // 2. Check pnpm-workspace.yaml or package.json workspaces
  const pnpmWsText = readTextWithinRepo(repoRoot, 'pnpm-workspace.yaml');
  let workspaceEntries = [];
  let workspaceFile = null;
  if (pnpmWsText !== null) {
    workspaceEntries = parsePnpmWorkspacePackages(pnpmWsText);
    workspaceFile = 'pnpm-workspace.yaml';
  } else {
    const pkgText = readTextWithinRepo(repoRoot, 'package.json');
    if (pkgText !== null) {
      try {
        const pkg = JSON.parse(pkgText);
        if (Array.isArray(pkg.workspaces)) {
          workspaceEntries = pkg.workspaces.filter((item) => typeof item === 'string');
          workspaceFile = 'package.json';
        } else if (pkg.workspaces && Array.isArray(pkg.workspaces.packages)) {
          workspaceEntries = pkg.workspaces.packages.filter((item) => typeof item === 'string');
          workspaceFile = 'package.json';
        }
      } catch {
        // Invalid root package.json is handled elsewhere by native tooling.
      }
    }
  }

  for (const rawEntry of workspaceEntries) {
    const cleaned = rawEntry.replace(/^\.\//, '').replace(/\/+$/, '');
    if (!cleaned) continue;
    if (cleaned.endsWith('/*')) {
      const prefix = cleaned.slice(0, -2);
      rootPrefixes.add(prefix);
      if (!isDirWithinRepo(repoRoot, prefix)) {
        findings.push(
          makeFinding(
            'JS_GHOST_WORKSPACE_ENTRY',
            'blocking',
            'B',
            workspaceFile,
            1,
            `Workspace root '${rawEntry}' points to missing directory '${prefix}'`,
            `Remove ghost workspace entry '${rawEntry}' from ${workspaceFile} or restore '${prefix}'`,
            'PLAN_UPDATE'
          )
        );
      }
    } else if (!/[*?{}[\]]/.test(cleaned)) {
      if (!isDirWithinRepo(repoRoot, cleaned)) {
        findings.push(
          makeFinding(
            'JS_GHOST_WORKSPACE_ENTRY',
            'blocking',
            'B',
            workspaceFile,
            1,
            `Workspace path '${rawEntry}' does not exist inside repository`,
            `Remove ghost workspace entry '${rawEntry}' from ${workspaceFile} or restore the directory`,
            'PLAN_UPDATE'
          )
        );
      }
    }
  }

  // 3. Check concrete unit directories referenced in eslint.config.{mjs,js,cjs}
  for (const eslintFile of ['eslint.config.mjs', 'eslint.config.js', 'eslint.config.cjs']) {
    const eslintText = readTextWithinRepo(repoRoot, eslintFile);
    if (eslintText === null) continue;
    const refs = extractEslintConcreteUnits(eslintText, Array.from(rootPrefixes));
    for (const ref of refs) {
      if (!isDirWithinRepo(repoRoot, ref.unitPath)) {
        findings.push(
          makeFinding(
            'JS_GHOST_ESLINT_UNIT',
            'blocking',
            'B',
            eslintFile,
            ref.line,
            `ESLint files pattern '${ref.pattern}' references missing unit '${ref.unitPath}'`,
            `Remove stale override for '${ref.unitPath}' from ${eslintFile}`,
            'PLAN_UPDATE'
          )
        );
      }
    }
    break;
  }

  // 4. Optional manifest alignment (skipped when --standalone)
  if (!values.standalone) {
    const manifestRes = loadManifestIfPresent(repoRoot);
    if (manifestRes.error) {
      process.exit(
        emitReport(
          protocolErrorReport(TOOL, 'PROTO_MANIFEST_INVALID', MANIFEST_REL_PATH, manifestRes.error, `Fix ${MANIFEST_REL_PATH}`),
          values.json
        )
      );
    }
    if (manifestRes.exists && manifestRes.data) {
      const registry = loadCapabilitiesRegistry();
      const knownCaps = registry.capabilities ?? {};
      for (const unit of manifestRes.data.units ?? []) {
        if (!unit || typeof unit.path !== 'string') continue;
        const pkgRel = unit.path === '.' ? 'package.json' : `${unit.path}/package.json`;
        if (!isFileWithinRepo(repoRoot, pkgRel)) {
          findings.push(
            makeFinding(
              'JS_UNIT_PACKAGE_MISSING',
              'blocking',
              'B',
              MANIFEST_REL_PATH,
              1,
              `JS/TS unit '${unit.path}' is missing '${pkgRel}'`,
              `Add '${pkgRel}' or remove the stale unit entry from ${MANIFEST_REL_PATH}`,
              'PLAN_UPDATE'
            )
          );
        }
        for (const cap of unit.capabilities ?? []) {
          if (!(cap in knownCaps)) {
            findings.push(
              makeFinding(
                'JS_CAPABILITY_UNKNOWN',
                'blocking',
                'B',
                MANIFEST_REL_PATH,
                1,
                `Unit '${unit.path}' uses unknown ext-js-ts capability '${cap}'`,
                `Replace '${cap}' with a valid capability from extensions/ext-js-ts/capabilities.json`,
                'PLAN_UPDATE'
              )
            );
          }
        }
      }
    }
  }

  process.exit(emitReport(buildReport(TOOL, findings), values.json));
}

main();
