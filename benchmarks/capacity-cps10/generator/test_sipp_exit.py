import unittest

from experiment import is_rtpcheck_exit


class SippExitTest(unittest.TestCase):
    def test_rtpcheck_exit_is_the_unsigned_posix_exit_code(self):
        self.assertTrue(is_rtpcheck_exit(253))

    def test_signal_exit_is_not_an_rtpcheck_warning(self):
        # On POSIX, subprocess reports SIGQUIT as -3.
        self.assertFalse(is_rtpcheck_exit(-3))
