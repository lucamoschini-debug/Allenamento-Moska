# Agente del mattino

`morning.py` legge allenamenti e routine da Hevy, calcola con `ciclo.py` la seduta del giorno con i carichi suggeriti e invia un messaggio Telegram. Tutto a regole, riproducibile, solo libreria standard di Python (3.9+). Se il calcolo fallisce (Hevy non risponde, routine mancante, errore imprevisto) manda su Telegram una riga con il motivo, senza dati sensibili.

## Scheda dal 30/11/2026 (`ciclo.py`)

La scheda sono le 5 routine Hevy "30/11 - 1…5": esercizi, serie e rep_range si leggono ogni mattina da `GET /v1/routines`. Le routine si riconoscono dal loro codice Hevy (`routine_ids` in `scheda.json`), quindi possono stare in qualunque cartella o in nessuna e si possono rinominare; senza codice vale il titolo "30/11 - N". `scheda.json` contiene solo le regole. Della scheda fino al 28/11 (routine "Giorno 1-5") restano solo dati in `archivio/storico.json`: settimana di scarico 27/10-02/11, nomi delle routine per codice, range per esercizio, esercizi con manubri a totale. Servono all'export e alle analisi; il calcolo vecchio è stato tolto (resta nella cronologia git).

- **Sedute**: un allenamento è della scheda se viene da una sua routine (`routine_id`) o se il titolo inizia come le sue routine ("30/11 - 3 ..."). Esclusi "Core..." e i titoli con "ricostruita".
- **Rotazione a cicli**: 1 → 5; la prossima seduta è quella dopo l'ultima registrata (si parte dalla 1). Se Luca scambia le sedute, in `order_overrides` si scrive l'ordine delle rimanenti (es. dal 28/12: 3, 2, 4, 5): vale fino a quando sono tutte fatte, poi torna 1 → 5. Un ciclo nuovo inizia quando il numero della routine non cresce. Riposo se oggi sarebbe il quarto giorno di allenamento di fila. Il giorno dopo la routine 5: "Camminata in salita 45-60 min".
- **Doppia progressione** per esercizio (codice Hevy, quindi Trazione verticale e Alzate laterali hanno una progressione unica tra due routine; con `only_routines` un esercizio conta solo le sedute di certe routine, come il Calf Raise Seduto solo nella 5; con `history_ids` continua lo storico di un altro codice, come lo Stacco rumeno con bilanciere che prosegue quello con i manubri), solo sulle sedute della scheda nuova non di scarico, serie `normal` e `failure`. Carico di lavoro della seduta = il più frequente. Almeno 2 serie al carico di lavoro, tutte al massimo del range → +1 gradino ("GRADINO", riparti dal minimo); con una sola serie di lavoro in routine basta quella. Una sola serie al carico di lavoro (carico crescente) → si resta su quel carico: "consolida X kg su tutte le serie". Le serie di lavoro vanno fatte allo stesso carico; il carico crescente va nei riscaldamenti. Più di metà delle serie sotto il minimo per 2 sedute di fila allo stesso carico → -1 gradino. Altrimenti stesso carico, +1 ripetizione. Le note delle routine non sono nel messaggio (sono in Hevy). Prima seduta: carico della routine. Rematore T Bar e Belt Squat (e ogni esercizio senza carico in routine): da tarare, poi vale il carico usato. Core (Dead Bug, Bird Dog): solo serie e ripetizioni.
- **Cambio di range**: Hevy non salva il range negli allenamenti, quindi `exercises.*.ranges` in `scheda.json` dice quale range vale da ogni data. Se il range della routine è diverso da quello dell'ultima seduta valida, la prima seduta usa il carico della routine; dalla successiva la progressione è normale e conta solo le sedute col range attuale. Sedute precedenti alla prima data: non contano (es. Pushdown presa inversa, rimesso in scheda leggero dal 02/01/2027). Se il range cambia in Hevy e non è ancora in `ranges`, il messaggio resta sul carico della routine e lo segnala.
- **Esercizi fuori routine**: una seduta conta per un esercizio solo se la sua routine lo prevede (com'è oggi in Hevy); le aggiunte si ignorano.
- **Routine da aggiornare in Hevy** (in fondo a ogni messaggio, tranne durante lo scarico): per ognuna delle 5 routine, gli esercizi il cui carico da usare (ultimo carico di lavoro valido, o il gradino nuovo, o il carico di taratura) è diverso dal carico scritto nella routine; "nessuna" se coincidono tutti. Il carico attuale della routine è il più frequente delle serie di lavoro; a parità, il più alto.
- **Gradini** in `scheda.json` → `exercises` (per codice Hevy): pacco pesi e cavi 2,5; Leg Press, Calf Press e Single Leg Press 10; macchine a dischi (Hip Thrust, Calf Raise, Belt Squat) e Multipower 5; Rematore T Bar e Lat Pulldown (a dischi) 2,5; manubri 2 sul totale; bilancieri 2,5. Un esercizio nuovo senza gradino usa `default_step_kg` e il messaggio lo segnala.
- **Unità**: manubri = totale dei due (mostrato anche per mano), tranne il Rematore al cavo a un braccio; bilancieri con la barra; Multipower e macchine a dischi = dischi. Hip Thrust = macchina scarica (`base_kg` 35) + dischi: mai sotto 35, nemmeno nello scarico. `per_leg` (Single Leg Press): le serie sono una riga per gamba (4 = 2 per gamba) e il gradino richiede tutte e 4 al carico di lavoro.
- **Scarico a sedute**: dopo 20 sedute pesanti della scheda nuova, 5 sedute di scarico ("SCARICO 1/5" ... "5/5"), poi il conteggio riparte; nessuna data fissa. Stesse serie, carico -15/20% dall'ultimo carico di lavoro (il gradino più alto tra -20% e -15%, altrimenti il più vicino a -17,5%), RPE 6, niente cedimento, routine da non toccare. Le sedute di scarico non contano: dopo si riparte dall'ultimo carico prima dello scarico. Avvisi a 5 e a 2 sedute, "Scarico finito" dopo la quinta; in fondo a ogni messaggio "Scarico: tra N sedute (previsto GG/MM)" o "Scarico in corso: N/5". Le date previste seguono lo schema abituale 3 allenamenti, 1 riposo, 2 allenamenti, 1 riposo, a partire dai giorni davvero registrati. Anticipo o rinvio dello scarico: Luca lo scrive nella chat con Claude, che aggiunge `["AAAA-MM-GG", "anticipa"|"ritarda"]` in `deload.commands` (valido dal giorno dopo; ritardo di 5 sedute pesanti, al massimo 2 di fila; ignorato durante uno scarico). Nessun comando viene letto da Telegram. Una pausa che vale come scarico: comando `"riparti"`, il conteggio delle sedute pesanti torna a zero (dal 22/12/2026, dopo la pausa 10-21/12).
- **Formato**: il messaggio è formattato (HTML di Telegram: grassetto, corsivo, sottolineato, emoji). `compose` in `ciclo.py` produce insieme la versione formattata e quella in testo semplice, con gli stessi dati; se Telegram rifiuta la formattazione (HTTP 400) parte il testo semplice. Simboli: ⬆️ gradino, ➡️ stesso carico, 🔁 consolida, ⬇️ -1 gradino, 🆕 carico della routine, 🎯 da tarare, 🟦 scarico.
- **Cardio e piscina** (solo promemoria): cardio leggero in fondo alle routine 1, 3 e 4; camminata in salita 45-60 min il giorno dopo la 5; piscina nei giorni di riposo proposti, mai se la prossima seduta è una Lower (2 o 5).
- **Serie al carico di lavoro**: "tutte al massimo" e "sotto il minimo" guardano solo le serie al carico di lavoro della seduta; le altre si ignorano.

## Uso

```
python agent/morning.py                # calcola e invia
python agent/morning.py --dry-run      # stampa il messaggio senza inviarlo
python agent/morning.py --dry-run --today 2026-11-30   # data di riferimento
python agent/morning.py --prova                       # invio con [PROVA] davanti
python agent/morning.py --dry-run --testo             # versione in testo semplice
python -m unittest discover -s agent/tests
```

Variabili d'ambiente: `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`. La chiave Hevy è aggiunta dal proxy dell'ambiente: lo script non la legge né la imposta.

## Sicurezza

- Hevy: solo `GET /v1/workouts` e `GET /v1/routines` (funzione `hevy_get`, unica che parla con Hevy).
- Telegram: solo `sendMessage` verso `TELEGRAM_CHAT_ID`; non legge messaggi in arrivo.
- Host consentiti: `api.hevyapp.com`, `api.telegram.org` (controllo in `_check_host`).
- Il token non viene mai stampato; gli errori sono riportati senza traceback e senza URL.
- Nessun dato viene salvato.
- In caso di errore: una riga su Telegram con il motivo (token sostituito da ***), mai in `--dry-run`.

## Export per il coach

```
python agent/export_coach.py <cartella fuori dal repository>
```

Crea `AAAAMMGG - Routine e storico carichi Hevy Luca.xlsx`, un file con due fogli: **Allenamenti** (una riga per serie, riscaldamenti inclusi e marcati, data, routine da cui è partito l'allenamento, esercizio, tipo di serie, kg, kg per mano per i manubri, ripetizioni, "scarico" nelle sedute di scarico) e **Routine** (per ogni esercizio delle routine Hevy: serie di riscaldamento e di lavoro, range di ripetizioni, carichi). Legge Hevy solo in GET con paginazione, tramite `morning.py`. Si lancia a mano, la domenica sera. Il file contiene dati reali: lo script rifiuta una cartella di uscita dentro il repository e `.gitignore` esclude `*.xlsx`. Richiede `openpyxl`.

## File

- `morning.py` – Hevy (solo GET), Telegram (solo sendMessage), controllo degli host, avviso degli errori.
- `ciclo.py` – rotazione, riposo, doppia progressione, scarico a sedute, date previste.
- `scheda.json` – regole della scheda dal 30/11: codici delle 5 routine Hevy, gradini per esercizio, scarico, comandi di scarico.
- `archivio/storico.json` – dati della scheda fino al 28/11 (nessun calcolo).
- `export_coach.py` – export Excel per il coach (vedi sopra).
- `tests/` – test con dati **inventati**.
