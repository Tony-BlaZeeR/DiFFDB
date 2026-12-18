"""Preferenze dell'interfaccia: lingua, geometria della finestra, ultima cartella.

Stanno in un `diffdb.ini` accanto a `connections.json`, non nel registro di
Windows: l'applicazione e' pensata per essere portabile, e portabile vuol dire
che tutto quello che la riguarda si copia insieme a lei. Anche `DIFFDB_HOME`
continua a funzionare.
"""


from diffdb import theme
from diffdb.paths import config_dir
from diffdb.qt import QtCore

NOME_FILE = "diffdb.ini"

CHIAVE_LINGUA = "interfaccia/lingua"
CHIAVE_VARIANTE = "interfaccia/variante"
CHIAVE_TEMA = "interfaccia/tema"
CHIAVE_ZOOM = "interfaccia/zoom"
CHIAVE_DENSITA = "interfaccia/densita"
CHIAVE_CARTELLA_OUTPUT = "percorsi/cartella_output"

# Dimensione e posizione in chiaro invece del blob di saveGeometry(): su una
# finestra senza cornice restoreGeometry() dice di aver funzionato e non
# funziona, e un .ini leggibile e' comunque piu' in linea con un'app portabile.
CHIAVE_LARGHEZZA = "interfaccia/larghezza"
CHIAVE_ALTEZZA = "interfaccia/altezza"
CHIAVE_X = "interfaccia/x"
CHIAVE_Y = "interfaccia/y"
CHIAVE_MASSIMIZZATA = "interfaccia/massimizzata"

# "auto" = come la lingua del sistema operativo.
LINGUA_AUTOMATICA = "auto"
LINGUE = {
    LINGUA_AUTOMATICA: "Come il sistema",
    "it": "Italiano",
    "en": "English",
}


def impostazioni() -> QtCore.QSettings:
    return QtCore.QSettings(str(config_dir() / NOME_FILE),
                            QtCore.QSettings.Format.IniFormat)


def lingua() -> str:
    return str(impostazioni().value(CHIAVE_LINGUA, LINGUA_AUTOMATICA))


def imposta_lingua(codice: str) -> None:
    impostazioni().setValue(CHIAVE_LINGUA, codice)


def variante() -> str:
    """Aspetto dell'interfaccia: 'moderna' o 'retro'."""
    valore = str(impostazioni().value(CHIAVE_VARIANTE, "moderna")).lower()
    return valore if valore in ("moderna", "retro") else "moderna"


def imposta_variante(nome: str) -> None:
    impostazioni().setValue(CHIAVE_VARIANTE, nome)


def tema() -> str:
    """Chiaro o scuro. Vale per entrambe le varianti (Moderna e Retro)."""
    valore = str(impostazioni().value(CHIAVE_TEMA, "scuro")).lower()
    return valore if valore in ("scuro", "chiaro") else "scuro"


def imposta_tema(nome: str) -> None:
    impostazioni().setValue(CHIAVE_TEMA, nome)


CHIAVE_ACCENTO = "interfaccia/accento"
ACCENTO_PREDEFINITO = "#6FA888"


def accento() -> str:
    """Colore dell'accento (#RRGGBB). Verde di default."""
    valore = str(impostazioni().value(CHIAVE_ACCENTO, ACCENTO_PREDEFINITO)).strip()
    return valore if valore.startswith("#") and len(valore) == 7 else ACCENTO_PREDEFINITO


def imposta_accento(colore: str) -> None:
    impostazioni().setValue(CHIAVE_ACCENTO, colore)


CHIAVE_AGGIORNAMENTI = "aggiornamenti/controlla_avvio"


def controlla_aggiornamenti_avvio() -> bool:
    """Se controllare la presenza di aggiornamenti all'avvio.

    Spento di default: DiFFDB puo' girare su reti chiuse e fa confronti offline,
    quindi non contatta la rete finche' l'utente non lo chiede esplicitamente.
    """
    return bool(impostazioni().value(CHIAVE_AGGIORNAMENTI, False, type=bool))


def imposta_controlla_aggiornamenti_avvio(attivo: bool) -> None:
    impostazioni().setValue(CHIAVE_AGGIORNAMENTI, bool(attivo))


CHIAVE_PANNELLO_DETTAGLIO = "interfaccia/pannello_dettaglio"


def pannello_dettaglio() -> bool:
    """Se il pannello del dettaglio, accanto all'albero dei risultati, e' aperto.

    Chiuso di default: ruba larghezza alla tabella, e serve a chi legge
    definizioni lunghe (viste, trigger, CHECK), non a chi scorre l'elenco.
    Chi lo apre pero' lo vuole aperto anche domani.
    """
    return bool(impostazioni().value(CHIAVE_PANNELLO_DETTAGLIO, False, type=bool))


def imposta_pannello_dettaglio(aperto: bool) -> None:
    impostazioni().setValue(CHIAVE_PANNELLO_DETTAGLIO, bool(aperto))


def geometria() -> dict | None:
    """Dimensione, posizione e stato della finestra, o None se non c'e' niente."""
    valori = impostazioni()
    larghezza = valori.value(CHIAVE_LARGHEZZA)
    altezza = valori.value(CHIAVE_ALTEZZA)
    if larghezza is None or altezza is None:
        return None
    try:
        return {
            "larghezza": int(larghezza),
            "altezza": int(altezza),
            "x": int(valori.value(CHIAVE_X, 0)),
            "y": int(valori.value(CHIAVE_Y, 0)),
            "massimizzata": str(valori.value(CHIAVE_MASSIMIZZATA, "false")).lower() == "true",
        }
    except (TypeError, ValueError):
        return None   # file scritto a mano e rovinato: si riparte dai valori di default


def imposta_geometria(larghezza: int, altezza: int, x: int, y: int,
                      massimizzata: bool) -> None:
    valori = impostazioni()
    valori.setValue(CHIAVE_LARGHEZZA, int(larghezza))
    valori.setValue(CHIAVE_ALTEZZA, int(altezza))
    valori.setValue(CHIAVE_X, int(x))
    valori.setValue(CHIAVE_Y, int(y))
    valori.setValue(CHIAVE_MASSIMIZZATA, "true" if massimizzata else "false")
    valori.sync()


# Larghezze delle colonne, una voce per tabella. Si tengono separate dalla
# geometria della finestra perche' il numero di colonne cambia fra una
# versione e l'altra: quando ne abbiamo aggiunta una, le larghezze salvate
# prima non combaciano piu' e vanno ignorate invece di applicate a caso.
CHIAVE_COLONNE = "interfaccia/colonne"


def larghezze_colonne(tabella: str, quante: int) -> list[int] | None:
    """Le larghezze salvate per quella tabella, o None se non si possono usare.

    Restituisce None anche quando il numero di colonne non combacia: succede
    dopo un aggiornamento che ne aggiunge una, e applicare la lista vecchia
    sposterebbe le larghezze sulle colonne sbagliate.
    """
    grezzo = impostazioni().value(f"{CHIAVE_COLONNE}/{tabella}")
    if not grezzo:
        return None
    try:
        larghezze = [int(pezzo) for pezzo in str(grezzo).split(",")]
    except (TypeError, ValueError):
        return None   # scritto a mano e rovinato: si riparte dal contenuto
    if len(larghezze) != quante or any(larghezza <= 0 for larghezza in larghezze):
        return None
    return larghezze


def imposta_larghezze_colonne(tabella: str, larghezze) -> None:
    valori = impostazioni()
    valori.setValue(f"{CHIAVE_COLONNE}/{tabella}",
                    ",".join(str(int(larghezza)) for larghezza in larghezze))
    valori.sync()


CHIAVE_ULTIMO_CONFRONTO = "ultimo_confronto"


def ultimo_confronto() -> dict | None:
    """L'ultimo confronto eseguito, per riproporlo dalla schermata iniziale."""
    valori = impostazioni()
    riferimento = valori.value(f"{CHIAVE_ULTIMO_CONFRONTO}/riferimento")
    da_allineare = valori.value(f"{CHIAVE_ULTIMO_CONFRONTO}/da_allineare")
    if not riferimento or not da_allineare:
        return None
    try:
        differenze = int(valori.value(f"{CHIAVE_ULTIMO_CONFRONTO}/differenze", 0))
    except (TypeError, ValueError):
        differenze = 0
    return {
        "riferimento": str(riferimento),
        "da_allineare": str(da_allineare),
        "differenze": differenze,
        "quando": str(valori.value(f"{CHIAVE_ULTIMO_CONFRONTO}/quando", "")),
    }


def imposta_ultimo_confronto(riferimento: str, da_allineare: str, differenze: int,
                             quando: str) -> None:
    valori = impostazioni()
    valori.setValue(f"{CHIAVE_ULTIMO_CONFRONTO}/riferimento", riferimento)
    valori.setValue(f"{CHIAVE_ULTIMO_CONFRONTO}/da_allineare", da_allineare)
    valori.setValue(f"{CHIAVE_ULTIMO_CONFRONTO}/differenze", int(differenze))
    valori.setValue(f"{CHIAVE_ULTIMO_CONFRONTO}/quando", quando)
    valori.sync()


def zoom() -> float:
    """Ingrandimento dell'interfaccia, uno dei theme.ZOOM_PASSI.

    Il valore che arriva dal .ini passa comunque da passo_zoom: il file e'
    scritto a mano piu' spesso di quanto si creda, ed e' anche quello che
    riporta dentro l'elenco un valore salvato da una versione precedente.
    """
    return theme.passo_zoom(impostazioni().value(CHIAVE_ZOOM, theme.ZOOM_PREDEFINITO))


def imposta_zoom(valore: float) -> None:
    impostazioni().setValue(CHIAVE_ZOOM, theme.passo_zoom(valore))


def densita() -> str:
    """'normale' o 'compatta': quanto spazio si lascia intorno ai contenuti."""
    valore = str(impostazioni().value(CHIAVE_DENSITA, theme.DENSITA_NORMALE)).lower()
    return valore if valore in (theme.DENSITA_NORMALE, theme.DENSITA_COMPATTA) \
        else theme.DENSITA_NORMALE


def imposta_densita(nome: str) -> None:
    impostazioni().setValue(CHIAVE_DENSITA, nome)


def cartella_output(predefinita: str = "") -> str:
    return str(impostazioni().value(CHIAVE_CARTELLA_OUTPUT, predefinita) or predefinita)


def imposta_cartella_output(percorso: str) -> None:
    impostazioni().setValue(CHIAVE_CARTELLA_OUTPUT, percorso)
