use axl::{Profile, Type, Value};
use axl_frontend::{Arbol, Exp04, Exp05, Exp07, Frontend, Infix, Limits, MAX_DEPTH};

fn ok(f: &dyn Frontend, s: &str) -> axl::VerifiedModule {
    f.compile(s.as_bytes(), "test", Limits::default())
        .unwrap_or_else(|e| panic!("{} failed on `{s}`: {e:?}", f.version()))
}

fn err(f: &dyn Frontend, s: &str) -> axl_frontend::Error {
    f.compile(s.as_bytes(), "test", Limits::default())
        .expect_err(&format!("{} unexpectedly accepted `{s}`", f.version()))
}

#[test]
fn five_surface_canonical_and_execution_equivalence() {
    let cases = [
        (
            "max(a:int,b:int):int=if(a>b,a,b)\nmain():unit=print(max(4,9))",
            "max(a,b)=if(a>b,a,b)\nprint(max(4,9))",
            "max(a,b)=a>b?a:b\nprint(max(4,9))",
            "max(a,b)=if > a b a b\nprint max 4 9",
            "max(a:int,b:int):int=(if (> a b) a b)\nmain():unit=(print (@max 4 9))",
            "9\n",
        ),
        (
            "is_even(n:int):bool=if(n==0,true,is_odd(n-1))\nis_odd(n:int):bool=if(n==0,false,is_even(n-1))\nmain():unit=print(is_even(8))",
            "is_even(n)=if(n==0,true,is_odd(n-1))\nis_odd(n)=if(n==0,false,is_even(n-1))\nprint(is_even(8))",
            "is_even(n)=n==0?true:is_odd(n-1)\nis_odd(n)=n==0?false:is_even(n-1)\nprint(is_even(8))",
            "is_even(n)=if == n 0 true is_odd - n 1\nis_odd(n)=if == n 0 false is_even - n 1\nprint is_even 8",
            "is_even(n:int):bool=(if (== n 0) true (@is_odd (- n 1)))\nis_odd(n:int):bool=(if (== n 0) false (@is_even (- n 1)))\nmain():unit=(print (@is_even 8))",
            "true\n",
        ),
        (
            "div_trace(a:int,b:int):unit=seq(print(a),print(a/b))\nmain():unit=div_trace(12,3)",
            "div_trace(a,b)=seq(print(a),print(a/b))\ndiv_trace(12,3)",
            "div_trace(a,b)=print(a);print(a/b)\ndiv_trace(12,3)",
            "div_trace(a,b)=seq print a print / a b\ndiv_trace 12 3",
            "div_trace(a:int,b:int):unit=(seq (print a) (print (/ a b)))\nmain():unit=(@div_trace 12 3)",
            "12\n4\n",
        ),
        (
            "f(x:int):int=let(y,x+1,if(y<0,-y,y*2))\nmain():unit=print(f(-5))",
            "f(x)=let(y,x+1,if(y<0,-y,y*2))\nprint(f(-5))",
            "f(x)=y=x+1;y<0?-y:y*2\nprint(f(-5))",
            "f(x)=let:y + x 1 if < y 0 neg y * y 2\nprint f -5",
            "f(x:int):int=(let:y (+ x 1) (if (< y 0) (neg y) (* y 2)))\nmain():unit=(print (@f -5))",
            "4\n",
        ),
    ];

    for (s_inf, s_e4, s_e5, s_e7, s_arb, expected) in cases {
        let m_inf = ok(&Infix, s_inf);
        let m_e4 = ok(&Exp04, s_e4);
        let m_e5 = ok(&Exp05, s_e5);
        let m_e7 = ok(&Exp07, s_e7);
        let m_arb = ok(&Arbol, s_arb);

        let ref_ir = m_inf.canonical_json();
        assert_eq!(m_e4.canonical_json(), ref_ir);
        assert_eq!(m_e5.canonical_json(), ref_ir);
        assert_eq!(m_e7.canonical_json(), ref_ir);
        assert_eq!(m_arb.canonical_json(), ref_ir);

        let ref_out = m_inf.run(Profile::default());
        assert_eq!(ref_out.output, expected);
        assert_eq!(m_e4.run(Profile::default()), ref_out);
        assert_eq!(m_e5.run(Profile::default()), ref_out);
        assert_eq!(m_e7.run(Profile::default()), ref_out);
        assert_eq!(m_arb.run(Profile::default()), ref_out);
    }
}

#[test]
fn exp07_arity_discovery_forward_refs_negative_literals_and_diagnostics() {
    // Forward references, 0-arg call, contiguous negative literal vs binary `-`, shadowing, annotations
    for (src, expected_out) in [
        ("main()=print f 5\nf(x)=+ g x 1\ng(y)=* y 2", "11\n"),
        ("five()=5\nprint + five 7", "12\n"),
        ("print - 1 2", "-1\n"),
        ("print - 10 -3", "13\n"),
        ("print % -9223372036854775808 -1", "0\n"),
        // Local parameter `f` shadows function name `f` cleanly without consuming extra operands
        ("f(x)=+ x 1\ng(f)=+ f 2\nprint g 5", "7\n"),
        // Explicit annotations resolve otherwise-ambiguous uncalled helpers
        ("id(x:int)=x\nunit", ""),
        ("spin(n:int):int=spin n\nunit", ""),
        // Reordered mutually recursive functions produce identical canonical IR
        (
            "is_odd(n)=if == n 0 false is_even - n 1\nis_even(n)=if == n 0 true is_odd - n 1\nprint is_even 6",
            "true\n",
        ),
    ] {
        let out = ok(&Exp07, src).run(Profile::default());
        assert_eq!(out.output, expected_out, "{src}");
        assert_eq!(out.result.unwrap(), Value::Unit);
    }

    // Missing operands (P_EOF) and excessive operands (P_TRAILING)
    for (src, phase, code) in [
        ("print + 1", "parse", "P_EOF"),
        ("print if true 1", "parse", "P_EOF"),
        ("max(a,b)=if > a b a b\nprint max 4", "parse", "P_EOF"),
        ("print let:x 1", "parse", "P_EOF"),
        ("print", "parse", "P_EOF"),
        ("print + 1 2 3", "parse", "P_TRAILING"),
        (
            "max(a,b)=if > a b a b\nprint max 4 9 10",
            "parse",
            "P_TRAILING",
        ),
        ("print 1 2", "parse", "P_TRAILING"),
        ("print (1)", "parse", "P_EXPR"),
        ("print let x 1 x", "parse", "P_EXPECT"),
        ("print let:x x x", "resolve", "N_BIND"),
        ("print let:x 1 let:x 2 x", "resolve", "N_DUP_BIND"),
        ("f(x)=+ x 1\nf(x)=+ x 2\nunit", "resolve", "N_DUP_FUNCTION"),
        ("id(x)=x\nunit", "type", "T_AMBIGUOUS"),
        ("eq(a,b)= == a b\nunit", "type", "T_AMBIGUOUS"),
        ("f(x:bool)=+ x 1\nunit", "type", "T_MISMATCH"),
        ("f(x)=print x\nf unit", "type", "T_UNIT_OPERAND"),
    ] {
        let e = err(&Exp07, src);
        assert_eq!((e.phase, e.code), (phase, code), "exp07 `{src}`");
    }

    // Deep prefix chain resource bound (zero stack overflow)
    let deep_add = "print ".to_owned() + &"+ 1 ".repeat(4000) + "0";
    assert_eq!(err(&Exp07, &deep_add).code, "F_DEPTH");
    let deep_neg = "print ".to_owned() + &"neg ".repeat(4000) + "1";
    assert_eq!(err(&Exp07, &deep_neg).code, "F_DEPTH");
}

#[test]
fn arbol_grammar_semantics_provenance_and_malformed_inputs() {
    // Implicit entry, optional inferred signatures, contiguous negative vs binary `-`, lazy short-circuit
    for (src, expected_out, expected_fuel) in [
        ("(print (+ 2 (* 3 4)))", "14\n", 6),
        ("(print (- 1 2))", "-1\n", 4),
        ("(print (- 10 -3))", "13\n", 4),
        ("(print (if true 7 (/ 1 0)))", "7\n", 4),
        ("(print (&& false (== (/ 1 0) 0)))", "false\n", 3),
        ("max(a,b)=(if (> a b) a b)\n(print (@max 4 9))", "9\n", 9),
    ] {
        let out = ok(&Arbol, src).run(Profile::default());
        assert_eq!(out.output, expected_out, "{src}");
        assert_eq!(out.fuel_used, expected_fuel, "{src}");
        assert_eq!(out.result.unwrap(), Value::Unit);
    }

    // UTF-8 trap provenance & partial output preserved
    let s = "(seq (print \"é\") (print (/ 1 0)))";
    let out = ok(&Arbol, s).run(Profile::default());
    assert_eq!(out.output, "é\n");
    assert_eq!(out.fuel_used, 7);
    let d = out.result.unwrap_err();
    assert_eq!(d.code, "R_ZERO");
    assert_eq!(&s[d.origin.unwrap().range()], "(/ 1 0)");

    // `@` MUST still be rejected as L_TOKEN in the other four surfaces
    for f in [
        &Infix as &dyn Frontend,
        &Exp04 as &dyn Frontend,
        &Exp05 as &dyn Frontend,
        &Exp07 as &dyn Frontend,
    ] {
        assert_eq!(err(f, "print(@x)").code, "L_TOKEN", "{}", f.version());
    }

    // Malformed tree inputs & arity/type diagnostics
    for (src, phase, code) in [
        ("()", "parse", "P_EXPR"),
        ("(print (+ 1 2)", "parse", "P_EXPECT"),
        ("(print (+ 1))", "parse", "P_ARITY"),
        ("(print (+ 1 2 3))", "parse", "P_ARITY"),
        ("(print (if true 1))", "parse", "P_ARITY"),
        ("(print)", "parse", "P_ARITY"),
        (
            "max(a:int,b:int):int=(if (> a b) a b)\n(print (max 1 2))",
            "parse",
            "P_EXPR",
        ),
        (
            "max(a:int,b:int):int=(if (> a b) a b)\n(print (@max 1))",
            "resolve",
            "N_ARITY",
        ),
        ("(print (@nope 1))", "resolve", "N_CALLEE"),
        ("(print (let:x x x))", "resolve", "N_BIND"),
        ("(print (let:x 1 (let:x 2 x)))", "resolve", "N_DUP_BIND"),
        ("id(x)=x\nunit", "type", "T_AMBIGUOUS"),
        ("(print (== unit unit))", "type", "T_UNIT_OPERAND"),
    ] {
        let e = err(&Arbol, src);
        assert_eq!((e.phase, e.code), (phase, code), "arbol `{src}`");
    }

    let e_unit = err(&Arbol, "(print unit)");
    assert_eq!(e_unit.code, "T_UNIT_OPERAND");
    assert_eq!(e_unit.actual, Some(Type::Unit));

    // Deep S-expression nesting bounded by F_DEPTH
    let deep_tree = "(print ".to_owned() + &"(neg ".repeat(4000) + "1" + &")".repeat(4001);
    assert_eq!(err(&Arbol, &deep_tree).code, "F_DEPTH");

    let narrow = Limits {
        depth: MAX_DEPTH,
        ..Limits::default()
    };
    let ok_tree = "(neg ".repeat(MAX_DEPTH - 2) + "1" + &")".repeat(MAX_DEPTH - 2);
    let ok_prog = format!("(print {ok_tree})");
    Arbol.compile(ok_prog.as_bytes(), "t", narrow).unwrap();
}

fn next_rng(seed: &mut u32) -> u32 {
    *seed = seed.wrapping_mul(1664525).wrapping_add(1013904223);
    *seed
}

struct MultiExpr {
    inf: String,
    e5: String,
    e7: String,
    arb: String,
}

/// Generate a semantically identical expression rendered across all 5 surfaces simultaneously.
fn gen_five_surface_expr(seed: &mut u32, depth: u8, var_id: &mut usize) -> MultiExpr {
    if depth == 0 || next_rng(seed).is_multiple_of(4) {
        let atom = match next_rng(seed) % 3 {
            0 => "a".to_string(),
            1 => "b".to_string(),
            _ => ((next_rng(seed) % 15) as i64 - 7).to_string(),
        };
        return MultiExpr {
            inf: atom.clone(),
            e5: atom.clone(),
            e7: atom.clone(),
            arb: atom,
        };
    }
    match next_rng(seed) % 6 {
        0..=2 => {
            let l = gen_five_surface_expr(seed, depth - 1, var_id);
            let r = gen_five_surface_expr(seed, depth - 1, var_id);
            let op = match next_rng(seed) % 3 {
                0 => "+",
                1 => "-",
                _ => "*",
            };
            MultiExpr {
                inf: format!("({}{op}{})", l.inf, r.inf),
                e5: format!("({}{op}{})", l.e5, r.e5),
                e7: format!("{op} {} {}", l.e7, r.e7),
                arb: format!("({op} {} {})", l.arb, r.arb),
            }
        }
        3 => {
            let x = gen_five_surface_expr(seed, depth - 1, var_id);
            MultiExpr {
                inf: format!("(-({}))", x.inf),
                e5: format!("(-({}))", x.e5),
                e7: format!("neg {}", x.e7),
                arb: format!("(neg {})", x.arb),
            }
        }
        4 => {
            let c = gen_five_surface_expr(seed, depth - 1, var_id);
            let t = gen_five_surface_expr(seed, depth - 1, var_id);
            let e = gen_five_surface_expr(seed, depth - 1, var_id);
            MultiExpr {
                inf: format!("if({}>0,{},{})", c.inf, t.inf, e.inf),
                e5: format!("({}>0?{}:{})", c.e5, t.e5, e.e5),
                e7: format!("if > {} 0 {} {}", c.e7, t.e7, e.e7),
                arb: format!("(if (> {} 0) {} {})", c.arb, t.arb, e.arb),
            }
        }
        _ => {
            let v = format!("v{}", *var_id);
            *var_id += 1;
            let i = gen_five_surface_expr(seed, depth - 1, var_id);
            let b = gen_five_surface_expr(seed, depth - 1, var_id);
            MultiExpr {
                inf: format!("let({v},{},({v}+{}))", i.inf, b.inf),
                e5: format!("({v}={};({v}+{}))", i.e5, b.e5),
                e7: format!("let:{v} {} + {v} {}", i.e7, b.e7),
                arb: format!("(let:{v} {} (+ {v} {}))", i.arb, b.arb),
            }
        }
    }
}

#[test]
fn seeded_five_surface_differential_and_mutation_properties() {
    let mut seed = 0x2c_5e_ed_u32;
    for _ in 0..256 {
        let mut var_id = 0usize;
        let ex = gen_five_surface_expr(&mut seed, 3, &mut var_id);
        let a = (next_rng(&mut seed) % 11) as i64 - 5;
        let b = (next_rng(&mut seed) % 11) as i64 - 5;

        let s_inf = format!(
            "f(a:int,b:int):int={}\nmain():unit=print(f({a},{b}))",
            ex.inf
        );
        let s_e4 = format!("f(a,b)={}\nprint(f({a},{b}))", ex.inf);
        let s_e5 = format!("f(a,b)={}\nprint(f({a},{b}))", ex.e5);
        let s_e7 = format!("f(a,b)={}\nprint f {a} {b}", ex.e7);
        let s_arb = format!(
            "f(a:int,b:int):int={}\nmain():unit=(print (@f {a} {b}))",
            ex.arb
        );

        let m_inf = ok(&Infix, &s_inf);
        let m_e4 = ok(&Exp04, &s_e4);
        let m_e5 = ok(&Exp05, &s_e5);
        let m_e7 = ok(&Exp07, &s_e7);
        let m_arb = ok(&Arbol, &s_arb);

        let ref_ir = m_inf.canonical_json();
        assert_eq!(m_e4.canonical_json(), ref_ir, "{s_e4}");
        assert_eq!(m_e5.canonical_json(), ref_ir, "{s_e5}");
        assert_eq!(m_e7.canonical_json(), ref_ir, "{s_e7}");
        assert_eq!(m_arb.canonical_json(), ref_ir, "{s_arb}");

        let ref_out = m_inf.run(Profile::default());
        assert_eq!(m_e4.run(Profile::default()), ref_out);
        assert_eq!(m_e5.run(Profile::default()), ref_out);
        assert_eq!(m_e7.run(Profile::default()), ref_out);
        assert_eq!(m_arb.run(Profile::default()), ref_out);

        // Byte-mutation fuzzing on Exp07 and Arbol (zero panics, bounded execution, valid spans)
        for (frontend, text) in [
            (&Exp07 as &dyn Frontend, s_e7),
            (&Arbol as &dyn Frontend, s_arb),
        ] {
            let mut bytes = text.into_bytes();
            let pos = next_rng(&mut seed) as usize % bytes.len();
            bytes[pos] = (next_rng(&mut seed) >> 24) as u8;
            match frontend.compile(&bytes, "fuzz", Limits::default()) {
                Ok(m) => {
                    let _ = m.run(Profile {
                        fuel: 256,
                        ..Default::default()
                    });
                }
                Err(d) => {
                    if let Some(span) = d.span {
                        assert!(span.start <= span.end && span.end <= bytes.len());
                    }
                }
            }
        }
    }
}
