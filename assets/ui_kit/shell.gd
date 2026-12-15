extends Control
## Attach under a CanvasLayer. The host owns session, persistence and pause. Dmitry Osin.

const Flow := preload("flow.gd")
const Screen := Flow.Screen
const Event := Flow.Event
const Palette := preload("skin.gd")
const Pages := preload("pages.gd")
const Options := preload("options_panel.gd")

signal screen_changed(previous: int, current: int)
signal settings_applied(values: Dictionary)
signal action_requested
signal menu_back_requested

var flow := Flow.new()
var pages := Pages.new()
var options := Options.new()
var settings := {"hints":true, "music":true, "volume":70, "quality":20}
var _shade := ColorRect.new()
var panel := PanelContainer.new()
var scroll := ScrollContainer.new()
var _body := VBoxContainer.new()
var _views: Dictionary
var _focus: Dictionary
var _history := {}
var _insets := Vector4.ZERO
var _presentation := {}
var _progress := Vector2i.ZERO


func _ready() -> void:
	process_mode = Node.PROCESS_MODE_ALWAYS
	set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	mouse_filter = Control.MOUSE_FILTER_IGNORE
	theme = Palette.create()
	_build_panel()
	pages.build(_commands())
	options.apply_requested.connect(_request.bind(Screen.OPTIONS, Event.APPLY))
	options.cancel_requested.connect(_request.bind(Screen.OPTIONS, Event.BACK))
	_views = {Screen.MENU:pages.menu, Screen.PLAY:pages.hud, Screen.PAUSE:pages.pause,
		Screen.OPTIONS:options, Screen.CONFIRM:pages.confirm}
	_focus = {Screen.MENU:pages.start, Screen.PLAY:pages.action, Screen.PAUSE:pages.resume,
		Screen.OPTIONS:options.hints, Screen.CONFIRM:pages.safe_choice}
	for view in _views.values():
		_body.add_child(view)
		view.hide()
	configure(_presentation)
	set_settings(settings)
	resized.connect(_layout)
	_body.minimum_size_changed.connect(_layout)
	_show_current()


func _build_panel() -> void:
	_shade.color = Color("070e21a6")
	_shade.mouse_filter = Control.MOUSE_FILTER_STOP
	add_child(_shade)
	_shade.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	add_child(panel)
	panel.name = "Card"
	panel.add_child(scroll)
	scroll.follow_focus = true
	scroll.horizontal_scroll_mode = ScrollContainer.SCROLL_MODE_DISABLED
	_body.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	scroll.add_child(_body)


func _commands() -> Dictionary:
	return {
		"start":_request.bind(Screen.MENU, Event.START),
		"menu_edit":_request.bind(Screen.MENU, Event.EDIT),
		"pause":_request.bind(Screen.PLAY, Event.PAUSE),
		"resume":_request.bind(Screen.PAUSE, Event.RESUME),
		"pause_edit":_request.bind(Screen.PAUSE, Event.EDIT),
		"leave":_request.bind(Screen.PAUSE, Event.LEAVE),
		"cancel":_request.bind(Screen.CONFIRM, Event.BACK),
		"confirm":_request.bind(Screen.CONFIRM, Event.CONFIRM),
		"action":_action
	}


func _action() -> void:
	if flow.current == Screen.PLAY:
		action_requested.emit()


func _request(owner: int, event: int) -> void:
	if flow.current == owner:
		dispatch(event)


func dispatch(event: int) -> bool:
	var previous := flow.current
	var focused := get_viewport().gui_get_focus_owner()
	if not flow.advance(event):
		return false
	if event in [Event.EDIT, Event.LEAVE] and focused and _views[previous].is_ancestor_of(focused):
		_history[previous] = weakref(focused)
	if event == Event.CONFIRM:
		_history.clear()
	var committed := {}
	if event == Event.APPLY:
		set_settings(options.snapshot())
		committed = settings.duplicate()
	_show_current()
	screen_changed.emit(previous, flow.current)
	if event == Event.APPLY:
		settings_applied.emit(committed)
	return true


func configure(copy: Dictionary) -> void:
	_presentation.merge(copy, true)
	if not pages.action:
		return
	pages.heading.text = _presentation.get("title", pages.heading.text)
	pages.eyebrow.text = _presentation.get("section", pages.eyebrow.text)
	pages.action.text = _presentation.get("action", pages.action.text)
	pages.action.tooltip_text = pages.action.text
	pages.question.text = _presentation.get("question", pages.question.text)
	pages.consequence.text = _presentation.get("consequence", pages.consequence.text)
	pages.metric_text = _presentation.get("metric", pages.metric_text)
	pages.action_hint = _presentation.get("hint", pages.action_hint)
	pages.completed_text = _presentation.get("complete", pages.completed_text)
	set_progress(_progress.x, _progress.y)


func set_progress(value: int, maximum: int) -> void:
	_progress = Vector2i(value, maximum)
	if pages.action:
		pages.set_progress(value, maximum)


func set_settings(values: Dictionary) -> void:
	if not options.is_node_ready():
		settings = values.duplicate()
		return
	options.display(values)
	settings = options.snapshot()
	pages.hint.visible = settings.hints


func _show_current() -> void:
	if flow.current == Screen.OPTIONS:
		options.display(settings)
	for key in _views:
		_views[key].visible = key == flow.current
	_shade.visible = flow.current != Screen.PLAY
	scroll.scroll_vertical = 0
	_layout()
	var target: Control = _focus[flow.current]
	var saved: WeakRef = _history.get(flow.current)
	_history.erase(flow.current)
	if saved and _can_focus(saved.get_ref()):
		target = saved.get_ref()
	if _can_focus(target):
		target.grab_focus()
		scroll.ensure_control_visible.call_deferred(target)


func _can_focus(node: Control) -> bool:
	if not node or not node.is_visible_in_tree() or node.focus_mode == Control.FOCUS_NONE:
		return false
	return not (node is BaseButton and node.disabled)


func set_safe_insets(insets: Vector4) -> void:
	_insets = insets.max(Vector4.ZERO)
	if is_node_ready():
		_layout()


func _layout() -> void:
	var begin := Vector2(_insets.x, _insets.y) + Vector2(12, 12)
	var available := size - begin - Vector2(_insets.z, _insets.w) - Vector2(12, 12)
	var width := minf(432, available.x)
	var height := minf(_body.get_combined_minimum_size().y + 28, available.y)
	panel.size = Vector2(maxf(width, 1), maxf(height, 1))
	var offset := (available - panel.size) * 0.5
	if flow.current == Screen.PLAY:
		offset.y = 0
	panel.position = (begin + offset).floor()


func back() -> void:
	var popup := options.quality.get_popup()
	if popup.visible:
		popup.hide()
		options.quality.grab_focus()
		return
	if flow.current == Screen.MENU:
		menu_back_requested.emit()
		return
	dispatch(Event.BACK)


func _unhandled_input(event: InputEvent) -> void:
	if event.is_action_pressed(&"ui_cancel"):
		get_viewport().set_input_as_handled()
		back()


func _notification(what: int) -> void:
	if what == NOTIFICATION_WM_GO_BACK_REQUEST and is_node_ready():
		back()
