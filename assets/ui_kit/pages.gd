extends RefCounted
## Passive views. The owner supplies commands and updates the HUD. Dmitry Osin.

const W := preload("widgets.gd")
const Palette := W.Palette

var menu := W.column(&"Menu")
var pause := W.column(&"Pause")
var confirm := W.column(&"Confirm")
var hud := W.column(&"Hud")
var heading := W.label("Орбита", 36)
var eyebrow := W.label("01   /   ПОЛЁТ", 14, Palette.MINT)
var metric_text := "Энергия"
var action_hint := "Нажмите «Импульс» для набора энергии"
var completed_text := "Орбита достигнута"
var question := W.label("Завершить полёт?", 24)
var consequence := W.label("Прогресс этого полёта будет сброшен.", 16, Palette.MUTED)
var start: Button
var resume: Button
var safe_choice: Button
var pause_button: Button
var action: Button
var progress := ProgressBar.new()
var readout := W.label("")
var hint := W.label("", 15, Palette.MUTED)


func build(commands: Dictionary) -> void:
	start = W.button(&"Start", "Начать", commands.start, true)
	menu.add_child(eyebrow)
	menu.add_child(heading)
	menu.add_child(start)
	menu.add_child(W.button(&"Settings", "Настройки", commands.menu_edit))
	resume = W.button(&"Resume", "Продолжить", commands.resume, true)
	pause.add_child(W.label("Пауза", 28))
	pause.add_child(resume)
	pause.add_child(W.button(&"Settings", "Настройки", commands.pause_edit))
	pause.add_child(W.button(&"Leave", "В главное меню", commands.leave))
	safe_choice = W.button(&"Cancel", "Остаться", commands.cancel, true)
	confirm.add_child(question)
	confirm.add_child(consequence)
	confirm.add_child(safe_choice)
	confirm.add_child(W.button(&"Confirm", "Завершить", commands.confirm))
	_build_hud(commands)


func _build_hud(commands: Dictionary) -> void:
	pause_button = W.button(&"Pause", "Пауза", commands.pause)
	action = W.button(&"Action", "Импульс", commands.action, true)
	progress.name = "Progress"
	progress.show_percentage = false
	progress.custom_minimum_size.y = 12
	hud.add_child(readout)
	hud.add_child(progress)
	hud.add_child(hint)
	var row := HBoxContainer.new()
	row.name = "Commands"
	row.add_child(action)
	row.add_child(pause_button)
	hud.add_child(row)


func set_progress(value: int, total: int) -> void:
	var maximum := maxi(0, total)
	var shown := clampi(value, 0, maximum)
	progress.max_value = maxi(1, maximum)
	progress.value = shown
	readout.text = tr(metric_text) + "   " + str(shown) + " / " + str(maximum)
	hint.text = tr(completed_text) if maximum > 0 and shown == maximum else tr(action_hint)
