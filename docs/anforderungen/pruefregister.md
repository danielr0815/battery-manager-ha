# Prüfregister

## Ergänzte Nachweise zur 24-V-Quellenwahl

Die 18 bereits freigegebenen [Zusatzverträge](04-energie.md#live-prüfung-der-24-v-quellenwahl) ergänzen die zuvor 475 Kapitelzeilen auf 493. Einzelne Grenzen der simulierten Nachweise stehen in den Abnahmekriterien. Die historische Einstufung der 90 früher offenen oder teilweise belegten Zeilen bleibt unverändert.

| Regel | Prüfsuite | Testdefinitionen |
|---|---|---:|
| [BM-ENER-327 · Wirtschaftliche Mindestlaufzeit](04-energie.md#bm-ener-327) | HA | 2 |
| [BM-ENER-328 · PV-Nachweis vor Wandlerbetrieb](04-energie.md#bm-ener-328) | HA | 20 |
| [BM-ENER-329 · Reserve nach Wandlerübernahme](04-energie.md#bm-ener-329) | HA | 9 |
| [BM-ENER-330 · Entladung vor Reservehaltung](04-energie.md#bm-ener-330) | HA | 6 |
| [BM-ENER-331 · Fehlende Live-Messung](04-energie.md#bm-ener-331) | HA | 4 |
| [BM-ENER-332 · Schutzvorrang](04-energie.md#bm-ener-332) | HA | 1 |
| [BM-ENER-333 · Altanlage ohne Messzuordnung](04-energie.md#bm-ener-333) | HA | 1 |
| [BM-ENER-334 · Ablehnungsgrund](04-energie.md#bm-ener-334) | HA | 4 |
| [BM-ENER-335 · Freigabe während der Überlappung](04-energie.md#bm-ener-335) | HA | 6 |
| [BM-ENER-336 · Restlaufzeit nach Neustart](04-energie.md#bm-ener-336) | HA | 1 |
| [BM-ENER-337 · ESS-Ladepfad über AC-Out](04-energie.md#bm-ener-337) | HA | 1 |
| [BM-ENER-338 · ESS-Bezug am MultiPlus](04-energie.md#bm-ener-338) | HA | 2 |
| [BM-ENER-339 · ESS-Netzsollwert](04-energie.md#bm-ener-339) | HA | 6 |
| [BM-ENER-340 · ESS-Nachweis für 48-V-AUS](04-energie.md#bm-ener-340) | HA | 5 |
| [BM-ENER-341 · ESS-Bilanzschranke](04-energie.md#bm-ener-341) | HA | 3 |
| [BM-ENER-342 · ESS nur nach ausdrücklicher Wahl](04-energie.md#bm-ener-342) | HA | 3 |
| [BM-ENER-343 · Positive AC-Aufnahme beim ESS-Laden](04-energie.md#bm-ener-343) | HA | 1 |
| [BM-ENER-344 · Wiederanlauf aus Parallelbetrieb](04-energie.md#bm-ener-344) | HA | 11 |

## Fassung 1.3 für 0.80.0

Die folgende Ergänzung ordnet die neuen Regeln ihren Prüfsuiten zu. Die Anzahl zählt benannte Testdefinitionen. Für Leistungsziele, veröffentlichte Artefakte und Anlagenbeobachtung gilt die [Abnahme](abnahme.md).

| Regel | Prüfsuite | Testdefinitionen |
|---|---|---:|
| [BM-PLAN-100 · Eingänge bis zur Freigabe prüfen](03-planung.md#bm-plan-100) | HA | 4 |
| [BM-PLAN-101 · Serieller Folgeversuch und Entladen](03-planung.md#bm-plan-101) | HA | 6 |
| [BM-PLAN-102 · Äquivalenz bei Wiederverwendung](03-planung.md#bm-plan-102) | Kern | 6 |
| [BM-PLAN-103 · Vergleichbare Planner-Messung](03-planung.md#bm-plan-103) | Kern | 2 |
| [BM-ENER-350 · Widerruf vor dem Folgeversuch](04-energie.md#bm-ener-350) | HA | 3 |
| [BM-ENER-351 · Einzelne Kanäle der Versorgungsmessung](04-energie.md#bm-ener-351) | HA | 2 |
| [BM-ENER-352 · Physische Rückmeldung je Quelle](04-energie.md#bm-ener-352) | HA | 2 |
| [BM-ENER-353 · Zeitliche Bilanz der DC-Defizite](04-energie.md#bm-ener-353) | HA | 3 |
| [BM-BET-120 · Erreichbarer Planungszustand](06-betrieb.md#bm-bet-120) | HA | 3 |
| [BM-BET-121 · Archivübernahme neben dem ersten Plan](06-betrieb.md#bm-bet-121) | HA | 3 |
| [BM-BET-122 · Schreibsperre bei verweigertem Archivzugriff](06-betrieb.md#bm-bet-122) | HA | 2 |
| [BM-BET-123 · Intakte Nachbarchunks und echte Dateigrößen](06-betrieb.md#bm-bet-123) | HA | 3 |
| [BM-BET-124 · Integrität beim Archiv-Replay](06-betrieb.md#bm-bet-124) | HA | 3 |
| [BM-BET-125 · Messphasen der Archivübernahme](06-betrieb.md#bm-bet-125) | HA | 6 |
| [BM-PRESENCE-08 · Vormerkung schützt manuellen Urlaub](06-betrieb.md#bm-presence-08) | HA | 4 |
| [BM-PRESENCE-09 · Widerruf und manuelle Neubewertung](06-betrieb.md#bm-presence-09) | HA | 2 |
| [BM-PRESENCE-10 · Besuch und Lernzeit nach Übergabe](06-betrieb.md#bm-presence-10) | HA | 3 |
| [BM-BET-126 · UTC-Beobachtungsfenster](06-betrieb.md#bm-bet-126) | HA | 6 |
| [BM-BET-127 · Abweichung zu vorher veröffentlichten Prognosen](06-betrieb.md#bm-bet-127) | HA | 6 |
| [BM-BET-128 · Getrennte Betriebsereignisse](06-betrieb.md#bm-bet-128) | HA | 6 |
| [BM-BET-129 · Ausfallisolierung und Datenminimierung](06-betrieb.md#bm-bet-129) | HA | 3 |
| [BM-BET-130 · Versorgungs- und Lernabdeckung](06-betrieb.md#bm-bet-130) | HA | 3 |
| [BM-PLAN-104 · Vorrang für einen wartenden HA-Grenzlauf](03-planung.md#bm-plan-104) | HA | 2 |
| [BM-ENER-354 · Widerruf der aufgenommenen Schaltberechtigung](04-energie.md#bm-ener-354) | HA | 36 |
| [BM-BET-131 · Gemeinsame unabhängige Kartenansicht](06-betrieb.md#bm-bet-131) | Browser und Node | 29 |
| [BM-BET-132 · Tastatur, Sprache und Kartenbreite](06-betrieb.md#bm-bet-132) | Browser und Node | 7 |
| [BM-BET-133 · Vergleich an der passenden Messgrenze](06-betrieb.md#bm-bet-133) | HA | 10 |
| [BM-BET-134 · Letzte geprüfte Archivgeneration](06-betrieb.md#bm-bet-134) | HA | 2 |
| [BM-BET-135 · Exakte Archivsequenzen bei Folgeschreiben](06-betrieb.md#bm-bet-135) | HA | 4 |
| [BM-BET-136 · Nachgelagert nutzbare Archivereignisse](06-betrieb.md#bm-bet-136) | HA | 3 |
| [BM-BET-137 · Nachweisbare Archivgeneration und Legacy-Zähler](06-betrieb.md#bm-bet-137) | HA | 20 |
| [BM-BET-138 · Beschädigte Archivdatei zwischen zwei Schreibvorgängen](06-betrieb.md#bm-bet-138) | HA | 9 |
| [BM-BET-139 · Sichtbarer Commit und wartende Speicherung](06-betrieb.md#bm-bet-139) | HA | 3 |
| [BM-BET-140 · Tatsächliche Aufbewahrungszeit und nutzbare Ereignisdaten](06-betrieb.md#bm-bet-140) | HA | 5 |
| [BM-ENER-355 · Begrenzung des laufenden und übergebenen Exports](04-energie.md#bm-ener-355) | HA | 18 |

## Fassung 1.2 für 0.79.0

Die sechs Fachkapitel sind die Anforderungs- und Testmatrix. Die Links führen je Regel zur konkreten Anforderung, ihrem Abnahmekriterium und den automatisierten Prüffällen. Dieses Register führt die 433 bisherigen und sieben neuen Regeln zusammen und kennzeichnet die 90 früher offenen oder nur teilweise belegten Zeilen einzeln. Der frühere Status beschreibt die Prüfung von 0.78.0.

**Lesart.** F/U gibt die Einstufung am jeweiligen Bezugsstand wieder. 79 kennzeichnet die neuen und abgelösten Regeln der Fassung 1.2. Die Anzahl gibt benannte Testdefinitionen an, einschließlich parametrisierter Fälle jeweils einmal. Sie belegt die Zuordnung. Erfolg, Quellstand und unabhängige Prüfung werden pro Lauf im Abnahmeprotokoll festgehalten. Ein Simulator kann elektrische Übernahme, ein reales positives Zusatzbudget oder eine Installation auf einem frischen HA-System nicht bestätigen. Die [Entscheidungen D1 bis D3](abnahme.md) gelten weiterhin. Die fachliche Freigabe der restlichen Gesamtausgabe bleibt separat.

**Betriebsdaten.** Bei BET-034 ergänzt eine Inspektion der Kommunikationswege den Exporttest. `OperationRecorder` liest die konfigurierten Quellen aus der HA-Zustandsverwaltung. `OperationArchive` und `ArchiveStorage` speichern das eintragsbezogene Journal lokal. HA veröffentlicht die Zusammenfassung am Prognosesensor. Die Eintragsdiagnose enthält den vollständigen Auszug erst beim ausdrücklichen Abruf. Bei BET-103 setzt ein Speichern während einer Messlücke den Bezugsstand zurück. BET-104 behandelt den davon getrennten Fall eines tatsächlich wiederhergestellten Werts ohne Zeitstempel.

| Regel und Testverweise | Vorher | F/U | Prüfstand 0.79.0 | Tests | Zusätzliche Prüfung oder Änderung |
|---|---|---|---|---:|---|
| [BM-ANL-001 · Installationsziel](01-anlage.md#bm-anl-001) | Offen | I/R | HA | 1 | HACS-Neuinstallation und Auffindbarkeit im leeren Zielsystem separat prüfen. |
| [BM-ANL-002 · Eine geregelte Anlage](01-anlage.md#bm-anl-002) | Zugeordnet | I/R | HA | 1 |  |
| [BM-ANL-003 · Einrichtung über die Oberfläche](01-anlage.md#bm-anl-003) | Zugeordnet | I/R | HA | 1 |  |
| [BM-ANL-004 · Geräteidentität](01-anlage.md#bm-anl-004) | Zugeordnet | B/R | HA | 1 |  |
| [BM-ANL-005 · Fehlende Stützpfade](01-anlage.md#bm-anl-005) | Zugeordnet | B/R | HA | 1 |  |
| [BM-ANL-006 · Lasttyp](01-anlage.md#bm-anl-006) | Zugeordnet | B/R | HA | 2 |  |
| [BM-ANL-007 · Kaskadenreihenfolge](01-anlage.md#bm-anl-007) | Zugeordnet | B/R | HA | 1 |  |
| [BM-ANL-008 · Doppelte Aktorzuordnung](01-anlage.md#bm-anl-008) | Zugeordnet | B/R | HA | 1 |  |
| [BM-ANL-009 · Konflikt im Altbestand](01-anlage.md#bm-anl-009) | Zugeordnet | B/R | HA | 1 |  |
| [BM-ANL-010 · Reparaturhinweis](01-anlage.md#bm-anl-010) | Teilbeleg | B/R | HA | 1 |  |
| [BM-ANL-025 · Gemeinsamer Endlastaktor](01-anlage.md#bm-anl-025) | Zugeordnet | B/R | HA | 1 |  |
| [BM-ANL-011 · Vorbelegung](01-anlage.md#bm-anl-011) | Teilbeleg | B/R | HA | 1 |  |
| [BM-ANL-012 · Austausch einer Basisquelle](01-anlage.md#bm-anl-012) | Teilbeleg | B/R | HA | 1 |  |
| [BM-ANL-013 · Erhalt der übrigen Einstellungen](01-anlage.md#bm-anl-013) | Zugeordnet | B/R | HA | 1 |  |
| [BM-ANL-014 · Entfernen optionaler Messquellen](01-anlage.md#bm-anl-014) | Zugeordnet | B/R | HA | 5 |  |
| [BM-ANL-015 · SOC-Grenzen](01-anlage.md#bm-anl-015) | Zugeordnet | I/R | HA | 1 |  |
| [BM-ANL-016 · Hysterese](01-anlage.md#bm-anl-016) | Zugeordnet | I/R | HA | 1 |  |
| [BM-ANL-017 · PV-Zeitfenster](01-anlage.md#bm-anl-017) | Zugeordnet | I/R | HA | 1 |  |
| [BM-ANL-018 · Einspeisevoraussetzung](01-anlage.md#bm-anl-018) | Zugeordnet | B/R | HA | 1 |  |
| [BM-ANL-019 · Einspeiseuntergrenze](01-anlage.md#bm-anl-019) | Zugeordnet | B/R | HA | 1 |  |
| [BM-ANL-020 · Erhalt expliziter Grenzwerte](01-anlage.md#bm-anl-020) | Zugeordnet | I/R | HA | 2 |  |
| [BM-ANL-021 · Ältere Schwellenkonfiguration](01-anlage.md#bm-anl-021) | Zugeordnet | I/R | HA | 1 |  |
| [BM-ANL-022 · Unbekannte Hauptversion](01-anlage.md#bm-anl-022) | Zugeordnet | I/R | HA | 1 |  |
| [BM-ANL-023 · Altes Speicherziel](01-anlage.md#bm-anl-023) | Zugeordnet | B/R | HA | 2 |  |
| [BM-ANL-024 · Unabhängige Ladefreigabe](01-anlage.md#bm-anl-024) | Zugeordnet | B/R | HA | 2 |  |
| [BM-ANL-026 · Geleerte Speicherfelder](01-anlage.md#bm-anl-026) | Offen | B/R | HA | 1 |  |
| [BM-ANL-027 · Kaskadenprüfung vor dem Speichern](01-anlage.md#bm-anl-027) | Offen | B/R | HA | 2 |  |
| [BM-ANL-028 · Basisquellentausch mit Tageswerten](01-anlage.md#bm-anl-028) | Offen | B/R | HA | 1 |  |
| [BM-SIG-002 · Datum eines PV-Tageswerts](02-signale.md#bm-sig-002) | Zugeordnet | B/R | HA | 1 |  |
| [BM-SIG-003 · Ausfallcache für Tageswerte](02-signale.md#bm-sig-003) | Zugeordnet | B/R | HA | 2 |  |
| [BM-SIG-004 · Fehlender PV-Tagesanker](02-signale.md#bm-sig-004) | Zugeordnet | B/R | HA | 2 |  |
| [BM-SIG-005 · Teilgültige Stundenprognose](02-signale.md#bm-sig-005) | Zugeordnet | B/R | HA | 2 |  |
| [BM-SIG-006 · Zusammengehörige Prognosewerte](02-signale.md#bm-sig-006) | Zugeordnet | B/R | HA | 2 |  |
| [BM-SIG-007 · Fehlendes Stundenprofil](02-signale.md#bm-sig-007) | Zugeordnet | B/R | HA | 2 |  |
| [BM-SIG-008 · Widerruf nach PV-Revision](02-signale.md#bm-sig-008) | Zugeordnet | B/R | HA | 2 |  |
| [BM-SIG-009 · Rollenabhängige Signalqualität](02-signale.md#bm-sig-009) | Zugeordnet | B/R | HA | 3 |  |
| [BM-SIG-010 · Hausbatterie-SOC bei Ausfall](02-signale.md#bm-sig-010) | Zugeordnet | B/R | HA | 2 |  |
| [BM-SIG-011 · Direkte AC-Restlast](02-signale.md#bm-sig-011) | Zugeordnet | B/R | HA + Node | 3 |  |
| [BM-SIG-012 · Vollständige direkte AC-Bilanz](02-signale.md#bm-sig-012) | Zugeordnet | B/R | HA | 2 |  |
| [BM-SIG-013 · Alternative AC-Bilanz](02-signale.md#bm-sig-013) | Offen | B/R | HA | 2 |  |
| [BM-SIG-014 · Aktualität der AC-Signale](02-signale.md#bm-sig-014) | Zugeordnet | B/R | HA | 2 |  |
| [BM-SIG-015 · Konfiguration der AC-Messrollen](02-signale.md#bm-sig-015) | Zugeordnet | B/R | HA | 1 |  |
| [BM-SIG-016 · Spannung und Leistung](02-signale.md#bm-sig-016) | Zugeordnet | B/R | Kern + HA | 3 |  |
| [BM-SIG-017 · Direkt gemessene Netzteillieferung](02-signale.md#bm-sig-017) | Zugeordnet | B/R | HA | 2 |  |
| [BM-SIG-018 · Vorrang des DC-Abgabemessers](02-signale.md#bm-sig-018) | Zugeordnet | B/R | HA | 1 |  |
| [BM-SIG-019 · Topologie des Akku-Nachweises](02-signale.md#bm-sig-019) | Zugeordnet | B/R | HA | 2 |  |
| [BM-SIG-020 · Gemeinsame Akku-Messdauer](02-signale.md#bm-sig-020) | Zugeordnet | B/R | HA | 1 |  |
| [BM-SIG-021 · Nacht- und PV-Nullbeleg](02-signale.md#bm-sig-021) | Zugeordnet | B/R | HA | 3 |  |
| [BM-SIG-022 · Unabhängigkeit der AC-Ports](02-signale.md#bm-sig-022) | Zugeordnet | B/L | HA | 2 |  |
| [BM-SIG-023 · Standortnachweis für Netzbezug](02-signale.md#bm-sig-023) | Zugeordnet | B/L | HA | 3 |  |
| [BM-SIG-024 · Stetiger Bezug oberhalb des Sollwerts](02-signale.md#bm-sig-024) | Zugeordnet | B/R | HA | 3 |  |
| [BM-SIG-025 · Ruhe und kurze Entladeimpulse](02-signale.md#bm-sig-025) | Zugeordnet | B/R | HA | 2 |  |
| [BM-SIG-026 · Begrenzte Fortschreibung](02-signale.md#bm-sig-026) | Zugeordnet | B/R | HA | 9 |  |
| [BM-SIG-027 · Diagnose der Messrollen](02-signale.md#bm-sig-027) | Zugeordnet | B/L | HA | 1 |  |
| [BM-SIG-028 · Eingefrorener Haus-SOC](02-signale.md#bm-sig-028) | Zugeordnet | B/R | HA | 3 |  |
| [BM-SIG-029 · Längerer Verlust von Pflichtdaten](02-signale.md#bm-sig-029) | Zugeordnet | B/R | HA | 6 |  |
| [BM-PLAN-001 · Zeit- und Eingangsgrenzen](03-planung.md#bm-plan-001) | Offen | B/R | Kern | 3 |  |
| [BM-PLAN-002 · Gemeinsames Zeitraster](03-planung.md#bm-plan-002) | Zugeordnet | B/R | Kern | 1 |  |
| [BM-PLAN-003 · Teilintervalle](03-planung.md#bm-plan-003) | Zugeordnet | B/R | HA | 1 |  |
| [BM-PLAN-006 · Identität rollierender PV-Reihen](03-planung.md#bm-plan-006) | Zugeordnet | B/R | HA | 1 |  |
| [BM-PLAN-007 · Fehlende Zukunftstage](03-planung.md#bm-plan-007) | Zugeordnet | B/R | HA | 1 |  |
| [BM-PLAN-008 · Tagesenergieeinheit](03-planung.md#bm-plan-008) | Zugeordnet | B/R | HA | 1 |  |
| [BM-PLAN-011 · Bänder und Ersatzfaktoren](03-planung.md#bm-plan-011) | Zugeordnet | B/R | Kern | 1 |  |
| [BM-PLAN-013 · P50-Kontinuität](03-planung.md#bm-plan-013) | Offen | B/R | Kern + HA | 2 |  |
| [BM-PLAN-014 · P80-Reifemenge](03-planung.md#bm-plan-014) | Offen | B/R | Kern + HA | 3 |  |
| [BM-PLAN-015 · Qualität pro Profilstunde](03-planung.md#bm-plan-015) | Offen | B/R | HA + Browser | 3 |  |
| [BM-PLAN-060 · Stündliche PV-Evidenz bevorzugen](03-planung.md#bm-plan-060) | Offen | B/79 | Kern + HA | 3 | AC-Evidenz hat Vorrang. Nur der konservative Rest wird verteilt. |
| [BM-PLAN-061 · Pessimistischer PV-Stress](03-planung.md#bm-plan-061) | Zugeordnet | B/R | Kern | 2 |  |
| [BM-PLAN-062 · Optimistischer Speicherraum](03-planung.md#bm-plan-062) | Zugeordnet | B/R | Kern | 1 |  |
| [BM-PLAN-063 · Quantilabdeckung sichtbar](03-planung.md#bm-plan-063) | Offen | B/R | HA | 3 |  |
| [BM-PLAN-075 · Vollständige Zählerbilanz](03-planung.md#bm-plan-075) | Zugeordnet | B/R | HA | 1 |  |
| [BM-PLAN-076 · Bereinigung selbst geschalteter Verbräuche](03-planung.md#bm-plan-076) | Zugeordnet | B/L | HA | 1 |  |
| [BM-PLAN-077 · Korrektur gemessener Netzteilanteile](03-planung.md#bm-plan-077) | Zugeordnet | B/R | HA | 1 |  |
| [BM-PLAN-078 · Verbrauchsstunden nach Tagtyp](03-planung.md#bm-plan-078) | Zugeordnet | B/R | Kern | 1 |  |
| [BM-PLAN-079 · Feiertage über Workday](03-planung.md#bm-plan-079) | Zugeordnet | B/R | HA | 1 |  |
| [BM-PLAN-080 · Manueller Urlaubsmodus](03-planung.md#bm-plan-080) | Zugeordnet | B/R | HA | 1 |  |
| [BM-PLAN-081 · Wattreihe zu Intervallenergie](03-planung.md#bm-plan-081) | Zugeordnet | B/R | Kern | 1 |  |
| [BM-PLAN-082 · Stundenweiser Fallback](03-planung.md#bm-plan-082) | Zugeordnet | B/R | Kern | 1 |  |
| [BM-PLAN-083 · Falsche Bindung oder altes Profil](03-planung.md#bm-plan-083) | Zugeordnet | B/R | HA | 2 |  |
| [BM-PLAN-084 · Atomare Lernübernahme](03-planung.md#bm-plan-084) | Zugeordnet | B/R | HA | 2 |  |
| [BM-PLAN-085 · Gewichtete Verbrauchsquantile](03-planung.md#bm-plan-085) | Zugeordnet | B/R | Kern | 1 |  |
| [BM-PLAN-086 · Kritisches Pufferfenster](03-planung.md#bm-plan-086) | Zugeordnet | B/R | HA | 1 |  |
| [BM-PLAN-087 · Pfadwirkungsgrad des Puffers](03-planung.md#bm-plan-087) | Zugeordnet | B/R | HA | 1 |  |
| [BM-PLAN-088 · Mindest- und Höchstpuffer](03-planung.md#bm-plan-088) | Zugeordnet | B/R | HA | 1 |  |
| [BM-PLAN-089 · Puffer bei fehlenden Bändern](03-planung.md#bm-plan-089) | Zugeordnet | B/R | HA | 1 |  |
| [BM-PLAN-090 · Unabhängige Netzteilschwellen](03-planung.md#bm-plan-090) | Offen | B/R | Kern + HA | 3 |  |
| [BM-PLAN-091 · Auswertung von ursprünglicher Prognose](03-planung.md#bm-plan-091) | Zugeordnet | B/R | HA | 2 |  |
| [BM-PLAN-092 · Anhaltende systematische Abweichung](03-planung.md#bm-plan-092) | Zugeordnet | B/R | HA | 2 |  |
| [BM-PLAN-093 · AC- und DC-Profile unabhängig lernen](03-planung.md#bm-plan-093) | Offen | B/L | HA | 1 |  |
| [BM-PLAN-017 · Hausverbrauch zuerst](03-planung.md#bm-plan-017) | Zugeordnet | B/R | Kern | 1 |  |
| [BM-PLAN-018 · Einheitliche manuelle Basis](03-planung.md#bm-plan-018) | Zugeordnet | B/R | Kern | 1 |  |
| [BM-PLAN-019 · Durchgehender Reservehorizont](03-planung.md#bm-plan-019) | Zugeordnet | B/R | Kern | 2 |  |
| [BM-PLAN-020 · Natürlicher DC-Bedarf zuerst](03-planung.md#bm-plan-020) | Zugeordnet | B/R | Kern | 1 |  |
| [BM-PLAN-021 · AC nur für verbleibenden Raum](03-planung.md#bm-plan-021) | Zugeordnet | B/R | Kern | 1 |  |
| [BM-PLAN-022 · Obere PV-Abweichung begrenzen](03-planung.md#bm-plan-022) | Zugeordnet | B/R | Kern | 1 |  |
| [BM-PLAN-023 · Verbrauchsrückhalt vor optionalem AC](03-planung.md#bm-plan-023) | Zugeordnet | B/R | Kern | 1 |  |
| [BM-PLAN-024 · Weiches Ziel am Solarhöhepunkt](03-planung.md#bm-plan-024) | Offen | B/R | Kern | 3 |  |
| [BM-PLAN-025 · Leistungsschritte mit Nebenverbrauch](03-planung.md#bm-plan-025) | Zugeordnet | B/R | Kern | 1 |  |
| [BM-PLAN-026 · Zusätzliche DC-Entnahme zweckbinden](03-planung.md#bm-plan-026) | Zugeordnet | B/R | Kern | 3 |  |
| [BM-PLAN-027 · Zeitlich gebündelte Quellenplanung](03-planung.md#bm-plan-027) | Zugeordnet | B/R | Kern | 1 |  |
| [BM-PLAN-028 · Nicht gedeckte Preisintervalle](03-planung.md#bm-plan-028) | Zugeordnet | B/R | Kern | 1 |  |
| [BM-PLAN-029 · Gemeinsame Marktverteilung](03-planung.md#bm-plan-029) | Zugeordnet | B/R | Kern | 1 |  |
| [BM-PLAN-030 · Feste Rückladetermine](03-planung.md#bm-plan-030) | Zugeordnet | B/R | Kern | 1 |  |
| [BM-PLAN-031 · Lückenloser Rückladebeleg](03-planung.md#bm-plan-031) | Zugeordnet | B/R | Kern | 1 |  |
| [BM-PLAN-032 · Doppelbuchung des Rückladebelegs verhindern](03-planung.md#bm-plan-032) | Zugeordnet | B/R | Kern | 1 |  |
| [BM-PLAN-033 · Speicherinhalt aus Energieflüssen](03-planung.md#bm-plan-033) | Offen | B/R | Kern + HA | 4 |  |
| [BM-PLAN-064 · Physische Gleichwertigkeit von Quellenblöcken](03-planung.md#bm-plan-064) | Zugeordnet | B/R | Kern | 1 |  |
| [BM-PLAN-065 · Volle Marktprüfung](03-planung.md#bm-plan-065) | Zugeordnet | B/R | Kern | 1 |  |
| [BM-PLAN-066 · Rückladebeleg nominal und unter Stress](03-planung.md#bm-plan-066) | Zugeordnet | B/R | Kern | 1 |  |
| [BM-PLAN-067 · Begrenzte Rückladesuche](03-planung.md#bm-plan-067) | Zugeordnet | B/R | Kern | 1 |  |
| [BM-PLAN-034 · Absolutes Import-Gate](03-planung.md#bm-plan-034) | Zugeordnet | B/R | Kern | 2 |  |
| [BM-PLAN-035 · Gleichwertiger Floor-Schutz](03-planung.md#bm-plan-035) | Zugeordnet | B/R | Kern | 3 |  |
| [BM-PLAN-036 · Echter Wiederaufladepunkt](03-planung.md#bm-plan-036) | Zugeordnet | B/R | Kern | 2 |  |
| [BM-PLAN-037 · Gegenfaktisch verhinderter Export](03-planung.md#bm-plan-037) | Zugeordnet | B/R | Kern | 1 |  |
| [BM-PLAN-038 · Ladeziel vor optionalem Top-up](03-planung.md#bm-plan-038) | Zugeordnet | B/R | Kern | 1 |  |
| [BM-PLAN-039 · Keine tageübergreifende Tages-Vorentnahme](03-planung.md#bm-plan-039) | Zugeordnet | B/R | Kern | 1 |  |
| [BM-PLAN-040 · Wirksame Lastpriorität](03-planung.md#bm-plan-040) | Zugeordnet | B/R | Kern | 1 |  |
| [BM-PLAN-041 · Direkter Export zuerst](03-planung.md#bm-plan-041) | Zugeordnet | B/R | Kern | 1 |  |
| [BM-PLAN-042 · Spätester gültiger Vorentnahmeslot](03-planung.md#bm-plan-042) | Zugeordnet | B/R | Kern | 1 |  |
| [BM-PLAN-043 · Restbudget statt Scheinbuchung](03-planung.md#bm-plan-043) | Zugeordnet | B/R | Kern | 1 |  |
| [BM-PLAN-044 · Laufzeitquanten und Slotenergie](03-planung.md#bm-plan-044) | Zugeordnet | B/R | Kern | 1 |  |
| [BM-PLAN-045 · Kleine Gate-Restladung](03-planung.md#bm-plan-045) | Offen | B/R | Kern | 3 |  |
| [BM-PLAN-046 · Tagesbezogener Vorentnahmeblock](03-planung.md#bm-plan-046) | Offen | B/R | Kern | 3 |  |
| [BM-PLAN-047 · Kürzung an eigener Buchung](03-planung.md#bm-plan-047) | Zugeordnet | B/R | Kern | 2 |  |
| [BM-PLAN-048 · Wirkungsgrad der Vorentnahme](03-planung.md#bm-plan-048) | Offen | B/R | Kern | 3 |  |
| [BM-PLAN-049 · Begrenzter Schwellenvergleich](03-planung.md#bm-plan-049) | Zugeordnet | B/R | Kern | 3 |  |
| [BM-PLAN-050 · Erklärte Lastbuchungen](03-planung.md#bm-plan-050) | Offen | B/R | Kern | 2 |  |
| [BM-PLAN-051 · Geplante Leistungsaufnahme](03-planung.md#bm-plan-051) | Offen | B/R | Kern + HA | 2 |  |
| [BM-PLAN-052 · Durchleitungsgrenze](03-planung.md#bm-plan-052) | Zugeordnet | B/R | Kern | 3 |  |
| [BM-PLAN-068 · Flatterprüfung des Vorentnahmeblocks](03-planung.md#bm-plan-068) | Offen | B/R | HA | 2 |  |
| [BM-PLAN-069 · Kein energielimitierter Kandidat ohne PV](03-planung.md#bm-plan-069) | Offen | B/R | Kern | 1 |  |
| [BM-PLAN-070 · Lastleistungswert nach Neustart](03-planung.md#bm-plan-070) | Offen | B/R | HA | 2 |  |
| [BM-PLAN-071 · Planungswert sichtbar](03-planung.md#bm-plan-071) | Offen | B/R | HA | 1 |  |
| [BM-PLAN-072 · Wirkliche Mindestpausen](03-planung.md#bm-plan-072) | Zugeordnet | B/R | Kern + HA | 2 |  |
| [BM-PLAN-074 · Intervallgenaue Gleichzeitigkeit](03-planung.md#bm-plan-074) | Offen | E/? | Kern | 4 | Referenzrechnung mit synthetischen Messpunkten. Reale Gerätekurve am Standort getrennt nachweisen. |
| [BM-PLAN-053 · Einspeisung nach Lasten](03-planung.md#bm-plan-053) | Zugeordnet | B/R | Kern | 2 |  |
| [BM-PLAN-054 · PV-Durchleitung für frühen Export](03-planung.md#bm-plan-054) | Zugeordnet | B/R | Kern | 1 |  |
| [BM-PLAN-055 · SOC- und Stressbedingung der Einspeisung](03-planung.md#bm-plan-055) | Zugeordnet | B/R | Kern | 1 |  |
| [BM-PLAN-056 · Projektion bekannter Ausführungsgrenzen](03-planung.md#bm-plan-056) | Zugeordnet | B/R | Kern | 1 |  |
| [BM-PLAN-057 · Befristung trotz langer Berechnung](03-planung.md#bm-plan-057) | Zugeordnet | B/R | HA | 4 |  |
| [BM-PLAN-058 · Gemeinsame zeitgebundene Gegenrechnung](03-planung.md#bm-plan-058) | Zugeordnet | B/R | Kern | 1 |  |
| [BM-PLAN-059 · Durchgehender zusammenhängender Lastlauf](03-planung.md#bm-plan-059) | Zugeordnet | B/R | Kern | 3 |  |
| [BM-PLAN-096 · Rückfall bei fehlendem Nachweis](03-planung.md#bm-plan-096) | Zugeordnet | B/R | Kern | 1 |  |
| [BM-PLAN-097 · Budget für Variantenprüfungen](03-planung.md#bm-plan-097) | Zugeordnet | B/R | Kern | 1 |  |
| [BM-PLAN-098 · Ungeprüfte Alternativen](03-planung.md#bm-plan-098) | Zugeordnet | B/R | Kern | 1 |  |
| [BM-PLAN-099 · Gemeinsame Spender](03-planung.md#bm-plan-099) | Zugeordnet | B/R | Kern | 1 |  |
| [BM-ENER-321 · Nachweise in beiden Automatikpfaden](04-energie.md#bm-ener-321) | Offen | B/T | HA | 4 | Simulierte Steuerung. Standortbeleg separat. |
| [BM-ENER-001 · Belastbare Zielbestätigung](04-energie.md#bm-ener-001) | Offen | B/T | HA | 4 | Simulierte Steuerung. Standortbeleg separat. |
| [BM-ENER-002 · Dauer der bestätigten Überlappung](04-energie.md#bm-ener-002) | Offen | B/T | HA | 4 | Simulierte Steuerung. Standortbeleg separat. |
| [BM-ENER-301 · Freigabe vor AUS](04-energie.md#bm-ener-301) | Offen | B/T | HA | 4 | Simulierte Steuerung. Standortbeleg separat. |
| [BM-ENER-302 · Unterbrochene Überlappung](04-energie.md#bm-ener-302) | Offen | B/? | HA | 4 | Simulierte Steuerung. Standortbeleg separat. |
| [BM-ENER-003 · Überholter Wechsel](04-energie.md#bm-ener-003) | Offen | E/? | HA | 3 | Simulierte Steuerung. Standortbeleg separat. |
| [BM-ENER-303 · Unklares AUS](04-energie.md#bm-ener-303) | Zugeordnet | B/R | HA | 2 |  |
| [BM-ENER-322 · Quellqualifizierter Kanalzustand](04-energie.md#bm-ener-322) | Offen | B/T | HA | 2 | Simulierte Steuerung. Standortbeleg separat. |
| [BM-ENER-324 · Unerfülltes KNX-EIN](04-energie.md#bm-ener-324) | Zugeordnet | B/L | HA | 1 |  |
| [BM-ENER-325 · Erneutes EIN nach qualifiziertem AUS](04-energie.md#bm-ener-325) | Zugeordnet | B/L | HA | 2 |  |
| [BM-ENER-326 · Manuelle Übergabe nach wiederholtem KNX-EIN](04-energie.md#bm-ener-326) | Zugeordnet | B/L | HA | 1 |  |
| [BM-ENER-004 · Vollständiger Abschluss](04-energie.md#bm-ener-004) | Offen | B/T | HA | 4 | Simulierte Steuerung. Standortbeleg separat. |
| [BM-ENER-304 · Ausstehender Schritt](04-energie.md#bm-ener-304) | Offen | E/? | HA | 2 | Simulierte Steuerung. Standortbeleg separat. |
| [BM-ENER-305 · Abhängige Inverterfreigabe](04-energie.md#bm-ener-305) | Offen | B/T | HA | 3 | Simulierte Steuerung. Standortbeleg separat. |
| [BM-ENER-306 · Bestätigte Entladesperre vor Netzteilstart](04-energie.md#bm-ener-306) | Zugeordnet | B/R | HA | 2 |  |
| [BM-ENER-315 · DC/DC-Versorgung bei Netzausfall](04-energie.md#bm-ener-315) | Zugeordnet | B/R | HA | 2 |  |
| [BM-ENER-005 · Manuell übernommene Aktoren](04-energie.md#bm-ener-005) | Offen | B/R | HA | 3 | Simulierte Steuerung. Standortbeleg separat. |
| [BM-ENER-307 · Neubewertung nach Handbetrieb](04-energie.md#bm-ener-307) | Offen | E/? | HA | 2 | Simulierte Steuerung. Standortbeleg separat. |
| [BM-ENER-006 · Vorrang der Null](04-energie.md#bm-ener-006) | Offen | B/T | HA | 2 | Simulierte Steuerung. Standortbeleg separat. |
| [BM-ENER-007 · Widerruf vor Versand](04-energie.md#bm-ener-007) | Offen | B/T | HA | 3 | Simulierte Steuerung. Standortbeleg separat. |
| [BM-ENER-308 · Nullkorrektur nach Versand](04-energie.md#bm-ener-308) | Offen | B/T | HA | 2 | Simulierte Steuerung. Standortbeleg separat. |
| [BM-ENER-309 · Neue Freigabe erst nach geordneter Null](04-energie.md#bm-ener-309) | Offen | B/? | HA | 3 | Simulierte Steuerung. Standortbeleg separat. |
| [BM-ENER-008 · Bestätigung des Nullziels](04-energie.md#bm-ener-008) | Offen | B/? | HA | 5 | Simulierte Steuerung. Standortbeleg separat. |
| [BM-ENER-310 · Späte Wirkung eines alten Exportauftrags](04-energie.md#bm-ener-310) | Offen | B/? | HA | 3 | Simulierte Steuerung. Standortbeleg separat. |
| [BM-ENER-009 · Gleichzeitige Schutzgründe](04-energie.md#bm-ener-009) | Offen | B/? | HA | 5 | Simulierte Steuerung. Standortbeleg separat. |
| [BM-ENER-311 · Stabile Null ohne Wiederholschreiben](04-energie.md#bm-ener-311) | Offen | B/T | HA | 4 | Simulierte Steuerung. Standortbeleg separat. |
| [BM-ENER-323 · Keine zusätzliche Sperrfrist nach Schutzstopp](04-energie.md#bm-ener-323) | Offen | B/? | HA | 3 | Simulierte Steuerung. Standortbeleg separat. |
| [BM-ENER-312 · Diagnose eines offenen Stopps](04-energie.md#bm-ener-312) | Offen | E/? | HA | 3 | Simulierte Steuerung. Standortbeleg separat. |
| [BM-ENER-313 · Fortsetzung und Sollwertbesitz](04-energie.md#bm-ener-313) | Offen | E/T | HA | 3 | Simulierte Steuerung. Standortbeleg separat. |
| [BM-ENER-010 · Manuelle Sollwertübernahme](04-energie.md#bm-ener-010) | Offen | B/R | HA | 2 | Simulierte Steuerung. Standortbeleg separat. |
| [BM-ENER-314 · Alter Auftrag bei Bedienerübernahme](04-energie.md#bm-ener-314) | Offen | E/? | HA | 4 | Simulierte Steuerung. Standortbeleg separat. |
| [BM-ENER-011 · Saldierender AC-Anschluss](04-energie.md#bm-ener-011) | Zugeordnet | B/R | Kern | 2 |  |
| [BM-ENER-012 · Historische Netzteilbilanz](04-energie.md#bm-ener-012) | Zugeordnet | B/R | Kern | 3 |  |
| [BM-ENER-013 · Charger-Durchsatz](04-energie.md#bm-ener-013) | Zugeordnet | B/R | Kern | 2 |  |
| [BM-ENER-014 · Erhalt vorhandener Reserve](04-energie.md#bm-ener-014) | Zugeordnet | B/R | Kern | 1 |  |
| [BM-ENER-015 · Rückkehr zu PV](04-energie.md#bm-ener-015) | Zugeordnet | B/R | Kern | 1 |  |
| [BM-ENER-016 · Bestätigte Schaltbereitschaft](04-energie.md#bm-ener-016) | Zugeordnet | B/R | Kern | 1 |  |
| [BM-ENER-017 · Nur vorhandene Netzteile](04-energie.md#bm-ener-017) | Zugeordnet | B/R | HA | 1 |  |
| [BM-ENER-018 · Nachgewiesene 48-V-Schalthysterese](04-energie.md#bm-ener-018) | Zugeordnet | B/R | HA | 1 |  |
| [BM-ENER-019 · Ungültige Spannungsmessung](04-energie.md#bm-ener-019) | Zugeordnet | B/R | HA | 1 |  |
| [BM-ENER-020 · Schutzvorrang im Quellenbetrieb](04-energie.md#bm-ener-020) | Zugeordnet | B/R | HA | 1 |  |
| [BM-ENER-021 · Wirtschaftlicher Neustartabstand](04-energie.md#bm-ener-021) | Zugeordnet | B/R | Kern | 1 |  |
| [BM-ENER-022 · Quellenphase ab Bestätigung](04-energie.md#bm-ener-022) | Zugeordnet | B/R | HA | 1 |  |
| [BM-ENER-023 · Historische Phase beim Neustart](04-energie.md#bm-ener-023) | Zugeordnet | B/R | HA | 1 |  |
| [BM-ENER-024 · Fester DC-Messersatz](04-energie.md#bm-ener-024) | Offen | B/R | Kern + HA | 2 | Simulierte Steuerung. Standortbeleg separat. |
| [BM-ENER-052 · Voraussetzungen der 24-V-Übernahme](04-energie.md#bm-ener-052) | Zugeordnet | B/R | HA | 1 |  |
| [BM-ENER-053 · Gültiger Netzstatus](04-energie.md#bm-ener-053) | Zugeordnet | B/R | HA | 1 |  |
| [BM-ENER-054 · Reserve ohne Lernwartezeit](04-energie.md#bm-ener-054) | Zugeordnet | B/R | HA | 1 |  |
| [BM-ENER-055 · Kein künstliches Halteziel](04-energie.md#bm-ener-055) | Zugeordnet | B/R | HA | 1 |  |
| [BM-ENER-056 · Keine Netzladung für Reserve](04-energie.md#bm-ener-056) | Zugeordnet | B/R | Kern | 1 |  |
| [BM-ENER-057 · Kein speichergetriebener Notexport](04-energie.md#bm-ener-057) | Zugeordnet | B/R | Kern | 1 |  |
| [BM-ENER-058 · Wirtschaftliche Phase befristen](04-energie.md#bm-ener-058) | Zugeordnet | B/R | HA | 1 |  |
| [BM-ENER-059 · Überholte Phase erklären](04-energie.md#bm-ener-059) | Zugeordnet | B/R | HA | 1 |  |
| [BM-ENER-025 · Bedienerhoheit je Schiene](04-energie.md#bm-ener-025) | Zugeordnet | B/R | HA | 3 |  |
| [BM-ENER-026 · Offener eigener Auftrag vor Übergabe](04-energie.md#bm-ener-026) | Zugeordnet | B/R | HA | 1 |  |
| [BM-ENER-027 · Persistierte Übergabe](04-energie.md#bm-ener-027) | Zugeordnet | B/R | HA | 1 |  |
| [BM-ENER-028 · Rückgabe entwertet alte Freigabe](04-energie.md#bm-ener-028) | Zugeordnet | B/R | HA | 1 |  |
| [BM-ENER-029 · Quellenaktoren exklusiv](04-energie.md#bm-ener-029) | Offen | B/R | HA | 2 | Simulierte Steuerung. Standortbeleg separat. |
| [BM-ENER-030 · Planrevision des Auftrags](04-energie.md#bm-ener-030) | Zugeordnet | B/R | HA | 5 |  |
| [BM-ENER-031 · Überlappung nach verspätetem EIN im Release](04-energie.md#bm-ener-031) | Zugeordnet | B/R | HA | 1 |  |
| [BM-ENER-035 · AC-Hysterese](04-energie.md#bm-ener-035) | Zugeordnet | B/R | HA | 2 |  |
| [BM-ENER-316 · Quellenprüfung vor AC-Auftrag](04-energie.md#bm-ener-316) | Zugeordnet | B/R | HA | 1 |  |
| [BM-ENER-317 · Widerruf bei verzögerter Inverterbestätigung](04-energie.md#bm-ener-317) | Zugeordnet | B/R | HA | 2 |  |
| [BM-ENER-318 · Manuell geführte DC-Quellen](04-energie.md#bm-ener-318) | Zugeordnet | B/R | HA | 1 |  |
| [BM-ENER-319 · Unbestätigte Invertersperre](04-energie.md#bm-ener-319) | Zugeordnet | B/R | HA | 1 |  |
| [BM-ENER-320 · Bestätigung der Live-AC-Freigabe](04-energie.md#bm-ener-320) | Zugeordnet | B/R | HA | 2 |  |
| [BM-ENER-036 · Frische der Live-Signale](04-energie.md#bm-ener-036) | Zugeordnet | B/R | HA | 1 |  |
| [BM-ENER-037 · Binäre Stellgröße](04-energie.md#bm-ener-037) | Zugeordnet | B/R | HA | 1 |  |
| [BM-ENER-038 · Sicherheitsfenster für volle Leistung](04-energie.md#bm-ener-038) | Zugeordnet | B/R | HA | 1 | Positiver realer Zusatzbetrag und vollständige elektrische Übernahme offen. |
| [BM-ENER-039 · Ablauf der Freigabe](04-energie.md#bm-ener-039) | Zugeordnet | B/R | HA | 2 |  |
| [BM-ENER-040 · Kein eigenständiger Marktvorgriff](04-energie.md#bm-ener-040) | Zugeordnet | B/R | HA | 1 |  |
| [BM-ENER-041 · SOC-Koordinatenwechsel](04-energie.md#bm-ener-041) | Zugeordnet | B/R | HA | 1 |  |
| [BM-ENER-042 · Zeitgebundener Leistungsnachweis](04-energie.md#bm-ener-042) | Offen | B/R | HA | 3 | Simulierte Steuerung. Standortbeleg separat. |
| [BM-ENER-060 · Gemeinsam belegtes Netzfenster](04-energie.md#bm-ener-060) | Zugeordnet | B/L | HA | 1 |  |
| [BM-ENER-061 · Sicherheitskurve vor Betriebsprognose](04-energie.md#bm-ener-061) | Offen | B/R | Kern + HA | 2 | Simulierte Steuerung. Standortbeleg separat. |
| [BM-ENER-062 · Wiederprüfung vor Veröffentlichung](04-energie.md#bm-ener-062) | Offen | B/R | HA + Browser | 4 | Simulierte Steuerung. Standortbeleg separat. |
| [BM-ENER-063 · Direkte Ausgabemessung hat Vorrang](04-energie.md#bm-ener-063) | Offen | B/R | HA | 1 | Simulierte Steuerung. Standortbeleg separat. |
| [BM-ENER-043 · Zwei Einspeisefreigaben](04-energie.md#bm-ener-043) | Zugeordnet | B/R | HA | 1 |  |
| [BM-ENER-044 · Bediener-Sollwert](04-energie.md#bm-ener-044) | Zugeordnet | B/R | HA | 2 |  |
| [BM-ENER-045 · Herkunft vor Übernahme](04-energie.md#bm-ener-045) | Zugeordnet | B/R | HA | 1 |  |
| [BM-ENER-046 · Laufende Exportkorrektur](04-energie.md#bm-ener-046) | Zugeordnet | B/R | HA | 1 |  |
| [BM-ENER-047 · Rückkehr zur Plangröße](04-energie.md#bm-ener-047) | Zugeordnet | B/R | HA | 1 |  |
| [BM-ENER-048 · Bekannter Schutzstopp im Release](04-energie.md#bm-ener-048) | Zugeordnet | B/R | HA | 1 |  |
| [BM-ENER-049 · Gelöste Einspeisezuordnung](04-energie.md#bm-ener-049) | Zugeordnet | B/R | HA | 1 |  |
| [BM-ENER-050 · Exportflattern nur aufwärts begrenzen](04-energie.md#bm-ener-050) | Zugeordnet | B/R | HA | 1 |  |
| [BM-ENER-051 · Unabhängiger Schutzstopp pro Last](04-energie.md#bm-ener-051) | Zugeordnet | B/R | HA | 1 |  |
| [BM-ENER-064 · Ziel-SOC-Stopp mit Lade-Gate](04-energie.md#bm-ener-064) | Zugeordnet | B/R | HA | 1 |  |
| [BM-ENER-065 · Bestätigtes AUS bestimmt Neustartpause](04-energie.md#bm-ener-065) | Zugeordnet | B/R | HA | 1 |  |
| [BM-ENER-066 · Unabhängige Leistungsnormierung](04-energie.md#bm-ener-066) | Zugeordnet | B/R | HA | 1 |  |
| [BM-LAST-001 · Planung bei ausgefallenem Pflichtsensor](05-verbraucher.md#bm-last-001) | Offen | B/L | HA | 2 |  |
| [BM-LAST-002 · Optionale Leistungsmessung](05-verbraucher.md#bm-last-002) | Zugeordnet | B/L | HA | 1 |  |
| [BM-LAST-003 · Bindende Verfügbarkeitsentität](05-verbraucher.md#bm-last-003) | Offen | B/L | HA | 2 |  |
| [BM-LAST-004 · Voreinstellung der Pflichtmessung](05-verbraucher.md#bm-last-004) | Zugeordnet | B/L | HA | 1 |  |
| [BM-LAST-005 · Gültigkeit bei unverändertem Messwert](05-verbraucher.md#bm-last-005) | Offen | B/L | HA | 3 |  |
| [BM-LAST-006 · Widerruf beim Ausfall](05-verbraucher.md#bm-last-006) | Zugeordnet | B/L | HA | 1 |  |
| [BM-LAST-007 · Ausstehender Start](05-verbraucher.md#bm-last-007) | Zugeordnet | B/L | HA | 1 |  |
| [BM-LAST-008 · Stopp bei Freigabeverlust](05-verbraucher.md#bm-last-008) | Offen | B/L | HA | 1 |  |
| [BM-LAST-009 · Fremde oder unerreichbare Aktoren](05-verbraucher.md#bm-last-009) | Zugeordnet | B/L | HA | 2 |  |
| [BM-LAST-010 · Fremder Ladehelfer](05-verbraucher.md#bm-last-010) | Zugeordnet | B/L | HA | 2 |  |
| [BM-LAST-011 · Planbarer Kaskadenabschnitt](05-verbraucher.md#bm-last-011) | Zugeordnet | B/L | HA | 1 |  |
| [BM-LAST-012 · Kaskadenfreigabe in der Ausführung](05-verbraucher.md#bm-last-012) | Zugeordnet | B/L | HA | 3 |  |
| [BM-LAST-013 · Rückkehr der Freigabe](05-verbraucher.md#bm-last-013) | Offen | B/L | HA | 1 |  |
| [BM-LAST-014 · Bestätigte Nullmessung](05-verbraucher.md#bm-last-014) | Zugeordnet | B/L | HA | 1 |  |
| [BM-LAST-015 · Sensorzuordnung für Pflichtmessung](05-verbraucher.md#bm-last-015) | Zugeordnet | B/L | HA | 1 |  |
| [BM-LAST-016 · Hausversorgung vor Zusatzlast](05-verbraucher.md#bm-last-016) | Zugeordnet | B/R | Kern | 3 |  |
| [BM-LAST-017 · Rang der Last](05-verbraucher.md#bm-last-017) | Zugeordnet | B/R | HA | 2 |  |
| [BM-LAST-018 · Rangänderung und Altbestand](05-verbraucher.md#bm-last-018) | Zugeordnet | B/R | HA | 2 |  |
| [BM-LAST-094 · Reservebeleg der niedrigeren Inverter-Schwelle](05-verbraucher.md#bm-last-094) | Zugeordnet | B/R | Kern | 2 |  |
| [BM-LAST-020 · Vorrang vor vorgezogener Einspeisung](05-verbraucher.md#bm-last-020) | Zugeordnet | B/R | Kern | 5 |  |
| [BM-LAST-021 · Nur bestätigte Schaltstellung](05-verbraucher.md#bm-last-021) | Zugeordnet | B/R | HA | 3 |  |
| [BM-LAST-022 · Begrenzte Schaltwiederholung](05-verbraucher.md#bm-last-022) | Zugeordnet | B/R | HA | 2 |  |
| [BM-LAST-023 · Unabhängige Schutzabschaltung](05-verbraucher.md#bm-last-023) | Zugeordnet | B/R | HA | 4 |  |
| [BM-LAST-024 · Manuelle Aktorübergabe](05-verbraucher.md#bm-last-024) | Zugeordnet | B/R | HA | 3 |  |
| [BM-LAST-025 · Wiederaufnahme nach Übergabe](05-verbraucher.md#bm-last-025) | Zugeordnet | B/R | HA | 2 |  |
| [BM-LAST-026 · Gemessener Netzbezug](05-verbraucher.md#bm-last-026) | Zugeordnet | B/R | HA | 3 |  |
| [BM-LAST-027 · Gebuchte Laufzeit](05-verbraucher.md#bm-last-027) | Zugeordnet | B/R | HA | 3 |  |
| [BM-LAST-028 · Nahtlose Verlängerung](05-verbraucher.md#bm-last-028) | Zugeordnet | B/R | HA | 3 |  |
| [BM-LAST-029 · Auto-Eingang und Passthrough](05-verbraucher.md#bm-last-029) | Zugeordnet | B/R | HA | 3 |  |
| [BM-LAST-030 · Keep-on-Eingang](05-verbraucher.md#bm-last-030) | Zugeordnet | B/R | HA | 1 |  |
| [BM-LAST-031 · Getrennter Ladeaktor](05-verbraucher.md#bm-last-031) | Zugeordnet | B/R | HA | 1 |  |
| [BM-LAST-032 · Ladebedarfs-SOC eines schlafenden Geräts](05-verbraucher.md#bm-last-032) | Zugeordnet | B/R | Kern + HA + Browser | 7 |  |
| [BM-LAST-033 · Eingefrorener Last-SOC](05-verbraucher.md#bm-last-033) | Zugeordnet | B/R | HA | 3 |  |
| [BM-LAST-034 · Eingangshistorie und Schalthoheit](05-verbraucher.md#bm-last-034) | Zugeordnet | B/R | HA | 3 |  |
| [BM-LAST-093 · Ausdrückliche Eingangsabschaltung](05-verbraucher.md#bm-last-093) | Offen | B/R | HA | 2 |  |
| [BM-LAST-095 · Ladeziel mit separatem Gate](05-verbraucher.md#bm-last-095) | Zugeordnet | B/R | HA | 4 |  |
| [BM-LAST-035 · Gültige lineare Kaskade](05-verbraucher.md#bm-last-035) | Zugeordnet | B/R | HA | 3 |  |
| [BM-LAST-036 · Vorrang der Endlast](05-verbraucher.md#bm-last-036) | Zugeordnet | B/R | Kern | 1 |  |
| [BM-LAST-037 · Wiederaufladung aus direkter PV](05-verbraucher.md#bm-last-037) | Zugeordnet | B/R | Kern | 4 |  |
| [BM-LAST-038 · Zusätzliche Speicherladung](05-verbraucher.md#bm-last-038) | Zugeordnet | B/R | Kern | 3 |  |
| [BM-LAST-039 · Belegte Aux-Entladung](05-verbraucher.md#bm-last-039) | Zugeordnet | B/R | Kern | 2 |  |
| [BM-LAST-040 · Aufwecken in elektrischer Reihenfolge](05-verbraucher.md#bm-last-040) | Zugeordnet | B/R | HA | 2 |  |
| [BM-LAST-041 · Bestätigung des geschalteten Pfads](05-verbraucher.md#bm-last-041) | Zugeordnet | B/R | HA | 1 |  |
| [BM-LAST-042 · Versorgung beim Kaskadenwechsel](05-verbraucher.md#bm-last-042) | Zugeordnet | B/R | HA | 3 |  |
| [BM-LAST-043 · Geordnete Kaskadenabschaltung](05-verbraucher.md#bm-last-043) | Zugeordnet | B/R | HA | 3 |  |
| [BM-LAST-044 · Abgegebenes Mitglied](05-verbraucher.md#bm-last-044) | Zugeordnet | B/R | HA | 3 |  |
| [BM-LAST-045 · Ausgelöster Endlasttest](05-verbraucher.md#bm-last-045) | Zugeordnet | B/R | HA | 2 |  |
| [BM-LAST-046 · Ausgangszustand nach Endlasttest](05-verbraucher.md#bm-last-046) | Zugeordnet | B/R | HA | 2 |  |
| [BM-LAST-047 · Sichere Grenzen des Endlasttests](05-verbraucher.md#bm-last-047) | Zugeordnet | B/R | HA | 4 |  |
| [BM-LAST-048 · Kaskadenenergie beim Verbrauchslernen](05-verbraucher.md#bm-last-048) | Zugeordnet | B/R | HA | 1 |  |
| [BM-LAST-049 · Zeitgültige Verbrauchszuordnung](05-verbraucher.md#bm-last-049) | Zugeordnet | B/R | HA | 2 |  |
| [BM-LAST-050 · Explizite Reparatur des Verbrauchsprofils](05-verbraucher.md#bm-last-050) | Zugeordnet | B/R | HA | 2 |  |
| [BM-LAST-051 · Optionale Gerätewerte](05-verbraucher.md#bm-last-051) | Zugeordnet | B/R | HA | 1 |  |
| [BM-LAST-052 · Normierte Gerätezeiten](05-verbraucher.md#bm-last-052) | Zugeordnet | B/R | HA | 3 |  |
| [BM-LAST-053 · Tatsächlicher Programmstart](05-verbraucher.md#bm-last-053) | Zugeordnet | B/R | HA | 2 |  |
| [BM-LAST-054 · Prognose eines laufenden Programms](05-verbraucher.md#bm-last-054) | Zugeordnet | B/R | HA | 2 |  |
| [BM-LAST-055 · Vollständiger Lernlauf](05-verbraucher.md#bm-last-055) | Zugeordnet | B/R | HA | 3 |  |
| [BM-LAST-056 · Energie aus Messlauf](05-verbraucher.md#bm-last-056) | Zugeordnet | B/R | HA | 2 |  |
| [BM-LAST-057 · Programmzuordnung](05-verbraucher.md#bm-last-057) | Zugeordnet | B/R | HA | 2 |  |
| [BM-LAST-058 · Zuordnung einer Lernprobe](05-verbraucher.md#bm-last-058) | Zugeordnet | B/R | HA | 1 |  |
| [BM-LAST-059 · Programmspezifisches Profil](05-verbraucher.md#bm-last-059) | Zugeordnet | B/R | HA | 2 |  |
| [BM-LAST-060 · Speicherung abgeschlossener Profile](05-verbraucher.md#bm-last-060) | Zugeordnet | B/R | HA | 2 |  |
| [BM-LAST-061 · Programmauswahl für Vorschau](05-verbraucher.md#bm-last-061) | Zugeordnet | B/R | HA | 1 |  |
| [BM-LAST-062 · Geschaltete Geräteversorgung](05-verbraucher.md#bm-last-062) | Zugeordnet | B/L | HA | 2 |  |
| [BM-LAST-063 · Optionale Ausfallsperre für Haushaltsgeräte](05-verbraucher.md#bm-last-063) | Zugeordnet | B/L | HA | 2 |  |
| [BM-LAST-064 · Geräteenergie im Verbrauchsprofil](05-verbraucher.md#bm-last-064) | Zugeordnet | B/L | HA | 9 |  |
| [BM-LAST-065 · Geräteempfehlung zur manuellen Nutzung](05-verbraucher.md#bm-last-065) | Zugeordnet | B/R | Kern + HA + Browser | 4 |  |
| [BM-LAST-070 · Erreichbarer Tageshöchststand](05-verbraucher.md#bm-last-070) | Zugeordnet | B/R | Kern | 2 |  |
| [BM-LAST-072 · Mindestladeziel eines Speichers](05-verbraucher.md#bm-last-072) | Zugeordnet | B/R | Kern | 3 |  |
| [BM-LAST-073 · Reihenfolge der Speicheraufgaben](05-verbraucher.md#bm-last-073) | Zugeordnet | B/R | Kern | 3 |  |
| [BM-LAST-074 · Erfasster Lauf in der Referenz](05-verbraucher.md#bm-last-074) | Zugeordnet | B/R | Kern + HA | 2 |  |
| [BM-LAST-075 · Lernen typischer Lastleistung](05-verbraucher.md#bm-last-075) | Zugeordnet | B/R | HA | 4 |  |
| [BM-LAST-076 · Manuelle Leistungskalibrierung](05-verbraucher.md#bm-last-076) | Zugeordnet | B/R | HA | 4 |  |
| [BM-LAST-077 · Anhaltende Leistungsabweichung](05-verbraucher.md#bm-last-077) | Zugeordnet | B/R | HA | 3 |  |
| [BM-LAST-078 · Gelatchte Last im Schattenplan](05-verbraucher.md#bm-last-078) | Zugeordnet | B/R | HA | 4 |  |
| [BM-LAST-079 · Behälterprognose als Hinweis](05-verbraucher.md#bm-last-079) | Zugeordnet | B/R | HA | 3 |  |
| [BM-LAST-080 · Mindestpause nach kurzer Planunterbrechung](05-verbraucher.md#bm-last-080) | Zugeordnet | B/R | HA | 4 |  |
| [BM-LAST-081 · Fossibot-Ladesteuerung](05-verbraucher.md#bm-last-081) | Zugeordnet | B/R | HA | 3 |  |
| [BM-LAST-082 · Abgleich der Fossibot-Ladepause](05-verbraucher.md#bm-last-082) | Zugeordnet | B/R | HA | 3 |  |
| [BM-LAST-083 · Meldung fehlender physischer Ladepause](05-verbraucher.md#bm-last-083) | Zugeordnet | B/R | HA | 2 |  |
| [BM-LAST-085 · Ausführungsgrenzen in der Lastenanzeige](05-verbraucher.md#bm-last-085) | Zugeordnet | B/R | Node | 1 |  |
| [BM-LAST-086 · Freeze-Nachweis bei Stillstand](05-verbraucher.md#bm-last-086) | Zugeordnet | B/R | HA | 2 |  |
| [BM-LAST-087 · Freeze-Nachweis bei Ladepause](05-verbraucher.md#bm-last-087) | Zugeordnet | B/R | HA | 3 |  |
| [BM-LAST-088 · Zeitstempel der Last-SOC-Ablesung](05-verbraucher.md#bm-last-088) | Zugeordnet | B/R | HA | 3 |  |
| [BM-LAST-089 · Unbelegte historische Kaskadenzuordnung](05-verbraucher.md#bm-last-089) | Zugeordnet | B/R | HA | 1 |  |
| [BM-LAST-090 · Gerätewerte nach fehlgeschlagener Planung](05-verbraucher.md#bm-last-090) | Zugeordnet | B/R | HA + Browser | 2 |  |
| [BM-LAST-091 · Begründete Lernbeobachtungen](05-verbraucher.md#bm-last-091) | Zugeordnet | B/R | HA | 3 |  |
| [BM-BET-001 · Ressource](06-betrieb.md#bm-bet-001) | Zugeordnet | B/R | HA | 1 |  |
| [BM-BET-002 · Inverteranzeige](06-betrieb.md#bm-bet-002) | Zugeordnet | B/R | Node | 1 |  |
| [BM-BET-003 · Letzter Plan](06-betrieb.md#bm-bet-003) | Zugeordnet | B/R | Browser + Node | 2 |  |
| [BM-BET-004 · Entitätswechsel](06-betrieb.md#bm-bet-004) | Zugeordnet | B/R | Node | 2 |  |
| [BM-BET-005 · Quellengesundheit](06-betrieb.md#bm-bet-005) | Zugeordnet | B/R | Node | 1 |  |
| [BM-BET-006 · Marktquelle](06-betrieb.md#bm-bet-006) | Zugeordnet | B/R | HA + Browser + Node | 12 |  |
| [BM-BET-007 · Leere Tagesbilanz](06-betrieb.md#bm-bet-007) | Zugeordnet | B/R | Node | 1 |  |
| [BM-BET-008 · Auswahl eigenständiger Lasten](06-betrieb.md#bm-bet-008) | Zugeordnet | B/R | Node | 1 |  |
| [BM-BET-009 · Identität der Zeitraumwahl](06-betrieb.md#bm-bet-009) | Zugeordnet | B/R | Node | 1 |  |
| [BM-BET-010 · Teilslotenergie](06-betrieb.md#bm-bet-010) | Zugeordnet | B/R | Node | 1 |  |
| [BM-BET-011 · Kaskadenenergie](06-betrieb.md#bm-bet-011) | Zugeordnet | B/R | Node | 1 |  |
| [BM-BET-012 · Anlagenzeit](06-betrieb.md#bm-bet-012) | Zugeordnet | B/R | Node | 1 |  |
| [BM-BET-013 · Doppelte Lokalzeit](06-betrieb.md#bm-bet-013) | Zugeordnet | B/R | Browser + Node | 3 |  |
| [BM-BET-014 · Bedienung per Tastatur](06-betrieb.md#bm-bet-014) | Zugeordnet | B/R | Browser + Node | 4 |  |
| [BM-BET-015 · Haushaltsgeräte-Sensoren](06-betrieb.md#bm-bet-015) | Zugeordnet | B/R | HA | 1 |  |
| [BM-BET-016 · Verfügbare Gerätedaten](06-betrieb.md#bm-bet-016) | Zugeordnet | B/R | HA | 1 |  |
| [BM-BET-017 · Sprache der Karten](06-betrieb.md#bm-bet-017) | Zugeordnet | B/R | Node | 1 |  |
| [BM-BET-018 · Sprachrückfall](06-betrieb.md#bm-bet-018) | Zugeordnet | B/R | Node | 1 |  |
| [BM-BET-019 · Sprache der Nachricht](06-betrieb.md#bm-bet-019) | Zugeordnet | B/R | HA | 1 |  |
| [BM-BET-020 · Zustandsübersetzung](06-betrieb.md#bm-bet-020) | Zugeordnet | B/R | Node | 2 |  |
| [BM-BET-093 · Entitäten der vorgezogenen Einspeisung](06-betrieb.md#bm-bet-093) | Zugeordnet | B/R | HA | 3 |  |
| [BM-BET-094 · Veröffentlichte Einspeiseplanung](06-betrieb.md#bm-bet-094) | Offen | B/R | HA | 2 |  |
| [BM-BET-095 · Energie des ausgewählten Einspeiseintervalls](06-betrieb.md#bm-bet-095) | Zugeordnet | B/R | Browser | 1 |  |
| [BM-BET-096 · Tageswerte der vorgezogenen Einspeisung](06-betrieb.md#bm-bet-096) | Offen | B/R | Browser | 1 |  |
| [BM-BET-021 · Profil exportieren](06-betrieb.md#bm-bet-021) | Zugeordnet | B/R | HA | 1 |  |
| [BM-BET-022 · Stundenplan exportieren](06-betrieb.md#bm-bet-022) | Zugeordnet | B/R | HA | 1 |  |
| [BM-BET-023 · Exportziel](06-betrieb.md#bm-bet-023) | Offen | B/R | HA | 2 |  |
| [BM-BET-024 · Dateityp](06-betrieb.md#bm-bet-024) | Zugeordnet | B/R | HA | 1 |  |
| [BM-BET-025 · Ablauf eines Downloads](06-betrieb.md#bm-bet-025) | Zugeordnet | B/79 | HA | 1 | Abgelöst durch geschützten Download mit Kontobindung. |
| [BM-BET-026 · Neustart während der Downloadfrist](06-betrieb.md#bm-bet-026) | Zugeordnet | B/79 | HA | 4 | Abgelöst durch geschützten Download mit Kontobindung. |
| [BM-BET-027 · Ziel des Endlasttests](06-betrieb.md#bm-bet-027) | Zugeordnet | B/R | HA | 1 |  |
| [BM-BET-028 · Reparaturzeitraum](06-betrieb.md#bm-bet-028) | Zugeordnet | B/R | HA | 1 |  |
| [BM-BET-029 · WebSocket-Zugang](06-betrieb.md#bm-bet-029) | Zugeordnet | B/R | HA | 1 |  |
| [BM-BET-030 · WebSocket-Einträge](06-betrieb.md#bm-bet-030) | Zugeordnet | B/R | HA | 1 |  |
| [BM-BET-031 · WebSocket-Geräte](06-betrieb.md#bm-bet-031) | Zugeordnet | B/R | HA | 1 |  |
| [BM-BET-032 · Lesender Zugriff](06-betrieb.md#bm-bet-032) | Zugeordnet | B/R | HA | 1 |  |
| [BM-BET-033 · Geheimnisse in Diagnosen](06-betrieb.md#bm-bet-033) | Zugeordnet | I/R | HA | 1 |  |
| [BM-BET-034 · Lokale Betriebsdaten](06-betrieb.md#bm-bet-034) | Offen | B/R | HA | 3 | Ergänzende Inspektion der lokalen Datenwege im Prüfregister. |
| [BM-BET-089 · Standardablage für Exporte](06-betrieb.md#bm-bet-089) | Offen | B/R | HA | 2 |  |
| [BM-BET-090 · Angemeldeter Browserdownload](06-betrieb.md#bm-bet-090) | Offen | B/79 | HA + Browser | 6 | Abgelöst durch geschützten Download mit Kontobindung. |
| [BM-BET-091 · Hinweis zum Downloadzugriff](06-betrieb.md#bm-bet-091) | Offen | B/79 | HA | 1 | Abgelöst durch geschützten Download mit Kontobindung. |
| [BM-BET-092 · Stundenexport ohne Plan](06-betrieb.md#bm-bet-092) | Zugeordnet | B/R | HA | 1 |  |
| [BM-BET-035 · Planbezug einer Messung](06-betrieb.md#bm-bet-035) | Zugeordnet | B/R | HA | 2 |  |
| [BM-BET-036 · Schaltbeobachtung](06-betrieb.md#bm-bet-036) | Zugeordnet | B/R | HA | 1 |  |
| [BM-BET-037 · Begrenzung der Messquellen](06-betrieb.md#bm-bet-037) | Offen | B/R | HA | 2 |  |
| [BM-BET-038 · Messlücke](06-betrieb.md#bm-bet-038) | Zugeordnet | B/R | HA | 1 |  |
| [BM-BET-039 · Integrationsdauer](06-betrieb.md#bm-bet-039) | Zugeordnet | B/R | HA | 2 |  |
| [BM-BET-040 · Tageszuordnung](06-betrieb.md#bm-bet-040) | Zugeordnet | B/R | HA | 1 |  |
| [BM-BET-041 · HA-Ausfallzeit](06-betrieb.md#bm-bet-041) | Zugeordnet | B/R | HA | 1 |  |
| [BM-BET-042 · Detailalter](06-betrieb.md#bm-bet-042) | Zugeordnet | B/R | HA | 3 |  |
| [BM-BET-043 · Ereignisbudget](06-betrieb.md#bm-bet-043) | Zugeordnet | B/R | HA | 2 |  |
| [BM-BET-044 · Speicherplatz auf Disk](06-betrieb.md#bm-bet-044) | Zugeordnet | B/R | HA | 3 |  |
| [BM-BET-045 · Aufbewahrte Datenblöcke](06-betrieb.md#bm-bet-045) | Zugeordnet | B/R | HA | 2 |  |
| [BM-BET-046 · Logischer Speicherumfang](06-betrieb.md#bm-bet-046) | Zugeordnet | B/R | HA | 2 |  |
| [BM-BET-047 · Tagesberichtsgrenze](06-betrieb.md#bm-bet-047) | Zugeordnet | B/R | HA | 3 |  |
| [BM-BET-048 · Schreibsperre beim Start](06-betrieb.md#bm-bet-048) | Zugeordnet | B/R | HA | 1 |  |
| [BM-BET-049 · Schreibfreigabe](06-betrieb.md#bm-bet-049) | Zugeordnet | B/R | HA | 1 |  |
| [BM-BET-050 · Erstinstallation](06-betrieb.md#bm-bet-050) | Zugeordnet | B/R | HA | 1 |  |
| [BM-BET-051 · Fehlgeschlagene Wiederherstellung](06-betrieb.md#bm-bet-051) | Zugeordnet | B/R | HA | 1 |  |
| [BM-BET-052 · Beschädigter Teilbestand](06-betrieb.md#bm-bet-052) | Zugeordnet | B/R | HA | 1 |  |
| [BM-BET-053 · Atomare Veröffentlichung](06-betrieb.md#bm-bet-053) | Zugeordnet | B/R | HA | 1 |  |
| [BM-BET-054 · Reproduzierbare Planeingabe](06-betrieb.md#bm-bet-054) | Zugeordnet | B/R | HA | 1 |  |
| [BM-BET-055 · Offline-Vergleich](06-betrieb.md#bm-bet-055) | Zugeordnet | B/R | Kern | 1 |  |
| [BM-BET-056 · Beobachtungsintervalle](06-betrieb.md#bm-bet-056) | Zugeordnet | B/R | Kern | 1 |  |
| [BM-BET-057 · Energieabweichung](06-betrieb.md#bm-bet-057) | Zugeordnet | B/R | Kern | 1 |  |
| [BM-BET-058 · Rastervergleich](06-betrieb.md#bm-bet-058) | Zugeordnet | B/R | Kern | 1 |  |
| [BM-BET-059 · Erste Planung](06-betrieb.md#bm-bet-059) | Zugeordnet | B/R | HA | 1 |  |
| [BM-BET-060 · Serielle Planung](06-betrieb.md#bm-bet-060) | Zugeordnet | B/R | HA | 1 |  |
| [BM-BET-061 · Schutz unter Rechenlast](06-betrieb.md#bm-bet-061) | Zugeordnet | B/R | HA | 2 |  |
| [BM-BET-062 · Veralteter Plan](06-betrieb.md#bm-bet-062) | Zugeordnet | B/R | HA | 1 |  |
| [BM-BET-063 · Entladen der Integration](06-betrieb.md#bm-bet-063) | Teilbeleg | B/R | HA | 2 |  |
| [BM-BET-064 · Zuordnung des Exportzählers](06-betrieb.md#bm-bet-064) | Zugeordnet | B/R | HA | 2 |  |
| [BM-BET-065 · Erste Ablesung](06-betrieb.md#bm-bet-065) | Zugeordnet | B/R | HA | 1 |  |
| [BM-BET-066 · Zählereinheit](06-betrieb.md#bm-bet-066) | Offen | B/R | HA | 2 |  |
| [BM-BET-067 · Zählersprung](06-betrieb.md#bm-bet-067) | Zugeordnet | B/R | HA | 2 |  |
| [BM-BET-068 · Korrektur externer Lasten](06-betrieb.md#bm-bet-068) | Zugeordnet | B/R | HA | 1 |  |
| [BM-BET-069 · Übertrag aus externer Messung](06-betrieb.md#bm-bet-069) | Zugeordnet | B/R | HA | 2 |  |
| [BM-BET-070 · Geschätzte Lastenergie](06-betrieb.md#bm-bet-070) | Zugeordnet | B/R | HA | 1 |  |
| [BM-BET-071 · Vorgezogener Export im Tagesbericht](06-betrieb.md#bm-bet-071) | Offen | B/R | HA | 4 |  |
| [BM-BET-072 · Tagesprognose mit Istanteil](06-betrieb.md#bm-bet-072) | Offen | B/R | HA | 2 |  |
| [BM-BET-073 · Tageswechsel der Zähler](06-betrieb.md#bm-bet-073) | Zugeordnet | B/R | HA | 1 |  |
| [BM-BET-074 · Wiederaufnahme der Zähler](06-betrieb.md#bm-bet-074) | Zugeordnet | B/R | HA | 3 |  |
| [BM-BET-075 · Energiedashboard](06-betrieb.md#bm-bet-075) | Zugeordnet | B/R | HA | 1 |  |
| [BM-BET-076 · Anzeige des Istanteils](06-betrieb.md#bm-bet-076) | Offen | B/R | Browser | 1 |  |
| [BM-BET-077 · Rückwirkungsfreie Messung](06-betrieb.md#bm-bet-077) | Offen | B/R | HA | 1 |  |
| [BM-BET-097 · Ungültige Energiezählerwerte](06-betrieb.md#bm-bet-097) | Offen | B/R | HA | 1 |  |
| [BM-BET-098 · Beschädigte gespeicherte Energiebilanz](06-betrieb.md#bm-bet-098) | Offen | B/R | HA | 1 |  |
| [BM-BET-101 · Entfernte Ist-Sensoren](06-betrieb.md#bm-bet-101) | Zugeordnet | B/R | HA | 2 |  |
| [BM-BET-102 · Aktualisierung bei Zählermeldung](06-betrieb.md#bm-bet-102) | Offen | B/R | HA | 2 |  |
| [BM-BET-103 · Neue Ausgangsmessung nach Ausfall](06-betrieb.md#bm-bet-103) | Offen | B/R | HA | 2 | Wird während der Lücke gespeichert, entfällt der alte Bezugsstand. Die erste gültige Meldung wird dann zur Basis. |
| [BM-BET-104 · Zählersprung ohne Zeitbezug](06-betrieb.md#bm-bet-104) | Offen | B/R | HA | 1 |  |
| [BM-BET-105 · Ersatz für unbekannte Zählereinheit](06-betrieb.md#bm-bet-105) | Zugeordnet | B/R | HA | 1 |  |
| [BM-BET-106 · Korrekturschuld über Abrechnungsgrenzen](06-betrieb.md#bm-bet-106) | Offen | B/R | HA | 2 |  |
| [BM-BET-107 · Ist-Attribut der SOC-Prognose](06-betrieb.md#bm-bet-107) | Zugeordnet | B/R | HA | 3 |  |
| [BM-BET-108 · Laufzeitschätzung nach Neustart](06-betrieb.md#bm-bet-108) | Offen | B/R | HA | 1 |  |
| [BM-BET-109 · Wiederaufnahme des Einspeiseintegrals](06-betrieb.md#bm-bet-109) | Offen | B/R | HA | 1 |  |
| [BM-BET-110 · Tageswerte als Energiesensoren](06-betrieb.md#bm-bet-110) | Zugeordnet | B/R | HA | 2 |  |
| [BM-BET-111 · Messstand bei Planpublikation](06-betrieb.md#bm-bet-111) | Zugeordnet | B/R | HA | 1 |  |
| [BM-BET-078 · Sprachvarianten der Integration](06-betrieb.md#bm-bet-078) | Zugeordnet | B/R | HA | 1 |  |
| [BM-BET-079 · Sprache des Tabellenexports](06-betrieb.md#bm-bet-079) | Zugeordnet | B/R | HA | 1 |  |
| [BM-BET-080 · Eigener Kartentitel](06-betrieb.md#bm-bet-080) | Zugeordnet | B/R | Node | 1 |  |
| [BM-BET-081 · Dateiname eines Downloads](06-betrieb.md#bm-bet-081) | Zugeordnet | B/79 | HA | 1 | Abgelöst durch geschützten Download mit Kontobindung. |
| [BM-BET-082 · Sichtbare Archiv-Schreibfreigabe](06-betrieb.md#bm-bet-082) | Zugeordnet | B/R | HA | 3 |  |
| [BM-BET-083 · Getrennte Persistenz](06-betrieb.md#bm-bet-083) | Offen | B/R | HA | 3 |  |
| [BM-BET-084 · Cursor in einer Lücke](06-betrieb.md#bm-bet-084) | Offen | B/R | Browser | 1 |  |
| [BM-BET-085 · Teilintervall am Horizont](06-betrieb.md#bm-bet-085) | Zugeordnet | B/R | Node | 1 |  |
| [BM-BET-086 · Eintragsspezifischer Abruf](06-betrieb.md#bm-bet-086) | Offen | B/R | Browser | 2 |  |
| [BM-BET-087 · Replay-Datenformat](06-betrieb.md#bm-bet-087) | Zugeordnet | B/R | Kern + HA | 3 |  |
| [BM-BET-088 · Tagesrekonstruktion](06-betrieb.md#bm-bet-088) | Zugeordnet | B/R | HA | 2 |  |
| [BM-BET-099 · Abschaltung nach Topologieänderung](06-betrieb.md#bm-bet-099) | Zugeordnet | B/R | HA | 2 |  |
| [BM-BET-100 · Ausstehende Altaktor-Abschaltung](06-betrieb.md#bm-bet-100) | Zugeordnet | B/R | HA | 1 |  |
| [BM-PRESENCE-01 · Anwesenheit und Urlaub](06-betrieb.md#bm-presence-01) | Neu | B/79 | HA | 4 | Neuer Vertrag zur Anwesenheitserkennung. |
| [BM-PRESENCE-02 · Evidenz und Haustiere](06-betrieb.md#bm-presence-02) | Neu | B/79 | HA | 3 | Neuer Vertrag zur Anwesenheitserkennung. |
| [BM-PRESENCE-03 · Abreise und Rückkehr](06-betrieb.md#bm-presence-03) | Neu | B/79 | HA | 3 | Neuer Vertrag zur Anwesenheitserkennung. |
| [BM-PRESENCE-04 · Besuchsfrist](06-betrieb.md#bm-presence-04) | Neu | B/79 | HA | 2 | Neuer Vertrag zur Anwesenheitserkennung. |
| [BM-PRESENCE-05 · Schalthoheit und Beobachtung](06-betrieb.md#bm-presence-05) | Neu | B/79 | HA | 6 | Neuer Vertrag zur Anwesenheitserkennung. |
| [BM-PRESENCE-06 · Verbrauch und Korrektur](06-betrieb.md#bm-presence-06) | Neu | B/79 | HA | 4 | Neuer Vertrag zur Anwesenheitserkennung. |
| [BM-PRESENCE-07 · Diagnose und Aktualisierung](06-betrieb.md#bm-presence-07) | Neu | B/79 | HA + Browser | 4 | Neuer Vertrag zur Anwesenheitserkennung. |

## Weitere Nachweise

| Regel | Prüfsuite | Testdefinitionen |
|---|---|---:|
| [BM-ANL-029 · Löschung der Laufzeit- und Lernprofilspeicher](01-anlage.md#bm-anl-029) | HA | 4 |
| [BM-ANL-030 · Separate Freigaben](01-anlage.md#bm-anl-030) | HA | 1 |
| [BM-ANL-031 · Bindungen vor Aktivierung prüfen](01-anlage.md#bm-anl-031) | HA | 9 |
| [BM-ANL-032 · Bestätigte Übergabe der regulären Sperre](01-anlage.md#bm-anl-032) | HA | 4 |
| [BM-ANL-033 · Bestandsbetrieb ohne Freigabe](01-anlage.md#bm-anl-033) | HA | 3 |
| [BM-BET-141 · Bedingte SOC-Kurve als Hauptanzeige](06-betrieb.md#bm-bet-141) | HA und Browser | 9 |
| [BM-BET-142 · Fremde Aktualisierungen gezielt verarbeiten](06-betrieb.md#bm-bet-142) | Browser und Node | 3 |
| [BM-BET-143 · Offenen Geräteverlauf erhalten](06-betrieb.md#bm-bet-143) | Browser | 1 |
| [BM-BET-144 · Verspätete Planquelle erkennen](06-betrieb.md#bm-bet-144) | Browser | 3 |
| [BM-BET-145 · Autorisierte speicherbezogene Aktionen](06-betrieb.md#bm-bet-145) | HA | 1 |
| [BM-BET-146 · Ein Auftrag pro Speicher](06-betrieb.md#bm-bet-146) | HA | 2 |
| [BM-BET-147 · Betriebssichere Auftragsdaten](06-betrieb.md#bm-bet-147) | HA | 14 |
| [BM-BET-148 · Änderungsfreie Vorschau](06-betrieb.md#bm-bet-148) | HA | 2 |
| [BM-BET-149 · Getrennte Plan- und Ist-Anzeige](06-betrieb.md#bm-bet-149) | HA und Browser | 5 |
| [BM-BET-150 · Karten folgen den Speicherentitäten](06-betrieb.md#bm-bet-150) | Browser und Node | 2 |
| [BM-BET-151 · Zeitauswahl in HA-Ortszeit](06-betrieb.md#bm-bet-151) | Browser und Node | 3 |
| [BM-BET-152 · Aufträge in den Karten bedienen](06-betrieb.md#bm-bet-152) | Browser | 2 |
| [BM-BET-153 · Auftragsdaten am Speichergerät](06-betrieb.md#bm-bet-153) | HA | 2 |
| [BM-BET-154 · Ziel und Zeitgrenzen validieren](06-betrieb.md#bm-bet-154) | Kern und HA und Browser und Node | 9 |
| [BM-BET-155 · Netzladespur in der SOC-Prognose](06-betrieb.md#bm-bet-155) | Browser | 1 |
| [BM-BET-156 · Eigener Menüeintrag](06-betrieb.md#bm-bet-156) | HA und Browser | 4 |
| [BM-BET-157 · Anlage ohne gültigen Plan](06-betrieb.md#bm-bet-157) | HA | 7 |
| [BM-BET-158 · Rechte für Geräte und Quellen](06-betrieb.md#bm-bet-158) | HA und Node | 10 |
| [BM-BET-159 · Kompakte Karten und Vollansicht](06-betrieb.md#bm-bet-159) | Browser | 3 |
| [BM-BET-160 · Kennwerte und Gültigkeit](06-betrieb.md#bm-bet-160) | Browser und Node | 11 |
| [BM-BET-161 · Leistung, Energie und Preise je Intervall](06-betrieb.md#bm-bet-161) | Kern und HA und Browser und Node | 12 |
| [BM-BET-162 · Gemeinsame Zeitwahl](06-betrieb.md#bm-bet-162) | Browser und Node | 14 |
| [BM-BET-163 · Gefilterte Planung und Schutzmeldungen](06-betrieb.md#bm-bet-163) | HA und Browser und Node | 8 |
| [BM-BET-164 · Belegte Energieflüsse und Speicherstände](06-betrieb.md#bm-bet-164) | HA und Browser und Node | 29 |
| [BM-BET-165 · Navigation und stabile Geräteauswahl](06-betrieb.md#bm-bet-165) | Browser | 6 |
| [BM-BET-166 · Ladeweg und Ladeziel](06-betrieb.md#bm-bet-166) | Browser | 4 |
| [BM-BET-167 · Betrieb und Rückmeldung](06-betrieb.md#bm-bet-167) | HA und Browser und Node | 16 |
| [BM-BET-168 · Sitzungswechsel und Rechteentzug](06-betrieb.md#bm-bet-168) | HA und Browser und Node | 11 |
| [BM-BET-169 · Ersatzwert für Leistung in der Live-Anzeige](06-betrieb.md#bm-bet-169) | Browser und Node | 5 |
| [BM-BET-170 · Ersatzzeiten separat auswerten](06-betrieb.md#bm-bet-170) | HA | 4 |
| [BM-BET-171 · Ersatzbedarf ohne Schaltfreigabe](06-betrieb.md#bm-bet-171) | Kern und HA und Browser | 5 |
| [BM-BET-172 · Bidirektionale AC-Leistung des Wechselrichters](06-betrieb.md#bm-bet-172) | Browser und Node | 5 |
| [BM-ENER-356 · Hysterese der regulären AC-Ladesperre](04-energie.md#bm-ener-356) | Kern | 3 |
| [BM-ENER-357 · Unabhängige Schutzprüfung](04-energie.md#bm-ener-357) | HA | 3 |
| [BM-ENER-358 · Befristete Freigabe der Hauptspeicherladung](04-energie.md#bm-ener-358) | HA | 2 |
| [BM-ENER-359 · Bestätigter Bezugssollwert](04-energie.md#bm-ener-359) | HA | 11 |
| [BM-ENER-360 · Exklusive Hoheit über Bezug und Export](04-energie.md#bm-ener-360) | HA | 12 |
| [BM-ENER-361 · Besitz bei Rückgabe beachten](04-energie.md#bm-ener-361) | HA | 21 |
| [BM-ENER-362 · Rückstellung über Neustart und Bindungswechsel](04-energie.md#bm-ener-362) | HA | 15 |
| [BM-ENER-363 · Einmaliges Ziel am bestätigten SOC](04-energie.md#bm-ener-363) | HA | 1 |
| [BM-ENER-364 · Vorrang bestehender Hauptspeicherschutzregeln](04-energie.md#bm-ener-364) | HA | 1 |
| [BM-ENER-365 · Bestätigte Entladesperre beim Zusatzspeicher](04-energie.md#bm-ener-365) | HA | 3 |
| [BM-ENER-366 · Grundsollwert direkt vorgeben](04-energie.md#bm-ener-366) | HA | 6 |
| [BM-ENER-367 · Vorübergehende Einspeisung](04-energie.md#bm-ener-367) | HA | 12 |
| [BM-ENER-368 · Vorrang einer direkten Eingabe](04-energie.md#bm-ener-368) | HA | 9 |
| [BM-LAST-096 · Nur ausgewählten Speicher laden](05-verbraucher.md#bm-last-096) | HA | 3 |
| [BM-LAST-097 · Schutz vorhandener Lastpfade](05-verbraucher.md#bm-last-097) | HA | 15 |
| [BM-LAST-098 · Aufwecken mit neuer SOC-Meldung](05-verbraucher.md#bm-last-098) | HA | 22 |
| [BM-LAST-099 · Zusatzladung bei Ziel oder Widerruf beenden](05-verbraucher.md#bm-last-099) | HA | 6 |
| [BM-LAST-100 · Rückstellpflicht im Zusatzladepfad](05-verbraucher.md#bm-last-100) | HA | 15 |
| [BM-LAST-101 · Keine Freigabe gewöhnlicher Lasten](05-verbraucher.md#bm-last-101) | HA | 1 |
| [BM-LAST-102 · Ladestand eines Einzelspeichers manuell abfragen](05-verbraucher.md#bm-last-102) | HA und Browser | 31 |
| [BM-LAST-103 · Überschusslast über das HA-Gerät pausieren](05-verbraucher.md#bm-last-103) | HA und Node | 10 |
| [BM-PLAN-105 · Reale Auftragsgrenzen](03-planung.md#bm-plan-105) | Kern und HA | 6 |
| [BM-PLAN-106 · Sofortbedarf mit Ladeverlusten](03-planung.md#bm-plan-106) | Kern | 1 |
| [BM-PLAN-107 · Preiswahl im Zeitfenster](03-planung.md#bm-plan-107) | Kern und HA | 6 |
| [BM-PLAN-108 · Frist bei Preislücken](03-planung.md#bm-plan-108) | Kern | 1 |
| [BM-PLAN-109 · Hausbedarf vor Zusatzladung](03-planung.md#bm-plan-109) | Kern und HA | 19 |
| [BM-PLAN-110 · Parallelität und Reihenfolge](03-planung.md#bm-plan-110) | Kern und HA | 3 |
| [BM-PLAN-111 · Gerätezeiten im Zeitplan](03-planung.md#bm-plan-111) | Kern und HA | 11 |
| [BM-PLAN-112 · Durchleitungsbedarf einplanen](03-planung.md#bm-plan-112) | Kern und HA | 8 |
| [BM-SIG-030 · Aktuelle Standortmessung](02-signale.md#bm-sig-030) | HA | 2 |
| [BM-SIG-031 · Bestätigter Ladezustand](02-signale.md#bm-sig-031) | HA | 2 |
| [BM-SIG-032 · Messgrundlage der regulären Sperre](02-signale.md#bm-sig-032) | HA | 4 |
| [BM-SIG-033 · Zugeordnete Ladeenergie](02-signale.md#bm-sig-033) | HA | 2 |
