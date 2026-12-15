"""Direct frame callback review using syntax trees. Author: Dmitry Osin."""
import re
from code_metrics import parser, walk, field, text, METHODS
from inspect_architecture import scripts

CALLBACKS = {'_process','_physics_process','_Process','_PhysicsProcess'}
PATTERNS = {
    'lookup':'get_node get_node_or_null find_child find_children get_nodes_in_group GetNode GetNodeOrNull FindChild FindChildren GetNodesInGroup',
    'resource':'load Load open Open save Save instantiate Instantiate',
    'collection':'new duplicate keys values Duplicate ToArray ToList Where Select OrderBy GroupBy',
    'format':'str format Format ToString print Print',
    'scene_change':'queue_free QueueFree AddChild add_child create_tween CreateTween',
    'blocking':'wait Wait sleep Sleep delay_msec DelayMsec Collect'
}
HINTS = {name:group for group,words in PATTERNS.items() for name in words.split()}
ALLOC = {'array','dictionary','object_creation_expression','array_creation_expression',
         'implicit_array_creation_expression','implicit_object_creation_expression','collection_expression'}
LOOPS = {'for_statement','foreach_statement','while_statement','do_statement'}


def operation(node):
    if node.type in ALLOC:
        return 'construction',node.type
    if node.type in ('call','attribute_call'):
        name = text(node.named_children[0])
    elif node.type=='invocation_expression':
        raw = field(node,'function')
        name = re.sub(r'<.*>$','',raw).split('.')[-1]
    else:
        return None
    if name in HINTS:
        return HINTS[name],name
    return None


def analyze_method(method, path):
    stack = [(method,False)]
    while stack:
        node,loop = stack.pop()
        hit = operation(node)
        if hit:
            yield dict(path=path,line=node.start_point.row+1,method=field(method,'name'),
                       rule=hit[0],operation=hit[1],in_loop=loop)
        for child in reversed(node.named_children):
            if child.type not in METHODS:
                stack.append((child,loop or node.type in LOOPS))


def inspect(root):
    errors,findings = [],[]
    count = 0
    callbacks = 0
    for path in scripts(root,errors):
        rel = path.relative_to(root).as_posix()
        try:
            source = path.read_text(encoding='utf-8-sig')
        except (OSError,UnicodeError) as error:
            errors.append(dict(path=rel,reason=type(error).__name__))
            continue
        tree = parser(path.suffix).parse(source.encode()).root_node
        if tree.has_error:
            errors.append(dict(path=rel,reason='syntax_or_grammar'))
            continue
        count += 1
        for node in walk(tree):
            if node.type in METHODS and field(node,'name') in CALLBACKS:
                callbacks += 1
                findings.extend(analyze_method(node,rel))
    return dict(files=count,callbacks=callbacks,findings=findings,errors=errors)
