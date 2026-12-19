"""
scrapers/validasi_ai.py — Validasi & pembersihan lead dengan AI (Helipod,
model DeepSeek) untuk SEMUA menu: Distributor Komponen, Klien Website,
NexStadia, dan Nexa Event. Satu mesin, perbedaan tiap menu ada di `PROFIL`.

Alur per lead:
  1. kumpulkan bukti: data lead + cek website, Instagram, Facebook,
     Tokopedia/Shopee (scrapers/cek_akun.py)
  2. AI menilai: valid / ragu / tidak_valid + skor keaktifan + alasan +
     catatan pembuka untuk BD, dan memberi data bersih (nama, segmen, kota,
     email sampah)
  3. terapkan (db.simpan_ai): cleansing otomatis yang tidak dikunci user, skor
     dihitung ulang, lalu aksi "tidak valid" sesuai menu:
       - saring        → disembunyikan ke tab "Disaring" (bisa dikembalikan)
       - tolak_review  → Nexa Event: status review "Ditolak" oleh AI
     KECUALI lead yang sudah dikerjakan user (db._sudah_disentuh).

Lead yang SUDAH divalidasi tidak pernah dicek lagi kecuali user memintanya
(mode "cek ulang" di dialog, atau tombol "Validasi ulang lead ini").
VERSI hanya dicatat di kolom ai_versi sebagai penanda prompt yang dipakai —
menaikkannya TIDAK memicu cek ulang otomatis (keputusan user 2026-12-18).

Umpan balik BD (`catat_hasil_kontak`) menutup lingkaran: lead bernomor salah /
bukan usaha ini / tidak relevan disembunyikan, dan kategori yang sering
ditolak BD dimasukkan ke prompt sebagai pelajaran.
"""
import asyncio
import json
import re
import sys
from datetime import datetime

import db
import db_komponen as dk
from scrapers import helipod, komponen, kontak, kualitas, nexaevent, nexstadia, scoring
from scrapers.cek_akun import PemeriksaAkun

VERSI = 3
STATUS = ("valid", "ragu", "tidak_valid")
STATUS_LABEL = {"valid": "Valid", "ragu": "Ragu", "tidak_valid": "Tidak valid"}
PREFIX_ALASAN = db.AWALAN_SARING_AI
PREFIX_BD = db.AWALAN_SARING_BD
AWALAN_MANUAL = "manual:"
# Galat AI (bukan fatal) berturut-turut sebelum batch dihentikan — biasanya
# jaringan putus; lebih baik berhenti daripada menandai ratusan lead gagal.
BATAS_GALAT_BERUNTUN = 6

# ─── Pengaturan ──────────────────────────────────────────────────────────────

# Koneksi Helipod dipakai bersama semua menu dan disimpan di satu tempat:
# tabel pengaturan komponen.db (kunci API disamarkan oleh dk.pengaturan_publik).
KONEKSI = ("ai_base_url", "ai_model", "ai_api_key", "ai_konkuren")
# Sakelar per menu, disimpan di tabel pengaturan ruang masing-masing.
PENGATURAN_RUANG = {
    "ai_aktif": "1",
    "ai_otomatis": "1",       # validasi otomatis lead baru setelah scraping
    "ai_cek_sosmed": "1",     # buka halaman IG/FB/marketplace (lebih lambat)
    "ai_fix_nama": "1",       # rename nama SEO/berantakan (nama asli → nama_gmaps)
    "ai_fix_segmen": "1",     # koreksi segmen
    "ai_fix_kota": "1",       # kota baku + alamat rapi
    "ai_fix_kontak": "1",     # buang email/WA tidak valid
}

# ─── Profil per menu ─────────────────────────────────────────────────────────

KONTEKS_KOMPONEN = """Anda analis data prospek B2B untuk PT. Inti Sentosa Bersama, distributor \
komponen & perangkat komputer di Indonesia (PC, laptop, komponen, printer, perangkat jaringan, \
CCTV, aksesoris).
Calon pembeli yang relevan: toko/reseller komputer & laptop, servis komputer/printer, IT & \
jaringan & CCTV, warnet/game center, sekolah/kampus/kursus, percetakan & studio kreatif, \
kantor/perusahaan, klinik/hotel/ritel yang butuh PC kasir, instansi.
Tidak relevan: bengkel/aksesoris/audio mobil, konter HP & pulsa, salon, restoran/kafe, \
toko kamera foto, dan usaha lain yang tidak membeli perangkat komputer dalam jumlah berarti."""

KONTEKS_WEBDEV = """Anda analis data prospek untuk agensi jasa pembuatan/redesign WEBSITE dan \
DIGITAL MARKETING (iklan Google/Meta, pengelolaan media sosial, konten kreatif) di Indonesia.
Calon pembeli yang relevan: usaha lokal yang nyata & beroperasi dan mampu membayar jasa — klinik, \
dokter gigi, salon/barbershop premium, sekolah/kursus, hotel/villa, restoran/kafe, kontraktor, \
properti, rental, toko & distributor, bengkel besar, jasa profesional (notaris, konsultan), \
pabrik/perusahaan. Paling potensial: belum punya website, website mati/kuno, atau media sosial \
tidak terurus padahal usahanya ramai (banyak ulasan).
Tidak relevan: kantor pemerintah/kelurahan, fasilitas umum (masjid, taman, sekolah negeri), \
gerai jaringan nasional/waralaba yang websitenya dikelola pusat (Indomaret, bank, SPBU), \
pedagang kaki lima tanpa kontak, dan listing yang bukan usaha."""

KONTEKS_NEXSTADIA = """Anda analis data prospek untuk Nexstadia, portal booking lapangan olahraga + \
panel pemilik venue (booking online QRIS/VA, POS kasir, turnamen, member, buku kas).
Calon pembeli yang relevan: PEMILIK/PENGELOLA venue olahraga yang menyewakan lapangan per jam — \
padel, futsal, mini soccer, badminton, biliar, tenis/pickleball, basket/voli, sport center. \
Paling potensial: venue aktif (ulasan baru, IG rutin posting) yang booking-nya masih manual \
lewat WhatsApp/telepon.
Tidak relevan: lapangan umum/desa/RT/sekolah/kampus yang tidak disewakan, toko alat olahraga, \
gym/fitness saja, klub tanpa lapangan sendiri, dan listing yang bukan venue."""

KONTEKS_NEXAEVENT = """Anda analis data calon VENDOR REKANAN untuk Nexa Event (penyelenggara acara: \
pernikahan, lamaran, ulang tahun, acara kantor). Yang dicari adalah vendor yang bisa diajak \
kerja sama: MUA, dekorasi, venue/gedung, WO/EO, catering, foto & video, sound & lighting, \
busana pengantin, florist, rental tenda, MC & hiburan, undangan & souvenir, kue.
Valid: vendor nyata yang masih aktif menerima order (portofolio/posting terbaru di Instagram \
atau Threads, ulasan Google Maps, kontak WA/email jelas). Untuk venue: tempat yang memang bisa \
disewa untuk acara.
Tidak relevan: usaha yang bukan vendor acara, akun pribadi/hobi tanpa jasa, toko umum, kafe \
jaringan/gerai cepat saji, dan listing ganda/spam."""

PEMBUKA = {
    "komponen": "produk komputer apa yang paling cocok ditawarkan (mis. sparepart untuk toko servis, "
                "PC kasir untuk ritel, perangkat jaringan/CCTV untuk instalatir)",
    "webdev": "masalah online yang bisa dibantu (belum punya website, website mati/kuno, IG jarang "
              "posting, belum pasang iklan) dan jasa yang paling cocok ditawarkan",
    "nexstadia": "cara booking venue saat ini (manual WA / pakai platform lain) dan fitur Nexstadia "
                 "yang paling relevan (booking online, POS, turnamen, member)",
    "nexaevent": "jenis kerja sama yang cocok dengan vendor ini (rekanan tetap, paket bundling, "
                 "titip portofolio) dan bukti kualitasnya (rating, portofolio IG)",
}

# Kolom data tambahan per menu yang dikirim ke AI selain data dasar Google Maps.
_DATA_EKSTRA = {
    "komponen": ("segmen",),
    "webdev": ("web_status", "web_platform", "web_tahun_update", "web_ada_pixel",
               "sudah_diklaim", "rentang_harga", "jasa_utama"),
    "nexstadia": ("segmen", "cabor", "status_booking", "platform_booking", "jumlah_lapangan"),
    "nexaevent": ("segmen", "sumber", "threads_username", "threads_followers", "threads_bio",
                  "threads_verified", "link_bio", "kelayakan_venue", "kapasitas_est"),
}


def _nilai_lead(ruang):
    fungsi = {"komponen": komponen.nilai_lead, "webdev": scoring.nilai_lead,
              "nexstadia": nexstadia.nilai_lead, "nexaevent": nexaevent.nilai_lead}[ruang]

    def hitung(row):
        fungsi(row, jumlah_cabang=max(db.hitung_cabang(row.get("nama_bisnis")), 1))
    return hitung


def _fn_where(ruang):
    """Fungsi WHERE halaman Leads tiap menu: f(filter) → (" WHERE ...", args)."""
    import db_nexaevent
    import db_nexstadia
    return {"komponen": dk._where,
            "webdev": lambda f: db._where_leads(**f),
            "nexstadia": db_nexstadia._where,
            "nexaevent": db_nexaevent._where}[ruang]


PROFIL = {
    "komponen": {"nama": "Distributor Komponen", "konteks": KONTEKS_KOMPONEN,
                 "segmen": komponen.NAMA_SEGMEN, "segmen_lain": komponen.SEGMEN_LAIN[0],
                 "aksi_tidak_valid": "saring"},
    "webdev": {"nama": "Klien Website", "konteks": KONTEKS_WEBDEV,
               "segmen": None, "segmen_lain": None, "aksi_tidak_valid": "saring"},
    "nexstadia": {"nama": "NexStadia", "konteks": KONTEKS_NEXSTADIA,
                  "segmen": nexstadia.NAMA_SEGMEN, "segmen_lain": None,
                  "aksi_tidak_valid": "saring", "ekstra": {"ai_wajib_siap": "1"}},
    "nexaevent": {"nama": "Nexa Event", "konteks": KONTEKS_NEXAEVENT,
                  "segmen": nexaevent.NAMA_KATEGORI, "segmen_lain": nexaevent.KATEGORI_LAIN[0],
                  "aksi_tidak_valid": "tolak_review"},
}
RUANG_AI = tuple(PROFIL)


def _cek_ruang(ruang):
    if ruang not in PROFIL:
        raise ValueError(f"Menu tidak dikenal untuk validasi AI: {ruang}")
    return PROFIL[ruang]


def _bawaan_ruang(ruang):
    return dict(PENGATURAN_RUANG, **_cek_ruang(ruang).get("ekstra", {}))


def atur(ruang):
    """Pengaturan AI efektif satu menu = koneksi Helipod bersama + sakelar menu itu."""
    koneksi = dk.pengaturan()
    with db.ruang(ruang):
        hasil = db.pengaturan(_bawaan_ruang(ruang))
    hasil.update({k: koneksi.get(k) for k in KONEKSI})
    return hasil


def atur_publik(ruang):
    """atur() untuk browser: kunci API disamarkan."""
    hasil = atur(ruang)
    hasil["ai_api_key"] = dk.samarkan(hasil.get("ai_api_key"))
    hasil["punya_segmen"] = bool(PROFIL[ruang]["segmen"])
    return hasil


def simpan_atur(ruang, nilai):
    """Simpan form Pengaturan AI: koneksi → komponen.db, sakelar → db menu itu."""
    nilai = dict(nilai or {})
    koneksi = {k: nilai[k] for k in KONEKSI if k in nilai}
    if koneksi:
        dk.simpan_pengaturan(koneksi)
    bawaan = _bawaan_ruang(ruang)
    per = {k: ("1" if str(v) in ("1", "true", "True") else "0")
           for k, v in nilai.items() if k in bawaan}
    if per:
        with db.ruang(ruang):
            db.simpan_pengaturan(bawaan, per)
    return atur_publik(ruang)


def siap(atur_):
    """(bisa_jalan, alasan) — AI aktif dan kunci API terisi?"""
    if str(atur_.get("ai_aktif", "1")) != "1":
        return False, "Validasi AI dimatikan di Pengaturan AI."
    if not str(atur_.get("ai_api_key") or "").strip():
        return False, "Kunci API Helipod belum diisi (Pengaturan AI)."
    return True, ""


# ─── Kandidat ────────────────────────────────────────────────────────────────

def keys_validasi(ruang, keys=None, f=None, run_id=None, ulang=False, batas=0):
    """
    Lead yang akan divalidasi AI di satu menu, skor tertinggi dulu.

    Tanpa keys, filter (`f` boleh {} = semua lead aktif), DAN run_id → tidak ada
    lead. Daftar keys kosong TIDAK pernah berarti "semua lead".
    """
    if not keys and f is None and not run_id:
        return []
    with db.ruang(ruang):
        return db.keys_validasi(*db.where_validasi(_fn_where(ruang), keys, f, run_id),
                                ulang=ulang, batas=batas)


def hitung_validasi(ruang, keys=None, f=None):
    with db.ruang(ruang):
        return db.hitung_validasi(*db.where_validasi(_fn_where(ruang), keys, f))


# ─── Bukti ───────────────────────────────────────────────────────────────────

def _data_lead(row, ruang="komponen"):
    data = {
        "nama": row.get("nama_bisnis"),
        "kategori_gmaps": row.get("kategori"),
        "alamat": row.get("alamat"),
        "kota": row.get("kota"),
        "rating": row.get("rating"),
        "jumlah_ulasan": row.get("jumlah_ulasan"),
        "status_buka": row.get("status_buka"),
        "jam_operasional": (str(row.get("jam_operasional") or "")[:120] or None),
        "telepon": row.get("telepon"),
        "punya_whatsapp": bool(row.get("whatsapp_link")),
        "email": kontak.email_semua(row),
    }
    for k in _DATA_EKSTRA.get(ruang, ()):
        v = row.get(k)
        if v not in (None, ""):
            data[k] = str(v)[:400] if isinstance(v, str) else v
    return data


# Nama lama — dipakai skrip uji.
_data_gmaps = _data_lead


async def kumpulkan_bukti(row, pa, cek_sosmed=True):
    """Hasil cek tiap kanal online lead ini. Kanal tanpa URL tidak dimasukkan."""
    tugas = {}
    web = row.get("website_utama") or row.get("website")
    if web:
        tugas["website"] = pa.website(web)
    elif row.get("link_bio"):
        tugas["link_bio"] = pa.website(row["link_bio"])
    if cek_sosmed:
        if row.get("instagram"):
            tugas["instagram"] = pa.instagram(row["instagram"])
        if row.get("facebook"):
            tugas["facebook"] = pa.facebook(row["facebook"])
        for mp in ("tokopedia", "shopee"):
            if row.get(mp):
                tugas[mp] = pa.marketplace(mp, row[mp])
    bukti = {}
    if tugas:
        hasil = await asyncio.gather(*tugas.values(), return_exceptions=True)
        for kanal, h in zip(tugas, hasil):
            if isinstance(h, Exception):
                bukti[kanal] = {"status": "tidak_terbaca", "catatan": f"galat {type(h).__name__}"}
            elif h:
                bukti[kanal] = h
    for kanal in ("tiktok", "linkedin", "youtube", "marketplace_lain"):
        if row.get(kanal):
            bukti[kanal] = {"status": "tidak_dicek", "url": row[kanal]}
    if row.get("threads_url"):
        bukti["threads"] = {"status": "ada", "url": row["threads_url"],
                            "pengikut": row.get("threads_followers")}
    return bukti


def ringkas_bukti(bukti):
    """Versi kecil untuk disimpan di kolom ai_bukti (tanpa teks halaman)."""
    return {k: {kk: vv for kk, vv in v.items() if kk != "teks" and vv not in (None, "")}
            for k, v in (bukti or {}).items()}


# ─── AI ──────────────────────────────────────────────────────────────────────

ATURAN_UMUM = """
Tugas: menilai apakah satu data prospek adalah calon yang VALID dan MASIH AKTIF, lalu memberi \
data yang sudah dibersihkan dan catatan pembuka untuk tim BD (business development).

Aturan menilai:
- "valid": usaha nyata, relevan, dan ada tanda masih beroperasi (posting media sosial \
<= 6 bulan, website hidup & diperbarui, ulasan Google Maps, kontak WA/email jelas).
- "tidak_valid": jelas TIDAK relevan, ATAU jelas sudah mati (status tutup, website mati DAN \
media sosial diam > 1 tahun DAN tidak ada tanda aktif lain), ATAU data palsu/spam.
- "ragu": bukti kurang atau saling bertentangan. Lebih baik "ragu" daripada salah membuang.
- Status "tidak_terbaca" berarti platform memblokir pengecekan = TIDAK DIKETAHUI, bukan bukti \
usaha mati. Tidak punya website/sosmed BUKAN alasan tidak_valid bila Google Maps punya ulasan \
dan kontak.
- Bila ada "pelajaran_dari_bd", itu kategori yang menurut tim BD sering tidak relevan — anggap \
tidak relevan kecuali bukti kuat sebaliknya.
- Jangan mengarang fakta yang tidak ada di data.

Pembersihan data (hasilnya LANGSUNG dipakai menggantikan data mentah, jadi harus tepat):
- nama_bersih: nama resmi usaha yang rapi — buang kata kunci promosi/SEO ("Murah", "Terlengkap", \
"Service Laptop Jakarta", "Pusat Komputer & CCTV"), nomor telepon, alamat lengkap, domain \
"www."/".com" bila nama usahanya jelas, dan HURUF KAPITAL berlebihan (tulis Kapital Tiap Kata). \
PERTAHANKAN: penanda cabang/lokasi singkat yang membedakan cabang ("Bardi Experience Store BSD", \
"Twincom Store Palangkaraya"), merek yang memang ditulis kapital (BARDI, HP, ASUS, ID), dan setiap \
kata yang bagian dari nama itu sendiri walau tidak dikenal ("Mahadewa ID Comcit" tetap utuh). \
Badan usaha ditulis "PT." / "CV." di depan. JANGAN mengganti dengan nama lain yang tidak ada di \
data. Jika ragu atau sudah rapi, salin apa adanya.
- segmen: tepat satu dari "daftar_segmen" sesuai kegiatan usaha sebenarnya ("" bila tidak ada daftar).
- kota: bentuk baku kota/kabupaten dari alamat — "Kota Bekasi", "Kabupaten Bogor", \
"Jakarta Selatan" (DKI ditulis tanpa "Kota"), "Kota Surabaya". Singkatan seperti "Bks", "Jkt", \
"Tangsel" ditulis lengkap. "" bila tidak jelas.
- email_buang: email dari daftar yang JELAS bukan milik usaha ini (contoh/template, milik \
pembuat website, milik perusahaan lain). Kosongkan bila ragu.
- pembuka: 1-2 kalimat singkat (maks 60 kata) untuk BD sebelum menghubungi — kenapa prospek ini potensial (sebut bukti \
nyata: jumlah ulasan, posting IG terakhir, kondisi website) dan {pembuka}. "" bila tidak_valid.

Balas HANYA JSON dengan kunci persis:
{{"status": "valid|ragu|tidak_valid", "skor_aktif": 0-100, "alasan": "1-2 kalimat bahasa \
Indonesia yang menyebut bukti utama", "segmen": "...", "nama_bersih": "...", "kota": "...", \
"email_buang": [], "pembuka": "..."}}"""


def prompt_sistem(ruang="komponen"):
    p = _cek_ruang(ruang)
    return p["konteks"] + "\n" + ATURAN_UMUM.format(pembuka=PEMBUKA[ruang])


# Kompatibilitas: prompt menu komponen.
PROMPT_SISTEM = prompt_sistem("komponen")


def pelajaran_bd(ruang):
    """Kategori yang sering ditandai BD tidak relevan → teks untuk prompt ("" bila belum ada)."""
    with db.ruang(ruang):
        daftar = db.kategori_ditolak_bd()
    return "; ".join(f"{k} ({n}x)" for k, n in daftar)


def susun_pesan(row, bukti, ruang="komponen", pelajaran=""):
    data = {
        "hari_ini": datetime.now().strftime("%Y-%m-%d"),
        "daftar_segmen": PROFIL[ruang]["segmen"] or [],
        "data_lead": _data_lead(row, ruang),
        "cek_online": bukti or "tidak ada website/sosmed tercatat",
    }
    if pelajaran:
        data["pelajaran_dari_bd"] = pelajaran
    return [
        {"role": "system", "content": prompt_sistem(ruang)},
        {"role": "user", "content": json.dumps(data, ensure_ascii=False, default=str)},
    ]


def normalisasi(d, row, ruang="komponen"):
    """Balasan AI → dict yang pasti berbentuk benar (nilai aneh dibuang)."""
    status = str(d.get("status") or "").strip().lower().replace(" ", "_")
    if status not in STATUS:
        status = "ragu"
    try:
        skor = max(0, min(100, int(round(float(d.get("skor_aktif") or 0)))))
    except (TypeError, ValueError):
        skor = 0
    segmen = str(d.get("segmen") or "").strip()
    if segmen not in (PROFIL[ruang]["segmen"] or []):
        segmen = ""
    ada = {e.lower(): e for e in kontak.email_semua(row)}
    buang = [ada[str(e).strip().lower()] for e in (d.get("email_buang") or [])
             if isinstance(e, str) and str(e).strip().lower() in ada]
    return {
        "status": status,
        "skor_aktif": skor,
        "alasan": " ".join(str(d.get("alasan") or "").split())[:400],
        "segmen": segmen,
        "nama_bersih": " ".join(str(d.get("nama_bersih") or "").split())[:150],
        "kota": " ".join(str(d.get("kota") or "").split())[:60],
        "email_buang": buang,
        "pembuka": "" if status == "tidak_valid"
        else " ".join(str(d.get("pembuka") or "").split())[:700],
    }


def nilai_ai(cfg, row, bukti, ruang="komponen", pelajaran=""):
    """Panggil AI (memblokir). Lempar helipod.GalatAI bila gagal."""
    pesan = susun_pesan(row, bukti, ruang, pelajaran)
    try:
        return normalisasi(helipod.ambil_json(helipod.chat(cfg, pesan)), row, ruang)
    except helipod.GalatAI as e:
        if e.fatal:
            raise
        # Satu kali lagi: balasan rusak biasanya tidak berulang.
        return normalisasi(helipod.ambil_json(helipod.chat(cfg, pesan)), row, ruang)


# ─── Terapkan (cleansing) ────────────────────────────────────────────────────

SAKELAR = {"nama": "ai_fix_nama", "segmen": "ai_fix_segmen", "kota": "ai_fix_kota",
           "kontak": "ai_fix_kontak"}
# Kolom yang dirapikan kualitas.perbaiki → sakelar yang mengizinkannya.
_SAKELAR_PERBAIKI = {"alamat": "kota", "kota": "kota", "email": "kontak",
                     "email_lain": "kontak", "whatsapp_link": "kontak",
                     "website_utama": "kontak", "nama_sapaan": None}
# Kolom yang ditulis AI dan dikunci supaya scraping ulang tidak mengembalikan
# data mentah. Dicatat di ai_saran["diterapkan"] untuk membedakan dari kunci user.
_DIKUNCI_AI = ("nama_bisnis", "segmen", "kota")
# Kolom turunan / internal — tidak ditampilkan sebagai "perbaikan".
_BUKAN_PERBAIKAN = {"skor_pembeli", "tier", "alasan_pitch", "kolom_dikunci", "nama_sapaan",
                    "nama_gmaps", "verifikasi", "alasan_saring"}
_LABEL_KOLOM = {"nama_bisnis": "nama", "segmen": "segmen", "kota": "kota", "alamat": "alamat",
                "email": "email", "email_lain": "email lain", "whatsapp_link": "WhatsApp",
                "website_utama": "website"}


def _kata(teks):
    return set(re.findall(r"[a-z0-9]{3,}", str(teks or "").lower()))


def nama_layak(baru, lama):
    """
    Pengaman rename: nama dari AI hanya dipakai bila masuk akal sebagai versi
    rapi dari nama lama — bukan nama lain hasil karangan model.
    """
    baru = " ".join(str(baru or "").split())
    if not baru or baru == str(lama or "").strip():
        return False
    if len(re.sub(r"[^A-Za-z]", "", baru)) < 3 or len(baru) > 80:
        return False
    return bool(_kata(baru) & _kata(lama))


def _aktif(atur_, jenis):
    return str((atur_ or {}).get(SAKELAR[jenis], "1")) == "1"


def _json(teks):
    try:
        d = json.loads(teks or "{}")
        return d if isinstance(d, dict) else {}
    except (TypeError, ValueError):
        return {}


def _hari_ini():
    return datetime.now().strftime("%Y-%m-%d")


def _aksi_tidak_valid(ruang, lama, hasil, nilai):
    """Isi `nilai` dengan aksi sesuai menu. Return True bila lead disembunyikan/ditolak."""
    aksi = PROFIL[ruang]["aksi_tidak_valid"]
    if aksi == "tolak_review":
        belum = (lama.get("status_review") or nexaevent.REVIEW_BELUM) == nexaevent.REVIEW_BELUM
        ditolak_ai = (lama.get("status_review") == nexaevent.REVIEW_TOLAK
                      and lama.get("direview_oleh") == "AI")
        if hasil["status"] == "tidak_valid" and not db._sudah_disentuh(lama):
            if belum:
                nilai.update({"status_review": nexaevent.REVIEW_TOLAK, "direview_oleh": "AI",
                              "tanggal_review": _hari_ini(),
                              "catatan_review": (PREFIX_ALASAN + hasil["alasan"])[:300]})
                return True
        elif ditolak_ai:
            # Dulu ditolak AI, sekarang dinilai layak → kembali ke antrean review.
            nilai.update({"status_review": nexaevent.REVIEW_BELUM, "direview_oleh": None,
                          "tanggal_review": None, "catatan_review": None})
        return False
    alasan_lama = str(lama.get("alasan_saring") or "")
    if hasil["status"] == "tidak_valid" and not db._sudah_disentuh(lama):
        if lama.get("verifikasi") != "disaring":
            nilai["verifikasi"] = "disaring"
            nilai["alasan_saring"] = (PREFIX_ALASAN + hasil["alasan"])[:300]
            return True
    elif lama.get("verifikasi") == "disaring" and alasan_lama.startswith(PREFIX_ALASAN):
        # Dulu disaring AI, sekarang dinilai layak → kembalikan otomatis.
        nilai["verifikasi"] = ""
        nilai["alasan_saring"] = ""
    return False


def terapkan(place_key, hasil, bukti, atur_=None, ruang="komponen"):
    """
    Tulis hasil AI + bersihkan datanya. Return ringkasan
    {"status", "disaring", "diperbaiki": [...]}.

    Dibaca ulang dari DB lebih dulu — user mungkin mengedit lead selama batch.
    Kolom yang dikunci USER tidak pernah disentuh. Kolom yang dikunci AI pada
    validasi sebelumnya (nilainya masih sama dengan tulisan AI) boleh diperbaiki lagi.
    """
    profil = _cek_ruang(ruang)
    if atur_ is None:
        atur_ = atur(ruang)
    with db.ruang(ruang):
        lama = db.get(place_key)
        kolom_tabel = set(db._kolom_tabel())
    if not lama:
        return None
    kunci = db.kolom_terkunci(lama)
    saran_lama = _json(lama.get("ai_saran"))
    ditulis_ai = {k: v for k, v in (saran_lama.get("diterapkan") or {}).items()
                  if str(lama.get(k) or "") == str(v or "")}

    def milik_user(kolom):
        return kolom in kunci and kolom not in ditulis_ai

    row = dict(lama)
    nilai = {}

    # 1. Perbaikan pasti (tanpa AI): alamat, email typo/sampah, WA 0800, kota kosong.
    for kolom, (lama_v, baru_v) in kualitas.perbaiki(row).items():
        jenis = _SAKELAR_PERBAIKI.get(kolom)
        if milik_user(kolom) or (jenis and not _aktif(atur_, jenis)):
            row[kolom] = lama_v
            continue
        nilai[kolom] = baru_v

    # 2. Hasil AI.
    if _aktif(atur_, "nama") and not milik_user("nama_bisnis") and nama_layak(
            hasil["nama_bersih"], row.get("nama_bisnis")):
        if not lama.get("nama_gmaps") and not str(place_key).startswith(AWALAN_MANUAL):
            nilai["nama_gmaps"] = lama.get("nama_bisnis")
        row["nama_bisnis"] = nilai["nama_bisnis"] = hasil["nama_bersih"]
        row["nama_sapaan"] = nilai["nama_sapaan"] = kualitas.nama_sapaan(hasil["nama_bersih"])
        ditulis_ai["nama_bisnis"] = hasil["nama_bersih"]

    if (profil["segmen"] and _aktif(atur_, "segmen") and hasil["segmen"]
            and not milik_user("segmen")
            and hasil["segmen"] != profil["segmen_lain"]
            and hasil["segmen"] != row.get("segmen")):
        row["segmen"] = nilai["segmen"] = hasil["segmen"]
        ditulis_ai["segmen"] = hasil["segmen"]

    if (_aktif(atur_, "kota") and hasil["kota"] and not milik_user("kota")
            and hasil["kota"] != row.get("kota")):
        row["kota"] = nilai["kota"] = hasil["kota"]
        ditulis_ai["kota"] = hasil["kota"]

    if (_aktif(atur_, "kontak") and hasil["email_buang"]
            and not (milik_user("email") or milik_user("email_lain"))):
        buang = {e.lower() for e in hasil["email_buang"]}
        sisa = [e for e in kontak.email_semua(row) if e.lower() not in buang]
        if sisa != kontak.email_semua(row):
            row["email"] = nilai["email"] = sisa[0] if sisa else ""
            row["email_lain"] = nilai["email_lain"] = "; ".join(sisa[1:])

    # Kolom tulisan AI dikunci → scraping ulang tidak mengembalikan data mentah.
    kunci_baru = kunci | {k for k in ditulis_ai if k in _DIKUNCI_AI}
    if kunci_baru != kunci and "kolom_dikunci" in kolom_tabel:
        row["kolom_dikunci"] = nilai["kolom_dikunci"] = ",".join(sorted(kunci_baru))

    perubahan = [[k, str(lama.get(k) or ""), str(v or "")] for k, v in nilai.items()
                 if k not in _BUKAN_PERBAIKAN and str(lama.get(k) or "") != str(v or "")]
    if perubahan:
        # Skor/segmen/jasa dihitung ulang dengan penilai menu itu. Kolom turunan
        # yang berubah ikut disimpan, kecuali kolom milik user.
        with db.ruang(ruang):
            _nilai_lead(ruang)(row)
        for k, v in row.items():
            if (k in nilai or k.startswith("_") or k not in kolom_tabel
                    or k in db.KOLOM_MILIK_USER or milik_user(k)):
                continue
            if str(lama.get(k) if lama.get(k) is not None else "") != \
                    str(v if v is not None else ""):
                nilai[k] = v

    saran = {k: hasil[k] for k in ("nama_bersih", "segmen", "kota", "email_buang")}
    saran["diterapkan"] = {k: row.get(k) for k in ditulis_ai}
    # Riwayat perbaikan terakhir untuk modal "Perbaikan yang diterapkan". Cek
    # ulang tanpa perubahan baru tidak menghapus daftar sebelumnya.
    saran["perubahan"] = perubahan or saran_lama.get("perubahan") or []
    nilai.update({
        "ai_status": hasil["status"], "ai_skor": hasil["skor_aktif"],
        "ai_alasan": hasil["alasan"],
        "ai_bukti": json.dumps(ringkas_bukti(bukti), ensure_ascii=False, default=str),
        "ai_saran": json.dumps(saran, ensure_ascii=False),
        "ai_tanggal": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "ai_versi": VERSI,
        "ai_pembuka": hasil.get("pembuka") or "",
    })

    disaring = _aksi_tidak_valid(ruang, lama, hasil, nilai)

    with db.ruang(ruang):
        db.simpan_ai(place_key, nilai, lama.get("nama_bisnis"))
    diperbaiki = []
    for k, a, b in perubahan:
        label = _LABEL_KOLOM.get(k, k)
        if k in ("nama_bisnis", "segmen", "kota"):
            diperbaiki.append(f"{label}: {a or '-'} → {b or '-'}")
        elif k == "alamat":
            diperbaiki.append("alamat dirapikan")
        else:
            diperbaiki.append(f"{label} dibersihkan")
    return {"status": hasil["status"], "disaring": disaring, "diperbaiki": diperbaiki}


# ─── Umpan balik hasil kontak ────────────────────────────────────────────────

LABEL_HASIL_KONTAK = dict(db.HASIL_KONTAK)


def catat_hasil_kontak(ruang, keys, hasil, oleh=""):
    """
    Umpan balik BD setelah menghubungi lead. Return jumlah lead yang diubah.

      nomor_salah   → WA dikosongkan (nomor lama tercatat di business_changes,
                      kolom dikunci supaya scraping ulang tidak memasangnya lagi);
                      bila tidak ada email → lead disembunyikan
      bukan_usaha / tidak_relevan → lead disembunyikan (Nexa Event: Ditolak)
      tidak_respon / tertarik     → hanya dicatat
      ""            → tanda dihapus; lead yang disembunyikan karena tanda BD dikembalikan
    """
    profil = _cek_ruang(ruang)
    hasil = str(hasil or "").strip()
    if hasil and hasil not in LABEL_HASIL_KONTAK:
        raise ValueError("Hasil kontak tidak dikenal")
    keys = [k for k in dict.fromkeys(keys or []) if k]
    n = 0
    for key in keys:
        with db.ruang(ruang):
            row = db.get(key)
        if not row:
            continue
        nilai = {"hasil_kontak": hasil or None,
                 "tanggal_hasil_kontak": _hari_ini() if hasil else None}
        sembunyi = hasil in ("bukan_usaha", "tidak_relevan")
        if hasil == "nomor_salah":
            if row.get("whatsapp_link"):
                nilai["whatsapp_link"] = ""
                kunci = db.kolom_terkunci(row) | {"whatsapp_link"}
                nilai["kolom_dikunci"] = ",".join(sorted(kunci))
            sembunyi = not kontak.punya_email(row)
        alasan = PREFIX_BD + LABEL_HASIL_KONTAK.get(hasil, "")
        if sembunyi:
            if profil["aksi_tidak_valid"] == "tolak_review":
                nilai.update({"status_review": nexaevent.REVIEW_TOLAK,
                              "direview_oleh": str(oleh or "").strip() or "BD",
                              "tanggal_review": _hari_ini(), "catatan_review": alasan})
            else:
                nilai.update({"verifikasi": "disaring", "alasan_saring": alasan})
        elif not hasil or hasil in ("tidak_respon", "tertarik"):
            # Tanda buruk dicabut → lead yang disembunyikan karena tanda BD kembali.
            if str(row.get("alasan_saring") or "").startswith(PREFIX_BD):
                nilai.update({"verifikasi": "valid", "alasan_saring": ""})
            if str(row.get("catatan_review") or "").startswith(PREFIX_BD):
                nilai.update({"status_review": nexaevent.REVIEW_BELUM, "direview_oleh": None,
                              "tanggal_review": None, "catatan_review": None})
        with db.ruang(ruang):
            db.simpan_ai(key, nilai, row.get("nama_bisnis"))
        n += 1
    return n


def laporan(ruang, kelompok="area_pencarian"):
    with db.ruang(ruang):
        return db.laporan_kualitas(kelompok)


# ─── Batch ───────────────────────────────────────────────────────────────────

async def _batch(keys, atur_, cb, should_stop, rantai=False, ruang="komponen"):
    cfg = helipod.konfigurasi(atur_)
    cek_sosmed = str(atur_.get("ai_cek_sosmed", "1")) == "1"
    try:
        konkuren = max(1, min(8, int(atur_.get("ai_konkuren") or 3)))
    except ValueError:
        konkuren = 3
    pelajaran = pelajaran_bd(ruang)
    if pelajaran:
        cb(None, f"📚 Pelajaran dari BD dipakai: {pelajaran}", None)
    total = len(keys)
    hitung = {"valid": 0, "ragu": 0, "tidak_valid": 0, "disaring": 0, "galat": 0,
              "diperbaiki": 0}
    selesai = 0
    galat_beruntun = 0
    henti = {"alasan": ""}
    sem = asyncio.Semaphore(konkuren)
    kata_sembunyi = "ditolak" if PROFIL[ruang]["aksi_tidak_valid"] == "tolak_review" \
        else "disembunyikan"

    def pct():
        return None if rantai else int(3 + 95 * selesai / max(total, 1))

    async with PemeriksaAkun(cb) as pa:
        async def satu(key):
            nonlocal selesai, galat_beruntun
            async with sem:
                if henti["alasan"] or (should_stop and should_stop()):
                    return
                with db.ruang(ruang):
                    row = db.get(key)
                if not row:
                    return
                nama = row.get("nama_bisnis") or "?"
                try:
                    bukti = await kumpulkan_bukti(row, pa, cek_sosmed)
                    hasil = await asyncio.to_thread(nilai_ai, cfg, row, bukti, ruang, pelajaran)
                    ringkas = await asyncio.to_thread(terapkan, key, hasil, bukti, atur_, ruang)
                except helipod.GalatAI as e:
                    hitung["galat"] += 1
                    galat_beruntun += 1
                    if e.fatal:
                        henti["alasan"] = str(e)
                    elif galat_beruntun >= BATAS_GALAT_BERUNTUN:
                        henti["alasan"] = f"{galat_beruntun} galat AI berturut-turut: {e}"
                    cb(None, f"⚠ {nama}: {e}", None)
                    return
                except Exception as e:  # satu lead aneh tidak boleh mematikan batch
                    hitung["galat"] += 1
                    cb(None, f"⚠ {nama}: galat {type(e).__name__}: {e}", None)
                    return
                galat_beruntun = 0
                selesai += 1
                if not ringkas:
                    return
                hitung[ringkas["status"]] += 1
                hitung["disaring"] += ringkas["disaring"]
                hitung["diperbaiki"] += bool(ringkas["diperbaiki"])
                ikon = {"valid": "✓", "ragu": "?", "tidak_valid": "✗"}[ringkas["status"]]
                tambahan = f" · {kata_sembunyi}" if ringkas["disaring"] else ""
                if ringkas["diperbaiki"]:
                    tambahan += " · " + "; ".join(ringkas["diperbaiki"])
                cb(pct(), f"{ikon} [{selesai}/{total}] {nama} — {hasil['alasan']}{tambahan}",
                   selesai)

        await asyncio.gather(*(satu(k) for k in keys))

    if henti["alasan"]:
        cb(None, f"❌ Validasi AI dihentikan: {henti['alasan']}", None)
    cb(None if rantai else 99,
       f"🤖 Validasi AI: {selesai}/{total} lead · ✓ {hitung['valid']} valid · "
       f"? {hitung['ragu']} ragu · ✗ {hitung['tidak_valid']} tidak valid "
       f"({hitung['disaring']} {kata_sembunyi}) · {hitung['diperbaiki']} diperbaiki"
       + (f" · {hitung['galat']} galat" if hitung["galat"] else ""), selesai)
    return hitung, henti["alasan"]


def _setelah_batch(ruang, cb):
    """NexStadia: antrean Siap BD wajib lolos AI → hitung ulang setelah validasi."""
    if ruang != "nexstadia":
        return
    import db_nexstadia
    try:
        db_nexstadia.saring_kualitas(cb, cek_email=False)
    except Exception as e:
        cb(None, f"⚠ Hitung ulang Siap BD gagal: {type(e).__name__}: {e}", None)


def jalankan_batch(params, cb, should_stop=None):
    """
    Job latar belakang (app._jalankan). params:
      ruang  — menu (komponen | webdev | nexstadia | nexaevent), bawaan komponen
      keys   — lead terpilih
      filter — filter halaman Leads (dipakai bila tanpa keys)
      run_id — lead baru dari satu run scraping
      ulang  — lead yang sudah divalidasi ikut dicek lagi (hanya atas perintah user)
      batas  — maksimal lead (0 = semua)
    """
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())
    ruang = params.get("ruang") or "komponen"
    _cek_ruang(ruang)
    rantai = bool(params.get("_rantai"))
    atur_ = atur(ruang)
    ok, alasan = siap(atur_)
    if not ok:
        cb(None if rantai else 100, f"⚠ {alasan}", 0)
        return None
    keys = keys_validasi(ruang, keys=params.get("keys"), f=params.get("filter"),
                         run_id=params.get("run_id"), ulang=bool(params.get("ulang")),
                         batas=int(params.get("batas") or 0))
    if not keys:
        cb(None if rantai else 100, "🤖 Tidak ada lead yang perlu divalidasi AI "
                                    "(yang sudah divalidasi dilewati).", 0)
        return None if rantai else "validasi-ai"
    cb(None if rantai else 2,
       f"🤖 Validasi AI {len(keys)} lead {PROFIL[ruang]['nama']} dengan {atur_.get('ai_model')} "
       f"({'cek website + IG/FB/marketplace' if atur_.get('ai_cek_sosmed', '1') == '1' else 'cek website saja'})...",
       0)
    asyncio.run(_batch(keys, atur_, cb, should_stop, rantai, ruang))
    _setelah_batch(ruang, cb)
    return "validasi-ai"


def setelah_scraping(ruang, run_id, cb, should_stop=None):
    """
    Validasi AI otomatis untuk lead BARU dari satu run scraping (sakelar
    `ai_otomatis` menu itu). Galat apa pun di sini tidak menggagalkan scraping.
    """
    if not run_id or (should_stop and should_stop()):
        return
    try:
        atur_ = atur(ruang)
        if str(atur_.get("ai_otomatis", "1")) != "1" or not siap(atur_)[0]:
            return
        jalankan_batch({"ruang": ruang, "run_id": run_id, "_rantai": True}, cb, should_stop)
    except Exception as e:
        cb(None, f"⚠ Validasi AI otomatis gagal: {e} — jalankan ulang dari halaman Leads.", None)
