# Automatische Abwesenheit und Urlaub

## Spezifikation (BM-PRESENCE-01)

Optionaler Betrieb aus (Standard), beobachten oder automatisch. Ein Türkontakt
und beliebig viele disjunkte binäre Melder, mindestens einer hoch oder normal.
Hoch zählt sofort, normal bei mehr als 180 s oder Bestätigung durch einen
zweiten regulären Melder, niedrig ab 600 s oder zusammen mit bestätigter
regulärer Präsenz. Unterstützende Melder wie ein Tierzimmer dienen nur der
Erklärung. Fehlende entscheidende Quellen sind kein Leerstand.

Nach Öffnen und Schließen und 15 Minuten belegter Ruhe beginnt eine Abwesenheit
mit Zeitbezug zur Abreise. Nach 12 h wird der Urlaub automatisch eingeschaltet.
Für den Eintritt gilt die erste Türöffnung. Eine zuverlässige Meldung innerhalb
von fünf Sekunden davor oder danach zählt zu diesem Eintritt. Die Schließung
dieser Tür beendet noch keinen Besuch. Ein verspäteter Einzelimpuls belegt
keine Heimkehr. Ein erneuter Ausgang binnen einschließlich 30 Minuten und
danach bestätigter Leerstand unterbrechen den Urlaub nicht. Alle drei Fristen
sind einstellbar. Bis zur vollen Leerstandsfrist werden aufeinanderfolgende
Besuche gemeinsam ab dem ersten Eintritt gezählt. Ein rechtzeitiger Ausgang
bleibt gültig, wenn der Melder nachläuft und die Ruhefrist erst später endet.
Erst bestätigte längere Rückkehr beendet automatischen Urlaub.
Manuelle Vorgaben haben Vorrang. Beobachtung darf weder schalten noch das
Training ändern. Neustart und Ausfälle dürfen keine Abreise erfinden.

Kurzabwesenheit stündlich mit vorhandenen Prognosen vergleichen, Planung
unverändert lassen. Urlaub ab Abreise für die bisherige 12-h-Tagesregel
berücksichtigen. Historische Nachträge nur gezielt, ohne doppelte Stunden.
Zustand, Beginn, Dauer, Gründe, berücksichtigte und ignorierte Quellen sowie
Schalthoheit anzeigen. Abnahme durch virtuelle Zeit, anonymisierte
Dezemberfolge, Grenzwerte, Ausfälle, Neustart, manuelle Eingriffe,
Lern- und Dashboardtests und bestehende Projektgates.

## Design

Die HA-Schicht hält einen ereignisgetriebenen Zustandsautomaten mit UTC-Zeiten
und speichert seinen Zustand zusammen mit dem Urlaubsschalter im Learner.
Zustandsereignisse und Fristen werden im HA-Eventloop seriell verarbeitet.
Der vorhandene Schalter bleibt manueller Einstieg. Automatische Änderungen
publizieren denselben Zustand und fordern eine Neuplanung an. Die Diagnose
wird unabhängig vom Erfolg der Planung aktualisiert. Der reine Kern bleibt
unverändert. Der Beobachtungsmodus protokolliert Übergänge lokal.

Die Optionen presence_mode (off, observe, auto), presence_door,
presence_high, presence_normal, presence_low, presence_support,
presence_empty_minutes, presence_vacation_hours, presence_visit_minutes
werden je Integrationseintrag gespeichert. Vier Mehrfachfelder vermeiden ein
Gerät pro Melder. Der Verbrauchskarte dient consumption_profile.presence
mit state, reason, source (manual, automatic, off), mode, active, ignored.
Die unabhängige Zustandsentität liefert zusätzlich die wirksame Profilwahl,
die manuelle Sperre für die laufende Reise, die nächste Frist und für jeden
Melder den Namen, seine Einstufung, die Wertung und ggf. die Restzeit.
Ein Melderwechsel aktualisiert nur betroffene Diagnosen. Der Lernstand
wird für eine Folge von Änderungen erst beim gebündelten Speichern kopiert.

Bestätigte Intervalle werden mit der Recorder-Belegung zeitlich vereinigt.
Tags werden vor der Aggregation aktualisiert, Messstunden behalten ihre
Schlüssel. Ein expliziter historischer Nachtrag ist auf abgeschlossene
Zeiträume beschränkt. Keine privaten Rohverläufe einchecken.

## Ausfälle und Betriebswechsel

Bei unbekannten erforderlichen Meldern endet der Messnachweis einer kurzen
Abwesenheit. Ein bereits bestätigter Urlaub bleibt bestehen. Während der
Lücke steigt eine kurze Abwesenheit nicht zum Urlaub auf. Nach Wiederkehr
aller Quellen beginnt die Frist für den Aufstieg neu. Eine laufende
Besuchsprüfung braucht frische Evidenz. Ohne beobachteten Eintritt beweist
erst durchgehende Präsenz über die Besuchsfrist eine Heimkehr.
Beim Wechsel von Beobachtung zu Automatik ist ein neuer Türzyklus nötig.
Beim Deaktivieren übernimmt der Benutzer einen eingeschalteten Schalter.
