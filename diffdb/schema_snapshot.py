"""Fotografia della struttura di un database.

Riflette lo schema con SQLAlchemy e conserva gli oggetti Table riflessi: servono
a generare DDL reale (CREATE TABLE, CREATE INDEX, ADD CONSTRAINT) invece di
segnaposto. Sequenze e sinonimi si leggono dai cataloghi di sistema, perche'
SQLAlchemy non li espone in modo uniforme.
"""

import importlib.util
import logging
import re
import sys
from dataclasses import dataclass, field

from sqlalchemy import (
    CheckConstraint,
    MetaData,
    UniqueConstraint,
    create_engine,
    event,
    inspect,
    text,
)
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.exc import SQLAlchemyError
from sqlparse import lexer as sqllexer
from sqlparse import tokens as sqltokens

from diffdb.rules import NESSUNA, Regole
from diffdb.urls import expand  # noqa: F401  (ri-esportata: la usa anche diff_DB)

logger = logging.getLogger(__name__)

# pymssql (il driver usato per SQL Server) non implementa la lettura dei
# vincoli CHECK: Dialect.get_check_constraints() solleva NotImplementedError
# per l'intera gerarchia del dialetto MSSQL in SQLAlchemy 2.0. Non e' un
# problema di sintassi ne' di permessi, e' proprio assente — verificato
# leggendo il codice del dialetto prima di scrivere questa query, dopo che la
# CI aveva mostrato zero vincoli CHECK su un ambiente che ne aveva uno vero.
# PostgreSQL, MySQL e Oracle lo leggono gia' da soli via reflect().
MSSQL_CHECK_QUERY = (
    "SELECT t.name AS table_name, cc.name, cc.definition "
    "FROM sys.check_constraints cc "
    "JOIN sys.tables t ON cc.parent_object_id = t.object_id "
    "WHERE SCHEMA_NAME(t.schema_id) = COALESCE(:schema, SCHEMA_NAME())"
)

# Trigger: nessun dialetto li riflette via SQLAlchemy (l'Inspector non ha
# nemmeno un get_trigger_names). Dove il motore sa ricostruire il CREATE
# TRIGGER completo lo si usa (pg_get_triggerdef, DBMS_METADATA.GET_DDL,
# sys.sql_modules): il testo che ne esce e' gia' eseguibile com'e', come per
# le viste. MySQL non ha un equivalente: si ricostruisce con SHOW CREATE
# TRIGGER, un'interrogazione per trigger (vedi _fetch_mysql_triggers) — lo
# stesso compromesso gia' accettato per i CHECK su SQL Server.
#
# Su Oracle ci si ferma ai trigger su tabella (base_object_type = 'TABLE'):
# quelli su vista (INSTEAD OF) sono rari e restano fuori. Su PostgreSQL un
# nome di trigger e' unico per tabella, non per schema: due tabelle diverse
# possono avere un trigger con lo stesso nome, e qui si confondono nello
# stesso dizionario. Limite noto, non risolto: e' lo stesso compromesso della
# chiave per nome usato per viste, sequenze e sinonimi.
#
# La quarta colonna e' lo stato: un trigger disattivato c'e' ma non scatta, e
# due ambienti con lo stesso trigger - uno attivo e uno spento - si comportano
# in modo diverso. Ogni motore lo scrive a modo suo (vedi _stato_trigger);
# MySQL e SQLite non sanno disattivare un trigger e non hanno niente da dire,
# percio' tornano NULL e lo stato non si confronta.
TRIGGER_QUERIES = {
    "postgresql": (
        "SELECT t.tgname, c.relname, pg_get_triggerdef(t.oid), t.tgenabled "
        "FROM pg_trigger t "
        "JOIN pg_class c ON c.oid = t.tgrelid "
        "JOIN pg_namespace n ON n.oid = c.relnamespace "
        "WHERE NOT t.tgisinternal "
        "AND n.nspname = COALESCE(:schema, current_schema())"
    ),
    "oracle": (
        "SELECT trigger_name, table_name, "
        "DBMS_METADATA.GET_DDL('TRIGGER', trigger_name, owner), status "
        "FROM all_triggers WHERE owner = NVL(:schema, USER) AND base_object_type = 'TABLE'"
    ),
    "mssql": (
        "SELECT tr.name, OBJECT_NAME(tr.parent_id), sm.definition, tr.is_disabled "
        "FROM sys.triggers tr "
        "JOIN sys.sql_modules sm ON sm.object_id = tr.object_id "
        "WHERE tr.parent_class = 1 "  # 1 = trigger DML su tabella/vista, non su DB/server
        "AND OBJECT_SCHEMA_NAME(tr.parent_id) = COALESCE(:schema, SCHEMA_NAME())"
    ),
    "sqlite": ("SELECT name, tbl_name, sql, NULL FROM sqlite_master "
               "WHERE type = 'trigger'"),
}

# I due stati che si sanno anche riprodurre con un'istruzione: li usa la
# generazione dello script (vedi _DDL_STATO_TRIGGER in diff_DB).
ATTIVO = "attivo"
DISATTIVATO = "disattivato"

# Come ogni motore scrive lo stato di un trigger. Le etichette sono quelle che
# finiscono nel report, percio' sono parole e non codici.
STATO_TRIGGER = {
    "postgresql": {
        "O": ATTIVO,
        "D": DISATTIVATO,
        "R": "attivo solo in replica",
        "A": "attivo sempre, anche in replica",
    },
    "oracle": {"ENABLED": ATTIVO, "DISABLED": DISATTIVATO},
}


def _stato_trigger(dialetto: str, valore) -> str | None:
    """Lo stato in parole, o None se il motore non lo dice.

    None e' diverso da "attivo": vuol dire che non si sa, e uno stato che non
    si sa non va confrontato (vedi _compare_triggers). E' il caso di MySQL e
    SQLite, dove un trigger non si puo' disattivare, e degli snapshot salvati
    prima che lo stato venisse registrato.
    """
    if valore is None:
        return None
    if dialetto == "mssql":
        # is_disabled e' un bit: 0/1 o False/True a seconda del driver.
        return DISATTIVATO if valore else ATTIVO
    etichette = STATO_TRIGGER.get(dialetto, {})
    chiave = str(valore).strip().upper()
    # Uno stato che non conosciamo si mostra invece di essere zittito: al
    # massimo e' un falso allarme, mai il silenzio su una differenza vera.
    return etichette.get(chiave, f"stato non riconosciuto ({chiave})")

# Procedure e funzioni standalone (non i membri di un package Oracle, quelli
# restano fuori: sono un'altra categoria, con la propria identita' separata
# dal package che li contiene). Stesso principio dei trigger: si cattura il
# CREATE completo cosi' com'e' con il modo nativo di ogni motore.
#
# Su PostgreSQL una funzione puo' essere sovraccaricata (stesso nome, firma
# diversa): la terza colonna e' la lista degli argomenti nella forma che
# DROP FUNCTION/PROCEDURE si aspetta, non solo il nome. Sugli altri motori non
# esiste l'overload per le routine standalone, quindi non serve.
ROUTINE_QUERIES = {
    "postgresql": (
        "SELECT p.proname, "
        "CASE WHEN p.prokind = 'p' THEN 'procedure' ELSE 'function' END, "
        "pg_get_functiondef(p.oid), pg_get_function_identity_arguments(p.oid) "
        "FROM pg_proc p "
        "JOIN pg_namespace n ON n.oid = p.pronamespace "
        "WHERE p.prokind IN ('f', 'p') "
        "AND n.nspname = COALESCE(:schema, current_schema())"
    ),
    "oracle": (
        "SELECT object_name, LOWER(object_type), "
        "DBMS_METADATA.GET_DDL(object_type, object_name, owner) "
        "FROM all_procedures "
        "WHERE owner = NVL(:schema, USER) "
        "AND object_type IN ('PROCEDURE', 'FUNCTION') "
        "AND procedure_name IS NULL"  # NULL = la routine stessa, non un membro di un package
    ),
    "mssql": (
        "SELECT o.name, CASE WHEN o.type = 'P' THEN 'procedure' ELSE 'function' END, "
        "sm.definition "
        "FROM sys.sql_modules sm "
        "JOIN sys.objects o ON o.object_id = sm.object_id "
        "WHERE o.type IN ('P', 'FN', 'TF', 'IF') "
        "AND SCHEMA_NAME(o.schema_id) = COALESCE(:schema, SCHEMA_NAME())"
    ),
}

# I sinonimi esistono solo su Oracle e SQL Server.
SYNONYM_QUERIES = {
    "oracle": (
        "SELECT synonym_name, table_owner || '.' || table_name AS target "
        "FROM all_synonyms WHERE owner = NVL(:schema, USER)"
    ),
    "mssql": "SELECT name, base_object_name FROM sys.synonyms",
}

# Valori reali delle sequenze: senza questi si ricreerebbero tutte con START WITH 1.
SEQUENCE_QUERIES = {
    "postgresql": (
        "SELECT sequencename, start_value, increment_by, min_value, max_value, cycle "
        "FROM pg_sequences WHERE schemaname = COALESCE(:schema, current_schema())"
    ),
    "oracle": (
        "SELECT sequence_name, last_number, increment_by, min_value, max_value, "
        "CASE WHEN cycle_flag = 'Y' THEN 1 ELSE 0 END "
        "FROM all_sequences WHERE sequence_owner = NVL(:schema, USER)"
    ),
    "mssql": (
        "SELECT name, CAST(start_value AS BIGINT), CAST(increment AS BIGINT), "
        "CAST(minimum_value AS BIGINT), CAST(maximum_value AS BIGINT), "
        "CAST(is_cycling AS INT) FROM sys.sequences"
    ),
}


@dataclass
class SequenceSpec:
    """Una sequenza.

    `valori_letti` distingue i valori veri da quelli di comodo. Quando il
    catalogo non risponde si conoscono solo i nomi, e i valori restano quelli
    predefiniti qui sotto: confrontarli come se fossero veri faceva segnalare
    differenze che nessuno aveva verificato, o tacere su differenze che non si
    era in grado di vedere. Chi non ha letto i valori lo dichiara.
    """

    name: str
    start: int = 1
    increment: int = 1
    minvalue: int | None = None
    maxvalue: int | None = None
    cycle: bool = False
    valori_letti: bool = True

    def signature(self) -> str:
        """Tutto quello che si e' letto dal catalogo.

        MINVALUE e MAXVALUE c'erano gia' fra i dati raccolti ma restavano
        fuori dalla firma, percio' una sequenza con tetto 1000 e una con tetto
        9999999999 risultavano identiche.
        """
        return (f"START {self.start} INCREMENT {self.increment} "
                f"MINVALUE {_valore(self.minvalue)} "
                f"MAXVALUE {_valore(self.maxvalue)} "
                f"CYCLE {int(self.cycle)}")


def _valore(v: int | None) -> str:
    return "(non impostato)" if v is None else str(v)


@dataclass
class TriggerSpec:
    """Un trigger: la definizione e' gia' un CREATE TRIGGER completo ed
    eseguibile nel dialetto di provenienza. La tabella serve a parte perche'
    PostgreSQL la richiede nel DROP TRIGGER (`DROP TRIGGER nome ON tabella`),
    a differenza degli altri motori."""

    name: str
    table: str | None
    definition: str
    # Lo stato in parole ("attivo", "disattivato", ...), o None quando il
    # motore non lo espone: None vuol dire "non si sa", e non si confronta.
    stato: str | None = None


def routine_key(kind: str, name: str) -> str:
    """Chiave del dizionario delle routine: MySQL ammette una procedura e una
    funzione con lo stesso nome nello stesso schema (sono oggetti di tipo
    diverso), il solo nome non basterebbe a distinguerle."""
    return f"{kind}:{name}"


@dataclass
class RoutineSpec:
    """Una stored procedure o funzione standalone. Come per i trigger, la
    definizione e' gia' un CREATE completo ed eseguibile nel dialetto di
    provenienza. drop_args serve solo su PostgreSQL, dove una funzione puo'
    essere sovraccaricata e il DROP deve indicare quale firma."""

    name: str
    kind: str            # "procedure" | "function"
    definition: str
    drop_args: str = ""


@dataclass
class Snapshot:
    """Struttura di un ambiente in un dato momento."""

    env_name: str
    dialect: str
    schema: str | None = None
    dialect_impl: object = None  # engine.dialect: serve a compilare il DDL
    metadata: MetaData = field(default_factory=MetaData)
    views: dict[str, str] = field(default_factory=dict)        # nome -> definizione
    sequences: dict[str, SequenceSpec] = field(default_factory=dict)
    synonyms: dict[str, str] = field(default_factory=dict)     # nome -> oggetto puntato
    triggers: dict[str, TriggerSpec] = field(default_factory=dict)
    routines: dict[str, RoutineSpec] = field(default_factory=dict)  # routine_key(kind,nome)->spec
    regole: Regole = field(default_factory=Regole)
    # Falso solo per gli snapshot riletti da un file scritto prima che
    # azioni delle FK e dettagli degli indici venissero registrati:
    # quei dati non ci sono e non vanno confrontati (vedi diff_DB).
    attributi_vincoli_letti: bool = True
    # Falso dove i commenti non ci sono: SQLite non li ha, e gli snapshot
    # salvati prima non li registravano. Senza questo, confrontare un ambiente
    # commentato con uno che non sa dire i commenti darebbe "commento
    # cancellato" su ogni tabella (vedi commenti_confrontabili in diff_DB).
    commenti_letti: bool = True
    # Tabelle che non si sono riuscite a leggere, con il motivo: nome ->
    # errore. Non confonderle con le assenti, sono un buco nel confronto.
    tabelle_illeggibili: dict[str, str] = field(default_factory=dict)
    # L'ultimo risultato di `tables`, con gli ingressi da cui e' stato
    # ricavato: (quante tabelle nel metadata, le regole, il dizionario).
    # Vedi la proprieta' qui sotto per il perche'.
    _tabelle_filtrate: tuple | None = field(
        default=None, repr=False, compare=False)

    @property
    def tables(self) -> dict[str, object]:
        """Le sole tabelle che le regole includono.

        Il filtro va ripetuto qui e non solo prima della riflessione: SQLAlchemy
        riflette comunque le tabelle referenziate da una foreign key, anche se
        escluse. Averle nel metadata serve a compilare il DDL dei vincoli;
        confrontarle no.

        Il risultato si tiene da parte, e non e' un'ottimizzazione da manuale:
        era il 95% del tempo di confronto. Ogni accessorio qui sotto
        (`columns`, `indexes`, `primary_key`, ...) passa da `table()`, che
        passa da qui, percio' su 1500 tabelle questo dizionario veniva
        ricostruito 21.000 volte e `tabella_inclusa` chiamata 31,5 milioni di
        volte: 11,7 secondi su 12,3. Con il risultato tenuto da parte lo
        stesso confronto scende sotto il secondo.

        La chiave e' (quante tabelle, quali regole) e non un semplice "l'ho
        gia' fatto": il metadata si riempie durante la riflessione e le regole
        vengono assegnate dopo la costruzione quando lo snapshot arriva da un
        file, quindi il risultato va rifatto se cambia uno dei due. Le regole
        si confrontano per identita' tenendone un riferimento, non per `id()`,
        che dopo una deallocazione puo' essere riusato da un altro oggetto. Il
        metadata di uno snapshot cresce e non viene mai svuotato ne' ridotto,
        percio' il conteggio basta a riconoscerlo.
        """
        quante = len(self.metadata.tables)
        if self._tabelle_filtrate is not None:
            quante_prima, regole_prima, filtrate = self._tabelle_filtrate
            if quante_prima == quante and regole_prima is self.regole:
                return filtrate

        filtrate = {t.name: t for t in self.metadata.tables.values()
                    if self.regole.tabella_inclusa(t.name)}
        self._tabelle_filtrate = (quante, self.regole, filtrate)
        return filtrate

    def table(self, name: str):
        return self.tables.get(name)

    def columns(self, table_name: str) -> dict[str, object]:
        table = self.table(table_name)
        return {} if table is None else {c.name: c for c in table.columns}

    def table_comment(self, table_name: str) -> str:
        """Il commento della tabella, vuoto se non ce n'e'."""
        table = self.table(table_name)
        return "" if table is None else (table.comment or "").strip()

    def indexes(self, table_name: str) -> dict[str, object]:
        """Indici per firma (colonne + unicita'), non per nome: i nomi cambiano."""
        table = self.table(table_name)
        return {} if table is None else {index_signature(i): i for i in table.indexes}

    def foreign_keys(self, table_name: str) -> dict[str, object]:
        table = self.table(table_name)
        if table is None:
            return {}
        return {fk_signature(fk): fk for fk in table.foreign_key_constraints}

    def unique_constraints(self, table_name: str) -> dict[str, object]:
        table = self.table(table_name)
        if table is None:
            return {}
        return {
            unique_signature(c): c
            for c in table.constraints
            if isinstance(c, UniqueConstraint)
        }

    def check_constraints(self, table_name: str) -> dict[str, object]:
        """Vincoli CHECK, per condizione normalizzata (i nomi sono spesso
        autogenerati dal motore e cambiano da un ambiente all'altro).

        Su SQLite la riflessione e' inaffidabile anche con un solo vincolo: il
        testo esce con una parentesi di troppo, e con due vincoli SQLAlchemy ne
        fonde i nomi. Meglio dichiarare la categoria assente che confrontare un
        testo che il motore stesso ha già rovinato in lettura.
        """
        if self.dialect == "sqlite":
            return {}
        table = self.table(table_name)
        if table is None:
            return {}
        return {
            check_signature(c): c
            for c in table.constraints
            if isinstance(c, CheckConstraint)
        }

    def primary_key(self, table_name: str):
        table = self.table(table_name)
        if table is None:
            return ()
        return tuple(c.name for c in table.primary_key.columns)


def take_snapshot(env_name: str, engine: Engine, schema: str | None = None,
                  regole: Regole = NESSUNA) -> Snapshot:
    snapshot = Snapshot(
        env_name=env_name,
        dialect=engine.dialect.name,
        schema=schema,
        dialect_impl=engine.dialect,
        regole=regole,
        # SQLite non ha i commenti: chiederglieli non da' errore, da' sempre
        # None, e confrontare quel None con i commenti veri di un altro motore
        # inventerebbe una differenza per ogni tabella.
        commenti_letti=bool(getattr(engine.dialect, "supports_comments", False)),
    )

    inspector = inspect(engine)

    # Le tabelle si filtrano *prima* di rifletterle: su uno schema grande la
    # riflessione e' quasi tutto il tempo del confronto, e quella che non
    # guardiamo non ha senso leggerla.
    nomi = [n for n in inspector.get_table_names(schema=schema)
            if regole.tabella_inclusa(n)]
    if nomi:
        _rifletti(snapshot, engine, schema, nomi)

    if engine.dialect.name == "mssql":
        _fetch_mssql_check_constraints(engine, schema, snapshot.metadata)

    if regole.categoria_inclusa("views"):
        for view in inspector.get_view_names(schema=schema):
            if not regole.vista_inclusa(view):
                continue
            try:
                snapshot.views[view] = inspector.get_view_definition(view, schema=schema) or ""
            except (NotImplementedError, SQLAlchemyError) as exc:
                logger.warning("Definizione della vista '%s' non leggibile: %s", view, exc)
                snapshot.views[view] = ""

    if regole.categoria_inclusa("sequences"):
        snapshot.sequences = {
            nome: spec for nome, spec in _fetch_sequences(engine, schema, inspector).items()
            if regole.sequenza_inclusa(nome)}
    if regole.categoria_inclusa("synonyms"):
        snapshot.synonyms = {
            nome: bersaglio for nome, bersaglio in _fetch_synonyms(engine, schema).items()
            if regole.sinonimo_incluso(nome)}
    if regole.categoria_inclusa("triggers"):
        snapshot.triggers = _fetch_triggers(engine, schema)
    if regole.categoria_inclusa("routines"):
        snapshot.routines = _fetch_routines(engine, schema)

    logger.info(
        "Struttura di '%s' letta: %d tabelle, %d viste, %d sequenze, %d sinonimi, "
        "%d trigger, %d routine.",
        env_name, len(snapshot.tables), len(snapshot.views),
        len(snapshot.sequences), len(snapshot.synonyms), len(snapshot.triggers),
        len(snapshot.routines))
    return snapshot


def _rifletti(snapshot: Snapshot, engine: Engine, schema: str | None,
              nomi: list[str]) -> None:
    """Riflette le tabelle, e se una non si legge rinuncia solo a quella.

    La riflessione in blocco e' una sola istruzione: basta una tabella con un
    tipo che il dialetto non sa ricostruire, o su cui l'utente non ha i
    permessi, e saltava l'intera fotografia dell'ambiente - quindi tutto il
    confronto, anche sulle centinaia di tabelle sane. Si prova prima in blocco,
    che e' la strada veloce, e solo quando fallisce si riparte una tabella
    alla volta per isolare quelle che danno problemi.

    Le tabelle rimaste fuori non vengono dimenticate: finiscono in
    `tabelle_illeggibili` e il confronto le dichiara, perche' "non l'ho letta"
    e "non c'e'" sono due cose diverse e la seconda sarebbe una bugia.
    """
    try:
        snapshot.metadata.reflect(bind=engine, schema=schema, views=False, only=nomi)
        return
    except SQLAlchemyError as exc:
        logger.warning(
            "Lettura in blocco delle tabelle di '%s' non riuscita (%s): "
            "si riprova una tabella alla volta.", snapshot.env_name, exc)

    for nome in nomi:
        # reflect() salta da se' le tabelle gia' presenti nel metadata: quelle
        # che il tentativo in blocco aveva fatto in tempo a leggere non si
        # rileggono.
        try:
            snapshot.metadata.reflect(bind=engine, schema=schema, views=False,
                                      only=[nome])
        except SQLAlchemyError as exc:
            motivo = str(exc).strip().splitlines()[0]
            snapshot.tabelle_illeggibili[nome] = motivo
            logger.warning("Tabella '%s' di '%s' non leggibile: %s",
                           nome, snapshot.env_name, motivo)


@dataclass
class EsitoConnessione:
    """Cosa si e' visto collegandosi. Dati grezzi: il messaggio lo compone la GUI,
    che e' l'unica a sapere in che lingua parlare all'utente."""

    dialetto: str
    versione: str
    tabelle: int
    schema: str | None = None
    schema_trovato: bool | None = None   # None: non richiesto o non verificabile


def verifica_connessione(env_name: str, conn_str: str,
                         schema: str | None = None) -> EsitoConnessione:
    """Prova a collegarsi e riferisce cosa ha trovato.

    Guarda anche se lo schema indicato esiste davvero: sbagliarlo e' l'errore
    piu' comune, e senza questo controllo si manifesta molto piu' tardi come un
    confronto che non trova nessuna tabella.
    """
    engine = crea_engine(conn_str, env_name)
    try:
        with engine.connect() as conn:
            versione = ".".join(str(p) for p in (conn.dialect.server_version_info or ()))

        inspector = inspect(engine)
        schema_trovato = None
        if schema:
            try:
                schema_trovato = schema in inspector.get_schema_names()
            except (NotImplementedError, SQLAlchemyError) as exc:
                logger.debug("Elenco degli schemi non disponibile: %s", exc)

        return EsitoConnessione(
            dialetto=engine.dialect.name,
            versione=versione or "?",
            tabelle=len(inspector.get_table_names(schema=schema)),
            schema=schema,
            schema_trovato=schema_trovato,
        )
    finally:
        engine.dispose()


# Quanto aspettare che un host risponda. Senza, si eredita il timeout di sistema
# su TCP, che puo' essere di minuti: un host sbagliato blocca tutto e non c'e'
# modo di accorgersene.
SECONDI_CONNESSIONE = 15

# Il nome del parametro di timeout cambia da driver a driver.
TIMEOUT_PER_DRIVER = {
    "psycopg2": "connect_timeout",
    "pymysql": "connect_timeout",
    "mysqldb": "connect_timeout",
    "pymssql": "login_timeout",
    "oracledb": "tcp_connect_timeout",
    "cx_oracle": "tcp_connect_timeout",
}


def connect_args_per(url, secondi: int = SECONDI_CONNESSIONE) -> dict:
    """Argomenti di connessione per il driver di questo URL.

    Il nome del parametro di timeout cambia da driver a driver, e passarne uno
    che il driver non conosce e' un errore: quindi si sceglie, non si tenta.
    """
    parametro = TIMEOUT_PER_DRIVER.get(make_url(url).get_driver_name())
    return {parametro: secondi} if parametro and secondi else {}


# Il timeout di connessione non protegge da una query che si blocca *dopo*
# essersi connessa: uno schema enorme, un lock su una tabella di sistema, una
# scansione lenta. Serve un secondo timeout, per l'interrogazione — pensato
# per non far restare bloccata una pipeline che nessuno sta guardando, non per
# tagliare corto su uno schema legittimamente grande.
#
# Ogni motore lo espone in un modo diverso, e non sempre come sembra:
#
# - pymssql ha un vero timeout per chiamata come argomento di *connessione*
#   (in secondi) - verificato dal vivo su SQL Server.
# - oracledb ha lo stesso concetto, in millisecondi, ma come *proprieta' della
#   connessione* da impostare dopo essersi connessi, non come argomento di
#   connect(): passarlo a connect_args solleva TypeError. Sbagliato al primo
#   tentativo, corretto dopo che la CI l'ha mostrato su Oracle vero.
# - PostgreSQL e MySQL non hanno ne' l'uno ne' l'altro: e' una variabile di
#   sessione (SET statement_timeout / SET SESSION max_execution_time), da
#   impostare a ogni nuova connessione *fisica* - per questo si usa l'evento
#   "connect" di SQLAlchemy, non un'istruzione a mano dopo la connessione.
#
# SQLite resta fuori: non essendo in rete, una query che "si blocca" e' quasi
# sempre un file bloccato da un altro processo, un concetto diverso (e con un
# timeout diverso, sqlite3.connect(timeout=...)) da quello che si vuole qui.
SECONDI_QUERY = 60

QUERY_TIMEOUT_CONNECT_ARG = {
    "pymssql": ("timeout", 1),   # secondi, argomento di connect()
}

QUERY_TIMEOUT_ATTRIBUTO = {
    "oracledb": ("call_timeout", 1000),   # millisecondi, proprieta' post-connessione
}

QUERY_TIMEOUT_SESSION_SQL = {
    "psycopg2": "SET statement_timeout = {ms}",
    "pymysql": "SET SESSION max_execution_time = {ms}",
}


# Driver impacchettati con DiFFDB, uno per backend. Se l'utente scrive la
# stringa senza '+driver' (es. "oracle://..."), SQLAlchemy sceglierebbe il suo
# default - cx_oracle per Oracle, mysqldb per MySQL, pyodbc per SQL Server - che
# NON sono quelli distribuiti: il collegamento fallirebbe con "modulo mancante".
# Si mette allora il driver giusto al posto di quello assente.
DRIVER_IMPACCHETTATO = {
    "postgresql": "psycopg2",
    "mysql": "pymysql",
    "oracle": "oracledb",
    "mssql": "pymssql",
}

# Altri driver dello stesso backend con la stessa forma di URL: si possono
# rimpiazzare senza toccare il resto della stringa.
DRIVER_SINONIMI = {"cx_oracle": "oracledb", "mysqldb": "pymysql", "mysqlclient": "pymysql"}


def normalizza_driver(url):
    """Mette il driver impacchettato quando manca, o e' un sinonimo noto.

    Se l'utente ha scelto esplicitamente un driver che c'e' (o pyodbc, che ha
    una forma di URL diversa dalla pymssql), si rispetta la sua scelta.
    """
    backend = url.get_backend_name()
    impacchettato = DRIVER_IMPACCHETTATO.get(backend)
    if impacchettato is None:
        return url   # sqlite o backend non gestito: niente da normalizzare
    if "+" not in url.drivername:
        return url.set(drivername=f"{backend}+{impacchettato}")
    driver = url.drivername.split("+", 1)[1]
    if driver in DRIVER_SINONIMI:
        return url.set(drivername=f"{backend}+{DRIVER_SINONIMI[driver]}")
    return url


def controlla_driver_disponibile(url) -> None:
    """Spiega in chiaro un driver che non c'e', invece di lasciar arrivare
    all'utente il "No module named ..." di SQLAlchemy.

    Serve soprattutto su macOS, dove SQL Server non e' nel pacchetto: il wheel
    di pymssql spedisce OpenSSL x86_64 e rompeva gli altri driver (vedi
    DiFFDB.spec). Il controllo riguarda solo i driver che impacchettiamo noi:
    pyodbc, pysqlite e simili li installa l'utente e non ci riguardano.
    """
    driver = url.get_driver_name()
    if driver not in set(DRIVER_IMPACCHETTATO.values()):
        return
    if importlib.util.find_spec(driver) is not None:
        return

    if sys.platform == "darwin" and driver == "pymssql":
        raise RuntimeError(
            "SQL Server non e' disponibile nella versione macOS di DiFFDB, "
            "perche' il driver pymssql non funziona su questa piattaforma. "
            "Usa DiFFDB su Windows o Linux, oppure installalo con "
            "\"pip install 'diffdb[mssql]'\"."
        )
    raise RuntimeError(
        f"Il driver '{driver}' non e' disponibile in questa installazione di "
        f"DiFFDB. Installalo con \"pip install "
        f"'diffdb[{url.get_backend_name()}]'\" oppure usa un eseguibile che lo "
        "contenga."
    )


def crea_engine(conn_str: str, env_name: str | None = None,
                secondi: int = SECONDI_CONNESSIONE,
                secondi_query: int = SECONDI_QUERY):
    """Engine con timeout di connessione, di interrogazione, e controllo
    della connessione morta."""
    url = normalizza_driver(make_url(expand(conn_str, name=env_name)))
    controlla_driver_disponibile(url)
    driver = url.get_driver_name()
    connect_args = connect_args_per(url, secondi)

    if secondi_query and driver in QUERY_TIMEOUT_CONNECT_ARG:
        nome, unita = QUERY_TIMEOUT_CONNECT_ARG[driver]
        connect_args[nome] = secondi_query * unita

    # pool_pre_ping: una connessione chiusa dal server mentre era nel pool
    # verrebbe usata lo stesso, e fallirebbe con un errore incomprensibile.
    engine = create_engine(url, pool_pre_ping=True, connect_args=connect_args)

    if secondi_query and driver in QUERY_TIMEOUT_ATTRIBUTO:
        attributo, unita = QUERY_TIMEOUT_ATTRIBUTO[driver]
        valore = secondi_query * unita

        def _imposta_timeout_attributo(dbapi_connection, connection_record):
            # Una proprieta' Python sul wrapper del driver, non un comando SQL:
            # nessun round-trip al server, nessun commit da fare.
            setattr(dbapi_connection, attributo, valore)

        event.listen(engine, "connect", _imposta_timeout_attributo)

    comando_sessione = QUERY_TIMEOUT_SESSION_SQL.get(driver)
    if secondi_query and comando_sessione:
        istruzione = comando_sessione.format(ms=secondi_query * 1000)

        def _imposta_timeout_sessione(dbapi_connection, connection_record):
            cursore = dbapi_connection.cursor()
            try:
                cursore.execute(istruzione)
                # Senza commit il SET resta in una transazione implicita mai
                # confermata: il primo ROLLBACK che SQLAlchemy emette su
                # questa stessa connessione (al rientro nel pool, o
                # sull'autobegin del turno successivo) lo annulla in
                # silenzio, e il timeout smette di valere dalla seconda
                # query in poi. Verificato dal vivo: SHOW statement_timeout
                # tornava a 0 al secondo prestito della stessa connessione.
                dbapi_connection.commit()
            finally:
                cursore.close()

        event.listen(engine, "connect", _imposta_timeout_sessione)

    return engine


class Annullabile:
    """Tiene gli engine aperti per poterli chiudere da un altro thread.

    Non esiste un modo pulito di interrompere una riflessione in corso: quello
    che si puo' fare e' chiudere il pool, che chiude le connessioni sottostanti
    e fa fallire la query in attesa. Da li' in poi il thread esce da solo.
    """

    def __init__(self):
        self._engines = []
        self.annullato = False

    def registra(self, engine):
        self._engines.append(engine)
        if self.annullato:      # annullato mentre si apriva la connessione
            engine.dispose()

    def annulla(self):
        self.annullato = True
        for engine in list(self._engines):
            try:
                engine.dispose()
            except Exception as exc:          # pragma: no cover - dipende dal driver
                logger.debug("Chiusura dell'engine fallita: %s", exc)


def snapshot_connection(env_name: str, conn_str: str, schema: str | None = None,
                        regole: Regole = NESSUNA,
                        annullabile: Annullabile | None = None) -> Snapshot:
    """Fotografia di un ambiente a partire dalla sua connection string."""
    engine = crea_engine(conn_str, env_name)
    if annullabile is not None:
        annullabile.registra(engine)
    try:
        return take_snapshot(env_name, engine, schema, regole)
    finally:
        engine.dispose()


def _fetch_mssql_check_constraints(engine: Engine, schema: str | None, metadata: MetaData) -> None:
    """Aggiunge i vincoli CHECK alle tabelle gia' riflesse.

    Modifica `metadata` sul posto: aggiunge un CheckConstraint vero a ogni
    Table che SQLAlchemy ha gia' costruito, cosi' tutto il resto del codice
    (confronto, generazione del DDL, annullamento, round-trip su file) continua
    a funzionare senza saperlo — vede lo stesso genere di oggetto che ottiene
    da PostgreSQL, MySQL e Oracle via reflect() diretto.
    """
    try:
        with engine.connect() as conn:
            righe = conn.execute(text(MSSQL_CHECK_QUERY), {"schema": schema})
            for nome_tabella, nome_vincolo, definizione in righe:
                chiave = f"{schema}.{nome_tabella}" if schema else nome_tabella
                tabella = metadata.tables.get(chiave)
                if tabella is None:
                    continue   # tabella esclusa dalle regole, o non filtrata
                tabella.append_constraint(CheckConstraint(definizione, name=nome_vincolo))
    except SQLAlchemyError as exc:
        logger.warning("Lettura dei vincoli CHECK di SQL Server fallita: %s", exc)


def _fetch_sequences(engine, schema, inspector) -> dict[str, SequenceSpec]:
    """Sequenze con i valori reali; se il catalogo non risponde, almeno i nomi."""
    query = SEQUENCE_QUERIES.get(engine.dialect.name)
    if query:
        try:
            with engine.connect() as conn:
                rows = conn.execute(text(query), {"schema": schema})
                return {
                    row[0]: SequenceSpec(
                        name=row[0],
                        start=int(row[1] or 1),
                        increment=int(row[2] or 1),
                        minvalue=None if row[3] is None else int(row[3]),
                        maxvalue=None if row[4] is None else int(row[4]),
                        cycle=bool(row[5]),
                    )
                    for row in rows
                }
        except SQLAlchemyError as exc:
            logger.warning("Lettura dei valori delle sequenze fallita: %s", exc)

    try:
        # Solo i nomi: i valori non si sono letti e non vanno spacciati per veri.
        return {n: SequenceSpec(name=n, valori_letti=False)
                for n in inspector.get_sequence_names(schema=schema)}
    except (NotImplementedError, SQLAlchemyError) as exc:
        logger.info("Sequenze non supportate su %s: %s", engine.dialect.name, exc)
        return {}


def _fetch_synonyms(engine: Engine, schema: str | None) -> dict[str, str]:
    query = SYNONYM_QUERIES.get(engine.dialect.name)
    if query is None:
        return {}

    try:
        with engine.connect() as conn:
            params = {"schema": schema} if ":schema" in query else {}
            return {row[0]: row[1] for row in conn.execute(text(query), params)}
    except SQLAlchemyError as exc:
        logger.warning("Lettura dei sinonimi fallita: %s", exc)
        return {}


def _leggi_clob(valore) -> str:
    """DBMS_METADATA.GET_DDL torna un CLOB: a seconda della dimensione e della
    configurazione del driver puo' arrivare come str o come oggetto LOB da
    leggere esplicitamente. Non verificabile in locale (nessuna istanza
    Oracle): gestisce entrambi i casi invece di assumere quale capiti."""
    return valore.read() if hasattr(valore, "read") else (valore or "")


def _fetch_triggers(engine: Engine, schema: str | None) -> dict[str, TriggerSpec]:
    """Trigger completi. Il testo catturato e' gia' un CREATE TRIGGER
    eseguibile nel dialetto di provenienza: la generazione dello script lo
    riusa com'e', come per le viste."""
    dialetto = engine.dialect.name
    if dialetto == "mysql":
        return _fetch_mysql_triggers(engine, schema)

    query = TRIGGER_QUERIES.get(dialetto)
    if query is None:
        return {}

    try:
        with engine.connect() as conn:
            if dialetto == "oracle":
                _disattiva_schema_in_ddl(conn)
            params = {"schema": schema} if ":schema" in query else {}
            righe = conn.execute(text(query), params).fetchall()
    except SQLAlchemyError as exc:
        logger.warning("Lettura dei trigger fallita: %s", exc)
        return {}

    return {
        nome: TriggerSpec(name=nome, table=tabella,
                          definition=_leggi_clob(definizione),
                          stato=_stato_trigger(dialetto, stato))
        for nome, tabella, definizione, stato in righe
    }


def _disattiva_schema_in_ddl(conn) -> None:
    """DBMS_METADATA.GET_DDL per default qualifica ogni nome con lo schema di
    provenienza: comodo per un dump a se stante, sbagliato qui, dove il DDL
    catturato deve poter essere eseguito su un ambiente con un nome di schema
    diverso — che e' proprio il motivo per cui lo si sta confrontando. Vale
    per la sessione corrente: va rifatto a ogni nuova connessione, non e' una
    preferenza salvata sull'account. Non verificabile in locale (nessuna
    istanza Oracle): comportamento documentato di DBMS_METADATA, non assunto."""
    conn.exec_driver_sql(
        "BEGIN DBMS_METADATA.SET_TRANSFORM_PARAM("
        "DBMS_METADATA.SESSION_TRANSFORM, 'EMIT_SCHEMA', FALSE); END;")


def _fetch_mysql_triggers(engine: Engine, schema: str | None) -> dict[str, TriggerSpec]:
    """MySQL non ha un equivalente di pg_get_triggerdef: SHOW CREATE TRIGGER
    da' il testo completo, ma un'interrogazione per trigger, non una sola per
    tutto lo schema (lo stesso compromesso gia' accettato per i CHECK di SQL
    Server).

    Lo stato resta None: su MySQL un trigger non si puo' disattivare, quindi
    non c'e' nessuno stato da leggere ne' da confrontare."""
    quote = engine.dialect.identifier_preparer.quote
    try:
        with engine.connect() as conn:
            nomi = conn.execute(text(
                "SELECT trigger_name, event_object_table FROM information_schema.triggers "
                "WHERE trigger_schema = COALESCE(:schema, DATABASE())"
            ), {"schema": schema}).fetchall()

            triggers = {}
            for nome, tabella in nomi:
                # SHOW CREATE non accetta parametri bind: il nome viene dal
                # catalogo del motore stesso, ma si quota comunque per correttezza.
                riga = conn.execute(text(f"SHOW CREATE TRIGGER {quote(nome)}")).fetchone()
                triggers[nome] = TriggerSpec(name=nome, table=tabella, definition=riga[2])
            return triggers
    except SQLAlchemyError as exc:
        logger.warning("Lettura dei trigger fallita: %s", exc)
        return {}


def _fetch_routines(engine: Engine, schema: str | None) -> dict[str, RoutineSpec]:
    """Procedure e funzioni complete. Come per i trigger, il testo catturato
    e' gia' un CREATE eseguibile nel dialetto di provenienza."""
    dialetto = engine.dialect.name
    if dialetto == "mysql":
        return _fetch_mysql_routines(engine, schema)

    query = ROUTINE_QUERIES.get(dialetto)
    if query is None:
        return {}

    try:
        with engine.connect() as conn:
            if dialetto == "oracle":
                _disattiva_schema_in_ddl(conn)
            params = {"schema": schema} if ":schema" in query else {}
            righe = conn.execute(text(query), params).fetchall()
    except SQLAlchemyError as exc:
        logger.warning("Lettura delle routine fallita: %s", exc)
        return {}

    routines = {}
    for riga in righe:
        nome, kind, definizione = riga[0], riga[1], riga[2]
        drop_args = riga[3] if len(riga) > 3 else ""
        routines[routine_key(kind, nome)] = RoutineSpec(
            name=nome, kind=kind, definition=_leggi_clob(definizione), drop_args=drop_args or "")
    return routines


def _fetch_mysql_routines(engine: Engine, schema: str | None) -> dict[str, RoutineSpec]:
    """MySQL non ha un equivalente di pg_get_functiondef: SHOW CREATE
    PROCEDURE/FUNCTION da' il testo completo, ma un'interrogazione per
    routine, non una sola per tutto lo schema."""
    quote = engine.dialect.identifier_preparer.quote
    try:
        with engine.connect() as conn:
            nomi = conn.execute(text(
                "SELECT routine_name, LOWER(routine_type) FROM information_schema.routines "
                "WHERE routine_schema = COALESCE(:schema, DATABASE())"
            ), {"schema": schema}).fetchall()

            routines = {}
            for nome, kind in nomi:
                comando = "PROCEDURE" if kind == "procedure" else "FUNCTION"
                # SHOW CREATE non accetta parametri bind: il nome viene dal
                # catalogo del motore stesso, ma si quota comunque per correttezza.
                riga = conn.execute(text(f"SHOW CREATE {comando} {quote(nome)}")).fetchone()
                routines[routine_key(kind, nome)] = RoutineSpec(
                    name=nome, kind=kind, definition=riga[2])
            return routines
    except SQLAlchemyError as exc:
        logger.warning("Lettura delle routine fallita: %s", exc)
        return {}


def type_signature(column, dialect_impl=None) -> str:
    """Firma del tipo, confrontabile fra ambienti (VARCHAR(50), INTEGER, ...).

    Con `dialect_impl` la firma e' quella che quel dialetto scrive davvero.
    Serve perche' `str()` perde i parametri dei tipi che appartengono a un
    dialetto: su Oracle `NUMBER(10,2)` e `NUMBER(38,0)` danno entrambi
    `NUMBER`, e una colonna numerica allargata non risultava diversa. Lo
    stesso su MySQL con le etichette di `ENUM` e con `UNSIGNED`, e sui tipi
    temporali con la precisione dei secondi dei tre motori. I tipi generici
    (`VARCHAR`, `CHAR`, `NUMERIC`) non ne soffrivano: `str()` li rende per
    intero.

    Senza dialetto resta la forma generica. E' il caso di due ambienti con
    dialetti diversi, dove le due forme native non sarebbero confrontabili
    (`VARCHAR(50)` contro `VARCHAR2(50 CHAR)`): meglio la forma generica, che
    almeno combacia, che una differenza inventata su ogni colonna.
    """
    reso = None
    if dialect_impl is not None:
        try:
            reso = column.type.compile(dialect=dialect_impl)
        except Exception:   # tipo che quel dialetto non sa rendere
            reso = None
    if reso is None:
        reso = str(column.type)
    return _maiuscolo_fuori_dalle_stringhe(reso)


def _maiuscolo_fuori_dalle_stringhe(reso: str) -> str:
    """Maiuscolo sul tipo, ma non su quello che sta fra apici.

    Il maiuscolo serve a non far dipendere il confronto da come il dialetto
    scrive `varchar`. Applicarlo a tutto nasconderebbe invece una differenza
    vera: le etichette di un `ENUM` o di un `SET` di MySQL stanno fra apici e
    contano, percio' `ENUM('a')` e `ENUM('A')` sono due tipi diversi. E' lo
    stesso motivo per cui `normalize_sql` lascia intatte le stringhe.
    """
    if "'" not in reso:
        return reso.upper()
    fuori: list[str] = []
    dentro = False
    for pezzo in reso.split("'"):
        fuori.append(pezzo if dentro else pezzo.upper())
        dentro = not dentro
    return "'".join(fuori)


def index_signature(index) -> str:
    """Identita' dell'indice: colonne e unicita'.

    Deliberatamente non comprende ordinamento e condizione, che pure sono
    differenze vere: la firma e' anche la chiave con cui gli script ritrovano
    l'oggetto da ricreare (vedi `diff_DB`), e arricchirla trasformerebbe un
    attributo cambiato in "indice assente qui e presente la'". Quegli
    attributi li confronta `index_attributes` sugli indici che combaciano,
    come si fa per il tipo di una colonna.
    """
    columns = ",".join(c.name for c in index.columns)
    return f"{'UNIQUE ' if index.unique else ''}({columns})"


def fk_signature(fk) -> str:
    """Identifica una FK dalle colonne, non dal nome: i nomi autogenerati cambiano.

    Le azioni referenziali non stanno qui per lo stesso motivo spiegato in
    `index_signature`: le confronta `fk_attributes`.
    """
    columns = ",".join(c.name for c in fk.columns)
    targets = ",".join(e.target_fullname for e in fk.elements)
    return f"({columns}) -> ({targets})"


def fk_attributes(fk) -> str:
    """Le azioni referenziali, che l'identita' della FK non comprende.

    `ON DELETE CASCADE` contro `ON DELETE RESTRICT` e' una differenza di
    comportamento vera e non veniva segnalata affatto. Non tutti i motori le
    riflettono - su SQLite restano sempre vuote - ma fra due ambienti dello
    stesso motore la riflessione si comporta allo stesso modo, che e' il caso
    per cui il confronto e' pensato.
    """
    pezzi = []
    for azione, valore in (("ON DELETE", fk.ondelete), ("ON UPDATE", fk.onupdate)):
        if valore:
            pezzi.append(f"{azione} {str(valore).upper()}")
    return " ".join(pezzi) or "(nessuna azione)"


def index_attributes(index) -> str:
    """Ordinamento delle colonne e condizione di un indice parziale.

    Due cose che non entravano nel confronto: un indice `(a DESC)` risultava
    identico a `(a)`, e un indice parziale `WHERE stato = 'x'` identico a uno
    pieno sulle stesse colonne. SQLAlchemy porta l'ordinamento dentro
    `expressions`, avvolgendo la colonna in `desc()`, e la condizione fra le
    opzioni del dialetto.
    """
    # Su uno snapshot riletto da file le espressioni non conservano
    # l'ordinamento: la stringa gia' calcolata al salvataggio vale di piu'.
    gia_pronta = getattr(index, "info", {}).get("attributi")
    if gia_pronta is not None:
        return gia_pronta

    pezzi = [_testo_espressione_indice(e) for e in index.expressions]
    dove = _condizione_indice(index)
    if dove:
        pezzi.append(f"WHERE {dove}")
    return ", ".join(pezzi)


def _testo_espressione_indice(espressione) -> str:
    """"tabella.col DESC" -> "col DESC": il nome della tabella e' gia' noto."""
    testo = str(espressione)
    nome = getattr(espressione, "name", None)
    if nome and testo.endswith(nome):
        return nome
    return _WS.sub(" ", testo.split(".", 1)[-1] if "." in testo else testo).strip()


def _condizione_indice(index) -> str:
    """La condizione di un indice parziale, con qualunque dialetto l'abbia messa."""
    for opzioni in getattr(index, "dialect_options", {}).values():
        try:
            dove = opzioni["where"]
        except (KeyError, TypeError):
            continue
        if dove is not None:
            return _WS.sub(" ", str(dove)).strip()
    return ""


def unique_signature(constraint) -> str:
    return "(" + ",".join(c.name for c in constraint.columns) + ")"


_WS = re.compile(r"\s+")

# Dopo questi token non va lo spazio, e prima di questi non va: cosi' due
# formattatori che scrivono "f(a, b)" e "f( a , b )" danno la stessa stringa.
_SENZA_SPAZIO_PRIMA = {",", ")", ";", "."}
_SENZA_SPAZIO_DOPO = {"(", "."}

_SEGNI = {"+", "-"}

# Un numero e nient'altro: serve a non togliere gli apici attorno a '0', che
# e' un testo e non il numero 0 (vedi normalize_sql).
_SOLO_NUMERO = re.compile(r"[-+]?\d+(?:\.\d+)?\Z")

_LEXER = sqllexer.Lexer.get_default_instance()


def _token_significativi(sql: str) -> list[str]:
    """I token dell'istruzione, senza commenti ne' spaziatura.

    Stringhe e identificatori quotati tornano tali e quali: metterli in
    minuscolo nasconderebbe differenze vere, perche' 'Mario' e 'mario' sono
    due default diversi e "Col" e "col" due colonne diverse.

    Si usa il lexer e non `sqlparse.parse()` perche' `parse()` raggruppa i
    token in un albero, e il raggruppamento ha un limite anti-DoS: oltre
    10000 token solleva SQLParseError, e una sola vista grande - bastano 700
    colonne - faceva fallire l'intero confronto. Dell'albero qui non si usa
    niente: servono i token appiattiti, che il lexer da' direttamente, senza
    limite e piu' in fretta.
    """
    pezzi: list[str] = []
    for ttype, valore in _LEXER.get_tokens(sql):
        if ttype in sqltokens.Whitespace or ttype in sqltokens.Comment:
            continue
        if (ttype in sqltokens.Literal.String
                or ttype in sqltokens.Name.Quoted):
            pezzi.append(valore)
        elif ttype in sqltokens.Number and valore[:1] in _SEGNI:
            # Il lexer legge "-1" come un numero solo e "- 1" come due token:
            # senza questa separazione la stessa espressione scritta nei due
            # modi risultava diversa, e "saldo-1" diverso da "saldo - 1".
            # Separando sempre il segno, i due modi danno la stessa lista.
            pezzi.append(valore[0])
            pezzi.append(valore[1:].lower())   # 1E5 e 1e5 sono lo stesso numero
        else:
            pezzi.append(valore.lower())
    return pezzi


def _chiude_un_valore(pezzo: str | None) -> bool:
    """Vero se dopo questo pezzo un segno e' un'operazione e non il segno di
    un numero: dopo "saldo" o ")" il "-" sottrae, dopo "=" o "(" no."""
    if not pezzo:
        return False
    return pezzo == ")" or pezzo[-1].isalnum() or pezzo[-1] in "_'\"`]"


def _ricompone(pezzi: list[str]) -> str:
    """Rimette insieme i token con una spaziatura unica e prevedibile."""
    fuori: list[str] = []
    precedente: str | None = None
    segno_unario = False
    for pezzo in pezzi:
        if precedente is not None and not (pezzo in _SENZA_SPAZIO_PRIMA
                                           or precedente in _SENZA_SPAZIO_DOPO
                                           or segno_unario):
            fuori.append(" ")
        # Solo estetica: il confronto e' comunque coerente perche' la lista dei
        # token lo e' gia'. Serve a non mostrare "- 1" nel report.
        segno_unario = pezzo in _SEGNI and not _chiude_un_valore(precedente)
        fuori.append(pezzo)
        precedente = pezzo
    return "".join(fuori)


def _parentesi_esterne_combaciano(testo: str) -> bool:
    """Vero se la parentesi iniziale si chiude proprio all'ultimo carattere.

    Serve a non trasformare "(a) or (b)" in "a) or (b", che e' quello che
    faceva il controllo precedente, fatto sui soli caratteri agli estremi.
    """
    if len(testo) < 2 or testo[0] != "(" or testo[-1] != ")":
        return False
    livello = 0
    for posizione, carattere in enumerate(testo):
        if carattere == "(":
            livello += 1
        elif carattere == ")":
            livello -= 1
            if livello == 0:
                return posizione == len(testo) - 1
    return False


def normalize_sql(sql) -> str:
    """Normalizza per il confronto, lavorando sui token e non sul testo.

    I database e gli editor riformattano viste, default e check a modo loro:
    indentazione, maiuscole delle parole chiave, spazi attorno a virgole e
    operatori, commenti. Confrontare il testo grezzo darebbe falsi positivi.

    Quello che NON si normalizza e' il contenuto delle stringhe e degli
    identificatori quotati: la versione precedente minuscolizzava tutto,
    percio' un default 'Mario' e un default 'mario' risultavano uguali e la
    differenza spariva dal confronto. Nascondere una differenza vera e' un
    danno peggiore di un falso allarme.
    """
    sql = str(sql) if sql is not None else ""
    if not sql.strip():
        return ""

    try:
        normalizzato = _ricompone(_token_significativi(sql)).strip()
    except Exception:
        # Un'istruzione sola non deve poter far fallire tutto il confronto:
        # e' quello che accadeva quando sqlparse sollevava SQLParseError su
        # una vista grande. Si ripiega sulla normalizzazione della sola
        # spaziatura, che non minuscolizza niente e quindi al massimo
        # produce un falso allarme, mai il silenzio su una differenza vera.
        logger.warning("Normalizzazione SQL non riuscita, confronto la "
                       "spaziatura: %s", sql[:80])
        normalizzato = _WS.sub(" ", sql).strip()
    while normalizzato.endswith(";"):
        normalizzato = normalizzato[:-1].strip()

    # SQL Server conserva i default fra parentesi, a volte doppie, e le
    # stringhe fra apici: si togliono solo quando avvolgono davvero tutto.
    while True:
        if _parentesi_esterne_combaciano(normalizzato):
            interno = normalizzato[1:-1].strip()
            if not interno:
                break
            normalizzato = interno
            continue
        if (len(normalizzato) >= 2 and normalizzato[0] == "'"
                and normalizzato[-1] == "'" and "'" not in normalizzato[1:-1]):
            interno = normalizzato[1:-1].strip()
            if not interno:
                break
            # Gli apici attorno a un numero NON si toglievano a caso: cosi' il
            # default '0' di una colonna di testo risultava uguale al default
            # numerico 0, e la differenza spariva dal confronto. Attorno a un
            # numero gli apici sono l'unica cosa che distingue i due casi,
            # quindi restano.
            if _SOLO_NUMERO.match(interno):
                break
            normalizzato = interno
            continue
        break

    return normalizzato


def check_signature(constraint) -> str:
    """La condizione normalizzata, non il nome: i nomi dei CHECK sono spesso
    autogenerati dal motore (es. 'clienti_saldo_check' su PostgreSQL) e
    cambiano da un ambiente all'altro anche quando il vincolo e' lo stesso."""
    return normalize_sql(getattr(constraint, "sqltext", constraint))
