"""Shared repair cases: (name, broken source, expected source, expected stdout).

``expected`` of None means PyFix must NOT invent an answer: the file may be
left broken, but must never become a different program that runs.
"""

FIX = [
    # --- known failures -------------------------------------------------
    ("nested_loops_flat", "for i in range(3)\nfor j in range(2)\nprint(i, j)\n",
     "for i in range(3):\n    for j in range(2):\n        print(i, j)\n", None),
    ("nested_then_independent", 'for i in range(2):\nfor j in range(2):\nprint(i, j)\nprint("Finished")\n',
     'for i in range(2):\n    for j in range(2):\n        print(i, j)\nprint("Finished")\n', None),
    ("loop_then_assignment", "for i in range(3):\nprint(i)\ntotal = 100\n",
     "for i in range(3):\n    print(i)\ntotal = 100\n", None),
    ("square_bracket_eof", "numbers = [10, 20, 30\n", "numbers = [10, 20, 30]\n", None),
    ("paren_eof", "result = (10 + 20\n", "result = (10 + 20)\n", None),
    ("brace_eof", 'person = {"name": "Aditya", "age": 15\n', 'person = {"name": "Aditya", "age": 15}\n', None),
    ("nested_missing_paren", "result = ([10, 20, (30 + 40)]\n", "result = ([10, 20, (30 + 40)])\n", None),
    ("missing_inside_brace", 'p = {"name": "Alex", "s": [10, 20, (30 + 40)}\n',
     'p = {"name": "Alex", "s": [10, 20, (30 + 40)]}\n', None),
    ("identifier_typo", "total = 100\ntax = 18\nfinal_price = total + tax\nprint(final_prize)\n",
     "total = 100\ntax = 18\nfinal_price = total + tax\nprint(final_price)\n", "118\n"),
    ("multiple_errors",
     'for i in range(3)\n    if i > 0\n        print("Number:", i\n\ntotal = 100\ntax = 18\nfinal_price = total + tax\nprint(final_prize)\n',
     'for i in range(3):\n    if i > 0:\n        print("Number:", i)\n\ntotal = 100\ntax = 18\nfinal_price = total + tax\nprint(final_price)\n',
     "Number: 1\nNumber: 2\n118\n"),
    # --- blocks ----------------------------------------------------------
    ("if_in_for_flat", "for n in [1, 2]\nif n\nprint(n)\n", "for n in [1, 2]:\n    if n:\n        print(n)\n", "1\n2\n"),
    ("def_loop_flat", "def f()\nfor q in (1, 2)\nprint(q)\nf()\n",
     "def f():\n    for q in (1, 2):\n        print(q)\nf()\n", "1\n2\n"),
    ("class_method", "class A:\ndef go(self):\nreturn 7\nprint(A().go())\n",
     "class A:\n    def go(self):\n        return 7\nprint(A().go())\n", "7\n"),
    ("try_in_loop", "for k in range(2)\ntry\nprint(k)\nexcept ValueError\npass\n",
     "for k in range(2):\n    try:\n        print(k)\n    except ValueError:\n        pass\n", "0\n1\n"),
    ("match_case_flat", "v = 2\nmatch v\ncase 1\nprint('a')\ncase _\nprint('b')\n",
     "v = 2\nmatch v:\n    case 1:\n        print('a')\n    case _:\n        print('b')\n", "b\n"),
    ("keep_existing_subtree", "for a in [1]:\nif a:\n    print(a)\n    print(a + 1)\n",
     "for a in [1]:\n    if a:\n        print(a)\n        print(a + 1)\n", "1\n2\n"),
    ("async_nested", "import asyncio\nasync def main()\nfor i in range(2)\nprint(i)\nasyncio.run(main())\n",
     "import asyncio\nasync def main():\n    for i in range(2):\n        print(i)\nasyncio.run(main())\n", "0\n1\n"),
    ("while_in_if", "c = 2\nif c\n    while c\n    c -= 1\nprint(c)\n", "c = 2\nif c:\n    while c:\n        c -= 1\nprint(c)\n", "0\n"),
    ("off_by_one_dedent", "if 1:\n    a = 1\n   print(a)\n", "if 1:\n    a = 1\n    print(a)\n", "1\n"),
    ("stray_indent", "a = 1\n    print(a)\n", "a = 1\nprint(a)\n", "1\n"),
    # --- delimiters ------------------------------------------------------
    ("open_square", "x = 1, 2, 3]\nprint(x)\n", "x = [1, 2, 3]\nprint(x)\n", "[1, 2, 3]\n"),
    ("open_brace", 'x = "a": 1}\nprint(x)\n', 'x = {"a": 1}\nprint(x)\n', "{'a': 1}\n"),
    ("open_paren_call", 'print"hi")\n', 'print("hi")\n', "hi\n"),
    ("extra_closer", 'print("a"))\n', 'print("a")\n', "a\n"),
    # 3.4.0: `x = [1, 2)` is ambiguous ((1, 2) or [1, 2]); the colon here proves a dict.
    ("wrong_closer", "x = {1: 2)\nprint(x)\n", "x = {1: 2}\nprint(x)\n", "{1: 2}\n"),
    ("inner_missing_before_closer", "x = [10, (30 + 40]\nprint(x)\n", "x = [10, (30 + 40)]\nprint(x)\n", "[10, 70]\n"),
    ("multiline_unclosed", "x = [\n    1,\n    2,\nprint(x)\n", "x = [\n    1,\n    2,]\nprint(x)\n", "[1, 2]\n"),
    ("brackets_in_strings", 'x = ["(", "]"  # )\nprint(x)\n', 'x = ["(", "]"]  # )\nprint(x)\n', "['(', ']']\n"),
    # --- other syntax ----------------------------------------------------
    ("comma_list", "x = [1, 2 3]\nprint(x)\n", "x = [1, 2, 3]\nprint(x)\n", "[1, 2, 3]\n"),
    ("comma_dict", 'x = {"a": 1 "b": 2}\nprint(x)\n', 'x = {"a": 1, "b": 2}\nprint(x)\n', "{'a': 1, 'b': 2}\n"),
    ("double_comma", "print(1,, 2)\n", "print(1, 2)\n", "1 2\n"),
    ("assign_in_if", "x = 5\nif x = 5:\n    print(x)\n", "x = 5\nif x == 5:\n    print(x)\n", "5\n"),
    ("bad_operator", "x = 5\nif x => 1:\n    print(x)\n", "x = 5\nif x >= 1:\n    print(x)\n", "5\n"),
    ("c_operators", "a = 1\nif a && a:\n    print(a)\n", "a = 1\nif a and a:\n    print(a)\n", "1\n"),
    ("increment", "n = 1\nn++\nprint(n)\n", "n = 1\nn += 1\nprint(n)\n", "2\n"),
    ("else_if", "a = 0\nif a:\n    pass\nelse if not a:\n    print(a)\n", "a = 0\nif a:\n    pass\nelif not a:\n    print(a)\n", "0\n"),
    ("py2_print", 'print "hi"\n', 'print("hi")\n', "hi\n"),
    ("string_in_call", 'print("hello)\n', 'print("hello")\n', "hello\n"),
    ("string_eol", 'name = "abc\nprint(name)\n', 'name = "abc"\nprint(name)\n', "abc\n"),
    ("string_quote_mismatch", "name = 'abc\"\nprint(name)\n", "name = 'abc'\nprint(name)\n", "abc\n"),
    ("import_dot", "from math, import sqrt\nprint(sqrt(4))\n", "from math import sqrt\nprint(sqrt(4))\n", "2.0\n"),
    # --- names -----------------------------------------------------------
    ("use_differs_from_decl", "totla = 100\nprint(total)\n", "totla = 100\nprint(totla)\n", "100\n"),
    ("function_name", "def calculte(a, b):\n    return a + b\nprint(calculate(10, 20))\n",
     "def calculte(a, b):\n    return a + b\nprint(calculte(10, 20))\n", "30\n"),
    ("parameter_scope", "def f(values):\n    return len(valuse)\nprint(f([1]))\n",
     "def f(values):\n    return len(values)\nprint(f([1]))\n", "1\n"),
    ("literal_case", "x = true\nprint(x)\n", "x = True\nprint(x)\n", "True\n"),
    # --- runtime ---------------------------------------------------------
    ("key_typo", 'd = {"name": 1}\nprint(d["nmae"])\n', 'd = {"name": 1}\nprint(d["name"])\n', "1\n"),
    ("method_typo", 's = "a"\nprint(s.uper())\n', 's = "a"\nprint(s.upper())\n', "A\n"),
    ("module_attr_typo", "import math\nprint(math.sqrtt(4))\n", "import math\nprint(math.sqrt(4))\n", "2.0\n"),
    ("off_by_one_index", "v = [1, 2]\nfor i in range(len(v) + 1):\n    print(v[i])\n",
     "v = [1, 2]\nfor i in range(len(v)):\n    print(v[i])\n", "1\n2\n"),
    ("str_plus_int", 'age = 5\nprint("Age: " + age)\n', 'age = 5\nprint("Age: " + str(age))\n', "Age: 5\n"),
    ("import_name_typo", "from math import sqr\nprint(sqr(4))\n", "from math import sqrt\nprint(sqrt(4))\n", "2.0\n"),
    ("module_typo", "import maths\nprint(maths.floor(1.5))\n", "import math\nprint(math.floor(1.5))\n", "1\n"),
    ("file_typo", 'print(open("dta.txt").read())\n', 'print(open("data.txt").read())\n', "D\n"),
]

AMBIGUOUS = [
    ("tuple_or_list", "x = [1, 2)\nprint(x)\n"),
    ("call_or_subscript", "x = foo(bar]\n"),
    ("dangling_else", 'if True\nif False\nprint("A")\nelse\nprint("B")\n'),
    ("no_comma_evidence", "x = [1 2]\n"),
    ("which_operand", "a = b = c = 2\ntotal = a + b) * c\n"),
    ("missing_value", "x =\n"),
    ("two_close_names", "cat = 1\ncar = 2\nprint(caz)\n"),
    ("unrelated_name", "alpha = 1\nprint(configuration)\n"),
    ("missing_key", 'd = {"a": 1}\nprint(d["zzz"])\n'),
    ("zero_division", "print(1 / 0)\n"),
    ("bad_value", 'print(int("abc"))\n'),
    ("missing_body", "for i in range(3):\n"),
]

VALID = [
    "lenght = 3\nprint(lenght)\n",
    "total = 1\ntotals = 2\nprint(total, totals)\n",
    'x = ["(", "]", "{"]  # [\nprint(x)\n',
    "def f():\n    if 1:\n\treturn 1\n" .replace("\t", "        ") + "print(f())\n",
    "class A:\n    items = [1]\n    def g(self):\n        return [items for items in self.items]\nprint(A().g())\n",
]
