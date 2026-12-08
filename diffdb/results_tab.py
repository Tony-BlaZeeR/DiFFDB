"""Tab dei risultati: mostra il diff dentro l'app, non solo nell'Excel.

E' pura presentazione del DiffResult che il confronto ha gia' prodotto:
- albero raggruppato per categoria, con contatori per sezione;
- colore per direzione (manca in un ambiente / manca nell'altro / diverso);
- casella di ricerca per filtrare;
- checkbox su ogni riga per esportare (SQL) solo le differenze scelte.
"""

import logging

from diffdb import preferences, theme
from diffdb.diff_DB import MISSING
from diffdb.qt import Qt, QtCore, QtGui, QtWidgets
from diffdb.widgets import Riquadro

logger = logging.getLogger(__name__)

# Le etichette delle categorie si traducono al momento dell'uso (vedi
# _etichetta_sezione): un dizionario di modulo verrebbe valutato all'import,
# prima che il traduttore sia installato.

DIFF_ROLE = Qt.ItemDataRole.UserRole  # ci appendo l'oggetto Difference

# Le colonne dell'albero per nome. Quando "Tipo" e' stata inserita in mezzo,
# gli indici scritti a mano altrove (la ricerca leggeva la 4) hanno smesso di
# puntare alla colonna giusta senza dare errore: con i nomi non succede.
COL_OGGETTO = 0
COL_TIPO = 1
COL_DIFFERENZA = 2
COL_PRESENTE = 3
COL_MANCA = 4
COL_DETTAGLIO = 5

# Con quale nome si salvano le larghezze di questo albero.
NOME_COLONNE = "risultati"

# Oltre questo numero di righe il filtro aspetta che si smetta di digitare
# invece di rifare la scansione a ogni tasto. Sotto, la scansione costa
# meno dell'attesa e conviene rispondere subito: su 20.000 righe un tasto
# costa 60 ms (digitando svelto si accumulano), su 1.000 ne costa 3.
SOGLIA_FILTRO_DIFFERITO = 2000

# Quanto si aspetta prima di filtrare, sopra quella soglia.
ATTESA_FILTRO_MS = 150

# Sotto questa larghezza una colonna non si legge piu': quando le proporzioni
# porterebbero sotto, si tiene il minimo e si lascia comparire la barra di
# scorrimento orizzontale. Meglio scorrere che avere colonne illeggibili.
MINIMO_COLONNA = 60

# I colori delle tre direzioni arrivano dal tema attivo (theme.colori_diff),
# cosi' seguono variante e chiaro/scuro; sono scelti per restare a >=4.5:1 sul
# fondo dell'albero (WCAG AA) in ogni tavolozza.

# Il colore non basta: chi non distingue verde e arancio vedrebbe tre righe
# identiche. Ogni direzione porta anche un simbolo, spiegato dalla legenda.
SIMBOLO_MANCA_NEL_PRIMO = "←"
SIMBOLO_MANCA_NEL_SECONDO = "→"
SIMBOLO_DIVERSO = "≠"


class ResultsTab(QtWidgets.QWidget):
    def __init__(self, on_export_excel=None, on_export_sql=None, on_accept=None, parent=None):
        super().__init__(parent)
        self._on_export_excel = on_export_excel
        self._on_export_sql = on_export_sql
        self._on_accept = on_accept
        self._diff = None
        self._colonne_sistemate = False
        self._sto_sistemando = False
        self._proporzioni = None
        self._righe_totali = 0
        # I colori del tema, presi una volta per riempimento: prima
        # theme.colori_diff() costruiva tre QColor per ogni riga.
        self._colori = None
        self._build_ui()

        # Il conteggio dei selezionati si rifa' una volta per raffica di
        # cambiamenti, non una volta per riga: vedi _on_item_changed.
        self._conteggio_differito = QtCore.QTimer(self)
        self._conteggio_differito.setSingleShot(True)
        self._conteggio_differito.setInterval(0)
        self._conteggio_differito.timeout.connect(self._update_sql_button_text)

        self._filtro_differito = QtCore.QTimer(self)
        self._filtro_differito.setSingleShot(True)
        self._filtro_differito.setInterval(ATTESA_FILTRO_MS)
        self._filtro_differito.timeout.connect(self._apply_filter)

    # --- costruzione UI ---------------------------------------------------

    def _build_ui(self):
        radice = QtWidgets.QVBoxLayout(self)
        radice.setContentsMargins(0, 0, 0, 0)
        self._stack = QtWidgets.QStackedWidget()
        radice.addWidget(self._stack)
        self._stack.addWidget(self._pagina_risultati())
        self._stack.addWidget(self._pagina_nessuna_differenza())
        self._scorciatoie()
        self._set_buttons_enabled(False)

    def _pagina_nessuna_differenza(self) -> QtWidgets.QWidget:
        """Esito positivo: gli ambienti sono allineati, niente da generare."""
        pagina = QtWidgets.QWidget()
        esterno = QtWidgets.QVBoxLayout(pagina)
        esterno.addStretch()

        riga = QtWidgets.QHBoxLayout()
        riga.addStretch()
        card = Riquadro()
        card.setMaximumWidth(520)
        layout = QtWidgets.QVBoxLayout(card)
        layout.setContentsMargins(32, 28, 32, 28)
        layout.setSpacing(12)

        segno = QtWidgets.QLabel("✓")   # spunta
        segno.setProperty("ruolo", "conteggio")
        segno.setAlignment(Qt.AlignmentFlag.AlignCenter)
        titolo = QtWidgets.QLabel(self.tr("Nessuna differenza"))
        titolo.setProperty("ruolo", "titolo")
        titolo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.nodiff_messaggio = QtWidgets.QLabel("")
        self.nodiff_messaggio.setProperty("ruolo", "sottotitolo")
        self.nodiff_messaggio.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.nodiff_messaggio.setWordWrap(True)

        layout.addWidget(segno)
        layout.addWidget(titolo)
        layout.addWidget(self.nodiff_messaggio)
        riga.addWidget(card)
        riga.addStretch()
        esterno.addLayout(riga)
        esterno.addStretch()
        return pagina

    def _pagina_risultati(self) -> QtWidgets.QWidget:
        pagina = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(pagina)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(12)

        layout.addWidget(self._riquadro_riepilogo())

        top = QtWidgets.QHBoxLayout()
        self.filter_input = QtWidgets.QLineEdit()
        self.filter_input.setPlaceholderText(self.tr("Filtra per nome oggetto o colonna..."))
        self.filter_input.textChanged.connect(self._filtro_cambiato)
        top.addWidget(self.filter_input)

        # Quante righe sta guardando: con un filtro attivo, i pulsanti di
        # selezione e l'export lavorano su queste, non su tutte.
        self.visibili_label = QtWidgets.QLabel("")
        self.visibili_label.setProperty("ruolo", "didascalia")
        top.addWidget(self.visibili_label)

        self.select_all_button = QtWidgets.QPushButton(self.tr("Seleziona tutto"))
        self.select_all_button.clicked.connect(lambda: self._set_all_checked(True))
        self.select_none_button = QtWidgets.QPushButton(self.tr("Deseleziona"))
        self.select_none_button.clicked.connect(lambda: self._set_all_checked(False))
        top.addWidget(self.select_all_button)
        top.addWidget(self.select_none_button)
        layout.addLayout(top)

        self.tree = QtWidgets.QTreeWidget()
        self.tree.setTextElideMode(Qt.TextElideMode.ElideRight)
        # Senza questo Qt misura l'altezza di ogni riga per sapere quanto e'
        # alta la prima: con decine di migliaia di righe le misura tutte.
        self.tree.setUniformRowHeights(True)
        self.tree.setColumnCount(6)
        intestazioni = {
            COL_OGGETTO: self.tr("Oggetto"),
            COL_TIPO: self.tr("Tipo"),
            COL_DIFFERENZA: self.tr("Differenza"),
            COL_PRESENTE: self.tr("Presente in"),
            COL_MANCA: self.tr("Manca in"),
            COL_DETTAGLIO: self.tr("Dettaglio"),
        }
        self.tree.setHeaderLabels([intestazioni[c] for c in sorted(intestazioni)])
        self.tree.setRootIsDecorated(True)
        self.tree.setAlternatingRowColors(True)
        self.tree.itemChanged.connect(self._on_item_changed)
        self.tree.header().sectionResized.connect(self._ricorda_colonne)
        self.tree.viewport().installEventFilter(self)
        layout.addWidget(self.tree)

        bottom = QtWidgets.QHBoxLayout()
        self.accept_button = QtWidgets.QPushButton(self.tr("Accetta selezionate"))
        self.accept_button.setToolTip(self.tr(
            "Segna le differenze spuntate come note e volute: non verranno piu' "
            "mostrate nei prossimi confronti, finche' non cambiano."))
        self.accept_button.clicked.connect(self._accept)
        bottom.addWidget(self.accept_button)
        self.stato_label = QtWidgets.QLabel("")
        self.stato_label.setProperty("ruolo", "didascalia")
        bottom.addWidget(self.stato_label)
        bottom.addStretch()
        self.export_excel_button = QtWidgets.QPushButton(self.tr("Esporta Excel (tutto)"))
        self.export_excel_button.clicked.connect(self._export_excel)
        self.export_sql_button = QtWidgets.QPushButton(self.tr("Esporta SQL (selezionati)"))
        self.export_sql_button.clicked.connect(self._export_sql)
        bottom.addWidget(self.export_excel_button)
        bottom.addWidget(self.export_sql_button)
        layout.addLayout(bottom)
        return pagina

    def _scorciatoie(self):
        """Le scorciatoie valgono solo dentro questa scheda.

        Con la portata predefinita (tutta la finestra) Ctrl+S esporterebbe lo
        script SQL anche stando nella scheda delle connessioni.
        """
        for sequenza, azione, widget, descrizione in (
            ("Ctrl+F", self.filter_input.setFocus, self.filter_input,
             self.tr("Vai al filtro")),
            ("Ctrl+E", self._export_excel, self.export_excel_button,
             self.export_excel_button.text()),
            ("Ctrl+S", self._export_sql, self.export_sql_button,
             self.export_sql_button.text()),
        ):
            scorciatoia = QtGui.QShortcut(QtGui.QKeySequence(sequenza), self)
            scorciatoia.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            scorciatoia.activated.connect(azione)
            widget.setToolTip(f"{descrizione} ({sequenza})")

    def _riquadro_riepilogo(self) -> QtWidgets.QFrame:
        """Quante differenze, in che direzione, e come si distribuiscono.

        E' la prima cosa che si guarda: prima era una riga di testo piccolo che
        diceva solo il totale.
        """
        riquadro = Riquadro(self.tr("Riepilogo"))
        riquadro.setObjectName("resultsSummary")
        layout = QtWidgets.QHBoxLayout(riquadro)
        layout.setContentsMargins(18, 12, 18, 12)
        layout.setSpacing(18)

        self.count_label = QtWidgets.QLabel("—")
        self.count_label.setProperty("ruolo", "conteggio")
        self.count_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.count_label.setMinimumWidth(56)

        colonna = QtWidgets.QVBoxLayout()
        colonna.setSpacing(6)
        self.summary_label = QtWidgets.QLabel(self.tr("Nessun confronto ancora eseguito."))
        self.summary_label.setWordWrap(True)
        colonna.addWidget(self.summary_label)

        self.pills_row = QtWidgets.QHBoxLayout()
        self.pills_row.setSpacing(6)
        self.pills_row.addStretch()
        colonna.addLayout(self.pills_row)

        self.legend_label = QtWidgets.QLabel("")
        self.legend_label.setProperty("ruolo", "didascalia")
        self.legend_label.setWordWrap(True)
        colonna.addWidget(self.legend_label)

        layout.addWidget(self.count_label)
        layout.addLayout(colonna, 1)
        return riquadro

    def _aggiorna_legenda(self, diff):
        """Cosa vogliono dire simboli e colori. Prima non lo diceva niente:
        la spiegazione esisteva solo in un commento nel codice."""
        if diff.is_empty:
            self.legend_label.setText("")
            return
        e1, e2 = diff.snapshot1.env_name, diff.snapshot2.env_name
        self.legend_label.setText("    ".join([
            self.tr("{0} manca in {1}").format(SIMBOLO_MANCA_NEL_PRIMO, e1),
            self.tr("{0} manca in {1}").format(SIMBOLO_MANCA_NEL_SECONDO, e2),
            self.tr("{0} presente in entrambi ma diverso").format(SIMBOLO_DIVERSO),
        ]))

    def _aggiorna_riepilogo(self, diff):
        e1, e2 = diff.snapshot1.env_name, diff.snapshot2.env_name
        self.count_label.setText(str(len(diff.all)) if not diff.is_empty else "0")

        if diff.is_empty:
            self.summary_label.setText(
                self.tr("{0} e {1} hanno la stessa struttura: nessuna differenza.").format(e1, e2))
        else:
            self.summary_label.setText(
                self.tr("{0}  →  {1}. Spunta le voci da includere nello script SQL.")
                .format(e1, e2))

        _svuota(self.pills_row)
        for sezione, differenze in diff.sections.items():
            if differenze:
                self.pills_row.addWidget(_pastiglia(
                    f"{len(differenze)} {self._etichetta_sezione(sezione).lower()}"))
        self.pills_row.addStretch()

        self._aggiorna_legenda(diff)

    # --- popolamento ------------------------------------------------------

    def show_result(self, diff):
        """Riempie l'albero con un DiffResult, o mostra l'esito positivo."""
        self._diff = diff

        if diff.is_empty:
            e1, e2 = diff.snapshot1.env_name, diff.snapshot2.env_name
            self.nodiff_messaggio.setText(self.tr(
                "{0} e {1} hanno la stessa struttura: non c'e' niente da allineare.")
                .format(e1, e2))
            self._stack.setCurrentIndex(1)
            self._set_buttons_enabled(False)
            return

        self._stack.setCurrentIndex(0)
        self.tree.blockSignals(True)
        self.tree.clear()

        self._aggiorna_riepilogo(diff)
        self._righe_totali = len(diff.all)
        # Una volta per riempimento, non una per riga.
        self._colori = theme.colori_diff()

        for section, diffs in diff.sections.items():
            if not diffs:
                continue
            parent = QtWidgets.QTreeWidgetItem(
                self.tree, [f"{self._etichetta_sezione(section)} ({len(diffs)})"])
            parent.setFlags(parent.flags() | Qt.ItemFlag.ItemIsUserCheckable
                            | Qt.ItemFlag.ItemIsAutoTristate)
            parent.setCheckState(0, Qt.CheckState.Checked)
            parent.setExpanded(True)
            # Costruiti senza genitore e attaccati tutti insieme: passare il
            # genitore al costruttore uno per volta e' quadratico in Qt (ogni
            # inserimento ricalcola qualcosa sui fratelli esistenti). Su
            # 100.000 differenze la differenza e' 5 secondi contro 0.2,
            # misurata prima di scrivere questa riga, non presunta.
            parent.addChildren([self._costruisci_diff_item(d) for d in diffs])

        self.tree.blockSignals(False)

        self._sistema_colonne()
        self._set_buttons_enabled(not diff.is_empty)
        self._aggiorna_visibili(self._righe_totali)

    def _sistema_colonne(self) -> None:
        """Larghezze delle colonne: quelle scelte dall'utente, se ci sono.

        Prima questo blocco rifaceva resizeColumnToContents a ogni confronto,
        percio' ogni ricerca di differenze buttava via le larghezze appena
        sistemate a mano. Ora il calcolo sul contenuto si fa una volta sola,
        quando non c'e' niente da ripristinare.

        Nessuna colonna e' in Stretch: l'ultima si prende lo spazio che resta
        al primo riempimento, ma resta trascinabile come le altre. In Stretch
        Qt non la fa ridimensionare affatto.
        """
        intestazione = self.tree.header()

        # L'interruttore copre tutto, cambio di modalita' compreso: anche
        # setSectionResizeMode fa scattare sectionResized, e senza questa
        # protezione il salvataggio automatico sovrascriveva le larghezze
        # ricordate con quelle di default un istante prima di rileggerle.
        self._sto_sistemando = True
        try:
            intestazione.setStretchLastSection(False)
            for colonna in range(self.tree.columnCount()):
                intestazione.setSectionResizeMode(
                    colonna, QtWidgets.QHeaderView.ResizeMode.Interactive)

            if self._colonne_sistemate:
                return
            self._colonne_sistemate = True

            salvate = preferences.larghezze_colonne(
                NOME_COLONNE, self.tree.columnCount())
            if salvate:
                # Le larghezze salvate valgono come pesi: la finestra di oggi
                # non e' necessariamente larga come quella dell'altra volta.
                for colonna, larghezza in enumerate(salvate):
                    self.tree.setColumnWidth(colonna, larghezza)
            else:
                for colonna in range(self.tree.columnCount()):
                    self.tree.resizeColumnToContents(colonna)
            self._proporzioni = self._proporzioni_correnti()
        finally:
            self._sto_sistemando = False

        self._distribuisci_colonne()

    def _proporzioni_correnti(self) -> list[float]:
        """Le larghezze attuali espresse come frazioni del totale."""
        larghezze = [max(1, self.tree.columnWidth(colonna))
                     for colonna in range(self.tree.columnCount())]
        totale = sum(larghezze)
        return [larghezza / totale for larghezza in larghezze]

    def _distribuisci_colonne(self) -> None:
        """Riparte la larghezza disponibile fra le colonne.

        Le colonne restano trascinabili, ma quello che si imposta a mano vale
        come proporzione: allargando la finestra crescono con lei invece di
        lasciare spazio vuoto a destra, e restringendola si stringono insieme
        senza troncare tutto sull'ultima.

        Quando una colonna finirebbe sotto il minimo leggibile si tiene il
        minimo: la somma supera lo spazio e Qt mostra la barra di
        scorrimento orizzontale, che e' preferibile a colonne illeggibili.
        """
        if self._proporzioni is None or self._sto_sistemando:
            return
        disponibile = self.tree.viewport().width()
        if disponibile <= 0:
            return   # non ancora impaginata: ci riproveremo al prossimo resize

        larghezze = [max(MINIMO_COLONNA, round(proporzione * disponibile))
                     for proporzione in self._proporzioni]
        # L'arrotondamento per colonna lascia scoperto o fa sforare qualche
        # pixel, e un solo pixel di troppo basta a far comparire la barra di
        # scorrimento: la differenza si aggiusta sull'ultima colonna. Se lo
        # sforamento viene dai minimi, l'ultima non riesce ad assorbirlo tutto
        # e la barra compare per il motivo giusto.
        scarto = disponibile - sum(larghezze)
        if scarto > 0:
            larghezze[-1] += scarto
        elif scarto < 0:
            riducibile = max(0, larghezze[-1] - MINIMO_COLONNA)
            larghezze[-1] -= min(-scarto, riducibile)

        self._sto_sistemando = True
        try:
            for colonna, larghezza in enumerate(larghezze):
                self.tree.setColumnWidth(colonna, larghezza)
        finally:
            self._sto_sistemando = False

    def _riempi_con_ultima(self, toccata=None) -> None:
        """Dopo una regolazione a mano, lo spazio liberato va all'ultima.

        Senza questo, stringendo una colonna restava un vuoto a destra fino
        al ridimensionamento successivo della finestra. Ridistribuire tutto
        non va bene: la colonna appena trascinata tornerebbe indietro sotto
        le dita. Si sposta quindi solo l'ultima, che e' il dettaglio.

        Se e' l'ultima che si sta trascinando non si tocca niente: allargarla
        oltre lo spazio disponibile e' un modo legittimo di chiedere la barra
        di scorrimento.
        """
        ultima = self.tree.columnCount() - 1
        if toccata is None or toccata == ultima:
            return
        disponibile = self.tree.viewport().width()
        altre = sum(self.tree.columnWidth(colonna) for colonna in range(ultima))
        resto = disponibile - altre
        if resto < MINIMO_COLONNA:
            return   # non ci sta: meglio la barra che una colonna illeggibile
        self._sto_sistemando = True
        try:
            self.tree.setColumnWidth(ultima, resto)
        finally:
            self._sto_sistemando = False

    def eventFilter(self, oggetto, evento):
        # Il viewport cambia dimensione anche quando la finestra viene
        # ridimensionata: e' il momento in cui ridistribuire.
        if (evento.type() == QtCore.QEvent.Type.Resize
                and oggetto is self.tree.viewport()):
            self._distribuisci_colonne()
        return super().eventFilter(oggetto, evento)

    def _ricorda_colonne(self, toccata=None, *_argomenti) -> None:
        """Salva le larghezze quando l'utente le cambia trascinando.

        Due casi da scartare, e il secondo mi era sfuggito: oltre ai nostri
        ridimensionamenti, Qt emette sectionResized anche mentre impagina il
        widget, prima che _sistema_colonne abbia girato. Salvare quelle
        misure voleva dire sovrascrivere le larghezze ricordate con i valori
        di default un istante prima di rileggerle.
        """
        if self._sto_sistemando or not self._colonne_sistemate:
            return   # le impostiamo noi, o Qt sta ancora impaginando

        self._riempi_con_ultima(toccata)
        # Quello che sceglie l'utente diventa la nuova proporzione, cosi'
        # ridimensionando la finestra la sua scelta viene rispettata.
        self._proporzioni = self._proporzioni_correnti()
        preferences.imposta_larghezze_colonne(
            NOME_COLONNE,
            [self.tree.columnWidth(c) for c in range(self.tree.columnCount())])

    def _etichetta_sezione(self, chiave: str) -> str:
        """Nome leggibile di una categoria, nella lingua dell'interfaccia."""
        return {
            "tables": self.tr("Tabelle e colonne"),
            "constraints": self.tr("Indici, chiavi e vincoli"),
            "views": self.tr("Viste"),
            "sequences": self.tr("Sequenze"),
            "synonyms": self.tr("Sinonimi"),
            "triggers": self.tr("Trigger"),
            "routines": self.tr("Procedure e funzioni"),
        }.get(chiave, chiave)

    def _etichetta_tipo(self, kind: str) -> str:
        """Che cosa e' l'oggetto della differenza, in parole.

        Dentro "Indici, chiavi e vincoli" finiscono insieme indici, chiavi
        primarie, chiavi esterne, vincoli di unicita' e CHECK: senza questa
        colonna si leggeva il nome della tabella e la direzione, ma non si
        capiva di quale dei cinque si stesse parlando.

        Le stringhe sono letterali dentro self.tr() di proposito: lupdate
        legge il sorgente, e da self.tr(variabile) non estrae niente.
        """
        return {
            "table": self.tr("Tabella"),
            "column": self.tr("Colonna"),
            "index": self.tr("Indice"),
            "primary_key": self.tr("Chiave primaria"),
            "foreign_key": self.tr("Chiave esterna"),
            "unique": self.tr("Vincolo di unicita'"),
            "check": self.tr("Vincolo CHECK"),
            "view": self.tr("Vista"),
            "sequence": self.tr("Sequenza"),
            "synonym": self.tr("Sinonimo"),
            "trigger": self.tr("Trigger"),
            "procedure": self.tr("Procedura"),
            "function": self.tr("Funzione"),
        }.get(kind, kind)

    def _costruisci_diff_item(self, d):
        """Costruisce la riga di una differenza, senza genitore.

        Chi chiama la attacca con addChildren() (vedi show_result): fuori da
        qui non deve mai finire nell'albero con QTreeWidgetItem(parent, ...).
        """
        label = d.name if not d.column else f"{d.name}.{d.column}"
        item = QtWidgets.QTreeWidgetItem(
            [label, self._etichetta_tipo(d.kind),
             f"{self._simbolo(d)}  {d.change}",
             d.present_in or "", d.missing_in or "", d.detail])
        item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
        item.setCheckState(COL_OGGETTO, Qt.CheckState.Checked)
        item.setData(COL_OGGETTO, DIFF_ROLE, d)

        color = self._color_for(d)
        # Il testo lungo viene troncato con i puntini: nel tooltip resta intero.
        suggerimento = "\n".join(filter(None, [f"{label}: {d.change}", d.detail]))
        for column in range(self.tree.columnCount()):
            item.setForeground(column, color)
            item.setToolTip(column, suggerimento)
        return item

    def _color_for(self, d) -> QtGui.QColor:
        colori = self._colori or theme.colori_diff()
        return {SIMBOLO_MANCA_NEL_PRIMO: colori["manca_primo"],
                SIMBOLO_MANCA_NEL_SECONDO: colori["solo_qui"]}.get(
                    self._simbolo(d), colori["diverso"])

    def aggiorna_tema(self):
        """Ricolora le righe gia' presenti quando si cambia tema a caldo."""
        if self._diff is None:
            return
        self._colori = theme.colori_diff()
        root = self.tree.invisibleRootItem()
        for i in range(root.childCount()):
            sezione = root.child(i)
            for j in range(sezione.childCount()):
                figlio = sezione.child(j)
                d = figlio.data(0, DIFF_ROLE)
                if d is None:
                    continue
                colore = self._color_for(d)
                for colonna in range(self.tree.columnCount()):
                    figlio.setForeground(colonna, colore)

    def _simbolo(self, d) -> str:
        """Il verso della differenza, in un carattere.

        Serve a chi non distingue i colori, e a chiunque scorra un albero lungo:
        una freccia si riconosce piu' in fretta di una sfumatura.
        """
        if d.change == MISSING and self._diff is not None:
            # "manca nel primo ambiente" = presente solo nel secondo, e viceversa.
            if d.missing_in == self._diff.snapshot1.env_name:
                return SIMBOLO_MANCA_NEL_PRIMO
            return SIMBOLO_MANCA_NEL_SECONDO
        return SIMBOLO_DIVERSO

    # --- interazione ------------------------------------------------------

    def _on_item_changed(self, item, column):
        """Il conteggio dei selezionati aggiorna il testo del pulsante SQL.

        Non si conta qui: contare vuol dire ripercorrere tutto l'albero, e
        questo segnale arriva *una volta per riga cambiata*. Spuntare una
        sezione da 5.000 righe faceva quindi 5.000 scansioni da 5.000 righe:
        19 secondi di finestra congelata, 5 minuti su 20.000 righe. Con un
        timer da zero millisecondi le richieste di una stessa raffica si
        fondono in una, che parte quando il ciclo degli eventi riprende: lo
        stesso caso scende a pochi centesimi di secondo.

        Chi ha bisogno del numero esatto *subito* non legge l'etichetta:
        chiama checked_differences(), che conta per davvero (vedi _export_sql).
        """
        if not self._conteggio_differito.isActive():
            # start() su un timer gia' attivo lo ferma e lo riavvia: in una
            # raffica da centomila righe quel lavoro inutile si vede.
            self._conteggio_differito.start()

    def _set_all_checked(self, checked: bool):
        """Spunta o libera le righe *visibili*.

        Con un filtro attivo prima spuntava anche le righe nascoste, e
        l'export ne portava via decine di migliaia quando sullo schermo ce
        n'erano dodici: il filtro e' il sottoinsieme su cui si sta
        lavorando, non una lente che lascia agire su tutto il resto.
        """
        state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        root = self.tree.invisibleRootItem()
        # Zittito l'albero: qui sappiamo gia' che il conteggio va rifatto, e
        # lasciar passare un segnale per riga vuol dire centomila chiamate in
        # Python per niente (misurato su 100.000 righe: 5,5 s contro 1,2 s,
        # che e' quanto ci mette Qt a propagare le spunte da sola).
        self.tree.blockSignals(True)
        try:
            self._spunta_visibili(root, state)
        finally:
            self.tree.blockSignals(False)
        self._update_sql_button_text()

    def _spunta_visibili(self, root, state) -> None:
        for i in range(root.childCount()):
            sezione = root.child(i)
            if sezione.isHidden():
                continue
            visibili = [sezione.child(j) for j in range(sezione.childCount())
                        if not sezione.child(j).isHidden()]
            if len(visibili) == sezione.childCount():
                # Nessun filtro su questa sezione: una chiamata sola, e'
                # Qt a propagarla ai figli (molto piu' rapido dal C++).
                sezione.setCheckState(0, state)
                continue
            for figlio in visibili:
                figlio.setCheckState(0, state)

    def _filtro_cambiato(self, _testo=None):
        """Filtra subito se l'albero e' piccolo, altrimenti a digitazione finita.

        Su poche righe la scansione e' impercettibile e aspettare sarebbe
        solo lentezza percepita; su molte, filtrare a ogni tasto fa
        inciampare la digitazione.
        """
        if self._righe_totali <= SOGLIA_FILTRO_DIFFERITO:
            self._filtro_differito.stop()
            self._apply_filter()
        else:
            self._filtro_differito.start()

    def _apply_filter(self, text: str | None = None):
        needle = (self.filter_input.text() if text is None else text).strip().lower()
        root = self.tree.invisibleRootItem()
        visibili = 0
        for i in range(root.childCount()):
            section = root.child(i)
            visible_children = 0
            for j in range(section.childCount()):
                child = section.child(j)
                match = (needle in child.text(COL_OGGETTO).lower()
                         or needle in child.text(COL_DETTAGLIO).lower())
                child.setHidden(bool(needle) and not match)
                visible_children += 0 if child.isHidden() else 1
            section.setHidden(bool(needle) and visible_children == 0)
            visibili += visible_children
        self._aggiorna_visibili(visibili)
        self._update_sql_button_text()

    def _aggiorna_visibili(self, visibili: int) -> None:
        """Dice quante righe il filtro sta mostrando, e quante ce ne sono.

        Senza questo, un filtro attivo non si vedeva da nessuna parte se non
        guardando l'albero: il numero sul pulsante di export sembrava
        riferirsi a tutto il confronto.
        """
        if visibili >= self._righe_totali:
            self.visibili_label.setText("")
            return
        self.visibili_label.setText(
            self.tr("{0} di {1} mostrate").format(visibili, self._righe_totali))

    def checked_differences(self) -> list:
        """Le Difference spuntate e visibili.

        Le righe che il filtro nasconde non contano: quello che si esporta
        deve essere quello che si vede. Vedi _set_all_checked.
        """
        result = []
        root = self.tree.invisibleRootItem()
        for i in range(root.childCount()):
            section = root.child(i)
            if section.isHidden():
                continue
            for j in range(section.childCount()):
                child = section.child(j)
                if child.isHidden():
                    continue
                if child.checkState(0) == Qt.CheckState.Checked:
                    diff = child.data(0, DIFF_ROLE)
                    if diff is not None:
                        result.append(diff)
        return result

    # --- export -----------------------------------------------------------

    def _accept(self):
        selected = self.checked_differences()
        if not selected:
            QtWidgets.QMessageBox.information(
                self, self.tr("Niente da accettare"),
                self.tr("Spunta almeno una differenza."))
            return
        if self._on_accept and self._diff is not None:
            self._on_accept(selected)

    def _export_excel(self):
        if self._on_export_excel and self._diff is not None:
            self._on_export_excel(self._diff)

    def _export_sql(self):
        selected = self.checked_differences()
        if not selected:
            QtWidgets.QMessageBox.information(
                self, self.tr("Niente da esportare"),
                self.tr("Spunta almeno una differenza."))
            return
        if self._on_export_sql and self._diff is not None:
            # Anche il totale: lo script deve poter dire se e' completo o parziale.
            self._on_export_sql(self._diff.subset(selected), len(self._diff.all))

    # --- utilita' ---------------------------------------------------------

    def imposta_occupato(self, occupato: bool, messaggio: str = "") -> None:
        """Mentre si scrive un file: pulsanti spenti e una riga che lo dice.

        Serve perche' la scrittura e' passata su un thread a parte: la
        finestra resta viva, e senza questo niente direbbe che sta lavorando
        ne' impedirebbe di lanciare un secondo export sopra il primo.
        """
        if occupato:
            self._set_buttons_enabled(False)
        else:
            self._set_buttons_enabled(self._diff is not None and not self._diff.is_empty)
        self.stato_label.setText(messaggio)

    def _set_buttons_enabled(self, enabled: bool):
        self.export_excel_button.setEnabled(enabled)
        self.export_sql_button.setEnabled(enabled)
        self.accept_button.setEnabled(enabled)
        self.select_all_button.setEnabled(enabled)
        self.select_none_button.setEnabled(enabled)
        self._update_sql_button_text()

    def _update_sql_button_text(self):
        count = len(self.checked_differences()) if self._diff is not None else 0
        self.export_sql_button.setText(self.tr("Esporta SQL ({0} selezionati)").format(count))


def _pastiglia(testo: str) -> QtWidgets.QLabel:
    etichetta = QtWidgets.QLabel(testo)
    etichetta.setProperty("pastiglia", "neutra")
    return etichetta


def _svuota(layout):
    while layout.count():
        voce = layout.takeAt(0)
        widget = voce.widget()
        if widget is not None:
            widget.deleteLater()
