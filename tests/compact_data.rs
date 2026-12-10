use axl::data::{self, compact::DataSession};
use serde_json::{Value, json};

#[test]
fn twenty_original_fixtures_match_legacy_and_compact() {
    let fixtures: Value =
        serde_json::from_str(include_str!("../benchmarks/phase5b/cases.json")).unwrap();
    let fixtures = fixtures.as_array().unwrap();
    assert_eq!(fixtures.len(), 20);
    let mut session = DataSession::new();
    for case in fixtures {
        let legacy = case["legacy"].as_str().unwrap();
        let compact = case["compact"].as_str().unwrap();
        assert_eq!(data::execute(legacy).unwrap(), case["expected"], "{case}");
        assert_eq!(
            session.execute(compact).unwrap(),
            case["expected"],
            "{case}"
        );
        assert_eq!(
            session.reply(compact),
            format!("={}", case["expected"]),
            "{case}"
        );
    }
}

#[test]
fn handles_are_immutable_bounded_and_never_reused() {
    let mut s = DataSession::new();
    assert_eq!(s.reply(r#"put {"a":[1,2]}"#), "=1");
    assert_eq!(s.reply(r#"@1;t "/a/1",9"#), r#"={"a":[1,9]}"#);
    assert_eq!(s.reply("@1"), r#"={"a":[1,2]}"#);
    assert_eq!(s.reply(r#"save @1;g "/a";+"#), "=2");
    assert_eq!(s.reply("@2"), "=3");
    assert_eq!(s.reply("save @1;+"), "!D_TYPE:0");
    assert_eq!(s.reply("put true"), "=3");
    assert_eq!(s.reply("drop 1"), "=null");
    assert_eq!(s.reply("@1"), "!D_HANDLE");
    assert_eq!(s.reply("clear"), "=null");
    assert_eq!(s.reply("@2"), "!D_HANDLE");
    assert_eq!(s.reply("put 4"), "=4");
    assert_eq!(s.reply("@04"), "!D_HANDLE");
    assert_eq!(s.reply("@4"), "=4");
    for _ in 1..data::compact::MAX_HANDLES {
        assert!(s.reply("put 0").starts_with('='));
    }
    assert_eq!(s.reply("put 0"), "!D_STORE_LIMIT");
    assert_eq!(s.reply("drop 4"), "=null");
    assert_eq!(s.reply("put 0"), "=36");
}

#[test]
fn storage_byte_budget_is_enforced() {
    let mut s = DataSession::new();
    let request = format!("put {}", json!("x".repeat(60_000)));
    for id in 1..=4 {
        assert_eq!(s.reply(&request), format!("={id}"));
    }
    assert_eq!(s.reply(&request), "!D_STORE_LIMIT");
    assert_eq!(s.reply("drop 1"), "=null");
    assert_eq!(s.reply(&request), "=5");
}

#[test]
fn quoted_delimiters_exact_integers_and_localized_errors() {
    let mut s = DataSession::new();
    assert_eq!(s.reply(r#""a;\"b";x ";";k "-""#), r#"="a-\"b""#);
    assert_eq!(
        s.reply(r#"{"a;b":9223372036854775807};g "/a;b""#),
        "=9223372036854775807"
    );
    assert_eq!(s.reply("[9223372036854775807,1];+"), "!D_OVERFLOW:0");
    assert_eq!(s.reply("[1,true];o;+"), "!D_TYPE:0");
    assert_eq!(s.reply("[1,true];#;a 1"), "!D_ASSERT:1");
    assert_eq!(s.reply("1;unknown"), "!D_OPERATION:0");
    assert_eq!(s.reply("1;g "), "!D_ARITY:0");
    assert_eq!(s.reply("1;g /a"), "!D_JSON:0");
    assert_eq!(s.reply("1;"), "!D_OPERATION:0");
    assert_eq!(s.reply("\"unterminated"), "!D_JSON");
    assert_eq!(s.reply("1.0"), "!D_INTEGER");
    assert_eq!(s.reply(&format!("1{}", ";+".repeat(33))), "!D_LIMIT");
    assert_eq!(s.reply(&" ".repeat(data::MAX_BYTES + 1)), "!D_LIMIT");
    assert_eq!(s.reply("v"), r#"="exp17@1-alpha""#);
}
