"""Il modello dell'albero dei risultati: i dati, senza la vista.

Prima il tab dei risultati teneva le differenze dentro QTreeWidgetItem, cioe'
dentro la vista. Funzionava, ma ogni cosa nuova costava caro: raggruppare per
tabella voleva dire ricostruire gli item, filtrare voleva dire nasconderli uno
per uno, ordinare non si poteva fare senza perdere le spunte, e contare i
selezionati obbligava a ripercorrere tutto l'albero (vedi 1.5.1, dove quel
conteggio congelava la finestra per minuti).

Qui le differenze stanno in un albero di `Nodo`, oggetti Python leggeri, e la
vista e' solo una finestra che ci si affaccia. Le tre operazioni che prima
erano lineari o quadratiche diventano:

- quante sono spuntate: un contatore, `radice.spuntati` (prima: una scansione
  completa a ogni cambiamento);
- filtrare: una passata sola che ricalcola i figli visibili (prima: una
  chiamata a `setHidden` per riga, piu' il ridisegno che Qt ne fa derivare);
- spuntare un gruppo: una passata sulle sue foglie visibili, con i contatori
  dei genitori corretti per differenza.

Tre livelli, non piu' due:

    sezione  →  oggetto  →  differenze

L'oggetto in mezzo e' la tabella (o la vista, la procedura...) e c'e' solo
quando raggruppa qualcosa: un oggetto con una differenza sola non si merita
una riga da aprire, e la sua differenza sta direttamente sotto la sezione.
Era questo il punto della segnalazione da cui e' partita la 1.6.0: su un
confronto grande si scorreva per minuti perche' quattromila righe erano
tutte allo stesso livello, mentre erano le colonne di duecento tabelle.
"""

import logging
from dataclasses import dataclass, field

from diffdb.diff_DB import MISSING
from diffdb.qt import Qt, QtCore, QtGui, Signal

logger = logging.getLogger(__name__)

# Le colonne dell'albero per nome. Quando "Tipo" e' stata inserita in mezzo,
# gli indici scritti a mano altrove (la ricerca leggeva la 4) hanno smesso di
# puntare alla colonna giusta senza dare errore: con i nomi non succede.
COL_OGGETTO = 0
COL_TIPO = 1
COL_DIFFERENZA = 2
COL_PRESENTE = 3
COL_MANCA = 4
COL_DETTAGLIO = 5
QUANTE_COLONNE = 6

# Il ruolo con cui si recupera la Difference da un indice del modello.
DIFF_ROLE = Qt.ItemDataRole.UserRole
# Il Nodo, per chi deve sapere se e' una sezione, un gruppo o una differenza.
NODO_ROLE = Qt.ItemDataRole.UserRole + 1

# Il colore non basta: chi non distingue verde e arancio vedrebbe tre righe
# identiche. Ogni direzione porta anche un simbolo, spiegato dalla legenda.
SIMBOLO_MANCA_NEL_PRIMO = "←"
SIMBOLO_MANCA_NEL_SECONDO = "→"
SIMBOLO_DIVERSO = "≠"

DIREZIONI = (SIMBOLO_MANCA_NEL_PRIMO, SIMBOLO_MANCA_NEL_SECONDO, SIMBOLO_DIVERSO)

# Sotto questo numero di differenze si apre tutto, com'era prima della 1.6.0:
# su poche righe il raggruppamento aiuta poco e chiudere i gruppi sarebbe solo
# un clic in piu'. Sopra, i gruppi partono chiusi e si vede l'elenco degli
# oggetti toccati invece di migliaia di righe.
SOGLIA_APRI_TUTTO = 200

# Un oggetto con meno differenze di queste non diventa un gruppo: la riga da
# aprire costerebbe piu' di quanto risparmia.
MINIME_PER_GRUPPO = 2

# L'indice della radice, cioe' "nessun genitore". Qt lo passa come
# QModelIndex() vuoto; tenerne uno solo evita di costruirne uno a ogni
# chiamata (rowCount e index ne ricevono decine di migliaia).
INDICE_RADICE = QtCore.QModelIndex()

# I livelli: 1 sezione, 2 gruppo (o differenza non raggruppata), 3 differenza
# dentro un gruppo.
LIVELLO_FOGLIA_RAGGRUPPATA = 3


def etichetta_sezione(chiave: str) -> str:
    """Nome leggibile di una categoria, nella lingua dell'interfaccia.

    Il contesto di traduzione e' scritto a mano ("ResultsTab") invece di
    arrivare da self.tr(): queste stringhe vivevano nel tab, e tenere il
    contesto di prima vuol dire non buttare via le traduzioni esistenti.
    Le stringhe restano letterali dentro la chiamata perche' lupdate legge il
    sorgente: da translate(ctx, variabile) non estrae niente.
    """
    tradotte = {
        "tables": QtCore.QCoreApplication.translate("ResultsTab", "Tabelle e colonne"),
        "constraints": QtCore.QCoreApplication.translate("ResultsTab", "Indici, chiavi e vincoli"),
        "views": QtCore.QCoreApplication.translate("ResultsTab", "Viste"),
        "sequences": QtCore.QCoreApplication.translate("ResultsTab", "Sequenze"),
        "synonyms": QtCore.QCoreApplication.translate("ResultsTab", "Sinonimi"),
        "triggers": QtCore.QCoreApplication.translate("ResultsTab", "Trigger"),
        "routines": QtCore.QCoreApplication.translate("ResultsTab", "Procedure e funzioni"),
    }
    return tradotte.get(chiave, chiave)


def etichetta_tipo(kind: str) -> str:
    """Che cosa e' l'oggetto della differenza, in parole.

    Dentro "Indici, chiavi e vincoli" finiscono insieme indici, chiavi
    primarie, chiavi esterne, vincoli di unicita' e CHECK: senza questa
    colonna si leggeva il nome della tabella e la direzione, ma non si
    capiva di quale dei cinque si stesse parlando.
    """
    tradotti = {
        "table": QtCore.QCoreApplication.translate("ResultsTab", "Tabella"),
        "column": QtCore.QCoreApplication.translate("ResultsTab", "Colonna"),
        "index": QtCore.QCoreApplication.translate("ResultsTab", "Indice"),
        "primary_key": QtCore.QCoreApplication.translate("ResultsTab", "Chiave primaria"),
        "foreign_key": QtCore.QCoreApplication.translate("ResultsTab", "Chiave esterna"),
        "unique": QtCore.QCoreApplication.translate("ResultsTab", "Vincolo di unicita'"),
        "check": QtCore.QCoreApplication.translate("ResultsTab", "Vincolo CHECK"),
        "view": QtCore.QCoreApplication.translate("ResultsTab", "Vista"),
        "sequence": QtCore.QCoreApplication.translate("ResultsTab", "Sequenza"),
        "synonym": QtCore.QCoreApplication.translate("ResultsTab", "Sinonimo"),
        "trigger": QtCore.QCoreApplication.translate("ResultsTab", "Trigger"),
        "procedure": QtCore.QCoreApplication.translate("ResultsTab", "Procedura"),
        "function": QtCore.QCoreApplication.translate("ResultsTab", "Funzione"),
    }
    return tradotti.get(kind, kind)


def simbolo_di(d, nome_primo: str) -> str:
    """Il verso della differenza, in un carattere.

    Serve a chi non distingue i colori, e a chiunque scorra un albero lungo:
    una freccia si riconosce piu' in fretta di una sfumatura.
    """
    if d.change == MISSING:
        # "manca nel primo ambiente" = presente solo nel secondo, e viceversa.
        if d.missing_in == nome_primo:
            return SIMBOLO_MANCA_NEL_PRIMO
        return SIMBOLO_MANCA_NEL_SECONDO
    return SIMBOLO_DIVERSO


class Nodo:
    """Una riga dell'albero: una sezione, un oggetto, o una differenza.

    `__slots__` non e' decorazione: su un confronto da centomila differenze
    questi oggetti sono centomila piu' i gruppi, e senza slots ognuno si
    porterebbe dietro il suo dizionario.

    I contatori meritano una spiegazione. `visibili` e `spuntati` contano le
    *foglie* sotto questo nodo che il filtro mostra, e quante di quelle sono
    spuntate. Si tengono aggiornati per differenza, cosi' il numero sul
    pulsante di export non costa una scansione e lo stato di una sezione
    (tutta, niente, in parte) si legge senza guardare i figli.
    """

    __slots__ = ("diff", "etichetta", "figli", "figli_visibili", "livello", "padre",
                 "riga", "simbolo", "spuntata", "spuntati", "visibile", "visibili")

    def __init__(self, etichetta: str = "", diff=None, padre=None, simbolo: str = ""):
        self.etichetta = etichetta
        self.diff = diff
        self.padre = padre
        self.simbolo = simbolo
        self.figli: list[Nodo] = []
        self.figli_visibili: list[Nodo] = []
        self.riga = 0
        self.livello = 0 if padre is None else padre.livello + 1
        self.visibile = True
        self.spuntata = True       # solo per le foglie
        self.visibili = 0
        self.spuntati = 0

    @property
    def e_foglia(self) -> bool:
        return self.diff is not None

    @property
    def etichetta_corta(self) -> str:
        """Come si scrive questa riga sotto il suo gruppo.

        Dentro "anagrafica_clienti" le dodici righe non hanno motivo di
        chiamarsi tutte "anagrafica_clienti.qualcosa": il nome della tabella
        e' l'intestazione sopra, e ripeterlo mangia meta' della colonna
        proprio dove il nome della colonna viene troncato. Fuori da un
        gruppo invece serve tutto: li' non c'e' nessuna intestazione a dire
        di che oggetto si parla.

        `etichetta` resta quella intera: ci filtrano il testo e il pannello
        del dettaglio, e cercare "clienti.email" deve trovare la riga.
        """
        if self.livello >= LIVELLO_FOGLIA_RAGGRUPPATA and self.diff.column:
            return self.diff.column
        return self.etichetta

    @property
    def stato_spunta(self) -> Qt.CheckState:
        if self.e_foglia:
            return Qt.CheckState.Checked if self.spuntata else Qt.CheckState.Unchecked
        if self.spuntati == 0:
            return Qt.CheckState.Unchecked
        if self.spuntati == self.visibili:
            return Qt.CheckState.Checked
        return Qt.CheckState.PartiallyChecked

    def __repr__(self) -> str:   # pragma: no cover - solo per il debug
        return f"<Nodo {self.etichetta!r} figli={len(self.figli)}>"


@dataclass(frozen=True)
class Filtro:
    """Cosa l'utente vuole vedere. Vuoto o tutto acceso = niente filtro.

    `direzioni` e `tipi` vuoti vogliono dire "tutte": e' la differenza fra
    "non ho scelto niente" e "ho spento tutto", e con tre caselle spente la
    cosa sensata e' mostrare tutto, non una lista vuota.
    """

    testo: str = ""
    direzioni: frozenset = field(default_factory=frozenset)
    tipi: frozenset = field(default_factory=frozenset)

    @property
    def attivo(self) -> bool:
        return bool(self.testo or self.direzioni or self.tipi)

    def accetta(self, nodo: Nodo) -> bool:
        if self.direzioni and nodo.simbolo not in self.direzioni:
            return False
        if self.tipi and nodo.diff.kind not in self.tipi:
            return False
        if self.testo and self.testo not in nodo.etichetta.lower() \
                and self.testo not in nodo.diff.detail.lower():
            return False
        return True


class ModelloRisultati(QtCore.QAbstractItemModel):
    """Le differenze di un DiffResult, in tre livelli, filtrabili e ordinabili.

    La vista non sa niente di sezioni e gruppi: chiede righe e colonne. Tutto
    quello che riguarda il raggruppamento, il filtro, l'ordinamento e le
    spunte sta qui, e si puo' quindi provare senza aprire una finestra (vedi
    tests/test_results_model.py, che gira in millisecondi).
    """

    spunte_cambiate = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._radice = Nodo()
        self._diff = None
        self._filtro = Filtro()
        self._colori = {}
        self._ordinamento = (None, Qt.SortOrder.AscendingOrder)
        self._totale_differenze = 0

    # --- costruzione ------------------------------------------------------

    def imposta_risultato(self, diff, colori: dict | None = None) -> None:
        """Ricostruisce l'albero da un DiffResult. Azzera filtro e ordinamento."""
        self.beginResetModel()
        try:
            self._diff = diff
            self._colori = colori or {}
            self._filtro = Filtro()
            self._ordinamento = (None, Qt.SortOrder.AscendingOrder)
            self._radice = self._costruisci(diff) if diff is not None else Nodo()
            self._totale_differenze = 0 if diff is None else len(diff.all)
            self._rendi_tutto_visibile(self._radice)
        finally:
            self.endResetModel()
        self.spunte_cambiate.emit()

    def _costruisci(self, diff) -> Nodo:
        nome_primo = diff.snapshot1.env_name
        radice = Nodo()
        for chiave, differenze in diff.sections.items():
            if not differenze:
                continue
            sezione = Nodo(etichetta_sezione(chiave), padre=radice)
            radice.figli.append(sezione)
            # Per oggetto, conservando l'ordine in cui il confronto le ha
            # trovate: e' l'ordine dello schema, e non va mescolato.
            per_oggetto: dict[str, list] = {}
            for d in differenze:
                per_oggetto.setdefault(d.name, []).append(d)
            for nome, gruppo in per_oggetto.items():
                if len(gruppo) < MINIME_PER_GRUPPO:
                    sezione.figli.append(self._foglia(gruppo[0], sezione, nome_primo))
                    continue
                nodo = Nodo(nome, padre=sezione)
                nodo.figli = [self._foglia(d, nodo, nome_primo) for d in gruppo]
                sezione.figli.append(nodo)
        return radice

    def _foglia(self, d, padre: Nodo, nome_primo: str) -> Nodo:
        etichetta = d.name if not d.column else f"{d.name}.{d.column}"
        return Nodo(etichetta, diff=d, padre=padre, simbolo=simbolo_di(d, nome_primo))

    # --- struttura per Qt -------------------------------------------------

    def _nodo(self, index) -> Nodo:
        if index is None or not index.isValid():
            return self._radice
        return index.internalPointer()

    def nodo(self, index) -> Nodo:
        """Il Nodo dietro un indice (la vista ne ha bisogno per sapere che riga e')."""
        return self._nodo(index)

    def index(self, row, column, parent=INDICE_RADICE):
        if not self.hasIndex(row, column, parent):
            return QtCore.QModelIndex()
        figli = self._nodo(parent).figli_visibili
        if row >= len(figli):
            return QtCore.QModelIndex()
        return self.createIndex(row, column, figli[row])

    def parent(self, index):
        nodo = self._nodo(index)
        padre = nodo.padre
        if padre is None or padre is self._radice:
            return QtCore.QModelIndex()
        return self.createIndex(padre.riga, 0, padre)

    def rowCount(self, parent=INDICE_RADICE):
        if parent.isValid() and parent.column() > 0:
            return 0
        return len(self._nodo(parent).figli_visibili)

    def columnCount(self, parent=INDICE_RADICE):
        return QUANTE_COLONNE

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation != Qt.Orientation.Horizontal or role != Qt.ItemDataRole.DisplayRole:
            return None
        return {
            COL_OGGETTO: QtCore.QCoreApplication.translate("ResultsTab", "Oggetto"),
            COL_TIPO: QtCore.QCoreApplication.translate("ResultsTab", "Tipo"),
            COL_DIFFERENZA: QtCore.QCoreApplication.translate("ResultsTab", "Differenza"),
            COL_PRESENTE: QtCore.QCoreApplication.translate("ResultsTab", "Presente in"),
            COL_MANCA: QtCore.QCoreApplication.translate("ResultsTab", "Manca in"),
            COL_DETTAGLIO: QtCore.QCoreApplication.translate("ResultsTab", "Dettaglio"),
        }.get(section)

    def flags(self, index):
        if not index.isValid():
            return Qt.ItemFlag.NoItemFlags
        f = (Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
        if index.column() == COL_OGGETTO:
            f |= Qt.ItemFlag.ItemIsUserCheckable
        return f

    # --- dati -------------------------------------------------------------

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        nodo = index.internalPointer()
        colonna = index.column()

        if role == Qt.ItemDataRole.DisplayRole:
            return self._testo(nodo, colonna)
        if role == Qt.ItemDataRole.CheckStateRole and colonna == COL_OGGETTO:
            return nodo.stato_spunta
        if role == Qt.ItemDataRole.ForegroundRole and nodo.e_foglia:
            return self._colore(nodo)
        if role == Qt.ItemDataRole.ToolTipRole:
            return self._suggerimento(nodo)
        if role == DIFF_ROLE:
            return nodo.diff
        if role == NODO_ROLE:
            return nodo
        return None

    def _testo(self, nodo: Nodo, colonna: int) -> str:
        if nodo.e_foglia:
            d = nodo.diff
            return {
                COL_OGGETTO: nodo.etichetta_corta,
                COL_TIPO: etichetta_tipo(d.kind),
                COL_DIFFERENZA: f"{nodo.simbolo}  {d.change}",
                COL_PRESENTE: d.present_in or "",
                COL_MANCA: d.missing_in or "",
                COL_DETTAGLIO: d.detail,
            }[colonna]

        if colonna == COL_OGGETTO:
            return nodo.etichetta
        if colonna == COL_DIFFERENZA:
            # Due stringhe invece del plurale di Qt: il meccanismo dei
            # numerusform vale la pena dove le forme sono tre o quattro, non
            # dove italiano e inglese si comportano uguale. "1 differenze" si
            # legge come un errore del programma, ed e' la prima riga che si
            # guarda aprendo una sezione.
            if nodo.visibili == 1:
                return QtCore.QCoreApplication.translate("ResultsTab", "1 differenza")
            return QtCore.QCoreApplication.translate(
                "ResultsTab", "{0} differenze").format(nodo.visibili)
        if colonna == COL_DETTAGLIO and nodo.livello > 1:
            # Il verso delle differenze del gruppo, in tre numeri: dice se un
            # oggetto e' indietro, avanti o solo diverso senza aprirlo.
            return self._riassunto_direzioni(nodo)
        return ""

    def _riassunto_direzioni(self, nodo: Nodo) -> str:
        conteggi = dict.fromkeys(DIREZIONI, 0)
        for figlio in nodo.figli_visibili:
            conteggi[figlio.simbolo] += 1
        return "  ".join(f"{simbolo} {quante}"
                         for simbolo, quante in conteggi.items() if quante)

    def _colore(self, nodo: Nodo):
        if not self._colori:
            return None
        chiave = {SIMBOLO_MANCA_NEL_PRIMO: "manca_primo",
                  SIMBOLO_MANCA_NEL_SECONDO: "solo_qui"}.get(nodo.simbolo, "diverso")
        colore = self._colori.get(chiave)
        return QtGui.QBrush(colore) if colore is not None else None

    def _suggerimento(self, nodo: Nodo) -> str:
        """Il testo lungo viene troncato con i puntini: nel tooltip resta intero."""
        if not nodo.e_foglia:
            return ""
        d = nodo.diff
        return "\n".join(filter(None, [f"{nodo.etichetta}: {d.change}", d.detail]))

    def aggiorna_colori(self, colori: dict) -> None:
        """Ricolora quando si cambia tema a caldo, senza ricostruire niente."""
        self._colori = colori
        self._segnala_sottoalbero(self._radice, [Qt.ItemDataRole.ForegroundRole])

    # --- spunte -----------------------------------------------------------

    def setData(self, index, value, role=Qt.ItemDataRole.CheckStateRole):
        if not index.isValid() or role != Qt.ItemDataRole.CheckStateRole:
            return False
        if index.column() != COL_OGGETTO:
            return False
        nodo = index.internalPointer()
        self.imposta_spunta(nodo, Qt.CheckState(value) == Qt.CheckState.Checked)
        return True

    def imposta_spunta(self, nodo: Nodo, spuntata: bool) -> None:
        """Spunta (o libera) un nodo e tutte le sue foglie visibili.

        Le foglie nascoste dal filtro non si toccano: quello che si esporta
        deve essere quello che si vede, e nella 1.5.0 "Seleziona tutto" con un
        filtro attivo portava nello script decine di migliaia di oggetti che
        sullo schermo non c'erano.
        """
        delta = self._spunta_sottoalbero(nodo, spuntata)
        if delta:
            self._propaga(nodo.padre, delta)
        self._segnala_cambio(nodo)
        if delta:
            self.spunte_cambiate.emit()

    def _spunta_sottoalbero(self, nodo: Nodo, spuntata: bool) -> int:
        if nodo.e_foglia:
            if not nodo.visibile or nodo.spuntata == spuntata:
                return 0
            nodo.spuntata = spuntata
            return 1 if spuntata else -1
        prima = nodo.spuntati
        for figlio in nodo.figli_visibili:
            self._spunta_sottoalbero(figlio, spuntata)
        nodo.spuntati = nodo.visibili if spuntata else 0
        return nodo.spuntati - prima

    def _propaga(self, nodo: Nodo | None, delta: int) -> None:
        while nodo is not None:
            nodo.spuntati += delta
            nodo = nodo.padre

    def _segnala_cambio(self, nodo: Nodo) -> None:
        """Avvisa la vista che e' cambiata la spunta del nodo, dei suoi
        discendenti e dei suoi antenati (lo stato parziale risale)."""
        ruoli = [Qt.ItemDataRole.CheckStateRole]
        indice = self._indice_di(nodo)
        if indice.isValid():
            self.dataChanged.emit(indice, indice.siblingAtColumn(QUANTE_COLONNE - 1), ruoli)
        self._segnala_sottoalbero(nodo, ruoli)
        antenato = nodo.padre
        while antenato is not None and antenato is not self._radice:
            su = self._indice_di(antenato)
            if su.isValid():
                self.dataChanged.emit(su, su, ruoli)
            antenato = antenato.padre

    def _segnala_sottoalbero(self, nodo: Nodo, ruoli: list) -> None:
        """Un dataChanged per ogni genitore, non uno per riga.

        Serve a ridisegnare i discendenti: dataChanged copre un intervallo di
        fratelli, non un sottoalbero. Un segnale per nodo intermedio sono
        poche migliaia di emissioni sui confronti piu' grandi; uno per foglia
        sarebbero centomila, ed e' quel genere di conto che nella 1.5.1
        congelava la finestra. (`layoutChanged` farebbe un segnale solo, ma
        obbliga la vista a rifare l'impaginazione e le fa perdere quali
        sezioni erano aperte.)
        """
        figli = nodo.figli_visibili
        if not figli:
            return
        primo, ultimo = self._indice_di(figli[0]), self._indice_di(figli[-1])
        if primo.isValid() and ultimo.isValid():
            self.dataChanged.emit(primo, ultimo.siblingAtColumn(QUANTE_COLONNE - 1), ruoli)
        for figlio in figli:
            if not figlio.e_foglia:
                self._segnala_sottoalbero(figlio, ruoli)

    def _indice_di(self, nodo: Nodo):
        if nodo is self._radice or not nodo.visibile:
            return QtCore.QModelIndex()
        return self.createIndex(nodo.riga, COL_OGGETTO, nodo)

    def spunta_tutto(self, spuntata: bool) -> None:
        """Spunta o libera tutte le righe visibili, in una passata."""
        self.imposta_spunta(self._radice, spuntata)

    def quante_spuntate(self) -> int:
        """Quante differenze visibili sono spuntate. Un contatore, non una scansione."""
        return self._radice.spuntati

    def quante_visibili(self) -> int:
        return self._radice.visibili

    def quante_in_tutto(self) -> int:
        return self._totale_differenze

    def spuntate(self) -> list:
        """Le Difference spuntate e visibili, nell'ordine dell'albero."""
        trovate = []
        self._raccogli(self._radice, trovate)
        return trovate

    def _raccogli(self, nodo: Nodo, dentro: list) -> None:
        for figlio in nodo.figli_visibili:
            if figlio.e_foglia:
                if figlio.spuntata:
                    dentro.append(figlio.diff)
            else:
                self._raccogli(figlio, dentro)

    # --- filtro -----------------------------------------------------------

    def filtro(self) -> Filtro:
        return self._filtro

    def imposta_filtro(self, filtro: Filtro) -> None:
        """Ricalcola cosa si vede. Una passata sull'albero, non una per riga."""
        self.beginResetModel()
        try:
            self._filtro = filtro
            if filtro.attivo:
                self._applica(self._radice, filtro)
            else:
                self._rendi_tutto_visibile(self._radice)
            if self._ordinamento[0] is not None:
                self._ordina(self._radice, *self._ordinamento)
                self._rinumera(self._radice)
        finally:
            self.endResetModel()
        self.spunte_cambiate.emit()

    def _rendi_tutto_visibile(self, nodo: Nodo) -> int:
        """Nessun filtro: tutti visibili, e i contatori si rifanno da zero."""
        nodo.visibile = True
        if nodo.e_foglia:
            nodo.visibili = 1
            nodo.spuntati = 1 if nodo.spuntata else 0
            return nodo.spuntati
        nodo.figli_visibili = nodo.figli
        nodo.visibili = 0
        nodo.spuntati = 0
        for riga, figlio in enumerate(nodo.figli):
            figlio.riga = riga
            nodo.spuntati += self._rendi_tutto_visibile(figlio)
            nodo.visibili += figlio.visibili
        return nodo.spuntati

    def _applica(self, nodo: Nodo, filtro: Filtro) -> None:
        if nodo.e_foglia:
            nodo.visibile = filtro.accetta(nodo)
            nodo.visibili = 1 if nodo.visibile else 0
            nodo.spuntati = 1 if (nodo.visibile and nodo.spuntata) else 0
            return
        nodo.visibili = 0
        nodo.spuntati = 0
        visibili = []
        for figlio in nodo.figli:
            self._applica(figlio, filtro)
            if figlio.visibile:
                figlio.riga = len(visibili)
                visibili.append(figlio)
                nodo.visibili += figlio.visibili
                nodo.spuntati += figlio.spuntati
        nodo.figli_visibili = visibili
        # Un gruppo o una sezione senza figli visibili non si mostra vuoto.
        nodo.visibile = bool(visibili) or nodo is self._radice

    # --- ordinamento ------------------------------------------------------

    def sort(self, colonna, ordine=Qt.SortOrder.AscendingOrder):
        """Ordina ogni livello per la colonna chiesta.

        Si ordina dentro ciascun genitore, non globalmente: le sezioni restano
        sezioni e i gruppi restano attaccati al loro oggetto. Cosi' ordinare
        per "Differenza" mette in cima le mancanti *di ogni tabella*, che e'
        quello che serve guardando un confronto grande.

        Colonna negativa vuol dire "come l'ha trovate il confronto": e'
        l'ordine dello schema, che e' informativo, e Qt la chiede da sola
        quando l'utente azzera l'indicatore cliccando una terza volta.
        """
        self.layoutAboutToBeChanged.emit()
        try:
            self._ordinamento = (None if colonna is None or colonna < 0 else colonna, ordine)
            self._ordina(self._radice, colonna, ordine)
            self._rinumera(self._radice)
        finally:
            self.layoutChanged.emit()

    def _ordina(self, nodo: Nodo, colonna: int, ordine) -> None:
        if nodo.e_foglia:
            return
        if nodo is not self._radice:   # le sezioni restano nell'ordine del diff
            if colonna is None or colonna < 0:
                nodo.figli_visibili = [f for f in nodo.figli if f.visibile]
            else:
                nodo.figli_visibili = sorted(
                    nodo.figli_visibili,
                    key=lambda n: self._chiave(n, colonna),
                    reverse=ordine == Qt.SortOrder.DescendingOrder)
        for figlio in nodo.figli_visibili:
            self._ordina(figlio, colonna, ordine)

    def _chiave(self, nodo: Nodo, colonna: int):
        """Come si confrontano due righe. I gruppi si ordinano per nome anche
        quando la colonna non li riguarda: un gruppo non ha una direzione sola."""
        if not nodo.e_foglia and colonna not in (COL_OGGETTO, COL_DIFFERENZA):
            return (nodo.etichetta.lower(),)
        if not nodo.e_foglia and colonna == COL_DIFFERENZA:
            return (-nodo.visibili, nodo.etichetta.lower())
        return (self._testo(nodo, colonna).lower(), nodo.etichetta.lower())

    def _rinumera(self, nodo: Nodo) -> None:
        for riga, figlio in enumerate(nodo.figli_visibili):
            figlio.riga = riga
            self._rinumera(figlio)

    # --- navigazione ------------------------------------------------------

    def foglie_visibili(self) -> list[Nodo]:
        """Le differenze mostrate, in ordine di comparsa: la vista ci salta
        da una all'altra con la tastiera senza fermarsi sulle intestazioni."""
        trovate: list[Nodo] = []
        self._raccogli_nodi(self._radice, trovate)
        return trovate

    def _raccogli_nodi(self, nodo: Nodo, dentro: list) -> None:
        for figlio in nodo.figli_visibili:
            if figlio.e_foglia:
                dentro.append(figlio)
            else:
                self._raccogli_nodi(figlio, dentro)

    def indice_di(self, nodo: Nodo):
        """L'indice pubblico di un nodo (per selezionarlo dalla vista)."""
        return self._indice_di(nodo)

    def tipi_presenti(self) -> list[str]:
        """I `kind` che il confronto ha davvero prodotto, nell'ordine dei menu.

        Il filtro per tipo elenca questi, non tutti i tipi possibili: offrire
        "Sinonimo" su un confronto senza sinonimi e' un vicolo cieco.
        """
        if self._diff is None:
            return []
        visti = {}
        for d in self._diff.all:
            visti[d.kind] = None
        return list(visti)
