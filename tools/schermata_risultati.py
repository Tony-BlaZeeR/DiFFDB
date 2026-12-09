"""Rigenera `docs/images/results.png`, la schermata in cima ai due README.

    python tools/ambienti_prova.py --dialetti sqlite    # i due ambienti
    python tools/schermata_risultati.py                 # la fotografia

Esiste perche' quella schermata era rimasta indietro di una versione intera:
mostrava l'albero senza la colonna "Tipo", aggiunta nella 1.5.x. Rifarla a
mano voleva dire aprire l'applicazione, costruire due database con le
differenze giuste e ritagliare la finestra; cosi' e' un comando, e tornare
indietro di una versione non succede piu'.

Il confronto e' vero: legge i due ambienti SQLite creati da
`tools/ambienti_prova.py` con lo stesso codice che gira in produzione. Le
righe che si vedono sono quelle che l'applicazione produce davvero.

Gira senza aprire finestre (QT_QPA_PLATFORM=offscreen), quindi va anche in
una sessione remota o dentro la CI.
"""

import os
import sys
from pathlib import Path

RADICE = Path(__file__).resolve().parent.parent
AMBIENTI = RADICE / "ambienti_prova"
USCITA = RADICE / "docs" / "images" / "results.png"

# Quanto grande viene fotografata: ci stanno tutte le differenze degli
# ambienti di prova senza barra di scorrimento, ed e' larga abbastanza da
# non far troncare la colonna del dettaglio.
LARGHEZZA, ALTEZZA = 1120, 760

# Qt va messo in modalita' senza schermo prima di importarlo.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
# La configurazione dell'applicazione va presa dagli ambienti di prova: cosi'
# la fotografia non si porta dietro le connessioni vere di chi la scatta.
os.environ["DIFFDB_HOME"] = str(AMBIENTI)
sys.path.insert(0, str(RADICE))

import diffdb  # noqa: E402, F401  (fissa il binding Qt prima di qtawesome)
from diffdb import i18n, preferences, theme  # noqa: E402
from diffdb.diff_DB import compare_environments  # noqa: E402
from diffdb.qt import QtWidgets  # noqa: E402


def main() -> int:
    pre, prod = AMBIENTI / "diffdb_pre.db", AMBIENTI / "diffdb_prod.db"
    if not pre.exists() or not prod.exists():
        print("Mancano gli ambienti di prova. Creali con:")
        print("    python tools/ambienti_prova.py --dialetti sqlite")
        return 1

    app = QtWidgets.QApplication([])
    i18n.installa(app)
    theme.applica(app, preferences.variante(), preferences.tema(), preferences.accento())

    # Importata dopo il tema: i widget nascono gia' con la tavolozza giusta.
    from diffdb.main_window import TAB_RISULTATI, MainWindow

    diff = compare_environments("PRE", f"sqlite:///{pre.as_posix()}",
                                "PROD", f"sqlite:///{prod.as_posix()}")

    finestra = MainWindow()
    finestra.resize(LARGHEZZA, ALTEZZA)
    finestra.show()
    app.processEvents()
    finestra.results_tab.show_result(diff)
    finestra.tabWidget.setCurrentIndex(TAB_RISULTATI)
    app.processEvents()

    # L'apertura dei gruppi e' animata: fotografare subito coglie le righe a
    # meta' strada, e nell'immagine i figli non ci sono.
    from PySide6.QtTest import QTest
    QTest.qWait(400)
    app.processEvents()

    USCITA.parent.mkdir(parents=True, exist_ok=True)
    if not finestra.grab().save(str(USCITA)):
        print(f"Scrittura di {USCITA} non riuscita")
        return 1
    print(f"{USCITA}  ({len(diff.all)} differenze, {LARGHEZZA}x{ALTEZZA})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
