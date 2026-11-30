#!/usr/bin/env python3
"""Check, and optionally fix, "one sentence per line" in blog Markdown.

Rule 1 of CONTRIBUTING-BLOG-POST.md asks for one sentence per line in the
Markdown source, because GitHub anchors review suggestions to lines.
Sentences can be any length; this only looks for lines that hold more than one.

    python3 scripts/sentence_per_line.py [PATH ...]          # check
    python3 scripts/sentence_per_line.py --fix [PATH ...]    # rewrite in place
    python3 scripts/sentence_per_line.py --github [PATH ...] # GitHub annotations

PATH defaults to content/blog; directories are searched for *.md files.
Exit status is 0 when clean, 1 when violations exist, 2 on a usage error.

--fix only replaces the whitespace between two sentences with a line break
plus the prefix the new line needs to stay in the same list item or
blockquote, so the rendered page does not change.

Standard library only, Python 3.9 or newer.
"""

import argparse
import os
import re
import sys
from collections import namedtuple

# Words that end with a period without ending the sentence.
# Compared case-insensitively against the word before the period.
# Single-letter initials ("J. Smith") and letter-dot runs ("U.S.", "a.m.")
# are also recognized by shape, so unlisted ones of that form are covered.
ABBREVIATIONS = frozenset(
    """
    e.g. i.e. etc. vs. cf. viz. al. approx. ca. esp. resp. incl.
    mr. mrs. ms. dr. prof. sr. jr. st. mt.
    no. nos. fig. figs. vol. ch. sec. pp. eq. ref. ver. dept.
    jan. feb. mar. apr. jun. jul. aug. sep. sept. oct. nov. dec.
    u.s. u.k. e.u. a.m. p.m. ph.d.
    """.split()
)

Violation = namedtuple("Violation", "line col sentences excerpt")

# A sentence end: terminators, optional closing quotes/brackets/emphasis,
# then horizontal whitespace. What follows is checked by _starts_sentence.
END_RE = re.compile(r"([.!?]+)([\"'\u201d\u2019)\]*_~]*)([ \t]+)")
OPENERS = "\"'\u201c\u2018([*_~"
INITIALISM_RE = re.compile(r"(?:[A-Za-z]\.)+[A-Za-z]")

# Text that would turn into a block construct if it started a line.
BLOCK_START_RE = re.compile(r"\d{1,9}[.)](?:[ \t]|$)|`{3,}|~{3,}|\[[^\]]+\]:")

# Block-level patterns. Most are applied to a line with its container
# prefix (blockquote markers, list markers, indentation) removed.
BQ_RE = re.compile(r"[ \t]*>[ ]?")
MARKER_RE = re.compile(r"[ \t]*([-*+]|(\d{1,9})[.)])(?:[ \t]+|$)")
HR_RE = re.compile(r"[ \t]*(?:(?:\*[ \t]*){3,}|(?:-[ \t]*){3,}|(?:_[ \t]*){3,})$")
SETEXT_RE = re.compile(r"(?:=+|-{2,})[ \t]*$")
ATX_RE = re.compile(r"#{1,6}(?:[ \t]|$)")
FENCE_RE = re.compile(r"(`{3,}|~{3,})(.*)$")
TAG_LINE_RE = re.compile(r"\{[{%#]")
LINK_DEF_RE = re.compile(r"\[(?:[^\]\\]|\\.)+\]:")
TABLE_DELIM_RE = re.compile(r"\|?[ \t]*:?-+:?[ \t]*(?:\|[ \t]*:?-+:?[ \t]*)*\|?[ \t]*$")
RAW_START_RE = re.compile(r"\{%-?\s*raw\s*-?%\}")
RAW_END_RE = re.compile(r"\{%-?\s*endraw\s*-?%\}")

# CommonMark HTML block start conditions 1-7, with the end condition of each.
# None means the block ends at a blank line.
_BLOCK_TAGS = (
    "address|article|aside|base|basefont|blockquote|body|caption|center|col|"
    "colgroup|dd|details|dialog|dir|div|dl|dt|fieldset|figcaption|figure|"
    "footer|form|frame|frameset|h[1-6]|head|header|hr|html|iframe|legend|li|"
    "link|main|menu|menuitem|nav|noframes|ol|optgroup|option|p|param|search|"
    "section|summary|table|tbody|td|tfoot|th|thead|title|tr|track|ul"
)
HTML_BLOCKS = [
    (re.compile(r"<(?:script|pre|style|textarea)(?:[\s>]|$)", re.I),
     re.compile(r"</(?:script|pre|style|textarea)>", re.I)),
    (re.compile(r"<!--"), re.compile(r"-->")),
    (re.compile(r"<\?"), re.compile(r"\?>")),
    (re.compile(r"<![A-Za-z]"), re.compile(r">")),
    (re.compile(r"<!\[CDATA\["), re.compile(r"\]\]>")),
    (re.compile(r"</?(?:%s)(?:[\s/>]|$)" % _BLOCK_TAGS, re.I), None),
]
_ATTR = r"""(?:\s+[A-Za-z_:][\w.:-]*(?:\s*=\s*(?:"[^"]*"|'[^']*'|[^\s"'=<>`]+))?)"""
HTML_BLOCK_7 = re.compile(
    r"(?:<[A-Za-z][A-Za-z0-9-]*%s*\s*/?>|</[A-Za-z][A-Za-z0-9-]*\s*>)\s*$" % _ATTR
)

# Inline spans that must never be split.
AUTOLINK_RE = re.compile(
    r"<(?:[A-Za-z][A-Za-z0-9+.-]{1,31}:[^\s<>]*|[\w.!#$%&'*+/=?^`{|}~-]+@[A-Za-z0-9.-]+)>"
)
HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.S)
INLINE_TAG_RE = re.compile(
    r"""</?[A-Za-z][A-Za-z0-9-]*(?:\s(?:[^<>"']|"[^"]*"|'[^']*')*)?/?>"""
)
BARE_URL_RE = re.compile(r"(?:https?://|www\.)[^\s<>]*", re.I)


# ---------------------------------------------------------------------------
# Block structure


def _width(s):
    """Display width of leading whitespace, with tabs stopping every 4 columns."""
    col = 0
    for ch in s:
        col = col + 4 - col % 4 if ch == "\t" else col + 1
    return col


def _strip_quotes(line, max_depth=None):
    """Return (index after blockquote markers, number of markers)."""
    pos = depth = 0
    while max_depth is None or depth < max_depth:
        m = BQ_RE.match(line, pos)
        if not m:
            break
        pos, depth = m.end(), depth + 1
    return pos, depth


def _list_item(line, pos):
    """Parse list markers (and quotes nested in them) starting at pos.

    Returns (content start, marker spans, first marker match) or None.
    """
    first = MARKER_RE.match(line, pos)
    if not first or HR_RE.match(line, pos):
        return None
    spans = []
    m = first
    while m and not HR_RE.match(line, pos):
        spans.append(m.span(1))
        pos = m.end()
        q = BQ_RE.match(line, pos)
        while q:
            pos = q.end()
            q = BQ_RE.match(line, pos)
        m = MARKER_RE.match(line, pos)
    while pos < len(line) and line[pos] in " \t":
        pos += 1
    return pos, spans, first


def _html_block(content, in_para):
    """Return (True, end pattern) if content starts an HTML block."""
    for start, end in HTML_BLOCKS:
        if start.match(content):
            return True, end
    if not in_para and HTML_BLOCK_7.match(content):
        return True, None
    return False, None


PROSE, SKIP = "prose", "skip"


def _classify(lines):
    """Return per-line (kind, content start, continuation prefix, paragraph id)."""
    n = len(lines)
    info = [(SKIP, 0, "", -1)] * n
    i = 0
    if n and lines[0].strip() in ("+++", "---"):
        closers = ("+++",) if lines[0].strip() == "+++" else ("---", "...")
        i = 1
        while i < n and lines[i].strip() not in closers:
            i += 1
        i += 1

    fence = None  # (char, length, quote depth)
    raw = False
    html_end = False  # False: not in HTML block; None: ends at blank; else regex
    in_table = False
    in_para = False
    para_id = -1
    para_lines = []
    para_depth = 0
    stack = []  # content columns of open list items

    def close_para():
        nonlocal in_para, para_lines
        in_para = False
        para_lines = []

    while i < n:
        line = lines[i]
        idx = i
        i += 1

        if raw:
            if RAW_END_RE.search(line):
                raw = False
            continue

        if fence:
            char, length, depth = fence
            q_end, _ = _strip_quotes(line, depth)
            rest = line[q_end:].lstrip(" \t")
            if re.match(re.escape(char) + "{%d,}[ \t]*$" % length, rest):
                fence = None
            continue

        q_end, depth = _strip_quotes(line)
        rest = line[q_end:]
        lst = rest.lstrip(" \t")
        blank = not lst.strip()

        if html_end is not False:
            if html_end is None:
                if blank:
                    html_end = False
            elif html_end.search(line):
                html_end = False
            close_para()
            continue

        if in_table:
            if blank:
                in_table = False
            close_para()
            continue

        if blank:
            close_para()
            continue

        m = RAW_START_RE.search(line)
        if m and not RAW_END_RE.search(line, m.end()):
            raw = True
            close_para()
            continue

        indent = _width(rest[: len(rest) - len(lst)])
        if not in_para:
            if depth:
                # "    > x" is code, not a quote, unless a list item holds it.
                lead = _width(line[: len(line) - len(line.lstrip(" \t"))])
                if lead >= (stack[-1] if stack else 0) + 4:
                    continue
            while stack and stack[-1] > indent:
                stack.pop()
            base = stack[-1] if stack else 0
            if indent >= base + 4:
                continue  # indented code block

        if in_para and SETEXT_RE.match(lst) and (not stack or indent >= stack[-1]):
            for j in para_lines:
                info[j] = (SKIP, 0, "", -1)
            close_para()
            continue

        if HR_RE.match(lst):
            while stack and stack[-1] > indent:
                stack.pop()
            close_para()
            continue

        item = _list_item(line, q_end)
        if item and in_para:
            ordered = item[2].group(2)
            empty = item[0] >= len(line)
            if empty or (not stack and ordered is not None and int(ordered) != 1):
                item = None
        if item:
            start = item[0]
        else:
            start = len(line) - len(lst)
        content = line[start:]
        fm = FENCE_RE.match(content)
        if fm and fm.group(1)[0] == "`" and "`" in fm.group(2):
            fm = None  # a backtick fence's info string cannot hold a backtick

        kind = PROSE
        if not content.strip():
            kind = SKIP  # an empty list item
        elif fm:
            fence = (fm.group(1)[0], len(fm.group(1)), depth)
            kind = SKIP
        elif ATX_RE.match(content) or TAG_LINE_RE.match(content):
            kind = SKIP
        elif content.startswith("|"):
            in_table = True
            kind = SKIP
        elif LINK_DEF_RE.match(content) or HR_RE.match(content):
            kind = SKIP
        else:
            is_html, end = _html_block(content, in_para)
            if is_html:
                if end is None or not end.search(content):
                    html_end = end
                kind = SKIP
            elif "|" in content and i < n:
                nq, _ = _strip_quotes(lines[i])
                nxt = lines[i][nq:].strip()
                if "|" in nxt and TABLE_DELIM_RE.match(nxt):
                    in_table = True
                    kind = SKIP

        if item or kind == SKIP or not in_para:
            while stack and stack[-1] > indent:
                stack.pop()
        if item:
            stack.append(_width(line[q_end:item[0]]) if content.strip()
                         else _width(line[q_end:item[2].end(1)]) + 1)

        if kind == SKIP:
            close_para()
            continue

        if item:
            prefix = list(line[:start])
            for a, b in item[1]:
                prefix[a:b] = " " * (b - a)
            cont = "".join(prefix)
        else:
            cont = line[:start]
        if not in_para or item or depth != para_depth:
            para_id += 1
            para_lines = []
        para_lines.append(idx)
        para_depth = depth
        in_para = True
        info[idx] = (PROSE, start, cont, para_id)
    return info


# ---------------------------------------------------------------------------
# Inline structure


def _code_span_end(s, i):
    """End of the code span opening at s[i], or None if the run is unmatched."""
    n = len(s)
    j = i
    while j < n and s[j] == "`":
        j += 1
    run = j - i
    while True:
        k = s.find("`", j)
        if k < 0:
            return None
        e = k
        while e < n and s[e] == "`":
            e += 1
        if e - k == run:
            return e
        j = e


def _bracket_end(s, i, open_ch, close_ch):
    """Index after the bracket matching s[i], honoring escapes and code spans."""
    depth = 0
    j, n = i, len(s)
    while j < n:
        c = s[j]
        if c == "\\":
            j += 2
            continue
        if c == "`":
            e = _code_span_end(s, j)
            if e:
                j = e
                continue
            while j < n and s[j] == "`":
                j += 1
            continue
        if c == open_ch:
            depth += 1
        elif c == close_ch:
            depth -= 1
            if depth == 0:
                return j + 1
        j += 1
    return None


def _template_end(s, i):
    m = RAW_START_RE.match(s, i)
    if m:
        e = RAW_END_RE.search(s, m.end())
        return e.end() if e else len(s)
    close = {"{": "}}", "%": "%}", "#": "#}"}[s[i + 1]]
    e = s.find(close, i + 2)
    return e + 2 if e >= 0 else len(s)


def _trim_url(s, a, b):
    """Drop trailing punctuation from a bare URL, as GitHub's autolinker does."""
    while b > a:
        ch = s[b - 1]
        if ch in "?!.,:;*_~'\"":
            b -= 1
        elif ch == ")" and s.count("(", a, b) < s.count(")", a, b):
            b -= 1
        else:
            break
    return b


def _protected(s):
    """Mark characters inside spans that a split must not touch."""
    n = len(s)
    mask = bytearray(n)

    def mark(a, b):
        mask[a:b] = b"\x01" * (min(b, n) - a)

    i = 0
    while i < n:
        c = s[i]
        end = None
        if c == "\\":
            end = i + 2
        elif c == "`":
            end = _code_span_end(s, i)
            if end is None:
                while i < n and s[i] == "`":
                    i += 1
                continue
        elif c == "{" and i + 1 < n and s[i + 1] in "{%#":
            end = _template_end(s, i)
        elif c == "<":
            m = AUTOLINK_RE.match(s, i) or HTML_COMMENT_RE.match(s, i) or INLINE_TAG_RE.match(s, i)
            if m:
                end = m.end()
        elif c == "[" or (c == "!" and s.startswith("[", i + 1)):
            b = _bracket_end(s, i + (c == "!"), "[", "]")
            if b:
                end = b
                if b < n and s[b] == "(":
                    end = _bracket_end(s, b, "(", ")") or b
                elif b < n and s[b] == "[":
                    end = _bracket_end(s, b, "[", "]") or b
        elif c in "hHwW" and (i == 0 or not s[i - 1].isalnum()):
            m = BARE_URL_RE.match(s, i)
            if m:
                end = _trim_url(s, i, m.end())
        if end and end > i:
            mark(i, end)
            i = end
        else:
            i += 1
    return mask


def _starts_sentence(rest):
    if not rest or BLOCK_START_RE.match(rest):
        return False
    c = rest[0]
    if c.isupper() or c in "0123456789`":
        return True
    j = 0
    while j < len(rest) and j < 4 and rest[j] in OPENERS:
        j += 1
    return 0 < j < len(rest) and (rest[j].isupper() or rest[j] == "`")


def _is_boundary(s, mask, m):
    term_a, term_b = m.span(1)
    ws_a, ws_b = m.span(3)
    if any(mask[term_a:term_b]) or any(mask[ws_a:ws_b]):
        return False
    term = m.group(1)
    if ".." in term:
        return False  # ellipsis
    # "**e.g.**" is still an abbreviation; "(etc.)" ends a sentence.
    if term == "." and not m.group(2).strip("*_~"):
        k = term_a
        while k > 0 and not s[k - 1].isspace():
            k -= 1
        word = s[k:term_a].lstrip(OPENERS)
        if (word.lower() + ".") in ABBREVIATIONS:
            return False
        if len(word) == 1 and word.isalpha():
            return False  # an initial, as in "J. Smith"
        if INITIALISM_RE.fullmatch(word):
            return False
    return _starts_sentence(s[ws_b:ws_b + 200])


def _splits(lines, info):
    """Return {line index: [(cut, resume), ...]} for every sentence boundary."""
    groups = {}
    for idx, (kind, start, _, pid) in enumerate(info):
        if kind == PROSE:
            groups.setdefault(pid, []).append(idx)
    result = {}
    for idxs in groups.values():
        contents = [lines[k][info[k][1]:] for k in idxs]
        joined = "\n".join(contents)
        mask = _protected(joined)
        offset = 0
        for k, content in zip(idxs, contents):
            start = info[k][1]
            cuts = []
            for m in END_RE.finditer(joined, offset, offset + len(content)):
                if m.end(3) < offset + len(content) and _is_boundary(joined, mask, m):
                    cuts.append((start + m.start(3) - offset, start + m.end(3) - offset))
            if cuts:
                result[k] = cuts
            offset += len(content) + 1
    return result


# ---------------------------------------------------------------------------
# Text-level API


def _split_lines(text):
    """Split into (lines, endings); endings are '\\n', '\\r\\n' or ''."""
    parts = text.split("\n")
    lines, endings = [], []
    for k, part in enumerate(parts):
        last = k == len(parts) - 1
        if last and part == "":
            break
        if not last and part.endswith("\r"):
            lines.append(part[:-1])
            endings.append("\r\n")
        else:
            lines.append(part)
            endings.append("" if last else "\n")
    return lines, endings


def _excerpt(line, cut, resume, width=36):
    left = line[max(0, cut - width):cut]
    right = line[resume:resume + width]
    pre = "..." if cut > width else ""
    post = "..." if resume + width < len(line) else ""
    return pre + left.lstrip() + " " + right.rstrip() + post


def check_text(text):
    """Return a list of Violations for Markdown text."""
    if text.startswith("\ufeff"):
        text = text[1:]
    lines, _ = _split_lines(text)
    found = _splits(lines, _classify(lines))
    out = []
    for k in sorted(found):
        cuts = found[k]
        cut, resume = cuts[0]
        out.append(Violation(k + 1, resume + 1, len(cuts) + 1, _excerpt(lines[k], cut, resume)))
    return out


def fix_text(text):
    """Return text with every sentence starting on its own line."""
    bom = ""
    if text.startswith("\ufeff"):
        bom, text = "\ufeff", text[1:]
    lines, endings = _split_lines(text)
    info = _classify(lines)
    found = _splits(lines, info)
    if not found:
        return bom + text
    default_nl = next((e for e in endings if e), "\n")
    out = []
    for k, line in enumerate(lines):
        cuts = found.get(k)
        if not cuts:
            out.append(line + endings[k])
            continue
        nl = endings[k] or default_nl
        cont = info[k][2]
        pos = 0
        pieces = []
        for cut, resume in cuts:
            pieces.append(line[pos:cut])
            pos = resume
        pieces.append(line[pos:])
        out.append(pieces[0] + nl)
        for piece in pieces[1:-1]:
            out.append(cont + piece + nl)
        out.append(cont + pieces[-1] + endings[k])
    return bom + "".join(out)


# ---------------------------------------------------------------------------
# Command line


def _gh_escape(s, prop=False):
    s = s.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
    if prop:
        s = s.replace(":", "%3A").replace(",", "%2C")
    return s


def _collect(paths):
    files, missing = [], []
    for path in paths:
        if os.path.isdir(path):
            for root, dirs, names in os.walk(path):
                dirs.sort()
                files.extend(os.path.join(root, f) for f in sorted(names) if f.endswith(".md"))
        elif os.path.isfile(path):
            files.append(path)
        else:
            missing.append(path)
    return files, missing


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Check that blog Markdown has one sentence per line.")
    parser.add_argument("paths", nargs="*", metavar="PATH",
                        help="files or directories to check (default: content/blog)")
    parser.add_argument("--fix", action="store_true",
                        help="rewrite files in place, one sentence per line")
    parser.add_argument("--github", action="store_true",
                        help="print GitHub Actions annotations instead of plain lines")
    args = parser.parse_args(argv)

    files, missing = _collect(args.paths or ["content/blog"])
    if missing:
        for path in missing:
            print("%s: no such file or directory" % path, file=sys.stderr)
        return 2

    errors = violating_files = violations = fixed_files = fixed_lines = 0
    for path in files:
        try:
            with open(path, encoding="utf-8", newline="") as f:
                text = f.read()
        except (OSError, UnicodeDecodeError) as e:
            print("%s: %s" % (path, e), file=sys.stderr)
            errors += 1
            continue
        if args.fix:
            fixed = fix_text(text)
            if fixed != text:
                fixed_lines += len(check_text(text))
                fixed_files += 1
                with open(path, "w", encoding="utf-8", newline="") as f:
                    f.write(fixed)
                text = fixed
        found = check_text(text)
        if found:
            violating_files += 1
            violations += len(found)
        for v in found:
            msg = "%d sentences on one line: %s" % (v.sentences, v.excerpt)
            if args.github:
                print("::warning file=%s,line=%d,col=%d,title=One sentence per line::%s"
                      % (_gh_escape(path, True), v.line, v.col, _gh_escape(msg)))
            else:
                print("%s:%d:%d: %s" % (path, v.line, v.col, msg))

    if args.fix:
        print("fixed %d lines in %d of %d files" % (fixed_lines, fixed_files, len(files)),
              file=sys.stderr)
    if violations:
        print("%d lines with more than one sentence in %d of %d files"
              % (violations, violating_files, len(files)), file=sys.stderr)
    if errors:
        return 2
    return 1 if violations else 0


if __name__ == "__main__":
    sys.exit(main())
