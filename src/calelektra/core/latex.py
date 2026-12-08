"""Equations written in LaTeX: the compiler of CAL-ELEKTRA for the formulas of the laboratory (0.22, ``docs/23``).

A formula (the V/I ratio of a current probe as a function of the frequency, for instance) is written in LaTeX,
as in Word or in a paper::

    0.1 \\cdot \\frac{f}{\\sqrt{f^{2}+1^{2}}} \\cdot \\frac{1}{\\sqrt{1+\\left(\\frac{f}{20\\cdot10^{6}}\\right)^{2}}}

``parse_latex`` compiles it into a tree (``Equation``) that

* is evaluated with numbers or numpy arrays for its variables (``Equation.evaluate(f=…)``);
* is written as an equation of Word (Office Math, OMML: ``Equation.omml()``), as the equations of the reports of
  the laboratory, in the certificates;
* is written again as LaTeX (``Equation.latex()``, normalized) to render it (``render_png``, with the mathtext of
  matplotlib: no TeX installation) in the forms, so what is seen is what was understood;
* is written as plain text (``Equation.text()``: «0.1·f/√(f²+1²)·…») for the record and the logs.

The subset (that of engineering formulas):

* numbers with a decimal point or comma (``0.5``, ``0,5``, ``0{,}5``);
* variables of one letter (``f``, ``x``…; with a subscript, ``f_{c}``), juxtaposed letters are a product;
* ``+ - \\cdot \\times * /`` and juxtaposition (``2\\pi f``); ``^{…}`` and ``_{…}``;
* ``\\frac`` (``\\dfrac``, ``\\tfrac``), ``\\sqrt`` and ``\\sqrt[n]``;
* ``( ) [ ] \\{ \\} | |`` and ``\\left … \\right``; ``{…}`` only groups;
* functions ``\\log`` (base 10, as in electronics; ``\\log_{n}`` any base), ``\\lg``, ``\\ln``, ``\\exp``, ``\\sin``,
  ``\\cos``, ``\\tan``, ``\\arcsin``, ``\\arccos``, ``\\arctan``, ``\\sinh``, ``\\cosh``, ``\\tanh``;
* constants ``\\pi`` and ``\\mathrm{e}``; spaces ``\\,`` ``\\;`` ``\\:`` ``\\!`` ``\\quad`` ``~``;
* ``\\mathrm{…}``, ``\\text{…}``, ``\\operatorname{…}``: names and units (``\\mathrm{dB}``), upright, not evaluated;
* one ``=``: what is before it is the name of the quantity (``V/I = …``), shown and not evaluated.
"""

from __future__ import annotations

import io
import math
import re
from dataclasses import dataclass, field
from typing import Any
from xml.sax.saxutils import escape

import numpy as np


class LatexError(ValueError):
    """A formula that cannot be compiled or evaluated; ``position`` is the character where it fails (or None)."""

    def __init__(self, message: str, position: int | None = None):
        super().__init__(message)
        self.position = position


FUNCTIONS = {
    "log": np.log10,  # base 10, as «20·log(…)» in electronics; \log_{n} for any other base
    "lg": np.log10,
    "ln": np.log,
    "exp": np.exp,
    "sin": np.sin,
    "cos": np.cos,
    "tan": np.tan,
    "arcsin": np.arcsin,
    "arccos": np.arccos,
    "arctan": np.arctan,
    "sinh": np.sinh,
    "cosh": np.cosh,
    "tanh": np.tanh,
}
FRACTIONS = {"frac", "dfrac", "tfrac", "cfrac"}
TEXTS = {"mathrm", "text", "textrm", "operatorname", "mathit", "textit", "mathsf", "mathbf", "textbf"}
SPACES = {",", ";", ":", "!", " ", "quad", "qquad", "enspace", "thinspace"}
CONSTANTS = {"pi": ("π", math.pi)}
TIMES = {"cdot": "⋅", "times": "×", "ast": "∗"}
DIVIDES = {"div": "÷"}
OPENING = {"(": ")", "[": "]", r"\{": r"\}", "|": "|", r"\langle": r"\rangle", "\\lvert": "\\rvert", ".": "."}
DISPLAY = {"(": "(", ")": ")", "[": "[", "]": "]", r"\{": "{", r"\}": "}", "|": "|", r"\langle": "⟨", r"\rangle": "⟩", "\\lvert": "|", "\\rvert": "|", ".": ""}
SYMBOLS = {"·": "cdot", "⋅": "cdot", "×": "times", "−": "-", "–": "-", "÷": "div", "π": "pi"}
SUPERSCRIPTS = str.maketrans("0123456789-+", "⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺")
MATH_FONT = '<w:rPr><w:rFonts w:ascii="Cambria Math" w:hAnsi="Cambria Math"/></w:rPr>'


# ── tokens ─────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class Token:
    kind: str  # num, letter, cmd, sym, end
    value: str
    position: int


_TOKEN = re.compile(r"\s*(?:(\d+(?:[.,]\d+)?|[.,]\d+)|([A-Za-z])|(\\(?:[A-Za-z]+|.))|(\S))", re.S)


def normalize(text: str) -> str:
    """«0{,}5», the decimal comma of LaTeX, as «0,5»; the dollars of an inline formula, out."""
    text = (text or "").strip()
    if len(text) > 1 and text.startswith("$") and text.endswith("$"):
        text = text.strip("$").strip()
    return re.sub(r"(\d)\{,\}(\d)", r"\1,\2", text)


def tokenize(text: str) -> list[Token]:
    tokens, position = [], 0
    while position < len(text):
        match = _TOKEN.match(text, position)
        if match is None:  # only spaces up to the end
            break
        number, letter, command, symbol = match.groups()
        start = match.start(match.lastindex or 0)
        if number is not None:
            tokens.append(Token("num", number, start))
        elif letter is not None:
            tokens.append(Token("letter", letter, start))
        elif command is not None:
            tokens.append(Token("cmd", command[1:], start))
        elif symbol is not None:
            if symbol in SYMBOLS:  # «·», «×», «−» typed instead of their commands
                name = SYMBOLS[symbol]
                tokens.append(Token("sym", "-", start) if name == "-" else Token("cmd", name, start))
            else:
                tokens.append(Token("sym", symbol, start))
        position = match.end()
    tokens.append(Token("end", "", len(text)))
    return tokens


# ── the tree ───────────────────────────────────────────────────────────────
class Node:
    precedence = 100  # of the operator that makes it: to know where the plain text needs brackets

    def evaluate(self, variables: dict[str, Any]) -> Any:  # pragma: no cover - every node defines it
        raise NotImplementedError

    def latex(self) -> str:  # pragma: no cover
        raise NotImplementedError

    def omml(self) -> str:  # pragma: no cover
        raise NotImplementedError

    def text(self) -> str:  # pragma: no cover
        raise NotImplementedError

    def variables(self) -> set[str]:
        return set()


def _run(text: str, upright: bool = False) -> str:
    style = '<m:rPr><m:sty m:val="p"/></m:rPr>' if upright else ""
    space = ' xml:space="preserve"' if text != text.strip() else ""
    return f"<m:r>{style}{MATH_FONT}<m:t{space}>{escape(text)}</m:t></m:r>"


def _inner(node: Node) -> str:
    """The LaTeX of an argument without the braces of its group (\\frac{f}{2}, not \\frac{{f}}{{2}})."""
    return node.content.latex() if isinstance(node, Group) else node.latex()


def _wrap(node: Node, precedence: int) -> str:
    """The plain text of a node, in brackets when it binds less than where it goes."""
    text = node.text()
    return f"({text})" if node.precedence < precedence else text


@dataclass
class Number(Node):
    written: str
    value: float

    def evaluate(self, variables):
        return self.value

    def latex(self):
        return self.written.replace(",", "{,}")

    def omml(self):
        return _run(self.written)

    def text(self):
        return self.written


@dataclass
class Variable(Node):
    name: str  # «f», or «f_c» with a subscript

    def evaluate(self, variables):
        if self.name not in variables:
            known = ", ".join(f"«{name}»" for name in sorted(variables))
            raise LatexError(f"variable «{self.name}» desconocida: " + (f"la fórmula solo puede usar {known}" if known else "la fórmula no admite variables"))
        return variables[self.name]

    def latex(self):
        base, _, sub = self.name.partition("_")
        return f"{base}_{{{sub}}}" if sub else base

    def omml(self):
        base, _, sub = self.name.partition("_")
        if not sub:
            return _run(base)
        return f"<m:sSub><m:e>{_run(base)}</m:e><m:sub>{_run(sub)}</m:sub></m:sSub>"

    def text(self):
        return self.name

    def variables(self):
        return {self.name}


@dataclass
class Text(Node):
    """``\\mathrm{dB}``: a name or a unit, upright; ``\\mathrm{e}`` is Euler's number."""

    content: str
    command: str = "mathrm"

    @property
    def precedence(self):  # type: ignore[override]
        return 20 if re.search(r"[/+\-·\s]", self.content) else 100  # «V/I» in a fraction: (V/I)/(2·50)

    def evaluate(self, variables):
        if self.content.strip() == "e":
            return math.e
        raise LatexError(f"«{self.content}» es texto (un nombre o una unidad), no un número: va antes del «=»")

    def latex(self):
        command = "mathrm" if self.command in ("text", "textrm") else self.command
        return f"\\{command}{{{self.content}}}"

    def omml(self):
        return _run(self.content, upright=True)

    def text(self):
        return self.content


@dataclass
class Constant(Node):
    name: str

    def evaluate(self, variables):
        return CONSTANTS[self.name][1]

    def latex(self):
        return f"\\{self.name}"

    def omml(self):
        return _run(CONSTANTS[self.name][0])

    def text(self):
        return CONSTANTS[self.name][0]


@dataclass
class BinaryOperation(Node):
    operator: str  # + - * /
    left: Node
    right: Node
    symbol: str | None = None  # how it was written: «+», «−», «⋅», «×», «/», «÷», or None (juxtaposition)

    @property
    def precedence(self):  # type: ignore[override]
        return 10 if self.operator in "+-" else 20

    def evaluate(self, variables):
        a, b = self.left.evaluate(variables), self.right.evaluate(variables)
        with np.errstate(divide="ignore", invalid="ignore"):
            if self.operator == "+":
                return a + b
            if self.operator == "-":
                return a - b
            if self.operator == "*":
                return a * b
            return np.divide(a, b) if isinstance(a, np.ndarray) or isinstance(b, np.ndarray) else (a / b if b != 0 else math.nan)

    def latex(self):
        command = {"⋅": "\\cdot ", "×": "\\times ", "÷": "\\div ", "∗": "\\ast "}.get(self.symbol or "")
        if command is not None:
            middle = command
        elif self.symbol is None:
            middle = " "
        else:
            middle = {"−": "-"}.get(self.symbol, self.symbol)
        return f"{self.left.latex()}{middle}{self.right.latex()}"

    def omml(self):
        if self.symbol is None:
            return self.left.omml() + self.right.omml()
        symbol = {"-": "−", "*": "⋅"}.get(self.symbol, self.symbol)
        return self.left.omml() + _run(symbol) + self.right.omml()

    def text(self):
        symbol = {"+": "+", "-": "−"}.get(self.operator) or ("/" if self.operator == "/" else "·")
        left, right = _wrap(self.left, self.precedence), _wrap(self.right, self.precedence + 1)
        if self.symbol is None and not (left[-1:].isdigit() and right[:1].isdigit()) and not isinstance(self.right, Function):
            return left + right  # juxtaposition: 2πf, IL (but 20·log₁₀(…))
        right_precedence = self.precedence + (1 if self.operator in "-/" else 0)  # a − (b + c), a/(b·c)
        return f"{_wrap(self.left, self.precedence)}{symbol}{_wrap(self.right, right_precedence)}"

    def variables(self):
        return self.left.variables() | self.right.variables()


@dataclass
class Negation(Node):
    operand: Node
    sign: str = "-"
    precedence = 15

    def evaluate(self, variables):
        value = self.operand.evaluate(variables)
        return -value if self.sign == "-" else value

    def latex(self):
        return f"{self.sign}{self.operand.latex()}"

    def omml(self):
        return _run("−" if self.sign == "-" else "+") + self.operand.omml()

    def text(self):
        return ("−" if self.sign == "-" else "+") + _wrap(self.operand, 20)

    def variables(self):
        return self.operand.variables()


@dataclass
class Fraction(Node):
    numerator: Node
    denominator: Node
    precedence = 20

    def evaluate(self, variables):
        return BinaryOperation("/", self.numerator, self.denominator).evaluate(variables)

    def latex(self):
        return f"\\frac{{{_inner(self.numerator)}}}{{{_inner(self.denominator)}}}"

    def omml(self):
        return f"<m:f><m:num>{self.numerator.omml()}</m:num><m:den>{self.denominator.omml()}</m:den></m:f>"

    def text(self):
        return f"{_wrap(self.numerator, 21)}/{_wrap(self.denominator, 21)}"

    def variables(self):
        return self.numerator.variables() | self.denominator.variables()


@dataclass
class Power(Node):
    base: Node
    exponent: Node
    precedence = 30

    def evaluate(self, variables):
        base, exponent = self.base.evaluate(variables), self.exponent.evaluate(variables)
        with np.errstate(invalid="ignore", divide="ignore", over="ignore"):
            return np.power(np.asarray(base, dtype=float), exponent) if isinstance(base, np.ndarray) or isinstance(exponent, np.ndarray) else _power(base, exponent)

    @property
    def compound(self) -> bool:
        """A base of several terms ({2f}^{2}, a group): shown in brackets, (2f)², not 2f² (= 2·f²)."""
        inner = self.base.content if isinstance(self.base, Group) else self.base
        return isinstance(inner, (BinaryOperation, Negation, Fraction, Power, Subscript))

    def latex(self):
        base = self.base.content.latex() if isinstance(self.base, Group) else self.base.latex()
        if self.compound:
            base = f"\\left({base}\\right)"
        if not isinstance(self.base, (Number, Variable, Constant, Text, Delimited)) and not self.compound:
            base = f"{{{base}}}"
        return f"{base}^{{{_inner(self.exponent)}}}"

    def omml(self):
        base = self.base.omml()
        if self.compound:
            base = f"<m:d><m:e>{base}</m:e></m:d>"
        return f"<m:sSup><m:e>{base}</m:e><m:sup>{self.exponent.omml()}</m:sup></m:sSup>"

    def text(self):
        exponent = self.exponent.text()
        if re.fullmatch(r"[-+]?\d+", exponent):
            return f"{_wrap(self.base, 31)}{exponent.translate(SUPERSCRIPTS)}"
        return f"{_wrap(self.base, 31)}^{_wrap(self.exponent, 31)}"

    def variables(self):
        return self.base.variables() | self.exponent.variables()


def _power(base: float, exponent: float) -> float:
    try:
        value = base**exponent
    except (OverflowError, ZeroDivisionError):
        return math.nan
    return value if isinstance(value, float | int) else math.nan  # a negative base and a fraction: complex, not a value


@dataclass
class Root(Node):
    radicand: Node
    degree: Node | None = None
    precedence = 40

    def evaluate(self, variables):
        value = np.asarray(self.radicand.evaluate(variables), dtype=float)
        with np.errstate(invalid="ignore"):
            if self.degree is None:
                result = np.sqrt(value)
            else:
                result = np.power(value, 1.0 / float(np.asarray(self.degree.evaluate(variables), dtype=float)))
        return float(result) if result.ndim == 0 else result

    def latex(self):
        degree = f"[{_inner(self.degree)}]" if self.degree is not None else ""
        return f"\\sqrt{degree}{{{_inner(self.radicand)}}}"

    def omml(self):
        if self.degree is None:
            return f'<m:rad><m:radPr><m:degHide m:val="1"/></m:radPr><m:deg/><m:e>{self.radicand.omml()}</m:e></m:rad>'
        return f"<m:rad><m:deg>{self.degree.omml()}</m:deg><m:e>{self.radicand.omml()}</m:e></m:rad>"

    def text(self):
        prefix = "√" if self.degree is None else {"3": "∛", "4": "∜"}.get(self.degree.text(), f"{self.degree.text()}√")
        return f"{prefix}({self.radicand.text()})"

    def variables(self):
        return self.radicand.variables() | (self.degree.variables() if self.degree else set())


@dataclass
class Delimited(Node):
    """Explicit brackets: ``( )``, ``[ ]``, ``\\{ \\}`` or ``| |`` (the absolute value)."""

    content: Node
    opening: str = "("
    closing: str = ")"
    sized: bool = False  # with \\left … \\right
    precedence = 40

    def evaluate(self, variables):
        value = self.content.evaluate(variables)
        return np.abs(value) if DISPLAY.get(self.opening) == "|" else value

    def latex(self):
        if self.sized:
            return f"\\left{self.opening}{self.content.latex()}\\right{self.closing}"
        return f"{self.opening}{self.content.latex()}{self.closing}"

    def omml(self):
        beginning, ending = DISPLAY.get(self.opening, "("), DISPLAY.get(self.closing, ")")
        properties = ""
        if (beginning, ending) != ("(", ")"):
            properties = f'<m:dPr><m:begChr m:val="{escape(beginning)}"/><m:endChr m:val="{escape(ending)}"/></m:dPr>'
        return f"<m:d>{properties}<m:e>{self.content.omml()}</m:e></m:d>"

    def text(self):
        return f"{DISPLAY.get(self.opening, '(')}{self.content.text()}{DISPLAY.get(self.closing, ')')}"

    def variables(self):
        return self.content.variables()


@dataclass
class Group(Node):
    """``{…}``: it only groups (no brackets are shown)."""

    content: Node

    @property
    def precedence(self):  # type: ignore[override]
        return self.content.precedence

    def evaluate(self, variables):
        return self.content.evaluate(variables)

    def latex(self):
        return f"{{{self.content.latex()}}}"

    def omml(self):
        return self.content.omml()

    def text(self):
        return self.content.text()

    def variables(self):
        return self.content.variables()


@dataclass
class Function(Node):
    name: str
    argument: Node
    base: Node | None = None  # \log_{n}
    precedence = 25

    def evaluate(self, variables):
        value = np.asarray(self.argument.evaluate(variables), dtype=float)
        with np.errstate(divide="ignore", invalid="ignore", over="ignore"):
            if self.base is not None:
                result = np.log(value) / np.log(float(np.asarray(self.base.evaluate(variables), dtype=float)))
            else:
                result = FUNCTIONS[self.name](value)
        return float(result) if result.ndim == 0 else result

    def latex(self):
        base = f"_{{{_inner(self.base)}}}" if self.base is not None else ""
        argument = self.argument.latex()
        if not isinstance(self.argument, Delimited):
            argument = f"\\left({argument}\\right)"
        return f"\\{self.name}{base}{argument}"

    def omml(self):
        name = _run(self.name, upright=True)
        if self.base is not None:
            name = f"<m:sSub><m:e>{name}</m:e><m:sub>{self.base.omml()}</m:sub></m:sSub>"
        argument = self.argument.omml() if isinstance(self.argument, Delimited) else f"<m:d><m:e>{self.argument.omml()}</m:e></m:d>"
        return f"<m:func><m:fName>{name}</m:fName><m:e>{argument}</m:e></m:func>"

    def text(self):
        base = self.base.text() if self.base is not None else ""
        base = base.translate(str.maketrans("0123456789", "₀₁₂₃₄₅₆₇₈₉")) if base.isdigit() else (f"_{base}" if base else "")
        argument = self.argument.text() if isinstance(self.argument, Delimited) else f"({self.argument.text()})"
        return f"{self.name}{base}{argument}"

    def variables(self):
        return self.argument.variables() | (self.base.variables() if self.base else set())


@dataclass
class Subscript(Node):
    """A subscript on something that is not a variable or a function (shown, not evaluated)."""

    base: Node
    subscript: Node
    precedence = 30

    def evaluate(self, variables):
        raise LatexError(f"«{self.text()}»: un subíndice solo puede ir en una variable (f_{{c}}) o en \\log_{{n}}")

    def latex(self):
        return f"{{{self.base.latex()}}}_{{{_inner(self.subscript)}}}"

    def omml(self):
        return f"<m:sSub><m:e>{self.base.omml()}</m:e><m:sub>{self.subscript.omml()}</m:sub></m:sSub>"

    def text(self):
        return f"{self.base.text()}_{self.subscript.text()}"


@dataclass
class Equation:
    """A compiled formula: ``name`` (what is before the «=», if any) and ``expression`` (what is evaluated)."""

    source: str
    expression: Node
    name: Node | None = None

    def evaluate(self, **variables: Any) -> Any:
        """The value of the expression: numbers or numpy arrays for its variables (``LatexError`` if one is missing)."""
        values = {key: (np.asarray(value, dtype=float) if isinstance(value, (list, tuple, np.ndarray)) else value) for key, value in variables.items()}
        return self.expression.evaluate(values)

    @property
    def variables(self) -> set[str]:
        return self.expression.variables()

    def latex(self) -> str:
        """The formula again in LaTeX, normalized: what matplotlib renders (and what was understood)."""
        body = self.expression.latex()
        return f"{self.name.latex()} = {body}" if self.name is not None else body

    def text(self) -> str:
        body = self.expression.text()
        return f"{self.name.text()} = {body}" if self.name is not None else body

    def omml(self, display: bool = True, name: str | None = None) -> str:
        """The equation of Word (Office Math). ``name`` (as LaTeX) is written before an «=» when it has none."""
        parts = []
        if self.name is not None:
            parts.append(self.name.omml() + _run("="))
        elif name:
            parts.append(parse_latex(name).expression.omml() + _run("="))
        parts.append(self.expression.omml())
        math_xml = f"<m:oMath>{''.join(parts)}</m:oMath>"
        return f"<m:oMathPara>{math_xml}</m:oMathPara>" if display else math_xml


# ── the parser ─────────────────────────────────────────────────────────────
@dataclass
class _Parser:
    source: str
    tokens: list[Token] = field(default_factory=list)
    index: int = 0

    @property
    def token(self) -> Token:
        return self.tokens[self.index]

    def advance(self) -> Token:
        token = self.tokens[self.index]
        self.index = min(self.index + 1, len(self.tokens) - 1)
        return token

    def error(self, message: str, token: Token | None = None) -> LatexError:
        token = token or self.token
        return LatexError(f"{message} (carácter {token.position + 1})", token.position)

    def expect(self, kind: str, value: str, what: str) -> Token:
        if self.token.kind != kind or self.token.value != value:
            found = "el final" if self.token.kind == "end" else f"«{self._shown(self.token)}»"
            raise self.error(f"falta {what}: se encuentra {found}")
        return self.advance()

    @staticmethod
    def _shown(token: Token) -> str:
        return f"\\{token.value}" if token.kind == "cmd" else token.value

    def skip_spaces(self) -> None:
        while (self.token.kind == "cmd" and self.token.value in SPACES) or (self.token.kind == "sym" and self.token.value == "~"):
            self.advance()

    # equation := [name '='] sum
    def equation(self) -> Equation:
        first = self.sum()
        self.skip_spaces()
        name = None
        if self.token.kind == "sym" and self.token.value == "=":
            self.advance()
            name, first = first, self.sum()
            self.skip_spaces()
            if self.token.kind == "sym" and self.token.value == "=":
                raise self.error("solo puede haber un «=»")
        if self.token.kind != "end":
            raise self.error(f"no se esperaba «{self._shown(self.token)}»")
        return Equation(self.source, first, name)

    def sum(self) -> Node:
        node = self.product()
        while True:
            self.skip_spaces()
            token = self.token
            if token.kind == "sym" and token.value in "+-":
                self.advance()
                node = BinaryOperation(token.value, node, self.product(), "−" if token.value == "-" else "+")
            else:
                return node

    def _starts_atom(self) -> bool:
        token = self.token
        if token.kind in ("num", "letter"):
            return True
        if token.kind == "sym":
            return token.value in "([{|"
        if token.kind == "cmd":
            name = token.value
            return name in FRACTIONS | TEXTS | set(FUNCTIONS) | set(CONSTANTS) | {"sqrt", "left", "{", "langle", "lvert"}
        return False

    def product(self) -> Node:
        node = self.unary()
        while True:
            self.skip_spaces()
            token = self.token
            if token.kind == "cmd" and (token.value in TIMES or token.value in DIVIDES):
                self.advance()
                operator = "/" if token.value in DIVIDES else "*"
                node = BinaryOperation(operator, node, self.unary(), TIMES.get(token.value) or DIVIDES[token.value])
            elif token.kind == "sym" and token.value in "*/":
                self.advance()
                node = BinaryOperation(token.value, node, self.unary(), "⋅" if token.value == "*" else "/")
            elif self._starts_atom() and not (token.kind == "sym" and token.value == "|" and self._closing_bar):
                node = BinaryOperation("*", node, self.unary(), None)  # juxtaposition: 2\pi f
            else:
                return node

    _closing_bar = False

    def unary(self) -> Node:
        self.skip_spaces()
        token = self.token
        if token.kind == "sym" and token.value in "+-":
            self.advance()
            return Negation(self.unary(), token.value)
        return self.power()

    def power(self) -> Node:
        node = self.atom()
        subscript = exponent = None
        while True:
            self.skip_spaces()
            token = self.token
            if token.kind == "sym" and token.value == "^":
                if exponent is not None:
                    raise self.error("doble superíndice: use llaves, {a^{b}}^{c}")
                self.advance()
                exponent = self.argument()
            elif token.kind == "sym" and token.value == "_":
                if subscript is not None:
                    raise self.error("doble subíndice")
                self.advance()
                subscript = self.argument()
            else:
                break
        if subscript is not None:
            if isinstance(node, Variable) and "_" not in node.name:
                node = Variable(f"{node.name}_{subscript.text()}")
            else:
                node = Subscript(node, subscript)
        if exponent is not None:
            node = Power(node, exponent)
        return node

    def argument(self) -> Node:
        """The argument of ^, _, \\frac or \\sqrt: a group {…} or a single number, letter or command."""
        self.skip_spaces()
        token = self.token
        if token.kind == "sym" and token.value == "{":
            self.advance()
            node = self.sum()
            self.skip_spaces()
            self.expect("sym", "}", "«}»")
            return Group(node)
        if token.kind == "num":  # x^23 in LaTeX is x^{2}3: only the first digit
            self.advance()
            digits = token.value
            if len(digits) > 1 and digits[0].isdigit():
                rest = Token("num", digits[1:], token.position + 1)
                self.tokens.insert(self.index, rest)
                digits = digits[0]
            return Number(digits, _number(digits))
        if token.kind == "letter":
            self.advance()
            return Variable(token.value)
        if token.kind == "cmd" and token.value in CONSTANTS:
            self.advance()
            return Constant(token.value)
        if token.kind == "cmd" and (token.value in FRACTIONS or token.value in TEXTS or token.value == "sqrt"):
            return self.atom()
        raise self.error("falta el argumento: use llaves, p. ej. ^{2}")

    def atom(self) -> Node:
        self.skip_spaces()
        token = self.token
        if token.kind == "num":
            self.advance()
            return Number(token.value, _number(token.value))
        if token.kind == "letter":
            self.advance()
            return Variable(token.value)
        if token.kind == "sym" and token.value == "{":
            self.advance()
            node = self.sum()
            self.skip_spaces()
            self.expect("sym", "}", "«}»")
            return Group(node)
        if token.kind == "sym" and token.value in "([":
            self.advance()
            node = self.sum()
            self.skip_spaces()
            closing = OPENING[token.value]
            self.expect("sym", closing, f"«{closing}»")
            return Delimited(node, token.value, closing)
        if token.kind == "sym" and token.value == "|":
            self.advance()
            previous = self._closing_bar
            self._closing_bar = True
            node = self.sum()
            self._closing_bar = previous
            self.skip_spaces()
            self.expect("sym", "|", "la «|» que cierra el valor absoluto")
            return Delimited(node, "|", "|")
        if token.kind == "cmd":
            return self.command()
        if token.kind == "end":
            raise self.error("la fórmula termina antes de tiempo: falta un número, una variable o «(»")
        raise self.error(f"no se esperaba «{self._shown(token)}»: falta un número, una variable o «(»")

    def command(self) -> Node:
        token = self.advance()
        name = token.value
        if name in FRACTIONS:
            numerator = self.argument()
            return Fraction(numerator, self.argument())
        if name == "sqrt":
            self.skip_spaces()
            degree = None
            if self.token.kind == "sym" and self.token.value == "[":
                self.advance()
                degree = self.sum()
                self.skip_spaces()
                self.expect("sym", "]", "«]» del índice de la raíz")
            return Root(self.argument(), degree)
        if name in CONSTANTS:
            return Constant(name)
        if name in TEXTS:
            return Text(self.text_argument(name), name)
        if name in FUNCTIONS:
            return self.function(name)
        if name == "left":
            return self.sized()
        if name == "{":
            node = self.sum()
            self.skip_spaces()
            self.expect("cmd", "}", "«\\}»")
            return Delimited(node, "\\{", "\\}")
        if name in ("langle", "lvert"):
            node = self.sum()
            self.skip_spaces()
            closing = "rangle" if name == "langle" else "rvert"
            self.expect("cmd", closing, f"«\\{closing}»")
            return Delimited(node, f"\\{name}", f"\\{closing}")
        raise self.error(f"comando desconocido «\\{name}»", token)

    def text_argument(self, command: str) -> str:
        """The raw content of \\mathrm{…}: names and units («V/I», «dB»)."""
        self.skip_spaces()
        opening = self.expect("sym", "{", f"«{{» tras \\{command}")
        start = opening.position + 1
        depth = 1
        while depth:
            token = self.advance()
            if token.kind == "end":
                raise self.error(f"falta la «}}» de \\{command}", opening)
            if token.kind == "sym" and token.value == "{":
                depth += 1
            elif token.kind == "sym" and token.value == "}":
                depth -= 1
        end = self.tokens[self.index - 1].position
        return self.source[start:end].strip()

    def function(self, name: str) -> Node:
        base = None
        self.skip_spaces()
        if self.token.kind == "sym" and self.token.value == "_":
            if name not in ("log",):
                raise self.error(f"\\{name} no admite subíndice (solo \\log_{{n}})")
            self.advance()
            base = self.argument()
        self.skip_spaces()
        exponent = None
        if self.token.kind == "sym" and self.token.value == "^":  # \sin^{2} x
            self.advance()
            exponent = self.argument()
        self.skip_spaces()
        if self.token.kind == "cmd" and self.token.value == "left":
            self.advance()
            argument: Node = self.sized()
        elif self.token.kind == "sym" and self.token.value in "([|":
            argument = self.atom()
        else:
            argument = self.power()  # \ln x, \log 2
        node: Node = Function(name, argument, base)
        return Power(node, exponent) if exponent is not None else node

    def sized(self) -> Node:
        """\\left( … \\right): the delimiters are what follows each command."""
        opening = self.delimiter("left")
        node = self.sum()
        self.skip_spaces()
        self.expect("cmd", "right", "\\right")
        closing = self.delimiter("right")
        return Delimited(node, opening, closing, sized=True)

    def delimiter(self, command: str) -> str:
        self.skip_spaces()
        token = self.advance()
        value = f"\\{token.value}" if token.kind == "cmd" else token.value
        if value not in DISPLAY:
            raise self.error(f"\\{command} necesita un delimitador: ( [ \\{{ | o .", token)
        return value


def _number(text: str) -> float:
    return float(text.replace(",", "."))


def parse_latex(text: str) -> Equation:
    """Compile a formula written in LaTeX (``LatexError`` with the place where it fails)."""
    source = normalize(text)
    if not source:
        raise LatexError("la fórmula está vacía", 0)
    parser = _Parser(source, tokenize(source))
    return parser.equation()


# ── rendering ──────────────────────────────────────────────────────────────
def render_png(latex: str, size: float = 14.0, dpi: int = 110, color: str = "#16263d") -> bytes:
    """An image (PNG) of a formula, with the mathtext of matplotlib (no TeX installation): the preview of the forms.
    ``ValueError`` if mathtext does not understand it."""
    from matplotlib import mathtext
    from matplotlib.font_manager import FontProperties

    buffer = io.BytesIO()
    mathtext.math_to_image(f"${latex}$", buffer, prop=FontProperties(size=size), dpi=dpi, format="png", color=color)
    return buffer.getvalue()


def latex_number(value: float) -> str:
    """A number as the formulas of the laboratory write it: 20\\cdot10^{6} for 20 MHz, 0.25, 1."""
    if value == 0 or not math.isfinite(value):
        return f"{value:g}"
    exponent = int(math.floor(math.log10(abs(value))))
    if -3 <= exponent <= 4:
        return f"{value:g}"
    exponent -= exponent % 3  # engineering: 20\cdot10^{6}, 2.5\cdot10^{9}
    mantissa = value / 10**exponent
    return f"{mantissa:g}\\cdot10^{{{exponent}}}"


@dataclass(frozen=True)
class OfficeMath:
    """An equation for a template of Word (docxtpl): ``{{r name }}`` puts its Office Math in the paragraph as it is,
    as the equations of the reports of the laboratory (centered, in its own paragraph, when ``display``)."""

    xml: str

    def __str__(self) -> str:
        return self.xml

    def __html__(self) -> str:
        return self.xml


def office_math(latex: str, display: bool = True) -> OfficeMath:
    """The Office Math of a formula written in LaTeX (``LatexError`` if it does not compile)."""
    return OfficeMath(parse_latex(latex).omml(display))
