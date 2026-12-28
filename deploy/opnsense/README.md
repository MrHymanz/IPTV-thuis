# YouTube rechtstreeks via WAN

Deze optionele CONNECT-relay geeft alleen de YouTube-speler een andere uitgang.
De mediacenterregel voor IPTV en de WAN-killswitch op OPNsense blijven behouden.
Een IP-lijst van YouTube alleen is onvoldoende voor alle dynamische videohosts.
De relay gebruikt OPNsense's gewone WAN-default-route en ontsleutelt geen TLS.

Installeer op OPNsense met Python 3:

- `youtube_wan_proxy.py` als `/conf/iptv-youtube-wan-proxy.py`, eigenaar root, mode 0644.
- `iptv_youtube_wan` als `/usr/local/etc/rc.d/iptv_youtube_wan`, eigenaar root, mode 0755.
- `95-iptv-youtube-wan` als `/usr/local/etc/rc.syshook.d/start/95-iptv-youtube-wan`, eigenaar root, mode 0755.
- Een root-beheerd bestand `/conf/iptv-youtube-wan.conf` met de eigen LAN- en clientadressen:

```sh
iptv_youtube_wan_enable="YES"
iptv_youtube_wan_listen="192.168.1.1"
iptv_youtube_wan_client="192.168.11.10"
```

Start met `service iptv_youtube_wan start`. De supervisor herstart de relay bij
uitval; het netwerkproces draait als `nobody`. Alleen de opgegeven client mag
verbinden en alleen met HTTPS-poort 443 op de toegestane YouTube/Google-domeinen.
DNS-antwoorden naar private adressen worden geweigerd. Requests, tokens en
getekende media-adressen worden niet gelogd. Publiceer poort 3129 niet via WAN.

Stel op uitsluitend de betrokken IPTV-installatie de database-instelling
`youtube_proxy` in op `http://192.168.1.1:3129`. De tv-app geeft deze optie alleen
bij YouTube door aan mpv. De bestaande yt-dlp-plugin geeft dezelfde proxy door
aan de lokale verificatiedienst. Iedere andere videoload wist de proxy-optie.
Zonder deze instelling blijft de normale netwerkroute gelden, ook op andere
machines die het project draaien.

Controleer na een firewall-upgrade of de extra rc-service nog aanwezig is.
Stoppen kan met `service iptv_youtube_wan stop`; verwijder daarna de lokale
`youtube_proxy`-instelling om de normale YouTube-route terug te krijgen.
