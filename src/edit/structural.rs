//! Structural edits preserve identities only for explicitly retained occurrences.
use super::{EditError, EditNodeId, EditSession, Revision, Snapshot};
use crate::{FunctionId, Node, NodeId, Op, Program, verify};
use std::collections::{BTreeMap, BTreeSet};

/// A flat, typed replacement tree. New nodes reference fragment-local indices.
/// Keep imports one existing subtree (including its root identity) from the target.
#[derive(Clone, Debug)]
pub enum FragmentNode {
    Fresh(Node),
    Keep(EditNodeId),
}

#[derive(Clone, Debug)]
pub struct Fragment {
    pub nodes: Vec<FragmentNode>,
    pub root: NodeId,
}

#[derive(Clone, Debug)]
pub struct Dependencies {
    /// Nearest ancestor first; includes the function root when applicable.
    pub ancestors: Vec<EditNodeId>,
    /// Conservative transitive callers, excluding the edited function itself.
    pub callers: Vec<FunctionId>,
}

const MAX_FRAGMENT: usize = 1024;
const MAX_LIVE_NODES: usize = 50_000;

// Remap every child occurrence without changing operation metadata.
fn remap(op: &mut Op, mut map: impl FnMut(NodeId) -> NodeId) {
    match op {
        Op::Literal(_) | Op::Ref(_) => {}
        Op::Call(_, args) => {
            for arg in args {
                *arg = map(*arg);
            }
        }
        Op::Print(a) | Op::Unary(_, a) => *a = map(*a),
        Op::Let(_, a, b) | Op::Seq(a, b) | Op::Binary(_, a, b) => {
            *a = map(*a);
            *b = map(*b);
        }
        Op::If(c, a, b) => {
            *c = map(*c);
            *a = map(*a);
            *b = map(*b);
        }
    }
}

fn fragment_order(fragment: &Fragment) -> Result<Vec<NodeId>, EditError> {
    if fragment.nodes.is_empty() || fragment.nodes.len() > MAX_FRAGMENT {
        return Err(EditError::InvalidFragment);
    }
    let mut seen = BTreeSet::new();
    let mut order = Vec::new();
    let mut work = vec![fragment.root];
    while let Some(i) = work.pop() {
        let node = fragment.nodes.get(i).ok_or(EditError::InvalidFragment)?;
        if !seen.insert(i) {
            return Err(EditError::InvalidFragment);
        }
        order.push(i);
        if let FragmentNode::Fresh(node) = node {
            work.extend(node.op.children().rev());
        }
    }
    if order.len() != fragment.nodes.len() {
        return Err(EditError::InvalidFragment);
    }
    Ok(order)
}

impl EditSession {
    /// Replace one subtree. Fresh IDs are assigned monotonically; Keep may
    /// retain any disjoint subtree inside the target, including the target
    /// itself (wrapping). The replacement root must preserve the target type.
    /// Every successful transaction performs full independent verification.
    pub fn replace_subtree(
        &mut self,
        base: Revision,
        target: EditNodeId,
        fragment: &Fragment,
    ) -> Result<(Revision, EditNodeId), EditError> {
        let revision = self.next_revision(base)?;
        let (function, target_index) = self
            .location(target)
            .cloned()
            .ok_or(EditError::UnknownNode(target))?;
        let order = fragment_order(fragment)?;
        let old = &self.current.functions()[&function];
        let old_type = old.nodes[target_index].ty;

        // Restrict reuse to the target subtree. Sharing and overlapping Keep
        // references will also be rejected during reachable-tree reconstruction.
        let mut allowed = BTreeSet::new();
        let mut work = vec![target_index];
        while let Some(i) = work.pop() {
            allowed.insert(i);
            work.extend(old.nodes[i].op.children());
        }

        let mut candidate = Program(self.current.functions().values().cloned().collect());
        let position = candidate
            .0
            .binary_search_by(|f| f.id.cmp(&function))
            .expect("session invariant");
        let f = &mut candidate.0[position];
        let original_len = f.nodes.len();
        let mut arena_ids = self.ids[&function].clone();
        let mut next_id = self.next_id;
        let mut map = vec![0; fragment.nodes.len()];
        // All fresh nodes are allocated before their local references are remapped.
        for &i in &order {
            map[i] = match &fragment.nodes[i] {
                FragmentNode::Keep(id) => {
                    let (owner, index) = self.location(*id).ok_or(EditError::InvalidReuse(*id))?;
                    if owner != &function || !allowed.contains(index) {
                        return Err(EditError::InvalidReuse(*id));
                    }
                    *index
                }
                FragmentNode::Fresh(node) => {
                    let id = EditNodeId(next_id);
                    next_id = next_id.checked_add(1).ok_or(EditError::NodeLimit)?;
                    let index = f.nodes.len();
                    f.nodes.push(node.clone());
                    arena_ids.push(id);
                    index
                }
            };
        }
        for &i in &order {
            if matches!(&fragment.nodes[i], FragmentNode::Fresh(_)) {
                remap(&mut f.nodes[map[i]].op, |child| map[child]);
            }
        }
        let replacement = map[fragment.root];
        let actual = f.nodes[replacement].ty;
        if old_type != actual {
            return Err(EditError::TypeChange {
                node: target,
                expected: old_type,
                actual,
            });
        }
        let new_root_id = arena_ids[replacement];

        // Redirect only the original incoming edge. Do not rewrite a Keep
        // reference inside the new fragment, which would create a cycle.
        if f.root == target_index {
            f.root = replacement;
        } else {
            for node in &mut f.nodes[..original_len] {
                remap(&mut node.op, |child| {
                    if child == target_index {
                        replacement
                    } else {
                        child
                    }
                });
            }
        }

        // Rebuild a dense reachable arena. This deliberately removes replaced
        // descendants, but rejects repeated children instead of silently sharing.
        let mut seen = BTreeSet::new();
        let mut reachable = Vec::new();
        let mut work = vec![f.root];
        while let Some(i) = work.pop() {
            if !seen.insert(i) {
                return Err(EditError::InvalidFragment);
            }
            reachable.push(i);
            work.extend(f.nodes[i].op.children().rev());
        }
        let total = self
            .node_count()
            .checked_sub(original_len)
            .and_then(|n| n.checked_add(reachable.len()))
            .ok_or(EditError::NodeLimit)?;
        if total > MAX_LIVE_NODES {
            return Err(EditError::NodeLimit);
        }
        let mut dense = vec![0; f.nodes.len()];
        for (new, &old) in reachable.iter().enumerate() {
            dense[old] = new;
        }
        let mut nodes: Vec<Node> = reachable.iter().map(|&i| f.nodes[i].clone()).collect();
        for node in &mut nodes {
            remap(&mut node.op, |child| dense[child]);
        }
        f.root = 0;
        f.nodes = nodes;
        f.provenance.clear();
        let mut ids = self.ids.clone();
        ids.insert(function, reachable.iter().map(|&i| arena_ids[i]).collect());
        let verified = verify(candidate).map_err(|diagnostic| {
            let node = diagnostic
                .subject
                .as_ref()
                .and_then(|fun| ids.get(fun))
                .and_then(|list| {
                    let index = usize::try_from(diagnostic.detail.get("node")?.as_u64()?).ok()?;
                    list.get(index).copied()
                })
                // Newly proposed IDs are not published if the transaction fails.
                .filter(|id| self.locations.contains_key(id));
            EditError::Verification { node, diagnostic }
        })?;
        let mut locations = BTreeMap::new();
        for (fun, list) in &ids {
            for (index, &id) in list.iter().enumerate() {
                locations.insert(id, (fun.clone(), index));
            }
        }
        self.memo.reconcile(&verified);
        self.previous = Some(Snapshot {
            module: std::mem::replace(&mut self.current, verified),
            locations: std::mem::replace(&mut self.locations, locations),
            ids: std::mem::replace(&mut self.ids, ids),
        });
        self.next_id = next_id;
        self.revision = revision;
        Ok((revision, new_root_id))
    }

    /// Conservative structural dependencies, not an execution invalidation plan.
    pub fn dependencies(&self, id: EditNodeId) -> Option<Dependencies> {
        let (function, index) = self.location(id)?;
        let f = &self.current.functions()[function];
        let mut parents = vec![None; f.nodes.len()];
        for (parent, node) in f.nodes.iter().enumerate() {
            for child in node.op.children() {
                parents[child] = Some(parent);
            }
        }
        let mut ancestors = Vec::new();
        let mut cursor = *index;
        while let Some(parent) = parents[cursor] {
            ancestors.push(self.ids[function][parent]);
            cursor = parent;
        }

        let mut reverse: BTreeMap<FunctionId, BTreeSet<FunctionId>> = BTreeMap::new();
        for caller in self.current.functions().values() {
            for node in &caller.nodes {
                if let Op::Call(callee, _) = &node.op {
                    reverse
                        .entry(callee.clone())
                        .or_default()
                        .insert(caller.id.clone());
                }
            }
        }
        let mut visited = BTreeSet::from([function.clone()]);
        let mut work = vec![function.clone()];
        while let Some(fun) = work.pop() {
            if let Some(callers) = reverse.get(&fun) {
                for caller in callers {
                    if visited.insert(caller.clone()) {
                        work.push(caller.clone());
                    }
                }
            }
        }
        visited.remove(function);
        Some(Dependencies {
            ancestors,
            callers: visited.into_iter().collect(),
        })
    }
}
