use axl::edit::{EditSession, NodeChange, NodeKind, Patch};
use axl::{FunctionId, Profile, Value};
use axl_frontend::{Exp05, Frontend, Limits, agent};

fn session(source: &str) -> EditSession {
    EditSession::new(
        Exp05
            .compile(source.as_bytes(), "incremental", Limits::default())
            .unwrap(),
    )
}

fn check(s: &mut EditSession, profile: Profile) -> axl::CacheStats {
    let expected = s.module().run(profile);
    let actual = s.run_incremental(profile);
    assert_eq!(actual.outcome, expected);
    assert_eq!(
        actual.stats.evaluated_nodes + actual.stats.reused_nodes,
        expected.fuel_used
    );
    actual.stats
}

#[test]
fn unaffected_pure_calls_survive_edits_and_rollback() {
    let mut s = session("f(a)=a*2\ng(a)=f(a)+1\nh(a)=a*3\nprint(g(10)+h(10))");
    let profile = Profile::default();
    let cold = check(&mut s, profile);
    assert_eq!(cold.hits, 0);
    let warm = check(&mut s, profile);
    assert_eq!(warm.hits, 2);
    assert!(warm.reused_nodes > 0);
    assert!(warm.evaluated_nodes < cold.evaluated_nodes);

    let root = s.root(&FunctionId::from("f")).unwrap();
    let literal = s.inspect(root).unwrap().children[1];
    assert!(matches!(
        s.inspect(literal).unwrap().kind,
        NodeKind::Literal(Value::Int(2))
    ));
    s.apply(
        0,
        &[Patch {
            node: literal,
            change: NodeChange::Literal(Value::Int(4)),
        }],
    )
    .unwrap();
    let edited = check(&mut s, profile);
    assert_eq!(edited.hits, 1);
    assert_eq!(s.module().run(profile).output, "71\n");
    s.rollback(1).unwrap();
    let restored = check(&mut s, profile);
    assert_eq!(restored.hits, 1);
    assert_eq!(s.module().run(profile).output, "51\n");
}

#[test]
fn resource_limits_and_recursion_match_full_execution() {
    let mut s = session("f(a)=a<=1?1:a*f(a-1)\nprint(f(8))");
    check(&mut s, Profile::default());
    let warm = check(&mut s, Profile::default());
    assert!(warm.reused_nodes > 0);
    for fuel in 0..=100 {
        for max_frames in 0..=10 {
            check(
                &mut s,
                Profile {
                    fuel,
                    max_frames,
                    ..Profile::default()
                },
            );
        }
    }
}

#[test]
fn effects_are_never_cached_and_traps_remain_exact() {
    let mut s = session("f(a)=print(a);a*2\ng(a)=f(a)+1\nh(a)=12/a\nprint(g(4));print(h(0))");
    for _ in 0..3 {
        let stats = check(&mut s, Profile::default());
        assert_eq!(stats.hits, 0);
        let out = s.module().run(Profile::default());
        assert_eq!(out.output, "4\n9\n");
        assert_eq!(out.result.unwrap_err().code, "R_ZERO");
    }
    for output_bytes in 0..=8 {
        check(
            &mut s,
            Profile {
                output_bytes,
                ..Profile::default()
            },
        );
    }
}

#[test]
fn cache_keys_include_arguments_and_entries_are_bounded() {
    let mut s = session("f(a)=a*2\nprint(f(1))");
    let f = FunctionId::from("f");
    for n in 0..300 {
        let args = [Value::Int(n)];
        let expected = s.module().invoke(&f, &args, Profile::default());
        let actual = s.invoke_incremental(&f, &args, Profile::default());
        assert_eq!(actual.outcome, expected);
        assert!(actual.stats.entries <= 256);
        assert_eq!(actual.stats.hits, 0);
    }
    let args = [Value::Int(299)];
    assert_eq!(
        s.invoke_incremental(&f, &args, Profile::default())
            .stats
            .hits,
        1
    );
    s.clear_cache();
    assert_eq!(
        s.invoke_incremental(&f, &args, Profile::default())
            .stats
            .hits,
        0
    );
    let mut strings = session("f(a:str):str=a\nprint(f(\"abc\"))");
    check(&mut strings, Profile::default());
    assert_eq!(check(&mut strings, Profile::default()).hits, 0);
}

#[test]
fn structural_edit_invalidates_dependents_but_not_unaffected_calls() {
    let mut s = session("f(a)=a*2\ng(a)=f(a)+1\nh(a)=a*3\nprint(g(10)+h(10))");
    let profile = Profile::default();
    let root = s.root(&FunctionId::from("f")).unwrap();
    check(&mut s, profile);
    let reply = agent::command(
        &mut s,
        &format!("ins 0 {} + @{} 5", root.0, root.0),
        profile,
    );
    assert_eq!(reply["status"], "ok");
    let stats = check(&mut s, profile);
    assert_eq!(stats.hits, 1);
    assert_eq!(s.module().run(profile).output, "56\n");
    let warm = agent::command(&mut s, "ri", profile);
    assert_eq!(warm["output"], "56\n");
    assert_eq!(warm["cache"]["hits"], "2");
    assert_eq!(agent::command(&mut s, "c", profile)["status"], "ok");
    assert_eq!(agent::command(&mut s, "ri", profile)["cache"]["hits"], "0");
}

#[test]
fn newly_effectful_function_disables_transitive_cache() {
    let mut s = session("f(a)=a*2\ng(a)=f(a)+1\nprint(g(10))");
    let profile = Profile::default();
    check(&mut s, profile);
    let root = s.root(&FunctionId::from("f")).unwrap();
    let reply = agent::command(
        &mut s,
        &format!("ins 0 {} s p 99 @{}", root.0, root.0),
        profile,
    );
    assert_eq!(reply["status"], "ok");
    for _ in 0..2 {
        assert_eq!(check(&mut s, profile).hits, 0);
        assert_eq!(s.module().run(profile).output, "99\n21\n");
    }
}
