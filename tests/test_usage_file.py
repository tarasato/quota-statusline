import os, sys, unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import statusline


class UsageFile(unittest.TestCase):
    def name(self, config):
        env = {k: v for k, v in os.environ.items() if k != "CLAUDE_CONFIG_DIR"}
        with mock.patch.dict(os.environ, {**env, **({"CLAUDE_CONFIG_DIR": config} if config else {})}, clear=True):
            return os.path.basename(statusline.usage_file("json"))

    def test_each_profile_has_its_own(self):
        self.assertEqual(self.name(None), "usage.json")
        self.assertEqual(self.name(os.path.expanduser("~/.claude")), "usage.json")
        if os.name != "nt":  # the same name as Agent Lab reads
            self.assertEqual(self.name("/home/u/.claude-work"), "usage-56b24f8eed96.json")
        self.assertNotEqual(self.name("/home/u/.claude-work"), self.name("/home/u/.claude-home"))


if __name__ == "__main__":
    unittest.main()
