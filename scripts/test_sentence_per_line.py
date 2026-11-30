#!/usr/bin/env python3
"""Tests for sentence_per_line.py.

Run with either of:
    python3 -m unittest scripts/test_sentence_per_line.py
    python3 scripts/test_sentence_per_line.py
"""

import contextlib
import io
import os
import re
import shutil
import sys
import tempfile
import textwrap
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.dont_write_bytecode = True  # keep scripts/ free of __pycache__

import sentence_per_line as spl  # noqa: E402

REPO = os.path.dirname(HERE)


def md(s):
    return textwrap.dedent(s).lstrip("\n")


class Base(unittest.TestCase):
    def assertFix(self, before, after):
        before, after = md(before), md(after)
        self.assertEqual(spl.fix_text(before), after)
        self.assertEqual(spl.fix_text(after), after, "fix is not idempotent")
        self.assertEqual(spl.check_text(after), [], "check fails after fix")

    def assertClean(self, text):
        text = md(text)
        self.assertEqual(spl.check_text(text), [])
        self.assertEqual(spl.fix_text(text), text)

    def assertSplits(self, text, count=2):
        found = spl.check_text(md(text))
        self.assertEqual(len(found), 1, found)
        self.assertEqual(found[0].sentences, count)


class Boundaries(Base):
    def test_simple(self):
        self.assertFix("One here. Two here.\n", "One here.\nTwo here.\n")

    def test_many_on_one_line(self):
        self.assertFix("A one. B two! C three? D four.\n",
                       "A one.\nB two!\nC three?\nD four.\n")

    def test_report(self):
        (v,) = spl.check_text("First line.\nOne here. Two here. Three.\n")
        self.assertEqual((v.line, v.col, v.sentences), (2, 11, 3))
        self.assertIn("One here. Two here.", v.excerpt)

    def test_sentence_starts(self):
        for start in ["Upper", "42 things", '"Quoted', "\u201cCurly", "'Single",
                      "(Paren", "[Link](u)", "`code` is", "*Emph*", "**Bold**",
                      "_Under_", "\u00c9lan"]:
            with self.subTest(start=start):
                self.assertSplits("End here. %s rest.\n" % start)

    def test_closers_before_space(self):
        for end in ['here."', "here.\u201d", "here.)", "here.]", "here.**",
                    "here.*", "here._", "here?\u2019", "here!)"]:
            with self.subTest(end=end):
                self.assertSplits("Some text %s Next one.\n" % end)

    def test_bold_lead_in(self):
        self.assertFix("**Note.** The rest follows.\n", "**Note.**\nThe rest follows.\n")

    def test_lowercase_is_not_a_start(self):
        self.assertClean("Ends here. but this is lowercase.\n")
        self.assertClean('Ends here. "quoted lowercase" too.\n')
        self.assertClean("Ends here. (lowercase) too.\n")

    def test_abbreviations(self):
        for abbr in ["e.g.", "i.e.", "etc.", "vs.", "cf.", "Mr.", "Mrs.", "Ms.", "Dr.",
                     "St.", "No.", "Fig.", "approx.", "U.S.", "a.m.", "p.m.",
                     "E.g.", "VS.", "Sr.", "Jan.", "Ph.D."]:
            with self.subTest(abbr=abbr):
                self.assertClean("Some words %s Then more words.\n" % abbr)

    def test_abbreviation_in_parens_and_emphasis(self):
        self.assertClean("Use a type (e.g. Hash or Set) for this.\n")
        self.assertClean("**P.S.** If you need help, ask.\n")

    def test_abbreviation_closing_a_parenthetical(self):
        self.assertSplits("Lists, sets (and so on, etc.) The next one.\n")

    def test_abbreviation_list_is_lowercase(self):
        for abbr in spl.ABBREVIATIONS:
            self.assertEqual(abbr, abbr.lower())
            self.assertTrue(abbr.endswith("."))

    def test_unlisted_initialisms(self):
        self.assertClean("It shipped in the U.K. Then it spread.\n")
        self.assertClean("It shipped in the U.S.A. Then it spread.\n")

    def test_initials(self):
        self.assertClean("Written by J. Smith and K. R. Jones.\n")

    def test_ellipsis(self):
        self.assertClean("Wait a second... These are worse.\n")
        self.assertClean("Wait a second\u2026 These are worse.\n")

    def test_decimals_and_versions(self):
        self.assertClean("Valkey 9.2 and 8.1.4 and 3.14 are numbers.\n")
        self.assertSplits("Released in Valkey 9.2. The next one.\n")

    def test_no_space_no_split(self):
        self.assertClean("A file.Name and end.\n")

    def test_number_that_would_start_a_list(self):
        # A line starting with "1. " would become an ordered list.
        self.assertClean("Steps follow. 1. do this.\n")
        self.assertClean("Steps follow. 1) do this.\n")
        self.assertSplits("Steps follow. 1st place.\n")

    def test_text_that_would_start_a_fence_or_definition(self):
        self.assertClean("Like this. ```code``` here.\n")
        self.assertClean("Like this. [Foo]: is odd.\n")

    def test_multiple_spaces_and_tabs_between(self):
        self.assertFix("One here.   Two here.\t Three.\n", "One here.\nTwo here.\nThree.\n")


class InlineSpans(Base):
    def test_code_span(self):
        self.assertClean("Run `make test. Then go` now.\n")
        self.assertClean("Run ``a ` b. Then c`` now.\n")
        self.assertSplits("Run `make`. Then go.\n")

    def test_code_span_across_lines(self):
        self.assertClean("Run `make\ntest. Then go` now.\n")

    def test_unmatched_backtick_is_literal(self):
        self.assertSplits("A ` tick. Then more.\n")

    def test_link_and_image_text(self):
        self.assertClean("See [the docs. They help](https://x.io) now.\n")
        self.assertClean("See ![Alt one. Alt two](a.png) now.\n")
        self.assertClean("See [nested [brackets. Here]](u) now.\n")
        self.assertClean("See [ref text. Here][ref] now.\n")

    def test_link_text_across_lines(self):
        self.assertClean("See [the docs. They\nhelp](https://x.io) now.\n")

    def test_link_url(self):
        self.assertClean("See [docs](https://x.io/a?b=1. Then) now.\n")
        self.assertSplits("See [docs](https://x.io/a_(b)). Then more.\n")

    def test_bare_url_trailing_period(self):
        self.assertFix("See https://valkey.io. Then more.\n",
                       "See https://valkey.io.\nThen more.\n")

    def test_autolink(self):
        self.assertClean("See <https://x.io/a.> Then more.\n")
        self.assertClean("Mail <ops@x.io.> Then more.\n")

    def test_inline_html(self):
        self.assertClean('An <span title="one. Two">x</span> here.\n')
        self.assertClean("A <!-- note. Two --> here.\n")
        self.assertSplits("A <b>bold</b>. Then more.\n")

    def test_zola_inline(self):
        self.assertClean('A {{ link(text="One. Two") }} here.\n')
        self.assertClean("A {% if x. Y %} here.\n")
        self.assertClean("A {% raw %}{{ x. Y }}{% endraw %} here.\n")

    def test_escaped_period(self):
        self.assertClean("Year 2024\\. Then more.\n")


class Skips(Base):
    def test_toml_frontmatter(self):
        self.assertClean('''
            +++
            title = "One. Two."
            description = "A. B. C."
            +++

            Body.
            ''')

    def test_yaml_frontmatter(self):
        self.assertClean('''
            ---
            title: One. Two.
            ---

            Body.
            ''')

    def test_frontmatter_only_at_start(self):
        self.assertSplits('''
            Body.

            +++
            One here. Two here.
            ''')

    def test_backtick_fence(self):
        self.assertClean('''
            ```bash
            echo One. Two.
            ```
            ''')

    def test_tilde_fence(self):
        self.assertClean('''
            ~~~
            One. Two.
            ~~~
            ''')

    def test_fence_length_and_char(self):
        self.assertClean('''
            ````markdown
            ```
            One. Two.
            ```
            Three. Four.
            ````
            ''')
        self.assertClean('''
            ~~~
            ```
            One. Two.
            ~~~
            ''')
        self.assertSplits('''
            ```
            One. Two.
            ```
            Three. Four.
            ''')

    def test_fence_in_list_and_quote(self):
        self.assertClean('''
            - Item:
              ```
              One. Two.
              ```
            ''')
        self.assertClean('''
            > ```
            > One. Two.
            > ```
            ''')

    def test_quote_marker_does_not_close_outer_fence(self):
        self.assertClean('''
            ```
            > ```
            One. Two.
            ```
            ''')

    def test_unclosed_fence_runs_to_end(self):
        self.assertClean("```\nOne. Two.\n")

    def test_backtick_fence_info_cannot_hold_backticks(self):
        self.assertSplits("```A``` one. Two.\n")

    def test_indented_code(self):
        self.assertClean('''
            Para.

                code. Code.
            ''')
        self.assertClean('''
            Para.

            \tcode. Code.
            ''')

    def test_indented_line_in_paragraph_is_not_code(self):
        self.assertSplits('''
            Para.
                still para. More para.
            ''')

    def test_indented_paragraph_in_list_is_not_code(self):
        self.assertFix('''
            1. Item.

                Inside item. Still inside.
            ''', '''
            1. Item.

                Inside item.
                Still inside.
            ''')

    def test_html_blocks(self):
        self.assertClean('''
            <div class="x">
            One. Two.
            </div>
            ''')
        self.assertClean('''
            <style>
            a { content: "One. Two." }

            b { content: "Three. Four." }
            </style>
            ''')
        self.assertClean('''
            <!--
            One. Two.

            Three. Four.
            -->
            ''')
        self.assertClean('''
            <img src="a.png">
            One. Two.
            ''')

    def test_html_block_ends_at_blank_line(self):
        self.assertSplits('''
            <details>
            <summary>One. Two.</summary>

            Three. Four.

            </details>
            ''')

    def test_tables(self):
        self.assertClean('''
            | A. B | C. D |
            | --- | --- |
            | One. Two. | Three. Four. |
            ''')
        self.assertClean("Para.\n\n| One. Two. |\n")
        self.assertClean('''
            A. B | C. D
            --- | ---
            One. Two. | Three. Four.
            ''')

    def test_headings(self):
        self.assertClean("# One. Two.\n\n### Three? Four.\n")
        self.assertClean("One. Two.\n===\n")
        self.assertClean("One. Two.\n---\n")

    def test_shortcode_lines(self):
        self.assertClean('{{ youtube(id="x", title="One. Two.") }}\n')
        self.assertClean('{{< youtube id="x" title="One. Two." />}}\n')
        self.assertClean('{% note(title="One. Two.") %}\n')

    def test_shortcode_body_is_checked(self):
        self.assertSplits('''
            {% note() %}
            One. Two.
            {% end %}
            ''')

    def test_raw_block(self):
        self.assertClean('''
            {% raw %}
            One. Two.

            Three. Four.
            {% endraw %}
            ''')
        self.assertClean('''
            Before. {% raw %}
            One. Two.
            {% endraw %}
            ''')

    def test_link_reference_definitions(self):
        self.assertClean('[ref]: https://x.io "One. Two."\n')
        self.assertClean("[^1]: One. Two.\n")

    def test_horizontal_rules(self):
        self.assertClean("Para.\n\n---\n\n* * *\n\n___\n")


class Containers(Base):
    def test_bullet_list(self):
        self.assertFix('''
            - One here. Two here.
            * Three. Four.
            + Five. Six.
            ''', '''
            - One here.
              Two here.
            * Three.
              Four.
            + Five.
              Six.
            ''')

    def test_ordered_list(self):
        self.assertFix('''
            1. One. Two.
            10) Three. Four.
            ''', '''
            1. One.
               Two.
            10) Three.
                Four.
            ''')

    def test_wide_marker_spacing(self):
        self.assertFix("-   One. Two.\n", "-   One.\n    Two.\n")

    def test_nested_list(self):
        self.assertFix('''
            1. Outer. Still outer.
                1. Inner. Still inner.
                Inner lazy. Again.
            ''', '''
            1. Outer.
               Still outer.
                1. Inner.
                   Still inner.
                Inner lazy.
                Again.
            ''')

    def test_continuation_and_lazy_lines(self):
        self.assertFix('''
            - Item.
              Continued. More.
            Lazy. Lazier.
            ''', '''
            - Item.
              Continued.
              More.
            Lazy.
            Lazier.
            ''')

    def test_task_list(self):
        # The checkbox is paragraph text, so the item's content starts at "[".
        self.assertFix("- [ ] One. Two.\n", "- [ ] One.\n  Two.\n")

    def test_blockquote(self):
        self.assertFix("> One. Two.\n", "> One.\n> Two.\n")
        self.assertFix(">One. Two.\n", ">One.\n>Two.\n")

    def test_nested_blockquote(self):
        self.assertFix("> > One. Two.\n", "> > One.\n> > Two.\n")
        self.assertFix(">> One. Two.\n", ">> One.\n>> Two.\n")

    def test_list_in_blockquote(self):
        self.assertFix("> * One. Two.\n", "> * One.\n>   Two.\n")
        self.assertFix("> 1. One. Two.\n", "> 1. One.\n>    Two.\n")

    def test_blockquote_in_list(self):
        self.assertFix('''
            - Item.

              > One. Two.
            ''', '''
            - Item.

              > One.
              > Two.
            ''')
        self.assertFix("- > One. Two.\n", "- > One.\n  > Two.\n")

    def test_quote_after_four_spaces_is_code(self):
        self.assertClean("Para.\n\n    > One. Two.\n")


class Layout(Base):
    def test_hard_break_spaces(self):
        self.assertFix("One. Two.  \nThree.\n", "One.\nTwo.  \nThree.\n")

    def test_hard_break_backslash(self):
        self.assertFix("One. Two.\\\nThree.\n", "One.\nTwo.\\\nThree.\n")

    def test_no_new_hard_breaks(self):
        out = spl.fix_text("One.  Two.\n")
        self.assertEqual(out, "One.\nTwo.\n")

    def test_crlf(self):
        self.assertFix("One. Two.\r\n\r\n- Three. Four.\r\n",
                       "One.\r\nTwo.\r\n\r\n- Three.\r\n  Four.\r\n")

    def test_mixed_line_endings(self):
        self.assertEqual(spl.fix_text("One. Two.\r\nThree. Four.\n"),
                         "One.\r\nTwo.\r\nThree.\nFour.\n")

    def test_no_trailing_newline(self):
        self.assertEqual(spl.fix_text("One. Two."), "One.\nTwo.")
        self.assertEqual(spl.fix_text("x\r\nOne. Two."), "x\r\nOne.\r\nTwo.")

    def test_trailing_whitespace_kept_on_last_piece(self):
        self.assertEqual(spl.fix_text("One. Two. \n"), "One.\nTwo. \n")

    def test_bom(self):
        self.assertEqual(spl.fix_text("\ufeff+++\nt = 1\n+++\nOne. Two.\n"),
                         "\ufeff+++\nt = 1\n+++\nOne.\nTwo.\n")

    def test_clean_text_unchanged(self):
        text = "+++\ntitle = \"x\"\n+++\n\nOne.\nTwo.\n"
        self.assertIs(spl.fix_text(text), text)

    def test_example_post_is_clean(self):
        path = os.path.join(REPO, "content", "blog", "example-post.md.example")
        if not os.path.exists(path):
            self.skipTest("example post not found")
        with open(path, encoding="utf-8") as f:
            self.assertEqual(spl.check_text(f.read()), [])


class RealContent(Base):
    """Run the fixer over every Markdown file under content/, in memory."""

    def test_fix_only_moves_whitespace(self):
        root = os.path.join(REPO, "content")
        if not os.path.isdir(root):
            self.skipTest("content/ not found")
        files, _ = spl._collect([root])
        self.assertTrue(files)
        for path in files:
            with open(path, encoding="utf-8", newline="") as f:
                before = f.read()
            after = spl.fix_text(before)
            with self.subTest(path=path):
                # Every change is whitespace, plus ">" repeated on quote lines.
                a = re.sub(r"\s+", "", before)
                b = re.sub(r"\s+", "", after)
                self.assertTrue(_only_inserts(a, b, ">"), "non-whitespace change")
                self.assertEqual(spl.fix_text(after), after)
                self.assertEqual(spl.check_text(after), [])


def _only_inserts(a, b, allowed):
    """True if b is a with only characters from allowed inserted."""
    i = 0
    for ch in b:
        if i < len(a) and ch == a[i]:
            i += 1
        elif ch not in allowed:
            return False
    return i == len(a)


class CommandLine(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)

    def write(self, rel, text):
        path = os.path.join(self.dir, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        return path

    def run_main(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = spl.main(list(args))
            except SystemExit as e:
                code = e.code
        return code, out.getvalue(), err.getvalue()

    def test_clean_exits_zero(self):
        self.write("a.md", "One.\nTwo.\n")
        code, out, _ = self.run_main(self.dir)
        self.assertEqual((code, out), (0, ""))

    def test_violation_exits_one(self):
        path = self.write("post/index.md", "+++\n+++\nOne. Two. Three.\n")
        code, out, _ = self.run_main(self.dir)
        self.assertEqual(code, 1)
        self.assertTrue(out.startswith("%s:3:6: 3 sentences on one line: " % path), out)

    def test_walks_only_markdown(self):
        self.write("a.txt", "One. Two.\n")
        self.write("b.md.example", "One. Two.\n")
        self.assertEqual(self.run_main(self.dir)[0], 0)

    def test_explicit_file_of_any_name(self):
        path = self.write("a.txt", "One. Two.\n")
        self.assertEqual(self.run_main(path)[0], 1)

    def test_missing_path_exits_two(self):
        code, _, err = self.run_main(os.path.join(self.dir, "nope"))
        self.assertEqual(code, 2)
        self.assertIn("no such file", err)

    def test_bad_option_exits_two(self):
        self.assertEqual(self.run_main("--nope")[0], 2)

    def test_default_path(self):
        self.write("content/blog/a.md", "One. Two.\n")
        cwd = os.getcwd()
        os.chdir(self.dir)
        self.addCleanup(os.chdir, cwd)
        code, out, _ = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn(os.path.join("content", "blog", "a.md") + ":1:6:", out)

    def test_github_annotations(self):
        path = self.write("a,b.md", "One. Two.\n")
        code, out, _ = self.run_main("--github", path)
        self.assertEqual(code, 1)
        expected = "::warning file=%s,line=1,col=6,title=One sentence per line::" % (
            path.replace(":", "%3A").replace(",", "%2C"))
        self.assertTrue(out.startswith(expected), out)
        self.assertIn("2 sentences on one line", out)

    def test_fix_rewrites_in_place(self):
        path = self.write("a.md", "One. Two.\r\n")
        other = self.write("b.md", "Clean.\n")
        mtime = os.path.getmtime(other)
        code, out, err = self.run_main("--fix", self.dir)
        self.assertEqual((code, out), (0, ""))
        self.assertIn("fixed 1 lines in 1 of 2 files", err)
        with open(path, encoding="utf-8", newline="") as f:
            self.assertEqual(f.read(), "One.\r\nTwo.\r\n")
        self.assertEqual(os.path.getmtime(other), mtime)
        self.assertEqual(self.run_main(self.dir)[0], 0)

    def test_undecodable_file_exits_two(self):
        path = os.path.join(self.dir, "bad.md")
        with open(path, "wb") as f:
            f.write(b"\xff\xfe One. Two.\n")
        self.assertEqual(self.run_main(path)[0], 2)


if __name__ == "__main__":
    unittest.main()
