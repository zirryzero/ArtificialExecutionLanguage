use axl::{Binary, Checked, Function, Op, Profile, Program, Type, Value, verify};

fn main() -> Checked<()> {
    let mut twice = Function::new("twice", Type::Int);
    let x = twice.parameter("x", Type::Int);
    let input = twice.push(Type::Int, Op::Ref(x));
    let two = twice.push(Type::Int, Op::Literal(Value::Int(2)));
    twice.push(Type::Int, Op::Binary(Binary::Mul, input, two));

    let mut main = Function::new("main", Type::Unit);
    let input = main.push(Type::Int, Op::Literal(Value::Int(21)));
    let call = main.push(Type::Int, Op::Call(twice.id.clone(), vec![input]));
    main.push(Type::Unit, Op::Print(call));

    let module = verify(Program(vec![main, twice]))?;
    let outcome = module.run(Profile::default());
    outcome.write_output(&mut std::io::stdout().lock())?;
    outcome.result.map(|_| ())
}
