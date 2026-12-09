"""Il modello dell'albero dei risultati, provato senza aprire una finestra.

E' il motivo per cui la 1.6.0 parte dal modello: raggruppamento, filtri,
ordinamento e spunte si verificano qui in millisecondi, mentre gli stessi
controlli fatti attraverso la vista richiedono un QApplication, item veri e
un giro di eventi per ogni clic.
"""

import os
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from diffdb.diff_DB import MISSING, TYPE_MISMATCH, Difference, DiffResult  # noqa: E402
from diffdb.qt import Qt, QtCore, QtWidgets  # noqa: E402
from diffdb.results_model import (  # noqa: E402
    COL_DETTAGLIO,
    COL_DIFFERENZA,
    COL_OGGETTO,
    INDICE_RADICE,
    MINIME_PER_GRUPPO,
    SIMBOLO_DIVERSO,
    SIMBOLO_MANCA_NEL_PRIMO,
    SIMBOLO_MANCA_NEL_SECONDO,
    Filtro,
    ModelloRisultati,
)
from diffdb.schema_snapshot import Snapshot  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def _diff(tabelle=None, viste=None):
    """Un DiffResult costruito a mano: il confronto vero non c'entra niente
    con quello che fa il modello, e passare da sqlite renderebbe questi test
    cento volte piu' lenti."""
    return DiffResult(snapshot1=Snapshot("PRE", "postgresql"),
                      snapshot2=Snapshot("PROD", "postgresql"),
                      tables=tabelle or [], views=viste or [])


def _colonna_mancante(tabella, colonna, manca_in="PROD"):
    return Difference("column", tabella, MISSING, column=colonna,
                      missing_in=manca_in,
                      present_in="PRE" if manca_in == "PROD" else "PROD",
                      detail=f"VARCHAR(50) {colonna}")


def _tipo_diverso(tabella, colonna):
    return Difference("column", tabella, TYPE_MISMATCH, column=colonna,
                      present_in="PRE", detail="VARCHAR(50) -> TEXT")


def _modello(diff):
    m = ModelloRisultati()
    m.imposta_risultato(diff)
    return m


def _figli(modello, indice=INDICE_RADICE):
    return [modello.index(r, COL_OGGETTO, indice)
            for r in range(modello.rowCount(indice))]


def _testi(modello, indice=INDICE_RADICE, colonna=COL_OGGETTO):
    return [modello.index(r, colonna, indice).data()
            for r in range(modello.rowCount(indice))]


# --- struttura ------------------------------------------------------------

def test_le_differenze_di_un_oggetto_stanno_sotto_un_gruppo(app):
    """Il punto della 1.6.0: dodici colonne della stessa tabella sono una
    riga da aprire, non dodici righe da scorrere."""
    diff = _diff([_colonna_mancante("clienti", f"col_{i}") for i in range(12)])
    modello = _modello(diff)

    sezione = modello.index(0, COL_OGGETTO)
    assert modello.rowCount() == 1, "una sezione sola: Tabelle e colonne"
    assert modello.rowCount(sezione) == 1, "le dodici colonne sono un gruppo"
    gruppo = modello.index(0, COL_OGGETTO, sezione)
    assert gruppo.data() == "clienti"
    assert modello.rowCount(gruppo) == 12


def test_un_oggetto_con_una_differenza_sola_non_crea_un_gruppo(app):
    """Una riga da aprire che contiene una riga e' solo un clic in piu'."""
    diff = _diff([_colonna_mancante("clienti", "email"),
                  _colonna_mancante("ordini", "totale"),
                  _colonna_mancante("ordini", "data")])
    modello = _modello(diff)
    sezione = modello.index(0, COL_OGGETTO)

    assert MINIME_PER_GRUPPO == 2
    etichette = _testi(modello, sezione)
    assert etichette == ["clienti.email", "ordini"], (
        "clienti ha una differenza sola e sta in piano, ordini ne ha due e raggruppa")


def test_il_totale_delle_foglie_e_il_numero_di_differenze(app):
    diff = _diff([_colonna_mancante("t", f"c_{i}") for i in range(20)],
                 [Difference("view", "v_conti", MISSING, missing_in="PROD")])
    modello = _modello(diff)

    assert len(modello.foglie_visibili()) == len(diff.all) == 21
    assert modello.quante_visibili() == 21
    assert modello.quante_in_tutto() == 21


def test_il_gruppo_dice_quante_e_in_che_verso(app):
    """Senza aprirlo si deve capire se un oggetto e' indietro o solo diverso."""
    diff = _diff([_colonna_mancante("clienti", "a"),
                  _colonna_mancante("clienti", "b", manca_in="PRE"),
                  _tipo_diverso("clienti", "c")])
    modello = _modello(diff)
    gruppo = modello.index(0, COL_OGGETTO, modello.index(0, COL_OGGETTO))

    assert "3" in gruppo.siblingAtColumn(COL_DIFFERENZA).data()
    riassunto = gruppo.siblingAtColumn(COL_DETTAGLIO).data()
    for simbolo in (SIMBOLO_MANCA_NEL_PRIMO, SIMBOLO_MANCA_NEL_SECONDO, SIMBOLO_DIVERSO):
        assert f"{simbolo} 1" in riassunto, riassunto


def test_il_modello_rispetta_il_contratto_di_qt(app):
    """QAbstractItemModelTester percorre index/parent/rowCount e si lamenta
    di ogni incoerenza: un modello scritto a mano sbaglia tipicamente il
    parent() dei nipoti, e da fuori si vede solo come un albero che a volte
    si chiude da solo."""
    from PySide6.QtTest import QAbstractItemModelTester

    diff = _diff([_colonna_mancante("clienti", f"c_{i}") for i in range(5)]
                 + [_colonna_mancante("ordini", "totale")],
                 [Difference("view", "v", MISSING, missing_in="PROD")])
    modello = _modello(diff)

    lamentele = []
    precedente = QtCore.qInstallMessageHandler(
        lambda tipo, contesto, messaggio: lamentele.append(messaggio))
    try:
        QAbstractItemModelTester(
            modello, QAbstractItemModelTester.FailureReportingMode.Warning)
        modello.imposta_filtro(Filtro(testo="clienti"))
        modello.sort(COL_OGGETTO, Qt.SortOrder.DescendingOrder)
        modello.spunta_tutto(False)
    finally:
        QtCore.qInstallMessageHandler(precedente)

    assert not lamentele, "\n".join(lamentele)


# --- spunte ---------------------------------------------------------------

def test_tutte_spuntate_all_inizio(app):
    modello = _modello(_diff([_colonna_mancante("t", f"c_{i}") for i in range(7)]))
    assert modello.quante_spuntate() == 7
    assert len(modello.spuntate()) == 7


def test_liberare_una_sezione_libera_le_sue_foglie(app):
    diff = _diff([_colonna_mancante("t", f"c_{i}") for i in range(10)])
    modello = _modello(diff)
    sezione = modello.index(0, COL_OGGETTO)

    modello.setData(sezione, Qt.CheckState.Unchecked.value, Qt.ItemDataRole.CheckStateRole)

    assert modello.quante_spuntate() == 0
    assert modello.spuntate() == []
    assert sezione.data(Qt.ItemDataRole.CheckStateRole) == Qt.CheckState.Unchecked


def test_una_foglia_libera_rende_parziale_sezione_e_gruppo(app):
    """Lo stato intermedio deve risalire: guardando solo le sezioni chiuse si
    deve capire che sotto qualcosa non e' spuntato."""
    diff = _diff([_colonna_mancante("t", f"c_{i}") for i in range(4)])
    modello = _modello(diff)
    sezione = modello.index(0, COL_OGGETTO)
    gruppo = modello.index(0, COL_OGGETTO, sezione)
    foglia = modello.index(0, COL_OGGETTO, gruppo)

    modello.setData(foglia, Qt.CheckState.Unchecked.value, Qt.ItemDataRole.CheckStateRole)

    assert modello.quante_spuntate() == 3
    for livello in (gruppo, sezione):
        assert livello.data(Qt.ItemDataRole.CheckStateRole) == Qt.CheckState.PartiallyChecked


def test_il_conteggio_degli_spuntati_non_costa_una_scansione(app):
    """Nella 1.5.0 contare voleva dire ripercorrere l'albero, e si contava a
    ogni riga cambiata: 19 secondi su 5.000 differenze. Ora e' un contatore,
    e cinquantamila righe spuntate e rilette stanno sotto il secondo."""
    modello = _modello(_diff([_colonna_mancante(f"t_{i // 10}", f"c_{i}")
                              for i in range(50_000)]))

    inizio = time.perf_counter()
    for _ in range(200):
        modello.quante_spuntate()
    modello.spunta_tutto(False)
    modello.spunta_tutto(True)
    durata = time.perf_counter() - inizio

    assert modello.quante_spuntate() == 50_000
    assert durata < 3.0, f"50.000 righe: {durata:.2f}s"


# --- filtri ---------------------------------------------------------------

def test_il_filtro_di_testo_lascia_solo_le_corrispondenze(app):
    diff = _diff([_colonna_mancante("clienti", "email"),
                  _colonna_mancante("ordini", "totale")])
    modello = _modello(diff)

    modello.imposta_filtro(Filtro(testo="clienti"))

    assert modello.quante_visibili() == 1
    assert modello.quante_in_tutto() == 2
    foglie = modello.foglie_visibili()
    assert [n.etichetta for n in foglie] == ["clienti.email"]


def test_il_filtro_vuota_le_sezioni_senza_corrispondenze(app):
    diff = _diff([_colonna_mancante("clienti", "email")],
                 [Difference("view", "v_conti", MISSING, missing_in="PROD")])
    modello = _modello(diff)
    assert modello.rowCount() == 2

    modello.imposta_filtro(Filtro(testo="v_conti"))

    assert modello.rowCount() == 1, "la sezione senza corrispondenze non si mostra vuota"
    assert modello.index(0, COL_OGGETTO).data().startswith("Vist")


def test_si_filtra_per_verso_della_differenza(app):
    """"Cosa manca in produzione" e' la domanda piu' frequente davanti a un
    confronto grande, e prima non c'era modo di chiederla."""
    diff = _diff([_colonna_mancante("t", "a", manca_in="PROD"),
                  _colonna_mancante("t", "b", manca_in="PRE"),
                  _tipo_diverso("t", "c")])
    modello = _modello(diff)

    modello.imposta_filtro(Filtro(direzioni=frozenset({SIMBOLO_MANCA_NEL_SECONDO})))

    assert [n.etichetta for n in modello.foglie_visibili()] == ["t.a"]


def test_si_filtra_per_tipo_di_oggetto(app):
    diff = _diff([_colonna_mancante("t", "a"),
                  Difference("table", "t2", MISSING, missing_in="PROD")],
                 [Difference("view", "v", MISSING, missing_in="PROD")])
    modello = _modello(diff)

    modello.imposta_filtro(Filtro(tipi=frozenset({"view"})))

    assert [n.etichetta for n in modello.foglie_visibili()] == ["v"]
    assert modello.tipi_presenti() == ["column", "table", "view"]


def test_nessuna_direzione_scelta_vuol_dire_tutte(app):
    """Tre caselle spente non sono "non mostrare niente": e' il caso in cui
    l'utente non ha ancora scelto, e si deve vedere tutto."""
    diff = _diff([_colonna_mancante("t", "a"), _tipo_diverso("t", "b")])
    modello = _modello(diff)

    modello.imposta_filtro(Filtro(direzioni=frozenset()))

    assert modello.quante_visibili() == 2


def test_le_righe_nascoste_non_si_spuntano_e_non_si_esportano(app):
    """Con un filtro attivo, nella 1.5.0 "Seleziona tutto" portava nello
    script decine di migliaia di oggetti che sullo schermo non c'erano."""
    diff = _diff([_colonna_mancante("clienti", "email"),
                  _colonna_mancante("ordini", "totale")])
    modello = _modello(diff)

    modello.imposta_filtro(Filtro(testo="clienti"))
    modello.spunta_tutto(False)
    modello.spunta_tutto(True)

    assert modello.quante_spuntate() == 1
    assert [d.name for d in modello.spuntate()] == ["clienti"]


def test_togliendo_il_filtro_le_spunte_di_prima_tornano_come_erano(app):
    """Il filtro e' una lente, non una modifica: quello che si era deciso
    sulle righe nascoste non deve cambiare mentre non si guardano."""
    diff = _diff([_colonna_mancante("clienti", "email"),
                  _colonna_mancante("ordini", "totale")])
    modello = _modello(diff)

    modello.imposta_filtro(Filtro(testo="clienti"))
    modello.spunta_tutto(False)
    modello.imposta_filtro(Filtro())

    assert modello.quante_spuntate() == 1
    assert [d.name for d in modello.spuntate()] == ["ordini"]


# --- ordinamento ----------------------------------------------------------

def test_l_ordinamento_agisce_dentro_ogni_genitore(app):
    """Le sezioni non si mescolano fra loro: ordinare per nome non deve
    spargere le viste dentro le tabelle."""
    diff = _diff([_colonna_mancante("zeta", "a"), _colonna_mancante("alfa", "b")],
                 [Difference("view", "v", MISSING, missing_in="PROD")])
    modello = _modello(diff)
    prima = _testi(modello)

    modello.sort(COL_OGGETTO, Qt.SortOrder.AscendingOrder)

    assert _testi(modello) == prima, "le sezioni restano nell'ordine del confronto"
    sezione = modello.index(0, COL_OGGETTO)
    assert _testi(modello, sezione) == ["alfa.b", "zeta.a"]

    modello.sort(COL_OGGETTO, Qt.SortOrder.DescendingOrder)
    assert _testi(modello, sezione) == ["zeta.a", "alfa.b"]


def test_l_ordinamento_non_perde_ne_le_spunte_ne_i_figli(app):
    diff = _diff([_colonna_mancante("zeta", f"c_{i}") for i in range(3)]
                 + [_colonna_mancante("alfa", "solo")])
    modello = _modello(diff)
    foglia = modello.index(0, COL_OGGETTO, modello.index(0, COL_OGGETTO, modello.index(0, 0)))
    modello.setData(foglia, Qt.CheckState.Unchecked.value, Qt.ItemDataRole.CheckStateRole)

    modello.sort(COL_OGGETTO, Qt.SortOrder.AscendingOrder)

    sezione = modello.index(0, COL_OGGETTO)
    assert _testi(modello, sezione) == ["alfa.solo", "zeta"]
    gruppo = modello.index(1, COL_OGGETTO, sezione)
    assert modello.rowCount(gruppo) == 3
    assert modello.quante_spuntate() == 3


def test_il_filtro_non_dimentica_l_ordinamento(app):
    diff = _diff([_colonna_mancante("zeta_x", "a"), _colonna_mancante("alfa_x", "b"),
                  _colonna_mancante("mezzo", "c")])
    modello = _modello(diff)
    modello.sort(COL_OGGETTO, Qt.SortOrder.AscendingOrder)

    modello.imposta_filtro(Filtro(testo="_x"))

    sezione = modello.index(0, COL_OGGETTO)
    assert _testi(modello, sezione) == ["alfa_x.b", "zeta_x.a"]


# --- come si scrivono le righe --------------------------------------------

def test_dentro_un_gruppo_la_riga_non_ripete_il_nome_dell_oggetto(app):
    """Dodici righe chiamate "clienti.qualcosa" sotto un'intestazione che
    gia' dice "clienti": il nome della colonna finiva troncato per far posto
    a una ripetizione."""
    diff = _diff([_colonna_mancante("clienti", f"col_{i}") for i in range(3)]
                 + [_colonna_mancante("ordini", "totale")])
    modello = _modello(diff)
    sezione = modello.index(0, COL_OGGETTO)

    gruppo = modello.index(0, COL_OGGETTO, sezione)
    assert gruppo.data() == "clienti"
    assert [modello.index(r, COL_OGGETTO, gruppo).data() for r in range(3)] == [
        "col_0", "col_1", "col_2"]

    # Fuori da un gruppo serve tutto: niente intestazione sopra a dirlo.
    assert modello.index(1, COL_OGGETTO, sezione).data() == "ordini.totale"


def test_il_filtro_cerca_comunque_nel_nome_intero(app):
    """Cercare "clienti.col_1" deve trovare la riga anche se sullo schermo
    c'e' scritto solo "col_1"."""
    diff = _diff([_colonna_mancante("clienti", f"col_{i}") for i in range(3)])
    modello = _modello(diff)

    modello.imposta_filtro(Filtro(testo="clienti.col_1"))

    assert [n.etichetta for n in modello.foglie_visibili()] == ["clienti.col_1"]


def test_una_differenza_sola_non_si_scrive_al_plurale(app):
    """"1 differenze" si legge come un errore del programma, ed e' la prima
    riga che si guarda aprendo una sezione."""
    diff = _diff([_colonna_mancante("clienti", "email")],
                 [Difference("view", "v", MISSING, missing_in="PROD")])
    modello = _modello(diff)

    conteggi = [modello.index(r, COL_DIFFERENZA).data()
                for r in range(modello.rowCount())]

    assert conteggi == ["1 differenza", "1 differenza"]
