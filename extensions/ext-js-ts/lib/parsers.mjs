/**
 * Pure zero-I/O parsers and config builders for ext-js-ts.
 */

export const JS_TEST_FILE_RE = /\.(?:test|spec)\.(?:ts|tsx|mts|cts|js|jsx|mjs|cjs)$/;
export const JS_CODE_FILE_RE = /\.(?:ts|tsx|mts|cts|js|jsx|mjs|cjs)$/;

/**
 * Strip JS/JSONC single-line (//) and block comments plus trailing commas
 * without modifying content inside quoted strings (e.g. "https://example.com").
 */
export function stripJsonCommentsAndTrailingCommas(text) {
  let out = '';
  let inString = false;
  let escaped = false;
  for (let i = 0; i < text.length; i += 1) {
    const ch = text[i];
    const next = text[i + 1];
    if (inString) {
      out += ch;
      if (escaped) {
        escaped = false;
      } else if (ch === '\\') {
        escaped = true;
      } else if (ch === '"') {
        inString = false;
      }
      continue;
    }
    if (ch === '"') {
      inString = true;
      out += ch;
      continue;
    }
    if (ch === '/' && next === '/') {
      while (i < text.length && text[i] !== '\n') {
        i += 1;
      }
      if (i < text.length) {
        out += '\n';
      }
      continue;
    }
    if (ch === '/' && next === '*') {
      i += 2;
      while (i < text.length && !(text[i] === '*' && text[i + 1] === '/')) {
        if (text[i] === '\n') {
          out += '\n';
        }
        i += 1;
      }
      i += 1;
      continue;
    }
    out += ch;
  }

  let cleaned = '';
  inString = false;
  escaped = false;
  for (let i = 0; i < out.length; i += 1) {
    const ch = out[i];
    if (inString) {
      cleaned += ch;
      if (escaped) {
        escaped = false;
      } else if (ch === '\\') {
        escaped = true;
      } else if (ch === '"') {
        inString = false;
      }
      continue;
    }
    if (ch === '"') {
      inString = true;
      cleaned += ch;
      continue;
    }
    if (ch === ',') {
      let j = i + 1;
      while (j < out.length && /\s/.test(out[j])) {
        j += 1;
      }
      if (out[j] === '}' || out[j] === ']') {
        continue;
      }
    }
    cleaned += ch;
  }
  return cleaned;
}

export function stripJsComments(text) {
  let out = '';
  let quote = null;
  let escaped = false;
  for (let i = 0; i < text.length; i += 1) {
    const ch = text[i];
    const next = text[i + 1];
    if (quote !== null) {
      out += ch;
      if (escaped) {
        escaped = false;
      } else if (ch === '\\') {
        escaped = true;
      } else if (ch === quote) {
        quote = null;
      }
      continue;
    }
    if (ch === '"' || ch === "'" || ch === '`') {
      quote = ch;
      out += ch;
      continue;
    }
    if (ch === '/' && next === '/') {
      while (i < text.length && text[i] !== '\n') {
        i += 1;
      }
      if (i < text.length) {
        out += '\n';
      }
      continue;
    }
    if (ch === '/' && next === '*') {
      i += 2;
      while (i < text.length && !(text[i] === '*' && text[i + 1] === '/')) {
        if (text[i] === '\n') {
          out += '\n';
        }
        i += 1;
      }
      i += 1;
      continue;
    }
    out += ch;
  }
  return out;
}

export function parsePnpmWorkspacePackages(yamlText) {
  const packages = [];
  let inPackages = false;
  for (const rawLine of yamlText.split('\n')) {
    const trimmed = rawLine.trim();
    if (!trimmed || trimmed.startsWith('#')) {
      continue;
    }
    if (!rawLine.startsWith(' ') && !rawLine.startsWith('\t')) {
      inPackages = trimmed === 'packages:';
      continue;
    }
    if (!inPackages) {
      continue;
    }
    if (trimmed.startsWith('- ')) {
      let item = trimmed.slice(2).trim();
      const hashIdx = item.indexOf(' #');
      if (hashIdx !== -1) {
        item = item.slice(0, hashIdx).trim();
      }
      if (
        (item.startsWith('"') && item.endsWith('"')) ||
        (item.startsWith("'") && item.endsWith("'"))
      ) {
        item = item.slice(1, -1);
      }
      if (item && !item.startsWith('!')) {
        packages.push(item);
      }
    }
  }
  return packages;
}

/**
 * Extract concrete `<prefix>/<unit>` directories referenced in ESLint `files: [...]` literals.
 * Wildcard entries (*, ?, {) and negations (!) are intentionally skipped.
 */
export function extractEslintConcreteUnits(eslintText, rootPrefixes) {
  const stripped = stripJsComments(eslintText);
  const found = new Map();
  const prefixes = rootPrefixes.length > 0 ? rootPrefixes : ['packages', 'apps'];
  const prefixSet = new Set(prefixes.map((p) => p.replace(/\/+$/, '')));

  // Match both unquoted `files: [...]` and JSON.stringify `"files": [...]`.
  const filesBlockRe = /(?:["']files["']|\bfiles)\s*:\s*\[([^\]]*)\]/g;
  let blockMatch;
  while ((blockMatch = filesBlockRe.exec(stripped)) !== null) {
    const body = blockMatch[1];
    const lineNo = stripped.slice(0, blockMatch.index).split('\n').length;
    const strRe = /['"]([^'"]+)['"]/g;
    let strMatch;
    while ((strMatch = strRe.exec(body)) !== null) {
      const pattern = strMatch[1].trim();
      if (!pattern || pattern.startsWith('!')) {
        continue;
      }
      const normalized = pattern.replace(/^\.\//, '');
      const parts = normalized.split('/');
      if (parts.length < 2) {
        continue;
      }
      const [rootDir, unitName] = parts;
      if (!prefixSet.has(rootDir)) {
        continue;
      }
      if (!unitName || /[*?{}[\]]/.test(unitName) || unitName === '.') {
        continue;
      }
      const unitRel = `${rootDir}/${unitName}`;
      if (!found.has(unitRel)) {
        found.set(unitRel, { unitPath: unitRel, line: lineNo, pattern });
      }
    }
  }
  return Array.from(found.values());
}

export function parseLcov(lcovText, repoRoot) {
  if (typeof lcovText !== 'string' || lcovText.trim() === '') {
    return { map: null, error: 'LCOV report is empty' };
  }
  const map = new Map();
  let currentFile = null;
  let sawRecord = false;
  const normalizedRoot = repoRoot ? repoRoot.replaceAll('\\', '/').replace(/\/+$/, '') : '';
  for (const rawLine of lcovText.split('\n')) {
    const line = rawLine.trim();
    if (!line) continue;
    if (line.startsWith('SF:')) {
      let rel = line.slice(3).trim().replaceAll('\\', '/');
      if (!rel) {
        return { map: null, error: 'LCOV SF entry is empty' };
      }
      if (normalizedRoot && rel.startsWith(`${normalizedRoot}/`)) {
        rel = rel.slice(normalizedRoot.length + 1);
      }
      currentFile = rel;
      sawRecord = true;
      if (!map.has(currentFile)) {
        map.set(currentFile, { lines: new Map(), found: 0, hit: 0 });
      }
    } else if (line.startsWith('DA:') && currentFile) {
      const [lnStr, hitsStr] = line.slice(3).split(',');
      const ln = Number(lnStr);
      const hits = Number(hitsStr);
      if (!Number.isInteger(ln) || ln <= 0 || !Number.isInteger(hits) || hits < 0) {
        return { map: null, error: `Invalid LCOV DA entry: '${line}'` };
      }
      map.get(currentFile).lines.set(ln, hits);
    } else if (line.startsWith('LF:') && currentFile) {
      const val = Number(line.slice(3));
      if (!Number.isInteger(val) || val < 0) {
        return { map: null, error: `Invalid LCOV LF value: '${line}'` };
      }
      map.get(currentFile).found = val;
    } else if (line.startsWith('LH:') && currentFile) {
      const val = Number(line.slice(3));
      if (!Number.isInteger(val) || val < 0) {
        return { map: null, error: `Invalid LCOV LH value: '${line}'` };
      }
      map.get(currentFile).hit = val;
    } else if (line === 'end_of_record') {
      if (currentFile) {
        const entry = map.get(currentFile);
        if (entry.hit > entry.found) {
          return { map: null, error: `LCOV LH (${entry.hit}) exceeds LF (${entry.found}) for '${currentFile}'` };
        }
      }
      currentFile = null;
    }
  }
  if (!sawRecord) {
    return { map: null, error: 'LCOV report contains no SF records' };
  }
  if (currentFile !== null) {
    return { map: null, error: `Incomplete LCOV record for '${currentFile}' (missing end_of_record)` };
  }
  for (const [file, entry] of map.entries()) {
    if (entry.hit > entry.found) {
      return { map: null, error: `LCOV LH (${entry.hit}) exceeds LF (${entry.found}) for '${file}'` };
    }
  }
  return { map, error: null };
}

export function parseCoverageSummary(summaryObj) {
  if (!summaryObj || typeof summaryObj !== 'object' || !summaryObj.total) {
    return { data: null, error: 'Missing total.lines metrics in coverage summary' };
  }
  const lines = summaryObj.total.lines;
  if (
    !lines ||
    typeof lines.total !== 'number' ||
    typeof lines.covered !== 'number' ||
    !Number.isFinite(lines.total) ||
    !Number.isFinite(lines.covered) ||
    lines.total < 0 ||
    lines.covered < 0 ||
    lines.covered > lines.total
  ) {
    return { data: null, error: 'Invalid total.lines counts (must satisfy 0 <= covered <= total)' };
  }
  if (lines.total === 0) {
    return { data: null, error: 'coverage-summary total.lines.total is 0' };
  }
  return {
    data: {
      totalFound: lines.total,
      totalHit: lines.covered,
      overallPct: (lines.covered / lines.total) * 100
    },
    error: null
  };
}

export function parseJsDiff(diffText) {
  const entries = [];
  const hunks = [];
  const changedLines = new Map();
  const renames = new Map();

  let currentOld = null;
  let currentNew = null;
  let isDeleted = false;
  let isBinary = false;
  let newLineNo = null;
  let hunkLines = [];
  let hunkStartLine = 1;

  function flushHunk() {
    if (currentNew && hunkLines.length > 0) {
      hunks.push({ file: currentNew, startLine: hunkStartLine, text: hunkLines.join('\n') });
    }
    hunkLines = [];
  }

  for (const rawLine of diffText.split('\n')) {
    if (rawLine.startsWith('diff --git ')) {
      flushHunk();
      currentOld = null;
      currentNew = null;
      isDeleted = false;
      isBinary = false;
      newLineNo = null;
      continue;
    }
    if (rawLine.startsWith('rename from ')) {
      currentOld = rawLine.slice('rename from '.length).trim();
      continue;
    }
    if (rawLine.startsWith('rename to ')) {
      currentNew = rawLine.slice('rename to '.length).trim();
      if (currentOld && currentNew) {
        renames.set(currentNew, currentOld);
      }
      continue;
    }
    if (rawLine.startsWith('deleted file mode ')) {
      flushHunk();
      isDeleted = true;
      newLineNo = null;
      continue;
    }
    if (
      (rawLine.startsWith('Binary files ') && rawLine.endsWith(' differ')) ||
      rawLine === 'GIT binary patch'
    ) {
      flushHunk();
      isBinary = true;
      newLineNo = null;
      continue;
    }
    if (rawLine.startsWith('--- ')) {
      const target = rawLine.slice(4).trim();
      currentOld = target === '/dev/null' ? null : target.replace(/^a\//, '');
      continue;
    }
    if (rawLine.startsWith('+++ ')) {
      flushHunk();
      const target = rawLine.slice(4).trim();
      if (target === '/dev/null') {
        isDeleted = true;
        currentNew = null;
        newLineNo = null;
      } else {
        currentNew = target.replace(/^b\//, '');
      }
      continue;
    }
    if (rawLine.startsWith('@@ ')) {
      flushHunk();
      const m = /^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@/.exec(rawLine);
      if (m && !isDeleted && !isBinary && currentNew) {
        newLineNo = Number(m[1]);
        hunkStartLine = newLineNo;
      } else {
        newLineNo = null;
      }
      continue;
    }
    if (isBinary) {
      continue;
    }
    if (rawLine.startsWith('+') && !rawLine.startsWith('+++') && currentNew && !isDeleted) {
      const text = rawLine.slice(1);
      const ln = newLineNo ?? 1;
      entries.push({ file: currentNew, line: ln, text, kind: 'added' });
      if (!changedLines.has(currentNew)) {
        changedLines.set(currentNew, new Set());
      }
      changedLines.get(currentNew).add(ln);
      if (hunkLines.length === 0) {
        hunkStartLine = ln;
      }
      hunkLines.push(text);
      if (newLineNo !== null) {
        newLineNo += 1;
      }
    } else if (rawLine.startsWith('-') && !rawLine.startsWith('---')) {
      flushHunk();
      const file = currentNew ?? currentOld;
      if (file) {
        entries.push({ file, line: 1, text: rawLine.slice(1), kind: 'removed' });
      }
    } else if (rawLine.startsWith(' ') && newLineNo !== null) {
      flushHunk();
      newLineNo += 1;
    }
  }
  flushHunk();

  return { entries, hunks, changedLines, renames };
}

function mergeCapabilitySpecs(unitCaps, registryCaps) {
  const unknown = [];
  const forbiddenImports = new Set();
  const forbiddenGlobals = new Set();
  let forbidAppImports = false;
  let forbidSrcDeepImports = false;
  let jsxA11y = false;
  const envs = new Set();

  for (const cap of unitCaps) {
    const spec = registryCaps[cap];
    if (!spec) {
      unknown.push(cap);
      continue;
    }
    envs.add(spec.env);
    if (spec.jsxA11y) jsxA11y = true;
    if (spec.forbidAppImports) forbidAppImports = true;
    if (spec.forbidSrcDeepImports) forbidSrcDeepImports = true;
    for (const pat of spec.forbiddenImports ?? []) forbiddenImports.add(pat);
    for (const glob of spec.forbiddenGlobals ?? []) forbiddenGlobals.add(glob);
  }

  return {
    unknown,
    env: envs.has('universal') ? 'universal' : envs.has('node') && envs.has('browser') ? 'universal' : envs.has('node') ? 'node' : envs.has('browser') ? 'browser' : 'es2022',
    jsxA11y,
    forbiddenImports: Array.from(forbiddenImports).sort(),
    forbiddenGlobals: Array.from(forbiddenGlobals).sort(),
    forbidAppImports,
    forbidSrcDeepImports
  };
}

/**
 * Strip single-line comments, multi-line block comments, and quoted string literals
 * (replacing non-newline characters with spaces to avoid token splicing).
 */
export function stripJsCommentsAndStrings(sourceText) {
  let out = '';
  let quote = null;
  let escaped = false;
  for (let i = 0; i < sourceText.length; i += 1) {
    const ch = sourceText[i];
    const next = sourceText[i + 1];
    if (quote !== null) {
      out += ch === '\n' ? '\n' : ' ';
      if (escaped) {
        escaped = false;
      } else if (ch === '\\') {
        escaped = true;
      } else if (ch === quote) {
        quote = null;
      }
      continue;
    }
    if (ch === '/' && next === '/') {
      out += '  ';
      i += 1;
      while (i + 1 < sourceText.length && sourceText[i + 1] !== '\n') {
        out += ' ';
        i += 1;
      }
      continue;
    }
    if (ch === '/' && next === '*') {
      out += '  ';
      i += 1;
      while (i + 1 < sourceText.length) {
        if (sourceText[i + 1] === '*' && sourceText[i + 2] === '/') {
          out += '  ';
          i += 2;
          break;
        }
        out += sourceText[i + 1] === '\n' ? '\n' : ' ';
        i += 1;
      }
      continue;
    }
    if (ch === '"' || ch === "'" || ch === '`') {
      quote = ch;
      out += ' ';
      continue;
    }
    out += ch;
  }
  return out;
}

export function countJsAssertionsInSource(sourceText) {
  if (!sourceText) return 0;
  const cleaned = stripJsCommentsAndStrings(sourceText);
  const re = /\b(?:expect|assert)\s*\(|\bassert\.[A-Za-z_][A-Za-z0-9_]*\s*\(/g;
  let count = 0;
  while (re.exec(cleaned) !== null) {
    count += 1;
  }
  return count;
}

export function countJsAssertionsInLine(line) {
  return countJsAssertionsInSource(line);
}

/**
 * Generate a deterministic ESLint 9 Flat Config string from manifest.json and capabilities.json.
 */
export function buildEslintFlatConfig(manifest, registry, options = {}) {
  const scope = options.scope ?? null;
  const registryCaps = registry.capabilities ?? {};
  const unknownCapabilities = [];
  const blocks = [];
  const appUnits = (manifest.units ?? [])
    .filter((u) => typeof u.path === 'string' && u.path.startsWith('apps/'))
    .map((u) => ({ path: u.path, name: u.path.slice('apps/'.length).split('/')[0] }))
    .filter((u) => Boolean(u.name));

  for (const unit of manifest.units ?? []) {
    const merged = mergeCapabilitySpecs(unit.capabilities ?? [], registryCaps);
    if (merged.unknown.length > 0) {
      unknownCapabilities.push({ unit: unit.path, capabilities: merged.unknown });
      continue;
    }
    const filesGlob =
      manifest.repoShape === 'single'
        ? ['src/**/*.{ts,tsx,js,jsx,mjs,cjs}']
        : [`${unit.path}/src/**/*.{ts,tsx,js,jsx,mjs,cjs}`];

    const patterns = [];
    if (merged.forbidSrcDeepImports) {
      const deepGroups = ['**/packages/*/src/**', '**/apps/*/src/**', '../../*/src/**', '../../../*/src/**'];
      if (scope) {
        deepGroups.unshift(`${scope}/*/src`, `${scope}/*/src/*`);
      }
      patterns.push({
        group: deepGroups,
        message: 'Import sibling units via their public package.json exports instead of deep src/ paths'
      });
    }
    if (merged.forbidAppImports) {
      const appGroups = ['../apps/*', '../../apps/*', '**/apps/*'];
      if (unit.path.startsWith('apps/')) {
        for (const sibling of appUnits) {
          if (sibling.path !== unit.path) {
            appGroups.push(
              `../${sibling.name}`,
              `../${sibling.name}/**`,
              `../../${sibling.name}`,
              `../../${sibling.name}/**`
            );
          }
        }
      }
      if (scope) {
        appGroups.push(`${scope}/*-app`, `${scope}/*-app/*`);
      }
      patterns.push({
        group: appGroups,
        message: 'Cross-app imports and reverse dependencies on apps/* are forbidden'
      });
    }
    for (const regex of merged.forbiddenImports) {
      patterns.push({
        regex,
        message: `Forbidden import for capability set [${unit.capabilities.join(', ')}] in unit '${unit.path}'`
      });
    }

    const rules = {};
    if (patterns.length > 0) {
      rules['no-restricted-imports'] = ['error', { patterns }];
    }
    if (merged.forbiddenGlobals.length > 0) {
      rules['no-restricted-globals'] = [
        'error',
        ...merged.forbiddenGlobals.map((name) => ({
          name,
          message: `Global '${name}' is forbidden for capability set [${unit.capabilities.join(', ')}]`
        }))
      ];
    }

    blocks.push({
      unitPath: unit.path,
      ruleKey: unit.ruleKey,
      capabilities: unit.capabilities,
      env: merged.env,
      jsxA11y: merged.jsxA11y,
      files: filesGlob,
      rules
    });
  }

  if (unknownCapabilities.length > 0) {
    return { code: null, unknownCapabilities };
  }

  const jsxA11yRules = {
    'jsx-a11y/alt-text': 'error',
    'jsx-a11y/anchor-is-valid': 'error',
    'jsx-a11y/click-events-have-key-events': 'error',
    'jsx-a11y/no-static-element-interactions': 'error'
  };

  const header = [
    '// Generated by arch-harness extensions/ext-js-ts/bin/generate-eslint-rules.mjs',
    '// Do not edit by hand; update .harness/manifest.json and regenerate.',
    '// Pass { jsxA11yPlugin } to createExtJsTsConfig() to enable jsx-a11y rules for UI/SPA units.',
    `export const extJsTsMeta = ${JSON.stringify(
      {
        schemaVersion: 1,
        repoShape: manifest.repoShape,
        blueprint: manifest.blueprint,
        unitCount: blocks.length
      },
      null,
      2
    )};`,
    '',
    `const JSX_A11Y_RULES = ${JSON.stringify(jsxA11yRules, null, 2)};`,
    '',
    'export function createExtJsTsConfig({ jsxA11yPlugin } = {}) {',
    '  return ['
  ];

  const entries = blocks.map((block) => {
    const configObj = {
      name: `arch-harness/ext-js-ts/${block.ruleKey}`,
      files: block.files,
      rules: block.rules
    };
    const comment = `    // unit=${block.unitPath} capabilities=[${block.capabilities.join(', ')}] env=${block.env} jsxA11y=${block.jsxA11y}`;
    const rawJson = JSON.stringify(configObj, null, 2);
    let body;
    if (block.jsxA11y) {
      const injected = rawJson.replace(
        /\n  "rules": \{/,
        `\n  ...(jsxA11yPlugin ? { plugins: { 'jsx-a11y': jsxA11yPlugin } } : {}),\n  "rules": {\n    ...(jsxA11yPlugin ? JSX_A11Y_RULES : {}),`
      );
      body = injected
        .split('\n')
        .map((line) => `    ${line}`)
        .join('\n');
    } else {
      body = rawJson
        .split('\n')
        .map((line) => `    ${line}`)
        .join('\n');
    }
    return `${comment}\n${body}`;
  });

  const code = `${header.join('\n')}\n${entries.join(',\n')}\n  ];\n}\n\nexport default createExtJsTsConfig();\n`;
  return { code, unknownCapabilities: [] };
}
