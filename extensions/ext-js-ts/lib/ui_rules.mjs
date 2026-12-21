/**
 * Pure zero-I/O UI consistency rules for ext-js-ts.
 * Does not import node:fs, node:child_process, or perform disk/network access.
 */

import { makeFinding } from './common.mjs';
import { JS_TEST_FILE_RE } from './parsers.mjs';
import {
  IGNORED_SCAN_DIRS,
  SELF_IGNORE_RE,
  hasParentOrInvalidPath,
  normalizeRelPath,
  stripCommentsPreserveLines
} from './security_rules.mjs';

export { IGNORED_SCAN_DIRS, SELF_IGNORE_RE, hasParentOrInvalidPath, normalizeRelPath };

export const UI_STYLE_FILE_RE = /\.(?:css|scss|less)$/i;
export const UI_SFC_FILE_RE = /\.(?:vue|svelte)$/i;
export const UI_JSX_FILE_RE = /\.(?:tsx|jsx)$/i;
export const UI_CODE_FILE_RE = /\.(?:ts|tsx|mts|cts|js|jsx|mjs|cjs|vue|svelte)$/i;
export const MAX_UI_FILE_BYTES = 2 * 1024 * 1024;

const TOKEN_DIR_RE = /(?:^|\/)tokens\//i;
const TOKEN_BASENAME_RE = /^(?:tokens|theme)(?:[-_.][a-z0-9._-]+)?\.(?:css|scss|less|ts|mts|js|mjs)$/i;
const TOKEN_CAMEL_BASENAME_RE = /^theme(?:Dark|Light|Vars|Tokens|Colors|Palette)\.(?:css|scss|less|ts|mts|js|mjs)$/;
const PRIMITIVES_EXEMPT_RE = /(?:^|\/)(?:ui\/primitives|packages\/ui)\//;

const HEX_COLOR_RE = /#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})(?![0-9a-fA-F_-])/g;
const FUNC_COLOR_START_RE = /(?<![\w-])(?:rgba?|hsla?)\s*\(/gi;
const MOTION_PROP_RE = /^(?:transition|animation)(?:-[a-z-]+)?$/i;
const INERT_MOTION_VALUES = new Set(['none', '0', '0s', '0ms', 'inherit', 'initial', 'unset']);
const REDUCED_MOTION_RE = /\bprefers-reduced-motion\b/i;

const PKG_NAME_RE = /^(?:@[a-z0-9._-]+\/)?[a-z0-9._-]+(?:\/[a-z0-9._-]+)*$/i;
const JS_IDENT_RE = /^[A-Za-z_$][A-Za-z0-9_$]*$/;

function extOf(relPath) {
  const idx = relPath.lastIndexOf('.');
  if (idx === -1 || idx < relPath.lastIndexOf('/')) {
    return '';
  }
  return relPath.slice(idx).toLowerCase();
}

function baseNameOf(relPath) {
  const idx = relPath.lastIndexOf('/');
  return idx === -1 ? relPath : relPath.slice(idx + 1);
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

export function isTokenFile(relPath, customTokenSet = new Set()) {
  const normalized = normalizeRelPath(relPath);
  if (customTokenSet && customTokenSet.has(normalized)) {
    return true;
  }
  if (TOKEN_DIR_RE.test(normalized)) {
    return true;
  }
  const base = baseNameOf(normalized);
  return TOKEN_BASENAME_RE.test(base) || TOKEN_CAMEL_BASENAME_RE.test(base);
}

/**
 * Extract the substring inside matching parentheses starting at openIdx ('(').
 * Respects nested parens, quotes, and backslash escapes.
 */
export function extractParenArg(text, openIdx) {
  if (text[openIdx] !== '(') {
    return null;
  }
  let depth = 0;
  let quote = null;
  let escaped = false;
  for (let i = openIdx; i < text.length; i += 1) {
    const ch = text[i];
    if (quote !== null) {
      if (escaped) {
        escaped = false;
      } else if (ch === '\\') {
        escaped = true;
      } else if (ch === quote) {
        quote = null;
      }
      continue;
    }
    if (ch === '"' || ch === "'") {
      quote = ch;
      continue;
    }
    if (ch === '(') {
      depth += 1;
    } else if (ch === ')') {
      depth -= 1;
      if (depth === 0) {
        return { arg: text.slice(openIdx + 1, i), endIdx: i };
      }
    }
  }
  return null;
}

function blankUrlFunctions(cssText, onlySvgDataUri) {
  let out = '';
  let i = 0;
  while (i < cssText.length) {
    const ch = cssText[i];
    if (
      (ch === 'u' || ch === 'U') &&
      (i === 0 || !/[\w-]/.test(cssText[i - 1])) &&
      cssText.slice(i, i + 4).toLowerCase() === 'url('
    ) {
      const openIdx = i + 3;
      const parsed = extractParenArg(cssText, openIdx);
      if (parsed) {
        const inner = parsed.arg.trim().replace(/^['"]|['"]$/g, '').toLowerCase();
        if (!onlySvgDataUri || inner.startsWith('data:image/svg+xml')) {
          out += cssText.slice(i, openIdx + 1);
          out += blankPreserveNewlines(parsed.arg);
          out += ')';
          i = parsed.endIdx + 1;
          continue;
        }
      }
    }
    out += ch;
    i += 1;
  }
  return out;
}

/**
 * Remove CSS block comments, optional SCSS/LESS line comments (preserving URLs),
 * and inline SVG data URIs while preserving exact 1-based line numbers.
 */
export function stripCssNoisePreserveLines(cssText, { allowLineComments = false } = {}) {
  let out = '';
  let quote = null;
  let escaped = false;
  let parenDepth = 0;
  for (let i = 0; i < cssText.length; i += 1) {
    const ch = cssText[i];
    const next = cssText[i + 1];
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
    if (ch === '/' && next === '*') {
      out += '  ';
      i += 2;
      while (i < cssText.length && !(cssText[i] === '*' && cssText[i + 1] === '/')) {
        out += cssText[i] === '\n' ? '\n' : ' ';
        i += 1;
      }
      if (i < cssText.length) {
        out += '  ';
        i += 1;
      }
      continue;
    }
    if (ch === '"' || ch === "'") {
      quote = ch;
      out += ch;
      continue;
    }
    if (allowLineComments && parenDepth === 0 && ch === '/' && next === '/') {
      const prev = i > 0 ? cssText[i - 1] : '';
      if (prev !== ':') {
        out += '  ';
        i += 1;
        while (i + 1 < cssText.length && cssText[i + 1] !== '\n') {
          i += 1;
          out += ' ';
        }
        continue;
      }
    }
    if (ch === '(') {
      parenDepth += 1;
    } else if (ch === ')' && parenDepth > 0) {
      parenDepth -= 1;
    }
    out += ch;
  }
  return blankUrlFunctions(out, true);
}

/**
 * Extract top-level static <style> blocks from Vue/Svelte SFC source.
 */
export function extractStyleBlocks(sfcText) {
  const masked = sfcText
    .replace(/<!--[\s\S]*?-->/g, blankPreserveNewlines)
    .replace(/(<script\b[^>]*>)([\s\S]*?)(<\/script>)/gi, (_m, open, body, close) => {
      return `${open}${blankPreserveNewlines(body)}${close}`;
    })
    .replace(/(<template\b[^>]*>)([\s\S]*?)(<\/template>)/gi, (_m, open, body, close) => {
      return `${open}${blankPreserveNewlines(body)}${close}`;
    });

  const blocks = [];
  const unverifiedNotes = [];
  const styleRe = /<style(\b[^>]*)?>([\s\S]*?)<\/style>/gi;
  let match;
  while ((match = styleRe.exec(masked)) !== null) {
    const attrs = match[1] || '';
    const rawBody = sfcText.slice(match.index + match[0].indexOf('>') + 1, match.index + match[0].length - '</style>'.length);
    const openEndOffset = match[0].indexOf('>') + 1;
    const startLine = lineNumberAt(sfcText, match.index + openEndOffset);
    const langMatch = /\blang\s*=\s*['"]?([a-z0-9_-]+)['"]?/i.exec(attrs);
    const lang = langMatch ? langMatch[1].toLowerCase() : 'css';
    if (/\b(?:src)\s*=/i.test(attrs)) {
      unverifiedNotes.push(`SFC external <style src=...> at line ${startLine} is skipped by inline style extraction`);
      continue;
    }
    blocks.push({ content: rawBody, startLine, lang });
  }
  return { blocks, unverifiedNotes };
}

/**
 * Extract CSS declarations inside rule blocks (depth >= 1), ignoring selectors and @-rule headers.
 */
export function extractCssDeclarations(cleanedCss, baseLine = 1) {
  const declarations = [];
  let depth = 0;
  let parenDepth = 0;
  let quote = null;
  let escaped = false;
  let bufStart = 0;

  function flushDeclaration(endIdx) {
    if (depth < 1) {
      bufStart = endIdx + 1;
      return;
    }
    const raw = cleanedCss.slice(bufStart, endIdx);
    let q = null;
    let esc = false;
    let p = 0;
    let colonIdx = -1;
    for (let k = 0; k < raw.length; k += 1) {
      const c = raw[k];
      if (q !== null) {
        if (esc) {
          esc = false;
        } else if (c === '\\') {
          esc = true;
        } else if (c === q) {
          q = null;
        }
        continue;
      }
      if (c === '"' || c === "'") {
        q = c;
      } else if (c === '(') {
        p += 1;
      } else if (c === ')' && p > 0) {
        p -= 1;
      } else if (c === ':' && p === 0) {
        colonIdx = k;
        break;
      }
    }
    if (colonIdx !== -1) {
      const propPart = raw.slice(0, colonIdx);
      const valPart = raw.slice(colonIdx + 1);
      const propTrim = propPart.trim();
      if (/^(?:--|[a-zA-Z-])[a-zA-Z0-9_-]*$/.test(propTrim) && valPart.trim() !== '') {
        const valLeading = valPart.length - valPart.trimStart().length;
        const valAbsStart = bufStart + colonIdx + 1 + valLeading;
        declarations.push({
          prop: propTrim,
          value: valPart.trim(),
          valueStartOffset: valAbsStart,
          line: baseLine + lineNumberAt(cleanedCss, valAbsStart) - 1
        });
      }
    }
    bufStart = endIdx + 1;
  }

  for (let i = 0; i < cleanedCss.length; i += 1) {
    const ch = cleanedCss[i];
    if (quote !== null) {
      if (escaped) {
        escaped = false;
      } else if (ch === '\\') {
        escaped = true;
      } else if (ch === quote) {
        quote = null;
      }
      continue;
    }
    if (ch === '"' || ch === "'") {
      quote = ch;
      continue;
    }
    if (ch === '(') {
      parenDepth += 1;
      continue;
    }
    if (ch === ')' && parenDepth > 0) {
      parenDepth -= 1;
      continue;
    }
    if (parenDepth === 0) {
      if (ch === '{') {
        depth += 1;
        bufStart = i + 1;
      } else if (ch === '}') {
        flushDeclaration(i);
        if (depth > 0) {
          depth -= 1;
        }
        bufStart = i + 1;
      } else if (ch === ';') {
        flushDeclaration(i);
      }
    }
  }
  return declarations;
}

function findRawColorHitsInValue(value) {
  const sanitized = blankUrlFunctions(value, false);
  const hits = [];

  // Mask matched color functions so hexes inside them are evaluated under the function policy.
  let masked = sanitized;
  FUNC_COLOR_START_RE.lastIndex = 0;
  let fnMatch;
  while ((fnMatch = FUNC_COLOR_START_RE.exec(sanitized)) !== null) {
    const openIdx = fnMatch.index + fnMatch[0].length - 1;
    const parsed = extractParenArg(sanitized, openIdx);
    if (!parsed) {
      continue;
    }
    const argTrim = parsed.arg.trim();
    const isRelativeVar = /^from\s+/i.test(argTrim) && /\bvar\s*\(\s*--/i.test(argTrim);
    const hasNestedRawHex = /#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})(?![0-9a-fA-F_-])/.test(
      parsed.arg
    );
    const hasNestedRawFunc = /(?<![\w-])(?:rgba?|hsla?)\s*\(/i.test(parsed.arg);
    if (isRelativeVar && !hasNestedRawHex && !hasNestedRawFunc) {
      masked =
        masked.slice(0, fnMatch.index) +
        blankPreserveNewlines(sanitized.slice(fnMatch.index, parsed.endIdx + 1)) +
        masked.slice(parsed.endIdx + 1);
      FUNC_COLOR_START_RE.lastIndex = parsed.endIdx + 1;
      continue;
    }
    hits.push({
      label: sanitized.slice(fnMatch.index, parsed.endIdx + 1).replace(/\s+/g, ' ').slice(0, 60),
      offset: fnMatch.index
    });
    masked =
      masked.slice(0, fnMatch.index) +
      blankPreserveNewlines(sanitized.slice(fnMatch.index, parsed.endIdx + 1)) +
      masked.slice(parsed.endIdx + 1);
    FUNC_COLOR_START_RE.lastIndex = parsed.endIdx + 1;
  }

  HEX_COLOR_RE.lastIndex = 0;
  let hexMatch;
  while ((hexMatch = HEX_COLOR_RE.exec(masked)) !== null) {
    hits.push({ label: hexMatch[0], offset: hexMatch.index });
  }
  hits.sort((a, b) => a.offset - b.offset);
  return hits;
}

export function scanCssDeclarationsForRawColors(relPath, cleanedCss, options = {}) {
  const { strictTokens = false, baseLine = 1 } = options;
  const severity = strictTokens ? 'blocking' : 'warn';
  const findings = [];
  const decls = extractCssDeclarations(cleanedCss, baseLine);
  for (const decl of decls) {
    if (decl.prop.toLowerCase() === 'content') {
      continue;
    }
    const hits = findRawColorHitsInValue(decl.value);
    for (const hit of hits) {
      const line = decl.line + lineNumberAt(decl.value, hit.offset) - 1;
      findings.push(
        makeFinding(
          'JS_UI_RAW_COLOR',
          severity,
          'C',
          relPath,
          line,
          `Hardcoded color '${hit.label}' found in '${decl.prop}' outside token files`,
          'Replace with a semantic CSS variable from your tokens/theme source file',
          'AUTO_FIXABLE'
        )
      );
    }
  }
  return findings;
}

export function scanJsxInlineRawColors(relPath, rawText, options = {}) {
  const { strictTokens = false, customTokenSet = new Set() } = options;
  const findings = [];
  const unverifiedNotes = [];
  if (JS_TEST_FILE_RE.test(relPath) || isTokenFile(relPath, customTokenSet)) {
    return { findings, unverifiedNotes };
  }
  const severity = strictTokens ? 'blocking' : 'warn';
  const cleaned = stripCommentsPreserveLines(rawText, extOf(relPath), false);
  const styleStartRe = /\bstyle\s*=\s*\{\{/g;
  let match;
  while ((match = styleStartRe.exec(cleaned)) !== null) {
    const objStart = match.index + match[0].length - 1;
    let depth = 0;
    let quote = null;
    let escaped = false;
    let endIdx = -1;
    for (let i = objStart; i < cleaned.length; i += 1) {
      const ch = cleaned[i];
      if (quote !== null) {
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
        continue;
      }
      if (ch === '{') {
        depth += 1;
      } else if (ch === '}') {
        depth -= 1;
        if (depth === 0) {
          endIdx = i;
          break;
        }
      }
    }
    if (endIdx === -1) {
      unverifiedNotes.push(`${relPath}: unclosed JSX style={{...}} object at line ${lineNumberAt(cleaned, match.index)}`);
      continue;
    }
    const objText = cleaned.slice(objStart, endIdx + 1);
    if (/\.\.\./.test(objText) || /\$\{/.test(objText)) {
      unverifiedNotes.push(
        `${relPath}: dynamic/spread JSX inline style at line ${lineNumberAt(cleaned, match.index)} is only partially checked`
      );
    }
    const strRe = /'([^'\\]*(?:\\.[^'\\]*)*)'|"([^"\\]*(?:\\.[^"\\]*)*)"|`([^`$\\]*(?:\\.[^`$\\]*)*)`/g;
    let strMatch;
    while ((strMatch = strRe.exec(objText)) !== null) {
      const literalVal = strMatch[1] ?? strMatch[2] ?? strMatch[3] ?? '';
      if (!literalVal) {
        continue;
      }
      const hits = findRawColorHitsInValue(literalVal);
      for (const hit of hits) {
        const absIdx = objStart + strMatch.index;
        findings.push(
          makeFinding(
            'JS_UI_RAW_COLOR',
            severity,
            'C',
            relPath,
            lineNumberAt(cleaned, absIdx),
            `Hardcoded color '${hit.label}' found in JSX inline style outside token files`,
            'Replace with a semantic CSS variable token (e.g. var(--accent))',
            'AUTO_FIXABLE'
          )
        );
      }
    }
  }
  return { findings, unverifiedNotes };
}

export function checkStylesheetBloat(relPath, rawText, maxCssLines = 400, customTokenSet = new Set()) {
  if (!UI_STYLE_FILE_RE.test(relPath) || isTokenFile(relPath, customTokenSet)) {
    return null;
  }
  const lineCount = rawText === '' ? 0 : rawText.replace(/\r?\n$/, '').split(/\r?\n/).length;
  if (lineCount <= maxCssLines) {
    return null;
  }
  return makeFinding(
    'JS_UI_STYLESHEET_BLOAT',
    'warn',
    'B',
    relPath,
    1,
    `Stylesheet '${relPath}' has ${lineCount} lines (exceeds --max-css-lines=${maxCssLines})`,
    'Split monolithic stylesheet into layout primitives and component-scoped style files',
    'PLAN_UPDATE'
  );
}

export function findFirstValidMotionLine(cleanedCss, baseLine = 1) {
  const decls = extractCssDeclarations(cleanedCss, baseLine);
  for (const decl of decls) {
    if (!MOTION_PROP_RE.test(decl.prop)) {
      continue;
    }
    const lower = decl.value.trim().toLowerCase();
    if (!INERT_MOTION_VALUES.has(lower)) {
      return decl.line;
    }
  }
  return null;
}

export function hasReducedMotionQuery(cleanedCss) {
  return REDUCED_MOTION_RE.test(cleanedCss);
}

export function parseForbidRawUiImports(specStr) {
  if (typeof specStr !== 'string' || specStr.trim() === '') {
    return { rules: null, error: '--forbid-raw-ui-imports must be a non-empty spec' };
  }
  const rules = new Map();
  const segments = specStr.split(';');
  for (const rawSeg of segments) {
    const seg = rawSeg.trim();
    if (!seg) {
      return { rules: null, error: '--forbid-raw-ui-imports contains an empty rule segment' };
    }
    const colonIdx = seg.indexOf(':');
    if (colonIdx <= 0 || colonIdx === seg.length - 1) {
      return { rules: null, error: `Invalid --forbid-raw-ui-imports segment '${seg}' (expected pkg:Comp1,Comp2)` };
    }
    const pkg = seg.slice(0, colonIdx).trim();
    const compsCsv = seg.slice(colonIdx + 1).trim();
    if (!PKG_NAME_RE.test(pkg)) {
      return { rules: null, error: `Invalid package name '${pkg}' in --forbid-raw-ui-imports` };
    }
    const comps = compsCsv.split(',');
    const set = rules.get(pkg) ?? new Set();
    for (const rawComp of comps) {
      const comp = rawComp.trim();
      if (!JS_IDENT_RE.test(comp)) {
        return { rules: null, error: `Invalid component identifier '${comp}' for package '${pkg}'` };
      }
      set.add(comp);
    }
    rules.set(pkg, set);
  }
  return { rules, error: null };
}

function matchesPagePrefix(relPath, pagePrefixes) {
  const norm = normalizeRelPath(relPath);
  for (const rawPrefix of pagePrefixes) {
    const p = normalizeRelPath(rawPrefix);
    if (!p) continue;
    if (norm === p || norm.startsWith(`${p}/`)) {
      return true;
    }
  }
  return false;
}

export function scanRawUiLibImports(relPath, rawText, rulesMap, pagePrefixes) {
  const findings = [];
  const unverifiedNotes = [];
  if (!rulesMap || rulesMap.size === 0) {
    return { findings, unverifiedNotes };
  }
  const norm = normalizeRelPath(relPath);
  if (JS_TEST_FILE_RE.test(norm) || !matchesPagePrefix(norm, pagePrefixes) || PRIMITIVES_EXEMPT_RE.test(norm)) {
    return { findings, unverifiedNotes };
  }

  const ext = extOf(norm);
  // Mask strings/templates to locate real import statements without false positives from code examples.
  const codeMasked = stripCommentsPreserveLines(rawText, ext, true);
  const commentsStripped = stripCommentsPreserveLines(rawText, ext, false);

  // Use non-greedy clause bounded by ';' and lookahead after 'from' so masked string spaces are not swallowed.
  const importRe = /(?:^|[;\n])[ \t]*import[ \t]+([^;\n]*(?:\n[^;]*?)?)[ \t]+from(?=[ \t\n])/gm;
  const srcRe = /^[ \t\n]*['"]([^'"]+)['"]/;
  let match;
  while ((match = importRe.exec(codeMasked)) !== null) {
    const clauseOffset = match.index + match[0].indexOf('import');
    const fromEnd = match.index + match[0].length;
    const srcMatch = srcRe.exec(commentsStripped.slice(fromEnd));
    if (!srcMatch) {
      continue;
    }
    const source = srcMatch[1];
    const clause = match[1].trim();
    if (/^type\s+/.test(clause)) {
      continue;
    }

    for (const [pkg, forbiddenSet] of rulesMap.entries()) {
      if (source.startsWith(`${pkg}/`)) {
        unverifiedNotes.push(
          `${norm}:${lineNumberAt(codeMasked, clauseOffset)}: deep import from '${source}' is not statically blocked in v1`
        );
        continue;
      }
      if (source !== pkg) {
        continue;
      }
      if (/\*\s+as\s+[A-Za-z_$]/.test(clause)) {
        unverifiedNotes.push(
          `${norm}:${lineNumberAt(codeMasked, clauseOffset)}: namespace import from '${pkg}' is not statically blocked in v1`
        );
        continue;
      }
      const braceStart = clause.indexOf('{');
      const braceEnd = clause.lastIndexOf('}');
      if (braceStart === -1 || braceEnd <= braceStart) {
        if (/^[A-Za-z_$][A-Za-z0-9_$]*$/.test(clause)) {
          unverifiedNotes.push(
            `${norm}:${lineNumberAt(codeMasked, clauseOffset)}: default import from '${pkg}' is not statically blocked in v1`
          );
        }
        continue;
      }
      const namedBody = clause.slice(braceStart + 1, braceEnd);
      const specifiers = namedBody.split(',');
      for (const rawSpec of specifiers) {
        const spec = rawSpec.trim();
        if (!spec || /^type\s+/.test(spec)) {
          continue;
        }
        const origName = spec.split(/\s+as\s+/)[0].trim();
        if (forbiddenSet.has(origName)) {
          findings.push(
            makeFinding(
              'JS_UI_RAW_LIB_IMPORT',
              'blocking',
              'B',
              norm,
              lineNumberAt(codeMasked, clauseOffset),
              `Direct import of '${origName}' from '${pkg}' bypasses project UI primitives wrapper`,
              `Import '${origName}' from your project UI primitives layer (e.g. src/ui/primitives/) instead of '${pkg}'`,
              'PLAN_UPDATE'
            )
          );
        }
      }
    }
  }

  return { findings, unverifiedNotes };
}
