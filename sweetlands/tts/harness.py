from lupa.lua52 import LuaRuntime

from .bundle import LUA_ROOT, build_bundle


class LuaHarness:
    def __init__(
        self,
        data: dict | None = None,
        build: dict | None = None,
        *,
        original: str = "",
        bundle: str | None = None,
    ):
        self.bundle = (
            build_bundle(data or {}, build or {}) if bundle is None else bundle
        )
        self.original = original
        self._start()

    def _start(self, objects=()):
        self.lua = LuaRuntime(unpack_returned_tuples=True)
        self.stub = self.lua.execute(
            (LUA_ROOT / "test/tts_stub.lua").read_text("utf-8")
        )
        globals_ = self.lua.globals()
        for name, value in self.stub.api.items():
            globals_[name] = value
        for spec in objects:
            self.stub.add_object(self.lua.table_from(spec, recursive=True))
        self.lua.execute(self.original + "\n" + self.bundle)

    def add_object(
        self, guid: str, *, notes="", tags=(), position=None, snap_points=()
    ):
        spec = {
            "guid": guid,
            "notes": str(notes),
            "tags": list(tags),
            "position": position,
            "snap_points": list(snap_points),
        }
        return self.stub.add_object(self.lua.table_from(spec, recursive=True))

    def advance(self, frames=1):
        self.stub.advance(frames)

    def call(self, name, *args):
        return self.lua.globals()[name](
            *(
                self.lua.table_from(arg, recursive=True)
                if isinstance(arg, (list, tuple, dict))
                else arg
                for arg in args
            )
        )

    @property
    def broadcasts(self):
        messages = self.stub.messages
        ordered = (messages[i] for i in range(1, len(messages) + 1))
        return [
            row.text
            for row in ordered
            if row.channel in {"broadcastToAll", "printToAll"}
        ]

    def save_load(self):
        saved = self.call("onSave")
        specs = self.stub.snapshot()

        def plain(value):
            if hasattr(value, "items"):
                return {k: plain(v) for k, v in value.items()}
            return value

        self._start([plain(spec) for spec in specs.values()])
        self.call("onLoad", saved)
        return saved
