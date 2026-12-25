import os
import sys
import struct
import tempfile
import threading
import unittest
import zipfile
import zlib
from pathlib import Path
from unittest import mock
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import desktop
import intoxicated as app
import macro_bridge
import macro_data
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
        main = self.home / app.APP_DIR
        (main / data.FPS_FILE).parent.mkdir(parents=True)
        (main / data.FPS_FILE).write_text(xml.format(240))
        inst = self.make("alt")
        self.assertEqual((inst.fps, inst.meta["pending_fps"]), (240, 240))
        inst.apply_fps(240)  # first start: Roblox has not written its file
        self.assertEqual(inst.meta["pending_fps"], 240)
        path = inst.sober / data.FPS_FILE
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

    def test_macro_mode_puts_everything_back(self):
        inst = self.make("alt")
        path = inst.sober / data.FPS_FILE
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('<int name="FramerateCap">240</int><int name="GraphicsQualityLevel">21</int>'
                        '<token name="SavedQualityLevel">10</token>')
        app.set_macro_mode("alt", True)
        self.assertEqual((inst.fps, data.read_quality(inst.sober)), (30, 1))
        self.assertTrue(inst.meta["low_resource"])
        app.set_macro_mode("alt", False)
        self.assertEqual((inst.fps, data.read_quality(inst.sober)), (240, 10))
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
        self.assertIsNone(data.account(inst.sober))
        path = inst.sober / "data/sober/appData/LocalStorage/appStorage.json"
        path.parent.mkdir(parents=True)
        path.write_text('{"UserId": "7", "Username": "bob", "DisplayName": "Bob"}')
        self.assertEqual(data.account(inst.sober), {"id": "7", "username": "bob", "display": "Bob"})
        good = "https://tr.rbxcdn.com/a.png"
        self.assertEqual(data.avatar_url('{"data": [{"imageUrl": "%s"}]}' % good), good)
        for bad in ("http://tr.rbxcdn.com/a", "https://evil.com/a", "https://evilrbxcdn.com/a"):
            with self.assertRaises(ValueError):
                data.avatar_url('{"data": [{"imageUrl": "%s"}]}' % bad)


if __name__ == "__main__":
    unittest.main()
