use axl::edit::{EditSession, NodeChange, Patch};
use axl::{Binary, Function, Op, Profile, Program, Type, Value, verify};

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let mut f = Function::new("main", Type::Unit);
    let a = f.push(Type::Int, Op::Literal(Value::Int(12)));
    let b = f.push(Type::Int, Op::Literal(Value::Int(0)));
    let div = f.push(Type::Int, Op::Binary(Binary::Div, a, b));
    f.push(Type::Unit, Op::Print(div));
    let mut session = EditSession::new(verify(Program(vec![f]))?);

    let first = session.module().run(Profile::default());
    let trap = first.result.expect_err("expected division by zero");
    let failed = session.diagnostic_node(&trap).expect("located trap");
    let divisor = session.inspect(failed).expect("division node").children[1];
    println!("revision=0 code={} node={}", trap.code, failed.0);

    session.apply(
        0,
        &[Patch {
            node: divisor,
            change: NodeChange::Literal(Value::Int(3)),
        }],
    )?;
    let repaired = session.module().run(Profile::default());
    repaired.result?;
    println!("revision={} patched={}", session.revision(), divisor.0);
    print!("{}", repaired.output);
    Ok(())
}
