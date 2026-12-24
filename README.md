# Akuvox A08S per Home Assistant

Integrazione locale per il terminale di controllo accessi Akuvox A08S. Parla direttamente con la HTTP API del dispositivo, senza cloud. Progetto indipendente, non affiliato ad Akuvox.

## Cosa fa

- **Porta**: ogni relè è una serratura. Sbloccarla apre per il tempo impostato, poi si richiude da sola.
- **Accessi**: ogni PIN, tessera, NFC, Bluetooth, QR code o targa, consentito o rifiutato, genera un evento con nome, metodo e orario.
- **Utenti e fasce orarie**: elenco, aggiunta, modifica ed eliminazione, e aggiunta di targhe (fino a 5 per utente).
- **Impostazioni**: tastierino, Bluetooth, NFC, tessere, QR code, antimanomissione, luce di stato, tempo di apertura.
- **Targhe**: verifica di una targa come farebbe una telecamera di lettura targhe.
- **Diagnostica**: ingressi, connessione, ultimo avvio, gestione cloud, riavvio.

PIN, codici tessera e chiavi Bluetooth non compaiono mai in entità, eventi, elenchi o diagnostica.

## Installazione

1. Sull'A08S attiva la HTTP API e metti l'indirizzo di Home Assistant nella whitelist.
2. Nel Marketplace (HACS) aggiungi questo repository come repository personalizzato di tipo *Integrazione*, scaricalo e riavvia Home Assistant.
3. *Impostazioni → Dispositivi e servizi → Aggiungi integrazione → Akuvox A08S*.
4. Con il certificato di fabbrica lascia attivo HTTPS e disattiva "Verifica il certificato".

Richiede Home Assistant 2026.3 o successivo.

## Azioni

| Azione | A cosa serve |
|---|---|
| `akuvox_a08s.add_user` / `update_user` / `delete_user` | Gestione utenti |
| `akuvox_a08s.add_plate` | Aggiunge una targa a un utente |
| `akuvox_a08s.add_schedule` / `delete_schedule` | Fasce orarie |
| `akuvox_a08s.check_plate` | Verifica una targa: se è autorizzata, **apre** |
| `akuvox_a08s.set_config` | Cambia un'impostazione di porte, lettori o luci |
| `akuvox_a08s.get_users` / `get_log` | Restituiscono utenti e accessi |

Le azioni richiedono un utente amministratore.

## Esempio

```yaml
triggers:
  - trigger: event
    event_type: akuvox_a08s_access
    event_data:
      granted: false
actions:
  - action: notify.notify
    data:
      message: "Accesso rifiutato ({{ trigger.event.data.method }})"
```

L'evento contiene `name`, `method` (`pin`, `card`, `nfc`, `ble`, `qr`, `license_plate`, `face`, `other`), `granted`, `relay`, `when` e, per le targhe, `plate`.

## Notifiche immediate (facoltative)

Di norma l'integrazione legge l'A08S ogni 3 secondi. Dalle opzioni si possono attivare le notifiche immediate: vengono scritti gli *Azione URL* sull'A08S, **sostituendo quelli presenti**. Nessun PIN viene inviato nelle notifiche.

## Limiti

- Gli utenti gestiti dal cloud Akuvox si vedono ma non si modificano da qui.
- Le targhe si aggiungono ma non si tolgono via API: per toglierne una serve la pagina web dell'A08S (oppure eliminare l'utente).
- L'A08S non elenca le targhe aggiunte via API. L'integrazione ricorda quelle che ha aggiunto lei; se poi ne togli una dalla pagina web, qui resta visibile finché esiste l'utente.
- L'associazione Bluetooth/NFC del telefono si fa dall'app Akuvox.
- Gli ingressi A e B sono "accesi" quando scattano, secondo il livello di attivazione impostato sull'A08S. Se disabilitati sull'A08S risultano non disponibili.
- L'allarme antimanomissione arriva solo con le notifiche immediate, come evento `akuvox_a08s_tamper`.
- Provata su A08S con firmware 108.30.11.61.

## Sviluppo

`pytest` con `pytest-homeassistant-custom-component`; i test usano un A08S simulato.
