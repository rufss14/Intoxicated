import os
import sys
import struct
import subprocess
import tempfile
import threading
import time
import unittest
import zipfile
import zlib
from pathlib import Path
from unittest import mock
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import android
import desktop
import intoxicated as app
import macro_bridge
import macro_data
import nightcap
import report
import side_screen
import sober_data as data


class Tests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        env = {"HOME": tmp.name, "INTOXICATED_DIR": f"{tmp.name}/instances",
               "XDG_RUNTIME_DIR": f"{tmp.name}/runtime"}
        p = mock.patch.dict(os.environ, env)
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch.object(app, "other_sober", return_value=False)  # the user's may be open
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch.object(nightcap, "installed", return_value=False)  # tests opt in
        self.nightcap_installed = p.start()
        self.addCleanup(p.stop)

    def mark_running(self, inst):
        inst.pid_file.write_text(f"{os.getpid()} {app.start_time(os.getpid())}")

    def test_rejects_path_names(self):
        for name in ("../x", "a/b", "", ".", "..", "-x", "a\n"):
            with self.assertRaises(app.Error):
                app.Instance(name)

    def test_create_seeds_but_never_copies_cookies(self):
        sober = self.home / app.APP_DIR / "data/sober"
        (sober / "packages").mkdir(parents=True)
        (sober / "packages/x.apk").write_text("apk")
        (sober / "cookies").write_text("secret")
        app.create("alt")
        new = app.Instance("alt").home / app.APP_DIR / "data/sober"
        self.assertTrue((new / "packages/x.apk").exists())
        self.assertFalse((new / "cookies").exists())

    def test_delete_needs_yes_and_stopped(self):
        app.create("alt")
        inst = app.Instance("alt")
        with self.assertRaises(app.Error):
            app.delete("alt")
        self.mark_running(inst)
        with self.assertRaises(app.Error):
            app.delete("alt", yes=True)
        inst.pid_file.write_text(f"{os.getpid()} 1")  # reused PID counts as stopped
        app.delete("alt", yes=True)
        self.assertFalse(inst.dir.exists())

    def make(self, name, config='{"use_opengl": true}'):
        app.create(name)
        inst = app.Instance(name)
        inst.config.parent.mkdir(parents=True, exist_ok=True)
        inst.config.write_text(config)
        return inst

    def finish_session(self, inst, log, **meta):
        marker = inst.home / app.SETUP_MARKER
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.touch()
        inst.log.write_text(log)
        now = inst.log.stat().st_mtime
        inst.update(**{"session_open": True, "session_boot": app.boot_id(),
                       "last_started": int(now) - 60} | meta)
        return inst.settle()

    def test_session_end(self):
        inst = self.make("alt")
        self.assertIsNone(inst.settle())  # instance made before metadata existed
        self.assertEqual(self.finish_session(inst, "clean_exit_success"), "clean")
        self.assertIn(inst.meta["playtime"], (60, 61))
        self.assertIsNone(inst.settle())  # counted once only
        inst.update(session_open=True, last_started=1000, playtime=0)
        inst.settle(1090)  # a known end beats the log's timestamp
        self.assertEqual(inst.meta["playtime"], 90)
        self.assertEqual(self.finish_session(inst, "boom"), "unexpected")
        self.assertTrue(inst.meta["unexpected"])
        self.assertEqual(self.finish_session(inst, "boom", stop_requested=True), "clean")
        self.assertEqual(self.finish_session(inst, "boom", session_boot="old"), "clean")

    def test_config_keeps_comments_and_unknown_keys(self):
        inst = self.make("alt", '// hello\n// http://x\n{"fflags": {"A": 1}, "new": 2}')
        data.write_config(inst.config, {"use_opengl": True})
        self.assertTrue(inst.config.read_text().startswith("// hello\n// http://x\n{"))
        self.assertEqual(data.read_config(inst.config),
                         {"fflags": {"A": 1}, "new": 2, "use_opengl": True})
        with self.assertRaises(data.ConfigError):
            data.write_config(inst.config, {"fflags": {}})
        inst.config.write_text("{broken")
        with self.assertRaises(data.ConfigError):
            data.write_config(inst.config, {"use_opengl": False})
        self.assertEqual(inst.config.read_text(), "{broken")

    def test_duplicate_has_settings_but_no_login(self):
        inst = self.make("alt", '{"use_opengl": true, "use_libsecret": true}')
        storage = inst.sober / "data/sober/appData/LocalStorage"
        storage.mkdir(parents=True)
        (inst.sober / "data/sober/cookies").write_text("secret")
        inst.update(notes="private", colour="red")
        app.duplicate("alt", "copy")
        new = app.Instance("copy")
        self.assertEqual(data.read_config(new.config), {"use_opengl": True, "use_libsecret": False})
        self.assertEqual((new.meta["colour"], new.meta["notes"]), ("red", ""))
        self.assertFalse((new.sober / "data/sober/cookies").exists())
        self.assertFalse((new.sober / "data/sober/appData").exists())

    def test_rename_and_delete_update_groups(self):
        self.make("one")
        self.make("two")
        app.update_settings(groups={"g": ["one", "two"], "solo": ["one"]})
        with self.assertRaises(app.Error):
            app.rename("one", "two")
        app.rename("one", "uno")
        self.assertEqual(app.settings()["groups"], {"g": ["uno", "two"], "solo": ["uno"]})
        app.delete("uno", yes=True)
        self.assertEqual(app.settings()["groups"], {"g": ["two"]})

    def test_low_resource_restores_graphics(self):
        inst = self.make("alt", '{"graphics_optimization_mode": "quality"}')
        app.set_low_resource("alt", True)
        app.set_low_resource("alt", True)
        self.assertEqual(data.read_config(inst.config)["graphics_optimization_mode"], "performance")
        app.set_low_resource("alt", False)
        self.assertEqual(data.read_config(inst.config)["graphics_optimization_mode"], "quality")

    def test_fps_is_inherited_once_settings_exist(self):
        xml = '<a>\n<int name="FramerateCap">{}</int>\n<int name="Other">-1</int>\n</a>'
        main = self.home / app.app_data("sober")
        (main / data.FPS_FILE).parent.mkdir(parents=True)
        (main / data.FPS_FILE).write_text(xml.format(240))
        inst = self.make("alt")
        self.assertEqual((inst.fps, inst.meta["pending_fps"]), (240, 240))
        inst.apply_fps(240)  # first start: Roblox has not written its file
        self.assertEqual(inst.meta["pending_fps"], 240)
        path = inst.app_data / data.FPS_FILE
        path.parent.mkdir(parents=True)
        path.write_text(xml.format(-1))
        inst.apply_fps(inst.meta["pending_fps"])
        self.assertEqual(path.read_text(), xml.format(240))
        self.assertEqual((inst.fps, inst.meta["pending_fps"]), (240, 0))

    def test_running_instance_is_protected(self):
        self.mark_running(self.make("alt"))
        for call in (lambda: app.rename("alt", "x"), lambda: app.clear_cache("alt"),
                     lambda: app.recopy_files("alt"), lambda: app.set_low_resource("alt", True)):
            with self.assertRaisesRegex(app.Error, "running"):
                call()

    def open_desktop(self, inst):
        desktop.folder(inst).mkdir(parents=True)
        desktop.save_state(inst, {"desktop": [os.getpid(), app.start_time(os.getpid())],
                                  "display": 99, "apps": []})

    def test_desktop_environment_hides_the_real_one(self):
        inst = self.make("alt")
        self.open_desktop(inst)
        real = {k: "real" for k in desktop.HOST_VARS}
        with mock.patch.dict(os.environ, real):
            env = desktop.environment(inst, app.environment(inst))
        self.assertEqual((env["DISPLAY"], env["HOME"]), (":99", str(inst.home)))
        self.assertTrue(env["XAUTHORITY"].startswith(str(desktop.folder(inst))))
        self.assertNotIn("real", env.values())

    def test_sober_only_moves_to_x11_on_a_separate_desktop(self):
        inst = self.make("alt")
        self.open_desktop(inst)
        for on in (False, True):
            inst.update(separate_desktop=on)
            with (mock.patch.object(app, "network_prefix", return_value=[]),
                  mock.patch.object(desktop, "start"),
                  mock.patch.object(app.subprocess, "Popen") as popen):
                popen.return_value.pid = os.getpid()
                popen.return_value.wait.side_effect = app.subprocess.TimeoutExpired("x", 1)
                app.run("alt")
            self.assertEqual("--nosocket=wayland" in popen.call_args.args[0], on)
            self.assertEqual(popen.call_args.kwargs["env"].get("DISPLAY") == ":99", on)
            inst.pid_file.unlink()

    def test_shared_folders_are_hidden_while_still_root(self):
        with mock.patch.object(app.shutil, "which", return_value="pasta"):
            prefix = app.network_prefix()
            hide = app.hide_shared_folders()
            start = prefix.index("--") + 1
            self.assertEqual(prefix[start:start + len(hide)], hide)
            self.assertEqual(prefix[start + len(hide):][:2], ["unshare", "--user"])
            runtime = os.environ["XDG_RUNTIME_DIR"]
            self.assertEqual(hide[-3:-1], [f"{runtime}/.flatpak/{app.APP_ID}",
                                           f"{runtime}/app/{app.APP_ID}"])
            with mock.patch.dict(os.environ):
                del os.environ["XDG_RUNTIME_DIR"]
                self.assertEqual(app.hide_shared_folders(), [])

    def test_shared_folders_are_empty_inside_and_kept_outside(self):
        root = ["unshare", "--user", "--map-root-user"]
        if subprocess.run([*root, "--mount", "true"], capture_output=True).returncode:
            self.skipTest("user namespaces are not allowed here")
        folders = [Path(p) for p in app.hide_shared_folders()[-3:-1]]
        folders[0].mkdir(parents=True)  # the other one does not exist yet
        (folders[0] / "other").touch()
        script = 'ls -A "$1" "$2"; touch "$1/mine" "$2/mine"'
        done = subprocess.run([*root, *app.hide_shared_folders(), "sh", "-c", script, "x", *folders],
                              capture_output=True, text=True)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assertNotIn("other", done.stdout)
        self.assertEqual([[f.name for f in folder.iterdir()] for folder in folders],
                         [["other"], []])

    def test_macro_only_starts_on_a_separate_desktop(self):
        inst = self.make("alt")
        self.open_desktop(inst)
        with (mock.patch.object(app, "network_prefix", return_value=[]),
              mock.patch.object(app, "macro_installed", return_value=True),
              mock.patch.object(desktop, "start"),
              mock.patch.object(desktop, "move_to_side"),
              mock.patch.object(desktop, "view") as view,
              mock.patch.object(app, "start_bridge", return_value=["--bridge"]),
              mock.patch.object(app, "run_on_desktop") as on_desktop,
              mock.patch.object(app.subprocess, "Popen") as popen):
            popen.return_value.pid = os.getpid()
            popen.return_value.wait.side_effect = app.subprocess.TimeoutExpired("x", 1)
            for separate, macro in ((False, False), (False, True), (True, False), (True, True)):
                inst.update(separate_desktop=separate, start_macro=macro)
                on_desktop.reset_mock()
                app.run("alt")
                self.assertEqual(on_desktop.called, separate and macro)
                inst.pid_file.unlink()
            self.assertEqual(view.call_args.args[1], "side")
            self.assertEqual(on_desktop.call_args.args[1][-2:], ["--bridge", app.MACRO_ID])
            named = app.host_name_prefix(inst)
            command = on_desktop.call_args.args[1]
            start = command.index("flatpak") - len(named)
            self.assertEqual(command[start:start + len(named)], named)
            on_desktop.reset_mock()
            app.run("alt", macro=False)
            on_desktop.assert_not_called()
            inst.pid_file.unlink()
            app.start_macro("alt")
            self.assertIn("--env=LD_LIBRARY_PATH=/app/lib", on_desktop.call_args.args[1])
            self.assertIn("--no-session-bus", on_desktop.call_args.args[1])
            inst.update(separate_desktop=False)
            with self.assertRaisesRegex(app.Error, "separate desktop"):
                app.start_macro("alt")

    def test_play_remembers_the_way(self):
        app.create("a")
        with mock.patch.object(app, "run") as run:
            app.play("a", True, True)
            meta = app.Instance("a").meta
            self.assertTrue(meta["separate_desktop"] and meta["start_macro"])
            app.play("a", False, False)
            self.assertFalse(app.Instance("a").meta["separate_desktop"])
            self.assertEqual(run.call_count, 2)
        self.assertFalse(app.macro_running(app.Instance("a")))
        with self.assertRaises(OSError):
            desktop.Preview(app.Instance("a"))

    def test_mutes_only_its_own_sound(self):
        for name in ("a", "b"):
            app.create(name)
        app.Instance("a").update(muted=True)
        streams = [{"index": n, "mute": False, "properties": {"application.id": key}}
                   for n, key in ((5, app.sound_id(app.Instance("a"))),
                                  (6, app.sound_id(app.Instance("b"))), (7, "org.example.Music"))]
        with (mock.patch.object(app.shutil, "which", return_value="pactl"),
              mock.patch.object(app.subprocess, "run") as run):
            run.return_value.stdout = app.json.dumps(streams)
            app.apply_sound([app.Instance("a"), app.Instance("b")])
        self.assertEqual([c.args[0][1:] for c in run.call_args_list[1:]],
                         [["set-sink-input-mute", "5", "1"]])

    def test_volume(self):
        inst = self.make("alt")
        inst.update(volume=40)
        streams = [{"index": 5, "mute": False, "volume": {"mono": {"value_percent": "100%"}},
                    "properties": {"application.id": app.sound_id(inst)}}]
        with (mock.patch.object(app.shutil, "which", return_value="pactl"),
              mock.patch.object(app.subprocess, "run") as run):
            run.return_value.stdout = app.json.dumps(streams)
            app.apply_sound([inst])
        self.assertEqual(run.call_args.args[0], ["pactl", "set-sink-input-volume", "5", "40%"])

    def test_saved_links(self):
        self.make("alt")
        app.save_link("alt", "Hive", "roblox://placeId=1")
        self.assertEqual(app.Instance("alt").meta["links"], {"Hive": "roblox://placeId=1"})
        with self.assertRaises(ValueError):
            app.save_link("alt", "Bad", "https://example.com")
        app.save_link("alt", "Hive", None)
        self.assertEqual(app.Instance("alt").meta["links"], {})

    def test_macro_log(self):
        inst = self.make("alt")
        folder = macro_data.log_folder(inst)
        folder.mkdir(parents=True)
        log, path = macro_data.MacroLog(inst), folder / "2026-01-01.log"
        self.assertFalse(log.poll())
        path.write_text("[15:00:00] INFO: Starting Macro\n[15:00:01] INFO: Hopping Server\n"
                        "[15:00:02] ERROR: Failed to open Roblox! Attempt: 1\n[15:00:03] INFO: Mac")
        self.assertFalse(log.poll())
        self.assertEqual((log.playing, log.hops, log.failed_opens), (True, 1, 1))
        with path.open("a") as f:
            f.write("ro Stopped\n")
        self.assertTrue(log.poll())
        self.assertFalse(log.playing or log.poll())
        self.assertEqual(log.error, "Failed to open Roblox! Attempt: 1")

    def test_copied_macro_settings_have_no_tokens(self):
        a, b = self.make("a"), self.make("b")
        path = a.home / macro_data.SETTINGS
        path.parent.mkdir(parents=True)
        path.write_text("moveSpeed: 30\ndiscord:\n    botToken: abc\n    webhookUrl: https://x\n")
        (b.home / macro_data.SETTINGS).parent.mkdir(parents=True)
        (b.home / macro_data.SETTINGS).write_text("moveSpeed: 20\n")
        app.copy_macro_settings("a", "b")
        self.assertEqual((b.home / macro_data.SETTINGS).read_text(),
                         'moveSpeed: 30\ndiscord:\n    botToken: ""\n    webhookUrl: ""\n')
        self.assertEqual(len(list((b.home / macro_data.SETTINGS).parent.iterdir())), 2)

    def test_report_leaves_out_private_details(self):
        inst = self.make("secretname")
        store = inst.sober / "data/sober/appData/LocalStorage/appStorage.json"
        store.parent.mkdir(parents=True)
        store.write_text(app.json.dumps({"UserId": "123456", "Username": "SomePlayer",
                                         "DisplayName": "Some Name"}))
        inst.update(notes="my note", links={"x": "roblox://placeId=1"})
        inst.log.write_text(f"{Path.home()} someplayer 123456 a@b.com 10.1.2.3 https://x.y/z "
                            "secretname ticket=abc useful line\n")
        path = app.make_report("secretname", self.home if hasattr(self, "home") else Path.home())
        with zipfile.ZipFile(path) as z:
            text = "".join(z.read(n).decode() for n in z.namelist())
        self.assertIn("useful line", text)
        for word in ("SomePlayer", "someplayer", "Some Name", "123456", "a@b.com", "10.1.2.3",
                     "x.y", "secretname", "abc", "my note", "placeId", str(Path.home())):
            self.assertNotIn(word, text)
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_png(self):
        picture = report.png(2, 1, 12, bytes([1, 2, 3, 0, 4, 5, 6, 0, 9, 9, 9, 9]))
        self.assertEqual(zlib.decompress(picture[41:-16]), b"\0\3\2\1\6\5\4")
    def test_macro_gets_its_own_computer_name(self):
        inst = self.make("alt")
        code = "import os, socket; print(socket.gethostname(), os.getuid())"
        result = app.subprocess.run([*app.host_name_prefix(inst), sys.executable, "-c", code],
                                    capture_output=True, text=True)
        self.assertEqual(result.stdout.split(), ["alt", str(os.getuid())], result.stderr)

    def test_bridge_understands_only_what_the_macro_needs(self):
        sober, link = app.APP_ID, "roblox://placeId=1&gameInstanceId=a-b"
        host = ["--host", "--directory=/x", "--clear-env", "--env=PATH=/evil"]
        for args, pid, expected in (
                (["flatpak", "run", sober], None, ("open", None)),
                (["flatpak", "run", "--socket=x11", sober, link], None, ("open", link)),
                (["flatpak", "kill", sober], 7, ("close", None)),
                (["kill", "-TERM", "7"], 7, ("close", None)),
                (["flatpak", "ps", "--columns=application,pid,child-pid"], 7,
                 ("answer", (0, f"{sober}\t7\t7\n"))),
                (["flatpak", "ps", "--columns=application,pid,child-pid"], None,
                 ("answer", (0, ""))),
                (["pgrep", "-u", "1000", "-x", "sober"], 7, ("answer", (0, "7\n"))),
                (["pgrep", "-u", "1000", "-x", "sober"], None, ("answer", (1, "")))):
            self.assertEqual(macro_bridge.understand(host + args, pid), expected)
        for args in ([], ["flatpak", "run", "org.example.Other"], ["flatpak", "kill", "other"],
                     ["flatpak", "run", "--command=sh", "org.example.Other", sober],
                     ["flatpak", "run", sober, link, "more"], ["kill", "-TERM", "8"],
                     ["kill", "-0", "7"], ["sh", "-c", "touch /tmp/x"], ["hyprctl", "dispatch"],
                     ["flatpak", "override", sober]):
            self.assertEqual(macro_bridge.understand(host + args, 7), ("answer", (1, "")))

    def test_bridge_opens_only_the_macros_website_in_the_browser(self):
        inst = self.make("alt")
        self.open_desktop(inst)
        bridge = macro_bridge.Bridge(inst)
        login = "https://identity.revolutionmacro.com/a?to=http%3A%2F%2F127.0.0.1:5000/callback&s=x"
        with mock.patch.object(macro_bridge.subprocess, "Popen") as popen:
            popen.return_value.wait.return_value = 0
            self.assertEqual(bridge.handle(["xdg-open", login]), (0, ""))
            self.assertEqual(popen.call_args.args[0], ["xdg-open", login])
            popen.return_value.wait.side_effect = [
                macro_bridge.subprocess.TimeoutExpired("x", 5), 0]
            self.assertEqual(bridge.handle(["xdg-open", login]), (0, ""))
            popen.reset_mock()
            for bad in ("https://example.com", "https://revolutionmacro.com.example.com/",
                        "https://notrevolutionmacro.com/", "https://revolutionmacro.com@example.com",
                        "https://example.com\\.revolutionmacro.com/", "file:///etc/passwd",
                        "https://example.com/.revolutionmacro.com", "roblox://placeId=1",
                        "https://revolutionmacro.com/\n", "--help", ""):
                self.assertEqual(bridge.handle(["xdg-open", bad]), (1, ""), bad)
            popen.assert_not_called()

    def test_bridge_opens_and_closes_only_its_instance(self):
        inst = self.make("alt")
        self.open_desktop(inst)
        bridge, calls = macro_bridge.Bridge(inst), []
        here = desktop.folder(inst)

        def run(name, link, macro):
            calls.append(("run", name, link, macro))
            inst.pid_file.write_text(f"{os.getpid()} {app.start_time(os.getpid())}")

        def stop(name, by_user):
            calls.append(("stop", name, by_user))
            inst.pid_file.unlink()

        def ask(*args):
            # The answer to an open request only comes when Sober ends.
            asking = threading.Thread(target=lambda: answers.append(bridge.handle(list(args))),
                                      daemon=True)
            asking.start()
            asking.join(0.3)
            return asking

        answers, a, b = [], "roblox://placeId=1", "roblox://placeId=2"
        opening = ["flatpak", "run", app.APP_ID]
        with (mock.patch.object(app, "run", run), mock.patch.object(app, "stop", stop)):
            first = ask(*opening, a)
            ask(*opening, a)  # repeated while the window is still opening
            self.assertEqual(calls, [("run", "alt", a, False)])
            self.assertTrue(first.is_alive())
            ask(*opening, b)
            self.assertEqual(calls[1:], [("stop", "alt", False), ("run", "alt", b, False)])
            self.assertEqual(bridge.handle(["flatpak", "kill", app.APP_ID]), (0, ""))
            first.join(1)
            self.assertFalse(first.is_alive())
            calls.clear()
            # Links with a login ticket, or that are not Roblox links, never get through.
            for bad in ("roblox://placeId=1&ticket=x", "https://example.com"):
                self.assertEqual(bridge.handle([*opening, bad])[0], 1)
            # After the user stops Sober, only a new Start in the macro opens it again.
            (here / "locked").touch()
            os.utime(here / "locked", (1, 1))
            (here / app.STOPPED).touch()
            self.assertEqual(bridge.handle([*opening, a])[0], 1)
            self.assertEqual(calls, [])
            os.utime(here / "locked", (2**32, 2**32))
            ask(*opening, a)
            self.assertEqual(calls, [("run", "alt", a, False)])
            inst.pid_file.unlink()
            desktop.save_state(inst, {})
            self.assertEqual(bridge.handle([*opening, a])[0], 1)  # the desktop was stopped

    def test_home_page_is_recognised(self):
        home = 'info: app_interface$json: {"place_id":"0","type":"game_loaded"}\n'
        game = home.replace('"0"', '"123"')
        joining = "info: Roblox: 1,2 [FLog::SingleSurfaceApp] launchUGCGame: (stage:LuaApp).\n"
        for text, expected in ((home, True), (game + home, True), (home + game, False),
                               (home + joining, False), ("", False),
                               (f"info: Roblox: chat {home}", False)):
            self.assertEqual(data.on_home_page(text), expected, text)

    def test_bridge_leaves_the_home_page_once_the_macro_captures(self):
        inst = self.make("alt")
        self.open_desktop(inst)
        lock = desktop.folder(inst) / "locked"
        home = 'info: app_interface$json: {"place_id":"0","type":"game_loaded"}\n'
        nothing = lambda state: None
        cases = ((home, nothing, True), (home.replace('"0"', '"123"'), nothing, False),
                 (home, lambda state: state.update(pid=8), False),  # the macro reopened it
                 (home, lambda state: lock.unlink(), False))  # the macro stopped
        for log, meanwhile, closed in cases:
            lock.touch()
            inst.log.write_text(log)
            state = {"pid": 7}
            with mock.patch.object(app.Instance, "pid", property(lambda _: state["pid"])), \
                    mock.patch.object(macro_bridge.time, "sleep",
                                      side_effect=lambda _: meanwhile(state)) as sleep:
                bridge = macro_bridge.Bridge(inst)
                with mock.patch.object(bridge, "handle") as handle:
                    bridge.leave_home_page()
            sleep.assert_called_once_with(bridge.SETTLE)
            self.assertEqual(handle.called, closed)

    def test_macro_learns_the_server_of_androids_game(self):
        inst = self.make_waydroid()
        logs = android.folder(inst) / f"waydroid/data/data/{android.ROBLOX}/files/appData/logs"
        logs.mkdir(parents=True)
        first, second = (f"2026-12-26T17:04:28.243Z,28.2,37b53cf0,6 [FLog::Output] ! Joining game "
                         f"'{n * 8}-1111-2222-3333-444444444444' place 1 at 10.0.0.1" for n in "ab")
        old, new = logs / "1_last.log", logs / "2_last.log"
        old.write_text(first)
        os.utime(old, (1, 1))  # from an earlier session, so it must not count
        real = android.subprocess.Popen
        with mock.patch.object(android.subprocess, "Popen",
                               lambda cmd, **options: real(
                                   cmd[1:], restore_signals=False, **options)):  # as pkexec does
            joins = android.joins(inst, time.time() - 5)
            threading.Timer(0.3, new.write_text, (f"secret\n{second}\n",)).start()
            self.assertEqual(next(joins), second)
            joins.close()  # must not wait for ever: the helper has to notice

        sober = inst.home / f".var/app/{app.APP_ID}/data/sober"
        (sober / "sober_logs").mkdir(parents=True, exist_ok=True)
        (sober / "sober_logs/2026-01-01_00-00-00.log").write_text("Sober's own")
        latest = sober / "sober_logs/latest.log"
        for line in (first, "", second):
            android.share_server(inst, line)
            self.assertEqual(latest.read_text(), line and f"info: Roblox: {line}\n")
            self.assertEqual([p.read_text().strip() for p in (sober / "appData/logs").iterdir()],
                             [line])
            self.assertEqual(len(list((sober / "sober_logs").iterdir())), 3)  # theirs, ours, link

    def test_only_the_user_stopping_holds_the_macro(self):
        inst = self.make("alt")
        self.open_desktop(inst)
        for by_user in (False, True):
            proc = app.subprocess.Popen(["sh", "-c", "sleep 30 & wait"])
            try:
                inst.pid_file.write_text(f"{proc.pid} {app.start_time(proc.pid)}")
                while not Path(f"/proc/{proc.pid}/task/{proc.pid}/children").read_text():
                    pass
                app.stop("alt", by_user=by_user)
            finally:
                proc.kill()
                proc.wait()
            self.assertEqual((desktop.folder(inst) / app.STOPPED).exists(), by_user)

    def test_locked_desktop_drops_input(self):
        def key(down, sym, qemu=False):
            return (struct.pack(">BBHII", 255, 0, down, sym, 1) if qemu
                    else struct.pack(">BB2xI", 4, down, sym))

        def mouse(buttons, x, y):
            return struct.pack(">BBHH", 5, buttons, x, y)

        shift, f3, locked = 0xffe1, 0xffc0, []
        f = desktop.InputFilter(lambda: bool(locked))
        encodings = struct.pack(">BxH2i", 2, 2, 7, 0)
        request = struct.pack(">BBHHHH", 3, 1, 0, 0, 9, 9)
        # In single bytes, since a message can arrive in pieces.
        sent = b"RFB 003.008\n" + b"\1\1" + encodings + request + mouse(4, 5, 6) + key(1, shift)
        self.assertEqual(b"".join(f.feed(bytes([b])) for b in sent), sent)
        locked.append(True)
        self.assertEqual(f.feed(key(0, shift)), key(0, shift))  # held since before
        self.assertEqual(f.feed(mouse(4, 9, 9) + mouse(0, 9, 9)), mouse(0, 5, 6))
        for down in (1, 0):
            self.assertEqual(f.feed(key(down, shift) + key(down, shift, True)), b"")
            self.assertEqual(f.feed(key(down, f3, True)), key(down, f3, True))
        self.assertEqual(f.feed(mouse(0, 8, 8) + mouse(1, 8, 8) + mouse(0, 8, 8)), b"")
        self.assertEqual(f.feed(request), request)  # the picture goes on
        locked.clear()
        self.assertEqual(f.feed(key(1, shift)), key(1, shift))
        with self.assertRaises(ValueError):
            f.feed(b"\x63")

    def test_small_screen_input(self):
        done = []
        seat = mock.Mock(codes={ord("a"): (38, False), ord("A"): (38, True), 0xffe1: (50, False),
                                0xffc0: (69, False)})
        seat.key = lambda code, down, main=False: done.append((code, bool(down), main))
        seat.button = lambda number, down: done.append((number, bool(down)))
        viewer = side_screen.Viewer(seat, None)
        key = lambda down, sym: struct.pack(">BB2xI", 4, down, sym)
        mouse = lambda buttons: struct.pack(">BBHH", 5, buttons, 7, 8)
        viewer.feed(b"RFB 003.008\n\1\1" + mouse(1) + mouse(8) + mouse(0))
        seat.move.assert_called_with(7, 8)
        self.assertEqual(done, [(1, True), (1, False), (4, True), (4, False)])
        done.clear()
        viewer.feed(key(1, ord("A")) + key(0, ord("A")))  # adds Shift if it is not held
        self.assertEqual(done, [(50, True, False), (38, True, False), (50, False, False),
                                (38, False, False)])
        done.clear()
        viewer.feed(key(1, 0xffc0) + key(1, ord("a")) + key(1, 0x1234))
        viewer.let_go()  # it left with keys held
        self.assertEqual(done, [(69, True, True), (38, True, False), (69, False, True),
                                (38, False, False)])
        with self.assertRaises(ValueError):
            viewer.feed(struct.pack(">B3x", 0) + bytes(16))

    def test_small_screen_gets_the_clipboard_only_when_the_user_pastes(self):
        control, shift, insert = 0xffe3, 0xffe1, 0xff63
        seat = mock.Mock(codes={sym: (sym & 0xff, False) for sym in
                                (control, shift, insert, ord("v"), ord("c"))})
        order = mock.Mock()
        order.attach_mock(seat.key, "key")
        viewer = side_screen.Viewer(seat, None, clipboard=order.clipboard)
        key = lambda down, sym: struct.pack(">BB2xI", 4, down, sym)
        mouse = lambda buttons: struct.pack(">BBHH", 5, buttons, 7, 8)
        copy = lambda text: struct.pack(">B3xi", 6, len(text)) + text
        put = order.clipboard.put
        viewer.feed(b"RFB 003.008\n\1\1" + copy(b"caf\xe9") + key(1, ord("v")) + key(0, ord("v")))
        put.assert_not_called()
        order.reset_mock()
        viewer.feed(key(1, control) + key(1, ord("v")) + key(0, ord("v")))
        self.assertEqual([call[0] for call in order.mock_calls][:3], ["key", "clipboard.put", "key"])
        put.assert_called_once_with("caf\xe9")
        viewer.feed(key(1, ord("v")) + key(0, ord("v")))
        put.assert_called_once()  # the desktop has it already
        put.reset_mock()
        viewer.feed(copy(b"old") + key(1, ord("c")) + key(0, ord("c")) + key(1, ord("v")))
        put.assert_not_called()  # copied in the macro since
        viewer.let_go()
        viewer.feed(copy(b"menu") + mouse(1) + mouse(0))
        put.assert_not_called()
        viewer.feed(mouse(4) + mouse(0))
        put.assert_called_once_with("menu")
        viewer.feed(copy(b"insert") + key(1, shift) + key(1, insert))
        put.assert_called_with("insert")

    def test_macro_mode_puts_everything_back(self):
        inst = self.make("alt")
        path = inst.app_data / data.FPS_FILE
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('<int name="FramerateCap">240</int><int name="GraphicsQualityLevel">21</int>'
                        '<token name="SavedQualityLevel">10</token>')
        app.set_macro_mode("alt", True)
        self.assertEqual((inst.fps, data.read_quality(inst.app_data)), (30, 1))
        self.assertTrue(inst.meta["low_resource"])
        app.set_macro_mode("alt", False)
        self.assertEqual((inst.fps, data.read_quality(inst.app_data)), (240, 10))
        self.assertFalse(inst.meta["low_resource"] or inst.meta["macro_mode"])

    def test_lock_follows_the_log(self):
        for text, before, expected in (("", True, True), ("", False, False), ("Go", False, True),
                                       ("Go x End", True, False), ("Go End Go", False, True)):
            self.assertEqual(desktop.lock_state(text, "Go", "End", before), expected)

    def test_pointer_returns_to_the_main_screen(self):
        keeper = desktop.PointerKeeper(1920, 1080, idle=0.25)
        steps = [((700, 300), False, 0, None),      # over the game: left alone, and remembered
                 ((700, 300), False, 9, None),
                 ((2000, 50), False, 10, None),     # just arrived on the small screen
                 ((2000, 50), True, 11, None),      # a held button, such as a drag
                 ((2000, 50), False, 11.1, None),
                 ((2000, 50), False, 11.3, (700, 300))]
        for position, pressed, now, expected in steps:
            self.assertEqual(keeper.step(position, pressed, now), expected)

    def test_pointer_leaves_the_honey_counter_only_while_the_macro_plays(self):
        counter = desktop.PointerKeeper.COUNTER
        keeper = desktop.PointerKeeper(1920, 1080)
        for position, now, playing, expected in (
                (counter, 0, True, None), (counter, 0.9, True, None),  # it still has to click
                (counter, 1.1, True, (960, 540)), (counter, 9, False, None),  # the user's own
                ((700, 44), 10, True, None), ((700, 44), 19, True, None)):
            self.assertEqual(keeper.step(position, False, now, playing), expected)
        small = desktop.PointerKeeper(1280, 720)
        small.step(counter, False, 0, True)
        self.assertIsNone(small.step(counter, False, 9, True))

    def test_open_desktop_protects_the_instance(self):
        self.open_desktop(self.make("alt"))
        for call in (lambda: app.rename("alt", "x"), lambda: app.delete("alt", yes=True),
                     lambda: app.set_separate_desktop("alt", True)):
            with self.assertRaisesRegex(app.Error, "desktop is running"):
                call()
        app.set_separate_desktop("alt", False)  # already off, so there is nothing to refuse

    def test_desktop_names_the_missing_package(self):
        inst = self.make("alt")
        with mock.patch.object(desktop.shutil, "which", lambda tool: tool != "Xwayland"):
            with self.assertRaisesRegex(app.Error, "xorg-xwayland"):
                desktop.start(inst)

    def test_never_takes_a_used_display_or_deletes_its_files(self):
        lock, sock = self.home / "lock", self.home / "sock"
        lock.touch()
        with mock.patch.object(desktop, "x_files", lambda n: (lock, sock)):
            with self.assertRaises(app.Error):
                desktop.free_display()
            desktop.remove_x_files({"display": 20, "x_inodes": [lock.stat().st_ino + 1, 1]})
            self.assertTrue(lock.exists())
            desktop.remove_x_files({"display": 20, "x_inodes": [lock.stat().st_ino, 1]})
            self.assertFalse(lock.exists())
            lock.touch()
            with mock.patch.object(desktop, "accepts", return_value=True):
                desktop.remove_x_files({"display": 20})
            self.assertTrue(lock.exists())  # another server answers there
            desktop.remove_x_files({"display": 20})
            self.assertFalse(lock.exists())

    def test_ended_program_is_not_counted_as_running(self):
        inst = self.make("alt")
        desktop.folder(inst).mkdir(parents=True)
        with (mock.patch.object(desktop.subprocess, "Popen") as popen,
              mock.patch.object(desktop, "start_time", return_value=None)):
            popen.return_value.pid = 1
            _, saved = desktop.launch(inst, ["x"], {}, "log")
            desktop.save_state(inst, {"desktop": saved, "display": 99, "apps": []})
            self.assertFalse(desktop.running(inst))

    def test_broken_desktop_is_started_again(self):
        inst = self.make("alt")
        self.open_desktop(inst)
        for ready, answers, restarts in ((True, True, 0), (False, True, 1), (True, False, 1)):
            desktop.save_state(inst, desktop.state(inst) | {"ready": ready})
            with (mock.patch.object(desktop, "accepts", return_value=answers),
                  mock.patch.object(desktop, "_start") as start):
                desktop.start(inst)
            self.assertEqual(start.call_count, restarts)

    def test_stopped_desktop_gives_a_clear_error(self):
        with self.assertRaisesRegex(app.Error, "was stopped"):
            desktop.environment(self.make("alt"), {})

    def test_start_many_continues_after_failure(self):
        seen = []
        with mock.patch.object(app, "run", side_effect=[app.Error("no"), None]):
            app.start_many(["a", "b"], 0, lambda n, r: seen.append((n, r is True)))
        self.assertEqual(seen, [("a", False), ("a", False), ("b", False), ("b", True)])

    def test_start_many_can_be_cancelled(self):
        seen = []
        with mock.patch.object(app, "run"):
            app.start_many(["a", "b"], 60, lambda n, r: seen.append((n, r)), lambda n: n == "b")
        self.assertEqual(seen, [("a", None), ("a", True), ("b", False)])

    def test_redaction(self):
        secret = "S3cr3tValue" * 5
        for line in (f"url?ticket={secret}&x=1", f'"authToken": "{secret}"', "Cookie: abc.def",
                     f"roblox-player:1+gameinfo:{secret}", "roblox://experiences/start?linkCode=99",
                     f"x _|WARNING:-DO-NOT-SHARE.|_{secret}", "Authorization: Bearer abc.def",
                     "eyJhbGciOi.eyJzdWIi.c2ln", f"blob {secret}=="):
            out = data.redact(line)
            self.assertIn("hidden>", out)
            for leaked in ("S3cr3t", "abc.def", "=99", "c2ln"):
                self.assertNotIn(leaked, out)
        plain = "info: vulkan: create swapchain with w 912 h 998"
        self.assertEqual(data.redact(plain), plain)

    def make_waydroid(self, name="droid"):
        inst = self.make(name)
        app.set_runtime(name, "waydroid")
        return inst

    def test_runtime_defaults_to_sober(self):
        inst = self.make("old")
        self.assertFalse(inst.waydroid)
        self.assertEqual(inst.log.name, "output.log")
        app.set_runtime("old", "waydroid")
        self.assertTrue(inst.waydroid and inst.meta["separate_desktop"])
        self.assertEqual(inst.log.name, "android.log")
        with self.assertRaisesRegex(app.Error, "always"):
            app.set_separate_desktop("old", False)
        self.mark_running(inst)
        with self.assertRaisesRegex(app.Error, "running"):
            app.set_runtime("old", "sober")

    def test_one_of_each_kind(self):
        first, second, droid = self.make("a"), self.make("b"), self.make_waydroid()
        other = self.make_waydroid("droid2")
        self.assertEqual(app.startable(["a", "b", "droid", "droid2"]),
                         (["a", "droid"], ["b", "droid2"]))
        self.mark_running(first)
        app.require_free(droid)
        with self.assertRaisesRegex(app.Error, "a already uses Sober"):
            app.require_free(second)
        self.mark_running(droid)
        with self.assertRaisesRegex(app.Error, "droid already uses Waydroid"):
            app.require_free(other)
        first.pid_file.unlink()
        app.require_free(second)
        app.other_sober.return_value = True  # the user's own Sober
        with self.assertRaisesRegex(app.Error, "already open"):
            app.require_free(second)

    def test_android_start_and_failure(self):
        inst = self.make_waydroid()
        self.open_desktop(inst)

        def start(inst, started):
            started(mock.Mock(pid=os.getpid()))
        with (mock.patch.multiple(android, start=start, turn_off_assistant=mock.DEFAULT,
                                  install_roblox=mock.DEFAULT, open_game=mock.DEFAULT) as fake,
              mock.patch.object(app, "stop") as stop):
            app.run("droid", "roblox://placeId=5")
            self.assertEqual(fake["open_game"].call_args.args[1], "roblox://placeId=5")
            self.assertTrue(inst.meta["session_open"])
            inst.pid_file.unlink()
            with self.assertRaises(app.Error):
                app.run("droid", "https://example.com")
            fake["open_game"].side_effect = app.Error("no")
            with self.assertRaisesRegex(app.Error, "no"):
                app.run("droid")
            stop.assert_called_once()  # or Android would go on without anyone knowing

    def test_macro_opens_the_game_itself_after_the_first_time(self):
        inst = self.make_waydroid()
        self.open_desktop(inst)
        inst.update(start_macro=True)
        with (mock.patch.object(app, "start_android") as start,
              mock.patch.object(app, "start_macro")):
            app.run("droid")
            self.assertTrue(start.call_args.args[2])  # the user has to log in
            (inst.dir / "android").mkdir()
            (inst.dir / "android/played").touch()
            app.run("droid")
            self.assertFalse(start.call_args.args[2])
            app.run("droid", "roblox://placeId=5")
            self.assertTrue(start.call_args.args[2])
            app.run("droid", macro=False)
            self.assertTrue(start.call_args.args[2])

    def test_window_without_a_game_is_hidden(self):
        inst = self.make_waydroid()
        self.open_desktop(inst)
        self.mark_running(inst)
        bridge = macro_bridge.Bridge(inst)
        self.assertTrue(bridge.outside_game())  # opened by hand, so the macro opens it again
        with (mock.patch.object(android, "game_open", return_value=True) as game,
              mock.patch.object(android, "hide_window") as hide):
            bridge.opened = True
            self.assertFalse(bridge.outside_game())
            bridge.follow_window()
            hide.assert_not_called()
            game.return_value = False
            bridge.follow_window()
            bridge.follow_window()
            hide.assert_called_once()
            self.assertTrue(bridge.outside_game())

    def test_each_android_has_its_own_folder(self):
        a, b = self.make_waydroid("a"), self.make_waydroid("b")
        homes = {android.environment(i, "wayland-9")["XDG_DATA_HOME"] for i in (a, b)}
        self.assertEqual(homes, {str(a.dir / "android"), str(b.dir / "android")})
        with mock.patch.dict(os.environ, {"SWAYSOCK": "x", "DISPLAY": ":0"}):
            env = android.environment(a, "wayland-9")
        self.assertFalse({"SWAYSOCK", "DISPLAY"} & set(env))
        self.assertEqual(env["WAYLAND_DISPLAY"], "wayland-9")

    def test_adopt_moves_the_android(self):
        inst = self.make_waydroid()
        with mock.patch.object(android, "session_running", return_value=False) as running:
            with self.assertRaisesRegex(app.Error, "no Android"):
                app.adopt_android("droid")
            (android.default_folder() / "data").mkdir(parents=True)
            running.return_value = True
            with self.assertRaisesRegex(app.Error, "running"):
                app.adopt_android("droid")
            running.return_value = False
            app.adopt_android("droid")
            self.assertTrue(inst.ready and not android.default_folder().exists())
            (android.default_folder() / "data").mkdir(parents=True)
            with self.assertRaisesRegex(app.Error, "already has"):
                app.adopt_android("droid")

    def test_deleting_android_asks_first_and_never_follows_links(self):
        inst = self.make_waydroid()
        folder, outside = inst.dir / "android", self.home / "outside"
        outside.mkdir()
        folder.symlink_to(outside)
        with mock.patch.object(android, "as_root") as as_root:
            with self.assertRaisesRegex(app.Error, "link"):
                app.delete("droid", yes=True)
            as_root.assert_not_called()
            folder.unlink()
            (folder / "waydroid/data").mkdir(parents=True)
            as_root.side_effect = app.Error("closed")
            with self.assertRaises(app.Error):
                app.delete("droid", yes=True)
            self.assertTrue(inst.home.exists())  # a refused password deletes nothing
            as_root.side_effect = None
            app.delete("droid", yes=True)
            self.assertEqual(as_root.call_args.args[-2:], ("--", folder.resolve()))

    def test_waydroid_setup(self):
        system = self.home / "system"
        (system / android.FEATURES).parent.mkdir(parents=True)
        with (mock.patch.object(android, "SYSTEM", system),
              mock.patch.object(android.shutil, "which", return_value="/bin/x")):
            self.assertTrue(android.needs_setup())
            (system / "waydroid.cfg").write_text("[waydroid]\nmount_overlays = False\n")
            (system / android.FEATURES).write_text(android.NO_TOUCHSCREEN)
            self.assertTrue(android.needs_setup())
            done = subprocess.run(["sh", "-c", "waydroid() { :; }\n" + android.SETUP, "setup",
                                   android.NO_TOUCHSCREEN, system / android.FEATURES,
                                   system / "waydroid.cfg"], capture_output=True, text=True)
            self.assertEqual((done.returncode, done.stderr), (0, ""))
            self.assertFalse(android.needs_setup())
        with mock.patch.object(android.subprocess, "run", return_value=mock.Mock(returncode=126)):
            with self.assertRaisesRegex(app.Error, "password"):
                android.as_root("true")

    def test_roblox_install_leaves_the_play_stores_alone(self):
        inst, package = self.make_waydroid(), self.home / "package"
        (inst.dir / "android/waydroid/data").mkdir(parents=True)
        package.mkdir()
        with (mock.patch.object(android, "roblox_installed", return_value=False) as installed,
              mock.patch.object(android.shutil, "which", return_value="/bin/x"),
              mock.patch.object(android, "as_root", return_value="roblox-installed") as as_root):
            self.assertFalse(android.install_roblox(inst, package))  # Sober has none
            (package / "base.apk").write_text("one")
            self.assertTrue(android.install_roblox(inst, package))
            self.assertEqual(list((inst.dir / "android/waydroid/data/waydroid_tmp").iterdir()), [])
            installed.return_value = True
            android.install_roblox(inst, package)
            self.assertEqual(as_root.call_count, 1)  # nothing new
            (package / "base.apk").write_text("newer")
            android.install_roblox(inst, package)
            self.assertEqual(as_root.call_count, 2)
            (inst.dir / "android/roblox-package").unlink()  # as with one from the Play Store
            android.install_roblox(inst, package)
            self.assertEqual(as_root.call_count, 2)

    def test_macro_changes_servers_without_restarting_android(self):
        inst = self.make_waydroid()
        self.open_desktop(inst)
        self.mark_running(inst)
        opened, calls = [True], []

        def close(_):
            calls.append("close")
            opened[0] = False

        def open_game(_, link):
            calls.append(link)
            opened[0] = True
        bridge = macro_bridge.Bridge(inst)
        with (mock.patch.object(android, "game_open", side_effect=lambda _: opened[0]),
              mock.patch.object(android, "close_game", side_effect=close),
              mock.patch.object(android, "open_game", side_effect=open_game),
              mock.patch.object(macro_bridge.time, "sleep", side_effect=lambda _: opened.insert(0, 0)),
              mock.patch.object(app, "stop") as stop, mock.patch.object(app, "run") as run):
            self.assertEqual(bridge.handle(["pgrep", "-x", "sober"])[0], 0)
            self.assertEqual(bridge.handle(["flatpak", "kill", app.APP_ID]), (0, ""))
            self.assertEqual(bridge.handle(["pgrep", "-x", "sober"]), (1, ""))
            self.assertEqual(bridge.handle(["flatpak", "run", app.APP_ID, "roblox://placeId=5"])[0], 0)
            self.assertEqual(calls, ["close", "roblox://placeId=5"])
            self.assertEqual(bridge.handle(["flatpak", "run", app.APP_ID, "https://x.y"])[0], 1)
            (desktop.folder(inst) / app.STOPPED).touch()
            self.assertEqual(bridge.handle(["flatpak", "run", app.APP_ID])[0], 1)
            stop.assert_not_called()
            run.assert_not_called()

    def make_nightcap(self, name="cap"):
        self.nightcap_installed.return_value = True
        return self.make(name)

    def test_new_instances_use_nightcap_and_old_ones_keep_sober(self):
        old = self.make("old")
        old.meta_file.write_text("{}")  # from before there was a choice
        self.assertEqual(old.meta["runtime"], "sober")
        inst = self.make_nightcap()
        self.assertTrue(inst.nightcap)
        self.assertEqual(old.meta["runtime"], "sober")
        app.duplicate("old", "copy")  # as its source, not the default
        self.assertEqual(app.Instance("copy").meta["runtime"], "sober")
        with mock.patch.object(nightcap.shutil, "which", return_value=None), \
                self.assertRaisesRegex(app.Error, "not installed"):
            app.set_runtime("old", "nightcap")
        self.assertEqual(old.meta["runtime"], "sober")

    def test_nightcap_seed_has_no_login_and_can_be_deleted(self):
        own = self.home / nightcap.DATA
        (own / "auth").mkdir(parents=True)
        (own / "auth/roblox.cookie").write_text("secret")
        (own / "payloads/1").mkdir(parents=True)
        (own / "payloads/1/libroblox.so").write_text("game")
        (own / "payloads/1").chmod(0o555)  # as Nightcap leaves it
        self.addCleanup((own / "payloads/1").chmod, 0o755)
        (own / "current.json").write_text("{}")
        config = self.home / nightcap.CONFIG
        config.parent.mkdir(parents=True)
        config.write_text("# mine\nauth:\n  use_libsecret: true\ngraphics:\n  # cap\n"
                          "  frame_rate_limit: 240\n  vsync: off\n")
        inst = self.make_nightcap()
        self.assertFalse((inst.home / nightcap.DATA / "auth").exists())
        self.assertEqual((inst.home / nightcap.CONFIG).read_text(),
                         "# mine\nauth:\n  use_libsecret: false\ngraphics:\n  # cap\n  vsync: off\n")
        self.assertIn("240", config.read_text())
        (inst.home / nightcap.DATA / "payloads/1").chmod(0o755)
        (inst.home / nightcap.DATA / "payloads/1/libroblox.so").write_text("broken")
        (inst.home / nightcap.DATA / "payloads/1").chmod(0o555)
        app.recopy_files("cap")
        self.assertEqual((inst.home / nightcap.DATA / "payloads/1/libroblox.so").read_text(), "game")
        app.delete("cap", yes=True)
        self.assertFalse(inst.dir.exists())

    def test_nightcap_option_editing(self):
        for text, expected in (("", "auth:\n  k: 1\n"), ("auth:\n", "auth:\n  k: 1\n"),
                               ("auth:  # x\n    a: 2\nb:\n  k: 3\n",
                                "auth:  # x\n    k: 1\n    a: 2\nb:\n  k: 3\n")):
            self.assertEqual(nightcap.set_option(text, "auth", "k", "1"), expected)
        self.assertEqual(nightcap.set_option("b: 1\n", "auth", "k", None), "b: 1\n")

    def test_any_number_of_nightcaps(self):
        a, b, old = self.make_nightcap("a"), self.make_nightcap("b"), self.make_nightcap("old")
        old.update(runtime="sober")
        self.assertEqual(app.startable(["a", "b", "old"]), (["a", "b", "old"], []))
        self.mark_running(a)
        self.assertEqual(app.startable(["b", "old"]), (["b", "old"], []))
        app.require_free(b)
        app.require_free(old)

    def test_nightcap_command_and_environment(self):
        inst, runtime = self.make_nightcap(), Path(os.environ["XDG_RUNTIME_DIR"])
        self.open_desktop(inst)
        (desktop.folder(inst) / "Xauthority").touch()
        for part in ("pulse", "hypr"):
            (runtime / part).mkdir()
        for part in ("bus", "wayland-7", "mocktail.1.instance.lock"):
            (runtime / part).touch()
        real = {"WAYLAND_DISPLAY": "wayland-7", "DBUS_SESSION_BUS_ADDRESS": f"unix:path={runtime}/bus"}
        for on, parts in ((False, {"pulse", "bus", "wayland-7"}),
                          (True, {"pulse", f"{desktop.folder(inst).relative_to(runtime)}/Xauthority"})):
            inst.update(separate_desktop=on)
            with (mock.patch.dict(os.environ, real), mock.patch.object(desktop, "start"),
                  mock.patch.object(app.shutil, "which", side_effect=lambda tool: f"/bin/{tool}"),
                  mock.patch.object(app, "scope_prefix", return_value=[]),
                  mock.patch.object(app.subprocess, "Popen") as popen):
                popen.return_value.pid = os.getpid()
                popen.return_value.wait.side_effect = app.subprocess.TimeoutExpired("x", 1)
                app.run("cap", "roblox://placeId=1")
            cmd, env = popen.call_args.args[0], popen.call_args.kwargs["env"]
            self.assertEqual(cmd[-3:], ["/bin/mocktail", "--play", "roblox://placeId=1"])
            start = cmd.index(str(inst.dir / "runtime")) + 1
            self.assertEqual(set(cmd[start:cmd.index("--", start)]), parts)
            self.assertLess(cmd.index("--mount"), cmd.index("--user"))  # still root
            self.assertEqual("DBUS_SESSION_BUS_ADDRESS" in env, not on)
            self.assertEqual("WAYLAND_DISPLAY" in env, not on)
            inst.pid_file.unlink()

    def test_nightcap_runtime_folder_holds_only_the_wanted_parts(self):
        run = self.home / "run"
        (run / "keep").mkdir(parents=True)
        (run / "keep/file").write_text("kept")
        (run / "deep").mkdir()
        (run / "deep/key").write_text("key")
        (run / "mocktail.lock").touch()
        done = subprocess.run(["unshare", "--map-root-user", "--mount", "sh", "-c", nightcap.RUNTIME,
                               "runtime", run, self.home / "stage", "keep", "deep/key", "--", "sh",
                               "-c", 'cd "$1"; ls; cat keep/file deep/key; touch new', "sh", run],
                              capture_output=True, text=True)
        if "Operation not permitted" in done.stderr and "unshare" in done.stderr:
            self.skipTest("no user namespaces here")
        self.assertEqual((done.stdout, done.stderr), ("deep\nkeep\nkeptkey", ""))
        self.assertTrue((run / "mocktail.lock").exists() and not (run / "new").exists())

    def test_nightcap_log(self):
        line = "[I/Roblox] 2026-12-28T19:38:46.549Z,43.5,9c1ff6c0,6 [FLog::SingleSurfaceApp] {}: (stage:x).\n"
        home, game = line.format("returnToLuaApp"), line.format("launchUGCGame")
        for text, expected in ((home, True), (home + game, False), (home + game + home, True),
                               (home.replace("returnToLuaApp", "pauseLuaApp"), False)):
            self.assertEqual(data.on_home_page(text), expected, text)
        window, end = "  [window] Creating 1x1 window...\n", "[diagnostic] native runtime exit_status={}\n"
        for text, expected in ((window + end.format(0), True), (window + end.format(1), False),
                               (window + end.format(0) + window, False), ("", False)):
            self.assertEqual(nightcap.ended_well(text), expected, text)

    def test_macro_learns_the_server_of_nightcaps_game(self):
        log, alive = self.home / "log", mock.Mock(return_value=True)
        first, second = (f"2026-12-28T19:38:47.027Z,44.0,8866b6c0,6 [FLog::Output] ! Joining game "
                         f"'{n * 8}-1111-2222-3333-444444444444' place 1 at 10.0.0.1" for n in "ab")
        log.write_text(f"secret\n[I/Roblox] {first}\n" + "x" * 500 + "\n")
        joins = nightcap.joins(log, alive, pause=0)
        self.assertEqual(next(joins), first)
        log.write_text(f"[I/Roblox] {second}\n")  # started again
        self.assertEqual(next(joins), second)
        alive.return_value = False
        self.assertEqual(list(joins), [])

    def test_bridge_names_nightcaps_window(self):
        inst = self.make_nightcap()
        bridge = macro_bridge.Bridge(inst)
        with mock.patch.object(nightcap, "show_as_sober") as show:
            bridge.follow_window()
            show.assert_not_called()  # nothing runs
            self.mark_running(inst)
            bridge.follow_window()
            show.assert_called_once_with(inst)

    def test_runtime_change_keeps_macro_mode_right(self):
        xml = '<int name="FramerateCap">{}</int><token name="SavedQualityLevel">10</token>'
        inst = self.make("alt")
        inst.app_data.mkdir(parents=True)
        path = inst.app_data / data.FPS_FILE
        path.write_text(xml.format(144))
        app.set_macro_mode("alt", True)
        with mock.patch.object(nightcap.shutil, "which", return_value="/bin/mocktail"):
            app.set_runtime("alt", "nightcap")
        self.assertEqual(path.read_text(), xml.format(144))  # Sober's settings are back
        self.assertTrue(inst.meta["macro_mode"])
        self.assertEqual(inst.meta["pending_fps"], 30)

    def test_links_never_carry_login(self):
        target = quote("https://www.roblox.com/Game/PlaceLauncher.ashx?request=RequestGameJob"
                       "&placeId=123&gameId=ab-c&browserTrackerId=9", safe="")
        out = data.clean_link(f"roblox-player:1+launchmode:play+gameinfo:SECRET"
                              f"+placelauncherurl:{target}+browsertrackerid:9")
        self.assertEqual(out, "roblox://experiences/start?placeId=123&gameInstanceId=ab-c")
        self.assertEqual(data.clean_link("roblox://placeId=5"), "roblox://placeId=5")
        for bad in ("https://roblox.com", "--help", "roblox-player:1+launchmode:app",
                    "roblox://a b", "roblox://x?ticket=1"):
            with self.assertRaises(ValueError):
                data.clean_link(bad)

    def test_account_and_avatar_address(self):
        inst = self.make("alt")
        self.assertIsNone(data.account(inst.app_data))
        path = inst.sober / "data/sober/appData/LocalStorage/appStorage.json"
        path.parent.mkdir(parents=True)
        path.write_text('{"UserId": "7", "Username": "bob", "DisplayName": "Bob"}')
        self.assertEqual(data.account(inst.app_data), {"id": "7", "username": "bob", "display": "Bob"})
        good = "https://tr.rbxcdn.com/a.png"
        self.assertEqual(data.avatar_url('{"data": [{"imageUrl": "%s"}]}' % good), good)
        for bad in ("http://tr.rbxcdn.com/a", "https://evil.com/a", "https://evilrbxcdn.com/a"):
            with self.assertRaises(ValueError):
                data.avatar_url('{"data": [{"imageUrl": "%s"}]}' % bad)


if __name__ == "__main__":
    unittest.main()
