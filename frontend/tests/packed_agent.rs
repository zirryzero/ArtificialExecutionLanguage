use axl::{Profile, edit::EditSession};
use axl_frontend::{Exp05, Frontend, Limits, agent, packed};

#[test]
fn ten_measured_packed_programs_match_renamed_exp05() {
    let cases: serde_json::Value =
        serde_json::from_str(include_str!("../../benchmarks/phase4c/cases.json")).unwrap();
    let cases = cases.as_array().unwrap();
    assert_eq!(cases.len(), 10);
    for case in cases {
        let id = case["id"].as_str().unwrap();
        let compact = case["packed"].as_str().unwrap();
        let infix = case["renamed_exp05"].as_str().unwrap();
        let expected = case["expected"].as_str().unwrap();
        let candidate = packed::compile(compact.as_bytes(), Limits::default())
            .unwrap_or_else(|e| panic!("{id}: {e:?}"));
        let control = Exp05
            .compile(infix.as_bytes(), "renamed", Limits::default())
            .unwrap();
        assert_eq!(candidate.canonical_json(), control.canonical_json(), "{id}");
        let a = candidate.run(Profile::default());
        let b = control.run(Profile::default());
        assert_eq!(a, b, "{id}");
        assert_eq!(a.output, expected, "{id}");
        assert!(a.result.is_ok(), "{id}");
    }
}

#[test]
fn packed_boundaries_and_rejections() {
    for bad in [
        "p",
        "p/12",
        "p/12 0 9",
        "p/12- 0",
        "p truefalse",
        "p @f",
        "p \"broken",
        "f/6=1\np f1 2 3 4 5 6",
        "f/01=a\np f1",
    ] {
        assert!(
            packed::compile(bad.as_bytes(), Limits::default()).is_err(),
            "{bad}"
        );
    }
    let limits = Limits {
        source_bytes: 5,
        ..Limits::default()
    };
    assert!(packed::compile(b"p 1234", limits).is_err());
    let limits = Limits {
        tokens: 1,
        ..Limits::default()
    };
    assert!(packed::compile(b"p 1", limits).is_err());
    let unicode = packed::compile("p \"á😀\"".as_bytes(), Limits::default()).unwrap();
    assert_eq!(unicode.run(Profile::default()).output, "á😀\n");
}

#[test]
fn compact_patch_repair_stale_rejection_and_undo() {
    let module = packed::compile(b"p/12 0", Limits::default()).unwrap();
    let mut s = EditSession::new(module);
    let run = agent::command(&mut s, "r", Profile::default());
    assert_eq!(run["code"], "R_ZERO");
    assert_eq!(run["node"], 2);
    let inspect = agent::command(&mut s, "i 2", Profile::default());
    assert_eq!(inspect["children"][1], 4);
    let change = agent::command(&mut s, "p 0 4 3", Profile::default());
    assert_eq!(change["rev"], "1");
    let run = agent::command(&mut s, "r", Profile::default());
    assert_eq!(run["output"], "4\n");
    let stale = agent::command(&mut s, "p 0 4 2", Profile::default());
    assert_eq!(stale["code"], "E_STALE");
    let invalid = agent::command(&mut s, "p 1 2 ==", Profile::default());
    assert_eq!(invalid["code"], "E_VERIFY");
    assert_eq!(s.revision(), 1);
    let undo = agent::command(&mut s, "u 1", Profile::default());
    assert_eq!(undo["rev"], "2");
    let run = agent::command(&mut s, "r", Profile::default());
    assert_eq!(run["code"], "R_ZERO");
}

#[test]
fn agent_binary_keeps_session_across_requests() {
    use std::io::Write;
    use std::process::{Command, Stdio};

    let path =
        std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("../examples/packed_repair.axl");
    let mut child = Command::new(env!("CARGO_BIN_EXE_axl-agent"))
        .arg(path)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .spawn()
        .unwrap();
    child
        .stdin
        .take()
        .unwrap()
        .write_all(b"r\ni 2\np 0 4 3\nr\nq\n")
        .unwrap();
    let out = child.wait_with_output().unwrap();
    assert!(out.status.success());
    let stdout = String::from_utf8(out.stdout).unwrap();
    let replies: Vec<serde_json::Value> = stdout
        .lines()
        .map(|line| serde_json::from_str(line).unwrap())
        .collect();
    assert_eq!(replies.len(), 4);
    assert_eq!(replies[0]["code"], "R_ZERO");
    assert_eq!(replies[1]["children"][1], 4);
    assert_eq!(replies[2]["rev"], "1");
    assert_eq!(replies[3]["output"], "4\n");
}
