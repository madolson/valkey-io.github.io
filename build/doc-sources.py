#!/usr/bin/env python3
# Checks build/doc-sources.toml (or the file given as the first argument) and
# prints one tab-separated line per source, in file order:
#   name repository branch path role
# Used by build/checkout-doc-sources.sh and build/init-docs.sh.
import sys

if sys.version_info < (3, 11):
    sys.exit("build/doc-sources.py needs Python 3.11 or later (for tomllib), found %d.%d"
             % sys.version_info[:2])

import os
import tomllib

KEYS = ["name", "repository", "branch", "path", "role"]
ROLES = ["core", "module", "fallback", "other"]

path = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(os.path.abspath(__file__)), "doc-sources.toml")


def fail(message):
    sys.exit("%s: %s" % (path, message))


try:
    with open(path, "rb") as f:
        sources = tomllib.load(f).get("source", [])
except (OSError, tomllib.TOMLDecodeError) as e:
    fail(e)

if not isinstance(sources, list) or not all(isinstance(s, dict) for s in sources):
    fail("'source' must be an array of tables ([[source]])")

for n, source in enumerate(sources, 1):
    for key in KEYS:
        value = source.get(key)
        if not isinstance(value, str) or not value or any(c in value for c in "\t\n"):
            fail("source %d (%s) needs '%s', a non-empty string on one line"
                 % (n, source.get("name", "no name"), key))
    if source["role"] not in ROLES:
        fail("source %d (%s) has role '%s', must be one of %s"
             % (n, source["name"], source["role"], ", ".join(ROLES)))

for role in ["core", "fallback"]:
    found = [s["name"] for s in sources if s["role"] == role]
    if len(found) != 1:
        fail("needs exactly one source with role '%s', found %d%s"
             % (role, len(found), " (%s)" % ", ".join(found) if found else ""))

for source in sources:
    print("\t".join(source[key] for key in KEYS))
