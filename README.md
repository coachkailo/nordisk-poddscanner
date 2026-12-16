# PODDMOTOR för GitHub Actions

Ett publikt GitHub-förråd med standardservern Ubuntu. Poddarnas RSS kontrolleras dagligen. Öppna transkript prioriteras och ljud hanteras annars med whisper.cpp på GitHubs server. Inga betalda API:er används.

Molnjobbet publicerar aldrig klartext från transkripten. Den korta rapporten krypteras med en offentlig age-nyckel innan uppladdning. Bara den som har motsvarande privata nyckel kan läsa den. Cacheminnet innehåller enbart avsnitts-ID:n. De används för att undvika omkörning och kan försvinna om GitHub tömmer cacheminnet.

## Anslut och prova

1. Lägg filerna i ett nytt publikt GitHub-förråd på standardgrenen.
2. Skapa ett age-nyckelpar på en plats som du själv kontrollerar. Lägg den offentliga mottagarnyckeln, som börjar med age1, i förrådets Actions-variabel PODDSCANNER_AGE_RECIPIENT. Den privata nyckeln ska stanna hos dig.
3. Starta Nordisk poddscanner från förrådets Actions-flik. Ett avsnitt i överlappande datumintervall transkriberas bara när motsvarande markering saknas.
4. Vid nya avsnitt ligger rapporten som krypterad artefakt i den aktuella körningen. Efter uppackning kan du läsa den med `age -d -i /sökväg/till/privat-nyckel -o rapport.md rapport.md.age`.

Scannern körs varje dag kl. 07.30 svensk tid (Europe/Stockholm). Första körningen läser de senaste fyra kalenderdatumen i Stockholm. Ett längre uppehåll kan därför kräva ett separat omtest. En schemalagd körning i ett inaktivt publikt förråd kan behöva återaktiveras.

Rapporten väljer upp till tre verifierbara passager från avsnitten med hjälp av signalord och siffror. Det är ett automatiskt första urval. Ingen språkmodell gör den slutliga bedömningen, och rapporten hämtas från Actions. Automatisk leverans till ChatGPT kräver en separat anslutning.
