extends RefCounted
## Construct native controls before attaching them to a container. Dmitry Osin.

const Palette := preload("skin.gd")


static func label(text: String, size := 17, color := Palette.TEXT) -> Label:
	var item := Label.new()
	item.text = text
	item.mouse_filter = Control.MOUSE_FILTER_IGNORE
	item.add_theme_font_size_override("font_size", size)
	item.add_theme_color_override("font_color", color)
	item.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	return item


static func interactive(item: Control, id: StringName) -> void:
	item.name = id
	item.custom_minimum_size = Vector2(48, 52)
	item.focus_mode = Control.FOCUS_ALL
	item.size_flags_horizontal = Control.SIZE_EXPAND_FILL


static func button(id: StringName, caption: String, callback: Callable, primary := false) -> Button:
	var item := Button.new()
	interactive(item, id)
	item.text = caption
	item.text_overrun_behavior = TextServer.OVERRUN_TRIM_ELLIPSIS
	item.tooltip_text = caption
	if primary:
		item.theme_type_variation = &"Primary"
	item.pressed.connect(callback)
	return item


static func toggle(id: StringName, caption: String, as_switch := false) -> Button:
	var item: Button = CheckButton.new() if as_switch else CheckBox.new()
	interactive(item, id)
	item.text = caption
	item.tooltip_text = caption
	item.text_overrun_behavior = TextServer.OVERRUN_TRIM_ELLIPSIS
	return item


static func slider(id: StringName, caption: String) -> HSlider:
	var item := HSlider.new()
	interactive(item, id)
	item.min_value = 0
	item.max_value = 100
	item.step = 1
	item.tooltip_text = caption
	item.scrollable = false
	return item


static func choice(id: StringName, entries: Dictionary) -> OptionButton:
	var item := OptionButton.new()
	interactive(item, id)
	item.fit_to_longest_item = false
	for key in entries:
		item.add_item(entries[key], key)
	return item


static func column(id: StringName) -> VBoxContainer:
	var item := VBoxContainer.new()
	item.name = id
	item.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	return item


static func margin(pixels: int) -> MarginContainer:
	var item := MarginContainer.new()
	for side in ["top", "bottom", "left", "right"]:
		item.add_theme_constant_override("margin_" + side, pixels)
	return item
