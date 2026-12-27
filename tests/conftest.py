"""Give each test run a private temporary folder, before the EPANET library loads.

Some tests use EPANET without IsolatedSolver. If two test runs start together in one folder,
EPANET can read the water flows of the other run, and a correct table row then looks wrong.
"""

import atexit
import os
import shutil
import tempfile

_folder = tempfile.mkdtemp(prefix="wg_tests_")
os.environ.update(TMP=_folder, TEMP=_folder, TMPDIR=_folder)
tempfile.tempdir = None
atexit.register(shutil.rmtree, _folder, ignore_errors=True)
