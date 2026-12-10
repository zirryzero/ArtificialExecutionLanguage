use axl::data::{MAX_BYTES, MAX_NODES, MAX_STAGES, execute, reply};
use serde_json::json;

#[test]
fn complete_json_filter_select_sum_workflow() {
    let request = r#"pipe [{"rows":[{"status":"ok","amount":120},{"status":"bad","amount":99},{"status":"ok","amount":80}]},[["get","/rows"],["filter","/status","ok"],["select","/amount"],["sum"],["assert",200]]]"#;
    assert_eq!(execute(request).unwrap(), json!(200));
}

#[test]
fn json_operations_distinguish_missing_from_null_and_preserve_integers() {
    assert_eq!(
        execute(r#"parse ["{\"n\":9223372036854775807}"]"#).unwrap(),
        json!({"n":i64::MAX})
    );
    assert_eq!(
        execute(r#"get [{"a":null},"/a"]"#).unwrap(),
        serde_json::Value::Null
    );
    assert_eq!(
        execute(r#"get [{"a":null},"/b"]"#).unwrap_err().code,
        "D_MISSING"
    );
    assert_eq!(
        execute(r#"set [{"a":[1,2]},"/a/1",9]"#).unwrap(),
        json!({"a":[1,9]})
    );
    assert_eq!(execute(r#"set [1,"",false]"#).unwrap(), json!(false));
    assert_eq!(
        execute(r#"get [{"a/b":{"~key":7}},"/a~1b/~0key"]"#).unwrap(),
        json!(7)
    );
    assert_eq!(
        execute(r#"stringify [{"b":2,"a":1}]"#).unwrap(),
        json!("{\"a\":1,\"b\":2}")
    );
    assert_eq!(
        execute(r#"get [{"x":1},"x"]"#).unwrap_err().code,
        "D_PATH"
    );
    assert_eq!(
        execute(r#"get [{"~2":1},"/~2"]"#).unwrap_err().code,
        "D_PATH"
    );
}

#[test]
fn collection_operations_are_exact_and_bounded() {
    assert_eq!(execute("sum [[-7,3,2]]").unwrap(), json!(-2));
    assert_eq!(execute("sum [[]]").unwrap(), json!(0));
    assert_eq!(execute("sort [[3,-1,2,2]]").unwrap(), json!([-1, 2, 2, 3]));
    assert_eq!(execute("min [[3,-1,2]]").unwrap(), json!(-1));
    assert_eq!(execute("max [[3,-1,2]]").unwrap(), json!(3));
    assert_eq!(execute("count [[3,-1,2]]").unwrap(), json!(3));
    assert_eq!(execute("min [[]]").unwrap_err().code, "D_EMPTY");
    assert_eq!(
        execute("sum [[9223372036854775807,1,-1]]")
            .unwrap_err()
            .code,
        "D_OVERFLOW"
    );
    assert_eq!(execute("sum [[1,true]]").unwrap_err().code, "D_TYPE");
    for request in ["sum [[1.0]]", "sum [[1e0]]", "sum [[9223372036854775808]]"] {
        assert_eq!(execute(request).unwrap_err().code, "D_INTEGER");
    }
    assert_eq!(
        execute(r#"select [[{"x":1},{"y":2}],"/x"]"#)
            .unwrap_err()
            .code,
        "D_MISSING"
    );
}

#[test]
fn text_operations_preserve_unicode_and_empty_fields() {
    assert_eq!(
        execute(r#"split ["a,,ñ,",","]"#).unwrap(),
        json!(["a", "", "ñ", ""])
    );
    assert_eq!(
        execute(r#"join [["a","","ñ",""],"|"]"#).unwrap(),
        json!("a||ñ|")
    );
    assert_eq!(
        execute(r#"replace ["aaaa","aa","x"]"#).unwrap(),
        json!("xx")
    );
    assert_eq!(
        execute(r#"contains ["Hola 🌎","🌎"]"#).unwrap(),
        json!(true)
    );
    assert_eq!(execute(r#"length ["a🌎"]"#).unwrap(), json!(2));
    assert_eq!(
        execute(r#"split ["a",""]"#).unwrap_err().code,
        "D_EMPTY"
    );
    assert_eq!(
        execute(r#"replace ["a","","b"]"#).unwrap_err().code,
        "D_EMPTY"
    );
}

#[test]
fn pipeline_errors_are_localized_and_no_partial_value_is_returned() {
    let bad = reply(r#"pipe [{"a":[2,true]},[["get","/a"],["sum"]]]"#);
    assert_eq!(bad["status"], "error");
    assert_eq!(bad["code"], "D_TYPE");
    assert_eq!(bad["stage"], 1);
    assert!(bad.get("value").is_none());
    assert_eq!(
        execute(r#"pipe [42,[["assert",41]]]"#)
            .unwrap_err()
            .code,
        "D_ASSERT"
    );
    assert_eq!(
        execute(r#"exists [{"a":null},"/a"]"#).unwrap(),
        json!({"a":null})
    );
    assert_eq!(
        execute(r#"pipe [1,[["pipe",[]]]]"#).unwrap_err().code,
        "D_OPERATION"
    );
    assert_eq!(execute("sum []").unwrap_err().code, "D_ARITY");
    assert_eq!(execute("unknown []").unwrap_err().code, "D_OPERATION");
    assert_eq!(execute("sum [").unwrap_err().code, "D_JSON");
}

#[test]
fn limits_reject_amplification_depth_and_stage_count() {
    let long = format!("sum {}", " ".repeat(MAX_BYTES));
    assert_eq!(execute(&long).unwrap_err().code, "D_LIMIT");
    let deep = format!("get {}0{}", "[".repeat(33), "]".repeat(33));
    assert_eq!(execute(&deep).unwrap_err().code, "D_LIMIT");
    let wide = format!("count {}", json!([vec![0; MAX_NODES]]));
    assert_eq!(execute(&wide).unwrap_err().code, "D_LIMIT");
    let stages = vec![json!(["assert", 1]); MAX_STAGES + 1];
    let request = format!("pipe {}", json!([1, stages]));
    assert_eq!(execute(&request).unwrap_err().code, "D_LIMIT");
    let request = format!("replace {}", json!(["a".repeat(1000), "a", "z".repeat(100)]));
    assert_eq!(execute(&request).unwrap_err().code, "D_LIMIT");
    let request = format!("split {}", json!([",".repeat(MAX_NODES), ","]));
    assert_eq!(execute(&request).unwrap_err().code, "D_LIMIT");
}

#[test]
fn compact_and_long_names_are_equivalent() {
    for (short, long, args) in [
        ("get", "json.get", r#"[{"n":3},"/n"]"#),
        ("filter", "list.filter_eq", r#"[[{"n":1},{"n":2}],"/n",2]"#),
        ("sum", "list.sum", "[[1,2,3]]"),
        ("join", "text.join", r#"[["a","b"],"-"]"#),
        ("assert", "assert.eq", "[2,2]"),
    ] {
        assert_eq!(
            execute(&format!("{short} {args}")),
            execute(&format!("{long} {args}"))
        );
    }
}
