//! Conservative successful-call memoization for a single editing session.
use super::Outcome;
use crate::{Function, FunctionId, Op, Type, Value, VerifiedModule};
use std::collections::{BTreeMap, BTreeSet};

const MAX_ENTRIES: usize = 256;
const MAX_ARGS: usize = 128;

#[derive(Clone, Copy, Debug, Default, Eq, PartialEq)]
pub struct CacheStats {
    pub hits: u64,
    pub misses: u64,
    /// Actual interpreter node entries, excluding cached work.
    pub evaluated_nodes: u64,
    /// Logical node entries charged to fuel but not executed again.
    pub reused_nodes: u64,
    pub entries: usize,
}

#[derive(Debug, Eq, PartialEq)]
pub struct IncrementalOutcome {
    pub outcome: Outcome,
    pub stats: CacheStats,
}

#[derive(Clone, Debug, Eq, Ord, PartialEq, PartialOrd)]
enum Scalar {
    Int(i64),
    Bool(bool),
    Unit,
}

#[derive(Clone, Debug, Eq, Ord, PartialEq, PartialOrd)]
pub(super) struct Key {
    function: FunctionId,
    args: Vec<Scalar>,
}

#[derive(Debug)]
pub(super) struct Entry {
    pub value: Value,
    pub fuel: u64,
    pub frames: usize,
}

#[derive(Debug, Default)]
struct Metadata {
    code: BTreeMap<FunctionId, String>,
    callers: BTreeMap<FunctionId, BTreeSet<FunctionId>>,
    impure: BTreeSet<FunctionId>,
}

fn propagate(
    mut affected: BTreeSet<FunctionId>,
    callers: &BTreeMap<FunctionId, BTreeSet<FunctionId>>,
) -> BTreeSet<FunctionId> {
    let mut pending: Vec<_> = affected.iter().cloned().collect();
    while let Some(id) = pending.pop() {
        if let Some(parents) = callers.get(&id) {
            for parent in parents {
                if affected.insert(parent.clone()) {
                    pending.push(parent.clone());
                }
            }
        }
    }
    affected
}

impl Metadata {
    fn new(module: &VerifiedModule) -> Self {
        let mut metadata = Self::default();
        for f in module.functions().values() {
            // Compare exact canonical bodies, not collision-prone hashes or IDs.
            metadata
                .code
                .insert(f.id.clone(), crate::canonical::function(f).to_string());
            for node in &f.nodes {
                match &node.op {
                    Op::Print(_) => {
                        metadata.impure.insert(f.id.clone());
                    }
                    Op::Call(target, _) => {
                        metadata
                            .callers
                            .entry(target.clone())
                            .or_default()
                            .insert(f.id.clone());
                    }
                    Op::Literal(_)
                    | Op::Ref(_)
                    | Op::Let(..)
                    | Op::If(..)
                    | Op::Seq(..)
                    | Op::Unary(..)
                    | Op::Binary(..) => {}
                }
            }
        }
        metadata.impure = propagate(metadata.impure, &metadata.callers);
        metadata
    }
}

#[derive(Debug)]
pub(crate) struct MemoCache {
    metadata: Metadata,
    entries: BTreeMap<Key, Entry>,
}

impl MemoCache {
    pub(crate) fn new(module: &VerifiedModule) -> Self {
        Self {
            metadata: Metadata::new(module),
            entries: BTreeMap::new(),
        }
    }

    pub(crate) fn reconcile(&mut self, module: &VerifiedModule) {
        let next = Metadata::new(module);
        let changed: BTreeSet<_> = self
            .metadata
            .code
            .keys()
            .chain(next.code.keys())
            .filter(|id| self.metadata.code.get(*id) != next.code.get(*id))
            .cloned()
            .collect();
        let affected = propagate(changed, &next.callers);
        self.entries.retain(|key, _| {
            !affected.contains(&key.function) && !next.impure.contains(&key.function)
        });
        self.metadata = next;
    }

    pub(crate) fn clear(&mut self) {
        self.entries.clear();
    }

    pub(super) fn len(&self) -> usize {
        self.entries.len()
    }

    pub(super) fn key(&self, fun: &Function, args: &[Value]) -> Option<Key> {
        // Bounded fixed-size scalars only in this milestone; strings are not
        // cached, avoiding variable-sized keys or retained large string results.
        if self.metadata.impure.contains(&fun.id)
            || fun.result == Type::Str
            || args.len() > MAX_ARGS
        {
            return None;
        }
        let args = args
            .iter()
            .map(|arg| match arg {
                Value::Int(n) => Some(Scalar::Int(*n)),
                Value::Bool(b) => Some(Scalar::Bool(*b)),
                Value::Unit => Some(Scalar::Unit),
                Value::Str(_) => None,
            })
            .collect::<Option<Vec<_>>>()?;
        Some(Key {
            function: fun.id.clone(),
            args,
        })
    }

    pub(super) fn get(&self, key: &Key) -> Option<&Entry> {
        self.entries.get(key)
    }

    pub(super) fn insert(&mut self, key: Key, entry: Entry) {
        if self.entries.len() >= MAX_ENTRIES && !self.entries.contains_key(&key) {
            // Deterministic bounded eviction; deliberately not an LRU policy.
            self.entries.pop_first();
        }
        self.entries.insert(key, entry);
    }
}
