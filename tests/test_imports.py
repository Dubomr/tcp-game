"""Every source file must at least compile and import (also the window code)."""
import glob
import os
import py_compile
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


class Sources(unittest.TestCase):
    def test_all_files_compile(self):
        files = (glob.glob(os.path.join(ROOT, "*.py"))
                 + glob.glob(os.path.join(ROOT, "tcpgame", "*.py")))
        self.assertGreaterEqual(len(files), 11)
        with tempfile.TemporaryDirectory() as tmp:
            for path in files:
                py_compile.compile(path, cfile=os.path.join(tmp, "x.pyc"),
                                   doraise=True)

    def test_command_line_options(self):
        from tcpgame.gui import parse_args
        opts = parse_args("client", ["--host", "10.0.0.5", "--port", "6000",
                                     "--limit", "30", "--auto", "--no-loss"])
        self.assertEqual((opts.host, opts.port, opts.limit), ("10.0.0.5",
                                                              6000, 30))
        self.assertTrue(opts.auto and opts.no_loss and not opts.no_traps)
        self.assertEqual(parse_args("server", []).port, 5000)
        self.assertEqual(parse_args("server", []).max_len, 10)
        self.assertEqual(parse_args("client", ["--max-len", "30"]).max_len, 30)


if __name__ == "__main__":
    unittest.main()
