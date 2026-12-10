use axl::{Profile, edit::EditSession};
use axl_frontend::{Exp05, Frontend, Limits, agent, packed};

#[test]
fn ten_measured_packed_programs_match_renamed_exp05() {
    let cases = [
        (
            "arith_weighted_let",
            "f/3=l:d++a b c-+*d2*a3c\np f3 4 5",
            "f(a,b,c)=d=a+b+c;d*2+a*3-c\nprint(f(3,4,5))",
            "28\n",
        ),
        (
            "bool_leap_year",
            "f/1=||&&==%a4 0!=%a100 0==%a400 0\np f2024",
            "f(a)=a%4==0&&a%100!=0||a%400==0\nprint(f(2024))",
            "true\n",
        ),
        (
            "cond_grade_band",
            "f/1=?>=a90\"A\"?>=a80\"B\"?>=a70\"C\"?>=a60\"D\"\"F\"\np f84",
            "f(a)=a>=90?\"A\":a>=80?\"B\":a>=70?\"C\":a>=60?\"D\":\"F\"\nprint(f(84))",
            "B\n",
        ),
        (
            "fn_max3_composed",
            "f/2=?>a b a b\ng/3=f f a b c\np g4 9 7",
            "f(a,b)=a>b?a:b\ng(a,b,c)=f(f(a,b),c)\nprint(g(4,9,7))",
            "9\n",
        ),
        (
            "rec_factorial",
            "f/1=?<=a1 1*a f-a1\np f6",
            "f(a)=a<=1?1:a*f(a-1)\nprint(f(6))",
            "720\n",
        ),
        (
            "rec_mutual_even_odd",
            "f/1=?==a0true g-a1\ng/1=?==a0false f-a1\np f8",
            "f(a)=a==0?true:g(a-1)\ng(a)=a==0?false:f(a-1)\nprint(f(8))",
            "true\n",
        ),
        (
            "str_http_status_label",
            "f/1=?==a200\"ok\"?==a404\"not_found\"?==a500\"error\"\"other\"\np f404",
            "f(a)=a==200?\"ok\":a==404?\"not_found\":a==500?\"error\":\"other\"\nprint(f(404))",
            "not_found\n",
        ),
        (
            "algo_gcd_euclid",
            "f/2=?==b0a f b%a b\np f48 18",
            "f(a,b)=b==0?a:f(b,a%b)\nprint(f(48,18))",
            "6\n",
        ),
        (
            "err_safe_div_sentinel",
            "f/3=?||==b0&&==a-9223372036854775808==b-1c/a b\np f10 0-1",
            "f(a,b,c)=b==0||a==-9223372036854775808&&b==-1?c:a/b\nprint(f(10,0,-1))",
            "-1\n",
        ),
        (
            "mod_signature_add_param",
            "f/2=*a b\ng/2=+f a b f+a1b\np g4 3",
            "f(a,b)=a*b\ng(a,b)=f(a,b)+f(a+1,b)\nprint(g(4,3))",
            "27\n",
        ),
    ];
    for (id, compact, infix, expected) in cases {
        let candidate = packed::compile(compact.as_bytes(), Limits::default())
            .unwrap_or_else(|e| panic!("{id}: {e:?}"));
        let control = Exp05
            .compile(infix.as_bytes(), "renamed", Limits::default())
            .unwrap();
        assert_eq!(candidate.canonical_json(), control.canonical_json(), "{id}");
        let a = candidate.run(Profile::default());
        let b = control.run(Profile::default());
        assert_eq!(a, b, "{id}");
        assert_eq!(a.output, expected, "{id}");
        assert!(a.result.is_ok(), "{id}");
    }
}

#[test]
fn packed_boundaries_and_rejections() {
    for bad in [
        "p",
        "p/12",
        "p/12 0 9",
        "p/12- 0",
        "p truefalse",
        "p @f",
        "p \"broken",
        "f/6=1\np f1 2 3 4 5 6",
        "f/01=a\np f1",
    ] {
        assert!(
            packed::compile(bad.as_bytes(), Limits::default()).is_err(),
            "{bad}"
        );
    }
    let limits = Limits {
        source_bytes: 5,
        ..Limits::default()
    };
    assert!(packed::compile(b"p 1234", limits).is_err());
    let limits = Limits {
        tokens: 1,
        ..Limits::default()
    };
    assert!(packed::compile(b"p 1", limits).is_err());
    let unicode = packed::compile("p \"á😀\"".as_bytes(), Limits::default()).unwrap();
    assert_eq!(unicode.run(Profile::default()).output, "á😀\n");
}

#[test]
fn compact_patch_repair_stale_rejection_and_undo() {
    let module = packed::compile(b"p/12 0", Limits::default()).unwrap();
    let mut s = EditSession::new(module);
    let run = agent::command(&mut s, "r", Profile::default());
    assert_eq!(run["code"], "R_ZERO");
    assert_eq!(run["node"], 2);
    let inspect = agent::command(&mut s, "i 2", Profile::default());
    assert_eq!(inspect["children"][1], 4);
    let change = agent::command(&mut s, "p 0 4 3", Profile::default());
    assert_eq!(change["rev"], "1");
    let run = agent::command(&mut s, "r", Profile::default());
    assert_eq!(run["output"], "4\n");
    let stale = agent::command(&mut s, "p 0 4 2", Profile::default());
    assert_eq!(stale["code"], "E_STALE");
    let invalid = agent::command(&mut s, "p 1 2 ==", Profile::default());
    assert_eq!(invalid["code"], "E_VERIFY");
    assert_eq!(s.revision(), 1);
    let undo = agent::command(&mut s, "u 1", Profile::default());
    assert_eq!(undo["rev"], "2");
    let run = agent::command(&mut s, "r", Profile::default());
    assert_eq!(run["code"], "R_ZERO");
}
