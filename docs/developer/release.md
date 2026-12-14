# Release Process

All builds and releases are automated via GitHub Actions. The process is:

1. Push a version tag → Actions checks CI is green on that commit → packs the Linux and macOS one-file builds, builds and signs the machine-wide MSI (installed and checked on a runner first) → creates a GitHub Release with every asset (+ checksums) attached. The full list is in [What a tag publishes](#what-a-tag-publishes).

There is **no manual version bump** — the exe's `--version` is stamped from the git tag at build time (see [Versioning](#versioning) below).

---

## Tagging a release

```bash
git tag v1.x.0
git push origin main --tags
```

The tag must start with `v` to trigger the release workflow. That's it — no file to edit or commit first.

---

## What the pipeline does

The release workflow (`.github/workflows/release.yml`) runs in this order:

```
push tag v*
    │
    ▼
┌──────────────┐
│ ci-green job │  CI (ci.yml) must be green on the tagged commit;
└──────┬───────┘  waits if it is still running (DSYNC-54)
       │ (must pass)
       ▼
┌────────────────────────────────────────┐
│  build-flet job                        │
│  uses: ./.github/workflows/flet-pack.yml│
│  reusable matrix: windows-latest /      │
│  ubuntu-22.04 / macos-latest            │
│  → one DistrictSync exe per OS          │
└──────────────────┬──────────────────────┘
                    ▼
          ┌──────────────────────┐
          │  publish-release job │
          │  softprops/action-gh-release
          │  attaches 3 binaries +
          │  SHA256SUMS.txt       │
          └──────────────────────┘
```

`build-flet` calls the reusable `.github/workflows/flet-pack.yml` workflow (the same workflow used for PR/dispatch smoke runs via `flet-verify.yml`). A release and a `workflow_dispatch` build all three OSes; a pull request builds only `ubuntu-22.04` (`linux_only`, DSYNC-56, to save Actions minutes). For each OS in the matrix it:

1. Checks out the repo.
2. Stamps `src/_version.py` from the tag (see [Versioning](#versioning)).
3. Installs Python 3.13 + `requirements.txt` + `requirements-dev.txt` (single source of pins — no inline `pip install`).
4. Runs `flet pack src/main.py --name DistrictSync` — one windowed, no-console, offline exe that packs **both** the Flet UI and the CLI (no-argv → UI; `--sis`/`--input`/`--output` → CLI).
5. Asserts the packed exe actually embeds the Flet client (offline guarantee) and smoke-tests the real exe (Windows/macOS directly, Linux under `xvfb-run`).
6. Uploads the binary as a build artifact (`DistrictSync-<matrix.os>`, retained 1 day). Only on a release: `release.yml` passes `upload: true`, while the PR caller `flet-verify.yml` builds and smokes without uploading (DSYNC-54, Actions storage quota).

`publish-release` waits for `build-flet` and `installer-msi` (the diagram leaves out the installer jobs; a failure in either publishes nothing). It does not assemble anything itself: the local action `.github/actions/release-assets` downloads the build artifacts, renames them to their published names, zips the Group Policy templates, writes `SHA256SUMS.txt`, checks `artifacts/` holds exactly the assets, and renders the notes to `release-notes.md` from the `release-notes.md` beside the action (the fixed downloads table). `publish-release` then creates the GitHub Release with that file as the body (`body_path`) plus auto-generated release notes. The asset list is in [What a tag publishes](#what-a-tag-publishes).

### What a tag publishes

| Asset | From | Notes |
|---|---|---|
| `DistrictSync.msi` | `installer-msi` (tag path), artifact `DistrictSync-windows-msi-signed` | The machine-wide installer (plan 0055 R1, DSYNC-103). ProductVersion `X.Y.Z.0`. Installed with `/qn` and checked on the runner before it is attached. Partner guide: [`it-deployment.md`](../partner/it-deployment.md). |
| `DistrictSync-GroupPolicy.zip` | `publish-release`, zipped from the tagged commit's `deploy/group-policy/` | Exactly `DistrictSync.admx` and `en-US/DistrictSync.adml`, the layout an administrator copies into `PolicyDefinitions`. |
| `DistrictSync-linux`, `DistrictSync-macos.dmg`, `DistrictSync-macos` | `build-flet` | Unsigned. |
| `SHA256SUMS.txt` | `publish-release` | One line per asset above. |

**Retired in v3.32.0** (DSYNC-104, DSYNC-105; plan 0055 R2 and R3): the per-user `DistrictSync-Setup.exe` (v3.30.0 to v3.31.1, job `installer-windows`) and the one-file `DistrictSync-windows.exe` (to v3.31.1, job `sign-windows`) are no longer built, signed or attached. Owner, 2026-12-10: keeping the one-file exe beside the installer means two Windows builds that drift. Copies already installed keep working, and the app code that serves them stays; older releases keep their assets, so a district can still fetch one by explicit tag. `build-flet` passes `windows_onefile: false` to `flet-pack.yml`, so a release builds Linux and macOS only; `flet-verify.yml`'s dispatch still packs and smokes the Windows one-file exe as a packaging check, and never uploads it.

The release notes say, for the MSI, that **automatic updates are not switched on yet**, and for the Group Policy zip that update checks are not live yet (the status note in `it-deployment.md`), and that the two older Windows downloads are retired. The assets and the notes are assembled by ONE local action, `.github/actions/release-assets` (the notes text is `release-notes.md` beside it), which the dry run below also runs. The asset names are pinned against `it-deployment.md` and the permalinks below by `tests/test_installer_workflow.py`.

**macOS publishes two assets** (plan 0045). `DistrictSync-macos.dmg` is the district-facing download: a disk image built on the macOS runner in `flet-pack.yml`, containing `DistrictSync.app` beside an `/Applications` symlink. It is built there rather than here because `upload-artifact` does not preserve POSIX mode bits — a bundle that travels as loose files arrives with a non-executable `Contents/MacOS/DistrictSync`. `DistrictSync-macos` is the bare onefile binary, kept for a headless Mac running the CLI; it is not a double-click artifact (extension-less and non-executable after a browser download, Finder opens it in a text editor — the bug plan 0045 fixed).

There are no separate per-platform PyInstaller jobs and no Streamlit build step — one `flet pack` invocation per OS produces the entire app.

**The private shared updater package (DSYNC-62, plan 0054 slice S3).** The installed build's updater is `myb_desktop_updater`, one package shared with the other myBlueprint Windows tool, in the private repository `myblueprint-spaces/myb-desktop-shared`. `ci.yml`'s `test` and `test-windows` jobs fetch it with a read-only deploy key held as the repository secret `MYB_DESKTOP_SHARED_DEPLOY_KEY`: check out that repository at the commit pinned in `scripts/updater_package.py`, compare the package folder's tree hash (path and content, line endings normalised, the value the shared repository's own CI prints) with the pin, and only then build the wheel (`SOURCE_DATE_EPOCH`, pinned `setuptools` and `wheel`) and `pip install --no-deps` it. The wheel's own SHA-256 is deliberately not the lock: the same source builds a different wheel on a Windows CRLF checkout, a Windows LF checkout and Linux (its one dependency, `cryptography`, is pinned in `requirements-updater.txt`). A fork or Dependabot pull request never receives the secret, so those steps and the package-dependent tests skip there (`pytest.importorskip`); on a push to main the key must exist and `DISTRICTSYNC_REQUIRE_UPDATER=1` makes a missing package fail the run, so a skipped proof never reads as a green one. The key is named in `ci.yml` only (the pack and release workflows do not use it until the slice that bundles the package into the one-folder build). **Raising the pin** is a ticketed change: take the new commit and the tree hash the shared repository's own CI prints, change `PINNED_COMMIT`, `PINNED_TREE_SHA256` and `PINNED_VERSION` together, read the package's changelog; Dependabot cannot do this for a private source. To work against the package locally, check out the shared repository at the pinned commit and run `python scripts/updater_package.py install --source <checkout>`; the commit and tree-hash checks apply.

**One-folder Windows build (DSYNC-60, plan 0054 slice S1) — a test build, not a release asset.** `flet-pack.yml` also has a `pack-windows-onedir` job, off unless a caller sets `windows_onedir`. It packs the same app one-folder (`flet pack -D`) with the Flet client copied inside the folder (`_internal/flet_view`); the frozen launcher points `FLET_VIEW_PATH` at it (`launcher.resolve_bundled_client`), so nothing is extracted into `~/.flet`. It is **unsigned and never published**: the folder is uploaded as the 1-day artifact `DistrictSync-windows-onedir` for a person to download and try. Only `flet-verify.yml` on a manual dispatch asks for it (tick `onedir_only` to skip the three-OS matrix and run just this job); `release.yml` does not, so a release neither runs nor depends on it. Its smoke proves the opposite of the one-file embed check: the window boots from the bundled client and `~/.flet` stays absent, with a negative twin that must fail when the bundled client is deleted. It is also the **installed flavour** (DSYNC-61, slice S2): the job stamps `src/_build_flavor.py` (`flavor = 'installed'`, git-ignored; no other job writes it, and an absent stamp means portable, `src/utils/build_flavor.py`), adds `velopack` and `src.update.startup` through `flet_pack_args.py windows --installed`, and asserts the folder carries the runtime. `src/main.py` calls `src.update.startup.run_velopack_startup()` after the three dispatch-first modes; it starts Velopack (apply-at-start off) only for the installed flavour running from a Velopack install (`Update.exe` beside `current\`), so the portable one-file exe never imports it. Its hidden imports come from `scripts/flet_pack_args.py`, kept in step with the one-file step above by `tests/test_flet_pack_onedir.py`. To try it: Actions, run `flet-verify` on the branch with `onedir_only`, download `DistrictSync-windows-onedir`, run `DistrictSync.exe`.

---

## Flet pack hidden imports

`flet-pack.yml` lists hidden imports explicitly (belt-and-braces alongside `registry.py`'s static imports of the transformers):

```
--hidden-import flet
--hidden-import flet_desktop
--hidden-import src.ui_flet.launcher
--hidden-import src.ui_flet.shell
--hidden-import src.ui_flet.nav
--hidden-import src.ui_flet.tokens
--hidden-import src.ui_flet.theme
--hidden-import tkinter
--hidden-import pandas
--hidden-import pydantic
--hidden-import pydantic_core
--hidden-import yaml
--hidden-import logging.config
--hidden-import src.etl.transformers.registry
--hidden-import src.etl.transformers.context
--hidden-import src.etl.transformers.base
--hidden-import src.etl.transformers.students
--hidden-import src.etl.transformers.staff
--hidden-import src.etl.transformers.family
--hidden-import src.etl.transformers.classes
--hidden-import src.etl.transformers.enrollments
--hidden-import src.etl.transformers.blended
--hidden-import src.etl.transformers.course_info
--hidden-import src.etl.transformers.student_courses
--hidden-import src.etl.transformers.student_attendance
--hidden-import src.config.app_config
--hidden-import src.config.loader
--hidden-import src.utils.paths
--hidden-import src.utils.validators
--hidden-import src.utils.logger
--hidden-import src.utils.version
--hidden-import src._version
--hidden-import src.scheduler.windows   # Windows runners only
--hidden-import src.scheduler.linux     # Linux/macOS runners; also always added
--hidden-import keyring.backends.Windows        # Windows
--hidden-import keyring.backends.macOS          # macOS
--hidden-import keyring.backends.SecretService  # Linux
--hidden-import keyring.backends.libsecret      # Linux only
```

Plus two `--pyinstaller-build-args` (passed through since `flet pack` has no native `--paths`/`--exclude-module`):

```
--pyinstaller-build-args="--paths" --pyinstaller-build-args="."
--pyinstaller-build-args="--exclude-module" --pyinstaller-build-args="streamlit"
--pyinstaller-build-args="--exclude-module" --pyinstaller-build-args="src.ui"
```

The `streamlit` / `src.ui` excludes are belt-and-braces — both were removed at CUT-1, so this just guarantees a stray transitive dependency can never re-bloat the exe with the dead UI stack.

If you add a new dependency that PyInstaller's static analysis misses, add a `--hidden-import` for it in `flet-pack.yml`.

---

## Bundled config files

```
--add-data "config;config"   (Windows — semicolon separator)
--add-data "config:config"   (Linux/macOS — colon separator)
```

The `config/mappings/` YAML files are embedded in the executable. Partners do not need a separate config directory. If a new district config YAML is added, it is included automatically on the next release.

---

## Versioning

There is **no version field to bump manually** — the git tag is the single source of truth for the released version.

`flet-pack.yml` stamps a small `src/_version.py` module immediately before packing:

```bash
if [ "$GITHUB_REF_TYPE" = "tag" ]; then
  echo "version = '${GITHUB_REF_NAME#v}'" > src/_version.py   # e.g. v1.4.0 -> '1.4.0'
else
  echo "version = 'dev'" > src/_version.py                    # PR / manual dispatch
fi
```

That file is bundled into the exe via `--hidden-import src._version` and is git-ignored — it only exists inside a build. At runtime, `app_version()` (`src/utils/version.py`) resolves the version in this order:

1. `src/_version.py` — present in any PyInstaller build; this is what a frozen exe reports.
2. `importlib.metadata.version("districtsync")` — an editable/`pip install` from a source checkout.
3. `"dev"` — an unbuilt, uninstalled source checkout (the fallback you'll see running from a plain clone).

```bash
DistrictSync.exe --version
# DistrictSync 1.4.0        (built from tag v1.4.0)

python -m src.main --version
# DistrictSync dev          (source checkout, not built)
```

**The installer's version (DSYNC-113).** `release.yml`'s installer jobs never spell the version themselves: `scripts/release_version.py` is the one derivation, and the same value is stamped into the app and passed to every `vpk pack --packVersion`. The mapping:

| | Tag `vX.Y.Z` | Rehearsal (manual dispatch, run `R`) |
|---|---|---|
| Package version (semver; stamped + `--packVersion`) | `X.Y.Z` | `0.0.R` |
| MSI ProductVersion (Velopack writes it) | `X.Y.Z.0` | `0.0.R.0` |
| What the app prints (`--version`) | `DistrictSync X.Y.Z` | `DistrictSync 0.0.R` |

A tag that is not exactly `vX.Y.Z` (no `-rc1`, no leading zeros) fails the installer build, and an MSI version is refused past the Windows Installer limits `255.255.65535`. After installing, `installer-msi` (tag and rehearsal) checks that the installed app's `--version`, its package version (`current\sq.version`) and the installed MSI's ProductVersion agree with the derived version. The MSI rehearsal packs ONE folder twice, so only one MSI can match the app's stamp: N+1 is the stamped `0.0.R` and N is `0.0.(R-1)`; after the N+1 upgrade the job checks the app, the package and the installed MSI's ProductVersion together. MSI N's app reports N+1's version by construction. **Rehearsals run from a branch** (dispatch Release from `main`): a dispatch from a tag would make `msi-versions` sign a throwaway MSI carrying a real release number, so it refuses ("the MSI rehearsal runs from a branch, not a tag") and `installer-msi` fails. Before DSYNC-113 the MSI rehearsal packed `0.R.0` and `0.R.1` while the app said `0.0.R`; the plan 0055 lab saw `DistrictSync 0.0.57` beside MSI `0.57.1.0`. `flet-pack.yml`'s one-file builds still stamp themselves (`dev` off a tag); they have no package version to agree with.

Use [semantic versioning](https://semver.org/) for the tag itself:

- **Patch** (`v1.0.1`) — bug fix, no behaviour change (no `contract_version` change)
- **Minor** (`v1.1.0`) — new feature, backward compatible (new district config, new CLI flag), or a `contract_version` MINOR bump (a row-set or row-value change; v3.27.0 shipped contract `2.10.0` this way — a bug fix that changes which rows are emitted is a minor tag, not a patch)
- **Major** (`v2.0.0`) — breaking change (output CSV schema change, renamed flags)

> **"Output CSV schema change" is judged against [`output-contract.md`](output-contract.md)** — the emitted column set, column order, per-entity encoding, filenames and delivery envelope. That document also names the re-confirmation trigger: a change to any of those requires fresh confirmation against the live SpacesEDU importer **before merge**, not before tag.

---

## Work tracking (Jira)

Work is tracked on the **DSYNC** Jira board (kanban: To Do → In Progress → In Review → Done). District and SIS onboarding is tracked separately on the Technical Onboarding board (`TO`); only product work lives in DSYNC.

- **What gets a ticket:** features, bugs, process or doc changes, and every release. Major themes are epics; do not ticket every small change.
- **Key convention:** put the key in the branch name, PR title and commit message, e.g. `DSYNC-123-sftp-timeout`. The PR template has a Jira field.
- **Status flow:** a ticket moves to In Progress when work starts, In Review when the PR opens and Done when the PR merges. **Done means merged, not released.** Jira automation makes the moves (branch created, PR opened, PR merged); nobody moves them by hand. GitHub for Jira is installed, so PRs, commits and builds show on the ticket. The rules and the agent ticket workflow are in [`jira-automation.md`](jira-automation.md).
- **Ticket body:** write the description in four parts, as the board's tickets already do: **Problem** (what is wrong, who it hurts, with counts where there are any), **Fix** (what changes), **Acceptance criteria** (what a reviewer can check, each pinned by a test where code is involved) and **Open questions** (non-blocking only). A fix that reverses an earlier decision names the DECISIONS entry it supersedes.
- **Move the ticket yourself:** until the PR-to-status automation exists (DSYNC-22), move the ticket to Done when its PR merges. A merged PR with a ticket still in To Do is a gap, not a state.
- **Cross-check the knowledge repo:** before a ticket decides that a column is Required or that a file gains or loses rows, check Product-Integration-Validation (`checklist.md`, `rules/`) for the rule that already covers it and cite its id in the ticket. The Advanced CSV Google Doc is outdated; [`output-contract.md`](output-contract.md) and that repo are the knowledge sources. If they disagree, say so in the ticket.
- **Fix versions:** each release tag `vX.Y.Z` has a matching Jira version `vX.Y.Z`. Tickets shipped in that release carry it as their fix version, so release notes are a Jira query. Mark the Jira version Released only when the GitHub Release is published with all artifacts and the MSI is signed. Districts install on their own schedule, so Released means available, not deployed to every district.
- **Releases are tickets too:** one release = one version = one release ticket (template in [Release ticket](#release-ticket)), cut from `main` after CI is green and the checklist below is done.
- **This repo holds no task list.** The board is the backlog; do not recreate one in `docs/ROADMAP.md`.

### Release ticket

Create a Task `Release vX.Y.Z` in DSYNC under the release epic, with Fix Version `vX.Y.Z`, and paste:

```
Release:        vX.Y.Z
Commit:         <sha>
Rollback tag:   <previous release tag>
Release notes:  <GitHub Release URL>
Platform:       <SpacesEDU/importer change this depends on, or "none">

Sign-off
[ ] CI green on the release commit (tests, 80% coverage gate)
[ ] qa-checklist.md pass on the installed MSI copy - run by <name> <date>
[ ] Output contract unchanged, or output-contract.md updated and importer owner informed
[ ] GitHub Release published: DistrictSync.msi + DistrictSync-GroupPolicy.zip + 3 Linux/macOS binaries + SHA256SUMS.txt; MSI signed
[ ] Jira version marked Released
```

### Rollback

The previous GitHub Release stays published and downloadable; never delete a release that districts may need to return to.

1. **Stop new downloads of the bad release:** edit the bad GitHub Release and mark it a pre-release (or delete it if it must not be installed). The `latest` download links then resolve to the previous release.
2. **Tell affected districts to reinstall the previous version:** download that release's MSI by explicit tag (`https://github.com/myblueprint-spaces/DistrictSync/releases/download/vX.Y.Z/DistrictSync.msi`), verify it against its `SHA256SUMS.txt`, uninstall the bad version (`msiexec /x`, which keeps the profile, the secret and the nightly) and install the previous one; the nightly runs the same `current\DistrictSync.exe` path. A district still on a one-file exe (v3.31.1 or earlier) fetches that release's `DistrictSync-windows.exe` the same way and replaces the executable **at the same path**. Settings, run history and credentials live in the profile and are not touched.
3. **Record it** on the release ticket (what was rolled back, why, which districts).

Not yet rehearsed: a first rollback drill is tracked on the board. Output-CSV schema changes are not rolled back by reinstalling; follow [`output-contract.md`](output-contract.md).

---

## Open actions

| Item | Owner | Ticket |
| --- | --- | --- |
| Rollback rehearsal | DistrictSync | DSYNC-20 |

**Platform changes.** DistrictSync is not on the Engineering Release Checklist (decision: no checklist line, DSYNC-21 closed). Instead the release owner confirms with Engineering that DistrictSync is notified before any change to the SpacesEDU importer that affects the output CSVs (see [`output-contract.md`](output-contract.md)).

---

## Checklist before tagging

- [ ] All tests pass locally: `python -m pytest tests/ -v`
- [ ] Coverage is still ≥ 80%: `python -m pytest tests/ --cov=src --cov-fail-under=80`
- [ ] Configs validate: `make validate-config`
- [ ] Lint passes: `ruff check src/ tests/`
- [ ] Format check passes: `ruff format --check src/ tests/`
- [ ] Type check passes: `mypy src/ --exclude 'src/ui_flet'`
- [ ] Security scan passes: `bandit -r src/`
- [ ] **MANDATORY: manual QA pass on the installed MSI copy** — the six-step [QA checklist](qa-checklist.md) (~10 min; native dialogs, fresh/stale profiles, exit hygiene — what CI can't see)
- [ ] CHANGELOG or commit messages are meaningful (Actions generates release notes from commit history)
- [ ] Every ticket in this release carries the fix version, and the Jira version `vX.Y.Z` exists
- [ ] If output CSV schema changed — [`output-contract.md`](output-contract.md) is updated (with a `contract_version` bump and the per-row provenance for anything newly confirmed), **and** the partner guide and FAQ are updated

---

## Downloading from a release

The stable permalink pattern always points to the latest release:

```
https://github.com/myblueprint-spaces/DistrictSync/releases/latest/download/DistrictSync.msi
https://github.com/myblueprint-spaces/DistrictSync/releases/latest/download/DistrictSync-GroupPolicy.zip
https://github.com/myblueprint-spaces/DistrictSync/releases/latest/download/DistrictSync-linux
https://github.com/myblueprint-spaces/DistrictSync/releases/latest/download/DistrictSync-macos.dmg
https://github.com/myblueprint-spaces/DistrictSync/releases/latest/download/DistrictSync-macos
```

These URLs never change and are safe to use in documentation, scripts, or partner emails — with one historical exception: before v3.15.0 the macOS permalink pointed at a bare binary, and `DistrictSync-macos` now resolves to the headless/CLI artifact rather than the app. Partner-facing links should use `DistrictSync-macos.dmg`. Each release also attaches `SHA256SUMS.txt` so a download can be verified (e.g. `sha256sum -c SHA256SUMS.txt`). **The Windows MSI and every executable it installs are code-signed** as `myBlueprint Corp.` via Azure Trusted Signing (the `installer-msi` job in `release.yml`; see DECISIONS 2026-09-02 for why signing is deliberately not in `flet-pack.yml`). The retired permalinks `…/latest/download/DistrictSync-windows.exe` and `…/DistrictSync-Setup.exe` stop resolving once v3.32.0 is the latest release; partner docs link `DistrictSync.msi`. The macOS and Linux binaries are **not** signed.

---

## Hotfix process

For urgent bug fixes on the current release:

```bash
git checkout -b hotfix/1.x.1
# ... make fix ...
git add -p
git commit -m "Fix: <description>"
git checkout main
git merge hotfix/1.x.1
git tag v1.x.1
git push origin main --tags
```

**The Windows installer (DSYNC-67 rehearsal; on tag releases since DSYNC-87, v3.30.0; the per-user `installer-windows` job was retired in v3.32.0, DSYNC-104, and this paragraph keeps its history).** `release.yml` has two more jobs that run on a manual dispatch (the rehearsal: a throwaway version `0.0.<run number>`, nothing published) and on a `v*` tag (the tag's version; `publish-release` waits for them and attaches the signed Setup as `DistrictSync-Setup.exe`, with its line in `SHA256SUMS.txt`). **Automatic updates are not switched on yet** (owner 2026-11-19, the plan 0054 R15 exception, DECISIONS 2026-11-19): no feed file is published, the installed build makes no update connection, and each copy installed before the first feed-enabled release needs one manual upgrade by running a newer `DistrictSync-Setup.exe`. The hosted-server runbook is [`sd74-hosted-server.md`](sd74-hosted-server.md). `installer-build` holds no Azure scope: it fetches the private shared package at the pinned commit (the read key goes only to that checkout step; it fails closed without it), stamps the installed flavour and the version (the tag's, or the rehearsal's `0.0.<run number>`), packs the one-folder app (the same command as `flet-pack.yml`'s one-folder job, kept identical by `tests/test_installer_workflow.py`), and asserts the folder carries the Flet client, the Velopack runtime and both shared packages. `installer-windows` (`environment: release`, `id-token: write`, the same identity as `sign-windows`) packs it with `vpk` 1.2.161 as `myBlueprint.DistrictSync` and signs the Setup, `Update.exe` and the app's executables through Azure Trusted Signing (`--azureTrustedSignFile`, a metadata file written from the existing signing variables), verifies the Setup and the installed `DistrictSync.exe`, `flet.exe` and `Update.exe` (valid and timestamped), installs the signed Setup on the runner (`Setup.exe --silent`), checks the installed app's `--version` agrees with its package version (`release_version.py check-installed`, see [Versioning](#versioning)), runs the CLI phases and the window smoke against the INSTALLED copy (`ci_flet_pack_smoke.py --artifact installed`), uninstalls and asserts the install is gone, and keeps the signed Setup as the 1-day artifact `DistrictSync-windows-installer-signed` (never attached to a Release). The `release` environment requires the owner's approval, so a rehearsal waits for that click. `flet-pack.yml`'s own one-folder job stays as a package-less test build (it has no read key by design, so its folder runs without the updater and the start guard); the installer proof is this rehearsal.

**The machine-wide MSI (plan 0055 B1, DSYNC-93; on tag releases since R1, DSYNC-103).** A third installer job, `installer-msi`, runs on a manual dispatch (the rehearsal, below) and on a `v*` tag (the release). Same identity and environment as the retired `installer-windows`; since v3.32.0 the only job that signs. ONE job serves both: the job's `MSI_PATH` (`release` on a pushed tag or a `release-shape` dispatch, else `rehearsal`) picks the path, and two `MSI version` steps, one per path, decide what to pack and are the only place the paths differ before the upgrade; the pack, the signing (vpk's `--azureTrustedSignFile`, then `azure/trusted-signing-action` only if vpk left the MSI unsigned), the signature-and-timestamp check, the install, the ACL, signature, install-kind and smoke checks, `check-installed --msi` and the uninstall are the same steps on both paths. **On a tag** it packs ONE MSI at the tag's version (`release_version.py version`; ProductVersion `X.Y.Z.0`; it never calls `msi-versions`, which refuses a tag), installs it with `msiexec /i … /qn`, runs those checks, confirms the app, package and MSI versions agree (`check-installed --msi`), uninstalls, and only then uploads the signed MSI as the 1-day artifact `DistrictSync-windows-msi-signed`; `publish-release` needs this job and attaches it as `DistrictSync.msi` (so a failing MSI now stops a release, by design). It skips only the N+1 upgrade. **On a dispatch** (the rehearsal) it packs the same one-folder app twice with `vpk pack --msi --instLocation PerMachine` (versions `0.0.(<run>-1)` and `0.0.<run>`; N+1 is the version stamped into the app, see [Versioning](#versioning)), signs through `--azureTrustedSignFile` and, if `vpk` leaves the MSI itself unsigned, signs the MSIs with `azure/trusted-signing-action`; verifies both MSIs valid and timestamped; installs MSI N silently (`msiexec /i … /qn`) to `C:\Program Files\myBlueprint.DistrictSync`, asserts no Users / Authenticated Users / Everyone write right on the install root or `current\`, verifies the installed files' signatures, runs the CLI phases and the window smoke on that copy; upgrades it with MSI N+1 and asserts the upgraded app's `--version`, its package version and the installed MSI's ProductVersion all agree with N+1 (`release_version.py check-installed --msi`); uninstalls with `msiexec /x` and asserts the program is gone while a stand-in ProgramData profile and a stand-in scheduled task are kept. The MSIs and their `/l*v` logs are the 1-day artifact `DistrictSync-windows-msi-rehearsal` (the input to the plan 0055 lab, L1).


**Rehearsing before a tag.** Actions › Release › Run workflow, from `main` (never from a tag: `installer-msi`'s job condition skips a dispatch from a tag before any signing approval, so `publish-dry` is skipped too; `msi-versions` and the release version step refuse it as well). The `msi_path` input picks one of two runs; neither publishes anything (`publish-release` runs only on a pushed `v*` tag), and the `release` environment asks for an approval of each signing job.

**Who approves.** The `release` and `publish-feed` environments each list two required reviewers, `sh4npeiris` and `alasdairmcmillan`; one approval releases the job (DSYNC-136). `.github/CODEOWNERS` names the same two, and the `main` ruleset requires a code-owner review on every pull request.

- **`rehearsal`** (the default; behaviour-equivalent to the rehearsal before the dry mode): `ci-green`, the Linux and macOS build, `installer-build` and `installer-msi`'s rehearsal (MSI N and N+1, the upgrade, the `DistrictSync-windows-msi-rehearsal` artifact). Use it for the lab.
- **`release-shape`** (the dry run of a tag, DSYNC-103): `installer-msi` takes the tag path's steps exactly (the job's `MSI_PATH` is `release`), at the throwaway version `0.0.<run>`: ONE MSI, installed with `/qn`, the same checks and smokes, `check-installed --msi`, uninstall, and the `DistrictSync-windows-msi-signed` upload (its install and uninstall logs are kept, also on a failure, as `DistrictSync-windows-msi-release-logs`, which nothing publishes). Then `publish-dry` (`contents: read`, no release action) runs the SAME local action as `publish-release`, `.github/actions/release-assets`: it downloads every build artifact, renames them (the MSI to `DistrictSync.msi`), zips and checks the Group Policy templates, writes `SHA256SUMS.txt`, checks `artifacts/` holds exactly the assets, and renders the release notes to `release-notes.md`. The would-be assets and the notes are the 1-day artifact `release-dry-assets`: download it and check the names, `sha256sum -c SHA256SUMS.txt`, the zip's layout and the notes. Run this before the first tag that ships the MSI, and after any change to the publish steps.

What a release-shape run still cannot prove, because only a pushed tag does it: the version from a real tag (`X.Y.Z`, MSI `X.Y.Z.0`; the derivation is pinned by `tests/test_release_version.py`), `publish-release`'s own job condition and its `contents: write` token, and `softprops/action-gh-release` creating the Release with `body_path` and the `files:` list (that list is pinned to the shared action's asset list by `tests/test_installer_workflow.py`). It also cannot prove the published downloads: check the first real release's assets against its `SHA256SUMS.txt`.
