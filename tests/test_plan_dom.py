"""plan.html: Das Skript laeuft sofort beim Laden (Block, kein DOMContentLoaded). Jedes feste Element, das es per $('id')
anspricht, muss im HTML VOR dem Skript stehen, sonst bricht die ganze Oberflaeche ab (GPT-Fund 12.12.: updDlg)."""
import os
import re
import unittest

HTML = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'rechner', 'web', 'plan.html')


class ScriptOrderTest(unittest.TestCase):
    def test_static_elements_before_script(self):
        with open(HTML, encoding='utf-8') as f:
            s = f.read()
        start = s.index('<script>')
        end = s.index('</script>', start)
        script = s[start:end]
        used = set(re.findall(r"\$\('([A-Za-z0-9_-]+)'\)", script))
        static_before = set(re.findall(r'id="([A-Za-z0-9_-]+)"', s[:start]))
        static_after = set(re.findall(r'id="([A-Za-z0-9_-]+)"', s[end:]))
        late = sorted(used & (static_after - static_before))
        self.assertEqual(late, [], f'Elemente stehen hinter dem Skript: {late}')
        self.assertGreater(len(used & static_before), 20)       # Test greift wirklich


if __name__ == '__main__':
    unittest.main()
