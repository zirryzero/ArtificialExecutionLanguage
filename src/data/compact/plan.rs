//! A single revisioned, linear data plan with bounded successful-prefix reuse.
use super::{DataSession, alias, fields, handle};
use crate::data::{DataError, MAX_BYTES, MAX_STAGES, Result, apply, error, parse, validate};
use serde_json::{Value as Json, json};

const MAX_CACHE_BYTES: usize = 262_144;
const MAX_PAGE_ITEMS: usize = 100;

#[derive(Clone, Debug)]
struct Stage {
    id: u32,
    args: Json,
}

#[derive(Debug)]
struct Plan {
    input: u32,
    stages: Vec<Stage>,
    cache: Vec<(Json, usize)>,
}

#[derive(Debug)]
pub(super) struct PlanState {
    revision: u32,
    next: u32,
    active: Option<Plan>,
    stats: Option<(usize, usize)>,
}

impl Default for PlanState {
    fn default() -> Self {
        Self {
            revision: 0,
            next: 1,
            active: None,
            stats: None,
        }
    }
}

impl PlanState {
    pub(super) fn invalidate_cache(&mut self) {
        if let Some(plan) = &mut self.active {
            plan.cache.clear();
        }
        self.stats = None;
    }

    pub(super) fn invalidate_input(&mut self, id: u32) {
        if self.active.as_ref().is_some_and(|p| p.input == id) {
            self.invalidate_cache();
        }
    }

    fn revision(&self, raw: &str) -> Result<u32> {
        let rev: u32 = raw.parse().map_err(|_| error("D_REVISION"))?;
        if rev.to_string() != raw || rev != self.revision {
            return Err(error("D_STALE"));
        }
        Ok(rev)
    }
}

fn decode(raw: &str) -> Result<Json> {
    let raw = raw.trim_ascii();
    let (op, args) = raw.split_once(' ').unwrap_or((raw, ""));
    let op = alias(op).ok_or_else(|| error("D_OPERATION"))?;
    let args = parse(&format!("[{args}]"))?;
    let args = args.as_array().ok_or_else(|| error("D_ARITY"))?;
    let arity = match op {
        "get" | "select" | "split" | "join" | "contains" | "assert" | "exists" => 1,
        "set" | "filter" | "replace" | "count_by" => 2,
        "sum_by" | "min_by" | "max_by" => 3,
        _ => 0,
    };
    if args.len() != arity {
        return Err(error("D_ARITY"));
    }
    let mut stage = vec![json!(op)];
    stage.extend(args.iter().cloned());
    Ok(Json::Array(stage))
}

fn decode_one(raw: &str) -> Result<Json> {
    if fields(raw)?.len() != 1 {
        return Err(error("D_COMMAND"));
    }
    decode(raw)
}

fn input_id(raw: &str) -> Result<u32> {
    handle(raw.strip_prefix('@').ok_or_else(|| error("D_HANDLE"))?)
}

fn position(stages: &[Stage], raw: &str) -> Result<usize> {
    let id = handle(raw)?;
    stages
        .iter()
        .position(|s| s.id == id)
        .ok_or_else(|| error("D_STAGE"))
}

impl DataSession {
    fn validate_plan(&self, input: u32, stages: &[Stage]) -> Result<()> {
        if stages.len() > MAX_STAGES {
            return Err(error("D_LIMIT"));
        }
        let data = &self
            .entries
            .get(&input)
            .ok_or_else(|| error("D_HANDLE"))?
            .value;
        let args = Json::Array(vec![
            data.clone(),
            Json::Array(stages.iter().map(|s| s.args.clone()).collect()),
        ]);
        validate(&args)
    }

    fn create_plan(&mut self, raw: &str) -> Result<Json> {
        let (rev, body) = raw.split_once(' ').ok_or_else(|| error("D_COMMAND"))?;
        let next_rev = self
            .plan
            .revision(rev)?
            .checked_add(1)
            .ok_or_else(|| error("D_REVISION"))?;
        let parts = fields(body)?;
        let (input, stages) = parts.split_first().ok_or_else(|| error("D_COMMAND"))?;
        let input = input_id(input.trim_ascii())?;
        let mut next = self.plan.next;
        let mut decoded = Vec::new();
        for (index, raw) in stages.iter().enumerate() {
            let args = decode(raw).map_err(|mut e| {
                e.stage = Some(index);
                e
            })?;
            decoded.push(Stage { id: next, args });
            next = next.checked_add(1).ok_or_else(|| error("D_STAGE"))?;
        }
        self.validate_plan(input, &decoded)?;
        self.plan.active = Some(Plan {
            input,
            stages: decoded,
            cache: Vec::new(),
        });
        self.plan.revision = next_rev;
        self.plan.next = next;
        self.plan.stats = None;
        Ok(json!(next_rev))
    }

    fn edit_plan(&mut self, op: &str, raw: &str) -> Result<Json> {
        let (rev, rest) = raw.split_once(' ').ok_or_else(|| error("D_COMMAND"))?;
        let next_rev = self
            .plan
            .revision(rev)?
            .checked_add(1)
            .ok_or_else(|| error("D_REVISION"))?;
        let plan = self.plan.active.as_ref().ok_or_else(|| error("D_PLAN"))?;
        let (id, body) = rest.split_once(' ').unwrap_or((rest, ""));
        let index = if op == "pa" && id == "0" {
            plan.stages.len()
        } else {
            position(&plan.stages, id)?
        };
        let mut candidate = plan.stages.clone();
        let mut next = self.plan.next;
        match op {
            "pe" => candidate[index].args = decode_one(body)?,
            "pa" => {
                candidate.insert(
                    index,
                    Stage {
                        id: next,
                        args: decode_one(body)?,
                    },
                );
                next = next.checked_add(1).ok_or_else(|| error("D_STAGE"))?;
            }
            "pd" if body.is_empty() => {
                candidate.remove(index);
            }
            _ => return Err(error("D_COMMAND")),
        }
        self.validate_plan(plan.input, &candidate)?;
        let plan = self.plan.active.as_mut().expect("validated plan");
        plan.cache.truncate(index);
        plan.stages = candidate;
        self.plan.revision = next_rev;
        self.plan.next = next;
        self.plan.stats = None;
        Ok(json!(next_rev))
    }

    fn run_plan(&mut self, raw: &str, save: bool) -> Result<Json> {
        self.plan.revision(raw)?;
        let plan = self.plan.active.as_mut().ok_or_else(|| error("D_PLAN"))?;
        let input = &self
            .entries
            .get(&plan.input)
            .ok_or_else(|| error("D_HANDLE"))?
            .value;
        let reused = plan.cache.len();
        let mut current = plan
            .cache
            .last()
            .map_or_else(|| input.clone(), |(v, _)| v.clone());
        let mut bytes: usize = plan.cache.iter().map(|(_, n)| n).sum();
        let mut evaluated = 0;
        self.plan.stats = None;
        for (index, stage) in plan.stages.iter().enumerate().skip(reused) {
            evaluated += 1;
            let result = {
                let args = stage.args.as_array().expect("validated stage");
                let mut values = vec![current];
                values.extend_from_slice(&args[1..]);
                apply(args[0].as_str().expect("validated operation"), &values)
            };
            self.plan.stats = Some((evaluated, reused));
            current = result.map_err(|mut e: DataError| {
                e.stage = Some(index);
                e
            })?;
            let size = current.to_string().len();
            if plan.cache.len() == index && size <= MAX_CACHE_BYTES - bytes {
                plan.cache.push((current.clone(), size));
                bytes += size;
            }
        }
        self.plan.stats = Some((evaluated, reused));
        if save {
            self.store(current)
        } else {
            Ok(current)
        }
    }

    fn inspect_plan(&self) -> Result<Json> {
        let plan = self.plan.active.as_ref().ok_or_else(|| error("D_PLAN"))?;
        Ok(json!([
            self.plan.revision,
            plan.input,
            plan.stages.iter().map(|s| s.id).collect::<Vec<_>>()
        ]))
    }

    fn inspect_stage(&self, raw: &str) -> Result<Json> {
        let plan = self.plan.active.as_ref().ok_or_else(|| error("D_PLAN"))?;
        Ok(plan.stages[position(&plan.stages, raw)?].args.clone())
    }

    fn page(&self, raw: &str) -> Result<Json> {
        let words: Vec<_> = raw.split_ascii_whitespace().collect();
        let [id, offset, limit] = words.as_slice() else {
            return Err(error("D_COMMAND"));
        };
        let entry = self
            .entries
            .get(&input_id(id)?)
            .ok_or_else(|| error("D_HANDLE"))?;
        let items = entry.value.as_array().ok_or_else(|| error("D_TYPE"))?;
        let offset: usize = offset.parse().map_err(|_| error("D_COMMAND"))?;
        let limit: usize = limit.parse().map_err(|_| error("D_COMMAND"))?;
        if limit == 0 || limit > MAX_PAGE_ITEMS || offset > items.len() {
            return Err(error("D_LIMIT"));
        }
        let end = offset.saturating_add(limit).min(items.len());
        let result = Json::Array(items[offset..end].to_vec());
        if result.to_string().len() > MAX_BYTES {
            return Err(error("D_LIMIT"));
        }
        Ok(result)
    }

    fn metadata(&self, raw: &str) -> Result<Json> {
        let entry = self
            .entries
            .get(&input_id(raw)?)
            .ok_or_else(|| error("D_HANDLE"))?;
        let (kind, count) = match &entry.value {
            Json::Array(v) => ("array", v.len()),
            Json::Object(v) => ("object", v.len()),
            Json::String(v) => ("string", v.chars().count()),
            _ => ("scalar", 1),
        };
        Ok(json!([kind, count, entry.bytes]))
    }

    pub(super) fn plan_command(&mut self, request: &str) -> Option<Result<Json>> {
        let (op, raw) = request.split_once(' ').unwrap_or((request, ""));
        Some(match op {
            "plan" => self.create_plan(raw),
            "pe" | "pa" | "pd" => self.edit_plan(op, raw),
            "pr" => self.run_plan(raw, false),
            "pv" => self.run_plan(raw, true),
            "pi" if raw.is_empty() => self.inspect_plan(),
            "ps" => self.inspect_stage(raw),
            "pm" if raw.is_empty() => Ok(json!(self.plan.stats)),
            "meta" => self.metadata(raw),
            "page" => self.page(raw),
            _ => return None,
        })
    }
}
