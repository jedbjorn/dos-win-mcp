"""Fresh script interpreter. Each observation is committed before returning to the script.

A worker runs one script and exits. Started with `-` in place of a run id it first loads everything a
run needs and then waits for the id on standard input, so that the run does not wait for the loading.
"""
import json
import sys
import time
import traceback

from .desktop import Desktop, DesktopUnavailable, assert_interactive
from .runtime import Store, encode


class Context(Store):
    def __init__(self, path, run_id):
        super().__init__(path)
        self.run_id = run_id

    def observe(self, action, effect=False):
        self.db.execute("""UPDATE runs SET last_action=?,
                        effect=CASE WHEN ? THEN ? ELSE effect END WHERE id=?""",
                        (action, effect, action, self.run_id))

    def event(self, kind, value):
        self.db.execute("INSERT INTO events(run_id,kind,payload) VALUES (?,?,?)",
                        (self.run_id, kind, encode(value)))


class Emitter:
    def __init__(self, context):
        self._context = context

    def data(self, value):
        self._context.event("data", value)

    def image(self, frame):
        ref = self._context.put_blob(frame.png)
        self._context.event("images", {**frame.metadata, "blob_ref": ref, "bytes": len(frame.png)})

    def verified(self, observed):
        """Record a script-checked postcondition for the preceding action."""
        with self._context.db:
            self._context.db.execute("BEGIN")
            self._context.event("checks", observed)
            self._context.db.execute("UPDATE runs SET effect=NULL WHERE id=?", (self._context.run_id,))


def main(path, run_id, check_desktop):
    ctx = Context(path, run_id)
    state, error = "failed", None
    try:
        if check_desktop == "1":
            assert_interactive()
        row = ctx.db.execute("SELECT source,args FROM runs WHERE id=?", (run_id,)).fetchone()
        namespace = {"__name__": "__main__", "args": json.loads(row["args"]),
                     "win": Desktop(ctx), "emit": Emitter(ctx)}
        exec(compile(row["source"], "<execute_script>", "exec"), namespace)
        state = "completed"
    except BaseException as exc:
        if isinstance(exc, DesktopUnavailable):
            state = "unavailable"
        error = {"type": type(exc).__name__, "message": str(exc),
                 "traceback": "".join(traceback.format_exception(exc))}
        if hasattr(exc, "details"):
            error["details"] = exc.details
    finally:
        ctx.db.execute("UPDATE runs SET state=?, error=?, elapsed_ms=ROUND((?-started)*1000) WHERE id=?",
                       (state, encode(error) if error else None, time.monotonic(), run_id))
        ctx.close()


def _arrived(stream):
    """Whether a run id is already waiting on the pipe."""
    import ctypes
    import msvcrt

    waiting = ctypes.c_ulong()
    try:
        handle = ctypes.c_void_p(msvcrt.get_osfhandle(stream.fileno()))
        return bool(ctypes.windll.kernel32.PeekNamedPipe(handle, None, 0, None, ctypes.byref(waiting), None)
                    and waiting.value)
    except (OSError, ValueError):
        return False


def standby(path, check_desktop):
    """Load what a run needs, then run the one whose id arrives on standard input."""
    from . import interact, vision  # noqa: F401

    # A windowless interpreter can lack sys.stdin while still holding the pipe.
    stream = sys.stdin.buffer if sys.stdin else open(0, "rb", closefd=False)
    # UI Automation takes longest to load. A run that is already waiting loads it only if it needs it.
    if sys.platform == "win32" and not _arrived(stream):
        try:
            from .desktop import _native, _uia

            _native()
            _uia()
        except Exception:
            pass  # The run reports what is wrong when it needs the desktop.
    run_id = stream.readline().decode("ascii", "replace").strip()
    if run_id:  # Nothing arrives when the service exits first.
        main(path, run_id, check_desktop)


if __name__ == "__main__":
    if sys.argv[2] == "-":
        standby(sys.argv[1], sys.argv[3])
    else:
        main(*sys.argv[1:])
