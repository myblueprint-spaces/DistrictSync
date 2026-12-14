"""Entry point for the native Flet UI (reached from ``main.py``'s no-argv
branch — Flet is the default/only UI).

Replicates the prior launcher's frozen-cwd handling so ``config/`` resolves
for a later ``run_pipeline``, then runs the Flet shell. Because the shipped exe is
**windowed / no-console**, a boot failure can't print to a console — so the legacy
app-data migration, log-sink setup, import + ``ft.run`` are wrapped in an
early-failure path that (a) writes the FULL traceback to the ETL log sink and
(b) shows a PLAIN-LANGUAGE error (the traceback goes to the LOG ONLY, never the
dialog), then exits non-zero. The window can never die silently — including when
the profile itself is locked or permission-denied at migration / log-open time.

The pure helpers (``resolve_frozen_cwd``, ``resolve_log_path``,
``format_user_error``) are factored out and unit-tested; the ``ft.run`` glue and
the dialog rendering are thin and coverage-omitted.
"""

from __future__ import annotations

import contextlib
import os
import sys
import traceback
from pathlib import Path

from src.utils.logger import get_logger
from src.utils.paths import (
    MachineScopeRefused,
    MachineScopeRefusedReason,
    assert_runs_writable,
    handshake_dir,
    migrate_legacy_data_dir,
    pin_data_dir,
    user_log_file,
)
from src.utils.version import startup_banner

_LOG_NAME = "etl_tool.log"

# Plain-language cause for a refused shared (machine-scoped) profile — one per bounded
# reason, so the dialog can say WHAT is wrong instead of showing an enum value to a
# non-technical admin. Keyed on the reason rather than on ``str(exc)`` (the exception's
# own sentence is for the log). Plan 0049 S-1b's auto-grant screen reuses this map.
_MACHINE_SCOPE_CAUSES = {
    MachineScopeRefusedReason.SWITCH_UNREADABLE: "Windows would not let DistrictSync read this computer's shared-settings setting.",
    MachineScopeRefusedReason.MISSING: "The shared folder is not there.",
    MachineScopeRefusedReason.NOT_A_DIRECTORY: "Something other than a folder is in its place.",
    MachineScopeRefusedReason.REPARSE: "The shared folder is a shortcut or link to somewhere else.",
    MachineScopeRefusedReason.FOREIGN_OWNER: "The shared folder is not owned by this computer's administrators.",
    MachineScopeRefusedReason.INHERITED_ACL: "The shared folder's permissions were never locked down.",
    MachineScopeRefusedReason.INACCESSIBLE: "Windows would not let DistrictSync check the shared folder's permissions.",
    MachineScopeRefusedReason.OPEN_ACE: "The shared folder is readable by everyone who uses this computer.",
    MachineScopeRefusedReason.REDIRECTED: "Something in this computer's environment is redirecting where shared settings are kept.",
    MachineScopeRefusedReason.RUNS_UNWRITABLE: "Your account can open the shared folder but cannot save its run log there yet.",
}


def boot_logging() -> None:
    """Configure the shared file-log sink for the UI session (deferred from import).

    A Flet session that never configured logging would run silently — its diagnostics
    (and, from Slice 4b, its run records) would go nowhere. Call this once at launch so
    the UI writes to the same ``etl_tool.log`` sink as the CLI and scheduled runs. The
    sink path resolves through ``paths.user_data_dir()`` at call time (single seam).
    Opens the session with the shared version + data-dir banner (Observability P0).
    """
    get_logger("src.ui_flet").info(startup_banner())


def boot_profile() -> None:
    """Prove this session can write its run folder, then open the log sink.

    Called by ``main`` right after :func:`~src.utils.paths.pin_data_dir` (a refused shared
    profile raises there), inside its safety net:

    * :func:`~src.utils.paths.assert_runs_writable` (DSYNC-117) — a machine-scoped session that
      cannot create a file in ``runs/`` raises a TYPED refusal, which ``main`` routes to the
      one-time grant window. This is how an administrator granted by an earlier build (the root
      only) is offered the grant again, and the repaired grant now covers ``runs/``;
    * :func:`boot_logging` — never raises for a log it cannot open (``logger.get_logger`` falls
      back), so the window never ends in a Python traceback over its own log file.
    """
    assert_runs_writable()
    boot_logging()


def resolve_frozen_cwd() -> Path | None:
    """The directory to ``chdir`` into when frozen (PyInstaller ``_MEIPASS``), else None.

    Pure/inspectable: returns the path WITHOUT performing the chdir, so it's
    testable. A frozen one-file exe extracts to a temp dir and the
    scheduled-task runtime has cwd ``%SystemRoot%\\System32``, so
    ``config/`` only resolves after chdir'ing to the bundle root.
    """
    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS)  # type: ignore[attr-defined]
    return None


def resolve_bundled_client(bundle_root: Path | None, *, windows: bool | None = None) -> Path | None:
    """The Flet client folder shipped INSIDE a one-folder Windows build, else None (DSYNC-60).

    A one-folder build carries the client at ``<bundle>/flet_view`` and points ``FLET_VIEW_PATH``
    at it, so ``flet.exe`` is a signable file in the install tree and nothing is extracted into
    ``~/.flet`` at first launch (plan 0041 Goal 4). The one-file exe, macOS, Linux and a source
    checkout carry no such folder, so this returns None for them and nothing changes.

    Pure/inspectable: returns the path WITHOUT touching the environment.
    """
    if bundle_root is None:
        return None
    if windows is None:
        windows = sys.platform == "win32"
    if not windows:
        return None
    client = bundle_root / "flet_view"
    return client if (client / "flet.exe").is_file() else None


def resolve_log_path() -> Path:
    """Canonical ETL log path — the same sink the ETL writes to.

    Reuses ``src/utils/paths.user_log_file()`` (single source of truth) so the
    early-failure traceback lands where Run History / support already look.

    When the profile itself was REFUSED (a machine-scoped install whose shared folder is
    missing or untrusted — plan 0049 D0), ``user_log_file()`` re-raises that refusal, and
    the traceback falls back to the always-resolvable per-user ``handshake_dir()``. The
    bare-filename last resort stays for the case it was written for — ``paths.py`` itself
    broken — where re-deriving the app-data location here would duplicate the seam; in a
    frozen exe that filename lands in a ``_MEIPASS`` temp dir that is deleted on exit, so
    it is a genuine last resort, not a good answer.
    """
    try:
        return user_log_file()
    except MachineScopeRefused:
        try:
            return handshake_dir() / _LOG_NAME
        except Exception:
            return Path(_LOG_NAME)
    except Exception:
        return Path(_LOG_NAME)


def format_user_error(exc: BaseException) -> str:
    """A short, plain-language message for the failure dialog (NO traceback).

    The traceback is for the log; the dialog is for a non-technical admin. Names
    where the details went so they (or support) can find them.

    A refused shared profile gets its OWN copy: the generic message's reassurance
    ("your scheduled nightly sync is not affected — it runs separately") is FALSE for
    exactly this failure — the nightly reads the same shared folder and fails the same
    way — and a true sentence is worth more here than a calm one.
    """
    if isinstance(exc, MachineScopeRefused) and exc.reason is MachineScopeRefusedReason.RUNS_UNWRITABLE:
        # DSYNC-117 review F3: the shared folder is fine and the nightly's own account holds Modify on
        # runs by its descriptor, so the nightly IS unaffected; and the runs log was never written —
        # the record went to the per-user handshake log, so that is the path to name.
        return (
            "DistrictSync couldn't open its window.\n\n"
            "This computer shares DistrictSync's settings between accounts, and Windows has not yet "
            "given your account permission to save in the shared folder's run log:\n"
            f"{exc.path}\n\n"
            "Your scheduled nightly sync is not affected — it runs as its own account. An administrator "
            "can open DistrictSync once and approve the Windows prompt to give your account access.\n\n"
            f"Technical details were saved to:\n{handshake_dir() / _LOG_NAME}\n\n"
            "Please share that file with support if this keeps happening."
        )
    log_path = resolve_log_path()
    if isinstance(exc, MachineScopeRefused):
        cause = _MACHINE_SCOPE_CAUSES.get(exc.reason, "DistrictSync could not use the shared folder on this computer.")
        return (
            "DistrictSync couldn't open its window.\n\n"
            "This computer shares DistrictSync's settings between accounts, and the shared "
            f"folder can't be used:\n{exc.path}\n\n"
            f"{cause}\n\n"
            "Your nightly sync uses the same folder, so it is affected too. An administrator "
            "needs to repair the folder — nothing was changed.\n\n"
            f"Technical details were saved to:\n{log_path}\n\n"
            "Please share that file with support."
        )
    return (
        "DistrictSync couldn't open its window.\n\n"
        "Your scheduled nightly sync is not affected — it runs separately.\n\n"
        f"Technical details were saved to:\n{log_path}\n\n"
        "Please share that file with support if this keeps happening."
    )


#: Plan 0055 M2b: what the admin is told when the first-run window itself cannot open.
MACHINE_SETUP_WINDOW_FALLBACK = (
    "DistrictSync is installed for the whole computer but has not been set up yet, and its setup window could not "
    "open. An administrator can run DistrictSync.exe --machine-setup --updates notify from a command prompt."
)


def offers_grant_window(exc: BaseException) -> bool:
    """Whether this boot failure is the one a ONE-TIME Windows grant can fix (0049 S-1b-ii.2).

    A second administrator on a machine-scoped install is refused the shared folder's
    security descriptor — ``MachineScopeRefusedReason.INACCESSIBLE`` — and an additive ace
    is the whole fix. Every other refusal describes a folder a grant cannot repair, and the
    elevated op refuses those outright; they keep the plain-language repair dialog.

    Branches on the TYPED reason (through :func:`src.ui_flet.grant_access.offers_grant`),
    never on ``str(exc)``. The import is lazy for the same reason every other import in this
    module is: a boot path must not pull the scheduler in before it needs it.
    """
    if not isinstance(exc, MachineScopeRefused):
        return False
    from src.ui_flet.grant_access import offers_grant

    return offers_grant(exc.reason)


def _write_traceback(exc: BaseException) -> None:
    """Append the full traceback to the ETL log sink (best-effort, never raises).

    DSYNC-117: when that sink cannot be opened (a session that cannot write ``runs/``), the record
    goes to the per-user handshake folder instead — the same declared exception the log sink falls
    back to — rather than being lost.
    """
    try:
        from src.utils.redact import redact  # noqa: PLC0415 - best-effort crash path

        text = redact("".join(traceback.format_exception(type(exc), exc, exc.__traceback__)))
    except Exception:  # noqa: BLE001 - review F4: this record must never raise
        # Without redaction the body is skipped, never written raw: a traceback can carry an
        # account name (plan 0055 N1). The exception TYPE alone is still worth recording.
        text = f"{type(exc).__name__} (details withheld: the log could not be redacted)\n"
    candidates = [resolve_log_path]
    candidates.append(lambda: handshake_dir() / _LOG_NAME)
    for candidate in candidates:
        try:
            log_path = candidate()
            log_path.parent.mkdir(parents=True, exist_ok=True)
            with open(log_path, "a", encoding="utf-8") as fh:
                fh.write("\n=== DistrictSync Flet UI failed to launch ===\n")
                fh.write(text)
            return
        except Exception:  # nosec B112 — logging the failure must never mask the original failure
            continue


def _show_error_dialog(message: str, *, log_folder: bool = True) -> None:  # pragma: no cover - view glue
    """Show a minimal plain-language error window, falling back to tkinter/stderr.

    Tried in order so the no-console exe always surfaces *something*: a minimal
    Flet error window; then a ``tkinter`` messagebox (covers the case where Flet
    itself failed to import); finally stderr.
    """
    try:
        import flet as ft

        def _err(page: ft.Page) -> None:
            page.title = "DistrictSync"
            page.window.width = 520
            page.window.height = 320
            # The boot-error window may be up BECAUSE an app module failed to import: the icon is best-effort here.
            try:
                from src.ui_flet.components import brand_window

                brand_window(page)
            except Exception:  # nosec B110 - a missing icon must never hide the error
                pass

            # Flet 0.85.3 `Window.destroy()` is a coroutine — a synchronous call is an
            # un-awaited no-op (Close would do nothing). Await it via an async handler;
            # `os._exit(0)` is the fallback so the boot-error window can always close.
            async def _close(_e: ft.ControlEvent) -> None:
                try:
                    await page.window.destroy()
                except Exception:
                    os._exit(0)

            def _open_logs(_e: ft.ControlEvent) -> None:
                # Best-effort (0032 T1 #9): open the folder holding the traceback so the
                # admin can hand the log to support without hunting for the path (which
                # stays readable in the selectable message text if this fails). Imported
                # lazily — this dialog is the "boot failed" path, so keep its needs minimal.
                try:
                    from src.ui_flet.convert_output import open_folder

                    open_folder(str(resolve_log_path().parent))
                except Exception:  # nosec B110 — the log path stays visible in the dialog text
                    pass

            page.add(
                ft.Container(
                    padding=ft.Padding(left=28, top=28, right=28, bottom=28),
                    content=ft.Column(
                        spacing=14,
                        controls=[
                            ft.Text("DistrictSync", size=20, weight=ft.FontWeight.W_800),
                            ft.Text(message, size=14, selectable=True),
                            ft.Row(
                                spacing=12,
                                controls=[
                                    ft.FilledButton("Close", on_click=_close),
                                    *([ft.TextButton("Open log folder", on_click=_open_logs)] if log_folder else []),
                                ],
                            ),
                        ],
                    ),
                )
            )

        ft.run(_err)
        return
    except Exception:  # nosec B110 — cascade to the next fallback if Flet can't show a window
        pass

    try:
        import tkinter
        from tkinter import messagebox

        root = tkinter.Tk()
        root.withdraw()
        messagebox.showerror("DistrictSync", message)
        root.destroy()
        return
    except Exception:  # nosec B110 — cascade to stderr if tkinter is unavailable too
        pass

    print(message, file=sys.stderr)


def main() -> None:  # pragma: no cover - view glue (ft.run + dialog)
    """Launch the Flet shell with an early-failure safety net."""
    frozen_cwd = resolve_frozen_cwd()
    if frozen_cwd is not None:
        os.chdir(frozen_cwd)
        # One-folder Windows build: use the client shipped beside the exe, never the
        # per-user cache. Set unconditionally so a stray FLET_VIEW_PATH in the
        # environment cannot redirect an installed copy to some other flet.exe.
        bundled_client = resolve_bundled_client(frozen_cwd)
        if bundled_client is not None:
            os.environ["FLET_VIEW_PATH"] = str(bundled_client)

    try:
        # Relocate a legacy ~/.districtsync profile, THEN open the log sink in the
        # post-migration location — both inside the safety net so a locked or
        # permission-denied profile surfaces the plain-language error dialog instead
        # of dying silently before the window ever opens. ``_write_traceback`` stays
        # independent: it re-resolves the log path itself (falling back to the legacy
        # dir), so it still records the traceback even if ``boot_logging`` was the
        # thing that failed.
        # Plan 0055 M2b: a machine-wide install that has not been set up shows ONLY the first-run machine setup
        # step, before the legacy migration, the pin and the log sink, so nothing is written into one person's
        # profile. The step re-launches the app once the shared profile is in use.
        from src.scheduler.machine_setup import needs_machine_setup

        if needs_machine_setup():
            from src.ui_flet.machine_setup_window import show_machine_setup_window

            if show_machine_setup_window():
                return
            _show_error_dialog(MACHINE_SETUP_WINDOW_FALLBACK, log_folder=False)  # that button would create a profile
            return
        # DSYNC-119 review F3: a window the USER started elevated skips the legacy migration and the orphan sweep
        # (best-effort file work in user-writable places, which --elevated-apply is dispatched above main.py's
        # preamble to avoid); the next unelevated start does both. The log sink is kept. Same rule as main._cli.
        from src.scheduler.windows import skips_profile_housekeeping

        if not skips_profile_housekeeping():
            migrate_legacy_data_dir()
        # Resolve the data directory ONCE, before the sink opens inside it (plan 0049 D0)
        # — so the banner reports the profile this session will actually use, and a
        # machine-scope refusal surfaces in the dialog below instead of deep inside the
        # log setup. Inert with the switch off. DSYNC-117: a session that cannot write
        # ``runs/`` is refused here too, and offered the grant below.
        pin_data_dir()
        boot_profile()

        # Best-effort sweep of any orphaned elevation-handshake files (D5) — never fatal. Skipped when elevated.
        if not skips_profile_housekeeping():
            from src.scheduler.elevation import sweep_orphans

            sweep_orphans()

        import flet as ft

        from src.ui_flet import shell

        assets_dir = str(Path(__file__).parent / "assets")
        ft.run(shell.main, assets_dir=assets_dir if Path(assets_dir).exists() else None)
    except Exception as exc:
        _write_traceback(exc)
        # A second administrator on a machine-scoped install gets the auto-grant window
        # instead of the repair dialog (0049 S-1b-ii.2 / D5): the folder is fine, Windows
        # simply has not been told about this account. The sink is re-opened first (the
        # normal one never got configured — the pin raised above it), so the grant attempt
        # is in a real log file; ``resolve_log_path`` already falls back to the always
        # resolvable per-user handshake dir when the profile itself refuses. On a successful
        # grant the window re-execs and this process never returns.
        if offers_grant_window(exc):
            # A missing log must never cost the admin the window itself.
            with contextlib.suppress(Exception):
                get_logger("src.ui_flet", log_file=resolve_log_path())
            from src.ui_flet.grant_window import show_grant_window

            if show_grant_window():
                sys.exit(1)
        _show_error_dialog(format_user_error(exc))
        sys.exit(1)


if __name__ == "__main__":
    main()
