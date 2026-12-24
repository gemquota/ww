import tempfile
import unittest
from pathlib import Path

from src.conversation_runtime import build_tool_registry


class BrowserDeviceToolPolicyTests(unittest.TestCase):
    def test_browser_registry_excludes_android_mutation_tools(self):
        with tempfile.TemporaryDirectory() as directory:
            registry = build_tool_registry(Path(directory), allow_device_actions=False)
            definitions = registry.get_definitions()
        self.assertNotIn("rab_device_action", definitions)
        self.assertNotIn("rab_ui_action", definitions)

    def test_terminal_registry_keeps_explicitly_approved_device_tools(self):
        with tempfile.TemporaryDirectory() as directory:
            registry = build_tool_registry(Path(directory))
            definitions = registry.get_definitions()
        self.assertIn("rab_device_action", definitions)
        self.assertIn("rab_ui_action", definitions)


if __name__ == "__main__":
    unittest.main()
