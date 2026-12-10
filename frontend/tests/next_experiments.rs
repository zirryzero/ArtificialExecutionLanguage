use axl::{Profile, edit::EditSession};
use axl_frontend::{Exp05, Frontend, Limits, agent, modules::ModuleSet, templates};

#[test]
fn templates_expand_and_verify() {
    let limits = Limits::default();
    let source = br#"[4,2,3,5,"a*{k}+{i}"]"#;
    let module = templates::Exp19
        .compile(source, "template", limits)
        .unwrap();
    let control = Exp05.compile(
        b"f0000(a)=a*2+0\nf0001(a)=a*5+1\nf0002(a)=a*8+2\nf0003(a)=a*11+3\nprint((f0000(5)+f0001(5))+(f0002(5)+f0003(5)))",
        "control", limits,
    ).unwrap();
    assert_eq!(module.canonical_json(), control.canonical_json());
    assert_eq!(module.run(Profile::default()).output, "136\n");
    let big = templates::Exp19
        .compile(br#"[1000,1,1,2,"a*{k}"]"#, "big", limits)
        .unwrap();
    assert_eq!(big.run(Profile::default()).output, "1001000\n");
    for bad in [
        r#"[0,1,1,2,"a"]"#,
        r#"[1024,1,1,2,"a"]"#,
        r#"[2,9223372036854775807,1,2,"a*{k}"]"#,
        r#"[2,1,1,2,"{bad}"]"#,
    ] {
        assert!(
            templates::Exp19
                .compile(bad.as_bytes(), "bad", limits)
                .is_err()
        );
    }
}

#[test]
fn module_changes_are_atomic_and_cross_unit_calls_verify() {
    let limits = Limits::default();
    let mut set = ModuleSet::default();
    let helper = r#"["f",[["a","i"]],"i",2,[["i","r","a"],["i","l",2],["i","*",0,1]]]"#;
    let entry = r#"["main",[],"u",2,[["i","l",5],["i","c","f",0],["u","p",1]]]"#;
    let module = set
        .replace(0, &[("helper", helper), ("entry", entry)], limits)
        .unwrap();
    assert_eq!(module.run(Profile::default()).output, "10\n");
    let changed = helper.replace("[\"i\",\"l\",2]", "[\"i\",\"l\",3]");
    let new = set.replace(1, &[("helper", &changed)], limits).unwrap();
    assert_eq!(new.run(Profile::default()).output, "15\n");
    assert_eq!(set.source("entry"), Some(entry));
    assert!(set.replace(2, &[("helper", "invalid")], limits).is_err());
    assert!(set.replace(1, &[("helper", helper)], limits).is_err());
    assert_eq!(set.revision(), 2);
    assert_eq!(set.source("helper"), Some(changed.as_str()));
    assert_eq!(module.run(Profile::default()).output, "10\n");
}

#[test]
fn context_is_read_only_revision_checked_and_bounded() {
    let module = Exp05
        .compile(b"print(12/3)", "context", Limits::default())
        .unwrap();
    let mut session = EditSession::new(module);
    let p = Profile::default();
    let response = agent::compact::command(&mut session, "x ctx 0 1 2 4", p);
    let data: serde_json::Value =
        serde_json::from_str(response.strip_prefix('=').unwrap()).unwrap();
    assert_eq!(data[0], "0");
    assert_eq!(data[1], false);
    assert_eq!(data[2].as_array().unwrap().len(), 4);
    let response = agent::compact::command(&mut session, "x ctx 0 1 0 1", p);
    let data: serde_json::Value =
        serde_json::from_str(response.strip_prefix('=').unwrap()).unwrap();
    assert_eq!(data[1], true);
    assert_eq!(
        agent::compact::command(&mut session, "x ctx 1 1 2 4", p),
        "!E_STALE"
    );
    assert_eq!(
        agent::compact::command(&mut session, "x ctx 0 1 9 4", p),
        "!E_CONTEXT_LIMIT"
    );
    assert_eq!(session.revision(), 0);
}
