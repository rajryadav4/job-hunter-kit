"""Change values in a TOML file's text while keeping its comments, order and every other line (config.toml,
answers.toml). Only plain `key = value` lines inside `[section]` tables are touched; `[[rule]]` arrays are left alone."""
import json
import re
import tomllib


def fmt(value):
    """A TOML value: strings as basic strings, lists of strings/numbers, booleans, numbers."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return repr(value)
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(fmt(v) for v in value) + "]"
    return json.dumps(str(value), ensure_ascii=False)  # a valid TOML basic string


def _sections(lines):
    """[(name, start, end)] of each [table] (end = index after its last line); "" for keys before the first table."""
    out, cur, start = [], "", 0
    for i, line in enumerate(lines):
        m = re.match(r"\s*(\[\[?)([^\]]+)\]\]?\s*(#.*)?$", line)
        if m:
            out.append((cur, start, i))
            cur, start = (m.group(2).strip() if m.group(1) == "[" else "[[" + m.group(2).strip()), i
    out.append((cur, start, len(lines)))
    return out


def set_value(text, section, key, value):
    """text with `key = value` set inside [section] (added at the section's end, or a new section at the file's end)."""
    lines = text.splitlines(keepends=True)
    if lines and not lines[-1].endswith("\n"):
        lines[-1] += "\n"
    new = f"{key} = {fmt(value)}"
    for name, start, end in _sections(lines):
        if name != section:
            continue
        for i in range(start, end):
            m = re.match(rf"(\s*){re.escape(key)}\s*=", lines[i])
            if m and not _in_multiline(lines, start, i):
                if _value_spans(lines, i):  # a value written over several lines: replace them all
                    j = i
                    while j < end and not _closes(lines, i, j):
                        j += 1
                    del lines[i + 1:j + 1]
                comment = _comment(lines[i])
                lines[i] = m.group(1) + new + (comment if comment else "") + "\n"
                return "".join(lines)
        last = end
        while last > start + 1 and not lines[last - 1].strip():
            last -= 1
        lines.insert(last, new + "\n")
        return "".join(lines)
    return "".join(lines) + ("" if not lines or lines[-1].strip() == "" else "\n") + f"[{section}]\n{new}\n"


def _comment(line):
    """The trailing # comment of a key line (outside strings), or ""."""
    s, in_str, quote = line.rstrip("\n"), False, ""
    for i, ch in enumerate(s):
        if in_str:
            if ch == "\\" and quote == '"':
                continue
            if ch == quote and (i == 0 or s[i - 1] != "\\" or quote == "'"):
                in_str = False
        elif ch in "\"'":
            in_str, quote = True, ch
        elif ch == "#":
            j = i
            while j > 0 and s[j - 1] in " \t":
                j -= 1
            return s[j:]
    return ""


def _value_spans(lines, i):
    v = lines[i].split("=", 1)[1]
    v = v[:len(v) - len(_comment(lines[i]))] if _comment(lines[i]) else v
    return v.count("[") > v.count("]") or v.strip().startswith(('"""', "'''")) and v.count('"""') + v.count("'''") < 2


def _closes(lines, i, j):
    try:
        tomllib.loads("".join(lines[i:j + 1]))
        return True
    except Exception:
        return False


def _in_multiline(lines, start, i):
    try:
        tomllib.loads("".join(l for l in lines[start + 1:i] if not re.match(r"\s*\[", l)))
        return False
    except Exception:
        return True


def remove_sections(text, prefix):
    """text without the [tables] whose name starts with prefix (each table's header line to the line before the next
    table header; comments inside go with it)."""
    lines = text.splitlines(keepends=True)
    drop = set()
    for name, start, end in _sections(lines):
        if name.startswith(prefix) and not name.startswith("[["):
            drop.update(range(start, end))
    return "".join(l for i, l in enumerate(lines) if i not in drop)


def set_many(text, values):
    """values: {"section.key": value} (section may contain dots: "address.home.city" -> [address.home] city)."""
    for path, v in values.items():
        section, key = path.rsplit(".", 1)
        text = set_value(text, section, key, v)
    tomllib.loads(text)  # still valid
    return text
