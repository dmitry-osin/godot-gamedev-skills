"""Small, reproducible syntax metrics. Author: Dmitry Osin."""
from functools import lru_cache

DEPENDENCIES = 'tree-sitter==0.26.1 tree-sitter-c-sharp==0.24.0 tree-sitter-gdscript==6.1.0'
METHODS = {'function_definition', 'method_declaration', 'constructor_declaration',
           'local_function_statement', 'operator_declaration', 'accessor_declaration'}
BRANCH = {'if_statement', 'elif_clause', 'conditional_expression', 'for_statement',
          'foreach_statement', 'while_statement', 'do_statement', 'catch_clause'}
SWITCH = {'match_statement', 'switch_statement', 'switch_expression'}
ARMS = {'pattern_section', 'switch_section', 'switch_expression_arm'}
BINARY = {'binary_expression', 'binary_operator', 'and_pattern', 'or_pattern'}
LOGIC = {'&&', '||', 'and', 'or', '??'}


@lru_cache(maxsize=2)
def parser(ext):
    try:
        from tree_sitter import Parser, Language
        import tree_sitter_gdscript as gd
        import tree_sitter_c_sharp as cs
    except ImportError as exc:
        raise ImportError('Missing syntax parser. In a venv run python -m pip install ' + DEPENDENCIES) from exc
    return Parser(Language((cs if ext == '.cs' else gd).language()))


def walk(root):
    stack = [root]
    while stack:
        node = stack.pop()
        yield node
        stack.extend(reversed(node.named_children))


def text(node):
    return node.text.decode('utf-8') if node else ''


def field(node, name):
    return text(node.child_by_field_name(name))


def decision(node, depth):
    kind = node.type
    if kind in BRANCH:
        return 1, 1 + depth, 1
    if kind in SWITCH:
        return 0, 1 + depth, 1
    if kind in ARMS:
        return 1, 0, 0
    if kind in BINARY and any(c.type in LOGIC for c in node.children):
        return 1, 1, 0
    return 0, 0, 0


def is_alternative(node, child):
    if child.type in {'elif_clause', 'else_clause'}:
        return True
    return node.type == 'if_statement' and child == node.child_by_field_name('alternative')


def metrics(method):
    cc, cognitive = 1, 0
    stack = [(method, 0)]
    while stack:
        node, depth = stack.pop()
        inc, weight, level = decision(node, depth)
        cc += inc
        cognitive += weight
        for child in node.named_children:
            if child.type in METHODS:
                continue
            nested = 0 if is_alternative(node, child) else level
            stack.append((child, depth + nested))
    return dict(name=field(method, 'name') or method.type, line=method.start_point.row+1,
                lines=method.end_point.row-method.start_point.row+1,
                cyclomatic=cc, cognitive=cognitive)


def bool_count(node):
    if node.type == 'variable_statement':
        return int(field(node, 'type') == 'bool' or field(node, 'value') in {'true','false'})
    if node.type == 'variable_declaration' and field(node, 'type') == 'bool':
        return sum(c.type == 'variable_declarator' for c in node.named_children)
    return 0


def summarize(nodes):
    return dict(methods=[metrics(n) for n in nodes if n.type in METHODS],
                boolean_declarations=sum(map(bool_count, nodes)))
