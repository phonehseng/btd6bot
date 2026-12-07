"""Keeping the game model current across game updates (2026-12-04 and later).

The 2026-12-04 update broke tools/decode_sim_model.py ("Load: expected one
final Int32"): Cpp2IL listed the grown Load routine only in part, so the
decoder now reads the rest of Load from GameAssembly.dll's machine code.
And the bot never called gamemodel.refresh(), so it played the update with
the 2026-10-22 prices. These tests cover:

  * the small x86-64 decoder, on hand-assembled code in a hand-made PE file;
  * when a refresh is due (new model bundle, new GameAssembly.dll, new
    extract version) and that it is skipped when nothing changed;
  * that the runner refreshes at start-up and restarts on a new extraction;
  * both real loader formats, when the cached copies of the game files are
    on this machine (skipped otherwise): the 2026-10-22 build with its own
    Cpp2IL output, and the 2026-12-04 build with the default one.
"""
import importlib.util
import json
import struct
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

_spec = importlib.util.spec_from_file_location("decode_sim_model", ROOT / "tools" / "decode_sim_model.py")
D = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(D)

CACHE = Path.home() / ".btd6bot_cache"
OLD_CPP2IL = D.Cpp2ILOutput(out=CACHE / "il2cpp" / "out.old-20261022",
                            dll=CACHE / "il2cpp" / "in" / "GameAssembly.dll.old-20261022")
OLD_BUNDLE = CACHE / "bundles" / "game_model_assets_all_69b103c64d8d80e0b05c09896f676c56.bundle"
NEW_BUNDLE = CACHE / "bundles" / "game_model_assets_all_256f9f057df0657a142d497b86177d74.bundle"
NEW_DLL_SHA1 = "89fb5e983685e6dd6df35a6a3a834824b1207be8"     # GameAssembly.dll of 2026-12-04


# ---------------------------------------------------------------------------
# The x86-64 decoder
# ---------------------------------------------------------------------------

IMAGE_BASE = 0x180000000
SECTION_RVA = 0x1000
SECTION_RAW = 0x200


def tiny_pe(code):
    """A minimal PE32+ file: headers and one section holding `code` at
    rva 0x1000 (file offset 0x200). Enough for pe_sections and image_base."""
    pe = 0x40
    head = bytearray(SECTION_RAW)
    head[0:2] = b"MZ"
    struct.pack_into("<I", head, 0x3C, pe)
    head[pe:pe + 4] = b"PE\0\0"
    optional_size = 0xF0
    struct.pack_into("<HHIIIHH", head, pe + 4, 0x8664, 1, 0, 0, 0, optional_size, 0x22)
    struct.pack_into("<H", head, pe + 24, 0x20B)                     # PE32+
    struct.pack_into("<Q", head, pe + 24 + 24, IMAGE_BASE)
    table = pe + 24 + optional_size
    struct.pack_into("<8sIIII", head, table, b".text", len(code), SECTION_RVA, len(code), SECTION_RAW)
    return bytes(head) + bytes(code)


def call(at, target):
    """`call target` placed at rva `at` (5 bytes)."""
    return b"\xE8" + struct.pack("<i", target - (at + 5))


def test_decoder_turns_loader_code_into_isil():
    # One "Set" step of Load as the 2026-12-04 build compiles it:
    #   mov rdi, rcx ; mov rdx, [rdi+10h] ; test rdx, rdx ; je far ;
    #   mov ecx, 0Fh ; call <virtual invoke> ; mov ebx, eax ; ... ;
    #   xor r9d, r9d ; mov r8d, eax ; mov edx, ebx ; mov rcx, rdi ;
    #   call Set_v_Thing_Fields ; ret
    invoke, set_thing = 0x3F40, 0x2000
    code = bytearray(b"\x48\x8B\xF9")                       # mov rdi, rcx
    code += b"\x48\x8B\x57\x10"                             # mov rdx, [rdi+10h]
    code += b"\x48\x85\xD2"                                 # test rdx, rdx
    code += b"\x0F\x84" + struct.pack("<i", 0x100)          # je (an error path further on)
    for reg in (b"\xBB", b"\xB8"):                          # two reads: start, count
        code += b"\xB9\x0F\x00\x00\x00"                     # mov ecx, 0Fh (slot 15)
        code += call(SECTION_RVA + len(code), invoke)
        code += b"\x8B\xD8" if reg == b"\xBB" else b""      # mov ebx, eax
        code += b"\x48\x8B\x57\x10"                         # mov rdx, [rdi+10h]
    code += b"\x45\x33\xC9\x44\x8B\xC0\x8B\xD3\x48\x8B\xCF"  # xor r9d,r9d; mov r8d,eax; mov edx,ebx; mov rcx,rdi
    code += call(SECTION_RVA + len(code), set_thing)
    code += b"\xC3" + b"\xCC" * 0x110                       # ret, then padding
    with tempfile.TemporaryDirectory() as tmp:
        dll = Path(tmp) / "GameAssembly.dll"
        dll.write_bytes(tiny_pe(code))
        body = D.binary_isil(dll, SECTION_RVA)
    ops = [(op, args) for _, op, args in body]
    assert ops[0] == ("Move", "rdi, rcx") and ops[1] == ("Move", "rdx, [rdi+16]")
    assert ("Move", "rcx, 15") in ops and ("Move", "r9, 0") in ops
    assert ops[-2] == ("Call", f"0x{IMAGE_BASE + set_thing:X}") and ops[-1] == ("Return", "")
    # Walk sees the two reads (slot 15 = ReadInt32) and then the call
    layout = {"reader": 16, "table": 24, "index": 32}
    by_number = {15: "ReadInt32"}
    walk = D.Walk(body, layout, {}, by_number, None)
    kinds = [e[0] if e[0] != "read" else e[2] for e in walk.events]
    assert kinds == ["ReadInt32", "ReadInt32", "call"]


def test_decoder_refuses_unknown_code():
    with tempfile.TemporaryDirectory() as tmp:
        dll = Path(tmp) / "GameAssembly.dll"
        dll.write_bytes(tiny_pe(b"\x48\x8B\xF9\x0F\x0B\xC3"))      # ud2 is not in its table
        try:
            D.binary_isil(dll, SECTION_RVA)
        except ValueError as e:
            assert "unknown instruction" in str(e)
        else:
            raise AssertionError("an unknown instruction must stop the decoder")


def test_isil_completeness():
    assert D.isil_is_complete([(1, "Move", "rdi, rcx"), (2, "Return", "")])
    assert not D.isil_is_complete([(1, "Move", "rdi, rcx"), (2, "Call", "0x180003F40")])


# ---------------------------------------------------------------------------
# When to refresh
# ---------------------------------------------------------------------------

def test_needs_refresh():
    same = {"bundle": "game_model_a.bundle", "version": D.EXTRACT_VERSION, "game_assembly_sha1": "aa"}
    assert D.needs_refresh(same, "game_model_a.bundle", "aa") is None
    assert D.needs_refresh(same, "game_model_a.bundle", None) is None           # no game folder
    assert "bundle changed" in D.needs_refresh(same, "game_model_b.bundle", "aa")
    assert "GameAssembly" in D.needs_refresh(same, "game_model_a.bundle", "bb")
    assert "extract version" in D.needs_refresh({**same, "version": 1}, "game_model_a.bundle", "aa")
    assert D.needs_refresh({}, "game_model_a.bundle", "aa") == "no previous extraction"
    # an extraction from before the DLL was recorded is not redone for that alone
    old = {"bundle": "game_model_a.bundle", "version": D.EXTRACT_VERSION}
    assert D.needs_refresh(old, "game_model_a.bundle", "aa") is None


class Patched:
    """Replace attributes of the decoder module for one test."""

    def __init__(self, **values):
        self.values, self.saved = values, {}

    def __enter__(self):
        for k, v in self.values.items():
            self.saved[k] = getattr(D, k)
            setattr(D, k, v)

    def __exit__(self, *exc):
        for k, v in self.saved.items():
            setattr(D, k, v)


def fake_refresh(source, dll_sha1, bundle="game_model_new.bundle", extract=None):
    """Run D.refresh against a temporary source.json; returns (result, calls).
    extract: stands in for D.extract (default: records the call)."""
    calls = []
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp)
        if source is not None:
            (out / "source.json").write_text(json.dumps(source), encoding="utf-8")
        with Patched(OUT_DIR=out,
                     _find_install=lambda: Path(tmp),
                     find_bundles=lambda install=None: {"model": Path(tmp) / bundle},
                     game_binaries=lambda install: (Path(tmp) / "GameAssembly.dll", None),
                     file_sha1=lambda path: dll_sha1,
                     unity_version=lambda bundle: "6000.3.28f1",
                     current_cpp2il=lambda install, unity: calls.append("cpp2il") or D.DEFAULT_CPP2IL,
                     extract=extract or (lambda bundles, cpp2il=None: calls.append("extract")),
                     refresh_derived=lambda: calls.append("derived")):
            result = D.refresh()
    return result, calls


def test_refresh_runs_only_when_the_game_changed():
    current = {"bundle": "game_model_new.bundle", "version": D.EXTRACT_VERSION, "game_assembly_sha1": "aa"}
    assert fake_refresh(current, "aa") == (False, [])
    assert fake_refresh(current, "bb") == (True, ["cpp2il", "extract", "derived"])
    assert fake_refresh({**current, "bundle": "game_model_old.bundle"}, "aa")[0] is True
    assert fake_refresh(None, "aa")[0] is True


def test_refresh_keeps_the_old_data_when_decoding_fails():
    def broken(bundles, cpp2il=None):
        raise ValueError("Load: expected one final Int32 (index of the GameModel)")
    result, calls = fake_refresh({"bundle": "game_model_old.bundle"}, "aa", extract=broken)
    assert result is False and "derived" not in calls


# ---------------------------------------------------------------------------
# The bot refreshes at start-up
# ---------------------------------------------------------------------------

def test_runner_refreshes_and_watches_the_model_stamp():
    from btd6bot import gamemodel, runner
    called = []
    saved = gamemodel.refresh
    gamemodel.refresh = lambda install=None: called.append(True) or False
    try:
        runner.Bot._refresh_game_model(object())
    finally:
        gamemodel.refresh = saved
    assert called == [True]
    # a fresh extraction rewrites source.json; the code stamp must see it
    import inspect
    assert '"game_model" / "source.json"' in inspect.getsource(runner._code_stamp)
    assert "_refresh_game_model()" in inspect.getsource(runner.Bot._refresh_map_geometry)


# ---------------------------------------------------------------------------
# Both real formats (cached game files; skipped when they are missing)
# ---------------------------------------------------------------------------

def _have(*paths):
    return all(Path(p).exists() for p in paths)


def test_old_format_still_decodes():
    if not _have(OLD_BUNDLE, OLD_CPP2IL.isil_file, OLD_CPP2IL.dll):
        print("skip: no cached 2026-10-22 build")
        return
    program = D.LoaderProgram(cpp2il=OLD_CPP2IL)
    assert D.isil_is_complete(program.isil["Load"])          # listed whole: no binary reading
    assert "Create_Model_Records" not in {s[0] for s in program.steps}
    root, table = D.decode(D.read_sim_model(OLD_BUNDLE), program)   # raises unless every byte fits
    assert root.type == "GameModel"
    assert sum(1 for o in table if isinstance(o, D.Obj)) == 224031


def test_new_format_decodes():
    cpp2il = D.DEFAULT_CPP2IL
    if not _have(NEW_BUNDLE, cpp2il.isil_file, cpp2il.dll) or D.file_sha1(cpp2il.dll) != NEW_DLL_SHA1:
        print("skip: no cached 2026-12-04 build")
        return
    program = D.LoaderProgram(cpp2il=cpp2il)
    assert not D.isil_is_complete(program.isil["Load"])      # Cpp2IL's listing stops early
    steps = [s[0] for s in program.steps]
    assert steps[-1] == "root" and steps.count("Create_Model_Records") > 1000
    root, table = D.decode(D.read_sim_model(NEW_BUNDLE), program)
    assert root.type == "GameModel"
    assert sum(1 for o in table if isinstance(o, D.Obj)) == 238597


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for t in tests:
        t()
        print("ok ", t.__name__)
    print(f"{len(tests)} passed")
