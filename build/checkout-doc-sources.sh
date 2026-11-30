#!/bin/bash
# See README for usage.
# Clones every repo in build/doc-sources.csv into the directory given as the
# first argument (default: the parent directory of this repo). Repos that are
# already there are left alone.
set -e

registry="$(cd "$(dirname "$0")" && pwd)/doc-sources.csv"
cd "${1:-$(dirname "$0")/../..}"

tail -n +2 "$registry" | while IFS=, read -r name repository branch path role; do
    [ -n "$name" ] || continue
    if [ -e "$path" ]; then
        echo "$name: $path exists, skipped"
        continue
    fi
    git clone --quiet --depth 1 --branch "$branch" "https://github.com/$repository.git" "$path"
    echo "$name: cloned $repository $branch into $path"
done
