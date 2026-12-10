"""Deterministic large-file benchmark, not an AXL streaming implementation.

The trusted Python host parses CSV and sends bounded batches to an actual
axl-data process. All filter/convert/sum operations and the final reduction
execute in Rust. The host never returns raw records to the model.
"""
import csv
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time

BIN = str(Path(os.environ["AXL_DATA_BIN"]).resolve())
SIZES = [10240, 32768, 65536, 65537, 1000000, 10000000, 100000000]
RECIPE = 'f "/status","ok";s "/amount";I;+'
DIRECT = "@1;" + RECIPE
PYTHON = 'import csv,sys\nwith open(sys.argv[1],encoding="utf-8",newline="") as f:\n print(sum(int(r["amount"]) for r in csv.DictReader(f) if r["status"]=="ok"))'
HEADER = b"id,status,amount,payload\n"
BATCH = 64
LIMIT = 65536

def generate(path, size):
    count, remainder = divmod(size-len(HEADER), 512)
    expected = 0
    with path.open("wb") as out:
        out.write(HEADER)
        for i in range(count):
            amount = 100+(i*17)%900
            status = "ok" if i%3 != 0 else "no"
            if status == "ok":
                expected += amount
            prefix = f"{i:09d},{status},{amount},".encode("ascii")
            width = 512+(remainder if i==count-1 else 0)
            out.write(prefix + bytes([65+i%26])*(width-len(prefix)-1) + b"\n")
    assert path.stat().st_size == size
    return count, expected

def direct(path, expected):
    start = time.perf_counter()
    p = subprocess.run([BIN,"--compact","--read-csv",str(path)],
        input=DIRECT+"\n",text=True,capture_output=True,timeout=10)
    elapsed = (time.perf_counter()-start)*1000
    if p.returncode == 0:
        assert p.stdout.strip() == "="+str(expected), p.stdout
        return {"status":"ok","ms":round(elapsed,3),"reply":p.stdout.strip()}
    assert p.returncode == 4 and p.stderr.strip() == "D_LIMIT", (p.returncode,p.stderr,p.stdout)
    return {"status":"rejected","code":p.stderr.strip(),"ms":round(elapsed,3)}

def python_baseline(path,expected):
    start = time.perf_counter()
    p = subprocess.run([os.environ.get("PYTHON","python3"),"-I","-c",PYTHON,str(path)],
        text=True,capture_output=True,timeout=45,check=True)
    elapsed = (time.perf_counter()-start)*1000
    assert int(p.stdout.strip()) == expected
    return {"ms":round(elapsed,3),"reply":p.stdout.strip()}

def chunked(path,expected):
    start=time.perf_counter()
    transferred=0
    largest=0
    chunks=0
    partials=[]
    def request(p,line):
        nonlocal transferred,largest
        raw=(line+"\n").encode("utf-8")
        assert len(raw)<=LIMIT, len(raw)
        transferred+=len(raw)
        largest=max(largest,len(raw))
        p.stdin.write(line+"\n")
        p.stdin.flush()
        reply=p.stdout.readline().rstrip("\r\n")
        assert reply.startswith("="), repr(reply)
        value=json.loads(reply[1:])
        assert type(value) is int
        return value
    def batch_request(p,batch):
        nonlocal chunks
        chunks+=1
        return request(p,json.dumps(batch,separators=(",",":"),ensure_ascii=False)+";"+RECIPE)
    with subprocess.Popen([BIN,"--compact"],stdin=subprocess.PIPE,stdout=subprocess.PIPE,
        text=True,encoding="utf-8",bufsize=1) as p:
        with path.open(encoding="utf-8",newline="") as f:
            batch=[]
            for row in csv.DictReader(f):
                batch.append(row)
                if len(batch)==BATCH:
                    partials.append(batch_request(p,batch))
                    batch=[]
            if batch:
                partials.append(batch_request(p,batch))
        # The final aggregate is also calculated by the actual Rust process.
        total=request(p,json.dumps(partials,separators=(",",":"))+";+")
        p.stdin.close()
        assert p.wait(timeout=10)==0
    assert total==expected,(total,expected)
    return {"status":"ok","result":total,"reply":"="+str(total),"chunks":chunks,
        "native_requests":chunks+1,"host_to_engine_bytes":transferred,
        "max_request_bytes":largest,"ms":round((time.perf_counter()-start)*1000,3)}

def main():
    rows=[]
    inline_example=None
    with tempfile.TemporaryDirectory(prefix="axl-large-") as temp:
        path=Path(temp)/"synthetic.csv"
        for size in SIZES:
            count,expected=generate(path,size)
            result=direct(path,expected)
            if size>LIMIT:
                assert result["status"]=="rejected"
            if size in [10240,32768]:
                assert result["status"]=="ok"
            baseline=python_baseline(path,expected)
            adapter=chunked(path,expected)
            rows.append({"bytes":size,"records":count,"expected":expected,
                "direct":result,"chunked":adapter,"python":baseline})
            if size==10240:
                with path.open(encoding="utf-8",newline="") as f:
                    inline_example=json.dumps(list(csv.DictReader(f)),separators=(",",":"))+";"+RECIPE
    print(json.dumps({"rows":rows,"batch_rows":BATCH,"direct_query":DIRECT,
        "host_recipe":RECIPE,"python_code":PYTHON,"inline_example":inline_example}))

if __name__=="__main__":
    main()
