use axl::{Profile, edit::EditSession};
use axl_frontend::{Limits, agent, packed};
use std::io::Write;
use std::process::{Command, Stdio};

#[test]
fn data_command_leaves_program_and_revision_unchanged() {
    let m = packed::compile(b"p/12 3", Limits::default()).unwrap();
    let mut s = EditSession::new(m);
    let before = s.module().canonical_json();
    let result = agent::command(
        &mut s,
        r#"d pipe [[{"n":5},{"n":8}],[["select","/n"],["sum"]]]"#,
        Profile::default(),
    );
    assert_eq!(result["value"], 13);
    assert_eq!(result["rev"], "0");
    assert_eq!(s.revision(), 0);
    assert_eq!(s.module().canonical_json(), before);
    let result = agent::command(&mut s, "d sum [[true]]", Profile::default());
    assert_eq!(result["code"], "D_TYPE");
    assert_eq!(s.revision(), 0);
}

#[test]
fn actual_data_binary_executes_multiple_requests() {
    let mut child = Command::new(env!("CARGO_BIN_EXE_axl-data"))
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .spawn()
        .unwrap();
    child
        .stdin
        .take()
        .unwrap()
        .write_all(b"sum [[1,2,3]]\nsum [[true]]\nmax [[5,4]]\n")
        .unwrap();
    let out = child.wait_with_output().unwrap();
    assert!(out.status.success());
    let stdout = String::from_utf8(out.stdout).unwrap();
    let replies: Vec<serde_json::Value> = stdout
        .lines()
        .map(|line| serde_json::from_str(line).unwrap())
        .collect();
    assert_eq!(replies.len(), 3);
    assert_eq!(replies[0]["value"], 6);
    assert_eq!(replies[1]["code"], "D_TYPE");
    assert_eq!(replies[2]["value"], 5);
}
