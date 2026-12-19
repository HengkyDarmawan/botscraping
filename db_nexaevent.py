"""
db_nexaevent.py — Akses data ruang "nexaevent" (data/nexaevent.db).

Calon vendor rekanan Nexa Event dari Google Maps & Threads. Isinya: filter CRM
(kategori, sumber, bintang minimal, ulasan minimal, followers minimal), alur
REVIEW sebelum kontak, saringan duplikat lintas sumber (nomor WA / Instagram /
email yang sama antara hasil Maps dan Threads), pengaturan pesan, dan
tambah/edit vendor manual. Semua fungsi publik memaksa ruang "nexaevent".
"""
import functools
import re
import uuid
from datetime import datetime

import db
from scrapers import kontak, nexaevent
from scrapers.nexaevent import (KATEGORI_DIKECUALIKAN, REVIEW_BELUM, REVIEW_OK, REVIEW_TOLAK,
                                STATUS_BELUM, STATUS_SELESAI, STATUS_TANPA_EXPORT)

RUANG = "nexaevent"

PENGATURAN_BAWAAN = dict(
    nexaevent.PESAN_BAWAAN,
    fu1_hari="3", fu2_hari="7",
    kategori_dikecualikan=KATEGORI_DIKECUALIKAN,
    cek_email="1",
    # Nama reviewer yang tercatat saat menyetujui/menolak (diisi di halaman Review).
    reviewer="",
    # Filter ketat venue: kafe/resto tanpa bukti ruang & kapasitas acara disembunyikan,
    # jaringan kafe/gerai cepat saji & kios minuman dilewati saat scraping.
    venue_ketat="1",
    kapasitas_min=str(nexaevent.KAPASITAS_MIN),
    rantai_dikecualikan=nexaevent.RANTAI_BAWAAN,
    versi_aturan="",
)
AWALAN_SARING = "venue: "


def _di_ruang(fn):
    @functools.wraps(fn)
    def bungkus(*a, **kw):
        with db.ruang(RUANG):
            return fn(*a, **kw)
    return bungkus


def _hari_ini():
    return datetime.now().strftime("%Y-%m-%d")


hapus_leads = _di_ruang(db.hapus_leads)
set_pin = _di_ruang(db.set_pin)
bersihkan_tertunda = _di_ruang(db.bersihkan_tertunda)
lewati_aktif = _di_ruang(db.lewati_aktif)

_AKTIF = db.SQL_AKTIF
_REVIEW = f"COALESCE(status_review, '{REVIEW_BELUM}')"

URUTAN = {
    "skor": "COALESCE(skor_pembeli, 0) DESC, nama_bisnis",
    "bintang": "COALESCE(rating, 0) DESC, COALESCE(jumlah_ulasan, 0) DESC",
    "ulasan": "COALESCE(jumlah_ulasan, 0) DESC",
    "followers": "COALESCE(threads_followers, 0) DESC",
    "terbaru": "first_seen_at DESC",
    "nama": "nama_bisnis COLLATE NOCASE ASC",
    "follow_up": "tanggal_follow_up IS NULL, tanggal_follow_up ASC",
    "dihubungi": "COALESCE(tanggal_dihubungi, '') DESC, COALESCE(skor_pembeli, 0) DESC",
}
KOLOM_UNIK = {"segmen", "tier", "area_pencarian", "kota", "sumber", "kata_kunci", "jenis_venue"}


def _angka(v, jenis=float):
    try:
        return jenis(str(v).replace(",", ".")) if str(v or "").strip() else None
    except ValueError:
        return None


def _where(f, pakai_tab=True):
    # "Disaring" = venue tidak layak yang disembunyikan mode ketat.
    where, args = ([db.SQL_AKTIF_DASAR, "COALESCE(verifikasi, '') = 'disaring'"]
                   if f.get("disaring") else [_AKTIF]), []
    if f.get("keys"):
        keys = list(f["keys"])
        where.append(f"place_key IN ({','.join('?' * len(keys))})")
        args += keys
    if f.get("run"):
        where.append("place_key IN (SELECT place_key FROM run_leads WHERE run_id = ?)")
        args.append(f["run"])
    for kolom in ("segmen", "tier", "area_pencarian", "kota", "sumber"):
        if f.get(kolom):
            where.append(f"{kolom} = ?")
            args.append(f[kolom])
    if f.get("kelayakan"):
        where.append("kelayakan_venue = ?")
        args.append(f["kelayakan"])
    if f.get("jenis_venue"):
        where.append("jenis_venue = ?")
        args.append(f["jenis_venue"])
    kap = _angka(f.get("kapasitas_min"), int)
    if kap:
        where.append("COALESCE(kapasitas_est, 0) >= ?")
        args.append(kap)
    if f.get("status_review"):
        where.append(f"{_REVIEW} = ?")
        args.append(f["status_review"])
    if f.get("status"):
        where.append(f"COALESCE(status_leads, '{STATUS_BELUM}') = ?")
        args.append(f["status"])
    r = _angka(f.get("rating_min"))
    if r:
        where.append("COALESCE(rating, 0) >= ?")
        args.append(r)
    u = _angka(f.get("ulasan_min"), int)
    if u:
        where.append("COALESCE(jumlah_ulasan, 0) >= ?")
        args.append(u)
    fo = _angka(f.get("followers_min"), int)
    if fo:
        where.append("COALESCE(threads_followers, 0) >= ?")
        args.append(fo)
    if f.get("skor_min") is not None:
        where.append("COALESCE(skor_pembeli, 0) >= ?")
        args.append(int(f["skor_min"]))
    kondisi = db.kondisi_kontak(f.get("kontak"))
    if kondisi:
        where.append(kondisi)
    if f.get("duplikat") == "ya":
        where.append("COALESCE(duplikat_dari, '') != ''")
    elif f.get("duplikat") == "tidak":
        where.append("COALESCE(duplikat_dari, '') = ''")
    if db.kondisi_ai(f.get("ai")):
        where.append(db.kondisi_ai(f["ai"]))
    if f.get("hasil_kontak"):
        where.append("hasil_kontak = ?")
        args.append(f["hasil_kontak"])
    if pakai_tab and db._sql_tab(f.get("tab")):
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
        if f.get("hanya_disetujui"):
            where.append(f"{_REVIEW} = '{REVIEW_OK}'")
    if f.get("q"):
        pola = f"%{f['q']}%"
        where.append("(nama_bisnis LIKE ? OR alamat LIKE ? OR kategori LIKE ? OR email LIKE ? "
                     "OR telepon LIKE ? OR instagram LIKE ? OR threads_username LIKE ? "
                     "OR threads_bio LIKE ?)")
        args += [pola] * 8
    return " WHERE " + " AND ".join(where), args


@_di_ruang
def query(f=None, urut="skor", limit=50, offset=0):
    f = f or {}
    klausa, args = _where(f)
    order = db.urutan_dengan_pin(URUTAN.get(urut, URUTAN["skor"]))
    with db._lock:
        conn = db.get_conn()
        total = conn.execute(f"SELECT COUNT(*) AS n FROM businesses{klausa}", args).fetchone()["n"]
        sql = f"SELECT * FROM businesses{klausa} ORDER BY {order}"
        if limit:
            rows = conn.execute(sql + " LIMIT ? OFFSET ?", args + [int(limit), int(offset)]).fetchall()
        else:
            rows = conn.execute(sql, args).fetchall()
    return [dict(r) for r in rows], total


@_di_ruang
def hitung_tab(f=None):
    return db.hitung_tab(*_where(f or {}, pakai_tab=False), tabs=db.TAB_LEADS_NEXAEVENT)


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
def stats():
    with db._lock:
        conn = db.get_conn()

        def satu(sql, args=()):
            return conn.execute(sql, args).fetchone()["n"] or 0

        dasar = f"SELECT COUNT(*) AS n FROM businesses WHERE {_AKTIF}"
        return {
            "total": satu(dasar),
            "perlu_review": satu(dasar + f" AND {_REVIEW} = ?", (REVIEW_BELUM,)),
            "disetujui": satu(dasar + f" AND {_REVIEW} = ?", (REVIEW_OK,)),
            "siap_kontak": satu(dasar + f" AND {_REVIEW} = ? AND "
                                f"COALESCE(status_leads, '{STATUS_BELUM}') = ?",
                                (REVIEW_OK, STATUS_BELUM)),
            "ditolak": satu(dasar + f" AND {_REVIEW} = ?", (REVIEW_TOLAK,)),
            "maps": satu(dasar + " AND sumber = ?", (nexaevent.SUMBER_MAPS,)),
            "threads": satu(dasar + " AND sumber = ?", (nexaevent.SUMBER_THREADS,)),
            "bintang_45": satu(dasar + " AND COALESCE(rating, 0) >= 4.5"),
            "follow_up_hari_ini": satu(
                dasar + " AND tanggal_follow_up IS NOT NULL AND tanggal_follow_up <= ?"
                f" AND COALESCE(status_leads, '{STATUS_BELUM}') NOT IN "
                f"({','.join('?' * len(STATUS_SELESAI))})", (_hari_ini(), *STATUS_SELESAI)),
            "deal": satu(dasar + " AND status_leads = 'Deal'"),
            "venue_layak": satu(dasar + " AND kelayakan_venue = 'Layak'"),
            "venue_dicek": satu(dasar + " AND kelayakan_venue = 'Perlu dicek'"),
            "venue_disaring": satu("SELECT COUNT(*) AS n FROM businesses WHERE "
                                   f"{db.SQL_AKTIF_DASAR} AND COALESCE(verifikasi, '') = 'disaring'"),
        }


@_di_ruang
def per_kategori():
    """[(kategori, total, perlu_review, disetujui)] untuk ringkasan halaman scraper."""
    with db._lock:
        rows = db.get_conn().execute(
            f"SELECT COALESCE(segmen, 'Lainnya') AS k, COUNT(*) AS n, "
            f"SUM(CASE WHEN {_REVIEW} = '{REVIEW_BELUM}' THEN 1 ELSE 0 END) AS belum, "
            f"SUM(CASE WHEN {_REVIEW} = '{REVIEW_OK}' THEN 1 ELSE 0 END) AS ok "
            f"FROM businesses WHERE {_AKTIF} GROUP BY 1 ORDER BY n DESC").fetchall()
    return [dict(r) for r in rows]


# ─── Review ───────────────────────────────────────────────────────────────────

@_di_ruang
def review(keys, status, catatan=None, oleh=""):
    """Setujui / tolak / kembalikan ke antrean review. Return jumlah baris."""
    if status not in nexaevent.STATUS_REVIEW:
        raise ValueError("Status review tidak dikenal")
    keys = list(dict.fromkeys(keys or []))
    if not keys:
        return 0
    belum = status == REVIEW_BELUM
    with db._lock:
        conn = db.get_conn()
        for k in keys:
            ubah = {"status_review": status,
                    "direview_oleh": None if belum else (str(oleh or "").strip() or None),
                    "tanggal_review": None if belum else _hari_ini()}
            if catatan is not None:
                ubah["catatan_review"] = catatan
            conn.execute(f"UPDATE businesses SET {', '.join(f'{c} = ?' for c in ubah)} "
                         "WHERE place_key = ?", list(ubah.values()) + [k])
        conn.commit()
    return len(keys)


@_di_ruang
def set_kelayakan(keys, nilai):
    """
    Reviewer menetapkan kelayakan venue ("" = kembali otomatis). Skor dihitung
    ulang; venue yang dinyatakan Layak/Perlu dicek keluar dari daftar disaring.
    """
    if nilai not in ("", *nexaevent.KELAYAKAN):
        raise ValueError("Nilai kelayakan tidak dikenal")
    keys = list(dict.fromkeys(keys or []))
    with db._lock:
        conn = db.get_conn()
        for k in keys:
            r = conn.execute("SELECT * FROM businesses WHERE place_key = ?", (k,)).fetchone()
            if not r:
                continue
            row = dict(r)
            row["kelayakan_manual"] = nilai or None
            nexaevent.nilai_lead(row, jumlah_cabang=db.hitung_cabang(row.get("nama_bisnis")))
            ubah = {c: row.get(c) for c in ("kelayakan_manual", "kelayakan_venue", "alasan_venue",
                                            "skor_pembeli", "tier", "alasan_pitch")}
            if nilai and nilai != nexaevent.TIDAK_LAYAK and row.get("verifikasi") == "disaring":
                ubah.update(verifikasi="valid", alasan_saring=None)
            conn.execute(f"UPDATE businesses SET {', '.join(f'{c} = ?' for c in ubah)} "
                         "WHERE place_key = ?", list(ubah.values()) + [k])
        conn.commit()
    saring_kualitas(cek_email=False)
    return len(keys)


# ─── Hapus ────────────────────────────────────────────────────────────────────

@_di_ruang
def hapus_sesuai_filter(f, jangan_ambil_lagi=False, kosongkan_lewati=False):
    f = dict(f or {})
    tanpa_filter = not any(v for k, v in f.items() if k not in ("urut", "untuk_export"))
    keys = db.semua_keys() if tanpa_filter else [r["place_key"] for r in query(f, limit=0)[0]]
    lewati = db.kosongkan_lewati() if kosongkan_lewati else 0
    return db.hapus_leads(keys, jangan_ambil_lagi), lewati


# ─── Saringan kualitas & duplikat lintas sumber ──────────────────────────────

def _digit_wa(link):
    m = re.search(r"wa\.me/(\d+)", str(link or ""))
    return m.group(1) if m else ""


def _ig(url):
    m = re.search(r"instagram\.com/([A-Za-z0-9._]+)", str(url or ""), re.I)
    return m.group(1).lower().strip(".") if m else ""


@_di_ruang
def saring_kualitas(cb=None, cek_email=None):
    """
    Setelah setiap run: cek MX email (opsional), nama sapaan rapi, dan tandai
    DUPLIKAT — vendor yang sama sering muncul di Maps dan Threads, atau punya
    beberapa listing. Kunci: nomor WA, akun Instagram, email. Yang dianggap
    utama: sudah direview > skor tertinggi > Maps (punya bintang).
    """
    from scrapers import kualitas
    atur = pengaturan()
    if cek_email is None:
        cek_email = str(atur.get("cek_email") or "1") == "1"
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

    ketat = str(atur.get("venue_ketat") or "1") == "1"
    n_sembunyi = n_kembali = 0
    with db._lock:
        conn = db.get_conn()
        semua = [dict(r) for r in conn.execute(
            f"SELECT * FROM businesses WHERE {db.SQL_AKTIF_DASAR}").fetchall()]
        for r in semua:
            if r.get("segmen") != "Venue & Gedung":
                continue
            tersaring = r.get("verifikasi") == "disaring" and \
                str(r.get("alasan_saring") or "").startswith(AWALAN_SARING)
            tidak_layak = r.get("kelayakan_venue") == nexaevent.TIDAK_LAYAK
            if ketat and tidak_layak and r.get("verifikasi") != "disaring" \
                    and (r.get("status_review") or REVIEW_BELUM) == REVIEW_BELUM:
                conn.execute("UPDATE businesses SET verifikasi = 'disaring', alasan_saring = ? "
                             "WHERE place_key = ?", (AWALAN_SARING + (r.get("alasan_venue") or ""),
                                                     r["place_key"]))
                n_sembunyi += 1
            elif tersaring and (not ketat or not tidak_layak):
                conn.execute("UPDATE businesses SET verifikasi = '', alasan_saring = NULL "
                             "WHERE place_key = ?", (r["place_key"],))
                n_kembali += 1
        conn.commit()
        rows = [dict(r) for r in conn.execute(
            f"SELECT * FROM businesses WHERE {_AKTIF}").fetchall()]

    def urutan(r):
        return (0 if (r.get("status_review") or REVIEW_BELUM) != REVIEW_BELUM else 1,
                -(r.get("skor_pembeli") or 0),
                0 if r.get("sumber") == nexaevent.SUMBER_MAPS else 1,
                r.get("first_seen_at") or "")

    rows.sort(key=urutan)
    pemilik = {}
    dup = {}
    for r in rows:
        kunci = [("wa", _digit_wa(r.get("whatsapp_link"))), ("ig", _ig(r.get("instagram"))),
                 ("em", str(r.get("email") or "").lower().strip())]
        utama = next((pemilik[k] for k in kunci if k[1] and k in pemilik), None)
        if utama and utama["place_key"] != r["place_key"]:
            dup[r["place_key"]] = f"{utama.get('nama_bisnis')} ({utama.get('sumber') or '-'})"
        else:
            for k in kunci:
                if k[1]:
                    pemilik.setdefault(k, r)

    ubah = [(dup.get(r["place_key"], ""),
             kualitas.nama_sapaan(r.get("nama_bisnis")) if r.get("nama_bisnis") else "",
             r["place_key"]) for r in rows]
    with db._lock:
        conn = db.get_conn()
        conn.executemany("UPDATE businesses SET duplikat_dari = ?, nama_sapaan = ? "
                         "WHERE place_key = ?", ubah)
        conn.commit()
    ringkas = {"total": len(rows), "duplikat": len(dup), "email_dibuang": email_dibuang,
               "venue_disembunyikan": n_sembunyi, "venue_dikembalikan": n_kembali}
    if cb:
        cb(None, f"✅ Saringan: {len(dup)} vendor ditandai duplikat (nomor WA / IG / email sama), "
                 f"{email_dibuang} email mati dibuang"
                 + (f", {n_sembunyi} venue tidak layak disembunyikan (filter ketat)" if n_sembunyi else "")
                 + ". Sisanya menunggu review.", None)
    return ringkas


# ─── Tambah manual & edit ─────────────────────────────────────────────────────

KOLOM_EDIT = ("nama_bisnis", "kategori", "segmen", "alamat", "kota", "telepon",
              "email", "website", "instagram", "nama_pic")
AWALAN_MANUAL = "manual:"


def _bersihkan_input(data):
    hasil = {}
    for k in KOLOM_EDIT:
        if k not in (data or {}):
            continue
        v = re.sub(r"\s+", " ", str(data.get(k) or "")).strip()
        if k == "email":
            v = v.lower()
        elif k == "website" and v and not re.match(r"https?://", v, re.I):
            v = "https://" + v
        elif k == "instagram" and v and not re.match(r"https?://", v, re.I):
            v = "https://www.instagram.com/" + v.lstrip("@").strip("/")
        hasil[k] = v
    if hasil.get("segmen") and hasil["segmen"] not in nexaevent.NAMA_KATEGORI:
        hasil["segmen"] = ""
    return hasil


def _digit_telepon(nomor):
    d = re.sub(r"\D", "", str(nomor or ""))
    return d[-9:] if len(d) >= 8 else ""


@_di_ruang
def cek_bentrok(data, kecuali=None):
    d = _bersihkan_input(data)
    pesan = []
    for email, nama in db.email_dipakai([d.get("email")] if d.get("email") else [], kecuali).items():
        pesan.append(f"Email {email} sudah dipakai \"{nama}\".")
    tel = _digit_telepon(d.get("telepon"))
    ig = _ig(d.get("instagram"))
    with db._lock:
        rows = db.get_conn().execute(
            "SELECT nama_bisnis, telepon, instagram FROM businesses WHERE place_key != ?",
            (kecuali or "",)).fetchall()
    for r in rows:
        if tel and _digit_telepon(r["telepon"]) == tel:
            pesan.append(f"Nomor {d['telepon']} sudah dipakai \"{r['nama_bisnis']}\".")
        if ig and _ig(r["instagram"]) == ig:
            pesan.append(f"Instagram @{ig} sudah dipakai \"{r['nama_bisnis']}\".")
    return list(dict.fromkeys(pesan))[:6]


@_di_ruang
def tambah_manual(data):
    row = _bersihkan_input(data)
    if row.get("segmen"):
        row["kolom_dikunci"] = "segmen"
    else:
        row.pop("segmen", None)
    row.update(place_key=AWALAN_MANUAL + uuid.uuid4().hex[:12], area_pencarian="Input manual",
               lolos_filter=1, sumber=nexaevent.SUMBER_MANUAL)
    db.upsert_business(row)
    saring_kualitas(cek_email=False)
    return row["place_key"]


_TURUNAN = ("whatsapp_link", "whatsapp_lain", "website_utama", "instagram", "segmen",
            "skor_pembeli", "tier", "alasan_pitch", "skor_popularitas", "kota",
            "kelayakan_venue", "jenis_venue", "kapasitas_est", "sinyal_acara", "alasan_venue")


@_di_ruang
def edit_lead(place_key, data):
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
    kunci |= set(berubah) - {"nama_pic"}
    row = dict(lama)
    row.update(berubah)
    row["kolom_dikunci"] = ",".join(sorted(kunci))
    if "telepon" in berubah:
        row["whatsapp_link"] = ""
    if "website" in berubah:
        row["website_utama"] = ""
    nexaevent.nilai_lead(row, jumlah_cabang=db.hitung_cabang(row.get("nama_bisnis")))
    simpan = list(dict.fromkeys(list(berubah) + ["kolom_dikunci"] + list(_TURUNAN)))
    with db._lock:
        conn = db.get_conn()
        conn.execute(f"UPDATE businesses SET {', '.join(f'{k} = ?' for k in simpan)} "
                     "WHERE place_key = ?", [row.get(k) for k in simpan] + [place_key])
        conn.commit()
    saring_kualitas(cek_email=False)
    return db.get(place_key)


@_di_ruang
def nilai_ulang_semua():
    with db._lock:
        rows = [dict(r) for r in db.get_conn().execute("SELECT * FROM businesses")]
    for r in rows:
        nexaevent.nilai_lead(r, jumlah_cabang=db.hitung_cabang(r.get("nama_bisnis")))
    kolom = [k for k in _TURUNAN if k not in ("instagram", "kota")] + [
        "sumber", "kelayakan_venue", "jenis_venue", "kapasitas_est", "sinyal_acara", "alasan_venue"]
    with db._lock:
        conn = db.get_conn()
        conn.executemany(f"UPDATE businesses SET {', '.join(f'{k} = ?' for k in kolom)} "
                         "WHERE place_key = ?", [[r.get(k) for k in kolom] + [r["place_key"]] for r in rows])
        conn.commit()
    saring_kualitas(cek_email=False)
    return len(rows)


# ─── CRM & pengaturan ─────────────────────────────────────────────────────────

@_di_ruang
def update_crm(place_key, status=None, catatan=None, tanggal_follow_up=None, nama_pic=None):
    atur = pengaturan()
    return db.update_crm(place_key, status=status, catatan=catatan,
                         tanggal_follow_up=tanggal_follow_up, nama_pic=nama_pic,
                         fu1_hari=atur["fu1_hari"], fu2_hari=atur["fu2_hari"])


def _sinkron(atur):
    nexaevent.atur(kapasitas_min=_angka(atur.get("kapasitas_min"), int) or nexaevent.KAPASITAS_MIN,
                   rantai=nexaevent.daftar_rantai(atur.get("rantai_dikecualikan")))
    return atur


@_di_ruang
def pengaturan():
    return _sinkron(db.pengaturan(PENGATURAN_BAWAAN))


@_di_ruang
def simpan_pengaturan(nilai):
    return _sinkron(db.simpan_pengaturan(PENGATURAN_BAWAAN, nilai))


def nilai_ulang_bila_aturan_baru():
    """Dipanggil saat app start (thread latar): aturan berubah → nilai ulang sekali."""
    if pengaturan().get("versi_aturan") == nexaevent.VERSI_ATURAN:
        return 0
    n = nilai_ulang_semua()
    simpan_pengaturan({"versi_aturan": nexaevent.VERSI_ATURAN})
    print(f"  Nexa Event: {n} vendor dinilai ulang dengan aturan venue terbaru.")
    return n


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
