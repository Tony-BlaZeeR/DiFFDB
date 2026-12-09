"""Due ambienti da confrontare, su ogni dialetto, per provare DiFFDB sul serio.

    python tools/ambienti_prova.py                      tutti i dialetti raggiungibili
    python tools/ambienti_prova.py --dialetti sqlite    solo quello (nessun server)
    python tools/ambienti_prova.py --pulisci            butta via tutto

I server li mette in piedi `docker/compose.yaml`; SQLite e' un file e non ha
bisogno di niente, quindi c'e' sempre. Un dialetto che non risponde viene
saltato con una riga che lo dice: non e' un errore, e' il caso normale di chi
ha avviato solo i container che gli servono.

Su ogni dialetto nascono due ambienti, `diffdb_pre` e `diffdb_prod`, con le
stesse tabelle e **undici differenze volute**: una tabella di qua, una di la',
una colonna che manca, un tipo cambiato, un default cambiato, una colonna
diventata obbligatoria, un indice, una chiave esterna, un vincolo di unicita',
un CHECK e una vista riscritta. Sono le categorie che DiFFDB confronta, cosi'
una prova a mano le tocca tutte invece di fermarsi alle colonne mancanti.

Su SQLite ne risultano dieci: la riflessione dei vincoli CHECK non e'
affidabile e DiFFDB non li legge su quel dialetto (vedi README, "Limite noto").
Non e' un difetto di questi ambienti, ed e' utile vederlo.

Alla fine scrive `ambienti_prova/connections.json`, che e' esattamente il file
delle connessioni dell'applicazione: per aprirla su questi ambienti senza
toccare le connessioni vere basta

    DIFFDB_HOME=ambienti_prova python main.py

La password e' una sola per tutti e quattro i server (vedi docker/compose.yaml)
e nel file delle connessioni non ci finisce: ci va il riferimento
`${DIFFDB_PROVA_PWD}`, che e' il modo in cui DiFFDB vuole che si scrivano le
password. Prima di avviare l'applicazione:

    set DIFFDB_PROVA_PWD=DiffDB_pw1!        (cmd)
    $env:DIFFDB_PROVA_PWD = 'DiffDB_pw1!'   (PowerShell)
    export DIFFDB_PROVA_PWD='DiffDB_pw1!'   (bash)
"""

import argparse
import json
import logging
import os
import socket
import sys
import time
from pathlib import Path

import sqlalchemy as sa
from sqlalchemy.engine import make_url

RADICE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RADICE))

logger = logging.getLogger("ambienti_prova")

PASSWORD = "DiffDB_pw1!"
VARIABILE_PASSWORD = "DIFFDB_PROVA_PWD"

# Gli stessi nomi che si vedranno nell'applicazione.
PRE, PROD = "diffdb_pre", "diffdb_prod"

# Dove finiscono i file SQLite e il connections.json generato.
CARTELLA = RADICE / "ambienti_prova"

# Gli URL amministrativi: le stesse porte e la stessa password di
# docker/compose.yaml. Si possono scavalcare con le variabili che usano gia'
# i test di integrazione, cosi' chi ha i database altrove non tocca niente.
URL_AMMINISTRATIVI = {
    "postgresql": "postgresql+psycopg2://postgres:{pw}@localhost:5432/postgres",
    "mysql": "mysql+pymysql://root:{pw}@localhost:3306/mysql",
    "mssql": "mssql+pymssql://sa:{pw}@localhost:1433/master",
    "oracle": "oracle+oracledb://system:{pw}@localhost:1521/?service_name=FREEPDB1",
}
VARIABILI = {
    "postgresql": "DIFFDB_TEST_POSTGRESQL_URL",
    "mysql": "DIFFDB_TEST_MYSQL_URL",
    "mssql": "DIFFDB_TEST_MSSQL_URL",
    "oracle": "DIFFDB_TEST_ORACLE_URL",
}
DIALETTI = ("sqlite", *URL_AMMINISTRATIVI)

# Oracle non ha i database: lo schema e' l'utente, quindi i due ambienti sono
# due utenti. Questi sono i permessi che servono a creare quello che segue.
PRIVILEGI_ORACLE = ("CREATE SESSION", "CREATE TABLE", "CREATE VIEW",
                    "CREATE SEQUENCE", "UNLIMITED TABLESPACE")


# --- lo schema ------------------------------------------------------------

def schema(pre: bool) -> sa.MetaData:
    """Le tabelle di uno dei due ambienti.

    `pre` e' l'ambiente avanti, quello da cui si allinea l'altro: e' li' che
    stanno la colonna in piu', i vincoli e l'indice. Le differenze sono scritte
    come condizioni su questo flag, una per riga, cosi' si legge in colonna
    cosa cambia fra i due.
    """
    metadata = sa.MetaData()

    sa.Table(
        "clienti", metadata,
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("ragione_sociale", sa.String(120), nullable=False),
        # In PROD e' ancora facoltativa: "nullability diversa".
        sa.Column("email", sa.String(120), nullable=not pre),
        sa.Column("partita_iva", sa.String(16)),
        sa.Column("note", sa.String(400)),
        # La PEC e' stata aggiunta in PRE e non e' ancora andata in PROD.
        *([sa.Column("pec", sa.String(120))] if pre else []),
        # Vincolo di unicita' solo in PRE.
        *([sa.UniqueConstraint("partita_iva", name="uq_clienti_partita_iva")]
          if pre else []),
    )

    sa.Table(
        "ordini", metadata,
        sa.Column("id", sa.Integer, primary_key=True),
        # La chiave esterna esiste solo in PRE.
        sa.Column("cliente_id", sa.Integer,
                  *([sa.ForeignKey("clienti.id", name="fk_ordini_cliente")]
                    if pre else [])),
        sa.Column("numero", sa.String(20), nullable=False),
        sa.Column("data_ordine", sa.Date),
        # Due cifre intere in piu' in PRE: "tipo diverso".
        sa.Column("totale", sa.Numeric(12, 2) if pre else sa.Numeric(10, 2)),
        # Lo stato iniziale e' stato rinominato: "default diverso".
        sa.Column("stato", sa.String(12),
                  server_default=sa.text("'NUOVO'" if pre else "'APERTO'")),
        *([sa.CheckConstraint("totale >= 0", name="ck_ordini_totale")] if pre else []),
        *([sa.Index("ix_ordini_data", "data_ordine")] if pre else []),
    )

    # Uguale nei due ambienti: serve a vedere che le righe identiche non
    # vengono segnalate.
    sa.Table(
        "righe_ordine", metadata,
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("ordine_id", sa.Integer),
        sa.Column("descrizione", sa.String(200)),
        sa.Column("quantita", sa.Integer),
        sa.Column("prezzo", sa.Numeric(10, 2)),
    )

    if pre:
        # Tabella nuova, non ancora rilasciata.
        sa.Table(
            "listino_sconti", metadata,
            sa.Column("id", sa.Integer, primary_key=True),
            sa.Column("codice", sa.String(20), nullable=False),
            sa.Column("percentuale", sa.Numeric(5, 2)),
        )
    else:
        # Tabella dismessa in PRE e rimasta in PROD: la direzione opposta,
        # che e' quella che gli script di allineamento sbagliano piu' spesso.
        sa.Table(
            "log_vecchio", metadata,
            sa.Column("id", sa.Integer, primary_key=True),
            sa.Column("messaggio", sa.String(200)),
            sa.Column("creato_il", sa.DateTime),
        )

    return metadata


def vista(pre: bool) -> str:
    """La stessa vista, riscritta in PRE per portarsi dietro il totale.

    Niente `AS` dopo il nome della tabella: Oracle non lo accetta sugli alias
    di tabella, e questa stessa riga deve girare su tutti e cinque i dialetti.
    """
    colonne = "o.id, o.numero, c.ragione_sociale" + (", o.totale" if pre else "")
    return (f"CREATE VIEW v_ordini_cliente AS SELECT {colonne} "
            f"FROM ordini o JOIN clienti c ON c.id = o.cliente_id")


def popola(engine, pre: bool) -> None:
    """Crea tabelle e vista su un ambiente gia' esistente e vuoto."""
    schema(pre).create_all(engine)
    with engine.begin() as conn:
        conn.execute(sa.text(vista(pre)))


# --- creazione degli ambienti ---------------------------------------------

def url_amministrativo(dialetto: str) -> str:
    return os.environ.get(VARIABILI[dialetto]) \
        or URL_AMMINISTRATIVI[dialetto].format(pw=PASSWORD)


def _url(base: str, **modifiche) -> str:
    """URL derivato da quello amministrativo.

    `str(URL)` sostituisce la password con '***': va chiesto esplicitamente di
    non nasconderla, altrimenti l'URL non si connette piu'.
    """
    return make_url(base).set(**modifiche).render_as_string(hide_password=False)


def _esegui(engine, istruzione: str, ignora: bool = False) -> None:
    """CREATE/DROP DATABASE e CREATE USER non stanno dentro una transazione."""
    try:
        with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
            conn.execute(sa.text(istruzione))
    except Exception as exc:
        if not ignora:
            raise
        logger.debug("Ignorato l'errore su %r: %s", istruzione, exc)


# Le porte su cui i quattro server ascoltano, per sapere in fretta se c'e'
# qualcuno dall'altra parte.
PORTE = {"postgresql": 5432, "mysql": 3306, "mssql": 1433, "oracle": 1521}


def _qualcuno_ascolta(url: str, dialetto: str) -> bool:
    """C'e' un server su quella porta, si'/no, in un paio di secondi.

    Serve a distinguere i due casi che altrimenti si confondono: il container
    non e' avviato (e aspettarlo non ha senso, va detto subito) oppure sta
    partendo e la porta e' gia' aperta ma rifiuta le connessioni. Senza questa
    prova, chi lancia lo script con i container spenti aspetta dieci minuti
    per sentirsi dire che non c'era nessuno.
    """
    indirizzo = make_url(url)
    if indirizzo.host is None:
        return True
    try:
        with socket.create_connection(
                (indirizzo.host, indirizzo.port or PORTE[dialetto]), timeout=2):
            return True
    except OSError:
        return False


def _attendi(engine, tentativi: int = 30, pausa: float = 5.0) -> None:
    """SQL Server ci mette una ventina di secondi a partire, Oracle di piu'.

    Il container risulta avviato molto prima che il server accetti
    connessioni: senza questa attesa, lanciare lo script subito dopo
    `docker compose up` fallisce quasi sempre, e sembra un guasto.
    """
    prova = "SELECT 1 FROM dual" if engine.dialect.name == "oracle" else "SELECT 1"
    ultimo = None
    for tentativo in range(tentativi):
        try:
            with engine.connect() as conn:
                conn.execute(sa.text(prova))
            return
        except Exception as exc:
            ultimo = exc
            if tentativo == 0:
                print("    ancora non risponde, aspetto...")
            time.sleep(pausa)
    raise TimeoutError(ultimo)


def _drop_database(dialetto: str, nome: str) -> str:
    if dialetto == "mssql":
        # Senza SINGLE_USER il DROP fallisce se e' rimasta aperta una sessione.
        return (f"IF DB_ID('{nome}') IS NOT NULL BEGIN "
                f"ALTER DATABASE {nome} SET SINGLE_USER WITH ROLLBACK IMMEDIATE; "
                f"DROP DATABASE {nome}; END")
    return f"DROP DATABASE IF EXISTS {nome}"


def crea_sqlite(pulisci: bool) -> list[dict]:
    CARTELLA.mkdir(parents=True, exist_ok=True)
    ambienti = []
    for nome, pre in ((PRE, True), (PROD, False)):
        percorso = CARTELLA / f"{nome}.db"
        percorso.unlink(missing_ok=True)
        if pulisci:
            continue
        engine = sa.create_engine(f"sqlite:///{percorso}")
        try:
            popola(engine, pre)
        finally:
            engine.dispose()
        ambienti.append({"nome": nome, "url": f"sqlite:///{percorso.as_posix()}"})
    return ambienti


def crea_database(dialetto: str, pulisci: bool) -> list[dict]:
    """PostgreSQL, MySQL, SQL Server: un database per ambiente."""
    base = url_amministrativo(dialetto)
    _controlla_che_ci_sia(base, dialetto)
    admin = sa.create_engine(base)
    try:
        _attendi(admin)
        ambienti = []
        for nome, pre in ((PRE, True), (PROD, False)):
            _esegui(admin, _drop_database(dialetto, nome), ignora=True)
            if pulisci:
                continue
            _esegui(admin, f"CREATE DATABASE {nome}")
            url = _url(base, database=nome)
            engine = sa.create_engine(url)
            try:
                popola(engine, pre)
            finally:
                engine.dispose()
            ambienti.append({"nome": nome, "url": url})
        return ambienti
    finally:
        admin.dispose()


def crea_oracle(pulisci: bool) -> list[dict]:
    """Oracle non ha i database: lo schema e' l'utente, e gli ambienti sono due utenti."""
    base = url_amministrativo("oracle")
    _controlla_che_ci_sia(base, "oracle")
    admin = sa.create_engine(base)
    try:
        _attendi(admin, tentativi=60)
        ambienti = []
        for nome, pre in ((PRE, True), (PROD, False)):
            _esegui(admin, f"DROP USER {nome} CASCADE", ignora=True)
            if pulisci:
                continue
            _esegui(admin, f'CREATE USER {nome} IDENTIFIED BY "{PASSWORD}"')
            _esegui(admin, f"GRANT {', '.join(PRIVILEGI_ORACLE)} TO {nome}")
            # Ci si connette come l'utente: il suo schema e' quello di
            # default, quindi non serve indicarlo a DiFFDB.
            url = _url(base, username=nome, password=PASSWORD)
            engine = sa.create_engine(url)
            try:
                popola(engine, pre)
            finally:
                engine.dispose()
            ambienti.append({"nome": nome, "url": url, "schema": nome.upper()})
        return ambienti
    finally:
        admin.dispose()


def _controlla_che_ci_sia(url: str, dialetto: str) -> None:
    if not _qualcuno_ascolta(url, dialetto):
        indirizzo = make_url(url)
        raise ConnectionError(
            f"nessuno risponde su {indirizzo.host}:"
            f"{indirizzo.port or PORTE[dialetto]}, il container non e' avviato")


def crea(dialetto: str, pulisci: bool) -> list[dict]:
    if dialetto == "sqlite":
        return crea_sqlite(pulisci)
    if dialetto == "oracle":
        return crea_oracle(pulisci)
    return crea_database(dialetto, pulisci)


# --- connessioni per l'applicazione ---------------------------------------

def connessioni(trovati: dict[str, list[dict]]) -> list[dict]:
    """Il contenuto di connections.json per gli ambienti creati.

    La password non ci finisce mai: al suo posto va il riferimento alla
    variabile d'ambiente, che e' la forma che DiFFDB chiede anche per le
    connessioni vere (vedi diffdb/urls.py).
    """
    voci = []
    for dialetto, ambienti in trovati.items():
        for ambiente in ambienti:
            url = ambiente["url"].replace(PASSWORD, "${" + VARIABILE_PASSWORD + "}")
            etichetta = "PRE" if ambiente["nome"] == PRE else "PROD"
            voci.append({
                "name": f"{dialetto} {etichetta}",
                "conn_string": url,
                "schema": ambiente.get("schema"),
            })
    return voci


def scrivi_connessioni(voci: list[dict]) -> Path:
    CARTELLA.mkdir(parents=True, exist_ok=True)
    percorso = CARTELLA / "connections.json"
    percorso.write_text(json.dumps(voci, indent=2, ensure_ascii=False) + "\n",
                        encoding="utf-8")
    return percorso


# --- riga di comando ------------------------------------------------------

def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dialetti", default=",".join(DIALETTI),
                        help=f"elenco separato da virgole fra {', '.join(DIALETTI)}")
    parser.add_argument("--pulisci", action="store_true",
                        help="elimina gli ambienti invece di crearli")
    argomenti = parser.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(message)s")

    scelti = [d.strip() for d in argomenti.dialetti.split(",") if d.strip()]
    sconosciuti = [d for d in scelti if d not in DIALETTI]
    if sconosciuti:
        parser.error(f"dialetti sconosciuti: {', '.join(sconosciuti)}")

    verbo = "Elimino" if argomenti.pulisci else "Preparo"
    trovati: dict[str, list[dict]] = {}
    saltati: list[str] = []
    for dialetto in scelti:
        print(f"{verbo} {dialetto}...")
        try:
            ambienti = crea(dialetto, argomenti.pulisci)
        except Exception as exc:
            # Un server spento e' il caso normale di chi ha avviato solo i
            # container che gli servono: si dice e si va avanti.
            saltati.append(f"{dialetto}: {_breve(exc)}")
            print(f"    saltato ({_breve(exc)})")
            continue
        if ambienti:
            trovati[dialetto] = ambienti
            print(f"    {PRE} e {PROD} pronti")

    if argomenti.pulisci:
        print("\nFatto: gli ambienti di prova non ci sono piu'.")
        return 0

    if not trovati:
        print("\nNessun dialetto raggiungibile. I server si avviano con:")
        print("    cd docker && docker compose up -d")
        return 1

    percorso = scrivi_connessioni(connessioni(trovati))
    print(f"\nConnessioni scritte in {percorso}")
    print("Per aprire l'applicazione su questi ambienti, senza toccare le tue:")
    print(f"    set {VARIABILE_PASSWORD}={PASSWORD}")
    print(f"    set DIFFDB_HOME={CARTELLA}")
    print("    python main.py")
    if saltati:
        print("\nSaltati: " + "; ".join(saltati))
    return 0


def _breve(exc: Exception) -> str:
    """La prima riga dell'errore: quelle dei driver sono lunghe dieci righe."""
    testo = str(exc).strip().splitlines()
    return (testo[0] if testo else exc.__class__.__name__)[:120]


if __name__ == "__main__":
    raise SystemExit(main())
