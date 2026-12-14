"""DSYNC-67 (plan 0054 S6a) and plan 0055: the shape of the installer jobs in ``release.yml``.

The workflow is proven by running it (a dispatch, quoted in the pull request); these tests pin the properties that must
hold on every future edit: the installer is built on a dispatch (the rehearsal, which publishes nothing) and on a ``v*`` tag,
no job ever publishes a feed file, only the ONE signing job holds ``id-token: write`` and sits in the ``release``
environment, the read key for the private package reaches only a checkout step, vpk matches the pinned ``velopack`` package, and the
one-folder pack cannot drift from the one in ``flet-pack.yml``. Plan 0055 R1 (DSYNC-103): on a tag the same ``installer-msi``
job builds ONE MSI at the tag's version, and ``publish-release`` attaches it as ``DistrictSync.msi`` beside the Group
Policy templates zip; the asset names are pinned against the IT deployment guide and ``release.md``. A dispatch with
``msi_path: release-shape`` takes the tag's MSI steps and runs ``publish-dry``, which assembles the would-be release
through the SAME local action as ``publish-release`` (``.github/actions/release-assets``) and publishes nothing.
v3.32.0 (DSYNC-104/105): the per-user ``DistrictSync-Setup.exe`` and the one-file ``DistrictSync-windows.exe`` are no
longer built, signed or attached; Windows ships only the MSI (``TestRetiredWindowsDownloads``).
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


_ROOT = _WORKFLOWS.parent.parent
_ASSETS_ACTION_DIR = _ROOT / ".github" / "actions" / "release-assets"
_ASSETS_ACTION_REF = "./.github/actions/release-assets"
ASSETS_ACTION = yaml.safe_load((_ASSETS_ACTION_DIR / "action.yml").read_text(encoding="utf8"))
_NOTES = (_ASSETS_ACTION_DIR / "release-notes.md").read_text(encoding="utf8")
# Everything a tag's publish runs: the job itself, the shared local action, and the notes it renders.
_PUBLISH_TEXT = (
    (_WORKFLOWS / "release.yml").read_text(encoding="utf8").split("  publish-release:", 1)[1].split("  publish-dry:")[0]
    + (_ASSETS_ACTION_DIR / "action.yml").read_text(encoding="utf8")
    + _NOTES
)
_REHEARSAL = "env.MSI_PATH == 'rehearsal'"
_RELEASE = "env.MSI_PATH == 'release'"


def _step(job: str, name_prefix: str) -> dict:
    hit = [s for s in JOBS[job]["steps"] if str(s.get("name", "")).startswith(name_prefix)]
    assert len(hit) == 1, (job, name_prefix, len(hit))
    return hit[0]


def _uploads(job: str) -> list[dict]:
    return [s for s in JOBS[job]["steps"] if str(s.get("uses", "")).startswith("actions/upload-artifact@")]


def _evaluate(expr: str, ctx: dict[str, str]):
    """Evaluate one of OUR workflow's expressions: GitHub's ``&&``/``||``/``!``/``==``/``!=`` act as Python's
    and/or/not/==/!= on these strings, and ``startsWith`` is ``str.startswith``. Every name must be in ``ctx``."""
    names = set(re.findall(r"\b[a-z_]+\.[a-z_]+\b", expr))
    assert names == set(ctx), (names, set(ctx))
    python = expr.replace("&&", " and ").replace("||", " or ").replace("!(", " not (").replace("startsWith(", "_sw(")
    for name, value in ctx.items():
        python = re.sub(rf"\b{re.escape(name)}\b", repr(value), python)
    scope = {"_sw": lambda text, prefix: text.startswith(prefix), "__builtins__": {}}
    return eval(python, scope)  # noqa: S307 - a literal from our own workflow, every name substituted above


class TestWhenTheInstallerIsBuiltAndPublished:
    def test_the_installer_build_runs_on_a_dispatch_and_on_a_version_tag_only(self):
        # installer-msi adds a refusal of a dispatch from a tag (TestTheMachineWideMsiRehearsal).
        assert (
            JOBS["installer-build"]["if"]
            == "github.event_name == 'workflow_dispatch' || startsWith(github.ref, 'refs/tags/v')"
        )

    def test_publish_release_runs_on_a_pushed_tag_only_so_no_dispatch_publishes_anything(self):
        # A dispatch run FROM a tag also has refs/tags/v...: the event check keeps a release-shape dispatch out.
        assert JOBS["publish-release"]["if"] == "github.event_name == 'push' && startsWith(github.ref, 'refs/tags/v')"

    def test_publish_release_waits_for_the_linux_and_macos_builds_and_the_msi_only(self):
        assert set(JOBS["publish-release"]["needs"]) == {"build-flet", "installer-msi"}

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

    def test_the_installed_app_is_checked_against_its_package_and_the_msi_after_the_upgrade(self):
        """On both paths, with the MSI's own version; on the rehearsal after the N+1 upgrade."""
        msi = _steps_text("installer-msi")
        assert 'python scripts/release_version.py check-installed --root "$INSTALL_ROOT" --msi' in msi
        assert msi.index('msi-n1.msi`" /qn') < msi.index("check-installed")  # after the N+1 upgrade

    def test_there_is_no_pull_request_trigger_and_the_tag_trigger_is_unchanged(self):
        assert "pull_request" not in TRIGGERS and "pull_request_target" not in TRIGGERS
        assert TRIGGERS["push"] == {"tags": ["v*"]} and "workflow_dispatch" in TRIGGERS

    def test_the_jobs_are_exactly_these(self):
        assert set(JOBS) == {
            "ci-green",
            "build-flet",
            "installer-build",
            "installer-msi",
            "publish-release",
            "publish-dry",
        }


class TestWhoHoldsWhat:
    def test_only_the_msi_job_holds_id_token_and_it_is_in_the_release_environment(self):
        holders = {n for n, j in JOBS.items() if (j.get("permissions") or {}).get("id-token") == "write"}
        assert holders == {"installer-msi"}
        assert JOBS["installer-msi"]["environment"] == "release"
        assert {n for n, j in JOBS.items() if "environment" in j} == holders  # no other job waits on the approval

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
        steps = [(n, s) for n, j in JOBS.items() for s in j.get("steps", [])]
        steps += [("release-assets", s) for s in ASSETS_ACTION["runs"]["steps"]]
        for name, step in steps:
            uses = step.get("uses")
            if uses and not uses.startswith("./"):
                assert re.search(r"@[0-9a-f]{40}\b", uses), (name, uses)

    def test_the_local_action_pins_each_action_at_the_same_commit_as_the_workflow(self):
        workflow_pins = {
            s["uses"].split("@")[0]: s["uses"]
            for j in JOBS.values()
            for s in j.get("steps", [])
            if "@" in s.get("uses", "")
        }
        mine = [s["uses"] for s in ASSETS_ACTION["runs"]["steps"] if "uses" in s]
        assert mine  # positive twin
        for uses in mine:
            assert workflow_pins[uses.split("@")[0]] == uses, uses

    def test_dependabot_keeps_the_local_actions_pins_current(self):
        config = yaml.safe_load((_ROOT / ".github" / "dependabot.yml").read_text(encoding="utf8"))
        actions = [u for u in config["updates"] if u["package-ecosystem"] == "github-actions"]
        assert len(actions) == 1 and actions[0]["directories"] == ["/", "/.github/actions/*"]


class TestThePackAndTheTools:
    def test_vpk_is_the_version_of_the_pinned_velopack_package(self):
        assert f"dotnet tool install --global vpk --version {VELOPACK_VERSION}" in _steps_text("installer-msi")

    def test_the_pack_id_and_title_are_the_decided_ones(self):
        assert JOBS["installer-msi"]["env"]["PACK_ID"] == "myBlueprint.DistrictSync"
        assert "--packTitle DistrictSync" in _steps_text("installer-msi")

    def test_the_signing_job_packs_signed_and_never_uploads_to_a_release_or_the_feed_itself(self):
        text = _steps_text("installer-msi")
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
        text = _steps_text("installer-msi")
        assert "TimeStamperCertificate" in text and "signtool.exe" in text
        assert "--artifact installed" in text and "/x " in text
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

    def test_it_runs_on_a_dispatch_from_a_branch_and_on_a_version_tag_and_never_on_a_dispatch_from_a_tag(self):
        """The refusal sits on the job, so a dispatch from a tag stops before any signing approval (review finding)."""
        assert JOBS[self._JOB]["if"] == (
            "(github.event_name == 'workflow_dispatch' || startsWith(github.ref, 'refs/tags/v'))"
            " && !(github.event_name == 'workflow_dispatch' && github.ref_type == 'tag')"
        )
        cases = {
            ("push", "refs/tags/v3.30.0", "tag"): True,  # the release
            ("workflow_dispatch", "refs/heads/main", "branch"): True,  # rehearsal or release-shape from main
            ("workflow_dispatch", "refs/tags/v3.30.0", "tag"): False,  # refused: would sign a real release number
            ("push", "refs/heads/main", "branch"): False,  # cannot happen (tag-only push trigger), still refused
        }
        for (event, ref, ref_type), want in cases.items():
            ctx = {"github.event_name": event, "github.ref": ref, "github.ref_type": ref_type}
            assert _evaluate(JOBS[self._JOB]["if"], ctx) is want, (event, ref)

    def test_publish_dry_fails_closed_when_the_msi_job_is_refused(self):
        # A skipped need skips the job (no `always()` in its condition), so a refused dispatch assembles nothing.
        assert "installer-msi" in JOBS["publish-dry"]["needs"]
        assert "always()" not in JOBS["publish-dry"]["if"]

    def test_the_rehearsal_packs_n_and_n1_from_msi_versions(self):
        step = _step(self._JOB, "MSI versions - rehearsal")
        assert step["if"] == _REHEARSAL
        assert "python scripts/release_version.py msi-versions" in step["run"]
        assert '"MSI_PACKS=$n msi-n $n1 msi-n1"' in step["run"]

    def test_the_rehearsal_upgrades_with_n1_and_its_artifact_never_reaches_publish_release(self):
        upgrade = _step(self._JOB, "Upgrade over the installed copy with MSI N+1")
        assert upgrade["if"] == _REHEARSAL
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
        assert upload[0]["if"] == f"always() && {_REHEARSAL}"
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
        assert step["if"] == _RELEASE
        assert "$version = python scripts/release_version.py version" in step["run"]
        assert '"MSI_PACKS=$version msi-release"' in step["run"]  # ONE pair: one MSI
        assert "msi-versions" not in step["run"]  # it refuses a tag ref

    def test_only_the_rehearsal_step_calls_msi_versions(self):
        callers = [s["name"] for s in JOBS[self._JOB]["steps"] if "msi-versions" in str(s.get("run", ""))]
        assert callers == ["MSI versions - rehearsal (N and N+1)"]

    def test_the_two_paths_differ_only_where_named(self):
        """Every other step runs on both paths, so the release MSI meets every check the rehearsal's N does."""
        conditional = {s.get("name") or s["with"]["name"]: s["if"] for s in JOBS[self._JOB]["steps"] if "if" in s}
        assert conditional == {
            "MSI versions - rehearsal (N and N+1)": _REHEARSAL,
            "MSI version - release (the tag's)": _RELEASE,
            "Sign the MSIs with Azure Trusted Signing (only if vpk did not)": "env.MSI_SIGNED_BY_VPK != 'True'",
            "Upgrade over the installed copy with MSI N+1 (rehearsal only)": _REHEARSAL,
            "Uninstall, then assert the program is gone and the profile and task are not": "always()",
            "DistrictSync-windows-msi-rehearsal": f"always() && {_REHEARSAL}",
            "DistrictSync-windows-msi-release-logs": f"always() && {_RELEASE}",
            "DistrictSync-windows-msi-signed": _RELEASE,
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
        assert upload[0]["if"] == _RELEASE  # no always(): a failed check uploads nothing, so nothing is published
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

        # The fallback signer: the one signing account, profile and timestamping (the identity the retired one-file
        # exe's sign-windows used), on both paths.
        hit = [
            s for s in JOBS[self._JOB]["steps"] if str(s.get("uses", "")).startswith("azure/trusted-signing-action@")
        ]
        assert len(hit) == 1
        mine = hit[0]
        assert mine["if"] == "env.MSI_SIGNED_BY_VPK != 'True'"
        assert {k: v for k, v in mine["with"].items() if k not in ("files-folder", "files-folder-filter")} == {
            "endpoint": "${{ vars.SIGNING_ENDPOINT }}",
            "trusted-signing-account-name": "${{ vars.SIGNING_ACCOUNT_NAME }}",
            "certificate-profile-name": "${{ vars.SIGNING_CERTIFICATE_PROFILE_NAME }}",
            "file-digest": "SHA256",
            "timestamp-rfc3161": "http://timestamp.acs.microsoft.com",
            "timestamp-digest": "SHA256",
        }
        assert mine["with"]["files-folder-filter"] == "msi"
        login = [s for s in JOBS[self._JOB]["steps"] if str(s.get("uses", "")).startswith("azure/login@")]
        assert len(login) == 1 and "if" not in login[0]
        assert login[0]["with"] == {
            "client-id": "${{ vars.AZURE_CLIENT_ID }}",
            "tenant-id": "${{ vars.AZURE_TENANT_ID }}",
            "subscription-id": "${{ vars.AZURE_SUBSCRIPTION_ID }}",
        }


def _publish_step(name_prefix: str) -> dict:
    """A step of the shared local action both publish jobs run."""
    hit = [s for s in ASSETS_ACTION["runs"]["steps"] if str(s.get("name", "")).startswith(name_prefix)]
    assert len(hit) == 1, name_prefix
    return hit[0]


def _summed_assets() -> list[str]:
    return _publish_step("Compute SHA-256 checksums")["env"]["ASSETS"].split()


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
            s["with"]["name"] for s in ASSETS_ACTION["runs"]["steps"] if "download-artifact@" in str(s.get("uses"))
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
        assert "DistrictSync-linux" in assets
        assert {"DistrictSync-macos.dmg", "DistrictSync-macos", "SHA256SUMS.txt"} <= set(assets)

    def test_sha256sums_lists_every_attached_asset_and_the_folder_holds_nothing_else(self):
        step = _publish_step("Compute SHA-256 checksums")
        assert "sha256sum $ASSETS > SHA256SUMS.txt" in step["run"]
        summed = _summed_assets()
        assert sorted(summed) == sorted(a for a in _published_assets() if a != "SHA256SUMS.txt")
        assert "DistrictSync.msi" in summed and "DistrictSync-GroupPolicy.zip" in summed  # positive twin
        assert 'if [ "$have" != "$want" ]; then' in step["run"]  # artifacts/ IS the would-be release
        rename = _publish_step("Rename and mark executables")["run"]
        assert "rmdir artifacts/linux artifacts/macos artifacts/msi" in rename

    def test_the_release_notes_list_both_and_say_what_is_not_live(self):
        release = [s for s in JOBS["publish-release"]["steps"] if str(s.get("uses", "")).startswith("softprops/")][0]
        assert release["with"]["body_path"] == "release-notes.md" and "body" not in release["with"]
        assert (
            _publish_step("Render the release notes")["run"]
            == 'cp "$GITHUB_ACTION_PATH/release-notes.md" release-notes.md'
        )
        body = _NOTES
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


def _step_key(step: dict) -> str:
    if step.get("name"):
        return step["name"]
    if step.get("uses"):
        named = step.get("with", {}).get("name")
        return step["uses"].split("@")[0] + (f":{named}" if named else "")
    return step["run"].strip()


def _msi_path_steps(path: str) -> list[str]:
    """The ``installer-msi`` steps that run when ``MSI_PATH`` is ``path`` (other conditions are path-independent)."""
    return [
        _step_key(s)
        for s in JOBS["installer-msi"]["steps"]
        if "MSI_PATH" not in str(s.get("if", "")) or f"'{path}'" in str(s["if"])
    ]


def _evaluate_msi_path(event_name: str, msi_path: str | None) -> str:
    expr = JOBS["installer-msi"]["env"]["MSI_PATH"]
    assert expr.startswith("${{ ") and expr.endswith(" }}")
    return _evaluate(expr[4:-3], {"github.event_name": event_name, "inputs.msi_path": msi_path or ""})


_SHARED_STEPS = [
    "actions/checkout",
    "actions/setup-python",
    "pip install -r requirements.txt -r requirements-dev.txt",
    "actions/download-artifact:DistrictSync-windows-installed-onedir",
    "Assert the downloaded exe is UNSIGNED",
    "Azure login (OIDC - no stored secret)",
    "Install vpk 1.2.161",
    "Write the signing metadata file (the signer reads a file, not three values)",
]
_CHECKS = [
    "Pack the MSIs (per-machine) and sign with vpk",
    "Sign the MSIs with Azure Trusted Signing (only if vpk did not)",
    "Verify the signature and the timestamp on every MSI",
    "Create the stand-in profile and task",
    "Install the first MSI machine-wide (silent) and check the folder and its ACL",
    "Verify the installed files are signed (exe, Flet client, Update.exe)",
    "The installed copy reports itself machine-wide",
    "CLI smokes on the machine-wide copy",
    "GUI smoke on the machine-wide copy",
]
_AGREE = "The installed copy's app, package and MSI versions agree"
_UNINSTALL = "Uninstall, then assert the program is gone and the profile and task are not"


class TestTheReleaseShapeDryMode:
    """DSYNC-103: a dispatch with ``msi_path: release-shape`` proves the tag path before a real tag: ``installer-msi``
    takes the tag's steps at ``0.0.<run>`` and ``publish-dry`` runs the SAME asset assembly as ``publish-release``
    into a 1-day artifact. The default dispatch is the rehearsal exactly as before."""

    def test_the_input_is_a_choice_defaulting_to_the_rehearsal(self):
        inputs = TRIGGERS["workflow_dispatch"]["inputs"]
        assert list(inputs) == ["msi_path"]
        assert inputs["msi_path"]["type"] == "choice"
        assert inputs["msi_path"]["options"] == ["rehearsal", "release-shape"]
        assert inputs["msi_path"]["default"] == "rehearsal"

    def test_the_path_is_release_on_a_tag_and_on_release_shape_and_rehearsal_otherwise(self):
        assert _evaluate_msi_path("push", None) == "release"
        assert _evaluate_msi_path("workflow_dispatch", "release-shape") == "release"
        assert _evaluate_msi_path("workflow_dispatch", "rehearsal") == "rehearsal"
        assert _evaluate_msi_path("workflow_dispatch", None) == "rehearsal"  # an API dispatch with no inputs

    def test_the_default_dispatch_runs_the_rehearsal_steps_unchanged(self):
        assert _msi_path_steps("rehearsal") == [
            *_SHARED_STEPS,
            "MSI versions - rehearsal (N and N+1)",
            *_CHECKS,
            "Upgrade over the installed copy with MSI N+1 (rehearsal only)",
            _AGREE,
            _UNINSTALL,
            "actions/upload-artifact:DistrictSync-windows-msi-rehearsal",
        ]

    def test_a_tag_and_release_shape_run_the_release_steps_unchanged(self):
        assert _msi_path_steps("release") == [
            *_SHARED_STEPS,
            "MSI version - release (the tag's)",
            *_CHECKS,
            _AGREE,
            _UNINSTALL,
            "actions/upload-artifact:DistrictSync-windows-msi-release-logs",
            "actions/upload-artifact:DistrictSync-windows-msi-signed",
        ]

    def test_the_release_path_keeps_its_logs_on_a_failure_under_a_name_nothing_publishes(self):
        logs = [s for s in _uploads("installer-msi") if s["with"]["name"] == "DistrictSync-windows-msi-release-logs"]
        assert len(logs) == 1
        assert logs[0]["if"] == f"always() && {_RELEASE}"
        assert logs[0]["with"]["path"] == "msi-*.log" and logs[0]["with"]["retention-days"] == 1
        downloaded = [
            s["with"]["name"] for s in ASSETS_ACTION["runs"]["steps"] if "download-artifact@" in str(s.get("uses"))
        ]
        assert "DistrictSync-windows-msi-signed" in downloaded  # positive twin
        assert "DistrictSync-windows-msi-release-logs" not in downloaded
        assert "release-logs" not in _PUBLISH_TEXT

    def test_a_release_shape_dispatch_from_a_tag_is_refused(self):
        """A dispatch run from a tag would sign a throwaway MSI with a real release number; the refusal comes first."""
        run = _step("installer-msi", "MSI version - release")["run"]
        guard = "if ($env:GITHUB_EVENT_NAME -ne 'push' -and $env:GITHUB_REF_TYPE -eq 'tag')"
        assert guard in run and run.index(guard) < run.index("release_version.py version")

    def test_publish_dry_runs_on_a_release_shape_dispatch_only_and_waits_for_the_same_jobs(self):
        dry = JOBS["publish-dry"]
        assert dry["if"] == "github.event_name == 'workflow_dispatch' && inputs.msi_path == 'release-shape'"
        assert dry["needs"] == JOBS["publish-release"]["needs"]

    def test_publish_dry_can_never_publish(self):
        dry = JOBS["publish-dry"]
        assert dry["permissions"] == {"contents": "read"} and "environment" not in dry
        text = (_WORKFLOWS / "release.yml").read_text(encoding="utf8").split("  publish-dry:", 1)[1]
        for forbidden in ("action-gh-release", "softprops", "gh release", "contents: write", "id-token"):
            assert forbidden not in text, forbidden
        action_text = (_ASSETS_ACTION_DIR / "action.yml").read_text(encoding="utf8")
        for forbidden in ("action-gh-release", "softprops", "gh release"):  # nor through the shared action
            assert forbidden not in action_text, forbidden

    def test_both_publish_jobs_assemble_through_the_one_shared_action(self):
        for job in ("publish-release", "publish-dry"):
            steps = JOBS[job]["steps"]
            uses = [s.get("uses", "") for s in steps]
            assert uses.count(_ASSETS_ACTION_REF) == 1, job
            assert str(steps[0].get("uses", "")).startswith("actions/checkout@"), job  # a local action needs it
            for step in steps:  # nothing assembled beside it, so the two cannot drift
                assert "download-artifact@" not in str(step.get("uses")), job
                assert not any(w in str(step.get("run", "")) for w in ("sha256sum", "zip ", "mv ")), job
        assert ASSETS_ACTION["runs"]["using"] == "composite"

    def test_publish_dry_uploads_the_whole_would_be_release_and_its_notes(self):
        upload = _uploads("publish-dry")
        assert len(upload) == 1
        assert upload[0]["with"]["name"] == "release-dry-assets"
        assert upload[0]["with"]["path"].split() == ["artifacts/", "release-notes.md"]
        assert upload[0]["with"]["retention-days"] == 1 and upload[0]["with"]["if-no-files-found"] == "error"
        steps = JOBS["publish-dry"]["steps"]
        assert steps.index(upload[0]) > [s.get("uses") for s in steps].index(_ASSETS_ACTION_REF)

    def test_the_notes_have_one_row_per_summed_asset(self):
        rows = re.findall(r"^\| [^|]+ \| `([^`]+)`", _NOTES, re.M)
        assert sorted(rows) == sorted(_summed_assets())


_RETIRED = ("DistrictSync-windows.exe", "DistrictSync-Setup.exe")


class TestRetiredWindowsDownloads:
    """v3.32.0 (DSYNC-104, DSYNC-105): Windows ships only ``DistrictSync.msi``. The one-file exe and the per-user Setup
    are not built, signed, summed or attached, and the release notes say so. Code serving copies already installed
    stays; only the downloads stop."""

    def test_the_exact_asset_list(self):
        assert sorted(_published_assets()) == sorted(
            [
                "DistrictSync.msi",
                "DistrictSync-GroupPolicy.zip",
                "DistrictSync-linux",
                "DistrictSync-macos.dmg",
                "DistrictSync-macos",
                "SHA256SUMS.txt",
            ]
        )

    def test_neither_retired_download_is_attached_summed_or_assembled(self):
        action = (_ASSETS_ACTION_DIR / "action.yml").read_text(encoding="utf8")
        for name in _RETIRED:
            assert name not in _published_assets() and name not in _summed_assets(), name
            assert name not in action, name
        downloads = [
            s["with"]["name"] for s in ASSETS_ACTION["runs"]["steps"] if "download-artifact@" in str(s.get("uses"))
        ]
        assert sorted(downloads) == sorted(
            ["DistrictSync-ubuntu-22.04", "DistrictSync-macos-latest", "DistrictSync-windows-msi-signed"]
        )

    def test_no_job_builds_signs_or_uploads_them(self):
        text = (_WORKFLOWS / "release.yml").read_text(encoding="utf8")
        for artifact in ("DistrictSync-windows-signed", "DistrictSync-windows-installer-signed", "-win-Setup.exe"):
            assert artifact not in text, artifact
        assert "sign-windows" not in JOBS and "installer-windows" not in JOBS
        assert "DistrictSync-windows-msi-signed" in text  # positive twin

    def test_the_release_build_drops_windows_from_the_one_file_matrix(self):
        assert JOBS["build-flet"]["with"] == {
            "upload": True,
            "windows_onefile": False,
            "macos": "${{ github.event_name == 'push' || inputs.msi_path == 'release-shape' }}",
        }
        assert _one_file_matrix(linux_only=False, windows_onefile=False) == ["ubuntu-22.04", "macos-latest"]
        assert _one_file_matrix(linux_only=False, windows_onefile=False, macos=False) == ["ubuntu-22.04"]

    def test_flet_verify_builds_windows_and_linux_and_a_pr_only_linux(self):
        assert "windows_onefile" not in _load("flet-verify.yml")["jobs"]["pack"]["with"]
        assert _load("flet-verify.yml")["jobs"]["pack"]["with"]["macos"] is False  # macOS: tags only (DSYNC-133)
        assert _one_file_matrix(linux_only=False, windows_onefile=True, macos=False) == [
            "windows-latest",
            "ubuntu-22.04",
        ]
        assert _load("flet-pack.yml")[True]["workflow_call"]["inputs"]["windows_onefile"]["default"] is True
        assert _one_file_matrix(linux_only=False, windows_onefile=True) == [
            "windows-latest",
            "ubuntu-22.04",
            "macos-latest",
        ]
        assert _one_file_matrix(linux_only=True, windows_onefile=True) == ["ubuntu-22.04"]
        assert _one_file_matrix(linux_only=True, windows_onefile=False) == ["ubuntu-22.04"]

    def test_the_release_notes_say_both_are_retired_and_existing_copies_keep_working(self):
        para = [line for line in _NOTES.splitlines() if line.startswith("**Retired Windows downloads.**")]
        assert len(para) == 1
        for needle in (*_RETIRED, "no longer published", "keeps working", "#moving-an-existing-copy"):
            assert needle in para[0], needle
        rows = re.findall(r"^\| [^|]+ \| `([^`]+)`", _NOTES, re.M)
        assert not set(rows) & set(_RETIRED)
        guide = (_ROOT / "docs" / "partner" / "it-deployment.md").read_text(encoding="utf8")
        assert "\n## Moving an existing copy\n" in guide  # the anchor the notes link to


def _one_file_matrix(*, linux_only: bool, windows_onefile: bool, macos: bool = True) -> list[str]:
    import json

    flet_pack = _load("flet-pack.yml")
    expr = flet_pack["jobs"]["pack"]["strategy"]["matrix"]["os"]
    assert expr.startswith("${{ fromJSON(") and expr.endswith(") }}")
    ctx = {"inputs.linux_only": linux_only, "inputs.windows_onefile": windows_onefile, "inputs.macos": macos}
    return json.loads(_evaluate(expr[len("${{ fromJSON(") : -len(") }}")], ctx))


class TestTheMsiBranding:
    """DSYNC-125: the MSI names its publisher, carries the app icon and the myBlueprint wizard art, and the install
    checks prove the Publisher reached Apps & features (the flags alone would pass with a vpk that ignored them)."""

    def test_the_pack_passes_the_publisher_icon_and_both_bitmaps(self):
        pack = re.sub(r"\s+", " ", _step("installer-msi", "Pack the MSIs")["run"].replace("`", " "))
        for flag in (
            "--packAuthors $env:PUBLISHER",
            "--icon assets/districtsync.ico",
            "--msiTopBanner deploy/msi/top-banner.bmp",
            "--msiDialogBackground deploy/msi/dialog.bmp",
            "--instConclusion deploy/msi/conclusion.txt",
        ):
            assert flag in pack, flag

    def test_the_publisher_is_the_company_name(self):
        assert JOBS["installer-msi"]["env"]["PUBLISHER"] == "myBlueprint Corp."

    def test_every_branding_file_the_pack_names_exists(self):
        pack = _step("installer-msi", "Pack the MSIs")["run"]
        named = re.findall(r"--(?:icon|msiTopBanner|msiDialogBackground|instConclusion) (\S+)", pack)
        assert len(named) == 4
        for rel in named:
            assert (_ROOT / rel).is_file(), rel

    def test_the_finish_page_tells_the_administrator_what_to_do_next(self):
        """DSYNC-128: vpk reads --instConclusion as plain UTF-8 (only a .md is rendered), so the file is the words."""
        text = (_ROOT / "deploy/msi/conclusion.txt").read_text(encoding="utf-8").strip()
        assert text == "Open DistrictSync from the Start menu to set up your district and nightly sync."

    def test_the_install_checks_fail_on_a_wrong_or_missing_publisher(self):
        text = _steps_text("installer-msi")
        assert "$_.Publisher -ne $env:PUBLISHER" in text
        assert "no Apps & features entry named DistrictSync" in text
