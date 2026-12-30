# Un solo punto di manutenzione

## Collegare un progetto

Inizializzare il submodule HTTPS pubblico in `shared/android-common` e fissarne il gitlink a un commit completo con entrambi i workflow riusciti. Il progetto consumatore imposta il nome della radice e applica lo script di settings.

```kotlin
rootProject.name = "ExternalClient"
apply(from = "shared/android-common/gradle/products.settings.gradle.kts")
```

Le convenzioni condivise scelgono il build script, registrano i moduli e leggono solo i prodotti sotto `apps/` della radice effettiva. Il wrapper può essere richiamato direttamente dal submodule con directory corrente nella radice del progetto. Usare le proprietà Android di questa revisione. Il client esterno di prova è costruito da `ci/external.sh`.

Ogni prodotto ha `apps/<nome>/product.properties`, con `name`, `id`, `version` positiva e `color` in formato #RRGGBB, e una risorsa vettoriale `src/main/res/drawable/product_mark.xml`. Scegliere un colore leggibile su bianco. I valori opzionali `application` e `launcher` contengono le classi complete. Un manifest supplementare del prodotto può aggiungere permessi e componenti. La configurazione inserisce `:personal` soltanto con `personalImplementation`.

Usare `ProductTheme` per ogni finestra Compose. La modalità è quella di sistema. Fornire lo schema in `SettingsApplication` o in `ProductSettings`. Aprire `SettingsActivity` con intent esplicito, aggiungendo all'identificativo del pacchetto il suffisso `.BACKUP_SETTINGS` per il recupero oppure `.PRODUCT_SETTINGS` per il pannello opzionale. Workflowy e Data Bridge richiedono un adattatore completo e un consenso per il profilo corrente. In assenza dell'adattatore restano invisibili.

## Indagare una segnalazione

Leggere in **Diagnostics** le voci **App source** e **Shared source**. La CI esterna passa `-PcommonRevision` ricavata dal gitlink e riserva `GITHUB_SHA` all'app. Per una copia senza Git salvare il commit in `source-revision.txt` in ciascuna radice. Il riferimento descrive il commit di partenza e non eventuali modifiche non registrate.

| Sintomo | Primo controllo | Prova |
| --- | --- | --- |
| Scrittura persa o profilo sbagliato | ProfileStore, ProfileDatabase | StorageTest |
| Ritardo o permesso mancante | BackupEngine, revisione e ricevuta | SharedFolderTest |
| Rinomina, ritenzione, chiave o archivio | VersionedBackupPublisher, BackupVersionInventory, BackupFileProtection, ArchiveCodec | PublicationTest e prove backup |
| Consenso e profilo ripristinato | ServiceOption e serviceScope | ServiceConsentTest |
| Schermate, privacy e scorciatoie | SettingsActivity e SettingsModel | SettingsPreviewTest e SettingsSmokeTest |

Riprodurre il problema con un test sintetico nel modulo proprietario. Correggere una volta qui. Pubblicare sul ramo di lavoro e verificare i due run, incluso il consumatore esterno e i due pacchetti nello stesso albero SAF. Per ogni app interessata aggiornare solo il gitlink e ripetere la sua CI. Per tornare indietro ripristinare il gitlink precedente su un nuovo commit e ripetere le prove. Se lo schema è cambiato occorre prima verificare una copia compatibile. Non riscrivere la storia pubblicata.
