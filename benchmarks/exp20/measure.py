"""Native CSV streaming benchmark; Python is only the generator and baseline."""
import csv
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time

binpath = str(Path(os.environ["AXL_STREAM_BIN"]).resolve())
query = '["sum","status","ok","amount"]'
rows = []
with tempfile.TemporaryDirectory() as td:
    path = Path(td) / "records.csv"
    for size in (1_000_000, 10_000_000, 100_000_000):
        header = b"status,amount,payload\n"
        count, remainder = divmod(size-len(header), 512)
        expected = 0
        with path.open("wb") as out:
            out.write(header)
            for i in range(count):
                status = "ok" if i % 3 else "no"
                n = 100 + i % 900
                if status == "ok":
                    expected += n
                prefix = f"{status},{n},".encode()
                width = 512 + (remainder if i == count-1 else 0)
                out.write(prefix + b"x"*(width-len(prefix)-1) + b"\n")
        assert path.stat().st_size == size
        native, python = [], []
        for _ in range(3):
            start = time.perf_counter()
            p = subprocess.run([binpath, str(path)], input=query+"\n", text=True,
                               capture_output=True, timeout=60, check=True)
            native.append(round((time.perf_counter()-start)*1000, 3))
            assert p.stdout.strip() == "="+str(expected), p.stdout
            start = time.perf_counter()
            with path.open(encoding="utf-8", newline="") as f:
                total = sum(int(r["amount"]) for r in csv.DictReader(f) if r["status"]=="ok")
            python.append(round((time.perf_counter()-start)*1000, 3))
            assert total == expected
        rows.append({"bytes":size,"records":count,"result":expected,
                     "native_ms":native,"python_in_process_ms":python})
print(json.dumps({"scope":"3 trials per size; Rust subprocess vs in-process Python csv; no memory measurement; synthetic files","rows":rows}, indent=2))
