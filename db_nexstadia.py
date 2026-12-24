"""
db_nexstadia.py — Akses data khusus ruang "nexstadia" (data/nexstadia.db).

Fungsi generik (upsert, anti-duplikat, riwayat run, CRM follow-up) tetap di
db.py dan bekerja di ruang mana pun. Modul ini berisi yang memang milik prospek
Nexstadia: filter CRM per cabor / cara booking / paket, analitik pasar per kota,
cakupan pencarian, pengaturan pesan, dan tambah/edit lead manual.

Setiap fungsi publik memaksa ruang "nexstadia", jadi aman dipanggil dari route
Flask maupun thread scraper tanpa perlu membungkusnya lagi.
"""
import functools
import re
import uuid
from datetime import datetime, timedelta
from urllib.parse import urlsplit

import db
from scrapers import kontak, nexstadia
from scrapers.nexstadia import (KATEGORI_DIKECUALIKAN, REVIEW_BELUM, REVIEW_OK, STATUS_BELUM,
                                STATUS_LINKEDIN, STATUS_SELESAI, STATUS_TANPA_EXPORT)

RUANG = "nexstadia"

PENGATURAN_BAWAAN = dict(
    nexstadia.PESAN_BAWAAN,
    fu1_hari="3",   # follow-up pertama, dihitung dari tanggal kirim
    fu2_hari="7",   # follow-up terakhir
    # Kategori Google Maps yang dilewati saat scraping (dipisah koma).
    kategori_dikecualikan=KATEGORI_DIKECUALIKAN,
    # Tim BD: satu per baris, "Nama | 08xx | email" (WA & email opsional).
    daftar_bd="",
    # Skor minimal agar lead masuk antrean "Siap BD".
    skor_min_siap=str(nexstadia.SKOR_MIN_SIAP),
    # 1 = domain email dicek MX setelah setiap run (email mati dibuang).
    cek_email="1",
    # 1 = lead hanya masuk "Siap BD" bila validasi AI menilainya valid.
    ai_wajib_siap="1",
)

BD_KOSONG = "__belum__"   # nilai filter "belum dibagi ke BD"


def _di_ruang(fn):
    @functools.wraps(fn)
    def bungkus(*a, **kw):
        with db.ruang(RUANG):
            return fn(*a, **kw)
    return bungkus


def _hari_ini():
    return datetime.now().strftime("%Y-%m-%d")


# ─── Daftar lewati & hapus (implementasi generik di db.py) ──────────────────

lewati_aktif = _di_ruang(db.lewati_aktif)
hapus_leads = _di_ruang(db.hapus_leads)
set_pin = _di_ruang(db.set_pin)
bersihkan_tertunda = _di_ruang(db.bersihkan_tertunda)


@_di_ruang
def hapus_sesuai_filter(f, jangan_ambil_lagi=False, kosongkan_lewati=False):
    """Hapus semua lead yang cocok dengan filter. Return (lead_terhapus, lewati_terhapus)."""
    f = dict(f or {})
    tanpa_filter = not any(v for k, v in f.items() if k not in ("urut", "untuk_export"))
    keys = db.semua_keys() if tanpa_filter else [r["place_key"] for r in query(f, limit=0)[0]]
    lewati = db.kosongkan_lewati() if kosongkan_lewati else 0
    return db.hapus_leads(keys, jangan_ambil_lagi), lewati


# ─── Query CRM ────────────────────────────────────────────────────────────────

_AKTIF = db.SQL_AKTIF

URUTAN = {
    "skor": "COALESCE(skor_pembeli, 0) DESC, nama_bisnis",
    "terbaru": "first_seen_at DESC",
    "nama": "nama_bisnis COLLATE NOCASE ASC",
    "ulasan": "COALESCE(jumlah_ulasan, 0) DESC",
    "lapangan": "COALESCE(jumlah_lapangan, 0) DESC, COALESCE(skor_pembeli, 0) DESC",
    "follow_up": "tanggal_follow_up IS NULL, tanggal_follow_up ASC",
    "dihubungi": "COALESCE(tanggal_dihubungi, '') DESC, COALESCE(skor_pembeli, 0) DESC",
}

KOLOM_UNIK = {"segmen", "tier", "area_pencarian", "kota", "status_booking",
              "paket_rekomendasi", "bd"}


def _where(f, pakai_tab=True, sertakan_disaring=False):
    """
    WHERE halaman Leads Venue. Lead yang disembunyikan (validasi AI / umpan
    balik BD) hanya muncul di tab "disaring", atau bila `sertakan_disaring`.
    """
    where, args = [db.SQL_AKTIF_DASAR], []
    if f.get("tab") == "disaring" and pakai_tab:
        where.append("COALESCE(verifikasi, '') = 'disaring'")
    elif not sertakan_disaring:
        where.append("COALESCE(verifikasi, '') != 'disaring'")
    if f.get("keys"):
        keys = list(f["keys"])
        where.append(f"place_key IN ({','.join('?' * len(keys))})")
        args += keys
    if f.get("run"):
        where.append("place_key IN (SELECT place_key FROM run_leads WHERE run_id = ?)")
        args.append(f["run"])
    for kolom in ("segmen", "tier", "area_pencarian", "kota", "status_booking",
                  "paket_rekomendasi"):
        if f.get(kolom):
            where.append(f"{kolom} = ?")
            args.append(f[kolom])
    if f.get("cabor"):
        # Kolom berisi daftar "futsal, badminton" — cocokkan per kata utuh.
        where.append("(', ' || COALESCE(cabor, '') || ',') LIKE ?")
        args.append(f"%, {f['cabor']},%")
    if f.get("hanya_venue"):
        venue = sorted(nexstadia.SEGMEN_VENUE)
        where.append(f"segmen IN ({','.join('?' * len(venue))})")
        args += venue
    if f.get("pesaing"):
        where.append("COALESCE(platform_booking, '') LIKE ?")
        args.append(f"%{f['pesaing']}%")
    if f.get("status"):
        where.append(f"COALESCE(status_leads, '{STATUS_BELUM}') = ?")
        args.append(f["status"])
    if f.get("bd") == BD_KOSONG:
        where.append("COALESCE(bd, '') = ''")
    elif f.get("bd"):
        where.append("bd = ?")
        args.append(f["bd"])
    if f.get("siap"):
        where.append("COALESCE(siap_bd, 0) = 1")
    kondisi = db.kondisi_kontak(f.get("kontak"))
    if kondisi:
        where.append(kondisi)
    if f.get("website") == "ada":
        where.append("COALESCE(website_utama, '') != ''")
    elif f.get("website") == "tidak":
        where.append("COALESCE(website_utama, '') = ''")
    if f.get("skor_min") is not None:
        where.append("COALESCE(skor_pembeli, 0) >= ?")
        args.append(int(f["skor_min"]))
    if f.get("kanal"):
        where.append("COALESCE(kanal_kontak, '') LIKE ?")
        args.append(f"%{f['kanal']}%")
    if db.kondisi_ai(f.get("ai")):
        where.append(db.kondisi_ai(f["ai"]))
    if f.get("hasil_kontak"):
        where.append("hasil_kontak = ?")
        args.append(f["hasil_kontak"])
    if pakai_tab and f.get("tab") != "disaring" and db._sql_tab(f.get("tab")):
        where.append(db._sql_tab(f["tab"]))
    if f.get("follow_up"):
        where.append("tanggal_follow_up IS NOT NULL AND tanggal_follow_up <= ?")
        args.append(_hari_ini())
        where.append(f"COALESCE(status_leads, '{STATUS_BELUM}') NOT IN "
                     f"({','.join('?' * len(STATUS_SELESAI))})")
        args += list(STATUS_SELESAI)
    if f.get("untuk_export"):
        where.append(f"COALESCE(status_leads, '{STATUS_BELUM}') NOT IN "
                     f"({','.join('?' * len(STATUS_TANPA_EXPORT))})")
        args += list(STATUS_TANPA_EXPORT)
    if f.get("q"):
        pola = f"%{f['q']}%"
        where.append("(nama_bisnis LIKE ? OR nama_gmaps LIKE ? OR alamat LIKE ? "
                     "OR kategori LIKE ? OR email LIKE ? OR telepon LIKE ? "
                     "OR instagram LIKE ?)")
        args += [pola] * 7
    return " WHERE " + " AND ".join(where), args


@_di_ruang
def query(f=None, urut="skor", limit=50, offset=0):
    """Lead aktif sesuai filter. Return (rows, total)."""
    f = f or {}
    klausa, args = _where(f)
    order = db.urutan_dengan_pin(URUTAN.get(urut, URUTAN["skor"]))
    with db._lock:
        conn = db.get_conn()
        total = conn.execute(f"SELECT COUNT(*) AS n FROM businesses{klausa}",
                             args).fetchone()["n"]
        sql = f"SELECT * FROM businesses{klausa} ORDER BY {order}"
        if limit:
            sql += " LIMIT ? OFFSET ?"
            rows = conn.execute(sql, args + [int(limit), int(offset)]).fetchall()
        else:
            rows = conn.execute(sql, args).fetchall()
    return [dict(r) for r in rows], total


def _wajib_ai(atur=None):
    """
    Wajib lolos AI hanya bila validasi AI memang bisa jalan — kalau AI mati /
    kunci kosong, antrean BD tidak boleh kosong selamanya.
    """
    from scrapers import validasi_ai
    atur = atur or pengaturan()
    return (str(atur.get("ai_wajib_siap") or "1") == "1"
            and validasi_ai.siap(validasi_ai.atur(RUANG))[0])


def _kunci_tab_review():
    """Yang menunggu review: hasil AI "valid"; tanpa AI, semua yang belum direview."""
    return "ai_setujui" if _wajib_ai() else "review"


def tab_leads():
    """Tab halaman Leads Venue: + review manusia. Kondisi SQL-nya di db._sql_tab."""
    dasar = list(db.TAB_LEADS_NEXSTADIA)
    return ([(_kunci_tab_review(), "Perlu Review")] + dasar + [("ditolak", "Ditolak")])


@_di_ruang
def hitung_tab(f=None):
    return db.hitung_tab(*_where(f or {}, pakai_tab=False, sertakan_disaring=True),
                         tabs=tab_leads())


@_di_ruang
def get(place_key):
    return db.get(place_key)


@_di_ruang
def nilai_unik(kolom):
    if kolom not in KOLOM_UNIK:
        return []
    with db._lock:
        cur = db.get_conn().execute(
            f"SELECT DISTINCT {kolom} AS v FROM businesses WHERE {_AKTIF} "
            f"AND {kolom} IS NOT NULL AND {kolom} != '' ORDER BY v")
        return [r["v"] for r in cur.fetchall()]


@_di_ruang
def cabor_unik():
    """Kunci cabor yang ada di database, urut sesuai daftar CABOR."""
    with db._lock:
        rows = db.get_conn().execute(
            f"SELECT DISTINCT cabor FROM businesses WHERE {_AKTIF} "
            "AND COALESCE(cabor, '') != ''").fetchall()
    ada = {c.strip() for r in rows for c in str(r["cabor"]).split(",") if c.strip()}
    return [(k, lbl) for k, lbl, _ in nexstadia.CABOR if k in ada]


@_di_ruang
def stats():
    tab_review = _kunci_tab_review()
    with db._lock:
        conn = db.get_conn()

        def satu(sql, args=()):
            return conn.execute(sql, args).fetchone()["n"] or 0

        dasar = f"SELECT COUNT(*) AS n FROM businesses WHERE {_AKTIF}"
        venue = sorted(nexstadia.SEGMEN_VENUE)
        isi_venue = f" AND segmen IN ({','.join('?' * len(venue))})"
        return {
            "total": satu(dasar),
            "venue": satu(dasar + isi_venue, venue),
            "tinggi": satu(dasar + " AND tier = ?", (nexstadia.TIER_TINGGI,)),
            "manual": satu(dasar + " AND status_booking = ?" + isi_venue,
                           (nexstadia.STATUS_MANUAL, *venue)),
            "pesaing": satu(dasar + " AND status_booking = ?",
                            (nexstadia.STATUS_PESAING,)),
            "punya_wa": satu(dasar + " AND COALESCE(whatsapp_link, '') != ''"),
            "punya_email": satu(dasar + " AND COALESCE(email, '') != ''"),
            "belum_dihubungi": satu(
                dasar + f" AND COALESCE(status_leads, '{STATUS_BELUM}') = ?",
                (STATUS_BELUM,)),
            "follow_up_hari_ini": satu(
                dasar + " AND tanggal_follow_up IS NOT NULL AND tanggal_follow_up <= ?"
                f" AND COALESCE(status_leads, '{STATUS_BELUM}') NOT IN "
                f"({','.join('?' * len(STATUS_SELESAI))})",
                (_hari_ini(), *STATUS_SELESAI)),
            "deal": satu(dasar + " AND status_leads = 'Deal'"),
            "siap": satu(dasar + f" AND COALESCE(siap_bd, 0) = 1 AND "
                         f"COALESCE(status_leads, '{STATUS_BELUM}') = ?", (STATUS_BELUM,)),
            "siap_tanpa_bd": satu(dasar + f" AND COALESCE(siap_bd, 0) = 1 AND "
                                  f"COALESCE(bd, '') = '' AND "
                                  f"COALESCE(status_leads, '{STATUS_BELUM}') = ?", (STATUS_BELUM,)),
            "perlu_review": satu(dasar + f" AND {db._sql_tab(tab_review)}"),
            "tab_review": tab_review,
            "dilewati": satu("SELECT COUNT(*) AS n FROM dilewati"),
        }


# ─── Analitik pasar ───────────────────────────────────────────────────────────

@_di_ruang
def analitik():
    """
    Ringkasan pasar untuk halaman Analitik: per kota, per segmen, cara booking,
    platform pesaing, paket, corong CRM, dan cakupan pencarian.
    """
    with db._lock:
        conn = db.get_conn()
        aktif = f"FROM businesses WHERE {_AKTIF}"

        def kelompok(kolom, batas=50):
            return [dict(r) for r in conn.execute(
                f"SELECT COALESCE(NULLIF({kolom}, ''), '(kosong)') AS nama, COUNT(*) AS n "
                f"{aktif} GROUP BY 1 ORDER BY n DESC LIMIT {int(batas)}").fetchall()]

        venue = sorted(nexstadia.SEGMEN_VENUE)
        tanda = ",".join("?" * len(venue))
        per_kota = [dict(r) for r in conn.execute(
            "SELECT COALESCE(NULLIF(kota, ''), NULLIF(area_pencarian, ''), '(kosong)') AS kota, "
            "COUNT(*) AS total, "
            f"SUM(CASE WHEN segmen IN ({tanda}) THEN 1 ELSE 0 END) AS venue, "
            "SUM(CASE WHEN tier = 'Tinggi' THEN 1 ELSE 0 END) AS tinggi, "
            "SUM(CASE WHEN status_booking = ? THEN 1 ELSE 0 END) AS manual, "
            "SUM(CASE WHEN status_booking = ? THEN 1 ELSE 0 END) AS pesaing, "
            f"SUM(CASE WHEN COALESCE(status_leads, '{STATUS_BELUM}') = '{STATUS_BELUM}' "
            "AND tier = 'Tinggi' THEN 1 ELSE 0 END) AS siap, "
            "SUM(CASE WHEN status_leads = 'Deal' THEN 1 ELSE 0 END) AS deal, "
            "ROUND(AVG(COALESCE(skor_pembeli, 0)), 0) AS skor "
            f"{aktif} GROUP BY 1 ORDER BY siap DESC, tinggi DESC, total DESC LIMIT 60",
            venue + [nexstadia.STATUS_MANUAL, nexstadia.STATUS_PESAING]).fetchall()]

        # Matriks kota × segmen (10 kota teratas × segmen venue).
        kota_atas = [k["kota"] for k in per_kota[:10]]
        matriks = {}
        for r in conn.execute(
                "SELECT COALESCE(NULLIF(kota, ''), NULLIF(area_pencarian, ''), '(kosong)') AS kota, "
                f"segmen, COUNT(*) AS n {aktif} GROUP BY 1, 2").fetchall():
            if r["kota"] in kota_atas:
                matriks.setdefault(r["kota"], {})[r["segmen"] or "Lainnya"] = r["n"]

        pesaing = {}
        for r in conn.execute(
                f"SELECT platform_booking {aktif} AND COALESCE(platform_booking, '') != ''"):
            for p in str(r["platform_booking"]).split(","):
                p = p.strip()
                if p:
                    pesaing[p] = pesaing.get(p, 0) + 1

        cabor = {}
        for r in conn.execute(f"SELECT cabor {aktif} AND COALESCE(cabor, '') != ''"):
            for c in str(r["cabor"]).split(","):
                c = c.strip()
                if c:
                    cabor[c] = cabor.get(c, 0) + 1

        cakupan = [dict(r) for r in conn.execute(
            "SELECT keyword, area, COUNT(*) AS kali, MAX(run_at) AS terakhir, "
            "SUM(total_ditemukan) AS ditemukan, SUM(baru) AS baru "
            "FROM searches GROUP BY keyword, area ORDER BY terakhir DESC LIMIT 200").fetchall()]

        corong = kelompok(f"COALESCE(status_leads, '{STATUS_BELUM}')", 20)

    urut_status = {s: i for i, s in enumerate(nexstadia.STATUS_PILIHAN)}
    corong.sort(key=lambda x: urut_status.get(x["nama"], 99))
    return {
        "per_kota": per_kota,
        "kota_atas": kota_atas,
        "matriks": matriks,
        "segmen": kelompok("segmen"),
        "booking": kelompok("status_booking"),
        "paket": kelompok("paket_rekomendasi"),
        "tier": kelompok("tier"),
        "pesaing": sorted(pesaing.items(), key=lambda x: -x[1]),
        "cabor": sorted(((nexstadia.LABEL_CABOR.get(k, k), n) for k, n in cabor.items()),
                        key=lambda x: -x[1]),
        "corong": corong,
        "cakupan": cakupan,
    }


# ─── Tambah manual & edit lead ───────────────────────────────────────────────

KOLOM_EDIT = ("nama_bisnis", "kategori", "segmen", "alamat", "kota", "telepon",
              "email", "email_lain", "website", "instagram", "nama_pic", "linkedin_pic")
AWALAN_MANUAL = "manual:"


def rapikan_linkedin(url):
    """URL profil/halaman LinkedIn yang rapi, atau "" bila bukan alamat linkedin.com."""
    v = str(url or "").strip()
    if v and not re.match(r"https?://", v, re.I):
        v = "https://" + v
    try:
        u = urlsplit(v)
        host = (u.hostname or "").lower()
    except ValueError:
        return ""
    if host != "linkedin.com" and not host.endswith(".linkedin.com"):
        return ""
    m = re.match(r"/(in|company)/([^/\s\"'<>]+)", u.path)
    return f"https://www.linkedin.com/{m.group(1)}/{m.group(2)}/" if m else ""


def _bersihkan_input(data):
    hasil = {}
    for k in KOLOM_EDIT:
        if k not in (data or {}):
            continue
        v = re.sub(r"\s+", " ", str(data.get(k) or "")).strip()
        if k == "email":
            v = v.lower()
        elif k == "email_lain":
            v = "; ".join(dict.fromkeys(
                e.lower() for e in re.split(r"[;,\s]+", v) if e.strip()))
        elif k == "website" and v and not re.match(r"https?://", v, re.I):
            v = "https://" + v
        elif k == "instagram" and v and not re.match(r"https?://", v, re.I):
            v = "https://www.instagram.com/" + v.lstrip("@").strip("/")
        elif k == "linkedin_pic":
            v = rapikan_linkedin(v)
        hasil[k] = v
    if hasil.get("segmen") and hasil["segmen"] not in nexstadia.NAMA_SEGMEN:
        hasil["segmen"] = ""
    return hasil


def _digit_telepon(nomor):
    d = re.sub(r"\D", "", str(nomor or ""))
    return d[-9:] if len(d) >= 8 else ""


@_di_ruang
def cek_bentrok(data, kecuali=None):
    """Peringatan duplikat (email / telepon / nama sama) sebelum menyimpan."""
    d = _bersihkan_input(data)
    lama = (db.get(kecuali) or {}) if kecuali else {}
    pesan = []
    sudah = {e.lower() for e in kontak.email_semua(lama)}
    emails = [e for e in [d.get("email")] + str(d.get("email_lain") or "").split(";")
              if e and e.strip().lower() not in sudah]
    for email, nama in db.email_dipakai(emails, kecuali).items():
        pesan.append(f"Email {email} sudah dipakai lead \"{nama}\".")
    tel = _digit_telepon(d.get("telepon"))
    if tel and tel == _digit_telepon(lama.get("telepon")):
        tel = ""
    nama = (d.get("nama_bisnis") or "").lower()
    if nama == (lama.get("nama_bisnis") or "").lower():
        nama = ""
    with db._lock:
        rows = db.get_conn().execute(
            "SELECT place_key, nama_bisnis, telepon FROM businesses WHERE place_key != ? "
            "AND (COALESCE(telepon, '') != '' OR LOWER(COALESCE(nama_bisnis, '')) = ?)",
            (kecuali or "", nama)).fetchall()
    for r in rows:
        if tel and _digit_telepon(r["telepon"]) == tel:
            pesan.append(f"Nomor {d['telepon']} sudah dipakai lead \"{r['nama_bisnis']}\".")
        elif nama and (r["nama_bisnis"] or "").lower() == nama:
            pesan.append(f"Sudah ada lead bernama \"{r['nama_bisnis']}\".")
    return list(dict.fromkeys(pesan))[:6]


@_di_ruang
def tambah_manual(data):
    """Simpan lead yang diinput user (bukan dari Google Maps). Return place_key."""
    row = _bersihkan_input(data)
    if row.get("segmen"):
        row["kolom_dikunci"] = "segmen"
    else:
        row.pop("segmen", None)
    row.update(place_key=AWALAN_MANUAL + uuid.uuid4().hex[:12],
               area_pencarian="Input manual", lolos_filter=1)
    db.upsert_business(row)
    saring_kualitas(cek_email=False)
    return row["place_key"]


_KOLOM_TURUNAN = ("whatsapp_link", "whatsapp_lain", "website_utama", "instagram",
                  "facebook", "tiktok", "youtube", "segmen", "cabor", "status_booking",
                  "platform_booking", "jumlah_lapangan", "paket_rekomendasi",
                  "fitur_relevan", "sinyal_venue", "skor_pembeli", "tier",
                  "alasan_pitch", "skor_popularitas")


@_di_ruang
def edit_lead(place_key, data):
    """Ubah kolom KOLOM_EDIT satu lead, kunci kolom yang berubah, hitung ulang skor."""
    lama = db.get(place_key)
    if not lama:
        return None
    baru = _bersihkan_input(data)
    kunci = db.kolom_terkunci(lama)
    if "segmen" in baru and not baru["segmen"]:
        baru.pop("segmen")
        kunci.discard("segmen")
    lama_rapi = _bersihkan_input({k: lama.get(k) for k in baru})
    berubah = {k: v for k, v in baru.items() if lama_rapi.get(k, "") != v}
    if "segmen" in baru:
        kunci.add("segmen")
    kunci |= set(berubah) - {"nama_pic", "linkedin_pic"}

    row = dict(lama)
    row.update(berubah)
    row["kolom_dikunci"] = ",".join(sorted(kunci))
    if ("nama_bisnis" in berubah and not lama.get("nama_gmaps")
            and not str(place_key).startswith(AWALAN_MANUAL)):
        row["nama_gmaps"] = lama.get("nama_bisnis")
    if "telepon" in berubah:
        row["whatsapp_link"] = ""
    if "website" in berubah:
        row["website_utama"] = ""
        row["status_booking"] = ""   # dinilai ulang dari website baru
    nexstadia.nilai_lead(row, jumlah_cabang=db.hitung_cabang(row.get("nama_bisnis")))

    simpan = list(dict.fromkeys(list(berubah) + ["kolom_dikunci", "nama_gmaps"]
                                + list(_KOLOM_TURUNAN)))
    with db._lock:
        conn = db.get_conn()
        conn.execute(
            f"UPDATE businesses SET {', '.join(f'{k} = ?' for k in simpan)} "
            f"WHERE place_key = ?", [row.get(k) for k in simpan] + [place_key])
        conn.commit()
    saring_kualitas(cek_email=False)
    return db.get(place_key)


@_di_ruang
def nilai_ulang_semua():
    """
    Hitung ulang skor/segmen/paket semua lead dengan aturan scrapers/nexstadia.py
    terbaru (setelah aturan diubah). Data website lama dipertahankan. Return jumlah.
    """
    with db._lock:
        rows = [dict(r) for r in db.get_conn().execute("SELECT * FROM businesses")]
    for row in rows:
        nexstadia.nilai_lead(row, jumlah_cabang=db.hitung_cabang(row.get("nama_bisnis")))
    kolom = [k for k in _KOLOM_TURUNAN if k != "instagram"]
    with db._lock:
        conn = db.get_conn()
        conn.executemany(
            f"UPDATE businesses SET {', '.join(f'{k} = ?' for k in kolom)} "
            "WHERE place_key = ?", [[r.get(k) for k in kolom] + [r["place_key"]] for r in rows])
        conn.commit()
    saring_kualitas(cek_email=False)
    return len(rows)


# ─── CRM & pengaturan ─────────────────────────────────────────────────────────

@_di_ruang
def update_crm(place_key, status=None, catatan=None, tanggal_follow_up=None,
               nama_pic=None):
    atur = pengaturan()
    undangan = status == STATUS_LINKEDIN
    if undangan and tanggal_follow_up is None:
        # db.update_crm (dipakai semua menu) tidak mengenal kanal LinkedIn, jadi
        # tanggal kontak, kanal, dan jadwal follow-up-nya diisi di sini.
        tanggal_follow_up = (datetime.now() + timedelta(days=int(atur["fu1_hari"] or 3))
                             ).strftime("%Y-%m-%d")
    row = db.update_crm(place_key, status=status, catatan=catatan,
                        tanggal_follow_up=tanggal_follow_up, nama_pic=nama_pic,
                        fu1_hari=atur["fu1_hari"], fu2_hari=atur["fu2_hari"])
    if row and undangan:
        kanal = set(filter(None, str(row.get("kanal_kontak") or "").split(","))) | {"linkedin"}
        _isi(place_key, tanggal_dihubungi=_hari_ini(), kanal_kontak=",".join(sorted(kanal)))
        row = db.get(place_key)
    return row


def _isi(place_key, **kolom):
    """Tulis kolom milik user pada satu lead (nama kolom selalu dari kode, bukan input)."""
    with db._lock:
        conn = db.get_conn()
        n = conn.execute(f"UPDATE businesses SET {', '.join(f'{k} = ?' for k in kolom)} "
                         "WHERE place_key = ?", list(kolom.values()) + [place_key]).rowcount
        conn.commit()
    return n


# ─── Review manusia, PIC LinkedIn, izin WA ───────────────────────────────────

@_di_ruang
def review(keys, status, catatan=None, oleh=""):
    """
    Setujui / tolak / kembalikan ke antrean review, lalu hitung ulang Siap BD.

    Menyetujui hanya bisa setelah lead lolos AI (bila validasi AI aktif).
    Return {jumlah, siap, dilewati: ["Nama (alasan)", ...]}.
    """
    if status not in nexstadia.STATUS_REVIEW:
        raise ValueError("Status review tidak dikenal")
    wajib_ai = status == REVIEW_OK and _wajib_ai()
    belum = status == REVIEW_BELUM
    diubah, dilewati = [], []
    for k in dict.fromkeys(keys or []):
        row = db.get(k)
        if not row:
            continue
        alasan = nexstadia.alasan_ai(row) if wajib_ai else ""
        if alasan:
            dilewati.append(f"{row.get('nama_bisnis') or k} ({alasan})")
            continue
        ubah = {"status_review": status,
                "direview_oleh": None if belum else (str(oleh or "").strip() or None),
                "tanggal_review": None if belum else _hari_ini()}
        if belum:
            ubah["catatan_review"] = None
        elif catatan is not None:
            ubah["catatan_review"] = str(catatan).strip()[:300] or None
        _isi(k, **ubah)
        diubah.append(k)
    if diubah:
        saring_kualitas(cek_email=False)
    siap = sum(1 for k in diubah if (db.get(k) or {}).get("siap_bd"))
    return {"jumlah": len(diubah), "siap": siap, "dilewati": dilewati}


@_di_ruang
def simpan_pic(place_key, nama_pic, linkedin_pic):
    """Catat PIC + profil LinkedIn-nya. ValueError bila URL bukan profil LinkedIn."""
    url = rapikan_linkedin(linkedin_pic)
    if str(linkedin_pic or "").strip() and not url:
        raise ValueError("Isi alamat profil LinkedIn, mis. https://www.linkedin.com/in/nama")
    _isi(place_key, nama_pic=re.sub(r"\s+", " ", str(nama_pic or "")).strip()[:80],
         linkedin_pic=url)
    saring_kualitas(cek_email=False)
    return db.get(place_key)


@_di_ruang
def set_izin_wa(place_key, izin, oleh=""):
    """Catat / cabut izin dihubungi lewat WhatsApp, beserta tanggal & pencatatnya."""
    oleh = re.sub(r"\s+", " ", str(oleh or "")).strip()[:40]
    nilai = (_hari_ini() + (f" ({oleh})" if oleh else "")) if izin else None
    _isi(place_key, izin_wa=nilai)
    return nilai or ""


@_di_ruang
def pengaturan():
    return db.pengaturan(PENGATURAN_BAWAAN)


@_di_ruang
def simpan_pengaturan(nilai):
    return db.simpan_pengaturan(PENGATURAN_BAWAAN, nilai)



# ─── Saringan "Lead Siap BD" ──────────────────────────────────────────────────

def _digit_wa(link):
    m = re.search(r"wa\.me/(\d+)", str(link or ""))
    return m.group(1) if m else ""


@_di_ruang
def saring_kualitas(cb=None, cek_email=None):
    """
    Tentukan lead mana yang aman & layak diserahkan ke BD (kolom siap_bd).

      1. (opsional) cek MX domain email yang belum pernah dicek — email ke domain
         mati dibuang, email lain naik jadi utama (db.terapkan_cek_email)
      2. nama sapaan rapi untuk template pesan (kualitas.nama_sapaan)
      3. aturan per baris: nexstadia.alasan_belum_siap (termasuk lolos AI dan
         disetujui manusia)
      4. aturan antar-baris: satu nomor WA dipakai beberapa listing (cabang /
         listing ganda) → hanya listing dengan skor tertinggi yang siap; lead
         yang nomornya sudah dipegang BD lain juga ditahan supaya satu pemilik
         tidak dihubungi dua BD.

    Return dict ringkasan {siap, belum, email_dibuang, wa_ganda}.
    """
    from scrapers import kualitas
    atur = pengaturan()
    try:
        skor_min = int(atur.get("skor_min_siap") or nexstadia.SKOR_MIN_SIAP)
    except ValueError:
        skor_min = nexstadia.SKOR_MIN_SIAP
    if cek_email is None:
        cek_email = str(atur.get("cek_email") or "1") == "1"
    wajib_ai = _wajib_ai(atur)

    email_dibuang = 0
    if cek_email:
        domain = db.domain_email_belum_dicek()
        if domain:
            if cb:
                cb(None, f"📧 Cek MX {len(domain)} domain email...", None)
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(max_workers=8) as ex:
                hasil = dict(zip(domain, ex.map(kualitas.cek_domain_email, domain)))
            _, email_dibuang = db.terapkan_cek_email(hasil)

    with db._lock:
        rows = [dict(r) for r in db.get_conn().execute(
            f"SELECT * FROM businesses WHERE {_AKTIF}").fetchall()]

    # Pemilik tiap nomor WA: lead dengan BD lebih dulu, lalu yang sudah disetujui,
    # lalu skor tertinggi. Lead yang ditolak tidak boleh menahan listing lain.
    per_wa = {}
    for r in rows:
        d = _digit_wa(r.get("whatsapp_link"))
        if d:
            per_wa.setdefault(d, []).append(r)
    utama = {}
    for d, daftar in per_wa.items():
        daftar.sort(key=lambda x: (x.get("status_review") == nexstadia.REVIEW_TOLAK,
                                   0 if x.get("bd") else 1, not nexstadia.sudah_disetujui(x),
                                   -(x.get("skor_pembeli") or 0),
                                   x.get("first_seen_at") or ""))
        utama[d] = daftar[0]

    ubah, n_siap, n_ganda = [], 0, 0
    for r in rows:
        alasan = nexstadia.alasan_belum_siap(r, skor_min, wajib_ai=wajib_ai)
        d = _digit_wa(r.get("whatsapp_link"))
        if d and utama[d]["place_key"] != r["place_key"]:
            pemilik = utama[d]
            alasan.append(f"nomor WA sama dengan \"{pemilik.get('nama_bisnis')}\""
                          + (f" (dipegang {pemilik['bd']})" if pemilik.get("bd") else ""))
            n_ganda += 1
        siap = 0 if alasan else 1
        n_siap += siap
        sapaan = kualitas.nama_sapaan(r.get("nama_bisnis")) if r.get("nama_bisnis") else ""
        ubah.append((siap, "; ".join(alasan), sapaan, r["place_key"]))

    with db._lock:
        conn = db.get_conn()
        conn.executemany("UPDATE businesses SET siap_bd = ?, alasan_belum_siap = ?, "
                         "nama_sapaan = ? WHERE place_key = ?", ubah)
        conn.commit()
    ringkas = {"siap": n_siap, "belum": len(rows) - n_siap,
               "email_dibuang": email_dibuang, "wa_ganda": n_ganda}
    if cb:
        cb(None, f"✅ Saringan Siap BD: {n_siap} lead siap dihubungi, "
                 f"{len(rows) - n_siap} ditahan ({n_ganda} nomor WA ganda, "
                 f"{email_dibuang} email mati dibuang).", None)
    return ringkas


# ─── Tim BD ───────────────────────────────────────────────────────────────────

def tim_bd():
    return nexstadia.daftar_bd(pengaturan().get("daftar_bd"))


def tambah_bd(nama, wa="", email=""):
    """
    Daftarkan BD yang namanya diketik langsung di halaman Leads (tanpa membuka
    Pengaturan). Nama yang sudah ada tidak diduplikasi; WA/email yang diisi
    melengkapi data lama. Return daftar tim terbaru.
    """
    nama = re.sub(r"\s+", " ", re.sub(r"[|\r\n]+", " ", str(nama or ""))).strip()[:40]
    if not nama:
        return tim_bd()
    tim = tim_bd()
    ada = next((b for b in tim if b["nama"].lower() == nama.lower()), None)
    if ada:
        ada["wa"] = ada["wa"] or str(wa or "").strip()
        ada["email"] = ada["email"] or str(email or "").strip()
    else:
        tim.append({"nama": nama, "wa": str(wa or "").strip(), "email": str(email or "").strip()})
    def baris(b):
        if b["email"]:
            return f"{b['nama']} | {b['wa']} | {b['email']}"
        return f"{b['nama']} | {b['wa']}" if b["wa"] else b["nama"]
    teks = "\n".join(baris(b) for b in tim)
    simpan_pengaturan({"daftar_bd": teks})
    return tim_bd()


@_di_ruang
def klaim_bd(keys, bd, paksa=False):
    """
    Serahkan lead ke `bd` ("" = lepas). Lead yang sudah dipegang BD LAIN tidak
    dipindah kecuali `paksa`. Return (jumlah_diubah, [nama lead yang bentrok]).
    """
    keys = list(dict.fromkeys(keys or []))
    if not keys:
        return 0, []
    bd = str(bd or "").strip()
    tanda = ",".join("?" * len(keys))
    with db._lock:
        conn = db.get_conn()
        rows = conn.execute(f"SELECT place_key, nama_bisnis, bd FROM businesses "
                            f"WHERE place_key IN ({tanda})", keys).fetchall()
        bentrok = [f"{r['nama_bisnis']} ({r['bd']})" for r in rows
                   if r["bd"] and bd and r["bd"] != bd and not paksa]
        boleh = [r["place_key"] for r in rows
                 if paksa or not r["bd"] or not bd or r["bd"] == bd]
        if bd == "":
            boleh = [r["place_key"] for r in rows]
        if boleh:
            conn.executemany(
                "UPDATE businesses SET bd = ?, bd_diklaim = ? WHERE place_key = ?",
                [(bd or None, _hari_ini() if bd else None, k) for k in boleh])
            conn.commit()
    return len(boleh), bentrok


@_di_ruang
def bagi_rata(bds, f=None, batas=0):
    """
    Bagi lead Siap BD yang belum punya BD ke beberapa BD secara bergiliran,
    urut skor tertinggi dulu (setiap BD dapat porsi kualitas yang setara).
    Lead satu kota diusahakan jatuh ke BD yang sama. Return {bd: jumlah}.
    """
    bds = [b for b in dict.fromkeys(str(x).strip() for x in (bds or [])) if b]
    if not bds:
        return {}
    f = dict(f or {})
    f.update(siap=True, bd=BD_KOSONG, tab="belum")
    rows, _ = query(f, urut="skor", limit=int(batas or 0))
    # Kelompok per kota, kota terbesar dulu; tiap kota diberikan ke BD dengan
    # beban paling ringan saat itu.
    per_kota = {}
    for r in rows:
        per_kota.setdefault(r.get("kota") or r.get("area_pencarian") or "-", []).append(r)
    beban = {b: 0 for b in bds}
    pasangan = []
    for _, daftar in sorted(per_kota.items(), key=lambda x: -len(x[1])):
        b = min(bds, key=lambda x: beban[x])
        for r in daftar:
            pasangan.append((b, _hari_ini(), r["place_key"]))
            beban[b] += 1
    with db._lock:
        conn = db.get_conn()
        conn.executemany("UPDATE businesses SET bd = ?, bd_diklaim = ? "
                         "WHERE place_key = ? AND COALESCE(bd, '') = ''", pasangan)
        conn.commit()
    return beban


@_di_ruang
def stats_bd():
    """Kinerja per BD untuk halaman Analitik."""
    with db._lock:
        rows = db.get_conn().execute(
            "SELECT COALESCE(NULLIF(bd, ''), '(belum dibagi)') AS bd, COUNT(*) AS total, "
            f"SUM(CASE WHEN COALESCE(status_leads, '{STATUS_BELUM}') = '{STATUS_BELUM}' "
            "THEN 1 ELSE 0 END) AS belum, "
            "SUM(CASE WHEN COALESCE(tanggal_dihubungi, '') != '' THEN 1 ELSE 0 END) AS dihubungi, "
            "SUM(CASE WHEN status_leads = 'Membalas' THEN 1 ELSE 0 END) AS membalas, "
            "SUM(CASE WHEN status_leads IN ('Demo Dijadwalkan', 'Trial / Voucher') "
            "THEN 1 ELSE 0 END) AS demo, "
            "SUM(CASE WHEN status_leads = 'Deal' THEN 1 ELSE 0 END) AS deal, "
            "SUM(CASE WHEN tanggal_follow_up IS NOT NULL AND tanggal_follow_up != '' "
            f"AND tanggal_follow_up <= ? AND COALESCE(status_leads, '') NOT IN "
            f"({','.join('?' * len(STATUS_SELESAI))}) THEN 1 ELSE 0 END) AS fu "
            f"FROM businesses WHERE {_AKTIF} AND (COALESCE(bd, '') != '' OR "
            "COALESCE(siap_bd, 0) = 1) GROUP BY 1 ORDER BY deal DESC, dihubungi DESC",
            (_hari_ini(), *STATUS_SELESAI)).fetchall()
    return [dict(r) for r in rows]


# ─── Validasi AI (scrapers/validasi_ai.py) ───────────────────────────────────

@_di_ruang
def keys_validasi(keys=None, f=None, run_id=None, ulang=False, batas=0):
    """Lead yang akan divalidasi AI (lihat db.keys_validasi)."""
    return db.keys_validasi(*db.where_validasi(_where, keys, f, run_id),
                            ulang=ulang, batas=batas)


@_di_ruang
def hitung_validasi(keys=None, f=None):
    return db.hitung_validasi(*db.where_validasi(_where, keys, f))


simpan_ai = _di_ruang(db.simpan_ai)
kembalikan_nama_ai = _di_ruang(db.kembalikan_nama_ai)


@_di_ruang
def kembalikan(keys):
    """Keluarkan lead dari tab Disaring (ditandai sudah dicek user)."""
    return db.set_verifikasi(keys, "valid", "")
