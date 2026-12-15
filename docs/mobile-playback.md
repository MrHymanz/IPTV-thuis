# Mobiel kijken

Open `/mobile` op het mediacenter en log in met de bestaande beheerlogin. Thuis werkt dat via wifi; buiten het thuisnetwerk verbind je eerst je telefoon met je eigen WireGuard-VPN. Er is geen centrale accountserver. Gebruik de pagina op dezelfde pc als de tv-app: een losse beheerserver met een kopie van je accounts deelt geen streamreserveringen met de tv.

De pagina gebruikt echte favorieten, zenderlogo's, programmagids, opnameplanning, opslaggegevens en bewaarde opnames. Live-video wordt lokaal omgezet naar HLS met H.264/AAC, maximaal 1280 pixels breed en 25 fps. Safari gebruikt de ingebouwde HLS-speler. Voor browsers met MediaSource wordt de meegeleverde hls.js-versie gebruikt; er worden geen scripts van een externe CDN geladen.

## Accounts en voorrang

- De tv behoudt zijn actieve kijkaccount.
- Het apart ingestelde opnameaccount wordt voor opnames gereserveerd, ook als er nog geen opname loopt.
- Mobiel kiest een vrij primair of backupkijkaccount met een passende bron voor de gekozen favoriet.
- Gebruikersnaam en wachtwoord bepalen of twee serveradressen hetzelfde account voorstellen. Een serveralias geeft geen extra verbinding.
- Als tv of recorder een door mobiel gebruikt account nodig heeft, stopt eerst de mobiele providerverbinding. Daarna krijgt de tv/recorder het account. Mobiel probeert waar mogelijk een ander vrij kijkaccount; zonder vrije bron verschijnt een melding.
- Er is voorlopig één mobiele speler tegelijk. Sluiten geeft het account vrij. Zonder heartbeat/videoverzoeken vervalt een sessie na 45 seconden.
- Een mislukte bron wordt tijdelijk lager geprioriteerd. Zijn alle vrije kijkaccounts in deze herstelpauze, dan probeert mobiel een vrij account alsnog. Alleen echte reserveringen tellen als bezet; een herstelpauze geeft geen onterechte melding dat alle accounts bezet zijn. Accountkeuze en afwijzingen worden zonder provideradressen, gebruikersnamen of wachtwoorden in `stream-diagnostics.log` vastgelegd.
- Lokale opnames gebruiken geen provideraccount. Terugkijken gebruikt voorlopig het oorspronkelijke providerarchief en kan alleen als dat oorspronkelijke kijkaccount vrij is. Het archief van het backupaccount wordt niet verondersteld hetzelfde aanbod te hebben.

Provideradressen en wachtwoorden blijven op het mediacenter. De browser ontvangt uitsluitend een tijdelijke sessiecode en beveiligde lokale HLS-adressen. Providergegevens staan niet in ffmpeg-procesargumenten; de invoer staat in een privé-manifest. Elke playlist en elk videosegment vereist dezelfde beheerlogin. De website en video komen van dezelfde server.

## Bediening

Live kun je binnen de beschikbare buffer (ongeveer anderhalve minuut) terugspoelen. Met **Naar live** keer je terug naar de actuele uitzending. Bij lokale opnames kun je met de tijdlijn naar een ander moment springen; de server maakt daarvoor een nieuwe afspeelsessie op die positie. Eén tik spoelt 15 seconden; vasthouden verhoogt de stap naar maximaal 30 seconden. Pauzeren van een opname pauzeert ook het omzetten, zodat het gekozen moment bewaard blijft. De laatst bekeken positie van lokale opnames wordt alleen op je telefoon bewaard.

In de gids kun je eerdere uitzendingen openen als het providerarchief die beschikbaar stelt, het huidige programma live bekijken of het resterende deel opnemen, en toekomstige programma's plannen. De app maakt geen voorbeeldopnames meer. Annuleren, stoppen en verwijderen worden bevestigd.

## Films en series

De tabs **Films** en **Series** laden hun eigen aanbod en categorieën via de Xtream-API van het hoofdaccount. Gelijknamige categorieën en identieke titel-ID's uit beide onderdelen blijven gescheiden. De categorienaam van de provider wordt overgenomen: HBO en Netflix verschijnen als filter wanneer de provider die indeling aanbiedt. Een M3U zonder bijbehorende Xtream-login biedt deze bibliotheek niet.

De bibliotheek heeft titelzoekopdrachten, categorieën, paginering per zestig titels, film-/seriecovers en detailvensters. **Vandaag uitgelicht** toont maximaal acht dagelijks wisselende keuzes uit de hele vrijgegeven bibliotheek, los van de sorteervolgorde en eerste resultatenpagina. De selectie mengt goed beoordeelde titels met andere ontdekkingen en toont maximaal één kwaliteitsvariant per titel. Binnen dezelfde dag blijft de selectie gelijk zolang het aanbod niet verandert. Je bladert met horizontaal swipen, pijlen, stippen of de pijltjestoetsen; er is geen automatische doorschuiftimer. Bij zoeken, een categoriefilter, kijklijst of verder-kijkenlijst blijft de uitgelichte rij verborgen. Beschrijving, genre, jaar, beoordeling, speelduur, cast en regisseur verschijnen voor zover de provider ze meestuurt. Ontbrekende covers krijgen een tekstalternatief. Series tonen de beschikbare seizoenen en afleveringen op volgorde. Covers worden via het mediacenter opgehaald en gecachet; de browser krijgt geen externe coveradressen of providerinloggegevens.

Aanbod en details worden op aanvraag opgehaald en zes uur gecachet, los van de live-zenderlijst en favorieten. Bij een tijdelijke providerfout blijft eerder opgehaald aanbod beschikbaar met een melding. Een ander hoofdaccount krijgt een eigen cache, kijklijst en afspeelposities. De kijklijst en geschiedenis staan centraal op de backend in het profiel Thuis; oude browsergegevens worden eenmalig geïmporteerd.

Als de categorieën wel beschikbaar zijn maar het volledige aanbod niet kan worden opgehaald (bijvoorbeeld door een time-out of een lijst groter dan 64 MB), vraagt de pagina om eerst een categorie te kiezen. Daarna worden alleen de titels uit die categorie bij de provider opgevraagd en afzonderlijk gecachet. Films en series houden ook hierbij hun eigen categorieën en cache. Foutmeldingen onderscheiden een time-out, geweigerde HTTP-aanvraag, te grote lijst en ongeldige providergegevens; ze tonen geen provideradressen of wachtwoorden.

In **Beheer → Mobiele films en series** kun je per onderdeel kiezen welke providercategorieën mobiel zichtbaar zijn. Na opslaan worden alleen deze categorieën op de achtergrond opgehaald. De mobiele startselectie voegt de vrijgegeven groepen samen; je hoeft niet telkens een categorie te kiezen. Tijdens het ophalen verschijnt bestaande inhoud meteen en wordt het overzicht automatisch aangevuld. De tv-lijst blijft ongewijzigd. Een lege selectie verbergt alle titels van het betreffende onderdeel; verborgen titels zijn ook via bewaarde detail-, cover- en afspeeladressen niet toegankelijk.

**Sorteren** biedt alfabetisch en beste providerbeoordeling, en bij films ook **IMDb Top 250**. IMDb-rangorde komt uitsluitend uit de officiële ranglijst, niet uit de providercijfers. De app probeert de lijst dagelijks te vernieuwen via [mmdju/imdb-top250-api](https://github.com/mmdju/imdb-top250-api). De JSON-API levert ook bron-, datum- en verouderingsinformatie. Bij oude API-gegevens probeert de app eerst IMDb zelf; lukt dat niet, dan kan een oudere API-momentopname worden gebruikt met een duidelijke melding. Een nieuwere of handmatig beheerde lijst wordt niet door een oudere API-momentopname vervangen. Als beide bronnen falen blijft de bestaande lijst behouden. Via het beheer kun je ook een JSON-lijst met `id` (bijvoorbeeld `tt0111161`), `rank`, `title` en `year` importeren. IMDb-ID's worden rechtstreeks gekoppeld; anders moeten genormaliseerde titel en, indien bekend, jaar eenduidig passen. API-titels zonder IMDb-ID worden uitsluitend op een eenduidige combinatie van titel en jaar gekoppeld. Alleen gekoppelde films uit de vrijgegeven selectie worden getoond. Er worden geen Top-250-posities verzonnen voor onbekende films.

## Weergave en thumbnails

Bij het tandwiel in de mobiele site kies je **Systeeminstelling**, **Licht** of **Donker**. De keuze wordt in de lokale browseropslag bewaard en gedeeld met het beheer op hetzelfde adres. Bovenaan het beheer staat dezelfde keuze voor Systeem, Licht en Donker. Een wijziging wordt ook in andere geopende tabs doorgevoerd. Beide interfaces gebruiken één kleurenpalet; het thema wordt vóór het laden van de vormgeving toegepast. Alleen algemene introductieteksten en kopjes wisselen bij een bezoek en iedere twee minuten tussen ruim honderd varianten; programmanamen, afleveringen en statusmeldingen blijven letterlijk weergegeven. Dezelfde tekst wordt niet twee keer achter elkaar uit dezelfde groep gekozen.

Bewaarde, afspeelbare opnames krijgen een thumbnail uit het lokale videobestand. Eén achtergrondtaak tegelijk maakt met FFmpeg een klein JPEG-beeld, zonder providerverbinding. Als een thumbnail nog wordt gemaakt of het bestand geen geschikt beeld bevat, blijft het bestaande opnamepictogram zichtbaar. Actieve of geplande opnames worden niet verwerkt. De cache wordt ongeldig wanneer bestandsgrootte of wijzigingstijd verandert en elke afbeelding vereist de beheerlogin.

Films en afleveringen gebruiken dezelfde HLS-speler, pauzeren en spoelknoppen. Bij een bekende speelduur werkt ook de tijdlijn; anders blijft de duur als onbekend aangegeven. De laatst bekeken positie wordt op de telefoon bewaard. **Verder kijken** toont eerder gestarte films en series; bij een serie wordt het laatst bekeken seizoen voorgeselecteerd en de afspeelpositie per aflevering getoond.

Deze streams gebruiken bij voorkeur het hoofdaccount. Als dit bezet is, kan een passende film of aflevering via het vrije backupaccount worden gestart. Een film- of aflevering-ID van het hoofdaccount wordt nooit als backup-ID gebruikt. Als tv of opname het hoofdaccount nodig heeft, krijgt die voorrang en stopt eerst de mobiele stream. Er wordt geen extra gelijktijdige providerverbinding geopend om een bezet account te omzeilen. Je eigen provider en fysieke iPhone/Android blijven nodig om de beschikbare titels, codecs, geluid en de netwerkroute te controleren.

De huidige ondersteuning richt zich op de bestaande x86_64-mediacenterinstallatie. Test op je eigen iPhone/Safari en Android-toestel blijft nodig voor browserbediening, hoorbaar geluid en je eigen WireGuard-route. Een Raspberry Pi 5 is nog geen geteste vervanging voor het huidige mediacenter.

## hls.js

Vendored versie: **1.7.3** uit het officiële npm-pakket `hls.js`; SHA-512-integriteit van het pakket is tijdens het ophalen gecontroleerd.

- Bestand: `mijntv/web/hls.min.js`
- SHA-256: `a12e7ee1cd64a69dcdb314157e45dafcba705bfb0b1440b7935cb265d374423e`
- Licentie: Apache-2.0, meegeleverd als `mijntv/web/hls.LICENSE.txt`
- Bron en compatibiliteit: https://github.com/video-dev/hls.js/tree/v1.7.3

## Ontbrekende posters en achtergronden (TMDB)

In **Beheer → Mobiele films en series → Ontbrekende posters en banners aanvullen (TMDB)** sla je een eigen TMDB API-key of API Read Access Token op. De knop **Verbinding testen** controleert de opgeslagen sleutel. Het beheer toont de sleutel nooit terug; leegmaken via **TMDB-aanvulling uitschakelen** schakelt aanvullende aanvragen uit. Zonder sleutel verandert de bestaande providerweergave niet.

Een geldige providerafbeelding blijft de eerste keuze. Een ontbrekende of defecte poster wordt via TMDB aangevuld; voor brede achtergronden worden afzonderlijke backdrop-afbeeldingen gebruikt. Films en series worden apart gezocht. Een expliciete TMDB-ID heeft voorrang, gevolgd door een IMDb-ID. Zonder ID worden titel en, indien bekend, jaartal gecontroleerd en moet er precies één passende titel overblijven. Remakes of meerdere gelijke titels krijgen geen willekeurige afbeelding. Ontbreekt ook bij TMDB een passende afbeelding, dan blijft de tekstcover staan.

De server stuurt alleen de titelidentiteit naar TMDB, nooit IPTV-accounts of provideradressen. De TMDB-sleutel blijft in de private instellingendatabase. Metadata wordt maximaal dertig dagen gecachet; zonder match wordt maximaal een dag gewacht voor een nieuwe zoekpoging. Verbindings- of authenticatiefouten krijgen een herstelpauze van vijf minuten. Een andere sleutel of provider krijgt een eigen cache; verborgen categorieën kunnen ook via oude afbeeldingsadressen niet worden geopend. De rasterafbeeldingen worden lokaal bewaard door de bestaande afbeeldingscache. De mobiele Over-sectie bevat de TMDB-bronvermelding en het officiële logo; dat openbare logo wordt rechtstreeks bij TMDB geladen.

API-documentatie: [identificatie via IMDb](https://developer.themoviedb.org/reference/find-by-id), [afbeeldingen](https://developer.themoviedb.org/docs/image-basics), [API-sleutel aanvragen](https://www.themoviedb.org/settings/api).

De backend laadt de dagelijkse film- en seriecarrousels en de eerste resultatenpagina vooraf. Opgevraagde pagina’s krijgen eveneens voorrang; de hele bibliotheek wordt niet langer standaard gedownload. Twee downloadtaken verwerken een wachtrij van maximaal 256 afbeeldingen. Elke vijf minuten worden carrousels en de eerste pagina opnieuw gecontroleerd, zonder bestaande providerlijsten extra volledig op te halen. Een werkende TMDB-vervanging voor een defect provideradres wordt zes uur onthouden. Downloads die mislukken worden na vijf minuten opnieuw geprobeerd. Afbeeldingen blijven op aanvraag beschikbaar.

**Beheer → Mobiele films en series → Afbeeldingscache en opslag** toont het cachegebruik en een instelbare limiet van 0,5 tot 20 GB (standaard 2 GB). De limiet geldt voor de gedeelde cache van zenderlogo’s, covers en banners. Een achtergrondtaak ruimt de minst recent gebruikte afbeeldingen op tot iets onder de limiet, zonder andere bestanden aan te raken. Na een herstart wordt de cache één keer geïndexeerd; daarna wordt gebruik in het geheugen bijgehouden en hoogstens één keer per uur per geraadpleegd bestand naar de schijf geschreven. Bestaande caches boven de limiet worden na de update eenmalig teruggebracht. Verwijderde afbeeldingen kunnen later opnieuw worden opgehaald.

De mobiele Home toont **Verder kijken** met maximaal acht films of series uit de centrale kijkgeschiedenis. Titels en afleveringen worden voor weergave opnieuw gecontroleerd tegen het huidige provideraccount en de vrijgegeven categorieën, zonder providerverzoek. Een tik hervat rechtstreeks op de bewaarde positie. De geschiedenis wordt met de andere mobiele browsers gedeeld via het profiel **Thuis** op de backend.

De speler toont de echte fasen **Verbinden**, **Video voorbereiden** (na ontvangen decoderprogressie) en **Afspelen/bufferen**. Permanente fouten, zoals een geweigerde stream, een ontbrekende titel of een onleesbaar videoformaat, stoppen de speler en geven een gerichte melding zonder automatische nieuwe afspeelpoging. Tijdelijke fouten bij films en afleveringen krijgen maximaal één automatische herhaling. De knop Opnieuw proberen blijft beschikbaar.

De grote **Nu live**-kaart kiest de laatst op die telefoon geopende livezender, met NPO 1 als standaard wanneer die beschikbaar is. Deze keuze wordt per provider in de browser bewaard en volgt nooit de tv-app. De programmatitel en tijden blijven de actuele EPG volgen. De afbeelding komt uitsluitend uit een reeds geproduceerd mobiel videosegment; het label **Laatste mobiele beeld** onderscheidt dit van een actuele livevideo. Beelden blijven maximaal een dag en voor maximaal acht zenders in het backendgeheugen beschikbaar, ook nadat de mobiele speler is gesloten. Zonder mobiel beeld blijft de gewone zenderkaart bruikbaar. Er wordt geen extra providerverbinding voor een voorbeeld geopend. Bij een herstart van de backend verdwijnt het tijdelijke beeld, maar de telefoon behoudt zijn zenderkeuze.


Films en afleveringen gebruiken éénseconde-HLS-segmenten en de H.264-instelling `zerolatency` voor een kortere opstartbuffer. De tijdlijn houdt negentig seconden buffer, met dezelfde resolutie- en bitrategrenzen. Live-tv en terugkijken behouden hun bestaande segmentinstellingen. De logregels `mobile_start` en `mobile_ready` onderscheiden voorbereiding, eerste videosegment en totale backendopstarttijd, zonder filmtitel, sessiecode, provideradres of inloggegevens te loggen. Providerverbinding, downloaden en decoderen vallen samen onder de streamtijd; de extra buffer- en afspeeltijd op de telefoon is hierin niet inbegrepen.

Bij een fout wordt FFmpeg-uitvoer direct verwerkt tot een vaste categorie, zoals `provider_denied`, `title_unavailable`, `source_timeout` of `conversion_error`. De regel `mobile_failed` bevat alleen die categorie, het afspeeltype, de exitcode en de verstreken tijd. Ruwe FFmpeg-uitvoer wordt niet opgeslagen of gelogd.

Bij films en afleveringen met een vastgestelde volledige videotijdlijn gebruikt iPhone/Safari **Volledig scherm** de native iOS-videospeler, zonder Safari-adresbalk. De native tijdlijn werkt over de hele film en vooruit-/terugspoelen blijft binnen dezelfde sessie. Andere browsers gebruiken de complete speler, inclusief de eigen tijdlijn en vijftiensecondeknoppen, als overlay op het beeld. Als een bron geen volledige duur laat vaststellen, blijven de bestaande pagina-/viewportbediening en servergestuurde spoelknoppen beschikbaar.

## Zoeken, filters en kwaliteitsvarianten

Zoeken vergelijkt losse woorden zonder hoofdletterverschillen, gangbare landprefixen (zoals `NL -`), kwaliteitslabels (`HD`, `4K`, `HEVC`) of accenten. Woordvolgorde is vrij en een jaartal kan deel uitmaken van de zoekopdracht. De kaarten tonen een opgeschoonde titel. Filters voor genre, jaar, minimale providerbeoordeling en speelduur staan onder **Filters**. Films en series bewaren hun eigen filterkeuze op de telefoon. Bij series gaat de duurfilter over een aflevering (minder dan 30, 30–60 of meer dan 60 minuten); bij films over de film (minder dan 90, 90–120 of meer dan 120 minuten). Filters wissen herstelt de volledige selectie.

Een lokale zoekindex gebruikt de beschikbare catalogus- en reeds opgeslagen detailgegevens; de index vraagt geen volledige film- of seriegegevens bij de provider op. Ontbrekende gegevens blijven onbekend en vallen buiten de bijbehorende actieve filters. Categorieën en vrijgaven blijven van toepassing op resultaten, filteropties en versie-/bronkeuzes. Na een catalogus- of detailwijziging worden alleen de betrokken indexregels opnieuw opgebouwd.

Kwaliteitsvarianten met dezelfde opgeschoonde titel en hetzelfde bekende jaar verschijnen als één kaart; zonder jaar wordt alleen bij een bekende IMDb-/TMDB-identiteit samengevoegd. Gelijknamige remakes blijven apart. In de details kies je onder **Versie / bron** de gewenste aanbiederstitel en broncategorie. Een bruikbare HD-variant heeft standaard voorrang op 4K voor de mobiele speler; de andere versies blijven expliciet te kiezen. Paginering en aantallen tellen gegroepeerde titels. De keuze wijzigt geen tv-favorieten en combineert geen films met series.

Voor iPhone-VOD bepaalt FFmpeg de echte bestandsduur uit de concat-pakketmetadata van het eerste gedecodeerde beeld. Dat gebruikt dezelfde providerverbinding en vervangt afgeronde catalogusduur. De backend biedt vervolgens een vaste VOD-playlist met alle tijdvakken aan. Videodelen worden op aanvraag omgezet; springen buiten de bestaande buffer stopt eerst de oude converter en start dezelfde sessie op het gekozen tijdvak. Tijdstempels blijven absoluut en consistent. Alleen de huidige generatie en maximaal circa negentig seconden segmenten blijven lokaal staan. Wachten op een segment houdt de tv-/opname-accountvergrendeling niet vast; tv en opnemen kunnen de mobiele stream blijven onderbreken. Er wordt niet vooraf een volledige film op schijf gezet.


## Gedeelde kijklijst, voortgang en volgende aflevering

Het gezamenlijke profiel **Thuis** bewaart de kijklijst, film-/aflevering-/opnameposities en kijkvoorkeuren in de backenddatabase. De tabellen bevatten profiel-ID's, zodat later onafhankelijke personen kunnen worden toegevoegd. Er is nu één zichtbaar profiel. Providers blijven gescheiden; verborgen groepen worden bij iedere bibliotheekweergave gecontroleerd. Bestaande lokale kijklijsten en posities worden één keer per browser/provider geïmporteerd, zonder servergegevens of verwijderde kijklijstitems te overschrijven.

De speler meldt voortgang ongeveer iedere vijf seconden en bij sluiten. Sessieversies en oplopende volgnummers weren vertraagde updates van oudere sessies. Afgekeken afleveringen krijgen een vinkje. Home biedt daarna de volgende bekende aflevering aan, ook over een seizoensgrens. Aan het einde verschijnt tien seconden lang **Volgende aflevering**, met direct afspelen en annuleren. Het tandwiel bevat een schakelaar om automatisch doorspelen uit te zetten; een verborgen pagina start geen volgende aflevering.

## Audio en ondertiteling

Bij films en afleveringen leest dezelfde FFmpeg-verbinding de beschikbare audiotalen en ondertitelingssporen. Origineel gemarkeerde audio heeft voorrang, daarna de bronstandaard en daarna het eerste audiospoor wanneer de bron de oorspronkelijke taal niet aangeeft. Nederlandse tekstondertiteling staat standaard aan waar beschikbaar; het tandwiel kan dit standaard uitzetten. **Audio en ondertiteling** onder de video laat beschikbare talen kiezen en ondertitels uitschakelen. De keuze blijft bij spoelen en herverbinden van dezelfde video behouden. Een taalwijziging stopt eerst de oude decoder en hervat dezelfde sessie op de huidige positie; er komt geen tweede providerverbinding bij.

Tekstondertitels worden naar WebVTT omgezet en via dezelfde beveiligde HLS-route aangeboden, met de tijdstempelcorrectie van de videosegmenten. De native iPhone-fullscreenbediening kan deze ondertiteling eveneens kiezen. Beeldondertitels zoals PGS/DVD worden als niet ondersteund aangegeven; er worden geen ontbrekende ondertitels van externe sites gedownload. Bij het einde van een aflevering verlaat iPhone de native videoweergave om de aftelling en annuleerknop te tonen. Na doorspelen wordt opnieuw native fullscreen geprobeerd; als iOS hiervoor een nieuwe tik verlangt blijft de knop **Volledig scherm** beschikbaar.

## Verder kijken en navigatie

Bij films en series staan onderaan **Ontdekken**, **Mijn kijklijst** en
**Verder kijken**. Deze knoppen bedienen dezelfde filters als de knoppen boven
het aanbod. Live-tv houdt Home, Zenders, Terugkijken en Opnames.

Met het kruisje op een kaart in Verder kijken verwijder je de film of de hele
serie uit dit overzicht, ook op andere apparaten met hetzelfde kijkprofiel.
Dit werkt zowel op Home als in het film- en serieoverzicht. Kijkpositie,
bekeken afleveringen en Mijn kijklijst blijven bewaard. Als je de titel later
zelf opnieuw afspeelt, verschijnt hij weer zodra er kijkvoortgang is.

`POST /api/mobile/history/remove` vereist de bestaande login en CSRF-controle,
met `profile`, de huidige `signature`, `kind` (`movie`/`series`) en `id`.
De server bewaart een verwijdertijd per profiel, provider en titel in
`library_dismissed`. Voortgang uit oudere afspeelsessies en een oude lokale
migratie kunnen de titel daardoor niet opnieuw zichtbaar maken. Een nieuwe
expliciete afspeelsessie krijgt een latere starttijd. Er worden geen bestaande
voortgangsrecords verwijderd.


## Films en series via het backupaccount

De mobiele bibliotheek en de categorieën die het beheer vrijgeeft blijven van het hoofdaccount. Het backupaccount levert een afzonderlijke, private metadata-index. Beide catalogi worden gescheiden op providersignatuur bewaard; een update van de ene verwijdert de andere niet. Het synchroniseren opent geen videostream. Bij grote providerlijsten wordt per categorie geladen: Nederlandse en Engelstalige groepen eerst, maximaal vijftig nog niet actuele categorieën per soort per ronde, met een pauze tussen verzoeken en een volgende ronde na vijf minuten. Metadata blijft zes uur geldig; gedeeltelijk geladen aanbod wordt als zodanig getoond en kan al matches leveren. Er worden geen backupcovers vooraf gedownload.

Onder **Backupaanbod en mogelijke matches** bij een film of serie staan de gevonden kandidaten. Een overeenkomende geldige IMDb-/TMDB-identiteit of exact dezelfde opgeschoonde titel met hetzelfde bekende jaar kan automatisch worden gebruikt zodra het hoofdaccount bezet is. Tegenstrijdige bekende IDs en jaartallen worden uitgesloten. Onbekende jaartallen en vergelijkbare titels zijn uitsluitend suggesties en vereisen bevestiging. Bij meerdere tegenstrijdige bekende identiteiten wordt niet automatisch gekozen. Voor series moet vervolgens exact één backupaflevering met hetzelfde seizoen en afleveringsnummer bestaan; anders stopt de aanvraag met uitleg.

Je kunt een backupfilm expliciet kiezen of bij series een backupversie selecteren en daarna een aflevering openen. Iedere afspeelaanvraag controleert opnieuw de huidige providers, hoofdaccountvrijgaven en accountbezetting. Netwerkverzoeken voor matchen gebeuren buiten de tv-/opnamevergrendeling. De bestaande voorrang voor tv en opnames en één mobiele speler blijven gelden. De speler vermeldt afspelen via het backupaccount. Centrale voortgang, kijklijst en volgende aflevering blijven de ID's van de oorspronkelijke bibliotheek gebruiken; alleen de private invoer voor FFmpeg gebruikt de juiste backup-ID en backup-login.

De logregel `mobile_vod_accounts` vermeldt het afspeeltype en de bezetting van beide rollen, zonder titel, provideradres of login. Zo is bij toekomstige weigeringen zichtbaar of het om een film of aflevering ging. Zonder betrouwbare match of beschikbaar backupaanbod geeft de speler een gerichte melding en een knop **Bekijk backupaanbod**; er wordt geen willekeurige film gestart. Terugkijken houdt zijn bestaande providerarchief en valt buiten deze koppeling.


## Verlopen accounts en automatisch herstel

De backend controleert de Xtream-accountstatus op de achtergrond en bewaart alleen de provider-signatuur, status, controletijd en vervaldatum. Bij een bevestigde vervaldatum, blokkering of geweigerde login worden bronnen van die rol overgeslagen door de zenderlijst, tv-herstel, mobiele speler en VOD-backupkoppeling. Een API-timeout maakt een onbekend of actief account niet automatisch onbruikbaar en wist een eerder bevestigde vervaldatum niet. De controles openen geen videostream en blokkeren het kiezen of herstellen van een zender niet. De status hoort uitsluitend bij de huidige login; gewijzigde accountinstellingen nemen geen oude blokkering over.

Actieve accounts worden ongeveer iedere vijf minuten gecontroleerd, geblokkeerde accounts iedere minuut, plus de tijd die de provider nodig heeft. Na bevestigde verlenging wordt de backupcatalogus opnieuw opgehaald. Het beheer toont dat een verlopen backup wordt overgeslagen. Login en andere accountinstellingen blijven behouden. Meer videobuffer helpt niet tegen een verlopen account dat een lange zwarte foutvideo aanbiedt.

## Opstartpieken en bronherstel op de tv

Elke lokale lezer van een gedeelde livefeed heeft maximaal 512 stukken van 64 KiB (32 MiB) wachtruimte. Die ruimte wordt alleen gebruikt als er data klaarstaat. Als alle lezers tijdelijk vol zitten, mag de aanvoer maximaal twee seconden wachten tot er ruimte is. Dat wachten houdt de feed- of accountvergrendeling niet vast, zodat stoppen en tv-/opnamevoorrang mogelijk blijven. Een enkele vastgelopen lezer wordt verwijderd als een andere lezer wel doorloopt; een gezonde opname wordt daardoor niet afgeremd. Blijft een lezer vastzitten, dan wordt die ook met de grotere buffer begrensd losgekoppeld. `stream_backpressure` en `stream_consumer_slow` onderscheiden tijdelijk afremmen van een definitief verwijderde lezer.

Een definitieve EOF, afspeelfout of verbroken spelerverbinding krijgt minimaal vijf seconden tussen herstelpogingen; onduidelijke vastlopers en zwartbeeld behouden de voorzichtige pauze van zestig seconden. Het totale herstel blijft begrensd tot acht pogingen per tien minuten, met een lagere variantlimiet wanneer geen nieuw account beschikbaar is. Zodra alle bronnen afkoelen, toont de tv een melding en wacht hij op de eerstvolgende beschikbare bron, zonder voortdurend nieuwe verbindingen te openen. Een opname die dezelfde feed gebruikt blijft voorrang houden en wordt niet naar een andere zenderbron verplaatst door kijkherstel.

Een falende bron krijgt in de lopende tv-sessie een afkoelperiode van twee minuten. Bij herhaalde mislukking loopt die op tot maximaal vijftien minuten. Heen en weer zappen wist deze bronstatus niet; verschillende zenders blijven afzonderlijk. Herhaalde foutmeldingen uit dezelfde afspeelpoging verlengen de periode niet. De oude voorkeursbron wordt waar mogelijk verwijderd zonder op een databasevergrendeling te wachten. Na dertig seconden gecontroleerd gezond beeld en geluid wordt een werkende bron opnieuw als voorkeur onthouden en zijn eigen foutstatus opgeheven.

### Primary-account preference and TV quality measurements

Live TV always orders usable primary-account sources before backup-account
sources. Remembering a healthy backup no longer promotes the backup globally or
replaces the saved primary variant. Legacy `preferred_account=backup` is ignored.
After one continuous hour on a backup source, TV validates an available primary
source for 60 seconds with a separate low-priority decoded-video/audio stream.
It checks advancing playback, sustained black video and stalls. Validation only
runs when the primary login is free, and never preempts viewers or recordings.
Zapping/home/recovery cancels the check; mobile playback can reclaim the tested login immediately. Actual viewing/recording takes priority
over its disposable feed. TV switches only after validation passes. An unsuccessful
check leaves backup untouched and schedules another check one hour later; a busy
account is rechecked without opening a stream after one minute. Normal source
cooldowns, account health and blocklists apply to primary candidates. Switching
back still requires a brief player reconnect and cannot guarantee future provider
availability.

The admin Backupaccount panel shows persistent per-login TV quality totals for
7/14/30/90 days via authenticated `/api/account-quality`. A separate local
`account-quality.sqlite` imports diagnostics incrementally, preserves offsets
across date rotation and retains totals beyond raw-log retention. It counts TV
watch time, sampled buffering/black-screen duration, detected recovery faults,
outgoing failovers and startup time, with faults normalized per watching hour.
Generic player diagnostics are not counted as outages. No extra streams are
opened for collecting these statistics. Background return-to-primary checks are
not included in TV watch time. New TV samples include a non-secret login hash so
quality follows a login when its role changes. The first historical import can
only map old role-only logs to the currently configured logins, and old shared-feed
logs can be ambiguous. Sampled durations are estimates, not exact incident lengths.
Different channels, network paths, use times and unequal exposure can bias account
comparisons; the UI shows measured hours and avoids naming a winner automatically.

### Spoken-subtitle audio policy

All native TV playback starts with audio disabled (`aid=no`). Once the decoder
reports its tracks, it enables a normal track and excludes the provider's `gos`
spoken-subtitle marker and explicit spoken-subtitle titles. A spoken-only live
source is persistently blocked, removed from cached candidates, and retried using
another primary variant before backup. This applies to every favourite and both
viewing accounts, including automatic recovery. If no permissible source remains,
playback stops with an explanation. An existing pinned recording is not cancelled;
its TV audio remains disabled until the user can choose another input. Old queued
track-rejection events cannot block a freshly zapped channel (generation check).

Mobile HLS explicitly excludes GOS input tracks. Live sources with only GOS tracks
are diagnosed before HLS starts, blocked, and retried without penalizing the whole
account. Normal tracks on mixed inputs remain available. GOS tracks also stay out
of VOD language choices. These policy rejections are logged separately from
technical stream faults, so they do not inflate account stability comparisons.

This policy recognizes supplied track metadata; it is not a voice classifier and
cannot identify synthetic speech already mixed into an otherwise unmarked normal
broadcast track. Known mislabeled sources can still be explicitly blocked.

### Ziggo Sport channel identity

Some provider entries reuse the EPG ID of another numbered Ziggo Sport channel.
Primary and backup matching therefore also check the channel number. Quality
markers (4K, UHD, RAW, including Unicode variants) do not count as channel numbers;
the unnumbered Ziggo Sport input matches Sport 1. Explicit conflicting numbers
cannot be merged into one favourite or selected as its fallback, even through an
old saved source or pin. Unknown automatic aliases are treated conservatively;
explicitly selected ambiguous canonical inputs remain usable.

The primary matcher reuses indexed candidates across the six legacy Ziggo EPG
IDs, then checks names; it does not scan the large channel catalog on each TV
refresh. Backup matching uses its indexed normalized name and country when EPG
metadata conflicts, including favourites whose original catalog row is missing.
A private snapshot precedes one-time metadata corrections on the mediacenter;
provider refreshes may restore bad raw metadata, but the number guard remains.
