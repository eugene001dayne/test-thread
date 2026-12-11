# Releasing

Both packages are published by GitHub Actions with no stored passwords or tokens: PyPI and npm
each trust the workflow itself ("trusted publishing").

## One-time setup

**PyPI (Python package)**
1. On pypi.org open the `testthread` project, then **Settings → Publishing**, and add a GitHub publisher:
   owner `eugene001dayne`, repository `test-thread`, workflow `publish.yml`, environment `pypi`.
2. On GitHub open **Settings → Environments** and create `pypi`, with yourself as a required reviewer,
   so a release waits for your click.

**npm (JavaScript client)**
3. On npmjs.com open the `testthread` package, then **Settings → Trusted Publisher → GitHub Actions**:
   user `eugene001dayne`, repository `test-thread`, workflow `publish-npm.yml`, environment `npm`.
4. On GitHub create a second environment named `npm`, again with yourself as a required reviewer.

## Each release

1. Change `__version__` in `testthread/__init__.py` and `version` in `testthread-js/package.json`
   (a test checks that they match), and add a section to `CHANGELOG.md`.
2. Merge that to `main` once CI is green.
3. On GitHub: **Releases → Draft a new release**, create the tag `v<version>` (for example `v0.13.0`),
   paste the changelog section, and publish.
4. Two workflows start: **Publish to PyPI** and **Publish to npm**. Each checks the tag against the
   version and tests the package, then waits for your **Approve** click before uploading.
   Watch them in the **Actions** tab.

A version can never be uploaded twice, to PyPI or to npm, so a mistake means a new version number.

The npm workflow can also be started by hand (**Actions → Publish to npm → Run workflow**), which is
how a version is published when its GitHub Release already exists.
