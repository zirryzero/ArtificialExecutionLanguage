mod memo;
use crate::*;
pub(crate) use memo::MemoCache;
pub use memo::{CacheStats, IncrementalOutcome};
use serde_json::json;
use std::{borrow::Cow, collections::BTreeMap, io::Write};

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct Profile {
    pub fuel: u64,
    pub max_frames: usize,
    pub output_bytes: usize,
}
impl Default for Profile {
    fn default() -> Self {
        Self {
            fuel: 100_000,
            max_frames: 256,
            output_bytes: 1 << 20,
        }
    }
}

#[derive(Debug, PartialEq, Eq)]
pub struct Outcome {
    pub semantic_version: u32,
    pub profile: Profile,
    pub fuel_used: u64,
    pub output: String,
    pub result: Checked<Value>,
}
impl Outcome {
    /// Export the accumulated deterministic trace to a host device.
    pub fn write_output(&self, writer: &mut impl Write) -> Checked<()> {
        writer.write_all(self.output.as_bytes()).map_err(|e| {
            let mut d = Diagnostic::new(Category::Host, "H_WRITE", "Host output write failed");
            d.detail = json!({"os_error":e.raw_os_error()});
            d
        })
    }
}

impl VerifiedModule {
    pub fn run(&self, profile: Profile) -> Outcome {
        self.invoke(&"main".into(), &[], profile)
    }
    /// Invoke a verified function as the initial frame. Arguments are host values.
    pub fn invoke(&self, id: &FunctionId, args: &[Value], profile: Profile) -> Outcome {
        self.execute(id, args, profile, None).outcome
    }

    pub(crate) fn execute(
        &self,
        id: &FunctionId,
        args: &[Value],
        profile: Profile,
        cache: Option<&mut MemoCache>,
    ) -> IncrementalOutcome {
        let mut machine = Machine {
            module: self,
            profile,
            used: 0,
            output: String::new(),
            frames: vec![],
            work: vec![],
            values: vec![],
            cache,
            stats: CacheStats::default(),
        };
        let result = machine.start(id, args).map_err(|mut d| {
            if d.subject.is_none() {
                d.subject = Some(id.clone())
            }
            d
        });
        machine.stats.evaluated_nodes = machine.used - machine.stats.reused_nodes;
        machine.stats.entries = machine.cache.as_ref().map_or(0, |cache| cache.len());
        IncrementalOutcome {
            outcome: Outcome {
                semantic_version: SEMANTIC_VERSION,
                profile,
                fuel_used: machine.used,
                output: machine.output,
                result,
            },
            stats: machine.stats,
        }
    }
}

struct Frame<'a> {
    fun: &'a Function,
    locals: BTreeMap<&'a BindingId, Value>,
    key: Option<memo::Key>,
    start_fuel: u64,
    peak_depth: usize,
}
enum Task {
    Enter(NodeId),
    Apply(NodeId),
    Arguments(NodeId, usize),
    Choose(NodeId, NodeId),
    Short(bool, NodeId),
    Bind(NodeId),
    Unbind(NodeId),
    Discard,
    Return,
}
struct Machine<'a, 'c> {
    module: &'a VerifiedModule,
    profile: Profile,
    used: u64,
    output: String,
    frames: Vec<Frame<'a>>,
    work: Vec<Task>,
    values: Vec<Value>,
    cache: Option<&'c mut MemoCache>,
    stats: CacheStats,
}
fn resource(code: &'static str, message: &'static str) -> Box<Diagnostic> {
    Diagnostic::new(Category::Resource, code, message)
}
impl<'a> Machine<'a, '_> {
    fn start(&mut self, id: &FunctionId, args: &[Value]) -> Checked<Value> {
        let fun = self.module.functions().get(id).ok_or_else(|| {
            Diagnostic::new(Category::Host, "H_FUNCTION", "Unknown invocation target")
        })?;
        if args.len() != fun.params.len() {
            let mut d = Diagnostic::new(Category::Host, "H_ARITY", "Invalid invocation arity");
            d.detail = json!({"expected_arity":fun.params.len(),"actual_arity":args.len()});
            return Err(d);
        }
        for (n, (v, (_, ty))) in args.iter().zip(&fun.params).enumerate() {
            if v.ty() != *ty {
                let mut d =
                    Diagnostic::new(Category::Host, "H_TYPE", "Invalid invocation argument");
                d.expected = vec![*ty];
                d.actual = Some(v.ty());
                d.detail = json!({"argument":n});
                return Err(d);
            }
        }
        self.frame(fun, args.to_vec())?;
        while let Some(task) = self.work.pop() {
            let frame = self.frames.last().expect("task belongs to active frame");
            let f = frame.fun;
            match task {
                Task::Enter(i) => {
                    if self.used == self.profile.fuel {
                        return Err(located(f, i, resource("R_FUEL", "Fuel exhausted")));
                    }
                    self.used += 1;
                    match &f.nodes[i].op {
                        Op::Literal(v) => self.values.push(v.clone()),
                        Op::Ref(id) => self.values.push(frame.locals[id].clone()),
                        Op::Call(_, _) => self.work.push(Task::Arguments(i, 0)),
                        Op::Let(_, a, _) => self.work.extend([Task::Bind(i), Task::Enter(*a)]),
                        Op::If(c, a, b) => {
                            self.work.extend([Task::Choose(*a, *b), Task::Enter(*c)])
                        }
                        Op::Seq(a, b) => {
                            self.work
                                .extend([Task::Enter(*b), Task::Discard, Task::Enter(*a)])
                        }
                        Op::Binary(op @ (Binary::And | Binary::Or), a, b) => self
                            .work
                            .extend([Task::Short(*op == Binary::Or, *b), Task::Enter(*a)]),
                        Op::Binary(_, a, b) => {
                            self.work
                                .extend([Task::Apply(i), Task::Enter(*b), Task::Enter(*a)])
                        }
                        Op::Print(a) | Op::Unary(_, a) => {
                            self.work.extend([Task::Apply(i), Task::Enter(*a)])
                        }
                    }
                }
                Task::Apply(i) => self.apply(&f.nodes[i].op).map_err(|d| located(f, i, d))?,
                Task::Arguments(i, n) => {
                    let Op::Call(target, args) = &f.nodes[i].op else {
                        unreachable!()
                    };
                    if let Some(&arg) = args.get(n) {
                        self.work
                            .extend([Task::Arguments(i, n + 1), Task::Enter(arg)]);
                    } else {
                        let values = self.values.split_off(self.values.len() - args.len());
                        self.frame(&self.module.functions()[target], values)
                            .map_err(|d| located(f, i, d))?;
                    }
                }
                Task::Choose(a, b) => {
                    let c = self.pop_bool();
                    self.work.push(Task::Enter(if c { a } else { b }));
                }
                Task::Short(stop, right) => {
                    let v = self.pop_bool();
                    if v == stop {
                        self.values.push(Value::Bool(v))
                    } else {
                        self.work.push(Task::Enter(right))
                    }
                }
                Task::Bind(i) => {
                    let Op::Let(id, _, body) = &f.nodes[i].op else {
                        unreachable!()
                    };
                    let v = self.pop();
                    self.frames.last_mut().unwrap().locals.insert(id, v);
                    self.work.extend([Task::Unbind(i), Task::Enter(*body)]);
                }
                Task::Unbind(i) => {
                    let Op::Let(id, ..) = &f.nodes[i].op else {
                        unreachable!()
                    };
                    self.frames.last_mut().unwrap().locals.remove(id);
                }
                Task::Discard => {
                    self.pop();
                }
                Task::Return => {
                    self.finish_frame();
                }
            }
        }
        Ok(self.pop())
    }
    fn frame(&mut self, fun: &'a Function, args: Vec<Value>) -> Checked<()> {
        let depth = self.frames.len();
        if depth >= self.profile.max_frames {
            return Err(resource("R_DEPTH", "Active frame limit exhausted"));
        }
        let key = self.cache.as_ref().and_then(|cache| cache.key(fun, &args));
        if let Some(key) = &key {
            if let Some(entry) = self.cache.as_ref().and_then(|cache| cache.get(key))
                && entry.fuel <= self.profile.fuel - self.used
                && entry.frames <= self.profile.max_frames - depth
            {
                self.used += entry.fuel;
                self.stats.reused_nodes += entry.fuel;
                self.stats.hits += 1;
                if let Some(parent) = self.frames.last_mut() {
                    parent.peak_depth = parent.peak_depth.max(depth + entry.frames);
                }
                self.values.push(entry.value.clone());
                return Ok(());
            }
            self.stats.misses += 1;
        }
        let locals = fun.params.iter().map(|(id, _)| id).zip(args).collect();
        self.frames.push(Frame {
            fun,
            locals,
            key,
            start_fuel: self.used,
            peak_depth: depth + 1,
        });
        self.work.extend([Task::Return, Task::Enter(fun.root)]);
        Ok(())
    }

    fn finish_frame(&mut self) {
        let frame = self.frames.pop().expect("active frame");
        if let Some(parent) = self.frames.last_mut() {
            parent.peak_depth = parent.peak_depth.max(frame.peak_depth);
        }
        if let Some(key) = frame.key
            && let Some(cache) = self.cache.as_mut()
        {
            cache.insert(
                key,
                memo::Entry {
                    value: self.values.last().expect("verified return value").clone(),
                    fuel: self.used - frame.start_fuel,
                    frames: frame.peak_depth - self.frames.len(),
                },
            );
        }
    }
    fn pop(&mut self) -> Value {
        self.values.pop().expect("verified operand")
    }
    fn pop_bool(&mut self) -> bool {
        let Value::Bool(v) = self.pop() else {
            unreachable!()
        };
        v
    }
    fn apply(&mut self, op: &Op) -> Checked<()> {
        let right = self.pop();
        let result = match (op, right) {
            (Op::Unary(Unary::Neg, _), Value::Int(n)) => {
                Value::Int(n.checked_neg().ok_or_else(overflow)?)
            }
            (Op::Unary(Unary::Not, _), Value::Bool(b)) => Value::Bool(!b),
            (Op::Binary(op, ..), r) => binary(*op, self.pop(), r)?,
            (Op::Print(_), v) => {
                let line: Cow<'_, str> = match &v {
                    Value::Int(n) => n.to_string().into(),
                    Value::Bool(true) => "true".into(),
                    Value::Bool(false) => "false".into(),
                    Value::Str(s) => s.as_ref().into(),
                    Value::Unit => unreachable!(),
                };
                if line.len() >= self.profile.output_bytes - self.output.len() {
                    return Err(resource("R_OUTPUT", "Output byte quota exhausted"));
                }
                self.output.push_str(&line);
                self.output.push('\n');
                Value::Unit
            }
            _ => unreachable!("operator types verified"),
        };
        self.values.push(result);
        Ok(())
    }
}
fn located(f: &Function, i: NodeId, mut d: Box<Diagnostic>) -> Box<Diagnostic> {
    d.subject = Some(f.id.clone());
    d.origin = f.provenance.get(&i).cloned();
    d.detail = json!({"node":i});
    d
}
fn overflow() -> Box<Diagnostic> {
    Diagnostic::new(Category::Trap, "R_OVERFLOW", "Integer result outside i64")
}

fn binary(op: Binary, left: Value, right: Value) -> Checked<Value> {
    use Binary::*;
    if op == Eq {
        return Ok(Value::Bool(left == right));
    }
    if op == Ne {
        return Ok(Value::Bool(left != right));
    }
    let (Value::Int(a), Value::Int(b)) = (left, right) else {
        unreachable!("verified integer operands")
    };
    let n = match op {
        Add => a.checked_add(b),
        Sub => a.checked_sub(b),
        Mul => a.checked_mul(b),
        Div | Rem if b == 0 => {
            return Err(Diagnostic::new(Category::Trap, "R_ZERO", "Zero divisor"));
        }
        Div => a.checked_div(b),
        Rem => Some(a.wrapping_rem(b)),
        Lt => return Ok(Value::Bool(a < b)),
        Le => return Ok(Value::Bool(a <= b)),
        Gt => return Ok(Value::Bool(a > b)),
        Ge => return Ok(Value::Bool(a >= b)),
        _ => unreachable!("equality and short-circuit operators handled separately"),
    };
    Ok(Value::Int(n.ok_or_else(overflow)?))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn arithmetic_agrees_with_wide_integer_oracle() {
        let boundaries = [
            i64::MIN,
            i64::MIN + 1,
            -3,
            -1,
            0,
            1,
            3,
            i64::MAX - 1,
            i64::MAX,
        ];
        for left in boundaries {
            for right in boundaries {
                let (a, b) = (i128::from(left), i128::from(right));
                for op in [
                    Binary::Add,
                    Binary::Sub,
                    Binary::Mul,
                    Binary::Div,
                    Binary::Rem,
                ] {
                    let wide = match op {
                        Binary::Add => Some(a + b),
                        Binary::Sub => Some(a - b),
                        Binary::Mul => Some(a * b),
                        Binary::Div => a.checked_div(b),
                        Binary::Rem => a.checked_rem(b),
                        _ => unreachable!(),
                    };
                    let expected = wide
                        .ok_or("R_ZERO")
                        .and_then(|n| i64::try_from(n).map(Value::Int).map_err(|_| "R_OVERFLOW"));
                    let observed =
                        binary(op, Value::Int(left), Value::Int(right)).map_err(|d| d.code);
                    assert_eq!(observed, expected, "{left} {op:?} {right}");
                }
            }
        }
    }
}
