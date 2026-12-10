use axl::{Profile, edit::EditSession};
use axl_frontend::{Limits, agent, packed};

#[test]
fn protocol_wrap_replace_delete_and_inspect_dependencies() {
    let m = packed::compile(b"p/12 3", Limits::default()).unwrap();
    let mut s = EditSession::new(m);
    let profile = Profile::default();
    let reply = agent::command(&mut s, "ins 0 2 * @2 2", profile);
    assert_eq!(reply["rev"], "1");
    assert_eq!(reply["node"], 5);
    assert_eq!(agent::command(&mut s, "r", profile)["output"], "8\n");
    let deps = agent::command(&mut s, "dep 3", profile);
    assert_eq!(deps["ancestors"], serde_json::json!([2, 5, 1]));
    let reply = agent::command(&mut s, "del 1 5 2", profile);
    assert_eq!(reply["node"], 2);
    assert_eq!(agent::command(&mut s, "r", profile)["output"], "4\n");
    assert_eq!(agent::command(&mut s, "i 5", profile)["code"], "E_NODE");
    let reply = agent::command(&mut s, "rep 2 2 + @3 @4", profile);
    assert_eq!(reply["node"], 7);
    assert_eq!(agent::command(&mut s, "r", profile)["output"], "15\n");
    assert_eq!(agent::command(&mut s, "u 3", profile)["rev"], "4");
    assert_eq!(agent::command(&mut s, "r", profile)["output"], "4\n");
}

#[test]
fn reject_invalid_protocol_fragments_without_changing_state() {
    let m = packed::compile(b"p/12 3", Limits::default()).unwrap();
    let mut s = EditSession::new(m);
    let original = s.module().canonical_json();
    for request in [
        "rep 0 2 + @3 @3",
        "rep 0 2 @1",
        "rep 0 2 true",
        "rep 0 2 + 1",
        "rep 0 2 1 2",
        "rep 0 2 + true 1",
        "ins 0 2 4",
        "del 0 2 1",
        "rep 1 2 5",
    ] {
        let reply = agent::command(&mut s, request, Profile::default());
        assert_eq!(reply["status"], "error", "{request}");
        assert_eq!(s.revision(), 0);
        assert_eq!(s.module().canonical_json(), original);
    }
    let deep = format!("rep 0 2 {}1", "neg ".repeat(33));
    let reply = agent::command(&mut s, &deep, Profile::default());
    assert_eq!(reply["code"], "A_PAYLOAD");
    assert_eq!(s.revision(), 0);
}

#[test]
fn quoted_payload_preserves_spaces_and_unicode() {
    let m = packed::compile(b"p \"x\"", Limits::default()).unwrap();
    let mut s = EditSession::new(m);
    let reply = agent::command(&mut s, "rep 0 2 \"hello á world\"", Profile::default());
    assert_eq!(reply["status"], "ok");
    let run = agent::command(&mut s, "r", Profile::default());
    assert_eq!(run["output"], "hello á world\n");
}
