use axl::edit::{EditSession, NodeChange, NodeKind, Patch};
use axl::{FunctionId, Profile, Value};
use axl_frontend::{Arbol, Exp04, Exp05, Exp07, Frontend, Infix, Limits};

#[test]
fn repair_five_surfaces_via_the_same_semantic_edit() {
    let cases: [(&dyn Frontend, &str); 5] = [
        (&Infix, "print(12/0)"),
        (&Exp04, "print(12/0)"),
        (&Exp05, "print(12/0)"),
        (&Exp07, "print / 12 0"),
        (&Arbol, "(print (/ 12 0))"),
    ];
    let mut expected_ir = None;
    let mut expected_ids = None;
    for (frontend, source) in cases {
        let m = frontend
            .compile(source.as_bytes(), "repair", Limits::default())
            .unwrap();
        let mut s = EditSession::new(m);
        let trap = s.module().run(Profile::default()).result.unwrap_err();
        assert_eq!(trap.code, "R_ZERO");
        let div = s.diagnostic_node(&trap).unwrap();
        let node = s.inspect(div).unwrap();
        let right = node.children[1];
        assert!(matches!(
            s.inspect(right).unwrap().kind,
            NodeKind::Literal(Value::Int(0))
        ));
        let root = s.root(&FunctionId::from("main")).unwrap();
        let ids = (root, div, node.children[0], right);
        if let Some(previous) = expected_ids {
            assert_eq!(ids, previous);
        }
        expected_ids = Some(ids);
        s.apply(
            0,
            &[Patch {
                node: right,
                change: NodeChange::Literal(Value::Int(3)),
            }],
        )
        .unwrap();
        let result = s.module().run(Profile::default());
        assert_eq!(result.result.unwrap(), Value::Unit);
        assert_eq!(result.output, "4\n");
        let ir = s.module().canonical_json();
        if let Some(previous) = &expected_ir {
            assert_eq!(&ir, previous);
        }
        expected_ir = Some(ir);
    }
}
