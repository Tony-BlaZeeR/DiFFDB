"""Guardia sulle prestazioni dell'albero dei risultati.

Nella 1.5.0 ogni riga spuntata faceva ricontare tutte le righe: spuntare una
sezione da 5.000 differenze costava 19 secondi di finestra bloccata. Dalla
1.6.0 il conto non si rifa' affatto, e' un contatore nel modello, e queste
prove tengono chiusa la porta da cui rientrerebbe.

Le soglie sono larghe apposta (un runner di CI e' piu' lento e piu'
incostante di una macchina da sviluppo); la versione rotta non passerebbe
comunque vicino: su 20.000 righe ci metteva circa cinque minuti.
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
from diffdb.results_model import COL_OGGETTO  # noqa: E402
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


def test_spuntare_una_sezione_aggiorna_il_conteggio_una_volta(app):
    """E' la strada che percorre l'utente quando clicca la casella di una
    sezione. Prima la propagazione arrivava da Qt una riga per volta e ogni
    riga faceva ricontare l'albero; adesso cambia un contatore e parte un
    segnale solo, percio' il numero sul pulsante non costa niente."""
    tab = ResultsTab()
    tab.show_result(_diff_con(3000))

    segnali = []
    tab.modello.spunte_cambiate.connect(lambda: segnali.append(1))

    sezione = tab.modello.index(0, COL_OGGETTO)
    inizio = time.perf_counter()
    tab.modello.setData(sezione, Qt.CheckState.Unchecked.value,
                        Qt.ItemDataRole.CheckStateRole)
    app.processEvents()
    durata = time.perf_counter() - inizio

    assert segnali, "il conteggio non e' stato rifatto affatto"
    assert len(segnali) == 1, f"{len(segnali)} aggiornamenti per un clic"
    assert durata < 2.0, f"una sezione da 3.000 righe: {durata:.2f}s"
    assert tab.checked_differences() == []
    assert "0" in tab.export_sql_button.text()
