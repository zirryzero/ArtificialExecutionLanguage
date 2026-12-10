use axl::edit::{EditError, EditNodeId, EditSession, Fragment, FragmentNode, NodeKind};
use axl::{Binary, Function, FunctionId, Node, Op, Profile, Program, Type, Value, verify};

fn fixture() -> EditSession {
    let mut main = Function::new("main", Type::Unit);
    let a = main.push(Type::Int, Op::Literal(Value::Int(12)));
    let b = main.push(Type::Int, Op::Literal(Value::Int(3)));
    let div = main.push(Type::Int, Op::Binary(Binary::Div, a, b));
    main.push(Type::Unit, Op::Print(div));
    EditSession::new(verify(Program(vec![main])).unwrap())
}

fn keep(id: usize) -> FragmentNode {
    FragmentNode::Keep(EditNodeId(id))
}

fn fresh(ty: Type, op: Op) -> FragmentNode {
    FragmentNode::Fresh(Node { ty, op })
}

fn wrap(id: usize) -> Fragment {
    Fragment {
        nodes: vec![
            keep(id),
            fresh(Type::Int, Op::Literal(Value::Int(2))),
            fresh(Type::Int, Op::Binary(Binary::Mul, 0, 1)),
        ],
        root: 2,
    }
}

#[test]
fn wrap_promote_rollback_and_never_reuse_retired_ids() {
    let mut s = fixture();
    let original = s.module().canonical_json();
    let (_, root) = s.replace_subtree(0, EditNodeId(2), &wrap(2)).unwrap();
    assert_eq!(root, EditNodeId(5));
    assert_eq!(s.node_count(), 6);
    assert_eq!(s.module().run(Profile::default()).output, "8\n");
    assert_eq!(
        s.inspect(root).unwrap().children,
        vec![EditNodeId(2), EditNodeId(6)]
    );
    let deps = s.dependencies(EditNodeId(3)).unwrap();
    assert_eq!(deps.ancestors, vec![EditNodeId(2), root, EditNodeId(1)]);
    assert!(deps.callers.is_empty());
    let promote = Fragment {
        nodes: vec![keep(2)],
        root: 0,
    };
    s.replace_subtree(1, root, &promote).unwrap();
    assert_eq!(s.module().canonical_json(), original);
    assert!(s.inspect(root).is_none());
    assert!(s.inspect(EditNodeId(6)).is_none());
    assert_eq!(s.rollback(2).unwrap(), 3);
    assert_eq!(s.module().run(Profile::default()).output, "8\n");
    assert!(s.inspect(root).is_some());
    let (_, next) = s.replace_subtree(3, root, &wrap(5)).unwrap();
    assert_eq!(next, EditNodeId(7));
    assert_eq!(s.rollback(4).unwrap(), 5);
    assert!(s.inspect(next).is_none());
    let (_, newest) = s.replace_subtree(5, root, &wrap(5)).unwrap();
    assert_eq!(newest, EditNodeId(9));
}

#[test]
fn reject_malformed_fragment_and_outside_reuse_atomically() {
    let mut s = fixture();
    let before = s.module().canonical_json();
    let candidates = [
        Fragment {
            nodes: vec![fresh(Type::Int, Op::Binary(Binary::Add, 0, 0))],
            root: 0,
        },
        Fragment {
            nodes: vec![
                keep(3),
                keep(3),
                fresh(Type::Int, Op::Binary(Binary::Add, 0, 1)),
            ],
            root: 2,
        },
        Fragment {
            nodes: vec![
                keep(2),
                keep(3),
                fresh(Type::Int, Op::Binary(Binary::Add, 0, 1)),
            ],
            root: 2,
        },
        Fragment {
            nodes: vec![keep(1)],
            root: 0,
        },
        Fragment {
            nodes: vec![keep(3), keep(4)],
            root: 0,
        },
        Fragment {
            nodes: vec![fresh(Type::Bool, Op::Literal(Value::Bool(true)))],
            root: 0,
        },
        Fragment {
            nodes: vec![fresh(Type::Int, Op::Literal(Value::Bool(true)))],
            root: 0,
        },
    ];
    for fragment in candidates {
        assert!(s.replace_subtree(0, EditNodeId(2), &fragment).is_err());
        assert_eq!(s.revision(), 0);
        assert_eq!(s.module().canonical_json(), before);
        assert_eq!(s.node_count(), 4);
        assert!(s.inspect(EditNodeId(5)).is_none());
    }
    let (_, root) = s.replace_subtree(0, EditNodeId(2), &wrap(2)).unwrap();
    assert_eq!(root, EditNodeId(5));
    assert!(matches!(
        s.replace_subtree(0, root, &wrap(5)),
        Err(EditError::StaleRevision { .. })
    ));
    assert!(matches!(
        s.inspect(EditNodeId(3)).unwrap().kind,
        NodeKind::Literal(Value::Int(12))
    ));
}

#[test]
fn root_replacement_and_caller_dependencies() {
    let mut f = Function::new("f", Type::Int);
    f.push(Type::Int, Op::Literal(Value::Int(7)));
    let mut g = Function::new("g", Type::Int);
    g.push(Type::Int, Op::Call(f.id.clone(), vec![]));
    let mut main = Function::new("main", Type::Unit);
    let call = main.push(Type::Int, Op::Call(g.id.clone(), vec![]));
    main.push(Type::Unit, Op::Print(call));
    let mut s = EditSession::new(verify(Program(vec![main, g, f])).unwrap());
    let id = s.root(&FunctionId::from("f")).unwrap();
    let deps = s.dependencies(id).unwrap();
    assert_eq!(
        deps.callers,
        vec![FunctionId::from("g"), FunctionId::from("main")]
    );
    let (_, new_id) = s.replace_subtree(0, id, &wrap(id.0)).unwrap();
    assert_eq!(s.root(&FunctionId::from("f")), Some(new_id));
    assert_eq!(s.module().run(Profile::default()).output, "14\n");
    assert!(s.inspect(id).is_some());
}
