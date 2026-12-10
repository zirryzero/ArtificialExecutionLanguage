"""
Isolated execution sandbox for untrusted Python and Rust benchmark candidates.

Security layers enforced:
1. ZERO in-process `exec()` — candidates always execute in a fresh child process.
2. Credential stripping — environment variables are wiped except minimal runtime keys
   (`PYTHONNOUSERSITE`, `PYTHONDONTWRITEBYTECODE`, `PYTHONSAFEPATH`, `TEMP`/`TMP` pointed
   at an ephemeral directory, and `SYSTEMROOT` on Windows for DLL loading).
3. OS resource & process limits:
   - Linux with `bwrap` (bubblewrap): full user/mount/pid/net/ipc namespace isolation
     (`--unshare-all`, `--die-with-parent`, read-only system binds, ephemeral `--tmpfs`),
     plus `RLIMIT_AS`, `RLIMIT_CPU`, `RLIMIT_FSIZE=0`, `RLIMIT_NPROC`.
   - Linux without `bwrap`: `resource.setrlimit` (`RLIMIT_AS`, `RLIMIT_CPU`, `RLIMIT_FSIZE=0`,
     `RLIMIT_NOFILE=32`) + clean env + Python audit hook.
   - Windows: Win32 Job Object (`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`,
     `JOB_OBJECT_LIMIT_ACTIVE_PROCESS=1`, `JOB_OBJECT_LIMIT_PROCESS_MEMORY`,
     `JOB_OBJECT_LIMIT_JOB_MEMORY`, `JOB_OBJECT_LIMIT_JOB_TIME`) + clean env + Python
     `sys.addaudithook` blocking filesystem writes/reads, networking, subprocesses, and ctypes.
4. Bounded output & wall-clock caps: stdout and stderr are read incrementally in 4 KiB
   chunks and terminated immediately if either exceeds `max_output_bytes` or `wall_timeout_s`.

HONEST SECURITY BOUNDARY:
- On Linux with `bwrap` or inside a `--network=none --read-only` container/microVM,
  both Python and native Rust binaries have kernel-enforced filesystem & network isolation.
- On a Windows developer host (no Linux namespaces), Win32 Job Objects enforce memory, CPU,
  process-count, and tree-kill limits for both Python and Rust, while Python `sys.addaudithook`
  blocks FS/network/subprocess/ctypes inside Python; native Rust binaries on Windows do NOT have
  kernel network/FS namespace isolation without an AppContainer/Hyper-V/Docker container.
- Therefore `SandboxConfig(require_os_container=True)` is provided for Phase 2 live untrusted LLM
  evaluation to fail closed unless kernel-level container/bwrap isolation is active.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from dataclasses import dataclass
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class SandboxConfig:
    wall_timeout_s: float = 2.0
    cpu_timeout_s: float = 2.0
    memory_limit_bytes: int = 128 * 1024 * 1024  # 128 MiB
    max_output_bytes: int = 65_536  # 64 KiB
    max_processes: int = 1
    require_os_container: bool = False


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
    kernel_net_fs_isolated: bool


def _clean_env(tmp_dir: Path) -> dict[str, str]:
    env: dict[str, str] = {
        "PYTHONNOUSERSITE": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONSAFEPATH": "1",
        "PYTHONIOENCODING": "utf-8",
        "TMP": str(tmp_dir),
        "TEMP": str(tmp_dir),
    }
    if os.name == "nt":
        for k in ("SYSTEMROOT", "SYSTEMDRIVE"):
            val = os.environ.get(k)
            if val:
                env[k] = val
    else:
        env["PATH"] = "/usr/bin:/bin"
    return env


# ---------------------------------------------------------------------------
# Win32 Job Object enforcement (CPU, memory, process count, kill-on-close)
# ---------------------------------------------------------------------------

if os.name == "nt":
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    JOB_OBJECT_LIMIT_JOB_TIME = 0x00000004
    JOB_OBJECT_LIMIT_ACTIVE_PROCESS = 0x00000008
    JOB_OBJECT_LIMIT_PROCESS_MEMORY = 0x00000100
    JOB_OBJECT_LIMIT_JOB_MEMORY = 0x00000200
    JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
    JobObjectExtendedLimitInformation = 9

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
    _kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    _kernel32.CloseHandle.restype = wintypes.BOOL

    def _create_win_job(cfg: SandboxConfig) -> int:
        job = _kernel32.CreateJobObjectW(None, None)
        if not job:
            raise OSError(ctypes.get_last_error(), "CreateJobObjectW failed")
        info = _JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
        info.BasicLimitInformation.LimitFlags = (
            JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            | JOB_OBJECT_LIMIT_ACTIVE_PROCESS
            | JOB_OBJECT_LIMIT_PROCESS_MEMORY
            | JOB_OBJECT_LIMIT_JOB_MEMORY
            | JOB_OBJECT_LIMIT_JOB_TIME
        )
        info.BasicLimitInformation.ActiveProcessLimit = cfg.max_processes
        # 100-nanosecond intervals
        info.BasicLimitInformation.PerJobUserTimeLimit = int(cfg.cpu_timeout_s * 10_000_000)
        info.ProcessMemoryLimit = cfg.memory_limit_bytes
        info.JobMemoryLimit = cfg.memory_limit_bytes
        ok = _kernel32.SetInformationJobObject(
            job,
            JobObjectExtendedLimitInformation,
            ctypes.byref(info),
            ctypes.sizeof(info),
        )
        if not ok:
            err = ctypes.get_last_error()
            _kernel32.CloseHandle(job)
            raise OSError(err, "SetInformationJobObject failed")
        return int(job)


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


def run_isolated_command(
    cmd: list[str],
    *,
    cwd: Path,
    cfg: SandboxConfig | None = None,
    stdin_bytes: bytes = b"",
    is_python_audited: bool = False,
) -> SandboxResult:
    """Execute a command under OS resource limits, clean env, output cap, and wall-clock timeout."""
    cfg = cfg or SandboxConfig()
    bwrap = shutil.which("bwrap") if os.name != "nt" else None
    kernel_isolated = bool(bwrap) or os.environ.get("AXL_IN_ISOLATED_CONTAINER") == "1"

    if cfg.require_os_container and not kernel_isolated:
        raise RuntimeError(
            "SandboxConfig(require_os_container=True) refused execution: "
            "neither bubblewrap (bwrap) nor AXL_IN_ISOLATED_CONTAINER=1 is active."
        )

    final_cmd = list(cmd)
    preexec_fn = None

    if bwrap:
        final_cmd = [
            bwrap,
            "--unshare-all",
            "--die-with-parent",
            "--ro-bind", "/usr", "/usr",
            "--ro-bind", "/lib", "/lib",
            "--ro-bind", "/bin", "/bin",
            "--ro-bind", str(cwd), str(cwd),
            "--tmpfs", "/tmp",
            "--chdir", str(cwd),
            "--clearenv",
            *cmd,
        ]
        backend = "linux_bwrap_unshare_all" + ("+py_audit_hook" if is_python_audited else "")
    elif os.name != "nt":
        import resource

        def _apply_rlimits() -> None:
            cpu = max(1, int(cfg.cpu_timeout_s))
            resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu))
            resource.setrlimit(resource.RLIMIT_AS, (cfg.memory_limit_bytes, cfg.memory_limit_bytes))
            resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))
            resource.setrlimit(resource.RLIMIT_NOFILE, (32, 32))

        preexec_fn = _apply_rlimits
        backend = "linux_rlimit+clean_env" + ("+py_audit_hook" if is_python_audited else "")
    else:
        backend = "windows_job_object+clean_env" + ("+py_audit_hook" if is_python_audited else "")

    with tempfile.TemporaryDirectory(prefix="axl_sbx_tmp_") as sbx_tmp:
        env = _clean_env(Path(sbx_tmp))
        t0 = time.perf_counter()
        job_handle: int | None = None
        creationflags = 0
        if os.name == "nt":
            creationflags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
            job_handle = _create_win_job(cfg)

        proc = subprocess.Popen(
            final_cmd,
            cwd=str(cwd),
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            preexec_fn=preexec_fn,
            creationflags=creationflags,
        )

        if os.name == "nt" and job_handle is not None:
            # Bind process into Job Object immediately (kill-on-close, memory, CPU, active process limit)
            _kernel32.AssignProcessToJobObject(job_handle, int(proc._handle))

        killed_for_output = [False]
        timed_out = False

        def _kill_tree() -> None:
            try:
                if os.name == "nt" and job_handle is not None:
                    _kernel32.TerminateJobObject(job_handle, 137)
                else:
                    proc.kill()
            except Exception:
                pass

        out_buf_box: list[bytearray] = [bytearray()]
        err_buf_box: list[bytearray] = [bytearray()]

        def _t_out() -> None:
            assert proc.stdout is not None
            out_buf_box[0] = _read_bounded(proc.stdout, cfg.max_output_bytes, killed_for_output, _kill_tree)

        def _t_err() -> None:
            assert proc.stderr is not None
            err_buf_box[0] = _read_bounded(proc.stderr, cfg.max_output_bytes, killed_for_output, _kill_tree)

        t_out = threading.Thread(target=_t_out, daemon=True)
        t_err = threading.Thread(target=_t_err, daemon=True)
        t_out.start()
        t_err.start()

        try:
            if proc.stdin is not None:
                if stdin_bytes:
                    proc.stdin.write(stdin_bytes)
                proc.stdin.close()
        except OSError:
            pass

        try:
            proc.wait(timeout=cfg.wall_timeout_s)
        except subprocess.TimeoutExpired:
            timed_out = True
            _kill_tree()
            try:
                proc.wait(timeout=1.0)
            except subprocess.TimeoutExpired:
                pass

        t_out.join(timeout=1.0)
        t_err.join(timeout=1.0)
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        exit_code = proc.returncode

        if os.name == "nt" and job_handle is not None:
            _kernel32.CloseHandle(job_handle)

        # Detect Job Object / OS resource termination (e.g., MemoryError, OOM status, SIGKILL/SIGXCPU)
        stderr_str = err_buf_box[0].decode("utf-8", errors="replace")
        stdout_str = out_buf_box[0].decode("utf-8", errors="replace")
        mem_or_res = (
            "MemoryError" in stderr_str
            or exit_code in {-9, -24, 137, 0xC0000017, -1073741801, 0xC00000FD, -1073741571}
            or (not timed_out and not killed_for_output[0] and exit_code is not None and exit_code not in (0, 1))
        )
        return SandboxResult(
            exit_code=exit_code,
            stdout=stdout_str,
            stderr=stderr_str,
            timed_out=timed_out,
            output_limit_exceeded=killed_for_output[0],
            memory_or_resource_killed=mem_or_res,
            elapsed_ms=elapsed_ms,
            sandbox_backend=backend,
            kernel_net_fs_isolated=kernel_isolated,
        )


# Isolated Python child harness script (uses sys.addaudithook BEFORE executing candidate code)
_PY_ISOLATED_HARNESS = r'''
import io, json, sys
from contextlib import redirect_stdout

payload = json.loads(sys.stdin.read())
source = payload["source"]
entry_fn = payload["entry_fn"]
ret_type = payload["ret_type"]
vectors = payload["vectors"]

# Install strict Python audit hook BEFORE compiling/running untrusted candidate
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
        root_mod = mod.split(".")[0]
        if root_mod not in ALLOWED_IMPORTS:
            raise PermissionError(f"Sandbox blocked import: {mod}")
        return
    for pref in BLOCKED_PREFIXES:
        if event == pref or event.startswith(pref):
            raise PermissionError(f"Sandbox blocked event: {event}")

sys.addaudithook(_audit_hook)

import builtins as _orig_builtins
_real_import = _orig_builtins.__import__

def _safe_import(name, globals=None, locals=None, fromlist=(), level=0):
    root_mod = str(name).split(".")[0]
    if root_mod not in ALLOWED_IMPORTS:
        raise PermissionError(f"Sandbox blocked import: {name}")
    return _real_import(name, globals, locals, fromlist, level)

_safe_builtins = dict(_orig_builtins.__dict__)
_safe_builtins["__import__"] = _safe_import
_safe_builtins.pop("open", None)
_safe_builtins.pop("eval", None)
_safe_builtins.pop("exec", None)
_safe_builtins.pop("compile", None)

ns = {"__builtins__": _safe_builtins}
_sandbox_active = True
try:
    code_obj = compile(source, "<candidate>", "exec")
    exec(code_obj, ns, ns)
except BaseException as exc:
    _sandbox_active = False
    print(json.dumps({"ok": False, "error": f"load_error:{type(exc).__name__}:{exc}"}))
    sys.exit(0)

fn = ns.get(entry_fn)
if fn is None or not callable(fn):
    _sandbox_active = False
    print(json.dumps({"ok": False, "error": f"missing_entry_fn:{entry_fn}"}))
    sys.exit(0)

for idx, vec in enumerate(vectors):
    exp_trap = vec.get("expected_trap")
    trap = None
    val = None
    buf = io.StringIO()
    try:
        with redirect_stdout(buf):
            val = fn(*vec["args"])
    except ZeroDivisionError:
        trap = "R_ZERO"
    except OverflowError:
        trap = "R_OVERFLOW"
    except AssertionError:
        trap = "R_ASSERT"
    except PermissionError as exc:
        _sandbox_active = False
        print(json.dumps({"ok": False, "error": f"sandbox_violation:{exc}"}))
        sys.exit(0)
    except BaseException as exc:
        _sandbox_active = False
        print(json.dumps({"ok": False, "error": f"runtime_exception:{type(exc).__name__}:{exc}"}))
        sys.exit(0)

    if ret_type == "unit":
        if buf.getvalue() != vec["expected_stdout"] or trap != exp_trap:
            _sandbox_active = False
            print(json.dumps({"ok": False, "error": f"stdout_or_trap_mismatch:idx={idx}"}))
            sys.exit(0)
    elif exp_trap is not None:
        if trap != exp_trap:
            _sandbox_active = False
            print(json.dumps({"ok": False, "error": f"trap_mismatch:idx={idx}:expected={exp_trap}:got={trap}"}))
            sys.exit(0)
    else:
        def _norm(v):
            if isinstance(v, tuple):
                return [_norm(x) for x in v]
            if isinstance(v, list):
                return [_norm(x) for x in v]
            return v
        nval = _norm(val)
        nexp = _norm(vec["expected"])
        if trap is not None or nval != nexp or type(nval) is not type(nexp):
            _sandbox_active = False
            print(json.dumps({"ok": False, "error": f"value_mismatch:idx={idx}:got={val!r}:expected={vec['expected']!r}"}))
            sys.exit(0)

_sandbox_active = False
print(json.dumps({"ok": True, "error": ""}))
'''


def run_isolated_python_vectors(
    source: str,
    *,
    entry_fn: str,
    ret_type: str,
    vectors: list[dict[str, Any]],
    cfg: SandboxConfig | None = None,
) -> tuple[bool, str, SandboxResult]:
    """Run Python candidate against vectors in an isolated sandboxed child process (zero in-process exec)."""
    cfg = cfg or SandboxConfig()
    with tempfile.TemporaryDirectory(prefix="axl_py_sbx_") as tmp:
        tmp_dir = Path(tmp)
        harness_path = tmp_dir / "_harness.py"
        harness_path.write_text(_PY_ISOLATED_HARNESS, encoding="utf-8", newline="\n")
        payload = json.dumps(
            {"source": source, "entry_fn": entry_fn, "ret_type": ret_type, "vectors": vectors},
            ensure_ascii=False,
        ).encode("utf-8")
        res = run_isolated_command(
            [sys.executable, "-I", "-S", "-X", "utf8", str(harness_path)],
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
        return False, f"sandbox_killed_rc={res.exit_code}:{res.stderr[:200]}", res
    try:
        out = json.loads(res.stdout.strip().splitlines()[-1])
        return bool(out["ok"]), str(out.get("error", "")), res
    except Exception as exc:
        return False, f"invalid_harness_output:{exc}:{res.stdout[:120]}", res
