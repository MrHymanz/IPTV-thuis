"""Run the browser recovery logic with deterministic network and video events."""
from pathlib import Path
import shutil
import subprocess
import unittest


class MobileClientTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which('node'), 'Node nodig voor de JavaScript-spelerproef')
    def test_browser_recovery(self):
        path=Path(__file__).with_name('test_mobile_player.mjs')
        result=subprocess.run(['node','--test',str(path)],capture_output=True,text=True,timeout=20)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
