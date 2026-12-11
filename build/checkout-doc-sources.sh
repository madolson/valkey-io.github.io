#!/bin/bash
# See README for usage.
# Clones every repo in build/doc-sources.toml into the directory given as the
# first argument (default: the parent directory of this repo). Repos that are
# already there are left alone.
set -e

registry=$(python3 "$(dirname "$0")/doc-sources.py")
cd "${1:-$(dirname "$0")/../..}"

while IFS=$'\t' read -r name repository branch path role; do
    if [ -e "$path" ]; then
        echo "$name: $path exists, skipped"
        continue
    fi
    git clone --quiet --depth 1 --branch "$branch" "https://github.com/$repository.git" "$path"
    # The core repo's release tags fill in "Available since" in the
    # generated module API reference. Each tag needs only its own commit.
    if [ "$role" = core ]; then
        git -C "$path" fetch --quiet --depth 1 origin '+refs/tags/*:refs/tags/*'
    fi
    echo "$name: cloned $repository $branch into $path"
done <<< "$registry"
