"""DSYNC-67 (plan 0054 S6a) and DSYNC-87: the shape of the installer jobs in ``release.yml``.

The workflow is proven by running it (a dispatch, quoted in the pull request); these tests pin the properties that must
hold on every future edit: the installer is built on a dispatch (the rehearsal, which publishes nothing) and on a ``v*`` tag
(the release attaches it as ``DistrictSync-Setup.exe`` with its checksum - owner decision 2026-11-19, the R15 exception), no
job ever publishes a feed file, only the signing jobs hold ``id-token: write`` and both sit in the ``release`` environment,
the read key for the private package reaches only a checkout step, vpk matches the pinned ``velopack`` package, and the
one-folder pack cannot drift from the one in ``flet-pack.yml``. Plan 0055 R1 (DSYNC-103): on a tag the same ``installer-msi``
job builds ONE MSI at the tag's version, and ``publish-release`` attaches it as ``DistrictSync.msi`` beside the Group
Policy templates zip; the asset names are pinned against the IT deployment guide and ``release.md``.
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml

from tests._pins import VELOPACK_VERSION

_WORKFLOWS = Path(__file__).resolve().parent.parent / ".github" / "workflows"


def _load(name: str) -> dict:
    return yaml.safe_load((_WORKFLOWS / name).read_text(encoding="utf8"))


RELEASE = _load("release.yml")
JOBS = RELEASE["jobs"]
# PyYAML reads the bare key ``on`` as ``True``.
TRIGGERS = RELEASE.get("on", RELEASE.get(True))


def _steps_text(job: str) -> str:
    return "\n".join(str(s.get("run", "")) + str(s.get("with", "")) for s in JOBS[job]["steps"])


_PUBLISH_TEXT = (_WORKFLOWS / "release.yml").read_text(encoding="utf8").split("  publish-release:", 1)[1]
_ROOT = _WORKFLOWS.parent.parent
_DISPATCH = "github.event_name == 'workflow_dispatch'"
_TAG_PUSH = "github.event_name == 'push'"  # the only push trigger is a v* tag (pinned below)


def _step(job: str, name_prefix: str) -> dict:
    hit = [s for s in JOBS[job]["steps"] if str(s.get("name", "")).startswith(name_prefix)]
    assert len(hit) == 1, (job, name_prefix, len(hit))
    return hit[0]


def _uploads(job: str) -> list[dict]:
    return [s for s in JOBS[job]["steps"] if str(s.get("uses", "")).startswith("actions/upload-artifact@")]


class TestWhenTheInstallerIsBuiltAndPublished:
    def test_both_installer_jobs_run_on_a_dispatch_and_on_a_version_tag_only(self):
        for job in ("installer-build", "installer-windows"):
            assert (
                JOBS[job]["if"] == "github.event_name == 'workflow_dispatch' || startsWith(github.ref, 'refs/tags/v')"
            ), job

    def test_publish_release_stays_tag_only_so_a_rehearsal_publishes_nothing(self):
        assert JOBS["publish-release"]["if"] == "startsWith(github.ref, 'refs/tags/v')"

    def test_publish_release_attaches_the_signed_setup_with_its_checksum(self):
        assert set(JOBS["publish-release"]["needs"]) == {
            "build-flet",
            "sign-windows",
            "installer-windows",
            "installer-msi",
        }
        assert "name: DistrictSync-windows-installer-signed" in _PUBLISH_TEXT
        assert "artifacts/DistrictSync-Setup.exe" in _PUBLISH_TEXT  # the files: list
        assert "DistrictSync-Setup.exe" in _publish_step("Compute SHA-256 checksums")["run"]  # and SHA256SUMS.txt

    def test_no_feed_file_is_published(self):
        # Until S8 the build carries no feed host or trusted key; a published nupkg or manifest would be a feed nobody reads.
        for forbidden in (".nupkg", "releases.win.json", "manifest.json", "RELEASES", "az storage", "upload-batch"):
            assert forbidden not in _PUBLISH_TEXT, forbidden

    def test_the_release_body_says_automatic_updates_are_not_on(self):
        assert "Automatic updates are not switched on yet" in _PUBLISH_TEXT

    def test_every_installer_version_comes_from_the_one_script(self):
        """DSYNC-113: the app's stamp and every vpk --packVersion are derived by scripts/release_version.py (its rules,
        the tag's or the rehearsal's 0.0.<run>, are pinned in tests/test_release_version.py)."""
        assert "python scripts/release_version.py stamp" in _steps_text("installer-build")
        assert "$version = python scripts/release_version.py version" in _steps_text("installer-windows")
        assert "--packVersion $version" in _steps_text("installer-windows")
        assert "python scripts/release_version.py msi-versions" in _steps_text("installer-msi")
        assert "$version = python scripts/release_version.py version" in _steps_text("installer-msi")
        assert "--packVersion $pair[0]" in _steps_text("installer-msi")

    def test_no_job_spells_the_version_itself(self):
        text = (_WORKFLOWS / "release.yml").read_text(encoding="utf8")
        for spelling in ("run_number", "GITHUB_REF_NAME", "> src/_version.py", "TrimStart('v')"):
            assert spelling not in text, spelling
        assert "release_version.py" in text  # positive twin

    def test_the_stamp_runs_with_the_pinned_python_and_before_the_pack(self):
        steps = JOBS["installer-build"]["steps"]

        def index(predicate):
            hit = [i for i, s in enumerate(steps) if predicate(s)]
            assert len(hit) == 1
            return hit[0]

        python = index(lambda s: str(s.get("uses", "")).startswith("actions/setup-python@"))
        stamp = index(lambda s: "release_version.py stamp" in str(s.get("run", "")))
        pack = index(lambda s: "flet pack src/main.py" in str(s.get("run", "")))
        assert python < stamp < pack

    def test_the_installed_app_is_checked_against_its_package_on_every_installer_path(self):
        """On a tag AND a rehearsal (installer-windows), and after the MSI upgrade with the MSI's own version."""
        windows = _steps_text("installer-windows")
        assert 'python scripts/release_version.py check-installed --root "$LOCALAPPDATA/$PACK_ID"' in windows
        assert windows.index("check-installed") < windows.index("--cli-smoke")  # before the smokes use the copy
        msi = _steps_text("installer-msi")
        assert 'python scripts/release_version.py check-installed --root "$INSTALL_ROOT" --msi' in msi
        assert msi.index('msi-n1.msi`" /qn') < msi.index("check-installed")  # after the N+1 upgrade

    def test_there_is_no_pull_request_trigger_and_the_tag_trigger_is_unchanged(self):
        assert "pull_request" not in TRIGGERS and "pull_request_target" not in TRIGGERS
        assert TRIGGERS["push"] == {"tags": ["v*"]} and "workflow_dispatch" in TRIGGERS

    def test_the_existing_jobs_are_all_still_there(self):
        assert {"ci-green", "build-flet", "sign-windows", "publish-release"} <= set(JOBS)


class TestWhoHoldsWhat:
    def test_only_the_signing_jobs_hold_id_token_and_both_are_in_the_release_environment(self):
        holders = {n for n, j in JOBS.items() if (j.get("permissions") or {}).get("id-token") == "write"}
        assert holders == {"sign-windows", "installer-windows", "installer-msi"}
        for name in holders:
            assert JOBS[name]["environment"] == "release", name

    def test_the_build_job_has_no_azure_scope_and_no_environment(self):
        build = JOBS["installer-build"]
        assert build["permissions"] == {"contents": "read"} and "environment" not in build
        assert "azure/login" not in str(build["steps"])

    def test_the_read_key_reaches_only_a_checkout_step(self):
        for name, job in JOBS.items():
            for step in job.get("steps", []):
                if "MYB_DESKTOP_SHARED_DEPLOY_KEY" in str(step):
                    assert str(step.get("uses", "")).startswith("actions/checkout@"), (name, step)
                    assert list(step["with"]) and "ssh-key" in step["with"]
        assert "MYB_DESKTOP_SHARED_DEPLOY_KEY" in str(JOBS["installer-build"]["steps"])  # positive twin

    def test_every_action_is_pinned_by_a_full_commit_sha(self):
        for name, job in JOBS.items():
            for step in job.get("steps", []):
                uses = step.get("uses")
                if uses and not uses.startswith("./"):
                    assert re.search(r"@[0-9a-f]{40}\b", uses), (name, uses)


class TestThePackAndTheTools:
    def test_vpk_is_the_version_of_the_pinned_velopack_package(self):
        assert f"dotnet tool install --global vpk --version {VELOPACK_VERSION}" in _steps_text("installer-windows")

    def test_the_pack_id_and_title_are_the_decided_ones(self):
        assert JOBS["installer-windows"]["env"]["PACK_ID"] == "myBlueprint.DistrictSync"
        assert "--packTitle DistrictSync" in _steps_text("installer-windows")

    def test_the_signing_job_packs_signed_and_never_uploads_to_a_release_or_the_feed_itself(self):
        text = _steps_text("installer-windows")
        assert "--azureTrustedSignFile" in text
        for forbidden in ("gh release", "action-gh-release", "az storage", "upload-batch"):
            assert forbidden not in text

    def test_the_one_folder_pack_is_the_same_command_as_flet_packs(self):
        def pack_command(steps):
            hit = [s for s in steps if "flet pack src/main.py" in str(s.get("run", ""))]
            assert len(hit) == 1
            run = hit[0]["run"]
            run = run[run.index("flet pack") :]
            return re.sub(r"\s+", " ", run).strip()

        mine = pack_command(JOBS["installer-build"]["steps"])
        theirs = pack_command(_load("flet-pack.yml")["jobs"]["pack-windows-onedir"]["steps"])
        assert mine == theirs

    def test_the_installed_stamp_is_written_and_the_package_modules_are_asserted_present(self):
        text = _steps_text("installer-build")
        assert "flavor = 'installed'" in text
        for module in ("velopack", "myb_desktop_updater", "myb_start_guard", "ci_assert_frozen_modules"):
            assert module in text

    def test_the_signed_files_are_verified_with_a_timestamp_and_the_install_is_smoked_then_removed(self):
        text = _steps_text("installer-windows")
        assert "TimeStamperCertificate" in text and "signtool.exe" in text
        assert "--artifact installed" in text and "uninstall --silent" in text
        assert "flet_view" in text and "flet.exe" in text and "Update.exe" in text


def test_the_frozen_module_check_names_what_is_missing():
    import importlib.util

    path = Path(__file__).resolve().parent.parent / "scripts" / "ci_assert_frozen_modules.py"
    spec = importlib.util.spec_from_file_location("ci_assert_frozen_modules", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.missing_modules({"a", "b"}, ["a", "c"]) == ["c"]
    assert module.missing_modules({"a"}, ["a"]) == []  # positive twin


class TestTheMachineWideMsiRehearsal:
    """Plan 0055 B1 (DSYNC-93): on a dispatch the per-machine MSI is built twice, signed, installed, upgraded and
    removed, and nothing the rehearsal builds can reach a Release (R1 added the tag path: ``TestTheMsiRelease``)."""

    _JOB = "installer-msi"

    def test_it_runs_on_a_dispatch_and_on_a_version_tag_like_the_other_installer_jobs(self):
        assert (
            JOBS[self._JOB]["if"] == "github.event_name == 'workflow_dispatch' || startsWith(github.ref, 'refs/tags/v')"
        )

    def test_the_rehearsal_packs_n_and_n1_from_msi_versions(self):
        step = _step(self._JOB, "MSI versions - rehearsal")
        assert step["if"] == _DISPATCH
        assert "python scripts/release_version.py msi-versions" in step["run"]
        assert '"MSI_PACKS=$n msi-n $n1 msi-n1"' in step["run"]

    def test_the_rehearsal_upgrades_with_n1_and_its_artifact_never_reaches_publish_release(self):
        upgrade = _step(self._JOB, "Upgrade over the installed copy with MSI N+1")
        assert upgrade["if"] == _DISPATCH
        assert 'msi-n1.msi`" /qn' in upgrade["run"]
        assert "DistrictSync-windows-msi-rehearsal" not in _PUBLISH_TEXT
        assert "msi-n" not in _PUBLISH_TEXT

    def test_it_signs_in_the_release_environment_with_the_pinned_vpk(self):
        job = JOBS[self._JOB]
        assert job["environment"] == "release"
        assert job["env"]["PACK_ID"] == "myBlueprint.DistrictSync"
        text = _steps_text(self._JOB)
        assert f"dotnet tool install --global vpk --version {VELOPACK_VERSION}" in text
        assert "--msi --instLocation PerMachine" in text
        assert "--packTitle DistrictSync" in text
        assert "--azureTrustedSignFile" in text

    def test_every_packed_msi_is_verified_signed_with_a_timestamp(self):
        pack = _step(self._JOB, "Pack the MSIs")["run"]
        assert '$files += "$($pair[1]).msi"' in pack
        assert "\"MSI_FILES=$($files -join ' ')\"" in pack  # every packed MSI, and only those, is listed
        verify = _step(self._JOB, "Verify the signature and the timestamp on every MSI")
        assert "if" not in verify  # both paths
        assert "verify /pa" in verify["run"] and "TimeStamperCertificate" in verify["run"]
        assert "$msis = @($env:MSI_FILES -split ' '" in verify["run"]
        assert 'if ($msis.Count -eq 0) { Write-Error "no MSI to verify"; exit 1 }' in verify["run"]  # never vacuous

    def test_it_installs_checks_the_acl_smokes_upgrades_and_uninstalls_keeping_profile_and_task(self):
        text = _steps_text(self._JOB)
        for needle in (
            "/i ",  # install
            "S-1-5-32-545",  # the ACL check names the Users SID
            "--cli-smoke --phase all --artifact installed",
            "--require-close",
            "msi-n1.msi",  # the upgrade
            "/x ",  # uninstall
            "DistrictSync-ci-standin",  # the stand-in profile survives
            "DistrictSync_CI_Standin",  # the stand-in task survives
            "install kind:",  # plan 0055 M1: the real install reports itself machine-wide
        ):
            assert needle in text, needle

    def test_the_rehearsal_artifact_is_short_lived_dispatch_only_and_not_the_release_name(self):
        upload = [s for s in _uploads(self._JOB) if s["with"]["name"] == "DistrictSync-windows-msi-rehearsal"]
        assert len(upload) == 1
        assert upload[0]["if"] == f"always() && {_DISPATCH}"
        assert upload[0]["with"]["retention-days"] == 1
        assert "msi-n.msi" in upload[0]["with"]["path"] and "msi-n1.msi" in upload[0]["with"]["path"]


class TestTheMsiRelease:
    """Plan 0055 R1 (DSYNC-103): on a ``v*`` tag the SAME ``installer-msi`` job packs ONE MSI at the tag's version,
    signs, verifies, installs and checks it, and ``publish-release`` attaches it as ``DistrictSync.msi``."""

    _JOB = "installer-msi"

    def test_a_push_can_only_be_a_version_tag_so_the_push_branch_is_the_tag_branch(self):
        assert TRIGGERS["push"] == {"tags": ["v*"]}

    def test_the_release_packs_one_msi_at_the_stamped_version_and_never_calls_msi_versions(self):
        step = _step(self._JOB, "MSI version - release")
        assert step["if"] == _TAG_PUSH
        assert "$version = python scripts/release_version.py version" in step["run"]
        assert '"MSI_PACKS=$version msi-release"' in step["run"]  # ONE pair: one MSI
        assert "msi-versions" not in step["run"]  # it refuses a tag ref

    def test_only_the_rehearsal_step_calls_msi_versions(self):
        callers = [s["name"] for s in JOBS[self._JOB]["steps"] if "msi-versions" in str(s.get("run", ""))]
        assert callers == ["MSI versions - rehearsal (N and N+1)"]

    def test_the_two_paths_differ_only_where_named(self):
        """Every other step runs on both paths, so the release MSI meets every check the rehearsal's N does."""
        conditional = {
            s.get("name") or s["with"]["name"]: s["if"]
            for s in JOBS[self._JOB]["steps"]
            if "event_name" in str(s.get("if", ""))
        }
        assert conditional == {
            "MSI versions - rehearsal (N and N+1)": _DISPATCH,
            "MSI version - release (the tag's)": _TAG_PUSH,
            "Upgrade over the installed copy with MSI N+1 (rehearsal only)": _DISPATCH,
            "DistrictSync-windows-msi-rehearsal": f"always() && {_DISPATCH}",
            "DistrictSync-windows-msi-signed": _TAG_PUSH,
        }
        for name in (
            "Pack the MSIs",
            "Verify the signature and the timestamp on every MSI",
            "Install the first MSI machine-wide",
            "Verify the installed files are signed",
            "The installed copy reports itself machine-wide",
            "CLI smokes on the machine-wide copy",
            "GUI smoke on the machine-wide copy",
            "The installed copy's app, package and MSI versions agree",
        ):
            assert "if" not in _step(self._JOB, name), name

    def test_the_release_msi_is_installed_silently_then_checked_with_check_installed_msi(self):
        steps = JOBS[self._JOB]["steps"]
        install = _step(self._JOB, "Install the first MSI machine-wide")
        assert "$msi = @($env:MSI_FILES -split ' '" in install["run"] and "/qn" in install["run"]
        check = _step(self._JOB, "The installed copy's app, package and MSI versions agree")
        assert check["run"] == 'python scripts/release_version.py check-installed --root "$INSTALL_ROOT" --msi'
        assert steps.index(install) < steps.index(check)

    def test_the_release_artifact_is_the_checked_msi_and_is_uploaded_only_after_every_check(self):
        steps = JOBS[self._JOB]["steps"]
        upload = [s for s in _uploads(self._JOB) if s["with"]["name"] == "DistrictSync-windows-msi-signed"]
        assert len(upload) == 1
        assert upload[0]["if"] == _TAG_PUSH  # no always(): a failed check uploads nothing, so nothing is published
        assert upload[0]["with"]["path"] == "msi-release.msi"  # the root copy the signing fallback signs
        assert upload[0]["with"]["if-no-files-found"] == "error"
        check = _step(self._JOB, "The installed copy's app, package and MSI versions agree")
        uninstall = _step(self._JOB, "Uninstall, then assert the program is gone")
        assert steps.index(check) < steps.index(uninstall) < steps.index(upload[0])

    def test_one_pack_command_and_one_signing_mechanism_serve_both_paths(self):
        text = _steps_text(self._JOB)
        assert text.count("vpk pack --packId") == 1
        assert text.count("--azureTrustedSignFile signing-metadata.json") == 1
        pack = _step(self._JOB, "Pack the MSIs")["run"]
        assert "$env:MSI_PACKS" in pack and "--msi --instLocation PerMachine" in pack

        # The fallback signer is the same action, account and timestamping as sign-windows, on both paths.
        def signer(job):
            hit = [s for s in JOBS[job]["steps"] if str(s.get("uses", "")).startswith("azure/trusted-signing-action@")]
            assert len(hit) == 1
            return hit[0]

        mine, theirs = signer(self._JOB), signer("sign-windows")
        assert mine["uses"] == theirs["uses"] and mine["if"] == "env.MSI_SIGNED_BY_VPK != 'True'"
        shared = (
            "endpoint",
            "trusted-signing-account-name",
            "certificate-profile-name",
            "file-digest",
            "timestamp-rfc3161",
        )
        assert {k: mine["with"][k] for k in shared} == {k: theirs["with"][k] for k in shared}
        assert mine["with"]["files-folder-filter"] == "msi"
        login = [s for s in JOBS[self._JOB]["steps"] if str(s.get("uses", "")).startswith("azure/login@")]
        assert len(login) == 1 and "if" not in login[0] and login[0]["with"] == _azure_login("sign-windows")["with"]


def _azure_login(job: str) -> dict:
    hit = [s for s in JOBS[job]["steps"] if str(s.get("uses", "")).startswith("azure/login@")]
    assert len(hit) == 1
    return hit[0]


def _publish_step(name_prefix: str) -> dict:
    return _step("publish-release", name_prefix)


def _published_assets() -> list[str]:
    release = [s for s in JOBS["publish-release"]["steps"] if str(s.get("uses", "")).startswith("softprops/")]
    assert len(release) == 1
    files = release[0]["with"]["files"].split()
    assert all(f.startswith("artifacts/") for f in files)
    return [f.removeprefix("artifacts/") for f in files]


class TestPublishingTheMsiAndTheTemplates:
    def test_publish_release_waits_for_the_msi_job_and_keeps_its_one_permission(self):
        assert "installer-msi" in JOBS["publish-release"]["needs"]
        assert JOBS["publish-release"]["permissions"] == {"contents": "write"}
        assert "environment" not in JOBS["publish-release"]

    def test_the_msi_is_downloaded_and_renamed_to_districtsync_msi(self):
        downloads = [
            s["with"]["name"] for s in JOBS["publish-release"]["steps"] if "download-artifact@" in str(s.get("uses"))
        ]
        assert "DistrictSync-windows-msi-signed" in downloads
        assert "DistrictSync-windows-msi-rehearsal" not in downloads
        assert (
            "mv artifacts/msi/msi-release.msi               artifacts/DistrictSync.msi"
            in _publish_step("Rename")["run"]
        )

    def test_the_templates_zip_holds_exactly_the_admx_and_the_en_us_adml_from_the_repository(self):
        run = _publish_step("Zip the Group Policy templates")["run"]
        assert (
            "(cd deploy/group-policy && zip -X ../../artifacts/DistrictSync-GroupPolicy.zip "
            "DistrictSync.admx en-US/DistrictSync.adml)" in run
        )
        assert '[ "$members" != "DistrictSync.admx en-US/DistrictSync.adml " ]' in run  # checked after zipping
        for member in ("DistrictSync.admx", "en-US/DistrictSync.adml"):
            assert (_ROOT / "deploy" / "group-policy" / member).is_file(), member
        checkout = [
            s for s in JOBS["publish-release"]["steps"] if str(s.get("uses", "")).startswith("actions/checkout@")
        ]
        assert len(checkout) == 1 and checkout[0]["with"] == {"persist-credentials": False}

    def test_the_msi_and_the_templates_are_attached(self):
        assets = _published_assets()
        assert "DistrictSync.msi" in assets and "DistrictSync-GroupPolicy.zip" in assets
        assert {"DistrictSync-Setup.exe", "DistrictSync-windows.exe", "DistrictSync-linux"} <= set(assets)  # kept
        assert {"DistrictSync-macos.dmg", "DistrictSync-macos", "SHA256SUMS.txt"} <= set(assets)

    def test_sha256sums_lists_every_attached_asset(self):
        run = _publish_step("Compute SHA-256 checksums")["run"]
        summed = (
            run[run.index("sha256sum ") + len("sha256sum ") : run.index("> SHA256SUMS.txt")].replace("\\", " ").split()
        )
        assert sorted(summed) == sorted(a for a in _published_assets() if a != "SHA256SUMS.txt")
        assert "DistrictSync.msi" in summed and "DistrictSync-GroupPolicy.zip" in summed  # positive twin

    def test_the_release_notes_list_both_and_say_what_is_not_live(self):
        body = [s for s in JOBS["publish-release"]["steps"] if str(s.get("uses", "")).startswith("softprops/")][0][
            "with"
        ]["body"]
        rows = {line.split("|")[2].strip(): line for line in body.splitlines() if line.startswith("| ") and "`" in line}
        msi, templates = rows["`DistrictSync.msi`"], rows["`DistrictSync-GroupPolicy.zip`"]
        assert "**Automatic updates are not switched on yet:**" in msi
        assert "docs/partner/it-deployment.md" in msi
        assert "Update checks are not live yet" in templates and "IT deployment guide" in templates
        for claim in (
            "updates itself",
            "keeps itself up to date",
            "installed automatically",
            "checks for new versions",
        ):
            assert claim not in body, claim


class TestReleaseAssetNameParity:
    """CLAUDE.md: a literal copied into CI or a doc needs a parity test. Renaming an asset breaks one of these."""

    _GUIDE = _ROOT / "docs" / "partner" / "it-deployment.md"
    _RELEASE_DOC = _ROOT / "docs" / "developer" / "release.md"

    def test_the_it_guide_names_the_msi_and_the_templates_zip_as_published(self):
        guide = self._GUIDE.read_text(encoding="utf8")
        for asset in ("DistrictSync.msi", "DistrictSync-GroupPolicy.zip"):
            assert asset in _published_assets() and f"`{asset}`" in guide, asset

    def test_every_msi_or_zip_the_it_guide_names_is_a_published_asset(self):
        named = set(re.findall(r"DistrictSync[\w.-]*\.(?:msi|zip)\b", self._GUIDE.read_text(encoding="utf8")))
        assert named, "the scan found nothing: it is watching the wrong file"
        assert named <= set(_published_assets()), sorted(named - set(_published_assets()))

    def test_every_published_asset_has_a_permalink_in_release_md_and_no_permalink_is_stale(self):
        doc = self._RELEASE_DOC.read_text(encoding="utf8")
        linked = set(re.findall(r"/releases/latest/download/([\w.-]+)", doc))
        assert linked == {a for a in _published_assets() if a != "SHA256SUMS.txt"}
