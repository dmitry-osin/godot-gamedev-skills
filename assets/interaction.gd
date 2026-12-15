extends RefCounted
## One pointer, one gesture. Domain rules decide whether a drop is valid.

enum Mode { IDLE, SELECTED, DRAGGING, ORBITING, INSTALLING, COMPLETED }
enum Overlay { NONE, SETTINGS }

var mode := Mode.IDLE
var overlay := Overlay.NONE
var part: StringName = &""
var pointer := -1
var revision := 0


func select(id: StringName) -> bool:
	if id == &"" or overlay != Overlay.NONE or mode not in [Mode.IDLE, Mode.SELECTED]:
		return false
	part = id
	mode = Mode.SELECTED
	return true


func begin_gesture(index: int) -> bool:
	if index < 0 or overlay != Overlay.NONE or mode not in [Mode.IDLE, Mode.SELECTED]:
		return false
	pointer = index
	mode = Mode.DRAGGING if mode == Mode.SELECTED else Mode.ORBITING
	return true


func release(index: int, valid_drop: bool) -> int:
	if pointer < 0 or pointer != index:
		return -1
	cancel_gesture()
	return request_install(valid_drop)


func cancel_gesture() -> void:
	pointer = -1
	if mode == Mode.ORBITING:
		mode = Mode.IDLE
	elif mode == Mode.DRAGGING:
		mode = Mode.SELECTED


func request_install(valid: bool) -> int:
	if not valid or overlay != Overlay.NONE or mode != Mode.SELECTED:
		return -1
	revision += 1
	mode = Mode.INSTALLING
	return revision


func finish(ticket: int, last: bool) -> bool:
	if mode != Mode.INSTALLING or revision != ticket:
		return false
	mode = Mode.COMPLETED if last else Mode.IDLE
	part = &""
	return true


func settings(open: bool) -> void:
	cancel_gesture()
	overlay = Overlay.SETTINGS if open else Overlay.NONE


func reset() -> void:
	revision += 1
	pointer = -1
	part = &""
	overlay = Overlay.NONE
	mode = Mode.IDLE
