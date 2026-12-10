use std::{
    io::Write,
    process::{Command, Stdio},
};

#[test]
fn startup_grants_snapshots_and_stdin_cannot_open_paths() {
    let root = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("../examples");
    let mut child = Command::new(env!("CARGO_BIN_EXE_axl-data"))
        .arg("--compact")
        .arg("--read-json")
        .arg(root.join("data_records.json"))
        .arg("--read-csv")
        .arg(root.join("data_records.csv"))
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .spawn()
        .unwrap();
    child
        .stdin
        .take()
        .unwrap()
        .write_all(b"@1;s \"/amount\";+\n@2;s \"/amount\";I;+\nplan 0 @2;s \"/amount\";I;+\npr 1\npe 1 3 M\npr 2\npm\nread \"secret.json\"\n")
        .unwrap();
    let out = child.wait_with_output().unwrap();
    assert!(out.status.success());
    let stdout = String::from_utf8(out.stdout).unwrap();
    assert_eq!(
        stdout,
        "=200\n=200\n=1\n=200\n=2\n=120\n=[1,2]\n!D_JSON\n"
    );
}
