use std::io::Write;
use std::process::{Command, Stdio};

fn drive(command: &mut Command, input: &str) -> String {
    let mut child = command
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .spawn()
        .unwrap();
    child
        .stdin
        .take()
        .unwrap()
        .write_all(input.as_bytes())
        .unwrap();
    let out = child.wait_with_output().unwrap();
    assert!(out.status.success());
    String::from_utf8(out.stdout).unwrap()
}

#[test]
fn standalone_compact_mode_keeps_handles() {
    let stdout = drive(
        Command::new(env!("CARGO_BIN_EXE_axl-data")).arg("--compact"),
        "put [10,20,30]\n@1;+\nsave @1;o\n@2;#\n@1;M\n",
    );
    assert_eq!(stdout, "=1\n=60\n=2\n=3\n=30\n");
}

#[test]
fn agent_compact_commands_do_not_change_code_revision() {
    let path = std::path::Path::new(env!("CARGO_MANIFEST_DIR"))
        .join("../examples/packed_repair.axl");
    let stdout = drive(
        Command::new(env!("CARGO_BIN_EXE_axl-agent")).arg(path),
        "d17 put [10,20,30]\nd17 @1;+\nv\nd sum [[1,2]]\nd17 @1;#\nq\n",
    );
    let lines: Vec<_> = stdout.lines().collect();
    assert_eq!(lines.len(), 5);
    assert_eq!(&lines[..2], &["=1", "=60"]);
    let version: serde_json::Value = serde_json::from_str(lines[2]).unwrap();
    assert_eq!(version["rev"], "0");
    assert_eq!(version["compact_data_protocol"], "exp17@1-alpha");
    let old: serde_json::Value = serde_json::from_str(lines[3]).unwrap();
    assert_eq!(old["value"], 3);
    assert_eq!(old["rev"], "0");
    assert_eq!(lines[4], "=3");
}
