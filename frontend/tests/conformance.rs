use axl::{Binary, Function, Op, Profile, Program, Type, Value, verify};
use axl_frontend::{Frontend, Infix, Limits, MAX_DEPTH, Span, wire};
fn compile(s: &str) -> axl::VerifiedModule {
    Infix
        .compile(s.as_bytes(), "test", Limits::default())
        .unwrap()
}
fn bad(s: &[u8], l: Limits) -> axl_frontend::Error {
    Infix.compile(s, "test", l).unwrap_err()
}
#[test]
fn normalization_matches_independent_core_tree_and_cost() {
    let mut helper = Function::new("twice", Type::Int);
    let id = helper.parameter("x", Type::Int);
    let x = helper.push(Type::Int, Op::Ref(id));
    let two = helper.push(Type::Int, Op::Literal(Value::Int(2)));
    helper.push(Type::Int, Op::Binary(Binary::Mul, x, two));
    let mut main = Function::new("main", Type::Unit);
    let n = main.push(Type::Int, Op::Literal(Value::Int(-3)));
    let c = main.push(Type::Int, Op::Call("twice".into(), vec![n]));
    main.push(Type::Unit, Op::Print(c));
    let reference = verify(Program(vec![main, helper])).unwrap();
    for s in [
        "main():unit=print(twice(-3))\ntwice(x:int):int=x*2",
        "twice(x:int):int= (x*2)\r\nprint(twice(-3))\r\n",
    ] {
        let actual = compile(s);
        assert_eq!(actual.canonical_json(), reference.canonical_json());
        let out = actual.run(Profile::default());
        assert_eq!(out, reference.run(Profile::default()));
        assert_eq!(out.output, "-6\n");
        assert_eq!(out.fuel_used, 6);
    }
}
#[test]
fn operator_association_and_lazy_effects() {
    for (s, expected, fuel) in [
        ("print(32/4/2-1)", "3\n", 8),
        ("print(2+3*4)", "14\n", 6),
        ("print(!false||false&&true)", "true\n", 4),
        ("print(if(true,7,1/0))", "7\n", 4),
        ("print(false&&1/0==0)", "false\n", 3),
        ("seq(print(\"é\"),print(-7%3))", "é\n-1\n", 7),
        ("print(-9223372036854775808%-1)", "0\n", 4),
    ] {
        let out = compile(s).run(Profile::default());
        assert_eq!(out.output, expected, "{s}");
        assert_eq!(out.fuel_used, fuel, "{s}");
        assert_eq!(out.result.unwrap(), Value::Unit);
    }
}
#[test]
fn mutations_have_structured_reproducible_diagnostics() {
    for (s, phase, code) in [
        ("print(@)", "lex", "L_TOKEN"),
        ("print(\"\\z\")", "lex", "L_ESCAPE"),
        ("print(\"abc)", "lex", "L_STRING"),
        ("print(007)", "lex", "L_INTEGER"),
        ("print(1", "parse", "P_EXPECT"),
        ("print(1)extra", "parse", "P_TRAILING"),
        ("f(x)=x\nunit", "type", "T_SIGNATURE"),
        ("f():str=true\nunit", "type", "T_MISMATCH"),
        ("print(9223372036854775808)", "type", "T_LITERAL_RANGE"),
        ("print(-9223372036854775809)", "type", "T_LITERAL_RANGE"),
        ("print(nope())", "resolve", "N_CALLEE"),
        ("print(let(x,x,x))", "resolve", "N_BIND"),
        ("f(x:int):int=let(x,2,x)\nunit", "resolve", "N_DUP_BIND"),
        ("main():unit=unit\nunit", "resolve", "N_DUP_FUNCTION"),
        ("unit\nunit", "parse", "P_ENTRY_ORDER"),
        ("main(x:int):unit=unit", "resolve", "N_ENTRY"),
        ("f():int=4", "resolve", "N_ENTRY"),
        ("f():int=4\nprint(f(1))", "resolve", "N_ARITY"),
        ("if(true,unit,print(1+false))", "type", "T_MISMATCH"),
    ] {
        let e = bad(s.as_bytes(), Limits::default());
        assert_eq!((e.phase, e.code), (phase, code), "{s}");
    }
    let e = bad(b"print(1", Limits::default());
    assert_eq!(e.expected_token, Some(")"));
    let invalid = bad(&[b' ', 0xf0, 0x9f], Limits::default());
    assert_eq!(invalid.code, "L_UTF8");
    assert_eq!(invalid.span, Some(Span { start: 1, end: 3 }));
}
#[test]
fn effects_fuel_and_utf8_trap_provenance() {
    let s = "seq(print(\"é\"),print(1/0))";
    let m = compile(s);
    let full = m.run(Profile::default());
    assert_eq!(full.output, "é\n");
    assert_eq!(full.fuel_used, 7);
    let d = full.result.unwrap_err();
    assert_eq!(d.code, "R_ZERO");
    let origin = d.origin.unwrap();
    assert_eq!(&s[origin.range()], "1/0");
    assert_eq!(origin.source(), "test");
    let cut = m.run(Profile {
        fuel: 3,
        ..Default::default()
    });
    assert_eq!(cut.output, "é\n");
    assert_eq!(cut.result.unwrap_err().code, "R_FUEL");
    let m = compile("f(a:unit,b:unit):unit=unit\nf(print(1),print(2))");
    let out = m.run(Profile {
        max_frames: 1,
        ..Default::default()
    });
    assert_eq!(out.output, "1\n2\n");
    assert_eq!(out.result.unwrap_err().code, "R_DEPTH");
}
#[test]
fn frontend_allocation_and_recursion_limits() {
    let l = Limits::default();
    for (s, limit, code) in [
        (
            "unit",
            Limits {
                source_bytes: 3,
                ..l
            },
            "F_SOURCE_BYTES",
        ),
        ("print(2)", Limits { tokens: 3, ..l }, "F_TOKENS"),
        (
            "f():unit=unit\nunit",
            Limits { functions: 1, ..l },
            "F_FUNCTIONS",
        ),
        (
            "f(x:int):int=x\nunit",
            Limits { parameters: 0, ..l },
            "F_PARAMETERS",
        ),
        ("print(2+3)", Limits { nodes: 3, ..l }, "F_NODES"),
        (
            "print(\"é\")",
            Limits {
                string_bytes: 1,
                ..l
            },
            "F_STRING_BYTES",
        ),
        ("((((unit))))", Limits { depth: 4, ..l }, "F_DEPTH"),
        (
            "unit",
            Limits {
                depth: MAX_DEPTH + 1,
                ..l
            },
            "F_LIMIT_CONFIG",
        ),
        (
            "unit",
            Limits {
                diagnostic_bytes: 127,
                ..l
            },
            "F_LIMIT_CONFIG",
        ),
    ] {
        assert_eq!(bad(s.as_bytes(), limit).code, code, "{s}")
    }
    let exact = Limits {
        source_bytes: 11,
        tokens: 4,
        depth: 2,
        functions: 1,
        parameters: 0,
        nodes: 2,
        string_bytes: 2,
        diagnostic_bytes: 128,
    };
    Infix
        .compile("print(\"é\")".as_bytes(), "t", exact)
        .unwrap();
    let deep = "(".repeat(12000) + "unit" + &")".repeat(12000);
    assert_eq!(bad(deep.as_bytes(), l).code, "F_DEPTH");
    let left = "print(".to_owned() + &"1+".repeat(4000) + "1)";
    assert_eq!(bad(left.as_bytes(), l).code, "F_DEPTH");
    let widest = "x".repeat(257);
    assert_eq!(bad(widest.as_bytes(), l).code, "F_ID_BYTES");
    let narrow = Limits {
        depth: MAX_DEPTH,
        ..l
    };
    let nested = "(".repeat(MAX_DEPTH - 1) + "unit" + &")".repeat(MAX_DEPTH - 1);
    Infix.compile(nested.as_bytes(), "t", narrow).unwrap();
}
#[test]
fn exact_json_argument_boundary() {
    for n in [i64::MIN, -9007199254740993, 0, 9007199254740993, i64::MAX] {
        for raw in [format!("[{n}]"), format!(r#"[{{"int":"{n}"}}]"#)] {
            assert_eq!(wire::arguments(&raw, 1).unwrap(), [Value::Int(n)]);
        }
    }
    for x in [
        "[1.5]",
        "[1e0]",
        "[18446744073709551615]",
        r#"[{"int":"01"}]"#,
        "[[]]",
        "{}",
    ] {
        assert!(wire::arguments(x, 2).is_err(), "{x}")
    }
    assert!(wire::arguments("[1,2]", 1).is_err());
}

fn next(seed: &mut u32) -> u32 {
    *seed = seed.wrapping_mul(1664525).wrapping_add(1013904223);
    *seed
}
fn generate(f: &mut Function, seed: &mut u32, depth: u8) -> (String, usize) {
    if depth == 0 || next(seed).is_multiple_of(3) {
        let n = (next(seed) % 17) as i64 - 8;
        return (n.to_string(), f.push(Type::Int, Op::Literal(Value::Int(n))));
    }
    let (left, a) = generate(f, seed, depth - 1);
    let (right, b) = generate(f, seed, depth - 1);
    let (symbol, op) = match next(seed) % 3 {
        0 => ("+", Binary::Add),
        1 => ("-", Binary::Sub),
        _ => ("*", Binary::Mul),
    };
    (
        format!("({left}{symbol}{right})"),
        f.push(Type::Int, Op::Binary(op, a, b)),
    )
}
#[test]
fn seeded_tree_and_mutation_properties() {
    let mut seed = 0x2a_cafe;
    for _ in 0..256 {
        let mut f = Function::new("main", Type::Unit);
        let (expr, n) = generate(&mut f, &mut seed, 4);
        f.push(Type::Unit, Op::Print(n));
        let model = verify(Program(vec![f])).unwrap();
        let text = format!("print({expr})");
        let m = compile(&text);
        assert_eq!(m.canonical_json(), model.canonical_json());
        assert_eq!(m.run(Profile::default()), model.run(Profile::default()));
        let mut bytes = text.into_bytes();
        let i = next(&mut seed) as usize % bytes.len();
        bytes[i] = (next(&mut seed) >> 24) as u8;
        match Infix.compile(&bytes, "fuzz", Limits::default()) {
            Ok(m) => {
                m.run(Profile {
                    fuel: 256,
                    ..Default::default()
                });
            }
            Err(d) => {
                if let Some(span) = d.span {
                    assert!(span.start <= span.end && span.end <= bytes.len())
                }
            }
        }
    }
}
