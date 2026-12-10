use super::lex::{Kind, Token};
use super::{Error, Limits, Result, Span, Syntax};
use axl::{Binary, Type, Unary, Value};
use std::collections::{BTreeMap, BTreeSet};

pub(super) struct Decl<'a> {
    pub name: &'a str,
    pub span: Span,
    pub params: Vec<(&'a str, Option<Type>, Span)>,
    pub result: Option<Type>,
}
pub(super) struct Item<'a> {
    pub header: Option<Decl<'a>>,
    pub body: Expr<'a>,
}
pub(super) struct Expr<'a> {
    pub form: Form<'a>,
    pub children: Vec<Expr<'a>>,
    pub span: Span,
    height: usize,
}
pub(super) enum Form<'a> {
    Value(Value),
    Ref(&'a str),
    Call(&'a str),
    Let(&'a str, Span),
    Print,
    Seq,
    If,
    Unary(Unary),
    Binary(Binary),
}
fn syntax(code: &'static str, s: Span, msg: &'static str) -> Error {
    Error::new("parse", code, Some(s), msg)
}
fn reserved(s: &str) -> bool {
    matches!(
        s,
        "unit"
            | "int"
            | "bool"
            | "str"
            | "if"
            | "print"
            | "seq"
            | "let"
            | "true"
            | "false"
            | "neg"
            | "not"
    )
}
fn is_fn_header(line: &[Token], text: &str) -> bool {
    if line.len() < 3 {
        return false;
    }
    let first = line[0];
    if first.kind != Kind::Word || reserved(first.text(text)) {
        return false;
    }
    if line[1].text(text) != "(" {
        return false;
    }
    let mut depth = 0usize;
    let mut close = None;
    for (idx, tok) in line.iter().enumerate().skip(1) {
        match tok.text(text) {
            "(" => depth += 1,
            ")" => {
                depth = depth.saturating_sub(1);
                if depth == 0 {
                    close = Some(idx);
                    break;
                }
            }
            _ => {}
        }
    }
    let Some(close_idx) = close else {
        return false;
    };
    matches!(
        line.get(close_idx + 1).map(|t| t.text(text)),
        Some("=" | ":")
    )
}

pub(super) fn parse<'a>(
    text: &'a str,
    tokens: &[Token],
    limits: Limits,
    mode: Syntax,
) -> Result<Vec<Item<'a>>> {
    if mode == Syntax::Exp07 {
        return parse_exp07(text, tokens, limits);
    }
    let mut items = vec![];
    let mut nodes = 0;
    let mut implicit = false;
    for line in tokens
        .split(|t| t.kind == Kind::Line)
        .filter(|l| !l.is_empty())
    {
        let at = line[0].span;
        if implicit {
            return Err(syntax(
                "P_ENTRY_ORDER",
                at,
                "Implicit entry must be the final expression",
            ));
        }
        if items.len() >= limits.functions {
            return Err(syntax("F_FUNCTIONS", at, "Function limit exceeded"));
        }
        let mut p = Parser {
            text,
            tokens: line,
            index: 0,
            nodes: &mut nodes,
            limits,
            syntax: mode,
        };
        let has_header = match mode {
            Syntax::Infix => line.iter().any(|t| matches!(t.text(text), ":" | "=")),
            Syntax::Exp04 | Syntax::Exp05 | Syntax::Arbol => is_fn_header(line, text),
            Syntax::Exp07 => unreachable!(),
        };
        let header = if has_header {
            Some(p.signature()?)
        } else {
            implicit = true;
            None
        };
        let body = p.body_expr(1)?;
        if p.index != line.len() {
            return Err(syntax(
                "P_TRAILING",
                p.span(),
                "Unexpected token after body",
            ));
        }
        items.push(Item { header, body });
    }
    Ok(items)
}

/// Two-pass parser for `exp07@1` (fixed-arity prefix):
/// Pass 1 collects all function declarations and parameter arities (supporting forward references
/// and mutual recursion). Pass 2 segments each body deterministically using the discovered arities.
fn parse_exp07<'a>(text: &'a str, tokens: &[Token], limits: Limits) -> Result<Vec<Item<'a>>> {
    let mut nodes = 0usize;
    let mut implicit = false;
    let mut arities: BTreeMap<&'a str, usize> = BTreeMap::new();
    let mut staged: Vec<(Option<Decl<'a>>, &[Token])> = Vec::new();

    for line in tokens
        .split(|t| t.kind == Kind::Line)
        .filter(|l| !l.is_empty())
    {
        let at = line[0].span;
        if implicit {
            return Err(syntax(
                "P_ENTRY_ORDER",
                at,
                "Implicit entry must be the final expression",
            ));
        }
        if staged.len() >= limits.functions {
            return Err(syntax("F_FUNCTIONS", at, "Function limit exceeded"));
        }
        if is_fn_header(line, text) {
            let mut p = Parser {
                text,
                tokens: line,
                index: 0,
                nodes: &mut nodes,
                limits,
                syntax: Syntax::Exp07,
            };
            let decl = p.signature()?;
            if arities.insert(decl.name, decl.params.len()).is_some() {
                return Err(Error::new(
                    "resolve",
                    "N_DUP_FUNCTION",
                    Some(decl.span),
                    "Function defined twice (including implicit entry)",
                ));
            }
            staged.push((Some(decl), &line[p.index..]));
        } else {
            implicit = true;
            staged.push((None, line));
        }
    }

    let mut items = Vec::with_capacity(staged.len());
    for (header, body_tokens) in staged {
        if body_tokens.is_empty() {
            let end = header.as_ref().map_or(0, |d| d.span.end);
            return Err(syntax(
                "P_EOF",
                Span { start: end, end },
                "Expression or delimiter required",
            ));
        }
        let mut locals: BTreeSet<&'a str> = BTreeSet::new();
        if let Some(d) = &header {
            for &(pname, _, _) in &d.params {
                locals.insert(pname);
            }
        }
        let mut p = Parser {
            text,
            tokens: body_tokens,
            index: 0,
            nodes: &mut nodes,
            limits,
            syntax: Syntax::Exp07,
        };
        let body = p.prefix_expr(1, &arities, &mut locals)?;
        if p.index != body_tokens.len() {
            return Err(syntax(
                "P_TRAILING",
                p.span(),
                "Unexpected token after body",
            ));
        }
        items.push(Item { header, body });
    }
    Ok(items)
}
struct Parser<'a, 'b> {
    text: &'a str,
    tokens: &'b [Token],
    index: usize,
    nodes: &'b mut usize,
    limits: Limits,
    syntax: Syntax,
}
impl<'a> Parser<'a, '_> {
    fn peek(&self) -> Option<&'a str> {
        self.tokens.get(self.index).map(|t| t.text(self.text))
    }
    fn span(&self) -> Span {
        self.tokens.get(self.index).map_or_else(
            || {
                let end = self.tokens.last().unwrap().span.end;
                Span { start: end, end }
            },
            |t| t.span,
        )
    }
    fn bump(&mut self) -> Result<Token> {
        let t = self
            .tokens
            .get(self.index)
            .ok_or_else(|| syntax("P_EOF", self.span(), "Expression or delimiter required"))?;
        self.index += 1;
        Ok(*t)
    }
    fn take(&mut self, s: &str) -> bool {
        if self.peek() == Some(s) {
            self.index += 1;
            true
        } else {
            false
        }
    }
    fn need(&mut self, s: &'static str) -> Result<()> {
        if self.take(s) {
            Ok(())
        } else {
            let mut error = syntax("P_EXPECT", self.span(), "Required delimiter missing");
            error.expected_token = Some(s);
            Err(error)
        }
    }
    fn name(&mut self) -> Result<(&'a str, Span)> {
        let t = self.bump()?;
        let s = t.text(self.text);
        if t.kind != Kind::Word || reserved(s) {
            Err(syntax("P_NAME", t.span, "Identifier required"))
        } else {
            Ok((s, t.span))
        }
    }
    fn ty_name(&mut self) -> Result<Type> {
        let t = self.bump()?;
        match t.text(self.text) {
            "int" => Ok(Type::Int),
            "bool" => Ok(Type::Bool),
            "str" => Ok(Type::Str),
            "unit" => Ok(Type::Unit),
            _ => Err(syntax("P_TYPE", t.span, "Unknown type")),
        }
    }
    fn ty(&mut self) -> Result<Option<Type>> {
        if self.take(":") {
            return Ok(Some(self.ty_name()?));
        }
        if self.syntax == Syntax::Infix {
            return Err(Error::new(
                "type",
                "T_SIGNATURE",
                Some(self.span()),
                "Signature requires an explicit type",
            ));
        }
        Ok(None)
    }
    fn signature(&mut self) -> Result<Decl<'a>> {
        let (name, span) = self.name()?;
        self.need("(")?;
        let mut params = Vec::new();
        if self.peek() != Some(")") {
            loop {
                if params.len() >= self.limits.parameters {
                    return Err(syntax(
                        "F_PARAMETERS",
                        self.span(),
                        "Parameter limit exceeded",
                    ));
                }
                let (n, s) = self.name()?;
                let ty = self.ty()?;
                params.push((n, ty, s));
                if !self.take(",") {
                    break;
                }
            }
        }
        self.need(")")?;
        let result = self.ty()?;
        self.need("=")?;
        Ok(Decl {
            name,
            span,
            params,
            result,
        })
    }
    fn node(&mut self, form: Form<'a>, children: Vec<Expr<'a>>, span: Span) -> Result<Expr<'a>> {
        let height = 1 + children.iter().map(|e| e.height).max().unwrap_or(0);
        if height > self.limits.depth {
            return Err(syntax("F_DEPTH", span, "Expression tree too deep"));
        }
        if *self.nodes >= self.limits.nodes {
            return Err(syntax("F_NODES", span, "Module node limit exceeded"));
        }
        *self.nodes += 1;
        Ok(Expr {
            form,
            children,
            span,
            height,
        })
    }
    fn body_expr(&mut self, depth: usize) -> Result<Expr<'a>> {
        match self.syntax {
            Syntax::Infix | Syntax::Exp04 => self.expr(0, depth),
            Syntax::Exp05 => self.exp05_expr(depth),
            Syntax::Arbol => self.tree_expr(depth),
            Syntax::Exp07 => unreachable!(),
        }
    }
    fn parse_negative_int(&mut self, mut span: Span) -> Result<(Value, Span)> {
        let n = self.bump()?;
        span.end = n.span.end;
        let magnitude = n
            .text(self.text)
            .parse::<u64>()
            .ok()
            .filter(|v| *v <= 1 << 63)
            .ok_or_else(|| range_error(span))?;
        let val = Value::Int(if magnitude == 1 << 63 {
            i64::MIN
        } else {
            -(magnitude as i64)
        });
        Ok((val, span))
    }
    fn has_contiguous_number(&self, minus_span: Span) -> bool {
        self.tokens
            .get(self.index)
            .is_some_and(|t| t.kind == Kind::Number && minus_span.end == t.span.start)
    }
    fn prefix_expr(
        &mut self,
        depth: usize,
        arities: &BTreeMap<&'a str, usize>,
        locals: &mut BTreeSet<&'a str>,
    ) -> Result<Expr<'a>> {
        if depth > self.limits.depth {
            return Err(syntax(
                "F_DEPTH",
                self.span(),
                "Parser nesting limit exceeded",
            ));
        }
        let token = self.bump()?;
        let word = token.text(self.text);
        let mut span = token.span;

        // Signed negative integer literal written contiguously (`-42`, `-9223372036854775808`).
        // Separated `- a b` is binary subtraction.
        if word == "-" && self.has_contiguous_number(span) {
            let (val, lit_span) = self.parse_negative_int(span)?;
            return self.node(Form::Value(val), vec![], lit_span);
        }

        if let Some((_, bin_op)) = operator(word) {
            let lhs = self.prefix_expr(depth + 1, arities, locals)?;
            let rhs = self.prefix_expr(depth + 1, arities, locals)?;
            span.end = rhs.span.end;
            return self.node(Form::Binary(bin_op), vec![lhs, rhs], span);
        }

        match word {
            "true" | "false" => self.node(Form::Value(Value::Bool(word == "true")), vec![], span),
            "unit" => self.node(Form::Value(Value::Unit), vec![], span),
            _ if token.kind == Kind::Number => {
                let v = Value::Int(word.parse().map_err(|_| range_error(span))?);
                self.node(Form::Value(v), vec![], span)
            }
            _ if token.kind == Kind::String => {
                let s = serde_json::from_str::<String>(word)
                    .map_err(|_| syntax("L_STRING", span, "Invalid literal"))?;
                self.node(Form::Value(Value::Str(s.into())), vec![], span)
            }
            "neg" => {
                let x = self.prefix_expr(depth + 1, arities, locals)?;
                span.end = x.span.end;
                self.node(Form::Unary(Unary::Neg), vec![x], span)
            }
            "not" => {
                let x = self.prefix_expr(depth + 1, arities, locals)?;
                span.end = x.span.end;
                self.node(Form::Unary(Unary::Not), vec![x], span)
            }
            "print" => {
                let x = self.prefix_expr(depth + 1, arities, locals)?;
                span.end = x.span.end;
                self.node(Form::Print, vec![x], span)
            }
            "seq" => {
                let a = self.prefix_expr(depth + 1, arities, locals)?;
                let b = self.prefix_expr(depth + 1, arities, locals)?;
                span.end = b.span.end;
                self.node(Form::Seq, vec![a, b], span)
            }
            "if" => {
                let c = self.prefix_expr(depth + 1, arities, locals)?;
                let a = self.prefix_expr(depth + 1, arities, locals)?;
                let b = self.prefix_expr(depth + 1, arities, locals)?;
                span.end = b.span.end;
                self.node(Form::If, vec![c, a, b], span)
            }
            "let" => {
                self.need(":")?;
                let (bname, bspan) = self.name()?;
                let init = self.prefix_expr(depth + 1, arities, locals)?;
                let inserted = locals.insert(bname);
                let body = self.prefix_expr(depth + 1, arities, locals)?;
                if inserted {
                    locals.remove(bname);
                }
                span.end = body.span.end;
                self.node(Form::Let(bname, bspan), vec![init, body], span)
            }
            _ if token.kind == Kind::Word => {
                if reserved(word) {
                    return Err(syntax("P_EXPR", span, "Reserved word in expression"));
                }
                if !locals.contains(word)
                    && let Some(&arity) = arities.get(word)
                {
                    let mut args = Vec::with_capacity(arity);
                    for _ in 0..arity {
                        args.push(self.prefix_expr(depth + 1, arities, locals)?);
                    }
                    if let Some(last) = args.last() {
                        span.end = last.span.end;
                    }
                    return self.node(Form::Call(word), args, span);
                }
                self.node(Form::Ref(word), vec![], span)
            }
            _ => Err(syntax("P_EXPR", span, "Expression required")),
        }
    }
    fn tree_expr(&mut self, depth: usize) -> Result<Expr<'a>> {
        if depth > self.limits.depth {
            return Err(syntax(
                "F_DEPTH",
                self.span(),
                "Parser nesting limit exceeded",
            ));
        }
        let token = self.bump()?;
        let word = token.text(self.text);
        let mut span = token.span;

        if word == "(" {
            let op_tok = self.bump()?;
            let op_word = op_tok.text(self.text);
            let (form, arity) = if let Some((_, bin_op)) = operator(op_word) {
                (Form::Binary(bin_op), Some(2))
            } else {
                match op_word {
                    "neg" => (Form::Unary(Unary::Neg), Some(1)),
                    "not" => (Form::Unary(Unary::Not), Some(1)),
                    "print" => (Form::Print, Some(1)),
                    "seq" => (Form::Seq, Some(2)),
                    "if" => (Form::If, Some(3)),
                    "let" => {
                        self.need(":")?;
                        let (bname, bspan) = self.name()?;
                        (Form::Let(bname, bspan), Some(2))
                    }
                    "@" => {
                        let (fname, _) = self.name()?;
                        (Form::Call(fname), None)
                    }
                    _ => return Err(syntax("P_EXPR", op_tok.span, "Tree operator required")),
                }
            };
            let mut args = Vec::new();
            while let Some(next) = self.peek() {
                if next == ")" {
                    break;
                }
                if args.len() >= arity.unwrap_or(self.limits.parameters) {
                    return Err(syntax(
                        if arity.is_some() {
                            "P_ARITY"
                        } else {
                            "F_PARAMETERS"
                        },
                        self.span(),
                        "Too many operands",
                    ));
                }
                args.push(self.tree_expr(depth + 1)?);
            }
            self.need(")")?;
            span.end = self.tokens[self.index - 1].span.end;
            if arity.is_some_and(|n| n != args.len()) {
                return Err(syntax("P_ARITY", span, "Wrong builtin arity"));
            }
            return self.node(form, args, span);
        }

        if word == "-" && self.has_contiguous_number(span) {
            let (val, lit_span) = self.parse_negative_int(span)?;
            return self.node(Form::Value(val), vec![], lit_span);
        }

        let value = match word {
            "true" | "false" => Value::Bool(word == "true"),
            "unit" => Value::Unit,
            _ if token.kind == Kind::Number => {
                Value::Int(word.parse().map_err(|_| range_error(span))?)
            }
            _ if token.kind == Kind::String => Value::Str(
                serde_json::from_str::<String>(word)
                    .map_err(|_| syntax("L_STRING", span, "Invalid literal"))?
                    .into(),
            ),
            _ if token.kind == Kind::Word => {
                if reserved(word) {
                    return Err(syntax("P_EXPR", span, "Reserved word in expression"));
                }
                return self.node(Form::Ref(word), vec![], span);
            }
            _ => return Err(syntax("P_EXPR", span, "Expression required")),
        };
        self.node(Form::Value(value), vec![], span)
    }
    fn exp05_expr(&mut self, depth: usize) -> Result<Expr<'a>> {
        if depth > self.limits.depth {
            return Err(syntax(
                "F_DEPTH",
                self.span(),
                "Parser nesting limit exceeded",
            ));
        }
        // Compact let binding: `id = init ; body` (only when `id` is a non-reserved word followed by `=`)
        if let (Some(t0), Some(t1)) = (self.tokens.get(self.index), self.tokens.get(self.index + 1))
            && t0.kind == Kind::Word
            && !reserved(t0.text(self.text))
            && t1.text(self.text) == "="
        {
            let name = t0.text(self.text);
            let name_span = t0.span;
            self.index += 2;
            let init = self.exp05_tern(depth + 1)?;
            self.need(";")?;
            let body = self.exp05_expr(depth + 1)?;
            let span = Span {
                start: name_span.start,
                end: body.span.end,
            };
            return self.node(Form::Let(name, name_span), vec![init, body], span);
        }
        let first = self.exp05_tern(depth)?;
        if self.take(";") {
            let second = self.exp05_expr(depth + 1)?;
            let span = Span {
                start: first.span.start,
                end: second.span.end,
            };
            return self.node(Form::Seq, vec![first, second], span);
        }
        Ok(first)
    }
    fn exp05_tern(&mut self, depth: usize) -> Result<Expr<'a>> {
        let cond = self.expr(0, depth)?;
        if self.take("?") {
            let then_branch = self.exp05_expr(depth + 1)?;
            self.need(":")?;
            let else_branch = self.exp05_expr(depth + 1)?;
            let span = Span {
                start: cond.span.start,
                end: else_branch.span.end,
            };
            return self.node(Form::If, vec![cond, then_branch, else_branch], span);
        }
        Ok(cond)
    }
    fn expr(&mut self, min: u8, depth: usize) -> Result<Expr<'a>> {
        if depth > self.limits.depth {
            return Err(syntax(
                "F_DEPTH",
                self.span(),
                "Parser nesting limit exceeded",
            ));
        }
        let mut left = self.primary(depth)?;
        while let Some((prec, op)) = self.peek().and_then(operator) {
            if prec < min {
                break;
            }
            self.index += 1;
            let right = self.expr(prec + 1, depth + 1)?;
            let span = Span {
                start: left.span.start,
                end: right.span.end,
            };
            left = self.node(Form::Binary(op), vec![left, right], span)?;
        }
        Ok(left)
    }
    fn primary(&mut self, depth: usize) -> Result<Expr<'a>> {
        let token = self.bump()?;
        let word = token.text(self.text);
        let mut span = token.span;
        let value = match word {
            "(" => {
                let mut expr = self.body_expr(depth + 1)?;
                self.need(")")?;
                expr.span = Span {
                    start: span.start,
                    end: self.tokens[self.index - 1].span.end,
                };
                return Ok(expr);
            }
            "-" if self
                .tokens
                .get(self.index)
                .is_some_and(|t| t.kind == Kind::Number) =>
            {
                let (val, lit_span) = self.parse_negative_int(span)?;
                span = lit_span;
                val
            }
            "-" | "!" => {
                let x = self.expr(7, depth + 1)?;
                span.end = x.span.end;
                return self.node(
                    Form::Unary(if word == "-" { Unary::Neg } else { Unary::Not }),
                    vec![x],
                    span,
                );
            }
            "true" | "false" => Value::Bool(word == "true"),
            "unit" => Value::Unit,
            _ if token.kind == Kind::Number => {
                Value::Int(word.parse().map_err(|_| range_error(span))?)
            }
            _ if token.kind == Kind::String => Value::Str(
                serde_json::from_str::<String>(word)
                    .map_err(|_| syntax("L_STRING", span, "Invalid literal"))?
                    .into(),
            ),
            _ if token.kind == Kind::Word => {
                if !self.take("(") {
                    if reserved(word) {
                        return Err(syntax("P_EXPR", span, "Reserved word in expression"));
                    }
                    return self.node(Form::Ref(word), vec![], span);
                }
                let form = match word {
                    "let" => {
                        let (name, site) = self.name()?;
                        self.need(",")?;
                        Form::Let(name, site)
                    }
                    "if" => Form::If,
                    "seq" => Form::Seq,
                    "print" => Form::Print,
                    _ if reserved(word) => return Err(syntax("P_NAME", span, "Invalid callee")),
                    _ => Form::Call(word),
                };
                let arity = match form {
                    Form::Let(..) | Form::Seq => Some(2),
                    Form::Print => Some(1),
                    Form::If => Some(3),
                    _ => None,
                };
                let mut args = Vec::new();
                if self.peek() != Some(")") {
                    loop {
                        if args.len() >= arity.unwrap_or(self.limits.parameters) {
                            return Err(syntax(
                                if arity.is_some() {
                                    "P_ARITY"
                                } else {
                                    "F_PARAMETERS"
                                },
                                self.span(),
                                "Too many operands",
                            ));
                        }
                        args.push(self.body_expr(depth + 1)?);
                        if !self.take(",") {
                            break;
                        }
                    }
                }
                self.need(")")?;
                span.end = self.tokens[self.index - 1].span.end;
                if arity.is_some_and(|n| n != args.len()) {
                    return Err(syntax("P_ARITY", span, "Wrong builtin arity"));
                }
                return self.node(form, args, span);
            }
            _ => return Err(syntax("P_EXPR", span, "Expression required")),
        };
        self.node(Form::Value(value), vec![], span)
    }
}
fn range_error(s: Span) -> Error {
    Error::new(
        "type",
        "T_LITERAL_RANGE",
        Some(s),
        "Integer outside signed 64-bit range",
    )
}
fn operator(s: &str) -> Option<(u8, Binary)> {
    use Binary::*;
    Some(match s {
        "||" => (1, Or),
        "&&" => (2, And),
        "==" => (3, Eq),
        "!=" => (3, Ne),
        "<" => (4, Lt),
        "<=" => (4, Le),
        ">" => (4, Gt),
        ">=" => (4, Ge),
        "+" => (5, Add),
        "-" => (5, Sub),
        "*" => (6, Mul),
        "/" => (6, Div),
        "%" => (6, Rem),
        _ => return None,
    })
}
