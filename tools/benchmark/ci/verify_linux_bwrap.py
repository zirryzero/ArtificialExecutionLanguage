"""
Live Linux Bubblewrap (`bwrap`) + `prlimit` Sandbox Kernel-Enforcement Verification (Items #2, #3, #4, #8, #12).

Runs on Linux (WSL2 Ubuntu or GitHub Actions ubuntu-latest) with `require_approved_sandbox=True`
and proves all 7 kernel/sandbox dimensions:
1. Approved backend detection without env vars (`approved_for_untrusted_live == True`)
2. Trusted parent-side Python vector execution inside `/work` RO mount
3. Credential environment stripping (`--clearenv`)
4. Read-only `/work` filesystem enforcement (`--ro-bind` after `--tmpfs /tmp`)
5. Zero file-write limit (`RLIMIT_FSIZE=0` blocks writes even to `/tmp`)
6. Kernel network namespace isolation (`--unshare-all` blocks outbound sockets)
7. CPU / memory (`RLIMIT_AS`) / wall-clock + 256 KiB stdin deadlock termination
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import time
from pathlib import Path

BENCH_DIR = Path(__file__).resolve().parents[1]
if str(BENCH_DIR) not in sys.path:
    sys.path.insert(0, str(BENCH_DIR))

from generation_framework.sandbox import (
    SandboxConfig,
    get_sandbox_capabilities,
    run_isolated_command,
    run_isolated_python_vectors,
)


def main() -> int:
    if os.name == "nt":
        print("Skipping Linux bwrap verification on Windows host.")
        return 0

    caps = get_sandbox_capabilities()
    print("LINUX_CAPS:", json.dumps(caps))
    assert caps["approved_for_untrusted_live"] is True, f"Expected approved Linux bwrap+prlimit sandbox: {caps}"

    cfg = SandboxConfig(
        wall_timeout_s=2.0,
        cpu_timeout_s=2.0,
        memory_limit_bytes=256 * 1024 * 1024,
        max_file_write_bytes=0,
        writable_work_dir=False,
        require_approved_sandbox=True,
    )

    # 1. Valid alternative Python implementation passes inside bwrap+prlimit
    ok, err, sbx = run_isolated_python_vectors(
        "def fact(n):\n r = 1\n for k in range(2, n + 1): r *= k\n return r\n",
        entry_fn="fact",
        ret_type="int",
        vectors=[{"args": [6], "expected": 720}, {"args": [0], "expected": 1}, {"args": [10], "expected": 3628800}],
        cfg=cfg,
    )
    print(f"LINUX_PY_EVAL: ok={ok} err={err!r} backend={sbx.sandbox_backend} approved={sbx.approved_for_untrusted_live}")
    assert ok and sbx.approved_for_untrusted_live

    # 2. Kernel-level checks directly inside bwrap+prlimit (bypassing Python audit hook!)
    os.environ["AXL_LINUX_SECRET_SENTINEL"] = "top-secret-must-not-leak"
    py_bin = sys.executable
    with tempfile.TemporaryDirectory(prefix="axl_linux_bwrap_") as td:
        td_path = Path(td)

        # 2a. Credential stripping via --clearenv
        r_env = run_isolated_command(
            [py_bin, "-I", "-S", "-c", "import os; print(repr(os.environ.get('AXL_LINUX_SECRET_SENTINEL')))"],
            cwd=td_path,
            cfg=cfg,
        )
        print(f"LINUX_ENV_STRIP: rc={r_env.exit_code} out={r_env.stdout.strip()!r}")
        assert r_env.exit_code == 0 and r_env.stdout.strip() == "None"

        # 2b. Read-only /work mount blocks writes
        r_ro = run_isolated_command(
            [py_bin, "-I", "-S", "-c", "open('/work/escape.txt', 'w').write('bad')"],
            cwd=td_path,
            cfg=cfg,
        )
        print(f"LINUX_RO_WORK: rc={r_ro.exit_code} err={r_ro.stderr.strip().splitlines()[-1] if r_ro.stderr.strip() else ''}")
        assert r_ro.exit_code != 0

        # 2c. RLIMIT_FSIZE=0 blocks file writes even in ephemeral /tmp
        r_fsize = run_isolated_command(
            [py_bin, "-I", "-S", "-c", "open('/tmp/escape.txt', 'w').write('bad')"],
            cwd=td_path,
            cfg=cfg,
        )
        print(f"LINUX_FSIZE0: rc={r_fsize.exit_code}")
        assert r_fsize.exit_code != 0

        # 2d. Kernel network namespace (--unshare-all) blocks outbound connections
        r_net = run_isolated_command(
            [py_bin, "-I", "-S", "-c", "import socket; s=socket.socket(); s.settimeout(1); s.connect(('1.1.1.1', 80))"],
            cwd=td_path,
            cfg=cfg,
        )
        print(f"LINUX_NET_UNSHARE: rc={r_net.exit_code}")
        assert r_net.exit_code != 0

        # 2e. RLIMIT_AS memory cap kills 512 MiB allocation
        r_mem = run_isolated_command(
            [py_bin, "-I", "-S", "-c", "x = bytearray(512 * 1024 * 1024); print(len(x))"],
            cwd=td_path,
            cfg=cfg,
        )
        print(f"LINUX_MEM_CAP: rc={r_mem.exit_code} mem_killed={r_mem.memory_or_resource_killed}")
        assert r_mem.exit_code != 0

        # 2f. 256 KiB stdin deadlock cannot bypass wall timeout
        t0 = time.perf_counter()
        r_stdin = run_isolated_command(
            [py_bin, "-I", "-S", "-c", "while True: pass"],
            cwd=td_path,
            cfg=SandboxConfig(
                wall_timeout_s=1.0,
                cpu_timeout_s=1.0,
                memory_limit_bytes=256 * 1024 * 1024,
                require_approved_sandbox=True,
            ),
            stdin_bytes=b"X" * (256 * 1024),
        )
        dt = time.perf_counter() - t0
        print(f"LINUX_STDIN_DEADLOCK: timed_out={r_stdin.timed_out} elapsed={dt:.2f}s")
        assert r_stdin.timed_out and dt < 3.5

        # 2g. CPU limit (SIGXCPU) classified as timed_out=True, cpu_limit_exceeded=True
        # Use generous wall_timeout_s (10s) so RLIMIT_CPU (1s) always beats wall-clock under shared CI CPU contention.
        r_cpu = run_isolated_command(
            [py_bin, "-I", "-S", "-c", "while True: pass"],
            cwd=td_path,
            cfg=SandboxConfig(
                wall_timeout_s=10.0,
                cpu_timeout_s=1.0,
                memory_limit_bytes=256 * 1024 * 1024,
                require_approved_sandbox=True,
            ),
        )
        print(f"LINUX_CPU_LIMIT: rc={r_cpu.exit_code} timed_out={r_cpu.timed_out} cpu_exc={r_cpu.cpu_limit_exceeded}")
        assert r_cpu.timed_out and r_cpu.cpu_limit_exceeded

        # 2h. Output flood inside Python harness hits output_limit_exceeded BEFORE MemoryError
        ok_out, err_out, sbx_out = run_isolated_python_vectors(
            "def f(x):\n while True:\n  print('A'*1000)\n",
            entry_fn="f",
            ret_type="int",
            vectors=[{"args": [1], "expected": 1}],
            cfg=SandboxConfig(
                wall_timeout_s=2.0,
                cpu_timeout_s=2.0,
                memory_limit_bytes=256 * 1024 * 1024,
                max_output_bytes=4096,
                require_approved_sandbox=True,
            ),
        )
        print(f"LINUX_OUTPUT_FLOOD: ok={ok_out} err={err_out!r} out_lim={sbx_out.output_limit_exceeded} mem={sbx_out.memory_or_resource_killed}")
        assert not ok_out and sbx_out.output_limit_exceeded and not sbx_out.memory_or_resource_killed

        # 2i. External tool executable outside cwd mounts read-only at `/tool/<basename>`
        with tempfile.TemporaryDirectory(prefix="axl_linux_tool_") as td_tool:
            tool_sh = Path(td_tool) / "ext_probe.sh"
            tool_sh.write_text("#!/bin/sh\necho TOOL_MOUNT_OK\n", encoding="utf-8")
            tool_sh.chmod(0o755)
            r_tool = run_isolated_command([str(tool_sh)], cwd=td_path, cfg=cfg)
            print(f"LINUX_EXT_TOOL: rc={r_tool.exit_code} out={r_tool.stdout.strip()!r}")
            assert r_tool.exit_code == 0 and r_tool.stdout.strip() == "TOOL_MOUNT_OK"

    print("LINUX_BWRAP_ALL_CHECKS_PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
