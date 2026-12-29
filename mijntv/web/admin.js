'use strict';
const $ = id => document.getElementById(id);
let offset = 0, total = 0, favorites = [], busy = false, searchVersion = 0, livePreferred = 'primary';
function message(text, error = false) { $('message').textContent = text; $('message').className = error ? 'error' : ''; $('message').hidden = false; }
async function api(path, body) {
  const file = body instanceof File;
  const response = await fetch(path, body === undefined ? {} : {method:'POST', headers:{'Content-Type':file ? 'application/octet-stream' : 'application/json', 'X-MijnTV':'1'}, body:file ? body : JSON.stringify(body)});
  if(response.status===401){location.assign('/auth/login?next='+encodeURIComponent(location.pathname+location.search+location.hash));throw new Error('Log opnieuw in.');}
  const result = await response.json(); if (!response.ok) throw new Error(result.error || 'Aanvraag mislukt.'); return result;
}
function button(label, action, secondary = true) { const b = document.createElement('button'); b.textContent = label; if (secondary) b.className = 'secondary'; b.onclick = action; return b; }
function title(name, subtitle) { const wrap = document.createElement('div'); wrap.className = 'row-title'; const strong = document.createElement('strong'); strong.textContent = name; const small = document.createElement('small'); small.textContent = subtitle; wrap.append(strong, small); return wrap; }
async function mutate(path, body, success) {
  if (busy) return; busy = true; message(path.startsWith('/api/import') || path === '/api/refresh' ? 'Zenderlijst ophalen en verwerken… Bij een grote lijst kan dit enkele minuten duren.' : 'Bezig…');
  try { const result = await api(path, body); if (result.imported) offset = 0; message(result.imported ? `${result.imported.toLocaleString('nl-NL')} zenders geïmporteerd.` : (typeof success === 'function' ? success(result) : success)); await load(); }
  catch (error) { if (path === '/api/favorites/order') renderFavorites(); message(error.message, true); } finally { busy = false; }
}
async function search() {
  const version = ++searchVersion;
  const params = new URLSearchParams({q:$('query').value, group:$('group').value, offset});
  const result = await api('/api/channels?' + params); if (version !== searchVersion) return;
  total = result.total; $('catalog').replaceChildren(); $('results-count').textContent = `${total.toLocaleString('nl-NL')} zenders gevonden`;
  const selected = new Set(favorites.map(f => f.id));
  for (const channel of result.items) {
    const row = document.createElement('div'); row.className = 'row'; const b = button(selected.has(channel.id) ? '✓ Toegevoegd' : '+ Toevoegen', () => mutate('/api/favorites/add', {id:channel.id}, 'Zender toegevoegd.'), false); b.disabled = selected.has(channel.id);
    row.append(title(channel.name, channel.group_name || 'Geen groep'), b); $('catalog').append(row);
  }
  $('prev').disabled = offset === 0; $('next').disabled = offset + 100 >= total;
  $('catalog-page').textContent = total ? `${offset + 1}–${Math.min(offset + 100, total)}` : 'Geen resultaten';
}
function renderFavorites() {
  const scrollTop = $('favorites').scrollTop;
  $('favorites').replaceChildren();
  if (!favorites.length) { const p = document.createElement('p'); p.textContent = 'Nog geen favorieten. Zoek links een zender en klik op Toevoegen.'; $('favorites').append(p); }
  favorites.forEach((f, i) => {
    const row = document.createElement('div'); row.className = 'row favorite-row'; row.dataset.id = f.id; row.dataset.label = f.label;
    const actions = document.createElement('div'); actions.className = 'actions';
    const handle = button('⠿', () => {}); handle.className = 'drag-handle';
    handle.setAttribute('aria-label', f.label + ' verslepen'); handle.title = 'Sleep om de volgorde te wijzigen';
    handle.addEventListener('pointerdown', e => startFavoriteDrag(e, row, handle));
    const logo = document.createElement('span'); logo.className = 'favorite-logo';
    logo.textContent = f.label.replace(/^(NL\||PRIME\|)\s*/i, '').slice(0, 2).toUpperCase();
    if (f.logo) {
      const image = document.createElement('img'); image.src = f.logo; image.alt = ''; image.loading = 'lazy'; image.draggable = false;
      image.onload = () => { logo.replaceChildren(image); logo.classList.add('has-image'); };
      image.onerror = () => image.remove();
      // Lazy loading starts only once the image is in the document.
      logo.append(image);
    }
    const move = delta => { const ids = favorites.map(x => x.id); [ids[i],ids[i+delta]] = [ids[i+delta],ids[i]]; mutate('/api/favorites/order', {ids}, 'Volgorde opgeslagen.'); };
    const up = button('↑', () => move(-1)); up.setAttribute('aria-label', f.label + ' omhoog'); up.disabled = i === 0;
    const down = button('↓', () => move(1)); down.setAttribute('aria-label', f.label + ' omlaag'); down.disabled = i === favorites.length - 1;
    const rename = button('Naam', () => { const label = prompt('Naam op de televisie:', f.label); if (label !== null) mutate('/api/favorites/rename', {id:f.id, label}, 'Naam opgeslagen.'); });
    const remove = button('Verwijder', () => { if (confirm(`${f.label} uit de favorieten verwijderen?`)) mutate('/api/favorites/remove', {id:f.id}, 'Favoriet verwijderd.'); });
    actions.append(up, down, rename, remove); row.append(handle, logo, title(`${i+1}. ${f.label}`, f.available ? ((f.name || 'Eigen stream') + (f.source_count > 1 ? ` · ${f.source_count} bronnen, automatisch omschakelen` : '')) : '⚠ Niet meer aanwezig in de M3U — voeg de juiste versie opnieuw toe'), actions); $('favorites').append(row);
  });
  $('favorites').scrollTop = scrollTop;
}
function startFavoriteDrag(event, row, handle) {
  if (busy || !event.isPrimary || event.button !== 0) return;
  event.preventDefault(); busy = true;
  const list = $('favorites'), original = Array.from(list.children, r => r.dataset.id);
  const startY = event.clientY, pointer = event.pointerId;
  let y = startY, moved = false, frame;
  // Capture on the stationary list. Capturing the handle loses the pointer
  // when insertBefore moves its row, which cancels a held drag in browsers.
  list.setPointerCapture(pointer);
  function position() {
    if (!moved) return;
    const bounds = list.getBoundingClientRect();
    const insideY = Math.max(bounds.top, Math.min(bounds.bottom, y));
    const target = Array.from(list.children).find(r => r !== row && insideY < r.getBoundingClientRect().top + r.getBoundingClientRect().height / 2);
    if (row.nextElementSibling !== (target || null)) list.insertBefore(row, target || null);
    Array.from(list.children).forEach((r, i) => { r.querySelector('.row-title strong').textContent = `${i + 1}. ${r.dataset.label}`; });
  }
  function scroll() {
    if (moved) {
      const edge = 90;
      const bounds = list.getBoundingClientRect(), top = Math.max(0, bounds.top), bottom = Math.min(window.innerHeight, bounds.bottom);
      const delta = y < top + edge ? -Math.min(18, (top + edge - y) / 4) : y > bottom - edge ? Math.min(18, (y - bottom + edge) / 4) : 0;
      if (delta) {
        const previous = list.scrollTop;
        list.scrollTop += delta;
        if (previous === list.scrollTop && (y < edge || y > window.innerHeight - edge)) window.scrollBy(0, delta);
        position();
      }
    }
    frame = requestAnimationFrame(scroll);
  }
  function move(e) {
    if (e.pointerId !== pointer) return;
    y = e.clientY;
    if (!moved && Math.abs(y - startY) >= 6) { moved = true; row.classList.add('dragging'); }
    position();
  }
  function finish(e, cancel = false) {
    if (e && e.pointerId !== undefined && e.pointerId !== pointer) return;
    cancelAnimationFrame(frame); busy = false; row.classList.remove('dragging');
    list.removeEventListener('pointermove', move); list.removeEventListener('pointerup', up);
    list.removeEventListener('pointercancel', abort); list.removeEventListener('lostpointercapture', abort);
    document.removeEventListener('keydown', escape);
    if (list.hasPointerCapture(pointer)) list.releasePointerCapture(pointer);
    const ids = Array.from(list.children, r => r.dataset.id);
    if (cancel) { renderFavorites(); return; }
    if (ids.some((id, i) => id !== original[i])) mutate('/api/favorites/order', {ids}, 'Volgorde opgeslagen.');
  }
  const up = e => finish(e);
  const abort = e => finish(e, true);
  const escape = e => { if (e.key === 'Escape') { e.preventDefault(); finish(null, true); } };
  list.addEventListener('pointermove', move); list.addEventListener('pointerup', up);
  list.addEventListener('pointercancel', abort); list.addEventListener('lostpointercapture', abort);
  document.addEventListener('keydown', escape); frame = requestAnimationFrame(scroll);
}
async function load() {
  await loadDisplay();
  await loadKodi();
  await loadBackup();
  await loadEndpoints();
  await loadRecordings();
  const [status, list, groups] = await Promise.all([api('/api/status'), api('/api/favorites'), api('/api/groups')]);
  favorites = list; $('stats').textContent = `${status.channels.toLocaleString('nl-NL')} zenders · ${status.favorites} favorieten · versie ${(status.revision || 'local').slice(0, 8)}`; $('refresh').disabled = !status.has_source;
  $('epg-refresh').disabled = !status.has_epg_source;
  $('epg-status').textContent = status.epg_updated_at ? `EPG bijgewerkt: ${new Date(status.epg_updated_at*1000).toLocaleString('nl-NL')}. Automatisch elke 4 uur.` : 'EPG wordt bij een Xtream-login automatisch opgehaald en elke 4 uur vernieuwd.';
  const selected = $('group').value; $('group').replaceChildren(new Option('Alle groepen', '')); groups.forEach(g => $('group').add(new Option(g || 'Zonder groep', g))); $('group').value = selected;
  const guideSelected = $('guide-channel').value;
  $('guide-channel').replaceChildren(...favorites.map(f => new Option(f.label, f.id)));
  if (favorites.some(f => f.id === guideSelected)) $('guide-channel').value = guideSelected;
  $('record-now').disabled = !favorites.length; $('guide-load').disabled = !favorites.length;
  renderFavorites(); await search();
}
$('file-form').onsubmit = async e => { e.preventDefault(); const file = $('file').files[0]; if (!file || busy) return; if (file.size > 512*1024*1024) { message('Het bestand is groter dan 512 MB.', true); return; } await mutate('/api/import/file', file, 'Lijst geïmporteerd.'); $('file-form').reset(); };
$('url-form').onsubmit = async e => { e.preventDefault(); const url = $('source').value.trim(); $('source').value = ''; await mutate('/api/import', {url}, 'Lijst geïmporteerd.'); };
$('xtream-form').onsubmit = async e => {
  e.preventDefault();
  if (busy) return;
  const body = {server:$('xtream-server').value.trim(), username:$('xtream-user').value, password:$('xtream-password').value};
  $('xtream-password').value = '';
  await mutate('/api/import/xtream', body, 'Zenders opgehaald.');
};
$('epg-refresh').onclick = () => mutate('/api/epg/refresh', {}, 'Programmagids vernieuwd.');
$('refresh').onclick = () => mutate('/api/refresh', {}, 'Lijst vernieuwd.');
$('manual-form').onsubmit = async e => { e.preventDefault(); const body = {label:$('manual-name').value, url:$('manual-url').value}; $('manual-url').value = ''; await mutate('/api/favorites/manual', body, 'Eigen zender toegevoegd.'); };
$('search-form').onsubmit = e => { e.preventDefault(); offset = 0; search().catch(e => message(e.message,true)); };
$('prev').onclick = () => { offset = Math.max(0,offset-100); search().catch(e => message(e.message,true)); };
$('next').onclick = () => { offset += 100; search().catch(e => message(e.message,true)); };
load().catch(e => message(e.message, true));

async function loadAudio() {
  const audio = await api('/api/audio');
  const select = $('audio-device');
  select.replaceChildren(...audio.devices.map(device => {
    const option = document.createElement('option');
    option.value = device.id;
    option.textContent = device.label;
    option.disabled = !device.available;
    return option;
  }));
  select.value = audio.selected;
  $('audio-status').textContent = audio.devices.some(d => d.id === audio.selected && !d.available) ? 'De opgeslagen uitgang is niet aangesloten. Kies een beschikbare uitgang.' : 'Geldt voor live-tv, films, series en opnames op deze pc. Beeld en opnames blijven doorlopen bij het wisselen.';
}
$('audio-refresh').onclick = () => loadAudio().catch(error => message(error.message, true));
$('audio-form').onsubmit = event => {
  event.preventDefault();
  mutate('/api/audio', {device:$('audio-device').value}, result => result.native ? 'Geluidsuitgang opgeslagen en toegepast op de tv-speler.' : 'Geluidsuitgang opgeslagen voor de tv-app op deze pc.');
};

async function loadDisplay() {
  const display = await api('/api/display');
  $('display-resolution').value = display.resolution;
  for (const option of $('display-resolution').options) option.disabled = !display.available.includes(option.value);
  const refresh = $('display-refresh-rate');
  function updateRates() {
    const rates = display.available_rates[$('display-resolution').value] || ['auto'];
    for (const option of refresh.options) option.disabled = !rates.includes(option.value);
    if (!rates.includes(refresh.value)) refresh.value = 'auto';
  }
  refresh.value = display.refresh_rate;
  $('display-resolution').onchange = updateRates;
  updateRates();
  $('display-margin').value = display.margin;
  $('overscan-x').value = display.overscan_x;
  $('overscan-y').value = display.overscan_y;
  $('display-decoder').value = display.decoder;
  $('display-show-fps').checked = display.show_fps;
  $('display-status').textContent = display.error || (display.native ? `Actief tv-signaal: ${display.current || 'onbekend'}${display.current_rate ? ' bij ' + display.current_rate + ' Hz' : ''}.` : 'Deze instantie draait alleen webbeheer. De instelling geldt voor de zelfstandige tv-app die dezelfde gegevensmap gebruikt; de browserresolutie blijft door je scherm bepaald.');
  await loadAudio();
}
$('display-form').onsubmit = event => {
  event.preventDefault();
  mutate('/api/display', {resolution:$('display-resolution').value, margin:Number($('display-margin').value), decoder:$('display-decoder').value, show_fps:$('display-show-fps').checked, refresh_rate:$('display-refresh-rate').value}, result => result.native ? 'Beeldinstellingen opgeslagen. Het tv-scherm wordt opnieuw geopend.' : 'Voorkeur opgeslagen op deze beheerserver. Deze server bestuurt geen tv-scherm. Open de beheerpagina op de mediacenter-pc om het tv-beeld aan te passen.');
};

function recordingTime(timestamp) { return new Date(timestamp*1000).toLocaleString('nl-NL', {day:'2-digit', month:'2-digit', hour:'2-digit', minute:'2-digit'}); }
async function loadRecordings() {
  const [storage, items, input] = await Promise.all([api('/api/storage'), api('/api/recordings'), api('/api/recording-input')]);
  $('recording-input-status').textContent = input.configured ? `Apart opnameaccount ingesteld · ${input.matched} van ${input.total} favorieten gekoppeld · ${input.channels} zenderbronnen beschikbaar. ${input.error || ''}` : 'Geen tweede account: kijken en opnemen delen dezelfde zender.';
  $('recording-input-matches').replaceChildren();
  if (input.configured) for (const item of input.matches) {
    const row = document.createElement('div'); row.className = 'row';
    row.append(title(item.label, item.matched ? item.source : 'Geen zekere match in het opnameaccount.'));
    $('recording-input-matches').append(row);
  }
  if (document.activeElement !== $('recording-directory')) $('recording-directory').value = storage.directory;
  $('storage-status').textContent = storage.available ? `${(storage.free/1e9).toFixed(1)} GB vrij van ${(storage.total/1e9).toFixed(1)} GB. Deze vrije ruimte wordt ook op het tv-hoofdscherm getoond.` : storage.error;
  if (!storage.recorder_available) $('storage-status').textContent += ' FFmpeg is nog niet geïnstalleerd.';
  $('recordings').replaceChildren();
  if (!items.length) $('recordings').textContent = 'Nog geen opnames gepland.';
  for (const item of items) {
    const row = document.createElement('div'); row.className = 'row';
    const actions = document.createElement('div'); actions.className = 'actions';
    if (['failed','interrupted'].includes(item.state) && item.end > Date.now()/1000) actions.append(button('Opname hervatten', () => mutate('/api/recordings/resume', {id:item.id}, 'Opname wordt hervat in een nieuw deel.')));
    if (['queued','recording'].includes(item.state)) actions.append(button(item.state === 'recording' ? 'Opname stoppen' : 'Annuleren', () => mutate('/api/recordings/cancel', {id:item.id}, 'Opname gestopt of geannuleerd.')));
    else actions.append(button('Verwijderen', () => { if (confirm(`Opname “${item.title}” definitief verwijderen?`)) mutate('/api/recordings/delete', {id:item.id}, 'Opname verwijderd.'); }));
    if (item.playable && item.state !== 'recording') { const link = document.createElement('a'); link.href = '/api/recordings/file/' + item.id; link.textContent = 'Downloaden'; actions.append(link); }
    row.append(title(item.title, `${item.channel} · ${recordingTime(item.start)}–${recordingTime(item.end)} · ${item.status}${item.bytes ? ' · ' + (item.bytes/1e9).toFixed(2) + ' GB' : ''}${item.error ? ' · ' + item.error : ''}`), actions);
    $('recordings').append(row);
  }
}
$('storage-form').onsubmit = event => { event.preventDefault(); mutate('/api/storage', {directory:$('recording-directory').value.trim()}, 'Opslaglocatie opgeslagen.'); };
$('record-now').onclick = () => mutate('/api/recordings/schedule', {channel_id:$('guide-channel').value}, 'Opname ingepland; begint binnen enkele seconden.');
$('guide-load').onclick = async () => {
  try {
    const channel_id = $('guide-channel').value, guide = await api('/api/guide?' + new URLSearchParams({id:channel_id}));
    $('recording-guide').replaceChildren();
    if (!guide.programmes.length) $('recording-guide').textContent = 'Geen programmagids beschikbaar voor deze zender.';
    for (const item of guide.programmes) {
      const row = document.createElement('div'); row.className = 'row';
      row.append(title(item.title, `${guide.channel} · ${recordingTime(item.start)}–${recordingTime(item.end)}`), button('Opnemen', () => mutate('/api/recordings/schedule', {channel_id, start:item.start}, 'Opname ingepland.'), false));
      $('recording-guide').append(row);
    }
  } catch (error) { message(error.message, true); }
};
setInterval(() => { if (!busy) loadRecordings().catch(() => {}); }, 10000);

$('recording-input-form').onsubmit = async event => {
  event.preventDefault();
  const server=$('recording-input-server').value.trim(), url=$('recording-input-url').value.trim();
  if (!server && !url) { $('recording-input-status').textContent='Vul een M3U-adres of Xtream-inloggegevens in.'; return; }
  const data=server ? {server,username:$('recording-input-user').value,password:$('recording-input-password').value} : {url};
  await mutate('/api/recording-input', data, 'Opnameaccount verwerkt.');
  $('recording-input-url').value=''; $('recording-input-password').value='';
};
$('recording-input-refresh').onclick = () => mutate('/api/recording-input/refresh',{},'Opname-ingang ververst.');
$('recording-input-remove').onclick = () => { if (confirm('Tweede opnameaccount verwijderen? Tijdens opnames kun je dan alleen de opgenomen zender bekijken.')) mutate('/api/recording-input',{url:''},'Opnameaccount verwijderd.'); };

// Remember the current section without storing account details.
const adminPanels = [...document.querySelectorAll('.admin-panel')];
try {
  const lastPanel = localStorage.getItem('iptv-admin-panel');
  const panel = adminPanels.find(item => item.id === lastPanel);
  if (panel) panel.open = true;
} catch (_) { /* Settings remain usable when browser storage is disabled. */ }
for (const panel of adminPanels) panel.addEventListener('toggle', () => {
  if (panel.open) for (const other of adminPanels) { if (other !== panel) other.open = false; }
  try {
    const current = adminPanels.find(item => item.open);
    if (current) localStorage.setItem('iptv-admin-panel', current.id);
    else localStorage.removeItem('iptv-admin-panel');
  } catch (_) {}
});

let overscanTimer, overscanQueue = Promise.resolve();
function scheduleOverscan() {
  clearTimeout(overscanTimer);
  if (!$('overscan-form').reportValidity()) return;
  overscanTimer = setTimeout(() => {
    const body = {overscan_x:Number($('overscan-x').value), overscan_y:Number($('overscan-y').value)};
    overscanQueue = overscanQueue.then(async () => {
      try {
        await api('/api/display/overscan', body);
        $('overscan-status').textContent = `Opgeslagen: horizontaal ${body.overscan_x} px, verticaal ${body.overscan_y} px per rand. Live toegepast door de tv-app die dezelfde gegevensmap gebruikt.`;
      } catch (error) { $('overscan-status').textContent = error.message; }
    });
  }, 150);
}
for (const id of ['overscan-x', 'overscan-y']) $(id).addEventListener('input', scheduleOverscan);
$('overscan-form').onsubmit = event => { event.preventDefault(); scheduleOverscan(); };
$('overscan-reset').onclick = () => { $('overscan-x').value = 0; $('overscan-y').value = 0; scheduleOverscan(); };

async function loadBackup() {
  const backup = await api('/api/backup-account');
  livePreferred=backup.preferred||'primary';
  $('live-preferred-account').value=livePreferred;
  $('live-preferred-account').querySelector('[value=backup]').disabled=!backup.configured||backup.health?.blocked;
  $('backup-status').textContent = backup.configured
    ? `Backupaccount ingesteld · ${backup.matched} van ${backup.total} favorieten gematcht · live-tv-voorkeur: ${backup.preferred === 'backup' ? 'backupaccount' : 'oorspronkelijk account'}. ${backup.health?.blocked?'Niet bruikbaar: account is verlopen of geblokkeerd; wordt automatisch overgeslagen.':backup.error || ''}`
    : 'Nog geen backupaccount ingesteld. Je huidige account en favorieten blijven behouden.';
  $('backup-refresh').disabled = !backup.configured;
  $('backup-remove').disabled = !backup.configured;
  $('backup-matches').replaceChildren();
  if (backup.configured) for (const item of backup.matches) {
    const row = document.createElement('div'); row.className = 'row';
    row.append(title(item.label, item.matched
      ? `${item.source} · ${item.sources} bron(nen) · match op ${item.method === 'epg' ? 'EPG-identiteit' : 'zendernaam'}`
      : 'Geen zekere match: deze favoriet blijft het oorspronkelijke account gebruiken.'));
    $('backup-matches').append(row);
  }
}
$('live-preferred-form').onsubmit=event=>{event.preventDefault();mutate('/api/backup-account/preference',{account:$('live-preferred-account').value},'Voorkeur voor live-tv opgeslagen.');};
$('backup-form').onsubmit = async event => {
  event.preventDefault();
  await mutate('/api/backup-account', {server:$('backup-server').value.trim(),
    username:$('backup-user').value, password:$('backup-password').value}, 'Backupaccount opgeslagen en favorieten gematcht.');
  $('backup-password').value = '';
};
$('backup-url-form').onsubmit = async event => {
  event.preventDefault();
  const url = $('backup-url').value.trim(); $('backup-url').value = '';
  await mutate('/api/backup-account', {url}, 'Backupaccount opgeslagen en favorieten gematcht.');
};
$('backup-refresh').onclick = () => mutate('/api/backup-account/refresh', {}, 'Backuplijst vernieuwd en favorieten opnieuw gematcht.');
$('backup-remove').onclick = () => {
  if (confirm('Backupaccount verwijderen? Je oorspronkelijke account en favorieten blijven behouden.'))
    mutate('/api/backup-account', {url:''}, 'Backupaccount verwijderd.');
};

let mobileLibraryBusy=false,mobileLibraryBackupAvailable=false;
async function loadMobileLibrary() {
  if(mobileLibraryBusy)return;mobileLibraryBusy=true;$('mobile-library-status').textContent='Categorieën ophalen…';
  try{const result=await api('/api/mobile-library?refresh=1');
    mobileLibraryBackupAvailable=!!result.backup?.available;
    for(const kind of ['movie','series']){
      const groups=[];
      for(const [account,name,categories] of [['primary','Hoofdaccount',result.kinds[kind].categories],['backup','Backup',result.backup?.kinds?.[kind]?.categories||[]]]){
        const group=document.createElement('fieldset'),legend=document.createElement('legend');legend.textContent=name;group.append(legend);const rows=document.createElement('div');rows.className='library-account-rows';group.append(rows);
        for(const item of categories){const label=document.createElement('label');label.className='library-group';label.dataset.name=(name+' '+item.name).toLocaleLowerCase('nl-NL');const input=document.createElement('input');input.type='checkbox';input.value=item.id;input.dataset.account=account;input.checked=item.enabled;label.append(input,document.createTextNode(item.name));rows.append(label);}
        if(account==='backup'&&!mobileLibraryBackupAvailable){const note=document.createElement('p');note.textContent=result.backup?.notice||'Geen backupaccount ingesteld.';group.append(note);}
        groups.push(group);
      }
      $('mobile-library-'+kind).replaceChildren(...groups);
    }
    $('mobile-library-form').hidden=false;$('mobile-library-status').textContent='Selecteer het aanbod voor mobiel en Ontdekken op tv. '+result.imdb_count+' IMDb-titels opgeslagen.';
  }catch(error){$('mobile-library-status').textContent=error.message;}finally{mobileLibraryBusy=false;}
}
$('mobile-library-load').onclick=loadMobileLibrary;
$('panel-mobile-library').addEventListener('toggle',()=>{if($('panel-mobile-library').open&&$('mobile-library-form').hidden)loadMobileLibrary();});
for(const kind of ['movie','series'])$('mobile-library-'+kind+'-search').oninput=()=>{const q=$('mobile-library-'+kind+'-search').value.toLocaleLowerCase('nl-NL');$('mobile-library-'+kind).querySelectorAll('label').forEach(row=>row.hidden=!row.dataset.name.includes(q));};
document.querySelectorAll('[data-library-select]').forEach(b=>b.onclick=()=>{const [kind,mode]=b.dataset.librarySelect.split(':');$('mobile-library-'+kind).querySelectorAll('input').forEach(input=>input.checked=mode==='all');});
$('mobile-library-form').onsubmit=async event=>{event.preventDefault();const selection={};if(mobileLibraryBackupAvailable)selection.backup={};for(const kind of ['movie','series']){const checked=[...$('mobile-library-'+kind).querySelectorAll('input:checked')];selection[kind]=checked.filter(i=>i.dataset.account==='primary').map(i=>i.value);if(mobileLibraryBackupAvailable)selection.backup[kind]=checked.filter(i=>i.dataset.account==='backup').map(i=>i.value);}try{await api('/api/mobile-library',{selection});$('mobile-library-status').textContent='Opgeslagen. De geselecteerde categorieën worden op de achtergrond verzameld.';}catch(error){$('mobile-library-status').textContent=error.message;}};
$('imdb-import-form').onsubmit=async event=>{event.preventDefault();try{const entries=JSON.parse($('imdb-import').value);const result=await api('/api/mobile-library/imdb',{entries});message(result.count+' IMDb-titels geïmporteerd.');}catch(error){message(error.message,true);}};

async function tmdbStatus(){try{const result=await api('/api/artwork-settings');$('tmdb-status').textContent=result.configured?'TMDB-aanvulling staat aan.'+(result.error?' '+result.error:''):'TMDB-aanvulling staat uit. Providerafbeeldingen blijven beschikbaar.';}catch(error){$('tmdb-status').textContent=error.message;}}
$('tmdb-form').onsubmit=async event=>{event.preventDefault();const key=$('tmdb-key').value;$('tmdb-key').value='';try{await api('/api/artwork-settings',{key});await tmdbStatus();}catch(error){$('tmdb-status').textContent=error.message;}};
$('tmdb-test').onclick=async()=>{try{$('tmdb-status').textContent='Verbinding testen…';await api('/api/artwork-settings/test',{});$('tmdb-status').textContent='TMDB is bereikbaar en de sleutel werkt.';}catch(error){$('tmdb-status').textContent=error.message;}};
$('tmdb-disable').onclick=async()=>{try{await api('/api/artwork-settings',{key:''});await tmdbStatus();}catch(error){$('tmdb-status').textContent=error.message;}};
tmdbStatus();

async function imageCacheStatus(){try{const result=await api('/api/image-cache');$('image-cache-limit').value=result.limit_gb;$('image-cache-status').textContent=result.indexing?'Cachegebruik wordt berekend…':(result.bytes/1e9).toFixed(2)+' GB gebruikt van '+result.limit_gb+' GB · '+result.files+' afbeeldingen.';}catch(error){$('image-cache-status').textContent=error.message;}}
$('image-cache-panel').addEventListener('toggle',()=>{if($('image-cache-panel').open)imageCacheStatus();});
$('image-cache-form').onsubmit=async event=>{event.preventDefault();try{await api('/api/image-cache',{limit_gb:Number($('image-cache-limit').value)});await imageCacheStatus();$('image-cache-status').textContent+=' Opgeslagen. Opruimen gebeurt op de achtergrond.';}catch(error){$('image-cache-status').textContent=error.message;}};

async function loadAccountQuality() {
  $('quality-status').textContent='Metingen ophalen…';
  try {
    const result=await api('/api/account-quality?days='+$('quality-days').value);
    const table=document.createElement('table');
    const header=table.createTHead().insertRow();
    for(const text of ['Account','Kijktijd','Herstelacties','Herstel/uur','Bufferen','Zwart beeld','Naar ander account','Gem. opstart']){const th=document.createElement('th');th.textContent=text;header.append(th);}
    const number=value=>value===null?'—':Number(value).toLocaleString('nl-NL',{maximumFractionDigits:2});
    const body=table.createTBody();
    for(const account of result.accounts){
      const label=(account.account==='primary'?'Oorspronkelijk account':account.account==='backup'?'Extra account':'Eerder account')+(account.account===livePreferred?' · live-tv-voorkeur':'');
      const values=[label+' · '+(account.server||account.identity),number(account.hours)+' uur',number(account.faults),number(account.faults_per_hour),number(account.buffer_seconds/60)+' min ('+number(account.buffer_percent)+'%)',number(account.black_seconds/60)+' min',number(account.switches),account.average_startup_seconds===null?'—':number(account.average_startup_seconds)+' sec'];
      const row=body.insertRow();for(const value of values){const td=row.insertCell();td.textContent=value;}
    }
    $('account-quality').replaceChildren(table);
    $('quality-status').textContent=(result.accounts.length||(result.sources||[]).length)?'Periode vanaf '+result.since+'. '+(result.updated?'Bijgewerkt: '+new Date(result.updated).toLocaleString('nl-NL')+'. ':'')+(result.import_error?'De laatste logimport is mislukt; bestaande metingen blijven zichtbaar.':'Automatisch ongeveer elke minuut bijgewerkt.'):'Nog geen metingen beschikbaar. De eerste logimport kan even duren.';
    $('quality-note').textContent=result.note;
    const sources=document.createElement('table');
    const sourceHead=sources.createTHead().insertRow();
    for(const text of ['Zender','Bron','Account','Kijktijd','Bufferen','Tekorten','Omschakelingen']){const th=document.createElement('th');th.textContent=text;sourceHead.append(th);}
    const sourceBody=sources.createTBody();
    for(const source of result.sources||[]){
      const row=sourceBody.insertRow();
      for(const value of [source.channel,source.source+' · '+source.group,source.account==='primary'?'Hoofdaccount':source.account==='backup'?'Backupaccount':'Eerder account',number(source.watch_seconds/60)+' min',number(source.buffer_seconds)+' sec ('+number(source.buffer_percent)+'%)',number(source.underruns),number(source.switches)]){const td=row.insertCell();td.textContent=value;}
    }
    $('source-quality').replaceChildren(sources);

  }catch(error){$('quality-status').textContent=error.message;}
}
$('quality-refresh').onclick=loadAccountQuality;
$('quality-days').onchange=loadAccountQuality;
$('panel-backup').addEventListener('toggle',()=>{if($('panel-backup').open)loadAccountQuality();});
setInterval(()=>{if($('panel-backup').open&&!document.hidden)loadAccountQuality();},60000);

async function loadKodi() {
  const state = await api('/api/system/kodi');
  $('kodi-once').disabled = !state.available || state.pending;
  $('kodi-status').textContent = state.message;
}
$('kodi-once').onclick = async () => {
  if (!confirm('Deze pc nu eenmalig herstarten naar Kodi? Live-tv en mobiel kijken stoppen. Na de volgende herstart opent IPTV weer automatisch.')) return;
  $('kodi-once').disabled = true;
  try {
    const result = await api('/api/system/kodi', {});
    $('kodi-status').textContent = result.message;
    message(result.message);
  } catch (error) {
    message(error.message, true);
    await loadKodi().catch(() => {});
  }
};

let inspectedVod=null,sourceTimer=null,networkTimer=null;
$('vod-source-search').onsubmit=async event=>{
  event.preventDefault();clearTimeout(sourceTimer);
  try{
    const kind=$('vod-source-kind').value,result=await api('/api/search?q='+encodeURIComponent($('vod-source-query').value));
    const titles=result.groups[kind]||[];
    $('vod-source-titles').replaceChildren(...titles.map(item=>button(item.display_title||item.title,()=>inspectVod(kind,item.id))));
    $('vod-source-notice').textContent=titles.length?'Kies een titel om de versies te bekijken.':'Geen titel gevonden in het opgehaalde, vrijgegeven aanbod.';
  }catch(error){message(error.message,true);}
};
async function inspectVod(kind,id){
  inspectedVod={kind,id};clearTimeout(sourceTimer);
  try{
    const result=await api('/api/vod-sources?kind='+kind+'&id='+encodeURIComponent(id));
    if(inspectedVod?.kind!==kind||inspectedVod?.id!==id)return;
    $('vod-source-notice').textContent=result.notice+' '+(result.job.message||'');
    const stamp=value=>value?new Date(value*1000).toLocaleString('nl-NL'):'nog niet vastgelegd';
    $('vod-source-items').replaceChildren(...result.items.map(item=>{
      const row=document.createElement('div');row.className='row';
      const copy=title(item.title,item.source_name+' · '+item.state+' · gestart: '+stamp(item.last_success)+' · fout: '+stamp(item.last_failure)+' · starts: '+item.successes+' · fouten: '+item.failures+(item.last_probe?' · test: '+item.probe_status+' ('+stamp(item.last_probe)+')':''));
      const actions=document.createElement('div');actions.className='actions';
      actions.append(button('Bereikbaarheid testen',async()=>{try{await api('/api/vod-sources/probe',{kind,id:item.id,signature:result.signature});inspectVod(kind,id);}catch(e){message(e.message,true);}}),button(item.blocked?'Weer toestaan':'Deze versie uitsluiten',async()=>{try{await api('/api/vod-sources/block',{kind,id:item.id,blocked:!item.blocked,signature:result.signature});inspectVod(kind,id);}catch(e){message(e.message,true);}}));
      row.append(copy,actions);return row;
    }));
    if(result.job.state==='working')sourceTimer=setTimeout(()=>inspectVod(kind,id),2000);
  }catch(error){message(error.message,true);}
}
async function loadNetwork(){
  clearTimeout(networkTimer);
  const state=await api('/api/network');
  $('network-scan').disabled=!state.available||!state.wifi_available||state.job?.state==='working';
  $('network-test').disabled=!state.available||state.job?.state==='working';
  $('network-status').textContent=state.message||state.job?.message||(state.wifi_available?'Kies een netwerk of voer een verbindingstest uit.':'Geen wifi-adapter gevonden. De bekabelde verbinding blijft beschikbaar.');
  $('network-connections').replaceChildren(...(state.networks||[]).filter(n=>n.connected).map(n=>title(n.name,(n.type==='wifi'?'Wifi':'Kabel')+' · '+(n.address||'adres wordt opgehaald')+(n.strength!==null&&n.strength!==undefined?' · signaal '+n.strength+'%':''))));
  const selected=$('network-service').value,wifi=(state.networks||[]).filter(n=>n.type==='wifi');
  $('network-service').replaceChildren(new Option('Kies een wifi-netwerk',''),...wifi.map(n=>new Option(n.name+(n.strength!==null?' · '+n.strength+'%':'')+(n.connected?' · verbonden':''),n.id)));
  if(wifi.some(n=>n.id===selected))$('network-service').value=selected;
  $('network-service').disabled=!wifi.length||state.job?.state==='working';
  $('network-connect-button').disabled=!wifi.length||state.job?.state==='working';
  if(state.job?.state==='working')networkTimer=setTimeout(()=>loadNetwork().catch(networkLost),2500);
}
function networkLost(){ $('network-status').textContent='De beheerverbinding is onderbroken. Bij een netwerkwissel kan het adres veranderen. Bekijk het actuele adres in het tv-zijmenu en open het beheer opnieuw.'; }
async function networkAction(data){
  try{await api('/api/network',data);await loadNetwork();}catch(e){message(e.message,true);}
}
$('network-refresh').onclick=()=>loadNetwork().catch(e=>message(e.message,true));
$('network-scan').onclick=()=>networkAction({action:'scan'});
$('network-test').onclick=()=>networkAction({action:'test'});
$('network-connect').onsubmit=event=>{
  event.preventDefault();const service=$('network-service').value;if(!service)return;
  if(!confirm('Deze pc met het gekozen wifi-netwerk verbinden? Het beheeradres kan veranderen.'))return;
  const password=$('network-password').value;$('network-password').value='';
  networkAction({action:'connect',service,password});
};


async function loadEndpoints() {
  const data=await api('/api/provider-endpoints');
  for(const role of ['primary','backup']) {
    const item=data[role],field=$('endpoints-'+role);
    if(document.activeElement!==field)field.value=item.urls.join('\n');
    $('endpoints-'+role+'-status').textContent=item.configured
      ? 'Standaardadres: '+item.server+' · '+item.urls.length+' alternatieve adressen opgeslagen.'+(item.active_index?' Recent gekozen: alternatief '+item.active_index+'.':'')
      : 'Stel eerst dit account in.';
    $('endpoints-'+role+'-test').disabled=!item.configured;
  }
}
for(const role of ['primary','backup']) {
  $('endpoints-'+role+'-form').onsubmit=event=>{
    event.preventDefault();
    mutate('/api/provider-endpoints',{role,urls:$('endpoints-'+role).value},'Alternatieve serveradressen opgeslagen.');
  };
  $('endpoints-'+role+'-test').onclick=async()=>{
    if(busy)return;
    const button=$('endpoints-'+role+'-test'),status=$('endpoints-'+role+'-status');
    button.disabled=true;busy=true;status.textContent='DNS, verbinding en HTTPS-certificaat controleren…';
    try {
      const data=await api('/api/provider-endpoints/test',{role});
      const labels={ok:'bereikbaar',dns_failed:'DNS niet bereikbaar',tls_failed:'HTTPS-certificaat niet geldig',connection_failed:'verbinding mislukt',timeout:'geen antwoord binnen de testtijd'};
      status.textContent=data.results.map(r=>(r.index?'Alternatief '+r.index:'Standaardadres')+': '+(labels[r.state]||'onbekend')).join(' · ');
    } catch(error) {status.textContent=error.message;} finally {button.disabled=false;busy=false;}
  };
}
