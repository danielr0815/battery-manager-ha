# Modellwahl im Battery Manager

Diese Zuordnung gilt standardmäßig im Projekt. Explizite Nutzerangaben
zu Phasen oder Qualitätsstufen haben Vorrang. Astra 6.3 bezeichnet
`gpt-6.3-astra`, Sol 6.2 bezeichnet `gpt-6.2-sol`.

| Aufgabe | Modell | Reasoning |
|---|---|---|
| Anforderungsanalyse | Astra 6.3 | High |
| Softwarearchitektur | Astra 6.3 | High / XHigh |
| Implementierungsplanung | Astra 6.3 | High |
| Komplexe Algorithmen | Astra 6.3 | High |
| Größere Refactorings | Astra 6.3 | High |
| Normale Feature-Implementierung | Sol 6.2 | Medium |
| Einfache Bugfixes | Sol 6.2 | Medium |
| Schwierige Fehlersuche | Astra 6.3 | High / XHigh |
| Unit-Tests nach Spezifikation | Sol 6.2 | Medium |
| Überprüfung der Testabdeckung | Astra 6.3 | High |
| Dokumentation | Sol 6.2 | Low / Medium |
| Abschließendes Code-Review | Astra 6.3 | High |
| Intensive Projektprüfung | Astra 6.3 | XHigh |

Bei zwei Angaben zuerst die niedrigere wählen. XHigh gilt bei
subsystemübergreifenden Architekturentscheidungen oder schwer isolierbaren
Wechselwirkungen, Medium bei fachlicher Dokumentation.

Für abweichende Rollen und unabhängige Prüfungen gezielt Agenten mit
dem angegebenen Modell und Reasoning beauftragen. Prüfe die tatsächliche
Modellkennung vordefinierter Rollen. Verwende bei Abweichung einen Agenten
mit expliziter Modellwahl. Das Abschlussreview erfolgt immer unabhängig.
Fehlt ein Pflichtmodell, die betroffene Phase pausieren und melden.
Git und Release bleiben bei Sol 6.2 Low. Für weitere Aufgaben, Prüfgates
und Verbrauchsnachweise gilt die gemeinsame Policy.
