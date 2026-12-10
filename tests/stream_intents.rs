use axl::data::{compact::DataSession, stream};
use std::io::Cursor;

#[test]
fn streaming_aggregates_validate_records_and_quotes() {
    let csv = "\u{feff}status,amount,note\r\nok,12,\"a,b\"\r\nno,invalid,\"a\"\"b\"\r\nok,-5,\"line\nbreak\"\r\nok,0,";
    for (query, expected) in [
        (r#"["sum","status","ok","amount"]"#, 7),
        (r#"["min","status","ok","amount"]"#, -5),
        (r#"["max","status","ok","amount"]"#, 12),
        (r#"["count","status","ok"]"#, 3),
        (r#"["sum","status","missing","amount"]"#, 0),
    ] {
        assert_eq!(
            stream::aggregate(Cursor::new(csv), query).unwrap(),
            expected
        );
    }
    for (input, code) in [
        ("a,a\n1,2\n", "D_CSV_HEADER"),
        ("status,amount\nno\n", "D_CSV_WIDTH"),
        ("status,amount\nno,\"broken", "D_CSV"),
        ("status,amount\nok,01\n", "D_INTEGER"),
        (
            "status,amount\nok,9223372036854775807\nok,1\n",
            "D_OVERFLOW",
        ),
    ] {
        let err =
            stream::aggregate(Cursor::new(input), r#"["sum","status","ok","amount"]"#).unwrap_err();
        assert_eq!(err.code, code);
    }
    let oversized = format!("status,amount\nok,{}\n", "x".repeat(65_536));
    assert_eq!(
        stream::aggregate(Cursor::new(oversized), r#"["count","status","ok"]"#)
            .unwrap_err()
            .code,
        "D_LIMIT"
    );
}

#[test]
fn fused_intents_match_pipeline_on_valid_inputs_and_support_plans() {
    let mut s = DataSession::new();
    assert_eq!(s.reply(r#"put [{"status":"ok","amount":120},{"status":"no","amount":99},{"status":"ok","amount":80}]"#), "=1");
    for (fused, pipeline) in [
        (
            r#"@1;S "/status","ok","/amount""#,
            r#"@1;f "/status","ok";s "/amount";+"#,
        ),
        (r#"@1;C "/status","ok""#, r#"@1;f "/status","ok";#"#),
        (
            r#"@1;L "/status","ok","/amount""#,
            r#"@1;f "/status","ok";s "/amount";m"#,
        ),
        (
            r#"@1;H "/status","ok","/amount""#,
            r#"@1;f "/status","ok";s "/amount";M"#,
        ),
    ] {
        assert_eq!(s.reply(fused), s.reply(pipeline));
    }
    assert_eq!(s.reply(r#"plan 0 @1;S "/status","ok","/amount""#), "=1");
    assert_eq!(s.reply("pr 1"), "=200");
    assert_eq!(s.reply(r#"@1;S "/status","absent","/amount""#), "=0");
    assert_eq!(
        s.reply(r#"@1;L "/status","absent","/amount""#),
        "!D_EMPTY:0"
    );
}
