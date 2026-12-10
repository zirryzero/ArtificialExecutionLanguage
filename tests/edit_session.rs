use axl::edit::{EditError, EditNodeId, EditSession, NodeChange, NodeKind, Patch};
use axl::{Binary, Function, FunctionId, Op, Profile, Program, Type, Value, verify};

fn session(divisor: i64) -> EditSession {
    let mut f = Function::new("main", Type::Unit);
    let a = f.push(Type::Int, Op::Literal(Value::Int(12)));
    let b = f.push(Type::Int, Op::Literal(Value::Int(divisor)));
    let division = f.push(Type::Int, Op::Binary(Binary::Div, a, b));
    f.push(Type::Unit, Op::Print(division));
    EditSession::new(verify(Program(vec![f])).unwrap())
}

fn targets(s: &EditSession) -> (EditNodeId, EditNodeId, EditNodeId) {
    let root = s.root(&FunctionId::from("main")).unwrap();
    let div = s.inspect(root).unwrap().children[0];
    let children = s.inspect(div).unwrap().children;
    (div, children[0], children[1])
}

fn literal(node: EditNodeId, value: i64) -> Patch {
    Patch {
        node,
        change: NodeChange::Literal(Value::Int(value)),
    }
}

#[test]
fn repair_trap_without_regenerating_source() {
    let mut s = session(0);
    let (div, left, right) = targets(&s);
    let error = s.module().run(Profile::default()).result.unwrap_err();
    assert_eq!(error.code, "R_ZERO");
    assert_eq!(s.diagnostic_node(&error), Some(div));
    assert_eq!(s.apply(0, &[literal(right, 3)]).unwrap(), 1);
    assert_eq!(s.module().run(Profile::default()).output, "4\n");
    assert_eq!(targets(&s), (div, left, right));
    assert_eq!(s.node_count(), 4);
    assert!(matches!(
        s.inspect(left).unwrap().kind,
        NodeKind::Literal(Value::Int(12))
    ));
    assert_eq!(
        s.module().canonical_json(),
        session(3).module().canonical_json()
    );
}

#[test]
fn batch_is_atomic_and_stale_revisions_fail() {
    let mut s = session(3);
    let (div, left, right) = targets(&s);
    let original = s.module().canonical_json();
    let bad = Patch {
        node: div,
        change: NodeChange::Binary(Binary::Eq),
    };
    assert!(matches!(
        s.apply(0, &[literal(right, 2), bad]),
        Err(EditError::Verification { .. })
    ));
    assert_eq!(s.revision(), 0);
    assert_eq!(s.module().canonical_json(), original);
    assert_eq!(
        s.apply(0, &[literal(left, 20), literal(right, 4)]).unwrap(),
        1
    );
    assert_eq!(s.module().run(Profile::default()).output, "5\n");
    let edited = s.module().canonical_json();
    assert!(matches!(
        s.apply(0, &[literal(right, 9)]),
        Err(EditError::StaleRevision { .. })
    ));
    assert_eq!(s.module().canonical_json(), edited);
    assert_eq!(s.rollback(1).unwrap(), 2);
    assert_eq!(s.module().canonical_json(), original);
    assert_eq!(targets(&s), (div, left, right));
    assert!(matches!(s.rollback(2), Err(EditError::NoUndo)));
    assert!(matches!(
        s.apply(0, &[literal(right, 1)]),
        Err(EditError::StaleRevision { .. })
    ));
}

#[test]
fn rejects_invalid_patch_shapes_and_preserves_last_undo() {
    let mut s = session(3);
    let (div, _, right) = targets(&s);
    assert_eq!(s.apply(0, &[literal(right, 6)]).unwrap(), 1);
    let before = s.module().canonical_json();
    assert!(matches!(s.apply(1, &[]), Err(EditError::EmptyPatch)));
    assert!(matches!(
        s.apply(1, &[literal(EditNodeId(0), 1)]),
        Err(EditError::UnknownNode(_))
    ));
    assert!(s.inspect(EditNodeId(usize::MAX)).is_none());
    assert!(matches!(
        s.apply(1, &[literal(right, 1), literal(right, 2)]),
        Err(EditError::DuplicateTarget(_))
    ));
    assert!(matches!(
        s.apply(1, &[literal(div, 1)]),
        Err(EditError::WrongKind(_))
    ));
    let wrong = Patch {
        node: right,
        change: NodeChange::Literal(Value::Bool(true)),
    };
    assert!(matches!(
        s.apply(1, &[wrong]),
        Err(EditError::TypeChange { .. })
    ));
    assert_eq!(s.revision(), 1);
    assert_eq!(s.module().canonical_json(), before);
    assert_eq!(s.rollback(1).unwrap(), 2);
    assert_eq!(s.module().run(Profile::default()).output, "4\n");
}

#[test]
fn operator_replacement_preserves_ids() {
    let mut s = session(3);
    let (div, left, right) = targets(&s);
    let change = Patch {
        node: div,
        change: NodeChange::Binary(Binary::Mul),
    };
    s.apply(0, &[change]).unwrap();
    assert_eq!(s.module().run(Profile::default()).output, "36\n");
    assert_eq!(targets(&s), (div, left, right));
}

#[test]
fn ids_follow_canonical_structure_not_arena_order() {
    let a = session(3);
    let mut f = Function::new("main", Type::Unit);
    // Same tree, different storage order for the two literals.
    let right = f.push(Type::Int, Op::Literal(Value::Int(3)));
    let left = f.push(Type::Int, Op::Literal(Value::Int(12)));
    let div = f.push(Type::Int, Op::Binary(Binary::Div, left, right));
    f.push(Type::Unit, Op::Print(div));
    let b = EditSession::new(verify(Program(vec![f])).unwrap());
    assert_eq!(a.module().canonical_json(), b.module().canonical_json());
    assert_eq!(targets(&a), targets(&b));
    let (_, _, id) = targets(&a);
    assert!(matches!(
        b.inspect(id).unwrap().kind,
        NodeKind::Literal(Value::Int(3))
    ));
}
