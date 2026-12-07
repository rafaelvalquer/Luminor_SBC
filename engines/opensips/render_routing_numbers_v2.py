"""Lower validated Routing Manager V2 number rules to OpenSIPS script."""

import re

from routing_numbers_v2 import MAX_DIGITS, MAX_ORIGINAL_LENGTH, NumberFilter, NumberManipulation


CALLER_ID_MAX_DIGITS = 15
_SAVED_URI = "routing_v2_saved_uri"


def _variable(name):
    if not isinstance(name, str) or not re.fullmatch(r"[a-z][a-z0-9_]*", name):
        raise ValueError("invalid internal routing variable name")
    return f"$var({name})"


def _length(name):
    return f"$(var({name}){{s.len}})"


def _slice(name, offset, width):
    return f"$(var({name}){{s.substr,{offset},{width}}})"


def _prefix_test(name, value):
    width = len(value)
    return f'({_length(name)} >= {width} && {_slice(name, 0, width)} == "{value}")'


def render_number_filter(rule: NumberFilter, source_name: str) -> str:
    """Return a condition over the selected, already validated input representation."""
    source = _variable(source_name)
    if rule.kind == "exact":
        condition = f'{source} == "{rule.value}"'
    elif rule.kind == "prefix":
        condition = _prefix_test(source_name, rule.value)
    elif rule.kind == "length":
        length = _length(source_name)
        if rule.minimum == rule.maximum:
            condition = f"{length} == {rule.minimum}"
        else:
            condition = f"({length} >= {rule.minimum} && {length} <= {rule.maximum})"
    elif rule.kind == "regex":
        condition = f"{source} =~ '{rule.value}'"
    else:
        return f"{source} != NULL"
    if rule.source == "normalized":
        return f"({source} != NULL && ({condition}))"
    return condition


def _dialable(source, max_digits):
    return f'({source} =~ "^[+]?[0-9]{{1,{max_digits}}}$")'


def render_number_input_guard(source_name: str, *, original: bool) -> str:
    """Validate a number before filtering or embedding it in a scratch SIP URI."""
    source = _variable(source_name)
    if not original:
        return f"({source} != NULL && {_dialable(source, MAX_DIGITS)})"
    return (
        f"({_length(source_name)} <= {MAX_ORIGINAL_LENGTH}"
        f' && {source} =~ "^[+]?[0-9().-]+$"'
        f' && {source} =~ "^([^0-9]*[0-9]){{1,{MAX_DIGITS}}}[^0-9]*$")'
    )


def _with_affixes(prepend, middle, append):
    parts = [f'"{literal}"' if literal else "" for literal in (prepend, append)]
    return " + ".join(part for part in (parts[0], middle, parts[1]) if part)


def _affix(rule, source_name, output):
    source = _variable(source_name)
    if not rule.strip:
        return [f"{output} = {_with_affixes(rule.prepend, source, rule.append)};"]
    tail = _slice(source_name, rule.strip, 0)
    return [
        f'if ({source} =~ "^[0-9]{{{rule.strip}}}") {{',
        f'    if ({_length(source_name)} == {rule.strip}) {{',
        f'        {output} = "{rule.prepend + rule.append}";',
        '    } else {',
        f'        {output} = {_with_affixes(rule.prepend, tail, rule.append)};',
        '    }',
        '} else {',
        f'    {output} = NULL;',
        '}',
    ]


def _replace_prefix(rule, source_name, output):
    width = len(rule.prefix)
    tail = _with_affixes(rule.value, _slice(source_name, width, 0), "")
    return [
        f'if ({_prefix_test(source_name, rule.prefix)}) {{',
        f'    if ({_length(source_name)} == {width}) {{',
        f'        {output} = "{rule.value}";',
        '    } else {',
        f'        {output} = {tail};',
        '    }',
        '}',
    ]


def _subst_user(pattern, native_literal, source, output):
    saved = _variable(_SAVED_URI)
    return [
        f"if ({source} =~ '{pattern}') {{",
        f'    {saved} = $ru;',
        f'    $ru = "sip:" + {source} + "@127.0.0.1";',
        f'    if (subst_user({native_literal})) {{',
        f'        {output} = $rU;',
        '    } else {',
        f'        {output} = NULL;',
        '    }',
        f'    $ru = {saved};',
        f'    {saved} = NULL;',
        '}',
    ]


def render_remove_number_separators(separators, source_name, output_name):
    """Use the same static native substitution as V2 egress operations."""
    if not re.fullmatch(r"-?\.?\(?\)?", separators) or not separators:
        raise ValueError("expected canonical visual separators")
    pattern = f"[{separators}]"
    return _subst_user(pattern, f"'/{pattern}//g'", _variable(source_name), _variable(output_name))


def render_number_manipulation(rule: NumberManipulation, source_name: str, output_name: str, *,
                               max_digits: int = MAX_DIGITS) -> list[str]:
    """Render an operation on the original or normalized input. NULL means reject the attempt."""
    source, output = _variable(source_name), _variable(output_name)
    if source_name == output_name or _SAVED_URI in (source_name, output_name):
        raise ValueError("source, output and scratch URI must use distinct routing variables")
    if type(max_digits) is not int or max_digits not in (CALLER_ID_MAX_DIGITS, MAX_DIGITS):
        raise ValueError("unsupported egress number limit")
    lines = [f"{output} = NULL;", f"if ({render_number_input_guard(source_name, original=rule.source == 'original')}) {{",
             f"    {output} = {source};"]
    if rule.kind == "affix":
        operation = _affix(rule, source_name, output)
    elif rule.kind == "replace_prefix":
        operation = _replace_prefix(rule, source_name, output)
    elif rule.kind == "replace":
        operation = [f'{output} = "{rule.value}";']
    elif rule.kind == "regex":
        substitution = rule.regex
        operation = _subst_user(substitution.pattern, substitution.native_literal(), source, output)
    else:
        operation = []
    lines.extend(f"    {line}" for line in operation)
    lines.extend([f"    if (!{_dialable(output, max_digits)}) {{", f"        {output} = NULL;", "    }", "}"])
    return lines
