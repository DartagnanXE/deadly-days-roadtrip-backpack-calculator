"""Selbstanpassung: Groesse, Lage und Farben des Spielbilds messen und auf die Referenz (1920x1080) bringen.

Alle Schwellen der Erkennung sind an Bildern mit EINER Einstellung gemessen. Live 13.12.2026 (2560x1440, dunkler
eingestelltes Spiel) fand der Rechner deshalb nichts. Statt Nutzern feste Einstellungen vorzuschreiben, misst dieses
Modul an einer Landmarke, dem Lagerkopf (Schild auf Brettern, oben links, auf jedem Inventarbild gleich):

1. Ortung ohne Farbannahme: An festen Punkten (POINTS) liegt je Gruppe eine einzige Farbe. Stimmen Groesse und Lage,
   ist die Streuung innerhalb der Gruppen winzig gegen die Streuung insgesamt, egal wie die Farben verfaelscht sind.
   Gemessen: 0,0006 auf Inventarbildern (auch dunkel/2560x1440), 0,16 ohne Inventar.
2. Farben: Die Gruppenfarben gegen die Referenz (PALETTE) ergeben das einfachste passende Modell: nichts tun, Gamma,
   Gamma + Verstaerkung/Versatz je Kanal, Gamma + 3x3-Matrix (Saettigung). Kraeftige Signalfarben (rote Rahmen, gelbes
   „!“) liegen ausserhalb der Landmarke und werden danach einzeln nachgezogen.
3. Passt schon alles, bleibt das Bild unveraendert (dasselbe Array). Findet sich keine Landmarke, gilt der letzte
   Stand weiter (z. B. Item am Zeiger verdeckt den Kopf).
"""
from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, replace

import numpy as np
from PIL import Image, ImageFilter

LOG = logging.getLogger('rechner.anpassung')
REF_W, REF_H = 1920, 1080
PALETTE = np.array([(55, 55, 70), (168, 144, 115), (140, 117, 99), (180, 164, 134),      # Schild, drei Bretter
                    (75, 56, 44), (100, 75, 60), (66, 49, 36), (57, 44, 33), (16, 17, 53)], dtype=np.float64)
HEAD = 4                                # die ersten vier Gruppen liegen im Kopf: nur sie dienen der Ortung
POINTS = (                              # je Gruppe (x, y) im Referenzbild, mindestens 2 px von jeder Kante entfernt
    ((132, 34), (143, 34), (157, 34), (158, 35), (181, 35), (125, 36), (210, 37), (249, 37), (138, 40), (180, 42),
     (224, 42), (232, 45), (119, 46), (276, 46), (267, 51), (276, 54), (138, 55), (134, 59), (269, 59), (259, 63),
     (270, 63), (202, 64), (283, 64), (191, 65), (192, 66), (206, 67), (227, 68), (222, 69), (229, 69), (273, 69),
     (143, 70), (175, 72), (279, 72), (196, 74), (261, 74), (267, 74)),
    ((79, 11), (42, 14), (109, 16), (85, 17), (205, 17), (291, 22), (300, 22), (96, 25), (79, 36), (33, 44), (40,
     47), (381, 55), (383, 56), (37, 57), (45, 58), (24, 63), (30, 67), (360, 73), (188, 81), (340, 84), (23, 86),
     (199, 86), (141, 87), (191, 89), (303, 95), (290, 98), (388, 107), (398, 180), (399, 181), (417, 189), (403,
     192), (396, 194), (414, 194), (418, 195), (402, 197), (414, 285)),
    ((161, 24), (201, 25), (362, 33), (345, 34), (371, 43), (369, 45), (373, 46), (336, 48), (87, 52), (113, 53),
     (108, 55), (372, 62), (16, 75), (81, 78), (111, 81), (79, 88), (368, 89), (107, 90), (110, 90), (56, 92), (98,
     92), (50, 93), (117, 93), (69, 98), (96, 100), (150, 100), (107, 101), (108, 101), (172, 102), (207, 103),
     (390, 141), (411, 211), (401, 255), (397, 257), (406, 299), (402, 301)),
    ((168, 10), (310, 10), (366, 10), (258, 12), (337, 12), (326, 14), (329, 15), (357, 15), (291, 47), (295, 60),
     (302, 65), (394, 66), (323, 67), (314, 68), (300, 70), (316, 79), (225, 80), (291, 80), (306, 80), (280, 82),
     (215, 84), (220, 84), (256, 84), (275, 85), (310, 85), (299, 86), (300, 87), (397, 94), (405, 122), (401, 123),
     (410, 128), (400, 132), (411, 141), (399, 149), (421, 149), (418, 154)),
    ((55, 245), (54, 281), (57, 302), (57, 323), (53, 352), (56, 389), (50, 414), (45, 431), (48, 457), (45, 471),
     (53, 492), (43, 493), (44, 503), (47, 525), (52, 526), (53, 577), (52, 588), (54, 623), (55, 633), (43, 655),
     (43, 678), (58, 678), (50, 679), (51, 720), (54, 728), (44, 729), (56, 729), (54, 738), (55, 744), (55, 745),
     (42, 764), (55, 765), (59, 798), (41, 800), (54, 811), (60, 817)),
    ((31, 144), (377, 222), (368, 229), (363, 266), (28, 286), (374, 289), (365, 301), (374, 312), (380, 365), (367,
     392), (377, 430), (366, 434), (369, 436), (382, 440), (368, 463), (31, 464), (35, 505), (368, 637), (363, 685),
     (377, 702), (34, 705), (363, 727), (375, 732), (376, 801), (25, 815), (28, 845), (30, 908), (376, 915), (27,
     933), (382, 945), (141, 1021), (283, 1024), (320, 1024), (380, 1030), (65, 1034), (303, 1034)),
    ((49, 129), (93, 318), (291, 347), (113, 353), (114, 377), (326, 389), (83, 404), (323, 442), (108, 469), (103,
     473), (108, 474), (88, 492), (325, 501), (325, 504), (327, 505), (268, 510), (267, 512), (280, 516), (68, 525),
     (297, 530), (298, 537), (310, 568), (132, 604), (263, 620), (313, 620), (288, 641), (306, 647), (297, 664),
     (114, 665), (328, 671), (306, 692), (275, 699), (276, 700), (51, 868), (55, 945), (55, 1005)),
    ((82, 136), (319, 136), (266, 188), (306, 192), (302, 199), (298, 214), (262, 228), (272, 230), (270, 240),
     (239, 252), (111, 253), (292, 273), (298, 276), (310, 285), (111, 296), (308, 301), (103, 305), (303, 316),
     (66, 681), (103, 739), (308, 761), (90, 762), (109, 772), (117, 775), (321, 792), (109, 805), (119, 826), (144,
     826), (153, 834), (254, 834), (327, 852), (116, 868), (322, 891), (118, 916), (69, 989), (98, 1052)),
    ((2, 91), (431, 104), (477, 225), (10, 248), (6, 286), (440, 294), (412, 389), (14, 398), (9, 402), (11, 441),
     (436, 476), (443, 483), (471, 527), (400, 593), (400, 653), (421, 664), (462, 679), (11, 686), (391, 699),
     (433, 700), (451, 700), (423, 712), (396, 726), (434, 754), (467, 799), (448, 813), (12, 889), (435, 913),
     (391, 936), (405, 959), (11, 969), (471, 975), (6, 1038), (40, 1074), (184, 1075), (81, 1077)),
)
EDGES = (                               # dieselben vier Kopf-Farben direkt an einer Farbkante: 1 px Versatz faellt auf
    ((121, 32), (128, 32), (138, 32), (139, 32), (154, 32), (155, 32), (175, 32), (188, 32), (204, 32), (212, 32),
     (22, 33), (22, 34), (225, 35), (243, 35), (252, 35), (260, 35), (261, 35), (262, 35), (278, 35), (25, 36), (30,
     36), (117, 36), (25, 38), (25, 39), (25, 41), (117, 41), (287, 43), (287, 44), (117, 45), (287, 47), (287, 49),
     (287, 51), (287, 52), (287, 55), (117, 57), (117, 58), (287, 58), (287, 59), (117, 61), (287, 63), (117, 64),
     (117, 68), (287, 68), (117, 70), (127, 73), (139, 73), (141, 73), (142, 73), (157, 73), (164, 73), (172, 76),
     (189, 76), (209, 76), (238, 76), (248, 76), (273, 76), (279, 76), (280, 76), (284, 76), (284, 76), (381, 76),
     (378, 80), (373, 87), (375, 88)),
    ((101, 11), (137, 14), (256, 17), (276, 17), (103, 19), (153, 19), (217, 19), (241, 23), (83, 25), (258, 25),
     (129, 26), (230, 26), (378, 29), (16, 30), (373, 30), (209, 31), (82, 32), (113, 44), (116, 45), (325, 46),
     (354, 47), (106, 49), (108, 49), (26, 50), (316, 50), (64, 59), (60, 71), (95, 71), (325, 71), (157, 74), (322,
     79), (320, 80), (370, 80), (19, 81), (379, 81), (313, 86), (313, 88), (149, 91), (384, 91), (163, 94), (171,
     94), (175, 96), (202, 97), (42, 101), (300, 103), (270, 104), (393, 130), (391, 136), (396, 160), (406, 175),
     (402, 178), (402, 180), (423, 189), (400, 201), (414, 203), (414, 205), (405, 215), (409, 220), (408, 223),
     (402, 239), (414, 241), (412, 253), (417, 254), (415, 265)),
    ((141, 20), (199, 20), (200, 20), (103, 22), (211, 25), (226, 25), (316, 25), (322, 27), (68, 29), (370, 29),
     (168, 31), (119, 32), (378, 34), (61, 35), (72, 40), (78, 41), (85, 44), (48, 46), (87, 46), (322, 50), (375,
     51), (328, 55), (331, 55), (336, 55), (355, 61), (65, 62), (354, 63), (86, 64), (364, 65), (334, 70), (80, 71),
     (364, 71), (337, 73), (148, 74), (37, 77), (127, 79), (285, 79), (364, 79), (357, 82), (18, 83), (67, 84),
     (352, 87), (258, 89), (253, 90), (260, 91), (262, 91), (377, 92), (162, 93), (198, 98), (218, 98), (325, 100),
     (301, 103), (231, 104), (387, 112), (390, 174), (397, 201), (410, 206), (393, 218), (396, 234), (409, 235),
     (403, 242), (405, 256), (414, 279), (415, 298)),
    ((120, 10), (136, 13), (273, 16), (300, 19), (342, 22), (374, 22), (248, 26), (281, 26), (232, 29), (232, 31),
     (219, 32), (221, 32), (228, 32), (219, 34), (249, 34), (379, 35), (382, 37), (288, 40), (324, 42), (321, 44),
     (381, 47), (388, 47), (378, 54), (315, 55), (309, 58), (316, 61), (294, 74), (213, 77), (225, 77), (246, 77),
     (389, 77), (267, 79), (321, 79), (279, 80), (262, 83), (256, 88), (286, 91), (294, 91), (299, 91), (36, 93),
     (28, 98), (29, 98), (28, 99), (394, 119), (404, 142), (397, 156), (402, 157), (404, 158), (405, 160), (400,
     164), (400, 165), (400, 168), (405, 170), (403, 177), (405, 178), (405, 183), (424, 200), (414, 221), (414,
     222), (413, 229), (404, 232), (415, 237), (414, 245), (418, 262)),
)
SIGNALS = np.array([(239, 120, 120), (175, 80, 80), (208, 186, 33), (158, 142, 25)], dtype=np.float64)
SIGNAL_NEAR, SIGNAL_MIN, SIGNAL_SIGMA = 45.0, 150, 22.0   # Suchradius, Mindestzahl Pixel, Reichweite der Nachkorrektur
FOUND = 0.02                            # Ortung gilt (gemessen: richtig <= 0,004, falsch >= 0,10)
SAME = 3.0                              # so nah an der Referenz bleibt das Bild unveraendert (gemessen: 2,0)
GOOD, USABLE = 2.6, 6.0                 # groesste Restabweichung: einfachstes Modell mit GOOD, sonst bestes bis USABLE
SCALES = (0.5, 2.6)                     # Bildschirmpixel je Referenzpixel
SEARCH_EVERY_S = 2.0                    # volle Suche hoechstens so oft (Auto-Modus im Kampf)
LUT_N = 65
AGREE = 0.55                            # so viele Punkte einer Flaeche muessen dieselbe Farbe haben
RESIZED = 'Das Spielfenster hat seine Größe geändert – F9 angehalten, bitte neu starten'
VEILED = 'Das Spielbild ist abgedunkelt – offenes Fenster im Spiel schließen, dann F9. Ist es immer so: „Nur Anleitung“'
DIMMED = 0.5                            # Kopf dunkler als dieser Anteil der Referenz: abgedunkelt durch ein Spielfenster


def _points():
    xy = np.array([p for grp in POINTS for p in grp], dtype=np.float64)
    return xy, np.array([i for i, grp in enumerate(POINTS) for _ in grp])


XY, GROUP = _points()
_HXY, _HG = XY[GROUP < HEAD], GROUP[GROUP < HEAD]
_EXY = np.array([p for grp in EDGES for p in grp], dtype=np.float64)
_EG = np.array([i for i, grp in enumerate(EDGES) for _ in grp])


def _sample(arr, xy, box):
    x, y, w, h = box
    px = np.round(x + (xy[:, 0] + 0.5) * w / REF_W - 0.5).astype(int)
    py = np.round(y + (xy[:, 1] + 0.5) * h / REF_H - 0.5).astype(int)
    ok = (px >= 0) & (py >= 0) & (px < arr.shape[1]) & (py < arr.shape[0])
    return arr[np.where(ok, py, 0), np.where(ok, px, 0), :3].astype(np.float64), ok


def spread(arr: np.ndarray, box, edges: bool = False) -> float:
    """Streuung innerhalb der Farbgruppen / Gesamtstreuung am Lagerkopf (0 = perfekt, 1 = kein Zusammenhang).
    edges: an den Kantenpunkten, zum genauen Einpassen (ohne Toleranz fuer Verdeckung)."""
    xy, group = (_EXY, _EG) if edges else (_HXY, _HG)
    v, ok = _sample(arr, xy, box)
    if not ok.all():
        return 1.0
    total = float(((v - v.mean(axis=0)) ** 2).sum())
    mids = np.array([np.median(v[group == i], axis=0) for i in range(HEAD)])
    if total < 2000 or np.ptp(mids, axis=0).max() < 20:       # einfarbig (schwarz, Ladebild), auch mit Ausreissern
        return 1.0
    inner = 0.0
    for i in range(HEAD):
        g = v[group == i]
        d = np.sort(((g - mids[i]) ** 2).sum(axis=1))
        inner += float(d[:int(len(d) * (1.0 if edges else 0.9))].sum())   # 10 % duerfen verdeckt sein (Zeiger)
    return inner / total


def partly_visible(arr: np.ndarray, box) -> bool:
    """Lagerkopf an der erwarteten Stelle, aber teilweise verdeckt (FPS-Anzeige, Overlay)? Zwei der vier Flaechen
    muessen fast ganz einfarbig sein, alle mindestens gut zur Haelfte, und die Farben deutlich verschieden. Gemessen:
    richtige Lage mit Overlay ueber einem Drittel 1,0/0,64/0,58/1,0; 3 % falsche Groesse 0,97/0,72/0,81/0,69."""
    v, ok = _sample(arr, _HXY, box)
    if not ok.all():
        return False
    mids = np.array([np.median(v[_HG == i], axis=0) for i in range(HEAD)])
    share = np.array([(np.abs(v[_HG == i] - mids[i]).max(axis=1) <= 8).mean() for i in range(HEAD)])
    apart = min(np.abs(mids[i] - mids[j]).max() for i in range(HEAD) for j in range(i))
    return bool(share.min() >= AGREE and (share >= 0.95).sum() >= 2 and apart >= 10)


def _box(scale, ox=0.0, oy=0.0):
    return int(round(ox)), int(round(oy)), int(round(REF_W * scale)), int(round(REF_H * scale))


def locate(arr: np.ndarray, first: list) -> tuple | None:
    """Ausschnitt (x, y, Breite, Hoehe), der dem Referenzbild entspricht. first: zuerst zu pruefende Ausschnitte."""
    for box in first:
        if box is not None and _inside(box, arr.shape[1], arr.shape[0]) and spread(arr, box) <= FOUND:
            return tuple(box)
    h, w = arr.shape[:2]
    starts = []
    for s in np.arange(SCALES[0], SCALES[1], 0.004):
        for ox in {0.0, max(0.0, (w - REF_W * s) / 2)}:       # oben links verankert oder mittig (Balken)
            for oy in {0.0, max(0.0, (h - REF_H * s) / 2)}:
                box = _box(s, ox, oy)
                if _inside(box, w, h) and spread(arr, box) <= 3 * FOUND:
                    starts.append((spread(arr, box, edges=True), box))
    best = min(starts, key=lambda t: t[0], default=None)
    for step in (4, 2, 1):                                    # an den Kanten genau einpassen
        while best is not None:
            x, y, bw, _ = best[1]
            near = [_whole(x + dx * step, y + dy * step, bw + dw * step)
                    for dx in (-1, 0, 1) for dy in (-1, 0, 1) for dw in (-2, 0, 2)]
            nxt = min(((spread(arr, b, edges=True), b) for b in near if _inside(b, w, h)), key=lambda t: t[0], default=best)
            if nxt[0] >= best[0] - 1e-9:
                break
            best = nxt
    if best is None or spread(arr, best[1]) > FOUND:
        return None
    # Uebliche Lagen (volle Breite/Hoehe, mittig oder am Rand) gewinnen, wenn sie genauso gut passen: bildgenau
    x, y, bw, bh = best[1]
    usual = [_whole(ox, oy, fw) for fw in (w, h * REF_W / REF_H) if abs(fw - bw) <= 12
             for ox in {0.0, (w - fw) / 2} for oy in {0.0, (h - fw * REF_H / REF_W) / 2} if abs(ox - x) <= 8 and abs(oy - y) <= 8]
    for box in usual:
        if _inside(box, w, h) and spread(arr, box, edges=True) <= best[0] + 0.01:
            return box
    return best[1]


def _inside(box, w, h) -> bool:
    """Ausschnitt ganz im Spielfenster? Sonst fehlte ein Teil des Bilds und Mausziele laegen daneben."""
    return box[0] >= -1 and box[1] >= -1 and box[0] + box[2] <= w + 2 and box[1] + box[3] <= h + 2


def _whole(x, y, width):
    return int(round(x)), int(round(y)), int(round(width)), int(round(width * REF_H / REF_W))


def group_colors(arr: np.ndarray, box) -> np.ndarray:
    """Gemessene Farbe je Gruppe; NaN, wenn die Flaeche verdeckt ist (zu wenige Punkte einig, AGREE) - z. B. liegt im
    Belohnungs-Bildschirm etwas ueber dem Holz."""
    v, ok = _sample(arr, XY, box)
    out = np.full(PALETTE.shape, np.nan)
    for i in range(len(PALETTE)):
        g = v[(GROUP == i) & ok]
        if len(g) >= 10:
            mid = np.median(g, axis=0)
            if (np.abs(g - mid).max(axis=1) <= 6).mean() >= AGREE:
                out[i] = mid
    return out


@dataclass(frozen=True)
class Farbmodell:
    """Farbe -> Referenzfarbe: Gamma, dann lineare Abbildung (3x3 + Versatz), dann Nachzug einzelner Signalfarben."""
    name: str = 'gleich'
    gamma: float = 1.0
    matrix: tuple = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0), (0.0, 0.0, 0.0))
    pulls: tuple = ()                                         # ((Farbe nach der Abbildung, Verschiebung), ...)
    rest: float = 0.0
    veiled: bool = False                                      # sieht aus wie ein Schleier ueber dem Bild (Dialog)

    def map(self, c: np.ndarray) -> np.ndarray:
        m = np.asarray(self.matrix)
        out = np.clip(255 * (np.asarray(c, dtype=np.float64) / 255) ** self.gamma @ m[:3] + m[3], 0, 255)
        add = np.zeros_like(out)
        for center, delta in self.pulls:
            d2 = ((out - np.asarray(center)) ** 2).sum(axis=-1, keepdims=True)
            add += np.exp(-d2 / (2 * SIGNAL_SIGMA ** 2)) * np.asarray(delta)
        return np.clip(out + add, 0, 255)

    def apply(self, arr: np.ndarray) -> np.ndarray:
        if self.name == 'gleich':
            return arr
        if self.name == 'gamma' and not self.pulls:           # exakt ueber eine Tabelle
            return np.round(255 * (np.arange(256) / 255) ** self.gamma).astype(np.uint8)[arr]
        ax = np.linspace(0, 255, LUT_N)
        b, g, r = np.meshgrid(ax, ax, ax, indexing='ij')
        table = self.map(np.stack([r, g, b], axis=-1)) / 255
        lut = ImageFilter.Color3DLUT((LUT_N,) * 3, table.astype(np.float32).ravel().tolist())
        return np.asarray(Image.fromarray(arr).filter(lut))


def _matrix(diag, offset):
    return tuple(map(tuple, np.vstack([np.diag(diag), offset]).tolist()))


def fit(obs: np.ndarray) -> Farbmodell | None:
    """Einfachstes Modell, das die gemessenen Gruppenfarben auf die Referenz bringt; None = passt nicht."""
    use = ~np.isnan(obs).any(axis=1)
    if not use[:HEAD].all():
        return None
    obs, want = obs[use], PALETTE[use]

    def rest(m):
        return float(np.abs(m - want).max())
    if float(np.abs(obs[:HEAD] - want[:HEAD]).max()) <= SAME:  # der Kopf stimmt: Bild nie anfassen
        return Farbmodell(rest=rest(obs))
    if obs[1:HEAD].mean() < DIMMED * PALETTE[1:HEAD].mean():   # Dialog vor dem Inventar: nicht wegrechnen
        return None
    if np.ptp(obs, axis=0).min() < 5:                         # ein Farbkanal fehlt ganz: nichts zu retten
        return None
    x = np.clip(obs, 0, 255) / 255
    g = min(np.arange(0.5, 2.001, 0.004), key=lambda v: float(((255 * x ** v - want) ** 2).sum()))
    found = [Farbmodell('gamma', float(g), rest=rest(255 * x ** g))]
    chan, full = None, None
    reg = np.diag([0.03] * 3 + [0.0])                         # leicht zur Einheitsmatrix ziehen (wenige Farben)
    eye = np.vstack([np.eye(3), np.zeros((1, 3))])
    for g in np.arange(0.5, 2.001, 0.02):
        v = 255 * x ** g
        ab = np.array([np.polyfit(v[:, c], want[:, c], 1) for c in range(3)])
        m = v * ab[:, 0] + ab[:, 1]
        e = float(((m - want) ** 2).sum()) + 40 * (g - 1) ** 2
        if 0.3 <= ab[:, 0].min() and ab[:, 0].max() <= 4 and (chan is None or e < chan[0]):
            chan = (e, Farbmodell('kanal', float(g), _matrix(ab[:, 0], ab[:, 1]), rest=rest(m)))
        if len(want) < 7:                                     # 12 Zahlen aus zu wenigen Farben waeren geraten
            continue
        a = np.c_[v, np.ones(len(v))]
        mat = np.linalg.solve(a.T @ a + reg, a.T @ want + reg @ eye)
        m = a @ mat
        e = float(((m - want) ** 2).sum()) + 40 * (g - 1) ** 2
        if np.linalg.det(mat[:3]) > 0.02 and np.abs(mat[:3]).max() <= 5 and (full is None or e < full[0]):
            full = (e, Farbmodell('matrix', float(g), tuple(map(tuple, mat.tolist())), rest=rest(m)))
    found += [t[1] for t in (chan, full) if t is not None]
    good = next((m for m in found if m.rest <= GOOD), None) or min(found, key=lambda m: m.rest)
    return replace(good, veiled=_veiled(obs, want)) if good.rest <= USABLE else None


def _veiled(obs, want) -> bool:
    """Gleichmaessig zu EINER Farbe hin gemischt (halbdurchsichtige Flaeche ueber dem Spiel)? Eine Helligkeits-
    Einstellung ist dagegen eine Kurve. Im Zweifel True: Erkennen geht, aber F9 baut nicht selbst um."""
    a, b = want - want.mean(axis=0), obs - obs.mean(axis=0)
    k = float((a * b).sum() / (a * a).sum())
    return k < 0.95 and float(np.abs(b - k * a).max()) <= 4


def pull_signals(arr: np.ndarray, box, model: Farbmodell) -> Farbmodell:
    """Rot und Gelb der Lagerspalte nachziehen: Sie liegen weit ausserhalb der Landmarkenfarben (Hochrechnung)."""
    if model.name in ('gleich', 'gamma'):                     # Gamma trifft alle Farben, nichts hochzurechnen
        return model
    x, y, w, h = box
    part = arr[max(0, y):y + h, max(0, x):x + int(w * 0.25), :3][::2, ::2].reshape(-1, 3)
    code, count = np.unique((part.astype(np.uint32) * np.array([65536, 256, 1], np.uint32)).sum(axis=1), return_counts=True)
    keep = np.argsort(-count)[:400]                           # flaechige Farben genuegen
    col = model.map(np.stack([code[keep] >> 16, code[keep] >> 8 & 255, code[keep] & 255], axis=-1))
    cnt = count[keep]
    known = np.vstack([PALETTE, SIGNALS])
    pulls = []
    for i, sig in enumerate(SIGNALS):
        d = np.sqrt(((col[:, None, :] - known[None]) ** 2).sum(axis=-1))
        near = (d.argmin(axis=1) == len(PALETTE) + i) & (d[:, len(PALETTE) + i] <= SIGNAL_NEAR)
        if not near.any() or cnt[near].max() < SIGNAL_MIN / 4:
            continue
        c = col[near][cnt[near].argmax()]                     # haeufigste Farbe = Flaeche, nicht Mischpixel
        if np.abs(sig - c).max() > 2:
            pulls.append((tuple(c.tolist()), tuple((sig - c).tolist())))
    return replace(model, pulls=tuple(pulls))


def untested_screen(size, box=None) -> str:
    """Automatik (Maus, Verkaufen) nur bei geprueften Anordnungen: 16:9 ab 1920x1080, Oberflaeche fuellt das Fenster.
    Sonst der Grund als Text; Erkennen und „Nur Anleitung“ gehen trotzdem."""
    if not size or not size[0] or not size[1]:
        return ''
    w, h = size
    if w < 1900 or abs(w / h / (REF_W / REF_H) - 1) > 0.02:
        return f'Automatisch umbauen ist bei {w}×{h} noch nicht geprüft – bitte oben „Nur Anleitung“ wählen'
    if box is not None and max(abs(box[0]), abs(box[1]), abs(box[2] - w), abs(box[3] - h)) > max(4, 0.01 * w):
        return 'Automatisch umbauen: Die Oberfläche des Spiels füllt das Fenster nicht wie üblich – bitte „Nur Anleitung“'
    return ''


class Anpassung:
    """Letzter gemessener Stand (je Bildgroesse). measure() vor jeder Aufnahme-Auswertung.

    F9-Lauf (begin_run/end_run): Die erste Aufnahme mit Lagerkopf wird frisch gemessen, danach sind die Werte
    eingefroren. reason sagt, warum F9 mit dieser Aufnahme nicht weitermachen darf (abgedunkelt durch ein Fenster im
    Spiel, ungepruefte Anordnung, Fenstergroesse im Lauf geaendert)."""

    def __init__(self):
        self.size, self.box, self.model, self._t, self._obs = None, None, Farbmodell(), -1e9, None
        self.found, self.color_ok = False, True
        self.locked, self._frozen, self.reason = False, False, ''
        self._mutex = threading.RLock()

    def begin_run(self):
        with self._mutex:
            self.locked, self._frozen, self.reason, self._t, self._obs = True, False, '', -1e9, None   # frisch messen

    def end_run(self):
        with self._mutex:
            self.locked, self._frozen, self.reason = False, False, ''

    def current_box(self, size) -> tuple | None:
        """Ausschnitt fuer die Rueckrechnung auf den Bildschirm. Im eingefrorenen Lauf mit anderer Groesse: Fehler."""
        with self._mutex:
            if self._frozen and size != self.size:
                raise OSError(RESIZED)
            return self.box if size == self.size else None

    def measure(self, arr: np.ndarray, default: tuple) -> tuple[tuple, Farbmodell]:
        """(Ausschnitt, Farbmodell) fuer diese Aufnahme. default: Ausschnitt ohne Messung (mittiges 16:9)."""
        return self.measure_run(arr, default)[:2]

    def measure_run(self, arr: np.ndarray, default: tuple) -> tuple[tuple, Farbmodell, str]:
        """Wie measure, dazu der Sperrgrund GENAU DIESER Aufnahme (eine parallele Aufnahme, z. B. die Diagnose, darf
        ihn nicht aufheben)."""
        size = (arr.shape[1], arr.shape[0])
        with self._mutex:
            if self._frozen:
                self.reason = '' if size == self.size else RESIZED
                return self.box or default, self.model, self.reason
            self._update(arr, size, default)
            self.reason = ''
            if self.locked and self.found:
                dark = self.model.veiled or not self.color_ok     # auch: so dunkel, dass kein Modell passt
                self.reason = VEILED if dark else untested_screen(size, self.box)
                self._frozen = not self.reason
            return self.box or default, self.model, self.reason

    def _update(self, arr, size, default):
        if size != self.size:                                 # andere Aufloesung: nichts Altes weiterverwenden
            self.size, self.box, self._t, self._obs, self.model = size, None, -1e9, None, Farbmodell()
        box = next((b for b in (default, self.box) if b is not None and spread(arr, b) <= FOUND), None)
        if box is None and time.monotonic() - self._t >= SEARCH_EVERY_S:
            self._t = time.monotonic()
            box = locate(arr, [])
        if box is None:                                       # Kopf teilweise verdeckt: nur an bekannter Stelle annehmen
            box = next((b for b in (default, self.box) if b is not None and partly_visible(arr, b)
                        and fit(group_colors(arr, b)) is not None), None)
        self.found = box is not None
        if box is None:
            return
        obs = group_colors(arr, box)
        if self._obs is None or not np.allclose(obs, self._obs, atol=1, equal_nan=True) or box != self.box:
            model = fit(obs)
            self.color_ok = model is not None
            if model is None:
                LOG.warning('Farben des Spiels lassen sich nicht angleichen (gemessen %s)', np.round(obs[:HEAD]).tolist())
            else:
                if not np.isnan(obs).any():                   # etwas liegt ueber dem Lager (z. B. Belohnung, deren
                    model = pull_signals(arr, box, model)     # Kasten aehnlich rot ist): nichts nachziehen
                if (model.name, box) != (self.model.name, self.box):
                    LOG.info('Anpassung: Ausschnitt %s von %s, Farben „%s“ (Gamma %.2f, Rest %.1f)', box, size, model.name,
                             model.gamma, model.rest)
                self.model = model
            self._obs = obs
        self.box = box
