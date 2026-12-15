extends VBoxContainer
## Bind the view once. Persist only the latest committed change.

signal hints_changed(value: bool)
signal volume_preview(value: float)
signal volume_committed(value: float)
signal quality_changed(id: int)
signal close_requested

var hints := CheckBox.new()
var volume := HSlider.new()
var quality := OptionButton.new()
var back := Button.new()
enum Edit { CLEAN, WAITING, DRAG, DRAG_DIRTY }
var _edit := Edit.CLEAN
var _pending := Timer.new()


func _ready() -> void:
	volume.min_value = 0.0
	volume.max_value = 1.0
	volume.step = 0.01
	quality.add_item(tr("QUALITY_BALANCED"), 10)
	quality.add_item(tr("QUALITY_HIGH"), 20)
	for widget in [hints, volume, quality, back]:
		widget.custom_minimum_size = Vector2(220, 52)
		widget.focus_mode = Control.FOCUS_ALL
		add_child(widget)
	_pending.one_shot = true
	_pending.wait_time = 0.3
	add_child(_pending)
	hints.toggled.connect(hints_changed.emit)
	volume.value_changed.connect(_preview)
	volume.drag_started.connect(_drag_started)
	volume.drag_ended.connect(_drag_ended)
	_pending.timeout.connect(_commit)
	quality.item_selected.connect(_choose)
	back.pressed.connect(_close)
	refresh_text()


func refresh_text() -> void:
	hints.text = tr("SETTINGS_HINTS")
	back.text = tr("NAV_BACK")
	volume.tooltip_text = tr("VOLUME")
	quality.set_item_text(0, tr("QUALITY_BALANCED"))
	quality.set_item_text(1, tr("QUALITY_HIGH"))


func display(enabled: bool, value: float, quality_id: int) -> void:
	hints.set_pressed_no_signal(enabled)
	if _edit == Edit.CLEAN:
		volume.set_value_no_signal(value)
	quality.select(quality.get_item_index(quality_id))


func _choose(index: int) -> void:
	quality_changed.emit(quality.get_item_id(index))


func _preview(value: float) -> void:
	if _edit in [Edit.DRAG, Edit.DRAG_DIRTY]:
		_edit = Edit.DRAG_DIRTY
	else:
		_edit = Edit.WAITING
		_pending.start()
	volume_preview.emit(value)


func _drag_started() -> void:
	_pending.stop()
	_edit = Edit.DRAG if _edit == Edit.CLEAN else Edit.DRAG_DIRTY


func _drag_ended(_changed: bool) -> void:
	flush()


func _commit() -> void:
	_edit = Edit.CLEAN
	volume_committed.emit(volume.value)


func flush() -> void:
	_pending.stop()
	if _edit in [Edit.WAITING, Edit.DRAG_DIRTY]:
		_commit()
	else:
		_edit = Edit.CLEAN


func _close() -> void:
	flush()
	close_requested.emit()
