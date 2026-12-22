# After: PyFix 3.3.0, same cases

Passed 63 of 63

## nested_loops_flat: PASS
Input:
```python
for i in range(3)
for j in range(2)
print(i, j)
```
Actual:
```python
for i in range(3):
    for j in range(2):
        print(i, j)
```
Expected:
```python
for i in range(3):
    for j in range(2):
        print(i, j)
```

## nested_then_independent: PASS
Input:
```python
for i in range(2):
for j in range(2):
print(i, j)
print("Finished")
```
Actual:
```python
for i in range(2):
    for j in range(2):
        print(i, j)
print("Finished")
```
Expected:
```python
for i in range(2):
    for j in range(2):
        print(i, j)
print("Finished")
```

## loop_then_assignment: PASS
Input:
```python
for i in range(3):
print(i)
total = 100
```
Actual:
```python
for i in range(3):
    print(i)
total = 100
```
Expected:
```python
for i in range(3):
    print(i)
total = 100
```

## square_bracket_eof: PASS
Input:
```python
numbers = [10, 20, 30
```
Actual:
```python
numbers = [10, 20, 30]
```
Expected:
```python
numbers = [10, 20, 30]
```

## paren_eof: PASS
Input:
```python
result = (10 + 20
```
Actual:
```python
result = (10 + 20)
```
Expected:
```python
result = (10 + 20)
```

## brace_eof: PASS
Input:
```python
person = {"name": "Aditya", "age": 15
```
Actual:
```python
person = {"name": "Aditya", "age": 15}
```
Expected:
```python
person = {"name": "Aditya", "age": 15}
```

## nested_missing_paren: PASS
Input:
```python
result = ([10, 20, (30 + 40)]
```
Actual:
```python
result = ([10, 20, (30 + 40)])
```
Expected:
```python
result = ([10, 20, (30 + 40)])
```

## missing_inside_brace: PASS
Input:
```python
p = {"name": "Alex", "s": [10, 20, (30 + 40)}
```
Actual:
```python
p = {"name": "Alex", "s": [10, 20, (30 + 40)]}
```
Expected:
```python
p = {"name": "Alex", "s": [10, 20, (30 + 40)]}
```

## identifier_typo: PASS
Input:
```python
total = 100
tax = 18
final_price = total + tax
print(final_prize)
```
Actual:
```python
total = 100
tax = 18
final_price = total + tax
print(final_price)
```
Expected:
```python
total = 100
tax = 18
final_price = total + tax
print(final_price)
```

## multiple_errors: PASS
Input:
```python
for i in range(3)
    if i > 0
        print("Number:", i

total = 100
tax = 18
final_price = total + tax
print(final_prize)
```
Actual:
```python
for i in range(3):
    if i > 0:
        print("Number:", i)

total = 100
tax = 18
final_price = total + tax
print(final_price)
```
Expected:
```python
for i in range(3):
    if i > 0:
        print("Number:", i)

total = 100
tax = 18
final_price = total + tax
print(final_price)
```

## if_in_for_flat: PASS
Input:
```python
for n in [1, 2]
if n
print(n)
```
Actual:
```python
for n in [1, 2]:
    if n:
        print(n)
```
Expected:
```python
for n in [1, 2]:
    if n:
        print(n)
```

## def_loop_flat: PASS
Input:
```python
def f()
for q in (1, 2)
print(q)
f()
```
Actual:
```python
def f():
    for q in (1, 2):
        print(q)
f()
```
Expected:
```python
def f():
    for q in (1, 2):
        print(q)
f()
```

## class_method: PASS
Input:
```python
class A:
def go(self):
return 7
print(A().go())
```
Actual:
```python
class A:
    def go(self):
        return 7
print(A().go())
```
Expected:
```python
class A:
    def go(self):
        return 7
print(A().go())
```

## try_in_loop: PASS
Input:
```python
for k in range(2)
try
print(k)
except ValueError
pass
```
Actual:
```python
for k in range(2):
    try:
        print(k)
    except ValueError:
        pass
```
Expected:
```python
for k in range(2):
    try:
        print(k)
    except ValueError:
        pass
```

## match_case_flat: PASS
Input:
```python
v = 2
match v
case 1
print('a')
case _
print('b')
```
Actual:
```python
v = 2
match v:
    case 1:
        print('a')
    case _:
        print('b')
```
Expected:
```python
v = 2
match v:
    case 1:
        print('a')
    case _:
        print('b')
```

## keep_existing_subtree: PASS
Input:
```python
for a in [1]:
if a:
    print(a)
    print(a + 1)
```
Actual:
```python
for a in [1]:
    if a:
        print(a)
        print(a + 1)
```
Expected:
```python
for a in [1]:
    if a:
        print(a)
        print(a + 1)
```

## async_nested: PASS
Input:
```python
import asyncio
async def main()
for i in range(2)
print(i)
asyncio.run(main())
```
Actual:
```python
import asyncio
async def main():
    for i in range(2):
        print(i)
asyncio.run(main())
```
Expected:
```python
import asyncio
async def main():
    for i in range(2):
        print(i)
asyncio.run(main())
```

## while_in_if: PASS
Input:
```python
c = 2
if c
    while c
    c -= 1
print(c)
```
Actual:
```python
c = 2
if c:
    while c:
        c -= 1
print(c)
```
Expected:
```python
c = 2
if c:
    while c:
        c -= 1
print(c)
```

## off_by_one_dedent: PASS
Input:
```python
if 1:
    a = 1
   print(a)
```
Actual:
```python
if 1:
    a = 1
    print(a)
```
Expected:
```python
if 1:
    a = 1
    print(a)
```

## stray_indent: PASS
Input:
```python
a = 1
    print(a)
```
Actual:
```python
a = 1
print(a)
```
Expected:
```python
a = 1
print(a)
```

## open_square: PASS
Input:
```python
x = 1, 2, 3]
print(x)
```
Actual:
```python
x = [1, 2, 3]
print(x)
```
Expected:
```python
x = [1, 2, 3]
print(x)
```

## open_brace: PASS
Input:
```python
x = "a": 1}
print(x)
```
Actual:
```python
x = {"a": 1}
print(x)
```
Expected:
```python
x = {"a": 1}
print(x)
```

## open_paren_call: PASS
Input:
```python
print"hi")
```
Actual:
```python
print("hi")
```
Expected:
```python
print("hi")
```

## extra_closer: PASS
Input:
```python
print("a"))
```
Actual:
```python
print("a")
```
Expected:
```python
print("a")
```

## wrong_closer: PASS
Input:
```python
x = [1, 2)
print(x)
```
Actual:
```python
x = [1, 2]
print(x)
```
Expected:
```python
x = [1, 2]
print(x)
```

## inner_missing_before_closer: PASS
Input:
```python
x = [10, (30 + 40]
print(x)
```
Actual:
```python
x = [10, (30 + 40)]
print(x)
```
Expected:
```python
x = [10, (30 + 40)]
print(x)
```

## multiline_unclosed: PASS
Input:
```python
x = [
    1,
    2,
print(x)
```
Actual:
```python
x = [
    1,
    2,]
print(x)
```
Expected:
```python
x = [
    1,
    2,]
print(x)
```

## brackets_in_strings: PASS
Input:
```python
x = ["(", "]"  # )
print(x)
```
Actual:
```python
x = ["(", "]"]  # )
print(x)
```
Expected:
```python
x = ["(", "]"]  # )
print(x)
```

## comma_list: PASS
Input:
```python
x = [1, 2 3]
print(x)
```
Actual:
```python
x = [1, 2, 3]
print(x)
```
Expected:
```python
x = [1, 2, 3]
print(x)
```

## comma_dict: PASS
Input:
```python
x = {"a": 1 "b": 2}
print(x)
```
Actual:
```python
x = {"a": 1, "b": 2}
print(x)
```
Expected:
```python
x = {"a": 1, "b": 2}
print(x)
```

## double_comma: PASS
Input:
```python
print(1,, 2)
```
Actual:
```python
print(1, 2)
```
Expected:
```python
print(1, 2)
```

## assign_in_if: PASS
Input:
```python
x = 5
if x = 5:
    print(x)
```
Actual:
```python
x = 5
if x == 5:
    print(x)
```
Expected:
```python
x = 5
if x == 5:
    print(x)
```

## bad_operator: PASS
Input:
```python
x = 5
if x => 1:
    print(x)
```
Actual:
```python
x = 5
if x >= 1:
    print(x)
```
Expected:
```python
x = 5
if x >= 1:
    print(x)
```

## c_operators: PASS
Input:
```python
a = 1
if a && a:
    print(a)
```
Actual:
```python
a = 1
if a and a:
    print(a)
```
Expected:
```python
a = 1
if a and a:
    print(a)
```

## increment: PASS
Input:
```python
n = 1
n++
print(n)
```
Actual:
```python
n = 1
n += 1
print(n)
```
Expected:
```python
n = 1
n += 1
print(n)
```

## else_if: PASS
Input:
```python
a = 0
if a:
    pass
else if not a:
    print(a)
```
Actual:
```python
a = 0
if a:
    pass
elif not a:
    print(a)
```
Expected:
```python
a = 0
if a:
    pass
elif not a:
    print(a)
```

## py2_print: PASS
Input:
```python
print "hi"
```
Actual:
```python
print("hi")
```
Expected:
```python
print("hi")
```

## string_in_call: PASS
Input:
```python
print("hello)
```
Actual:
```python
print("hello")
```
Expected:
```python
print("hello")
```

## string_eol: PASS
Input:
```python
name = "abc
print(name)
```
Actual:
```python
name = "abc"
print(name)
```
Expected:
```python
name = "abc"
print(name)
```

## string_quote_mismatch: PASS
Input:
```python
name = 'abc"
print(name)
```
Actual:
```python
name = 'abc'
print(name)
```
Expected:
```python
name = 'abc'
print(name)
```

## import_dot: PASS
Input:
```python
from math, import sqrt
print(sqrt(4))
```
Actual:
```python
from math import sqrt
print(sqrt(4))
```
Expected:
```python
from math import sqrt
print(sqrt(4))
```

## use_differs_from_decl: PASS
Input:
```python
totla = 100
print(total)
```
Actual:
```python
totla = 100
print(totla)
```
Expected:
```python
totla = 100
print(totla)
```

## function_name: PASS
Input:
```python
def calculte(a, b):
    return a + b
print(calculate(10, 20))
```
Actual:
```python
def calculte(a, b):
    return a + b
print(calculte(10, 20))
```
Expected:
```python
def calculte(a, b):
    return a + b
print(calculte(10, 20))
```

## parameter_scope: PASS
Input:
```python
def f(values):
    return len(valuse)
print(f([1]))
```
Actual:
```python
def f(values):
    return len(values)
print(f([1]))
```
Expected:
```python
def f(values):
    return len(values)
print(f([1]))
```

## literal_case: PASS
Input:
```python
x = true
print(x)
```
Actual:
```python
x = True
print(x)
```
Expected:
```python
x = True
print(x)
```

## key_typo: PASS
Input:
```python
d = {"name": 1}
print(d["nmae"])
```
Actual:
```python
d = {"name": 1}
print(d["name"])
```
Expected:
```python
d = {"name": 1}
print(d["name"])
```

## method_typo: PASS
Input:
```python
s = "a"
print(s.uper())
```
Actual:
```python
s = "a"
print(s.upper())
```
Expected:
```python
s = "a"
print(s.upper())
```

## module_attr_typo: PASS
Input:
```python
import math
print(math.sqrtt(4))
```
Actual:
```python
import math
print(math.sqrt(4))
```
Expected:
```python
import math
print(math.sqrt(4))
```

## off_by_one_index: PASS
Input:
```python
v = [1, 2]
for i in range(len(v) + 1):
    print(v[i])
```
Actual:
```python
v = [1, 2]
for i in range(len(v)):
    print(v[i])
```
Expected:
```python
v = [1, 2]
for i in range(len(v)):
    print(v[i])
```

## str_plus_int: PASS
Input:
```python
age = 5
print("Age: " + age)
```
Actual:
```python
age = 5
print("Age: " + str(age))
```
Expected:
```python
age = 5
print("Age: " + str(age))
```

## import_name_typo: PASS
Input:
```python
from math import sqr
print(sqr(4))
```
Actual:
```python
from math import sqrt
print(sqrt(4))
```
Expected:
```python
from math import sqrt
print(sqrt(4))
```

## module_typo: PASS
Input:
```python
import maths
print(maths.floor(1.5))
```
Actual:
```python
import math
print(math.floor(1.5))
```
Expected:
```python
import math
print(math.floor(1.5))
```

## file_typo: PASS
Input:
```python
print(open("dta.txt").read())
```
Actual:
```python
print(open("data.txt").read())
```
Expected:
```python
print(open("data.txt").read())
```

## dangling_else: PASS
Input:
```python
if True
if False
print("A")
else
print("B")
```
Actual:
```python
if True:
if False
print("A")
else
print("B")
```
Expected:
```python
(no guess)
```

## no_comma_evidence: PASS
Input:
```python
x = [1 2]
```
Actual:
```python
x = [1 2]
```
Expected:
```python
(no guess)
```

## which_operand: PASS
Input:
```python
a = b = c = 2
total = a + b) * c
```
Actual:
```python
a = b = c = 2
total = a + b) * c
```
Expected:
```python
(no guess)
```

## missing_value: PASS
Input:
```python
x =
```
Actual:
```python
x =
```
Expected:
```python
(no guess)
```

## two_close_names: PASS
Input:
```python
cat = 1
car = 2
print(caz)
```
Actual:
```python
cat = 1
car = 2
print(caz)
```
Expected:
```python
(no guess)
```

## unrelated_name: PASS
Input:
```python
alpha = 1
print(configuration)
```
Actual:
```python
alpha = 1
print(configuration)
```
Expected:
```python
(no guess)
```

## missing_key: PASS
Input:
```python
d = {"a": 1}
print(d["zzz"])
```
Actual:
```python
d = {"a": 1}
print(d["zzz"])
```
Expected:
```python
(no guess)
```

## zero_division: PASS
Input:
```python
print(1 / 0)
```
Actual:
```python
print(1 / 0)
```
Expected:
```python
(no guess)
```

## bad_value: PASS
Input:
```python
print(int("abc"))
```
Actual:
```python
print(int("abc"))
```
Expected:
```python
(no guess)
```

## missing_body: PASS
Input:
```python
for i in range(3):
```
Actual:
```python
for i in range(3):
```
Expected:
```python
(no guess)
```
