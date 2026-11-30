#!/bin/bash
# See README for usage.
# Gathers the command and topic docs from the repos listed in
# build/doc-sources.toml, checked out under the directory given as the first
# argument (default: the parent directory of this repo), and creates the stub
# files that tell Zola to build a page for each command and topic.

cd "$(dirname "$0")/.." || exit 1

sources_arg=${1:-..}
if [ ! -d "$sources_arg" ]; then
    echo "The sources directory '$sources_arg' must exist and be a valid path"
    exit 1
fi
sources=$(cd "$sources_arg" && pwd -P)
# Links are relative when the argument is, so that they also work where the
# workspace is mounted elsewhere (zola-deploy-action runs in a container). All
# links are one directory deep.
case "$sources_arg" in
    /*) link_prefix=${sources_arg%/} ;;
    *) link_prefix=../${sources_arg%/} ;;
esac

# ln -s for a file under $sources, from a link one directory deep.
link_source() { # <file> <link>
    ln -s "$link_prefix/${1#"$sources"/}" "$2"
}

# check for old style /docs/topics
if [ -e "content/docs/topics" ]; then
    echo "Documentation topic files have moved. Delete content/docs/topics before proceeding."
    exit 1
fi

# The registry: one line per repo, in menu order. doc-sources.py checks that
# there is exactly one core and one fallback repo. Arrays rather than an
# associative array, for the bash 3.2 that ships with macOS.
registry=$(python3 build/doc-sources.py) || exit 1
names=(); repositories=(); branches=(); paths=()
core=""; fallback=""
while IFS=$'\t' read -r name repository branch path role; do
    i=${#names[@]}
    names[i]=$name; repositories[i]=$repository; branches[i]=$branch; paths[i]=$path
    case "$role" in
        core) core=$i ;;
        fallback) fallback=$i ;;
    esac
    if [ ! -d "$sources/$path" ]; then
        echo "$name must be checked out at $sources/$path (see build/checkout-doc-sources.sh)"
        exit 1
    fi
done <<< "$registry"

duplicates=0

# claim <build dir> <file> <repo index> <path in repo>
# Links the file into the build directory, unless a repo processed earlier
# already provides that name: the fallback repo then loses silently, any other
# repo is a duplicate. Sets `claimed` for the caller.
claim() {
    local target="$1/${2##*/}"
    claimed=0
    if [ -e "$target" ] || [ -L "$target" ]; then
        if [ "$3" != "$fallback" ]; then
            local first
            first=$(readlink "$target") && first=${first#"$link_prefix"/} || first=$target
            echo "Duplicate: ${2##*/} is provided by both $first and ${2#"$sources"/}"
            duplicates=1
        fi
        return
    fi
    link_source "$2" "$target"
    claimed=1
}

# Front matter lines that record where a page's source is, for the edit link.
source_extra() {
    printf '[extra]\nsource_repository = "%s"\nsource_branch = "%s"\nsource_path = "%s"\n' \
        "${repositories[$1]}" "${branches[$1]}" "$2"
}

# Code repos first, then the fallback.
order=()
for i in "${!names[@]}"; do [ "$i" = "$fallback" ] || order+=("$i"); done
order+=("$fallback")

docs_dir() { # <repo index> <commands|topics>
    if [ "$1" = "$fallback" ]; then echo "$2"; else echo "docs/$2"; fi
}

### Topics

rm -rf build-topics
mkdir build-topics

write_topic_stub() { # <topic> <repo index> <path in repo>
    local stub="./content/topics/$1.md"
    if [ -f "./build/custom-frontmatter/topics/$1.toml" ]; then
        {
            echo "+++"
            cat "./build/custom-frontmatter/topics/$1.toml"
            source_extra "$2" "$3"
            echo "+++"
        } > "$stub"
    else
        cat << EOF > "$stub"
+++
# This is a generated stub file.
# To edit the content see $3 in the '${names[$2]}' repo
aliases = ["/docs/topics/$1/"]
$(source_extra "$2" "$3")
+++
EOF
    fi
}

topic_from() { # <file> <repo index> <path in repo>
    local base=${1##*/}
    claim build-topics "$1" "$2"
    if [ "$claimed" = 1 ] && [ "${base%.md}" != "$base" ] && [ "$base" != "index.md" ]; then
        write_topic_stub "${base%.md}" "$2" "$3"
    fi
}

# The module API reference is generated from the core repo's src/module.c.
# It needs Ruby >= 2.3, and the core repo's git tags for "Available since".
generate_api_ref() {
    local valkey="$sources/${paths[$core]}"
    if ! [ -f "$valkey/utils/generate-module-api-doc.rb" ]; then
        echo "Warning: $valkey/utils/generate-module-api-doc.rb not found: modules-api-ref.md is not generated, the fallback repo's copy is used if it has one."
        return 1
    fi
    if ! ruby -e 'exit(Gem::Version.new(RUBY_VERSION) >= Gem::Version.new("2.3"))' 2>/dev/null; then
        echo "Warning: Ruby >= 2.3 not found: modules-api-ref.md is not generated, the fallback repo's copy is used if it has one."
        return 1
    fi
    if ! (cd "$valkey" && ruby utils/generate-module-api-doc.rb) > build-topics/modules-api-ref.md; then
        echo "Warning: utils/generate-module-api-doc.rb failed: the fallback repo's modules-api-ref.md is used if it has one."
        rm -f build-topics/modules-api-ref.md
        return 1
    fi
    echo "Generated modules-api-ref.md from ${names[$core]} src/module.c."
}

for i in "${order[@]}"; do
    if [ "$i" = "$fallback" ] && [ ! -e build-topics/modules-api-ref.md ] && generate_api_ref; then
        write_topic_stub modules-api-ref "$core" src/module.c
    fi
    dir=$(docs_dir "$i" topics)
    for fname in "$sources/${paths[$i]}/$dir"/*; do
        [ -f "$fname" ] && topic_from "$fname" "$i" "$dir/${fname##*/}"
    done
done

echo "Topic stub files created at content/topics."

for fname in build-topics/*; do
    case "$(tr '[:upper:]' '[:lower:]' <<< "$fname")" in
        *.png|*.jpg|*.jpeg|*.gif) cp "$fname" ./content/topics/ ;;
    esac
done
echo "Copied images to topics directory."

### Commands

# Uppercase aliases (/commands/GET/) collide with the lowercase pages
# (/commands/get/) on case-insensitive filesystems (macOS default). Since
# Zola 0.23, `zola build` may then write the alias redirect over the real
# page, so skip the aliases there. Override with VALKEY_COMMAND_ALIASES=1
# (always generate) or VALKEY_COMMAND_ALIASES=0 (never generate).
if [ -n "$VALKEY_COMMAND_ALIASES" ]; then
    with_aliases=$VALKEY_COMMAND_ALIASES
else
    probe=$(mktemp ./.case-probe-XXXXXX)
    if [ -e "$(tr '[:lower:]' '[:upper:]' <<< "$probe")" ]; then
        with_aliases=0
        echo "Case-insensitive filesystem detected: skipping uppercase command aliases."
    else
        with_aliases=1
    fi
    rm -f "$probe"
fi

# The command metadata (src/commands/*.json) of every repo but the fallback.
rm -rf build-command-json
mkdir build-command-json
for i in "${order[@]}"; do
    [ "$i" = "$fallback" ] && continue
    for fname in "$sources/${paths[$i]}/src/commands"/*.json; do
        [ -f "$fname" ] && claim build-command-json "$fname" "$i"
    done
done

# The documentation menu needs each command's full name, container and group.
# They're written to the stub files below (using jq), so that the templates
# don't have to load every command's JSON file on every page. Without jq, the
# templates read the JSON files instead, which makes the build slower.
if command -v jq >/dev/null; then
    have_jq=1
else
    have_jq=0
    echo "jq not found: the site will build correctly, but more slowly."
fi

write_command_stub() { # <command> <repo index> <path in repo>
    local command=$1 command_upper metadata_path="" json_file="" menu_fields="" j
    command_upper=$(awk '{ print toupper($0) }' <<< "$command")
    for j in "${order[@]}"; do
        if [ "$j" != "$fallback" ] && [ -f "$sources/${paths[$j]}/src/commands/$command.json" ]; then
            metadata_path="src/commands/$command.json in the '${names[$j]}' repo"
            json_file="build-command-json/$command.json"
            break
        fi
    done
    # TOML lines with the command's name, container and group, for the menu.
    if [ "$have_jq" = 1 ] && [ -n "$json_file" ]; then
        menu_fields=$(jq -r 'to_entries[0]
            | ((.value.container // "") | ascii_upcase) as $c
            | "command_name = \((($c + " " + .key) | ltrimstr(" ") | ascii_upcase) | @json)",
              "command_container = \($c | @json)",
              "command_group = \((.value.group // "") | @json)"' "$json_file")
    fi
    if [ "$with_aliases" = 1 ]; then
        aliases_line="aliases = [\"/commands/$command_upper/\"]"
    else
        aliases_line="# Uppercase alias skipped, see build/init-docs.sh"
    fi
    cat << EOF > "./content/commands/$command.md"
+++
# This is a generated stub file.
# To edit the command description see $3 in the '${names[$2]}' repo
# The command metadata is generated from $metadata_path
$aliases_line
$(source_extra "$2" "$3")
$menu_fields
+++
EOF
}

rm -rf build-command-docs
mkdir build-command-docs
for i in "${order[@]}"; do
    dir=$(docs_dir "$i" commands)
    for fname in "$sources/${paths[$i]}/$dir"/*.md; do
        [ -f "$fname" ] || continue
        claim build-command-docs "$fname" "$i"
        base=${fname##*/}
        if [ "$claimed" = 1 ] && [ "$base" != "index.md" ]; then
            write_command_stub "${base%.md}" "$i" "$dir/$base"
        fi
    done
done

echo "Command stub files created."

if [ "$duplicates" = 1 ]; then
    echo "Each command and topic must come from one repo. Remove the duplicates above."
    exit 1
fi

### Menu and data files

# link <link> <candidates...>: links to the first candidate that exists.
link_first() {
    local link=$1 f
    shift
    rm -f "$link"
    for f in "$@"; do
        if [ -f "$f" ]; then
            link_source "$f" "$link"
            echo "Linked $link to ${f#"$sources"/}"
            return
        fi
    done
}

fallback_dir="$sources/${paths[$fallback]}"
core_dir="$sources/${paths[$core]}"

rm -rf build-nav
mkdir build-nav
link_first build-nav/nav.yml "$core_dir/docs/nav.yml" "$fallback_dir/nav.yml"
for i in "${!names[@]}"; do
    if [ "$i" != "$core" ] && [ "$i" != "$fallback" ]; then
        link_first "build-nav/${names[$i]}.yml" "$sources/${paths[$i]}/docs/nav.yml" "$fallback_dir/modules-nav/${names[$i]}.yml"
    fi
done
# The fallback's own menu: its menu files that no source is named after.
rm -f "build-nav/${names[$fallback]}.yml"
for f in "$fallback_dir"/modules-nav/*.yml; do
    [ -f "$f" ] && [ ! -e "build-nav/$(basename "$f")" ] || continue
    { cat "$f"; echo; } >> "build-nav/${names[$fallback]}.yml"
    echo "Added ${f#"$sources"/} to build-nav/${names[$fallback]}.yml"
done

link_first _data/groups.json "$core_dir/docs/groups.json" "$fallback_dir/groups.json"
for datafile in modules.json resp2_replies.json resp3_replies.json; do
    link_first "_data/$datafile" "$fallback_dir/$datafile"
done
