"""Cross-platform adapter tests including mocked Windows 10/11 and Arch/Debian/Ubuntu checks."""

from __future__ import annotations

import os
import tempfile
import unittest
from unittest import mock

from agx_env.platforms import audio, desktop, detect, gpu, process, sandbox, system, windows_uia


class TestCrossPlatformAdapters(unittest.TestCase):
    def test_distro_detection_arch_debian_ubuntu(self):
        with tempfile.TemporaryDirectory() as tmp:
            arch_f = os.path.join(tmp, "os-arch")
            deb_f = os.path.join(tmp, "os-deb")
            ubu_f = os.path.join(tmp, "os-ubu")
            with open(arch_f, "w", encoding="utf-8") as fh:
                fh.write('NAME="Arch Linux"\nID=arch\nPRETTY_NAME="Arch Linux"\n')
            with open(deb_f, "w", encoding="utf-8") as fh:
                fh.write('NAME="Debian GNU/Linux"\nID=debian\nVERSION_ID="12"\n')
            with open(ubu_f, "w", encoding="utf-8") as fh:
                fh.write('NAME="Ubuntu"\nID=ubuntu\nID_LIKE=debian\nVERSION_ID="24.04"\n')

            self.assertEqual(detect.detect_linux_distro(arch_f)["family"], "arch")
            self.assertEqual(detect.detect_linux_distro(deb_f)["family"], "debian")
            self.assertEqual(detect.detect_linux_distro(ubu_f)["family"], "ubuntu")

        info = detect.platform_info()
        self.assertIn("os", info)
        self.assertIn("binaries", info)
        self.assertIsInstance(info["systemd"], bool)

    def test_simulated_windows_paths_and_process_flags(self):
        with mock.patch.object(process.sys, "platform", "win32"):
            kw = process.popen_kwargs(hide_window=True, new_group=True)
            self.assertIn("creationflags", kw)
            self.assertEqual(
                kw["creationflags"],
                process.CREATE_NO_WINDOW | process.CREATE_NEW_PROCESS_GROUP,
            )
            with mock.patch("agx_env.platforms.process.shutil.which", return_value="C:\\Windows\\System32\\WindowsPowerShell\\v1.0\\powershell.exe"):
                argv = process.shell_argv("Write-Output ok")
                self.assertIn("-NoProfile", argv)
                self.assertEqual(argv[-1], "Write-Output ok")

        with mock.patch.object(audio.sys, "platform", "win32"):
            with mock.patch("agx_env.platforms.audio.shutil.which", return_value="C:\\ffmpeg\\ffmpeg.exe"):
                cmd = audio.record_command("out.wav")
                self.assertIn("dshow", cmd)

    def test_system_metrics_and_cross_platform_user(self):
        user = system.current_user()
        self.assertTrue(bool(user))
        mem = system.memory_info()
        self.assertGreater(mem.get("total_mb", 0), 0)
        load = system.cpu_load()
        self.assertGreaterEqual(load["cores"], 1)
        disk = system.disk_usage()
        self.assertGreater(disk.get("total_gb", 0), 0)

    def test_bwrap_argv_and_sandbox_execution(self):
        with tempfile.TemporaryDirectory() as tmp:
            # Verify /lib symlink vs real directory both construct valid bwrap arguments
            with mock.patch("agx_env.platforms.sandbox.os.path.islink", side_effect=lambda p: p == "/lib"), \
                 mock.patch("agx_env.platforms.sandbox.os.path.isdir", return_value=True):
                argv = sandbox.build_bwrap_argv(tmp, "echo hi", allow_network=False)
                self.assertIn("--unshare-net", argv)
                self.assertIn("--symlink", argv)
                self.assertIn("--ro-bind", argv)

            # Live isolated command execution without shell bombs
            res = sandbox.run_sandboxed_command("printf agx-ok", work_dir=tmp, timeout=5, prefer_bwrap=False)
            self.assertTrue(res["ok"])
            self.assertEqual(res["stdout"], "agx-ok")
            self.assertFalse(res["sandboxed"])

            caps = sandbox.sandbox_capabilities()
            self.assertIn("os_namespace_sandbox", caps)

    def test_windows_uia_guards_and_virtual_screen_clamp(self):
        self.assertTrue(windows_uia.is_protected_pid(1234, self_pid=1234))
        self.assertFalse(windows_uia.is_protected_pid(5678, self_pid=1234))
        self.assertTrue(windows_uia.is_sensitive_control(name="Password Box", is_password=False))
        self.assertTrue(windows_uia.is_sensitive_control(name="Input", is_password=True))
        self.assertFalse(windows_uia.is_sensitive_control(name="Search query", control_type="EditControl", is_password=False))

        blocked = windows_uia.type_unicode_text(
            "secret",
            active_control={"name": "Password", "control_type": "Edit", "is_password": True},
        )
        self.assertFalse(blocked["ok"])
        self.assertIn("password", blocked["error"].lower())

        cx, cy = windows_uia.clamp_to_virtual_screen(-200, 3000, 120, 120, bounds=(0, 0, 1920, 1080))
        self.assertEqual((cx, cy), (0, 960))

    def test_gpu_and_desktop_open_url_safety(self):
        cuda_ok, backend = gpu.has_cuda_runtime()
        self.assertIsInstance(cuda_ok, bool)
        self.assertTrue(bool(backend))
        ok_bad, _ = desktop.open_url("file:///etc/passwd")
        self.assertFalse(ok_bad)
        with mock.patch("agx_env.platforms.desktop.webbrowser.open", return_value=True):
            ok_good, _ = desktop.open_url("https://localhost:8765")
            self.assertTrue(ok_good)

    def test_audio_virtual_mic_exclusion(self):
        fake_hostapis = [{"name": "MME"}, {"name": "Windows WASAPI"}]
        fake_devs = [
            {"name": "Steam Streaming Microphone", "hostapi": 0, "max_input_channels": 2, "max_output_channels": 0, "default_samplerate": 48000},
            {"name": "Built-in Mic", "hostapi": 1, "max_input_channels": 1, "max_output_channels": 0, "default_samplerate": 16000},
            {"name": "Stereo Mix", "hostapi": 0, "max_input_channels": 2, "max_output_channels": 0, "default_samplerate": 44100},
        ]
        fake_sd = mock.MagicMock()
        fake_sd.query_hostapis.return_value = fake_hostapis
        fake_sd.query_devices.return_value = fake_devs
        with mock.patch.dict("sys.modules", {"sounddevice": fake_sd}):
            res = audio.list_audio_devices()
            self.assertEqual([d["name"] for d in res["inputs"]], ["Built-in Mic"])
            self.assertEqual(audio.pick_preferred_mic_index(), 1)


if __name__ == "__main__":
    unittest.main()
