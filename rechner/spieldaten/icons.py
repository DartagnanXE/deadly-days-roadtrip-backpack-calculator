"""Item-Symbole (Texturen unter UI_Graphics) als RGBA-Bilder und icons/index.json."""
import struct

from PIL import Image

from .items import cells_of, short

# Pfade, in denen Symbole und Formen gesucht werden (wie im bisherigen Ablauf entpackt)
LOOKUP_FILTERS = ('/UI_Graphics/Inventory/', '/Inventory/Item_Datas/', '/Inventory/Shapes/')
# Das Spiel zeichnet 3x2-Items mit 5 Zellen (Form ItemShape_3x2_4), die Daten nennen ItemShape_3x2.
SHAPE_OVERRIDE = {'ItemShape_3x2': 'ItemShape_3x2_4'}
MAX_SIDE = 512


def texture_image(z):
    """Unkomprimierte BGRA-Textur aus den Exportdaten -> PIL.Image (RGBA) oder None."""
    b = z.export_data(0)
    if len(b) < 19:
        return None
    w = h = 0
    for off in range(3, 12):
        w, h = struct.unpack_from('<ii', b, off)
        if 4 <= w <= MAX_SIDE and 4 <= h <= MAX_SIDE:
            break
    if not (0 < w <= 1 << 14 and 0 < h <= 1 << 14):
        return None
    end = b.rfind(struct.pack('<iii', w, h, 1))
    if end < 0 or w * h * 4 > end:
        return None
    return Image.frombytes('RGBA', (w, h), b[end - w * h * 4:end], 'raw', 'BGRA')


def lookup_index(content):
    """Kleingeschriebener inhaltsrelativer Pfad -> Pfad (Verweise weichen in der Schreibung ab)."""
    return {rel.lower(): rel for rel, full in content.full_paths.items()
            if any(f in full for f in LOOKUP_FILTERS)}


def _entry(item_id, icon_ref, im, data, content):
    shape = data.get('shape')
    game_shape = SHAPE_OVERRIDE.get(shape, shape)
    cells = cells_of(content, game_shape, 'Shapes') if game_shape else None
    return {
        'icon': item_id + '.png', 'src': short(icon_ref), 'shape': game_shape,
        'cells': [list(c) for c in cells] if cells is not None else data.get('cells'),
        'size': [im.width, im.height],
        'rarity_min': data.get('rarity_min'), 'rarity_max': data.get('rarity_max'),
        'ladder': data.get('ladder') or [], 'hands': data.get('hands'),
        'weapon': bool(data.get('weapon')),
    }


def build_icons(content, items, refs_by_id):
    """-> ({Item-ID: Bild}, index-dict, [(Item-ID, Grund)]); items wie aus items.json geladen."""
    paths = lookup_index(content)
    images, index, missing = {}, {}, []
    for data in items:
        full_id = data['id']
        item_id = full_id[len('ItemData_'):]
        icon_ref = next((r for r in refs_by_id[full_id] if '/UI_Graphics/' in r), None)
        if icon_ref is None:
            missing.append((item_id, 'kein UI-Verweis'))
            continue
        ipath = paths.get((icon_ref.split('/Game/', 1)[-1] + '.uasset').lower())
        im = texture_image(content.package(ipath)) if ipath else None
        if im is None:
            missing.append((item_id, short(icon_ref)))
            continue
        images[item_id] = im
        index[item_id] = _entry(item_id, icon_ref, im, data, content)
    return images, index, missing
