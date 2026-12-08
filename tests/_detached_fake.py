"""A fake ``subprocess.Popen`` for the DSYNC-119 direct (detached) child: shared by its test files.

It records every launch (argv, kwargs, the bytes written to stdin, the wait's timeout), answers ``answer`` on stdout,
can time out, refuse job breakaway (``winerror`` 5) or fail to launch, and can make the stdin write BLOCK (to prove
the parent's bounded wait covers the payload write). Nothing real is started.
"""

from __future__ import annotations

import io
import subprocess
import threading

CREATE_BREAKAWAY_FROM_JOB = 0x01000000


class AccessDenied(OSError):
    winerror = 5


class Spawn:
    def __init__(self) -> None:
        self.launches: list[dict[str, object]] = []
        self.answer: bytes = b'{"ok": true, "message": ""}\n'
        self.times_out = False
        self.refuse_breakaway = False
        self.launch_error: OSError | None = None
        self.block_stdin: threading.Event | None = None  # set -> the write blocks until the event is set
        self.terminated = 0
        self.killed = 0

    def popen(self, argv, **kwargs):  # noqa: ANN001, ANN003, ANN201 - the Popen signature
        spawn = self
        flags = int(kwargs.get("creationflags", 0))
        if spawn.launch_error is not None:
            raise spawn.launch_error
        if spawn.refuse_breakaway and flags & CREATE_BREAKAWAY_FROM_JOB:
            raise AccessDenied("CreateProcess: access denied (the job forbids breakaway)")
        record: dict[str, object] = {"argv": argv, "kwargs": kwargs, "input": None, "timeout": None}
        spawn.launches.append(record)

        class _Stdin:
            def write(self, data: bytes) -> int:
                if spawn.block_stdin is not None:
                    spawn.block_stdin.wait(30)
                record["input"] = (record["input"] or b"") + data  # type: ignore[operator]
                return len(data)

            def flush(self) -> None:
                return None

            def close(self) -> None:
                record["stdin_closed"] = True

        class _Child:
            returncode = 0
            pid = 4242

            def __init__(self) -> None:
                self.stdin = _Stdin()
                self.stdout = io.BytesIO(spawn.answer)

            def wait(self, timeout=None):  # noqa: ANN001, ANN201
                record["timeout"] = timeout
                if spawn.times_out:
                    raise subprocess.TimeoutExpired(argv, timeout)
                return 0

            def poll(self):  # noqa: ANN201
                return None if spawn.times_out else 0

            def terminate(self) -> None:
                spawn.terminated += 1

            def kill(self) -> None:
                spawn.killed += 1

        return _Child()
