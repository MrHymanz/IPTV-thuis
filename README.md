# IPTV thuis

Een zelfstandige Linux-tv-app met grote zenderknoppen en een aparte webbeheerpagina. Ontworpen voor iemand die alleen wil kiezen, kijken en zappen, zonder Kodi-menu's.

De app draait zelfstandig met Tk en mpv onder X11. Voor Debian/Ubuntu is een Linux-installatiescript beschikbaar; voor LibreELEC Generic x86_64 is er een aparte [tv-container met Xorg en mpv](deploy/libreelec/README.md). De LibreELEC-versie is getest met HDMI-beeld en -geluid, een USB-afstandsbediening, EPG en opnames. De reguliere Docker-container biedt webbeheer en een browserpreview; live afspelen gebeurt in de zelfstandige tv-app.

## Inhoud

- [Screenshots](#screenshots)
- [Functies](#functies)
- [Installatie](#installatie)
- [Afstandsbediening](#afstandsbediening)
- [Beheer en gegevens](#beheer-en-gegevens)
- [IPTV met losse inloggegevens](#iptv-met-losse-inloggegevens)
- [HDMI-geluid op LibreELEC](#hdmi-geluid-op-libreelec)
- [Beeld en geluid](#beeld-en-geluid)
- [Programmagids](#programmagids-epg)
- [Terugkijken op de tv](#terugkijken-op-de-tv)
- [Updates voor meerdere mediacenter-pc’s](#updates-voor-meerdere-mediacenter-pcs)
- [YouTube cast vanaf je telefoon](#youtube-cast-vanaf-je-telefoon)
- [Backupaccount voor live-tv](#backupaccount-voor-live-tv)
- [Opnemen en opslag](#opnemen-met-de-programmagids)
- [Importgedrag](#importgedrag)
- [Streambewaking en diagnose](#streambewaking-en-diagnose)
- [Automatisch wisselen tussen zenderbronnen](#automatisch-wisselen-tussen-zenderbronnen)
- [Browserontwerpen](#browserontwerpen)
- [Ontwikkelen en testen](#ontwikkelen-en-testen)
- [Project delen](#project-delen)

## Screenshots

De screenshots tonen de tv-app en het webbeheer. De tv-beelden zijn opnieuw gemaakt met de huidige native app op 1920×1080; de beheerbeelden tonen de huidige webinterface. De programma’s en opnames zijn voorbeeldgegevens. Het hoofdscherm, zijmenu en webbeheer tonen echte zenderlogo’s uit de appcache; bij ontbrekende logo's blijft de zendernaam zichtbaar. Er staan geen provider-inloggegevens of persoonlijke beheerinstellingen in beeld.

### Televisie

Grote favorietenknoppen, de huidige en volgende uitzending en de vrije ruimte op de ingestelde opnameschijf.

![Tv-hoofdscherm met favorieten, EPG en vrije opslagruimte](docs/screenshots/tv-home-met-zenderlogos.png)

### Zijmenu

Open met Menu vanuit elke zender. Het zijmenu heeft pictogrammen en een afgeronde, goudgele selectie voor Zenders, Opnames, Terugkijken en Ontdekken. **Links** of **Terug** sluit het menu en bewaart de geselecteerde zender.

![Tv-zijmenu met pictogrammen en goudgele selectie](docs/screenshots/tv-zijmenu-met-zenderlogos.png)

### Terugkijken en opnemen

Eerdere, lopende en toekomstige uitzendingen staan in één doorlopende lijst voor de geselecteerde zender. Rechts staan de programmabeschrijving, de voortgang van een lopende uitzending en de actie voor OK.

![Terugkijken in de native tv-app op Full HD](docs/screenshots/tv-terugkijken-native.png)

### Opnames terugkijken

Met links/rechts wissel je tussen **Gepland** en **Opgenomen**. OK annuleert een plan of speelt een bewaard bestand af.

![Geplande opnames op de tv](docs/screenshots/tv-opnames-gepland.png)

![Opgenomen programma’s op de tv](docs/screenshots/tv-opnames.png)

### Zenders beheren

Zoek zenders, pas namen aan en sleep favorieten naar de gewenste volgorde.

![Webbeheer met zenderzoeker en versleepbare favorieten](docs/screenshots/beheer-zenders-met-zenderlogos.png)

### Opnames beheren

Plan via de EPG en beheer bewaarde opnames. Eigen videobestanden in de ingestelde opnamemap en submappen verschijnen automatisch bij Opnames (scan bij het openen/verversen, maximaal eenmaal per 30 seconden). Ondersteund worden TS, MP4, MKV, M4V, AVI, MOV, WebM, MPEG/MPG en M2TS/MTS; afspelen hangt ook af van de codecs in het bestand. De titel komt uit de bestandsnaam. Thumbnails en afspelen werken op dezelfde manier als bij gewone opnames. Verwijderen vanuit de app verwijdert ook het eigen videobestand. Verborgen bestanden, lege bestanden en symbolische links worden overgeslagen.

![Webbeheer voor EPG-planning en opnames](docs/screenshots/beheer-opnames.png)

### Opslag instellen

Kies de map voor nieuwe opnames en controleer de vrije ruimte.

![Webbeheer voor de opnamemap en vrije ruimte](docs/screenshots/beheer-opslag.png)

## Functies

- Maximaal tien grote favorieten per pagina; meer pagina's verschijnen automatisch.
- EPG met huidige en volgende uitzending, plus **Terugkijken** met providerarchief, programmabeschrijvingen en opnameplanning.
- Eén OK-knop: een afgelopen uitzending terugkijken, het resterende deel van een lopend programma opnemen of een toekomstige opname plannen. Een aparte opnameknop is niet nodig.
- Tijdens live-tv verschijnt tien minuten voor het volgende EPG-programma rechtsboven een melding met zender, titel en begintijd. De melding verdwijnt na twaalf seconden en verschijnt eenmaal per programma; zonder EPG of tijdens opnames verschijnt ze niet.
- Opnames terugkijken op de tv; opslaglocatie, planning en bestanden beheren via de webpagina.
- Vrije ruimte van de ingestelde opnameschijf zichtbaar op het hoofdscherm.
- Streams spelen met mpv binnen hetzelfde venster.
- Pijltjes of CH+/CH− zappen direct door de favorieten tijdens de uitzending. Na de laatste volgt de eerste.
- Terug opent de zenderlijst. OK tijdens het kijken toont kort de zendernaam en de huidige en volgende uitzending, plus vier seconden de actuele tijd rechtsboven.
- Webbeheer op `http://IP-VAN-TV-PC:8080/admin`: Losse Xtream Codes-inloggegevens gebruiken, M3U uploaden of via een adres ophalen, zoeken, groepen filteren, favorieten toevoegen, verwijderen, hernoemen en ordenen door te slepen, eigen stream toevoegen.
- Een opgeslagen M3U-adres wordt elke zes uur vernieuwd zolang de app draait. De app controleert elke minuut of verversen nodig is; bij een fout probeert hij het na vijftien minuten opnieuw. Bij starten wordt alleen opnieuw opgehaald als de laatst geslaagde import minstens zes uur oud is. Een bestandsupload vervang je door opnieuw te uploaden.
- Een automatische verversing die meer dan de helft van de bekende favorieten laat verdwijnen wordt geweigerd, ook wanneer de provider nog een grote lijst films en series terugstuurt. De vorige catalogus en streamadressen blijven behouden en de app probeert het na vijftien minuten opnieuw.
- Eigen namen en volgorde blijven bewaard bij import. Verdwenen zenders blijven als niet beschikbaar zichtbaar en worden bij zappen overgeslagen.
- Bij ontbrekende programmagids-ID’s bewaart de app bekende favorieten en alternatieve bronnen door zenders binnen dezelfde groep op naam te koppelen. Een gewijzigde kwaliteitsvermelding zoals FHD naar HD mag daarbij verschillen. Dubbelzinnige namen of afwijkende programmagids-ID’s worden niet automatisch gekoppeld; opgeslagen voorkeursbronnen blijven behouden.
- Standaard uitgebreide M3U-lijsten met `#EXTINF`, HTTP(S), RTSP, RTMP en UDP. Kodi-stijl HTTP-headers na `|` worden doorgegeven aan mpv. Terugkijken ondersteunt het Xtream Codes-providerarchief wanneer het abonnement en de zender dit aanbieden. DRM, andere catch-upformaten en aanbieder-specifieke loginflows worden niet ondersteund.

## Installatie

Kies de installatie die bij je apparaat hoort:

| Omgeving | Installatie | Video afspelen |
| --- | --- | --- |
| LibreELEC Generic x86_64 | [Tv-container met eigen Xorg](deploy/libreelec/README.md) | Native tv-app met mpv via HDMI |
| Debian/Ubuntu met X11-desktop | Onderstaand Linux-installatiescript | Native tv-app met mpv |
| Docker op een ontwikkelcomputer of server | Onderstaande Compose-configuratie | Webbeheer en browserpreview |

### Webbeheer en browserpreview met Docker

```sh
docker compose up -d --build --wait
docker compose exec app cat /data/first-login.txt
```

Open `http://IP-VAN-DOCKER-HOST:8090/admin` en log in als `admin` met het wachtwoord uit de tweede opdracht. Vul je serveradres, IPTV-gebruikersnaam en IPTV-wachtwoord in en klik op **Inloggen en zenders ophalen**, of importeer je M3U. Voeg favorieten toe en open `http://IP-VAN-DOCKER-HOST:8090/tv` om de zenderknoppen, pagina's en direct zappen te testen. Deze browser-preview gebruikt je echte favorieten en haalt wijzigingen elke vijf seconden op, maar speelt **geen live video** af. Echte mpv-weergave blijft onderdeel van de Linux-desktop-app.

De container draait zonder root, met een alleen-lezen app en een blijvend Docker-volume voor de database en beheerconfiguratie. Herstarten of opnieuw bouwen bewaart je gegevens. `docker compose down` stopt de app; voeg geen `--volumes` toe als je de gegevens wilt bewaren. Wijzig de poort desgewenst met `IPTV_PORT=8091 docker compose up -d`. Alleen op de Docker-host bereikbaar maken kan met `IPTV_BIND_ADDRESS=127.0.0.1 docker compose up -d`.

Een Docker-beheerwachtwoord wijzigen: `docker compose stop app`, daarna `docker compose run --rm --service-ports app python -m mijntv --admin-only --data-dir /data --reset-password`. Stop deze tijdelijke instantie na de wijziging met Ctrl+C en start de normale instantie weer met `docker compose up -d`.

### Zelfstandige tv-app

Gebruik Debian/Ubuntu met een lichte desktop, bijvoorbeeld XFCE, en een **X11/Xorg-sessie**. De speler wordt ingebed met een X11-venster-ID; native Wayland is niet het ondersteunde pad. Zie de [mpv-documentatie](https://mpv.io/manual/stable/#options-wid).

```sh
git clone https://github.com/MrHymanz/IPTV-thuis.git
cd IPTV-thuis
sh tools/install-linux.sh
~/.local/bin/iptv-thuis
```

Het script installeert Python, Tk, Pillow, mpv en lettertypen met sudo, kopieert de app naar de gebruikersmap en maakt een desktop-autostart-item. Voer het uit als de tv-gebruiker. Stel **automatisch aanmelden** voor die gebruiker in via de desktopinstellingen. Schakel daar ook schermvergrendeling en automatisch slapen uit. Daarna opent de app bij het aanmelden op volledig scherm het zenderoverzicht. De app verandert geen aanmeldinstellingen of schijven.

Voor opnemen is ook FFmpeg nodig: installeer dat op Debian/Ubuntu met `sudo apt-get install ffmpeg`. De LibreELEC-tv-container bevat FFmpeg al.

Handmatig starten zonder installatiescript:

```sh
sudo apt-get install python3 python3-tk python3-pil python3-pil.imagetk mpv ffmpeg fonts-dejavu-core
python3 -m mijntv
```

Bij de eerste start toont het lege overzicht het beheeradres, gebruikersnaam `admin` en het gegenereerde wachtwoord. Open dit adres op een laptop of telefoon op hetzelfde netwerk. Importeer de M3U en kies ongeveer 30 favorieten. Binnen vijf seconden verschijnen ze op de televisie. Alleen de gekozen favorieten verschijnen op het tv-scherm. In het zelfstandige tv-scherm, het webbeheer en de browser-preview tonen favorieten de echte `tvg-logo`-afbeeldingen uit de playlist. De server haalt ze op en bewaart ze lokaal; het browseradres bevat geen provider-inloggegevens. Bij ontbrekende of onbereikbare logo’s blijven naam en een eenvoudige tekstmarkering zichtbaar.

Het tv-scherm toont rechtsboven een schijficoon met de vrije ruimte van de ingestelde opnamemap. Op LibreELEC is de standaardmap `/storage/iptv-thuis/recordings`. De waarde wordt elke dertig seconden vernieuwd en weergegeven in GB (1 GB = 1 miljard bytes). Zie [Opnemen met de programmagids](#opnemen-met-de-programmagids) voor opslagkeuze en opnamebediening.

## Afstandsbediening

| Knop/toets | Zenderoverzicht | Tijdens live kijken |
| --- | --- | --- |
| Pijltjes | Zender kiezen; links vanuit de eerste kolom opent het menu | Rechts/omhoog: volgende favoriet; links/omlaag: vorige |
| OK / Enter / spatie | Zender starten | Zendernaam en programmagegevens tonen |
| Menu / F2 / O | Zijmenu openen of sluiten | Zijmenu openen of sluiten |
| CH+ / PageDown | Volgende pagina | Vorige favoriet |
| CH− / PageUp | Vorige pagina | Volgende favoriet |
| Terug / Escape / Backspace | In overzicht blijven | Stoppen en zenderlijst openen |
| F11 | Volledig scherm wisselen | Volledig scherm wisselen |
| Ctrl+Q | App afsluiten | App afsluiten |

In de zijbalk sluit **links** het menu. In **Terugkijken** bladert omhoog/omlaag door programma’s en voert OK de getoonde actie uit. Tijdens het afspelen van een opgeslagen opname of archiefuitzending zijn links/rechts de spoelknoppen en pauzeert OK; zie [Terugkijken op de tv](#terugkijken-op-de-tv).

Een USB 2,4GHz-ontvanger die zich als toetsenbord presenteert kan deze toetsen rechtstreeks sturen. CH-knoppen kunnen andere codes sturen; controleer ze op de tv-pc met bijvoorbeeld `xev` en pas indien nodig `TV.key` in `mijntv/tv.py` aan. Volume + en − (XF86AudioRaiseVolume/XF86AudioLowerVolume) wijzigen het spelervolume met 5%, met een korte melding in beeld. De instelling blijft bewaard bij zappen en herstart. De mute-knop schakelt het geluid uit of aan; volume aanpassen heft mute op. Het volume van de tv zelf blijft apart instelbaar.

## Beheer en gegevens

De beheerpagina is verdeeld in zeven openklapbare onderdelen: IPTV-gegevens, Backupaccount, Zenders en favorieten, Beeld en geluid, Opnames, Opslag en Opnameaccount. Er staat één onderdeel tegelijk open; de browser onthoudt de laatst geopende sectie. Lange zender- en opnamelijsten hebben een eigen scrollvak. Bij het slepen van favorieten scrollt de lijst mee.

De beheerbackend gebruikt alleen de Python-standaardbibliotheek. De tv-interface gebruikt Tk en Pillow voor zenderlogo’s; het Linux-installatiescript en de LibreELEC-tv-container installeren die onderdelen. Standaard staat alle configuratie in `~/.local/share/iptv-thuis/`, buiten de repository:

- `mijntv.db`: zenders, streamadressen, favorieten, providerinstellingen, EPG, archiefmetadata en opnameplanning.
- `admin.json`: gezouten PBKDF2-hash van het beheerwachtwoord.
- `first-login.txt`: eerste wachtwoord om na een onbeheerde herstart te kunnen inloggen. Bewaar het in je wachtwoordmanager en verwijder dit bestand daarna desgewenst. De app toont dit wachtwoord alleen zolang er geen favorieten zijn.

Nieuwe gegevensbestanden zijn alleen toegankelijk voor de eigen gebruiker. Provideradressen worden niet teruggestuurd in catalogus/favorieten-API's, niet gelogd en niet in mpv-procesargumenten gezet. Een databaseback-up bevat wel providergegevens. Browsers gebruiken een gewone inlogpagina met gebruikersnaam/wachtwoord en een tijdelijke, hostgebonden sessiecookie. De inlogvelden ondersteunen wachtwoordmanagers via `autocomplete="username"` en `autocomplete="current-password"`. Native tv-/streamclients kunnen HTTP Basic-authenticatie blijven gebruiken. Aanvragen vanuit andere websites worden geweigerd. De ingebouwde HTTP-server is bedoeld voor het eigen LAN; gebruik HTTPS via een reverse proxy als je versleuteld beheer nodig hebt.

Wachtwoord wijzigen (sluit de app eerst met Ctrl+Q):

```sh
~/.local/bin/iptv-thuis --reset-password
```

Alleen webbeheer draaien, bijvoorbeeld voor ontwikkeling zonder beeldscherm:

```sh
python3 -m mijntv --admin-only --host 127.0.0.1 --port 8080 --data-dir ./data
```

Dit wijzigt uitsluitend de gegevensmap van die instantie. De normale installatie draait beheer en televisie samen op de tv-pc met dezelfde database.

## IPTV met losse inloggegevens

Het webbeheer heeft drie velden voor **Serveradres**, **IPTV-gebruikersnaam** en **IPTV-wachtwoord**. Ze worden gebruikt om het standaard Xtream Codes-adres `/get.php` met `type=m3u_plus` en `output=ts` op te vragen. Je hoeft zelf geen M3U-URL te maken. Speciale tekens in de inloggegevens worden correct gecodeerd. Zie de [playlistdocumentatie](https://github.com/worldofiptvcom/xtream-codes-api/blob/master/docs/utilities/playlists.md).

De provider moet deze Xtream Codes-playlistmethode ondersteunen. De velden worden niet vanuit de opgeslagen configuratie teruggevuld en het wachtwoord wordt na versturen uit het formulier gewist. Het samengestelde adres wordt in de lokale database bewaard voor automatisch vernieuwen; een mislukte aanvraag laat de bestaande zenderlijst intact.

## HDMI-geluid op LibreELEC

De tv-container kiest automatisch het HDMI-audioapparaat waaraan ALSA de aangesloten televisie koppelt. Het nummer van de beeldconnector of een ELD-bestand hoeft niet gelijk te zijn aan het audiodevicenummer. De uitvoer gebruikt stereo PCM. Een handmatige keuze blijft mogelijk via `IPTV_AUDIO_DEVICE`, bijvoorbeeld `alsa/hdmi:CARD=HDMI,DEV=0`, bij het aanmaken van de container.

## Beeld en geluid

In het webbeheer onder **Beeld en geluid** kies je automatisch, 720p, 1080p of 4K UHD (3840×2160). De zelfstandige X11-app biedt alleen resoluties aan die het aangesloten scherm meldt. Je kunt ook een ondersteunde verversingssnelheid kiezen; **Automatisch** volgt de schermvoorkeur. Op de AOpen DE7200 is 4K via deze HDMI-aansluiting maximaal 30 Hz. Opslaan stopt een lopende uitzending en heropent het zenderoverzicht binnen enkele seconden. De keuze blijft bewaard na herstart. Als een ander scherm de ingestelde resolutie niet ondersteunt, blijft het huidige beeld behouden.

**Overscan live afstellen** biedt aparte horizontale en verticale marges van 0–200 schermpixels per rand. Wijzigingen worden automatisch opgeslagen en binnen ongeveer een halve seconde toegepast door de tv-app die dezelfde gegevensmap gebruikt, zonder de stream te stoppen. De pixelmarges komen bovenop de procentuele marge en gelden voor video en interface. De nulstelknop zet alleen de pixelmarges terug.

Met **Beeldmarge** (0–10% aan elke rand) plaats je de hele interface en video verder van de tv-randen. Dit helpt bij overscan. De tv-instelling voor volledig beeld, vaak ‘Just Scan’, ‘Screen Fit’ of ‘1:1’, kan de afgesneden randen ook verhelpen. De Docker-browserpreview verandert geen HDMI-resolutie: instellingen daar gelden voor een zelfstandige app die dezelfde gegevensmap gebruikt. Voor LibreELEC stel je dit in op de beheerpagina van de mediacenter-pc zelf.

In Beeld en geluid kies je automatische hardwaredecodering of softwaredecodering en kun je de kleine FPS-teller linksboven aan- of uitzetten. Deze voorkeuren worden opgeslagen en gelden ook na herstarten. De teller toont de geschatte videoframerate uit de videotimestamps, de schermfrequentie in Hz en het cumulatieve aantal door de uitvoer overgeslagen frames sinds het laden van de stream. De videoframerate is geen directe meting van het aantal fysiek getoonde frames.

Beeldinstellingen bewaren ook de verversingssnelheid (Hz). Kies bijvoorbeeld 1080p met 50 Hz voor video van 25/50 fps. Alleen combinaties die het aangesloten scherm aanbiedt zijn selecteerbaar. Bij een vaste Hz kies je een vaste resolutie; Automatisch volgt de voorkeur van het scherm. Een na herstart niet meer ondersteunde combinatie laat het bestaande schermsignaal behouden en geeft een melding in beheer.

Via **Beeld en geluid → Geluidsuitgang** kies je op elke pc afzonderlijk voor automatisch, HDMI/DisplayPort, analoog/AUX of een aanwezige USB-geluidskaart. De lijst toont de echte aansluitingen en waar mogelijk de naam van het aangesloten scherm. De keuze wordt lokaal bewaard en op de tv-speler toegepast zonder de video of een opname te stoppen. Gebruik **Uitgangen vernieuwen** nadat je audioapparatuur aansluit of verwijdert.

Bij herhaalde buffertekorten tijdens live-tv vergelijkt de app bronnen na elkaar binnen één herstelperiode van maximaal zestig seconden. Binnen dat totale budget probeert hij een andere primaire bron; blijven problemen terugkomen of kan die bron niet tijdig worden gecontroleerd, dan kiest hij een beschikbaar backupaccount. Er worden geen gelijktijdige teststreams op hetzelfde account geopend. Bij een streamstoring met een recente DNS-fout van de hoofdprovider slaat de tv de overige primaire zenderbronnen over. Eerst worden ingestelde alternatieve serveradressen van datzelfde account gebruikt; als dat niet helpt kiest de tv een bruikbare backupbron. Hiervoor moet de netwerkmonitor nog actueel zijn (maximaal dertig seconden oud) en algemene internet- en DNS-bereikbaarheid melden. Een provider-DNS-fout telt negentig seconden mee, ook wanneer een volgende DNS-test alweer slaagt; zo blijft de fout bekend totdat de bestaande videobuffer leegloopt. Zonder beschikbare backupbron wacht de app op herstel. Een goed spelende stream wordt niet onderbroken. Een losse korte hapering en bewust pauzeren veroorzaken geen omschakeling. Een verbeterde bron wordt pas na zestig seconden stabiele weergave als voorkeur bewaard. Een opname die dezelfde verbinding gebruikt, houdt voorrang. In het beheer onder **Stabiliteit per account → Bufferkwaliteit per bron** zie je kijktijd, buffertekorten en omschakelingen per gemeten bron. Die bronmetingen beginnen met deze appversie en worden ongeveer elke minuut bijgewerkt.

## Programmagids (EPG)

Bij Xtream Codes-inloggegevens haalt de app automatisch de XMLTV-gids van de aanbieder op, na de opstartwachttijd en daarna elke vier uur. In het zenderoverzicht zie je **Nu** en **Straks** voor de geselecteerde zender. Tijdens kijken verschijnt dezelfde informatie bij zappen of een druk op OK. De tijden in het zenderoverzicht volgen de lokale tijdzone van de tv-pc. Stel die voor gebruik in Nederland in op `Europe/Amsterdam`.

Via **Programmagids vernieuwen** in het webbeheer kun je direct opnieuw ophalen. Alleen programma’s van de favorieten worden lokaal opgeslagen; koppeling gebeurt op de `tvg-id` uit de playlist, zodat hernoemen blijft werken. Wijzigingen in de favorieten worden automatisch meegenomen. Ontbrekende programmagegevens worden aangegeven zonder het afspelen te blokkeren. Bij een mislukte download blijft de vorige gids bewaard. XMLTV en gecomprimeerde XMLTV worden ondersteund, met een limiet van 512 MB na uitpakken. De app gebruikt de opgeslagen providergegevens; er zijn geen extra inlogvelden nodig.

## Terugkijken op de tv

Markeer een zender in het hoofdscherm en kies **Menu → Terugkijken**. De gids hoort bij die zender en combineert eerdere, lopende en toekomstige uitzendingen in één lijst. Met omhoog/omlaag blader je ook over daggrenzen. Rechts staan de titel, tijden en beschikbare provideromschrijving. Een lopend programma toont een tijdsbalk met de relatieve voortgang en verstreken en resterende minuten. Programma-afbeeldingen worden niet getoond.

| Geselecteerd programma | Actie met OK |
| --- | --- |
| Afgelopen en beschikbaar in het providerarchief | Vanaf het begin terugkijken |
| Afgelopen en niet beschikbaar | Melding dat terugkijken niet beschikbaar is |
| Loopt nu | Het resterende deel opnemen en automatisch naar de zender schakelen |
| Begint later | Opname plannen |
| Heeft al een geplande of lopende opname | Planning annuleren of opname stoppen; het opgenomen deel blijft bewaard |

Er is geen extra keuze voor alleen live kijken en geen opnameknop nodig. Live kijken start vanuit het zenderoverzicht. Geplande en bewaarde opnames vind je via **Menu → Opnames**, met links/rechts tussen **Gepland** en **Opgenomen**. OK annuleert een plan of speelt een beschikbaar bestand af. Bij een lopende opname opent OK een keuze om door te gaan, te stoppen of het al opgenomen deel af te spelen wanneer dat beschikbaar is.

Tijdens archiefweergave en het afspelen van een opname pauzeert OK. Eén druk op links/rechts springt 15 seconden terug/vooruit. Na twee seconden vasthouden worden de sprongen 30 seconden, met maximaal twee sprongen per seconde. De voortgangsbalk verschijnt tijdens spoelen en verdwijnt drie seconden na de laatste sprong. Terug gaat vanuit archiefweergave naar hetzelfde programma in de gids; vanuit een opgeslagen opname ga je terug naar Opnames.

### Beschikbaarheid en opnamevoorrang

De app gebruikt de opgeslagen Xtream Codes-inloggegevens voor het providerarchief en aanvullende programmagegevens. Een alleen geüpload M3U-bestand levert deze API-gegevens niet. Beschikbaarheid en archiefduur verschillen per abonnement en zender. De controle van 19 oktober 2026 vond bij het geteste abonnement 70 Nederlandse bronvarianten met drie dagen archief; dit is geen vaste garantie voor iedere zender of provider. Zie de [providercontrole](docs/catchup-controle.md).

Als de favoriete livebron geen archief aanbiedt, zoekt de app een passende archiefvariant van die zender. De opgeslagen voorkeur voor live kijken blijft behouden. Programmagegevens worden op de achtergrond opgehaald en lokaal bewaard; bij een providerstoring blijven beschikbare opgeslagen gegevens en de lokale EPG bruikbaar. Ontbrekende omschrijvingen blokkeren de bediening niet. De gids Terugkijken toont tijden in de Nederlandse tijdzone (`Europe/Amsterdam`).

Bij opnemen via het kijkaccount heeft de opname voorrang. Archiefweergave is geblokkeerd zolang die opname loopt. Begint een geplande opname tijdens archiefweergave, dan stopt eerst de archiefstream zodat de recorder de providerverbinding kan gebruiken. Met een afzonderlijk opnameaccount kan de archiefweergave doorgaan. Een providerarchief is geen lokale opname: alleen zelf opgenomen bestanden blijven na het verlopen van het archief beschikbaar.

## Films en series op de tv

Kies **Menu → Ontdekken** (op een toetsenbord: **F2** of **O**). Films, Series en YouTube staan onder één zijmenuknop. De tv gebruikt dezelfde vrijgegeven categorieën, gecachte afbeeldingen, kijklijst en kijkvoortgang als de mobiele site, met voorlopig het gezamenlijke profiel **Thuis**. Een losse M3U zonder Xtream-login biedt geen filmbibliotheek.

Ontdekken opent over de volledige breedte. Hetzelfde zijmenu als bij live-tv verschijnt met Menu/F2/O of links vanaf de eerste knop. De tv bewaart maximaal zestien blokken van zestig titels gedurende vijf minuten, laadt de volgende pagina en het andere tabblad vooruit en verwerkt covers apart van de titellijst. Na de opstartpauze worden de eerste overzichten en hun afbeeldingen op de achtergrond voorbereid; dit wordt overgeslagen tijdens een opname of filmweergave. Gewijzigde providerinstellingen, vrijgegeven groepen en catalogusgegevens maken oude pagina's ongeldig. **Verversen** wist de paginacache direct. De bestaande afbeeldingencache op schijf blijft beschikbaar na een herstart.

Met de pijltjes verplaats je de gouden selectie; OK/Enter opent een titel en Terug/Esc gaat één stap terug. Kies **Zoeken** om te typen en met Enter te zoeken, of gebruik het schermtoetsenbord met pijltjes en OK. Bron/categorie, alfabetisch, beste beoordeling en IMDb Top 250 (films) zijn beschikbaar. Onder **Filters** staan genre, jaar, minimale beoordeling en speelduur, voor zover de provider die metadata levert. Vorige/Volgende en Page Up/Down bladeren door het aanbod.

Met **omlaag** vanuit de titelrij opent een raster van drie rijen. Omhoog/omlaag behoudt de kolom en schuift aan de rand één rij verder. Pas boven de eerste rij keert omhoog terug naar **Verder kijken**, of naar Uitgelicht als er nog geen kijkgeschiedenis is. **Links** vanaf de eerste titel van een rij opent hetzelfde zijmenu als bij live-tv. Terug vanuit het raster brengt je naar het eerste overzicht.

Op de detailpagina kun je hervatten, opnieuw beginnen, de kijklijst wijzigen en andere beschikbare versies kiezen. Bij series kies je een seizoen en aflevering. De volgende aflevering start na tien seconden; kies **Annuleren** of druk Terug om dit tegen te houden. De standaard voor automatisch doorgaan en Nederlandse ondertitels wordt gedeeld met mobiel.

Tijdens afspelen pauzeert OK; links/rechts spoelt vijftien seconden, of dertig seconden bij vasthouden. Met **↓** open je ondertiteling, audiotaal en eventueel de volgende aflevering. Op een toetsenbord werken ook **S** voor ondertitels en **A** voor audio. De oorspronkelijke audio krijgt voorrang wanneer de bron deze markeert; anders blijft de normale standaardtrack actief. Tracks met gesproken ondertiteling zijn uitgesloten. De tv speelt rechtstreeks via mpv, zonder mobiele transcoding. Het hoofdaccount heeft voorkeur; bij bezetting wordt alleen een betrouwbare match op een vrij backupaccount gebruikt. Een geplande opname op hetzelfde account stopt de film voordat de opname verbinding maakt.

De tv bewaart het laatst geopende scherm en de livefavoriet op ID. Na een herstart of update opent dezelfde livezender opnieuw, of het laatst gebruikte tabblad van Ontdekken. Films, series, opnames en YouTube-video's starten niet automatisch opnieuw. Een verwijderde of onbeschikbare livefavoriet brengt je naar het zenderoverzicht. Een toets tijdens het opstarten annuleert het automatische herstellen; opnames houden voorrang.

## YouTube cast vanaf je telefoon

De LibreELEC-tv-container bevat een YouTube-ontvanger met de naam **IPTV thuis**. Verbind je iPhone of Android-telefoon met hetzelfde lokale netwerk, open YouTube en kies **Cast → IPTV thuis**. Je telefoon bedient de video, pauze, afspeelpositie en het volume. De video speelt in de bestaande tv-app; lopende of geplande IPTV-opnames blijven behouden. Druk tijdens YouTube op **↓ → Videokwaliteit** om 360p, 480p, 720p, 1080p of **Automatisch (tot 1080p)** te kiezen. De keuze wordt op dit apparaat bewaard voor volgende video’s. Wisselen opent dezelfde video opnieuw op de bewaarde afspeelpositie en behoudt pauze. Het menu toont ook de huidige beeldresolutie. Als de gekozen resolutie niet wordt aangeboden, gebruikt de speler een lagere beschikbare resolutie, nooit een hogere. Dit kiest de videokwaliteit; de bitrate zelf verschilt per video. **Terug** op de afstandsbediening stopt de video en opent het zenderoverzicht.

Tijdens YouTube staat onder **↓ → Ondertiteling** ook **Aan / Uit**. Dit verandert alleen de ondertitels: de video wordt niet opnieuw geladen en afspeelpositie en pauze blijven behouden. De keuze wordt op dit apparaat onthouden. De speler kiest Nederlandse CC waar beschikbaar, met Engels en de aangeboden oorspronkelijke automatische captions als terugval. Gewone en automatisch door YouTube aangeboden ondertitels worden ondersteund; bij ontbrekende ondertitels toont het menu dat. De keuze geldt alleen voor YouTube.

Verschijnt de ontvanger niet automatisch? Kies op de tv **Menu → Ontdekken → YouTube → Telefoon koppelen**. Voer de getoonde code in de YouTube-app in via **Instellingen → Koppelen met tv-code**. De code wordt vernieuwd zolang de ontvanger actief is; gebruik de code die de tv toont. De koppeling wordt lokaal in de gegevensmap bewaard. De ontvanger gebruikt de door YouTube vereiste schermsleutel voor sessies en koppelen. Bij een procesfout start alleen de Cast-ontvanger opnieuw, met oplopende wachttijd tot maximaal zestig seconden; de tv-app hoeft daarvoor niet opnieuw te starten. Een aanvraag voor een tv-code tijdens het opnieuw verbinden wordt uitgevoerd zodra de ontvanger klaar is. In `stream-diagnostics.log` worden Cast-start, herstelpogingen en foutcategorieën bijgehouden, zonder koppelcodes of sleutels.

Dit is een YouTube-ontvanger via DIAL en YouTube Lounge, geen algemene Chromecast- of AirPlay-ontvanger. Andere apps zoals Netflix vallen hier niet onder. Video’s waarvoor YouTube aanmelding of aanvullende verificatie vereist kunnen niet altijd worden afgespeeld. De ontvanger controleert of de gekozen mediastream bereikbaar is en verzorgt de door YouTube gevraagde verificatie met een lokale tokenprovider. De integratie gebruikt [yt-cast-receiver](https://github.com/patrickkfkan/yt-cast-receiver) en yt-dlp; wijzigingen bij YouTube kunnen updates noodzakelijk maken. Het verschijnen en bedienen vanaf jouw specifieke telefoon vraagt een controle in de echte YouTube-app.

De gewone Docker-webpreview ontvangt geen casts. Voor een Debian/Ubuntu-desktop zijn de optionele ontvangerafhankelijkheden apart nodig; zie [de ontvangerconfiguratie](deploy/libreelec/youtube/README.md).

## Alternatieve serveradressen bij DNS-uitval

In het beheer staan bij **IPTV-gegevens** en **Backupaccount** velden voor maximaal drie alternatieve serveradressen van dezelfde provider, één adres per regel. Gebruik alleen `https://server.example:poort`, zonder `/get.php`, gebruikersnaam of wachtwoord. De ingestelde login, URL-paden, favorieten, zender-ID’s en accountmetingen blijven gelijk. Voor een HTTPS-account zijn alleen HTTPS-alternatieven toegestaan; certificaatcontrole blijft actief. **Opgeslagen adressen testen** controleert DNS, de verbinding en bij HTTPS het certificaat, zonder een kijkstream te openen.

Bij een DNS-fout probeert de app de alternatieve adressen van hetzelfde account. De keuze wordt kort onthouden en gebruikt bij live-tv, provider-API’s, zenderlijstverversing, EPG en het starten van films en series. Voor nieuwe verbindingen naar alternatieven geldt samen een connectiebudget van acht seconden; een bestaande stream behoudt zijn normale leestime-out. De onafhankelijke netwerkmonitor controleert ook de alternatieven. Bij een onderbroken stream krijgt dezelfde bron eenmaal een herstelpoging via een bereikbaar alternatief. Werkt dat niet of zijn de adressen uitgeput, dan gaat de bestaande failover naar het andere bruikbare account door, zonder alle primaire zenderbronnen te proberen. Een verlopen of geblokkeerd account wordt niet via alternatieve adressen opnieuw gebruikt. Een lopende opname houdt voorrang.

De adressen horen bij het ingestelde account. Na vervanging van de accountgegevens moet je de alternatieven opnieuw opslaan. Serveradressen van een ander account of van externe media-CDN’s worden niet automatisch herschreven. Het aparte opnameaccount heeft hier geen eigen lijst; opnames die de bestaande kijkverbinding delen gebruiken wel hetzelfde serverherstel. De hostmonitor wordt vanaf deze versie automatisch door de LibreELEC-updater geïnstalleerd en bijgewerkt.

## Film- en serieaanbod van het backupaccount

Bij **Films en series** in het beheer staan de categorieën per account onder **Hoofdaccount** en **Backup**. Backupcategorieën zijn standaard niet vrijgegeven. Vink de gewenste film- en seriegroepen aan en sla op; hun titels verschijnen vervolgens tussen het bestaande aanbod op mobiel en bij Ontdekken op tv. Het opnameaccount blijft afzonderlijk.

De gecombineerde lijst behoudt sorteren, filters, uitgelicht, zoeken, covers, kijklijst, voortgang en volgende aflevering. Gelijke titelidentiteiten worden als één titel gegroepeerd, met voorkeur voor de bestaande hoofdtitel. Intern blijven provider-ID’s en categorieën per account gescheiden. Een backuptitel gebruikt het backupaccount; als dat account door tv of een opname bezet is, krijgt het geen tweede verbinding. De bestaande automatische backupkoppeling voor hoofdtitels blijft ook zonder vrijgegeven backupcategorieën werken.

## Backupaccount voor live-tv

Open **Backupaccount** in het webbeheer en vul de Xtream-inloggegevens of M3U-URL van een ander kijkaccount in. De backuplijst wordt apart opgeslagen: je oorspronkelijke account, favorieten, namen, volgorde en programmagids blijven behouden. Voor een Xtream-backupaccount haalt de app eerst alleen live-zenders via de API op. De live-backuplijst bevat geen films of series; hun metadata wordt apart op de achtergrond geladen voor de mobiele titelkoppeling. Bij het hoofdaccount gebruikt de app deze API ook als de M3U-download wordt geweigerd of groter is dan 512 MB. Een gewone M3U-upload blijft begrensd tot 512 MB. Het overzicht toont welke favorieten een match hebben en welke nog ontbreken. Nieuwe favorieten worden automatisch met de bewaarde backuplijst vergeleken.

Matching gebruikt eerst dezelfde EPG-identiteit en anders een genormaliseerde zendernaam binnen hetzelfde land. HD/FHD/UHD-varianten mogen verschillen. Dubbelzinnige namen worden overgeslagen. Een vermelding als match betekent dat de zender in de lijst staat; de werkelijke stream wordt bij afspelen gecontroleerd.

Onder **Backupaccount → Voorkeur voor live-tv** kies je welk account de tv als eerste gebruikt. Standaard is dit het oorspronkelijke account. Je kunt het extra account als voorkeur instellen om de stabiliteit te vergelijken, zonder accounts opnieuw in te voeren. Films, series, terugkijken, het opnameaccount en kijkvoortgang houden hun bestaande configuratie. De stabiliteitsmetingen blijven aan de werkelijke login gekoppeld. Ontbreekt een favoriet in het voorkeursaccount, dan blijven de beschikbare bronnen van het andere account bruikbaar.

Bij buffertekorten geldt één gedeeld herstelbudget van maximaal zestig seconden voor bronnen binnen het voorkeursaccount; daarna volgt het andere account. Bij een vastgestelde provider-DNS-storing worden eerst de alternatieve serveradressen van het getroffen account gebruikt en daarna het andere account. Een automatische omschakeling verandert de ingestelde voorkeur niet. Na ongeveer een uur op het uitwijkaccount controleert de tv het voorkeursaccount: alleen wanneer dit vrij is en de test stabiel beeld en geluid geeft, schakelt hij terug. Lopende opnames houden voorrang; een handmatige wijziging van de live-tv-voorkeur wacht totdat een gedeelde opnameverbinding vrij is.

De backuplijst wordt onafhankelijk van de oorspronkelijke provider elke zes uur vernieuwd. Een mislukte import of een update die meer dan de helft van de bestaande matches verliest, behoudt de vorige lijst. Verwijderen van het backupaccount herstelt de voorkeur voor het oorspronkelijke account en behoudt je favorieten.

Een lopende opname blijft zijn bron delen met de speler; zappen of failover onderbreekt die opname niet. Bestaand opnameherstel kan een nieuw deel op een andere gekoppelde bron starten. Een afzonderlijk **Opnameaccount** en het providerarchief voor **Terugkijken** gebruiken hun eigen configuratie. Gebruik het backupaccount niet ook als afzonderlijk opnameaccount.

## Opnemen met de programmagids

Open op de **mediacenter-pc** `/admin`, openklapbaar onderdeel **Opslag**. De standaardmap op LibreELEC is `/storage/iptv-thuis/recordings`. Je kunt een andere schrijfbare map onder `/storage` of op een aangekoppelde schijf onder `/var/media/<schijf>` kiezen. De bovenliggende map moet bestaan. Een NAS kan ook worden gebruikt wanneer deze vooraf op de host is aangekoppeld en in de container beschikbaar is. De app koppelt geen netwerkschijven aan. Een verdwenen externe schijf geeft een fout; de app schrijft dan niet naar het achtergebleven lege aankoppelpunt.

Het schijficoon op de tv en de browserpreview toont de vrije ruimte van de ingestelde opnamemap. Een gewijzigde locatie geldt voor nieuwe opnames: bestaande bestanden en reeds geplande opnames houden hun oorspronkelijke map. Er wordt niets automatisch verplaatst. De Docker-testserver heeft zijn eigen opslag en instellingen. Standaard gebruikt deze `/data/recordings` in het bestaande gegevensvolume. Voor een andere Docker-opslag voeg je een schrijfbare bind mount toe aan `compose.yaml`, bijvoorbeeld `- /srv/tv-recordings:/recordings`; geef UID 10001 schrijfrechten en stel `/recordings` in via beheer.

Kies in het beheer een favoriete zender en open de programmagids. **Opnemen** plant de opname vanaf de begintijd van het EPG-programma tot vijf minuten na de eindtijd. Bij een lopend programma wordt alleen het resterende deel opgenomen; er is geen terugkijkbuffer. **Huidig programma opnemen** gebruikt de eindtijd uit de EPG, of neemt één uur op wanneer programmagegevens ontbreken. Eén opname tegelijk: overlappende plannen worden geweigerd. De pc moet aan blijven. Geplande opnames blijven in SQLite bewaard, starten ook na een herstart wanneer het programma nog loopt, en krijgen een foutstatus wanneer het volledige tijdvak is gemist. Een tijdens herstart actieve opname krijgt de status Onderbroken; het gedeeltelijke bestand blijft bewaard, maar wordt niet automatisch hervat.

Op de tv opent **Menu** (of F2/O) het zijmenu. Vanuit de eerste kolom van de zenderlijst opent **links** dit ook. Kies **Zenders**, **Opnames** of **Terugkijken** met omhoog/omlaag en OK. **Links**, **Terug** of opnieuw **Menu** sluit de zijbalk met behoud van zender en pagina. Tijdens afspelen blijft de video doorlopen zolang je alleen de zijbalk opent. Zie [Terugkijken op de tv](#terugkijken-op-de-tv) voor opnemen en afspelen met de OK-knop. Via beheer kun je plannen annuleren, lopende opnames stoppen, bestanden downloaden en oude opnames definitief verwijderen. Op een toetsenbord blijft R als extra opnamesneltoets beschikbaar.

Zonder apart opnameaccount blijft een opname vast op de gekozen zender. Bij zappen verschijnt **Blijven kijken / Opname stoppen en zappen**, met Blijven kijken als veilige standaard. Het opgenomen deel blijft na stoppen bewaard. Vanuit het homescherm blijft de opname doorlopen; dezelfde zender opnieuw bekijken deelt weer de bestaande verbinding. Als een geplande opname begint terwijl je een andere zender kijkt, schakelt de speler naar de opnamezender en toont een melding. De speler start tijdens een gedeelde opname geen onafhankelijke bronwissel; bij opnameherstel volgen speler en recorder samen de nieuwe bron.

In **Opnameaccount** kun je een tweede M3U-adres of afzonderlijke Xtream-inloggegevens opslaan. De opname gebruikt dan het tweede account en je kunt vrij zappen met het kijkaccount. Een tweede URL van hetzelfde account telt niet als extra verbinding. Zenders worden gekoppeld op EPG-identiteit (ongeacht hoofdletters) of op genormaliseerde naam en land, ook als groepen en kwaliteitsvarianten verschillen. Meerdere versies met dezelfde EPG-identiteit worden als alternatieve bronnen behandeld. Het beheer toont het aantal gekoppelde favorieten en een overzicht van ontbrekende matches; een ontbrekende of dubbelzinnige opnamebron geeft een fout en valt nooit stilzwijgend terug op het kijkaccount. Voeg eerst favorieten toe en ververs de opname-ingang na het toevoegen van favorieten uit nieuwe groepen. De opname-ingang wordt verder iedere zes uur op de achtergrond vernieuwd, na de opstartwachttijd; mislukte updates behouden de vorige lijst. Er blijft maximaal één opname tegelijk mogelijk.

De recorder gebruikt FFmpeg met `-c copy`: video en audio worden zonder hercodering in een `.ts`-bestand opgeslagen, met een lage CPU-belasting. Elke nieuwe opname krijgt vijf minuten uitloop na de eindtijd, ook bij handmatige opnames. De begintijd blijft gelijk; de opnamelijst toont de eindtijd inclusief uitloop. Herstelde delen behouden diezelfde eindtijd en krijgen niet opnieuw vijf minuten extra. De conflictcontrole telt de uitloop mee, omdat er één opname tegelijk mogelijk is. De planner controleert elke twee seconden de opslag. Bij minder dan 512 MiB vrije ruimte stopt de opname met een foutstatus; gedeeltelijke bestanden blijven beschikbaar. Bij een vroegtijdig gesloten stream blijft het bestand behouden en hervat de recorder automatisch in een volgend deel, met oplopende wachttijd en maximaal vijf herstelpogingen per tien minuten. Bij een weggevallen gedeelde bron kan ook een andere gekoppelde bron worden gebruikt; speler en recorder delen de herstelde verbinding. De opname blijft tijdens herstel tegen onbedoeld zappen beschermd. Bij bewust stoppen, volle of verdwenen opslag en het bereiken van de eindtijd wordt niet automatisch hervat. Via het webbeheer kun je een onderbroken of mislukte opname handmatig hervatten zolang het programma nog loopt. HTTP(S)-streams worden ondersteund. De lokale tv-speler en recorder delen één inkomende providerverbinding via een uitsluitend op loopback bereikbare streamverdeler. Interface-elementen, EPG-meldingen en waarschuwingen worden niet opgenomen. HLS wordt zo nodig zonder hercodering naar MPEG-TS omgezet; HLS met aanvullende M3U-headeropties wordt nog niet ondersteund. EPG-tijden komen van je provider en kunnen afwijken van de uitzending.

Streamadressen staan niet in opname-API-antwoorden, logs of FFmpeg-procesargumenten. FFmpeg leest het adres uit een tijdelijk manifest met rechten 0600, dat na afloop wordt verwijderd. Deel geen gegevensvolume of opnames wanneer je alleen de broncode wilt delen. Bronarchieven bevatten uitsluitend door Git gevolgde projectbestanden.

## Importgedrag

Zenderidentiteit wordt afgeleid van `tvg-id`, oorspronkelijke naam, groep en het volgnummer bij exacte duplicaten. Tijdelijke streamtokens tellen niet mee: een vernieuwde URL vervangt de bestaande favoriet. Als de aanbieder naam, groep of ID verandert, voeg je de nieuwe zender opnieuw toe en verwijder je de oude favoriet. Exact gelijk benoemde duplicaten worden op volgorde gekoppeld; onderscheidende namen/IDs zijn betrouwbaarder.

Playlists mogen maximaal **512 MB** zijn, zowel via een download als een bestandsupload. Downloads en uploads worden in blokken naar een tijdelijk bestand in de gegevensmap geschreven en vervolgens regel voor regel in SQLite verwerkt. De volledige playlist en zendercatalogus worden niet tegelijk in het geheugen geladen. Het tijdelijke bestand wordt ook bij fouten opgeruimd; zorg dat de gegevensmap voldoende vrije schijfruimte heeft voor de playlist en database.

Een ongeldige, onderbroken of mislukte import laat de oude lijst intact. Bij starten worden achtergelaten tijdelijke importtabellen op de achtergrond opgeruimd voordat een nieuwe automatische import begint. De import houdt één schrijvende databaseverbinding open, met 32 MB SQLite-cache en commits per duizend zenders. De unieke zender-ID-index wordt na het inlezen in één keer opgebouwd. Dit beperkt willekeurige schijfbewerkingen en voorkomt herhaalde WAL-checkpoints bij het sluiten van elke batch op een mechanische schijf. Alleen de vervangbare import en opruiming gebruiken SQLite `synchronous=NORMAL`; bewerkingen van favorieten behouden de standaard synchronisatie. De nieuwe catalogus wordt in een aparte tabel opgebouwd met korte transacties per duizend zenders. Favorieten blijven daardoor tijdens grote imports te bewerken. Pas na volledige verwerking wordt de catalogus in één transactie omgewisseld. Zoekresultaten worden per honderd opgehaald, zodat de beheerpagina niet alle zenders tegelijk hoeft te tekenen. Handmatige streams blijven bij import bestaan.

## Streambewaking en diagnose

De lokale speler krijgt maximaal vijftien seconden om zijn besturingsverbinding te openen. Een fout bij het opstarten van mpv of de lokale spelerverbinding krijgt maximaal twee nieuwe pogingen op dezelfde bron. Dit wordt apart gelogd als `player_initialization_failed` of `player_start_failed` en telt niet als provideruitval. Als de afspeelklok stilstaat terwijl normale audio en een goed gevulde buffer nog aanwezig zijn, wordt de speler maximaal één keer per bron per tien minuten op dezelfde bron opnieuw geopend; bij herhaling blijft de normale bronwissel gelden. De normale streamwachttijd begint pas nadat de speler het afspeelcommando heeft aangenomen; `stream_loading` vermeldt dan het gebruikte account en bron-ID.

Live tv wordt iedere twee seconden gecontroleerd op afspeelvoortgang, langdurige buffering en een geselecteerd audiospoor zonder actieve audio-uitvoer. De eerste vijftig seconden krijgen ruimte om te laden; daarna leidt twintig seconden zonder voortgang tot een herstelpoging. Bij een afgebroken stream wordt eveneens opnieuw verbonden. Er zijn drie tot maximaal acht herstelpogingen per tien minuten, afhankelijk van het aantal gekoppelde bronnen, minstens zestig seconden uit elkaar. Terug of een andere zender annuleert een uitgestelde poging. Onderbroken opnames worden afzonderlijk hersteld in een nieuw deel, binnen de hierboven beschreven herstelgrens.

In de gegevensmap staat `stream-diagnostics.log`: elke vijftien seconden spelerstatus, foutcategorieën, herstelpogingen en begin/einde van automatische zenderlijstupdates. Het log bevat geen streamadressen, headers of ruwe providerfoutmeldingen. Het log roteert dagelijks op lokale middernacht; veertien dagbestanden blijven naast het huidige bestand bewaard. Herhaalde spelerfouten worden per categorie samengevat met een telling, maximaal eenmaal per minuut. Begin van streamdata en einde van de verbinding vermelden zender-ID, bron-ID, accountrol (zonder inloggegevens), wachttijd, verbindingsduur en ontvangen bytes. Daarmee zijn provideruitval, trage aanvoer en bronwisselingen beter te onderscheiden. Oudere bestanden uit de vroegere groottelimitatie kunnen nog als `.1` en `.2` aanwezig zijn. Deze metingen helpen bij diagnose, maar een oplopende afspeeltijd bewijst op zichzelf niet dat het tv-scherm beeld toont of hoorbaar geluid geeft.

Op LibreELEC kun je aanvullende netwerkdiagnose inschakelen met `sh deploy/libreelec/install-network-monitor.sh`. Dit start een afzonderlijke hostservice zonder de tv-app te herstarten. Iedere vijftien seconden schrijft die naar `network-diagnostics.log` (veertien dagbestanden): TCP-bereikbaarheid van twee algemene internetdoelen, een DNS-doel en de ingestelde providerhosts, plus de leeftijd van de recentste WireGuard-handshake. Providerhosts worden alleen benaderd op hun serverpoort: er worden geen extra streams geopend of inloggegevens verstuurd. Logs bevatten uitsluitend accountrollen, meetresultaten en tijden; geen hostnamen, IP-adressen van providers, peer-sleutels of inloggegevens.

De beoordeling onderscheidt aanwijzingen voor DNS-problemen, algemene internet-/routeproblemen, een ontbrekende of verouderde VPN-handshake en een onbereikbare providerpoort. Een mislukte providerpoorttest kan ook aan de route naar die provider liggen. Geslaagde poorttests bewijzen geen goede streamkwaliteit of geldig abonnement. Een oude VPN-handshake alleen bewijst geen VPN-storing. Vergelijk deze metingen met buffering en bronwisselingen in `stream-diagnostics.log`; korte storingen tussen de meetmomenten kunnen worden gemist. De monitor test de host van de opgeslagen playlist; eventuele andere hosts waar individuele videostreams heen verwijzen worden niet afzonderlijk gecontroleerd.

## Automatisch wisselen tussen zenderbronnen

Elke favoriete zender is één item. Bronnen met dezelfde niet-lege programmagids-ID (`tvg-id`) uit andere groepen worden automatisch gekoppeld. Een toegevoegde versie van dezelfde zender wordt een voorkeursbackup. Bestaande dubbelen worden samengevoegd met behoud van de eerste naam en positie. Expliciet toegevoegde backups uit dezelfde groep blijven ook bruikbaar; identieke streamadressen worden maar één keer geprobeerd. Zenders zonder programmagids-ID en handmatige streams worden niet op naam samengevoegd.

Bij een fout, vastloper of ontbrekende audio-uitvoer probeert de tv de volgende bron, terwijl naam, favoriet en programmagids gelijk blijven. De bronadressen worden bij het vernieuwen van de lijst opnieuw opgezocht. Als de oorspronkelijke bron ontbreekt, blijven backups met de opgeslagen programmagids-ID beschikbaar. Webbeheer toont het aantal bronnen. Herstel is begrensd tot maximaal acht pogingen per tien minuten bij meerdere bronnen; het bestaande minimum van drie pogingen blijft gelden. Bij een verbroken gedeelde opnamebron kan een volgend opnamedeel een andere gekoppelde bron gebruiken.

Een bron die bij opeenvolgende metingen gezonde afspeelvoortgang en audio-uitvoer toont, wordt opgeslagen als voorkeur voor die favoriet. Die bron wordt bij opnieuw openen en na een herstart als eerste gebruikt. Ontbreekt de bron in een vernieuwde zenderlijst, dan blijven de overige bronnen beschikbaar.

Live tv controleert iedere tien seconden een gedecodeerd videoframe met Pillow (`python3-pil`, al aanwezig in de LibreELEC-container). Circa 45 seconden vrijwel volledig zwart beeld leidt tot automatische bronwisseling, ook als audio en afspeeltijd doorgaan. Korte zwarte overgangen en donkere scènes met zichtbare details tellen niet mee; pauzeren en opnames zijn uitgezonderd. De kleine meting bevat alleen een ja/nee-resultaat en tijdstip; het tijdelijke frame wordt direct verwijderd. Een bron wordt pas als voorkeur opgeslagen na minimaal 30 seconden gezonde metingen met zichtbaar beeld. Een als zwart herkende voorkeursbron wordt verwijderd. Zonder bruikbare beeldmeting wordt geen nieuwe voorkeur opgeslagen. Deze controle herkent geen foutmelding die de provider als zichtbaar videobeeld uitzendt.

Bij snel achter elkaar zappen verandert de geselecteerde zender direct. Pas na 350 ms zonder nieuwe zapdruk wordt de laatst gekozen stream geladen. Het opstarten van mpv gebeurt op de achtergrond, zodat de bediening tijdens het verbinden beschikbaar blijft. Tussentijdse zenders worden niet gestart en oude laadtimeouts worden bij een nieuwe keuze ingetrokken.

Na het starten van de app wachten automatische EPG-updates, zenderlijstupdates en catalogusonderhoud drie minuten. De bestaande lijst en gids blijven direct bruikbaar. De EPG-controle zoekt alleen de opgeslagen favorieten op; een groepenindex voorkomt volledige tabelscans in webbeheer. De index voor een bestaande catalogus wordt pas na die wachttijd aangelegd en blijft bewaard. Handmatig vernieuwen via beheer blijft direct mogelijk.

## Browserontwerpen

### Mobiel kijken

Open `/mobile` op het beheeradres van je mediacenter in Safari op je iPhone of een actuele Android-browser. Gebruik je bestaande beheerlogin. Buiten je thuisnetwerk verbind je eerst je telefoon met je WireGuard-VPN. De pagina toont echte favorieten en logo's, live-programma's met voortgang, de programmagids, opnames en opslaggegevens.

In **Beheer → Mobiele films en series** kies je welke categorieën mobiel beschikbaar zijn. Deze worden op de achtergrond gecombineerd in één overzicht. Je kunt alfabetisch, op providerbeoordeling of bij films volgens de echte IMDb Top 250 sorteren. Voor IMDb is ook een ranglijstimport beschikbaar als automatisch ophalen wordt geweigerd. Darkmode kies je via het mobiele tandwiel; bewaarde opnames krijgen automatisch een lokale thumbnail. In hetzelfde beheeronderdeel kun je een TMDB-sleutel instellen om ontbrekende of defecte posters en achtergronden aan te vullen; providerafbeeldingen houden voorrang.

Via de tabs **Films** en **Series** open je het aanbod van het hoofdaccount via de Xtream-API. Beide onderdelen houden hun eigen categorieën, ook wanneer bijvoorbeeld HBO of Netflix in allebei voorkomt. Zoek op titel of kies een providercategorie. Covers worden lokaal opgehaald met een tekstcover als alternatief. Open een film voor beschrijving en afspelen; bij een serie kies je eerst het seizoen en de aflevering. Je kijklijst en afspeelposities worden op de backend bewaard in het gezamenlijke profiel **Thuis** en gedeeld tussen mobiele browsers. Bestaande lokale lijsten worden eenmalig samengevoegd. Een volgende serieaflevering start na tien seconden, met annuleren of direct afspelen. Via het tandwiel kun je doorspelen uitschakelen en Nederlandse ondertiteling of standaard uit kiezen. Bij films en afleveringen kies je onder **Audio en ondertiteling** uit de beschikbare brontalen. Films en afleveringen spelen via dezelfde mobiele HLS-speler en gebruiken bij een bezet hoofdaccount het vrije backupaccount wanneer dezelfde titel betrouwbaar gekoppeld kan worden. Onder **Backupaanbod en mogelijke matches** kun je minder zekere suggesties zelf controleren en kiezen. Een losse M3U zonder Xtream-login heeft geen film-/seriebibliotheek.

Bij automatische bron- en backupkeuze telt ook de taalindicatie in de providernaam mee: dezelfde taal heeft voorrang, daarna een Engelse of ongelabelde versie. Nederlandse en Engelse versies kunnen elkaar als alternatief gebruiken. Een anders gelabelde taal, zoals Frans bij een Nederlandse titel, wordt alleen na een expliciete keuze gebruikt. Dit label bewijst niet welke audiotracks de bron bevat; de speler blijft de beschikbare oorspronkelijke audio en Nederlandse ondertitels kiezen.

Bij een browserfout terwijl de backend nog afspeelt, opent de mobiele speler dezelfde stream één keer opnieuw voordat hij van bron wisselt. Het streamlog onderscheidt nu een backendstart (`mobile_ready`), werkelijk gestart afspelen in de browser (`mobile_client event=playing`), browserfoutcodes, ontbrekende videosegmenten en herstarts bij spoelen. De logging bevat geen kijksessietokens, providerwachtwoorden of vrije fouttekst van de browser.

Het starten van een aflevering hergebruikt ongewijzigde metadata zonder de zoekindex opnieuw op te bouwen. De backupmatch leest eerst alleen de gekozen serieversie; passende alternatieven worden eenmaal bepaald. De melding tijdens die stap noemt de aflevering en bronnen. `mobile_vod_lookup` en `mobile_vod_match` meten deze voorbereiding apart van de videoconversie.

Mobiel gebruikt automatisch een vrij kijk- of backupaccount. De tv en lopende opnames hebben voorrang; het aparte opnameaccount blijft gereserveerd. Als de tv het mobiele account nodig heeft, probeert mobiel een ander vrij account. Lokale opnames kosten geen providerverbinding. Terugkijken gebruikt voorlopig het oorspronkelijke providerarchief en is alleen beschikbaar als dat kijkaccount vrij is.

Video wordt op het mediacenter omgezet naar HLS met H.264 en AAC. Safari gebruikt de ingebouwde speler; andere geschikte browsers gebruiken de lokaal meegeleverde hls.js. De speler ondersteunt pauzeren, volledig scherm, 15 seconden spoelen en stappen van maximaal 30 seconden bij vasthouden. Een opnamepositie wordt op je telefoon bewaard. Plannen en verwijderen wijzigen nu echte opnames.

Zie [mobiele bediening, accountverdeling en beperkingen](docs/mobile-playback.md). Een fysieke iPhone/Android blijft nodig voor de laatste controle van je eigen browser, hoorbaar geluid en WireGuard-route.

Voorbeeldschermen van de werkende mobiele pagina. De speler toont een gegenereerde testvideo.

<img src="docs/screenshots/mobile-home.png" width="280" alt="Mobiele startpagina met echte interface en voorbeeldgegevens"> <img src="docs/screenshots/mobile-player.png" width="280" alt="Werkende mobiele HLS-speler met testvideo">


### Catch-upmockup in de browser

Open `/catchup` op het beheeradres voor het interactieve browserontwerp. Dit voorbeeld gebruikt de gecontroleerde bronlijst, voorbeeldprogramma’s en een gesimuleerde speler. De gids is één doorlopende lijst voor de vanuit het hoofdmenu geselecteerde zender. Omhoog/omlaag bladert; OK kijkt terug, neemt het resterende deel op of plant een toekomstige opname. Opnames toont Gepland en Opgenomen. Afspelen, plannen, annuleren en overlapdetectie zijn hier gesimuleerd en wijzigen geen echte opnames. De werkende uitvoering staat in de [native tv-app](#terugkijken-op-de-tv).

## Ontwikkelen en testen

```sh
python3 -m unittest discover -s tests -v
python3 -m compileall -q mijntv tools tests
sh -n tools/install-linux.sh
python3 tools/build.py
```

De native schermtests vereisen X11 (of Xvfb) en tkinter; de videoproeven gebruiken ook mpv en ffmpeg. Zonder die omgeving worden de bijbehorende tests overgeslagen. De gidscontroles testen onder meer Full HD-indeling, stabiele beschrijvingen, navigatie, opnemen via OK en opnamevoorrang.

Het bouwscript maakt `dist/IPTV-thuis-0.1.0.zip` met bronbestanden, documentatie, tests en de klikbare mockup. `index.html` is die mockup, geen browser-speler van de echte M3U. Hij ondersteunt ook direct zappen op het voorbeeldscherm.

Controleer voor dagelijks gebruik op de tv-pc: koude boot, HDMI-geluid, vijf echte streams, herhaald zappen, Terug, alle afstandsbedieningsknoppen, netwerkverlies en herstel, en beheer vanaf een tweede apparaat.

## Project delen

Gebruik de broncode uit Git of het archief uit `python3 tools/build.py`. Het archief bevat uitsluitend de door Git bijgehouden projectbestanden, zonder `.git`, lokale instellingen of Git-remotes. Lokale databases, playlists, beheerwachtwoorden en SSH-sleutels worden uitgesloten met `.gitignore`. De tests gebruiken fictieve inloggegevens en voorbeeldadressen. De README-screenshots tonen de huidige interface met voorbeeldgegevens, zonder provideradressen of inloggegevens.

De Docker-volumes en de gegevensmap van de tv-pc bevatten wel de echte providergegevens en beheerconfiguratie; deel die niet mee als broncode. `.gitignore` verwijdert niets dat eerder gecommit is, en beschermt niet tegen geheimen die je in een bronbestand schrijft. De Git-geschiedenis kan nog een oud lokaal repository-adres bevatten. Het bronarchief bevat die geschiedenis niet.

## Updates voor meerdere mediacenter-pc’s

De tv-app en het lokale webbeheer kunnen op iedere mediacenter-pc draaien, terwijl GitHub de gemeenschappelijke appversie levert. Accounts, wachtwoorden, favorieten en opnames blijven per huishouden lokaal. De LibreELEC-updater controleert elk uur op een nieuwe commit met geslaagde GitHub-tests en een geslaagde native Docker-build. De pc bouwt die versie zelf, wacht bij lopende of nabije opnames en zet de vorige container en database terug als opstarten mislukt.

Zie [installatie en werking van automatische updates](deploy/libreelec/README.md#automatische-updates-voor-meerdere-huishoudens). Updates zijn per pc eenmalig in te schakelen; dit geldt voor de LibreELEC-tv inclusief diens eigen webbeheer. Een afzonderlijke web-only Docker Compose-installatie wordt hiermee niet automatisch vervangen.

### Dubbele films en series

Het aanbod bundelt versies met hetzelfde geldige TMDB-/IMDb-nummer onder één
kaart. Zonder zo'n nummer blijft titel plus jaartal de vergelijking; onbekende
jaartallen en verschillende bekende titel-ID's worden niet blind samengevoegd.
De versies blijven bereikbaar. Bij series worden afleveringen uit de toegestane
versies gecombineerd per seizoen en afleveringsnummer, zonder dubbelen. E00-items
uit reguliere seizoenen staan onder Specials, met behoud van hun provider-ID en
oorspronkelijke seizoensnummer. Er worden geen ontbrekende afleveringen verzonnen.

Bij een mislukte start kan de tv maximaal drie bronnen binnen één poging proberen
(15 seconden per verbinding, maximaal 45 seconden voor de poging). Mobiel gebruikt
de bestaande begrensde herstartpogingen om de volgende bron te kiezen. De oude
stream stopt voordat de volgende start; accountreserveringen en opnamevoorrang
blijven gelden. Een falende bron krijgt een uur lagere voorkeur. Voortgang blijft
gekoppeld aan de gekozen titel/aflevering. Bron-ID en accountrol worden gelogd;
streamadressen en inloggegevens worden niet gelogd.

### Zoeken, bronbeheer en serieaanbod

**Alles zoeken** staat bovenaan de mobiele site en in Ontdekken op de tv. De
zoekfunctie combineert vrijgegeven films en series, favoriete livezenders,
lokaal beschikbare gids/terugkijkprogramma’s en afspeelbare opnames. Er worden
geen grote providerlijsten tijdens het typen gedownload; per onderdeel verschijnen
maximaal twaalf resultaten. De bestaande zoekfunctie binnen Films/Series blijft.

In het beheer staat **Bronstatus films en series**. Kies een titel om de versies,
waargenomen starts, fouten en laatste bereikbaarheidstest te zien. Een versie
uitsluiten geldt uitsluitend binnen het betreffende provideraccount. Bij series
worden ook de afleveringen van die versie uitgesloten van de bronkeuze. Een
brontest gebruikt de bestaande lage prioriteit van `primary-check` en stopt zodra
een kijker/opname het account nodig heeft. Een ontvangen blok data bewijst alleen
bereikbaarheid, niet dat de hele film of serie probleemloos afspeelt.

Bij een serie staat **Afleveringen en aanbod**: de laatste providerupdate, de
beschikbare afleveringen per seizoen en een knop om alleen deze serie te
vernieuwen. Een optionele TMDB-vergelijking gebruikt de bestaande sleutel en een
cache van 24 uur. Alleen expliciet gekoppelde series en uitgezonden afleveringen
worden vergeleken; toekomstige afleveringen worden niet als ontbrekend geteld.
De vergelijking garandeert niet dat ontbrekende afleveringen bij de provider
beschikbaar zijn.
