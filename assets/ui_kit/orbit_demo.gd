extends Control
## Optional sample host, separate from the reusable interface. Dmitry Osin.

const Shell := preload("shell.gd")
const Screen := Shell.Screen
const LIMIT := 8
var ui := Shell.new()
var energy := 0
var ticks := 0
var _angle := 0.0
var _initial_pause := false
var _tree: SceneTree
var _bindings := {}


func _bind_if_missing(action: StringName, button: JoyButton) -> void:
	var event := InputEventJoypadButton.new()
	event.device = -1
	event.button_index = button
	if InputMap.has_action(action) and not InputMap.action_has_event(action, event):
		InputMap.action_add_event(action, event)
		_bindings[action] = event


func _ready() -> void:
	_bind_if_missing(&"ui_accept", JOY_BUTTON_A)
	_bind_if_missing(&"ui_cancel", JOY_BUTTON_B)
	_bind_if_missing(&"ui_down", JOY_BUTTON_DPAD_DOWN)
	_bind_if_missing(&"ui_up", JOY_BUTTON_DPAD_UP)
	_bind_if_missing(&"ui_left", JOY_BUTTON_DPAD_LEFT)
	_bind_if_missing(&"ui_right", JOY_BUTTON_DPAD_RIGHT)
	_tree = get_tree()
	_initial_pause = _tree.paused
	mouse_filter = Control.MOUSE_FILTER_IGNORE
	ui.name = "GameUI"
	add_child(ui)
	ui.screen_changed.connect(_change_screen)
	ui.action_requested.connect(_pulse)
	ui.set_progress(energy, LIMIT)


func _change_screen(previous: int, current: int) -> void:
	if current == Screen.MENU or previous == Screen.MENU:
		energy = 0
		ui.set_progress(energy, LIMIT)
	if current == Screen.PAUSE:
		_tree.paused = true
	elif current in [Screen.PLAY, Screen.MENU]:
		_tree.paused = _initial_pause
	queue_redraw()


func _exit_tree() -> void:
	for action in _bindings:
		InputMap.action_erase_event(action, _bindings[action])
	_bindings.clear()
	if _tree:
		_tree.paused = _initial_pause


func _pulse() -> void:
	energy = mini(energy + 1, LIMIT)
	ui.set_progress(energy, LIMIT)
	queue_redraw()


func _physics_process(delta: float) -> void:
	if ui.flow.current == Screen.PLAY:
		ticks += 1
		_angle = fmod(_angle + delta * (0.25 + 0.08 * energy), TAU)
		queue_redraw()


func _draw() -> void:
	draw_rect(Rect2(Vector2.ZERO, size), Shell.Palette.INK)
	for i in 82:
		var point := Vector2(fmod(i * 0.618, 1.0), fmod(i * i * 0.117, 1.0)) * size
		draw_circle(point, 1.6 if i % 7 == 0 else 0.9, Color("7ea9cf88"))
	var center := Vector2(size.x * 0.5, size.y * 0.68)
	var radius := minf(size.x, size.y) * 0.22
	draw_circle(center, radius * 0.50, Color("284469"), true, -1.0, true)
	draw_circle(center + Vector2(-0.09, -0.07) * radius, radius * 0.38, Color("386791"))
	for i in 3:
		draw_arc(center, radius * (0.8 + i * 0.2), 0, TAU, 96, Color("345070"), 1.5, true)
	var orb := center + Vector2.from_angle(_angle) * radius
	draw_circle(orb, 13, Color("68e2c538"))
	draw_circle(orb, 7, Shell.Palette.MINT)
