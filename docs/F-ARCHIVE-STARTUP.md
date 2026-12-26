# Betriebsarchiv während der Wiederherstellung schützen

Ab 0.56.2.

## Befund

Am 8. Oktober 2026 blieb die Wiederherstellung des Betriebsarchivs während
eines später durch den Kernel beendeten HA-Starts offen. Beim Wiederanlauf
enthielt das Archiv deutlich weniger Ereignisse. Der lokale Gegenversuch
reproduziert den Fehler mit echten Archivdateien und einem angehaltenen
Ladevorgang: Ein früher Persistenzaufruf veröffentlicht den noch leeren
Recorder und ersetzt damit die vorher gespeicherte Historie.

Sensorlistener und Schutzsteuerung existieren bereits während der asynchronen
Wiederherstellung. Ihre Speicherung darf deshalb nicht davon ausgehen, dass
der Recorder schon den vollständigen Archivstand enthält. Dieser Fehler ist
unabhängig von der noch nicht zugeordneten Speicherspitze des HA-Prozesses.

## Regeln

1. Ein neuer Recorder hat zunächst keine Schreibfreigabe. Sowohl verzögerte
   Speicherung als auch explizites Flushen erhalten das vorhandene Archiv.
2. Die Freigabe folgt erst auf Laden, Validieren und Übernahme des Archivs.
   Eine tatsächlich fehlende Historie ist ein gültiger Erststart.
3. Abbruch, fehlgeschlagene Validierung und ein inzwischen entladener
   Coordinator erteilen keine Freigabe. Ein nicht lesbares Archiv ohne
   wiederherstellbaren Ersatz bleibt für die Diagnose erhalten.
4. Die bestehende Wiederherstellung gültiger Altbestände sowie die isolierte
   Behandlung beschädigter Blöcke bleiben erhalten. Ein validierter Ersatz
   darf nach den bisherigen Migrationsregeln gespeichert werden.
5. Die Sperre betrifft die Archivdateien. Schutzsteuerung und Speicherung
   kleiner Laufzeitdaten bleiben unabhängig. Temporäre Beobachtungen während
   des Ladens ersetzen keine rekonstruierbare historische Beobachtung.
6. `operation_report.persistence_ready` macht die Schreibfreigabe sichtbar.
   Das Archivschema und vorhandene Diagnoseattribute bleiben kompatibel.

## Einrichtung ab 0.79.0

Das Warten auf die Archivprüfung blockierte bei großen Datenmengen den
HA-Start. Das betriebliche Journal wird jetzt als Hintergrundaufgabe des
Eintrags wiederhergestellt. Der Laufzeitspeicher und die Übernahme der
Schaltverpflichtungen bleiben im Startpfad. Die Statuswerte von
`operation_report.restore_status` sind `idle`, `pending`, `ready`, `failed`
und `cancelled`. Während der Wiederherstellung und nach Fehler oder Abbruch
kennzeichnet ein Diagnoseexport den Zustand, ohne eine Teilhistorie als
fertiges Archiv auszugeben.

Die neuen Beobachtungen laufen im begrenzten Startjournal weiter. Die
Übernahme ordnet auch dann eine Antwort dem ursprünglichen Auftrag zu,
wenn die Übernahme zwischen Anforderung und Antwort liegt. Bei gemeinsamem
Kalendertag werden die Messintervalle in ihrer ursprünglichen Reihenfolge
berücksichtigt. [Spezifikation und Design](F-079.md) beschreiben die Grenzen
bei einer Zeitumstellung, einem Abbruch oder einer Entladung.

## Nachweise

`tests/ha/test_archive_startup.py` prüft den Inhalt echter Dateien vor und
während eines verzögerten Ladevorgangs, nach Abbruch, beim Entladen und nach
Lese-/Validierungsfehlern. Nach erfolgreicher Übernahme müssen alter und neuer
Eintrag gemeinsam auf Disk stehen. Der Erststart ohne Datei wird separat
geprüft. Async-Barrieren und gemockte Timer ersetzen sämtliche Wartezeiten.

Die Korrektur stellt bereits überschriebene historische Daten nicht automatisch
wieder her. Dafür sind gesicherte Archivkopien und eine gesonderte, geprüfte
Zusammenführung mit den seitdem neu aufgezeichneten Ereignissen erforderlich.
