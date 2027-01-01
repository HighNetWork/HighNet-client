import os
import unittest
from unittest import mock

import start_vm


class GuiBundlePathTests(unittest.TestCase):
    def test_frontend_path_is_resolved_from_pyinstaller_bundle_directory(self):
        bundle_dir = r"C:\Users\user\AppData\Local\HighNet\runtime\_internal"

        with mock.patch.object(start_vm, "get_bundle_dir", return_value=bundle_dir):
            frontend_dir = start_vm.get_gui_static_dir()

        self.assertEqual(
            frontend_dir,
            os.path.join(bundle_dir, "frontend", "dist"),
        )


if __name__ == "__main__":
    unittest.main()
