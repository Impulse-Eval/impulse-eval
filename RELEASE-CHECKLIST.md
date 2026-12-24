<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- SPDX-FileCopyrightText: 2026 VITAF Technologies -->
# Release checklist (impulse-evals on PyPI)

For the maintainer. Nothing here has been run against PyPI or TestPyPI: the build and `twine check` were run locally only (see "Verified" at the end). Run every command from the root of a clean clone, on the commit you want to release.

## 1. Before the release

- [ ] `git status` is clean and you are on the release commit (`main`, after the merge).
- [ ] The version in `pyproject.toml` (`[project] version`) is the one you want, and `docs/changelog.md` has a section for it (move the "Unreleased" entries under the new version and date). The version is never bumped by the build.
- [ ] The version: `pyproject.toml` still says `0.1.0`, and `0.1.0` has never been uploaded, so it can be the first release. If you prefer a new number (for example `0.2.0` for this feature set), change `[project] version` and the version in the docs that name it ("Impulse Evals 0.1.0" in `skills/impulse-evals/SKILL.md`, the README "Status" section), then run `python scripts/build_skill_reference.py`.
- [ ] `README.md` renders on PyPI: PyPI shows the README as the project page, where **relative links** (`docs/...`, `ROADMAP.md`, `LICENSE`) do not resolve. Before the upload, either accept broken links on PyPI, or make every relative link absolute: replace `](docs/` with `](https://github.com/Impulse-Eval/impulse-eval/blob/main/docs/`, and `](ROADMAP.md)`, `](CONTRIBUTING.md)`, `](CONTRIBUTORS.md)`, `](SECURITY.md)`, `](CODE_OF_CONDUCT.md)`, `](LICENSE)`, `](NOTICE)` and `](LICENSING.md)` with `](https://github.com/Impulse-Eval/impulse-eval/blob/main/<same file>)`. GitHub renders absolute links the same way. `tests/test_docs_examples.py` (`test_readme_links_every_docs_page_and_licensing` and the link checks) resolves README links as local files, so it needs the matching change in the same commit.
- [ ] Package metadata: `pyproject.toml` has no `authors` or `maintainers`, so PyPI shows none. Add a name or organisation (and a contact address) if you want one.
- [ ] The full test suite passes on Python 3.11, 3.12, 3.13 and 3.14 (the CI matrix; locally at least 3.11, 3.12 and 3.14): `python -m pytest -q`.
- [ ] `impulse run examples/config.yaml --dry-run` and `impulse run examples/quickstart/config.yaml --dry-run` both exit 0 in a new virtual environment.
- [ ] `python scripts/build_skill_reference.py` leaves no change (`git status` stays clean).
- [ ] A secret scan of the working tree finds nothing (for example `gitleaks detect --source . --no-git`).
- [ ] The name `impulse-evals` is still free on PyPI (https://pypi.org/project/impulse-evals/ shows "Not Found"), or it is already yours.
- [ ] You have accounts on https://test.pypi.org and https://pypi.org with two-factor authentication, and an API token for each (scope it to the project after the first upload). Keep tokens out of files in the repository.

## 2. Build and check

A new virtual environment just for the release tools keeps them out of your project environment.

PowerShell (Windows):

```powershell
py -m venv .venv-release
.venv-release\Scripts\Activate.ps1
python -m pip install --upgrade pip build twine
if (Test-Path dist) { Remove-Item -Recurse -Force dist }
python -m build
python -m twine check --strict dist/*
```

bash (Linux, macOS):

```bash
python3 -m venv .venv-release
source .venv-release/bin/activate
python -m pip install --upgrade pip build twine
rm -rf dist
python -m build
python -m twine check --strict dist/*
```

Expected: `Successfully built impulse_evals-<version>.tar.gz and impulse_evals-<version>-py3-none-any.whl`, then `PASSED` for both files. `dist/`, `build/` and `.venv-release/` are git-ignored.

Optional look inside: `python -m tarfile -l dist/impulse_evals-<version>.tar.gz` must not list `PROGRESS*.md`, `FEATURE-AUDIT*.md`, `changes/` or this file; `tests/test_packaging.py` checks the same.

## 3. Upload to TestPyPI first

Twine asks for the username and password: the username is `__token__` and the password is the TestPyPI token (starting `pypi-`). You can also set them for one terminal only (PowerShell: `$env:TWINE_USERNAME = "__token__"; $env:TWINE_PASSWORD = "<token>"`; bash: `export TWINE_USERNAME=__token__ TWINE_PASSWORD=<token>`).

```bash
python -m twine upload --repository testpypi dist/*
```

Then install it in another new virtual environment and try it (dependencies come from the real PyPI):

PowerShell:

```powershell
py -m venv .venv-testpypi
.venv-testpypi\Scripts\Activate.ps1
python -m pip install --index-url https://test.pypi.org/simple/ --extra-index-url https://pypi.org/simple/ "impulse-evals==<version>"
impulse --help
impulse doctor
```

bash:

```bash
python3 -m venv .venv-testpypi
source .venv-testpypi/bin/activate
python -m pip install --index-url https://test.pypi.org/simple/ --extra-index-url https://pypi.org/simple/ "impulse-evals==<version>"
impulse --help
impulse doctor
```

Check the project page at https://test.pypi.org/project/impulse-evals/ (README, links, classifiers). A version number can be uploaded only once, to TestPyPI and to PyPI alike: to fix something, change the version (for example `0.1.0rc2`) and build again.

## 4. Upload to PyPI

Same files, same command without `--repository` (username `__token__`, password the PyPI token):

```bash
python -m twine upload dist/*
```

Then, in a new virtual environment: `pip install impulse-evals==<version>`, `impulse --help`, and `impulse run examples/quickstart/config.yaml --dry-run` from a clone.

## 5. After the release

- [ ] Tag the release commit and push the tag: `git tag -a v<version> -m "impulse-evals <version>"` then `git push origin v<version>`.
- [ ] Create the GitHub release from the tag with the changelog section as notes.
- [ ] The GitHub Action installs the copy at the ref users pin unless they set `version:`; update the docs examples that show a `version:` or `@v...` ref (docs/ci-and-pytest.md, docs/ci-integration.md) to the new number.
- [ ] Optional: replace the API token with PyPI "Trusted Publishing" from GitHub Actions (https://docs.pypi.org/trusted-publishers/), so no token is stored anywhere.

## Verified

On 2026-12-20 (Track S, Windows 11, Python 3.12, build 1.6.1, hatchling 1.33.0 and twine 7.0.0 in the project's own virtual environment): `python -m build` built the sdist and the wheel with no warning, and `python -m twine check --strict` passed both. Nothing was uploaded.

Final checks on the `integration` branch, 2026-12-20 (Windows 11):

- Full test suite: 5191 passed, 23 skipped on Python 3.11.16, 3.12.14 and 3.14.7 each (3.13 is covered by CI only).
- `impulse run examples/config.yaml --dry-run` (6 scenarios) and `impulse run examples/quickstart/config.yaml --dry-run` (2 scenarios) exit 0 on all three versions.
- `python -m build` then `python -m twine check --strict`: both files `PASSED`; the sdist (305 files) holds no planning file, `changes/`, this checklist, virtual environment or `.github`.
- Secret scan: `gitleaks` is not installed on the build machine, so `detect-secrets` 1.5.0 scanned every tracked file. All findings were checked by hand: deliberate fake keys in tests (redaction tests), environment variable names, placeholders such as `your-key`, and SHA-256 checksums of public model files. No real secret. Run `gitleaks detect --source . --no-git` yourself before the upload if you use it.
- Links: every relative link and anchor in README.md, ROADMAP.md, docs/ and the root Markdown files resolves, and every external URL added in this release answers HTTP 200 (API endpoint URLs inside code spans are not links).
- Not run: an upload of any kind, the GitHub Action on GitHub's runners, and any run with a real model.
