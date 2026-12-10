//! Experimental in-memory semantic editing. This layer never bypasses verification.
//!
//! IDs are scoped to one session, distinct from arena indices, and stable across
//! edits, including explicit subtree reuse. They are not persisted to disk.
mod structural;
use crate::runtime::MemoCache;
use crate::{
    Binary, Diagnostic, FunctionId, NodeId, Op, Program, Type, Unary, Value, VerifiedModule, verify,
};
use std::{
    collections::{BTreeMap, BTreeSet},
    fmt,
};
pub use structural::{Dependencies, Fragment, FragmentNode};

/// An opaque, session-local occurrence identity. Zero is never allocated.
#[derive(Clone, Copy, Debug, Eq, Ord, PartialEq, PartialOrd)]
pub struct EditNodeId(pub usize);

/// A monotonically increasing session revision. Rollback creates a new revision.
pub type Revision = u64;

#[derive(Clone, Debug)]
pub enum NodeKind {
    Literal(Value),
    Ref(crate::BindingId),
    Call(FunctionId),
    Let(crate::BindingId),
    If,
    Seq,
    Print,
    Unary(Unary),
    Binary(Binary),
}

/// An owned semantic view; child references are editing IDs, not arena positions.
#[derive(Clone, Debug)]
pub struct NodeView {
    pub id: EditNodeId,
    pub function: FunctionId,
    pub ty: Type,
    pub kind: NodeKind,
    pub children: Vec<EditNodeId>,
}

/// The first milestone supports topology- and type-preserving changes only.
#[derive(Clone, Debug)]
pub enum NodeChange {
    Literal(Value),
    Unary(Unary),
    Binary(Binary),
}

#[derive(Clone, Debug)]
pub struct Patch {
    pub node: EditNodeId,
    pub change: NodeChange,
}

#[derive(Debug)]
pub enum EditError {
    StaleRevision {
        expected: Revision,
        actual: Revision,
    },
    EmptyPatch,
    DuplicateTarget(EditNodeId),
    UnknownNode(EditNodeId),
    WrongKind(EditNodeId),
    TypeChange {
        node: EditNodeId,
        expected: Type,
        actual: Type,
    },
    RevisionExhausted,
    NoUndo,
    InvalidFragment,
    InvalidReuse(EditNodeId),
    NodeLimit,
    Verification {
        node: Option<EditNodeId>,
        diagnostic: Box<Diagnostic>,
    },
}

impl EditError {
    pub fn code(&self) -> &'static str {
        match self {
            Self::StaleRevision { .. } => "E_STALE",
            Self::EmptyPatch => "E_EMPTY",
            Self::DuplicateTarget(_) => "E_DUP_TARGET",
            Self::UnknownNode(_) => "E_NODE",
            Self::WrongKind(_) => "E_KIND",
            Self::TypeChange { .. } => "E_TYPE_CHANGE",
            Self::RevisionExhausted => "E_REVISION",
            Self::NoUndo => "E_NO_UNDO",
            Self::InvalidFragment => "E_FRAGMENT",
            Self::InvalidReuse(_) => "E_REUSE",
            Self::NodeLimit => "E_NODE_LIMIT",
            Self::Verification { .. } => "E_VERIFY",
        }
    }
}

impl fmt::Display for EditError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        if let Self::Verification { diagnostic, .. } = self {
            write!(f, "{}: {diagnostic}", self.code())
        } else {
            write!(f, "{}", self.code())
        }
    }
}

impl std::error::Error for EditError {
    fn source(&self) -> Option<&(dyn std::error::Error + 'static)> {
        match self {
            Self::Verification { diagnostic, .. } => Some(diagnostic.as_ref()),
            _ => None,
        }
    }
}

/// One verified module and at most one prior verified snapshot.
/// All edits use a private candidate and the existing independent verifier.
/// Full verification remains mandatory. The execution cache is not an OS sandbox.
#[derive(Debug)]
pub struct EditSession {
    current: VerifiedModule,
    memo: MemoCache,
    previous: Option<Snapshot>,
    revision: Revision,
    locations: BTreeMap<EditNodeId, (FunctionId, NodeId)>,
    next_id: usize,
    ids: BTreeMap<FunctionId, Vec<EditNodeId>>,
}

#[derive(Debug)]
struct Snapshot {
    module: VerifiedModule,
    locations: BTreeMap<EditNodeId, (FunctionId, NodeId)>,
    ids: BTreeMap<FunctionId, Vec<EditNodeId>>,
}

impl EditSession {
    pub fn new(module: VerifiedModule) -> Self {
        let mut locations = BTreeMap::new();
        let mut ids = BTreeMap::new();
        // Allocate in canonical function/preorder order, independent of arena order.
        for f in module.functions().values() {
            let mut reverse = vec![EditNodeId(0); f.nodes.len()];
            let mut pending = vec![f.root];
            while let Some(index) = pending.pop() {
                let id = EditNodeId(locations.len() + 1);
                locations.insert(id, (f.id.clone(), index));
                reverse[index] = id;
                pending.extend(f.nodes[index].op.children().rev());
            }
            ids.insert(f.id.clone(), reverse);
        }
        Self {
            next_id: locations.len() + 1,
            memo: MemoCache::new(&module),
            current: module,
            previous: None,
            revision: 0,
            locations,
            ids,
        }
    }

    pub fn revision(&self) -> Revision {
        self.revision
    }

    /// Borrow the current verified revision for execution or canonical export.
    pub fn module(&self) -> &VerifiedModule {
        &self.current
    }

    /// Execute with a session-local, bounded cache of successful pure calls.
    pub fn run_incremental(&mut self, profile: crate::Profile) -> crate::IncrementalOutcome {
        self.invoke_incremental(&FunctionId::from("main"), &[], profile)
    }

    pub fn invoke_incremental(
        &mut self,
        function: &FunctionId,
        args: &[Value],
        profile: crate::Profile,
    ) -> crate::IncrementalOutcome {
        self.current
            .execute(function, args, profile, Some(&mut self.memo))
    }

    pub fn clear_cache(&mut self) {
        self.memo.clear();
    }

    pub fn root(&self, function: &FunctionId) -> Option<EditNodeId> {
        let f = self.current.functions().get(function)?;
        self.ids.get(function)?.get(f.root).copied()
    }

    pub fn node_count(&self) -> usize {
        self.locations.len()
    }

    fn location(&self, id: EditNodeId) -> Option<&(FunctionId, NodeId)> {
        self.locations.get(&id)
    }

    pub fn inspect(&self, id: EditNodeId) -> Option<NodeView> {
        let (function, index) = self.location(id)?;
        let node = &self.current.functions()[function].nodes[*index];
        let kind = match &node.op {
            Op::Literal(value) => NodeKind::Literal(value.clone()),
            Op::Ref(binding) => NodeKind::Ref(binding.clone()),
            Op::Call(target, _) => NodeKind::Call(target.clone()),
            Op::Let(binding, ..) => NodeKind::Let(binding.clone()),
            Op::If(..) => NodeKind::If,
            Op::Seq(..) => NodeKind::Seq,
            Op::Print(_) => NodeKind::Print,
            Op::Unary(op, _) => NodeKind::Unary(*op),
            Op::Binary(op, ..) => NodeKind::Binary(*op),
        };
        Some(NodeView {
            id,
            function: function.clone(),
            ty: node.ty,
            kind,
            children: node.op.children().map(|i| self.ids[function][i]).collect(),
        })
    }

    /// Translate a core diagnostic from this session into a semantic editing ID.
    /// The caller must associate the diagnostic with the revision that emitted it.
    pub fn diagnostic_node(&self, diagnostic: &Diagnostic) -> Option<EditNodeId> {
        let function = diagnostic.subject.as_ref()?;
        let index = usize::try_from(diagnostic.detail.get("node")?.as_u64()?).ok()?;
        self.ids.get(function)?.get(index).copied()
    }

    fn next_revision(&self, base: Revision) -> Result<Revision, EditError> {
        if base != self.revision {
            return Err(EditError::StaleRevision {
                expected: self.revision,
                actual: base,
            });
        }
        self.revision
            .checked_add(1)
            .ok_or(EditError::RevisionExhausted)
    }

    /// Apply a batch atomically. No mutation is observable unless the entire
    /// candidate passes verification. Duplicate targets and empty batches fail.
    /// Changed functions discard original source provenance because their
    /// source text no longer describes the edited semantic body.
    pub fn apply(&mut self, base: Revision, patches: &[Patch]) -> Result<Revision, EditError> {
        let revision = self.next_revision(base)?;
        if patches.is_empty() {
            return Err(EditError::EmptyPatch);
        }
        let mut seen = BTreeSet::new();
        for patch in patches {
            if !seen.insert(patch.node) {
                return Err(EditError::DuplicateTarget(patch.node));
            }
            if self.location(patch.node).is_none() {
                return Err(EditError::UnknownNode(patch.node));
            }
        }
        let mut candidate = Program(self.current.functions().values().cloned().collect());
        let mut touched = BTreeSet::new();
        for patch in patches {
            let (function, index) = self.location(patch.node).expect("prevalidated node");
            let position = candidate
                .0
                .binary_search_by(|f| f.id.cmp(function))
                .expect("session topology invariant");
            let f = &mut candidate.0[position];
            let node = &mut f.nodes[*index];
            node.op = match (&node.op, &patch.change) {
                (Op::Literal(_), NodeChange::Literal(value)) => {
                    if node.ty != value.ty() {
                        return Err(EditError::TypeChange {
                            node: patch.node,
                            expected: node.ty,
                            actual: value.ty(),
                        });
                    }
                    Op::Literal(value.clone())
                }
                (Op::Unary(_, child), NodeChange::Unary(op)) => Op::Unary(*op, *child),
                (Op::Binary(_, left, right), NodeChange::Binary(op)) => {
                    Op::Binary(*op, *left, *right)
                }
                _ => return Err(EditError::WrongKind(patch.node)),
            };
            touched.insert(position);
        }
        for position in touched {
            candidate.0[position].provenance.clear();
        }
        let verified = verify(candidate).map_err(|diagnostic| EditError::Verification {
            node: self.diagnostic_node(&diagnostic),
            diagnostic,
        })?;
        self.memo.reconcile(&verified);
        self.previous = Some(Snapshot {
            module: std::mem::replace(&mut self.current, verified),
            locations: self.locations.clone(),
            ids: self.ids.clone(),
        });
        self.revision = revision;
        Ok(revision)
    }

    /// Undo the last committed edit once. Revision numbers never go backwards.
    /// This restores code only; it does not undo effects from earlier runs.
    pub fn rollback(&mut self, base: Revision) -> Result<Revision, EditError> {
        let revision = self.next_revision(base)?;
        let previous = self.previous.take().ok_or(EditError::NoUndo)?;
        self.memo.reconcile(&previous.module);
        self.current = previous.module;
        self.locations = previous.locations;
        self.ids = previous.ids;
        self.revision = revision;
        Ok(revision)
    }
}
