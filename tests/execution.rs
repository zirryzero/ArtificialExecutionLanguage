mod common;
use axl::*;
use common::*;

fn calculate(op: Binary, left: Value, right: Value, ty: Type) -> Outcome {
    let mut f = Function::new("f", ty);
    let a = literal(&mut f, left);
    let b = literal(&mut f, right);
    f.push(ty, Op::Binary(op, a, b));
    eval(f, &[], Profile::default())
}
#[test]
fn checked_integer_boundaries() {
    use Binary::*;
    use Value::Int;
    for (op, a, b, expected) in [
        (Add, i64::MAX, 1, Err("R_OVERFLOW")),
        (Sub, i64::MIN, 1, Err("R_OVERFLOW")),
        (Mul, i64::MAX, 2, Err("R_OVERFLOW")),
        (Div, i64::MIN, -1, Err("R_OVERFLOW")),
        (Div, 5, 0, Err("R_ZERO")),
        (Rem, -1, 0, Err("R_ZERO")),
        (Rem, i64::MIN, -1, Ok(0)),
        (Rem, -7, 3, Ok(-1)),
        (Rem, 7, -3, Ok(1)),
        (Div, -7, 3, Ok(-2)),
        (Div, 7, -3, Ok(-2)),
        (Div, i64::MIN, 1, Ok(i64::MIN)),
        (Mul, -3, -6, Ok(18)),
        (Sub, 7, 2, Ok(5)),
        (Add, i64::MAX, 0, Ok(i64::MAX)),
    ] {
        let result = calculate(op, Int(a), Int(b), Type::Int)
            .result
            .map_err(|d| {
                assert_eq!(d.category, Category::Trap);
                d.code
            });
        assert_eq!(result, expected.map(Int));
    }
    let mut f = Function::new("f", Type::Int);
    let n = int(&mut f, i64::MIN);
    f.push(Type::Int, Op::Unary(Unary::Neg, n));
    assert_eq!(
        eval(f, &[], Profile::default()).result.unwrap_err().code,
        "R_OVERFLOW"
    );
}

#[test]
fn typed_comparisons() {
    use Binary::*;
    use Value::*;
    for (op, a, b, expected) in [
        (Lt, Int(1), Int(2), true),
        (Le, Int(2), Int(2), true),
        (Gt, Int(1), Int(2), false),
        (Ge, Int(2), Int(2), true),
        (Eq, Int(3), Int(3), true),
        (Ne, Bool(true), Bool(false), true),
        (Eq, Str("é".into()), Str("e\u{301}".into()), false),
    ] {
        assert_eq!(
            calculate(op, a, b, Type::Bool).result.unwrap(),
            Bool(expected)
        )
    }
}

#[test]
fn logical_short_circuit_controls_fuel_and_effects() {
    for op in [Binary::And, Binary::Or] {
        for left in [true, false] {
            let mut f = Function::new("f", Type::Bool);
            let a = literal(&mut f, Value::Bool(left));
            let p = print_text(&mut f, "right");
            let r = literal(&mut f, Value::Bool(!left));
            let b = f.push(Type::Bool, Op::Seq(p, r));
            f.push(Type::Bool, Op::Binary(op, a, b));
            let out = eval(f, &[], Profile::default());
            let visits = left == (op == Binary::And);
            assert_eq!(out.output, if visits { "right\n" } else { "" });
            assert_eq!(out.fuel_used, if visits { 6 } else { 2 });
            assert_eq!(out.result.unwrap(), Value::Bool(op == Binary::Or));
        }
    }
}

#[test]
fn lazy_if_skips_traps_and_fuel() {
    let mut f = Function::new("f", Type::Int);
    let c = literal(&mut f, Value::Bool(false));
    let n = int(&mut f, 1);
    let z = int(&mut f, 0);
    let trap = f.push(Type::Int, Op::Binary(Binary::Div, n, z));
    let v = int(&mut f, 42);
    f.push(Type::Int, Op::If(c, trap, v));
    let out = eval(
        f,
        &[],
        Profile {
            fuel: 3,
            ..Default::default()
        },
    );
    assert_eq!(out.result.unwrap(), Value::Int(42));
    assert_eq!(out.fuel_used, 3);
}

#[test]
fn limits_count_root_entry_and_atomic_utf8_lines() {
    let mut f = Function::new("main", Type::Unit);
    print_text(&mut f, "é");
    let m = verify(Program(vec![f])).unwrap();
    for fuel in [0, 1] {
        let out = m.run(Profile {
            fuel,
            ..Default::default()
        });
        assert_eq!(out.fuel_used, fuel);
        assert!(out.output.is_empty());
        assert_eq!(out.result.unwrap_err().code, "R_FUEL")
    }
    let base = Profile {
        fuel: 2,
        output_bytes: 3,
        max_frames: 1,
    };
    let ok = m.run(base);
    assert_eq!(ok.output, "é\n");
    assert_eq!(ok.result.unwrap(), Value::Unit);
    let out = m.run(Profile {
        output_bytes: 2,
        ..base
    });
    assert_eq!(out.output, "");
    let e = out.result.unwrap_err();
    assert_eq!((e.code, e.category), ("R_OUTPUT", Category::Resource));
    let out = m.run(Profile {
        max_frames: 0,
        ..base
    });
    assert_eq!(out.fuel_used, 0);
    assert_eq!(out.result.unwrap_err().code, "R_DEPTH");
}

#[test]
fn trap_preserves_prior_output_and_source() {
    let mut f = Function::new("main", Type::Unit);
    let a = print_text(&mut f, "a");
    let v = int(&mut f, 1);
    let z = int(&mut f, 0);
    let div = f.push(Type::Int, Op::Binary(Binary::Div, v, z));
    f.provenance
        .insert(div, Origin::new("src", "a/b", 0..3).unwrap());
    let b = f.push(Type::Unit, Op::Print(div));
    f.push(Type::Unit, Op::Seq(a, b));
    let out = verify(Program(vec![f])).unwrap().run(Profile::default());
    assert_eq!(out.output, "a\n");
    let e = out.result.unwrap_err();
    assert_eq!(e.code, "R_ZERO");
    assert_eq!(e.origin.unwrap().range(), 0..3);
}

fn sum() -> Function {
    let mut f = Function::new("sum", Type::Int);
    let x = f.parameter("x", Type::Int);
    let y = f.parameter("y", Type::Int);
    let a = f.push(Type::Int, Op::Ref(x));
    let b = f.push(Type::Int, Op::Ref(y));
    f.push(Type::Int, Op::Binary(Binary::Add, a, b));
    f
}
#[test]
fn host_invocation_checks_signature_before_effects() {
    let m = module(sum());
    let profile = Profile::default();
    let id = "sum".into();
    let out = m.invoke(&id, &[Value::Int(-2), Value::Int(5)], profile);
    assert_eq!(out.result.unwrap(), Value::Int(3));
    assert_eq!(out.fuel_used, 3);
    for (name, args, code) in [
        ("sum", vec![], "H_ARITY"),
        ("unknown", vec![], "H_FUNCTION"),
        ("sum", vec![Value::Int(1), Value::Unit], "H_TYPE"),
    ] {
        let out = m.invoke(&name.into(), &args, profile);
        assert_eq!(out.fuel_used, 0);
        assert!(out.output.is_empty());
        let d = out.result.unwrap_err();
        assert_eq!((d.code, d.category), (code, Category::Host));
        if code == "H_TYPE" {
            assert_eq!(d.actual, Some(Type::Unit));
            assert_eq!(d.expected, [Type::Int]);
        }
    }
}
#[test]
fn arguments_evaluated_left_to_right_before_frame_limit() {
    let mut f = Function::new("main", Type::Unit);
    let mut args = vec![];
    for (s, v) in [("first", 4), ("second", 8)] {
        let p = print_text(&mut f, s);
        let n = int(&mut f, v);
        args.push(f.push(Type::Int, Op::Seq(p, n)));
    }
    let call = f.push(Type::Int, Op::Call("sum".into(), args));
    f.push(Type::Unit, Op::Print(call));
    let m = verify(Program(vec![f, sum()])).unwrap();
    let out = m.run(Profile {
        max_frames: 1,
        ..Default::default()
    });
    assert_eq!(out.output, "first\nsecond\n");
    assert_eq!(out.result.unwrap_err().code, "R_DEPTH");
    let out = m.run(Profile::default());
    assert_eq!(out.output, "first\nsecond\n12\n");
    assert_eq!(out, m.run(Profile::default()));
}
fn recurse(name: &str, next: &str, base: bool) -> Function {
    let mut f = Function::new(name, Type::Bool);
    let id = f.parameter("n", Type::Int);
    let n = f.push(Type::Int, Op::Ref(id.clone()));
    let z = int(&mut f, 0);
    let test = f.push(Type::Bool, Op::Binary(Binary::Eq, n, z));
    let v = literal(&mut f, Value::Bool(base));
    let n = f.push(Type::Int, Op::Ref(id));
    let one = int(&mut f, 1);
    let dec = f.push(Type::Int, Op::Binary(Binary::Sub, n, one));
    let call = f.push(Type::Bool, Op::Call(next.into(), vec![dec]));
    f.push(Type::Bool, Op::If(test, v, call));
    f
}
#[test]
fn direct_mutual_and_deep_recursion() {
    let m = verify(Program(vec![
        recurse("odd", "even", false),
        main_fn(),
        recurse("even", "odd", true),
        recurse("direct", "direct", true),
    ]))
    .unwrap();
    for (name, n, v) in [
        ("even", 18, true),
        ("even", 19, false),
        ("odd", 3, true),
        ("direct", 10, true),
    ] {
        let out = m.invoke(&name.into(), &[Value::Int(n)], Profile::default());
        assert_eq!(out.result.unwrap(), Value::Bool(v))
    }
    let profile = Profile {
        max_frames: 20_001,
        fuel: 200_000,
        ..Default::default()
    };
    let out = m.invoke(&"even".into(), &[Value::Int(20_000)], profile);
    assert_eq!(out.result.unwrap(), Value::Bool(true));
    let out = m.invoke(&"direct".into(), &[Value::Int(-1)], Profile::default());
    assert_eq!(out.result.unwrap_err().code, "R_DEPTH");
}

#[test]
fn let_evaluates_initializer_once_and_preserves_value() {
    let mut f = Function::new("main", Type::Unit);
    let p = print_text(&mut f, "init");
    let n = int(&mut f, -3);
    let init = f.push(Type::Int, Op::Seq(p, n));
    let x = f.id.binding("x");
    let a = f.push(Type::Int, Op::Ref(x.clone()));
    let b = f.push(Type::Int, Op::Ref(x.clone()));
    let prod = f.push(Type::Int, Op::Binary(Binary::Mul, a, b));
    let body = f.push(Type::Unit, Op::Print(prod));
    f.push(Type::Unit, Op::Let(x, init, body));
    let m = verify(Program(vec![f])).unwrap();
    let out = m.run(Profile::default());
    assert_eq!(out.output, "init\n9\n");
    assert_eq!(out.fuel_used, 9);
    assert_eq!(out.result.unwrap(), Value::Unit);
}
#[test]
fn host_device_failures_are_structured() {
    struct Broken;
    impl std::io::Write for Broken {
        fn write(&mut self, _: &[u8]) -> std::io::Result<usize> {
            Err(std::io::Error::other("offline"))
        }
        fn flush(&mut self) -> std::io::Result<()> {
            Ok(())
        }
    }
    let mut f = Function::new("main", Type::Unit);
    print_text(&mut f, "x");
    let out = verify(Program(vec![f])).unwrap().run(Profile::default());
    let d = out.write_output(&mut Broken).unwrap_err();
    assert_eq!((d.category, d.code), (Category::Host, "H_WRITE"));
}
