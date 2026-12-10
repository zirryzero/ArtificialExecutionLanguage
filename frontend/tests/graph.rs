use axl::{Profile, edit::EditSession};
use axl_frontend::{Frontend, Infix, Limits, agent, graph};

#[test]
fn direct_graph_matches_reference_ir_and_runs() {
    let source = r#"["f",[["a","i"]],"i",10,[["i","r","a"],["i","l",1],["i","+",0,1],["i","r","x"],["i","l",0],["b",">",3,4],["i","r","x"],["i","r","x"],["i","neg",7],["i","?",5,6,8],["i","b","x",2,9]]]
["main",[],"u",5,[["i","l",-5],["i","c","f",0],["u","p",1],["s","l","á😀"],["u","p",3],["u","s",2,4]]]"#;
    let control =
        "f(a:int):int=let(x,a+1,if(x>0,x,-x))\nmain():unit=seq(print(f(-5)),print(\"á😀\"))";
    let m = graph::compile(source.as_bytes(), Limits::default()).unwrap();
    let expected = Infix
        .compile(control.as_bytes(), "control", Limits::default())
        .unwrap();
    assert_eq!(m.canonical_json(), expected.canonical_json());
    assert_eq!(m.run(Profile::default()), expected.run(Profile::default()));
    assert_eq!(m.run(Profile::default()).output, "4\ná😀\n");
}

#[test]
fn invalid_graphs_never_produce_verified_modules() {
    for (source, code) in [
        (r#"["main",[],"u",0,[["u","p",1]]]"#, "V_INDEX"),
        (r#"["main",[],"u",0,[["u","p",0]]]"#, "V_REVISIT"),
        (
            r#"["main",[],"u",2,[["i","l",1],["i","+",0,0],["u","p",1]]]"#,
            "V_REVISIT",
        ),
        (
            r#"["main",[],"u",1,[["i","l",1],["u","l",null]]]"#,
            "V_ORPHAN",
        ),
        (r#"["main",[],"u",1,[["i","r","a"],["u","p",0]]]"#, "V_REF"),
        (r#"["main",[],"u",0,[["u","c","missing"]]]"#, "V_CALLEE"),
        (r#"["main",[],"u",0,[["u","l",null,0]]]"#, "G_SHAPE"),
        (r#"["main",[],"u",0,[["u","l",1.5]]]"#, "G_SHAPE"),
        (r#"["main",[],"u",0,[["z","l",null]]]"#, "G_TYPE"),
    ] {
        assert_eq!(
            graph::compile(source.as_bytes(), Limits::default())
                .unwrap_err()
                .code,
            code,
            "{source}"
        );
    }
    for source in [
        r#"["main",[],"u",1,[["b","l",1],["u","p",0]]]"#,
        r#"["main",[],"u",3,[["i","l",1],["b","l",true],["i","+",0,1],["u","p",2]]]"#,
    ] {
        let error = graph::compile(source.as_bytes(), Limits::default()).unwrap_err();
        assert_eq!(error.phase, "verify");
    }
}

#[test]
fn graph_limits_and_exact_integer_literals() {
    let source = br#"["main",[],"u",1,[["i","l",-9223372036854775808],["u","p",0]]]"#;
    let m = graph::compile(source, Limits::default()).unwrap();
    assert_eq!(m.run(Profile::default()).output, "-9223372036854775808\n");
    for limits in [
        Limits {
            source_bytes: 1,
            ..Limits::default()
        },
        Limits {
            tokens: 1,
            ..Limits::default()
        },
        Limits {
            functions: 0,
            ..Limits::default()
        },
        Limits {
            nodes: 1,
            ..Limits::default()
        },
        Limits {
            depth: 0,
            ..Limits::default()
        },
    ] {
        assert!(graph::compile(source, limits).is_err());
    }
}

#[test]
fn graph_and_text_share_the_same_edit_session_contract() {
    let module = graph::compile(
        br#"["main",[],"u",3,[["i","l",12],["i","l",0],["i","/",0,1],["u","p",2]]]"#,
        Limits::default(),
    )
    .unwrap();
    let mut s = EditSession::new(module);
    let p = Profile::default();
    assert_eq!(agent::command(&mut s, "r", p)["code"], "R_ZERO");
    assert_eq!(agent::compact::command(&mut s, "x find 0 main 0", p), "=4");
    assert_eq!(agent::compact::command(&mut s, "x p 0 4 3", p), "=\"1\"");
    assert_eq!(s.module().run(p).output, "4\n");
    assert_eq!(agent::compact::command(&mut s, "x u 1", p), "=\"2\"");
    assert_eq!(agent::command(&mut s, "r", p)["code"], "R_ZERO");
}

#[test]
fn actual_agent_accepts_graph_source() {
    use std::io::Write;
    use std::process::{Command, Stdio};
    let path =
        std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("../examples/graph_factorial.axl");
    let mut child = Command::new(env!("CARGO_BIN_EXE_axl-agent"))
        .arg("--graph")
        .arg(path)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .spawn()
        .unwrap();
    child.stdin.take().unwrap().write_all(b"r\nq\n").unwrap();
    let out = child.wait_with_output().unwrap();
    assert!(out.status.success());
    let reply: serde_json::Value = serde_json::from_slice(&out.stdout).unwrap();
    assert_eq!(reply["output"], "120\n");
}
