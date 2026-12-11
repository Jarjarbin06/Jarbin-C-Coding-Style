# Every token kind of the frontend: names, keywords, soft keywords, numbers, strings, f-strings, operators.
import re as regex  # type: ignore[import]

number = 0x_ff + 0o17 + 0b1010 + 1_000_000 + 3.14e-10 + 2j + .5
text = 'single' "double" '''triple single''' """triple double"""
raw = r"\d+" + rb"\x00".decode() + b"bytes".decode() + u"unicode"
formatted = f"{number:>10} {{literal}} {text!r} {'nested'} {number=}"
spec = f"{number:{10}.{2}}" f'{{' f'}}' rf"\{{{raw}}}"
multi = f"""first {number}
second {{ {text}
third"""
values = [1, 2, 3]
values[1:2] = values[::2]
total = (number
         + 1)
result = number \
    if number else 0
flag = not number and (number or None) is not None
number += 1; number -= 1
number **= 2
number //= 3
number @ number if False else number
power = -number ** ~1 << 2 >> 1 & 3 | 4 ^ 5
check = 1 < 2 <= 3 != 4 == 4 >= 3 > 2
items: dict[str, int] = {}  # type: dict[str, int]
match = 1
case = 2
type = 3
_ = match + case + type
ellipsis = ...
arrow = lambda: (yield)
