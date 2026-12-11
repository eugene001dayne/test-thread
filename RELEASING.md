# Releasing

One-time setup (already done if you have published before with this workflow):

1. On pypi.org open the `testthread` project, then **Settings → Publishing**, and add a GitHub publisher:
   owner `eugene001dayne`, repository `test-thread`, workflow `publish.yml`, environment `pypi`.
2. On GitHub open **Settings → Environments**, create an environment named `pypi`
   (optionally require yourself as a reviewer, so a release waits for your click).

Each release:

1. Change `__version__` in `testthread/__init__.py` and add a section to `CHANGELOG.md`.
2. Merge that to `main` once CI is green.
3. On GitHub: **Releases → Draft a new release**, create the tag `v<version>` (for example `v0.13.0`),
   paste the changelog section, and publish.
4. The `Publish to PyPI` workflow checks the tag against the version, tries the package in a clean
   environment, builds it, and uploads it. Watch it in the **Actions** tab.

A version can never be uploaded to PyPI twice, so a mistake means a new version number.
