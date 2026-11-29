# Agente del mattino

`morning.py` legge gli allenamenti da Hevy, calcola la prossima seduta della scheda (`scheda.json`) con i carichi suggeriti e invia un messaggio Telegram. Tutto a regole, riproducibile, solo libreria standard di Python (3.9+).

## Scheda dal 30/11/2026 (`ciclo.py`)

La scheda sono le 5 routine della cartella Hevy "Scheda 30/11" (`folder_id` in `scheda.json`): esercizi, serie, rep_range e note si leggono ogni mattina da `GET /v1/routines`. `scheda.json` (`"source": "hevy_folder"`) contiene solo le regole. La scheda fino al 28/11 (v19, sedute "Giorno 1-5") è in `archivio/scheda_v19.json` e serve solo allo storico e all'export.

- **Sedute**: un allenamento è della scheda se viene da una sua routine (`routine_id`) o se il titolo inizia come le sue routine ("30/11 - 3 ..."). Esclusi "Core..." e i titoli con "ricostruita".
- **Rotazione a cicli**: 1 → 5; la prossima seduta è quella dopo l'ultima registrata (si parte dalla 1). Un ciclo nuovo inizia quando il numero della routine non cresce. Riposo se oggi sarebbe il quarto giorno di allenamento di fila. Il giorno dopo la routine 5: "Camminata in salita 40-60 minuti".
- **Doppia progressione** per esercizio (codice Hevy, quindi Trazione verticale e Alzate laterali hanno una progressione unica tra due routine), solo sulle sedute della scheda nuova non di scarico, serie `normal` e `failure`. Carico di lavoro della seduta = il più frequente. Tutte le serie al massimo del range → +1 gradino ("GRADINO", riparti dal minimo) e la riga "Routine da aggiornare in Hevy". Più di metà delle serie sotto il minimo per 2 sedute di fila allo stesso carico → -1 gradino. Basta una seduta al massimo. Altrimenti stesso carico, +1 ripetizione. Le note delle routine non sono nel messaggio (sono in Hevy). Prima seduta: carico della routine. Rematore T Bar e Belt Squat (e ogni esercizio senza carico in routine): da tarare, poi vale il carico usato. Core (Dead Bug, Bird Dog): solo serie e ripetizioni.
- **Gradini** in `scheda.json` → `exercises` (per codice Hevy): pacco pesi e cavi 2,5; Leg Press 10; macchine a dischi (Hip Thrust, Calf Raise, Belt Squat, T Bar) e Multipower 5; manubri 2 sul totale; Curl Panca Scott 2,5. Un esercizio nuovo senza gradino usa `default_step_kg` e il messaggio lo segnala.
- **Unità**: manubri = totale dei due (mostrato anche per mano), tranne il Rematore al cavo a un braccio; bilancieri con la barra; Multipower e macchine a dischi = dischi.
- **Scarico a sedute**: dopo 20 sedute pesanti della scheda nuova, 5 sedute di scarico ("SCARICO 1/5" ... "5/5"), poi il conteggio riparte; nessuna data fissa. Stesse serie, carico -15/20% dall'ultimo carico di lavoro (il gradino più alto tra -20% e -15%, altrimenti il più vicino a -17,5%), RPE 6, niente cedimento, routine da non toccare. Le sedute di scarico non contano: dopo si riparte dall'ultimo carico prima dello scarico. Avvisi a 5 e a 2 sedute, "Scarico finito" dopo la quinta; in fondo a ogni messaggio "Scarico: tra N sedute (previsto GG/MM)" o "Scarico in corso: N/5". Le date previste seguono lo schema abituale 3 allenamenti, 1 riposo, 2 allenamenti, 1 riposo, a partire dai giorni davvero registrati. Anticipo o rinvio dello scarico: Luca lo scrive nella chat con Claude, che aggiunge `["AAAA-MM-GG", "anticipa"|"ritarda"]` in `deload.commands` (valido dal giorno dopo; ritardo di 5 sedute pesanti, al massimo 2 di fila; ignorato durante uno scarico). Nessun comando viene letto da Telegram.
- **Serie al carico di lavoro**: "tutte al massimo" e "sotto il minimo" guardano solo le serie al carico di lavoro della seduta; le altre si ignorano.

## Uso

```
python agent/morning.py                # calcola e invia
python agent/morning.py --dry-run      # stampa il messaggio senza inviarlo
python agent/morning.py --dry-run --fixture agent/tests/fixture_workouts.json --today 2026-09-09
python -m unittest discover -s agent/tests
```

Variabili d'ambiente: `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`. La chiave Hevy è aggiunta dal proxy dell'ambiente: lo script non la legge né la imposta.

## Sicurezza

- Hevy: solo `GET /v1/workouts` e `GET /v1/routines` (funzione `hevy_get`, unica che parla con Hevy).
- Telegram: solo `sendMessage` verso `TELEGRAM_CHAT_ID`; non legge messaggi in arrivo.
- Host consentiti: `api.hevyapp.com`, `api.telegram.org` (controllo in `_check_host`).
- Il token non viene mai stampato; gli errori sono riportati senza traceback e senza URL.
- Nessun dato viene salvato.

## Regole della scheda fino al 28/11 (archivio)

- **Riconoscimento seduta**: dagli esercizi registrati (titoli Hevy della scheda, legacy compresi), non dal titolo dell'allenamento. A parità di punteggio vince la seduta attesa in rotazione. "Camminata" è ignorata, e così gli allenamenti il cui titolo inizia con "Core". Orari UTC convertiti in Europe/Rome.
- **Rotazione**: Upper A → Lower A → Upper B → Upper C → Lower B → 1-2 giorni di riposo. Dopo Lower B di ieri/oggi: riposo consigliato e seduta di domani, a meno che il riposo sia già stato fatto prima del Lower B (almeno un giorno libero dalla seduta precedente; il Core non conta come seduta). Allenamento già registrato oggi: lo dice e indica la successiva.
- **Serie di lavoro**: escluse le warmup; se nessuna è marcata e la prima ha carico < 85% di tutte le altre, è riscaldamento. failure e dropset contano. Step-up: due righe consecutive (una per gamba) = una serie.
- **Storico**: per i carichi si usano solo gli `hevy_titles` dell'esercizio, non i legacy. Se l'esercizio compare in più sedute (es. Deltoid Machine, Calf Raise Seduto), vale l'ultima esecuzione.
- **Progressione (STEP CONFERMATO)**: se nelle ultime due sedute valide consecutive tutte le serie di lavoro sono al tetto del range, con almeno il carico di base, scatta +1 gradino (`step_kg`: macchine e cavi 2,5, Leg Press e Hip Thrust 5, manubri 1). La riga dell'esercizio dice "STEP CONFERMATO: porta la routine a X kg" finché non c'è una seduta registrata al nuovo carico (o la routine è aggiornata); in fondo al messaggio "Routine da aggiornare in Hevy:" con l'elenco oppure "nessuna". Altrimenti "mantieni X kg, obiettivo +1-2 ripetizioni". Mai aumenti senza step confermato. Se la prima serie è stata contata come riscaldamento con la regola dell'85% (nessuna serie warmup in Hevy), una nota lo dice.
- **Carichi**: dalla v18 la scheda non ha carichi di partenza: definisce esercizi, serie, range e regole; i carichi li decide Hevy (routine come base, allenamenti registrati per lo step). Tra scheda e routine si segnalano esercizi e serie diversi (e un carico in routine dove la scheda dice corpo libero).
- **Routine Hevy**: la base è `scheda.json`, ma ogni mattina lo script legge le routine Hevy (una per seduta, riconosciuta dal nome, es. "Upper A") e le confronta con la scheda. Esercizi abbinati dal codice esercizio Hevy (le routine hanno i nomi inglesi); per un esercizio mai registrato il codice si mette in `hevy_template_ids`. Se serie o carichi non coincidono vale la routine: la progressione si calcola sul carico della routine (+1 gradino se le ultime due sedute sono al tetto con almeno quel carico); scarico, settimana di ripetizioni e progressione sospesa restano validi. Le differenze, gli esercizi mancanti nella routine e quelli in più finiscono nelle note. Quando un aumento è maturo il messaggio dice "aumento maturo (2 sedute al tetto): porta la routine Hevy a X" (X nelle unità di Hevy, es. totale dei manubri): gli aumenti si registrano nella routine. Se l'ultima seduta della stessa routine è già un gradino sopra la routine, il messaggio dice "routine Hevy non aggiornata: portala a X" e non sale una seconda volta. Se le routine non si leggono, vale solo la scheda.
- **Senza storico**: carico della routine Hevy se c'è, altrimenti testo di taratura (RPE 7-8).
- **Unità (v19)**: `kg totali`; `kg di dischi` (Panca Inclinata Multipower: solo dischi, barra esclusa, mostrato anche per lato); `kg totali dischi` (Lento in Avanti alla macchina a dischi: totale dei dischi dei due lati, gradino 5 kg); `kg per mano, totale in Hevy` (tutti i manubri: Croci, Curl, Panca inclinata, Stacco rumeno, Step Up). Con `hevy_total: true` in Hevy c'è il totale dei due manubri in tutto lo storico: il messaggio mostra il peso per mano e il totale da scrivere in Hevy (`hevy_total_from` resta per un cambio da una data). Bilancieri: barra compresa. Il vecchio "Lento in Avanti Seduto (Macchina)" (pacco pesi) è solo nei `legacy_titles`: serve a riconoscere la seduta, i carichi non si confrontano.
- **Allenamenti esclusi**: titolo che inizia per "Core" (`ignore_workout_titles_starting_with`) o che contiene "ricostruita" (`ignore_workout_titles_containing`: sedute di settembre importate con serie e ripetizioni stimate). Non contano per la rotazione né per gli aumenti.
- **Quale routine**: si usano solo le routine il cui titolo inizia con `routine_title_prefix` ("Giorno"), così le routine già pronte della scheda futura (es. "30/11 - 2 Lower A") non vengono lette al posto di quelle in uso.
- **Ciclo**: settimane in `scheda.json` → `cycle.weeks` (dato modificabile, non nel codice). v18 (aggiornata il 27/10): S4 27/10-02/11 scarico anticipato; S5 03-09/11 ripresa; S6, S7, S8 normali fino al 29/11; nuova scheda dal 30/11. Lo step può scattare in tutte le settimane tranne la S4. Scarico: una serie in meno per esercizio e carichi -10% arrotondati al gradino (almeno un gradino), RPE 6, nessuna riga "routine da aggiornare". Le sedute registrate nella settimana di scarico sono escluse dalla progressione: non contano né a favore né contro, "ultima volta" le salta e due sedute valide separate da una seduta di scarico non sono consecutive. Dopo il 29/11: "ciclo concluso: serve la nuova scheda", carichi mantenuti senza progressione.
- **Esercizi sospesi**: `suspended` compare come "SOSPESO" con il carico di ripartenza; `progression_suspended` (Rematore Verticale, fermo fino al controllo dal fisioterapista) mantiene il carico.
- **Sedute saltate**: se dopo la seduta che precede X nella rotazione ne è stata fatta un'altra e X non è stata fatta dopo, il messaggio lo segnala nelle note.
- **Promemoria (da `scheda.json`)**: Rinforzo spalla a inizio Upper A e Upper C (una riga, nessun calcolo: proposta da confermare al fisioterapista); nota T-Bar Row in Upper B dal 03/11; nei giorni di riposo "Mobilità e cervicale: almeno 3 volte a settimana". Core: nessuna prescrizione. Nessuna camminata.
- **Camminate**: il Cammino è in pausa, il messaggio non contiene camminate. Le voci "Camminata" registrate in Hevy sono ignorate.

## Export per il coach

```
python agent/export_coach.py <cartella fuori dal repository>
```

Crea `AAAAMMGG - Routine e storico carichi Hevy Luca.xlsx`, un file con due fogli: **Allenamenti** (una riga per serie, riscaldamenti inclusi e marcati, data, seduta riconosciuta, esercizio, tipo di serie, kg, kg per mano per Stacco rumeno e Step Up, ripetizioni, "scarico" nelle settimane di scarico) e **Routine** (per ogni esercizio delle routine Hevy: serie di riscaldamento e di lavoro, range di ripetizioni, carichi). Legge Hevy solo in GET con paginazione, tramite `morning.py`. Si lancia a mano, la domenica sera. Il file contiene dati reali: lo script rifiuta una cartella di uscita dentro il repository e `.gitignore` esclude `*.xlsx`. Richiede `openpyxl`.

## File

- `scheda.json` – scheda v18 (20261025-2348): nomi degli esercizi come in Hevy (italiano), rotazione, ciclo, note.
- `export_coach.py` – export Excel per il coach (vedi sopra).
- `tests/` – test e fixture con dati **inventati** (`make_fixture.py` la rigenera).
