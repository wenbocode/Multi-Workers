from __future__ import annotations

import pathlib
import subprocess
import sys
import types
import unittest

PKG_DIR = pathlib.Path(__file__).resolve().parent
if str(PKG_DIR) not in sys.path:
    sys.path.insert(0, str(PKG_DIR))

from autopilot import gate_effects  # noqa: E402


class TestGateEffectsPathlibCompat(unittest.TestCase):
    def test_path_flavour_and_pins_match_current_python_layout(self) -> None:
        pure_cls = (
            pathlib.PureWindowsPath
            if gate_effects._EXACT_PATH_CLASS is getattr(pathlib, "WindowsPath", None)
            else pathlib.PurePosixPath
        )
        expected_attr = "_flavour" if "_flavour" in pure_cls.__dict__ else "parser"
        self.assertIn(expected_attr, pure_cls.__dict__)
        self.assertIs(type(gate_effects._PATH_FLAVOUR), types.ModuleType)
        self.assertIs(gate_effects._PATH_FLAVOUR, pure_cls.__dict__[expected_attr])

        pure_pins = gate_effects._PATH_NAMESPACE_PINS[str(id(pure_cls))]
        self.assertIn(expected_attr, pure_pins)
        self.assertIs(pure_pins[expected_attr], gate_effects._PATH_FLAVOUR)

        for name in gate_effects._PATH_STR_CACHE_SLOTS + gate_effects._PATH_SEQ_CACHE_SLOTS:
            self.assertIn(name, gate_effects._PATH_SLOT_DESCRIPTORS)

    def test_exact_path_state_and_snapshot_on_warm_and_cold_paths(self) -> None:
        cold = pathlib.Path("Plugins/Sample/Source/File.cpp")
        canonical_cold, fresh_cold = gate_effects._exact_path_state(cold)
        self.assertEqual(canonical_cold, "Plugins/Sample/Source/File.cpp")
        self.assertIs(type(fresh_cold), gate_effects._EXACT_PATH_CLASS)

        warm = pathlib.Path("Plugins/Sample/Source/File.cpp")
        _ = (str(warm), warm.drive, warm.root, warm.parts, hash(warm), warm._str_normcase)
        canonical_warm, fresh_warm = gate_effects._exact_path_state(warm)
        self.assertEqual(canonical_warm, "Plugins/Sample/Source/File.cpp")
        self.assertIs(type(fresh_warm), gate_effects._EXACT_PATH_CLASS)

        nodes = [0]
        snap = gate_effects._native_path_slot_snapshot(warm, nodes)
        self.assertEqual(snap[0], "path")
        self.assertIs(snap[1], warm)
        self.assertTrue(gate_effects._native_path_slots_match(warm, snap[2]))

    def test_exact_path_rejects_subclass_and_tampered_cache(self) -> None:
        class PathSub(type(pathlib.Path())):
            pass

        with self.assertRaises(gate_effects.GateBlocked):
            gate_effects._exact_path_state(PathSub("a/b"))

        tampered = pathlib.Path("a/b")
        _ = str(tampered)
        gate_effects._PATH_SLOT_DESCRIPTORS["_str"].__set__(tampered, "tampered/path")
        with self.assertRaises(gate_effects.GateBlocked):
            gate_effects._exact_path_state(tampered)

    def test_mw_cli_ue_commands_import_and_help_succeed(self) -> None:
        mw_py = PKG_DIR / "mw.py"
        for subcmd in (["ue-deploy", "--help"], ["ue-toolchain", "targets", "--help"]):
            res = subprocess.run(
                [sys.executable, "-B", str(mw_py), *subcmd],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(res.returncode, 0, f"{subcmd} failed: {res.stderr}")


if __name__ == "__main__":
    unittest.main()
