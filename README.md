# AndroidCommon

Moduli Android compilati dai sorgenti della revisione scelta da ciascun prodotto. Il progetto non richiede un servizio centrale, altri APK o credenziali. Il tema segue Android, comprese le modifiche a finestra aperta. Lingua dell'interfaccia inglese.

| Modulo | Contratto |
| --- | --- |
| `:storage` | `ProfileStore` serializza letture, scritture e revisioni. `ProductSchema` dichiara DDL e validazione del prodotto. `ProfileDocuments` conserva originali. `EpochMillis` identifica gli istanti. |
| `:backup` | `BackupOwner.backups` gestisce SAF, WorkManager, protezione age, inventario, verifica, recupero e monitoraggio facoltativo. |
| `:settings-ui` | `SettingsApplication`, `ProductSettings`, `ProductTheme` e `SettingsActivity` offrono integrazioni, consensi, privacy e diagnostica. |
| `:personal` | `PersonalApplication` ammette l'adattatore personale solo quando autonomo. La variante Play ne esclude l'intero modulo. |
| `:qa`, `apps/alpha`, `apps/beta` | Prove con pacchetti e colori sintetici. Nessuna di queste app entra nel grafo di un consumatore esterno. |

La configurazione del progetto, il wrapper e il modello sotto `app-template` sono mantenuti insieme. Occorrono JDK 21, piattaforma 37.1 e build tools 36.0.0. Android minimo 10. I sorgenti kage sono inclusi con [revisione e licenze](third_party/kage/README.md).

- [Aggiungere un prodotto, aggiornare e correggere](docs/debugging.md)
- [Dati e recupero](docs/storage.md)
- [Contratto per strumenti offline](docs/format.md)

Le verifiche avvengono esclusivamente nei workflow pubblici [common-ci](.github/workflows/common-ci.yml) e [common-emulator](.github/workflows/common-emulator.yml). Per l'adozione servono entrambi gli esiti riusciti sullo stesso commit. Mantenere il ramo raggiungibile. Non distribuire pacchetti o dati dai runner.
