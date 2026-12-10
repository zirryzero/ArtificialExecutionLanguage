//! Benchmark-only driver: compile actual AXL sources and apply actual agent edits.
use axl::{Profile, edit::EditSession};
use axl_frontend::{Arbol, Exp04, Exp05, Exp07, Frontend, Infix, Limits, agent, graph, packed};
use serde_json::{Value as Json, json};
use std::{env, fs};

fn compile(surface: &str, source: &str) -> axl::VerifiedModule {
    let limits = Limits::default();
    let result = match surface {
        "infija" => Infix.compile(source.as_bytes(), "benchmark", limits),
        "exp04" => Exp04.compile(source.as_bytes(), "benchmark", limits),
        "arbol" => Arbol.compile(source.as_bytes(), "benchmark", limits),
        "exp05" => Exp05.compile(source.as_bytes(), "benchmark", limits),
        "exp07" => Exp07.compile(source.as_bytes(), "benchmark", limits),
        "packed" => packed::compile(source.as_bytes(), limits),
        "graph" => graph::compile(
            source.as_bytes(),
            Limits {
                tokens: 300_000,
                ..limits
            },
        ),
        "indexed" | "positional" => packed::compile_v2(source.as_bytes(), limits),
        _ => panic!("unknown surface"),
    };
    result.unwrap_or_else(|e| panic!("{surface}: {e:?}"))
}

fn check(module: &axl::VerifiedModule, expected: i64) {
    let outcome = module.run(Profile::default());
    assert!(outcome.result.is_ok(), "{outcome:?}");
    assert_eq!(outcome.output, format!("{expected}\n"));
}

fn main() {
    let path = env::args_os().nth(1).expect("fixture path");
    let input: Json = serde_json::from_str(&fs::read_to_string(path).unwrap()).unwrap();
    let mut reports = Vec::new();
    for c in input.as_array().unwrap() {
        let before = c["before"].as_i64().unwrap();
        let after = c["after"].as_i64().unwrap();
        let mut canonical = None;
        let mut changed_canonical = None;
        let mut surfaces = Vec::new();
        let preferred = if c["group"] == "dense" {
            "packed"
        } else {
            "exp05"
        };
        let mut session = None;
        for surface in [
            "exp05",
            "exp07",
            "infija",
            "exp04",
            "arbol",
            "packed",
            "indexed",
            "positional",
            "graph",
        ] {
            let Some(source) = c["sources"][surface].as_str() else {
                continue;
            };
            let module = compile(surface, source);
            let changed = compile(surface, c["changed"][surface].as_str().unwrap());
            check(&module, before);
            check(&changed, after);
            let code = module.canonical_json();
            let edited = changed.canonical_json();
            if let Some(ref baseline) = canonical {
                assert_eq!(&code, baseline);
                assert_eq!(&edited, changed_canonical.as_ref().unwrap());
            } else {
                canonical = Some(code);
                changed_canonical = Some(edited);
            }
            surfaces.push(surface);
            if surface == preferred {
                session = Some(EditSession::new(module));
            }
        }
        let mut session = session.expect("preferred surface");
        let nodes = session.node_count();
        let mut requests = Vec::new();
        let mut replies = Vec::new();
        let profile = Profile::default();
        let root = format!("f {}", c["target"].as_str().unwrap());
        let response = agent::command(&mut session, &root, profile);
        assert_eq!(response["status"], "ok");
        let mut id = response["node"].as_u64().unwrap();
        requests.push(root);
        replies.push(response.to_string());
        for child in c["path"].as_array().unwrap() {
            let request = format!("i {id}");
            let response = agent::command(&mut session, &request, profile);
            assert_eq!(response["status"], "ok");
            id = response["children"][child.as_u64().unwrap() as usize]
                .as_u64()
                .unwrap();
            requests.push(request);
            replies.push(response.to_string());
        }
        let request = format!("i {id}");
        let response = agent::command(&mut session, &request, profile);
        assert_eq!(response["data"], "7777");
        requests.push(request);
        replies.push(response.to_string());
        let edit_request = format!("p 0 {id} 7778");
        let edit_reply = agent::command(&mut session, &edit_request, profile);
        assert_eq!(edit_reply["rev"], "1");
        check(session.module(), after);
        assert_eq!(
            session.module().canonical_json(),
            *changed_canonical.as_ref().unwrap()
        );
        assert_eq!(session.node_count(), nodes);
        // Repeat on the actual original revision, not a synthetic reply.
        session.rollback(1).unwrap();
        check(session.module(), before);
        let target = c["target"].as_str().unwrap();
        let find_request = format!("x find 2 {target} 7777");
        let find_reply = agent::compact::command(&mut session, &find_request, profile);
        assert_eq!(find_reply, format!("={id}"));
        let compact_patch = format!("x p 2 {id} 7778");
        let compact_reply = agent::compact::command(&mut session, &compact_patch, profile);
        assert_eq!(compact_reply, "=\"3\"");
        check(session.module(), after);
        assert_eq!(
            session.module().canonical_json(),
            *changed_canonical.as_ref().unwrap()
        );
        session.rollback(3).unwrap();
        let path = c["path"]
            .as_array()
            .unwrap()
            .iter()
            .map(Json::to_string)
            .collect::<Vec<_>>()
            .join(".");
        let path_request = format!("x at {target} {path}");
        let path_reply = agent::compact::command(&mut session, &path_request, profile);
        assert!(path_reply.starts_with(&format!("=[{id},")));
        let path_patch = format!("x pa 4 {target} {path} 7778");
        let path_patch_reply = agent::compact::command(&mut session, &path_patch, profile);
        assert_eq!(path_patch_reply, "=\"5\"");
        check(session.module(), after);
        assert_eq!(
            session.module().canonical_json(),
            changed_canonical.unwrap()
        );
        assert_eq!(session.node_count(), nodes);
        reports.push(json!({
            "id":c["id"],"nodes":nodes,"surfaces":surfaces,
            "before":before,"after":after,"surface":preferred,
            "inspection_requests":requests,"inspection_replies":replies,
            "edit_request":edit_request,"edit_reply":edit_reply.to_string(),
            "find_exchange":[find_request,find_reply,compact_patch,compact_reply],
            "path_exchange":[path_request,path_reply,path_patch,path_patch_reply],
            "direct_path_exchange":[path_patch,path_patch_reply]
        }));
    }
    println!("{}", json!(reports));
}
