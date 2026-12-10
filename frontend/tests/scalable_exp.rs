use axl::{Profile, edit::EditSession};
use axl_frontend::{Exp05, Frontend, Limits, agent, packed};

#[test]
fn indexed_and_positional_surfaces_are_equivalent() {
    let limits = Limits::default();
    let source = b"@0000/1=+$01\n@0001/1=*@0000$02\np@000141";
    let control = b"f0000(a)=a+1\nf0001(a)=f0000(a)*2\nprint(f0001(41))";
    let a = packed::compile_v2(source, limits).unwrap();
    let b = Exp05.compile(control, "control", limits).unwrap();
    assert_eq!(a.canonical_json(), b.canonical_json());
    assert_eq!(a.run(Profile::default()).output, "84\n");
    assert!(packed::compile(source, limits).is_err());
    for invalid in [
        "@000/1=a\np@0001",
        "@0000/1=$1\np@00001",
        "p$0",
        "@0000/1=$5\np@00001",
        "@0000/1=a\n@0000/1=a\np@00001",
    ] {
        assert!(
            packed::compile_v2(invalid.as_bytes(), limits).is_err(),
            "{invalid}"
        );
    }
}

#[test]
fn compact_find_and_path_mutations_are_revision_checked() {
    let module = packed::compile_v2(b"@0000/1=+a7777\np@00002", Limits::default()).unwrap();
    let mut s = EditSession::new(module);
    let p = Profile::default();
    assert_eq!(
        agent::compact::command(&mut s, "x find 0 f0000 7777", p),
        "=3"
    );
    assert_eq!(
        agent::compact::command(&mut s, "x at f0000 1", p),
        r#"=[3,"i","l","7777",[]]"#
    );
    assert_eq!(
        agent::compact::command(&mut s, "x pa 0 f0000 1 7778", p),
        "=\"1\""
    );
    assert_eq!(s.module().run(p).output, "7780\n");
    assert_eq!(
        agent::compact::command(&mut s, "x pa 0 f0000 1 9", p),
        "!E_STALE"
    );
    assert_eq!(
        agent::compact::command(&mut s, "x pa 1 f0000 9 9", p),
        "!E_PATH"
    );
    assert_eq!(
        agent::compact::command(&mut s, "x p 1 3 true", p),
        "!E_TYPE_CHANGE"
    );
    assert_eq!(s.revision(), 1);
    assert_eq!(agent::compact::command(&mut s, "x u 1", p), "=\"2\"");
    assert_eq!(s.module().run(p).output, "7779\n");
}

#[test]
fn search_never_guesses_between_duplicate_literals() {
    let module = packed::compile_v2(b"@0000/0=+7 7\np@0000", Limits::default()).unwrap();
    let mut s = EditSession::new(module);
    let p = Profile::default();
    assert_eq!(
        agent::compact::command(&mut s, "x find 0 f0000 7", p),
        "!E_AMBIGUOUS"
    );
    assert_eq!(
        agent::compact::command(&mut s, "x find 0 f0000 8", p),
        "!E_NODE"
    );
    assert_eq!(s.revision(), 0);
}
