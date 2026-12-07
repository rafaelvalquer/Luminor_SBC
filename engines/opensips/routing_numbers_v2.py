"""Bounded number-policy contract for Routing Manager V2."""

from dataclasses import dataclass
from typing import Literal


MAX_DIGITS = 20
CALLER_ID_MAX_DIGITS = 15
MAX_ORIGINAL_LENGTH = 40
MAX_EXPRESSION_LENGTH = 128
MAX_CAPTURES = 9
DIGITS = "0123456789"
SEPARATORS = "().-"
REPRESENTATIONS = ("original", "normalized")

Representation = Literal["original", "normalized"]


class NumberPolicyError(ValueError):
    diagnostic_code = "invalid_number_policy"

    def __init__(self, field, message):
        self.field = field
        self.diagnostic_message = message
        super().__init__(f"{field}: {message}")


def _require_shape(row, field, required):
    if not isinstance(row, dict) or row.keys() != set(required):
        raise NumberPolicyError(field, "expected fields: " + ", ".join(required))


def _read_source(row, field):
    if row["source"] not in REPRESENTATIONS:
        raise NumberPolicyError(f"{field}.source", "expected original or normalized")
    return row["source"]


def _integer(value, field, minimum, maximum):
    if type(value) is not int or not minimum <= value <= maximum:
        raise NumberPolicyError(field, f"must be an integer between {minimum} and {maximum}")
    return value


def _number(value, field, *, formatted=False, allow_empty=False):
    if isinstance(value, str):
        body = value.removeprefix("+")
        alphabet = DIGITS + (SEPARATORS if formatted else "")
        digits = sum(char in DIGITS for char in body)
        limit = MAX_ORIGINAL_LENGTH if formatted else MAX_DIGITS + 1
        if (allow_empty and value == "") or (
            1 <= digits <= MAX_DIGITS and len(value) <= limit
            and all(char in alphabet for char in body)
        ):
            return value
    raise NumberPolicyError(field, "expected a bounded SIP number with ASCII digits")


def read_original_number(value, field):
    return _number(value, field, formatted=True)


def read_egress_number(value, field):
    return _number(value, field)


class _PatternReader:
    """Checks the supported ERE grammar. Matching and capture semantics belong to POSIX."""

    def __init__(self, body, field):
        self.body = body
        self.field = field
        self.offset = 0
        self.captures = 0

    def peek(self):
        return self.body[self.offset:self.offset + 1]

    def take(self):
        token = self.peek()
        self.offset += len(token)
        return token

    def require(self, expected):
        if self.take() != expected:
            self.fail(f"expected {expected}")

    def fail(self, message):
        raise NumberPolicyError(self.field, f"{message} at position {self.offset + 2}")

    def read(self):
        self.sequence()
        if self.peek():
            self.fail("alternation must be enclosed in a capture group")
        return self.captures

    def sequence(self):
        start = self.offset
        while self.peek() and self.peek() not in ")|":
            grouped = self.atom()
            self.repetition(grouped)
        if start == self.offset:
            self.fail("empty expression or alternative")

    def atom(self):
        token = self.take()
        if token == "(":
            self.captures += 1
            if self.captures > MAX_CAPTURES:
                self.fail(f"at most {MAX_CAPTURES} captures are supported")
            self.sequence()
            while self.peek() == "|":
                self.take()
                self.sequence()
            self.require(")")
            return True
        if token == "[":
            self.digit_class()
        elif token == "\\":
            escaped = self.take()
            if not escaped or escaped not in "+().":
                self.fail("only literal plus, parentheses and dot can be escaped")
        elif token not in DIGITS + ".-":
            self.fail("unsupported token")
        return False

    def digit_class(self):
        start = self.offset
        while self.peek() and self.peek() in DIGITS:
            first = self.take()
            if self.peek() == "-":
                self.take()
                last = self.take()
                if not last or last not in DIGITS or last < first:
                    self.fail("invalid digit range")
        if start == self.offset:
            self.fail("expected one or more ASCII digits in class")
        self.require("]")

    def repetition(self, grouped):
        token = self.peek()
        if not token or token not in "?*+{":
            return
        if grouped and token != "?":
            self.fail("capture groups only support optional repetition (?)")
        self.take()
        if token == "{":
            lower = self.bound()
            if self.peek() == ",":
                self.take()
                if self.bound() < lower:
                    self.fail("inverted repetition bounds")
            self.require("}")

    def bound(self):
        start = self.offset
        while self.peek() and self.peek() in DIGITS:
            self.take()
        count = self.body[start:self.offset]
        if not count or len(count) > 2 or int(count) > MAX_ORIGINAL_LENGTH:
            self.fail(f"repetition must be between 0 and {MAX_ORIGINAL_LENGTH}")
        return int(count)


def read_pattern(value, field):
    if (not isinstance(value, str) or not 3 <= len(value) <= MAX_EXPRESSION_LENGTH
        or not value.startswith("^") or not value.endswith("$")):
        raise NumberPolicyError(field, "expected a bounded, anchored POSIX ERE")
    return _PatternReader(value[1:-1], field).read()


@dataclass(frozen=True)
class Substitution:
    expression: str
    pattern: str
    replacement: str

    def native_literal(self):
        # The grammar excludes quotes and slash in the operands. Single quotes
        # preserve the backslashes intended for the textops startup fixup.
        native = self.replacement.replace("$", "\\")
        return f"'/{self.pattern}/{native}/'"


def read_substitution(value, field):
    if not isinstance(value, str) or len(value) > 2 * MAX_EXPRESSION_LENGTH + 3:
        raise NumberPolicyError(field, "expected slash-delimited pattern and replacement without flags")
    parts = value.split("/")
    if len(parts) != 4 or parts[0] or parts[3]:
        raise NumberPolicyError(field, "expected slash-delimited pattern and replacement without flags")
    _, pattern, replacement, _ = parts
    captures = read_pattern(pattern, field)
    if not 1 <= len(replacement) <= MAX_EXPRESSION_LENGTH:
        raise NumberPolicyError(field, "expected a nonempty, bounded replacement")
    offset = int(replacement.startswith("+"))
    if offset == len(replacement):
        raise NumberPolicyError(field, "replacement requires digits or capture references")
    while offset < len(replacement):
        char = replacement[offset]
        if char in DIGITS:
            offset += 1
        elif char == "$" and offset + 1 < len(replacement) and replacement[offset + 1] in DIGITS[1:]:
            if int(replacement[offset + 1]) > captures:
                raise NumberPolicyError(field, "replacement references an undefined capture")
            offset += 2
        else:
            raise NumberPolicyError(field, "replacement supports ASCII digits and $1 through $9")
    return Substitution(value, pattern, replacement)


@dataclass(frozen=True)
class NumberFilter:
    source: Representation
    kind: Literal["any", "exact", "prefix", "length", "regex"]
    value: str = ""
    minimum: int = 1
    maximum: int = MAX_ORIGINAL_LENGTH

    def equivalent_pattern(self):
        if self.kind == "regex":
            return self.value
        if self.kind == "any":
            return f"^.{{1,{MAX_ORIGINAL_LENGTH}}}$"
        if self.kind == "length":
            width = f"{self.minimum}" if self.minimum == self.maximum else f"{self.minimum},{self.maximum}"
            return f"^.{{{width}}}$"
        escaped = "".join(f"\\{char}" if char in "+()." else char for char in self.value)
        return f"^{escaped}{'.*' if self.kind == 'prefix' else ''}$"


def read_filter(row, field):
    fields = {
        "any": (), "exact": ("value",), "prefix": ("value",),
        "length": ("minimum", "maximum"), "regex": ("pattern",),
    }
    kind = row.get("kind") if isinstance(row, dict) else None
    if not isinstance(kind, str) or kind not in fields:
        raise NumberPolicyError(f"{field}.kind", "unsupported filter")
    _require_shape(row, field, ("source", "kind", *fields[kind]))
    source = _read_source(row, field)
    if kind in ("exact", "prefix"):
        value = _number(row["value"], f"{field}.value", formatted=source == "original")
        return NumberFilter(source, kind, value=value)
    if kind == "length":
        limit = MAX_ORIGINAL_LENGTH if source == "original" else MAX_DIGITS + 1
        minimum = _integer(row["minimum"], f"{field}.minimum", 1, limit)
        maximum = _integer(row["maximum"], f"{field}.maximum", minimum, limit)
        return NumberFilter(source, kind, minimum=minimum, maximum=maximum)
    if kind == "regex":
        read_pattern(row["pattern"], f"{field}.pattern")
        return NumberFilter(source, kind, value=row["pattern"])
    return NumberFilter(source, kind)


@dataclass(frozen=True)
class NumberManipulation:
    source: Representation
    kind: Literal["keep", "affix", "replace_prefix", "replace", "regex"]
    strip: int = 0
    prepend: str = ""
    append: str = ""
    prefix: str = ""
    value: str = ""
    regex: Substitution | None = None


def read_manipulation(row, field):
    fields = {
        "keep": (), "affix": ("strip", "prepend", "append"),
        "replace_prefix": ("prefix", "value"), "replace": ("value",), "regex": ("expression",),
    }
    kind = row.get("kind") if isinstance(row, dict) else None
    if not isinstance(kind, str) or kind not in fields:
        raise NumberPolicyError(f"{field}.kind", "unsupported manipulation")
    _require_shape(row, field, ("source", "kind", *fields[kind]))
    source = _read_source(row, field)
    if kind == "affix":
        strip = _integer(row["strip"], f"{field}.strip", 0, MAX_DIGITS)
        prepend = _number(row["prepend"], f"{field}.prepend", allow_empty=True)
        append = _number(row["append"], f"{field}.append", allow_empty=True)
        if append.startswith("+"):
            raise NumberPolicyError(f"{field}.append", "suffix must contain only ASCII digits")
        return NumberManipulation(source, kind, strip=strip, prepend=prepend, append=append)
    if kind == "replace_prefix":
        prefix = _number(row["prefix"], f"{field}.prefix", formatted=source == "original")
        value = _number(row["value"], f"{field}.value", allow_empty=True)
        return NumberManipulation(source, kind, prefix=prefix, value=value)
    if kind == "replace":
        return NumberManipulation(source, kind, value=_number(row["value"], f"{field}.value"))
    if kind == "regex":
        regex = read_substitution(row["expression"], f"{field}.expression")
        return NumberManipulation(source, kind, regex=regex)
    return NumberManipulation(source, kind)
