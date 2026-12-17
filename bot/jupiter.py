"""Prix temps réel via l'API publique de Jupiter (gratuite, sans clé, mise à jour au bloc).
DexScreener garde ses réponses en cache jusqu'à 30 s : trop lent pour surveiller un take profit."""
import requests

URL = "https://lite-api.jup.ag/price/v3"
_session = requests.Session()


def prices(mints):
    """{mint: prix_usd} pour au plus 50 mints. Les tokens inconnus sont absents."""
    out = {}
    mints = list(mints)
    for i in range(0, len(mints), 50):
        try:
            r = _session.get(URL, params={"ids": ",".join(mints[i:i + 50])}, timeout=5)
            r.raise_for_status()
            for mint, d in (r.json() or {}).items():
                if d and d.get("usdPrice"):
                    out[mint] = float(d["usdPrice"])
        except (requests.RequestException, ValueError):
            pass  # on retombera sur DexScreener au prochain tour complet
    return out
