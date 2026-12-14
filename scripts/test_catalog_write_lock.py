"""Every script writes catalog.json through pipeline.patch_json (or
register_layer, which uses it): a flock'd read-modify-write, so two scripts
running at once never lose each other's change. This scan fails when a script
writes the catalog any other way, so new scripts cannot slip back."""
from __future__ import annotations

import ast
from pathlib import Path

SCRIPTS = Path(__file__).parent
# Calls that write a whole file (see _target for which argument names it).
WRITERS = {'write_json', 'write_atomic', 'write_if_changed', 'write_text', 'write_bytes', 'dump'}
CATALOG_NAMES = {'catalog', 'catalog_path', 'catalog_file'}


def _mentions_catalog(node: ast.AST) -> bool:
    """`node` names catalog.json: a 'catalog.json' string, or a name such as CATALOG / catalog_path."""
    for n in ast.walk(node):
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and n.value.endswith('catalog.json'):
            return True
        if isinstance(n, (ast.Name, ast.Attribute)):
            name = n.id if isinstance(n, ast.Name) else n.attr
            if name.lower() in CATALOG_NAMES:
                return True
    return False


def _target(call: ast.Call) -> ast.AST | None:
    """The file a writer call writes: the first argument, or for
    Path.write_text / write_bytes the object the method is called on."""
    name = call.func.attr if isinstance(call.func, ast.Attribute) else getattr(call.func, 'id', None)
    if name == 'open':  # open(path, 'w') / path.open('w')
        args = call.args if isinstance(call.func, ast.Name) else [call.func.value, *call.args]
        mode = next((a.value for a in args[1:2] + [k.value for k in call.keywords if k.arg == 'mode']
                     if isinstance(a, ast.Constant)), 'r')
        return args[0] if args and isinstance(mode, str) and set(mode) & set('wax+') else None
    if name not in WRITERS:
        return None
    if name in ('write_text', 'write_bytes'):
        return call.func.value if isinstance(call.func, ast.Attribute) else None
    if name == 'dump':  # json.dump(data, fh)
        return call.args[1] if len(call.args) > 1 else None
    return call.args[0] if call.args else None


def _names_bound_to_catalog(nodes) -> set[str]:
    """Names assigned (or taken as parameters) among `nodes` whose value names the catalog."""
    names: set[str] = set()
    for node in nodes:
        if isinstance(node, ast.Assign) and _mentions_catalog(node.value):
            names |= {t.id for t in node.targets if isinstance(t, ast.Name)}
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            names |= {a.arg for a in node.args.args + node.args.kwonlyargs if a.arg.lower() in CATALOG_NAMES}
    return names


def catalog_writes(source: str) -> list[int]:
    """Line numbers where `source` writes a file that is (or may be) catalog.json."""
    tree = ast.parse(source)
    module_names = _names_bound_to_catalog(tree.body)
    hits = []
    for fn in [tree, *(n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)))]:
        names = module_names | (_names_bound_to_catalog(ast.walk(fn)) if fn is not tree else set())
        for call in ast.walk(fn):
            target = _target(call) if isinstance(call, ast.Call) else None
            if target is None:
                continue
            if _mentions_catalog(target) or (isinstance(target, ast.Name) and target.id in names):
                hits.append(call.lineno)
    return sorted(set(hits))


def test_the_scan_finds_unlocked_catalog_writes() -> None:
    assert catalog_writes("from pipeline import write_json\nwrite_json(CATALOG, c)\n") == [2]
    assert catalog_writes("def f(catalog_path):\n    pipeline.write_json(catalog_path, c)\n") == [2]
    assert catalog_writes("f = ROOT / 'web' / 'catalog.json'\nwrite_json(f, c)\n") == [2]
    assert catalog_writes("(ROOT / 'catalog.json').write_text(s)\n") == [1]
    assert catalog_writes("with open(CATALOG, 'w') as fh:\n    json.dump(c, fh)\n") == [1]
    assert catalog_writes("with CATALOG.open(mode='w') as fh:\n    pass\n") == [1]
    assert catalog_writes("with open(CATALOG) as fh:\n    c = json.load(fh)\n") == []
    assert catalog_writes("patch_json(CATALOG, fn)\nwrite_json(MANIFEST, m)\n") == []
    # Other files whose names merely contain "catalog", and a name bound in another function.
    assert catalog_writes("(OUT / 'catalog_entry.json').write_text(s)\n") == []
    assert catalog_writes("def a():\n    f = ROOT / 'catalog.json'\ndef b():\n    write_json(f, x)\n") == []


def test_no_script_writes_the_catalog_outside_patch_json() -> None:
    offenders = []
    for path in sorted(SCRIPTS.glob('*.py')):
        if path.name.startswith('test_') or path.name in ('pipeline.py', 'conftest.py'):
            continue
        offenders += [f'{path.name}:{line}' for line in catalog_writes(path.read_text())]
    assert offenders == [], (
        'write catalog.json with pipeline.patch_json(path, fn), the mutation inside fn: ' + ', '.join(offenders))
