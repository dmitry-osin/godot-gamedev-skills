extends RefCounted
## Legal navigation is a closed set. Only leaf pages can be popped. Dmitry Osin.

enum Screen { MENU, PLAY, PAUSE, OPTIONS, CONFIRM }
enum Event { START, PAUSE, RESUME, EDIT, APPLY, LEAVE, CONFIRM, BACK }

var _stack: Array[int] = [Screen.MENU]
var current: int:
	get: return _stack.back()


func advance(event: int) -> bool:
	match current:
		Screen.MENU:
			return _from_menu(event)
		Screen.PLAY:
			if event in [Event.PAUSE, Event.BACK]:
				_stack.push_back(Screen.PAUSE)
				return true
		Screen.PAUSE:
			return _from_pause(event)
		Screen.OPTIONS:
			return _pop_if(event in [Event.APPLY, Event.BACK])
		Screen.CONFIRM:
			if event == Event.CONFIRM:
				_stack.assign([Screen.MENU])
				return true
			return _pop_if(event == Event.BACK)
	return false


func _from_menu(event: int) -> bool:
	match event:
		Event.START:
			_stack.assign([Screen.PLAY])
		Event.EDIT:
			_stack.push_back(Screen.OPTIONS)
		_:
			return false
	return true


func _from_pause(event: int) -> bool:
	match event:
		Event.EDIT:
			_stack.push_back(Screen.OPTIONS)
		Event.LEAVE:
			_stack.push_back(Screen.CONFIRM)
		_:
			return _pop_if(event in [Event.BACK, Event.RESUME])
	return true


func _pop_if(allowed: bool) -> bool:
	if not allowed or _stack.size() < 2:
		return false
	_stack.pop_back()
	return true
