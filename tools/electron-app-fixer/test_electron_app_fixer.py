#!/usr/bin/env python3
"""Unit tests for electron_app_fixer.py (runs on both Linux and macOS)."""

from __future__ import annotations

import contextlib
import io
import os
import plistlib
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import electron_app_fixer as eaf  # noqa: E402


def _make_fake_app(
    parent: Path,
    name: str,
    bundle_id: str,
    exec_name: str | None = None,
    electron_framework: bool = True,
    electron_binary: bool = False,
    short_version: str = "1.0.0",
    mas_receipt: bool = False,
    binary_tag: str = "V1",
) -> Path:
    app = parent / name
    contents = app / "Contents"
    macos = contents / "MacOS"
    macos.mkdir(parents=True, exist_ok=True)

    exe = exec_name or Path(name).stem
    exec_path = macos / exe
    # Keep script free of WRAPPER_MARKER and "<exe>.real" so classify_executable treats it as a real binary.
    exec_path.write_text(f'#!/bin/sh\nprintf "%s|%s\\n" "{binary_tag}" "$*"\n', encoding="utf-8")
    os.chmod(exec_path, 0o755)

    if electron_framework:
        (contents / "Frameworks" / "Electron Framework.framework").mkdir(parents=True, exist_ok=True)

    if electron_binary:
        e_bin = macos / "Electron"
        if not e_bin.exists():
            e_bin.write_text('#!/bin/sh\nprintf "ELECTRON|%s\\n" "$*"\n', encoding="utf-8")
            os.chmod(e_bin, 0o755)

    if mas_receipt:
        receipt_dir = contents / "_MASReceipt"
        receipt_dir.mkdir(parents=True, exist_ok=True)
        (receipt_dir / "receipt").write_bytes(b"receipt")

    info = {
        "CFBundleIdentifier": bundle_id,
        "CFBundleName": Path(name).stem,
        "CFBundleExecutable": exe,
        "CFBundleVersion": "100",
        "CFBundleShortVersionString": short_version,
    }
    with (contents / "Info.plist").open("wb") as fh:
        plistlib.dump(info, fh)

    return app


def _target_for(app_path: Path, exec_name: str | None = None) -> dict[str, object]:
    return {
        "path": app_path,
        "name": app_path.name,
        "display_name": app_path.stem,
        "exec_name": exec_name if exec_name is not None else app_path.stem,
        "bundle_id": "com.example.test",
        "version": "100",
        "short_version": "1.0.0",
        "explicit": False,
    }


class TestElectronAppFixer(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name).resolve()
        self.apps_dir = self.root / "Applications"
        self.user_apps_dir = self.root / "UserApplications"
        self.other_dir = self.root / "Other"
        self.apps_dir.mkdir(parents=True, exist_ok=True)
        self.user_apps_dir.mkdir(parents=True, exist_ok=True)
        self.other_dir.mkdir(parents=True, exist_ok=True)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _config(self, **overrides: object) -> dict:
        cfg = eaf.load_config(self.root / "nonexistent.json")
        cfg["scan_dirs"] = [str(self.apps_dir), str(self.user_apps_dir)]
        cfg["nested_app_globs"] = []
        cfg.update(overrides)
        return cfg

    def test_discovery_recursive_symlinks_pruning_and_exclusions(self) -> None:
        # Framework-based Electron app with a nested Helper.app that MUST be pruned.
        vscode = _make_fake_app(self.apps_dir, "Visual Studio Code.app", "com.microsoft.VSCode")
        _make_fake_app(
            vscode / "Contents" / "Frameworks",
            "Code Helper.app",
            "com.microsoft.VSCode.helper",
            electron_framework=True,
        )

        # App inside a subfolder detected via Contents/MacOS/Electron (no framework dir).
        subfolder = self.apps_dir / "Dev Tools"
        _make_fake_app(
            subfolder,
            "BareElectron.app",
            "com.example.bare",
            exec_name="Electron",
            electron_framework=False,
            electron_binary=True,
        )

        # Symlinked Electron app inside UserApplications, plus a symlink loop.
        real_sym_app = _make_fake_app(self.other_dir, "LinkedApp.app", "com.example.linked")
        os.symlink(real_sym_app, self.user_apps_dir / "LinkedApp.app")
        os.symlink(self.user_apps_dir, self.user_apps_dir / "Loop")

        # Duplicate symlink pointing to Visual Studio Code.app should deduplicate cleanly.
        os.symlink(vscode, self.user_apps_dir / "VSCodeLink.app")

        # Non-Electron app and explicit include_apps non-Electron app.
        _make_fake_app(self.apps_dir, "Safari.app", "com.apple.Safari", electron_framework=False)
        explicit_app = _make_fake_app(
            self.other_dir,
            "CustomCEF.app",
            "com.example.cef",
            electron_framework=False,
        )

        # Default excluded peripherals (including Logi Options+.app), OpenCore-Patcher, and MAS app.
        _make_fake_app(self.apps_dir, "Jabra Direct.app", "com.jabra.direct")
        _make_fake_app(self.apps_dir, "Logi Tune.app", "com.logitech.logitune")
        _make_fake_app(self.apps_dir, "logioptionsplus.app", "com.logi.optionsplus")
        _make_fake_app(self.apps_dir, "Logi Options+.app", "com.logi.optionsplus.ui")
        _make_fake_app(self.apps_dir, "OpenCore-Patcher.app", "com.dortania.opencore-legacy-patcher")
        _make_fake_app(self.apps_dir, "StoreApp.app", "com.example.store", mas_receipt=True)

        # Simulated /System/ app must be skipped.
        fake_sys_app = _make_fake_app(self.apps_dir, "SystemElectron.app", "com.apple.syselectron")
        orig_is_sys = eaf._is_under_system

        def _patched_is_sys(p: Path) -> bool:
            return p == fake_sys_app or orig_is_sys(p)

        with mock.patch.object(eaf, "_is_under_system", side_effect=_patched_is_sys):
            targets, skipped = eaf.discover_electron_apps(self._config(include_apps=[str(explicit_app)]))

        self.assertEqual(
            [t["name"] for t in targets],
            ["BareElectron.app", "CustomCEF.app", "LinkedApp.app", "Visual Studio Code.app"],
        )
        skipped_map = {s["name"]: s["reason"] for s in skipped}
        self.assertEqual(
            skipped_map,
            {
                "Jabra Direct.app": "excluded_app_name",
                "Logi Options+.app": "excluded_app_name",
                "Logi Tune.app": "excluded_app_name",
                "logioptionsplus.app": "excluded_app_name",
                "OpenCore-Patcher.app": "excluded_app_name",
                "StoreApp.app": "mac_app_store_receipt",
            },
        )

        # Verify _is_under_system directly on real /System paths too.
        self.assertTrue(eaf._is_under_system(Path("/System/Applications/Test.app")))
        self.assertFalse(eaf._is_under_system(Path("/Applications/Test.app")))

        # include_peripherals=True re-enables the 4 peripherals while keeping OpenCore-Patcher excluded.
        with mock.patch.object(eaf, "_is_under_system", side_effect=_patched_is_sys):
            t_periph, s_periph = eaf.discover_electron_apps(self._config(), include_peripherals=True)
        periph_names = [t["name"] for t in t_periph]
        for expected in ("Jabra Direct.app", "Logi Tune.app", "logioptionsplus.app", "Logi Options+.app"):
            self.assertIn(expected, periph_names)
        self.assertEqual(
            {s["name"]: s["reason"] for s in s_periph},
            {"OpenCore-Patcher.app": "excluded_app_name", "StoreApp.app": "mac_app_store_receipt"},
        )

        # include_mas=True includes StoreApp.app; custom exclude_bundle_ids skips VS Code.
        with mock.patch.object(eaf, "_is_under_system", side_effect=_patched_is_sys):
            t_mas, s_mas = eaf.discover_electron_apps(
                self._config(exclude_bundle_ids=["com.microsoft.vscode", "com.dortania.opencore-legacy-patcher"]),
                include_mas=True,
            )
        self.assertIn("StoreApp.app", [t["name"] for t in t_mas])
        self.assertNotIn("Visual Studio Code.app", [t["name"] for t in t_mas])
        self.assertEqual(
            {s["name"]: s["reason"] for s in s_mas}["Visual Studio Code.app"],
            "excluded_bundle_id",
        )

    def test_patch_executes_real_binary_with_flags_and_is_idempotent(self) -> None:
        app = _make_fake_app(
            self.apps_dir,
            "My Electron App.app",
            "com.example.myelectron",
            exec_name="My Electron App",
            binary_tag="REAL-V1",
        )
        orig_bin = app / "Contents" / "MacOS" / "My Electron App"
        real_bin = app / "Contents" / "MacOS" / "My Electron App.real"
        target = _target_for(app, exec_name="My Electron App")

        res = eaf.patch_bundle(target, flags=eaf.DEFAULT_FLAGS, dry_run=False, sign_macos=False)
        self.assertEqual(res["status"], "patched")
        self.assertTrue(real_bin.is_file())
        wrapper_text = orig_bin.read_text(encoding="utf-8")
        self.assertIn(eaf.WRAPPER_MARKER, wrapper_text)
        for flag in eaf.DEFAULT_FLAGS:
            self.assertIn(flag, wrapper_text)

        # Execute wrapper directly.
        direct = subprocess.run([str(orig_bin), "--user-arg", "hello world"], check=True, capture_output=True, text=True)
        self.assertEqual(
            direct.stdout.strip(),
            "REAL-V1|--ignore-gpu-blocklist --disable-accelerated-2d-canvas --disable-gpu-rasterization --user-arg hello world",
        )

        # Execute wrapper via symlink in another directory.
        link_path = self.other_dir / "my-app-symlink"
        os.symlink(orig_bin, link_path)
        via_link = subprocess.run([str(link_path), "file.txt"], check=True, capture_output=True, text=True)
        self.assertEqual(
            via_link.stdout.strip(),
            "REAL-V1|--ignore-gpu-blocklist --disable-accelerated-2d-canvas --disable-gpu-rasterization file.txt",
        )

        # Re-running patch_bundle must be a zero-write no-op.
        before_mtime_ns = orig_bin.stat().st_mtime_ns
        res2 = eaf.patch_bundle(target, flags=eaf.DEFAULT_FLAGS, dry_run=False, sign_macos=False)
        self.assertEqual(res2["status"], "unchanged")
        self.assertEqual(orig_bin.stat().st_mtime_ns, before_mtime_ns)

    def test_upgrade_from_legacy_electron_app_fixer_sh(self) -> None:
        app = _make_fake_app(
            self.apps_dir,
            "LegacyWrapped.app",
            "com.example.legacy",
            exec_name="Electron",
            electron_framework=False,
            electron_binary=True,
            binary_tag="ORIG-BIN",
        )
        macos = app / "Contents" / "MacOS"
        orig_bin = macos / "Electron"
        real_bin = macos / "Electron.real"
        orig_bin.replace(real_bin)
        orig_bin.write_text(
            '#!/bin/bash\nDIR=$(cd "$(dirname "$0")" && pwd -P)\nexec "$DIR/Electron.real" --ignore-gpu-blocklist "$@"\n',
            encoding="utf-8",
        )
        os.chmod(orig_bin, 0o755)
        real_before = real_bin.read_bytes()

        target = _target_for(app, exec_name="Electron")
        expected = eaf.build_wrapper_script("Electron", eaf.DEFAULT_FLAGS)
        self.assertEqual(eaf.inspect_bundle_state(app, "Electron", expected)["state"], "needs_upgrade")

        res = eaf.patch_bundle(target, flags=eaf.DEFAULT_FLAGS, dry_run=False, sign_macos=False)
        self.assertEqual(res["status"], "upgraded")
        self.assertEqual(real_bin.read_bytes(), real_before)
        self.assertIn(eaf.WRAPPER_MARKER, orig_bin.read_text(encoding="utf-8"))

        run = subprocess.run([str(orig_bin), "ping"], check=True, capture_output=True, text=True)
        self.assertEqual(
            run.stdout.strip(),
            "ORIG-BIN|--ignore-gpu-blocklist --disable-accelerated-2d-canvas --disable-gpu-rasterization ping",
        )

    def test_partial_update_replaces_stale_real_binary(self) -> None:
        app = _make_fake_app(self.apps_dir, "UpdaterApp.app", "com.example.updater", binary_tag="V1-OLD")
        orig_bin = app / "Contents" / "MacOS" / "UpdaterApp"
        target = _target_for(app)

        res1 = eaf.patch_bundle(target, flags=eaf.DEFAULT_FLAGS, dry_run=False, sign_macos=False)
        self.assertEqual(res1["status"], "patched")

        # Simulate an auto-updater writing a fresh V2 binary to orig_bin while leaving V1 at .real.
        orig_bin.write_text('#!/bin/sh\nprintf "V2-NEW|%s\\n" "$*"\n', encoding="utf-8")
        os.chmod(orig_bin, 0o755)

        expected = eaf.build_wrapper_script("UpdaterApp", eaf.DEFAULT_FLAGS)
        self.assertEqual(eaf.inspect_bundle_state(app, "UpdaterApp", expected)["state"], "partial_update")

        res2 = eaf.patch_bundle(target, flags=eaf.DEFAULT_FLAGS, dry_run=False, sign_macos=False)
        self.assertEqual(res2["status"], "repatched")

        run = subprocess.run([str(orig_bin), "arg"], check=True, capture_output=True, text=True)
        self.assertEqual(
            run.stdout.strip(),
            "V2-NEW|--ignore-gpu-blocklist --disable-accelerated-2d-canvas --disable-gpu-rasterization arg",
        )

    def test_running_app_deferral_and_broken_state_safety(self) -> None:
        app = _make_fake_app(self.apps_dir, "RunningApp.app", "com.example.running", binary_tag="RUN-OK")
        target = _target_for(app)
        fake_procs = [("1234", f"{app}/Contents/MacOS/RunningApp --type=main")]

        deferred = eaf.patch_bundle(
            target,
            flags=eaf.DEFAULT_FLAGS,
            dry_run=False,
            skip_running=True,
            running_commands=fake_procs,
            sign_macos=False,
        )
        self.assertEqual(deferred["status"], "deferred_running")
        self.assertFalse((app / "Contents" / "MacOS" / "RunningApp.real").exists())

        forced = eaf.patch_bundle(
            target,
            flags=eaf.DEFAULT_FLAGS,
            dry_run=False,
            skip_running=False,
            running_commands=fake_procs,
            sign_macos=False,
        )
        self.assertEqual(forced["status"], "patched")

        # Broken state: wrapper exists but .real backup is missing.
        broken_app = _make_fake_app(self.apps_dir, "BrokenApp.app", "com.example.broken")
        broken_bin = broken_app / "Contents" / "MacOS" / "BrokenApp"
        broken_bin.write_text(eaf.build_wrapper_script("BrokenApp", eaf.DEFAULT_FLAGS), encoding="utf-8")
        os.chmod(broken_bin, 0o755)
        broken_res = eaf.patch_bundle(_target_for(broken_app), flags=eaf.DEFAULT_FLAGS, dry_run=False, sign_macos=False)
        self.assertEqual(broken_res["status"], "error")
        self.assertIn(eaf.WRAPPER_MARKER, broken_bin.read_text(encoding="utf-8"))

    def test_restore_managed_legacy_and_orphan_backup(self) -> None:
        # 1. Managed wrapper restore.
        managed = _make_fake_app(self.apps_dir, "Managed.app", "com.example.managed", binary_tag="M-ORIG")
        eaf.patch_bundle(_target_for(managed), flags=eaf.DEFAULT_FLAGS, dry_run=False, sign_macos=False)
        res_m = eaf.restore_bundle(_target_for(managed), dry_run=False, sign_macos=False)
        self.assertEqual(res_m["status"], "restored")
        self.assertFalse((managed / "Contents" / "MacOS" / "Managed.real").exists())
        run_m = subprocess.run([str(managed / "Contents" / "MacOS" / "Managed"), "x"], check=True, capture_output=True, text=True)
        self.assertEqual(run_m.stdout.strip(), "M-ORIG|x")

        # 2. Legacy ElectronAppFixer.sh wrapper restore.
        legacy = _make_fake_app(self.apps_dir, "Legacy.app", "com.example.legacy2", binary_tag="L-ORIG")
        l_orig = legacy / "Contents" / "MacOS" / "Legacy"
        l_real = legacy / "Contents" / "MacOS" / "Legacy.real"
        l_orig.replace(l_real)
        l_orig.write_text('#!/bin/bash\nDIR=$(dirname "$0")\nexec "$DIR/Legacy.real" "$@"\n', encoding="utf-8")
        os.chmod(l_orig, 0o755)
        res_l = eaf.restore_bundle(_target_for(legacy), dry_run=False, sign_macos=False)
        self.assertEqual(res_l["status"], "restored")
        self.assertFalse(l_real.exists())
        run_l = subprocess.run([str(l_orig), "y"], check=True, capture_output=True, text=True)
        self.assertEqual(run_l.stdout.strip(), "L-ORIG|y")

        # 3. Orphan backup after partial update must clean .real WITHOUT downgrading newer orig_bin.
        orphan = _make_fake_app(self.apps_dir, "Orphan.app", "com.example.orphan", binary_tag="NEW-BIN")
        o_orig = orphan / "Contents" / "MacOS" / "Orphan"
        o_real = orphan / "Contents" / "MacOS" / "Orphan.real"
        o_real.write_text('#!/bin/sh\nprintf "OLD-BIN|%s\\n" "$*"\n', encoding="utf-8")
        os.chmod(o_real, 0o755)
        res_o = eaf.restore_bundle(_target_for(orphan), dry_run=False, sign_macos=False)
        self.assertEqual(res_o["status"], "cleaned_orphan_backup")
        self.assertFalse(o_real.exists())
        run_o = subprocess.run([str(o_orig), "z"], check=True, capture_output=True, text=True)
        self.assertEqual(run_o.stdout.strip(), "NEW-BIN|z")

    def test_dry_run_and_launchd_plist_structure(self) -> None:
        app = _make_fake_app(self.apps_dir, "DryApp.app", "com.example.dry", binary_tag="DRY")
        orig_bin = app / "Contents" / "MacOS" / "DryApp"
        before_bytes = orig_bin.read_bytes()

        res_fix = eaf.patch_bundle(_target_for(app), flags=eaf.DEFAULT_FLAGS, dry_run=True, sign_macos=False)
        self.assertEqual(res_fix["status"], "patched")
        self.assertEqual(orig_bin.read_bytes(), before_bytes)
        self.assertFalse((app / "Contents" / "MacOS" / "DryApp.real").exists())

        # Also check dry-run restore after patching.
        eaf.patch_bundle(_target_for(app), flags=eaf.DEFAULT_FLAGS, dry_run=False, sign_macos=False)
        wrapped_bytes = orig_bin.read_bytes()
        res_restore = eaf.restore_bundle(_target_for(app), dry_run=True, sign_macos=False)
        self.assertEqual(res_restore["status"], "restored")
        self.assertEqual(orig_bin.read_bytes(), wrapped_bytes)
        self.assertTrue((app / "Contents" / "MacOS" / "DryApp.real").is_file())

        plist = eaf.build_launchd_plist(
            python_executable="/usr/bin/python3",
            installed_script=Path("/Library/Application Support/MacPro61-Electron-App-Fixer/electron_app_fixer.py"),
            config_path=Path("/Library/Application Support/MacPro61-Electron-App-Fixer/config.json"),
            watch_paths=["/Applications", "~/Applications"],
            log_path=Path("/Library/Logs/MacPro61-Electron-App-Fixer.log"),
            start_interval=900,
        )
        self.assertEqual(plist["Label"], eaf.LABEL)
        self.assertTrue(plist["RunAtLoad"])
        self.assertEqual(plist["StartInterval"], 900)
        self.assertEqual(plist["ThrottleInterval"], 10)
        self.assertIn("/Applications", plist["WatchPaths"])
        self.assertEqual(plist["ProgramArguments"][0], "/usr/bin/python3")
        self.assertIn("fix", plist["ProgramArguments"])
        self.assertIn("--skip-running", plist["ProgramArguments"])
        self.assertIn("--settle-seconds", plist["ProgramArguments"])

    def test_verify_checks_parent_browser_process_and_classifies_apps(self) -> None:
        good_app = _make_fake_app(self.apps_dir, "GoodElectron.app", "com.example.good")
        bad_app = _make_fake_app(self.apps_dir, "BadElectron.app", "com.example.bad")
        logi_app = _make_fake_app(self.apps_dir, "Logi Tune.app", "com.logitech.logitune")
        chrome_app = _make_fake_app(self.apps_dir, "Google Chrome.app", "com.google.Chrome", electron_framework=False)

        processes = [
            # Managed app with all 3 flags on main .real process; only --disable-gpu-rasterization forwarded to GPU child.
            (
                "100",
                "1",
                f"{good_app}/Contents/MacOS/GoodElectron.real "
                "--ignore-gpu-blocklist --disable-accelerated-2d-canvas --disable-gpu-rasterization",
            ),
            (
                "101",
                "100",
                f"{good_app}/Contents/Frameworks/GoodElectron Helper.app/Contents/MacOS/GoodElectron Helper "
                "--type=gpu-process --disable-gpu-rasterization",
            ),
            # Managed app missing flags on both parent and GPU process.
            ("200", "1", f"{bad_app}/Contents/MacOS/BadElectron"),
            (
                "201",
                "200",
                f"{bad_app}/Contents/Frameworks/BadElectron Helper.app/Contents/MacOS/BadElectron Helper "
                "--type=gpu-process",
            ),
            # Excluded peripheral app.
            ("300", "1", f"{logi_app}/Contents/MacOS/LogiTune --tray"),
            (
                "301",
                "300",
                f"{logi_app}/Contents/Frameworks/LogiTune Helper.app/Contents/MacOS/LogiTune Helper "
                "--type=gpu-process --use-gl=disabled",
            ),
            # Unmanaged Chromium browser.
            ("400", "1", f"{chrome_app}/Contents/MacOS/Google Chrome"),
            (
                "401",
                "400",
                f"{chrome_app}/Contents/Frameworks/Google Chrome Framework.framework/Helpers/Helper.app/"
                "Contents/MacOS/Helper --type=gpu-process --disable-gpu-rasterization",
            ),
        ]

        managed = {good_app.resolve(), bad_app.resolve()}
        excluded = {logi_app.resolve()}
        results = eaf.verify_running_gpu_processes(
            eaf.DEFAULT_FLAGS,
            processes=processes,
            managed_app_paths=managed,
            excluded_app_paths=excluded,
        )
        by_pid = {r["pid"]: r for r in results}

        self.assertTrue(by_pid["101"]["ok"])
        self.assertEqual(by_pid["101"]["category"], "managed")
        self.assertEqual(by_pid["101"]["parent_pid"], "100")
        self.assertEqual(by_pid["101"]["gpu_flags"], ["--disable-gpu-rasterization"])
        self.assertEqual(by_pid["101"]["parent_flags"], eaf.DEFAULT_FLAGS)

        self.assertFalse(by_pid["201"]["ok"])
        self.assertEqual(by_pid["201"]["category"], "managed")
        self.assertEqual(by_pid["201"]["missing_flags"], eaf.DEFAULT_FLAGS)

        self.assertEqual(by_pid["301"]["category"], "excluded")
        self.assertEqual(by_pid["401"]["category"], "unmanaged")

        # cmd_verify returns 0 when all managed apps are OK, even if excluded/unmanaged lack argv flags.
        ok_procs = [p for p in processes if p[0] not in {"200", "201"}]
        cfg = self._config()
        with (
            mock.patch.object(eaf, "load_config", return_value=cfg),
            mock.patch.object(eaf, "get_running_processes", return_value=ok_procs),
            contextlib.redirect_stdout(io.StringIO()) as out_ok,
            contextlib.redirect_stderr(io.StringIO()) as err_ok,
        ):
            rc_ok = eaf.main(["verify"])
        self.assertEqual(rc_ok, 0)
        self.assertIn("[OK]", out_ok.getvalue())
        self.assertIn("via main PID 100", out_ok.getvalue())
        self.assertIn("[SKIPPED] PID 301", out_ok.getvalue())
        self.assertIn("[SKIPPED] PID 401", out_ok.getvalue())
        self.assertEqual(err_ok.getvalue(), "")

        # cmd_verify --all fails when excluded/unmanaged processes are missing argv flags.
        with (
            mock.patch.object(eaf, "load_config", return_value=cfg),
            mock.patch.object(eaf, "get_running_processes", return_value=ok_procs),
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(io.StringIO()) as err_all,
        ):
            rc_all = eaf.main(["verify", "--all"])
        self.assertEqual(rc_all, 1)
        self.assertIn("[MISSING] PID 301", err_all.getvalue())
        self.assertIn("[MISSING] PID 401", err_all.getvalue())

        # cmd_verify returns 1 when a managed app is missing flags.
        with (
            mock.patch.object(eaf, "load_config", return_value=cfg),
            mock.patch.object(eaf, "get_running_processes", return_value=processes),
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(io.StringIO()) as err_bad,
        ):
            rc_bad = eaf.main(["verify"])
        self.assertEqual(rc_bad, 1)
        self.assertIn("[MISSING] PID 201", err_bad.getvalue())

    def test_nested_app_globs_discovery_and_watch_parent(self) -> None:
        discord_root = self.other_dir / "Library" / "Application Support" / "discord"
        app_version = discord_root / "app-0.0.429"
        real_discord = _make_fake_app(app_version, "Discord.app", "com.hnc.Discord")
        # Non-Electron launcher sub-bundle must NOT be discovered.
        _make_fake_app(
            app_version / "launcher",
            "Discord.app",
            "com.hnc.Discord",
            electron_framework=False,
        )
        # Fake app inside Cache/ must never be matched by the app-* glob.
        cache_dir = discord_root / "Cache"
        _make_fake_app(cache_dir, "ShouldIgnore.app", "com.example.cache")

        pattern = f"{discord_root}/app-*/*.app"
        missing_pattern = f"{self.other_dir}/Library/Application Support/discordptb/app-*/*.app"
        cfg = self._config(nested_app_globs=[pattern, missing_pattern])

        targets, skipped = eaf.discover_electron_apps(cfg)
        self.assertEqual([t["path"] for t in targets], [real_discord])
        self.assertEqual(skipped, [])
        self.assertEqual(eaf._glob_watch_parent(pattern), discord_root)

        # Ensure override_scan_dirs disables nested_app_globs scanning.
        override_targets, _ = eaf.discover_electron_apps(cfg, override_scan_dirs=[str(self.apps_dir)])
        self.assertEqual(override_targets, [])

        # Verify cmd_install --dry-run includes existing discord_root (and skips nonexistent discordptb).
        fake_scope_paths = {
            "support_dir": self.root / "support",
            "config_path": self.root / "support" / "config.json",
            "installed_script": self.root / "support" / "electron_app_fixer.py",
            "plist_path": self.root / "LaunchAgents" / "test.plist",
            "log_path": self.root / "test.log",
            "lock_path": self.root / "support" / "fixer.lock",
        }
        with (
            mock.patch.object(eaf, "scope_paths", return_value=fake_scope_paths),
            mock.patch.object(eaf, "default_scan_dirs_for_scope", return_value=[str(self.apps_dir)]),
            mock.patch.object(eaf, "default_nested_app_globs_for_scope", return_value=[pattern, missing_pattern]),
            mock.patch.object(eaf, "get_running_commands", return_value=[]),
            contextlib.redirect_stdout(io.StringIO()) as out,
        ):
            rc = eaf.main(["install", "--scope", "user", "--dry-run"])
        self.assertEqual(rc, 0)
        self.assertIn(str(discord_root), out.getvalue())
        self.assertNotIn("discordptb", out.getvalue())


if __name__ == "__main__":
    unittest.main()
