"""
Hardened isolated execution & compilation sandbox for AXL Phase 1B.

Addresses all Phase 1B Final Hardening security requirements:
1. Isolates BOTH compilation (`rustc`) and execution (Python & compiled Rust binaries).
2. Enforces all 7 resource/isolation dimensions in approved Linux backend (`bwrap` + `prlimit`):
   - CPU time (`RLIMIT_CPU`)
   - Memory (`RLIMIT_AS`)
   - Process limit (`--unshare-pid` + `RLIMIT_NPROC`)
   - Filesystem (`--tmpfs /tmp` mounted BEFORE `/work`, `--ro-bind` for execution, `--bind` temp dir only for compile, `RLIMIT_FSIZE=0` for execution)
   - Network (`--unshare-all` / network namespace isolation)
   - Output cap (bounded 4 KiB streaming readers killing tree immediately on exceed)
   - Wall-clock deadline (threaded stdin prevents full-pipe deadlocks from bypassing timeout)
3. Never trusts any environment variable (e.g., `AXL_IN_ISOLATED_CONTAINER`) as proof of kernel isolation.
4. On Windows: uses Win32 `CreateProcessW(..., CREATE_SUSPENDED)` -> checked `AssignProcessToJobObject`
   (terminates & raises `SandboxEnforcementError` on failure BEFORE resuming) -> `ResumeThread`.
   Explicitly classifies Windows host as `dev_partial_isolation` (`approved_for_untrusted_live = False`)
   because native binaries on Windows lack kernel network/FS namespaces without a container/VM.
5. Trusted parent-side oracle separation: isolated Python runner receives ONLY input args (NEVER
   expected outputs and NEVER pass/fail logic) and returns raw typed observations to the trusted parent.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from dataclasses import dataclass, field
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any


class SandboxEnforcementError(RuntimeError):
    """Raised when mandatory OS sandbox restrictions cannot be enforced."""


@dataclass(frozen=True)
class SandboxConfig:
    wall_timeout_s: float = 2.0
    cpu_timeout_s: float = 2.0
    memory_limit_bytes: int = 128 * 1024 * 1024  # 128 MiB
    max_output_bytes: int = 65_536  # 64 KiB
    max_processes: int = 1
    max_file_write_bytes: int = 0  # 0 for execution; non-zero ONLY for compiler outputs
    writable_work_dir: bool = False  # False (--ro-bind /work) for execution; True ONLY for compile
    compiler_mode: bool = False  # Adds minimal read-only compiler search vars (e.g. ProgramFiles on Win MSVC); zero credentials
    extra_ro_binds: tuple[str, ...] = field(default_factory=tuple)
    extra_path_dirs: tuple[str, ...] = field(default_factory=tuple)
    require_approved_sandbox: bool = False  # True fails closed unless ALL 7 dimensions are kernel-enforced


@dataclass
class SandboxResult:
    exit_code: int | None
    stdout: str
    stderr: str
    timed_out: bool
    output_limit_exceeded: bool
    memory_or_resource_killed: bool
    elapsed_ms: float
    sandbox_backend: str
    approved_for_untrusted_live: bool
    cpu_limit_exceeded: bool = False


def _clean_env(tmp_dir: Path, extra_path_dirs: tuple[str, ...] = (), compiler_mode: bool = False) -> dict[str, str]:
    """Minimal credential-free environment (strips API keys, tokens, user profile, home)."""
    env: dict[str, str] = {
        "PYTHONNOUSERSITE": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONSAFEPATH": "1",
        "PYTHONIOENCODING": "utf-8",
        "TMP": str(tmp_dir),
        "TEMP": str(tmp_dir),
    }
    if os.name == "nt":
        win_keys = ("SYSTEMROOT", "SYSTEMDRIVE", "ProgramFiles", "ProgramFiles(x86)") if compiler_mode else ("SYSTEMROOT", "SYSTEMDRIVE")
        for k in win_keys:
            val = os.environ.get(k)
            if val:
                env[k] = val
        if extra_path_dirs:
            env["PATH"] = ";".join(extra_path_dirs)
    else:
        base_paths = ["/usr/bin", "/bin", *extra_path_dirs]
        env["PATH"] = ":".join(dict.fromkeys(base_paths))
        env["TMPDIR"] = str(tmp_dir)
        env["MALLOC_ARENA_MAX"] = "1"
    return env


# ---------------------------------------------------------------------------
# Win32 CREATE_SUSPENDED + Checked Job Object Assignment + ResumeThread
# ---------------------------------------------------------------------------

if os.name == "nt":
    import msvcrt

    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    JOB_OBJECT_LIMIT_JOB_TIME = 0x00000004
    JOB_OBJECT_LIMIT_ACTIVE_PROCESS = 0x00000008
    JOB_OBJECT_LIMIT_PROCESS_MEMORY = 0x00000100
    JOB_OBJECT_LIMIT_JOB_MEMORY = 0x00000200
    JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
    JobObjectExtendedLimitInformation = 9

    CREATE_SUSPENDED = 0x00000004
    CREATE_NEW_PROCESS_GROUP = 0x00000200
    CREATE_UNICODE_ENVIRONMENT = 0x00000400
    CREATE_NO_WINDOW = 0x08000000
    STARTF_USESTDHANDLES = 0x00000100
    HANDLE_FLAG_INHERIT = 0x00000001
    WAIT_TIMEOUT = 0x00000102

    class _SECURITY_ATTRIBUTES(ctypes.Structure):
        _fields_ = [
            ("nLength", wintypes.DWORD),
            ("lpSecurityDescriptor", wintypes.LPVOID),
            ("bInheritHandle", wintypes.BOOL),
        ]

    class _STARTUPINFOW(ctypes.Structure):
        _fields_ = [
            ("cb", wintypes.DWORD),
            ("lpReserved", wintypes.LPWSTR),
            ("lpDesktop", wintypes.LPWSTR),
            ("lpTitle", wintypes.LPWSTR),
            ("dwX", wintypes.DWORD),
            ("dwY", wintypes.DWORD),
            ("dwXSize", wintypes.DWORD),
            ("dwYSize", wintypes.DWORD),
            ("dwXCountChars", wintypes.DWORD),
            ("dwYCountChars", wintypes.DWORD),
            ("dwFillAttribute", wintypes.DWORD),
            ("dwFlags", wintypes.DWORD),
            ("wShowWindow", wintypes.WORD),
            ("cbReserved2", wintypes.WORD),
            ("lpReserved2", ctypes.POINTER(ctypes.c_byte)),
            ("hStdInput", wintypes.HANDLE),
            ("hStdOutput", wintypes.HANDLE),
            ("hStdError", wintypes.HANDLE),
        ]

    class _PROCESS_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("hProcess", wintypes.HANDLE),
            ("hThread", wintypes.HANDLE),
            ("dwProcessId", wintypes.DWORD),
            ("dwThreadId", wintypes.DWORD),
        ]

    class _IO_COUNTERS(ctypes.Structure):
        _fields_ = [
            ("ReadOperationCount", ctypes.c_uint64),
            ("WriteOperationCount", ctypes.c_uint64),
            ("OtherOperationCount", ctypes.c_uint64),
            ("ReadTransferCount", ctypes.c_uint64),
            ("WriteTransferCount", ctypes.c_uint64),
            ("OtherTransferCount", ctypes.c_uint64),
        ]

    class _JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_int64),
            ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]

    class _JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", _JOBOBJECT_BASIC_LIMIT_INFORMATION),
            ("IoInfo", _IO_COUNTERS),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    _kernel32.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
    _kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    _kernel32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD]
    _kernel32.SetInformationJobObject.restype = wintypes.BOOL
    _kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    _kernel32.AssignProcessToJobObject.restype = wintypes.BOOL
    _kernel32.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
    _kernel32.TerminateJobObject.restype = wintypes.BOOL
    _kernel32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
    _kernel32.TerminateProcess.restype = wintypes.BOOL
    _kernel32.CreatePipe.argtypes = [
        ctypes.POINTER(wintypes.HANDLE),
        ctypes.POINTER(wintypes.HANDLE),
        ctypes.POINTER(_SECURITY_ATTRIBUTES),
        wintypes.DWORD,
    ]
    _kernel32.CreatePipe.restype = wintypes.BOOL
    _kernel32.SetHandleInformation.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD]
    _kernel32.SetHandleInformation.restype = wintypes.BOOL
    _kernel32.CreateProcessW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.LPWSTR,
        wintypes.LPVOID,
        wintypes.LPVOID,
        wintypes.BOOL,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.LPCWSTR,
        ctypes.POINTER(_STARTUPINFOW),
        ctypes.POINTER(_PROCESS_INFORMATION),
    ]
    _kernel32.CreateProcessW.restype = wintypes.BOOL
    _kernel32.ResumeThread.argtypes = [wintypes.HANDLE]
    _kernel32.ResumeThread.restype = wintypes.DWORD
    _kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    _kernel32.WaitForSingleObject.restype = wintypes.DWORD
    _kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    _kernel32.GetExitCodeProcess.restype = wintypes.BOOL
    _kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    _kernel32.CloseHandle.restype = wintypes.BOOL

    def _create_win_job(cfg: SandboxConfig) -> int:
        job = _kernel32.CreateJobObjectW(None, None)
        if not job:
            raise SandboxEnforcementError(f"CreateJobObjectW failed: err={ctypes.get_last_error()}")
        info = _JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
        info.BasicLimitInformation.LimitFlags = (
            JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            | JOB_OBJECT_LIMIT_ACTIVE_PROCESS
            | JOB_OBJECT_LIMIT_PROCESS_MEMORY
            | JOB_OBJECT_LIMIT_JOB_MEMORY
            | JOB_OBJECT_LIMIT_JOB_TIME
        )
        info.BasicLimitInformation.ActiveProcessLimit = max(1, cfg.max_processes)
        info.BasicLimitInformation.PerJobUserTimeLimit = int(cfg.cpu_timeout_s * 10_000_000)
        info.ProcessMemoryLimit = cfg.memory_limit_bytes
        info.JobMemoryLimit = cfg.memory_limit_bytes
        ok = _kernel32.SetInformationJobObject(
            job, JobObjectExtendedLimitInformation, ctypes.byref(info), ctypes.sizeof(info)
        )
        if not ok:
            err = ctypes.get_last_error()
            _kernel32.CloseHandle(job)
            raise SandboxEnforcementError(f"SetInformationJobObject failed: err={err}")
        return int(job)

    def _assign_win_job_or_abort(job_handle: int, process_handle: int) -> None:
        """Assign suspended process to Job Object; abort & terminate immediately on failure."""
        ok = _kernel32.AssignProcessToJobObject(job_handle, process_handle)
        if not ok:
            err = ctypes.get_last_error()
            _kernel32.TerminateProcess(process_handle, 1)
            raise SandboxEnforcementError(
                f"AssignProcessToJobObject failed (err={err}); suspended process terminated before execution."
            )

    def _make_win_pipe(inherit_read: bool) -> tuple[int, int]:
        sa = _SECURITY_ATTRIBUTES()
        sa.nLength = ctypes.sizeof(_SECURITY_ATTRIBUTES)
        sa.lpSecurityDescriptor = None
        sa.bInheritHandle = True
        r_h = wintypes.HANDLE()
        w_h = wintypes.HANDLE()
        if not _kernel32.CreatePipe(ctypes.byref(r_h), ctypes.byref(w_h), ctypes.byref(sa), 0):
            raise OSError(ctypes.get_last_error(), "CreatePipe failed")
        # Clear inherit flag on the parent's end so only the child's end is inherited
        parent_end = w_h if inherit_read else r_h
        if not _kernel32.SetHandleInformation(parent_end, HANDLE_FLAG_INHERIT, 0):
            err = ctypes.get_last_error()
            _kernel32.CloseHandle(r_h)
            _kernel32.CloseHandle(w_h)
            raise OSError(err, "SetHandleInformation failed")
        return int(r_h.value), int(w_h.value)

    def _encode_win_env(env: dict[str, str]) -> ctypes.Array:
        block = "\0".join(f"{k}={v}" for k, v in env.items()) + "\0\0"
        return ctypes.create_unicode_buffer(block)

    def _run_win32_suspended_in_job(
        cmd: list[str],
        *,
        cwd: Path,
        env: dict[str, str],
        cfg: SandboxConfig,
        stdin_bytes: bytes,
        backend: str,
    ) -> SandboxResult:
        """
        Spawn child SUSPENDED, enforce Job Object BEFORE first instruction executes,
        resume, pump stdin/stdout/stderr concurrently on daemon threads, and enforce wall deadline.
        """
        t0 = time.perf_counter()
        job_handle = _create_win_job(cfg)
        in_r, in_w = _make_win_pipe(inherit_read=True)
        out_r, out_w = _make_win_pipe(inherit_read=False)
        err_r, err_w = _make_win_pipe(inherit_read=False)

        si = _STARTUPINFOW()
        si.cb = ctypes.sizeof(_STARTUPINFOW)
        si.dwFlags = STARTF_USESTDHANDLES
        si.hStdInput = in_r
        si.hStdOutput = out_w
        si.hStdError = err_w
        pi = _PROCESS_INFORMATION()

        cmdline = subprocess.list2cmdline(cmd)
        cmdline_buf = ctypes.create_unicode_buffer(cmdline)
        env_buf = _encode_win_env(env)
        flags = CREATE_SUSPENDED | CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP | CREATE_UNICODE_ENVIRONMENT

        created = _kernel32.CreateProcessW(
            None,
            cmdline_buf,
            None,
            None,
            True,
            flags,
            ctypes.byref(env_buf),
            str(cwd),
            ctypes.byref(si),
            ctypes.byref(pi),
        )
        # Close child ends in parent regardless of success
        for h in (in_r, out_w, err_w):
            _kernel32.CloseHandle(h)

        if not created:
            err = ctypes.get_last_error()
            for h in (in_w, out_r, err_r, job_handle):
                _kernel32.CloseHandle(h)
            raise OSError(err, f"CreateProcessW failed for {cmd[0]!r}")

        try:
            # CRITICAL (Item #5): Assign to Job Object while SUSPENDED and verify success!
            _assign_win_job_or_abort(job_handle, int(pi.hProcess))
            prev_suspend = _kernel32.ResumeThread(pi.hThread)
            if prev_suspend == 0xFFFFFFFF:
                err = ctypes.get_last_error()
                _kernel32.TerminateJobObject(job_handle, 1)
                raise SandboxEnforcementError(f"ResumeThread failed: err={err}")
        except BaseException:
            for h in (in_w, out_r, err_r, pi.hThread, pi.hProcess, job_handle):
                _kernel32.CloseHandle(h)
            raise

        # Convert parent pipe handles to Python file objects (taking ownership of handles)
        stdin_file = os.fdopen(msvcrt.open_osfhandle(in_w, 0), "wb", buffering=0)
        stdout_file = os.fdopen(msvcrt.open_osfhandle(out_r, os.O_RDONLY), "rb", buffering=0)
        stderr_file = os.fdopen(msvcrt.open_osfhandle(err_r, os.O_RDONLY), "rb", buffering=0)

        killed_for_output = [False]

        def _kill_job() -> None:
            try:
                _kernel32.TerminateJobObject(job_handle, 137)
            except Exception:
                pass

        # CRITICAL (Item #8): Threaded stdin writer so full-pipe deadlock CANNOT bypass wall_timeout_s!
        def _t_in() -> None:
            try:
                if stdin_bytes:
                    stdin_file.write(stdin_bytes)
            except OSError:
                pass
            finally:
                try:
                    stdin_file.close()
                except OSError:
                    pass

        out_box: list[bytearray] = [bytearray()]
        err_box: list[bytearray] = [bytearray()]

        def _t_out() -> None:
            try:
                out_box[0] = _read_bounded(stdout_file, cfg.max_output_bytes, killed_for_output, _kill_job)
            finally:
                try:
                    stdout_file.close()
                except OSError:
                    pass

        def _t_err() -> None:
            try:
                err_box[0] = _read_bounded(stderr_file, cfg.max_output_bytes, killed_for_output, _kill_job)
            finally:
                try:
                    stderr_file.close()
                except OSError:
                    pass

        t_in = threading.Thread(target=_t_in, daemon=True)
        t_out = threading.Thread(target=_t_out, daemon=True)
        t_err = threading.Thread(target=_t_err, daemon=True)
        t_in.start()
        t_out.start()
        t_err.start()

        timeout_ms = max(1, int(cfg.wall_timeout_s * 1000))
        wait_res = _kernel32.WaitForSingleObject(pi.hProcess, timeout_ms)
        timed_out = wait_res == WAIT_TIMEOUT
        if timed_out:
            _kill_job()
            _kernel32.WaitForSingleObject(pi.hProcess, 1000)

        # Ensure entire job tree is terminated and closed before joining readers
        _kernel32.TerminateJobObject(job_handle, 137)
        exit_dword = wintypes.DWORD(0)
        _kernel32.GetExitCodeProcess(pi.hProcess, ctypes.byref(exit_dword))
        exit_code = int(exit_dword.value)
        if exit_code >= 0x80000000:
            exit_code = exit_code - 0x100000000

        _kernel32.CloseHandle(pi.hThread)
        _kernel32.CloseHandle(pi.hProcess)
        _kernel32.CloseHandle(job_handle)

        t_in.join(timeout=0.5)
        t_out.join(timeout=0.5)
        t_err.join(timeout=0.5)
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)

        stderr_str = err_box[0].decode("utf-8", errors="replace")
        stdout_str = out_box[0].decode("utf-8", errors="replace")
        cpu_timed_out = not timed_out and not killed_for_output[0] and exit_code in {1816, -1073741756}
        effective_timed_out = timed_out or cpu_timed_out
        mem_or_res = (
            "MemoryError" in stderr_str
            or (
                not effective_timed_out
                and not killed_for_output[0]
                and exit_code in {137, -1073741801, -1073741571, -1073741819, -1073740791}
            )
        )
        return SandboxResult(
            exit_code=exit_code,
            stdout=stdout_str,
            stderr=stderr_str,
            timed_out=effective_timed_out,
            output_limit_exceeded=killed_for_output[0],
            memory_or_resource_killed=mem_or_res,
            elapsed_ms=elapsed_ms,
            sandbox_backend=backend,
            # Windows host lacks kernel network/FS namespaces -> NOT approved for live untrusted code!
            approved_for_untrusted_live=False,
            cpu_limit_exceeded=cpu_timed_out,
        )


# ---------------------------------------------------------------------------
# Linux Bubblewrap (`bwrap`) + `prlimit` (Approved Backend)
# ---------------------------------------------------------------------------

def _probe_linux_bwrap_prlimit() -> tuple[str | None, str | None, bool]:
    """Verify `bwrap --unshare-all` AND `prlimit` actually function on this Linux kernel."""
    if os.name == "nt":
        return None, None, False
    bwrap = shutil.which("bwrap")
    prlimit = shutil.which("prlimit")
    if not bwrap or not prlimit:
        return bwrap, prlimit, False
    # Actually probe bwrap user-namespace capability (some restricted containers disable userns)
    try:
        probe = subprocess.run(
            [
                bwrap,
                "--unshare-all",
                "--new-session",
                "--die-with-parent",
                "--ro-bind", "/usr", "/usr",
                "--ro-bind-try", "/lib", "/lib",
                "--ro-bind-try", "/lib64", "/lib64",
                "--ro-bind-try", "/bin", "/bin",
                "--tmpfs", "/tmp",
                "--clearenv",
                "--",
                prlimit,
                "--cpu=1",
                "--",
                "/bin/true",
            ],
            capture_output=True,
            timeout=5,
            check=False,
        )
        return bwrap, prlimit, probe.returncode == 0
    except Exception:
        return bwrap, prlimit, False


def _build_bwrap_command(
    bwrap: str,
    prlimit: str,
    cmd: list[str],
    *,
    cwd: Path,
    cfg: SandboxConfig,
    env: dict[str, str],
    ro_tmp_dir: Path | None = None,
) -> list[str]:
    """
    Build hardened Bubblewrap + prlimit command with fixed mount ordering:
    1. Mount `/tmp` FIRST (read-only empty dir for execution, ephemeral `--tmpfs` ONLY for compile)
       so it never masks `/work`.
    2. Selective `--ro-bind` for OS + Python/Rust runtime paths only (never host $HOME or /etc/shadow).
    3. Bind `cwd` to `/work` (`--ro-bind` for execution, `--bind` ONLY when `writable_work_dir=True`).
    4. Rewrite command arguments pointing inside `cwd` to `/work/...`.
    5. `--clearenv` + explicit `--setenv` pairs.
    6. `prlimit` enforcing CPU, AS memory, FSIZE, NOFILE, and NPROC inside the sandboxed namespace.
    """
    cwd_path = cwd.resolve()
    cwd_resolved = str(cwd_path)
    remapped_cmd = []
    for arg in cmd:
        try:
            rel = Path(arg).resolve().relative_to(cwd_path)
            remapped_cmd.append("/work" if str(rel) == "." else f"/work/{rel.as_posix()}")
        except Exception:
            remapped_cmd.append(arg)

    ro_candidates: list[str] = [
        "/usr",
        "/lib",
        "/lib64",
        "/lib32",
        "/bin",
        "/sbin",
        "/etc/alternatives",
        "/etc/ld.so.cache",
        "/etc/ld.so.conf",
        "/etc/ld.so.conf.d",
        sys.base_prefix,
        sys.prefix,
        str(Path(sys.executable).resolve().parent),
        *cfg.extra_ro_binds,
    ]
    # Deduplicate existing paths while excluding /tmp or cwd
    seen: set[str] = set()
    ro_binds: list[str] = []
    for p in ro_candidates:
        if not p:
            continue
        rp = os.path.realpath(p)
        if rp in seen or rp in {"/", "/tmp", cwd_resolved} or not os.path.exists(rp):
            continue
        seen.add(rp)
        ro_binds.append(rp)
        # Also bind symlink target path if original path differs (e.g. venv bin symlink)
        if p != rp and p not in seen and os.path.exists(p) and not p.startswith("/tmp"):
            seen.add(p)
            ro_binds.append(p)

    # Bind external executable cmd[0] read-only at neutral `/tool/<basename>` if not already
    # inside `/work` or an already-mounted RO prefix (e.g. mock CLI in pytest tmp_path or AXL_BIN).
    # Only the single executable file is mounted — never its parent directory!
    extra_file_binds: list[tuple[str, str]] = []
    if cmd and remapped_cmd and not remapped_cmd[0].startswith("/work"):
        exe_cand = cmd[0]
        if os.path.isfile(exe_cand):
            exe_real = os.path.realpath(exe_cand)
            exe_path = Path(exe_real)
            covered = False
            for b in ro_binds:
                try:
                    if exe_path.is_relative_to(Path(b)):
                        covered = True
                        break
                except Exception:
                    pass
            if not covered:
                tool_mount = f"/tool/{exe_path.name}"
                extra_file_binds.append((exe_real, tool_mount))
                remapped_cmd[0] = tool_mount

    args: list[str] = [
        bwrap,
        "--unshare-all",
        "--new-session",
        "--die-with-parent",
        "--proc", "/proc",
        "--dev", "/dev",
    ]
    # CRITICAL (Item #3): Mount /tmp FIRST before /work!
    # Execution mode mounts an empty read-only directory at /tmp (zero writable FS anywhere);
    # compilation mode mounts an ephemeral --tmpfs /tmp.
    if cfg.writable_work_dir or ro_tmp_dir is None:
        args.extend(["--tmpfs", "/tmp"])
    else:
        args.extend(["--ro-bind", str(ro_tmp_dir.resolve()), "/tmp"])
    for p in ro_binds:
        args.extend(["--ro-bind", p, p])
    for src_file, dst_file in extra_file_binds:
        args.extend(["--ro-bind", src_file, dst_file])

    if cfg.writable_work_dir:
        args.extend(["--bind", cwd_resolved, "/work"])
    else:
        args.extend(["--ro-bind", cwd_resolved, "/work"])
    args.extend(["--chdir", "/work", "--clearenv"])

    # Clean env inside bwrap (always point TMP/TEMP/TMPDIR to /tmp inside namespace)
    bwrap_env = {**env, "TMP": "/tmp", "TEMP": "/tmp", "TMPDIR": "/tmp", "MALLOC_ARENA_MAX": "1"}
    for k, v in bwrap_env.items():
        args.extend(["--setenv", k, v])

    cpu_soft = max(1, int(math.ceil(cfg.cpu_timeout_s)))
    cpu_hard = cpu_soft + 1
    nofile = 64 if cfg.writable_work_dir else 32
    fsize = cfg.max_file_write_bytes
    # RLIMIT_NPROC applies per real UID across ALL threads (tasks) on Linux!
    # Count actual threads under /proc/<pid>/task so multi-threaded CI runners do not trigger false EAGAIN.
    uid_threads = 0
    if os.name != "nt":
        try:
            my_uid = os.getuid()
            for entry in os.scandir("/proc"):
                if entry.name.isdigit():
                    try:
                        if os.stat(entry.path).st_uid == my_uid:
                            try:
                                uid_threads += len(os.listdir(f"{entry.path}/task"))
                            except OSError:
                                uid_threads += 1
                    except OSError:
                        pass
        except OSError:
            uid_threads = 64
    nproc_limit = max(32, uid_threads + max(8, cfg.max_processes))
    prlimit_args = [
        prlimit,
        f"--cpu={cpu_soft}:{cpu_hard}",
        f"--as={cfg.memory_limit_bytes}",
        f"--fsize={fsize}",
        f"--nofile={nofile}",
        f"--nproc={nproc_limit}",
    ]
    args.extend(["--", *prlimit_args, "--", *remapped_cmd])
    return args


def _read_bounded(stream: Any, max_bytes: int, hit_flag: list[bool], on_exceed: Any) -> bytearray:
    buf = bytearray()
    while True:
        chunk = stream.read(4096)
        if not chunk:
            break
        if len(buf) + len(chunk) > max_bytes:
            remaining = max(0, max_bytes - len(buf))
            if remaining:
                buf.extend(chunk[:remaining])
            hit_flag[0] = True
            on_exceed()
            break
        buf.extend(chunk)
    return buf


_BWRAP_CACHE: tuple[str | None, str | None, bool] | None = None


def get_sandbox_capabilities() -> dict[str, Any]:
    """Inspect real host sandbox capabilities without trusting any environment variables."""
    global _BWRAP_CACHE
    if os.name == "nt":
        return {
            "platform": "windows",
            "backend": "windows_suspended_job_object+clean_env",
            "approved_for_untrusted_live": False,
            "limitations": (
                "Win32 Job Objects enforce CPU, memory, active process limit, and suspended pre-start "
                "assignment, and Python candidates add safe __import__/audit hooks, but native binaries "
                "on Windows lack kernel network/filesystem namespace isolation."
            ),
        }
    if _BWRAP_CACHE is None:
        _BWRAP_CACHE = _probe_linux_bwrap_prlimit()
    bwrap, prlimit, ok = _BWRAP_CACHE
    if ok and bwrap and prlimit:
        return {
            "platform": "linux",
            "backend": "linux_bwrap_unshare_all+prlimit+clean_env",
            "approved_for_untrusted_live": True,
            "limitations": "Kernel user/net/mount/pid/ipc namespaces + prlimit CPU/AS/FSIZE/NOFILE active.",
        }
    return {
        "platform": "linux",
        "backend": "linux_rlimit_only+clean_env",
        "approved_for_untrusted_live": False,
        "limitations": (
            f"bwrap/prlimit unavailable or user namespaces disabled (bwrap={bwrap}, prlimit={prlimit}); "
            "lacks kernel network/filesystem namespace isolation."
        ),
    }


def run_isolated_command(
    cmd: list[str],
    *,
    cwd: Path,
    cfg: SandboxConfig | None = None,
    stdin_bytes: bytes = b"",
    is_python_audited: bool = False,
) -> SandboxResult:
    """Execute a command under OS resource limits, clean env, threaded stdin, output cap, and wall timeout."""
    cfg = cfg or SandboxConfig()
    caps = get_sandbox_capabilities()
    approved = bool(caps["approved_for_untrusted_live"])

    # CRITICAL (Item #4): NEVER trust an environment variable as proof of kernel isolation!
    if cfg.require_approved_sandbox and not approved:
        raise SandboxEnforcementError(
            f"SandboxConfig(require_approved_sandbox=True) refused execution on backend "
            f"`{caps['backend']}`: {caps['limitations']}"
        )

    if os.name == "nt":
        backend = "windows_suspended_job_object+clean_env" + ("+py_audit_hook" if is_python_audited else "")
        with tempfile.TemporaryDirectory(prefix="axl_sbx_tmp_") as sbx_tmp:
            env = _clean_env(Path(sbx_tmp), extra_path_dirs=cfg.extra_path_dirs, compiler_mode=cfg.compiler_mode)
            return _run_win32_suspended_in_job(
                cmd, cwd=cwd, env=env, cfg=cfg, stdin_bytes=stdin_bytes, backend=backend
            )

    # POSIX / Linux path
    global _BWRAP_CACHE
    if _BWRAP_CACHE is None:
        _BWRAP_CACHE = _probe_linux_bwrap_prlimit()
    bwrap, prlimit, bwrap_ok = _BWRAP_CACHE

    with tempfile.TemporaryDirectory(prefix="axl_sbx_tmp_") as sbx_tmp:
        sbx_tmp_path = Path(sbx_tmp)
        env = _clean_env(sbx_tmp_path, extra_path_dirs=cfg.extra_path_dirs, compiler_mode=cfg.compiler_mode)
        preexec_fn = None
        if bwrap_ok and bwrap and prlimit:
            final_cmd = _build_bwrap_command(
                bwrap, prlimit, cmd, cwd=cwd, cfg=cfg, env=env, ro_tmp_dir=sbx_tmp_path
            )
            backend = "linux_bwrap_unshare_all+prlimit+clean_env" + ("+py_audit_hook" if is_python_audited else "")
            use_approved = True
        else:
            import resource

            final_cmd = list(cmd)

            def _apply_rlimits() -> None:
                cpu_soft = max(1, int(math.ceil(cfg.cpu_timeout_s)))
                resource.setrlimit(resource.RLIMIT_CPU, (cpu_soft, cpu_soft + 1))
                resource.setrlimit(resource.RLIMIT_AS, (cfg.memory_limit_bytes, cfg.memory_limit_bytes))
                resource.setrlimit(resource.RLIMIT_FSIZE, (cfg.max_file_write_bytes, cfg.max_file_write_bytes))
                resource.setrlimit(resource.RLIMIT_NOFILE, (64 if cfg.writable_work_dir else 32, 64 if cfg.writable_work_dir else 32))

            preexec_fn = _apply_rlimits
            backend = "linux_rlimit_only+clean_env" + ("+py_audit_hook" if is_python_audited else "")
            use_approved = False

        t0 = time.perf_counter()
        proc = subprocess.Popen(
            final_cmd,
            cwd=str(cwd),
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            preexec_fn=preexec_fn,
            start_new_session=True,
        )

        killed_for_output = [False]

        def _kill_pg() -> None:
            try:
                os.killpg(proc.pid, 9)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass

        # CRITICAL (Item #8): Threaded stdin prevents large stdin payloads from bypassing wall_timeout_s!
        def _t_in() -> None:
            try:
                if proc.stdin is not None:
                    if stdin_bytes:
                        proc.stdin.write(stdin_bytes)
                    proc.stdin.close()
            except OSError:
                pass

        out_box: list[bytearray] = [bytearray()]
        err_box: list[bytearray] = [bytearray()]

        def _t_out() -> None:
            assert proc.stdout is not None
            out_box[0] = _read_bounded(proc.stdout, cfg.max_output_bytes, killed_for_output, _kill_pg)

        def _t_err() -> None:
            assert proc.stderr is not None
            err_box[0] = _read_bounded(proc.stderr, cfg.max_output_bytes, killed_for_output, _kill_pg)

        t_in = threading.Thread(target=_t_in, daemon=True)
        t_out = threading.Thread(target=_t_out, daemon=True)
        t_err = threading.Thread(target=_t_err, daemon=True)
        t_in.start()
        t_out.start()
        t_err.start()

        timed_out = False
        try:
            proc.wait(timeout=cfg.wall_timeout_s)
        except subprocess.TimeoutExpired:
            timed_out = True
            _kill_pg()
            try:
                proc.wait(timeout=1.0)
            except subprocess.TimeoutExpired:
                pass

        t_in.join(timeout=0.5)
        t_out.join(timeout=0.5)
        t_err.join(timeout=0.5)
        for _stream in (proc.stdout, proc.stderr):
            if _stream is not None:
                try:
                    _stream.close()
                except OSError:
                    pass
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        exit_code = proc.returncode
        stderr_str = err_box[0].decode("utf-8", errors="replace")
        stdout_str = out_box[0].decode("utf-8", errors="replace")
        cpu_soft = max(1, int(math.ceil(cfg.cpu_timeout_s)))
        cpu_timed_out = (
            exit_code in {-24, 152}
            or (
                not timed_out
                and not killed_for_output[0]
                and exit_code in {-9, 137}
                and elapsed_ms >= cpu_soft * 950.0
                and "MemoryError" not in stderr_str
            )
        )
        effective_timed_out = timed_out or cpu_timed_out
        mem_or_res = (
            "MemoryError" in stderr_str
            or (
                not effective_timed_out
                and not killed_for_output[0]
                and exit_code in {-9, -6, -11, 134, 137, 139}
            )
        )
        return SandboxResult(
            exit_code=exit_code,
            stdout=stdout_str,
            stderr=stderr_str,
            timed_out=effective_timed_out,
            output_limit_exceeded=killed_for_output[0],
            memory_or_resource_killed=mem_or_res,
            elapsed_ms=elapsed_ms,
            sandbox_backend=backend,
            approved_for_untrusted_live=use_approved,
            cpu_limit_exceeded=cpu_timed_out,
        )


# ---------------------------------------------------------------------------
# Trusted Parent-Side Oracle Separation for Python Candidates (Items #6 & #7)
# ---------------------------------------------------------------------------
# Child NEVER receives expected values and NEVER emits a pass/fail verdict!
# Child returns ONLY raw typed observations: {status, type_tag, value, stdout, trap, trap_msg}.

_PY_OBSERVE_HARNESS = r'''
import builtins as _orig_builtins
import json
import sys
from contextlib import redirect_stdout

_proto_out = sys.stdout
_payload = json.loads(sys.stdin.read())
_source = _payload["source"]
_entry_fn = _payload["entry_fn"]
_args_list = _payload["args_list"]
_max_output_bytes = int(_payload.get("max_output_bytes", 65536))

class _OutputLimitExceeded(BaseException):
    pass

class _BoundedStringIO:
    def __init__(self, max_bytes):
        self._max_bytes = max_bytes
        self._used = 0
        self._chunks = []

    def write(self, s):
        if not isinstance(s, str):
            raise TypeError("write() argument must be str")
        b_len = len(s.encode("utf-8"))
        if self._used + b_len > self._max_bytes:
            raise _OutputLimitExceeded(f"output exceeded {self._max_bytes} bytes")
        self._used += b_len
        self._chunks.append(s)
        return len(s)

    def flush(self):
        pass

    def getvalue(self):
        return "".join(self._chunks)

BLOCKED_PREFIXES = (
    "socket.", "urllib.", "http.", "ftplib.", "smtplib.", "telnetlib.",
    "subprocess.", "os.system", "os.popen", "os.spawn", "os.fork", "os.exec",
    "os.remove", "os.unlink", "os.rmdir", "os.mkdir", "os.makedirs", "os.rename",
    "os.replace", "os.chmod", "os.chown", "os.listdir", "os.scandir", "os.walk",
    "shutil.", "pathlib.", "ctypes.", "winreg.", "webbrowser.", "msvcrt.",
    "importlib.",
)
ALLOWED_IMPORTS = {"math", "functools", "itertools", "collections", "operator", "bisect", "heapq"}
_sandbox_active = False

def _audit_hook(event, args):
    if not _sandbox_active:
        return
    if event == "open":
        raise PermissionError("Sandbox blocked filesystem open()")
    if event == "import":
        mod = str(args[0]) if args else ""
        if mod.split(".")[0] not in ALLOWED_IMPORTS:
            raise PermissionError(f"Sandbox blocked import: {mod}")
        return
    for pref in BLOCKED_PREFIXES:
        if event == pref or event.startswith(pref):
            raise PermissionError(f"Sandbox blocked event: {event}")

sys.addaudithook(_audit_hook)

_real_import = _orig_builtins.__import__
def _safe_import(name, globals=None, locals=None, fromlist=(), level=0):
    if str(name).split(".")[0] not in ALLOWED_IMPORTS:
        raise PermissionError(f"Sandbox blocked import: {name}")
    return _real_import(name, globals, locals, fromlist, level)

_safe_builtins = dict(_orig_builtins.__dict__)
_safe_builtins["__import__"] = _safe_import
for _blocked in ("open", "eval", "exec", "compile", "input", "__loader__", "__spec__"):
    _safe_builtins.pop(_blocked, None)

def _classify_value(v):
    if v is None:
        return "unit", None
    if type(v) is bool:
        return "bool", v
    if type(v) is int:
        return "int", v
    if type(v) is str:
        return "str", v
    if isinstance(v, (list, tuple)):
        if len(v) == 0:
            return "list<empty>", []
        if all(type(x) is int for x in v):
            return "list<int>", list(v)
        if all(isinstance(x, (list, tuple)) and len(x) == 2 and type(x[0]) is str and type(x[1]) is int for x in v):
            return "list<(str,int)>", [[x[0], x[1]] for x in v]
        if all(isinstance(x, (list, tuple)) and len(x) == 2 and type(x[0]) is int and isinstance(x[1], (list, tuple)) and all(type(e) is int for e in x[1]) for x in v):
            return "list<(int,list<int>)>", [[x[0], list(x[1])] for x in v]
        return "list<other>", None
    return f"other:{type(v).__name__}", None

_ns = {"__builtins__": _safe_builtins}
_load_buf = _BoundedStringIO(_max_output_bytes)
_sandbox_active = True
try:
    with redirect_stdout(_load_buf):
        _code_obj = compile(_source, "<candidate>", "exec")
        exec(_code_obj, _ns, _ns)
except _OutputLimitExceeded as _exc:
    _sandbox_active = False
    _proto_out.write(json.dumps({"load_error": None, "load_status": "output_limit_exceeded", "observations": []}) + "\n")
    sys.exit(0)
except MemoryError:
    _sandbox_active = False
    _proto_out.write(json.dumps({"load_error": None, "load_status": "memory_limit_exceeded", "observations": []}) + "\n")
    sys.exit(0)
except BaseException as _exc:
    _sandbox_active = False
    _proto_out.write(json.dumps({"load_error": f"{type(_exc).__name__}:{_exc}", "observations": []}) + "\n")
    sys.exit(0)

_fn = _ns.get(_entry_fn)
if _fn is None or not callable(_fn):
    _sandbox_active = False
    _proto_out.write(json.dumps({"load_error": f"missing_entry_fn:{_entry_fn}", "observations": []}) + "\n")
    sys.exit(0)

_observations = []
for _args in _args_list:
    _buf = _BoundedStringIO(_max_output_bytes)
    try:
        with redirect_stdout(_buf):
            _val = _fn(*_args)
        _t_tag, _ser_val = _classify_value(_val)
        _observations.append({
            "status": "ok",
            "type_tag": _t_tag,
            "value": _ser_val,
            "stdout": _buf.getvalue(),
            "trap": None,
            "trap_msg": None,
        })
    except _OutputLimitExceeded as _e:
        _observations.append({"status": "output_limit_exceeded", "type_tag": None, "value": None, "stdout": "", "trap": "R_OUTPUT", "trap_msg": str(_e)})
        break
    except MemoryError:
        _observations.append({"status": "memory_limit_exceeded", "type_tag": None, "value": None, "stdout": "", "trap": "R_MEMORY", "trap_msg": "MemoryError"})
        break
    except ZeroDivisionError as _e:
        _observations.append({"status": "trap", "type_tag": None, "value": None, "stdout": _buf.getvalue(), "trap": "R_ZERO", "trap_msg": str(_e)})
    except OverflowError as _e:
        _observations.append({"status": "trap", "type_tag": None, "value": None, "stdout": _buf.getvalue(), "trap": "R_OVERFLOW", "trap_msg": str(_e)})
    except AssertionError as _e:
        _observations.append({"status": "trap", "type_tag": None, "value": None, "stdout": _buf.getvalue(), "trap": "R_ASSERT", "trap_msg": str(_e)})
    except PermissionError as _e:
        _observations.append({"status": "sandbox_violation", "type_tag": None, "value": None, "stdout": _buf.getvalue(), "trap": "SANDBOX_VIOLATION", "trap_msg": str(_e)})
        break
    except BaseException as _e:
        _observations.append({"status": "error", "type_tag": None, "value": None, "stdout": _buf.getvalue(), "trap": f"R_EXCEPTION_OTHER:{type(_e).__name__}", "trap_msg": str(_e)})

_sandbox_active = False
_proto_out.write(json.dumps({"load_error": None, "load_status": "ok", "load_stdout": _load_buf.getvalue(), "observations": _observations}, ensure_ascii=False) + "\n")
'''


def _python_type_compatible(observed_tag: str | None, expected_type: str, expected_val: Any) -> bool:
    if expected_type == "opt<int>":
        return (expected_val is None and observed_tag == "unit") or (expected_val is not None and observed_tag == "int")
    if expected_type.startswith("list<") and expected_val == [] and observed_tag == "list<empty>":
        return True
    return observed_tag == expected_type


def _isolated_python_executable() -> str:
    """
    Return the direct Python interpreter executable for isolated `-I -S` child execution.
    On Windows inside a venv, `sys.executable` is a `venvlauncher.exe` stub that spawns
    a child Python process (which on AppX/Store installs can break away from the Win32 Job
    Object); launching `sys._base_executable` directly ensures the real interpreter runs
    inside the suspended Job Object with zero extra hops.
    """
    if os.name == "nt":
        base = getattr(sys, "_base_executable", None)
        if base and os.path.isfile(base):
            return base
    return sys.executable


def run_isolated_python_vectors(
    source: str,
    *,
    entry_fn: str,
    ret_type: str,
    vectors: list[dict[str, Any]],
    cfg: SandboxConfig | None = None,
) -> tuple[bool, str, SandboxResult]:
    """
    Execute Python candidate in isolated sandbox passing ONLY input args (NEVER expected values).
    All pass/fail, exact type, stdout, and trap-code checks run in this trusted parent process.
    """
    cfg = cfg or SandboxConfig()
    with tempfile.TemporaryDirectory(prefix="axl_py_sbx_") as tmp:
        tmp_dir = Path(tmp)
        harness_path = tmp_dir / "_harness.py"
        harness_path.write_text(_PY_OBSERVE_HARNESS, encoding="utf-8", newline="\n")
        # CRITICAL (Item #6): Send ONLY input args to child process — NEVER expected outputs!
        payload = json.dumps(
            {
                "source": source,
                "entry_fn": entry_fn,
                "args_list": [v["args"] for v in vectors],
                "max_output_bytes": cfg.max_output_bytes,
            },
            ensure_ascii=False,
        ).encode("utf-8")
        res = run_isolated_command(
            [_isolated_python_executable(), "-I", "-S", "-X", "utf8", str(harness_path)],
            cwd=tmp_dir,
            cfg=cfg,
            stdin_bytes=payload,
            is_python_audited=True,
        )

    if res.timed_out:
        return False, "timeout_exceeded", res
    if res.output_limit_exceeded:
        return False, "output_limit_exceeded", res
    if res.exit_code != 0:
        if res.memory_or_resource_killed:
            return False, f"memory_limit_exceeded_rc={res.exit_code}:{res.stderr[:200]}", res
        return False, f"sandbox_killed_rc={res.exit_code}:{res.stderr[:200]}", res

    # Strict single-line JSON protocol: rejects any stray stdout injection from candidate!
    raw_lines = [ln for ln in res.stdout.splitlines() if ln.strip()]
    if len(raw_lines) != 1:
        return False, f"protocol_violation:expected_1_line_got_{len(raw_lines)}", res
    try:
        data = json.loads(raw_lines[0])
    except Exception as exc:
        return False, f"invalid_harness_output:{exc}", res

    if data.get("load_status") == "output_limit_exceeded":
        res.output_limit_exceeded = True
        return False, "output_limit_exceeded", res
    if data.get("load_status") == "memory_limit_exceeded":
        res.memory_or_resource_killed = True
        return False, "memory_limit_exceeded", res
    if data.get("load_error"):
        return False, f"load_error:{data['load_error']}", res
    if data.get("load_stdout"):
        return False, "unexpected_stdout_during_module_load", res

    obs_list = data.get("observations")
    if not isinstance(obs_list, list):
        return False, "observation_count_mismatch:got=None", res

    # Check early-terminating resource/security outcomes BEFORE enforcing vector count
    for obs in obs_list:
        if obs.get("status") == "output_limit_exceeded":
            res.output_limit_exceeded = True
            return False, "output_limit_exceeded", res
        if obs.get("status") == "memory_limit_exceeded":
            res.memory_or_resource_killed = True
            return False, "memory_limit_exceeded", res
        if obs.get("status") == "sandbox_violation":
            return False, f"sandbox_violation:{obs.get('trap_msg')}", res

    if len(obs_list) != len(vectors):
        return False, f"observation_count_mismatch:got={len(obs_list)}:expected={len(vectors)}", res

    # Trusted parent-side oracle comparison (exact types, exact stdout, exact trap codes)
    for idx, (obs, vec) in enumerate(zip(obs_list, vectors)):
        if obs.get("status") == "sandbox_violation":
            return False, f"sandbox_violation:{obs.get('trap_msg')}", res
        exp_trap = vec.get("expected_trap")
        obs_trap = obs.get("trap")
        obs_stdout = obs.get("stdout", "")

        if ret_type == "unit":
            if obs_stdout != vec["expected_stdout"]:
                return False, f"stdout_mismatch:idx={idx}", res
            if obs_trap != exp_trap:
                return False, f"trap_mismatch:idx={idx}:expected={exp_trap}:got={obs_trap}", res
            if exp_trap is None and obs.get("type_tag") != "unit":
                return False, f"type_mismatch:idx={idx}:expected=unit:got={obs.get('type_tag')}", res
        elif exp_trap is not None:
            if obs_trap != exp_trap:
                return False, f"trap_mismatch:idx={idx}:expected={exp_trap}:got={obs_trap}", res
            if vec.get("expected_trap_msg") and obs.get("trap_msg") != vec["expected_trap_msg"]:
                return False, f"trap_msg_mismatch:idx={idx}", res
        else:
            if obs_trap is not None:
                return False, f"unexpected_trap:idx={idx}:{obs_trap}", res
            if obs_stdout != "":
                return False, f"unexpected_stdout_on_value_fn:idx={idx}", res
            if not _python_type_compatible(obs.get("type_tag"), ret_type, vec["expected"]):
                return False, f"type_mismatch:idx={idx}:expected={ret_type}:got={obs.get('type_tag')}", res
            if obs.get("value") != vec["expected"]:
                return False, f"value_mismatch:idx={idx}:got={obs.get('value')!r}:expected={vec['expected']!r}", res

    return True, "", res
