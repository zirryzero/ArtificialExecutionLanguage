#![allow(dead_code)] // Integration test binaries share builders independently.
use axl::*;
pub fn literal(f: &mut Function, v: Value) -> NodeId {
    f.push(v.ty(), Op::Literal(v))
}
pub fn int(f: &mut Function, v: i64) -> NodeId {
    literal(f, Value::Int(v))
}
pub fn string(f: &mut Function, v: &str) -> NodeId {
    literal(f, Value::Str(v.into()))
}
pub fn main_fn() -> Function {
    let mut f = Function::new("main", Type::Unit);
    literal(&mut f, Value::Unit);
    f
}
pub fn module(f: Function) -> VerifiedModule {
    verify(Program(vec![main_fn(), f])).unwrap()
}
pub fn eval(f: Function, args: &[Value], profile: Profile) -> Outcome {
    let id = f.id.clone();
    module(f).invoke(&id, args, profile)
}
pub fn error(f: Function) -> Box<Diagnostic> {
    verify(Program(vec![main_fn(), f])).unwrap_err()
}
pub fn print_text(f: &mut Function, s: &str) -> NodeId {
    let text = string(f, s);
    f.push(Type::Unit, Op::Print(text))
}
