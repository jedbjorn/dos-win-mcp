"""Fresh script interpreter. Each observation is committed before returning to the script."""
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


if __name__ == "__main__":
    main(*sys.argv[1:])
