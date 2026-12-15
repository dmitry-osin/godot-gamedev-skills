extends SceneTree
const State = preload("interaction.gd")
const View = preload("settings_view.gd")
var failures := 0
var writes: Array[float] = []
var choices: Array[int] = []


func _initialize() -> void:
	run.call_deferred()


func expect(condition: bool, label: String) -> void:
	if condition:
		return
	failures += 1
	push_error(label)


func test_state() -> void:
	var model := State.new()
	expect(model.begin_gesture(0) and model.release(0, true) < 0, "Orbit installed a part")
	expect(model.select(&"wheel") and model.begin_gesture(1), "Drag start")
	expect(model.release(2, true) < 0 and model.pointer == 1, "Second pointer")
	model.settings(true)
	expect(model.mode == State.Mode.SELECTED and model.pointer == -1, "Modal cancel")
	expect(model.request_install(true) < 0, "Modal input")
	model.settings(false)
	expect(model.request_install(false) < 0, "Invalid placement")
	var old := model.request_install(true)
	model.reset()
	model.select(&"wheel")
	var current := model.request_install(true)
	expect(not model.finish(old, true), "Stale event")
	expect(model.finish(current, true), "Valid install")
	expect(not model.finish(current, true), "Duplicate event")
	expect(not model.select(&"wheel"), "Completed input")


func run() -> void:
	test_state()
	var view := View.new()
	root.add_child(view)
	view.volume_committed.connect(func(v: float): writes.append(v))
	view.quality_changed.connect(func(id: int): choices.append(id))
	view.hints_changed.connect(func(_v: bool): expect(false, "Unexpected toggle"))
	view.display(true, 0.5, 10)
	expect(view._pending.is_stopped() and choices.is_empty(), "Initial feedback")
	view.quality.item_selected.emit(1)
	expect(choices == [20], "Stable item ID")
	view.volume.drag_started.emit()
	for step in 51:
		view.volume.value = step / 100.0
	await create_timer(0.45).timeout
	expect(writes.is_empty(), "Long drag")
	view.volume.drag_ended.emit(true)
	view.back.pressed.emit()
	expect(writes.size() == 1 and is_equal_approx(writes[0], 0.5), "Single commit")
	view.volume.value = 0.65
	view.display(false, 0.3, 10)
	await create_timer(0.45).timeout
	expect(writes.size() == 2 and is_equal_approx(writes[1], 0.65), "Keyboard debounce")
	view.free()
	print("godot-game-dev smoke failures=", failures)
	quit(0 if failures == 0 else 1)
