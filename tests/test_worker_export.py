"""Il worker che scrive report e script: contratto e robustezza.

Come gli altri worker: run() non solleva mai, ed emette `finished` con i
percorsi scritti oppure `failed` con il messaggio.
"""

import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from diffdb import report  # noqa: E402
from diffdb.diff_DB import DiffResult  # noqa: E402
from diffdb.qt import QtWidgets  # noqa: E402
from diffdb.schema_snapshot import Snapshot  # noqa: E402
from diffdb.worker import EXPORT_EXCEL, EXPORT_SQL, ExportWorker  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


@pytest.fixture
def diff():
    return DiffResult(Snapshot("PRE", "sqlite"), Snapshot("PROD", "sqlite"))


def _esegui(worker):
    """Esegue il worker e restituisce (finiti, errori, avanzamenti)."""
    finiti, errori, avanzamenti = [], [], []
    worker.finished.connect(finiti.append)
    worker.failed.connect(errori.append)
    worker.progress.connect(avanzamenti.append)
    worker.run()
    return finiti, errori, avanzamenti


def test_excel_emette_il_percorso_scritto(app, diff, tmp_path, monkeypatch):
    monkeypatch.setattr(report, "write_excel", lambda d, cartella: f"{cartella}/diff.xlsx")
    finiti, errori, avanzamenti = _esegui(
        ExportWorker(diff, str(tmp_path), EXPORT_EXCEL))

    assert errori == []
    assert finiti == [[f"{tmp_path}/diff.xlsx"]]
    assert avanzamenti                       # dice che sta lavorando


def test_sql_emette_l_elenco_dei_file(app, diff, tmp_path, monkeypatch):
    monkeypatch.setattr(report, "write_sql",
                        lambda d, cartella, totali=None: [f"{cartella}/allinea.sql",
                                                          f"{cartella}/annulla.sql"])
    finiti, errori, _ = _esegui(ExportWorker(diff, str(tmp_path), EXPORT_SQL, totali=7))

    assert errori == []
    assert len(finiti[0]) == 2


def test_il_totale_arriva_al_generatore(app, diff, tmp_path, monkeypatch):
    """Lo script deve poter dire se e' parziale: il totale viaggia con l'export."""
    visti = {}

    def finto(d, cartella, totali=None):
        visti["totali"] = totali
        return []

    monkeypatch.setattr(report, "write_sql", finto)
    _esegui(ExportWorker(diff, str(tmp_path), EXPORT_SQL, totali=42))
    assert visti["totali"] == 42


def test_un_errore_di_scrittura_diventa_failed_e_non_solleva(app, diff, tmp_path,
                                                             monkeypatch):
    """Un file aperto in Excel o un disco pieno non devono far cadere il thread."""
    def esplode(d, cartella):
        raise OSError("il file e' aperto in un altro programma")

    monkeypatch.setattr(report, "write_excel", esplode)
    finiti, errori, _ = _esegui(ExportWorker(diff, str(tmp_path), EXPORT_EXCEL))

    assert finiti == []
    assert errori and "aperto in un altro programma" in errori[0]


def test_la_password_non_finisce_nel_messaggio_d_errore(app, diff, tmp_path,
                                                        monkeypatch):
    """Gli errori passano da sanitize, come negli altri worker."""
    def esplode(d, cartella):
        raise OSError("postgresql://utente:segretissima@host:5432/db non scrivibile")

    monkeypatch.setattr(report, "write_excel", esplode)
    _, errori, _ = _esegui(ExportWorker(diff, str(tmp_path), EXPORT_EXCEL))

    assert errori and "segretissima" not in errori[0]
