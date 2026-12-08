"""Guardia sulle prestazioni del confronto: niente ricalcoli dentro un ciclo.

Non inseguono un numero: impediscono che torni la ricostruzione che nella
1.5.0 si portava via il 95% del tempo di confronto. Le soglie sono larghe
apposta, perche' un runner di CI condiviso e' piu' lento e piu' incostante di
una macchina da sviluppo; la versione rotta non passerebbe comunque vicino.
"""

import sys
import time
from pathlib import Path

import sqlalchemy as sa

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from diffdb import rules  # noqa: E402
from diffdb.diff_DB import compare_snapshots  # noqa: E402
from diffdb.rules import NESSUNA  # noqa: E402
from diffdb.schema_snapshot import Snapshot  # noqa: E402


def _snapshot(nome, tabelle, colonne=10, larghezza=50):
    """Snapshot finto, senza database: serve solo a fare volume."""
    snapshot = Snapshot(env_name=nome, dialect="postgresql")
    for t in range(tabelle):
        sa.Table(f"tabella_{t}", snapshot.metadata,
                 *[sa.Column(f"col_{c}", sa.String(larghezza)) for c in range(colonne)])
    return snapshot


def test_le_tabelle_filtrate_non_si_ricostruiscono_a_ogni_accesso(monkeypatch):
    """Snapshot.tables era una proprieta' che rifiltrava tutto il metadata.

    Ogni accessorio del confronto (columns, indexes, primary_key, commenti,
    chiavi, vincoli...) passa da table(), che passa da tables(): su 1500
    tabelle il dizionario veniva ricostruito 21.000 volte e tabella_inclusa
    chiamata 31,5 milioni di volte - 11,7 secondi su 12,3 di confronto.

    Si contano le chiamate invece di cronometrare: il numero non dipende
    dalla macchina, e il rapporto fra il prima e il dopo e' di tre ordini di
    grandezza, non di un margine da interpretare.
    """
    chiamate = []
    originale = rules.Regole.tabella_inclusa

    def contata(self, nome):
        chiamate.append(nome)
        return originale(self, nome)

    monkeypatch.setattr(rules.Regole, "tabella_inclusa", contata)

    tabelle = 200
    compare_snapshots(_snapshot("PRE", tabelle, larghezza=50),
                      _snapshot("PROD", tabelle, larghezza=100), NESSUNA)

    # Un filtro per tabella per snapshot sarebbe 2 x 200. Il margine copre
    # qualche ricostruzione legittima; la versione senza cache ne faceva
    # piu' di un milione.
    assert len(chiamate) < 10 * tabelle, f"{len(chiamate)} chiamate a tabella_inclusa"


def test_il_confronto_di_uno_schema_grande_resta_lineare():
    """Quattro volte le tabelle non devono costare sedici volte il tempo.

    Misurato prima della cache: 500 tabelle 0,54 s, 2000 tabelle 8,85 s
    (16 volte per 4 volte le tabelle). Dopo: 0,07 s e 0,41 s.
    """
    def quanto(tabelle):
        snap1 = _snapshot("PRE", tabelle, larghezza=50)
        snap2 = _snapshot("PROD", tabelle, larghezza=100)
        inizio = time.perf_counter()
        diff = compare_snapshots(snap1, snap2, NESSUNA)
        assert diff.all
        return time.perf_counter() - inizio

    piccolo = quanto(250)
    grande = quanto(1000)

    # Lineare sarebbe 4x. La soglia a 10x lascia respiro al rumore di fondo
    # di un runner condiviso e boccia comunque un andamento quadratico (16x).
    assert grande < max(piccolo * 10, 2.0), (
        f"250 tabelle in {piccolo:.3f}s, 1000 in {grande:.3f}s")
