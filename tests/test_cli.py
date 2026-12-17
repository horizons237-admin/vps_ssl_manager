import subprocess
import sys
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / 'vps_ssl_manager_v2.py'

class CliTests(unittest.TestCase):
    def test_help(self):
        result = subprocess.run([sys.executable, str(SCRIPT), '--help'], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0)
        self.assertIn('install-packages', result.stdout)
        self.assertIn('install-hook', result.stdout)

    def test_unknown_action(self):
        result = subprocess.run([sys.executable, str(SCRIPT), 'unknown'], capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)

if __name__ == '__main__':
    unittest.main()
