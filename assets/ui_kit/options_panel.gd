extends VBoxContainer
## Draft values belong to the form. Only Apply commits a snapshot. Dmitry Osin.

const W := preload("widgets.gd")
const QUALITIES := {10:"Экономно", 20:"Баланс", 40:"Детально"}
signal apply_requested
signal cancel_requested

var tabs := TabContainer.new()
var hints := W.toggle(&"Hints", "Подсказки")
var music := W.toggle(&"Music", "Музыка", true)
var volume := W.slider(&"Volume", "Громкость")
var quality := W.choice(&"Quality", QUALITIES)
var percent := W.label("")
var apply_button := W.button(&"Apply", "Применить", apply_requested.emit, true)
var cancel_button := W.button(&"Cancel", "Отмена", cancel_requested.emit)


func _ready() -> void:
	name = "Options"
	add_child(W.label("Настройки", 25))
	add_child(tabs)
	tabs.name = "Tabs"
	var general := W.column(&"General")
	var sound := W.column(&"Audio")
	tabs.add_child(general)
	tabs.add_child(sound)
	tabs.set_tab_title(0, tr("Игра"))
	tabs.set_tab_title(1, tr("Звук"))
	tabs.use_hidden_tabs_for_min_size = false
	tabs.get_tab_bar().focus_mode = Control.FOCUS_ALL
	tabs.get_tab_bar().custom_minimum_size.y = 48
	general.add_child(hints)
	general.add_child(W.label("Качество графики"))
	general.add_child(quality)
	sound.add_child(music)
	sound.add_child(percent)
	sound.add_child(volume)
	volume.value_changed.connect(_refresh_level)
	add_child(apply_button)
	add_child(cancel_button)


func display(values: Dictionary) -> void:
	tabs.current_tab = 0
	hints.set_pressed_no_signal(values.get("hints", true))
	music.set_pressed_no_signal(values.get("music", true))
	volume.set_value_no_signal(clampf(values.get("volume", 70), 0, 100))
	_refresh_level(volume.value)
	var id: int = values.get("quality", 20)
	quality.select(quality.get_item_index(id if QUALITIES.has(id) else 20))


func snapshot() -> Dictionary:
	return {"hints":hints.button_pressed, "music":music.button_pressed,
		"volume":roundi(volume.value), "quality":quality.get_selected_id()}


func _refresh_level(value: float) -> void:
	percent.text = tr("Громкость") + "   " + str(roundi(value)) + "%"
