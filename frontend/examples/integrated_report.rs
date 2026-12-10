//! Reusable benchmark host, not part of the measured AXL task source.
use axl::{
    FunctionId, Profile, Value, VerifiedModule,
    data::{compact::DataSession, stream},
    edit::EditSession,
};
use axl_frontend::{
    Arbol, Exp04, Exp05, Exp07, Frontend, Infix, Limits, agent, graph, modules::ModuleSet, packed,
    templates,
};
use serde_json::{Value as Json, json};
use std::{
    env,
    fs::{self, File},
    io::BufReader,
    path::Path,
};

fn compile(surface: &str, text: &str) -> VerifiedModule {
    let l = Limits::default();
    match surface {
        "named" | "exp05" => Exp05.compile(text.as_bytes(), "report", l),
        "exp04" => Exp04.compile(text.as_bytes(), "report", l),
        "exp07" => Exp07.compile(text.as_bytes(), "report", l),
        "infija" => Infix.compile(text.as_bytes(), "report", l),
        "arbol" => Arbol.compile(text.as_bytes(), "report", l),
        "indexed" | "positional" => packed::compile_v2(text.as_bytes(), l),
        "graph" => graph::compile(text.as_bytes(), l),
        _ => panic!("unknown surface"),
    }
    .unwrap()
}
fn args(spec: &Json, inputs: &[i64]) -> Vec<Value> {
    spec[2]
        .as_array()
        .unwrap()
        .iter()
        .map(|i| Value::Int(inputs[i.as_u64().unwrap() as usize]))
        .collect()
}
fn value(v: Value) -> i64 {
    if let Value::Int(n) = v {
        n
    } else {
        panic!("not int")
    }
}
fn report(module: &VerifiedModule, wf: &Json, inputs: &[i64], named: bool) -> Json {
    let mut result = serde_json::Map::new();
    for spec in wf["reports"].as_array().unwrap() {
        let n = spec[0].as_str().unwrap();
        let id = FunctionId::from(spec[if named { 0 } else { 1 }].as_str().unwrap());
        let out = module.invoke(&id, &args(spec, inputs), Profile::default());
        result.insert(n.to_owned(), json!(value(out.result.unwrap())));
    }
    let template = templates::Exp19
        .compile(
            wf["template"].to_string().as_bytes(),
            "scenarios",
            Limits::default(),
        )
        .unwrap();
    let scenario = template.run(Profile::default());
    assert!(scenario.result.is_ok());
    result.insert(
        "scenario".into(),
        json!(scenario.output.trim().parse::<i64>().unwrap()),
    );
    let mut ledger: Vec<_> = wf["costs"]
        .as_array()
        .unwrap()
        .iter()
        .map(|k| json!({"kind":"cost","amount":result[k.as_str().unwrap()]}))
        .collect();
    ledger.push(json!({"kind":"income","amount":inputs[0]}));
    let mut d = DataSession::new();
    assert_eq!(d.reply(&format!("put {}", json!(ledger))), "=1");
    let fused = d.execute(wf["intent"].as_str().unwrap()).unwrap();
    assert_eq!(fused, d.execute(wf["pipeline"].as_str().unwrap()).unwrap());
    result.insert("outflow".into(), fused);
    json!({"inputs":inputs,"report":result})
}
fn main() {
    let argv: Vec<_> = env::args_os().skip(1).collect();
    let root = Path::new(&argv[0]);
    let csv = Path::new(&argv[1]);
    let wf: Json =
        serde_json::from_str(&fs::read_to_string(root.join("workflow.json")).unwrap()).unwrap();
    let inputs: Vec<_> = wf["queries"]
        .as_array()
        .unwrap()
        .iter()
        .map(|q| {
            stream::aggregate(BufReader::new(File::open(csv).unwrap()), &q.to_string()).unwrap()
        })
        .collect();
    let mut baseline = None;
    let mut canonical = None;
    let mut source = None;
    let mut graph_source = String::new();
    let surfaces = [
        "exp05",
        "named",
        "exp04",
        "infija",
        "exp07",
        "arbol",
        "indexed",
        "positional",
        "graph",
    ];
    for surface in surfaces {
        let code = fs::read_to_string(root.join(format!("{surface}.axl"))).unwrap();
        let module = compile(surface, &code);
        let result = report(&module, &wf, &inputs, surface == "named");
        if let Some(ref before) = baseline {
            assert_eq!(&result, before);
        } else {
            baseline = Some(result);
        }
        if surface != "named" {
            let ir = module.canonical_json();
            if let Some(ref old) = canonical {
                assert_eq!(&ir, old);
            } else {
                canonical = Some(ir);
            }
        }
        if surface == "graph" {
            graph_source = code;
        }
        if surface == "exp05" {
            source = Some(module);
        }
    }
    let before = baseline.unwrap();
    let p = Profile::default();
    let mut session = EditSession::new(source.unwrap());
    let nodes = session.node_count();
    let spec = wf["reports"]
        .as_array()
        .unwrap()
        .iter()
        .find(|s| s[0] == "net_income")
        .unwrap();
    let net = FunctionId::from(spec[1].as_str().unwrap());
    let net_args = args(spec, &inputs);
    let cold = session.invoke_incremental(&net, &net_args, p);
    let warm = session.invoke_incremental(&net, &net_args, p);
    assert_eq!(cold.outcome, warm.outcome);
    assert!(warm.stats.reused_nodes > 0);
    let target = wf["repair"]["function"].as_str().unwrap();
    let root_id = session.root(&FunctionId::from(target)).unwrap().0;
    let ctx = format!("x ctx 0 {root_id} 2 8");
    let ctx_reply = agent::compact::command(&mut session, &ctx, p);
    assert!(ctx_reply.starts_with('='));
    let find = format!("x find 0 {target} {}", wf["repair"]["old"]);
    let found = agent::compact::command(&mut session, &find, p);
    let id = found.strip_prefix('=').unwrap().parse::<usize>().unwrap();
    let patch = format!("x p 0 {id} {}", wf["repair"]["new"]);
    let patch_reply = agent::compact::command(&mut session, &patch, p);
    assert_eq!(patch_reply, "=\"1\"");
    assert_eq!(session.node_count(), nodes);
    let after = report(session.module(), &wf, &inputs, false);
    assert_ne!(before, after);
    let changed = session.invoke_incremental(&net, &net_args, p);
    assert_eq!(
        value(changed.outcome.result.unwrap()),
        after["report"]["net_income"].as_i64().unwrap()
    );
    // exp22: load graph source as two named units; replace only the first.
    let mut units = ModuleSet::default();
    let lines: Vec<_> = graph_source.lines().collect();
    let first = lines[..16].join("\n");
    let second = lines[16..].join("\n");
    let m = units
        .replace(
            0,
            &[("fees", &first), ("report", &second)],
            Limits::default(),
        )
        .unwrap();
    assert_eq!(report(&m, &wf, &inputs, false), before);
    let updated = first.replace("[\"i\",\"l\",175]", "[\"i\",\"l\",200]");
    assert_ne!(first, updated);
    let m = units
        .replace(1, &[("fees", &updated)], Limits::default())
        .unwrap();
    assert_eq!(report(&m, &wf, &inputs, false), after);
    assert_eq!(m.canonical_json(), session.module().canonical_json());
    let same = units.source("report") == Some(second.as_str());
    assert!(same);
    println!(
        "{}",
        json!({"before":before,"after":after,"surfaces":surfaces,"nodes":nodes,
        "repair":[find,found,patch,patch_reply],"context":[ctx,ctx_reply],
        "cache":{"cold_evaluated":cold.stats.evaluated_nodes,"warm_evaluated":warm.stats.evaluated_nodes,"warm_reused":warm.stats.reused_nodes,"after_evaluated":changed.stats.evaluated_nodes,"after_reused":changed.stats.reused_nodes},
        "module":{"units":2,"revision":units.revision(),"unchanged_unit":same,"replacement_source":updated}})
    );
}
