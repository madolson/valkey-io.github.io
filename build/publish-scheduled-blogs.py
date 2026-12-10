#!/usr/bin/env python3
"""Release blog posts whose publish date has arrived.

Scans `content/blog` for posts marked `draft = true` or `unlisted = true` (under
`[extra]`) in their TOML frontmatter. Once a post's `date` has arrived, the
`draft` key is removed so Zola will render it on the next build, and an unlisted
post has `unlisted` and `in_search_index = false` removed so it shows up in the
blog list, the feed, the sitemap and search.

Only the calendar date is compared, in UTC, so any time of day in `date` is
ignored. Frontmatter is edited with `tomlkit`,
which preserves the original formatting, comments, and line endings, so only the
`draft`, `unlisted` and `in_search_index` lines change.

Writes the released paths to $GITHUB_OUTPUT as `published`.
"""

import datetime
import os
import pathlib
import sys

import tomlkit

UTC = datetime.timezone.utc
FENCE = "+++"


def split_frontmatter(text):
    """Return (start, end) offsets of the TOML between the leading `+++` fences.

    Returns None when the file does not open with a frontmatter block.
    """
    if not text.lstrip().startswith(FENCE):
        return None

    start = text.index(FENCE) + len(FENCE)
    end = text.find(FENCE, start)
    if end == -1:
        return None
    return start, end


def publish_date(value):
    """Return the UTC calendar date a `date` value schedules, or None if unusable.

    TOML dates arrive as a date or datetime. A quoted value arrives as a string,
    so it is re-parsed as bare TOML to hold both forms to the same rules.

    Only the date is kept. The job runs once a day, so a post scheduled for
    today publishes on today's run whatever time of day it carries.
    """
    if isinstance(value, str):
        try:
            value = tomlkit.parse(f"date = {value.strip()}")["date"]
        except Exception:
            return None

    if isinstance(value, datetime.datetime):
        # An offset like +02:00 can land on a different UTC day.
        if value.tzinfo:
            value = value.astimezone(UTC)
        return value.date()
    if isinstance(value, datetime.date):
        return value
    return None


def main():
    today = datetime.datetime.now(UTC).date()
    root = pathlib.Path("content/blog")
    if not root.is_dir():
        sys.exit(f"{root} not found; run from the repository root")

    released = []
    for path in sorted(root.rglob("*.md")):
        if path.name == "_index.md":
            continue

        # newline="" keeps CRLF intact instead of translating it to LF.
        with open(path, "r", encoding="utf-8", newline="") as handle:
            text = handle.read()

        bounds = split_frontmatter(text)
        if bounds is None:
            continue
        start, end = bounds

        # Invalid TOML already fails `zola build`, so treat it as an error here
        # rather than skipping the file and publishing nothing.
        try:
            # A CRLF file leaves a lone trailing `\r` that the parser rejects.
            # Only strip the trailing one: a leading `\r` is half of the CRLF
            # that ends the opening fence line and must be kept.
            frontmatter = tomlkit.parse(text[start:end].rstrip("\r"))
        except Exception as error:
            sys.exit(f"{path}: invalid TOML frontmatter: {error}")

        # Reading the key directly only ever sees the top-level table, so a
        # `draft` inside [extra], a comment, or a string is never confused
        # for the real one. `unlisted` is read from [extra] only.
        draft = frontmatter.get("draft") is True
        extra = frontmatter.get("extra")
        unlisted = hasattr(extra, "get") and extra.get("unlisted") is True
        if not (draft or unlisted):
            continue

        if "date" not in frontmatter:
            sys.exit(f"{path}: scheduled post has no `date`, so it can never publish")

        scheduled = publish_date(frontmatter["date"])
        if scheduled is None:
            sys.exit(f"{path}: unrecognized `date` value {frontmatter['date']!r}")
        if scheduled > today:
            print(f"holding {path} until {scheduled:%Y-%m-%d}")
            continue

        if draft:
            del frontmatter["draft"]
        if unlisted:
            del extra["unlisted"]
            if frontmatter.get("in_search_index") is False:
                del frontmatter["in_search_index"]
        with open(path, "w", encoding="utf-8", newline="") as handle:
            handle.write(text[:start] + tomlkit.dumps(frontmatter) + text[end:])
        print(f"releasing {path} (dated {scheduled:%Y-%m-%d})")
        released.append(str(path))

    output = os.environ.get("GITHUB_OUTPUT")
    if output:
        with open(output, "a", encoding="utf-8") as handle:
            handle.write(f"count={len(released)}\n")
            handle.write("published<<EOF\n")
            for item in released:
                handle.write(f"{item}\n")
            handle.write("EOF\n")

    print(f"released {len(released)} post(s)")


if __name__ == "__main__":
    main()
