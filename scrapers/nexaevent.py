"""
scrapers/nexaevent.py — Intelijen calon mitra vendor untuk Nexa Event.

Target: vendor acara yang diajak kerja sama sebagai rekanan — MUA, dekorasi,
venue/gedung, wedding organizer/EO, catering, foto & video, florist, sound &
lighting, rental tenda, busana pengantin, MC & hiburan, undangan & souvenir.

Sumber lead:
  • Google Maps (mesin scrapers/gmaps.py, profil "nexaevent") — rating bintang
    & jumlah ulasan jadi bukti reputasi utama
  • Threads (scrapers/threads.py) — followers, bio, link, kontak di bio

Setiap lead WAJIB direview manusia sebelum dihubungi (`status_review`):
"Belum direview" → "Disetujui" / "Ditolak". Tombol WA/email di halaman Review
baru aktif setelah disetujui.

Skor 0-100 = FIT kategori (maks 28) + REPUTASI (maks 35: bintang & ulasan Maps,
atau followers Threads) + KONTAK (maks 25) + PORTOFOLIO (maks 12).
"""
import re

from scrapers import scoring

TIER_TINGGI = "Tinggi"
TIER_SEDANG = "Sedang"
TIER_RENDAH = "Rendah"
URUTAN_TIER = [TIER_TINGGI, TIER_SEDANG, TIER_RENDAH]

SUMBER_MAPS = "Google Maps"
SUMBER_THREADS = "Threads"
SUMBER_MANUAL = "Manual"

# ─── Kategori vendor ──────────────────────────────────────────────────────────
# (nama, bobot fit 0-28, bentuk kerja sama, pola). Urutan = prioritas pencocokan.
KATEGORI = [
    ("Wedding Organizer & EO", 28, "rekanan pelaksana & saling rujuk klien acara",
     r"wedding organi[sz]er|\bw\.?o\b|event organi[sz]er|\be\.?o\b|wedding planner|"
     r"party planner|event planner|organizer|organiser|penyelenggara acara"),
    ("Venue & Gedung", 28, "venue rekanan untuk acara klien Nexa Event",
     r"gedung|ballroom|\baula\b|function hall|convention|function room|wedding venue|"
     r"event space|event venue|\bvenue\b|pendopo|garden party|outdoor wedding|"
     r"meeting room|banquet|\bhall\b|gedung serbaguna|wisma|joglo"),
    ("MUA & Rias Pengantin", 26, "MUA rekanan untuk paket acara & pengantin",
     r"\bmua\b|make ?up|makeup ?artist|\brias\b|perias|tata rias|bridal make|"
     r"hijab ?do|hair ?do|hairdo|beauty artist|salon pengantin|rias pengantin"),
    ("Dekorasi", 26, "dekorasi rekanan: pelaminan, backdrop, stage, balon",
     r"dekor|decor|decoration|backdrop|pelaminan|balon|balloon|photo ?wall|"
     r"stage design|bunga dekor|styling acara"),
    ("Catering", 22, "catering rekanan untuk paket acara",
     r"catering|katering|prasmanan|nasi ?box|tumpeng|food ?stall|buffet"),
    ("Foto & Video", 22, "dokumentasi rekanan: foto, video, photobooth",
     r"fotograf|photograph|photo ?studio|studio foto|videograf|videography|cinematic|"
     r"dokumentasi|prewedding|pre-wedding|photo ?booth|wedding film"),
    ("Sound, Lighting & Panggung", 20, "rekanan produksi: sound, lighting, LED, panggung",
     r"sound ?system|lighting|panggung|\bstage\b|rigging|multimedia|led screen|"
     r"videotron|rental (sound|lighting|led)|audio visual|production house"),
    ("Busana & Bridal", 18, "busana pengantin & sewa gaun/jas rekanan",
     r"\bbridal\b|gaun pengantin|wedding dress|wedding gown|kebaya|sewa (baju|jas|gaun)|"
     r"beskap|busana pengantin|butik pengantin"),
    ("Bunga & Florist", 18, "florist rekanan: bunga dekor, hand bouquet, papan",
     r"florist|toko bunga|bunga papan|hand ?bouquet|bouquet|flower"),
    ("Rental Tenda & Peralatan", 18, "rental peralatan acara rekanan",
     r"\btenda\b|rental (kursi|meja|alat pesta|peralatan|ac|genset)|"
     r"sewa (kursi|tenda|alat pesta|peralatan|meja)|alat pesta|ac portable|genset|"
     r"party rental|rental alat"),
    ("MC & Hiburan", 16, "MC, band, & hiburan rekanan",
     r"\bmc\b|master of ceremon|pembawa acara|\bband\b|akustik|acoustic|entertainment|"
     r"hiburan|wedding singer|\bdj\b|orkes|orchestra|gamelan|organ tunggal|magician|badut"),
    ("Undangan & Souvenir", 14, "undangan, souvenir, & hampers rekanan",
     r"undangan|invitation|souvenir|suvenir|hampers|seserahan|mahar|percetakan undangan"),
    ("Kue & Dessert", 12, "wedding cake & dessert table rekanan",
     r"wedding cake|kue pengantin|kue ulang tahun|cake|dessert|bakery"),
]
KATEGORI_LAIN = ("Lainnya", 8, "perlu dicek manual")
_POLA = [(n, b, k, re.compile(p, re.I)) for n, b, k, p in KATEGORI]
NAMA_KATEGORI = [k[0] for k in KATEGORI] + [KATEGORI_LAIN[0]]

# Hotel/resort/restoran biasanya punya ballroom/ruang acara — dianggap venue
# bila tidak cocok kategori lain.
_RE_VENUE_CADANGAN = re.compile(
    r"\bhotel\b|resort|\bvilla\b|restoran|restaurant|\bresto\b|kafe|\bcaf[eé]\b|coffee|"
    r"\bkopi\b|kedai|rumah makan|bistro|eatery|lounge|rooftop|food ?court|\bbar\b|glamping|"
    r"camping ground|taman|garden", re.I)


def klasifikasi(kategori, nama="", bio=""):
    """(nama_kategori, bobot, bentuk_kerja_sama). Kategori GMaps → nama → bio."""
    for teks in (kategori, nama, bio):
        teks = str(teks or "")
        if not teks.strip():
            continue
        for n, b, k, pola in _POLA:
            if pola.search(teks):
                return n, b, k
    if _RE_VENUE_CADANGAN.search(f"{kategori} {nama}"):
        return "Venue & Gedung", 20, "venue rekanan untuk acara klien Nexa Event"
    return KATEGORI_LAIN


def _pilihan(nama):
    for n, b, k, _ in _POLA:
        if n == nama:
            return n, b, k
    return KATEGORI_LAIN if nama == KATEGORI_LAIN[0] else None


# ─── Pengecualian saat scraping Google Maps ──────────────────────────────────

KATEGORI_DIKECUALIKAN = (
    "sekolah, universitas, kampus, masjid, gereja, pura, vihara, kantor pemerintah, "
    "kantor kelurahan, kantor kecamatan, rumah sakit, klinik, apotek, bengkel, dealer, "
    "toko bangunan, cuci mobil, salon mobil, pom bensin, spbu, atm, bank"
)


def daftar_kecualian(teks):
    return [k.strip().lower() for k in str(teks or "").split(",") if k.strip()]


def dikecualikan(kategori, nama, daftar):
    """
    Alasan bisnis ini jelas bukan vendor acara, atau None (signature = komponen).

    `daftar` berisi kategori GMaps yang dilewati, plus (mode ketat venue) entri
    "rantai:<nama brand>" untuk jaringan kafe/gerai cepat saji dan "kios:1" untuk
    melewati kios/kedai minuman — keduanya tidak mungkin jadi venue acara.
    """
    daftar = list(daftar or [])
    rantai = [d[len("rantai:"):] for d in daftar if d.startswith("rantai:")]
    nm = str(nama or "")
    if rantai and cocok_rantai(nm, rantai):
        return f"jaringan kafe/resto ({cocok_rantai(nm, rantai)}), bukan venue acara"
    kat = str(kategori or "").lower()
    if "kios:1" in daftar and _RE_KIOS.search(kat) and not _RE_VENUE_KHUSUS.search(nm) \
            and not any(p.search(nm) for n, _, _, p in _POLA if n != "Kue & Dessert"):
        return f"kios/kedai minuman ({kategori}), bukan tempat acara"
    daftar = [d for d in daftar if ":" not in d]
    if not kat or not daftar:
        return None
    if not any(k in kat for k in daftar):
        return None
    # "Gereja X Wedding Hall" / "Masjid Y Gedung Pernikahan" tetap venue.
    if any(p.search(str(nama or "")) for _, _, _, p in _POLA):
        return None
    return f"kategori tidak relevan: {kategori}"


# ─── Bintang & reputasi ──────────────────────────────────────────────────────

def bintang(rating):
    """4.6 → "★★★★★" (dibulatkan setengah ke atas) untuk tampilan cepat."""
    r = scoring._angka(rating, 0.0)
    if r <= 0:
        return ""
    penuh = int(r + 0.5)
    return "★" * penuh + "☆" * (5 - penuh)


def _poin_reputasi(row):
    """(poin 0-35, alasan) dari bintang & ulasan Maps atau followers Threads."""
    alasan = []
    rating = scoring._angka(row.get("rating"), 0.0)
    ulasan = scoring._bulat(row.get("jumlah_ulasan"), 0)
    poin_maps = 0
    if rating:
        poin_maps += (15 if rating >= 4.8 else 12 if rating >= 4.5 else 9 if rating >= 4.2
                      else 6 if rating >= 4.0 else 3 if rating >= 3.5 else 0)
        poin_maps += (20 if ulasan >= 300 else 15 if ulasan >= 100 else 10 if ulasan >= 40
                      else 6 if ulasan >= 10 else 3 if ulasan > 0 else 0)
        alasan.append(f"⭐ {rating:.1f}" + (f" ({ulasan} ulasan)" if ulasan else ""))
    fol = scoring._bulat(row.get("threads_followers"), 0)
    poin_th = 0
    if fol:
        poin_th = (30 if fol >= 50_000 else 25 if fol >= 10_000 else 20 if fol >= 3_000
                   else 14 if fol >= 1_000 else 8 if fol >= 300 else 4)
        if str(row.get("threads_verified") or "") in ("1", "True", "true"):
            poin_th += 5
        alasan.append(f"{fol:,} followers Threads".replace(",", "."))
    return min(max(poin_maps, poin_th), 35), alasan


# ─── Kontak dari bio / teks bebas ────────────────────────────────────────────

_RE_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_RE_WA = re.compile(r"(?:wa\.me/|api\.whatsapp\.com/send\?phone=)(\+?\d{9,15})|"
                    r"(?<![\d])((?:\+?62|0)8[\d\s.-]{7,14}\d)(?![\d])")
_RE_IG = re.compile(r"(?:instagram\.com/|\big\s*[:@]\s*|\big\s+@)@?([A-Za-z0-9._]{3,30})", re.I)


def kontak_dari_teks(teks):
    """{email, wa (digit 62...), instagram} yang tertulis di bio/teks bebas."""
    teks = str(teks or "")
    hasil = {"email": "", "wa": [], "instagram": ""}
    m = _RE_EMAIL.search(teks)
    if m:
        hasil["email"] = m.group(0).strip(".").lower()
    for m in _RE_WA.finditer(teks):
        d = re.sub(r"\D", "", m.group(1) or m.group(2) or "")
        if d.startswith("0"):
            d = "62" + d[1:]
        if d.startswith("628") and 10 <= len(d) <= 15 and d not in hasil["wa"]:
            hasil["wa"].append(d)
    m = _RE_IG.search(teks)
    if m and not m.group(1).lower().endswith((".com", ".id")):
        hasil["instagram"] = "https://www.instagram.com/" + m.group(1).strip(".")
    return hasil


# ─── Kota dari teks bebas (bio Threads) ──────────────────────────────────────

KOTA_UMUM = [
    "Jakarta", "Bekasi", "Depok", "Bogor", "Tangerang", "Bandung", "Cimahi", "Surabaya",
    "Sidoarjo", "Malang", "Semarang", "Solo", "Surakarta", "Yogyakarta", "Jogja", "Medan",
    "Palembang", "Makassar", "Denpasar", "Bali", "Batam", "Pekanbaru", "Padang",
    "Lampung", "Balikpapan", "Samarinda", "Banjarmasin", "Pontianak", "Manado", "Cirebon",
    "Tasikmalaya", "Karawang", "Serang", "Cilegon", "Purwokerto", "Kediri", "Jember",
    "Lombok", "Mataram", "Jambi", "Bengkulu", "Aceh", "Kupang",
]
_RE_KOTA = re.compile(r"\b(" + "|".join(KOTA_UMUM) + r")\b", re.I)


def kota_dari_teks(teks):
    m = _RE_KOTA.search(str(teks or ""))
    return m.group(1).title() if m else ""


# ─── Kelayakan venue (filter ketat) ───────────────────────────────────────────
# Tidak setiap kafe/resto bisa jadi venue acara: gerai kopi ambil-bawa (Tomoro,
# Kenangan, Janji Jiwa, ...) atau kedai kecil tidak muat untuk acara. Kafe/resto/
# hotel hanya dinilai LAYAK bila ada bukti ruang & kapasitas acara di nama,
# kategori, panel Google Maps (keterangan & cuplikan ulasan), website, atau bio.

# Naikkan bila aturan penilaian berubah: data lama dinilai ulang otomatis saat app start.
VERSI_ATURAN = "venue-ketat-1"

LAYAK = "Layak"
PERLU_DICEK = "Perlu dicek"
TIDAK_LAYAK = "Tidak layak"
KELAYAKAN = [LAYAK, PERLU_DICEK, TIDAK_LAYAK]
KAPASITAS_MIN = 30

RANTAI_BAWAAN = (
    "tomoro, kopi kenangan, kenangan coffee, janji jiwa, jiwa toast, fore coffee, point coffee, "
    "kopi soe, kopi tuku, starbucks, excelso, maxx coffee, kopi nako, kopi lain hati, kopi dari pada, "
    "kopi kulo, haus!, mixue, chatime, es teh indonesia, teguk, gulu gulu, kopi janji jiwa, "
    "dunkin, j.co, breadtalk, roti o, roti'o, mcdonald, kfc, burger king, hokben, richeese, "
    "a&w, wendy's, pizza hut, domino's, mie gacoan, solaria, cfc, ayam geprek bensu, "
    "indomaret, alfamart, lawson, family mart, circle k, 7-eleven"
)

_RE_VENUE_KHUSUS = re.compile(
    r"gedung|ballroom|\baula\b|convention|function (hall|room)|wedding venue|event venue|"
    r"event space|banquet|serba ?guna|pendopo|\bjoglo\b|balai (pertemuan|sidang|warga)|"
    r"tempat (acara|pernikahan|resepsi)|\bhall\b|\bwisma\b|\bvenue\b", re.I)
_RE_HOTEL = re.compile(r"\bhotel\b|resort|\bvilla\b|guest ?house|glamping|homestay", re.I)
_RE_OUTDOOR = re.compile(r"\btaman\b|garden|kebun|camping ground|pantai|beach club|agrowisata", re.I)
_RE_KIOS = re.compile(r"toko minuman|kedai minuman|kedai teh|toko teh|kedai jus|toko jus|"
                      r"kios|bubble tea|toko boba|minuman", re.I)

SINYAL_KUAT = [
    ("ruang privat/VIP", r"private (room|dining|area)|ruang(an)? (privat|pribadi|vip|khusus)|vip room"),
    ("function/meeting room", r"function room|meeting room|ruang(an)? (meeting|rapat|pertemuan|acara)"),
    ("ballroom/hall/aula", r"ballroom|\bhall\b|\baula\b"),
    ("paket acara", r"paket (acara|event|meeting|wedding|pernikahan|ulang tahun|ultah|gathering|"
                    r"bukber|arisan|prasmanan|rombongan)|menu prasmanan|buffet (acara|package)"),
    ("sewa tempat / buyout", r"sewa (tempat|venue|ruang)|rent(al)? (the )?(place|venue|space)|buy ?out|"
                             r"full ?book|reservasi (grup|rombongan|acara|tempat)|booking tempat"),
    ("wedding/lamaran", r"intimate wedding|\bwedding\b|pernikahan|resepsi|\bakad\b|lamaran|"
                        r"engagement|tunangan"),
    ("disebut venue", r"\bvenue\b|tempat acara|event space"),
]
SINYAL_LEMAH = [
    ("rooftop", r"rooftop"),
    ("garden/outdoor", r"\bgarden\b|\btaman\b|outdoor|semi.?outdoor|halaman (luas|besar)"),
    ("tempat luas / bertingkat", r"(tempat|ruang|area|ruangan)(nya)? (luas|besar|lega|lapang)|spacious|"
                                 r"lantai (2|3|dua|tiga|atas)|(2|dua|3|tiga) lantai"),
    ("dipakai untuk acara", r"\bacara\b|\bevent\b|gathering|arisan|reuni|ulang tahun|birthday|"
                            r"bukber|buka bersama|syukuran|perpisahan"),
    ("live music / panggung", r"live music|musik live|panggung|\bstage\b"),
    ("parkir luas", r"parkir(an)? (luas|lega|besar|mobil)"),
    ("cocok untuk grup", r"cocok (untuk|buat) (grup|rombongan|keluarga besar|acara|kumpul)|"
                         r"good for groups|menerima reservasi"),
]
_POLA_KUAT = [(n, re.compile(p, re.I)) for n, p in SINYAL_KUAT]
_POLA_LEMAH = [(n, re.compile(p, re.I)) for n, p in SINYAL_LEMAH]
_RE_KAPASITAS = [
    re.compile(r"(?:kapasitas|capacity|muat|menampung|daya tampung|up to|hingga|sampai|maks(?:imal)?\.?|max\.?)"
               r"\s*(?:±|\+/?-|sekitar|kurang lebih|kurleb)?\s*(\d{1,4})\s*(?:-\s*(\d{1,4})\s*)?"
               r"(?:pax|orang|org|tamu|guests?|people|persons?|kursi|seats?)", re.I),
    re.compile(r"\b(\d{2,4})\s*(?:-\s*(\d{2,4})\s*)?(?:pax|tamu|guests|seats|seater)\b", re.I),
]


# Aturan aktif dari Pengaturan (db_nexaevent.pengaturan() memperbaruinya).
_ATUR = {"kapasitas_min": KAPASITAS_MIN, "rantai": None}


def atur(kapasitas_min=None, rantai=None):
    if kapasitas_min:
        _ATUR["kapasitas_min"] = int(kapasitas_min)
    if rantai is not None:
        _ATUR["rantai"] = list(rantai)


def daftar_rantai(teks):
    return [x.strip().lower() for x in str(teks or "").split(",") if x.strip()]


def cocok_rantai(nama, rantai):
    """Nama brand jaringan yang cocok dengan nama bisnis (per kata utuh), atau ""."""
    n = " " + re.sub(r"\s+", " ", str(nama or "").lower()) + " "
    for r in rantai or []:
        if re.search(r"(?<![a-z0-9])" + re.escape(r) + r"(?![a-z0-9])", n):
            return r
    return ""


def kapasitas_dari_teks(*teks):
    """Kapasitas terbesar yang tertulis. Pola eksplisit ("kapasitas/muat N orang") boleh
    angka kecil (5+); pola "N pax/tamu" saja minimal 20 supaya "2 pax" tidak terbaca."""
    terbesar = None
    for t in teks:
        for i, pola in enumerate(_RE_KAPASITAS):
            batas = 5 if i == 0 else 20
            for m in pola.finditer(str(t or "")):
                for g in m.groups():
                    if g and batas <= int(g) <= 5000:
                        terbesar = max(terbesar or 0, int(g))
    return terbesar


def jenis_venue(kategori, nama):
    teks = f"{kategori} {nama}"
    if _RE_VENUE_KHUSUS.search(teks):
        return "Gedung/Ballroom/Hall"
    if _RE_HOTEL.search(teks):
        return "Hotel/Resort/Villa"
    if _RE_OUTDOOR.search(teks):
        return "Outdoor/Garden"
    return "Kafe/Resto"


def nilai_venue(row, kap_min=None, rantai=None):
    """
    {kelayakan, jenis, kapasitas, sinyal, alasan} untuk lead berkategori venue.

    Bukti dibaca dari nama + kategori + panel Google Maps (`_panel_teks`) +
    website (`_web_teks`) + bio Threads. Sinyal & kapasitas dari run sebelumnya
    (kolom sinyal_acara / kapasitas_est) dipakai bila run ini tidak membaca bukti baru.
    """
    kap_min = int(kap_min or _ATUR["kapasitas_min"] or KAPASITAS_MIN)
    if rantai is None:
        rantai = _ATUR["rantai"] if _ATUR["rantai"] is not None else daftar_rantai(RANTAI_BAWAAN)
    kat, nama = str(row.get("kategori") or ""), str(row.get("nama_bisnis") or "")
    bukti_baru = "_panel_teks" in row or "_web_teks" in row
    teks = " ".join(str(row.get(k) or "") for k in ("_panel_teks", "_web_teks", "threads_bio"))
    teks_id = f"{kat} {nama}"
    jenis = jenis_venue(kat, nama)

    kuat = [n for n, p in _POLA_KUAT if p.search(teks_id) or p.search(teks)]
    lemah = [n for n, p in _POLA_LEMAH if p.search(teks_id) or p.search(teks)]
    kap = kapasitas_dari_teks(teks, nama)
    if not bukti_baru:
        lama = [x.strip() for x in str(row.get("sinyal_acara") or "").split(",") if x.strip()]
        kuat = list(dict.fromkeys(kuat + [x for x in lama if x in dict(SINYAL_KUAT)]))
        lemah = list(dict.fromkeys(lemah + [x for x in lama if x in dict(SINYAL_LEMAH)]))
        try:
            kap = kap or (int(row["kapasitas_est"]) if row.get("kapasitas_est") else None)
        except (TypeError, ValueError):
            pass

    ulasan = scoring._bulat(row.get("jumlah_ulasan"), 0)
    harga = str(row.get("rentang_harga") or "")
    alasan = []
    brand = cocok_rantai(nama, rantai)

    if brand:
        hasil, alasan = TIDAK_LAYAK, [f"jaringan kafe/gerai ({brand})"]
    elif kap and kap < kap_min:
        hasil = PERLU_DICEK if jenis == "Gedung/Ballroom/Hall" else TIDAK_LAYAK
        alasan = [f"kapasitas ±{kap} orang (< {kap_min})"]
    elif jenis == "Gedung/Ballroom/Hall":
        hasil = LAYAK
        alasan = ["tempat khusus acara"]
    else:
        poin = 2 * len(kuat) + len(lemah) + (3 if kap and kap >= kap_min else 0) \
            + (1 if ulasan >= 500 else 0) + (1 if harga in ("RpRpRp", "RpRpRpRp") else 0)
        if jenis == "Hotel/Resort/Villa":
            poin += 2   # hotel/resort umumnya punya ruang acara, tetap butuh bukti
        if poin >= 4 and (kuat or (kap and kap >= kap_min)):
            hasil = LAYAK
        elif poin >= 2:
            hasil = PERLU_DICEK
        else:
            hasil = TIDAK_LAYAK
            alasan = [f"{jenis.lower()} tanpa bukti ruang/kapasitas acara"]
        if kuat:
            alasan.append("bukti: " + ", ".join(kuat))
        if lemah:
            alasan.append("petunjuk: " + ", ".join(lemah))
        if hasil == PERLU_DICEK and not kuat:
            alasan.append("cek dulu apakah ada ruang/kapasitas acara (foto, IG, atau tanya langsung)")
    if kap and not any("kapasitas" in a for a in alasan):
        alasan.append(f"kapasitas ±{kap}")
    return {"kelayakan": hasil, "jenis": jenis, "kapasitas": kap,
            "sinyal": list(dict.fromkeys(kuat + lemah)), "alasan": "; ".join(alasan)}


# ─── Skor ─────────────────────────────────────────────────────────────────────
from scrapers.kontak import punya_email, punya_wa, rapikan_kontak  # noqa: E402


def _ada(row, k):
    return bool(str(row.get(k) or "").strip())


def nilai_lead(row, jumlah_cabang=1):
    """Tempelkan kategori vendor, skor 0-100, tier, & kalimat alasan ke row."""
    # Kontak yang tertulis di bio Threads ikut dipakai.
    bio = str(row.get("threads_bio") or "")
    if bio:
        k = kontak_dari_teks(bio)
        if k["email"] and not _ada(row, "email"):
            row["email"] = k["email"]
        if k["wa"] and not _ada(row, "telepon"):
            row["telepon"] = "+" + k["wa"][0]
        if len(k["wa"]) > 1 and not _ada(row, "whatsapp_web"):
            row["whatsapp_web"] = "; ".join(k["wa"][1:3])
        if k["instagram"] and not _ada(row, "instagram"):
            row["instagram"] = k["instagram"]
        if not _ada(row, "kota"):
            row["kota"] = kota_dari_teks(bio)
    rapikan_kontak(row)

    dikunci = {x.strip() for x in str(row.get("kolom_dikunci") or "").split(",")}
    pil = _pilihan(row.get("segmen")) if "segmen" in dikunci else None
    seg, fit, bentuk = pil or klasifikasi(row.get("kategori"), row.get("nama_bisnis"), bio)
    row["segmen"] = seg

    venue = None
    if seg == "Venue & Gedung":
        venue = nilai_venue(row)
        manual = str(row.get("kelayakan_manual") or "").strip()
        row["kelayakan_venue"] = manual if manual in KELAYAKAN else venue["kelayakan"]
        row["jenis_venue"] = venue["jenis"]
        row["kapasitas_est"] = venue["kapasitas"]
        row["sinyal_acara"] = ", ".join(venue["sinyal"])
        row["alasan_venue"] = (f"ditetapkan manual: {manual}; " if manual in KELAYAKAN else "") \
            + venue["alasan"]
        fit = {LAYAK: 28, PERLU_DICEK: 15, TIDAK_LAYAK: 4}[row["kelayakan_venue"]]
    else:
        for k in ("kelayakan_venue", "jenis_venue", "kapasitas_est", "sinyal_acara", "alasan_venue"):
            row[k] = None

    reputasi, alasan = _poin_reputasi(row)

    kontak = 0
    if punya_wa(row):
        dari_web = not scoring.nomor_wa_valid(row.get("telepon"))
        kontak += 13 if dari_web else 16
        alasan.append("WA")
    elif _ada(row, "telepon"):
        kontak += 4
        alasan.append("telepon kantor")
    if punya_email(row):
        kontak += 6
        alasan.append("email")
    if _ada(row, "instagram"):
        kontak += 3
        alasan.append("IG")
    if _ada(row, "threads_username"):
        kontak += 2
    kontak = min(kontak, 25)

    porto = 0
    if _ada(row, "website_utama"):
        porto += 4
    if _ada(row, "instagram"):
        porto += 3
    if _ada(row, "link_bio") or _ada(row, "tiktok") or _ada(row, "youtube"):
        porto += 2
    if int(jumlah_cabang or 1) > 1:
        porto += 3
        alasan.append(f"{int(jumlah_cabang)} cabang")
    porto = min(porto, 12)

    total = int(round(fit + reputasi + kontak + porto))
    rating = scoring._angka(row.get("rating"), 0.0)
    ulasan = scoring._bulat(row.get("jumlah_ulasan"), 0)
    catatan = []
    if rating and rating < 4.0 and ulasan >= 10:
        total = min(total, 60)
        catatan.append("rating di bawah 4, cek ulasan dulu")
    if venue:
        if row["kelayakan_venue"] == TIDAK_LAYAK:
            total = min(total, 35)
            catatan.insert(0, "venue tidak layak: " + (row["alasan_venue"] or "-"))
        else:
            alasan.insert(0, f"venue {row['kelayakan_venue'].lower()}"
                             + (f" ({row['alasan_venue']})" if row["alasan_venue"] else ""))
    if scoring.bisnis_tutup(row.get("status_buka")):
        total = 0
        alasan = [str(row.get("status_buka"))]

    row["skor_pembeli"] = max(0, min(total, 100))
    row["tier"] = TIER_TINGGI if total >= 70 else TIER_SEDANG if total >= 50 else TIER_RENDAH
    row["alasan_pitch"] = (f"Ajak sebagai {bentuk}."
                           + (f" ({', '.join(alasan)})" if alasan else "")
                           + (f" Catatan: {'; '.join(catatan)}." if catatan else ""))
    row["skor_popularitas"] = scoring.skor_popularitas(row.get("rating"), row.get("jumlah_ulasan"))
    if not row.get("sumber"):
        row["sumber"] = (SUMBER_THREADS if _ada(row, "threads_username")
                         else SUMBER_MANUAL if str(row.get("place_key") or "").startswith("manual:")
                         else SUMBER_MAPS)
    return row


def bentuk_kerjasama(segmen):
    for n, _, k, _ in _POLA:
        if n == segmen:
            return k
    return KATEGORI_LAIN[2]


# ─── Review & status ─────────────────────────────────────────────────────────

REVIEW_BELUM = "Belum direview"
REVIEW_OK = "Disetujui"
REVIEW_TOLAK = "Ditolak"
STATUS_REVIEW = [REVIEW_BELUM, REVIEW_OK, REVIEW_TOLAK]

STATUS_BELUM = "Belum Dihubungi"
STATUS_PILIHAN = [
    STATUS_BELUM, "WA Terkirim", "Email Terkirim", "DM Terkirim", "Follow-up 1",
    "Follow-up 2", "Membalas", "Meeting / Presentasi", "Negosiasi", "Deal",
    "Tidak Tertarik", "Jangan Hubungi",
]
STATUS_SELESAI = ("Deal", "Tidak Tertarik", "Jangan Hubungi")
STATUS_TANPA_EXPORT = ("Jangan Hubungi",)

# ─── Kolom ────────────────────────────────────────────────────────────────────

KOLOM_DB = {
    "sumber":            "TEXT",
    "threads_username":  "TEXT",
    "threads_url":       "TEXT",
    "threads_followers": "INTEGER",
    "threads_bio":       "TEXT",
    "threads_verified":  "INTEGER",
    "link_bio":          "TEXT",
    "kata_kunci":        "TEXT",
    # Review manusia sebelum kontak (milik user, tidak ditimpa scraping).
    "status_review":     "TEXT",
    "catatan_review":    "TEXT",
    "direview_oleh":     "TEXT",
    "tanggal_review":    "TEXT",
    # Hasil saringan: lead lain yang memakai nomor WA / IG / email yang sama.
    "duplikat_dari":     "TEXT",
    # Kelayakan venue (khusus kategori Venue & Gedung).
    "kelayakan_venue":   "TEXT",     # Layak / Perlu dicek / Tidak layak
    "kelayakan_manual":  "TEXT",     # ditetapkan reviewer — menang atas penilaian otomatis
    "jenis_venue":       "TEXT",     # Gedung/Ballroom/Hall · Hotel/Resort/Villa · Outdoor · Kafe/Resto
    "kapasitas_est":     "INTEGER",
    "sinyal_acara":      "TEXT",
    "alasan_venue":      "TEXT",
}

COLUMN_ORDER = [
    "nama_bisnis", "segmen", "sumber", "kategori", "rating", "jumlah_ulasan",
    "threads_followers", "kelayakan_venue", "jenis_venue", "kapasitas_est", "sinyal_acara",
    "skor_pembeli", "tier", "status_review",
    "telepon", "whatsapp_link", "whatsapp_lain", "email", "email_lain",
    "instagram", "threads_url", "website_utama", "link_bio", "tiktok", "facebook",
    "alamat", "kota", "area_pencarian", "kata_kunci", "jam_operasional", "status_buka",
    "threads_bio", "alasan_pitch", "status_leads", "tanggal_dihubungi",
    "tanggal_follow_up", "catatan", "catatan_review", "koordinat", "source_url",
]

KOLOM_TERSEMBUNYI = {
    "web_status", "web_https", "web_mobile", "web_load_ms", "web_platform",
    "web_tahun_update", "web_ada_pixel", "web_ada_toko", "web_final_url",
    "jasa_utama", "jalur", "jasa_pendukung", "sudah_diklaim", "jumlah_foto",
    "rentang_harga", "lolos_filter", "proposal_file", "proposal_tanggal",
    "proposal_nomor", "kanal_kontak", "last_checked_at", "times_seen", "website",
    "whatsapp_web", "tokopedia", "shopee", "marketplace_lain", "linkedin",
    "threads_username", "threads_verified", "direview_oleh", "tanggal_review",
    "duplikat_dari", "nama_sapaan", "email_valid", "kelayakan_manual", "alasan_venue",
}

KOLOM_EXPORT = [
    ("nama_bisnis", "Nama Vendor", "Identitas"),
    ("segmen", "Kategori Vendor", "Identitas"),
    ("sumber", "Sumber", "Identitas"),
    ("kategori", "Kategori GMaps", "Identitas"),
    ("tier", "Prioritas", "Identitas"),
    ("skor_pembeli", "Skor", "Identitas"),
    ("rating", "Bintang (Maps)", "Reputasi"),
    ("jumlah_ulasan", "Jumlah Ulasan", "Reputasi"),
    ("threads_followers", "Followers Threads", "Reputasi"),
    ("kelayakan_venue", "Kelayakan Venue", "Venue"),
    ("jenis_venue", "Jenis Venue", "Venue"),
    ("kapasitas_est", "Perkiraan Kapasitas", "Venue"),
    ("sinyal_acara", "Bukti Ruang Acara", "Venue"),
    ("alasan_venue", "Alasan Kelayakan", "Venue"),
    ("status_review", "Status Review", "Review"),
    ("catatan_review", "Catatan Review", "Review"),
    ("direview_oleh", "Direview Oleh", "Review"),
    ("_nomor_wa", "Nomor WA", "Kontak"),
    ("whatsapp_link", "Link WA", "Kontak"),
    ("telepon", "Telepon", "Kontak"),
    ("email", "Email", "Kontak"),
    ("instagram", "Instagram", "Online"),
    ("threads_url", "Threads", "Online"),
    ("website_utama", "Website", "Online"),
    ("link_bio", "Link di Bio", "Online"),
    ("tiktok", "TikTok", "Online"),
    ("threads_bio", "Bio Threads", "Online"),
    ("alamat", "Alamat", "Lokasi"),
    ("kota", "Kota", "Lokasi"),
    ("area_pencarian", "Area Pencarian", "Lokasi"),
    ("kata_kunci", "Kata Kunci", "Lokasi"),
    ("source_url", "Link Google Maps", "Lokasi"),
    ("alasan_pitch", "Alasan & Bentuk Kerja Sama", "CRM"),
    ("status_leads", "Status Kontak", "CRM"),
    ("tanggal_dihubungi", "Tanggal Dihubungi", "CRM"),
    ("tanggal_follow_up", "Follow-up", "CRM"),
    ("catatan", "Catatan", "CRM"),
    ("first_seen_at", "Pertama Ditemukan", "CRM"),
]

PRESET_EXPORT = {
    "nama_wa": ["nama_bisnis", "_nomor_wa"],
    "nama_wa_email": ["nama_bisnis", "_nomor_wa", "email"],
    "review": ["nama_bisnis", "segmen", "sumber", "rating", "jumlah_ulasan",
               "threads_followers", "kelayakan_venue", "kapasitas_est", "sinyal_acara", "kota", "_nomor_wa", "instagram", "threads_url",
               "source_url", "status_review", "catatan_review"],
    "kontak": ["nama_bisnis", "segmen", "_nomor_wa", "telepon", "email", "instagram",
               "threads_url", "website_utama", "alamat", "kota"],
    "lengkap": [k for k, _, _ in KOLOM_EXPORT],
}

# ─── Template pesan ───────────────────────────────────────────────────────────

PLACEHOLDER_PESAN = {
    "nama": "nama vendor", "sapaan": "Kak / Bapak/Ibu, atau nama PIC bila diisi",
    "kategori": "kategori vendor (mis. MUA & rias pengantin)",
    "kerjasama": "bentuk kerja sama yang cocok untuk kategori itu",
    "bukti": "alasan kami tertarik (bintang & ulasan Maps / karya di Threads)",
    "kota": "kota vendor", "tentang": "deskripsi singkat Nexa Event (dari pengaturan)",
    "pengirim": "nama Anda", "jabatan": "jabatan Anda",
    "wa_pengirim": "nomor WA Anda", "email_pengirim": "email Anda", "link": "link profil / portofolio Nexa Event",
}

PESAN_BAWAAN = {
    "pengirim": "", "jabatan": "Partnership", "wa_pengirim": "", "email_pengirim": "",
    "tentang": "Nexa Event adalah penyelenggara acara (wedding, corporate, dan private event)",
    "link": "",
    "tpl_wa": (
        "Halo {sapaan} {nama}, perkenalkan saya {pengirim} dari Nexa Event.\n\n"
        "{tentang}. Kami sedang mencari {kategori} di {kota} untuk jadi rekanan, dan "
        "{bukti}.\n\n"
        "Kami ingin mengajak {nama} bekerja sama sebagai {kerjasama}. "
        "Boleh saya kirimkan detail skema kerja samanya?"),
    "tpl_dm": (
        "Halo {sapaan}! Saya {pengirim} dari Nexa Event. Suka sekali dengan karya {nama}. "
        "Kami sedang membuka kerja sama {kategori} rekanan di {kota}. Boleh minta kontak WA "
        "atau email untuk kirim detailnya?"),
    "tpl_email_subject": "Ajakan kerja sama rekanan: {nama} x Nexa Event",
    "tpl_email": (
        "Halo {sapaan},\n\n"
        "Perkenalkan, saya {pengirim}, {jabatan} di Nexa Event.\n\n"
        "{tentang}. Saat menyusun daftar {kategori} rekanan di {kota}, kami menemukan "
        "{nama}, dan {bukti}.\n\n"
        "Kami ingin mengajak {nama} bekerja sama sebagai {kerjasama}: klien acara kami "
        "bisa kami rujuk ke {nama}, dengan skema yang kita sepakati bersama.\n\n"
        "Kalau berkenan, kita bisa ngobrol 15 menit lewat telepon atau video call minggu "
        "ini. Cukup balas email ini atau hubungi WA {wa_pengirim}.\n\n"
        "Salam,\n{pengirim}\n{jabatan}, Nexa Event\n{link}\n\n"
        "Jika ajakan ini tidak relevan, cukup balas email ini dan kami tidak akan "
        "menghubungi kembali."),
    "tpl_fu1": (
        "Halo {sapaan},\n\nSaya menindaklanjuti pesan saya beberapa hari lalu soal kerja "
        "sama {kategori} rekanan dengan Nexa Event. Kalau ada waktu, saya bisa jelaskan "
        "skemanya singkat saja.\n\nSalam,\n{pengirim}"),
    "tpl_fu2": (
        "Halo {sapaan},\n\nIni pesan terakhir saya soal ini, supaya tidak mengganggu. "
        "Kalau suatu saat {nama} tertarik jadi rekanan Nexa Event, hubungi saya di WA "
        "{wa_pengirim}.\n\nSukses selalu untuk {nama}.\n\nSalam,\n{pengirim}"),
}

URUTAN_PESAN = ("wa", "dm", "pembuka", "fu1", "fu2")
_KOSONG = {"pengirim": "[isi nama Anda]", "wa_pengirim": "[isi nomor WA]",
           "email_pengirim": "[isi email]"}
_RE_SISA = re.compile(r"\[isi [^\]]+\]")


class _Isian(dict):
    def __missing__(self, k):
        return "{" + k + "}"


def _bukti(row):
    rating = scoring._angka(row.get("rating"), 0.0)
    ulasan = scoring._bulat(row.get("jumlah_ulasan"), 0)
    if rating >= 4.5 and ulasan >= 20:
        return (f"ulasan pelanggan {row.get('nama_bisnis') or 'Anda'} di Google Maps sangat "
                f"bagus ({rating:.1f} bintang dari {ulasan} ulasan)")
    if rating >= 4.0:
        return f"profil Google Maps-nya meyakinkan ({rating:.1f} bintang)"
    if _ada(row, "threads_username"):
        return "karya yang dibagikan di Threads menarik perhatian kami"
    return "portofolionya menarik perhatian kami"


# Sebutan kategori di tengah kalimat pesan ("Kami sedang mencari ... di Bandung").
SEBUTAN = {
    "Wedding Organizer & EO": "wedding organizer / EO", "Venue & Gedung": "venue & gedung acara",
    "MUA & Rias Pengantin": "MUA", "Dekorasi": "vendor dekorasi", "Catering": "catering",
    "Foto & Video": "fotografer & videografer", "Sound, Lighting & Panggung": "vendor sound, lighting & panggung",
    "Busana & Bridal": "butik & busana pengantin", "Bunga & Florist": "florist",
    "Rental Tenda & Peralatan": "rental peralatan acara", "MC & Hiburan": "MC & pengisi hiburan",
    "Undangan & Souvenir": "vendor undangan & souvenir", "Kue & Dessert": "vendor kue & dessert",
}


def isi_pesan(row, atur):
    pic = str(row.get("nama_pic") or "").strip()
    seg = row.get("segmen") or KATEGORI_LAIN[0]
    isian = _Isian({
        "nama": str(row.get("nama_sapaan") or row.get("nama_bisnis") or "").strip() or "Anda",
        "sapaan": pic or ("Kak" if seg in ("MUA & Rias Pengantin", "Dekorasi", "Foto & Video",
                                           "Kue & Dessert", "Bunga & Florist") else "Bapak/Ibu"),
        "kategori": SEBUTAN.get(seg, "vendor acara"),
        "kerjasama": bentuk_kerjasama(seg),
        "bukti": _bukti(row),
        "kota": str(row.get("kota") or row.get("area_pencarian") or "kota Anda").strip(),
        "tentang": str(atur.get("tentang") or PESAN_BAWAAN["tentang"]).strip().rstrip("."),
        "jabatan": str(atur.get("jabatan") or "Partnership").strip(),
        "link": str(atur.get("link") or "").strip(),
    })
    for k in ("pengirim", "wa_pengirim", "email_pengirim"):
        isian[k] = str(atur.get(k) or "").strip() or _KOSONG[k]

    def isi(tpl):
        return re.sub(r"\n{3,}", "\n\n", str(tpl or "").format_map(isian)).strip()

    subjek = isi(atur.get("tpl_email_subject"))
    hasil = {
        "wa": {"judul": "WhatsApp", "subject": "", "isi": isi(atur.get("tpl_wa")),
               "catatan": "Pesan pertama via WA: singkat, satu pertanyaan di akhir."},
        "dm": {"judul": "DM Threads/IG", "subject": "", "isi": isi(atur.get("tpl_dm")),
               "catatan": "Untuk vendor yang hanya bisa dihubungi lewat DM. Salin lalu kirim manual."},
        "pembuka": {"judul": "Email", "subject": subjek, "isi": isi(atur.get("tpl_email")),
                    "catatan": ""},
        "fu1": {"judul": "Follow-up H+3", "subject": "Re: " + subjek, "isi": isi(atur.get("tpl_fu1")),
                "catatan": "Kirim sebagai balasan di percakapan yang sama."},
        "fu2": {"judul": "Follow-up H+7", "subject": "Re: " + subjek, "isi": isi(atur.get("tpl_fu2")),
                "catatan": ""},
    }
    for b in hasil.values():
        b["sisa"] = sorted(set(_RE_SISA.findall(b["subject"] + "\n" + b["isi"])))
    return hasil


# ─── Rencana kunjungan (tabel di nexaevent.db, lihat db.get_conn) ────────────

SCHEMA_KUNJUNGAN = """
CREATE TABLE IF NOT EXISTS kunjungan_rencana (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    tanggal         TEXT NOT NULL,            -- YYYY-MM-DD
    nama            TEXT,
    petugas         TEXT,
    awal_label      TEXT,
    awal_lat        REAL,
    awal_lng        REAL,
    jam_mulai       TEXT DEFAULT '09:00',
    jam_selesai     TEXT DEFAULT '17:30',     -- batas wajar selesai
    durasi_default  INTEGER DEFAULT 45,
    kembali         INTEGER DEFAULT 0,        -- 1 = kembali ke titik awal
    pakai_osrm      INTEGER DEFAULT 1,
    ringkasan_json  TEXT,                     -- hasil susun terakhir
    catatan         TEXT,
    dibuat          TEXT,
    diubah          TEXT
);
CREATE TABLE IF NOT EXISTS kunjungan_stop (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    rencana_id   INTEGER NOT NULL,
    place_key    TEXT NOT NULL,
    urutan       INTEGER DEFAULT 0,
    status       TEXT DEFAULT 'Perlu bikin janji',
    jam_janji    TEXT,                        -- "10:30" bila sudah disepakati
    durasi       INTEGER,
    lat          REAL,                        -- lokasi (dari GMaps atau diisi manual)
    lng          REAL,
    lokasi_label TEXT,
    catatan      TEXT,
    tiba         TEXT, mulai TEXT, selesai TEXT,
    tempuh_menit INTEGER, km REAL, tunggu_menit INTEGER, telat_menit INTEGER,
    usulan_jam   TEXT,
    UNIQUE (rencana_id, place_key)
);
CREATE INDEX IF NOT EXISTS idx_stop_rencana ON kunjungan_stop(rencana_id, urutan);
CREATE INDEX IF NOT EXISTS idx_rencana_tgl ON kunjungan_rencana(tanggal);
"""

STATUS_STOP = ["Perlu bikin janji", "Menunggu konfirmasi", "Janji dikonfirmasi",
               "Selesai dikunjungi", "Batal / reschedule"]
