mod common;
use axl::*;
use common::*;
use serde_json::{Value as Json, json};

#[test]
fn a_lexical_binding_does_not_leak_into_a_sibling() {
    let mut f = Function::new("f", Type::Int);
    let x = f.id.binding("x");
    let init = int(&mut f, 4);
    let body = literal(&mut f, Value::Unit);
    let local = f.push(Type::Unit, Op::Let(x.clone(), init, body));
    let outside = f.push(Type::Int, Op::Ref(x));
    f.push(Type::Int, Op::Seq(local, outside));
    let d = error(f);
    assert_eq!(d.code, "V_REF");
    assert_eq!(d.detail["node"], outside);
}

#[test]
fn foreign_reference_and_duplicate_parameters_are_diagnosed() {
    let mut f = Function::new("f", Type::Int);
    let x = f.parameter("x", Type::Int);
    f.push(Type::Int, Op::Ref(FunctionId::from("g").binding("x")));
    assert_eq!(error(f.clone()).code, "V_REF");
    f.params.push((x, Type::Bool));
    assert_eq!(error(f).code, "V_DUP_BIND");
}

#[test]
fn entry_and_identity_checks() {
    assert_eq!(verify(Program(vec![])).unwrap_err().code, "V_MAIN");
    let mut f = main_fn();
    f.parameter("x", Type::Int);
    assert_eq!(verify(Program(vec![f])).unwrap_err().code, "V_ENTRY");
    let mut f = main_fn();
    f.result = Type::Int;
    assert_eq!(verify(Program(vec![f])).unwrap_err().code, "V_ENTRY");
    assert_eq!(
        verify(Program(vec![main_fn(), main_fn()]))
            .unwrap_err()
            .code,
        "V_DUP_FUNCTION"
    );
    assert_eq!(error(Function::new("", Type::Unit)).code, "V_ID");
}

#[test]
fn malformed_arenas_are_rejected() {
    let mut f = Function::new("f", Type::Unit);
    assert_eq!(error(f.clone()).code, "V_INDEX");
    f.push(Type::Unit, Op::Print(usize::MAX));
    assert_eq!(error(f.clone()).code, "V_INDEX");
    f.nodes[0].op = Op::Seq(0, 0);
    assert_eq!(error(f.clone()).code, "V_REVISIT");
    f.nodes[0].op = Op::Literal(Value::Unit);
    f.push(Type::Unit, Op::Seq(0, 0));
    assert_eq!(error(f.clone()).code, "V_REVISIT");
    f.nodes[1].op = Op::Literal(Value::Unit);
    assert_eq!(error(f.clone()).code, "V_ORPHAN");
    f.nodes.pop();
    f.root = 0;
    f.provenance.insert(8, Origin::new("s", "", 0..0).unwrap());
    assert_eq!(error(f).code, "V_ORIGIN");
}

#[test]
fn bindings_are_qualified_unique_and_lexical() {
    let mut f = Function::new("f", Type::Int);
    let x = f.id.binding("x");
    let r = f.push(Type::Int, Op::Ref(x.clone()));
    let n = int(&mut f, 1);
    f.push(Type::Int, Op::Let(x.clone(), r, n));
    assert_eq!(error(f.clone()).code, "V_REF");
    f.nodes.swap(0, 1); // value now initializes x; reference now occurs in body.
    assert_eq!(
        eval(f.clone(), &[], Profile::default()).result.unwrap(),
        Value::Int(1)
    );
    f.parameter("x", Type::Int);
    assert_eq!(error(f.clone()).code, "V_DUP_BIND");
    f.params[0].0.function = "g".into();
    assert_eq!(error(f).code, "V_BIND_ID");

    let mut f = Function::new("f", Type::Bool);
    let c = literal(&mut f, Value::Bool(false));
    let mut arms = vec![];
    for _ in 0..2 {
        let a = int(&mut f, 0);
        let b = literal(&mut f, Value::Bool(true));
        arms.push(f.push(Type::Bool, Op::Let(f.id.binding("x"), a, b)));
    }
    f.push(Type::Bool, Op::If(c, arms[0], arms[1]));
    assert_eq!(error(f).code, "V_DUP_BIND");
}

#[test]
fn missing_callee_wrong_arguments_and_wrong_result() {
    let mut f = Function::new("f", Type::Int);
    let arg = int(&mut f, 1);
    let call = f.push(Type::Int, Op::Call("absent".into(), vec![arg]));
    assert_eq!(error(f.clone()).code, "V_CALLEE");
    f.nodes[call].op = Op::Call("f".into(), vec![arg]);
    assert_eq!(error(f.clone()).code, "V_ARITY");
    f.parameter("p", Type::Bool);
    assert_eq!(error(f).code, "T_ARGUMENT");

    let mut f = Function::new("f", Type::Bool);
    int(&mut f, 1);
    assert_eq!(error(f).code, "T_RESULT");
}

#[test]
fn validates_every_annotation_and_unselected_branch() {
    let mut f = Function::new("f", Type::Bool);
    let c = literal(&mut f, Value::Bool(false));
    let a = int(&mut f, 4);
    let b = literal(&mut f, Value::Bool(true));
    f.push(Type::Bool, Op::If(c, a, b));
    assert_eq!(error(f.clone()).code, "T_BRANCH");
    f.nodes[a].ty = Type::Bool;
    assert_eq!(error(f.clone()).code, "T_ANNOTATION");
    f.nodes[c].ty = Type::Str;
    assert_eq!(error(f).code, "T_CONDITION");
}

#[test]
fn schema_keeps_exact_source_coordinates_and_typed_context() {
    let mut f = Function::new("f", Type::Int);
    let a = literal(&mut f, Value::Bool(true));
    let b = int(&mut f, 2);
    let source = "étrue";
    assert!(Origin::new("s", source, 1..3).is_none());
    assert!(Origin::new("s", source, 0..99).is_none());
    f.provenance
        .insert(a, Origin::new("s\"\n", source, 2..6).unwrap());
    f.push(Type::Int, Op::Binary(Binary::Add, a, b));
    let d = error(f);
    let doc: Json = serde_json::from_str(&d.to_json().to_string()).unwrap();
    assert_eq!(
        doc,
        json!({"schema":1,"phase":"verify","category":"verification","severity":"error","code":"T_OPERAND","subject":["fn","f"],"span":{"source":"s\"\n","start":2,"end":6},"expected":["int"],"actual":"bool","detail":{"node":0},"message":"Incompatible expression type"})
    );
}

#[test]
fn canonical_form_is_versioned_and_invariant_under_renumbering() {
    let mut f = Function::new("f", Type::Int);
    let x = f.parameter("x", Type::Int);
    let a = f.push(Type::Int, Op::Ref(x.clone()));
    let b = int(&mut f, 2);
    f.push(Type::Int, Op::Binary(Binary::Sub, a, b));
    let one = module(f.clone()).canonical_json();
    f.nodes.swap(0, 1);
    f.nodes[2].op = Op::Binary(Binary::Sub, 1, 0);
    f.provenance
        .insert(0, Origin::new("some", "x", 0..1).unwrap());
    let two = verify(Program(vec![f.clone(), main_fn()]))
        .unwrap()
        .canonical_json();
    assert_eq!(one, two);
    let doc: Json = serde_json::from_str(&one).unwrap();
    assert_eq!(doc["schema"], 1);
    assert_eq!(doc["semantics"], 1);
    assert_eq!(
        doc["functions"][0],
        json!({"id":["fn","f"],"params":[[["bind","f","x"],"int"]],"result":"int","nodes":[["int",["sub"],[1,2]],["int",["ref",["bind","f","x"]],[]],["int",["literal",2],[]]]})
    );
    let mut extra = Function::new("before", Type::Unit);
    literal(&mut extra, Value::Unit);
    let larger = verify(Program(vec![extra, f, main_fn()]))
        .unwrap()
        .canonical_json();
    let larger: Json = serde_json::from_str(&larger).unwrap();
    assert_eq!(doc["functions"][0], larger["functions"][1]);
}

#[test]
fn forbidden_sequence_equality_and_print_types() {
    let mut f = Function::new("f", Type::Int);
    let a = int(&mut f, 1);
    let b = int(&mut f, 2);
    f.push(Type::Int, Op::Seq(a, b));
    assert_eq!(error(f).code, "T_SEQUENCE");
    let mut f = Function::new("f", Type::Bool);
    let a = literal(&mut f, Value::Unit);
    let b = literal(&mut f, Value::Unit);
    f.push(Type::Bool, Op::Binary(Binary::Eq, a, b));
    assert_eq!(error(f).code, "T_OPERAND");
    let mut f = Function::new("f", Type::Unit);
    let a = literal(&mut f, Value::Unit);
    f.push(Type::Unit, Op::Print(a));
    assert_eq!(error(f).code, "T_OPERAND");
}

#[test]
fn deep_ir_verifies_serializes_executes_and_drops_iteratively() {
    let mut f = Function::new("f", Type::Bool);
    let mut n = literal(&mut f, Value::Bool(true));
    for _ in 0..30_000 {
        n = f.push(Type::Bool, Op::Unary(Unary::Not, n));
    }
    let bad = {
        let mut copy = f.clone();
        copy.nodes[0].op = Op::Unary(Unary::Not, n);
        copy
    };
    assert_eq!(error(bad).code, "V_REVISIT");
    let m = module(f);
    assert!(m.canonical_json().len() > 30_000);
    let out = m.invoke(&"f".into(), &[], Profile::default());
    assert_eq!(out.fuel_used, 30_001);
    assert_eq!(out.result.unwrap(), Value::Bool(true));
}
