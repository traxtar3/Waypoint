"""Settings read HOKU_* first and still honor the pre-rename WAYPOINT_* names."""

import os
import unittest
from unittest.mock import patch

from hoku_env import env


class EnvTest(unittest.TestCase):
    def test_new_name_wins_and_old_name_still_works(self):
        with patch.dict(os.environ, {"WAYPOINT_PORT": "1111"}, clear=False):
            os.environ.pop("HOKU_PORT", None)
            self.assertEqual(env("PORT", "8790"), "1111")
            with patch.dict(os.environ, {"HOKU_PORT": "2222"}):
                self.assertEqual(env("PORT", "8790"), "2222")
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("HOKU_PORT", None)
            os.environ.pop("WAYPOINT_PORT", None)
            self.assertEqual(env("PORT", "8790"), "8790")


if __name__ == "__main__":
    unittest.main()
