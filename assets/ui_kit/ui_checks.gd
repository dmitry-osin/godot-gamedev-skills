extends SceneTree
## Run only in the isolated sample. Author: Dmitry Osin.

const Demo := preload("res://ui/game_ui/demo.tscn")
const Shell := preload("shell.gd")
const Screen := Shell.Screen
const Event := Shell.Event
var demo
var ui
var commits: Array = []
var failures: Array[String] = []
var checked := 0
var prior_buttons := 0


func _initialize() -> void:
	call_deferred("run")


func check(condition: bool, label: String) -> void:
	checked += 1
	if not condition:
		failures.append(label)
		print("FAIL ", label)


func settle() -> void:
	for frame in 5:
		await process_frame


func key(code: Key) -> void:
	for down in [true, false]:
		var event := InputEventKey.new()
		event.keycode = code
		event.pressed = down
		root.push_input(event, true)


func joy(button: JoyButton) -> void:
	for down in [true, false]:
		var event := InputEventJoypadButton.new()
		event.button_index = button
		event.pressed = down
		root.push_input(event, true)


func click(item: Control) -> void:
	var pos := item.get_global_rect().get_center()
	for down in [true, false]:
		var event := InputEventMouseButton.new()
		event.position = pos
		event.global_position = pos
		event.button_index = MOUSE_BUTTON_LEFT
		event.pressed = down
		event.button_mask = MOUSE_BUTTON_MASK_LEFT if down else 0
		root.push_input(event, true)


func tap(item: Control) -> void:
	var to_window := item.get_screen_transform()
	var point := to_window * (item.size * 0.5)
	for down in [true, false]:
		var event := InputEventScreenTouch.new()
		event.index = 0
		event.position = point
		event.pressed = down
		Input.parse_input_event(event)
		Input.flush_buffered_events()
		await process_frame


func enter() -> void:
	demo = Demo.instantiate()
	root.add_child(demo)
	ui = demo.ui
	ui.settings_applied.connect(commits.append)
	await settle()


func controls() -> void:
	var form = ui.options
	check(form.hints is CheckBox and form.music is CheckButton, "native toggles")
	check(form.volume is HSlider and form.quality is OptionButton, "native ranges")
	check(form.tabs is TabContainer and ui.pages.progress is ProgressBar, "tabs and HUD")
	for state in ["normal", "hover", "pressed", "focus", "disabled"]:
		check(ui.theme.has_stylebox(state, "Primary"), "primary " + state)
	var events: Array = []
	form.volume.value_changed.connect(events.append)
	form.hints.toggled.connect(events.append)
	ui.set_settings({"volume":61, "hints":false, "quality":999})
	check(events.is_empty() and commits.is_empty(), "silent binding")
	check(ui.settings.quality == 20 and ui.settings.volume == 61, "quality fallback")
	ui.set_settings({"quality":40, "volume":120})
	check(ui.settings.quality == 40 and ui.settings.volume == 100, "stable id and clamp")
	ui.set_settings({})
	ui.set_progress(100, 8)
	check(ui.pages.progress.value == 8, "HUD clamp")
	ui.set_progress(1, 0)
	check(ui.pages.progress.value == 0, "empty HUD")
	ui.set_progress(0, 8)


func menu_options() -> void:
	var edit = ui.pages.menu.get_node("Settings")
	check(ui.pages.start.has_focus(), "menu initial focus")
	key(KEY_DOWN)
	await settle()
	check(edit.has_focus(), "keyboard next")
	key(KEY_ENTER)
	await settle()
	check(ui.flow.current == Screen.OPTIONS and ui.options.hints.has_focus(), "open settings")
	key(KEY_SPACE)
	check(not ui.options.hints.button_pressed, "keyboard toggle")
	key(KEY_ESCAPE)
	await settle()
	check(ui.flow.current == Screen.MENU and edit.has_focus(), "cancel restores focus")
	check(ui.settings.hints and commits.is_empty(), "cancel discards draft")
	click(edit)
	await settle()
	check(ui.options.hints.button_pressed, "reopen from stored value")
	click(ui.options.hints)
	ui.options.quality.select(ui.options.quality.get_item_index(40))
	ui.options.tabs.get_tab_bar().grab_focus()
	key(KEY_RIGHT)
	await settle()
	check(ui.options.tabs.current_tab == 1, "tab navigation")
	click(ui.options.music)
	ui.options.volume.grab_focus()
	key(KEY_LEFT)
	await settle()
	check(ui.options.volume.value == 69, "keyboard slider")
	check(ui.settings.hints and ui.settings.music, "draft stays local")
	click(ui.options.apply_button)
	await settle()
	check(ui.flow.current == Screen.MENU and commits.size() == 1, "one commit")
	check(not ui.settings.hints and not ui.settings.music, "toggle commit")
	check(ui.settings.quality == 40 and ui.settings.volume == 69, "stable quality and volume")
	ui.options.apply_requested.emit()
	check(commits.size() == 1, "reject stale Apply")
	if not commits.is_empty():
		commits[0].volume = 0
	check(ui.settings.volume == 69, "detached snapshot")


func gameplay() -> void:
	check(not ui.dispatch(Event.CONFIRM), "invalid transition")
	click(ui.pages.start)
	await settle()
	check(ui.flow.current == Screen.PLAY and ui.pages.action.has_focus(), "mouse start")
	await physics_frame
	await physics_frame
	check(demo.ticks > 0, "world advances")
	joy(JOY_BUTTON_A)
	await settle()
	check(demo.energy == 1, "joypad accept once")
	await tap(ui.pages.action)
	await settle()
	check(demo.energy == 2, "touch once")
	joy(JOY_BUTTON_B)
	await settle()
	check(paused and ui.flow.current == Screen.PAUSE, "joypad back pauses")
	await paused_settings()
	await leave_confirmation()


func paused_settings() -> void:
	var ticks: int = demo.ticks
	var edit = ui.pages.pause.get_node("Settings")
	for iteration in 3:
		click(edit)
		await settle()
		ui.pages.action.pressed.emit()
		ui.pages.resume.pressed.emit()
		check(demo.energy == 2 and ui.flow.current == Screen.OPTIONS, "background ignored")
		ui.options.volume.value = 23
		key(KEY_ESCAPE)
		await settle()
		check(edit.has_focus() and paused and ui.settings.volume == 69, "pause focus + discard")
	check(ticks == demo.ticks, "simulation suspended")
	click(edit)
	await settle()
	ui.options.volume.value = 42
	click(ui.options.apply_button)
	await settle()
	check(ui.flow.current == Screen.PAUSE and paused, "apply keeps pause")
	check(edit.has_focus() and commits.size() == 2, "apply restores pause focus once")
	check(ui.settings.volume == 42 and demo.ticks == ticks, "pause retains new settings")
	click(edit)
	await settle()
	check(ui.options.volume.value == 42, "next edit starts from last commit")
	ui.back()
	await settle()
	click(ui.pages.resume)
	await physics_frame
	await physics_frame
	check(not paused and demo.ticks > ticks, "resume world once")


func leave_confirmation() -> void:
	ui.notification(Node.NOTIFICATION_WM_GO_BACK_REQUEST)
	await settle()
	check(paused and ui.flow.current == Screen.PAUSE, "system back")
	var leave = ui.pages.pause.get_node("Leave")
	click(leave)
	await settle()
	check(ui.pages.safe_choice.has_focus(), "safe focus in modal")
	key(KEY_ESCAPE)
	await settle()
	check(leave.has_focus() and paused and demo.energy == 2, "abort exit")
	click(leave)
	await settle()
	click(ui.pages.confirm.get_node("Confirm"))
	await settle()
	check(ui.flow.current == Screen.MENU and not paused and demo.energy == 0, "confirm exit")
	ui.pages.confirm.get_node("Confirm").pressed.emit()
	check(ui.flow.current == Screen.MENU, "ignore duplicate confirm")


func layouts() -> void:
	for dims in [Vector2i(320, 568), Vector2i(568, 320), Vector2i(960, 540), Vector2i(1920, 1080)]:
		root.size = dims
		ui.set_safe_insets(Vector4(14, 18, 8, 12))
		ui.dispatch(Event.EDIT)
		await settle()
		var rect: Rect2 = ui.panel.get_global_rect()
		var safe := Rect2(Vector2(14, 18), Vector2(dims) - Vector2(22, 30))
		print("LAYOUT ", dims, " viewport=", ui.size, " panel=", rect)
		check(ui.size.is_equal_approx(Vector2(dims)) and safe.encloses(rect), "panel " + str(dims))
		check(ui.options.hints.size.x >= 48 and ui.options.hints.size.y >= 48, "target " + str(dims))
		ui.options.cancel_button.grab_focus()
		await settle()
		check(ui.scroll.get_global_rect().encloses(ui.options.cancel_button.get_global_rect()), "scroll " + str(dims))
		ui.back()
		await settle()


func input_edges() -> void:
	var edit = ui.pages.menu.get_node("Settings")
	edit.grab_focus()
	ui.dispatch(Event.EDIT)
	await settle()
	click(ui.options.quality)
	await settle()
	check(ui.options.quality.get_popup().visible, "native popup opens")
	ui.back()
	await settle()
	check(ui.flow.current == Screen.OPTIONS and not ui.options.quality.get_popup().visible, "popup first back")
	edit.disabled = true
	ui.back()
	await settle()
	check(ui.pages.start.has_focus(), "disabled trigger falls back")
	edit.disabled = false
	var events: Array = []
	ui.menu_back_requested.connect(func(): events.append(1))
	key(KEY_ESCAPE)
	await settle()
	check(events.size() == 1 and ui.flow.current == Screen.MENU, "menu back delegates")
	joy(JOY_BUTTON_DPAD_DOWN)
	await settle()
	check(edit.has_focus(), "joypad navigation")
	ui.pages.start.grab_focus()
	ui.pages.start.disabled = true
	click(ui.pages.start)
	check(ui.flow.current == Screen.MENU, "disabled click ignored")
	ui.pages.start.disabled = false
	ui.pages.start.grab_focus()


func first_pause_edit() -> void:
	click(ui.pages.start)
	await settle()
	key(KEY_ESCAPE)
	await settle()
	var edit = ui.pages.pause.get_node("Settings")
	click(edit)
	await settle()
	var visible_rect: Rect2 = ui.scroll.get_global_rect()
	check(visible_rect.encloses(ui.options.apply_button.get_global_rect()), "first Apply visible")
	check(visible_rect.encloses(ui.options.cancel_button.get_global_rect()), "first Cancel visible")
	click(ui.options.cancel_button)
	await settle()
	check(paused and edit.has_focus() and ui.flow.current == Screen.PAUSE, "first Cancel by mouse")
	check(commits.is_empty(), "first Cancel no commit")
	demo.queue_free()
	await settle()
	await enter()


func run() -> void:
	prior_buttons = InputMap.action_get_events("ui_accept").size()
	root.size = Vector2i(960, 640)
	await enter()
	await first_pause_edit()
	controls()
	await input_edges()
	await menu_options()
	await gameplay()
	await layouts()
	ui.dispatch(Event.START)
	ui.dispatch(Event.PAUSE)
	demo.queue_free()
	await settle()
	check(InputMap.action_get_events("ui_accept").size() == prior_buttons, "restore input bindings")
	check(not paused and root.get_child_count() == 0, "teardown restores pause")
	await enter()
	check(ui.pages.start.has_focus() and ui.flow.current == Screen.MENU, "clean second entry")
	ui.configure({"title":"Атлас", "action":"Дальше", "metric":"Кристаллы"})
	ui.set_progress(3, 10)
	check(ui.pages.heading.text == "Атлас" and ui.pages.action.text == "Дальше", "custom captions")
	check(ui.pages.readout.text.contains("Кристаллы") and ui.pages.progress.value == 3, "custom HUD")
	demo.queue_free()
	await settle()
	print(JSON.stringify({"checks":checked, "failures":failures}))
	quit(0 if failures.is_empty() else 1)
