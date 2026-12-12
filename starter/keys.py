"""Oeffentliche Ed25519-Schluessel fuer Updates (fest in der Exe; ein neuer Schluessel braucht ein Voll-ZIP).

aktiv:   signiert jedes Release.
notfall: liegt offline beim Herausgeber; gilt nur, wenn der aktive verloren oder gestohlen ist. Ein mit dem
         Notfallschluessel signiertes Manifest kann den aktiven Schluessel sperren ("revoke": ["aktiv"]).
"""
PUBLIC_KEYS = {
    'aktiv': bytes.fromhex('dae385f36ccdee4eae75afd51f0b621a9b096cbfd1d05ee74c5a7af76c7cb0ed'),
    'notfall': bytes.fromhex('f607eaa9733fe97858efd8070202c815ffc8a7d6f4c2f7a7be96200eb7ea4a55'),
}
