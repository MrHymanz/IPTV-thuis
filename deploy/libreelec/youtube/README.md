# YouTube-ontvanger

`receiver.mjs` koppelt de YouTube-app op iPhone/Android via DIAL en de YouTube Lounge-service aan de native Tk/mpv-app. De Node-ontvanger stuurt uitsluitend gevalideerde opdrachten over stdin/stdout naar Python. De speler blijft eigendom van de tv-app; de Node-ontvanger heeft geen toegang tot IPTV-inloggegevens. Afspelen gebruikt mpv en yt-dlp, maximaal 1080p.

De LibreELEC-Dockerfile installeert dit automatisch en gebruikt yt-dlp 2026.12.12 voor het openen van videostreams. Oudere versies kunnen na wijzigingen bij YouTube geen bruikbaar afspeelformaat meer selecteren. De image bevat daarnaast `bgutil-ytdlp-pot-provider` 2.0.2 voor de door YouTube gevraagde afspeelverificatie. De ontvanger start de bijbehorende lokale dienst op `127.0.0.1:4416` en stopt die bij afsluiten; tokens verschijnen niet in app-logs. yt-dlp gebruikt de standaardclientselectie met `--check-formats`, zodat metadata van een onbereikbare mediastream niet als een bruikbare afspeelbron wordt beschouwd. Het vastzetten op `mweb` kan alleen een 360p-bron opleveren, ook wanneer YouTube hogere resoluties heeft.

Voor een bestaande Debian/Ubuntu X11-installatie:

1. Installeer Node.js 22, npm, mpv, FFmpeg en een actuele yt-dlp inclusief de standaardextra’s en JavaScript-ondersteuning. Zorg dat `node` en `yt-dlp` beschikbaar zijn in het PATH van de tv-app. Configureer yt-dlp met `--js-runtimes node`, `--extractor-args youtube:player_client=default` en `--check-formats`. Installeer ook de [tokenprovider en bijbehorende plugin](https://github.com/Brainicism/bgutil-ytdlp-pot-provider) en laat de provider uitsluitend op localhost luisteren.
2. Voer in deze map `npm ci --omit=dev --ignore-scripts` uit.
3. Start de tv-app met `IPTV_YOUTUBE_CAST=1` en `IPTV_CAST_SCRIPT=/absoluut/pad/naar/deze/map/receiver.mjs` in de omgeving.

De ontvanger luistert op TCP 8008 en adverteert met SSDP op UDP 1900. Alleen een native tv-instantie start de ontvanger; `--admin-only` doet dit niet. De ontvanger slaat zijn identiteit op in `youtube-cast` onder de gegevensmap van de app. Die identiteit en eventuele koppeling horen niet in Git of een publiek bronarchief.

Selecteer **IPTV thuis** via de castknop van YouTube. Een code aanvragen kan met **Menu → YouTube cast**. Voer die in via de YouTube-instellingen op de telefoon. Stoppen met Terug beëindigt alleen de videoweergave; bestaande IPTV-opnames blijven behouden.

Als YouTube de VPN-uitgang weigert, kan uitsluitend de YouTube-speler een lokale WAN-proxy gebruiken. Zie [de OPNsense-inrichting](../../opnsense/README.md). De per-installatie opgeslagen instelling `youtube_proxy` wordt bij een YouTube-load doorgegeven aan mpv, yt-dlp en de bestaande lokale verificatiedienst. Iedere volgende IPTV-, VOD- of opnameload wist de proxy-optie. Zonder instelling verandert de route niet. De castbesturing en ontdekking blijven via de bestaande ontvanger werken.

Bij mpv 0.35 wordt `http-proxy` niet automatisch aan de extractor doorgegeven: de speler zet daarom ook `ytdl-raw-options.proxy`. De integratieproef start de echte mpv-hook met een lokale nep-extractor en controleert de argumenten, zonder externe video of audio op te halen.

Het menu toont de werkelijk ontvangen beeldafmetingen. `Automatisch (tot 1080p)` is de kwaliteitsvoorkeur, geen garantie over de beschikbare bron. Bij pijltjesbediening volgt de aanwijzer de geselecteerde menuactie, zodat een afstandsbediening die OK als linkermuisklik verstuurt ook kan bevestigen. Zodra je een echte muis beweegt, blijft de gewone muisbediening gelden.

Het menu **Ondertiteling** schakelt CC direct aan of uit en bewaart de voorkeur. De extractor vraagt gewone CC en automatische captions op voor Nederlands, Engels en de oorspronkelijke automatische taal, zonder livechat of alle vertaalvarianten toe te voegen. De native mpv-integratieproef gebruikt een lokale nep-extractor, een gegenereerde stille video en zelfgeschreven VTT-tekst; hij controleert de opties, het geladen spoor en aan/uit zonder externe media op te halen. Bij een volgende IPTV-, VOD- of opnameload worden de YouTube-extractoropties gewist en wordt de normale ondertitelweergave hersteld.

De versie en transitive afhankelijkheden staan in `package-lock.json`. `yt-cast-receiver` heeft een MIT-licentie; de gebruikte `@patrickkfkan/peer-dial` is vrij voor niet-commercieel gebruik. Raadpleeg voor commercieel gebruik de [upstream licentievoorwaarden](https://github.com/patrickkfkan/yt-cast-receiver#license). Dit project levert geen algemene Chromecast- of AirPlay-implementatie.
