extends SceneTree
## Exercise one model, texture and sound in an isolated Godot project.
## Author: Dmitry Osin

var model_path: String
var image_path: String
var audio_path: String
var cycles: int


func _initialize() -> void:
	var args := OS.get_cmdline_user_args()
	if args.size() != 4 or not args[3].is_valid_int():
		quit(2)
		return
	for index in range(3):
		if not args[index].begins_with("res://assets/catalog/") or ".." in args[index]:
			quit(2)
			return
	model_path = args[0]
	image_path = args[1]
	audio_path = args[2]
	cycles = int(args[3])
	if cycles < 1 or cycles > 500:
		quit(2)
		return
	call_deferred("exercise")


func exercise() -> void:
	var initial := root.get_child_count()
	for index in range(cycles):
		var ok := await run_once()
		if not ok or root.get_child_count() != initial:
			push_error("Asset cycle failed at iteration " + str(index + 1))
			quit(1)
			return
	# Allow the audio mixer to complete pending work before test shutdown.
	await create_timer(0.35).timeout
	print(JSON.stringify({"cycles":cycles, "root_children":initial, "result":"pass"}))
	quit(0)


func run_once() -> bool:
	var scene := load(model_path) as PackedScene
	var texture := load(image_path) as Texture2D
	var audio := load(audio_path) as AudioStream
	if not scene or not texture or not audio:
		return false
	var model := scene.instantiate()
	if not model:
		return false
	root.add_child(model)
	var sprite := Sprite3D.new()
	sprite.texture = texture
	model.add_child(sprite)
	var player := AudioStreamPlayer.new()
	player.stream = audio
	model.add_child(player)
	player.play()
	await process_frame
	var meshes := model.find_children("*", "MeshInstance3D", true, false)
	var ok := player.playing and sprite.texture.get_width() > 0 and not meshes.is_empty()
	player.stop()
	player.stream = null
	model.queue_free()
	await process_frame
	await process_frame
	return ok
