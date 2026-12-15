extends SceneTree
## Arguments after -- are a res://...glb path and a JSON part contract path.

func _initialize() -> void:
	var args := OS.get_cmdline_user_args()
	if args.size() != 2:
		quit(2)
		return
	var scene := load(args[0]) as PackedScene
	var expected = JSON.parse_string(FileAccess.get_file_as_string(args[1]))
	if not scene or not expected is Dictionary or expected.is_empty():
		quit(2)
		return
	var model := scene.instantiate()
	var failed := 0
	for id in expected:
		if not matches(model, id, expected[id]):
			push_error("Missing or incompatible part " + id)
			failed += 1
	print("Matched parts ", expected.size() - failed, "/", expected.size())
	model.free()
	quit(1 if failed else 0)


func matches(model: Node, id: String, data: Dictionary) -> bool:
	var found := model.find_children("*", "Node3D", true, false).filter(
		func(node: Node): return node.name == id)
	if found.size() != 1:
		return false
	var node: Node3D = found.front()
	if node.get_class() != data.get("type", "Node3D"):
		return false
	if node is not MeshInstance3D and node.find_children("*","MeshInstance3D",true,false).is_empty():
		return false
	var pos: Array = data.get("position", [])
	if pos.size() != 3:
		return false
	var offset := node.position.distance_to(Vector3(pos[0], pos[1], pos[2]))
	return offset <= 0.0001
