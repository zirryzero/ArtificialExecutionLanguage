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
    let surfaces = [
        ("infija@1", "source"),
        ("exp04@1", "exp04"),
        ("exp05@1", "exp05"),
        ("exp07@1", "exp07"),
        ("arbol@1", "arbol"),
    ];
    for line in include_str!("gemini.jsonl").lines() {
        let row = json(line.as_bytes());
        let id = row["id"].as_str().unwrap();
        let entry = row["entry"].as_str().unwrap();
        let mut files = Vec::new();
        let mut ref_ir: Option<Vec<u8>> = None;
        for (surf, field) in surfaces {
            let file = Source::new(row[field].as_str().unwrap().as_bytes());
            let checked = file.cmd(&["check", "--surface", surf]);
            assert!(
                checked.status.success(),
                "{id} ({surf}): {}",
                String::from_utf8_lossy(&checked.stderr)
            );
            assert!(checked.stdout.is_empty() && checked.stderr.is_empty());
            let ir = file.cmd(&["ir", "--surface", surf]);
            assert!(ir.status.success(), "{id} ({surf}) ir failed");
            if let Some(expected_ir) = &ref_ir {
                assert_eq!(
                    &ir.stdout, expected_ir,
                    "{id}: canonical IR mismatch between infija@1 and {surf}"
                );
            } else {
                ref_ir = Some(ir.stdout);
            }
            files.push((surf, file));
        }
        for v in row["cases"].as_array().unwrap() {
            let trap = !v["code"].is_null();
            let args_json = v["args"].to_string();
            let mut ref_obs: Option<Json> = None;
            for (surf, file) in &files {
                let res = file.cmd(&[
                    "invoke",
                    "--surface",
                    surf,
                    "--function",
                    entry,
                    "--args-json",
                    &args_json,
                ]);
                let observed = json(&res.stdout);
                assert_eq!(
                    res.status.code(),
                    Some(if trap { 3 } else { 0 }),
                    "{id} ({surf}) {v}"
                );
                for field in ["value", "output", "code"] {
                    assert_eq!(observed[field], v[field], "{id} ({surf}): {field} {v}")
                }
                if let Some(expected_obs) = &ref_obs {
                    assert_eq!(
                        &observed, expected_obs,
                        "{id} ({surf}): observation/fuel mismatch vs infija@1 on {v}"
                    );
                } else {
                    ref_obs = Some(observed);
                }
                if trap {
                    assert_eq!(json(&res.stderr)["code"], v["code"])
                } else {
                    assert!(res.stderr.is_empty())
                }
            }
        }
    }
}
#[test]
fn all_phase_zero_examples_execute_byte_exactly() {
    let corpus = json(include_bytes!("../../benchmarks/corpus.json"));
    for item in corpus["cases"].as_array().unwrap() {
        let f_inf = Source::new(item["source"]["infija"].as_str().unwrap().as_bytes());
        let f_arb = Source::new(item["source"]["arbol"].as_str().unwrap().as_bytes());
        let expected = item["expected_stdout"].as_str().unwrap().as_bytes();
        let out_inf = f_inf.cmd(&["run", "--surface", "infija@1"]);
        assert!(out_inf.status.success() && out_inf.stderr.is_empty());
        assert_eq!(out_inf.stdout, expected);
        let out_arb = f_arb.cmd(&["run", "--surface", "arbol@1"]);
        assert!(out_arb.status.success() && out_arb.stderr.is_empty());
        assert_eq!(out_arb.stdout, expected);
        let ir_inf = f_inf.cmd(&["ir", "--surface", "infija@1"]);
        let ir_arb = f_arb.cmd(&["ir", "--surface", "arbol@1"]);
        assert_eq!(ir_inf.stdout, ir_arb.stdout);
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
    let unsupported = f.cmd(&["check", "--surface", "filas"]);
    assert_eq!(unsupported.status.code(), Some(4));
    assert_eq!(json(&unsupported.stderr)["code"], "F_SURFACE");
    let unsupported_pref = f.cmd(&["check", "--surface", "prefija@1"]);
    assert_eq!(unsupported_pref.status.code(), Some(4));
    assert_eq!(json(&unsupported_pref.stderr)["code"], "F_SURFACE");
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
    let ver_str = String::from_utf8(version.stdout).unwrap();
    for tok in [
        "infija@1", "exp04@1", "exp05@1", "exp07@1", "arbol@1", "core@1",
    ] {
        assert!(ver_str.contains(tok), "missing {tok} in `{ver_str}`");
    }
    assert!(Path::new(env!("CARGO_BIN_EXE_axl")).exists());
}
