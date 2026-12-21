/**
 * Pure zero-I/O security scanning rules for ext-js-ts.
 * Does not import fs, child_process, or perform disk/network access.
 */

import { makeFinding } from './common.mjs';
import { JS_TEST_FILE_RE } from './parsers.mjs';

export const SECURITY_SOURCE_FILE_RE = /\.(?:ts|tsx|mts|cts|js|jsx|mjs|cjs|vue|svelte|html)$/;
export const DIST_TEXT_FILE_RE = /\.(?:js|mjs|cjs|css|html|json|svg|txt|xml)$/;
export const IGNORED_SCAN_DIRS = new Set([
  'node_modules',
  '.git',
  'dist',
  'build',
  '.next',
  '.nuxt',
  '.svelte-kit',
  'coverage',
  '.turbo',
  '.cache'
]);
export const SELF_IGNORE_RE = /(?:^|\/)extensions\/ext-js-ts\/(?:bin|lib|tests)\//;

const TEMPLATE_EXT_RE = /\.(?:vue|svelte|html)$/;
const ENV_TEMPLATE_NAMES = new Set([
  '.env.example',
  '.env.sample',
  '.env.template',
  '.env.dist',
  '.env.schema'
]);

const LOCKFILE_MANAGERS = Object.freeze({
  'package-lock.json': 'npm',
  'npm-shrinkwrap.json': 'npm',
  'pnpm-lock.yaml': 'pnpm',
  'yarn.lock': 'yarn',
  'bun.lock': 'bun',
  'bun.lockb': 'bun'
});

const SECRET_PATTERNS = Object.freeze([
  { label: 'AWS Access Key', re: /\b(?:AKIA|ASIA)[0-9A-Z]{16}\b/g },
  { label: 'GitHub Token', re: /\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{22,})\b/g },
  { label: 'API Secret Key', re: /\bsk-[A-Za-z0-9_-]{20,}\b/g },
  {
    label: 'Private Key Header',
    re: /-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP )?PRIVATE KEY-----/g
  }
]);

const PLACEHOLDER_MARKERS = Object.freeze([
  'example',
  'placeholder',
  'changeme',
  'your_',
  'your-',
  'dummy',
  'sample',
  'fake',
  'mock',
  'xxxx',
  '0000',
  'redacted',
  '<',
  '>'
]);

const CREDENTIAL_KEY_BOUNDARY_RE =
  /(?:^|[_\-.:/])(?:access[_-]?token|refresh[_-]?token|id[_-]?token|auth[_-]?token|jwt|bearer|api[_-]?key|client[_-]?secret|password|passwd|session[_-]?id)(?:$|[_\-.:/])/i;
const CREDENTIAL_EXACT_RE = /^(?:token|secret)$/i;
const NON_CREDENTIAL_KEY_RE = /^(?:tokens|token[_-]?count|design[_-]?tokens|theme|locale)$/i;

const DATA_SCRIPT_TYPES = new Set([
  'application/json',
  'application/ld+json',
  'importmap',
  'speculationrules'
]);

const DANGEROUS_EVAL_CODE_RES = Object.freeze([
  { re: /(?<![.\w$])eval\s*\(/g, label: 'eval()' },
  { re: /(?<![.\w$])new\s+Function\s*\(/g, label: 'new Function()' },
  { re: /(?<![.\w$])document\.write(?:ln)?\s*\(/g, label: 'document.write()' }
]);
const DANGEROUS_TIMER_STR_RE = /(?<![.\w$])(?:setTimeout|setInterval)\s*\(\s*['"`]/g;

const UNSAFE_HTML_CODE_RES = Object.freeze([
  { re: /\.innerHTML\s*=/g, label: 'innerHTML assignment' },
  { re: /\.outerHTML\s*=/g, label: 'outerHTML assignment' },
  { re: /\.insertAdjacentHTML\s*\(/g, label: 'insertAdjacentHTML()' },
  { re: /(?<![.\w$])dangerouslySetInnerHTML\b/g, label: 'dangerouslySetInnerHTML' }
]);
const UNSAFE_HTML_TEMPLATE_RES = Object.freeze([
  { re: /\bv-html\s*=/g, label: 'v-html directive' },
  { re: /\{@html\b/g, label: 'Svelte {@html} tag' }
]);

const JS_URL_ATTR_RE = /(?:href|src|action|formAction)\s*=\s*['"`]\s*(?:javascript|vbscript):/gi;
const JS_URL_ASSIGN_RE =
  /(?:location(?:\.href)?\s*=|window\.open\s*\()\s*['"`]\s*(?:javascript|vbscript):/gi;
const STORAGE_SET_ITEM_RE =
  /\b(?:localStorage|sessionStorage)\.setItem\s*\(\s*['"`]([^'"`]+)['"`]/g;
const ANCHOR_TAG_RE = /<a\b[^>]*>/gi;
const TARGET_BLANK_RE = /\btarget\s*=\s*(['"])_blank\1/i;
const REL_NOOPENER_RE = /\brel\s*=\s*(['"])[^'"]*\bnoopener\b[^'"]*\1/i;

export function hasParentOrInvalidPath(rawPath) {
  if (typeof rawPath !== 'string' || rawPath.trim().length === 0) {
    return true;
  }
  if (rawPath.includes('\0')) {
    return true;
  }
  if (rawPath.startsWith('/') || rawPath.startsWith('\\') || /^[A-Za-z]:/.test(rawPath)) {
    return true;
  }
  const segments = rawPath.split(/[\\/]/);
  return segments.some((seg) => seg === '..');
}

export function normalizeRelPath(rawPath) {
  return rawPath
    .replaceAll('\\', '/')
    .replace(/\/+/g, '/')
    .replace(/^(?:\.\/)+/, '')
    .replace(/\/+$/, '');
}

function extOf(filePath) {
  const idx = filePath.lastIndexOf('.');
  if (idx === -1 || idx < filePath.lastIndexOf('/')) {
    return '';
  }
  return filePath.slice(idx).toLowerCase();
}

function lineNumberAt(text, index) {
  let line = 1;
  for (let i = 0; i < index; i += 1) {
    if (text.charCodeAt(i) === 10) {
      line += 1;
    }
  }
  return line;
}

function blankPreserveNewlines(segment) {
  return segment.replace(/[^\n]/g, ' ');
}

function stripJsCommentsAndOptionalStrings(text, maskStrings) {
  let out = '';
  let quote = null;
  let escaped = false;
  for (let i = 0; i < text.length; i += 1) {
    const ch = text[i];
    const next = text[i + 1];
    if (quote !== null) {
      if (maskStrings) {
        out += ch === '\n' ? '\n' : ' ';
      } else {
        out += ch;
      }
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
      out += maskStrings ? ' ' : ch;
      continue;
    }
    if (ch === '/' && next === '/') {
      out += '  ';
      i += 1;
      while (i + 1 < text.length && text[i + 1] !== '\n') {
        i += 1;
        out += ' ';
      }
      continue;
    }
    if (ch === '/' && next === '*') {
      out += '  ';
      i += 2;
      while (i < text.length && !(text[i] === '*' && text[i + 1] === '/')) {
        out += text[i] === '\n' ? '\n' : ' ';
        i += 1;
      }
      if (i < text.length) {
        out += '  ';
        i += 1;
      }
      continue;
    }
    out += ch;
  }
  return out;
}

function stripHtmlCommentsPreserveLines(text) {
  return text.replace(/<!--[\s\S]*?-->/g, blankPreserveNewlines);
}

/**
 * Strip comments while preserving exact 1-based line numbers.
 * When maskStrings is true, JS string literal contents are replaced with spaces.
 */
export function stripCommentsPreserveLines(text, ext, maskStrings = false) {
  if (!TEMPLATE_EXT_RE.test(ext)) {
    return stripJsCommentsAndOptionalStrings(text, maskStrings);
  }
  const noHtmlComments = stripHtmlCommentsPreserveLines(text);
  return noHtmlComments.replace(
    /(<script\b[^>]*>)([\s\S]*?)(<\/script>)/gi,
    (_m, openTag, body, closeTag) =>
      `${openTag}${stripJsCommentsAndOptionalStrings(body, maskStrings)}${closeTag}`
  );
}

function isCredentialStorageKey(key) {
  const trimmed = key.trim();
  if (!trimmed || NON_CREDENTIAL_KEY_RE.test(trimmed)) {
    return false;
  }
  if (CREDENTIAL_EXACT_RE.test(trimmed)) {
    return true;
  }
  return CREDENTIAL_KEY_BOUNDARY_RE.test(trimmed);
}

function shouldKeepFinding(line, onlyLines) {
  if (!onlyLines) {
    return true;
  }
  return onlyLines.has(line);
}

const EVAL_DECL_PREFIX_RE =
  /(?:^|[^\w$])(?:function[ \t]*\*?|async|static|get|set|public|private|protected|override)[ \t]+$/;
const EVAL_METHOD_TAIL_RE = /^[ \t]*(?::[ \t]*[A-Za-z_$][\w$.<>[\]|&, \t]*)?[ \t]*\{/;
const EVAL_ALLOWED_PREV_CHARS = new Set(['', '{', '}', ';', ',']);

function isEvalDeclaration(codeOnly, matchIndex, openParenEnd) {
  const before = codeOnly.slice(0, matchIndex);
  const lineStart = before.lastIndexOf('\n') + 1;
  const beforeOnLine = before.slice(lineStart);
  if (!EVAL_DECL_PREFIX_RE.test(beforeOnLine)) {
    const trimmedBefore = before.trimEnd();
    const prevChar = trimmedBefore.length > 0 ? trimmedBefore[trimmedBefore.length - 1] : '';
    if (!EVAL_ALLOWED_PREV_CHARS.has(prevChar)) {
      return false;
    }
  }
  let depth = 0;
  let closeIdx = -1;
  for (let i = openParenEnd - 1; i < codeOnly.length; i += 1) {
    const ch = codeOnly[i];
    if (ch === '(') {
      depth += 1;
    } else if (ch === ')') {
      depth -= 1;
      if (depth === 0) {
        closeIdx = i;
        break;
      }
    }
  }
  if (closeIdx === -1) {
    return false;
  }
  return EVAL_METHOD_TAIL_RE.test(codeOnly.slice(closeIdx + 1));
}

function collectRegexHits(text, re, onMatch) {
  const cloned = new RegExp(re.source, re.flags.includes('g') ? re.flags : `${re.flags}g`);
  let match;
  while ((match = cloned.exec(text)) !== null) {
    onMatch(match, lineNumberAt(text, match.index));
  }
}

export function scanSourceSecurity(file, rawText, options = {}) {
  if (!SECURITY_SOURCE_FILE_RE.test(file) || JS_TEST_FILE_RE.test(file) || SELF_IGNORE_RE.test(file)) {
    return { findings: [], allowlistedHtmlSinkHit: false };
  }
  const ext = extOf(file);
  const isTemplate = TEMPLATE_EXT_RE.test(ext);
  const allowedHtmlSinks = options.allowedHtmlSinks ?? new Set();
  const onlyLines = options.onlyLines ?? null;

  const noComments = stripCommentsPreserveLines(rawText, ext, false);
  const codeOnly = stripCommentsPreserveLines(rawText, ext, true);

  const findings = [];
  const seen = new Set();
  let allowlistedHtmlSinkHit = false;

  const pushUnique = (code, severity, tier, line, message, fixHint, action) => {
    if (!shouldKeepFinding(line, onlyLines)) {
      return;
    }
    const key = `${code}:${line}:${message}`;
    if (seen.has(key)) {
      return;
    }
    seen.add(key);
    findings.push(makeFinding(code, severity, tier, file, line, message, fixHint, action));
  };

  for (const rule of DANGEROUS_EVAL_CODE_RES) {
    collectRegexHits(codeOnly, rule.re, (m, line) => {
      if (rule.label === 'eval()' && isEvalDeclaration(codeOnly, m.index, m.index + m[0].length)) {
        return;
      }
      pushUnique(
        'JS_SEC_DANGEROUS_EVAL',
        'blocking',
        'C',
        line,
        `Dangerous dynamic execution sink '${rule.label}' detected`,
        'Replace dynamic code execution with safe structured parsing or explicit dispatch',
        'AUTO_FIXABLE'
      );
    });
  }

  collectRegexHits(noComments, DANGEROUS_TIMER_STR_RE, (_m, line) => {
    pushUnique(
      'JS_SEC_DANGEROUS_EVAL',
      'blocking',
      'C',
      line,
      'String-argument setTimeout/setInterval acts like eval()',
      'Pass a function callback instead of a string literal',
      'AUTO_FIXABLE'
    );
  });

  const handleHtmlSink = (line, label) => {
    if (!shouldKeepFinding(line, onlyLines)) {
      return;
    }
    if (allowedHtmlSinks.has(file)) {
      allowlistedHtmlSinkHit = true;
      return;
    }
    pushUnique(
      'JS_SEC_UNSAFE_HTML_SINK',
      'blocking',
      'C',
      line,
      `Unsafe raw HTML sink '${label}' detected`,
      'Use framework auto-escaping, sanitize with an allowlist sanitizer, or allowlist the verified file via --allow-html-sink',
      'AUTO_FIXABLE'
    );
  };

  for (const rule of UNSAFE_HTML_CODE_RES) {
    collectRegexHits(codeOnly, rule.re, (_m, line) => handleHtmlSink(line, rule.label));
  }
  if (isTemplate) {
    const noHtmlComments = stripHtmlCommentsPreserveLines(rawText);
    for (const rule of UNSAFE_HTML_TEMPLATE_RES) {
      collectRegexHits(noHtmlComments, rule.re, (_m, line) => handleHtmlSink(line, rule.label));
    }
  }

  for (const re of [JS_URL_ATTR_RE, JS_URL_ASSIGN_RE]) {
    collectRegexHits(noComments, re, (_m, line) => {
      pushUnique(
        'JS_SEC_JAVASCRIPT_URL',
        'blocking',
        'C',
        line,
        'Executable javascript:/vbscript: URL detected',
        'Allowlist safe URL schemes (https:, http:, mailto:, or relative paths) before assigning or rendering',
        'AUTO_FIXABLE'
      );
    });
  }

  collectRegexHits(noComments, STORAGE_SET_ITEM_RE, (m, line) => {
    const storageKey = m[1];
    if (isCredentialStorageKey(storageKey)) {
      pushUnique(
        'JS_SEC_TOKEN_IN_WEB_STORAGE',
        'blocking',
        'C',
        line,
        `Potential credential stored in Web Storage under key '${storageKey}'`,
        'Store session credentials in httpOnly/secure/sameSite cookies instead of localStorage/sessionStorage',
        'AUTO_FIXABLE'
      );
    }
  });

  if (isTemplate || ext === '.tsx' || ext === '.jsx') {
    collectRegexHits(noComments, ANCHOR_TAG_RE, (m, line) => {
      const tag = m[0];
      if (TARGET_BLANK_RE.test(tag) && !REL_NOOPENER_RE.test(tag)) {
        pushUnique(
          'JS_SEC_TABNABBING_TARGET_BLANK',
          'warn',
          'C',
          line,
          'Link with target="_blank" is missing rel="noopener"',
          'Add rel="noopener noreferrer" to external target="_blank" links',
          'AUTO_FIXABLE'
        );
      }
    });
  }

  return { findings, allowlistedHtmlSinkHit };
}

export function isRealEnvFile(relPath) {
  const base = relPath.split('/').pop()?.toLowerCase() ?? '';
  if (!/^\.env(?:\..+)?$/.test(base)) {
    return false;
  }
  return !ENV_TEMPLATE_NAMES.has(base);
}

export function evaluateGitignoreCoverage(gitignoreText) {
  if (typeof gitignoreText !== 'string' || gitignoreText.trim() === '') {
    return ['.env', '*.pem', '*.key'];
  }
  const rules = gitignoreText
    .split('\n')
    .map((line) => line.trim())
    .filter((line) => line.length > 0 && !line.startsWith('#') && !line.startsWith('!'));

  const missing = [];
  const hasEnv = rules.some(
    (r) =>
      r === '.env' ||
      r === '/.env' ||
      r === '.env*' ||
      r === '/.env*' ||
      r === '.env.*' ||
      r === '**/.env' ||
      r === '**/.env*'
  );
  if (!hasEnv) {
    missing.push('.env');
  }
  const hasPem = rules.some((r) => r === '*.pem' || r === '**/*.pem');
  if (!hasPem) {
    missing.push('*.pem');
  }
  const hasKey = rules.some((r) => r === '*.key' || r === '**/*.key');
  if (!hasKey) {
    missing.push('*.key');
  }
  return missing;
}

function parsePackageManagerName(packageManagerField) {
  if (typeof packageManagerField !== 'string') {
    return null;
  }
  const trimmed = packageManagerField.trim();
  const match = /^([a-z]+)@/i.exec(trimmed);
  return match ? match[1].toLowerCase() : null;
}

function hasNonEmptyDeps(packageJsonObj) {
  if (!packageJsonObj || typeof packageJsonObj !== 'object') {
    return false;
  }
  const deps = packageJsonObj.dependencies;
  const devDeps = packageJsonObj.devDependencies;
  const depCount = deps && typeof deps === 'object' ? Object.keys(deps).length : 0;
  const devCount = devDeps && typeof devDeps === 'object' ? Object.keys(devDeps).length : 0;
  return depCount + devCount > 0;
}

export function evaluateSupplyChain({
  lockfilesPresent = [],
  packageJsonObj = null,
  trackedEnvFiles = [],
  untrackedRootEnvFiles = [],
  gitignoreExists = false,
  gitignoreText = ''
}) {
  const findings = [];
  const managerToFiles = new Map();
  for (const lf of lockfilesPresent) {
    const mgr = LOCKFILE_MANAGERS[lf];
    if (!mgr) {
      continue;
    }
    if (!managerToFiles.has(mgr)) {
      managerToFiles.set(mgr, []);
    }
    managerToFiles.get(mgr).push(lf);
  }
  const managers = Array.from(managerToFiles.keys()).sort();

  if (managers.length >= 2) {
    findings.push(
      makeFinding(
        'JS_SEC_COMPETING_LOCKFILES',
        'blocking',
        'B',
        lockfilesPresent[0] ?? '.',
        1,
        `Competing package manager lockfiles found: ${lockfilesPresent.join(', ')}`,
        'Keep exactly one authoritative lockfile per installation boundary and remove competing lockfiles',
        'PLAN_UPDATE'
      )
    );
  } else if (managers.length === 1) {
    const declaredMgr = parsePackageManagerName(packageJsonObj?.packageManager);
    const actualMgr = managers[0];
    if (declaredMgr && declaredMgr !== actualMgr) {
      findings.push(
        makeFinding(
          'JS_SEC_PACKAGE_MANAGER_MISMATCH',
          'blocking',
          'B',
          'package.json',
          1,
          `packageManager declares '${declaredMgr}' but lockfile belongs to '${actualMgr}'`,
          `Align package.json packageManager field with '${actualMgr}' or replace the lockfile deliberately`,
          'PLAN_UPDATE'
        )
      );
    }
  } else if (hasNonEmptyDeps(packageJsonObj)) {
    findings.push(
      makeFinding(
        'JS_SEC_LOCKFILE_MISSING',
        'warn',
        'B',
        'package.json',
        1,
        'package.json declares dependencies without a committed lockfile',
        'Commit the authoritative lockfile for reproducible frozen installs and native audits',
        'PLAN_UPDATE'
      )
    );
  }

  for (const envPath of trackedEnvFiles) {
    findings.push(
      makeFinding(
        'JS_SEC_ENV_TRACKED',
        'blocking',
        'A',
        envPath,
        1,
        `Real environment file '${envPath}' is tracked in git`,
        'Stop, rotate any exposed credentials, untrack the file, and add it to .gitignore',
        'STOP_AND_ASK_HUMAN'
      )
    );
  }

  for (const envPath of untrackedRootEnvFiles) {
    findings.push(
      makeFinding(
        'JS_SEC_ENV_NOT_IGNORED',
        'warn',
        'B',
        envPath,
        1,
        `Real environment file '${envPath}' is not ignored by git`,
        'Add .env* ignore rules (keeping !.env.example) to .gitignore before staging',
        'PLAN_UPDATE'
      )
    );
  }

  if (!gitignoreExists) {
    if (untrackedRootEnvFiles.length === 0) {
      findings.push(
        makeFinding(
          'JS_SEC_ENV_NOT_IGNORED',
          'warn',
          'B',
          '.gitignore',
          1,
          'Repository is missing .gitignore entries for .env, *.pem, and *.key',
          'Create .gitignore covering .env, .env.local, *.pem, and *.key',
          'PLAN_UPDATE'
        )
      );
    }
  } else {
    const missing = evaluateGitignoreCoverage(gitignoreText);
    if (missing.length > 0) {
      findings.push(
        makeFinding(
          'JS_SEC_ENV_NOT_IGNORED',
          'warn',
          'B',
          '.gitignore',
          1,
          `.gitignore is missing secret-file ignore patterns: ${missing.join(', ')}`,
          `Add ${missing.join(', ')} to .gitignore`,
          'PLAN_UPDATE'
        )
      );
    }
  }

  return findings;
}

export function scanHtmlInlineScripts(file, htmlText, strictCsp) {
  const cleaned = stripHtmlCommentsPreserveLines(htmlText);
  const findings = [];
  const scriptRe = /<script\b([^>]*)>([\s\S]*?)<\/script>/gi;
  let match;
  while ((match = scriptRe.exec(cleaned)) !== null) {
    const attrs = match[1] ?? '';
    const body = match[2] ?? '';
    if (/(?<![-\w])src\s*=/i.test(attrs)) {
      continue;
    }
    const typeMatch = /(?<![-\w])type\s*=\s*(?:['"]([^'"]+)['"]|([^\s>]+))/i.exec(attrs);
    const scriptType = (typeMatch?.[1] ?? typeMatch?.[2] ?? '').trim().toLowerCase();
    if (DATA_SCRIPT_TYPES.has(scriptType)) {
      continue;
    }
    if (body.trim().length === 0) {
      continue;
    }
    const line = lineNumberAt(cleaned, match.index);
    findings.push(
      makeFinding(
        'JS_SEC_DIST_INLINE_SCRIPT',
        strictCsp ? 'blocking' : 'warn',
        'C',
        file,
        line,
        'Executable inline <script> detected in built HTML artifact',
        'Move inline script logic into an external same-origin module or keep strict CSP compatibility',
        'AUTO_FIXABLE'
      )
    );
  }
  return findings;
}

export function maskSecret(raw) {
  if (raw.startsWith('-----BEGIN ')) {
    return '-----BEGIN ...***... PRIVATE KEY-----';
  }
  if (raw.length <= 8) {
    return '***';
  }
  return `${raw.slice(0, 4)}***${raw.slice(-4)}`;
}

function looksLikePlaceholder(value) {
  const lower = value.toLowerCase();
  return PLACEHOLDER_MARKERS.some((marker) => lower.includes(marker));
}

export function scanTextForSecrets(file, text) {
  const findings = [];
  const seen = new Set();
  for (const { label, re } of SECRET_PATTERNS) {
    const cloned = new RegExp(re.source, re.flags);
    let match;
    while ((match = cloned.exec(text)) !== null) {
      const value = match[0];
      if (!value.startsWith('-----BEGIN ') && looksLikePlaceholder(value)) {
        continue;
      }
      const line = lineNumberAt(text, match.index);
      const masked = maskSecret(value);
      const dedupeKey = `${label}:${line}:${masked}`;
      if (seen.has(dedupeKey)) {
        continue;
      }
      seen.add(dedupeKey);
      findings.push(
        makeFinding(
          'JS_SEC_DIST_SECRET_LEAK',
          'blocking',
          'A',
          file,
          line,
          `Potential ${label} leaked in built artifact (${masked})`,
          'Stop, rotate the secret immediately, remove it from frontend env/source, and rebuild',
          'STOP_AND_ASK_HUMAN'
        )
      );
    }
  }
  return findings;
}

export { LOCKFILE_MANAGERS };
