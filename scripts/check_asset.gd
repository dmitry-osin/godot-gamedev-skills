extends SceneTree
## Inspect one imported resource. Optional limits count triangles or texture pixels.
## Author: Dmitry Osin

func valid_request(args: PackedStringArray) -> bool:
	if args.is_empty() or args.size() > 2:
		return false
	if not args[0].begins_with("res://assets/catalog/") or args[0].simplify_path() != args[0]:
		return false
	return args.size() == 1 or (args[1].is_valid_int() and int(args[1]) >= 0)


func _initialize() -> void:
	var args := OS.get_cmdline_user_args()
	if not valid_request(args):
		quit(2)
		return
	var asset = ResourceLoader.load(args[0])
	var stats := inspect_asset(asset)
	if stats.is_empty() or stats.get("value", 0) <= 0:
		push_error("Unsupported or empty resource")
		quit(2)
		return
	stats.path = args[0]
	var source := FileAccess.open(args[0], FileAccess.READ)
	if not source:
		quit(2)
		return
	stats.source_bytes = source.get_length()
	source.close()
	var over := false
	if args.size() == 2:
		stats.limit = int(args[1])
		over = stats.value > stats.limit
		stats.over_budget = over
	print(JSON.stringify(stats))
	quit(1 if over else 0)


func inspect_asset(asset: Resource) -> Dictionary:
	if asset is PackedScene:
		var root_node := (asset as PackedScene).instantiate()
		if not root_node:
			return {}
		var stats := {"unit":"triangles", "value":0, "mesh_instances":0, "surfaces":0}
		count_model(root_node, stats)
		root_node.free()
		return stats
	if asset is Texture2D:
		var texture := asset as Texture2D
		return {"unit":"pixels", "value":texture.get_width() * texture.get_height(),
			"width":texture.get_width(), "height":texture.get_height()}
	if asset is AudioStream:
		return {"unit":"milliseconds", "value":ceili((asset as AudioStream).get_length() * 1000)}
	return {}


func count_model(node: Node, stats: Dictionary) -> void:
	if node is MeshInstance3D and node.mesh:
		var mesh: Mesh = node.mesh
		stats.mesh_instances += 1
		stats.surfaces += mesh.get_surface_count()
		stats.value += mesh.get_faces().size() / 3
	for child in node.get_children():
		count_model(child, stats)
