use super::lex::{Kind, Token};
use super::{Error, Limits, Result, Span, Syntax};
use axl::{Binary, Type, Unary, Value};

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
            Syntax::Exp04 | Syntax::Exp05 => is_fn_header(line, text),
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
        }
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
                let n = self.bump()?;
                span.end = n.span.end;
                let magnitude = n
                    .text(self.text)
                    .parse::<u64>()
                    .ok()
                    .filter(|v| *v <= 1 << 63)
                    .ok_or_else(|| range_error(span))?;
                Value::Int(if magnitude == 1 << 63 {
                    i64::MIN
                } else {
                    -(magnitude as i64)
                })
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
