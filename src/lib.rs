#![forbid(unsafe_code)]
//! AXL semantic core. Construct typed expressions, then verify once before execution.
//!
//! ```
//! use axl::*;
//! let mut main = Function::new("main", Type::Unit);
//! let value = main.push(Type::Int, Op::Literal(Value::Int(42)));
//! main.push(Type::Unit, Op::Print(value));
//! let module = verify(Program(vec![main]))?;
//! let result = module.run(Profile::default());
//! assert_eq!(result.result?, Value::Unit);
//! assert_eq!(result.output, "42\n");
//! # Ok::<(), Box<Diagnostic>>(())
//! ```
//! ```compile_fail
//! use axl::*;
//! Program(vec![]).run(Profile::default());
//! ```
//! ```compile_fail
//! use axl::*;
//! let forged = VerifiedModule { functions: Default::default() };
//! ```
mod canonical;
pub mod data;
mod diagnostic;
pub mod edit;
mod ir;
mod runtime;
mod verify;

pub use diagnostic::*;
pub use ir::*;
pub use runtime::{CacheStats, IncrementalOutcome, Outcome, Profile};
pub use verify::{VerifiedModule, verify};
pub const SEMANTIC_VERSION: u32 = 1;
