extends RefCounted
## Local palette. No project-wide theme replacement. Author: Dmitry Osin.

const INK := Color("0b1528")
const PANEL := Color("13223a")
const BASE := Color("233855")
const TEXT := Color("f2f7ff")
const MUTED := Color("b0c5de")
const MINT := Color("68e2c5")
const AMBER := Color("ffd280")


static func box(fill: Color, edge := Color.TRANSPARENT, width := 0, radius := 12) -> StyleBoxFlat:
	var style := StyleBoxFlat.new()
	style.bg_color = fill
	style.border_color = edge
	style.set_border_width_all(width)
	style.set_corner_radius_all(radius)
	style.content_margin_left = 12
	style.content_margin_right = 12
	style.content_margin_top = 6
	style.content_margin_bottom = 6
	return style


static func button_styles(skin: Theme, kind: StringName, normal: Color, hover: Color, down: Color) -> void:
	var fills := {"normal":normal, "hover":hover, "pressed":down,
		"hover_pressed":down, "disabled":Color("202e43")}
	for state in fills:
		skin.set_stylebox(state, kind, box(fills[state]))
		var ink := INK if kind == &"Primary" else TEXT
		var token: String = "font_color" if state == "normal" else "font_" + state + "_color"
		skin.set_color(token, kind, MUTED if state == "disabled" else ink)
	skin.set_color("font_focus_color", kind, INK if kind == &"Primary" else TEXT)
	skin.set_stylebox("focus", kind, box(Color.TRANSPARENT, AMBER, 3))


static func create() -> Theme:
	var skin := Theme.new()
	skin.default_font_size = 17
	skin.set_type_variation(&"Primary", &"Button")
	button_styles(skin, &"Button", BASE, Color("304c70"), Color("36587d"))
	button_styles(skin, &"Primary", MINT, Color("95f2dc"), Color("4db799"))
	for kind in [&"CheckBox", &"CheckButton", &"OptionButton", &"HSlider", &"TabBar"]:
		skin.set_stylebox("focus", kind, box(Color.TRANSPARENT, AMBER, 3))
	skin.set_color("font_color", &"Label", TEXT)
	skin.set_stylebox("panel", &"PanelContainer", box(PANEL, Color("355073"), 1, 18))
	skin.set_stylebox("panel", &"TabContainer", box(PANEL))
	skin.set_stylebox("tab_selected", &"TabContainer", box(BASE))
	skin.set_stylebox("tab_unselected", &"TabContainer", box(INK))
	skin.set_stylebox("background", &"ProgressBar", box(INK, Color.TRANSPARENT, 0, 6))
	skin.set_stylebox("fill", &"ProgressBar", box(MINT, Color.TRANSPARENT, 0, 6))
	skin.set_constant("separation", &"VBoxContainer", 10)
	skin.set_constant("separation", &"HBoxContainer", 10)
	return skin
