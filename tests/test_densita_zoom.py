"""Dimensioni dell'interfaccia: ingrandimento e densita'.

La segnalazione da cui parte e' "renderla piu' piccola". L'albero dei risultati
della 1.6.0 ha tolto lo scorrimento, non lo spazio: restavano i margini larghi
di ogni riquadro e un minimo di finestra di 800x500 che su uno schermo piccolo
non si poteva stringere.

Qui si verifica che le misure dei due fogli di stile vengano riscalate, che la
densita' tocchi lo spazio e non i bersagli da cliccare, che lo zoom si ricordi
fra un avvio e l'altro e che il minimo della finestra lo segua.
"""

import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from diffdb import preferences, theme  # noqa: E402
from diffdb.qt import QtGui, QtWidgets  # noqa: E402

FOGLIO = """QWidget {{ font-size: 13px; padding: 4px 8px; }}
QPushButton {{ padding: 8px 18px; border: 1px solid #000; border-radius: 8px; }}
QTreeView::item {{ padding: 5px 3px; }}
QCheckBox::indicator {{ width: 14px; height: 14px; }}
QScrollBar::add-line {{ height: 0; width: 0; }}
QFrame[ruolo="separatore"] {{ max-height: 1px; }}
""".replace("{{", "{").replace("}}", "}")


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


@pytest.fixture
def impostazioni_isolate(tmp_path, monkeypatch):
    """Le preferenze di questi test non devono finire nel diffdb.ini vero."""
    monkeypatch.setenv("DIFFDB_HOME", str(tmp_path))
    return tmp_path


def _misura(foglio: str, selettore: str, proprieta: str) -> str:
    """Il valore di una proprieta' dentro una regola, dal foglio riscalato."""
    corpo = foglio.split(selettore + " {", 1)[1].split("}", 1)[0]
    for dichiarazione in corpo.split(";"):
        nome, _, valore = dichiarazione.partition(":")
        if nome.strip() == proprieta:
            return valore.strip()
    raise AssertionError(f"{proprieta} non trovata in {selettore}")


# --- riscalatura del foglio di stile ---------------------------------------

def test_senza_zoom_ne_densita_il_foglio_non_si_tocca():
    """Il caso normale non deve passare dal motore delle metriche: e' anche la
    garanzia che la 1.6.0 continui a vedersi esattamente come prima."""
    assert theme._metriche(FOGLIO, 1.0, False) is FOGLIO


def test_lo_zoom_scala_testo_e_spazio():
    scalato = theme._metriche(FOGLIO, 1.25, False)

    assert _misura(scalato, "QWidget", "font-size") == "16px"
    assert _misura(scalato, "QWidget", "padding") == "5px 10px"
    assert _misura(scalato, "QPushButton", "border-radius") == "10px"


def test_la_densita_stringe_lo_spazio_ma_non_il_testo():
    """Compatta vuol dire meno aria, non caratteri piu' piccoli: per quelli
    c'e' l'ingrandimento, che e' una scelta separata."""
    scalato = theme._metriche(FOGLIO, 1.0, True)

    assert _misura(scalato, "QWidget", "font-size") == "13px"
    assert _misura(scalato, "QWidget", "padding") == "3px 6px"


def test_le_righe_degli_elenchi_si_stringono_piu_del_resto():
    """Con il solo fattore generale l'albero passava da 26 a 24 pixel di riga:
    due righe guadagnate per schermata, cioe' niente per una modalita' che si
    chiama compatta. Una riga resta alta quanto il testo che contiene, quindi
    puo' permettersi di perdere quasi tutto il margine; un bottone no."""
    scalato = theme._metriche(FOGLIO, 1.0, True)

    assert _misura(scalato, "QTreeView::item", "padding") == "2px 1px"
    assert _misura(scalato, "QPushButton", "padding") == "6px 13px"


def test_la_densita_non_rimpicciolisce_i_bersagli_da_cliccare():
    """La casella di spunta e la barra di scorrimento si dimensionano in px nel
    QSS: stringerle per densita' renderebbe l'interfaccia meno usabile, non piu'
    compatta."""
    scalato = theme._metriche(FOGLIO, 1.0, True)

    assert _misura(scalato, "QCheckBox::indicator", "width") == "14px"
    assert _misura(scalato, "QCheckBox::indicator", "height") == "14px"


def test_una_misura_non_nulla_non_sparisce_mai():
    """Un separatore da 1px rimpicciolito al 70% darebbe 0.7: arrotondato a zero
    sarebbe una riga che scompare."""
    scalato = theme._metriche(FOGLIO, 0.8, True)

    assert _misura(scalato, 'QFrame[ruolo="separatore"]', "max-height") == "1px"


def test_lo_zero_resta_zero():
    """`height: 0` azzera una freccia della barra di scorrimento: portarla a 1px
    la farebbe ricomparire."""
    scalato = theme._metriche(FOGLIO, 1.5, True)

    assert _misura(scalato, "QScrollBar::add-line", "height") == "0"


@pytest.mark.parametrize("zoom", theme.ZOOM_PASSI)
def test_i_due_fogli_veri_restano_validi_a_ogni_ingrandimento(app, zoom):
    """Il motore lavora su testo gia' riempito: se una sostituzione rompesse una
    regola, Qt la scarterebbe in silenzio e lo stile sparirebbe a pezzi."""
    for variante in (theme.VARIANTE_MODERNA, theme.VARIANTE_RETRO):
        theme.applica(app, variante, theme.TEMA_SCURO, zoom=zoom,
                      densita=theme.DENSITA_COMPATTA)
        foglio = app.styleSheet()
        assert foglio.count("{") == foglio.count("}")
        assert "px px" not in foglio
        assert theme.zoom_attivo() == zoom
    theme.applica(app, theme.VARIANTE_MODERNA, theme.TEMA_SCURO)


def test_il_corpo_dell_applicazione_segue_lo_zoom(app):
    theme.applica(app, zoom=1.5)
    grande = app.font().pointSize()
    theme.applica(app, zoom=0.8)
    piccolo = app.font().pointSize()

    assert grande > piccolo
    theme.applica(app)
    assert app.font().pointSize() == theme.CORPO_BASE


def test_scala_riporta_una_misura_del_codice_allo_zoom_attivo(app):
    theme.applica(app, zoom=1.5)
    assert theme.scala(22) == 33
    theme.applica(app)
    assert theme.scala(22) == 22


# --- preferenze -------------------------------------------------------------

def test_un_ingrandimento_fuori_elenco_torna_al_passo_piu_vicino(impostazioni_isolate):
    """Il .ini si modifica a mano piu' spesso di quanto si creda, e un valore
    assurdo non deve dare un'interfaccia a una misura non prevista."""
    preferences.impostazioni().setValue(preferences.CHIAVE_ZOOM, 3.7)
    assert preferences.zoom() == max(theme.ZOOM_PASSI)

    preferences.impostazioni().setValue(preferences.CHIAVE_ZOOM, "quattro")
    assert preferences.zoom() == theme.ZOOM_PREDEFINITO


def test_la_densita_si_ricorda(impostazioni_isolate):
    assert preferences.densita() == theme.DENSITA_NORMALE

    preferences.imposta_densita(theme.DENSITA_COMPATTA)

    assert preferences.densita() == theme.DENSITA_COMPATTA


def test_una_densita_sconosciuta_non_rompe_l_avvio(impostazioni_isolate):
    preferences.impostazioni().setValue(preferences.CHIAVE_DENSITA, "minuscola")
    assert preferences.densita() == theme.DENSITA_NORMALE


# --- finestra ---------------------------------------------------------------

@pytest.fixture
def finestra(app, impostazioni_isolate):
    from diffdb.main_window import MainWindow

    f = MainWindow()
    yield f
    f.close()
    theme.applica(app, theme.VARIANTE_MODERNA, theme.TEMA_SCURO)


def test_ctrl_meno_rimpicciolisce_e_ctrl_zero_torna_al_cento(finestra):
    finestra._cambia_zoom(-1)

    assert preferences.zoom() < 1.0
    assert theme.zoom_attivo() == preferences.zoom()

    finestra._azzera_zoom()

    assert preferences.zoom() == theme.ZOOM_PREDEFINITO


def test_lo_zoom_non_esce_dall_elenco(finestra):
    """Dieci pressioni di Ctrl- non devono dare un'interfaccia illeggibile."""
    for _ in range(10):
        finestra._cambia_zoom(-1)
    assert preferences.zoom() == min(theme.ZOOM_PASSI)

    for _ in range(10):
        finestra._cambia_zoom(1)
    assert preferences.zoom() == max(theme.ZOOM_PASSI)


def test_il_menu_segue_lo_zoom_cambiato_da_tastiera(finestra):
    """Senza questo il menu continuerebbe a dire 100% mentre l'interfaccia e'
    gia' al 125%."""
    finestra._cambia_zoom(1)

    assert finestra.zoom_combo.currentData() == preferences.zoom()


def test_la_casella_compatta_cambia_la_densita(finestra):
    finestra.compatta_check.setChecked(True)

    assert preferences.densita() == theme.DENSITA_COMPATTA
    assert theme.densita_attiva() == theme.DENSITA_COMPATTA


def test_il_minimo_della_finestra_segue_l_ingrandimento(finestra):
    """E' il punto della segnalazione: chi rimpicciolisce l'interfaccia lo fa
    per starci dentro su uno schermo piccolo, e trovava la finestra che non si
    stringeva sotto 800x500."""
    from diffdb.main_window import MINIMO_ALTEZZA, MINIMO_LARGHEZZA

    assert finestra.minimumWidth() == MINIMO_LARGHEZZA

    finestra._cambia_zoom(-1)

    assert finestra.minimumWidth() < MINIMO_LARGHEZZA
    assert finestra.minimumHeight() < MINIMO_ALTEZZA


def test_il_minimo_non_supera_lo_schermo(finestra, monkeypatch):
    """Al 150% il minimo teorico (1200x750) supera l'altezza utile di parecchi
    portatili: senza il limite la finestra non si potrebbe piu' rimpicciolire
    affatto."""
    disponibile = QtGui.QGuiApplication.primaryScreen().availableGeometry()

    finestra._cambia_zoom(5)

    assert finestra.minimumWidth() <= disponibile.width()
    assert finestra.minimumHeight() <= disponibile.height()
