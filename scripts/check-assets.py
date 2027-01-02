#!/usr/bin/env python3
"""
check-assets.py — verifica che tutti i file referenziati in alcampetto.json
esistano davvero sul disco e stiano nella cartella del loro campetto, e che
ogni campetto abbia un id tutto suo.

A COSA SERVE
------------
Ogni campetto del dataset punta a immagini (e talvolta un file audio).
Quando si aggiunge un nuovo campetto, o si aggiornano le foto di uno esistente,
è facile dimenticare di caricare una foto o scrivere un refuso nel percorso.
Questo script scorre tutto alcampetto.json e segnala i file che mancano.

Segnala anche due errori tipici di quando si crea un campetto copiando il
blocco di un altro:

  - l'id è rimasto quello vecchio. Sul sito le due schede si vedrebbero
    entrambe, ma un clic sulle foto della seconda aprirebbe quelle della
    prima: il link #id porta sempre al primo campetto con quell'id;
  - un percorso è rimasto quello vecchio. Il file esiste, quindi non risulta
    mancante, ma la scheda mostrerebbe la foto di un altro campetto. Per
    questo ogni file deve stare in photos/<id>/ oppure in audio/<id>/, dove
    <id> è quello del suo campetto.

COME USARLO
-----------
Lanciare dalla radice del progetto:

    python3 scripts/check-assets.py

Se tutto va bene, stampa un riepilogo e termina con exit code 0.
Se trova file mancanti, file fuori cartella o id ripetuti, li elenca (e dice
dove sono referenziati) e termina con exit code 1. Lo stesso script viene
lanciato automaticamente dalla GitHub Action: se fallisce, non si può fare il
merge della pull request.

DIPENDENZE
----------
Nessuna libreria esterna. Solo Python 3.9 o successivi, già installato
su macOS e sui runner di GitHub Actions.
"""

import json
import sys
from pathlib import Path


# --- Percorsi di base -----------------------------------------------------
#
# __file__ contiene il percorso di questo script (cioè
# "scripts/check-assets.py"). Risalendo di due livelli arriviamo alla radice
# del repo, dove vive alcampetto.json. Così lo script funziona
# indipendentemente da dove viene lanciato.
REPO_ROOT = Path(__file__).resolve().parent.parent
DATASET = REPO_ROOT / "alcampetto.json"


def collect_references(data):
    """
    Scorre l'intero dataset e raccoglie ogni percorso di file referenziato,
    accompagnato dall'id del campetto e da una descrizione che indica da dove
    viene (utile in caso di errore, per identificare subito il campetto o la
    rilevazione coinvolta).

    Ritorna una lista di tuple
    (percorso_relativo, id_campetto, descrizione_contesto).
    """
    references = []

    for court in data:
        court_id = court["id"]

        # "audio" è un campo opzionale: è null quando non è disponibile una
        # registrazione audio per quel campetto.
        if court.get("audio"):
            references.append((
                court["audio"],
                court_id,
                f"campetto {court_id}, campo: audio",
            ))

        # "photos" è la lista delle rilevazioni fotografiche del campetto,
        # ordinate dalla più recente alla più vecchia. Ogni rilevazione
        # contiene diversi campi che possono referenziare immagini.
        for survey in court["photos"]:
            survey_date = survey["date"]
            ctx = f"campetto {court_id}, rilevazione {survey_date}"

            # Panoramica: sempre presente (non può essere null).
            references.append((
                survey["overview"],
                court_id,
                f"{ctx}, campo: overview",
            ))

            # Foto di contesto: opzionale.
            if survey.get("context"):
                references.append((
                    survey["context"],
                    court_id,
                    f"{ctx}, campo: context",
                ))

            # Dettagli: lista di foto, sempre con almeno un elemento.
            for i, photo_path in enumerate(survey["details"]):
                references.append((
                    photo_path,
                    court_id,
                    f"{ctx}, campo: details[{i}]",
                ))

    return references


def find_duplicate_ids(data):
    """
    Cerca gli id usati da più di un campetto.

    Lo schema non può farlo al posto nostro: la sua regola "uniqueItems"
    confronta i campetti per intero, quindi due campetti con lo stesso id
    ma con indirizzi diversi le sembrano distinti.

    Ritorna un dizionario {id: [descrizione, ...]} con i soli id ripetuti.
    Ogni descrizione indica uno dei campetti che usano quell'id.
    """
    courts_by_id = {}

    # Raggruppo i campetti per id. Di ciascuno annoto l'indirizzo e il numero
    # della voce nel file (contando da 1): l'indirizzo da solo non basta a
    # distinguerli, se è rimasto da aggiornare anche quello.
    for number, court in enumerate(data, start=1):
        courts_by_id.setdefault(court["id"], []).append(
            f"voce n. {number} ({court['address']})"
        )

    return {court_id: courts for court_id, courts in courts_by_id.items()
            if len(courts) > 1}


def main():
    # Leggo alcampetto.json. Se non c'è o non è JSON valido, lo segnalo ed
    # esco con exit code 2 per distinguerlo dai problemi trovati nel dataset
    # (1).
    try:
        with open(DATASET) as f:
            data = json.load(f)
    except FileNotFoundError:
        print(f"ERRORE: non trovo {DATASET}", file=sys.stderr)
        print("Assicurati di lanciare lo script dalla radice del repository.",
              file=sys.stderr)
        return 2
    except json.JSONDecodeError as e:
        print(f"ERRORE: alcampetto.json non è JSON valido ({e}).",
              file=sys.stderr)
        return 2

    duplicates = find_duplicate_ids(data)
    references = collect_references(data)

    # Per ciascun percorso referenziato, controllo se esiste davvero sul
    # disco. Path.is_file() è True se il percorso punta a un file regolare
    # (e non a una cartella o a un symlink rotto).
    #
    # Se esiste, controllo che stia nella cartella del suo campetto. Salto
    # questa verifica quando l'id è ripetuto: uno dei campetti che lo usano ha
    # l'id sbagliato, e con l'id sbagliato risulterebbero fuori cartella
    # proprio i percorsi giusti. Prima si corregge l'id, poi si rilancia lo
    # script.
    missing = []
    misplaced = []
    for path, court_id, context in references:
        court_folders = (f"photos/{court_id}/", f"audio/{court_id}/")
        if not (REPO_ROOT / path).is_file():
            missing.append((path, context))
        elif court_id not in duplicates and not path.startswith(court_folders):
            misplaced.append((path, context))

    # Statistiche per il riepilogo finale.
    total_courts = len(data)
    total_surveys = sum(len(c["photos"]) for c in data)
    total_refs = len(references)
    total_missing = len(missing)
    total_verified = total_refs - total_missing
    total_misplaced = len(misplaced)
    total_duplicates = len(duplicates)

    # Caso positivo: nessun problema trovato.
    if not missing and not misplaced and not duplicates:
        print(f"Verificati {total_courts} campetti, {total_surveys} rilevazioni — "
              f"{total_refs} file controllati, 0 mancanti, 0 fuori cartella, "
              "0 id ripetuti.")
        return 0

    # Caso negativo: elenco ogni id ripetuto con i campetti che lo usano...
    for court_id, courts in duplicates.items():
        print(f"✗ id {court_id}")
        for court in courts:
            print(f"    usato dalla {court}")

    # ...e ogni file mancante o fuori cartella con il suo contesto.
    for path, context in missing:
        print(f"✗ {path}")
        print(f"    manca ({context})")
    for path, context in misplaced:
        print(f"✗ {path}")
        print(f"    fuori cartella ({context})")
    print()
    print(f"Verificati {total_courts} campetti, {total_surveys} rilevazioni — "
          f"{total_verified}/{total_refs} file controllati, "
          f"{total_missing} mancanti, {total_misplaced} fuori cartella, "
          f"{total_duplicates} id ripetuti.")

    # Un suggerimento per ciascun tipo di problema trovato.
    if duplicates:
        print()
        print("Suggerimento: se hai creato un campetto copiando il blocco di un")
        print("altro, assegna a quello nuovo un id non ancora usato. Poi")
        print("rilancia lo script: finché l'id è ripetuto, non si può controllare")
        print("se i file di quei campetti stanno nella cartella giusta.")
    if missing:
        print()
        print("Suggerimento: controlla di aver caricato tutte le foto della nuova")
        print("rilevazione, e che il nome del file corrisponda esattamente al "
              "percorso indicato in alcampetto.json (attenzione a maiuscole, "
              "trattini e date).")
    if misplaced:
        print()
        print("Suggerimento: i file di un campetto stanno in photos/<id>/ e in")
        print("audio/<id>/. Se hai copiato il blocco di un altro campetto,")
        print("controlla di aver aggiornato sia l'id sia tutti i percorsi.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
