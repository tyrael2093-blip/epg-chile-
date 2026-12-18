import os, re, gzip, json, time, urllib.request, xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

OUT_XML = "epg.xml"
OUT_GZ = "epg.xml.gz"

TZ = timezone(timedelta(hours=-3))  # Chile DST (dic-ene)
MV_BASE = "https://contentapi-cl.cdn.telefonica.com/26/default/es-CL"
MV_HEADERS = {"Referer": "https://movistartv.cl/", "Origin": "https://movistartv.cl",
              "User-Agent": "api-epg-cl/1.0 (+epg propio)"}

PUTI_URL = "https://raw.githubusercontent.com/Puticastillo/EPGCL/refs/heads/main/Publico/guia-de-programacion.xml.gz"

DAYS = 30
MV_WINDOW_HOURS = 6
MV_BATCH_SIZE = 20
MIN_DELAY = 0.25

# Canales del usuario (M3U) -> PID de Movistar Chile (fuente directa del operador)
MOVISTAR_MAP = {
 "13 C": "LCH5568", "24 HORAS": "LCH2180", "AE Mundo": "LCH635", "AXN": "LCH625",
 "Animal Planet": "LCH2178", "BIO BIO TV": "LCH7298", "CANAL 13 HD": "LCH603",
 "CHILEVISION": "LCH629", "CHILEVISION HD": "LCH629", "CNN Chile": "LCH591",
 "CNN Espanol": "LCH6236", "COMEDY": "LCH1753", "Cartoon Network": "LCH1279",
 "Cinecanal": "LCH611", "Cinemax": "LCH1278", "DHE": "LCH1755",
 "DISCOVERY H&H HD": "LCH633", "Discovery Channel": "LCH477", "Discovery Kids": "LCH630",
 "Discovery Turbo": "LCH5545", "Discovery theater": "LCH605", "Disney Channel": "LCH590",
 "Disney Jr": "LCH5543", "E Entertainment": "LCH2489", "E!": "LCH2489",
 "ESPN": "LCH2182", "ESPN 2 Latin": "LCH2002", "ESPN 3": "LCH642", "ESPN 5": "LCH5547",
 "ESPN 6": "LCH858", "ESPN Premium": "LCH618", "FX": "LCH634", "HBO": "LCH593",
 "HBO 2": "LCH1771", "HBO Family": "LCH1772", "HBO Pop": "LCH643", "HBO Xtreme": "LCH1773",
 "HOLA TV": "LCH651", "History Channel": "LCH621", "ID": "LCH632", "LA RED": "LCH1202",
 "Lifetime": "LCH5571", "MEGA HD": "LCH865", "MEGA2": "LCH7160", "MTV": "LCH2192",
 "NAT GEO": "LCH889", "NICK": "LCH1746", "NICK JUNIOR": "LCH6237", "NTV": "LCH4088",
 "SONY CHANNEL HD": "LCH637", "SPACE HD": "LCH615", "STAR CHANNEL": "LCH597",
 "Sony": "LCH637", "Space": "LCH615", "Studio Universal": "LCH1281", "TCM": "LCH6353",
 "TELENOLVELAS": "LCH628", "TELETRAK": "LCH6238", "TLC": "LCH5546", "TNT HD": "LCH622",
 "TNT Novelas": "LCH628", "TNT Series": "LCH1754", "TNT Sports": "LCH568",
 "TNT Sports Premium": "LCH619", "TV+": "LCH650", "TVN": "LCH1227", "TYC SPORTS": "LCH4114",
 "Telemundo": "LCH5565", "Universal": "LCH639", "Warner": "LCH624", "Zona Latina": "LCH549",
 "cartoonito": "LCH5563",
}

# Fallback: canales sin Movistar -> keyword para buscar en Puticastillo
PUTI_KEYWORDS = {
 "AMC": ["AMC"],
 "Baby First": ["BABYFIRST"],
 "CDO PREMIUM HD": ["CDO"],
 "Canal Estrellas": ["ESTRELLAS"],
 "Cine Familiar": ["CINE FAMILIAR"],
 "DW": ["DW"],
 "ETC": ["ETC"],
 "ETC AudioCorregido": ["ETC"],
 "GOLDEN": ["GOLDEN"],
 "GOURMET": ["GOURMET"],
 "MX CLASSIC": None,   # sin fuente publica
 "PARAMOUNT": None,    # sin fuente publica
 "SONY MOVIES AUDIO CORREGIDO": ["SONY MOVIES"],
 "SONY MOVIES HD": ["SONY MOVIES"],
 "UCV": ["UCV"],
 "pasiones": ["PASIONES"],
}

USER_CHANNELS = """13 C
24 HORAS
AE Mundo
AMC
AXN
Animal Planet
BIO BIO TV
Baby First
CANAL 13 HD
CDO PREMIUM HD
CHILEVISION
CHILEVISION HD
CNN Chile
CNN Espanol
COMEDY
Canal Estrellas
Cartoon Network
Cine Familiar
Cinecanal
Cinemax
DHE
DISCOVERY H&H HD
DW
Discovery Channel
Discovery Kids
Discovery Turbo
Discovery theater
Disney Channel
Disney Jr
E Entertainment
E!
ESPN
ESPN 2 Latin
ESPN 3
ESPN 5
ESPN 6
ESPN Premium
ETC
ETC AudioCorregido
FX
GOLDEN
GOURMET
HBO
HBO 2
HBO Family
HBO Pop
HBO Xtreme
HOLA TV
History Channel
ID
LA RED
Lifetime
MEGA HD
MEGA2
MTV
MX CLASSIC
NAT GEO
NICK
NICK JUNIOR
NTV
PARAMOUNT
SONY CHANNEL HD
SONY MOVIES AUDIO CORREGIDO
SONY MOVIES HD
SPACE HD
STAR CHANNEL
Sony
Space
Studio Universal
TCM
TELENOLVELAS
TELETRAK
TLC
TNT HD
TNT Novelas
TNT Series
TNT Sports
TNT Sports Premium
TV+
TVN
TYC SPORTS
Telemundo
UCV
Universal
Warner
Zona Latina
cartoonito
pasiones""".splitlines()


def http_get(url, headers=None):
    req = urllib.request.Request(url, headers=headers or MV_HEADERS)
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


def fmt(dt):
    off = dt.utcoffset()
    sign = "+" if off.total_seconds() >= 0 else "-"
    secs = abs(int(off.total_seconds()))
    hh, rem = divmod(secs, 3600)
    mm = rem // 60
    return dt.strftime("%Y%m%d%H%M%S") + f" {sign}{hh:02d}{mm:02d}"


def norm(s):
    return re.sub(r'[^A-Z0-9]', '', (s or '').upper())


# ---------- Movistar ----------
def mv_fetch_schedules(pids, t_from, t_to):
    out = []
    cur = t_from
    while cur < t_to:
        wend = min(cur + MV_WINDOW_HOURS * 3600, t_to)
        url = (f"{MV_BASE}/schedules?liveChannelPids={','.join(pids)}"
               f"&startTime={cur}&endTime={wend}"
               f"&fields=Pid,Title,Description,ShortDescription,LiveChannelPid,Start,End,SeriesId,SeasonNumber,EpisodeNumber,AgeRatingPid,images.videoFrame,images.banner"
               f"&includeRelations=Genre,Actor,Director&relatedContents=true&limit=10000")
        try:
            data = http_get(url, MV_HEADERS)
            c = data["Content"]
            lst = c["List"] if isinstance(c, dict) else (c or [])
            out.extend(lst)
        except Exception as e:
            print("  mv err window", cur, e)
        cur = wend
        time.sleep(MIN_DELAY)
    return out


# ---------- Puticastillo ----------
def puti_download():
    data = urllib.request.urlopen(PUTI_URL).read()
    return gzip.decompress(data)


def puti_parse(xml_bytes):
    root = ET.fromstring(xml_bytes)
    # channel id -> display name
    chans = {}
    for ch in root.findall('channel'):
        cid = ch.get('id')
        dn = ch.findtext('display-name') or ''
        chans[cid] = dn.strip()
    # programmes by channel id
    progs = {}
    for p in root.findall('programme'):
        cid = p.get('channel')
        progs.setdefault(cid, []).append(p)
    return chans, progs


def puti_find_channel(chans, keyword):
    if not keyword:
        return None
    kw = norm(keyword)
    for cid, dn in chans.items():
        if kw in norm(dn):
            return cid
    return None


def puti_repeat(progs_list, days=DAYS):
    """Repeat a ~7-day programme list to cover `days` days."""
    if not progs_list:
        return []
    # parse starts
    def parse(s):
        # XMLTV "YYYYMMDDHHMMSS +HHMM"
        s = s.strip()
        # split offset
        if ' ' in s:
            dt_part, off = s.split()
        else:
            dt_part, off = s, '+0000'
        dt = datetime.strptime(dt_part, "%Y%m%d%H%M%S")
        # apply offset
        sign = 1 if off[0] == '+' else -1
        hh = int(off[1:3]); mm = int(off[3:5])
        tz = timezone(sign * timedelta(hours=hh, minutes=mm))
        dt = dt.replace(tzinfo=tz)
        return dt
    starts = [parse(p.get('start')) for p in progs_list]
    base_date = min(starts).date()
    # group by offset days
    by_off = {}
    for p, st in zip(progs_list, starts):
        off = (st.date() - base_date).days
        by_off.setdefault(off, []).append((p, st))
    out = []
    for d in range(days):
        for off, items in by_off.items():
            if off >= 7:
                continue
            if off != (d % 7):
                continue
            for p, st in items:
                shift = d - off
                new_start = st + timedelta(days=shift)
                new_stop = parse(p.get('stop')) + timedelta(days=shift)
                out.append((p, new_start, new_stop))
    return out


def main():
    tv = ET.Element("tv", {"generator-info-name": "epg-propio-hibrido-cl",
                           "source-info-name": "Movistar TV Chile + Puticastillo"})

    for name in USER_CHANNELS:
        cid = re.sub(r'[^A-Za-z0-9]+', '_', name).strip('_')
        ch = ET.SubElement(tv, "channel", {"id": cid})
        dn = ET.SubElement(ch, "display-name")
        dn.text = name

    now = datetime.now(TZ)
    start_dt = now.replace(hour=0, minute=0, second=0, microsecond=0)
    end_dt = start_dt + timedelta(days=DAYS)
    t_from = int(start_dt.timestamp())
    t_to = int(end_dt.timestamp())

    programmes = []  # list of (start_dt, stop_dt, channel_id, title, desc, img)

    # --- Movistar (direct operator) ---
    mv_pids = list(MOVISTAR_MAP.values())
    # unique pids
    unique_pids = list(dict.fromkeys(mv_pids))
    mv_scheds = []
    for i in range(0, len(unique_pids), MV_BATCH_SIZE):
        batch = unique_pids[i:i+MV_BATCH_SIZE]
        print(f"Movistar batch {i//MV_BATCH_SIZE+1} ({len(batch)} canales)...")
        mv_scheds.extend(mv_fetch_schedules(batch, t_from, t_to))

    by_pid = {}
    for s in mv_scheds:
        pid = s.get("LiveChannelPid")
        if pid:
            by_pid.setdefault(pid, []).append(s)

    mv_count = 0
    for name, pid in MOVISTAR_MAP.items():
        cid = re.sub(r'[^A-Za-z0-9]+', '_', name).strip('_')
        for s in by_pid.get(pid, []):
            st = s.get("Start"); en = s.get("End")
            title = (s.get("Title") or "").strip()
            if not st or not en or not title:
                continue
            sd = datetime.fromtimestamp(st, TZ)
            ed = datetime.fromtimestamp(en, TZ)
            desc = (s.get("Description") or s.get("ShortDescription") or "").strip()
            img = None
            imgs = s.get("Images", {}) or {}
            vf = imgs.get("VideoFrame") or []
            if vf:
                img = vf[0].get("Url")
            programmes.append((sd, ed, cid, title, desc, img))
            mv_count += 1
    print(f"Movistar: {mv_count} programas")

    # --- Puticastillo fallback ---
    print("Descargando Puticastillo (fallback)...")
    puti_xml = puti_download()
    chans, puti_progs = puti_parse(puti_xml)

    # map user channel -> puti source id (only for unmapped + keyword)
    puti_map = {}
    for name in USER_CHANNELS:
        if name in MOVISTAR_MAP:
            continue
        kw = PUTI_KEYWORDS.get(name, None)
        if kw is None:
            # None means explicitly no source
            if name in PUTI_KEYWORDS:
                continue
            kw = [name]
        sid = puti_find_channel(chans, kw[0] if isinstance(kw, list) else kw)
        # if kw is list of multiple, refine
        if isinstance(kw, list) and len(kw) > 1 and sid:
            # ensure all keywords present
            cand = None
            for cid, dn in chans.items():
                if all(norm(k) in norm(dn) for k in kw):
                    cand = cid
                    break
            if cand:
                sid = cand
        if sid:
            puti_map[name] = sid

    puti_count = 0
    for name, sid in puti_map.items():
        cid = re.sub(r'[^A-Za-z0-9]+', '_', name).strip('_')
        src_progs = puti_progs.get(sid, [])
        repeated = puti_repeat(src_progs, DAYS)
        for p, sd, ed in repeated:
            title = (p.findtext('title') or '').strip()
            if not title:
                continue
            desc = (p.findtext('desc') or '').strip()
            img = None
            ic = p.find('icon')
            if ic is not None:
                img = ic.get('src')
            programmes.append((sd, ed, cid, title, desc, img))
            puti_count += 1
    print(f"Puticastillo fallback: {puti_count} programas ({len(puti_map)} canales)")

    # quitar programas duplicados o solapados por canal
    by_channel = {}
    for item in programmes:
        by_channel.setdefault(item[2], []).append(item)
    clean = []
    for cid, items in by_channel.items():
        items.sort(key=lambda x: (x[0], -x[1].timestamp()))
        last_end = None
        for it in items:
            sd, ed = it[0], it[1]
            if ed <= sd:
                continue
            if last_end is not None and sd < last_end:
                continue
            clean.append(it)
            last_end = ed
    programmes = clean

    # sort programmes by start
    programmes.sort(key=lambda x: x[0])

    # write XML
    for sd, ed, cid, title, desc, img in programmes:
        prog = ET.SubElement(tv, "programme", {
            "start": fmt(sd), "stop": fmt(ed), "channel": cid})
        t = ET.SubElement(prog, "title", {"lang": "es"})
        t.text = title
        if desc:
            d = ET.SubElement(prog, "desc", {"lang": "es"})
            d.text = desc
        if img:
            ET.SubElement(prog, "icon", {"src": img})

    tree = ET.ElementTree(tv)
    ET.indent(tree, space="  ")
    tree.write(OUT_XML, encoding="utf-8", xml_declaration=True)
    with open(OUT_XML, "rb") as f_in, gzip.open(OUT_GZ, "wb") as f_out:
        f_out.write(f_in.read())

    print(f"Total: {len(programmes)} programas. Canales con guia: "
          f"{len(MOVISTAR_MAP)+len(puti_map)}/{len(USER_CHANNELS)}. "
          f"Escribio {OUT_XML} y {OUT_GZ}")


if __name__ == "__main__":
    main()
