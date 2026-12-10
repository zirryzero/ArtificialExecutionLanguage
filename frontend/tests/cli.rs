use serde_json::{Value as Json, json};
use std::{
    fs,
    path::{Path, PathBuf},
    process::{Command, Output},
    sync::atomic::{AtomicU64, Ordering},
};
struct Source(PathBuf);
impl Source {
    fn new(data: &[u8]) -> Self {
        static NEXT: AtomicU64 = AtomicU64::new(0);
        let path = std::env::temp_dir().join(format!(
            "axl-2a-{}-{}.axl",
            std::process::id(),
            NEXT.fetch_add(1, Ordering::Relaxed)
        ));
        fs::write(&path, data).unwrap();
        Self(path)
    }
    fn cmd(&self, args: &[&str]) -> Output {
        Command::new(env!("CARGO_BIN_EXE_axl"))
            .args(args)
            .arg(&self.0)
            .output()
            .unwrap()
    }
}
impl Drop for Source {
    fn drop(&mut self) {
        let _ = fs::remove_file(&self.0);
    }
}
fn json(bytes: &[u8]) -> Json {
    serde_json::from_slice(bytes).unwrap()
}
#[test]
fn gemini_reference_programs_check_and_invoke() {
    for line in include_str!("gemini.jsonl").lines() {
        let row = json(line.as_bytes());
        let file = Source::new(row["source"].as_str().unwrap().as_bytes());
        let checked = file.cmd(&["check", "--surface", "infija"]);
        assert!(
            checked.status.success(),
            "{}: {}",
            row["id"],
            String::from_utf8_lossy(&checked.stderr)
        );
        assert!(checked.stdout.is_empty() && checked.stderr.is_empty());
        for v in row["cases"].as_array().unwrap() {
            let res = file.cmd(&[
                "invoke",
                "--function",
                row["entry"].as_str().unwrap(),
                "--args-json",
                &v["args"].to_string(),
            ]);
            let observed = json(&res.stdout);
            let trap = !v["code"].is_null();
            assert_eq!(
                res.status.code(),
                Some(if trap { 3 } else { 0 }),
                "{} {}",
                row["id"],
                v
            );
            for field in ["value", "output", "code"] {
                assert_eq!(observed[field], v[field], "{}: {field} {}", row["id"], v)
            }
            if trap {
                assert_eq!(json(&res.stderr)["code"], v["code"])
            } else {
                assert!(res.stderr.is_empty())
            }
        }
    }
}
#[test]
fn all_phase_zero_examples_execute_byte_exactly() {
    let corpus = json(include_bytes!("../../benchmarks/corpus.json"));
    for item in corpus["cases"].as_array().unwrap() {
        let f = Source::new(item["source"]["infija"].as_str().unwrap().as_bytes());
        let out = f.cmd(&["run"]);
        assert!(out.status.success());
        assert!(out.stderr.is_empty());
        assert_eq!(
            out.stdout,
            item["expected_stdout"].as_str().unwrap().as_bytes()
        );
    }
}
#[test]
fn command_contract_and_bounded_diagnostics() {
    let f = Source::new(b"id(x:int):int=x\nprint(id(1))\n");
    let ir = f.cmd(&["ir"]);
    assert!(ir.status.success());
    assert_eq!(json(&ir.stdout)["semantics"], 1);
    let result = f.cmd(&[
        "invoke",
        "--function",
        "id",
        "--args-json",
        "[9223372036854775807]",
    ]);
    assert_eq!(
        json(&result.stdout)["value"],
        json!({"type":"int","value":"9223372036854775807"})
    );
    let bad = f.cmd(&[
        "invoke",
        "--function",
        "id",
        "--args-json",
        "[9223372036854775808]",
    ]);
    assert_eq!(bad.status.code(), Some(4));
    assert!(bad.stdout.is_empty());
    let missing = f.cmd(&["invoke", "--function", "unknown", "--args-json", "[]"]);
    assert_eq!(missing.status.code(), Some(4));
    assert_eq!(json(&missing.stderr)["code"], "H_FUNCTION");
    let unsupported = f.cmd(&["check", "--surface", "arbol"]);
    assert_eq!(json(&unsupported.stderr)["code"], "F_SURFACE");
    let bad = f.cmd(&[
        "check",
        "--max-source-bytes",
        "1",
        "--max-diagnostic-bytes",
        "128",
    ]);
    assert_eq!(bad.status.code(), Some(2));
    assert!(bad.stdout.is_empty());
    assert!(bad.stderr.len() <= 128);
    assert_eq!(json(&bad.stderr)["code"], "F_SOURCE_BYTES");
    let version = Command::new(env!("CARGO_BIN_EXE_axl"))
        .arg("--version")
        .output()
        .unwrap();
    assert!(
        String::from_utf8(version.stdout)
            .unwrap()
            .contains("infija@1")
    );
    assert!(Path::new(env!("CARGO_BIN_EXE_axl")).exists());
}
