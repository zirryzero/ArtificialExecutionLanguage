use std::{
    io::Write,
    process::{Command, Stdio},
};

#[test]
fn native_stream_cli_uses_one_host_granted_file() {
    let path =
        std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("../examples/data_records.csv");
    let mut child = Command::new(env!("CARGO_BIN_EXE_axl-stream"))
        .arg(path)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .spawn()
        .unwrap();
    child.stdin.take().unwrap().write_all(b"[\"sum\",\"status\",\"ok\",\"amount\"]\n[\"count\",\"status\",\"ok\"]\n\"other.csv\"\n").unwrap();
    let output = child.wait_with_output().unwrap();
    assert!(output.status.success());
    assert_eq!(
        String::from_utf8(output.stdout).unwrap(),
        "=200\n=2\n!D_TYPE\n"
    );
}
