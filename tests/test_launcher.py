"""Verify launcher ownership survives stale files and releases after a crash."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import unittest

from launch import ChildJob, acquire_launcher_lock
from sensor_platform.platform_config import ROOT


class LauncherLockTests(unittest.TestCase):
    def setUp(self):
        folder=ROOT/"runtime"/"tests"
        folder.mkdir(parents=True,exist_ok=True)
        self.temp=tempfile.TemporaryDirectory(dir=folder)
        self.lock_path=Path(self.temp.name)/"launcher.lock"

    def tearDown(self):
        self.temp.cleanup()

    def test_previous_version_empty_lock_does_not_block_start(self):
        self.lock_path.touch()
        acquire_launcher_lock(self.lock_path).close()
        acquire_launcher_lock(self.lock_path).close()

    @unittest.skipUnless(os.name=="nt","Windows job objects only")
    def test_job_kills_child_when_launcher_handle_closes(self):
        child=subprocess.Popen([sys.executable,"-c","import time; time.sleep(30)"])
        job=ChildJob()
        self.addCleanup(job.close)
        try:
            if not job.assign(child):
                self.skipTest("job assignment unavailable")
            job.close()
            self.assertIsNotNone(child.wait(timeout=5))
        finally:
            if child.poll() is None: child.kill()
            child.wait(timeout=5)

    def test_running_owner_is_protected_and_crashed_owner_is_released(self):
        code=("from pathlib import Path; import sys,time; "
              "from launch import acquire_launcher_lock; "
              "owner=acquire_launcher_lock(Path(sys.argv[1])); "
              "print('locked',flush=True); time.sleep(30)")
        child=subprocess.Popen([sys.executable,"-u","-c",code,str(self.lock_path)],
                               cwd=ROOT,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
        try:
            self.assertEqual(child.stdout.readline().strip(),"locked")
            with self.assertRaisesRegex(SystemExit,"already running"):
                acquire_launcher_lock(self.lock_path)
            child.kill()
            child.wait(timeout=5)
            acquire_launcher_lock(self.lock_path).close()
        finally:
            if child.poll() is None:
                child.kill()
            child.communicate(timeout=5)


if __name__=="__main__":
    unittest.main()
