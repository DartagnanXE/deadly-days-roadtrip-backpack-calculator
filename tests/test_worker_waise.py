"""Rechenprozesse enden, wenn das Hauptprogramm hart beendet wird (live gesehen: 8 verwaiste Prozesse)."""
import multiprocessing as mp
import os
import queue
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from rechner import optimizer as O  # noqa: E402


class _Parent:
    def __init__(self, alive):
        self.alive = alive

    def is_alive(self):
        return self.alive


def _child(q, wait):
    """Wartet wie ein Rechenprozess auf Auftraege; meldet sich nach dem Ende ueber die Exit-Datei."""
    O._next_task(q, wait=wait)


def _parent(pid_file, wait):
    ctx = mp.get_context('spawn')
    q = ctx.Queue()
    p = ctx.Process(target=_child, args=(q, wait), daemon=True)
    p.start()
    with open(pid_file, 'w') as f:
        f.write(str(p.pid))
    os._exit(0)                                   # hart, wie Absturz oder Zwangsbeenden: kein atexit, kein join


def _alive(pid):
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    try:                                          # Zombie (schon beendet, nur noch nicht abgeholt) zaehlt als tot
        with open(f'/proc/{pid}/stat') as f:
            return f.read().split()[2] != 'Z'
    except OSError:
        return True


class NextTaskTest(unittest.TestCase):
    def test_returns_task(self):
        q = queue.Queue()
        q.put(('auftrag',))
        self.assertEqual(O._next_task(q, wait=0.05), ('auftrag',))

    def test_keeps_waiting_while_parent_lives(self):
        q = queue.Queue()
        calls = []
        orig = O.mp.parent_process

        def parent():
            calls.append(1)
            if len(calls) == 3:
                q.put('spaet')
            return _Parent(True)
        O.mp.parent_process = parent
        try:
            self.assertEqual(O._next_task(q, wait=0.01), 'spaet')
        finally:
            O.mp.parent_process = orig

    def test_ends_when_parent_dead(self):
        orig = O.mp.parent_process
        O.mp.parent_process = lambda: _Parent(False)
        try:
            self.assertIs(O._next_task(queue.Queue(), wait=0.01), O.ORPHAN)
        finally:
            O.mp.parent_process = orig

    def test_running_search_stops_when_parent_dead(self):
        """GPT-Fund 17: auch eine laufende Suche endet (nicht erst beim naechsten Auftrag)."""
        class Ev:
            def is_set(self):
                return False
        orig = O.mp.parent_process
        O.mp.parent_process = lambda: _Parent(True)
        try:
            st = O._StopOrOrphan(Ev())
            self.assertFalse(st.is_set())
            O.mp.parent_process = lambda: _Parent(False)
            st._next = 0.0
            self.assertTrue(st.is_set())
        finally:
            O.mp.parent_process = orig

    def test_main_process_waits(self):
        """Im Hauptprozess (kein Elternteil) nie None liefern, nur weil die Schlange leer ist."""
        q = queue.Queue()
        orig = O.mp.parent_process
        n = []

        def none_parent():
            n.append(1)
            if len(n) == 2:
                q.put('x')
            return None
        O.mp.parent_process = none_parent
        try:
            self.assertEqual(O._next_task(q, wait=0.01), 'x')
        finally:
            O.mp.parent_process = orig


@unittest.skipUnless(sys.platform.startswith('linux'), 'Prozess-Pruefung ueber /proc')
class OrphanTest(unittest.TestCase):
    def test_orphan_exits_after_parent_killed(self):
        import tempfile
        pid_file = os.path.join(tempfile.mkdtemp(), 'kind.pid')
        par = mp.get_context('spawn').Process(target=_parent, args=(pid_file, 0.2))
        par.start()
        par.join(30)
        with open(pid_file) as f:
            child = int(f.read())
        end = time.monotonic() + 15
        while _alive(child) and time.monotonic() < end:
            time.sleep(0.1)
        self.assertFalse(_alive(child), 'Kindprozess lebt nach Tod des Elternprozesses weiter')


if __name__ == '__main__':
    unittest.main()
