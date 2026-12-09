"""Il tab dei risultati: albero, selezione e export selettivo.

Gira headless (QT_QPA_PLATFORM=offscreen).
"""

import os
import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from diffdb.diff_DB import compare_environments  # noqa: E402
from diffdb.qt import Qt, QtWidgets  # noqa: E402
from diffdb.results_model import COL_OGGETTO, DIFF_ROLE  # noqa: E402
from diffdb.results_tab import ResultsTab  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


@pytest.fixture
def diff(tmp_path):
    svi = f"sqlite:///{tmp_path / 'svi.db'}"
    col = f"sqlite:///{tmp_path / 'col.db'}"
    for url, ddl in (
        (svi, ["CREATE TABLE clienti (id INTEGER PRIMARY KEY, nome VARCHAR(50), "
               "email VARCHAR(120))",
               "CREATE TABLE ordini (id INTEGER PRIMARY KEY)"]),
        (col, ["CREATE TABLE clienti (id INTEGER PRIMARY KEY, nome VARCHAR(50))"]),
    ):
        engine = create_engine(url)
        with engine.begin() as conn:
            for statement in ddl:
                conn.execute(text(statement))
        engine.dispose()
    return compare_environments("SVI", svi, "COL", col)


def _tab(app, **callbacks):
    return ResultsTab(**callbacks)


def _sezioni(tab):
    """Le intestazioni di primo livello, lette dal modello."""
    modello = tab.modello
    return [modello.index(r, COL_OGGETTO).data() for r in range(modello.rowCount())]


def _foglie(tab):
    """Le differenze che l'albero sta mostrando, in ordine di comparsa.

    Dalla 1.6.0 le righe non sono piu' item della vista: chiederle al modello
    e' anche il modo in cui le legge la vista stessa.
    """
    return tab.modello.foglie_visibili()


def test_albero_raggruppa_per_categoria(app, diff):
    tab = _tab(app)
    tab.show_result(diff)

    # solo le sezioni non vuote compaiono: qui Tabelle (tabella + colonna mancanti)
    assert any("Tabelle" in intestazione for intestazione in _sezioni(tab))
    # il numero totale di foglie corrisponde al numero di differenze
    assert len(_foglie(tab)) == len(diff.all)


def test_tutte_le_voci_partono_selezionate(app, diff):
    tab = _tab(app)
    tab.show_result(diff)
    assert len(tab.checked_differences()) == len(diff.all)


def test_deseleziona_e_riseleziona(app, diff):
    tab = _tab(app)
    tab.show_result(diff)

    tab._set_all_checked(False)
    assert tab.checked_differences() == []
    tab._set_all_checked(True)
    assert len(tab.checked_differences()) == len(diff.all)


def test_filtro_nasconde_le_voci_non_corrispondenti(app, diff):
    tab = _tab(app)
    tab.show_result(diff)

    tab.filter_input.setText("ordini")

    visibili = [nodo.etichetta for nodo in _foglie(tab)]
    assert visibili and all("ordini" in v.lower() for v in visibili)


def test_export_excel_passa_il_diff_completo(app, diff):
    ricevuti = []
    tab = _tab(app, on_export_excel=ricevuti.append)
    tab.show_result(diff)

    tab._export_excel()
    assert ricevuti and ricevuti[0] is diff


def test_export_sql_manda_solo_i_selezionati(app, diff):
    """Il cuore del punto 3: spunto una sola differenza ed esporto solo quella."""
    ricevuti = []
    tab = _tab(app, on_export_sql=lambda d, totali=None: ricevuti.append((d, totali)))
    tab.show_result(diff)

    # tengo selezionata solo la prima foglia, per la strada che percorre la
    # vista quando si clicca una casella
    tab._set_all_checked(False)
    prima = tab.modello.indice_di(_foglie(tab)[0])
    tab.modello.setData(prima, Qt.CheckState.Checked.value, Qt.ItemDataRole.CheckStateRole)

    tab._export_sql()
    assert len(ricevuti) == 1
    esportato, totali = ricevuti[0]
    assert len(esportato.all) == 1                 # solo la differenza spuntata
    assert esportato.snapshot1.env_name == diff.snapshot1.env_name  # snapshot preservati
    # Il totale viaggia con l'export: l'intestazione dello script deve poter
    # dire che e' parziale.
    assert totali == len(diff.all) > 1


def test_export_sql_senza_selezione_non_chiama_il_callback(app, diff, monkeypatch):
    ricevuti = []
    tab = _tab(app, on_export_sql=lambda d, totali=None: ricevuti.append(d))
    tab.show_result(diff)
    tab._set_all_checked(False)

    monkeypatch.setattr(QtWidgets.QMessageBox, "information", lambda *a, **k: None)
    tab._export_sql()
    assert ricevuti == []


# --- scala: molte differenze --------------------------------------------


def _diff_con_n_differenze(n):
    """Un DiffResult sintetico, senza toccare un database: serve solo a
    misurare come si comporta l'albero con molte righe."""
    from diffdb.diff_DB import Difference, DiffResult
    from diffdb.schema_snapshot import Snapshot

    snap1, snap2 = Snapshot("SVI", "postgresql"), Snapshot("COL", "postgresql")
    diffs = [Difference("column", f"tabella_{i}", "mancante", column=f"col_{i}",
                        missing_in="COL", present_in="SVI", detail=f"VARCHAR({i % 200})")
             for i in range(n)]
    return DiffResult(snapshot1=snap1, snapshot2=snap2, tables=diffs)


def test_l_albero_regge_decine_di_migliaia_di_righe(app):
    """Riempire l'albero deve restare lineare nel numero di differenze.

    Con gli item della vista lo era diventato a fatica: QTreeWidgetItem
    attaccato uno alla volta e' quadratico in Qt (ogni inserimento ricalcola
    qualcosa sui fratelli), e 100.000 differenze costavano 7,6 secondi finche'
    non sono stati costruiti senza genitore e attaccati in blocco. Dalla
    1.6.0 la vista non costruisce piu' niente: il modello mette in piedi i
    nodi e Qt chiede solo le righe che disegna.

    La soglia qui sotto e' larga apposta: un runner di CI condiviso e' piu'
    lento e piu' incostante di una macchina da sviluppo (misurato: la stessa
    identica versione corretta ci ha messo 1.16s in locale e 3.99s in CI). Il
    punto del test non e' inseguire un numero, e' impedire che la quadratica
    rientri: la vecchia versione, con lo stesso rumore di fondo della CI, non
    passerebbe comunque vicino a questa soglia."""
    import time

    tab = _tab(app)
    diff = _diff_con_n_differenze(100_000)

    t0 = time.perf_counter()
    tab.show_result(diff)
    durata = time.perf_counter() - t0

    assert durata < 8.0, f"show_result su 100.000 differenze ha impiegato {durata:.2f}s"


def test_le_righe_costruite_in_massa_sono_corrette_come_prima(app):
    """La velocita' non deve costare la correttezza: checkbox, colonne e il
    ruolo con la Difference devono essere quelli di sempre."""
    tab = _tab(app)
    diff = _diff_con_n_differenze(50)
    tab.show_result(diff)

    sezione = tab.modello.index(0, COL_OGGETTO)
    assert tab.modello.rowCount(sezione) == 50

    riga = tab.modello.index(0, COL_OGGETTO, sezione)
    assert riga.data(Qt.ItemDataRole.CheckStateRole) == Qt.CheckState.Checked
    assert riga.data() == "tabella_0.col_0"
    assert riga.data(DIFF_ROLE) is not None
    assert riga.data(DIFF_ROLE).name == "tabella_0"

    assert len(tab.checked_differences()) == 50


# --- il filtro e' il sottoinsieme su cui si lavora ------------------------


def _con_filtro(app, n, testo):
    """Un albero con n righe e un filtro attivo. Restituisce (tab, visibili)."""
    tab = _tab(app)
    tab.show_result(_diff_con_n_differenze(n))
    tab._apply_filter(testo)
    return tab, _foglie(tab)


def test_seleziona_tutto_non_spunta_le_righe_nascoste(app):
    """Il guasto: filtri a poche righe, premi Seleziona tutto, e l'export si
    porta via tutto il confronto. Chi guarda lo schermo non ha modo di
    sospettarlo, e si ritrova uno script per migliaia di oggetti."""
    tab, visibili = _con_filtro(app, 200, "tabella_7.")
    assert 0 < len(visibili) < 200          # il filtro tiene davvero poche righe

    tab._set_all_checked(False)
    tab._set_all_checked(True)

    scelte = tab.checked_differences()
    assert len(scelte) == len(visibili)
    nomi_visibili = {v.etichetta for v in visibili}
    assert {f"{d.name}.{d.column}" for d in scelte} == nomi_visibili


def test_checked_differences_ignora_le_righe_nascoste(app):
    """Quello che si esporta e' quello che si vede: le righe nascoste dal
    filtro restano spuntate, ma non partono."""
    tab, visibili = _con_filtro(app, 200, "tabella_7.")
    assert len(tab.checked_differences()) == len(visibili)

    tab._apply_filter("")                  # filtro via: tornano tutte
    assert len(tab.checked_differences()) == 200


def test_il_contatore_dice_quante_righe_sta_mostrando(app):
    tab, visibili = _con_filtro(app, 200, "tabella_7.")
    testo = tab.visibili_label.text()
    assert str(len(visibili)) in testo and "200" in testo

    tab._apply_filter("")
    assert tab.visibili_label.text() == ""   # niente filtro, niente contatore


def test_su_molte_righe_il_filtro_aspetta_la_fine_della_digitazione(app):
    """Sopra la soglia il filtro e' differito: a 20.000 righe ogni tasto
    costa 60 ms, e digitando svelto la finestra inciampa."""
    import time

    from diffdb.results_tab import SOGLIA_FILTRO_DIFFERITO

    tab = _tab(app)
    tab.show_result(_diff_con_n_differenze(SOGLIA_FILTRO_DIFFERITO + 1000))

    quante = tab.modello.quante_visibili()
    tab.filter_input.setText("tabella_7.")
    assert tab._filtro_differito.isActive()
    assert tab.modello.quante_visibili() == quante   # ancora niente, si sta digitando

    scaduto = time.monotonic() + 3.0
    while tab.modello.quante_visibili() == quante and time.monotonic() < scaduto:
        app.processEvents()
    assert tab.modello.quante_visibili() < quante    # a digitazione finita, filtra


def test_sotto_la_soglia_il_filtro_e_immediato(app):
    """Su poche righe aspettare sarebbe solo lentezza percepita."""
    tab = _tab(app)
    tab.show_result(_diff_con_n_differenze(50))

    tab.filter_input.setText("tabella_7.")

    assert tab.modello.quante_visibili() < 50
    assert not tab._filtro_differito.isActive()
