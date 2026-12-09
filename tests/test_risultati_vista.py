"""Quello che la 1.6.0 aggiunge alla vista dei risultati.

La segnalazione da cui e' partita: "quando l'applicativo fa grandi confronti
si deve scorrere molto". Qui si verifica che davanti a un confronto grande
l'albero si apra sui gruppi chiusi, che i filtri arrivino al modello, che si
possa saltare da una differenza all'altra con la tastiera e che il pannello
del dettaglio dica quello che la colonna troncata non riesce a dire.
"""

import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from diffdb import preferences  # noqa: E402
from diffdb.diff_DB import MISSING, TYPE_MISMATCH, Difference, DiffResult  # noqa: E402
from diffdb.qt import Qt, QtWidgets  # noqa: E402
from diffdb.results_model import (  # noqa: E402
    COL_OGGETTO,
    SIMBOLO_MANCA_NEL_SECONDO,
    SOGLIA_APRI_TUTTO,
)
from diffdb.results_tab import ResultsTab  # noqa: E402
from diffdb.schema_snapshot import Snapshot  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


@pytest.fixture
def impostazioni_isolate(tmp_path, monkeypatch):
    """Le preferenze di questi test non devono finire nel diffdb.ini vero."""
    monkeypatch.setenv("DIFFDB_HOME", str(tmp_path))
    return tmp_path


def _diff(per_tabella=12, tabelle=3, viste=0):
    snap1, snap2 = Snapshot("PRE", "postgresql"), Snapshot("PROD", "postgresql")
    differenze = [
        Difference("column", f"tabella_{t}", MISSING, column=f"col_{c}",
                   missing_in="PROD", present_in="PRE", detail=f"VARCHAR({c + 1})")
        for t in range(tabelle) for c in range(per_tabella)]
    definizioni = [
        Difference("view", f"v_{i}", TYPE_MISMATCH, present_in="PRE",
                   detail="SELECT " + ", ".join(f"campo_{n}" for n in range(40)))
        for i in range(viste)]
    return DiffResult(snapshot1=snap1, snapshot2=snap2,
                      tables=differenze, views=definizioni)


def _tab(diff):
    tab = ResultsTab()
    tab.show_result(diff)
    return tab


# --- quanto si apre -------------------------------------------------------

def test_su_un_confronto_piccolo_si_apre_tutto(app):
    """Sotto la soglia il raggruppamento aiuta poco: chiudere i gruppi
    sarebbe solo un clic in piu' rispetto alla 1.5.x."""
    tab = _tab(_diff(per_tabella=3, tabelle=2))
    assert tab.modello.quante_visibili() <= SOGLIA_APRI_TUTTO

    sezione = tab.modello.index(0, COL_OGGETTO)
    gruppo = tab.modello.index(0, COL_OGGETTO, sezione)
    assert tab.tree.isExpanded(sezione)
    assert tab.tree.isExpanded(gruppo), "su poche righe i gruppi partono aperti"


def test_su_un_confronto_grande_i_gruppi_partono_chiusi(app):
    """Il punto della segnalazione: invece di migliaia di righe tutte allo
    stesso livello si vede l'elenco degli oggetti toccati."""
    tab = _tab(_diff(per_tabella=20, tabelle=40))
    assert tab.modello.quante_visibili() > SOGLIA_APRI_TUTTO

    sezione = tab.modello.index(0, COL_OGGETTO)
    gruppo = tab.modello.index(0, COL_OGGETTO, sezione)
    assert tab.tree.isExpanded(sezione), "le sezioni restano aperte"
    assert not tab.tree.isExpanded(gruppo)
    # Quanto si scorre: le righe da percorrere per arrivare in fondo sono
    # una per oggetto, non una per differenza.
    assert tab.modello.rowCount(sezione) == 40


def test_i_pulsanti_aprono_e_chiudono_tutto(app):
    tab = _tab(_diff(per_tabella=20, tabelle=40))
    sezione = tab.modello.index(0, COL_OGGETTO)
    gruppo = tab.modello.index(0, COL_OGGETTO, sezione)

    tab._espandi_tutto()
    assert tab.tree.isExpanded(gruppo)

    tab._comprimi_tutto()
    assert not tab.tree.isExpanded(gruppo)
    assert tab.tree.isExpanded(sezione), (
        "chiudendo anche le sezioni resterebbero sette righe e nessuna informazione")


# --- filtri ---------------------------------------------------------------

def test_il_verso_si_filtra_con_un_interruttore(app):
    """"Cosa manca in produzione" era la domanda piu' frequente davanti a un
    confronto grande, e si poteva solo leggere le frecce una per una."""
    diff = _diff(per_tabella=2, tabelle=1, viste=2)
    tab = _tab(diff)
    assert tab.modello.quante_visibili() == 4

    tab.bottoni_direzione[SIMBOLO_MANCA_NEL_SECONDO].setChecked(True)

    rimaste = tab.modello.foglie_visibili()
    assert rimaste and all(n.simbolo == SIMBOLO_MANCA_NEL_SECONDO for n in rimaste)
    assert len(rimaste) == 2


def test_il_tipo_si_filtra_dal_menu(app):
    tab = _tab(_diff(per_tabella=2, tabelle=1, viste=3))
    tipi = [tab.tipo_combo.itemData(i) for i in range(tab.tipo_combo.count())]
    assert tipi == ["", "column", "view"], "il menu elenca solo i tipi trovati"

    tab.tipo_combo.setCurrentIndex(tipi.index("view"))

    assert [n.diff.kind for n in tab.modello.foglie_visibili()] == ["view"] * 3


def test_i_filtri_si_sommano(app):
    tab = _tab(_diff(per_tabella=4, tabelle=2, viste=2))

    tab.tipo_combo.setCurrentIndex(1)                       # colonne
    tab._apply_filter("tabella_1")

    rimaste = tab.modello.foglie_visibili()
    assert len(rimaste) == 4
    assert all(n.diff.kind == "column" and n.diff.name == "tabella_1" for n in rimaste)


def test_un_confronto_nuovo_arriva_senza_filtri_addosso(app):
    tab = _tab(_diff(per_tabella=4, tabelle=2))
    tab.filter_input.setText("tabella_1")
    tab.bottoni_direzione[SIMBOLO_MANCA_NEL_SECONDO].setChecked(True)
    assert tab.modello.quante_visibili() < 8

    tab.show_result(_diff(per_tabella=4, tabelle=2))

    assert tab.filter_input.text() == ""
    assert not any(b.isChecked() for b in tab.bottoni_direzione.values())
    assert tab.modello.quante_visibili() == 8
    assert tab.visibili_label.text() == ""


def test_dopo_un_filtro_quello_che_resta_si_vede_aperto(app):
    """Chi filtra sta cercando qualcosa: trovarlo dentro un gruppo chiuso
    vorrebbe dire un clic in piu' proprio nel momento sbagliato."""
    tab = _tab(_diff(per_tabella=20, tabelle=40))
    sezione = tab.modello.index(0, COL_OGGETTO)
    assert not tab.tree.isExpanded(tab.modello.index(0, COL_OGGETTO, sezione))

    tab._apply_filter("tabella_7.col_1")

    sezione = tab.modello.index(0, COL_OGGETTO)
    gruppo = tab.modello.index(0, COL_OGGETTO, sezione)
    assert tab.modello.quante_visibili() <= SOGLIA_APRI_TUTTO
    assert tab.tree.isExpanded(gruppo)


# --- ordinamento ----------------------------------------------------------

def test_cliccare_l_intestazione_ordina(app):
    diff = DiffResult(
        snapshot1=Snapshot("PRE", "postgresql"), snapshot2=Snapshot("PROD", "postgresql"),
        tables=[Difference("column", nome, MISSING, column="c", missing_in="PROD")
                for nome in ("zeta", "alfa", "mezzo")])
    tab = _tab(diff)
    sezione = tab.modello.index(0, COL_OGGETTO)
    assert [n.etichetta for n in tab.modello.foglie_visibili()] == [
        "zeta.c", "alfa.c", "mezzo.c"], "all'inizio e' l'ordine del confronto"

    tab.tree.sortByColumn(COL_OGGETTO, Qt.SortOrder.AscendingOrder)

    assert [tab.modello.index(r, COL_OGGETTO, sezione).data()
            for r in range(tab.modello.rowCount(sezione))] == [
        "alfa.c", "mezzo.c", "zeta.c"]


def test_un_confronto_nuovo_torna_all_ordine_del_confronto(app):
    """Il modello riparte dall'ordine dello schema: l'indicatore
    dell'intestazione non deve raccontare il contrario."""
    tab = _tab(_diff(per_tabella=4, tabelle=2))
    tab.tree.sortByColumn(COL_OGGETTO, Qt.SortOrder.DescendingOrder)

    tab.show_result(_diff(per_tabella=4, tabelle=2))

    assert tab.tree.header().sortIndicatorSection() == -1


# --- dettaglio ------------------------------------------------------------

def test_il_pannello_del_dettaglio_mostra_il_testo_per_esteso(app, impostazioni_isolate):
    """La colonna tronca e lascia il resto al suggerimento del mouse: per la
    definizione di una vista non basta."""
    tab = _tab(_diff(per_tabella=2, tabelle=1, viste=1))
    assert tab._pannello.isHidden(), "chiuso di default: ruba larghezza"

    tab.dettaglio_button.setChecked(True)
    vista = [n for n in tab.modello.foglie_visibili() if n.diff.kind == "view"][0]
    tab.tree.setCurrentIndex(tab.modello.indice_di(vista))

    assert not tab._pannello.isHidden()
    assert tab.dettaglio_titolo.text() == "v_0"
    assert tab.dettaglio_testo.toPlainText() == vista.diff.detail
    assert "PRE" in tab.dettaglio_righe.text()


def test_il_pannello_resta_come_lo_si_e_lasciato(app, impostazioni_isolate):
    tab = _tab(_diff(per_tabella=2, tabelle=1))
    tab.dettaglio_button.setChecked(True)
    assert preferences.pannello_dettaglio() is True

    altro = ResultsTab()
    assert altro.dettaglio_button.isChecked()
    assert not altro._pannello.isHidden()


# --- tastiera -------------------------------------------------------------

def test_si_salta_da_una_differenza_all_altra(app):
    """Alt+giu' passa in rassegna le differenze, non le righe: le
    intestazioni si saltano e i gruppi chiusi si aprono."""
    tab = _tab(_diff(per_tabella=20, tabelle=40))
    gruppo = tab.modello.index(0, COL_OGGETTO, tab.modello.index(0, COL_OGGETTO))
    assert not tab.tree.isExpanded(gruppo)

    tab._salta(1)

    primo = tab.modello.nodo(tab.tree.currentIndex())
    assert primo.e_foglia, "si e' fermato su un'intestazione"
    assert tab.tree.isExpanded(gruppo), "il gruppo chiuso si apre invece di essere saltato"

    tab._salta(1)
    secondo = tab.modello.nodo(tab.tree.currentIndex())
    assert secondo is not primo
    assert secondo.e_foglia

    tab._salta(-1)
    assert tab.modello.nodo(tab.tree.currentIndex()) is primo


def test_salire_dalla_prima_riga_di_un_gruppo_esce_dal_gruppo(app):
    """Il gruppo aperto da cui si sta uscendo sta sotto, non sopra: rientrarci
    vorrebbe dire tornare indietro invece di andare alla precedente."""
    tab = _tab(_diff(per_tabella=20, tabelle=40))
    tab._espandi_tutto()
    sezione = tab.modello.index(0, COL_OGGETTO)
    primo = tab.modello.nodo(tab.modello.index(0, COL_OGGETTO, sezione))
    secondo = tab.modello.nodo(tab.modello.index(1, COL_OGGETTO, sezione))
    tab.tree.setCurrentIndex(tab.modello.indice_di(secondo.figli_visibili[0]))

    tab._salta(-1)

    assert tab.modello.nodo(tab.tree.currentIndex()) is primo.figli_visibili[-1]


def test_salire_dentro_un_gruppo_entra_dall_ultima_riga(app):
    tab = _tab(_diff(per_tabella=20, tabelle=40))
    sezione = tab.modello.index(0, COL_OGGETTO)
    secondo_gruppo = tab.modello.nodo(tab.modello.index(1, COL_OGGETTO, sezione))
    tab.tree.setCurrentIndex(tab.modello.index(2, COL_OGGETTO, sezione))

    tab._salta(-1)

    corrente = tab.modello.nodo(tab.tree.currentIndex())
    assert corrente is secondo_gruppo.figli_visibili[-1]


# --- suggerimenti degli interruttori del verso ----------------------------

def test_l_interruttore_del_verso_dice_in_quale_ambiente_manca(app):
    """Il suggerimento diceva "Mostra solo questo verso": chi ci passava
    sopra non sapeva ne' quale verso ne' che cosa fosse un verso."""
    tab = _tab(_diff(per_tabella=2, tabelle=1))

    suggerimento = tab.bottoni_direzione[SIMBOLO_MANCA_NEL_SECONDO].toolTip()

    assert "PROD" in suggerimento, suggerimento
    assert "questo verso" not in suggerimento


def test_senza_confronto_il_suggerimento_parla_del_primo_e_del_secondo(app):
    """La scheda esiste anche prima di un confronto: i nomi degli ambienti
    non ci sono ancora, ma la frase deve restare comprensibile."""
    tab = ResultsTab()

    for bottone in tab.bottoni_direzione.values():
        assert bottone.toolTip().startswith("Mostra solo quello che")
        assert "questo verso" not in bottone.toolTip()


def test_un_confronto_senza_differenze_aggiorna_i_suggerimenti(app):
    """Altrimenti resterebbero i nomi del confronto precedente, e
    l'interruttore prometterebbe di filtrare un ambiente che non c'entra."""
    tab = _tab(_diff(per_tabella=2, tabelle=1))
    vuoto = DiffResult(snapshot1=Snapshot("SVIL", "postgresql"),
                       snapshot2=Snapshot("COLL", "postgresql"))
    assert vuoto.is_empty

    tab.show_result(vuoto)

    suggerimento = tab.bottoni_direzione[SIMBOLO_MANCA_NEL_SECONDO].toolTip()
    assert "COLL" in suggerimento and "PROD" not in suggerimento, suggerimento
