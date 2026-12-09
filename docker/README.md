# Database di prova in locale

I quattro motori che DiFFDB sa confrontare, in container, piu' SQLite che e'
un file e non ha bisogno di niente. Servono a due cose diverse:

- **provare l'applicazione a mano** su schemi veri, invece che su SQLite;
- **far girare i test di integrazione**, che senza database vengono saltati
  (sono 60 della suite).

## Prima volta

Serve [Docker Desktop](https://www.docker.com/products/docker-desktop/) (su
Windows vuole WSL2) con **almeno 6 GB** di memoria concessi: SQL Server ne
chiede 2 per conto suo e sotto quella soglia parte e muore dopo pochi secondi.

```sh
cd docker
docker compose up -d                       # tutti e quattro
docker compose up -d postgres mysql mssql  # senza Oracle, che e' il piu' pesante
```

La prima volta scarica circa 4 GB di immagini, di cui 2 solo Oracle. SQL
Server ci mette una ventina di secondi ad accettare connessioni dopo che il
container risulta avviato, Oracle un paio di minuti: e' normale, e lo script
qui sotto aspetta da solo.

## I due ambienti da confrontare

```sh
python tools/ambienti_prova.py
```

Crea su **ogni dialetto raggiungibile** due ambienti, `diffdb_pre` e
`diffdb_prod`, con le stesse tabelle e undici differenze volute: una tabella
di qua, una di la', una colonna che manca, un tipo cambiato, un default
cambiato, una colonna diventata obbligatoria, un indice, una chiave esterna,
un vincolo di unicita', un CHECK e una vista riscritta. Sono le categorie che
DiFFDB confronta: una prova a mano le tocca tutte invece di fermarsi alle
colonne mancanti.

Un dialetto il cui server non risponde viene **saltato con una riga che lo
dice**: e' il caso normale di chi ha avviato solo i container che gli servono.
Per rifare tutto da zero, `--pulisci` e poi di nuovo senza.

Lo script scrive `ambienti_prova/connections.json`, che e' esattamente il file
delle connessioni dell'applicazione. Per aprirla su questi ambienti **senza
toccare le connessioni vere**:

```powershell
$env:DIFFDB_PROVA_PWD = 'DiffDB_pw1!'
$env:DIFFDB_HOME = "$PWD\ambienti_prova"
python main.py
```

`DIFFDB_HOME` sposta tutta la configurazione (connessioni, preferenze) in
quella cartella: quello che c'e' nella tua resta dov'e'.

Dalla riga di comando, senza interfaccia:

```sh
python -m diffdb.cli "postgresql PRE" "postgresql PROD" --dry-run
```

## I test di integrazione

Le stesse variabili che imposta la CI, con la password di questo stack:

```powershell
$env:DIFFDB_TEST_POSTGRESQL_URL = 'postgresql+psycopg2://postgres:DiffDB_pw1!@localhost:5432/postgres'
$env:DIFFDB_TEST_MYSQL_URL      = 'mysql+pymysql://root:DiffDB_pw1!@localhost:3306/mysql'
$env:DIFFDB_TEST_MSSQL_URL      = 'mssql+pymssql://sa:DiffDB_pw1!@localhost:1433/master'
$env:DIFFDB_TEST_ORACLE_URL     = 'oracle+oracledb://system:DiffDB_pw1!@localhost:1521/?service_name=FREEPDB1'
python -m pytest tests/integration -v
```

Quei test si creano e si distruggono i propri database (`diffdb_test_svi` e
`diffdb_test_col`): non toccano gli ambienti di prova qui sopra, e si possono
lanciare con l'applicazione aperta.

## Spegnere

```sh
docker compose down       # spegne, i dati restano nei volumi
docker compose down -v    # spegne e cancella anche i dati
```

## Se qualcosa non va

| Sintomo | Causa quasi sempre |
| --- | --- |
| `mssql` riparte in continuazione | Memoria: ne vuole 2 GB, guarda le impostazioni di Docker Desktop |
| `port is already allocated` | Hai gia' un PostgreSQL o un MySQL tuo sulla stessa porta: cambia la porta di sinistra in `compose.yaml` |
| Oracle non risponde dopo un minuto | Normale la prima volta: `docker compose logs -f oracle` fino a "DATABASE IS READY TO USE" |
| `ModuleNotFoundError: pymssql` o simili | `pip install -r requirements-dev.txt` |

## Perche' questa password

Una sola per tutti e quattro i server, scritta in chiaro in `compose.yaml`:
sono database usa e getta su questa macchina, e una password sola vuol dire
una variabile d'ambiente sola. Rispetta le regole di SQL Server (maiuscola,
cifra, simbolo), che e' il piu' esigente dei quattro.

Nel file delle connessioni pero' **non ci finisce**: ci va il riferimento
`${DIFFDB_PROVA_PWD}`, che e' la forma che DiFFDB chiede anche per le
connessioni vere. Le porte sono legate a `127.0.0.1`, quindi i server non si
vedono dalla rete: un database con una password nota non deve essere
raggiungibile dal wifi di un bar.
