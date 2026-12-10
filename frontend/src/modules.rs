//! exp22: named graph source units, transactional static linking.
//! Function identities remain global; every link independently verifies the whole program.
use crate::{Error, Limits, Result, graph};
use axl::VerifiedModule;
use std::collections::BTreeMap;

pub const VERSION: &str = "exp22@1-alpha";
const MAX_UNITS: usize = 64;

fn fail(code: &'static str) -> Error {
    Error::new("link", code, None, "Invalid module set or link budget")
}

#[derive(Default)]
pub struct ModuleSet {
    units: BTreeMap<String, String>,
    revision: u64,
}

impl ModuleSet {
    pub fn revision(&self) -> u64 {
        self.revision
    }

    pub fn source(&self, name: &str) -> Option<&str> {
        self.units.get(name).map(String::as_str)
    }

    /// Install one or more units atomically, only if the entire link verifies.
    /// The caller may retain the previous VerifiedModule if a link fails.
    pub fn replace(
        &mut self,
        revision: u64,
        changes: &[(&str, &str)],
        limits: Limits,
    ) -> Result<VerifiedModule> {
        if revision != self.revision {
            return Err(fail("M_STALE"));
        }
        if changes.is_empty() || changes.len() > MAX_UNITS {
            return Err(fail("M_UNITS"));
        }
        let mut candidate = self.units.clone();
        let mut seen = std::collections::BTreeSet::new();
        for &(name, source) in changes {
            if name.is_empty()
                || name.len() > 64
                || !name.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'_')
                || !seen.insert(name)
                || source.len() > limits.source_bytes
            {
                return Err(fail("M_UNITS"));
            }
            candidate.insert(name.to_owned(), source.to_owned());
        }
        if candidate.len() > MAX_UNITS {
            return Err(fail("M_UNITS"));
        }
        let mut linked = String::new();
        for source in candidate.values() {
            if source.len().saturating_add(1) > limits.source_bytes.saturating_sub(linked.len()) {
                return Err(fail("F_SOURCE_BYTES"));
            }
            linked.push_str(source);
            linked.push('\n');
        }
        let next = revision.checked_add(1).ok_or_else(|| fail("M_REVISION"))?;
        let verified = graph::compile(linked.as_bytes(), limits)?;
        self.units = candidate;
        self.revision = next;
        Ok(verified)
    }
}
