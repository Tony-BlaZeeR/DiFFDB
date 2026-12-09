"""Tab dei risultati: mostra il diff dentro l'app, non solo nell'Excel.

E' pura presentazione del DiffResult che il confronto ha gia' prodotto:
- albero a tre livelli (sezione, oggetto, differenze) con contatori;
- colore e simbolo per direzione (manca in un ambiente / nell'altro / diverso);
- filtri: testo, tipo di oggetto, verso della differenza;
- ordinamento per colonna, pannello col dettaglio esteso;
- checkbox su ogni riga per esportare (SQL) solo le differenze scelte.

Dalla 1.6.0 i dati non stanno piu' negli item della vista ma in
`ModelloRisultati` (diffdb/results_model.py): qui resta la vista, cioe'
widget, scorciatoie, larghezze e pannelli. La divisione non e' estetica:
raggruppare, filtrare per tre criteri e ordinare dentro gli item avrebbe
voluto dire riscrivere ogni cosa due volte, una per i dati e una per il
ridisegno, ed e' da quel groviglio che venivano i blocchi della 1.5.0.
"""

import logging

import qtawesome as qta

from diffdb import preferences, theme
from diffdb.qt import Qt, QtCore, QtGui, QtWidgets
from diffdb.results_model import (
    COL_DETTAGLIO,
    COL_DIFFERENZA,
    COL_MANCA,
    COL_OGGETTO,
    COL_PRESENTE,
    COL_TIPO,
    DIFF_ROLE,
    DIREZIONI,
    QUANTE_COLONNE,
    SIMBOLO_DIVERSO,
    SIMBOLO_MANCA_NEL_PRIMO,
    SIMBOLO_MANCA_NEL_SECONDO,
    SOGLIA_APRI_TUTTO,
    Filtro,
    ModelloRisultati,
    etichetta_sezione,
    etichetta_tipo,
)
from diffdb.widgets import Riquadro

logger = logging.getLogger(__name__)

__all__ = [
    "COL_DETTAGLIO", "COL_DIFFERENZA", "COL_MANCA", "COL_OGGETTO", "COL_PRESENTE",
    "COL_TIPO", "DIFF_ROLE", "QUANTE_COLONNE", "SIMBOLO_DIVERSO",
    "SIMBOLO_MANCA_NEL_PRIMO", "SIMBOLO_MANCA_NEL_SECONDO", "NOME_COLONNE",
    "ResultsTab",
]

# Con quale nome si salvano le larghezze di questo albero.
NOME_COLONNE = "risultati"

# Oltre questo numero di righe il filtro aspetta che si smetta di digitare
# invece di rifare la scansione a ogni tasto. Sotto, la scansione costa
# meno dell'attesa e conviene rispondere subito: su 20.000 righe un tasto
# costa 60 ms (digitando svelto si accumulano), su 1.000 ne costa 3.
SOGLIA_FILTRO_DIFFERITO = 2000

# Quanto si aspetta prima di filtrare, sopra quella soglia.
ATTESA_FILTRO_MS = 150

# Come si divide la larghezza la prima volta, prima che l'utente trascini
# qualcosa. Sono pesi, non pixel, e sono scritti qui invece di essere
# misurati sul contenuto perche' il contenuto da' due risultati sbagliati in
# modi opposti: la definizione di una vista chiede 1.500 pixel per il
# "Dettaglio" e schiaccia tutto il resto al minimo leggibile, mentre una
# colonna che in quel momento mostra solo intestazioni di gruppo ne chiede
# dodici. Questi pesi valgono finche' l'utente non sposta un bordo; da quel
# momento comandano le sue proporzioni, che restano salvate.
PESI_PREDEFINITI = (0.26, 0.12, 0.16, 0.10, 0.10, 0.26)

# Sotto questa larghezza una colonna non si legge piu': quando le proporzioni
# porterebbero sotto, si tiene il minimo e si lascia comparire la barra di
# scorrimento orizzontale. Meglio scorrere che avere colonne illeggibili.
MINIMO_COLONNA = 60

# Quanto largo nasce il menu dei tipi: ci deve stare "Vincolo di unicita'".
LARGHEZZA_TIPI = 150

# Quanta larghezza prende il pannello del dettaglio, in parti: tre all'albero
# e una a lui.
PARTI_ALBERO = 3
PARTI_DETTAGLIO = 1

# I colori delle tre direzioni arrivano dal tema attivo (theme.colori_diff),
# cosi' seguono variante e chiaro/scuro; sono scelti per restare a >=4.5:1 sul
# fondo dell'albero (WCAG AA) in ogni tavolozza.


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
        self.modello = ModelloRisultati(self)
        self._build_ui()
        # Il numero sul pulsante di export e il contatore delle righe mostrate
        # seguono il modello: li' spuntare e filtrare sono contatori, non
        # scansioni, e aggiornarli costa quanto leggere un intero.
        self.modello.spunte_cambiate.connect(self._aggiorna_conteggi)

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
        layout.addLayout(self._riga_strumenti())
        layout.addWidget(self._area_albero(), 1)
        layout.addLayout(self._riga_azioni())
        return pagina

    def _riga_strumenti(self) -> QtWidgets.QHBoxLayout:
        """Una riga sola: filtri, apri/chiudi, selezione, dettaglio.

        Sta tutto su una riga perche' lo spazio verticale e' esattamente
        quello che si sta cercando di restituire all'elenco: ogni riga di
        comandi in piu' e' una riga di differenze in meno.
        """
        riga = QtWidgets.QHBoxLayout()
        riga.setSpacing(6)

        self.filter_input = QtWidgets.QLineEdit()
        self.filter_input.setPlaceholderText(self.tr("Filtra per nome oggetto o colonna..."))
        self.filter_input.setClearButtonEnabled(True)
        self.filter_input.textChanged.connect(self._filtro_cambiato)
        riga.addWidget(self.filter_input, 1)

        self.tipo_combo = QtWidgets.QComboBox()
        self.tipo_combo.setToolTip(self.tr("Mostra un tipo di oggetto solo"))
        # Senza un minimo il menu nasce largo quanto "Tutti i tipi" tagliato a
        # meta': QComboBox si dimensiona sulla voce corrente, non sulla piu'
        # lunga, e "Vincolo di unicita'" e' molto piu' lunga.
        self.tipo_combo.setMinimumWidth(LARGHEZZA_TIPI)
        self.tipo_combo.setSizeAdjustPolicy(
            QtWidgets.QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.tipo_combo.currentIndexChanged.connect(self._filtro_cambiato)
        riga.addWidget(self.tipo_combo)

        # Un interruttore per verso: "cosa manca in produzione" era la domanda
        # piu' frequente davanti a un confronto grande, e non c'era modo di
        # farla se non leggendo le frecce una per una.
        self.bottoni_direzione = {}
        for simbolo in DIREZIONI:
            bottone = _bottone_compatto(
                simbolo, self._spiegazioni_direzione()[simbolo], None)
            bottone.setCheckable(True)
            bottone.setProperty("ruolo", "direzione")
            bottone.toggled.connect(self._filtro_cambiato)
            self.bottoni_direzione[simbolo] = bottone
            riga.addWidget(bottone)

        riga.addWidget(_separatore())

        self.espandi_button = _bottone_icona(
            "fa5s.plus-square", self.tr("Apri tutti i gruppi"), self._espandi_tutto)
        self.comprimi_button = _bottone_icona(
            "fa5s.minus-square", self.tr("Chiudi tutti i gruppi"), self._comprimi_tutto)
        riga.addWidget(self.espandi_button)
        riga.addWidget(self.comprimi_button)

        riga.addWidget(_separatore())

        self.select_all_button = QtWidgets.QPushButton(self.tr("Seleziona tutto"))
        self.select_all_button.clicked.connect(lambda: self._set_all_checked(True))
        self.select_none_button = QtWidgets.QPushButton(self.tr("Deseleziona"))
        self.select_none_button.clicked.connect(lambda: self._set_all_checked(False))
        riga.addWidget(self.select_all_button)
        riga.addWidget(self.select_none_button)

        self.dettaglio_button = _bottone_icona(
            "fa5s.columns", self.tr("Mostra il dettaglio della riga selezionata"), None)
        self.dettaglio_button.setCheckable(True)
        self.dettaglio_button.toggled.connect(self._mostra_pannello)
        riga.addWidget(self.dettaglio_button)
        return riga

    def _area_albero(self) -> QtWidgets.QWidget:
        """L'albero e, accanto, il pannello del dettaglio (chiuso di default)."""
        self._divisore = QtWidgets.QSplitter(Qt.Orientation.Horizontal)
        self._divisore.setChildrenCollapsible(False)

        self.tree = QtWidgets.QTreeView()
        self.tree.setModel(self.modello)
        self.tree.setTextElideMode(Qt.TextElideMode.ElideRight)
        # Senza questo Qt misura l'altezza di ogni riga per sapere quanto e'
        # alta la prima: con decine di migliaia di righe le misura tutte.
        self.tree.setUniformRowHeights(True)
        # L'apertura di un gruppo scorre invece di scattare: su un albero a
        # tre livelli dice da dove arrivano le righe comparse.
        self.tree.setAnimated(True)
        self.tree.setRootIsDecorated(True)
        self.tree.setAlternatingRowColors(True)
        self.tree.setAllColumnsShowFocus(True)
        self.tree.setSelectionBehavior(
            QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        self.tree.setSortingEnabled(True)
        intestazione = self.tree.header()
        # Nessun ordinamento all'inizio: l'ordine del confronto e' quello
        # dello schema, ed e' informativo. Chi ordina puo' tornare indietro
        # cliccando una terza volta (indicatore azzerabile).
        if hasattr(intestazione, "setSortIndicatorClearable"):
            intestazione.setSortIndicatorClearable(True)
        intestazione.setSortIndicator(-1, Qt.SortOrder.AscendingOrder)
        intestazione.sectionResized.connect(self._ricorda_colonne)
        self.tree.viewport().installEventFilter(self)
        self.tree.selectionModel().currentChanged.connect(self._riempi_dettaglio)
        self._divisore.addWidget(self.tree)

        self._pannello = self._riquadro_dettaglio()
        self._divisore.addWidget(self._pannello)
        self._divisore.setStretchFactor(0, PARTI_ALBERO)
        self._divisore.setStretchFactor(1, PARTI_DETTAGLIO)
        self._pannello.setVisible(False)
        self.dettaglio_button.setChecked(preferences.pannello_dettaglio())
        return self._divisore

    def _riquadro_dettaglio(self) -> QtWidgets.QWidget:
        """Il testo per esteso di una differenza.

        La colonna "Dettaglio" tronca e lascia il resto al suggerimento del
        mouse: per una definizione di vista o un CHECK lungo non basta, e
        passare il mouse su cento righe per leggerle non e' un modo di
        lavorare.
        """
        riquadro = Riquadro(self.tr("Dettaglio"))
        riquadro.setMinimumWidth(220)
        layout = QtWidgets.QVBoxLayout(riquadro)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(8)

        self.dettaglio_titolo = QtWidgets.QLabel("")
        self.dettaglio_titolo.setProperty("ruolo", "titolo")
        self.dettaglio_titolo.setWordWrap(True)
        layout.addWidget(self.dettaglio_titolo)

        self.dettaglio_righe = QtWidgets.QLabel("")
        self.dettaglio_righe.setProperty("ruolo", "didascalia")
        self.dettaglio_righe.setWordWrap(True)
        layout.addWidget(self.dettaglio_righe)

        self.dettaglio_testo = QtWidgets.QPlainTextEdit()
        self.dettaglio_testo.setReadOnly(True)
        self.dettaglio_testo.setLineWrapMode(
            QtWidgets.QPlainTextEdit.LineWrapMode.WidgetWidth)
        layout.addWidget(self.dettaglio_testo, 1)
        return riquadro

    def _riga_azioni(self) -> QtWidgets.QHBoxLayout:
        riga = QtWidgets.QHBoxLayout()
        self.accept_button = QtWidgets.QPushButton(self.tr("Accetta selezionate"))
        self.accept_button.setToolTip(self.tr(
            "Segna le differenze spuntate come note e volute: non verranno piu' "
            "mostrate nei prossimi confronti, finche' non cambiano."))
        self.accept_button.clicked.connect(self._accept)
        riga.addWidget(self.accept_button)

        # Quante righe sta guardando: con un filtro attivo, i pulsanti di
        # selezione e l'export lavorano su queste, non su tutte.
        self.visibili_label = QtWidgets.QLabel("")
        self.visibili_label.setProperty("ruolo", "didascalia")
        riga.addWidget(self.visibili_label)

        self.stato_label = QtWidgets.QLabel("")
        self.stato_label.setProperty("ruolo", "didascalia")
        riga.addWidget(self.stato_label)
        riga.addStretch()

        self.export_excel_button = QtWidgets.QPushButton(self.tr("Esporta Excel (tutto)"))
        self.export_excel_button.clicked.connect(self._export_excel)
        self.export_sql_button = QtWidgets.QPushButton(self.tr("Esporta SQL (selezionati)"))
        self.export_sql_button.clicked.connect(self._export_sql)
        riga.addWidget(self.export_excel_button)
        riga.addWidget(self.export_sql_button)
        return riga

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
            ("Ctrl+D", self.dettaglio_button.toggle, self.dettaglio_button,
             self.tr("Mostra il dettaglio della riga selezionata")),
            ("Alt+Down", lambda: self._salta(1), self.tree,
             self.tr("Differenza successiva")),
            ("Alt+Up", lambda: self._salta(-1), self.tree,
             self.tr("Differenza precedente")),
        ):
            scorciatoia = QtGui.QShortcut(QtGui.QKeySequence(sequenza), self)
            scorciatoia.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            scorciatoia.activated.connect(azione)
            if widget is not self.tree:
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

    def _spiegazioni_direzione(self, e1=None, e2=None):
        """Cosa filtra ciascun interruttore del verso, detto per esteso.

        "Mostra solo questo verso" non diceva ne' quale verso ne' che cosa
        fosse un verso: chi passava sopra l'interruttore restava con la
        domanda di prima. Finche' non si sa come si chiamano i due ambienti
        si dice "il primo" e "il secondo", dopo si usano i loro nomi, che
        e' l'unica forma che risponde davvero alla domanda."""
        return {
            SIMBOLO_MANCA_NEL_PRIMO: (
                self.tr("Mostra solo quello che manca in {0}").format(e1) if e1
                else self.tr("Mostra solo quello che manca nel primo ambiente")),
            SIMBOLO_MANCA_NEL_SECONDO: (
                self.tr("Mostra solo quello che manca in {0}").format(e2) if e2
                else self.tr("Mostra solo quello che manca nel secondo ambiente")),
            SIMBOLO_DIVERSO: self.tr(
                "Mostra solo quello che c'e' in entrambi ma e' diverso"),
        }

    def _aggiorna_legenda(self, diff):
        """Cosa vogliono dire simboli e colori. Prima non lo diceva niente:
        la spiegazione esisteva solo in un commento nel codice."""
        e1, e2 = diff.snapshot1.env_name, diff.snapshot2.env_name
        # I suggerimenti degli interruttori si aggiornano anche quando non
        # c'e' nessuna differenza: altrimenti resterebbero quelli del
        # confronto precedente, con i nomi degli ambienti sbagliati.
        spiegazioni = self._spiegazioni_direzione(e1, e2)
        for simbolo, bottone in self.bottoni_direzione.items():
            bottone.setToolTip(spiegazioni[simbolo])
            bottone.setAccessibleName(spiegazioni[simbolo])

        if diff.is_empty:
            self.legend_label.setText("")
            return
        testi = {
            SIMBOLO_MANCA_NEL_PRIMO: self.tr("{0} manca in {1}").format(
                SIMBOLO_MANCA_NEL_PRIMO, e1),
            SIMBOLO_MANCA_NEL_SECONDO: self.tr("{0} manca in {1}").format(
                SIMBOLO_MANCA_NEL_SECONDO, e2),
            SIMBOLO_DIVERSO: self.tr("{0} presente in entrambi ma diverso").format(
                SIMBOLO_DIVERSO),
        }
        self.legend_label.setText("    ".join(testi.values()))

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
            self.modello.imposta_risultato(None)
            self._set_buttons_enabled(False)
            # Anche qui: i suggerimenti degli interruttori nominano i due
            # ambienti, e restare con quelli del confronto prima vorrebbe
            # dire promettere di filtrare un ambiente che non c'entra.
            self._aggiorna_legenda(diff)
            return

        self._stack.setCurrentIndex(0)
        self._righe_totali = len(diff.all)
        self._aggiorna_riepilogo(diff)
        self._azzera_filtri()
        # I colori del tema si passano al modello una volta per riempimento:
        # prima theme.colori_diff() costruiva tre QColor per ogni riga.
        self.modello.imposta_risultato(diff, theme.colori_diff())
        # Il modello riparte dall'ordine del confronto: l'indicatore
        # dell'intestazione deve dire la stessa cosa, o mostrerebbe una
        # colonna ordinata mentre le righe non lo sono.
        self.tree.header().setSortIndicator(-1, Qt.SortOrder.AscendingOrder)
        self._riempi_tipi()
        self._espandi_predefinito()

        self._sistema_colonne()
        self._set_buttons_enabled(True)
        self._aggiorna_conteggi()
        self._riempi_dettaglio(self.tree.currentIndex())

    def _riempi_tipi(self) -> None:
        """Il menu dei tipi elenca quelli che il confronto ha davvero trovato."""
        self.tipo_combo.blockSignals(True)
        try:
            self.tipo_combo.clear()
            self.tipo_combo.addItem(self.tr("Tutti i tipi"), "")
            for kind in self.modello.tipi_presenti():
                self.tipo_combo.addItem(etichetta_tipo(kind), kind)
        finally:
            self.tipo_combo.blockSignals(False)

    def _espandi_predefinito(self) -> None:
        """Quanto aprire di suo: tutto se e' poco, le sole sezioni se e' molto.

        E' la risposta alla segnalazione da cui e' partita la 1.6.0. Su un
        confronto grande le righe erano tutte allo stesso livello e per
        trovare una tabella si scorreva per minuti; ora si vede l'elenco
        degli oggetti toccati e si apre quello che interessa. Sotto la soglia
        il raggruppamento aiuta poco e aprire tutto evita un clic inutile.
        """
        if self.modello.quante_visibili() <= SOGLIA_APRI_TUTTO:
            self.tree.expandAll()
            return
        for riga in range(self.modello.rowCount()):
            self.tree.expand(self.modello.index(riga, COL_OGGETTO))

    def _espandi_tutto(self) -> None:
        self.tree.expandAll()

    def _comprimi_tutto(self) -> None:
        """Chiude i gruppi ma lascia aperte le sezioni: chiudere anche quelle
        lascerebbe sette righe e nessuna informazione."""
        self.tree.collapseAll()
        for riga in range(self.modello.rowCount()):
            self.tree.expand(self.modello.index(riga, COL_OGGETTO))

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
            for colonna in range(QUANTE_COLONNE):
                intestazione.setSectionResizeMode(
                    colonna, QtWidgets.QHeaderView.ResizeMode.Interactive)

            if self._colonne_sistemate:
                return
            self._colonne_sistemate = True

            salvate = preferences.larghezze_colonne(NOME_COLONNE, QUANTE_COLONNE)
            if salvate:
                # Le larghezze salvate valgono come pesi: la finestra di oggi
                # non e' necessariamente larga come quella dell'altra volta.
                for colonna, larghezza in enumerate(salvate):
                    self.tree.setColumnWidth(colonna, larghezza)
                self._proporzioni = self._proporzioni_correnti()
            else:
                self._proporzioni = list(PESI_PREDEFINITI)
        finally:
            self._sto_sistemando = False

        self._distribuisci_colonne()

    def _proporzioni_correnti(self) -> list[float]:
        """Le larghezze attuali espresse come frazioni del totale."""
        larghezze = [max(1, self.tree.columnWidth(colonna))
                     for colonna in range(QUANTE_COLONNE)]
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
        ultima = QUANTE_COLONNE - 1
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
            NOME_COLONNE, [self.tree.columnWidth(c) for c in range(QUANTE_COLONNE)])

    def _etichetta_sezione(self, chiave: str) -> str:
        """Nome leggibile di una categoria (sta in results_model, dove serve)."""
        return etichetta_sezione(chiave)

    def _etichetta_tipo(self, kind: str) -> str:
        """Che cosa e' l'oggetto della differenza, in parole."""
        return etichetta_tipo(kind)

    # --- dettaglio e navigazione ------------------------------------------

    def _mostra_pannello(self, aperto: bool) -> None:
        self._pannello.setVisible(aperto)
        preferences.imposta_pannello_dettaglio(aperto)
        if aperto:
            self._riempi_dettaglio(self.tree.currentIndex())

    def _riempi_dettaglio(self, indice=None, _precedente=None) -> None:
        """Il contenuto del pannello segue la riga corrente.

        Si guarda l'interruttore, non `isVisible()`: finche' la finestra non
        e' comparsa Qt risponde "no" anche a un pannello aperto, e il
        dettaglio resterebbe vuoto fino al primo clic.
        """
        if not self.dettaglio_button.isChecked():
            return
        nodo = self.modello.nodo(indice) if indice is not None and indice.isValid() else None
        if nodo is None or not nodo.e_foglia:
            self.dettaglio_titolo.setText("")
            self.dettaglio_righe.setText(self.tr("Scegli una differenza."))
            self.dettaglio_testo.setPlainText("")
            return
        d = nodo.diff
        # Nel titolo l'oggetto, non "tabella.colonna": un nome piu' lungo del
        # pannello verrebbe tagliato, e una parola sola non va a capo.
        self.dettaglio_titolo.setText(d.name)
        self.dettaglio_titolo.setToolTip(nodo.etichetta)
        self.dettaglio_righe.setText("\n".join(filter(None, [
            " ".join(filter(None, [etichetta_tipo(d.kind), d.column]))
            + f" · {nodo.simbolo} {d.change}",
            self.tr("Presente in {0}").format(d.present_in) if d.present_in else "",
            self.tr("Manca in {0}").format(d.missing_in) if d.missing_in else "",
        ])))
        self.dettaglio_testo.setPlainText(d.detail)

    def _salta(self, passo: int) -> None:
        """Dalla differenza corrente alla precedente o alla successiva.

        Salta le intestazioni, e un gruppo chiuso lo apre invece di scavalcarlo:
        con la tastiera si passa in rassegna le differenze, non le righe.
        Si cammina con indexBelow/indexAbove, cioe' sulla vista: percorrere il
        modello vorrebbe dire costruire l'elenco delle foglie a ogni tasto.
        """
        corrente = self.tree.currentIndex()
        if not corrente.isValid():
            corrente = self.modello.index(0, COL_OGGETTO)
            if corrente.isValid() and self.modello.nodo(corrente).e_foglia:
                self._vai_a(corrente)
                return
        quante = self.modello.quante_visibili() + 1
        for _ in range(quante):
            prossimo = (self.tree.indexBelow(corrente) if passo > 0
                        else self.tree.indexAbove(corrente))
            if not prossimo.isValid():
                return
            nodo = self.modello.nodo(prossimo)
            if nodo.e_foglia:
                self._vai_a(prossimo)
                return
            if nodo.figli_visibili:
                era_chiuso = not self.tree.isExpanded(prossimo)
                if era_chiuso:
                    self.tree.expand(prossimo)
                    if passo < 0:
                        # Salendo, in un gruppo chiuso si entra dall'ultima
                        # riga. Se era gia' aperto no: le sue righe stanno
                        # sotto quella da cui siamo partiti, le abbiamo appena
                        # percorse, e rientrarci vorrebbe dire tornare indietro.
                        ultima = _ultima_foglia(nodo)
                        if ultima is not None:
                            self._vai_a(self.modello.indice_di(ultima))
                            return
            corrente = prossimo

    def _vai_a(self, indice) -> None:
        self.tree.setCurrentIndex(indice)
        self.tree.scrollTo(indice, QtWidgets.QAbstractItemView.ScrollHint.EnsureVisible)

    # --- interazione ------------------------------------------------------

    def _set_all_checked(self, checked: bool):
        """Spunta o libera le righe *visibili*.

        Con un filtro attivo prima spuntava anche le righe nascoste, e
        l'export ne portava via decine di migliaia quando sullo schermo ce
        n'erano dodici: il filtro e' il sottoinsieme su cui si sta
        lavorando, non una lente che lascia agire su tutto il resto.
        """
        self.modello.spunta_tutto(checked)

    def _azzera_filtri(self) -> None:
        """Un confronto nuovo arriva senza filtri addosso."""
        for widget in (self.filter_input, *self.bottoni_direzione.values()):
            widget.blockSignals(True)
        try:
            self.filter_input.clear()
            for bottone in self.bottoni_direzione.values():
                bottone.setChecked(False)
        finally:
            for widget in (self.filter_input, *self.bottoni_direzione.values()):
                widget.blockSignals(False)
        self._filtro_differito.stop()

    def _filtro_cambiato(self, _ignorato=None):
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
        """Manda al modello cosa si vuole vedere, e riapre quello che serve."""
        testo = (self.filter_input.text() if text is None else text).strip().lower()
        direzioni = frozenset(simbolo for simbolo, bottone
                              in self.bottoni_direzione.items() if bottone.isChecked())
        tipi = frozenset(filter(None, [self.tipo_combo.currentData() or ""]))
        self.modello.imposta_filtro(Filtro(testo, direzioni, tipi))
        self._espandi_predefinito()
        self._aggiorna_conteggi()

    def _aggiorna_conteggi(self) -> None:
        """Il numero sul pulsante SQL e quante righe il filtro sta mostrando.

        Senza il secondo, un filtro attivo non si vedeva da nessuna parte se
        non guardando l'albero: il numero sul pulsante di export sembrava
        riferirsi a tutto il confronto.
        """
        self._update_sql_button_text()
        visibili = self.modello.quante_visibili()
        if self._diff is None or visibili >= self._righe_totali:
            self.visibili_label.setText("")
            return
        self.visibili_label.setText(
            self.tr("{0} di {1} mostrate").format(visibili, self._righe_totali))

    def checked_differences(self) -> list:
        """Le Difference spuntate e visibili.

        Le righe che il filtro nasconde non contano: quello che si esporta
        deve essere quello che si vede. Vedi _set_all_checked.
        """
        return self.modello.spuntate()

    def _ritinge_icone(self) -> None:
        """Le icone sono bitmap: cambiando tema vanno ridisegnate del colore
        nuovo, come fa la finestra principale con le sue."""
        for bottone in (self.espandi_button, self.comprimi_button,
                        self.dettaglio_button):
            bottone.setIcon(qta.icon(bottone.property("icona"),
                                     color=theme.colore_icone()))

    def aggiorna_tema(self):
        """Ricolora righe e icone quando si cambia tema a caldo."""
        self._ritinge_icone()
        if self._diff is None:
            return
        self.modello.aggiorna_colori(theme.colori_diff())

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
        for bottone in (self.export_excel_button, self.export_sql_button,
                        self.accept_button, self.select_all_button,
                        self.select_none_button, self.espandi_button,
                        self.comprimi_button):
            bottone.setEnabled(enabled)
        self._update_sql_button_text()

    def _update_sql_button_text(self):
        count = self.modello.quante_spuntate() if self._diff is not None else 0
        self.export_sql_button.setText(self.tr("Esporta SQL ({0} selezionati)").format(count))


def _bottone_icona(nome: str, suggerimento: str, azione) -> QtWidgets.QToolButton:
    """Un comando largo quanto la sua icona.

    I simboli tipografici (⊞ ⊟ ▤) qui non vanno: non tutti i caratteri di
    sistema li hanno, e dove mancano si vede un rettangolo vuoto. Le icone
    sono le stesse della finestra principale, e seguono il tema.
    """
    bottone = _bottone_compatto("", suggerimento, azione)
    bottone.setProperty("icona", nome)
    bottone.setIcon(qta.icon(nome, color=theme.colore_icone()))
    return bottone


def _ultima_foglia(nodo):
    """La foglia piu' in basso dentro un nodo, scendendo per gli ultimi figli."""
    while not nodo.e_foglia:
        if not nodo.figli_visibili:
            return None
        nodo = nodo.figli_visibili[-1]
    return nodo


def _bottone_compatto(testo: str, suggerimento: str, azione) -> QtWidgets.QToolButton:
    """Un comando largo come il suo simbolo.

    Il nome accessibile non e' un extra: un lettore di schermo che incontra
    "⊞" annuncia "⊞", e il simbolo da solo non dice cosa fa il pulsante.
    """
    bottone = QtWidgets.QToolButton()
    bottone.setText(testo)
    bottone.setToolTip(suggerimento)
    bottone.setAccessibleName(suggerimento)
    if azione is not None:
        bottone.clicked.connect(azione)
    return bottone


def _separatore() -> QtWidgets.QFrame:
    linea = QtWidgets.QFrame()
    linea.setFrameShape(QtWidgets.QFrame.Shape.VLine)
    linea.setProperty("ruolo", "separatore_verticale")
    return linea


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
