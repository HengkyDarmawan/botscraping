"""
scrapers/rute.py — Menyusun urutan kunjungan vendor dalam satu hari.

Masukan: titik awal (kantor), jam berangkat, dan daftar stop. Tiap stop punya
koordinat, durasi kunjungan, dan BOLEH punya jam janji (sudah disepakati via WA).

Cara menyusun:
  1. Waktu tempuh antar titik diambil dari OSRM (jarak jalan sungguhan, server
     publik router.project-osrm.org) bila bisa dihubungi, dikalikan faktor macet.
     Kalau tidak bisa, dipakai perkiraan: jarak garis lurus × faktor jalan ÷
     kecepatan rata-rata kota.
  2. Stop BERJANJI diurutkan menurut jamnya — itu kerangka hari.
  3. Stop TANPA janji diselipkan satu per satu di posisi yang membuat hari
     SELESAI paling cepat (celah menunggu sebelum janji ikut terisi), lalu yang
     menambah waktu tempuh paling sedikit — TANPA membuat janji mana pun
     terlambat. Yang tidak muat diletakkan di akhir dan diberi peringatan.
  4. Tanpa janji sama sekali: tetangga terdekat dari titik awal lalu diperbaiki
     dengan 2-opt (membalik potongan rute selama itu memperpendek total).
  5. Simulasi jam: tiba, menunggu (bila datang lebih awal dari janji), mulai,
     selesai, terlambat — plus total jarak & jam selesai.

Semua fungsi murni kecuali `matriks_osrm` (HTTP) dan `geocode` (HTTP).
"""
import math
import re
import urllib.parse

KECEPATAN_KMH = 22      # rata-rata kota besar Indonesia di jam kerja
FAKTOR_JALAN = 1.4      # jarak jalan ≈ 1,4 × garis lurus
FAKTOR_MACET = 1.5      # durasi OSRM (tanpa lalu lintas) × faktor ini
PARKIR_MENIT = 7        # cari parkir, jalan kaki, lapor satpam
TOLERANSI_TELAT = 10    # menit: dianggap tepat waktu bila telat ≤ ini

UA = "LeadScraperPro/1.0 (rencana kunjungan Nexa Event)"


# ─── Koordinat ───────────────────────────────────────────────────────────────

_RE_KOORD = re.compile(r"(-?\d{1,2}\.\d{3,})\s*,\s*(-?\d{1,3}\.\d{3,})")
# Isian yang HANYA berisi koordinat boleh lebih pendek ("-6.25, 106.8").
_RE_KOORD_SAJA = re.compile(r"\s*(-?\d{1,2}(?:\.\d+)?)\s*,\s*(-?\d{1,3}(?:\.\d+)?)\s*")


def parse_koordinat(teks):
    """
    "−6.2,106.8" / link Google Maps (…/@-6.2,106.8,17z, ?q=-6.2,106.8,
    !3d-6.2!4d106.8) → (lat, lng) atau None.
    """
    t = urllib.parse.unquote(str(teks or ""))
    m = re.search(r"!3d(-?\d+\.\d+)!4d(-?\d+\.\d+)", t)
    if not m:
        m = re.search(r"@(-?\d+\.\d+),(-?\d+\.\d+)", t)
    if not m:
        m = _RE_KOORD.search(t) or _RE_KOORD_SAJA.fullmatch(t)
    if not m:
        return None
    lat, lng = float(m.group(1)), float(m.group(2))
    if not (-90 <= lat <= 90 and -180 <= lng <= 180):
        return None
    return lat, lng


def jarak_km(a, b):
    """Jarak garis lurus (haversine) dua titik (lat, lng) dalam km."""
    r = 6371.0
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = (math.sin((la2 - la1) / 2) ** 2
         + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2)
    return 2 * r * math.asin(math.sqrt(h))


# ─── Matriks waktu tempuh ────────────────────────────────────────────────────

def matriks_perkiraan(titik, kecepatan=KECEPATAN_KMH, faktor=FAKTOR_JALAN):
    """(menit[i][j], km[i][j]) dari jarak garis lurus."""
    n = len(titik)
    km = [[0.0] * n for _ in range(n)]
    mnt = [[0.0] * n for _ in range(n)]
    for i in range(n):
        for j in range(n):
            if i != j:
                d = jarak_km(titik[i], titik[j]) * faktor
                km[i][j] = d
                mnt[i][j] = d / max(kecepatan, 5) * 60
    return mnt, km


def matriks_osrm(titik, faktor_macet=FAKTOR_MACET, timeout=12):
    """(menit, km) jarak jalan dari OSRM publik, atau None bila gagal."""
    if len(titik) < 2 or len(titik) > 90:
        return None
    try:
        import requests
        koord = ";".join(f"{lng:.6f},{lat:.6f}" for lat, lng in titik)
        r = requests.get(f"https://router.project-osrm.org/table/v1/driving/{koord}",
                         params={"annotations": "duration,distance"},
                         headers={"User-Agent": UA}, timeout=timeout)
        d = r.json()
        if d.get("code") != "Ok":
            return None
        dur, dist = d["durations"], d["distances"]
        mnt = [[(x or 0) / 60 * faktor_macet for x in baris] for baris in dur]
        km = [[(x or 0) / 1000 for x in baris] for baris in dist]
        return mnt, km
    except Exception:
        return None


def geocode(alamat, timeout=10):
    """(lat, lng, label) dari OpenStreetMap Nominatim, atau None. Pakai seperlunya."""
    q = str(alamat or "").strip()
    if not q:
        return None
    try:
        import requests
        r = requests.get("https://nominatim.openstreetmap.org/search",
                         params={"q": q, "format": "json", "limit": 1, "countrycodes": "id"},
                         headers={"User-Agent": UA, "Accept-Language": "id"}, timeout=timeout)
        hasil = r.json()
        if hasil:
            return float(hasil[0]["lat"]), float(hasil[0]["lon"]), hasil[0].get("display_name", "")
    except Exception:
        pass
    return None


# ─── Jam ─────────────────────────────────────────────────────────────────────

def ke_menit(jam):
    """"09:30" / "9.30" → 570, atau None."""
    m = re.match(r"^\s*(\d{1,2})[:.](\d{2})\s*$", str(jam or ""))
    if not m:
        return None
    h, mi = int(m.group(1)), int(m.group(2))
    return h * 60 + mi if 0 <= h < 24 and 0 <= mi < 60 else None


def ke_jam(menit):
    if menit is None:
        return ""
    menit = int(round(menit))
    return f"{(menit // 60) % 24:02d}:{menit % 60:02d}"


def bulatkan(menit, ke=15):
    return int(math.ceil(menit / ke) * ke)


# ─── Simulasi & penyusunan ───────────────────────────────────────────────────

def simulasi(urutan, stops, mnt, km, mulai, parkir=PARKIR_MENIT, kembali=False):
    """
    Jalankan hari untuk urutan indeks stop (indeks matriks: 0 = titik awal, stop
    ke-k = k+1). Return (baris_per_stop, ringkasan).
    """
    t = mulai
    pos = 0
    total_km = total_tempuh = 0.0
    baris = []
    telat_total = 0
    lewat_janji = 0          # menit terlambat yang masih dalam toleransi
    for k in urutan:
        s = stops[k]
        j = k + 1
        tempuh = mnt[pos][j] + (parkir if pos != j else 0)
        tiba = t + tempuh
        janji = s.get("janji")
        tunggu = telat = 0
        mulai_kunjungan = tiba
        if janji is not None:
            if tiba < janji:
                tunggu = janji - tiba
                mulai_kunjungan = janji
            elif tiba > janji + TOLERANSI_TELAT:
                telat = tiba - janji
            else:
                lewat_janji += tiba - janji
        selesai = mulai_kunjungan + s.get("durasi", 45)
        baris.append({"idx": k, "tempuh": tempuh, "km": km[pos][j], "tiba": tiba,
                      "tunggu": tunggu, "mulai": mulai_kunjungan, "selesai": selesai,
                      "telat": telat})
        total_km += km[pos][j]
        total_tempuh += tempuh
        telat_total += telat
        t, pos = selesai, j
    pulang = None
    if kembali and urutan:
        total_km += km[pos][0]
        total_tempuh += mnt[pos][0]
        pulang = t + mnt[pos][0]
    return baris, {"km": total_km, "tempuh": total_tempuh, "selesai": pulang or t,
                   "telat": telat_total, "lewat_janji": lewat_janji, "kembali": pulang}


def _biaya(urutan, mnt, kembali):
    pos, c = 0, 0.0
    for k in urutan:
        c += mnt[pos][k + 1]
        pos = k + 1
    if kembali and urutan:
        c += mnt[pos][0]
    return c


def _dua_opt(urutan, mnt, kembali):
    terbaik = list(urutan)
    membaik = True
    while membaik:
        membaik = False
        for i in range(len(terbaik) - 1):
            for j in range(i + 1, len(terbaik)):
                coba = terbaik[:i] + terbaik[i:j + 1][::-1] + terbaik[j + 1:]
                if _biaya(coba, mnt, kembali) + 1e-6 < _biaya(terbaik, mnt, kembali):
                    terbaik, membaik = coba, True
    return terbaik


def _layak(urutan, stops, mnt, km, mulai, parkir):
    baris, _ = simulasi(urutan, stops, mnt, km, mulai, parkir)
    return all(b["telat"] == 0 for b in baris)


def _sisipkan(kerangka, urutan_sisip, punya, mnt, km, mulai, parkir, kembali):
    """Sisipkan stop sesuai urutan yang diberikan, tiap stop di posisi terbaiknya."""
    urutan = list(kerangka)
    dasar_layak = _layak(urutan, punya, mnt, km, mulai, parkir)
    tidak_muat = []
    for k in urutan_sisip:
        terbaik = None
        for pos in range(len(urutan) + 1):
            coba = urutan[:pos] + [k] + urutan[pos:]
            if dasar_layak and not _layak(coba, punya, mnt, km, mulai, parkir):
                continue
            # Tepat waktu di janji dulu (tanpa "telat sedikit"), lalu hari selesai
            # paling cepat (celah menunggu terisi), lalu tambahan tempuh terkecil.
            _, r = simulasi(coba, punya, mnt, km, mulai, parkir, kembali)
            nilai = (round(r["lewat_janji"]), round(r["selesai"]), round(r["tempuh"]))
            if terbaik is None or nilai < terbaik[0]:
                terbaik = (nilai, pos)
        if terbaik is None:
            tidak_muat.append(k)
        else:
            urutan.insert(terbaik[1], k)
    return urutan, tidak_muat


def _sisipkan_terbaik(kerangka, bebas, punya, mnt, km, mulai, parkir, kembali, coba=60):
    """
    Penyisipan berurutan sensitif terhadap urutan stop yang disisipkan duluan,
    jadi dicoba banyak urutan (terdekat dulu, terjauh dulu, acak) dan dipilih
    hari terbaik: paling sedikit yang tidak muat → selesai paling cepat → tempuh terpendek.
    """
    import random
    if not bebas:
        return list(kerangka), []
    acak = random.Random(42)
    kandidat = [sorted(bebas, key=lambda k: mnt[0][k + 1]),
                sorted(bebas, key=lambda k: -mnt[0][k + 1]), list(bebas)]
    for _ in range(coba if len(bebas) > 1 else 0):
        x = list(bebas)
        acak.shuffle(x)
        kandidat.append(x)
    terbaik = None
    for urut in kandidat:
        u, gagal = _sisipkan(kerangka, urut, punya, mnt, km, mulai, parkir, kembali)
        _, r = simulasi(u + gagal, punya, mnt, km, mulai, parkir, kembali)
        nilai = (len(gagal), round(r["lewat_janji"]), round(r["selesai"]), round(r["tempuh"]))
        if terbaik is None or nilai < terbaik[0]:
            terbaik = (nilai, u, gagal)
    return terbaik[1], terbaik[2]


def susun(awal, stops, jam_mulai="09:00", kembali=False, pakai_osrm=True,
          kecepatan=KECEPATAN_KMH, faktor_macet=FAKTOR_MACET, parkir=PARKIR_MENIT,
          jam_selesai_maks="17:30", tetap=False):
    """
    stops: [{id, lat, lng, janji: "10:30"|None, durasi: 45}, ...]
    Return {urutan: [stop + jadwal], tanpa_lokasi: [...], ringkasan, sumber_jarak, peringatan}.
    """
    mulai = ke_menit(jam_mulai) or 9 * 60
    punya = [dict(s, janji=ke_menit(s.get("janji")), durasi=int(s.get("durasi") or 45))
             for s in stops if s.get("lat") is not None and s.get("lng") is not None]
    tanpa = [s for s in stops if s.get("lat") is None or s.get("lng") is None]
    peringatan = []
    if tanpa:
        peringatan.append(f"{len(tanpa)} vendor belum punya lokasi — isi link Google Maps / "
                          "koordinat supaya ikut disusun.")
    if not punya:
        return {"urutan": [], "tanpa_lokasi": tanpa, "ringkasan": None,
                "sumber_jarak": "-", "peringatan": peringatan}

    titik = [awal] + [(s["lat"], s["lng"]) for s in punya]
    m = matriks_osrm(titik, faktor_macet) if pakai_osrm else None
    sumber = "jarak jalan (OSRM) × faktor macet"
    if not m:
        m = matriks_perkiraan(titik, kecepatan)
        sumber = "perkiraan (garis lurus × 1,4, " + f"{kecepatan} km/jam)"
    mnt, km = m

    idx_janji = sorted([i for i, s in enumerate(punya) if s["janji"] is not None],
                       key=lambda i: punya[i]["janji"])
    bebas = [i for i, s in enumerate(punya) if s["janji"] is None]

    if tetap:
        # Urutan diatur user: hanya jam yang dihitung.
        urutan = list(range(len(punya)))
    elif not idx_janji:
        # Tetangga terdekat lalu 2-opt.
        sisa, urutan, pos = set(bebas), [], 0
        while sisa:
            k = min(sisa, key=lambda x: mnt[pos][x + 1])
            urutan.append(k)
            sisa.remove(k)
            pos = k + 1
        urutan = _dua_opt(urutan, mnt, kembali)
    else:
        urutan = list(idx_janji)
        if not _layak(urutan, punya, mnt, km, mulai, parkir):
            peringatan.append("Ada janji yang tidak terkejar dari janji sebelumnya — cek jam "
                              "janji atau durasi kunjungan.")
        urutan, tidak_muat = _sisipkan_terbaik(urutan, bebas, punya, mnt, km, mulai, parkir, kembali)
        if tidak_muat:
            urutan += tidak_muat
            peringatan.append(f"{len(tidak_muat)} vendor tanpa janji tidak muat di sela janji — "
                              "diletakkan di akhir.")

    baris, ring = simulasi(urutan, punya, mnt, km, mulai, parkir, kembali)
    hasil = []
    for b in baris:
        s = punya[b["idx"]]
        hasil.append({**{k: v for k, v in s.items() if k not in ("janji",)},
                      "janji": ke_jam(s["janji"]) if s["janji"] is not None else "",
                      "tiba": ke_jam(b["tiba"]), "mulai": ke_jam(b["mulai"]),
                      "selesai": ke_jam(b["selesai"]), "tempuh_menit": round(b["tempuh"]),
                      "km": round(b["km"], 1), "tunggu_menit": round(b["tunggu"]),
                      "telat_menit": round(b["telat"]),
                      # Usulan jam untuk diajak janji via WA: jam tiba, dibulatkan 15 menit.
                      "usulan_jam": ke_jam(bulatkan(b["tiba"]))})
        if b["telat"]:
            peringatan.append(f"Terlambat ±{round(b['telat'])} menit ke {s.get('nama', 'vendor')} "
                              f"(janji {ke_jam(s['janji'])}).")
        if b["tunggu"] >= 45:
            peringatan.append(f"Ada jeda menunggu ±{round(b['tunggu'])} menit sebelum janji "
                              f"{ke_jam(s['janji'])} di {s.get('nama', 'vendor')} — majukan janji "
                              "itu atau tambahkan vendor lain di dekatnya.")
    batas = ke_menit(jam_selesai_maks) or 18 * 60
    lewat = [h for h, b in zip(hasil, baris) if b["selesai"] > batas]
    for h in lewat:
        h["lewat_batas"] = True
    if lewat:
        peringatan.append(f"{len(lewat)} vendor selesai lewat {ke_jam(batas)} ("
                          + ", ".join(h.get("nama", "?") for h in lewat[:4])
                          + ") — pindahkan ke hari lain atau perpendek durasi kunjungan.")
    return {"urutan": hasil, "tanpa_lokasi": tanpa, "sumber_jarak": sumber,
            "peringatan": peringatan,
            "ringkasan": {"km": round(ring["km"], 1), "tempuh_menit": round(ring["tempuh"]),
                          "mulai": ke_jam(mulai), "selesai": ke_jam(ring["selesai"]),
                          "kembali": ke_jam(ring["kembali"]) if ring["kembali"] else "",
                          "jumlah": len(hasil)}}


def jadwal_tetap(awal, stops, *a, **kw):
    """Seperti susun(), tapi urutan stop dipertahankan apa adanya."""
    return susun(awal, stops, *a, tetap=True, **kw)


# ─── Tautan Google Maps ──────────────────────────────────────────────────────

def link_rute(awal, titik, kembali=False, maks_singgah=9):
    """
    Link navigasi Google Maps (origin → waypoints → destination). Google Maps web
    menerima maks. 9 titik singgah per link, jadi rute panjang dipecah jadi beberapa link.
    """
    if not titik:
        return []
    rangkaian = [awal] + list(titik) + ([awal] if kembali else [])
    links, i = [], 0
    while i < len(rangkaian) - 1:
        potong = rangkaian[i:i + maks_singgah + 2]
        o, d, w = potong[0], potong[-1], potong[1:-1]
        q = {"api": "1", "travelmode": "driving",
             "origin": f"{o[0]:.6f},{o[1]:.6f}", "destination": f"{d[0]:.6f},{d[1]:.6f}"}
        if w:
            q["waypoints"] = "|".join(f"{a:.6f},{b:.6f}" for a, b in w)
        links.append("https://www.google.com/maps/dir/?" + urllib.parse.urlencode(q, safe=",|"))
        i += len(potong) - 1
    return links


def link_titik(lat, lng):
    return f"https://www.google.com/maps/search/?api=1&query={lat:.6f},{lng:.6f}"
