"""Conservative C# conditional compilation for the text probes. Preserve source offsets."""
import re


def condition(expr, symbols, absent, complete):
    """Evaluate only C# preprocessor operators. None means the build symbols are unknown."""
    tokens = re.findall(r"&&|\|\||==|!=|\w+|\S", expr)
    pos = 0
    rank = {"||": 1, "&&": 2, "==": 3, "!=": 3}

    def parse(minimum):
        nonlocal pos
        if pos == len(tokens):
            raise ValueError("条件编译表达式不完整")
        token = tokens[pos]
        pos += 1
        if token == "!":
            value = parse(4)
            value = None if value is None else not value
        elif token == "(":
            value = parse(1)
            if pos == len(tokens) or tokens[pos] != ")":
                raise ValueError("条件编译括号不匹配")
            pos += 1
        elif token.isidentifier():
            value = (True if token == "true" or token in symbols else False
                     if token == "false" or token in absent or complete else None)
        else:
            raise ValueError("未知条件编译表达式 " + expr)
        while pos < len(tokens) and rank.get(tokens[pos], 0) >= minimum:
            op = tokens[pos]
            pos += 1
            other = parse(rank[op] + 1)
            if op == "&&":
                value = False if False in (value, other) else None if None in (value, other) else True
            elif op == "||":
                value = True if True in (value, other) else None if None in (value, other) else False
            else:
                value = None if None in (value, other) else (value == other) == (op == "==")
        return value

    result = parse(1)
    if pos != len(tokens):
        raise ValueError("未知条件编译表达式 " + expr)
    return result


def active_source(text, defines=None, notes=None, source=""):
    """Mask inactive or uncertain branches. Never infer main-package macros from GameEx."""
    if "#" not in text:
        return text
    symbols, absent = set(defines or ()), set()
    stack, output = [], []
    active = True
    # Mask multiline comments and strings before identifying actual directives.
    masked = re.sub(r'//[^\n]*|/\*.*?\*/|@"(?:""|[^"])*"|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'',
                    lambda m: re.sub(r"[^\n]", " ", m[0]), text, flags=re.S)
    for number, (line, code) in enumerate(zip(text.split("\n"), masked.split("\n")), 1):
        directive = re.match(r"\s*#\s*(if|elif|else|endif|define|undef)\b(.*)", code)
        output.append(line if active and not directive else " " * len(line))
        if not directive:
            continue
        op, arg = directive[1], directive[2].strip()
        if op in ("define", "undef"):
            if active:
                symbols.discard(arg)
                absent.discard(arg)
                (symbols if op == "define" else absent).add(arg)
            continue
        if op == "if":
            stack.append([active, False])
        if not stack:
            raise ValueError(f"{source}:{number} 条件编译结构错误")
        if op == "endif":
            active = stack.pop()[0]
            continue
        parent, taken = stack[-1]
        active = False
        if not parent or taken:
            continue
        value = True if op == "else" else condition(arg, symbols, absent, defines is not None)
        if value is None:
            if notes is not None:
                notes.append(f"{source}:{number} 宏未知，跳过未确定分支 {arg}")
            stack[-1][1] = True
        elif value:
            active = True
            stack[-1][1] = True
    if stack:
        raise ValueError(f"{source} 未闭合条件编译")
    return "\n".join(output)
