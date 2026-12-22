import sys

import pytest

from airken.desktop.activity import seconds_since_input


@pytest.mark.skipif(sys.platform == "win32", reason="fora do Windows")
def test_sem_windows_nunca_bloqueia():
    assert seconds_since_input() == float("inf")


@pytest.mark.skipif(sys.platform != "win32", reason="só no Windows")
def test_le_o_relogio_do_windows():
    assert 0 <= seconds_since_input() < 50 * 24 * 3600
