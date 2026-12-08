"""Guardia sulle prestazioni dell'albero dei risultati.

Nella 1.5.0 ogni riga spuntata faceva ricontare tutte le righe: spuntare una
sezione da 5.000 differenze costava 19 secondi di finestra bloccata. Le
soglie sono larghe apposta (un runner di CI e' piu' lento e piu' incostante
di una macchina da sviluppo); la versione rotta non passerebbe comunque
vicino: su 20.000 righe ci metteva circa cinque minuti.
"""

import os
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from diffdb.diff_DB import MISSING, Difference, DiffResult  # noqa: E402
from diffdb.qt import Qt, QtWidgets  # noqa: E402
from diffdb.results_tab import ResultsTab  # noqa: E402
from diffdb.schema_snapshot import Snapshot  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def _diff_con(n):
    snap1, snap2 = Snapshot("PRE", "postgresql"), Snapshot("PROD", "postgresql")
    differenze = [Difference("column", f"tabella_{i // 12}", MISSING, column=f"col_{i}",
                             missing_in="PROD", present_in="PRE", detail="VARCHAR(50)")
                  for i in range(n)]
    return DiffResult(snapshot1=snap1, snapshot2=snap2, tables=differenze)


def test_seleziona_tutto_su_ventimila_righe_non_congela(app):
    """Era quadratico: ogni riga cambiata faceva ricontare tutto l'albero.

    Misurato: 1.000 righe 0,8 s, 5.000 righe 19,4 s, 20.000 righe circa
    cinque minuti di finestra bloccata. Ora 20.000 righe costano 0,08 s.
    """
    tab = ResultsTab()
    tab.show_result(_diff_con(20_000))

    inizio = time.perf_counter()
    tab._set_all_checked(False)
    tab._set_all_checked(True)
    durata = time.perf_counter() - inizio

    assert durata < 5.0, f"selezione in blocco su 20.000 righe: {durata:.2f}s"
    assert len(tab.checked_differences()) == 20_000


def test_il_conteggio_si_rifa_una_volta_per_raffica(app, monkeypatch):
    """Spuntare una sezione cambia migliaia di righe: un conteggio, non mille.

    E' la strada che percorre l'utente quando clicca la casella di una
    sezione: la propagazione ai figli arriva da Qt, una riga per volta, e
    non si puo' zittire come in _set_all_checked.
    """
    tab = ResultsTab()
    tab.show_result(_diff_con(3000))

    conteggi = []
    vero = tab.checked_differences
    monkeypatch.setattr(tab, "checked_differences",
                        lambda: (conteggi.append(1), vero())[1])

    sezione = tab.tree.invisibleRootItem().child(0)
    sezione.setCheckState(0, Qt.CheckState.Unchecked)
    app.processEvents()

    assert conteggi, "il conteggio non e' stato rifatto affatto"
    assert len(conteggi) <= 2, f"{len(conteggi)} conteggi per una sola raffica"
