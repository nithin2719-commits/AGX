"""Runs a script the way a notebook does: when its last line is a plain value, that value is printed. Models end scripts
with `len(p)` or `flag` and otherwise get silence back.

  python show.py script.py"""
import ast
import sys


def main(path):
    with open(path, encoding="utf-8", errors="replace") as fh:
        source = fh.read()
    names = sys.modules["__main__"].__dict__              # the script is __main__, so its functions can be pickled for a Pool
    names.update(__file__=path, __doc__=None)
    sys.argv[:] = [path]
    sys.path[0] = "."
    last = None
    try:
        tree = ast.parse(source, path)
        if tree.body and isinstance(tree.body[-1], ast.Expr) and not isinstance(tree.body[-1].value, (ast.Constant, ast.Yield, ast.Await)):
            last = compile(ast.Expression(tree.body.pop().value), path, "eval")
        code = compile(tree, path, "exec")
    except SyntaxError:
        code = compile(source, path, "exec")              # raises again, with the line of the script
    exec(code, names)
    if last is not None:
        value = eval(last, names)
        if value is not None:
            print(repr(value))


if __name__ == "__main__":
    main(sys.argv[1])
