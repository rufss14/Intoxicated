import os
import sys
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
import desktop
import intoxicated as app
import nightcap
import sober
import report
import roblox_data as data


COMMAND = nightcap.command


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
        p = mock.patch.object(nightcap, "command", return_value=["mocktail"])  # maybe not installed
        self.command = p.start()
        self.addCleanup(p.stop)
        # What is installed or open on this computer must not matter.
        for module, name, value in ((nightcap, "installed", True), (sober, "installed", True),
                                    (sober, "running", False)):
            p = mock.patch.object(module, name, return_value=value)
            p.start()
            self.addCleanup(p.stop)

    def mark_running(self, inst):
        inst.pid_file.write_text(f"{os.getpid()} {app.start_time(os.getpid())}")

    def test_rejects_path_names(self):
        for name in ("../x", "a/b", "", ".", "..", "-x", "a\n"):
            with self.assertRaises(app.Error):
                app.Instance(name)

    def test_saves_from_several_threads_all_arrive(self):
        app.create("alt")
        inst, failed = app.Instance("alt"), []

        def save(key):
            try:
                for n in range(40):
                    inst.update(**{key: n})
            except OSError as e:
                failed.append(e)
        keys = ["cpu_limit", "memory_limit", "volume", "playtime"]
        threads = [threading.Thread(target=save, args=(k,)) for k in keys]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(failed, [])
        self.assertEqual([inst.meta[k] for k in keys], [39] * 4)

    def test_meta_follows_the_file_and_cannot_be_changed_through_it(self):
        app.create("alt")
        inst = app.Instance("alt")
        inst.meta["links"]["x"] = "roblox://placeId=1"
        self.assertEqual(inst.meta["links"], {})
        inst.meta_file.write_text('{"notes": "by hand"}')
        self.assertEqual(inst.meta["notes"], "by hand")

    def test_stop_all_carries_on_past_a_failure(self):
        for name in ("a", "b"):
            self.mark_running(self.make(name))
        stopped = []

        def stop(name):
            stopped.append(name)
            if name == "a":
                raise app.Error("did not stop")
        with mock.patch.object(app, "stop", stop), self.assertRaisesRegex(app.Error, "a"):
            app.stop_all()
        self.assertEqual(stopped, ["a", "b"])

    def test_stopping_a_game_that_just_ended_is_not_an_error(self):
        app.kill_game(2**22 + 1)  # no such process

    def test_graphics_quality_needs_roblox_settings_and_a_stopped_instance(self):
        inst = self.make("alt")
        self.assertIsNone(inst.quality)
        inst.app_data.mkdir(parents=True, exist_ok=True)
        (inst.app_data / data.FPS_FILE).write_text('<token name="SavedQualityLevel">0</token>')
        inst.apply_quality(3)
        self.assertEqual(inst.quality, 3)
        self.mark_running(inst)
        with self.assertRaises(app.Error):
            inst.apply_quality(1)

    def test_sound_and_frame_rate_from_the_command_line(self):
        inst = self.make("alt")
        with mock.patch.object(app, "apply_sound"):
            self.assertEqual(app.main(["mute", "alt"]), 0)
            self.assertTrue(inst.meta["muted"])
            self.assertEqual(app.main(["unmute", "alt"]), 0)
            self.assertFalse(inst.meta["muted"])
            self.assertEqual(app.main(["volume", "alt", "40"]), 0)
            self.assertEqual(inst.meta["volume"], 40)
        self.assertEqual(app.main(["fps", "alt", "144"]), 0)
        self.assertEqual(inst.fps, 144)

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

    def make(self, name, runtime="nightcap"):
        app.create(name)
        app.set_runtime(name, runtime)
        return app.Instance(name)

    def make_sober(self, name, config="{}"):
        inst = self.make(name, "sober")
        path = inst.home / sober.CONFIG
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(config)
        return inst

    def start(self, name, link=None, **options):
        """Start an instance without starting anything. Returns its command and environment."""
        game, real = mock.Mock(pid=os.getpid()), subprocess.Popen
        game.wait.side_effect = subprocess.TimeoutExpired("x", 1)
        with (mock.patch.object(app, "scope_prefix", return_value=[]),
              mock.patch.object(app.shutil, "which", side_effect=lambda tool: f"/bin/{tool}"),
              mock.patch.object(desktop, "start"),
              mock.patch.object(app.subprocess, "Popen", side_effect=lambda cmd, **kw:
                                real(cmd, **kw) if cmd[0] == "cp" else game) as popen):
            app.run(name, link, **options)
        return popen.call_args.args[0], popen.call_args.kwargs["env"]

    def finish_session(self, inst, log, **meta):
        marker = inst.home / inst.program.SETUP_MARKER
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
        self.assertEqual(self.finish_session(
            inst, "[diagnostic] native runtime exit_status=0"), "clean")
        self.assertIn(inst.meta["playtime"], (60, 61))
        self.assertIsNone(inst.settle())  # counted once only
        inst.update(session_open=True, last_started=1000, playtime=0)
        inst.settle(1090)  # a known end beats the log's timestamp
        self.assertEqual(inst.meta["playtime"], 90)
        self.assertEqual(self.finish_session(inst, "boom"), "unexpected")
        self.assertTrue(inst.meta["unexpected"])
        self.assertEqual(self.finish_session(inst, "boom", stop_requested=True), "clean")
        self.assertEqual(self.finish_session(inst, "boom", session_boot="old"), "clean")

    def test_duplicate_has_settings_but_no_login(self):
        inst = self.make("alt")
        config = inst.home / nightcap.CONFIG
        config.parent.mkdir(parents=True)
        config.write_text("theme: dark\nauth:\n  use_libsecret: true\n")
        (inst.app_data / "LocalStorage").mkdir(parents=True)
        (inst.home / nightcap.DATA / "auth").mkdir()
        inst.update(notes="private", colour="red")
        app.duplicate("alt", "copy")
        new = app.Instance("copy")
        self.assertEqual((new.home / nightcap.CONFIG).read_text(),
                         "theme: dark\nauth:\n  use_libsecret: false\n")
        self.assertEqual((new.meta["colour"], new.meta["notes"]), ("red", ""))
        self.assertFalse((new.home / nightcap.DATA / "auth").exists() or new.app_data.exists())

    def test_instance_without_robloxs_files_gets_them(self):
        inst = self.make("old")
        inst.meta_file.write_text('{"runtime": "waydroid"}')
        own = self.home / nightcap.DATA
        (own / "payloads/1").mkdir(parents=True)
        (own / "current.json").write_text("{}")
        self.assertFalse(inst.ready)
        self.start("old")
        self.assertTrue((inst.home / nightcap.DATA / "payloads/1").is_dir())
        inst.pid_file.unlink()
        inst.app_data.mkdir(parents=True)
        path = inst.app_data / data.FPS_FILE
        path.write_text('<int name="FramerateCap">-1</int>')
        inst.update(pending_fps=0)
        self.start("old")
        self.assertEqual(inst.fps, -1)  # the user's own choice is not replaced again

    def test_old_android_needs_the_password_and_links_are_not_followed(self):
        inst, outside = self.make("old"), self.home / "outside"
        outside.mkdir()
        (outside / "file").touch()
        android = app.old_android(inst)
        android.mkdir()
        real = subprocess.run
        with mock.patch.object(app.subprocess, "run") as run:
            run.return_value.returncode = 126
            with self.assertRaisesRegex(app.Error, "kept"):
                app.delete("old", yes=True)
        self.assertEqual(run.call_args.args[0][0], "pkexec")
        self.assertEqual(run.call_args.args[0][-1], str(android.resolve()))
        self.assertTrue(inst.dir.exists())
        android.rmdir()
        android.symlink_to(outside)
        app.delete("old", yes=True)
        self.assertTrue((outside / "file").exists() and not inst.dir.exists())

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

    def test_fps_is_inherited_once_settings_exist(self):
        xml = '<a>\n<int name="FramerateCap">{}</int>\n<int name="Other">-1</int>\n</a>'
        main = self.home / nightcap.APP_DATA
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
                     lambda: app.recopy_files("alt")):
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

    def test_play_remembers_the_way(self):
        app.create("a")
        with mock.patch.object(app, "run") as run:
            app.play("a", "desktop")
            self.assertTrue(app.Instance("a").meta["separate_desktop"])
            app.play("a", "window")
            self.assertFalse(app.Instance("a").meta["separate_desktop"])
            self.assertEqual(run.call_count, 2)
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

    def test_report_leaves_out_private_details(self):
        inst = self.make("secretname")
        store = inst.app_data / "LocalStorage/appStorage.json"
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

    def test_playtime_is_kept_by_day_split_at_midnight(self):
        before = time.mktime((2026, 12, 31, 23, 0, 0, 0, 0, -1))
        days = app.add_days({}, before, before + 3 * 3600)
        self.assertEqual(days, {"2026-12-31": 3600, "2027-01-01": 7200})
        self.assertEqual(app.add_days(days, before, before + 60)["2026-12-31"], 3660)
        many = app.add_days({f"2025-{n:04}": 1 for n in range(99)}, before, before + 60)
        self.assertEqual((len(many), max(many)), (app.KEPT_DAYS, "2026-12-31"))

    def test_mode_is_remembered_and_tucking_waits_for_setup(self):
        inst = self.make("alt")
        self.assertEqual(app.mode(inst.meta), "window")
        app.set_mode("alt", "tuck")
        self.assertEqual(app.mode(inst.meta), "tuck")
        with (mock.patch.object(app.tuck, "available", return_value=True),
              mock.patch.object(app.tuck, "watch_in_background") as watch):
            self.start("alt")
            watch.assert_not_called()  # the user has to see it to log in
            inst.pid_file.unlink()
            marker = inst.home / inst.program.SETUP_MARKER
            marker.parent.mkdir(parents=True, exist_ok=True)
            marker.touch()
            self.start("alt")
            watch.assert_called_once_with("alt")
        with self.assertRaisesRegex(app.Error, "choose"):
            app.set_mode("alt", "sideways")

    def test_tuck_toggles_only_this_instances_windows(self):
        inst = mock.Mock(pid=10)
        inst.name = "alt"
        here = {"pid": 11, "address": "0x1", "workspace": {"name": "2"}}
        other = {"pid": 99, "address": "0x2", "workspace": {"name": "2"}}
        answers = {"clients": [here, other], "activeworkspace": {"id": 3}}
        with (mock.patch.object(app.tuck, "available", return_value=True),
              mock.patch.object(app.tuck, "descendants", return_value={10, 11}),
              mock.patch.object(app.tuck, "query", side_effect=answers.get),
              mock.patch.object(app.tuck, "move") as move):
            app.tuck.toggle(inst)
            move.assert_called_once_with("0x1", "special:intoxicated-alt", False)
            here["workspace"] = {"name": "special:intoxicated-alt"}
            move.reset_mock()
            app.tuck.toggle(inst)
            move.assert_called_once_with("0x1", 3, True)

    def test_desktop_draws_as_fast_as_the_game_may(self):
        for fps, expected in ((-1, 60), (30, 60), (144, 144), (1000, 240)):
            self.assertEqual(desktop.frame_rate(mock.Mock(fps=fps)), expected)

    def test_start_tells_its_steps(self):
        inst = self.make("alt")
        inst.update(separate_desktop=True)
        steps = []
        with mock.patch.object(desktop, "environment", side_effect=lambda inst, env: env):
            self.start("alt", step=steps.append)
        self.assertEqual(steps, ["Preparing files…", "Opening desktop…", "Starting Nightcap…"])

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

    def test_sober_seed_has_no_login(self):
        own = self.home / sober.DATA / "data/sober"
        (own / "packages").mkdir(parents=True)
        (own / "packages/x.apk").write_text("apk")
        (own / "cookies").write_text("secret")
        config = self.home / sober.CONFIG
        config.parent.mkdir(parents=True)
        config.write_text('// mine\n{"use_opengl": true, "use_libsecret": true}')
        inst = self.make("alt", "sober")
        app.duplicate("alt", "copy")
        for home in (inst.home, app.Instance("copy").home):
            self.assertTrue((home / sober.DATA / "data/sober/packages/x.apk").exists())
            self.assertFalse((home / sober.DATA / "data/sober/cookies").exists())
            self.assertEqual(sober.read_config(home / sober.CONFIG),
                             {"use_opengl": True, "use_libsecret": False})
        self.assertIn('"use_libsecret": true', config.read_text())

    def test_sober_config_keeps_comments_and_unknown_keys(self):
        inst = self.make_sober("alt", '// hello\n// http://x\n{"fflags": {"A": 1}, "new": 2}')
        path = inst.home / sober.CONFIG
        sober.write_config(path, {"use_opengl": True})
        self.assertTrue(path.read_text().startswith("// hello\n// http://x\n{"))
        self.assertEqual(sober.read_config(path), {"fflags": {"A": 1}, "new": 2, "use_opengl": True})
        with self.assertRaises(sober.ConfigError):
            sober.write_config(path, {"fflags": {}})
        path.write_text("{broken")
        with self.assertRaises(sober.ConfigError):
            sober.write_config(path, {"use_opengl": False})
        self.assertEqual(path.read_text(), "{broken")

    def test_low_resource_restores_graphics(self):
        inst = self.make_sober("alt", '{"graphics_optimization_mode": "quality"}')
        read = lambda: sober.read_config(inst.home / sober.CONFIG)["graphics_optimization_mode"]
        app.set_low_resource("alt", True)
        app.set_low_resource("alt", True)
        self.assertEqual(read(), "performance")
        app.set_low_resource("alt", False)
        self.assertEqual(read(), "quality")

    def test_sober_command_and_environment(self):
        inst, runtime = self.make("alt", "sober"), os.environ["XDG_RUNTIME_DIR"]
        self.open_desktop(inst)
        for on in (False, True):
            inst.update(separate_desktop=on)
            cmd, env = self.start("alt", "roblox://placeId=1")
            self.assertEqual(cmd[-3:], [sober.APP_ID, "--", "roblox://placeId=1"])
            self.assertEqual("--nosocket=wayland" in cmd, on)
            self.assertEqual(env.get("DISPLAY") == ":99", on)
            self.assertIn(f"--env=PULSE_PROP=application.id={app.sound_id(inst)}", cmd)
            hidden = cmd.index(f"{runtime}/.flatpak/{sober.APP_ID}")
            self.assertEqual(cmd[hidden + 1], f"{runtime}/app/{sober.APP_ID}")
            self.assertLess(hidden, cmd.index("--user"))  # still root
            inst.pid_file.unlink()
        with mock.patch.dict(os.environ):
            del os.environ["XDG_RUNTIME_DIR"]
            self.assertEqual(sober.root_prefix(inst), [])

    def test_folders_that_sobers_share_are_empty_inside_and_kept_outside(self):
        root = ["unshare", "--user", "--map-root-user"]
        if subprocess.run([*root, "--mount", "true"], capture_output=True).returncode:
            self.skipTest("user namespaces are not allowed here")
        prefix = sober.root_prefix(None)
        folders = [Path(p) for p in prefix[-3:-1]]
        folders[0].mkdir(parents=True)  # the other one does not exist yet
        (folders[0] / "other").touch()
        script = 'ls -A "$1" "$2"; touch "$1/mine" "$2/mine"'
        done = subprocess.run([*root, *prefix, "sh", "-c", script, "x", *folders],
                              capture_output=True, text=True)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assertNotIn("other", done.stdout)
        self.assertEqual([[f.name for f in folder.iterdir()] for folder in folders],
                         [["other"], []])

    def test_sober_log(self):
        home = 'info: app_interface$json: {"place_id":"0","type":"game_loaded"}\n'
        game = home.replace('"0"', '"123"')
        joining = "info: Roblox: 1,2 [FLog::SingleSurfaceApp] launchUGCGame: (stage:LuaApp).\n"
        for text, expected in ((home, True), (game + home, True), (home + game, False),
                               (home + joining, False), ("", False),
                               (f"info: Roblox: chat {home}", False)):
            self.assertEqual(sober.on_home_page(text), expected, text)
        inst = self.make("alt", "sober")
        self.assertEqual(self.finish_session(inst, "clean_exit_success"), "clean")
        self.assertEqual(self.finish_session(inst, "boom"), "unexpected")

    def test_problems_come_from_the_program_not_from_the_game(self):
        for program, line in ((nightcap, "Could not resolve hostname"),
                              (sober, "Failed to fetch remote manifest")):
            self.assertEqual(data.problems(line, program.PROBLEMS)[0][0],
                             f"{program.NAME} could not go online")
            self.assertEqual(data.problems("No space left on device", program.PROBLEMS)[0][0],
                             "Your disk is full")
            for chat in ("[I/Roblox] ", "info: Roblox: "):
                self.assertEqual(data.problems(chat + line, program.PROBLEMS), [])

    def test_only_one_sober_can_run(self):
        a, b = self.make("a", "sober"), self.make("b", "sober")
        c, d = self.make("c"), self.make("d")
        self.assertEqual(app.startable(["a", "b", "c", "d"]), (["a", "c", "d"], ["b"]))
        self.mark_running(a)
        self.assertEqual(app.startable(["b", "c", "d"]), (["c", "d"], ["b"]))
        with self.assertRaisesRegex(app.Error, "a already uses Sober.* run b with Nightcap"):
            app.run("b")
        self.mark_running(c)
        for inst in (c, d):
            app.require_free(inst)
        a.pid_file.unlink()
        app.require_free(b)
        with (mock.patch.object(sober, "running", return_value=True),  # the user's own Sober
              self.assertRaisesRegex(app.Error, "already have Sober open")):
            app.run("b")

    def test_instances_without_a_choice_run_what_they_are_set_up_with(self):
        inst = self.make("alt")

        def set_up(program, done):
            marker = inst.home / program.SETUP_MARKER
            marker.parent.mkdir(parents=True, exist_ok=True)
            marker.touch() if done else marker.unlink(missing_ok=True)

        for saved in ("{}", '{"runtime": ""}', '{"runtime": "waydroid"}'):
            inst.meta_file.write_text(saved)
            for has_sober, has_nightcap, expected in (
                    (False, False, "nightcap"), (True, False, "sober"), (True, True, "nightcap")):
                set_up(sober, has_sober)
                set_up(nightcap, has_nightcap)
                self.assertEqual(inst.runtime, expected, (saved, has_sober, has_nightcap))
        inst.meta_file.write_text('{"runtime": "sober"}')  # a choice stays
        self.assertEqual(inst.runtime, "sober")
        app.duplicate("alt", "copy")
        self.assertEqual(app.Instance("copy").meta["runtime"], "sober")

    def test_new_instances_use_nightcap_if_it_is_there(self):
        app.create("a")
        self.assertEqual(app.Instance("a").meta["runtime"], "nightcap")
        with mock.patch.object(nightcap, "installed", return_value=False):
            app.create("b")
            self.assertEqual(app.Instance("b").meta["runtime"], "sober")
            with self.assertRaisesRegex(app.Error, "Nightcap is not installed"):
                app.set_runtime("b", "nightcap")
        self.assertEqual(app.Instance("b").runtime, "sober")

    def test_changing_the_program_keeps_both_logins(self):
        inst, files = self.make("alt"), []
        for path in (nightcap.DATA / "auth/x", sober.DATA / "data/sober/cookies"):
            files.append(inst.home / path)
            files[-1].parent.mkdir(parents=True, exist_ok=True)
            files[-1].write_text("secret")
        self.open_desktop(inst)
        with self.assertRaisesRegex(app.Error, "desktop is running"):
            app.set_runtime("alt", "sober")
        desktop.save_state(inst, {})
        for runtime in ("sober", "nightcap"):
            app.set_runtime("alt", runtime)
            self.assertEqual(inst.runtime, runtime)
        self.assertEqual([f.read_text() for f in files], ["secret", "secret"])

    def test_macro_performance_mode_is_undone_once(self):
        for runtime in ("nightcap", "sober"):
            inst = self.make(runtime, runtime)
            path = inst.app_data / data.FPS_FILE
            path.parent.mkdir(parents=True)
            path.write_text('<int name="FramerateCap">30</int><int name="GraphicsQualityLevel">1</int>'
                            '<token name="SavedQualityLevel">1</token>')
            config = inst.home / sober.CONFIG
            config.parent.mkdir(parents=True)
            config.write_text('{"graphics_optimization_mode": "performance"}')
            app.save_json(inst.meta_file, {
                "macro_mode": True, "start_macro": True, "low_resource": runtime == "sober",
                "saved_graphics": "quality", "before_macro_mode": {"low": False, "fps": 240, "quality": 10}})
            self.start(runtime)
            inst.pid_file.unlink()
            self.assertEqual((inst.fps, data.read_quality(inst.app_data)), (240, 10))
            self.assertEqual(sober.read_config(config)["graphics_optimization_mode"],
                             "quality" if runtime == "sober" else "performance")
            left = app.read_json(inst.meta_file)
            self.assertEqual((left["macro_mode"], left["start_macro"]), (False, True))
            inst.apply_fps(60)
            self.start(runtime)
            self.assertEqual(inst.fps, 60)  # the user's own choice is not replaced again
            inst.pid_file.unlink()

    def test_keys_of_another_version_are_kept(self):
        inst = self.make("alt")
        for path in (inst.meta_file, app.root() / "settings.json"):
            path.write_text('{"from_another_version": [1], "notes": "old"}')
        inst.update(notes="new")
        app.update_settings(launch_delay=9)
        for path in (inst.meta_file, app.root() / "settings.json"):
            self.assertEqual(app.read_json(path)["from_another_version"], [1])
        self.assertEqual((inst.meta["notes"], app.settings()["launch_delay"]), ("new", 9))
        self.assertNotIn("from_another_version", inst.meta)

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
        inst = self.make("cap")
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

    def test_nightcap_command_and_environment(self):
        inst, runtime = self.make("cap"), Path(os.environ["XDG_RUNTIME_DIR"])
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
            with (mock.patch.dict(os.environ, real),
                  mock.patch.object(nightcap, "command", COMMAND)):
                cmd, env = self.start("cap", "roblox://placeId=1")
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
            self.assertEqual(nightcap.on_home_page(text), expected, text)
        window, end = "  [window] Creating 1x1 window...\n", "[diagnostic] native runtime exit_status={}\n"
        for text, expected in ((window + end.format(0), True), (window + end.format(1), False),
                               (window + end.format(0) + window, False), ("", False)):
            self.assertEqual(nightcap.ended_well(text), expected, text)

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
        path = inst.app_data / "LocalStorage/appStorage.json"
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
