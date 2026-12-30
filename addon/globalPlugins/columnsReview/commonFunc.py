# -*- coding: UTF-8 -*-
# Utility functions for the Columns Review add-on

from collections.abc import Mapping
import ctypes
import winUser

# We need to store original NVDA gettext function,
# to be able to take advantage of messages translated in NVDA core.
NVDALocale = _


WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.wintypes.BOOL, ctypes.wintypes.HWND, ctypes.wintypes.LPARAM)


def findAllDescendantWindows(parent, visible=None, controlID=None, className=None):
	"""See windowUtils.findDescendantWindow for parameters documentation."""
	results = []

	@WNDENUMPROC
	def callback(window, data):
		if (
			(visible is None or winUser.isWindowVisible(window) == visible)
			and (not controlID or winUser.getControlID(window) == controlID)
			and (not className or winUser.getClassName(window) == className)
		):
			results.append(window)
		return True

	# call previous func until it returns True,
	# thus always, getting all windows
	ctypes.windll.user32.EnumChildWindows(parent, callback, 0)
	# return all results
	return results


_scriptGesturesCache = None


def _clearScriptGesturesCache():
	global _scriptGesturesCache
	_scriptGesturesCache = None


def _freezeValue(value):
	if isinstance(value, bool):
		return ("bool", value)
	if value is None or isinstance(value, (str, bytes, int, float)):
		return value
	if isinstance(value, Mapping):
		items = tuple((_freezeValue(k), _freezeValue(v)) for k, v in value.items())
		try:
			return ("dict", tuple(sorted(items, key=lambda pair: pair[0])))
		except TypeError:
			return ("dict", items)
	if isinstance(value, (list, tuple)):
		return (type(value).__name__, tuple(_freezeValue(item) for item in value))
	if isinstance(value, (set, frozenset)):
		items = tuple(_freezeValue(item) for item in value)
		try:
			return (type(value).__name__, tuple(sorted(items)))
		except TypeError:
			return (type(value).__name__, frozenset(items))
	if callable(value) or isinstance(value, type):
		return value
	raise TypeError(f"Unsupported value type for gesture map snapshot: {type(value).__name__}")


def _freezeMapping(mapping):
	if mapping is None:
		return None
	if isinstance(mapping, (Mapping, list, tuple, set, frozenset)):
		return _freezeValue(mapping)
	raise TypeError(f"Unsupported mapping type for gesture map snapshot: {type(mapping).__name__}")


def _getBrailleGestureMap():
	try:
		import braille
	except Exception:
		return None
	handler = getattr(braille, "handler", None)
	display = getattr(handler, "display", None)
	gestureMap = getattr(display, "gestureMap", None)
	return getattr(gestureMap, "_map", None)


def _getGestureMapsSnapshot(manager, scriptFuncs):
	try:
		userMap = _freezeMapping(getattr(getattr(manager, "userGestureMap", None), "_map", None))
		localeMap = _freezeMapping(getattr(getattr(manager, "localeGestureMap", None), "_map", None))
		brailleMap = _freezeMapping(_getBrailleGestureMap())
		ownerMaps = []
		seenOwners = set()
		for scriptFunc in scriptFuncs:
			owner = getattr(scriptFunc, "__self__", None)
			if owner is None or id(owner) in seenOwners:
				continue
			seenOwners.add(id(owner))
			ownerMaps.append((id(owner), _freezeMapping(getattr(owner, "_gestureMap", None))))
		return (userMap, localeMap, brailleMap, tuple(ownerMaps))
	except TypeError:
		return None


# to get NVDA script gestures, regardless its user remap
def getScriptGestures(*args):
	global _scriptGesturesCache
	from inputCore import manager

	argsKey = tuple(args)
	snapshot = _getGestureMapsSnapshot(manager, argsKey)
	if (
		snapshot is not None
		and _scriptGesturesCache is not None
		and _scriptGesturesCache["snapshot"] == snapshot
	):
		cached = _scriptGesturesCache["entries"].get(argsKey)
		if cached is not None:
			return {fn: list(gestures) for fn, gestures in cached.items()}

	allGestures = manager.getAllGestureMappings()
	scriptDict = {}
	for scriptFunc in argsKey:
		try:
			scriptCategory = (
				scriptFunc.category
				if hasattr(scriptFunc, "category")
				else scriptFunc.__self__.__class__.scriptCategory
			)
			scriptDoc = scriptFunc.__doc__
			script = allGestures[scriptCategory][scriptDoc]
			scriptDict[scriptFunc] = list(script.gestures)
		except Exception:
			pass
	# try to avoid garbageHandler warnings
	del allGestures
	if snapshot is not None:
		if _scriptGesturesCache is None or _scriptGesturesCache["snapshot"] != snapshot:
			_scriptGesturesCache = {"snapshot": snapshot, "entries": {}}
		_scriptGesturesCache["entries"][argsKey] = scriptDict
	return {fn: list(gestures) for fn, gestures in scriptDict.items()}
