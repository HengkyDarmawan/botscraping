"""
scrapers/nexstadia.py — Intelijen prospek untuk Nexstadia (PT Nexa Teknologi Group).

Nexstadia (https://nexstadia.com) adalah portal cari & booking venue olahraga
plus panel pengelolaan untuk PEMILIK venue: booking online 24 jam dengan QRIS /
virtual account, POS kasir (sewa lapangan, biliar, F&B), turnamen dengan bracket
& live score, buku kas & laporan harian, QR check-in, dan Multi-Venue Pass.
Paket (nexstadia.com/pricing, dicek 2026-12-23): Promo Nexstadia (2 cabang) dan
Paket Custom (grup banyak cabang).

Padanan scrapers/komponen.py untuk ruang data "nexstadia". Pertanyaan yang
dijawab untuk setiap bisnis hasil Google Maps:

  • ini VENUE apa (padel, futsal, mini soccer, badminton, biliar, sport center,
    ...) atau pihak lain yang berguna (klub, EO turnamen, calon sponsor,
    kontraktor lapangan sebagai mitra kanal)
  • bagaimana mereka MENERIMA BOOKING hari ini — masih manual lewat WA, pakai
    link-in-bio / Google Form, sudah di platform pesaing (AYO, GoSport, ...),
    atau punya sistem booking sendiri. Ini sinyal "rasa sakit" terkuat.
  • seberapa BESAR & SIBUK venuenya (ulasan, rating, cabang, jumlah lapangan,
    multi-cabor) → paket mana yang pas
  • bisa dihubungi lewat apa (WA seluler / email / telepon kantor)

lalu merangkumnya jadi `skor_pembeli` 0-100 + tier Tinggi/Sedang/Rendah di
kolom yang sama dengan ruang lain, supaya pengurutan, filter, warna baris Excel,
dan export memakai mesin yang sudah ada.

Sinyal website dibaca dari kunci sementara `_web_teks` & `_web_hosts` yang
ditempelkan scrapers/enrich.py saat website dibuka. Kunci berawalan "_" tidak
pernah disimpan ke database maupun ke Excel; hasil olahannya disimpan di kolom
`cabor`, `status_booking`, `platform_booking`, `jumlah_lapangan`, `sinyal_venue`.
Bila run ini tidak membuka website, nilai lama di database dipertahankan.
"""
import re
import urllib.parse

from scrapers import scoring

TIER_TINGGI = "Tinggi"
TIER_SEDANG = "Sedang"
TIER_RENDAH = "Rendah"
URUTAN_TIER = [TIER_TINGGI, TIER_SEDANG, TIER_RENDAH]


# ─── Cabang olahraga ──────────────────────────────────────────────────────────
# (kunci, label, pola). Urutan penting: "tenis meja" harus dikenali sebelum
# "tenis", dan "mini soccer" sebelum "sepak bola".
CABOR = [
    ("padel", "Padel", r"\bpadel\b"),
    ("minisoccer", "Mini Soccer", r"mini ?soccer|minisoc|sepak ?bola mini|mini football|"
                                  r"soccer ?field|soccer ?park|soccer ?arena"),
    ("futsal", "Futsal", r"futsal"),
    ("sepakbola", "Sepak Bola", r"sepak ?bola|lapangan bola|\bsoccer\b|football"),
    ("badminton", "Badminton", r"badminton|bulu ?tangkis|shuttle ?cock"),
    ("billiard", "Biliar", r"bili?ar|billi?ard|bilyar|snooker|pool ?(hall|table|&|and)"),
    ("tenismeja", "Tenis Meja", r"tenis meja|table tennis|ping ?pong"),
    ("tenis", "Tenis", r"\btenn?is\b(?! meja)|tennis court"),
    ("pickleball", "Pickleball", r"pickle ?ball"),
    ("squash", "Squash", r"\bsquash\b"),
    ("basket", "Basket", r"basket ?ball|bola basket|\bbasket\b"),
    ("voli", "Voli", r"\bvoll?ey|\bvoli\b|bola voli"),
    ("golf", "Golf / Driving Range", r"driving range|\bgolf\b|mini golf"),
]
_POLA_CABOR = [(k, lbl, re.compile(p, re.I)) for k, lbl, p in CABOR]
LABEL_CABOR = {k: lbl for k, lbl, _ in CABOR}

# Cabor yang dilayani langsung oleh portal Nexstadia saat ini.
CABOR_INTI = {"padel", "futsal", "minisoccer", "badminton", "billiard"}
# Cabor sewa lapangan per jam lain — panel venue tetap cocok.
CABOR_SEWA = CABOR_INTI | {"sepakbola", "tenis", "pickleball", "squash", "basket", "voli"}


def deteksi_cabor(*teks, web_teks=""):
    """
    Daftar kunci cabor yang disebut di nama/kategori (sekali cukup) atau di
    website (minimal dua kali, supaya tautan "partner kami: lapangan badminton"
    di footer tidak membuat venue futsal dianggap punya badminton).
    """
    gabung = " ".join(str(t or "") for t in teks)
    hasil = []
    for k, _, pola in _POLA_CABOR:
        if pola.search(gabung):
            hasil.append(k)
    if web_teks:
        for k, _, pola in _POLA_CABOR:
            if k not in hasil and len(pola.findall(web_teks)) >= 2:
                hasil.append(k)
    # "Tenis meja" tidak boleh sekaligus terhitung "tenis".
    if "tenismeja" in hasil and "tenis" in hasil and not re.search(
            r"\btenn?is\b(?! meja)", re.sub(r"tenis meja", "", gabung, flags=re.I), re.I):
        hasil.remove("tenis")
    # Mini soccer hampir selalu juga menyebut "soccer" → jangan dobel sepak bola.
    if "minisoccer" in hasil and "sepakbola" in hasil and not re.search(
            r"sepak ?bola|lapangan bola", gabung, re.I):
        hasil.remove("sepakbola")
    return hasil


# ─── Segmen ───────────────────────────────────────────────────────────────────
# (nama, bobot fit produk 0-30, kebutuhan utama). Nama sengaja sama dengan nama
# sektor di data/keywords_nexstadia.json.
SEG_MULTI = ("Sport Center Multi-Cabor", 30,
             "satu panel untuk banyak cabor & lapangan, POS kasir, buku kas, Multi-Venue Pass")
SEG_PADEL = ("Padel", 30,
             "booking per jam padat & pemain melek aplikasi: booking online 24 jam + QRIS, open play/mabar")
SEG_MINISOCCER = ("Mini Soccer & Sepak Bola", 28,
                  "jadwal sewa per tim padat, DP/pelunasan online, turnamen & liga antar tim")
SEG_FUTSAL = ("Futsal", 27,
              "booking per jam tanpa bentrok, DP online, turnamen futsal dengan bracket & live score")
SEG_BADMINTON = ("Badminton", 25,
                 "jadwal banyak lapangan sekaligus, member/langganan rutin, buku kas harian")
SEG_BILIAR = ("Biliar", 24,
              "POS kasir per meja + F&B dalam satu layar, tambah jam lewat QR")
SEG_RAKET = ("Tenis & Pickleball", 20,
             "booking lapangan per jam, kelas/coaching, open play")
SEG_BASKET = ("Basket & Voli", 16,
              "sewa lapangan per jam untuk tim & komunitas")
SEG_LAIN_CABOR = ("Cabor Lain", 12, "sewa fasilitas olahraga per jam")
SEG_EO = ("Penyelenggara Turnamen", 14,
          "modul turnamen: pendaftaran, bracket, live score, venue rekanan")
SEG_KLUB = ("Komunitas & Klub", 12,
            "fitur Klub & Join Mabar, booking rutin di venue rekanan")
SEG_SPONSOR = ("Calon Sponsor", 10, "paket sponsorship turnamen & komunitas Nexstadia")
SEG_KANAL = ("Mitra Kanal (Kontraktor Lapangan)", 12,
             "rujuk pemilik venue baru yang sedang membangun lapangan")
SEG_LAINNYA = ("Lainnya", 8, "perlu dicek manual")

SEGMEN = [SEG_MULTI, SEG_PADEL, SEG_MINISOCCER, SEG_FUTSAL, SEG_BADMINTON, SEG_BILIAR,
          SEG_RAKET, SEG_BASKET, SEG_LAIN_CABOR, SEG_EO, SEG_KLUB, SEG_SPONSOR,
          SEG_KANAL, SEG_LAINNYA]
NAMA_SEGMEN = [s[0] for s in SEGMEN]
SEGMEN_VENUE = {s[0] for s in (SEG_MULTI, SEG_PADEL, SEG_MINISOCCER, SEG_FUTSAL,
                               SEG_BADMINTON, SEG_BILIAR, SEG_RAKET, SEG_BASKET,
                               SEG_LAIN_CABOR)}
_SEGMEN_DARI_CABOR = {
    "padel": SEG_PADEL, "minisoccer": SEG_MINISOCCER, "sepakbola": SEG_MINISOCCER,
    "futsal": SEG_FUTSAL, "badminton": SEG_BADMINTON, "billiard": SEG_BILIAR,
    "tenis": SEG_RAKET, "pickleball": SEG_RAKET, "squash": SEG_RAKET,
    "basket": SEG_BASKET, "voli": SEG_BASKET, "tenismeja": SEG_LAIN_CABOR,
    "golf": SEG_LAIN_CABOR,
}
# Urutan prioritas bila satu venue punya beberapa cabor tapi tidak "multi"
# (mis. futsal + mini soccer di satu lokasi = tetap venue sepak bola).
_PRIORITAS_SEGMEN = [SEG_PADEL, SEG_MINISOCCER, SEG_FUTSAL, SEG_BADMINTON, SEG_BILIAR,
                     SEG_RAKET, SEG_BASKET, SEG_LAIN_CABOR]

_RE_VENUE = re.compile(
    r"lapangan|court|gelanggang|pusat olahraga|sports? ?(center|centre|complex|hall|club|arena)|"
    r"\barena\b|\bgor\b|stadion|biliar|billi?ard|bilyar|pool hall|padel|futsal|soccer|"
    r"badminton|bulu ?tangkis|tenn?is|pickle ?ball|basket|vol+ey|voli|squash|driving range", re.I)
_RE_PUSAT = re.compile(r"sports? ?(center|centre|complex|hall|arena|park)|gelanggang|"
                       r"\bgor\b|arena olahraga|pusat olahraga|sport ?club|sportainment", re.I)
_RE_KANAL = re.compile(
    r"kontraktor|rumput sintetis|synthetic (grass|turf)|artificial (grass|turf)|interlock|"
    r"vinyl (lapangan|sport)|pembuatan lapangan|jasa (pembuatan |bangun )?lapangan|"
    r"lantai (lapangan|olahraga)|sport ?flooring|court construction|turf", re.I)
_RE_SPONSOR = re.compile(
    r"toko (perlengkapan |alat |peralatan )?olahraga|sporting goods|sports? (store|shop)|"
    r"toko sepatu|toko pakaian olahraga|apparel|jersey|distributor (alat|minuman|perlengkapan)|"
    r"minuman isotonik|toko raket|racket shop", re.I)
_RE_EO = re.compile(r"event organi[sz]er|\beo\b|penyelenggara (acara|event|turnamen)|"
                    r"\bliga\b|league|kejuaraan|federasi|asosiasi|pengcab|pengprov|"
                    r"\bpbsi\b|\bpssi\b|\bperbasi\b|\bpbvsi\b", re.I)
_RE_KLUB = re.compile(r"\bklub\b|\bclub\b|komunitas|community|perkumpulan|\bpb\s|"
                      r"\bssb\b|sekolah sepak ?bola|akademi|academy", re.I)


_KELOMPOK = {"futsal": "bola", "minisoccer": "bola", "sepakbola": "bola",
             "tenis": "raket", "pickleball": "raket", "squash": "raket",
             "basket": "basket", "voli": "basket"}


def kelompok_cabor(cabor):
    """Kelompok jenis lapangan: futsal + mini soccer = satu kelompok "bola"."""
    return {_KELOMPOK.get(c, c) for c in (cabor or []) if c in CABOR_SEWA}


def klasifikasi_segmen(kategori, nama="", cabor=None):
    """
    (nama_segmen, bobot, kebutuhan) untuk satu bisnis.

    Kategori Google Maps paling dipercaya; nama bisnis cadangan. Kontraktor &
    toko olahraga dicek lebih dulu supaya "Toko Futsal Sport" tidak dianggap
    venue futsal.
    """
    kat = str(kategori or "")
    nm = str(nama or "")
    kat_nama = f"{kat} {nm}"
    cabor = cabor if cabor is not None else deteksi_cabor(kat, nm)

    if _RE_KANAL.search(kat) or (_RE_KANAL.search(nm) and not _RE_VENUE.search(kat)):
        return SEG_KANAL
    if _RE_SPONSOR.search(kat) or (_RE_SPONSOR.search(nm) and not _RE_VENUE.search(kat)):
        return SEG_SPONSOR

    venue = bool(_RE_VENUE.search(kat)) or (bool(cabor) and not _RE_EO.search(kat)
                                            and not re.search(r"klub|club|komunitas", kat, re.I))
    if venue:
        if len(kelompok_cabor(cabor)) >= 2:
            return SEG_MULTI
        if _RE_PUSAT.search(kat_nama) and not cabor:
            return SEG_MULTI
        for seg in _PRIORITAS_SEGMEN:
            if any(_SEGMEN_DARI_CABOR.get(c) == seg for c in cabor):
                return seg
        if _RE_PUSAT.search(kat_nama):
            return SEG_MULTI
        return SEG_LAIN_CABOR

    if _RE_EO.search(kat_nama):
        return SEG_EO
    if _RE_KLUB.search(kat_nama):
        return SEG_KLUB
    if cabor:
        return _SEGMEN_DARI_CABOR.get(cabor[0], SEG_LAIN_CABOR)
    return SEG_LAINNYA


def _segmen_pilihan(nama):
    for s in SEGMEN:
        if s[0] == nama:
            return s
    return None


# ─── Pengecualian (dipakai scrapers/gmaps.py saat scraping) ───────────────────

KATEGORI_DIKECUALIKAN = (
    "sekolah, universitas, kampus, madrasah, pesantren, masjid, gereja, pura, vihara, "
    "kantor pemerintah, kantor kelurahan, kantor kecamatan, balai desa, taman, alun-alun, "
    "apartemen, perumahan, hotel, rumah sakit, klinik, apotek, rumah makan, restoran, "
    "toko bangunan, bengkel, dealer"
)

# Fasilitas umum yang tidak disewakan secara komersial.
_RE_FASUM = re.compile(
    r"lapangan (desa|rt|rw|kelurahan|kecamatan|umum|upacara|terbuka hijau|kampung)|"
    r"alun-?alun|\brth\b|ruang terbuka|\bsd ?n\b|\bsmp ?n\b|\bsma ?n\b|\bsmk ?n\b|"
    r"\bsdn\b|\bsmpn\b|\bsman\b|\bsmkn\b|lapangan (sd|smp|sma|smk)\b", re.I)


def daftar_kecualian(teks):
    """"a, b ,c" → ["a", "b", "c"] (huruf kecil, kosong dibuang)."""
    return [k.strip().lower() for k in str(teks or "").split(",") if k.strip()]


def dikecualikan(kategori, nama, daftar):
    """
    Alasan bila bisnis ini jelas bukan prospek Nexstadia, selain itu None.
    Signature sama dengan komponen.dikecualikan (dipanggil dari gmaps.py).

    Kategori yang ada di daftar tetap DILOLOSKAN bila nama bisnisnya jelas
    venue sewa — "Hotel X Padel Court" atau "Resto & Billiard" adalah venue.
    """
    nm = str(nama or "")
    if _RE_FASUM.search(nm):
        return "fasilitas umum / sekolah (tidak disewakan komersial)"
    kat = str(kategori or "").lower()
    if not kat or not daftar:
        return None
    kena = next((k for k in daftar if k in kat), None)
    if not kena:
        return None
    if deteksi_cabor(nm) or _RE_VENUE.search(nm):
        return None
    return f"kategori tidak relevan: {kategori}"


# ─── Sistem booking yang dipakai venue saat ini ───────────────────────────────

# Platform booking / manajemen venue pesaing. Dicocokkan per LABEL domain
# (bukan substring) dari URL website GMaps + seluruh tautan/iframe/script di
# halaman website venue — widget booking biasanya ditanam lewat iframe.
PLATFORM_PESAING = [
    ("AYO Indonesia", ("ayo.co.id",), ("ayo", "ayoindonesia")),
    ("GoSport", (), ("gosport", "gosportindonesia")),
    ("Gelora", (), ("gelora", "geloraapp")),
    ("Courtside", (), ("courtside", "courtsideapp")),
    ("Match Up", (), ("matchup", "matchupsport")),
    ("Book and Go", ("bookandgo.app",), ("bookandgo",)),
    ("Rezerv", ("rezerv.co",), ("rezerv",)),
    ("Playtomic", ("playtomic.io", "playtomic.com"), ("playtomic",)),
    ("Reclub", ("reclub.co",), ("reclub",)),
    ("majoo", ("majoo.id",), ("majoo",)),
    ("Nexstadia", ("nexstadia.com",), ("nexstadia",)),
]
# Alat booking "seadanya" — bukan sistem booking, tapi tanda venue sudah
# mencoba menerima pesanan tanpa chat.
ALAT_SEADANYA = [
    ("Google Form", ("forms.gle",), ()),
    ("Calendly", ("calendly.com",), ("calendly",)),
    ("Linktree/Link-in-bio", ("linktr.ee", "lynk.id", "linkin.bio", "bio.link",
                              "heylink.me", "beacons.ai", "taplink.cc", "msha.ke"), ()),
]
# Jejak payment gateway / plugin booking di website sendiri.
_HOST_PEMBAYARAN = ("midtrans.com", "xendit.co", "doku.com", "ipaymu.com", "tripay.co.id",
                    "duitku.com", "faspay.co.id", "espay.id", "stripe.com", "paypal.com",
                    "simplybook.me", "simplybook.it", "setmore.com", "youcanbook.me",
                    "bookingkoala.com", "skedda.com", "supersaas.com")
_RE_BOOKING_SENDIRI = re.compile(
    r"pilih (jadwal|lapangan|court|jam)|cek (jadwal|ketersediaan)|jadwal tersedia|"
    r"slot (tersedia|kosong)|availability|book now|booking online|reservasi online|"
    r"pesan sekarang|bayar (online|sekarang)|checkout", re.I)
_RE_BOOKING_WA = re.compile(r"booking (via|lewat|melalui) (wa|whatsapp)|reservasi (via|lewat) "
                            r"(wa|whatsapp)|hubungi (admin|kami) untuk booking|chat admin", re.I)

STATUS_MANUAL = "Manual (WA/telepon)"
STATUS_SEADANYA = "Link-in-bio / Form"
STATUS_PESAING = "Pakai platform pesaing"
STATUS_WEB_TANPA = "Website tanpa booking"
STATUS_WEB_BOOKING = "Website + booking sendiri"
STATUS_NEXSTADIA = "Sudah di Nexstadia"
STATUS_BELUM_TAHU = "Belum diketahui"
STATUS_BOOKING = [STATUS_MANUAL, STATUS_SEADANYA, STATUS_PESAING, STATUS_WEB_TANPA,
                  STATUS_WEB_BOOKING, STATUS_NEXSTADIA, STATUS_BELUM_TAHU]

# Poin "rasa sakit" (maks 25): makin manual, makin butuh Nexstadia.
_POIN_BOOKING = {
    STATUS_MANUAL: 25, STATUS_SEADANYA: 22, STATUS_WEB_TANPA: 19, STATUS_PESAING: 15,
    STATUS_BELUM_TAHU: 12, STATUS_WEB_BOOKING: 6, STATUS_NEXSTADIA: 0,
}


def _host(url):
    u = str(url or "").strip()
    if not u:
        return ""
    if not re.match(r"https?://", u, re.I):
        u = "https://" + u
    h = urllib.parse.urlparse(u).netloc.lower().split(":")[0]
    return h[4:] if h.startswith("www.") else h


def _cocok_host(host, domain, label):
    if not host:
        return False
    if any(host == d or host.endswith("." + d) for d in domain):
        return True
    # Label domain selain TLD: "app.gosport.id" → {"app", "gosport"}.
    bagian = host.split(".")
    inti = bagian[:-1] if len(bagian) > 1 else bagian
    if len(bagian) > 2 and bagian[-2] in ("co", "or", "ac", "go", "my", "web", "com"):
        inti = bagian[:-2]
    return any(lbl in inti for lbl in label)


def _cari_platform(hosts, daftar):
    ketemu = []
    for nama, domain, label in daftar:
        if any(_cocok_host(h, domain, label) for h in hosts):
            ketemu.append(nama)
    return ketemu


def deteksi_booking(row):
    """
    (status_booking, platform_booking) dari URL website GMaps, tautan sosmed,
    dan sinyal website yang dibaca run ini (`_web_hosts`, `_web_teks`).
    `platform_booking` = nama platform/alat dipisah koma ("" bila tidak ada).
    """
    web = str(row.get("website") or "").strip()
    hosts = {_host(web)} if web else set()
    hosts |= {_host(h) for h in (row.get("_web_hosts") or []) if h}
    hosts.discard("")
    teks = str(row.get("_web_teks") or "")
    path_web = web.lower()

    pesaing = _cari_platform(hosts, PLATFORM_PESAING)
    seadanya = _cari_platform(hosts, ALAT_SEADANYA)
    if "docs.google.com/forms" in path_web or re.search(r"docs\.google\.com/forms", teks):
        seadanya.append("Google Form")
    platform = list(dict.fromkeys(pesaing + seadanya))

    if "Nexstadia" in pesaing:
        return STATUS_NEXSTADIA, ", ".join(platform)
    if pesaing:
        return STATUS_PESAING, ", ".join(platform)

    from scrapers.enrich import klasifikasi_tautan, url_pinjaman  # impor malas
    jenis_web = klasifikasi_tautan(web) if web else ""
    punya_web_sendiri = bool(web) and jenis_web == "" and not url_pinjaman(web)
    if row.get("web_status") in ("mati", "error", "tidak_ada"):
        punya_web_sendiri = False   # website mati = booking pasti lewat chat
    web_dicek = "_web_teks" in row or "_web_hosts" in row
    web_hidup = row.get("web_status") == "aktif"

    if punya_web_sendiri and web_dicek and web_hidup:
        bayar = any(any(h == d or h.endswith("." + d) for d in _HOST_PEMBAYARAN)
                    for h in hosts)
        if bayar or (_RE_BOOKING_SENDIRI.search(teks) and not _RE_BOOKING_WA.search(teks)):
            return STATUS_WEB_BOOKING, ", ".join(platform)
        if seadanya:
            return STATUS_SEADANYA, ", ".join(platform)
        return STATUS_WEB_TANPA, ", ".join(platform)
    if seadanya or jenis_web == "linkinbio":
        if jenis_web == "linkinbio" and "Linktree/Link-in-bio" not in platform:
            platform.append("Linktree/Link-in-bio")
        return STATUS_SEADANYA, ", ".join(platform)
    if punya_web_sendiri and not web_dicek:
        return STATUS_BELUM_TAHU, ""
    # Tanpa website sungguhan (kosong / hanya IG / wa.me / website mati) = booking
    # dipastikan lewat chat.
    return STATUS_MANUAL, ", ".join(platform)


# ─── Sinyal operasional ───────────────────────────────────────────────────────

_RE_LAPANGAN = re.compile(
    r"\b(\d{1,2})\s*(?:unit\s*)?(lapangan|lap\.|court|courts|meja|table|tables|arena)\b", re.I)
_RE_LAPANGAN_ANGKA = re.compile(
    r"\b(dua|tiga|empat|lima|enam|tujuh|delapan|sembilan|sepuluh)\s+(lapangan|court|meja)\b", re.I)
_ANGKA_KATA = {"dua": 2, "tiga": 3, "empat": 4, "lima": 5, "enam": 6, "tujuh": 7,
               "delapan": 8, "sembilan": 9, "sepuluh": 10}

SINYAL = [
    ("F&B", r"\bcaf[eé]\b|\bkafe\b|coffee|\bkopi\b|\bresto\b|kantin|f ?& ?b|food court|"
            r"makanan|minuman|lounge"),
    ("Turnamen", r"turnamen|tournament|\bliga\b|league|\bcup\b|kejuaraan|sparring|fun match"),
    ("Member", r"\bmember(ship)?\b|langganan|paket bulanan"),
    ("Coaching", r"coach|pelatih|\bkelas\b|academy|akademi|sekolah sepak ?bola|\bssb\b|"
                 r"training|privat"),
    ("Mabar", r"mabar|main bareng|open play|fun game|drop[- ]?in"),
    ("24 jam", r"24 ?jam|buka 24|open 24|24 hours"),
]
_POLA_SINYAL = [(n, re.compile(p, re.I)) for n, p in SINYAL]


def jumlah_lapangan(*teks):
    """Perkiraan jumlah lapangan/meja dari nama & teks website, atau None."""
    terbesar = None
    for t in teks:
        t = str(t or "")
        for m in _RE_LAPANGAN.finditer(t):
            n = int(m.group(1))
            if 1 <= n <= 40:
                terbesar = max(terbesar or 0, n)
        for m in _RE_LAPANGAN_ANGKA.finditer(t):
            terbesar = max(terbesar or 0, _ANGKA_KATA[m.group(1).lower()])
    return terbesar


def deteksi_sinyal(*teks):
    gabung = " ".join(str(t or "") for t in teks)
    return [n for n, p in _POLA_SINYAL if p.search(gabung)]


# ─── Paket & fitur ────────────────────────────────────────────────────────────

# Nama & batas cabang mengikuti nexstadia.com/pricing. Setelah mengubahnya, tekan
# "Hitung ulang skor" di Leads Venue supaya lead lama ikut diperbarui.
PAKET_PROMO = "Promo Nexstadia"
PAKET_CUSTOM = "Paket Custom"
PAKET_NONVENUE = "-"
PAKET = [PAKET_PROMO, PAKET_CUSTOM]
CABANG_MAKS_PROMO = 2


def rekomendasi_paket(segmen, cabang):
    if segmen not in SEGMEN_VENUE:
        return PAKET_NONVENUE
    return PAKET_PROMO if cabang <= CABANG_MAKS_PROMO else PAKET_CUSTOM


def fitur_relevan(segmen, status_booking, sinyal, cabang, cabor):
    if segmen == SEG_EO[0]:
        return ["Modul turnamen (pendaftaran, bracket, live score)", "Venue rekanan"]
    if segmen == SEG_KLUB[0]:
        return ["Halaman Klub", "Join Mabar / open play", "Booking rutin di venue rekanan"]
    if segmen == SEG_SPONSOR[0]:
        return ["Paket sponsorship turnamen & komunitas"]
    if segmen == SEG_KANAL[0]:
        return ["Program rujukan pemilik venue baru"]
    fitur = []
    if status_booking in (STATUS_MANUAL, STATUS_SEADANYA, STATUS_WEB_TANPA, STATUS_BELUM_TAHU):
        fitur.append("Booking online 24 jam + QRIS/VA")
    elif status_booking == STATUS_PESAING:
        fitur.append("Web booking ber-brand sendiri, data pelanggan milik venue")
    if segmen == SEG_BILIAR[0] or "billiard" in (cabor or []) or "F&B" in sinyal:
        fitur.append("POS kasir terpadu (sewa + F&B)")
    if "Turnamen" in sinyal or segmen in (SEG_FUTSAL[0], SEG_MINISOCCER[0], SEG_PADEL[0],
                                          SEG_BADMINTON[0]):
        fitur.append("Turnamen: bracket & live score")
    if "Mabar" in sinyal or segmen in (SEG_PADEL[0], SEG_RAKET[0], SEG_BADMINTON[0]):
        fitur.append("Open play / Join Mabar")
    if "Member" in sinyal:
        fitur.append("Member & paket langganan")
    if cabang > 1:
        fitur.append("Multi-cabang & Multi-Venue Pass")
    fitur += ["Buku kas & laporan harian", "QR check-in"]
    return list(dict.fromkeys(fitur))[:5]


_MASALAH = {
    STATUS_MANUAL: "booking masih lewat chat WA/telepon, jadi rawan jadwal bentrok dan "
                   "slot kosong tidak terjual saat admin sedang tidak memegang HP",
    STATUS_SEADANYA: "booking lewat link-in-bio/form belum bisa cek slot kosong secara "
                     "langsung dan belum ada pembayaran otomatis",
    STATUS_WEB_TANPA: "sudah punya website, tapi pemain belum bisa langsung booking dan "
                      "bayar di sana",
    STATUS_PESAING: "booking sudah lewat platform pihak lain, sehingga brand dan data "
                    "pelanggan ikut di platform itu",
    STATUS_WEB_BOOKING: "sistem booking sudah ada, peluangnya di POS kasir, turnamen, dan "
                        "laporan keuangan dalam satu panel",
    STATUS_BELUM_TAHU: "cara booking belum terpantau, perlu ditanyakan saat kontak pertama",
    STATUS_NEXSTADIA: "sudah terdaftar di Nexstadia",
}


def masalah_utama(status_booking):
    return _MASALAH.get(status_booking, _MASALAH[STATUS_BELUM_TAHU])


# Pertanyaan pembuka untuk pesan ke luar. Cara booking hanya DUGAAN dari Google
# Maps & website, jadi ke calon pelanggan ia ditanyakan, tidak dinyatakan.
# (`_MASALAH` di atas tetap dipakai untuk catatan internal BD.)
_TANYA_UMUM = "Boleh saya tahu, booking di {nama} sekarang lewat chat atau sudah memakai aplikasi?"
_TANYA = {
    STATUS_MANUAL: _TANYA_UMUM,
    STATUS_SEADANYA: "Boleh saya tahu, setelah pemain mengisi link atau form booking di {nama}, "
                     "apakah slot dan pembayarannya masih dicek satu per satu?",
    STATUS_WEB_TANPA: "Boleh saya tahu, pengunjung website {nama} yang ingin booking biasanya "
                      "diarahkan ke mana?",
    STATUS_PESAING: "Boleh saya tahu, apakah data pelanggan dan riwayat booking {nama} sekarang "
                    "bisa diunduh sendiri?",
    STATUS_WEB_BOOKING: "Boleh saya tahu, apakah kasir dan sewa lapangan di {nama} masih dicatat "
                        "terpisah?",
    STATUS_BELUM_TAHU: _TANYA_UMUM,
}


def pertanyaan_pembuka(status_booking, nama):
    return _TANYA.get(status_booking, _TANYA_UMUM).replace("{nama}", nama)


# ─── Kontak ───────────────────────────────────────────────────────────────────
from scrapers.kontak import punya_email, punya_wa, rapikan_kontak  # noqa: E402


def _ada(row, kolom):
    return bool(str(row.get(kolom) or "").strip())


def _daftar(nilai):
    if isinstance(nilai, (list, tuple, set)):
        return [str(x) for x in nilai if str(x).strip()]
    return [x.strip() for x in str(nilai or "").split(",") if x.strip()]


# ─── Skor prioritas ───────────────────────────────────────────────────────────

def nilai_lead(row, jumlah_cabang=1):
    """
    Hitung segmen, cabor, status booking, paket, dan skor 0-100; tempelkan ke
    row dan kembalikan row.

      FIT      (maks 30) — seberapa pas venue ini dengan produk Nexstadia
      BOOKING  (maks 25) — makin manual cara booking-nya, makin butuh
      KONTAK   (maks 25) — WA seluler, email, Instagram
      SKALA    (maks 20) — ulasan, rating, cabang, jumlah lapangan, multi-cabor
    """
    rapikan_kontak(row)
    nama = row.get("nama_bisnis") or ""
    kategori = row.get("kategori") or ""
    web_teks = str(row.get("_web_teks") or "")
    web_dicek = "_web_teks" in row or "_web_hosts" in row

    # Cabor: dihitung ulang dari nama/kategori; website hanya bila dibuka run ini,
    # selain itu cabor lama (dari DB) digabung supaya tidak menyusut.
    cabor = deteksi_cabor(kategori, nama, web_teks=web_teks)
    if not web_dicek:
        cabor = list(dict.fromkeys(cabor + [c for c in _daftar(row.get("cabor"))
                                            if c in LABEL_CABOR]))

    dikunci = {k.strip() for k in str(row.get("kolom_dikunci") or "").split(",")}
    pilihan = _segmen_pilihan(row.get("segmen")) if "segmen" in dikunci else None
    seg, bobot, butuh = pilihan or klasifikasi_segmen(kategori, nama, cabor)
    row["segmen"] = seg
    row["cabor"] = ", ".join(cabor)
    venue = seg in SEGMEN_VENUE

    # Status booking: website yang tidak dibuka run ini → status lama dipertahankan
    # (kecuali status lama memang belum ada).
    status, platform = deteksi_booking(row)
    if not web_dicek and status == STATUS_BELUM_TAHU and row.get("status_booking"):
        status = row["status_booking"]
        platform = row.get("platform_booking") or platform
    row["status_booking"] = status
    row["platform_booking"] = platform

    lap = jumlah_lapangan(nama, web_teks)
    if lap is None and not web_dicek:
        try:
            lap = int(row.get("jumlah_lapangan")) if row.get("jumlah_lapangan") else None
        except (TypeError, ValueError):
            lap = None
    row["jumlah_lapangan"] = lap

    sinyal = deteksi_sinyal(nama, kategori, web_teks, row.get("jam_operasional"))
    if not web_dicek:
        sinyal = list(dict.fromkeys(sinyal + _daftar(row.get("sinyal_venue"))))
    row["sinyal_venue"] = ", ".join(sinyal)

    alasan = []
    # FIT — venue cabor inti dapat bobot penuh; cabor sewa lain sedikit dikurangi.
    fit = bobot
    if venue and not (set(cabor) & CABOR_INTI) and seg != SEG_MULTI[0]:
        fit = max(fit - 4, 8)

    # BOOKING — hanya relevan untuk venue.
    booking = _POIN_BOOKING.get(status, 12) if venue else 8
    if venue:
        alasan.append(status.lower() + (f" ({platform})" if platform else ""))

    # KONTAK
    kontak = 0
    if punya_wa(row):
        dari_web = not scoring.nomor_wa_valid(row.get("telepon"))
        kontak += 13 if dari_web else 16
        alasan.append("WA dari website" if dari_web else "WA seluler")
    elif _ada(row, "telepon"):
        kontak += 4
        alasan.append("hanya telepon kantor")
    if punya_email(row):
        kontak += 6
        alasan.append("email tersedia")
    if _ada(row, "instagram"):
        kontak += 3
    kontak = min(kontak, 25)

    # SKALA
    skala = 0
    ulasan = scoring._bulat(row.get("jumlah_ulasan"), 0)
    rating = scoring._angka(row.get("rating"), 0.0)
    if ulasan >= 500:
        skala += 8
    elif ulasan >= 150:
        skala += 6
    elif ulasan >= 40:
        skala += 4
    elif ulasan > 0:
        skala += 2
    if ulasan:
        alasan.append(f"{ulasan} ulasan")
    if rating >= 4.5 and ulasan >= 20:
        skala += 2
    cabang = int(jumlah_cabang or 1)
    if cabang > 1:
        skala += 4
        alasan.append(f"{cabang} cabang")
    if lap and lap >= 4:
        skala += 3
        alasan.append(f"±{lap} lapangan/meja")
    elif lap and lap >= 2:
        skala += 1
    multi = seg == SEG_MULTI[0] or len(kelompok_cabor(cabor)) >= 2
    if multi:
        skala += 2
    if "24 jam" in sinyal or "F&B" in sinyal:
        skala += 1
    skala = min(skala, 20)

    total = int(round(fit + booking + kontak + skala))
    if status == STATUS_NEXSTADIA:
        total = min(total, 20)
        alasan.insert(0, "sudah terdaftar di Nexstadia")
    if scoring.bisnis_tutup(row.get("status_buka")):
        total = 0
        alasan = [str(row.get("status_buka"))]

    paket = rekomendasi_paket(seg, cabang)
    fitur = fitur_relevan(seg, status, sinyal, cabang, cabor)
    row["paket_rekomendasi"] = paket
    row["fitur_relevan"] = "; ".join(fitur)

    row["skor_pembeli"] = max(0, min(total, 100))
    row["tier"] = (TIER_TINGGI if total >= 70 else
                   TIER_SEDANG if total >= 50 else TIER_RENDAH)
    if venue:
        pitch = (f"Masalah: {masalah_utama(status)}. Tawarkan: {', '.join(fitur[:3])}."
                 + (f" Paket: {paket}." if paket != PAKET_NONVENUE else ""))
    else:
        pitch = f"Peluang: {butuh}."
    row["alasan_pitch"] = pitch + (f" ({', '.join(alasan)})" if alasan else "")
    row["skor_popularitas"] = scoring.skor_popularitas(row.get("rating"),
                                                       row.get("jumlah_ulasan"))
    return row


# ─── Kolom ────────────────────────────────────────────────────────────────────

# Kolom khusus ruang nexstadia (ditambahkan ke tabel businesses oleh db.py).
KOLOM_DB = {
    "cabor":             "TEXT",
    "status_booking":    "TEXT",
    "platform_booking":  "TEXT",
    "jumlah_lapangan":   "INTEGER",
    "paket_rekomendasi": "TEXT",
    "fitur_relevan":     "TEXT",
    "sinyal_venue":      "TEXT",
    # Saringan "Lead Siap BD" (db_nexstadia.saring_kualitas): 1 = layak langsung
    # dihubungi BD; selain itu alasannya di alasan_belum_siap.
    "siap_bd":           "INTEGER DEFAULT 0",
    "alasan_belum_siap": "TEXT",
    # BD pemilik lead (diisi user, tidak pernah ditimpa scraping — db.KOLOM_MILIK_USER).
    "bd":                "TEXT",
    "bd_diklaim":        "TEXT",
    # Review manusia sesudah AI, sebelum lead dihubungi (db_nexstadia.review).
    "status_review":     "TEXT",
    "catatan_review":    "TEXT",
    "direview_oleh":     "TEXT",
    "tanggal_review":    "TEXT",
    # Diisi manual oleh user — scraper tidak pernah menghasilkan dua kolom ini,
    # jadi scraping ulang tidak menimpanya.
    "linkedin_pic":      "TEXT",   # profil LinkedIn pengambil keputusan
    "izin_wa":           "TEXT",   # "2026-12-23 (Nama BD)" = kapan & siapa mencatat izin
}

COLUMN_ORDER = [
    "nama_bisnis", "segmen", "cabor", "kategori", "skor_pembeli", "tier",
    "status_booking", "platform_booking", "paket_rekomendasi", "fitur_relevan",
    "jumlah_lapangan", "sinyal_venue",
    "telepon", "whatsapp_link", "whatsapp_lain", "email", "email_lain",
    "website_utama", "instagram", "facebook", "tiktok", "youtube",
    "alamat", "kota", "area_pencarian", "rating", "jumlah_ulasan",
    "jam_operasional", "status_buka", "alasan_pitch",
    "status_leads", "tanggal_dihubungi", "tanggal_follow_up", "bd",
    "nama_pic", "linkedin_pic", "catatan", "koordinat", "source_url",
]

KOLOM_TERSEMBUNYI = {
    "web_status", "web_https", "web_mobile", "web_load_ms", "web_platform",
    "web_tahun_update", "web_ada_pixel", "web_ada_toko", "web_final_url",
    "jasa_utama", "jalur", "jasa_pendukung", "sudah_diklaim", "jumlah_foto",
    "rentang_harga", "lolos_filter", "proposal_file", "proposal_tanggal",
    "proposal_nomor", "kanal_kontak", "last_checked_at", "times_seen", "website",
    "whatsapp_web", "tokopedia", "shopee", "marketplace_lain", "linkedin",
    "siap_bd", "alasan_belum_siap", "bd_diklaim", "nama_sapaan", "email_valid",
    "status_review", "catatan_review", "direview_oleh", "tanggal_review", "izin_wa",
}

KOLOM_EXPORT = [
    ("nama_bisnis", "Nama Venue / Bisnis", "Identitas"),
    ("segmen", "Segmen", "Identitas"),
    ("cabor", "Cabor", "Identitas"),
    ("kategori", "Kategori GMaps", "Identitas"),
    ("tier", "Prioritas", "Identitas"),
    ("skor_pembeli", "Skor", "Identitas"),
    ("status_booking", "Cara Booking Sekarang", "Peluang"),
    ("platform_booking", "Platform / Alat Booking", "Peluang"),
    ("paket_rekomendasi", "Paket Disarankan", "Peluang"),
    ("fitur_relevan", "Fitur yang Ditawarkan", "Peluang"),
    ("jumlah_lapangan", "Perkiraan Lapangan/Meja", "Peluang"),
    ("sinyal_venue", "Sinyal Venue", "Peluang"),
    ("alasan_pitch", "Alasan & Pitch", "Peluang"),
    ("siap_bd", "Siap BD (1=ya)", "Kualitas"),
    ("alasan_belum_siap", "Alasan Belum Siap", "Kualitas"),
    ("status_review", "Status Review", "Kualitas"),
    ("direview_oleh", "Direview Oleh", "Kualitas"),
    ("tanggal_review", "Tanggal Review", "Kualitas"),
    ("catatan_review", "Catatan Review", "Kualitas"),
    ("bd", "BD Pemilik", "CRM"),
    ("bd_diklaim", "Tanggal Diklaim BD", "CRM"),
    ("_nomor_wa", "Nomor WA", "Kontak"),
    ("whatsapp_link", "Link WA", "Kontak"),
    ("whatsapp_lain", "WA Lain", "Kontak"),
    ("telepon", "Telepon", "Kontak"),
    ("email", "Email", "Kontak"),
    ("email_lain", "Email Lain", "Kontak"),
    ("nama_pic", "Nama PIC", "Kontak"),
    ("linkedin_pic", "LinkedIn PIC", "Kontak"),
    ("izin_wa", "Izin WA Dicatat", "Kontak"),
    ("website_utama", "Website", "Online"),
    ("instagram", "Instagram", "Online"),
    ("facebook", "Facebook", "Online"),
    ("tiktok", "TikTok", "Online"),
    ("youtube", "YouTube", "Online"),
    ("alamat", "Alamat", "Lokasi"),
    ("kota", "Kota", "Lokasi"),
    ("area_pencarian", "Area Pencarian", "Lokasi"),
    ("koordinat", "Koordinat", "Lokasi"),
    ("source_url", "Link Google Maps", "Lokasi"),
    ("rating", "Rating", "Google Maps"),
    ("jumlah_ulasan", "Jumlah Ulasan", "Google Maps"),
    ("jam_operasional", "Jam Operasional", "Google Maps"),
    ("status_leads", "Status", "CRM"),
    ("tanggal_dihubungi", "Tanggal Dihubungi", "CRM"),
    ("tanggal_follow_up", "Follow-up", "CRM"),
    ("catatan", "Catatan", "CRM"),
    ("first_seen_at", "Pertama Ditemukan", "CRM"),
]

PRESET_EXPORT = {
    "nama_wa": ["nama_bisnis", "_nomor_wa"],
    "nama_wa_email": ["nama_bisnis", "_nomor_wa", "email"],
    "sales": ["nama_bisnis", "segmen", "cabor", "kota", "_nomor_wa", "email",
              "instagram", "status_booking", "platform_booking", "paket_rekomendasi",
              "fitur_relevan", "skor_pembeli", "tier", "bd", "status_leads"],
    "kontak": ["nama_bisnis", "segmen", "_nomor_wa", "telepon", "email",
               "website_utama", "instagram", "alamat", "kota"],
    "lengkap": [k for k, _, _ in KOLOM_EXPORT],
}

# ─── Status CRM ───────────────────────────────────────────────────────────────
# "Email Terkirim" / "WA Terkirim" mengisi tanggal dihubungi & follow-up otomatis
# (db.update_crm); "Deal" / "Tidak Tertarik" / "Jangan Hubungi" menutup lead.
STATUS_BELUM = "Belum Dihubungi"
STATUS_LINKEDIN = "Undangan LinkedIn Terkirim"
STATUS_PILIHAN = [
    STATUS_BELUM, STATUS_LINKEDIN, "WA Terkirim", "Email Terkirim", "Follow-up 1", "Follow-up 2",
    "Membalas", "Demo Dijadwalkan", "Trial / Voucher", "Deal",
    "Tidak Tertarik", "Jangan Hubungi",
]
STATUS_SELESAI = ("Deal", "Tidak Tertarik", "Jangan Hubungi")
STATUS_TANPA_EXPORT = ("Jangan Hubungi",)
# Status yang berarti "pesan sudah dikirim" — hanya untuk lead yang disetujui.
STATUS_KIRIM = (STATUS_LINKEDIN, "WA Terkirim", "Email Terkirim", "Follow-up 1", "Follow-up 2")

# ─── Review manusia ───────────────────────────────────────────────────────────
# Alur: bot mengumpulkan → AI meninjau → user/BD menyetujui → baru dihubungi.
# Teksnya harus sama dengan yang dipakai db._sql_tab (tab review & ditolak).
REVIEW_BELUM = "Belum direview"
REVIEW_OK = "Disetujui"
REVIEW_TOLAK = "Ditolak"
STATUS_REVIEW = (REVIEW_BELUM, REVIEW_OK, REVIEW_TOLAK)


def lead_manual(row):
    return str(row.get("place_key") or "").startswith("manual:")


def sudah_disetujui(row):
    """Lead yang diinput manual sudah pasti dilihat manusia, kecuali kemudian ditolak."""
    status = row.get("status_review") or REVIEW_BELUM
    return status == REVIEW_OK or (status == REVIEW_BELUM and lead_manual(row))


def alasan_tahan_kontak(row):
    """Kenapa lead ini belum boleh dihubungi ("" = boleh)."""
    if row.get("status_review") == REVIEW_TOLAK:
        return "Lead ini ditolak saat review. Kembalikan ke review dulu bila ingin dihubungi."
    # Lead yang sudah terlanjur dihubungi tetap bisa di-follow-up.
    if sudah_disetujui(row) or str(row.get("tanggal_dihubungi") or "").strip():
        return ""
    return "Lead ini belum disetujui. Periksa dan tekan Setujui dulu sebelum menghubungi."


# ─── Template pesan WA & email ────────────────────────────────────────────────
# Bentuk hasil sama dengan pesan_web.isi_pesan, jadi popup Email/WA yang sama
# (static/js/email-popup.js) dipakai. Teks bawaan = titik awal; diedit user di
# "Pengaturan pesan" Leads Nexstadia dan disimpan di nexstadia.db.

PLACEHOLDER_PESAN = {
    "nama": "nama venue",
    "sapaan": "Bapak/Ibu, atau nama PIC bila diisi",
    "cabor": "cabor venue (mis. futsal & mini soccer)",
    "kota": "kota venue",
    "tanya": "pertanyaan pembuka sesuai cara booking yang terdeteksi",
    "masalah": "dugaan masalah booking (catatan internal, sebaiknya tidak dikirim)",
    "fitur": "fitur Nexstadia yang paling relevan",
    "paket": "paket yang disarankan",
    "pengirim": "nama Anda",
    "jabatan": "jabatan Anda",
    "wa_pengirim": "nomor WA Anda",
    "email_pengirim": "email Anda",
    "link_demo": "link demo / jadwal presentasi",
    "voucher": "kode voucher subsidi lisensi",
}
# Catatan: bila lead punya BD pemilik yang terdaftar di "Tim BD", {pengirim},
# {wa_pengirim}, dan {email_pengirim} otomatis memakai data BD itu.

PESAN_BAWAAN = {
    "pengirim": "",
    "jabatan": "Business Development",
    "wa_pengirim": "",
    "email_pengirim": "",
    "link_demo": "https://nexstadia.com/pricing",
    "voucher": "",
    # Undangan LinkedIn: batas 200 karakter SETELAH terisi (dicek periksa_pesan).
    "tpl_li_undangan": (
        "Halo {sapaan}, saya {pengirim} dari Nexstadia, sistem booking venue olahraga. "
        "Saya ingin bertanya soal cara {nama} mengatur jadwal. Boleh terhubung?"),
    "tpl_li_pesan": (
        "Terima kasih sudah menerima undangan saya, {sapaan}.\n\n"
        "{tanya}\n\n"
        "Kalau sudah berjalan lancar, tidak apa-apa. Kalau belum, saya bisa tunjukkan cara "
        "kerja Nexstadia lewat video call 15 menit."),
    "tpl_wa": (
        "Halo {sapaan}, saya {pengirim} dari Nexstadia, sistem booking venue olahraga.\n\n"
        "{tanya}\n\n"
        "Kalau sedang mencari cara yang lebih rapi, saya bisa kirimkan contoh tampilannya. "
        "Kalau tidak perlu, cukup balas \"tidak\" dan saya tidak akan menghubungi lagi."),
    "tpl_email_subject": "Pertanyaan untuk {nama}",
    "tpl_email": (
        "Selamat siang {sapaan},\n\n"
        "Saya {pengirim}, {jabatan} di Nexstadia (PT Nexa Teknologi Group). Saya menemukan "
        "{nama} saat mencari venue {cabor} di {kota}.\n\n"
        "{tanya}\n\n"
        "Saya bertanya karena Nexstadia membuat sistem booking untuk venue olahraga: pemain "
        "melihat slot kosong dan membayar lewat QRIS atau virtual account, pengelola "
        "memantaunya di satu panel. Kalau ini sedang jadi urusan di {nama}, saya bisa "
        "tunjukkan lewat video call 15 menit.\n\n"
        "Kalau bukan Anda yang mengurus operasional, boleh saya tahu siapa yang tepat "
        "dihubungi?\n\n"
        "Salam,\n{pengirim}\n{jabatan}, Nexstadia\nWA {wa_pengirim}\n{email_pengirim}\n\n"
        "Jika penawaran ini tidak relevan, cukup balas email ini dan kami tidak akan "
        "menghubungi kembali."),
    "tpl_fu1": (
        "Selamat siang {sapaan},\n\n"
        "Saya menindaklanjuti pesan saya beberapa hari lalu soal booking di {nama}. Kalau "
        "lebih mudah melihat langsung, saya bisa tunjukkan halaman booking dan panel "
        "kasirnya memakai venue contoh.\n\n"
        "Salam,\n{pengirim}"),
    "tpl_fu2": (
        "Selamat siang {sapaan},\n\n"
        "Ini pesan terakhir saya soal ini, supaya tidak mengganggu. Kalau suatu saat "
        "{nama} ingin mencoba booking online dan POS kasir, hubungi saya di WA "
        "{wa_pengirim}. {voucher}\n\n"
        "Semoga venuenya makin ramai.\n\n"
        "Salam,\n{pengirim}\nNexstadia"),
    "tpl_wa_nonvenue": (
        "Halo {sapaan} {nama}, perkenalkan saya {pengirim} dari Nexstadia, platform "
        "booking venue olahraga dan turnamen.\n\n"
        "Kami sedang membuka kerja sama untuk {fitur}. Boleh saya kirimkan detailnya?"),
}

URUTAN_PESAN = ("pembuka", "fu1", "fu2", "wa")

_KOSONG_PESAN = {
    "pengirim": "[isi nama Anda]",
    "wa_pengirim": "[isi nomor WA]",
    "email_pengirim": "[isi email]",
}
_RE_KOSONG = re.compile(r"\[isi [^\]]+\]")

# ─── Pemeriksa pesan ──────────────────────────────────────────────────────────
# Batas karakter setelah template terisi. 200 = batas catatan undangan LinkedIn
# akun gratis; sisanya batas kewajaran supaya pesan pertama tetap singkat.
BATAS_PESAN = {"li_undangan": 200, "li_pesan": 600, "pembuka": 1100,
               "fu1": 600, "fu2": 600, "wa": 500}
_FRASA_GENERIK = ("solusi terbaik", "solusi inovatif", "solusi tepat", "terdepan", "terpercaya",
                  "nomor satu", "revolusioner", "terobosan", "era digital",
                  "transformasi digital", "tingkatkan bisnis anda", "potensi maksimal",
                  "level berikutnya", "next level", "game changer", "seamless")
_FRASA_KLAIM = ("sudah memakai nexstadia", "dari pantauan kami", "dipercaya oleh")


def periksa_pesan(kunci, teks, nama=""):
    """Catatan sebelum pesan dikirim: terlalu panjang, bagian kosong, frasa generik, klaim."""
    teks = str(teks or "")
    # Nama venue dikecualikan ("Next Level Futsal" bukan kalimat promosi).
    kecil = teks.lower().replace(nama.lower(), " ") if nama else teks.lower()
    catatan = []
    batas = BATAS_PESAN.get(kunci)
    if batas and len(teks) > batas:
        catatan.append(f"terlalu panjang ({len(teks)} dari maks {batas} karakter)")
    kosong = sorted(set(_RE_KOSONG.findall(teks) + re.findall(r"\{[a-z_]+\}", teks)))
    if kosong:
        catatan.append("belum terisi: " + ", ".join(kosong))
    generik = [f for f in _FRASA_GENERIK if f in kecil]
    if generik:
        catatan.append("kalimat promosi generik: " + ", ".join(generik))
    klaim = [f for f in _FRASA_KLAIM if f in kecil]
    if klaim:
        catatan.append("klaim yang perlu bukti: " + ", ".join(klaim))
    return catatan


class _Isian(dict):
    def __missing__(self, kunci):
        return "{" + kunci + "}"


def _label_cabor(row):
    lbl = [LABEL_CABOR.get(c, c).lower() for c in _daftar(row.get("cabor"))]
    return _gabung_kata(lbl[:3]) or "olahraga"


def _gabung_kata(daftar):
    """["a"] → "a"; ["a", "b"] → "a dan b"; ["a", "b", "c"] → "a, b, dan c"."""
    if len(daftar) <= 1:
        return "".join(daftar)
    if len(daftar) == 2:
        return " dan ".join(daftar)
    return ", ".join(daftar[:-1]) + ", dan " + daftar[-1]


def daftar_bd(teks):
    """
    "Nama | 08xx | email" per baris (WA & email opsional) → [{nama, wa, email}].
    Dipakai pemilih BD di Leads Venue dan identitas pengirim di template pesan.
    """
    hasil = []
    for baris in str(teks or "").splitlines():
        bagian = [b.strip() for b in baris.split("|")]
        if not bagian or not bagian[0]:
            continue
        hasil.append({"nama": bagian[0][:40],
                      "wa": bagian[1] if len(bagian) > 1 else "",
                      "email": bagian[2] if len(bagian) > 2 else ""})
    # Nama dobel: yang pertama dipakai.
    unik = {}
    for b in hasil:
        unik.setdefault(b["nama"].lower(), b)
    return list(unik.values())


def isi_pesan(row, atur):
    """
    {pembuka, fu1, fu2, wa, li_undangan, li_pesan} → {judul, subject, catatan, isi,
    sisa, periksa} untuk satu lead. Bagian `li_*` ditampilkan di popup LinkedIn
    halaman Leads, bukan di popup Email/WA (lihat URUTAN_PESAN).
    """
    # Lead yang sudah dimiliki BD: tanda tangan memakai nama/WA/email BD itu.
    bd = next((b for b in daftar_bd(atur.get("daftar_bd"))
               if b["nama"].lower() == str(row.get("bd") or "").strip().lower()), None)
    if bd:
        atur = dict(atur, pengirim=bd["nama"], wa_pengirim=bd["wa"] or atur.get("wa_pengirim"),
                    email_pengirim=bd["email"] or atur.get("email_pengirim"))
    pic = str(row.get("nama_pic") or "").strip()
    # Template sudah menyebut "booking 24 jam + QRIS/VA" sendiri — fitur itu tidak
    # diulang di {fitur}. Huruf pertama dikecilkan karena dipakai di tengah kalimat.
    fitur = [f.strip() for f in str(row.get("fitur_relevan") or "").split(";")
             if f.strip() and not f.strip().lower().startswith("booking online")]
    fitur = [f[0].lower() + f[1:] if f[:3] not in ("POS", "QR ") else f for f in fitur]
    venue = row.get("segmen") in SEGMEN_VENUE
    isian = _Isian({
        "nama": str(row.get("nama_sapaan") or row.get("nama_bisnis") or "").strip()
                or "venue Anda",
        "sapaan": pic or "Bapak/Ibu",
        "cabor": _label_cabor(row),
        "kota": str(row.get("kota") or row.get("area_pencarian") or "lokasi Anda").strip(),
        "masalah": masalah_utama(row.get("status_booking")),
        "tanya": "",
        "fitur": _gabung_kata(fitur[:3]) or "POS kasir dan laporan harian",
        "paket": (row.get("paket_rekomendasi")
                  if row.get("paket_rekomendasi") not in (None, "", PAKET_NONVENUE)
                  else PAKET_PROMO),
        "jabatan": str(atur.get("jabatan") or "").strip() or "Business Development",
        "link_demo": str(atur.get("link_demo") or "").strip() or "https://nexstadia.com/pricing",
    })
    isian["tanya"] = (
        pertanyaan_pembuka(row.get("status_booking"), isian["nama"]) if venue else
        f"Kami sedang membuka kerja sama untuk {isian['fitur']}. Apakah ini relevan untuk "
        f"{isian['nama']}?")
    v = str(atur.get("voucher") or "").strip()
    isian["voucher"] = (f"Kode voucher subsidi lisensi untuk {isian['nama']}: {v}." if v else "")
    for k in ("pengirim", "wa_pengirim", "email_pengirim"):
        isian[k] = str(atur.get(k) or "").strip() or _KOSONG_PESAN[k]

    def isi(tpl):
        teks = str(tpl or "").format_map(isian)
        return re.sub(r"[ \t]+\n", "\n", teks).strip()

    subjek = isi(atur.get("tpl_email_subject"))
    hasil = {
        "pembuka": {"judul": "Email Pembuka", "subject": subjek, "catatan": "",
                    "isi": isi(atur.get("tpl_email"))},
        "fu1": {"judul": "Follow-up H+3", "subject": "Re: " + subjek,
                "catatan": "Kirim sebagai balasan di thread yang sama.",
                "isi": isi(atur.get("tpl_fu1"))},
        "fu2": {"judul": "Follow-up H+7", "subject": "Re: " + subjek, "catatan": "",
                "isi": isi(atur.get("tpl_fu2"))},
        "wa": {"judul": "WhatsApp", "subject": "",
               "catatan": (f"Izin WA dicatat {row['izin_wa']}." if row.get("izin_wa") else
                           "⚠ Izin WA belum dicatat. Minta izin lewat LinkedIn, email, atau "
                           "telepon dulu, lalu centang \"Izin WA\" di baris lead."),
               "isi": isi(atur.get("tpl_wa") if venue else atur.get("tpl_wa_nonvenue"))},
        "li_undangan": {"judul": "Undangan", "subject": "", "catatan": "",
                        "isi": isi(atur.get("tpl_li_undangan"))},
        "li_pesan": {"judul": "Pesan setelah diterima", "subject": "", "catatan": "",
                     "isi": isi(atur.get("tpl_li_pesan"))},
    }
    for k, b in hasil.items():
        b["sisa"] = sorted(set(_RE_KOSONG.findall(b["subject"] + "\n" + b["isi"])))
        b["periksa"] = periksa_pesan(k, b["isi"], isian["nama"])
        # "Belum terisi" sudah punya tempat sendiri di popup (`sisa`).
        lain = [p for p in b["periksa"] if not p.startswith("belum terisi")]
        if lain:
            b["catatan"] = (b["catatan"] + " Periksa: " + "; ".join(lain) + ".").strip()
    return hasil


# ─── Saringan "Lead Siap BD" ──────────────────────────────────────────────────
# Lead yang sampai ke BD harus aman dihubungi dan benar-benar potensial. Aturan
# per baris di sini; aturan antar-baris (nomor WA dipakai beberapa listing) di
# db_nexstadia.saring_kualitas.

SKOR_MIN_SIAP = 50
_NAMA_GENERIK = {"lapangan", "lapangan futsal", "lapangan badminton", "lapangan basket",
                 "lapangan voli", "lapangan tenis", "lapangan padel", "futsal", "badminton",
                 "billiard", "biliar", "gor", "sport center", "lapangan bola",
                 "lapangan mini soccer", "mini soccer", "padel"}


def alasan_ai(row):
    """Kenapa lead belum lolos validasi AI ("" = lolos, atau lead manual)."""
    status_ai = row.get("ai_status")
    if status_ai == "valid" or lead_manual(row):
        return ""
    if status_ai == "ragu":
        return "AI ragu: " + str(row.get("ai_alasan") or "")[:120]
    return "AI: tidak valid" if status_ai == "tidak_valid" else "belum dicek AI"


def alasan_belum_siap(row, skor_min=SKOR_MIN_SIAP, wajib_ai=False):
    """
    Daftar alasan lead ini BELUM layak diserahkan ke BD (kosong = siap).

    `wajib_ai` (keputusan user 2026-12-18): lead hanya siap bila validasi AI
    menilainya "valid" — lead manual yang diinput BD sendiri dikecualikan.
    Sesudah itu lead masih harus disetujui user/BD (keputusan user 2026-12-23).
    """
    from scrapers.kontak import punya_email as _email, punya_wa as _wa
    alasan = []
    if wajib_ai and alasan_ai(row):
        alasan.append(alasan_ai(row))
    if row.get("status_review") == REVIEW_TOLAK:
        catatan = str(row.get("catatan_review") or "").strip()
        alasan.append("ditolak saat review" + (f": {catatan[:120]}" if catatan else ""))
    elif not sudah_disetujui(row):
        alasan.append("belum disetujui user/BD")
    if row.get("hasil_kontak") in ("nomor_salah", "bukan_usaha", "tidak_relevan"):
        alasan.append("ditandai BD: " + str(row.get("hasil_kontak")).replace("_", " "))
    seg = row.get("segmen")
    if seg not in SEGMEN_VENUE:
        alasan.append("bukan pemilik venue (kelola sebagai mitra)")
    if row.get("status_booking") == STATUS_NEXSTADIA:
        alasan.append("sudah memakai Nexstadia")
    if not (_wa(row) or _email(row) or str(row.get("linkedin_pic") or "").strip()):
        alasan.append("tidak ada WhatsApp seluler / email yang valid / LinkedIn PIC")
    nama = re.sub(r"[^a-z0-9 ]", "", str(row.get("nama_bisnis") or "").lower()).strip()
    if len(nama) < 4 or nama in _NAMA_GENERIK:
        alasan.append("nama generik (tidak jelas venue mana)")
    if _RE_FASUM.search(str(row.get("nama_bisnis") or "")):
        alasan.append("fasilitas umum / sekolah")
    ulasan = scoring._bulat(row.get("jumlah_ulasan"), 0)
    # Lead manual diinput BD sendiri — sudah pasti venue nyata.
    if (not str(row.get("place_key") or "").startswith("manual:")
            and row.get("rating") in (None, "", 0) and not ulasan
            and not str(row.get("instagram") or "").strip()
            and not str(row.get("website_utama") or "").strip()):
        alasan.append("listing belum terbukti aktif (tanpa ulasan, IG, maupun website)")
    if scoring.bisnis_tutup(row.get("status_buka")):
        alasan.append("tutup")
    if int(row.get("skor_pembeli") or 0) < int(skor_min or 0):
        alasan.append(f"skor < {int(skor_min)}")
    if row.get("status_leads") in ("Tidak Tertarik", "Jangan Hubungi"):
        alasan.append(f"status {row.get('status_leads')}")
    return alasan
