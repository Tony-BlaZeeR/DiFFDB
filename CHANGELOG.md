# Diario delle modifiche

Il formato segue [Keep a Changelog](https://keepachangelog.com/it/1.1.0/) e le
versioni [SemVer](https://semver.org/lang/it/).

La versione conta piu' del solito, qui: ogni script generato la porta in testa.
Quando esce una correzione al generatore, e' quello che dice **quali script
prodotti in passato ne sono affetti**, invece di doverli sospettare tutti.

## [Non rilasciato]

Lavoro in corso per la 1.6.1: le dimensioni dell'interfaccia. E' la seconda
meta' della segnalazione da cui e' nata la 1.6.0 - "renderla piu' piccola".
L'albero ha tolto lo scorrimento, non lo spazio: restavano i margini larghi di
ogni riquadro e un minimo di finestra che su uno schermo piccolo non si poteva
stringere.

### Aggiunto

- **Ingrandimento dell'interfaccia** a passi fissi (80%, 90%, 100%, 110%, 125%,
  150%), dalla scheda Configurazione o con `Ctrl++`, `Ctrl+-` e `Ctrl+0`. Passi
  invece di una percentuale libera: cosi' due macchine configurate "al 110%"
  mostrano davvero la stessa cosa, e la tastiera arriva sempre sugli stessi
  valori.
- **Modalita' compatta**, che stringe lo spazio intorno ai contenuti **senza
  rimpicciolire il testo**: sono due esigenze diverse, e chi vuole piu' righe
  per schermata non sempre vuole anche caratteri piu' piccoli. L'albero dei
  risultati passa da 26 a 20 pixel di riga, cioe' da 16 a 21 righe per
  schermata; con l'ingrandimento all'80% si arriva a 24.

### Cambiato

- **Il minimo della finestra segue l'ingrandimento.** Era fisso a 800x500: chi
  rimpiccioliva l'interfaccia per starci dentro su uno schermo piccolo trovava
  poi la finestra che non si stringeva oltre. All'80% il minimo diventa 640x400,
  e comunque mai piu' dello schermo disponibile - al 150% il minimo teorico
  supererebbe l'altezza di parecchi portatili.
- **Le misure dei fogli di stile si riscalano al volo**, invece di diventare
  altrettanti segnaposto: i due QSS hanno una trentina di valori in px, e
  tenerli allineati a mano fra due fogli sarebbe stato un lavoro ricorrente.
  Le righe degli elenchi si stringono piu' del resto, perche' un bottone con il
  40% del margine diventa difficile da colpire e una riga no; larghezze e
  altezze delle caselle di spunta non si stringono affatto, che sono bersagli
  da cliccare.

## [1.6.0] - 2026-12-10

L'albero dei risultati. La segnalazione da cui parte e' "quando l'applicativo
fa grandi confronti si deve scorrere molto". Era vero: 850 differenze erano
850 righe tutte allo stesso livello, e per sapere quali tabelle fossero
toccate bisognava percorrerle una per una.

### Aggiunto

- **Le differenze di uno stesso oggetto stanno sotto una riga sola.**
  L'albero ha tre livelli - sezione, oggetto, differenze - e un oggetto con
  una differenza sola non diventa un gruppo, perche' una riga da aprire che
  ne contiene una e' solo un clic in piu'. Su un confronto da 848 differenze
  si scorrono 68 righe invece di 848, e ogni gruppo dice quante ne contiene e
  in che verso (`-> 9  != 5`) senza bisogno di aprirlo. Sotto le 200
  differenze l'albero parte tutto aperto, come prima: li' il raggruppamento
  aiuta poco.
- **Filtri per verso e per tipo di oggetto**, accanto a quello di testo. "Cosa
  manca in produzione" era la domanda piu' frequente davanti a un confronto
  grande e si poteva solo leggere le frecce una per una. I tre interruttori
  (`<-`, `->`, `!=`) si combinano con il menu dei tipi, che elenca i tipi
  trovati davvero in quel confronto e non tutti quelli possibili.
- **Ordinamento cliccando l'intestazione di una colonna.** Si ordina dentro
  ogni genitore, non globalmente: le sezioni restano sezioni e le differenze
  restano attaccate al loro oggetto. Un terzo clic torna all'ordine dello
  schema, che e' quello in cui il confronto le ha trovate.
- **Pannello del dettaglio** (Ctrl+D), accanto all'albero. La colonna
  "Dettaglio" tronca e lascia il resto al suggerimento del mouse: per la
  definizione di una vista o un vincolo CHECK lungo non basta, e passare il
  mouse su cento righe per leggerle non e' un modo di lavorare. Resta aperto
  o chiuso come lo si lascia.
- **Alt+Giu' e Alt+Su' passano da una differenza all'altra**, saltando le
  intestazioni e aprendo i gruppi chiusi invece di scavalcarli. Piu' due
  comandi per aprire e chiudere tutti i gruppi insieme.
- L'apertura di un gruppo e' animata: su un albero a tre livelli dice da dove
  arrivano le righe comparse.
- **Database di prova in locale** (`docker/`, `tools/ambienti_prova.py`): i
  quattro motori nelle stesse immagini della CI, piu' SQLite, con due ambienti
  popolati e undici differenze volute. Serve per provare l'applicazione su
  schemi veri senza toccare le connessioni di lavoro, e per far girare in
  locale i test di integrazione, che senza database vengono saltati. Prima gli
  unici motori veri erano quelli della CI, cioe' si scopriva a cose fatte.

### Cambiato

- **I dati dell'albero stanno in un modello** (`diffdb/results_model.py`), non
  piu' dentro gli item della vista. Non e' un riordino di cortesia: filtrare
  per tre criteri, raggruppare e ordinare dentro gli item avrebbe voluto dire
  scrivere ogni cosa due volte, una per i dati e una per il ridisegno, ed e'
  da quel groviglio che venivano i blocchi corretti nella 1.5.1. Di
  conseguenza il numero dei selezionati e' un contatore invece che una
  scansione: spuntare una sezione da 3.000 righe aggiorna il pulsante una
  volta sola, e non e' piu' possibile riscrivere il codice in modo che ricada
  nel comportamento quadratico.
- **Dentro un gruppo la riga non ripete il nome dell'oggetto**: sotto
  "anagrafica_clienti" si legge "codice_fiscale", non
  "anagrafica_clienti.codice_fiscale". Il filtro continua a cercare nel nome
  intero.
- **Le larghezze iniziali delle colonne sono proporzioni fisse** invece di
  essere misurate sul contenuto. Il contenuto sbagliava in due modi opposti:
  la definizione di una vista chiedeva 1.500 pixel per il "Dettaglio" e
  schiacciava tutto il resto al minimo leggibile, mentre una colonna che in
  quel momento mostrava solo intestazioni di gruppo ne chiedeva dodici. Quello
  che si trascina a mano resta salvato come prima.

### Corretto

- **Un gruppo con una differenza sola diceva "1 differenze".** E' la prima
  riga che si legge aprendo una sezione, e si legge come un errore del
  programma. Ora sono due frasi distinte, anche in inglese.
- **Il suggerimento degli interruttori del verso diceva "Mostra solo questo
  verso"**, che non dice ne' quale verso ne' che cosa sia un verso. Ora nomina
  l'ambiente: "Mostra solo quello che manca in PROD". Finche' un confronto non
  e' stato fatto parla del primo e del secondo ambiente, e dopo un confronto
  senza differenze i nomi vengono aggiornati invece di restare quelli di
  prima.

## [1.5.1] - 2026-12-08

Nessuna differenza viene letta o scritta in modo diverso: questa versione
corregge soltanto tempi e blocchi. Sono due ricalcoli dentro un ciclo, trovati
misurando e non per segnalazione, piu' una selezione che agiva anche su quello
che il filtro nascondeva.

### Corretto

- **Il confronto di uno schema grande impiegava venti volte il tempo
  necessario.** `Snapshot.tables` rifiltrava tutto il metadata a ogni accesso,
  e ogni dato che il confronto chiede di una tabella - colonne, indici, chiave
  primaria, commenti, chiavi esterne, vincoli - passa da la'. Su 1500 tabelle
  quel dizionario veniva ricostruito 21.000 volte e il filtro delle regole
  chiamato 31,5 milioni di volte: 11,7 secondi su 12,3 di confronto. Ora il
  risultato si tiene da parte finche' il metadata e le regole non cambiano.
  Misurato su 2000 tabelle da 20 colonne: **8,85 s -> 0,41 s**; su 500 tabelle
  0,54 s -> 0,07 s. Il tempo cresceva col quadrato delle tabelle, adesso in
  proporzione. **Vale anche per la riga di comando e per la CI**, non solo per
  l'interfaccia. **Affetti: dalla 1.3.0 alla 1.5.0.**
- **"Seleziona tutto" e "Deseleziona" congelavano la finestra.** Ogni riga
  cambiata faceva ricontare da capo tutte le righe dell'albero, per aggiornare
  il numero sul pulsante di export: spuntare una sezione da 5.000 differenze
  costava **19,4 secondi** di finestra bloccata, e su 20.000 differenze circa
  cinque minuti. Ora il conteggio si rifa' una volta per raffica di
  cambiamenti: **0,03 s su 5.000 righe, 0,08 s su 20.000**. La stessa cosa
  valeva cliccando la casella di una sezione, non solo i due pulsanti.
  **Affetti: dalla 1.3.0 alla 1.5.0.**
- **Con un filtro attivo, "Seleziona tutto" spuntava anche le righe
  nascoste.** Filtravi a dodici righe, premevi il pulsante e lo script usciva
  con decine di migliaia di oggetti che non avevi mai visto; il contatore sul
  pulsante li contava tutti, quindi non c'era modo di accorgersene prima di
  aprire il file. Ora il filtro e' il sottoinsieme su cui si lavora: la
  selezione in blocco e l'export riguardano le righe visibili, e accanto al
  filtro c'e' scritto quante righe sta mostrando su quante.
- **La scrittura del report Excel e degli script SQL bloccava la finestra.**
  Su un confronto grande sono secondi, passati senza un segno di vita e senza
  sapere se stesse lavorando o si fosse piantata. Ora la scrittura sta su un
  thread suo, come il confronto: i pulsanti si spengono, una riga dice cosa
  sta facendo, e un errore di scrittura (file aperto in Excel, disco pieno,
  permessi) arriva come messaggio invece di restare appeso.
- Tre dettagli dello stesso giro: il filtro aspetta la fine della digitazione
  quando le righe sono piu' di 2.000 (sotto resta immediato, perche' aspettare
  sarebbe solo lentezza percepita); l'albero non misura piu' l'altezza di ogni
  riga per sapere quanto e' alta la prima; i colori del tema si prendono una
  volta per riempimento invece di costruirne tre per riga.

### Cambiato

- Le righe che il filtro nasconde non vengono piu' esportate ne' accettate,
  anche se erano spuntate prima di filtrare: quello che si esporta e' quello
  che si vede. Togliendo il filtro tornano spuntate come erano.

## [1.5.0] - 2026-11-20

### Corretto

- **Un confronto con una vista grande falliva del tutto**, con l'errore
  `Maximum number of tokens exceeded (10000)`. Non falliva la singola vista:
  falliva l'intero confronto, perche' l'eccezione saliva fino
  all'interfaccia. Il limite e' una difesa anti-DoS di `sqlparse`, che
  scatta quando raggruppa i token in un albero; bastano ~700 colonne per
  superarlo. Di quell'albero la normalizzazione non usava niente - le
  servono i token appiattiti - percio' ora si rivolge direttamente al lexer,
  che non ha limite ed e' anche piu' rapido. **Affetti: 1.4.2 e 1.4.3**,
  dove la normalizzazione e' passata ai token; prima si lavorava sul testo e
  il problema non c'era. Se un confronto ti e' fallito con quel messaggio,
  rifallo.
- **Nessuna singola istruzione puo' piu' far fallire un confronto.** Se la
  normalizzazione salta per un motivo imprevisto, si ripiega sul confronto
  della sola spaziatura invece di propagare l'errore. Quel ripiego non
  uniforma le maiuscole, percio' al massimo produce un falso allarme, mai il
  silenzio su una differenza vera.
- **Un carattere di controllo in un solo valore faceva perdere tutto il
  report Excel.** Il formato .xlsx non li ammette e openpyxl sollevava
  `IllegalCharacterError`: bastava uno, arrivato da un default o da un CHECK,
  per non ottenere nessun file. Ora si sostituiscono con il carattere di
  sostituzione Unicode, visibile nel foglio, e il report si scrive.
- **Le celle troppo lunghe venivano tagliate in silenzio.** Il limite di
  32767 caratteri per cella e' del formato e non si puo' aggirare, ma la coda
  spariva senza avviso. Ora il taglio e' dichiarato nella cella, con la
  lunghezza originale: un report che perde pezzi senza dirlo e' peggio di uno
  che lo scrive.
- **Il confronto taceva su sei differenze vere.** Sono state trovate con un
  esame del motore, non da una segnalazione, e hanno tutte la stessa forma: la
  firma di un oggetto ometteva un dato che il catalogo aveva gia' fornito,
  percio' due oggetti diversi risultavano identici. Per uno strumento di diff
  e' il guasto peggiore: chi legge "nessuna differenza" si fida e non
  controlla. **Riguarda tutte le versioni precedenti.** Se hai confrontato
  ambienti dove questi aspetti contano, vale la pena rifare il confronto.
  - **I parametri dei tipi che appartengono a un dialetto non si
    confrontavano.** La firma usava `str()`, che li perde: su Oracle
    `NUMBER(10,2)` e `NUMBER(38,0)` davano entrambi `NUMBER`, quindi una
    colonna numerica allargata o con meno decimali non risultava diversa -
    e `NUMBER` e' *il* tipo numerico di Oracle. Lo stesso su MySQL con le
    etichette di `ENUM` e `SET` e con `UNSIGNED`, e sui tipi temporali con la
    precisione dei secondi dei tre motori. Ora la firma e' quella che il
    dialetto scrive davvero, come faceva gia' la generazione del DDL: il dato
    c'era, il confronto non lo usava. Fra ambienti di motori diversi resta la
    forma generica, perche' le forme native non sono confrontabili
    (`VARCHAR(50)` contro `VARCHAR2(50 CHAR)`) e darebbero una differenza su
    ogni colonna. I tipi generici (`VARCHAR`, `CHAR`, `NUMERIC`) non erano
    toccati.
  - **Le etichette di un `ENUM` non distinguevano le maiuscole**, perche' la
    firma veniva messa in maiuscolo per intero. Ora il maiuscolo si ferma agli
    apici, per lo stesso motivo per cui `normalize_sql` lascia intatte le
    stringhe.
  - **Le azioni delle chiavi esterne non si confrontavano mai.**
    `ON DELETE CASCADE` contro `ON DELETE RESTRICT` cambia cosa succede ai
    dati, e non compariva. (SQLite non le riflette, quindi la' restano
    invisibili comunque.)
  - **Degli indici sfuggivano l'ordinamento e la condizione.** Un indice
    `(a DESC)` risultava identico a `(a)`, e un indice parziale
    `WHERE stato = 'x'` identico a uno pieno sulle stesse colonne.
  - **Delle sequenze, `MINVALUE` e `MAXVALUE` venivano letti dal catalogo e
    poi ignorati**: tetto 1000 e tetto 9999999999 risultavano identici.
  - **Quando il catalogo delle sequenze non risponde**, i valori restavano
    quelli predefiniti e venivano confrontati come se fossero veri: il
    verdetto era casuale - una differenza che nessuno aveva verificato, o il
    silenzio su una differenza che non si era in grado di vedere. Ora si
    dichiara che non sono stati confrontati.
- **I commenti di tabelle e colonne non si confrontavano mai.** Il commento del
  catalogo e' quello che un collega legge per capire a cosa serve una tabella o
  cosa significa una colonna (`A=attivo, S=sospeso`): due ambienti che la
  documentano in modo diverso, o uno dei due che non la documenta affatto,
  risultavano identici. Ora si confrontano, e lo script di allineamento li
  sistema con `COMMENT ON` dove il motore lo permette. Dove i commenti non
  esistono (SQLite) o non sono stati letti non si confrontano, invece di
  dichiarare cancellato ogni commento dell'altro ambiente.
- **Lo stato dei trigger non si confrontava.** Un trigger disattivato ha lo
  stesso `CREATE` di uno attivo ma non scatta: due ambienti con lo stesso
  codice si comportavano in modo diverso e il confronto non lo vedeva. Ora
  si legge da ogni catalogo (`tgenabled`, `status`, `is_disabled`) e lo
  script lo allinea con `ENABLE`/`DISABLE`. Su MySQL e SQLite un trigger non
  si disattiva: la' non c'e' stato da leggere, e "non si sa" non viene
  confrontato con "attivo".
- **Il default `'0'` risultava uguale al default `0`.** La normalizzazione
  toglieva gli apici esterni sempre, percio' il testo `'0'` di una colonna
  `VARCHAR` e il numero `0` di una colonna numerica diventavano la stessa
  cosa. Gli apici attorno a un numero sono l'unica cosa che distingue i due
  casi e ora restano; attorno a un testo si tolgono come prima, perche'
  servono a confrontare fra dialetti che li scrivono in modo diverso.
- **Lo stesso numero scritto `-1` o `- 1` risultava diverso.** Un falso
  allarme, non un silenzio: il lexer legge `-1` come un numero solo e `- 1`
  come due token, percio' bastava un editor che aggiunge uno spazio - o un
  `saldo-1` scritto senza spazi contro un `saldo - 1` - per vedere comparire
  una differenza che non c'era.
- **Una sola tabella illeggibile faceva fallire la lettura di tutto
  l'ambiente.** La riflessione era una sola istruzione per tutte le tabelle:
  bastava una tabella con un riferimento rotto, un tipo che il dialetto non sa
  ricostruire o un permesso che manca, e non si otteneva nessun confronto -
  nemmeno sulle tabelle sane, comprese quelle che venivano dopo nella lettura.
  Ora, quando la lettura in blocco fallisce, si riparte una tabella alla
  volta: quelle che si leggono si confrontano, e quelle che restano fuori
  vengono dichiarate nel report e nello script come non confrontate. "Non
  l'ho letta" e "non c'e'" sono due cose diverse, e la seconda sarebbe una
  bugia.

### Cambiato

- **Il formato degli snapshot passa alla versione 2**, per contenere le azioni
  delle chiavi esterne, i dettagli degli indici, il marchio sui valori delle
  sequenze non letti, i commenti di tabelle e colonne, lo stato dei trigger e
  le tabelle che non si sono potute leggere. Gli snapshot salvati prima si
  rileggono senza problemi, ma di quegli aspetti non contengono nulla:
  confrontandoli con un database letto dal vivo vengono saltati e il log lo
  dice, invece di far comparire differenze che vengono dal file e non dai
  database. Rigenerali per averli. Un file scritto da questa versione **non si apre con
  una DiFFDB precedente**, che lo dira' chiedendo di aggiornare. Per questo la
  versione passa a 1.5.0 e non a 1.4.4: non e' solo una correzione, cambia
  cosa i file contengono e cosa le versioni precedenti sanno leggere.
- **`--verify` dice quando l'impronta non e' confrontabile**, invece di
  rispondere "l'ambiente e' CAMBIATO". L'impronta riassume tutto quello che
  lo snapshot contiene: con il formato 2 contiene piu' cose, percio' la stessa
  impronta dello stesso ambiente immobile viene diversa da quella scritta in
  uno script generato prima. Rispondere "cambiato" sarebbe stato un falso
  allarme che insegna a non fidarsi del controllo. Ora lo script porta in
  testa anche *come* l'impronta e' stata calcolata, e verificarne uno
  generato da una versione precedente lo dice chiaramente e chiede di
  rigenerarlo. **Gli script generati fino alla 1.4.3 vanno rigenerati per
  poter essere verificati**; eseguirli resta possibile come prima.
- **Lo script di allineamento dichiara le differenze di attributo** invece di
  saltarle. Questi oggetti esistono in entrambi gli ambienti e combaciano per
  colonne, percio' la generazione non li vedeva e l'utente trovava la
  differenza nel report ma niente nello script. Allinearli richiede di
  eliminarli e ricrearli, cosa che dipende dalla finestra di manutenzione:
  lo script lo scrive e lascia decidere, come fa per la chiave primaria.
- **L'identita' di indici e chiavi esterne resta quella di prima** (colonne,
  unicita', bersaglio) e i nuovi attributi si confrontano a parte, come si fa
  per il tipo di una colonna. La firma e' anche la chiave con cui la
  generazione degli script ritrova l'oggetto da ricreare: arricchirla avrebbe
  trasformato un attributo cambiato in "oggetto assente qui e presente la'" e
  avrebbe potuto far smettere di funzionare quella ricerca in silenzio.

## [1.4.3] - 2026-11-20

### Corretto

- **L'export Excel non funzionava negli eseguibili e negli installer.** Dopo
  aver scelto la cartella di destinazione l'app diceva che mancava `pandas` e
  consigliava `pip install diffdb[report]`, un consiglio inutile: `pandas` era
  nel pacchetto. Il modulo rotto era `numpy`, impacchettato a meta'
  (`No module named 'numpy._core._exceptions'`), e `pandas` non parte senza
  `numpy`, percio' l'app riportava il sintomo sbagliato.
  La causa sta nelle dipendenze: `numpy` era l'unica del bundle lasciata
  libera, percio' e' salita da sola fino alla 2.5.5, oltre quello che l'hook
  di PyInstaller 6.11.1 — fissato da fine 2024 — sa impacchettare. Nessuno ha
  cambiato il codice: si e' rotto quando `numpy` ha pubblicato la 2.5.
  **Affetti: tutti gli eseguibili e installer fino alla 1.4.2.** Chi installa
  con `pip` non era toccato.
- **Le tabelle non seguivano la finestra.** Restavano della larghezza iniziale,
  lasciando spazio vuoto a destra quando la finestra veniva allargata. Ora le
  colonne si adattano alla finestra a ogni dimensione, e quello che si regola a
  mano conta come proporzione, percio' la regolazione sopravvive al
  ridimensionamento. Se le colonne eccedono lo spazio compare la barra di
  scorrimento orizzontale.

### Cambiato

- **`numpy` fissato e PyInstaller portato alla 6.21.0.** Una dipendenza
  indiretta lasciata libera che scivola oltre lo strumento di build fissato
  rompe il pacchetto senza che una riga di codice cambi. Il pin e' doppio:
  2.3.1 da Python 3.11 in su, 2.2.6 sotto, perche' la 2.3 non sta piu' su
  3.10.
- **L'autodiagnosi `--selftest` controlla anche `numpy`, `pandas` e
  `openpyxl`**: avrebbe intercettato questo guasto prima del rilascio, come ha
  fatto per Oracle e per il pacchetto macOS.

### Rimosso

- **`diffdb/utils/tableUtilities.py`**, codice morto: nessun modulo lo
  importava e serviva a un'idea mai collegata all'app (confrontare due script
  DDL senza database). Resta nella storia del repository.

## [1.4.2] - 2026-11-19

### Corretto

- **Il confronto nascondeva differenze vere dentro le stringhe.** La
  normalizzazione metteva tutto in minuscolo prima di confrontare, percio' un
  default `'Mario'` e un default `'mario'` risultavano identici e la
  differenza non compariva affatto; stesso effetto sugli identificatori
  quotati, dove `"Col"` e `"col"` sono due colonne diverse. Ora stringhe e
  identificatori quotati restano intatti. **Riguarda viste, default e CHECK**,
  cioe' tutto quello che passa da quella funzione. Tacere su una differenza
  reale e' il guasto peggiore per uno strumento che serve a essere creduto:
  se hai confrontato ambienti dove la distinzione fra maiuscole e minuscole
  conta, vale la pena rifare il confronto.
- **Restavano invece falsi allarmi sulla formattazione** che la stessa
  funzione prometteva di assorbire: spazio prima della virgola, spazi attorno
  agli operatori, commenti aggiunti da un editor. L'indentazione era gia'
  gestita. Il confronto ora lavora sui token e non sul testo.
- **Le parentesi esterne venivano tolte male**: il controllo guardava solo i
  caratteri agli estremi, percio' riduceva `(a) or (b)` a `a) or (b`. Ora si
  togliono solo quando la parentesi iniziale si chiude all'ultimo carattere.
- **Le colonne non si potevano ridimensionare trascinandole.** Nella tabella
  delle connessioni per niente; nell'albero dei risultati l'ultima era
  bloccata, e le larghezze sistemate a mano venivano buttate via a ogni
  confronto.

### Aggiunto

- **Colonna "Tipo" nei risultati**: dentro "Indici, chiavi e vincoli"
  finivano insieme indici, chiavi primarie, chiavi esterne, vincoli di
  unicita' e CHECK, e si leggeva il nome ma non di quale dei cinque si
  trattasse. Il dato c'era gia' nel report Excel.
- **La finestra si ridimensiona da tutti e otto i bordi**, non solo dalla
  presa in basso a destra, con il cursore della direzione. Lo esegue il
  sistema operativo, quindi con lo snap ai lati dello schermo.
- **Le larghezze delle colonne si ricordano** fra una sessione e l'altra, per
  tabella.

### Cambiato

- **Altezza minima della finestra da 600 a 500**: su uno schermo basso quella
  di prima costringeva a tenere la finestra piu' alta dello spazio utile.


## [1.4.1] - 2026-11-18

### Corretto

- **Le connessioni Oracle fallivano negli eseguibili e negli installer** con
  `DPY-3016: python-oracledb thin mode cannot be used because the cryptography
  package is not installed`. Il pacchetto `cryptography` c'era fra le
  dipendenze, ma non finiva nel bundle: `oracledb` lo importa (insieme a
  `uuid`, `secrets` e altri moduli standard) dall'interno della sua estensione
  compilata `thin_impl`, e l'analisi statica di PyInstaller non vede gli import
  che stanno in codice C. Ora vengono raccolti esplicitamente.
  **Affetti: tutti gli eseguibili e installer 1.4.0** — chi usa Oracle deve
  aggiornare. Chi installa con `pip` non era toccato.
- **Nel pacchetto macOS non funzionava nessuna connessione** a PostgreSQL,
  Oracle e SQL Server. Il wheel di `pymssql` si dichiara universal2 ma spedisce
  OpenSSL solo x86_64; PyInstaller appiattisce tutte le librerie native nella
  radice del bundle, dove quel `libssl.3.dylib` x86_64 vinceva sulla versione
  arm64 di `psycopg2` e rompeva a cascata `psycopg2`, il modulo `ssl` della
  libreria standard e quindi `oracledb`. Ora su macOS `pymssql` resta fuori dal
  pacchetto. **Affetti: i `.dmg` 1.4.0 e precedenti.**
  Scoperto dal nuovo `--selftest`, non da una segnalazione.

### Cambiato

- **SQL Server non e' piu' disponibile nel pacchetto macOS** (resta su Windows
  e Linux, e su macOS con `pip install 'diffdb[mssql]'`). Non e' una rinuncia:
  su macOS `pymssql` non riusciva a caricarsi comunque, e tenerlo dentro
  impediva anche a PostgreSQL e Oracle di funzionare. Scegliendo un database
  non disponibile ora si ottiene un messaggio che lo dice, invece di un
  `No module named ...`. Da rivedere quando il wheel a monte spedira' OpenSSL
  per arm64.

### Aggiunto

- **`--selftest`**: l'eseguibile controlla che i driver DB siano davvero dentro
  il bundle e lo riporta (`selftest-report.txt`). La CI lo esegue sul binario
  appena costruito, su tutti e tre i sistemi, e **ferma la release** se un
  driver manca. I test da sorgente non potevano accorgersene: nel venv di
  sviluppo quei moduli ci sono sempre, quindi restavano verdi anche con un
  eseguibile rotto.

## [1.4.0] - 2026-11-05

### Aggiunto

- **Editor dei filtri nella GUI** (scheda Scelta, pulsante *Filtri di
  confronto…*): includi solo / escludi tabelle, viste, sequenze e sinonimi per
  modello di nome, e spegni intere categorie. Scrive lo stesso
  `diffdb.rules.json` di CLI e CI, quindi un filtro impostato dall'interfaccia
  vale anche in pipeline. Prima i filtri si scrivevano solo a mano nel file.
- **Accetta le differenze dalla GUI** (scheda Risultati, pulsante *Accetta
  selezionate*): aggiunge le differenze note alla baseline, che da li' non
  vengono piu' mostrate finche' non cambiano. E' il semaforo verde/rosso di
  `--fail-on-diff`, ora raggiungibile senza passare dal terminale.
- **Controllo aggiornamenti in-app** (pulsante *ⓘ*): dice se c'e' una versione
  piu' nuova e apre la pagina delle release. Sempre su richiesta; l'opzione
  *Controlla all'avvio* e' spenta di default, perche' il programma gira anche su
  reti chiuse e non deve contattare la rete da solo.
- **Installer per ogni sistema**, allegati a ogni release oltre agli eseguibili
  portable: Windows (`DiFFDB-Setup-*.exe`, Inno Setup), macOS (`*.dmg`) e Linux
  (`*.AppImage`), con lo `SHA256SUMS` per verificare il download.

### Corretto

- Le stringhe di connessione **senza il suffisso del driver** (`oracle://`,
  `mysql://`, `mssql://`) ora usano il driver impacchettato (`oracledb`,
  `pymysql`, `pymssql`) invece del default di SQLAlchemy (`cx_oracle`, `mysqldb`,
  `pyodbc`), che non e' distribuito e faceva fallire il collegamento con "modulo
  mancante". Solo `postgresql://` funzionava gia'. Vale anche per i sinonimi
  (`cx_oracle` -> `oracledb`); le scelte esplicite valide si rispettano.

## [1.3.0] - 2026-10-31

### Aggiunto

- **Interfaccia ridisegnata, a due varianti.** *Moderna* (pulita, dark-first) e
  *Retro* (terminale/TUI: font a blocchi, spigoli vivi, titoli incisi sul
  bordo), ognuna in **chiaro e scuro**. Si cambiano a caldo dalla barra del
  titolo e la scelta e' salvata in `diffdb.ini`. Lo stile vive in `theme.py`
  (token) + due fogli QSS riempiti a runtime: la tavolozza sta in un posto
  solo e l'applicazione non e' stata riscritta, perche' era gia' stilizzata per
  proprieta' QSS.
- **Colore dell'interfaccia scelto dall'utente** (preset o selettore libero):
  non tinge solo i pulsanti ma **l'intero tema** — fondi, bordi, testi — a
  parita' di luminosita', cosi' il contrasto resta WCAG AA qualunque colore si
  scelga. I colori semantici del diff restano distinti.
- **Schermate dedicate** per avanzamento, errore e "nessuna differenza", al
  posto delle finestre di dialogo: la schermata d'errore mostra il messaggio
  (mascherato) e le azioni per rimediare (riprova, modifica connessione).
- **Nuovo logo**: un Delta a tre strati (la differenza, e i livelli di un
  database), in due stili dello stesso marchio — trapezi lisci nella Moderna,
  blocchi pixel nel Retro. Disegnato a runtime col gradiente del tema, quindi
  segue variante e colore come il resto; piu' `logo.ico` multi-size per
  finestra, taskbar ed eseguibile.
- **README in inglese** (`README.en.md`), con selettore di lingua in testa a
  entrambi.
- **Vincoli CHECK** nel confronto: quarto tipo di vincolo dopo indici, foreign
  key e unique. Si confrontano per condizione normalizzata, non per nome — i
  nomi sono spesso autogenerati dal motore e cambiano da un ambiente
  all'altro. Generazione e annullamento seguono lo stesso schema degli altri
  vincoli (MySQL ha una sintassi propria per toglierli, `DROP CHECK`, diversa
  da `DROP CONSTRAINT`). Letti su tutti e quattro i motori veri: su SQL
  Server con una query diretta sul catalogo di sistema, perche' il driver
  `pymssql` non implementa affatto la riflessione dei CHECK in SQLAlchemy. Su
  SQLite la lettura resta disattivata: la riflessione e' inaffidabile anche
  con un solo vincolo.
- **Timeout di interrogazione** (60 secondi, oltre a quello di connessione
  gia' esistente): protegge da una query che si blocca *dopo* essersi
  connessa, non solo durante la connessione. Un secondo per driver: pymssql ha
  un vero timeout per chiamata passato in connessione, oracledb lo stesso
  concetto come proprieta' impostata sulla connessione appena aperta,
  PostgreSQL e MySQL usano una variabile di sessione impostata a ogni nuova
  connessione fisica. Verificato sui quattro motori, incluso il caso che una
  prima versione perdeva in silenzio: il timeout doveva reggere anche al
  secondo prestito della stessa connessione dal pool, non solo al primo (e su
  Oracle, il caso che passare `call_timeout` come argomento di connessione
  invece che come proprieta' post-connessione rompeva la connessione stessa).
- **`--dry-run`**: mostra le differenze come sempre ma non scrive niente su
  disco — nessuno script, nessun Excel, nessuno snapshot, nessuna regola
  accettata. Utile per vedere cosa farebbe un comando prima di lasciarlo
  toccare il filesystem, specialmente in pipeline.
- **`--json`**: le differenze in un oggetto JSON su stdout invece del
  riepilogo testuale, con chiavi stabili in inglese pensate per essere lette
  da un altro programma. Si combina con `--dry-run` e `--fail-on-diff`.
- **Trigger** nel confronto: nessun dialetto li riflette via SQLAlchemy,
  l'Inspector non ha nemmeno un metodo per elencarli. Letti con il modo
  nativo di ogni motore di ricostruire il CREATE TRIGGER completo
  (`pg_get_triggerdef`, `DBMS_METADATA.GET_DDL`, `sys.sql_modules`, `SHOW
  CREATE TRIGGER`). Confronto e allineamento sempre DROP + CREATE, mai
  CREATE OR REPLACE: MySQL non lo supporta per i trigger in nessuna versione.
  Limite noto: su PostgreSQL e Oracle il corpo che conta e' spesso nella
  funzione/procedura richiamata, non nel testo del trigger — confrontare
  anche quelle e' un lavoro a parte, non ancora fatto.
- **Stored procedure e funzioni** nel confronto: stesso principio dei
  trigger, stesso DROP + CREATE sempre. Solo le routine standalone, non i
  membri di un package Oracle. Su PostgreSQL una funzione puo' essere
  sovraccaricata: il DROP indica anche gli argomenti
  (`pg_get_function_identity_arguments`), non solo il nome. Chiude (in parte)
  il limite dei trigger appena sopra: la funzione richiamata da un trigger
  ora si confronta anche lei, non solo il legame col trigger.

### Corretto

- L'albero dei risultati non e' piu' quadratico nel numero di differenze:
  passare il genitore al costruttore di ogni riga, una alla volta, e'
  quadratico in Qt. Su 100.000 differenze si passa da 7-8 secondi di
  interfaccia bloccata a poco piu' di uno, costruendo le righe senza genitore
  e attaccandole tutte insieme.
- `--accept` non muta piu' sul posto `rules.NESSUNA`: e' un singleton
  condiviso da tutto il processo, usato come regole predefinite in una
  dozzina di firme di funzione. Mutarlo inquinava ogni chiamata successiva
  che ricadeva sullo stesso default per il resto del processo — invisibile
  in CLI (un processo per comando), ma reale nella GUI, che resta aperta e
  richiama le stesse funzioni piu' volte. Scoperto da un test di `--dry-run`
  che si e' trovato le regole di un test precedente.

## [1.2.0]

### Aggiunto

- **Snapshot su file** (`--snapshot`): la struttura di un ambiente si congela in
  JSON e si riconfronta piu' avanti. Sblocca la drift detection, la baseline
  versionata in git e il confronto offline. Uno snapshot riletto genera lo
  script di allineamento come se fossi connesso.
- **Regole di confronto** (`diffdb.rules.json`): filtri per modello di nome,
  applicati prima della lettura, piu' una baseline di differenze accettate
  (`--accept`). E' quello che rende `--fail-on-diff` utilizzabile in pipeline su
  uno schema che parte gia' con differenze note.
- **Password nel portachiavi del sistema operativo** (`--set-password`): nel file
  delle connessioni resta il segnaposto `${keyring}`. Con
  `DIFFDB_REQUIRE_SECRET_REFS=1` le password in chiaro vengono rifiutate.
- **Tracciabilita' degli script**: ogni `.sql` porta versione, data, autore e
  l'impronta dei due ambienti. `--verify` dice se l'ambiente e' cambiato dopo la
  generazione, cioe' se lo script e' ancora valido.
- **Suite di integrazione** sui motori veri (PostgreSQL, MySQL, SQL Server,
  Oracle) con lo stesso contratto degli unitari: confronta, genera, esegue,
  riconfronta.
- **Test della connessione** nell'interfaccia: dice dialetto, versione, quante
  tabelle vede e se lo schema indicato esiste.
- **Interfaccia in italiano e inglese**, con selettore della lingua.
- **Pacchetto installabile**: `pip install diffdb`, comandi `diffdb` e
  `diffdb-gui`.
- Lettura dei due ambienti **in parallelo**, timeout di connessione e pulsante
  **Annulla**.
- File di log con rotazione, con le connection string mascherate.
- **Script di annullamento** (`annulla_<ambiente>.sql`) accanto a ogni script di
  allineamento: disfa quello che il primo ha fatto. Verificato sui quattro
  motori veri — si allinea, si disfa, e l'impronta dell'ambiente torna
  identica.

### Modificato

- `src/`, `config/` e `utils/` sono diventati un unico pacchetto **`diffdb/`**:
  erano nomi generici che, installati in un ambiente condiviso, collidono.
  Gli import cambiano da `src.x` a `diffdb.x`.
- Le tabelle nuove si creano in **ordine di dipendenza**, e lo script si apre in
  transazione dove il database sa annullare un DDL.
- Interfaccia ridisegnata: la direzione del confronto e' esplicita, i risultati
  hanno un riepilogo con i conteggi, la finestra si ridimensiona.
- Le password nella tabella delle connessioni mostrano **dove stanno davvero**.

### Corretto

- Il cambio di tipo non perde piu' il `NOT NULL` su MySQL e SQL Server, che
  riscrivono la colonna da capo. Su Oracle il vincolo si riafferma solo quando
  cambia davvero, perche' ripeterlo solleva ORA-01442.
- Gli `ALTER TABLE` generati sono **qualificati con lo schema**: senza, finivano
  sulla tabella omonima dello schema di default dell'utente connesso.
- Una chiave primaria intera non diventa piu' `SERIAL` quando la tabella viene
  ricreata da uno snapshot: PostgreSQL le avrebbe aggiunto una sequenza e un
  default che l'originale non ha.
- La finestra si puo' ridimensionare: il layout dichiarava minimo e massimo
  uguali.
- Contrasto dei colori portato a WCAG AA, e la direzione di una differenza non
  e' piu' affidata al solo colore.
- Le viste di MySQL non vengono piu' avvolte in un secondo `CREATE VIEW`: MySQL
  restituisce la definizione completa, con `ALGORITHM` e `DEFINER` fra `CREATE`
  e `VIEW`, e l'intestazione non veniva riconosciuta.
- I tipi di SQL Server con collation non rompono piu' l'`ALTER TABLE`: `str()`
  li rende con le virgolette (`COLLATE "SQL_Latin1_..."`) e il server le
  rifiuta. Lo snapshot ora tiene separata la forma per il confronto da quella
  per il DDL.

  Entrambi trovati dalla prima esecuzione della CI di integrazione sui motori
  veri: PostgreSQL passava da sempre, MySQL e SQL Server no, e senza eseguirli
  non c'era modo di accorgersene.

## [1.1.0] e precedenti

Vedi la storia dei commit. Da questa versione il diario viene tenuto.
