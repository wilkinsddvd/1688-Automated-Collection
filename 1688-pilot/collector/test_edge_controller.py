import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import edge_controller


class EdgeControllerTests(unittest.TestCase):
    def test_path_filter_skips_old_windows_driver(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            stale = Path(temp_dir) / "stale-driver"
            clean = Path(temp_dir) / "clean"
            stale.mkdir()
            clean.mkdir()
            (stale / "msedgedriver.exe").write_bytes(b"")

            result = edge_controller.filter_edge_driver_path([str(stale), str(clean)])

            self.assertEqual(result, [str(clean)])

    def test_start_edge_restores_process_path(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            stale = Path(temp_dir) / "stale-driver"
            clean = Path(temp_dir) / "clean"
            stale.mkdir()
            clean.mkdir()
            (stale / "msedgedriver.exe").write_bytes(b"")
            original_path = os.pathsep.join([str(stale), str(clean)])
            captured = {}

            def fake_edge(options):
                captured["path"] = os.environ["PATH"]
                return object()

            with patch.object(edge_controller, "webdriver") as webdriver_mock:
                webdriver_mock.Edge.side_effect = fake_edge
                with patch.dict(os.environ, {"PATH": original_path}):
                    edge_controller.start_edge(object())
                    self.assertEqual(os.environ["PATH"], original_path)

            self.assertEqual(captured["path"], str(clean))


if __name__ == "__main__":
    unittest.main()
