from base64 import b64decode
import io
import tarfile
import unittest

from hold_plan import SafetyBudget, hold_plan
from hold_sip import joint_window, NANOSECONDS
from routed_calibration import WARMUP_RESERVE_SECONDS, auto_userspace_carries_rtp, command, kernel_issues


class HoldTopologyTest(unittest.TestCase):
    def test_inverted_roles_keep_physical_host_locks(self):
        sbc, _ = command("sbc", "0" * 12, b"index", (10, 30), "lightsail")
        generator, _ = command("generator", "0" * 12, None, (10, 30), "hostinger")
        self.assertEqual(sbc[-2], "luminor-sbc-lab")
        self.assertIn("sudo -n systemd-run", sbc[-1])
        self.assertIn("aws-suite.lock", sbc[-1])
        self.assertEqual(generator[-2], "luminor-hostinger-vps")
        self.assertIn("/run/luminor-p7-native.lock", generator[-1])
        self.assertNotIn("sudo -n", generator[-1])

    def test_local_lightsail_keeps_exclusive_lock_and_one_sbc_cpu(self):
        limits = hold_plan(50, 10, 60)
        kwargs = {"qualify": True, "local_bridge": True, "caps": 10}
        ssh, archive = command("generator", "2"*12, b"index", (50, 60), "lightsail",
                               local_sbc_vcpus=1, **kwargs)
        self.assertIn("sudo -n systemd-run", ssh[-1])
        self.assertIn("aws-suite.lock", ssh[-1])
        self.assertIn("MemoryMax=275M", ssh[-1])
        self.assertIn(f"RuntimeMaxSec={limits.runtime_s}s", ssh[-1])
        self.assertIn(f"LimitFSIZE={limits.file_mib}M", ssh[-1])
        self.assertIn("lightsail local-bridge 1 50 10 60", ssh[-1])
        with tarfile.open(fileobj=io.BytesIO(b64decode(archive))) as bundle:
            self.assertIn("lab/performance/bridge_internal_latency.py", bundle.getnames())
            self.assertIn("lab/check-p7-media-call-correlation.py", bundle.getnames())
        for runtime, vcpus, mode in ((None, 1, "userspace"), (b"index", 2, "userspace"),
                                      (b"index", 2, "kernel"), (b"index", 1, "auto")):
            with self.subTest(runtime=runtime, vcpus=vcpus, mode=mode), self.assertRaises(ValueError):
                command("generator", "2"*12, runtime, (50, 60), "lightsail", mode,
                        local_sbc_vcpus=vcpus, **kwargs)

    def test_warmup_only_extends_local_lightsail_bridge_and_retains_safety_controls(self):
        plan = hold_plan(12, 4, 30)
        controls = {"qualify": True, "local_bridge": True, "caps": 4, "local_sbc_vcpus": 1}
        cold, _ = command("generator", "2"*12, b"index", (12, 30), "lightsail", **controls)
        warm, archive = command("generator", "2"*12, b"index", (12, 30), "lightsail", warmup=True, **controls)
        self.assertNotIn("--aquecimento", cold[-1])
        self.assertIn("--aquecimento", warm[-1])
        self.assertIn(f"RuntimeMaxSec={plan.runtime_s + WARMUP_RESERVE_SECONDS}s", warm[-1])
        self.assertIn(f"LimitFSIZE={plan.file_mib}M", warm[-1])
        self.assertIn("MemoryMax=275M", warm[-1])
        self.assertIn("aws-suite.lock", warm[-1])
        with tarfile.open(fileobj=io.BytesIO(b64decode(archive))) as bundle:
            script = bundle.extractfile("routed_qualify.sh").read().decode()
            self.assertIn("disk_min + 8192", script)
            self.assertIn(f"lifetime + {WARMUP_RESERVE_SECONDS}", script)
            self.assertLess(script.index("ng_drained warmup/ng-after.json"),
                            script.index('LUMINOR_PERF_DEFER_LOCAL_VALIDATION=1 "${hold_command[@]}"'))
        kernel, _ = command("generator", "2"*12, b"index", (12, 30), "lightsail", "kernel", warmup=True, **controls)
        self.assertIn("lightsail local-kernel 1 12 4 30", kernel[-1])
        self.assertIn(f"RuntimeMaxSec={plan.runtime_s + WARMUP_RESERVE_SECONDS}s", kernel[-1])
        self.assertIn("--aquecimento", kernel[-1])
        with self.assertRaises(ValueError):
            command("generator", "2"*12, b"index", (12, 30), "lightsail", "kernel",
                    warmup=True, capture_sink=True, **controls)
        for host, mode in (("hostinger", "userspace"), ("lightsail", "auto")):
            with self.subTest(host=host, mode=mode), self.assertRaises(ValueError):
                command("generator", "2"*12, b"index", (12, 30), host, mode, warmup=True, **controls)
        with self.assertRaises(ValueError):
            command("generator", "2"*12, b"index", (12, 30), "lightsail", warmup=True,
                    **{**controls, "local_bridge": False})

    def test_socket_trace_is_private_pinned_and_scoped_to_short_userspace(self):
        controls = {"qualify": True, "local_bridge": True, "caps": 12, "local_sbc_vcpus": 1}
        path = "/var/tmp/luminor-strace.X/usr/bin/strace"
        trace = {"trace_socket": path, "trace_socket_sha256": "a"*64}
        ssh, archive = command("generator", "2"*12, b"index", (64, 30), "lightsail", **controls, **trace)
        self.assertNotIn(path, ssh[-1])
        self.assertIn("KillMode=control-group", ssh[-1])
        with tarfile.open(fileobj=io.BytesIO(b64decode(archive))) as bundle:
            self.assertEqual(bundle.extractfile("socket-trace.index").read().decode(), path + "\n" + "a"*64 + "\n")
            script = bundle.extractfile("routed_sbc.sh").read().decode()
            self.assertIn("--kill-on-exit -f -ttt -T", script)
            self.assertIn("-e trace=socket,bind,epoll_ctl", script)
            self.assertIn('TracerPid:', script)
        for host, forwarding, load, options in (
            ("lightsail", "kernel", (64, 30), trace),
            ("hostinger", "userspace", (64, 30), trace),
            ("lightsail", "userspace", (64, 1800), trace),
            ("lightsail", "userspace", (151, 30), trace),
            ("lightsail", "userspace", (64, 30), {"trace_socket": path}),
            ("lightsail", "userspace", (64, 30), {**trace, "trace_socket": "/usr/bin/strace"}),
            ("lightsail", "userspace", (64, 30), {**trace, "trace_socket": path + ";id"}),
        ):
            with self.subTest(host=host, forwarding=forwarding, load=load, options=options), self.assertRaises(ValueError):
                command("generator", "2"*12, b"index", load, host, forwarding, **controls, **options)
        _, archive = command("generator", "2"*12, b"index", (64, 30), "lightsail", **controls)
        with tarfile.open(fileobj=io.BytesIO(b64decode(archive))) as bundle:
            self.assertNotIn("socket-trace.index", bundle.getnames())

    def test_local_kernel_keeps_scope_and_requires_matching_ports(self):
        kwargs = {"qualify": True, "local_bridge": True, "local_sbc_vcpus": 1, "caps": 2}
        ssh, bundle = command("generator", "7"*12, b"index", (10, 60), "lightsail", "kernel", **kwargs)
        self.assertIn("lightsail local-kernel 1 10 2 60", ssh[-1])
        self.assertIn("aws-suite.lock", ssh[-1])
        with tarfile.open(fileobj=io.BytesIO(b64decode(bundle))) as archive:
            self.assertIn("lab/performance/hold_kernel.py", archive.getnames())
            self.assertIn("lab/performance/rc2_report.py", archive.getnames())
        with self.assertRaises(ValueError):
            command("generator", "7"*12, b"index", (10, 60), "hostinger", "kernel", **kwargs)
        report = {"kernel": {"valid": True, "ports": [20000, 20002]}, "kernel_status": 0,
                  "rtp": {"legs": {"uac_sbc": {"destination_ports": [20000]},
                                   "uas_sbc": {"destination_ports": [20002]}}}}
        self.assertEqual(kernel_issues(report), [])
        report["kernel"]["ports"] = [20000, 20004]
        self.assertTrue(kernel_issues(report))
        report["kernel"]["valid"] = False
        self.assertTrue(kernel_issues(report))

    def test_capture_sink_is_opt_in_for_local_lightsail_kernel_and_keeps_caps(self):
        controls = {"qualify": True, "local_bridge": True, "local_sbc_vcpus": 1, "caps": 30}
        args = ("generator", "7"*12, b"index", (150, 60), "lightsail", "kernel")
        base, default_bundle = command(*args, **controls)
        sink, enabled_bundle = command(*args, capture_sink=True, **controls)
        self.assertNotIn("--captura-sink", base[-1])
        self.assertIn("--captura-sink", sink[-1])
        gzip_command, gzip_bundle = command(*args, capture_sink="gzip", **controls)
        self.assertIn("--captura-compacta", gzip_command[-1])
        self.assertEqual(gzip_bundle, enabled_bundle)
        limited, _ = command(*args, capture_sink="gzip", stored_capture_mib=32, **controls)
        self.assertIn("--captura-compacta 32", limited[-1])
        self.assertIn("LimitFSIZE=32M", limited[-1])
        for options in (dict(capture_sink=True, stored_capture_mib=32),
                        dict(capture_sink="gzip", stored_capture_mib=31),
                        dict(capture_sink="gzip", stored_capture_mib=8192)):
            with self.assertRaises(ValueError):
                command(*args, **controls, **options)
        with self.assertRaises(ValueError):
            command(*args[:4], "hostinger", "userspace", capture_sink="gzip", **controls)
        plan = hold_plan(150, 30, 60)
        for argv in (base, sink):
            self.assertIn("MemoryMax=275M", argv[-1])
            self.assertIn(f"LimitFSIZE={plan.file_mib}M", argv[-1])
            self.assertIn(f"RuntimeMaxSec={plan.runtime_s}s", argv[-1])
            self.assertIn("aws-suite.lock", argv[-1])
        with tarfile.open(fileobj=io.BytesIO(b64decode(default_bundle))) as archive:
            self.assertNotIn("lab/performance/capture_sink.py", archive.getnames())
        with tarfile.open(fileobj=io.BytesIO(b64decode(enabled_bundle))) as archive:
            self.assertIn("lab/performance/capture_sink.py", archive.getnames())
        for host, mode in (("hostinger", "kernel"), ("lightsail", "userspace"), ("lightsail", "auto")):
            with self.subTest(host=host, mode=mode), self.assertRaises(ValueError):
                command(*args[:4], host, mode, capture_sink=True, **controls)
        for extra in ({"qualify": False}, {"local_bridge": False}, {"local_sbc_vcpus": 2}, {"rc2": object()}):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                command(*args, capture_sink=True, **{**controls, **extra})

    def test_lightsail_refuses_sbc_without_runtime(self):
        with self.assertRaises(ValueError):
            command("sbc", "0" * 12, None, (10, 30), "lightsail")

    def test_auto_requires_paired_sbc_and_short_load(self):
        for role, runtime, hold in (("generator", b"index", (10, 30)),
                                    ("sbc", None, (10, 30)), ("sbc", b"index", None)):
            with self.subTest(role=role, runtime=runtime, hold=hold), self.assertRaises(ValueError):
                command(role, "0" * 12, runtime, hold, "hostinger", "auto")
        for host in ("lightsail", "hostinger"):
            ssh, archive = command("sbc", "0" * 12, b"index", (10, 30), host, "auto")
            self.assertIn(f"hold {host} auto", ssh[-1])
            self.assertIn("read -r -t 45 payload", ssh[-1])
            self.assertNotIn(archive, ssh[-1])
            self.assertLess(len(ssh[-1]), 2_000)

    def test_auto_userspace_requires_udp_socket_traffic_in_both_directions(self):
        metrics = {"cobertura": {"intervalo_monotonico_s": 28},
                   "rede": {"udp_delta": {"InDatagrams": 28_000, "OutDatagrams": 28_000}}}
        self.assertTrue(auto_userspace_carries_rtp(metrics, 10))
        metrics["rede"]["udp_delta"]["InDatagrams"] = 0
        self.assertFalse(auto_userspace_carries_rtp(metrics, 10))

    def test_long_windows_bind_both_hosts_to_the_same_resource_plan(self):
        plan = hold_plan(10, 2, 1800)
        self.assertGreater(plan.file_mib, 512)
        self.assertGreater(plan.runtime_s, plan.generator_deadline_s + plan.analysis_deadline_s)
        self.assertGreater(plan.idle_s, plan.generator_deadline_s)
        for role, host, runtime in (("sbc", "hostinger", b"index"), ("generator", "lightsail", None)):
            ssh, _ = command(role, "0" * 12, runtime, (10, 1800), host)
            self.assertIn(f"RuntimeMaxSec={plan.runtime_s}s", ssh[-1])
            self.assertIn(f"LimitFSIZE={plan.file_mib}M", ssh[-1])
            self.assertIn(f"hold {host} userspace 10 2 1800", ssh[-1])
        with self.assertRaisesRegex(ValueError, "Captura prevista"):
            hold_plan(100, 2, 3600)
        with self.assertRaisesRegex(ValueError, "Userspace"):
            command("sbc", "0" * 12, b"index", (10, 1800), "lightsail", "kernel")

    def test_long_local_bridge_and_kernel_keep_sbc_alive_through_drain(self):
        budget = SafetyBudget(capture_mib=4096)
        plan = hold_plan(36, 8, 1800, budget)
        self.assertGreater(plan.hold_s, 1800)
        self.assertGreater(plan.runtime_s, plan.sipp_timeout_s + plan.analysis_deadline_s)
        for mode in ("userspace", "kernel"):
            with self.subTest(mode=mode):
                ssh, bundle = command("generator", "8"*12, b"index", (36, 1800), "lightsail", mode,
                                      qualify=True, local_bridge=True, local_sbc_vcpus=1, caps=8, budget=budget)
                self.assertIn(f"RuntimeMaxSec={plan.runtime_s}s", ssh[-1])
                with tarfile.open(fileobj=io.BytesIO(b64decode(bundle))) as archive:
                    script = archive.extractfile("routed_qualify.sh").read().decode()
                self.assertIn('"$media_s" "$local_rc2" "$lifetime" "$host"', script)
                self.assertIn('hold "$forwarding" "$host" "$sbc_lifetime"', script)

    def test_joint_window_uses_intersection(self):
        def span(start, end):
            return {"plateau_start_ns": start * NANOSECONDS, "plateau_end_ns": end * NANOSECONDS}
        result = joint_window(span(0, 80), span(10, 73), 60)
        self.assertEqual(result["window_start_ns"], 11_500_000_000)
        with self.assertRaises(ValueError):
            joint_window(span(0, 70), span(15, 80), 60)


if __name__ == "__main__":
    unittest.main()
