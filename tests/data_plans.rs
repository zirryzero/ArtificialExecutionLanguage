use axl::data::compact::DataSession;

#[test]
fn repairs_preserve_stage_ids_and_reuse_successful_prefix() {
    let mut s = DataSession::new();
    assert_eq!(
        s.reply(r#"put [{"status":"ok","amount":120},{"status":"bad","amount":99},{"status":"ok","amount":80}]"#),
        "=1"
    );
    assert_eq!(s.reply(r#"plan 0 @1;f "/status","ok";s "/amount";+"#), "=1");
    assert_eq!(s.reply("pi"), "=[1,1,[1,2,3]]");
    assert_eq!(s.reply("pr 1"), "=200");
    assert_eq!(s.reply("pm"), "=[3,0]");
    assert_eq!(s.reply("pr 1"), "=200");
    assert_eq!(s.reply("pm"), "=[0,3]");
    assert_eq!(s.reply("pe 1 3 M"), "=2");
    assert_eq!(s.reply("pi"), "=[2,1,[1,2,3]]");
    assert_eq!(s.reply("pr 2"), "=120");
    assert_eq!(s.reply("pm"), "=[1,2]");
    assert_eq!(s.reply("pe 1 3 +"), "!D_STALE");
    assert_eq!(s.reply("pa 2 3 o"), "=3");
    assert_eq!(s.reply("pi"), "=[3,1,[1,2,4,3]]");
    assert_eq!(s.reply("pr 3"), "=120");
    assert_eq!(s.reply("pm"), "=[2,2]");
    assert_eq!(s.reply("pd 3 4"), "=4");
    assert_eq!(s.reply("pi"), "=[4,1,[1,2,3]]");
    assert_eq!(s.reply("pr 4"), "=120");
    assert_eq!(s.reply("pm"), "=[1,2]");
    assert_eq!(s.reply("ps 3"), r#"=["max"]"#);
    assert_eq!(s.reply("pv 4"), "=2");
    assert_eq!(s.reply("@2"), "=120");
}

#[test]
fn failed_stage_can_be_repaired_without_regenerating_plan() {
    let mut s = DataSession::new();
    assert_eq!(s.reply(r#"put {"rows":[{"n":3},{"n":7}]}"#), "=1");
    assert_eq!(s.reply(r#"plan 0 @1;g "/rows";s "/wrong";+"#), "=1");
    assert_eq!(s.reply("pr 1"), "!D_MISSING:1");
    assert_eq!(s.reply("pm"), "=[2,0]");
    assert_eq!(s.reply(r#"pe 1 2 s "/n""#), "=2");
    assert_eq!(s.reply("pr 2"), "=10");
    assert_eq!(s.reply("pm"), "=[2,1]");
    assert_eq!(s.reply("pe 2 2 s"), "!D_ARITY");
    assert_eq!(s.reply("pe 2 2 +;M"), "!D_COMMAND");
    assert_eq!(s.reply("pi"), "=[2,1,[1,2,3]]");
    assert_eq!(s.reply("pr 2"), "=10");
    assert_eq!(s.reply("pm"), "=[0,3]");
    assert_eq!(s.reply("drop 1"), "=null");
    assert_eq!(s.reply("pr 2"), "!D_HANDLE");
    assert_eq!(s.reply("pm"), "=null");
    assert_eq!(s.reply("put [8,9]"), "=2");
    assert_eq!(s.reply("plan 2 @2;+"), "=3");
    assert_eq!(s.reply("pi"), "=[3,2,[4]]");
    assert_eq!(s.reply("pr 3"), "=17");
    assert_eq!(s.reply("clear"), "=null");
    assert_eq!(s.reply("pr 3"), "!D_HANDLE");
}

#[test]
fn csv_cells_are_strings_and_explicit_integer_conversion_is_exact() {
    let mut s = DataSession::new();
    let raw = "\u{feff}name,amount,note\r\nAna,12,\"a,b\"\r\nBob,-5,\"a\"\"b\"\r\nC,0,\"line\nbreak\"\r\n";
    assert_eq!(s.retain_csv(raw).unwrap(), 1);
    assert_eq!(s.reply(r#"@1;s "/amount";I;+"#), "=7");
    assert_eq!(
        s.reply("page @1 1 2"),
        r#"=[{"amount":"-5","name":"Bob","note":"a\"b"},{"amount":"0","name":"C","note":"line\nbreak"}]"#
    );
    assert_eq!(s.reply(r#"["01"];I"#), "!D_INTEGER:0");
    assert_eq!(s.reply(r#"["9223372036854775808"];I"#), "!D_INTEGER:0");
    assert_eq!(
        s.reply(r#"["-9223372036854775808"];I"#),
        "=[-9223372036854775808]"
    );
    assert_eq!(s.reply("page @1 3 1"), "=[]");
    assert_eq!(s.reply("page @1 4 1"), "!D_LIMIT");
    assert_eq!(s.reply("page @1 0 101"), "!D_LIMIT");
    let meta = s.reply("meta @1");
    assert!(meta.starts_with("=[\"array\",3,"));
    for bad in [
        "",
        "a,a\n1,2",
        "a,b\n1",
        "a\n\"broken",
        "a\n\"x\"z",
        "a\nx\ry",
    ] {
        assert!(s.retain_csv(bad).is_err(), "{bad:?}");
    }
    assert_eq!(s.retain_csv("a,b\n1,").unwrap(), 2);
    assert_eq!(s.reply("@2"), r#"=[{"a":"1","b":""}]"#);
}

#[test]
fn file_snapshots_and_pipeline_limits_are_preserved() {
    let mut s = DataSession::new();
    assert!(s.retain_json(&" ".repeat(65_537)).is_err());
    assert!(s.retain_csv(&"x".repeat(65_537)).is_err());
    assert_eq!(s.retain_json("[1,2,3]").unwrap(), 1);
    assert_eq!(
        s.reply(&format!("plan 0 @1{}", ";o".repeat(33))),
        "!D_LIMIT"
    );
    assert_eq!(s.reply("plan 0 @1;+"), "=1");
    assert_eq!(s.reply("pd 1 1"), "=2");
    assert_eq!(s.reply("pr 2"), "=[1,2,3]");
    assert_eq!(s.reply("pa 2 0 +"), "=3");
    assert_eq!(s.reply("pi"), "=[3,1,[2]]");
    assert_eq!(s.reply("pr 3"), "=6");
}
