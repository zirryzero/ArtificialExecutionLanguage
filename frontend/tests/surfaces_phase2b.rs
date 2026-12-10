use axl::{Profile, Type, Value};
use axl_frontend::{Exp04, Exp05, Frontend, Infix, Limits, MAX_DEPTH, surface};

fn ok(f: &dyn Frontend, s: &str) -> axl::VerifiedModule {
    f.compile(s.as_bytes(), "test", Limits::default())
        .unwrap_or_else(|e| panic!("{} failed on `{s}`: {e:?}", f.version()))
}

fn err(f: &dyn Frontend, s: &str) -> axl_frontend::Error {
    f.compile(s.as_bytes(), "test", Limits::default())
        .expect_err(&format!("{} unexpectedly accepted `{s}`", f.version()))
}

#[test]
fn surface_registry_exposes_only_approved_revisions() {
    assert_eq!(surface("infija").unwrap().version(), "infija@1");
    assert_eq!(surface("infija@1").unwrap().version(), "infija@1");
    assert_eq!(surface("exp04").unwrap().version(), "exp04@1");
    assert_eq!(surface("exp04@1").unwrap().version(), "exp04@1");
    assert_eq!(surface("exp05").unwrap().version(), "exp05@1");
    assert_eq!(surface("exp05@1").unwrap().version(), "exp05@1");
    assert_eq!(surface("exp07").unwrap().version(), "exp07@1");
    assert_eq!(surface("exp07@1").unwrap().version(), "exp07@1");
    assert_eq!(surface("arbol").unwrap().version(), "arbol@1");
    assert_eq!(surface("arbol@1").unwrap().version(), "arbol@1");
    for unsup in [
        "prefija",
        "prefija@1",
        "posfija",
        "filas",
        "exp08@1",
        "infija@2",
        "exp04@2",
    ] {
        let e = surface(unsup).err().expect("should fail");
        assert_eq!((e.phase, e.code), ("config", "F_SURFACE"), "{unsup}");
    }
}

#[test]
fn prompt_examples_and_cross_surface_canonical_equivalence() {
    let cases = [
        (
            "max(a:int,b:int):int=if(a>b,a,b)\nmain():unit=print(max(4,9))",
            "max(a,b)=if(a>b,a,b)\nprint(max(4,9))",
            "max(a,b)=a>b?a:b\nprint(max(4,9))",
            "9\n",
        ),
        (
            "fact(n:int):int=if(n<=1,1,n*fact(n-1))\nmain():unit=print(fact(5))",
            "fact(n)=if(n<=1,1,n*fact(n-1))\nprint(fact(5))",
            "fact(n)=n<=1?1:n*fact(n-1)\nprint(fact(5))",
            "120\n",
        ),
        (
            "is_even(n:int):bool=if(n==0,true,is_odd(n-1))\nis_odd(n:int):bool=if(n==0,false,is_even(n-1))\nmain():unit=print(is_even(8))",
            "is_even(n)=if(n==0,true,is_odd(n-1))\nis_odd(n)=if(n==0,false,is_even(n-1))\nprint(is_even(8))",
            "is_even(n)=n==0?true:is_odd(n-1)\nis_odd(n)=n==0?false:is_even(n-1)\nprint(is_even(8))",
            "true\n",
        ),
        (
            "emit(x:int):unit=let(y,x*3,seq(print(x),print(y)))\nmain():unit=emit(7)",
            "emit(x)=let(y,x*3,seq(print(x),print(y)))\nemit(7)",
            "emit(x)=y=x*3;print(x);print(y)\nemit(7)",
            "7\n21\n",
        ),
        (
            "f(x:int):int=let(a,x+1,let(b,a*2,b-3))\nmain():unit=print(f(4))",
            "f(x)=let(a,x+1,let(b,a*2,b-3))\nprint(f(4))",
            "f(x)=a=x+1;b=a*2;b-3\nprint(f(4))",
            "7\n",
        ),
        (
            "main():unit=print(f(5))\nf(x:int):int=g(x)+1\ng(y:int):int=y*2",
            "main()=print(f(5))\nf(x)=g(x)+1\ng(y)=y*2",
            "main()=print(f(5))\nf(x)=g(x)+1\ng(y)=y*2",
            "11\n",
        ),
    ];

    for (inf, e4, e5, expected_out) in cases {
        let m_inf = ok(&Infix, inf);
        let m_e4 = ok(&Exp04, e4);
        let m_e5 = ok(&Exp05, e5);
        assert_eq!(m_inf.canonical_json(), m_e4.canonical_json(), "{e4}");
        assert_eq!(m_inf.canonical_json(), m_e5.canonical_json(), "{e5}");
        let o_inf = m_inf.run(Profile::default());
        let o_e4 = m_e4.run(Profile::default());
        let o_e5 = m_e5.run(Profile::default());
        assert_eq!(o_inf, o_e4);
        assert_eq!(o_inf, o_e5);
        assert_eq!(o_inf.output, expected_out);
    }
}

#[test]
fn type_inference_forward_refs_callsite_propagation_and_explicit_annotations() {
    // Call-site propagation for polymorphic-looking identity & equality helpers
    for (surf, src, expected_out) in [
        (&Exp04 as &dyn Frontend, "id(x)=x\nprint(id(42))", "42\n"),
        (&Exp04, "id(x)=x\nprint(id(\"hola\"))", "hola\n"),
        (&Exp04, "id(x)=x\nprint(id(true))", "true\n"),
        (&Exp04, "id(x)=x\nid(unit)", ""),
        (&Exp04, "same(a,b)=a==b\nprint(same(\"a\",\"a\"))", "true\n"),
        (&Exp04, "const1(x)=1\nprint(const1(\"ignored\"))", "1\n"),
        // Multi-hop forward references & mutual recursion where concrete type is in last function
        (
            &Exp04,
            "a(x)=b(x)\nb(y)=c(y)\nc(z)=z+1\nprint(a(9))",
            "10\n",
        ),
        // Explicit annotations resolve otherwise-ambiguous uncalled helpers
        (&Exp04, "id(x:int)=x\nunit", ""),
        (&Exp04, "id(x):str=x\nunit", ""),
        (&Exp04, "const1(x:bool)=1\nunit", ""),
        (&Exp04, "spin(n:int):int=spin(n)\nunit", ""),
        // Reordering mutually recursive functions yields identical canonical IR
        (
            &Exp05,
            "is_odd(n)=n==0?false:is_even(n-1)\nis_even(n)=n==0?true:is_odd(n-1)\nprint(is_even(6))",
            "true\n",
        ),
        // exp05 also accepts full explicit infija signatures and functional forms
        (
            &Exp05,
            "add(a:int,b:int):int=if(a>0,a+b,b)\nmain():unit=print(add(3,4))",
            "7\n",
        ),
        // exp05 compact let/seq on implicit entry line (must NOT be mistaken for function header!)
        (&Exp05, "x=5;print(x*2)", "10\n"),
        (&Exp05, "print(1);print(2);print(3)", "1\n2\n3\n"),
        (&Exp05, "print(true?10:20)", "10\n"),
    ] {
        let m = ok(surf, src);
        let out = m.run(Profile::default());
        assert_eq!(out.output, expected_out, "{src}");
        assert_eq!(out.result.unwrap(), Value::Unit);
    }

    // Reordering mutual recursion yields identical canonical IR across surfaces
    let m1 = ok(
        &Exp05,
        "is_even(n)=n==0?true:is_odd(n-1)\nis_odd(n)=n==0?false:is_even(n-1)\nprint(is_even(6))",
    );
    let m2 = ok(
        &Exp05,
        "is_odd(n)=n==0?false:is_even(n-1)\nis_even(n)=n==0?true:is_odd(n-1)\nprint(is_even(6))",
    );
    assert_eq!(m1.canonical_json(), m2.canonical_json());
}

#[test]
fn ambiguous_types_are_rejected_and_never_guessed() {
    for src in [
        "id(x)=x\nunit",
        "eq(a,b)=a==b\nunit",
        "show(x)=print(x)\nunit",
        "const1(x)=1\nunit",
        "spin(x)=spin(x)\nunit",
        "a(x)=b(x)\nb(y)=a(y)\nunit",
        // Param is constrained by callsite (int), but recursive return type stays unconstrained!
        "a(x)=b(x)\nb(y)=a(y)\nprint(a(1))",
        // Uncalled let-bound helper with unconstrained parameter
        "f(x)=let(y,x,print(y))\nunit",
    ] {
        for f in [&Exp04 as &dyn Frontend, &Exp05 as &dyn Frontend] {
            let e = err(f, src);
            assert_eq!(
                (e.phase, e.code),
                ("type", "T_AMBIGUOUS"),
                "{} `{src}`",
                f.version()
            );
            assert!(
                e.span.is_some(),
                "T_AMBIGUOUS must carry source span for `{src}`"
            );
        }
    }
}

#[test]
fn conflicting_type_and_unit_operand_diagnostics_are_deterministic() {
    let mismatch_cases = [
        // Monomorphic conflict across two call sites
        "id(x)=x\nseq(print(id(1)),print(id(\"s\")))",
        // Explicit annotation conflicts with body
        "f(x:bool)=x+1\nunit",
        "f(x):str=x+1\nunit",
        // Dead branch mismatch still checked
        "f(x)=if(true,1,\"s\")\nprint(f(0))",
        // Call site conflicts with transitive helper constraint
        "g(x)=x+1\nf(x)=g(x)\nprint(f(true))",
        // Implicit / explicit main returning non-unit
        "main()=42",
        "42",
    ];
    for src in mismatch_cases {
        for f in [&Exp04 as &dyn Frontend, &Exp05 as &dyn Frontend] {
            let e = err(f, src);
            assert_eq!(
                (e.phase, e.code),
                ("type", "T_MISMATCH"),
                "{} `{src}`",
                f.version()
            );
            assert!(
                e.expected.is_some() && e.actual.is_some(),
                "missing expected/actual for `{src}`"
            );
        }
    }

    // T_UNIT_OPERAND must fire identically regardless of declaration vs call-site order
    for src in [
        "f(x)=print(x)\nf(unit)",
        "main()=f(unit)\nf(x)=print(x)",
        "f(x)=x==unit\nunit",
        "f(x:unit)=print(x)\nunit",
        "id(x)=x\nprint(id(unit))",
    ] {
        for f in [&Exp04 as &dyn Frontend, &Exp05 as &dyn Frontend] {
            let e = err(f, src);
            assert_eq!(
                (e.phase, e.code),
                ("type", "T_UNIT_OPERAND"),
                "{} `{src}`",
                f.version()
            );
            assert_eq!(e.actual, Some(Type::Unit));
        }
    }

    // Entry constraints
    for src in ["main(x)=unit", "main():int=1", "f(x)=x+1"] {
        let e = err(&Exp04, src);
        assert_eq!((e.phase, e.code), ("resolve", "N_ENTRY"), "{src}");
    }
    let dup_main = err(&Exp04, "main()=unit\nunit");
    assert_eq!(
        (dup_main.phase, dup_main.code),
        ("resolve", "N_DUP_FUNCTION")
    );
}

#[test]
fn surface_isolation_and_malformed_exp05_inputs() {
    // infija@1 and exp04@1 MUST reject exp05-only tokens (`?`, `;`)
    for src in ["print(true?1:2)", "print(1);print(2)"] {
        assert_eq!(err(&Infix, src).code, "L_TOKEN", "infija `{src}`");
        assert_eq!(err(&Exp04, src).code, "L_TOKEN", "exp04 `{src}`");
    }
    // infija@1 MUST still reject unannotated signatures with T_SIGNATURE
    assert_eq!(err(&Infix, "f(x)=x+1\nprint(f(1))").code, "T_SIGNATURE");

    // Malformed exp05 syntax diagnostics
    for (src, phase, code) in [
        ("print(true?1)", "parse", "P_EXPECT"),
        ("print(true?:2)", "parse", "P_EXPR"),
        ("print(?1:2)", "parse", "P_EXPR"),
        ("x=1", "parse", "P_EXPECT"),
        ("x=;1", "parse", "P_EXPR"),
        ("x=1;", "parse", "P_EOF"),
        ("if=1;2", "parse", "P_EXPR"),
        (";print(1)", "parse", "P_EXPR"),
        ("print(1);", "parse", "P_EOF"),
        ("f(x):bogus=x\nunit", "parse", "P_TYPE"),
        ("f(x):int\nunit", "parse", "P_EXPECT"),
        ("x=1;x=2;print(x)", "resolve", "N_DUP_BIND"),
        ("x=x;print(x)", "resolve", "N_BIND"),
        ("f(x,x)=x+1\nprint(f(1,2))", "resolve", "N_DUP_BIND"),
    ] {
        let e = err(&Exp05, src);
        assert_eq!((e.phase, e.code), (phase, code), "exp05 `{src}`");
    }

    // UTF-8 provenance & partial output preserved identically in exp05
    let s = "print(\"é\");print(1/0)";
    let m = ok(&Exp05, s);
    let out = m.run(Profile::default());
    assert_eq!(out.output, "é\n");
    assert_eq!(out.fuel_used, 7);
    let d = out.result.unwrap_err();
    assert_eq!(d.code, "R_ZERO");
    assert_eq!(&s[d.origin.unwrap().range()], "1/0");

    // Resource limits prevent stack overflow on pathological exp05 chains
    let deep_let = "x=1;".repeat(4000) + "print(1)";
    assert_eq!(err(&Exp05, &deep_let).code, "F_DEPTH");
    let deep_tern = "true?1:".repeat(4000) + "0";
    assert_eq!(err(&Exp05, &deep_tern).code, "F_DEPTH");
    let deep_seq = "unit;".repeat(4000) + "unit";
    assert_eq!(err(&Exp05, &deep_seq).code, "F_DEPTH");

    let narrow = Limits {
        depth: MAX_DEPTH,
        ..Limits::default()
    };
    let ok_deep = "(".repeat(MAX_DEPTH - 1) + "unit" + &")".repeat(MAX_DEPTH - 1);
    Exp04.compile(ok_deep.as_bytes(), "t", narrow).unwrap();
    Exp05.compile(ok_deep.as_bytes(), "t", narrow).unwrap();
}

fn next_rng(seed: &mut u32) -> u32 {
    *seed = seed.wrapping_mul(1664525).wrapping_add(1013904223);
    *seed
}

/// Generate a semantically identical expression in `(infija/exp04, exp05)` syntax.
fn gen_dual_expr(seed: &mut u32, depth: u8, var_id: &mut usize) -> (String, String) {
    if depth == 0 || next_rng(seed).is_multiple_of(4) {
        return match next_rng(seed) % 3 {
            0 => ("a".into(), "a".into()),
            1 => ("b".into(), "b".into()),
            _ => {
                let n = ((next_rng(seed) % 15) as i64 - 7).to_string();
                (n.clone(), n)
            }
        };
    }
    match next_rng(seed) % 5 {
        0..=2 => {
            let (l4, l5) = gen_dual_expr(seed, depth - 1, var_id);
            let (r4, r5) = gen_dual_expr(seed, depth - 1, var_id);
            let op = match next_rng(seed) % 3 {
                0 => "+",
                1 => "-",
                _ => "*",
            };
            (format!("({l4}{op}{r4})"), format!("({l5}{op}{r5})"))
        }
        3 => {
            let (c4, c5) = gen_dual_expr(seed, depth - 1, var_id);
            let (t4, t5) = gen_dual_expr(seed, depth - 1, var_id);
            let (e4, e5) = gen_dual_expr(seed, depth - 1, var_id);
            (
                format!("if({c4}>0,{t4},{e4})"),
                format!("({c5}>0?{t5}:{e5})"),
            )
        }
        _ => {
            let v = format!("v{}", *var_id);
            *var_id += 1;
            let (i4, i5) = gen_dual_expr(seed, depth - 1, var_id);
            let (b4, b5) = gen_dual_expr(seed, depth - 1, var_id);
            (
                format!("let({v},{i4},({v}+{b4}))"),
                format!("({v}={i5};({v}+{b5}))"),
            )
        }
    }
}

#[test]
fn seeded_three_surface_differential_and_mutation_properties() {
    let mut seed = 0x2b_5e_ed_u32;
    for _ in 0..256 {
        let mut var_id = 0usize;
        let (e4, e5) = gen_dual_expr(&mut seed, 3, &mut var_id);
        let a = (next_rng(&mut seed) % 11) as i64 - 5;
        let b = (next_rng(&mut seed) % 11) as i64 - 5;

        let s_inf = format!("f(a:int,b:int):int={e4}\nmain():unit=print(f({a},{b}))");
        let s_e4 = format!("f(a,b)={e4}\nprint(f({a},{b}))");
        let s_e5 = format!("f(a,b)={e5}\nprint(f({a},{b}))");

        let m_inf = ok(&Infix, &s_inf);
        let m_e4 = ok(&Exp04, &s_e4);
        let m_e5 = ok(&Exp05, &s_e5);

        assert_eq!(m_inf.canonical_json(), m_e4.canonical_json(), "{s_e4}");
        assert_eq!(m_inf.canonical_json(), m_e5.canonical_json(), "{s_e5}");
        assert_eq!(m_inf.run(Profile::default()), m_e4.run(Profile::default()));
        assert_eq!(m_inf.run(Profile::default()), m_e5.run(Profile::default()));

        // Byte-mutation fuzzing on both Exp04 and Exp05 (must never panic or emit invalid spans)
        for (frontend, text) in [
            (&Exp04 as &dyn Frontend, s_e4),
            (&Exp05 as &dyn Frontend, s_e5),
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
