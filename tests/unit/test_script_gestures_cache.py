"""Unit tests for getScriptGestures caching and profile-switch gesture rebinding."""

import ctypes
import ctypes.wintypes
import importlib.util
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import patch


ADDON_DIR = Path(__file__).resolve().parents[2] / "addon" / "globalPlugins" / "columnsReview"
COMMON_FUNC_PATH = ADDON_DIR / "commonFunc.py"
INIT_PATH = ADDON_DIR / "__init__.py"


class _FakeScriptMapping:
	def __init__(self, gestures):
		self.gestures = list(gestures)


class _FakeCommands:
	scriptCategory = "System"

	def __init__(self):
		self._gestureMap = {"kb:NVDA+f": self.script_reportFormatting}

	def script_reportFormatting(self, gesture=None):
		pass

	script_reportFormatting.__doc__ = "Report formatting"

	def script_reportCurrentSelection(self, gesture=None):
		pass

	script_reportCurrentSelection.__doc__ = "Report selection"

	def script_sayAll(self, gesture=None):
		pass

	script_sayAll.__doc__ = "Say all"

	def script_reportCurrentFocus(self, gesture=None):
		pass

	script_reportCurrentFocus.__doc__ = "Report focus"

	def script_reportCurrentLine(self, gesture=None):
		pass

	script_reportCurrentLine.__doc__ = "Report line"


class _FakeInputCoreManager:
	def __init__(self, commands):
		self.userGestureMap = SimpleNamespace(
			_map={"kb:NVDA+f": [("globalCommands", "GlobalCommands", "reportFormatting")]},
		)
		self.localeGestureMap = SimpleNamespace(
			_map={
				"kb:NVDA+shift+upArrow": [
					("globalCommands", "GlobalCommands", "reportCurrentSelection"),
				],
			},
		)
		self.commands = commands
		self.callCount = 0
		self.gesturesByDoc = {
			"Report formatting": ["kb:NVDA+f"],
			"Report selection": ["kb:NVDA+shift+upArrow"],
			"Say all": ["kb:NVDA+downArrow"],
			"Report focus": ["kb:NVDA+tab"],
			"Report line": ["kb:NVDA+upArrow"],
		}

	def getAllGestureMappings(self):
		self.callCount += 1
		return {
			"System": {
				doc: _FakeScriptMapping(gestures)
				for doc, gestures in self.gesturesByDoc.items()
			},
		}


def _makeBrailleModule(gestureMap=None):
	braille = ModuleType("braille")
	if gestureMap is None:
		braille.handler = SimpleNamespace(display=None)
	else:
		braille.handler = SimpleNamespace(
			display=SimpleNamespace(gestureMap=SimpleNamespace(_map=gestureMap)),
		)
	return braille


def _loadCommonFunc(modules):
	spec = importlib.util.spec_from_file_location("columnsReview_commonFunc_test", COMMON_FUNC_PATH)
	module = importlib.util.module_from_spec(spec)
	module._ = lambda text: text
	with patch.dict(sys.modules, modules):
		spec.loader.exec_module(module)
	return module


def _loadColumnsReviewPackage(modules, commonFuncModule):
	pkgName = "_columnsReview_test_pkg"
	pkg = ModuleType(pkgName)
	pkg.__path__ = [str(ADDON_DIR)]
	pkg.__file__ = str(INIT_PATH)

	def makeSub(name, **attrs):
		mod = ModuleType(f"{pkgName}.{name}")
		for key, value in attrs.items():
			setattr(mod, key, value)
		return mod

	class FakeConfigFromObject:
		def __init__(self, obj):
			self.obj = obj

		@property
		def numpadUsedForColumnsNavigation(self):
			return modules["config"]._state["useNumpadKeys"]

		@property
		def enabledModifiers(self):
			return modules["config"]._state["enabledModifiers"]

		@property
		def nextColumnsGroupKey(self):
			return modules["config"]._state["nextColumnsGroupKey"]

		@property
		def announceEmptyLists(self):
			return True

	class FakeRowsReader:
		@staticmethod
		def isSupported():
			return modules["config"]._state["sayAllSupported"]

	submodules = {
		pkgName: pkg,
		f"{pkgName}.actions": makeSub(
			"actions",
			ACTIONS=[],
			actionFromName=lambda name: None,
			configuredActions=lambda: {},
		),
		f"{pkgName}.commonFunc": commonFuncModule,
		f"{pkgName}.compat": makeSub(
			"compat",
			CTWRAPPER=SimpleNamespace(
				Role=SimpleNamespace(LIST=1, TREEVIEW=2, TABLE=3, LISTITEM=4, TABLEROW=5),
				State=SimpleNamespace(INVISIBLE=1, SELECTED=2),
			),
			TextRegion=type("TextRegion", (), {}),
			zeroItemsTemplate="%d items",
			rangeFunc=range,
		),
		f"{pkgName}.configManager": makeSub("configManager", ConfigFromObject=FakeConfigFromObject),
		f"{pkgName}.configSpec": makeSub("configSpec", confspec={}),
		f"{pkgName}.dialogs": makeSub(
			"dialogs",
			ColumnsReviewSettingsDialog=type("Dlg", (), {}),
			HeaderDialog=type("HDlg", (), {}),
		),
		f"{pkgName}.exceptions": makeSub(
			"exceptions",
			columnAtIndexNotVisible=type("columnAtIndexNotVisible", (Exception,), {}),
			noColumnAtIndex=type("noColumnAtIndex", (Exception,), {}),
		),
		f"{pkgName}.utils": makeSub("utils", _RowsReader=FakeRowsReader),
		f"{pkgName}.blockUntilConditionMet": makeSub(
			"blockUntilConditionMet",
			blockUntilConditionMet=lambda *a, **kw: (False, None),
		),
	}

	fullModules = dict(modules)
	fullModules.update(submodules)
	fullModules["ctypes"] = ctypes

	import builtins

	origGettext = getattr(builtins, "_", None)
	hasGettext = hasattr(builtins, "_")
	builtins._ = lambda text: text
	try:
		with patch.dict(sys.modules, fullModules):
			spec = importlib.util.spec_from_file_location(
				pkgName,
				INIT_PATH,
				submodule_search_locations=[str(ADDON_DIR)],
			)
			pkg.__spec__ = spec
			pkg.__package__ = pkgName
			spec.loader.exec_module(pkg)
			return pkg
	finally:
		if hasGettext:
			builtins._ = origGettext
		else:
			delattr(builtins, "_")


def _makeNvdaModules(manager, brailleMod):
	globalCommands = ModuleType("globalCommands")
	globalCommands.commands = manager.commands

	inputCore = ModuleType("inputCore")
	inputCore.manager = manager

	winUser = ModuleType("winUser")
	displayModel = ModuleType("displayModel")
	displayModel.DisplayModelTextInfo = type("DisplayModelTextInfo", (), {})

	nvdaObjects = ModuleType("NVDAObjects")
	nvdaObjects.__path__ = []
	iaccessible = ModuleType("NVDAObjects.IAccessible")
	iaccessible.__path__ = []
	iaccessible.getNVDAObjectFromEvent = lambda *a, **kw: None
	iaccessible.sysListView32 = SimpleNamespace(List=type("List", (), {}))
	mozilla = ModuleType("NVDAObjects.IAccessible.mozilla")
	mozilla.TextLeaf = type("TextLeaf", (), {})
	uiaMod = ModuleType("NVDAObjects.UIA")
	uiaMod.UIA = type("UIA", (), {})

	comtypes = ModuleType("comtypes")
	comtypes.__path__ = []
	comtypesClient = ModuleType("comtypes.client")
	comtypesClient.CreateObject = lambda *a, **kw: None
	comtypesGen = ModuleType("comtypes.gen")
	comtypesGen.__path__ = []
	ia2Lib = ModuleType("comtypes.gen.IAccessible2Lib")
	ia2Lib.IAccessible2 = type("IAccessible2", (), {})

	oleacc = ModuleType("oleacc")
	oleacc.STATE_SYSTEM_MULTISELECTABLE = 1
	oleacc.SELFLAG_TAKEFOCUS = 1
	oleacc.SELFLAG_TAKESELECTION = 2
	oleacc.SELFLAG_ADDSELECTION = 4

	scriptHandler = ModuleType("scriptHandler")
	scriptHandler.getLastScriptRepeatCount = lambda: 0

	tones = ModuleType("tones")
	tones.beep = lambda *a, **kw: None

	addonHandler = ModuleType("addonHandler")
	addonHandler.initTranslation = lambda: None
	addonHandler.getCodeAddon = lambda: SimpleNamespace(manifest={"summary": "Columns Review"})

	configMod = ModuleType("config")
	configMod.conf = SimpleNamespace(spec={})
	configMod._state = {
		"useNumpadKeys": True,
		"enabledModifiers": "NVDA+control",
		"nextColumnsGroupKey": ".",
		"sayAllSupported": True,
	}

	cursorManager = ModuleType("cursorManager")
	cursorManager.FindDialog = type("FindDialog", (), {})

	globalPluginHandler = ModuleType("globalPluginHandler")
	globalPluginHandler.GlobalPlugin = type("GlobalPlugin", (), {})

	globalVars = ModuleType("globalVars")
	globalVars.appArgs = SimpleNamespace(secure=False)

	gui = ModuleType("gui")
	gui.settingsDialogs = SimpleNamespace(NVDASettingsDialog=SimpleNamespace(categoryClasses=[]))

	logHandler = ModuleType("logHandler")
	logHandler.log = SimpleNamespace(info=lambda *a, **kw: None)

	return {
		"winUser": winUser,
		"inputCore": inputCore,
		"globalCommands": globalCommands,
		"braille": brailleMod,
		"displayModel": displayModel,
		"textInfos": ModuleType("textInfos"),
		"logHandler": logHandler,
		"NVDAObjects": nvdaObjects,
		"NVDAObjects.IAccessible": iaccessible,
		"NVDAObjects.IAccessible.mozilla": mozilla,
		"NVDAObjects.UIA": uiaMod,
		"comtypes": comtypes,
		"comtypes.client": comtypesClient,
		"comtypes.gen": comtypesGen,
		"comtypes.gen.IAccessible2Lib": ia2Lib,
		"oleacc": oleacc,
		"scriptHandler": scriptHandler,
		"tones": tones,
		"addonHandler": addonHandler,
		"api": ModuleType("api"),
		"config": configMod,
		"core": ModuleType("core"),
		"cursorManager": cursorManager,
		"eventHandler": ModuleType("eventHandler"),
		"globalPluginHandler": globalPluginHandler,
		"globalVars": globalVars,
		"gui": gui,
		"speech": ModuleType("speech"),
		"ui": ModuleType("ui"),
		"UIAHandler": ModuleType("UIAHandler"),
		"watchdog": SimpleNamespace(alive=lambda: None),
		"wx": ModuleType("wx"),
	}


class TestScriptGesturesCache(unittest.TestCase):
	def setUp(self):
		self.commands = _FakeCommands()
		self.manager = _FakeInputCoreManager(self.commands)
		self.brailleMod = _makeBrailleModule(
			{"br(test):dot1": [("globalCommands", "GlobalCommands", "reportFormatting")]},
		)
		self.modules = _makeNvdaModules(self.manager, self.brailleMod)
		self.commonFunc = _loadCommonFunc(self.modules)
		clear = getattr(self.commonFunc, "_clearScriptGesturesCache", None)
		if clear is not None:
			clear()

	def _call(self, *funcs):
		with patch.dict(sys.modules, self.modules):
			return self.commonFunc.getScriptGestures(*funcs)

	def test_repeated_calls_with_unchanged_maps_call_getAllGestureMappings_once(self):
		fn1 = self.commands.script_reportFormatting
		fn2 = self.commands.script_reportCurrentSelection

		first = self._call(fn1, fn2)
		second = self._call(fn1, fn2)

		self.assertEqual(self.manager.callCount, 1)
		self.assertEqual(first, second)
		self.assertEqual(first[fn1], ["kb:NVDA+f"])
		self.assertEqual(first[fn2], ["kb:NVDA+shift+upArrow"])

	def test_user_gesture_map_change_invalidates_cache(self):
		fn = self.commands.script_reportFormatting
		self.assertEqual(self._call(fn)[fn], ["kb:NVDA+f"])
		self.assertEqual(self.manager.callCount, 1)

		self.manager.userGestureMap._map["kb:NVDA+alt+f"] = [
			("globalCommands", "GlobalCommands", "reportFormatting"),
		]
		self.manager.gesturesByDoc["Report formatting"] = ["kb:NVDA+alt+f"]

		updated = self._call(fn)
		self.assertEqual(self.manager.callCount, 2)
		self.assertEqual(updated[fn], ["kb:NVDA+alt+f"])
		self.assertEqual(self._call(fn)[fn], ["kb:NVDA+alt+f"])
		self.assertEqual(self.manager.callCount, 2)

	def test_locale_gesture_map_change_invalidates_cache(self):
		fn = self.commands.script_reportCurrentSelection
		self.assertEqual(self._call(fn)[fn], ["kb:NVDA+shift+upArrow"])
		self.assertEqual(self.manager.callCount, 1)

		self.manager.localeGestureMap._map["kb:NVDA+shift+s"] = [
			("globalCommands", "GlobalCommands", "reportCurrentSelection"),
		]
		self.manager.gesturesByDoc["Report selection"] = ["kb:NVDA+shift+s"]

		updated = self._call(fn)
		self.assertEqual(self.manager.callCount, 2)
		self.assertEqual(updated[fn], ["kb:NVDA+shift+s"])
		self.assertEqual(self._call(fn)[fn], ["kb:NVDA+shift+s"])
		self.assertEqual(self.manager.callCount, 2)

	def test_braille_display_gesture_map_change_invalidates_cache(self):
		fn = self.commands.script_reportFormatting
		self.assertEqual(self._call(fn)[fn], ["kb:NVDA+f"])
		self.assertEqual(self.manager.callCount, 1)

		self.brailleMod.handler.display.gestureMap._map["br(test):dot2"] = [
			("globalCommands", "GlobalCommands", "reportFormatting"),
		]
		self.manager.gesturesByDoc["Report formatting"] = ["kb:NVDA+f", "br(test):dot2"]

		updated = self._call(fn)
		self.assertEqual(self.manager.callCount, 2)
		self.assertEqual(updated[fn], ["kb:NVDA+f", "br(test):dot2"])
		self.assertEqual(self._call(fn)[fn], ["kb:NVDA+f", "br(test):dot2"])
		self.assertEqual(self.manager.callCount, 2)

	def test_missing_braille_module_still_caches(self):
		fn = self.commands.script_reportFormatting
		self.modules["braille"] = None

		self.assertEqual(self._call(fn)[fn], ["kb:NVDA+f"])
		self.assertEqual(self._call(fn)[fn], ["kb:NVDA+f"])
		self.assertEqual(self.manager.callCount, 1)

	def test_script_owner_gesture_map_change_invalidates_cache(self):
		fn = self.commands.script_reportFormatting
		self.assertEqual(self._call(fn)[fn], ["kb:NVDA+f"])
		self.assertEqual(self.manager.callCount, 1)

		self.commands._gestureMap["kb:NVDA+control+alt+f"] = fn
		self.manager.gesturesByDoc["Report formatting"] = ["kb:NVDA+control+alt+f"]

		updated = self._call(fn)
		self.assertEqual(self.manager.callCount, 2)
		self.assertEqual(updated[fn], ["kb:NVDA+control+alt+f"])
		self.assertEqual(self._call(fn)[fn], ["kb:NVDA+control+alt+f"])
		self.assertEqual(self.manager.callCount, 2)

	def test_mutating_returned_gesture_lists_does_not_corrupt_cache(self):
		fn = self.commands.script_reportFormatting
		first = self._call(fn)
		first[fn].append("kb:fake+gesture")
		del first[fn]

		second = self._call(fn)
		self.assertEqual(self.manager.callCount, 1)
		self.assertEqual(second[fn], ["kb:NVDA+f"])

	def test_unexpected_map_type_skips_caching_safely(self):
		fn = self.commands.script_reportFormatting
		self.manager.userGestureMap._map = object()

		first = self._call(fn)
		second = self._call(fn)
		self.assertEqual(first[fn], ["kb:NVDA+f"])
		self.assertEqual(second[fn], ["kb:NVDA+f"])
		self.assertEqual(self.manager.callCount, 2)


class TestProfileSwitchGestureRebinding(unittest.TestCase):
	def setUp(self):
		self.commands = _FakeCommands()
		self.manager = _FakeInputCoreManager(self.commands)
		self.brailleMod = _makeBrailleModule()
		self.modules = _makeNvdaModules(self.manager, self.brailleMod)
		self.commonFunc = _loadCommonFunc(self.modules)
		clear = getattr(self.commonFunc, "_clearScriptGesturesCache", None)
		if clear is not None:
			clear()
		self.pkg = _loadColumnsReviewPackage(self.modules, self.commonFunc)
		self.plugin = self.pkg.GlobalPlugin()

	def _makeInstance(self):
		pkg = self.pkg

		class FakeCRList(pkg.CRList):
			def __init__(self):
				self.clearCount = 0
				self.bindings = {}

			def clearGestureBindings(self):
				self.clearCount += 1
				self.bindings.clear()

			def bindGesture(self, gesture, scriptName):
				self.bindings[gesture] = scriptName

		inst = FakeCRList()
		inst.initOverlayClass()
		return inst

	def test_unchanged_profile_switch_skips_rebind_and_mapping_rebuild(self):
		inst1 = self._makeInstance()
		inst2 = self._makeInstance()
		with patch.dict(sys.modules, self.modules):
			inst1.bindCRGestures()
			inst2.bindCRGestures()
			self.assertEqual(self.manager.callCount, 1)

			self.plugin.handleConfigProfileSwitch()

		self.assertEqual(self.manager.callCount, 1)
		self.assertEqual(inst1.clearCount, 0)
		self.assertEqual(inst2.clearCount, 0)

	def test_profile_switch_changing_enabledModifiers_rebinds(self):
		inst1 = self._makeInstance()
		inst2 = self._makeInstance()
		with patch.dict(sys.modules, self.modules):
			inst1.bindCRGestures()
			inst2.bindCRGestures()

			self.modules["config"]._state["enabledModifiers"] = "NVDA+alt"
			self.plugin.handleConfigProfileSwitch()

		self.assertEqual(inst1.clearCount, 1)
		self.assertEqual(inst2.clearCount, 1)
		self.assertEqual(inst1.bindings.get("kb:NVDA+alt+numpad1"), "readColumn")
		self.assertNotIn("kb:NVDA+control+numpad1", inst1.bindings)

	def test_profile_switch_changing_numpad_option_rebinds(self):
		inst1 = self._makeInstance()
		inst2 = self._makeInstance()
		with patch.dict(sys.modules, self.modules):
			inst1.bindCRGestures()
			inst2.bindCRGestures()

			self.modules["config"]._state["useNumpadKeys"] = False
			self.plugin.handleConfigProfileSwitch()

		self.assertEqual(inst1.clearCount, 1)
		self.assertEqual(inst2.clearCount, 1)
		self.assertEqual(inst1.bindings.get("kb:NVDA+control+1"), "readColumn")
		self.assertEqual(inst1.bindings.get("kb:NVDA+control+."), "changeInterval")

	def test_profile_switch_changing_nextColumnsGroupKey_rebinds(self):
		self.modules["config"]._state["useNumpadKeys"] = False
		inst1 = self._makeInstance()
		inst2 = self._makeInstance()
		with patch.dict(sys.modules, self.modules):
			inst1.bindCRGestures()
			inst2.bindCRGestures()

			self.modules["config"]._state["nextColumnsGroupKey"] = ","
			self.plugin.handleConfigProfileSwitch()

		self.assertEqual(inst1.clearCount, 1)
		self.assertEqual(inst2.clearCount, 1)
		self.assertEqual(inst1.bindings.get("kb:NVDA+control+,"), "changeInterval")
		self.assertNotIn("kb:NVDA+control+.", inst1.bindings)

	def test_bindGesturesForEmpty_invalidates_last_bound_state(self):
		inst = self._makeInstance()
		with patch.dict(sys.modules, self.modules):
			inst.bindCRGestures()
			inst.bindGesturesForEmpty()
			self.assertEqual(inst.bindings.get("kb:UpArrow"), "reportEmpty")

			self.plugin.handleConfigProfileSwitch()

		self.assertEqual(inst.clearCount, 1)
		self.assertEqual(inst.bindings.get("kb:NVDA+control+numpad1"), "readColumn")
		self.assertNotIn("kb:UpArrow", inst.bindings)

	def test_direct_bindCRGestures_reinitializeObj_still_clears_and_rebinds(self):
		inst = self._makeInstance()
		with patch.dict(sys.modules, self.modules):
			inst.bindCRGestures()
			inst.bindCRGestures(reinitializeObj=True)

		self.assertEqual(inst.clearCount, 1)
		self.assertEqual(inst.bindings.get("kb:NVDA+control+numpad1"), "readColumn")
