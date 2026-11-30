# Valkey.io website

This repo contains the source for the valkey.io website (build scripts, template, blog posts, stylesheets, etc.).
The build integrates the command and topic docs from [`valkey-io/valkey`](https://github.com/valkey-io/valkey) and the module repos, with [`valkey-io/valkey-doc`](https://github.com/valkey-io/valkey-doc) as the fallback (see [Building additional content](#building-additional-content) below).

## Contributing

We welcome contributions! Please see our [CONTRIBUTING](CONTRIBUTING.md) page to learn more about how to contribute to the website.

## Security

If you discover potential security issues, see the reporting instructions on our [CONTRIBUTING](CONTRIBUTING.md#security-issue-notifications) page for more information.

## Build Locally

This site is built with [Zola](https://www.getzola.org/) 0.23.

Follow these steps to build the site locally:

1. [Install Zola](https://www.getzola.org/documentation/getting-started/installation/).
2. Switch to the directory with your fork of this repo.
3. Run `zola serve`

Open your browser to `http://127.0.0.1:1111/`

Zola will automatically rebuild on changes to the template or any content stored in this repo.
Changes to external content (command reference, documentation topics) require a restart of the Zola server process (`ctrl-c` then `zola serve` again, a browser refresh may also be needed).

### Checking catalog entries

The clients and integrations entries in `_data/libraries/` are checked by `build/validate-libraries.py`, against the rules in `_data/libraries/schema.json` and the SPDX license list.
CI runs it on pull requests that change the catalog and before every deploy.
To run it locally with [uv](https://docs.astral.sh/uv/), which installs the dependencies pinned in the script's `# /// script` header:

```shell
./build/validate-libraries.py
```

Without uv, install the dependencies listed in that header yourself, then run `python3 build/validate-libraries.py` with the Python version the header requires.

The script downloads the SPDX license list, so it needs network access.

## Building additional content

**By default, the site will build without documentation topics or the command reference.**
The command and topic pages live next to the code: valkey's in [`valkey-io/valkey`](https://github.com/valkey-io/valkey), each module's in its own repo.
[`valkey-io/valkey-doc`](https://github.com/valkey-io/valkey-doc) is the fallback: it holds the pages that haven't moved yet and the pages that live there, such as the Valkey Bundle page, and `modules.json`.
The clients and integrations pages (`/clients/`, `/integrations/`) are built from `_data/libraries/` in this repo, so they need no other repo.

To build the site with the docs, check out the repos listed in `build/doc-sources.toml` next to this repo, then gather their docs (the scripts need Python 3.11 or later to read the TOML file):

```shell
# Clones the repos that aren't there yet (shallow, so it's quick).
./build/checkout-doc-sources.sh ..
# Run again when you add or remove a command or topic, or change a command's group or container.
./build/init-docs.sh ..
```

Then restart `zola serve`.
`init-docs.sh` links the docs into `build-*` directories and writes a stub file in `content/commands/` or `content/topics/` for each page; all of them are ignored by git.
Edit the pages in their own repos; every page links to its source with "Update this Page on GitHub!".
The script uses [jq](https://jqlang.org/), if installed, to store each command's group and container for the documentation menu; without it the site still builds, but more slowly.

### Where the docs come from

Each repo in `build/doc-sources.toml` can provide:

| File | Page |
|---|---|
| `docs/commands/<name>.md` | `/commands/<name>/`, with the metadata from `src/commands/<name>.json` |
| `docs/topics/<name>.md`, and images next to it | `/topics/<name>/` |
| `docs/nav.yml` | Its entries in the documentation menu |
| `docs/groups.json` (core repo only) | The command groups |

`src/commands/<name>.json` is the command's metadata (arguments, complexity, history); it gets a page only if some repo has `docs/commands/<name>.md`.
The fallback repo (valkey-doc) has the same files without the `docs/` prefix, its menu files in `nav.yml` and `modules-nav/<repo>.yml`.
A code repo's file wins over the fallback's copy with the same name.
If two code repos provide the same command, topic, image or command JSON, `init-docs.sh` lists both paths and fails, so a URL can't silently change source.
The menu merges the core repo's `nav.yml` with the other repos' menu files, in the order of `build/doc-sources.toml`, then the fallback's menu files that no repo is named after.

`/topics/modules-api-ref/` is generated from valkey's `src/module.c` with `utils/generate-module-api-doc.rb`, which needs Ruby 2.3 or later and valkey's release tags (`checkout-doc-sources.sh` fetches them).
Without Ruby, the fallback's copy is used if it has one.

### Adding a repo

Add a `[[source]]` table to `build/doc-sources.toml`; nothing else in this repo needs to change.

```toml
[[source]]
name = "valkey-bloom"
repository = "valkey-io/valkey-bloom"
branch = "unstable"
path = "valkey-bloom"
role = "module"
```

- `name`: the repo's name in the menu data and the stub comments, and the name of its fallback menu file (`modules-nav/<name>.yml`).
- `repository` and `branch`: what CI checks out, and where "Update this Page on GitHub!" points. To build against a fork's branch, change these two.
- `path`: the checkout directory, relative to the directory that holds this repo.
- `role`: `core` (valkey: the core menu and `groups.json`), `fallback` (valkey-doc), or `module` (its menu entries get a "module" label).

### Checking links

Pull requests and deploys check the built site for links to missing pages or `#anchors`, and for doc links that weren't converted to site URLs.
To run the checks locally (needs [lychee](https://lychee.cli.rs/) and jq), set up the topics and commands as above, then:

```shell
zola build
build/broken-links.sh public
build/unconverted-doc-links.sh public
```

## License

This project is licensed under the BSD-3-Clause License.
