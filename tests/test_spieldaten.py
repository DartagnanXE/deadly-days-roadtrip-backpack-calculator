"""Spieldaten-Auslese (rechner/spieldaten): Parser auf synthetischen Bytes und Vollabgleich gegen die Referenz."""
import json
import os
import struct
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tests'))

from rechner.spieldaten import ooz  # noqa: E402
from rechner.spieldaten.binaer import Reader  # noqa: E402
from rechner.spieldaten.extract import extract, fingerprint, write_output  # noqa: E402
from rechner.spieldaten.fehler import SpieldatenFehler  # noqa: E402
from rechner.spieldaten.floatdata import header  # noqa: E402
from rechner.spieldaten.iostore import TOC_MAGIC, parse_header  # noqa: E402
from rechner.spieldaten.locres import LOCRES_MAGIC, parse_locres  # noqa: E402
from rechner.spieldaten.pak import FOOTER_SIZE, PAK_MAGIC, decode_entry, parse_footer  # noqa: E402
from rechner.spieldaten.zen import Zen, read_names  # noqa: E402
from vergleich_spieldaten import compare  # noqa: E402

# Spielordner fuer den Auslese-Test: DD_GAME setzen, sonst sucht Windows ueber Steam; ohne Spiel wird uebersprungen
GAME = os.environ.get('DD_GAME') or ''
if not GAME and sys.platform == 'win32':
    from rechner.spielort import from_steam  # noqa: E402
    GAME = from_steam() or ''


def _fstr(s):
    raw = s.encode('latin-1') + b'\0'
    return struct.pack('<i', len(raw)) + raw


def _toc_header(version=8, flags=1):
    h = bytearray(144)
    h[:16] = TOC_MAGIC
    h[16] = version
    struct.pack_into('<IIIIIIIII', h, 20, 144, 1, 1, 12, 1, 32, 65536, 0, 1)
    h[80] = flags
    return bytes(h)


def test_utoc_falsche_kennung():
    with pytest.raises(SpieldatenFehler, match='falsche Kennung'):
        parse_header(b'X' * 144)


def test_utoc_kopf_und_verschluesselung():
    h = parse_header(_toc_header())
    assert (h['version'], h['n_entries'], h['block_size']) == (8, 1, 65536)
    with pytest.raises(SpieldatenFehler, match='verschluesselt'):
        parse_header(_toc_header(flags=1 | 2))
    with pytest.raises(SpieldatenFehler, match='Version 3'):
        parse_header(_toc_header(version=3))


def _footer(magic=PAK_MAGIC, version=12, encrypted=0):
    t = bytearray(FOOTER_SIZE)
    t[16] = encrypted
    struct.pack_into('<IIQQ', t, 17, magic, version, 1000, 50)
    t[61:66] = b'Oodle'
    return bytes(t)


def test_pak_fussdaten():
    f = parse_footer(_footer())
    assert (f['index_offset'], f['index_size'], f['methods'][0]) == (1000, 50, 'Oodle')
    with pytest.raises(SpieldatenFehler, match='falsche Kennung'):
        parse_footer(_footer(magic=0x12345678))
    with pytest.raises(SpieldatenFehler, match='verschluesselt'):
        parse_footer(_footer(encrypted=1))


def test_pak_eintrag_bitfeld():
    # 32-Bit-Offset/-Groessen, Oodle (Index 1), ein Block, Blockgroesse 64 KiB (32 << 11)
    v = 32 | (1 << 6) | (1 << 23) | (1 << 31) | (1 << 30) | (1 << 29)
    e = decode_entry(struct.pack('<IIII', v, 4096, 70000, 30000), 0)
    assert (e['off'], e['usz'], e['sz'], e['meth'], e['bsz'], e['blocks']) == (4096, 70000, 30000, 1, 65536, [30000])
    with pytest.raises(SpieldatenFehler, match='zu kurz'):
        decode_entry(struct.pack('<I', v), 0)


def _locres(entries):
    """Synthetische .locres (Version 2) aus [(namespace, key, text)]."""
    texts = [t for _, _, t in entries]
    body = struct.pack('<I', len(entries))
    for ns, key, _ in entries:
        body += struct.pack('<I', 0) + _fstr(ns) + struct.pack('<I', 1)
        body += struct.pack('<I', 0) + _fstr(key) + struct.pack('<Ii', 0, texts.index(_))
    head_len = 16 + 1 + 8 + 4
    strs = struct.pack('<i', len(texts)) + b''.join(_fstr(t) + struct.pack('<i', 1) for t in texts)
    return LOCRES_MAGIC + bytes([2]) + struct.pack('<qI', head_len + len(body), len(entries)) + body + strs


def test_locres_synthetisch():
    data = _locres([('Items', 'Axe_name', 'Axt'), ('ItemTags', 'weapon', 'Waffe')])
    assert parse_locres(data) == {'Items::Axe_name': 'Axt', 'ItemTags::weapon': 'Waffe'}
    with pytest.raises(SpieldatenFehler, match='falsche Kennung'):
        parse_locres(b'\0' * 40)
    with pytest.raises(SpieldatenFehler):
        parse_locres(data[:40])


def test_namenstabelle_und_zen_kopf():
    names = [b'Abc', b'Item']
    batch = struct.pack('<iIQ', 2, 7, 0) + b'\0' * 16 + struct.pack('>HH', 3, 4) + b''.join(names)
    assert read_names(batch, 0) == (['Abc', 'Item'], len(batch))
    with pytest.raises(SpieldatenFehler):
        read_names(batch[:-2], 0)
    with pytest.raises(SpieldatenFehler, match='Versionsinfo'):
        Zen(struct.pack('<I', 1) + b'\0' * 100)


def test_property_kopf():
    # Fragment: 2 Felder ab Index 0, mit Null-Maske, letztes Fragment; Maske 0b10 -> Feld 1 ist null
    v = 0 | 0x80 | 0x100 | (2 << 9)
    assert header(struct.pack('<HB', v, 0b10), 0) == ([(0, False), (1, True)], 3)


def test_reader_grenzen():
    r = Reader(b'\x01\x00', 0, 'Probe')
    with pytest.raises(SpieldatenFehler, match='Probe: Daten zu kurz'):
        r.u32()
    with pytest.raises(SpieldatenFehler, match='unplausible Textlaenge'):
        Reader(struct.pack('<i', 1 << 30)).fstring()


def test_ooz_zielgroesse_begrenzt():
    with pytest.raises(SpieldatenFehler, match='Zielgroesse'):
        ooz.decompress(b'\0' * 8, ooz.MAX_RAW + 1)
    with pytest.raises(SpieldatenFehler, match='Zielgroesse'):
        ooz.decompress(b'\0' * 8, 0)


def _ooz_available():
    return any(os.path.isfile(p) for p in ooz.lib_candidates())


@pytest.mark.skipif(not _ooz_available(), reason='libooz fehlt (werkzeuge/build_ooz.sh)')
def test_ooz_falsche_laenge():
    with pytest.raises(SpieldatenFehler, match='Entpacken lieferte'):
        ooz.decompress(b'\x8c\x0a' + b'\xff' * 30, 1000)


def test_fehlender_spielordner(tmp_path):
    with pytest.raises(SpieldatenFehler, match='Spielordner nicht erkannt'):
        fingerprint(str(tmp_path))
    paks = tmp_path / 'DDSurvivors' / 'Content' / 'Paks'
    paks.mkdir(parents=True)
    with pytest.raises(SpieldatenFehler, match='Spieldatei fehlt'):
        extract(str(tmp_path), str(tmp_path / 'out'))


def test_fremder_zielordner_wird_nicht_ersetzt(tmp_path):
    out = tmp_path / 'out'
    out.mkdir()
    (out / 'notizen.txt').write_text('fremd', encoding='utf-8')
    with pytest.raises(SpieldatenFehler, match='fremde Dateien'):
        write_output(str(out), {}, {})
    assert (out / 'notizen.txt').read_text(encoding='utf-8') == 'fremd'


@pytest.mark.skipif(not (os.path.isdir(GAME) and _ooz_available()), reason='Spiel oder libooz fehlt')
def test_vollabgleich_mit_referenz(tmp_path):
    out = tmp_path / 'spiel'
    first = extract(GAME, str(out))
    assert first['items'] == 127 and first['symbole'] == 127 and not first['symbole_fehlend']
    assert compare(str(out)) == []
    # zweiter Lauf ersetzt den vorhandenen Datensatz vollstaendig, ohne Reste
    progress = []
    extract(GAME, str(out), lambda text, share: progress.append(share))
    assert compare(str(out)) == []
    assert progress[-1] == 1.0 and progress == sorted(progress)
    assert sorted(os.listdir(tmp_path)) == ['spiel']
    with open(out / 'quelle.json', encoding='utf-8') as f:
        assert json.load(f) == fingerprint(GAME)
