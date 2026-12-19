"""
db_mapping.py — Database menu Mapping Harga (data/mapping.db).

Database TERSENDIRI, mengikuti pola dokumen_db.py: koneksi & RLock sendiri
(bukan `db._lock`, yang ditahan selama transaksi scraping panjang), WAL,
sqlite3.Row, dan mendaftarkan diri ke cadangan harian lewat `backup.EKSTRA`.
Logika baca/tulis pengaturan memakai `db.kv_ambil/kv_simpan`.

Fase 1: tabel sumber data (unggahan template + hasil baca) dan master toko.
Fase 2: keyword & konfirmasi, hasil Prompt A, pasangan barang↔listing, cache
pencarian & halaman detail, riwayat harga harian, proses + hasil per sel, log AI.
Tabel review, rekap harian, snapshot, dsb. ditambahkan di fasenya masing-masing.

Tidak ada tulisan ke tabel mp_* milik Price Comparison.
"""
import json
import sqlite3
import threading
from collections import OrderedDict
from datetime import datetime
from pathlib import Path

import backup
import db
from mapping import konfigurasi as K

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "data" / "mapping.db"
FOLDER_UNGGAH = BASE_DIR / "data" / "mapping" / "unggahan"
FOLDER_KELUARAN = BASE_DIR / "output" / "mapping"

_lock = threading.RLock()
_conn = None

SKEMA = """
CREATE TABLE IF NOT EXISTS pengaturan (
    kunci TEXT PRIMARY KEY,
    nilai TEXT
);

-- Toko acuan resmi + aliasnya. Diimpor dari sheet MASTER TOKO
-- (KEYWORD_DAN_MASTER_TOKO.xlsx); alias bisa ditambah di tab Pengaturan.
CREATE TABLE IF NOT EXISTS master_toko (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    nama        TEXT NOT NULL,
    platform    TEXT NOT NULL,            -- tokopedia | shopee
    url         TEXT DEFAULT '',
    username    TEXT DEFAULT '',
    alias       TEXT DEFAULT '[]',        -- JSON list
    peran       TEXT DEFAULT 'kompetitor',-- sendiri | kompetitor
    status      TEXT DEFAULT 'Aktif',
    dipakai_di  TEXT DEFAULT '',
    mp_store_id TEXT DEFAULT '',          -- mp_stores.id di leads.db (Fase 2)
    dibuat      TEXT,
    diubah      TEXT,
    UNIQUE (platform, nama)
);

-- Satu baris = satu versi template yang dibaca (unggah; Fase 5: Google Sheets).
CREATE TABLE IF NOT EXISTS sumber (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    asal          TEXT DEFAULT 'unggah',  -- unggah | sheets
    nama_asli     TEXT,
    path          TEXT,                   -- nama berkas di data/mapping/unggahan
    sha256        TEXT,
    ukuran        INTEGER DEFAULT 0,
    diunggah_pada TEXT,
    dibaca_pada   TEXT,
    jumlah_sheet  INTEGER DEFAULT 0,
    ringkasan     TEXT DEFAULT '{}',      -- JSON per sheet per platform
    jadwal        TEXT DEFAULT '{}',      -- JSON {HARI: [sheet]}
    sheet_gagal   TEXT DEFAULT '{}',      -- JSON {sheet: alasan}
    aktif         INTEGER DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_sumber_sha ON sumber(sha256);

CREATE TABLE IF NOT EXISTS sumber_masalah (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    sumber_id INTEGER NOT NULL,
    tingkat   TEXT,                       -- galat | peringatan | info
    jenis     TEXT,
    sheet     TEXT,
    platform  TEXT,
    blok      INTEGER,
    sel       TEXT,
    pesan     TEXT
);
CREATE INDEX IF NOT EXISTS idx_masalah_sumber ON sumber_masalah(sumber_id);

CREATE TABLE IF NOT EXISTS sumber_blok (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    sumber_id    INTEGER NOT NULL,
    sheet        TEXT,
    jenis        TEXT,                    -- harga | perbandingan
    blok_ke      INTEGER,
    platform     TEXT,
    baris_header INTEGER,
    kolom_awal   INTEGER,
    kolom_akhir  INTEGER,
    peta_kolom   TEXT DEFAULT '{}',
    baris_awal   INTEGER,
    baris_akhir  INTEGER,
    toko_warisan INTEGER DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_blok_sumber ON sumber_blok(sumber_id);

CREATE TABLE IF NOT EXISTS sumber_toko (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    sumber_id     INTEGER NOT NULL,
    blok_id       INTEGER NOT NULL,
    sheet         TEXT,
    platform      TEXT,
    urutan        INTEGER,
    nama_asli     TEXT,
    sel_nama      TEXT,
    url_asli      TEXT,
    sel_url       TEXT,
    url_bersih    TEXT,
    username      TEXT,
    nama_baku     TEXT,
    master_id     INTEGER,
    catatan       TEXT DEFAULT '',
    diwarisi_dari INTEGER                 -- blok_ke asal bila daftar diwarisi
);
CREATE INDEX IF NOT EXISTS idx_toko_blok ON sumber_toko(blok_id);

CREATE TABLE IF NOT EXISTS sumber_baris (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    sumber_id        INTEGER NOT NULL,
    blok_id          INTEGER NOT NULL,
    sheet            TEXT,
    platform         TEXT,
    baris            INTEGER,
    produk_asli      TEXT,
    produk_rapi      TEXT,
    kunci_produk     TEXT,
    modal_asli       TEXT,
    modal_angka      INTEGER,
    modal_jenis      TEXT,
    toko_sendiri     TEXT,
    harga_jual_asli  TEXT,
    harga_jual_angka INTEGER,
    harga_jual_jenis TEXT,
    sel_harga_jual   TEXT,
    perubahan_asli   TEXT,
    lengkap          INTEGER DEFAULT 1,
    ganda            INTEGER DEFAULT 0,
    masalah          TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_baris_sumber ON sumber_baris(sumber_id, sheet, platform);

CREATE TABLE IF NOT EXISTS sumber_slot (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    sumber_id       INTEGER NOT NULL,
    baris_id        INTEGER NOT NULL,
    urutan          INTEGER,
    sel_kompetitor  TEXT,
    kompetitor_asli TEXT,
    toko_id         INTEGER,              -- sumber_toko.id
    master_id       INTEGER,
    status_toko     TEXT,                 -- ok | alias | luar_daftar | tak_dikenal | tanpa_nama
    sel_harga       TEXT,
    isi_asli        TEXT,
    isi_jenis       TEXT,                 -- angka | kosong | strip | tidak_usah_cek | teks
    harga_angka     INTEGER
);
CREATE INDEX IF NOT EXISTS idx_slot_baris ON sumber_slot(baris_id);
CREATE INDEX IF NOT EXISTS idx_slot_sumber ON sumber_slot(sumber_id);

-- ── Fase 2 ──────────────────────────────────────────────────────────────────

-- Keyword per barang: dari sheet KEYWORD (asal 'berkas') atau Prompt A
-- (asal 'prompt_a', hanya untuk barang yang belum ada di berkas).
CREATE TABLE IF NOT EXISTS keyword_produk (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    sheet          TEXT NOT NULL,
    nama           TEXT,
    kunci_produk   TEXT NOT NULL,
    merek          TEXT DEFAULT '',
    kategori       TEXT DEFAULT '',
    kapasitas      TEXT DEFAULT '',
    kw1            TEXT DEFAULT '',
    kw2            TEXT DEFAULT '',
    kw3            TEXT DEFAULT '',
    kw_keluarga    TEXT DEFAULT '',
    kata_wajib     TEXT DEFAULT '[]',
    kata_terlarang TEXT DEFAULT '[]',
    kode_pabrik    TEXT DEFAULT '[]',
    konfirmasi     TEXT DEFAULT '',     -- kode pertanyaan KONFIRMASI (Q1..)
    status_berkas  TEXT DEFAULT 'Siap', -- Siap | Perlu jawaban (status di berkas)
    catatan        TEXT DEFAULT '',
    asal           TEXT DEFAULT 'berkas',
    diubah         TEXT,
    UNIQUE (sheet, kunci_produk)
);

-- Pertanyaan sheet KONFIRMASI + jawabannya (dari berkas atau dijawab di aplikasi).
CREATE TABLE IF NOT EXISTS konfirmasi (
    kode         TEXT PRIMARY KEY,
    barang       TEXT DEFAULT '',
    pertanyaan   TEXT DEFAULT '',
    jawaban      TEXT DEFAULT '',
    saran        TEXT DEFAULT '',
    alasan       TEXT DEFAULT '',
    jumlah       INTEGER DEFAULT 0,
    dijawab_oleh TEXT DEFAULT '',       -- berkas | aplikasi
    dijawab_pada TEXT
);

-- Hasil Prompt A per barang. Barang yang ada di KEYWORD tetap memakai keyword
-- berkas; hasil Prompt A untuk barang itu hanya pembanding mutu.
CREATE TABLE IF NOT EXISTS produk_spesifikasi (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    sheet            TEXT,
    kunci_produk     TEXT,
    teks_asli        TEXT,
    hasil            TEXT DEFAULT '{}',
    versi_prompt     TEXT,
    model            TEXT,
    valid            INTEGER DEFAULT 1,
    catatan_validasi TEXT DEFAULT '',
    log_ai_id        INTEGER,
    dibuat           TEXT,
    disetujui_oleh   TEXT DEFAULT '',
    UNIQUE (sheet, kunci_produk, versi_prompt)
);

-- Pasangan barang template ↔ listing (per varian) di satu toko.
-- Keputusan MANUSIA tidak pernah ditimpa ATURAN/AI. DITOLAK tidak ditawarkan lagi.
CREATE TABLE IF NOT EXISTS pasangan_produk (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    sheet           TEXT,
    kunci_produk    TEXT,
    produk          TEXT,
    platform        TEXT,
    master_id       INTEGER,
    listing_id      TEXT,
    varian_id       TEXT DEFAULT '',
    url             TEXT,
    judul_saat_sah  TEXT,
    varian_saat_sah TEXT,
    status          TEXT,               -- SAH | DITOLAK
    sumber          TEXT,               -- ATURAN | AI | MANUSIA
    langkah         TEXT,               -- a..e
    alasan          TEXT DEFAULT '',
    dibuat          TEXT,
    diubah          TEXT,
    UNIQUE (sheet, kunci_produk, master_id, listing_id, varian_id)
);
CREATE INDEX IF NOT EXISTS idx_pasangan_produk ON pasangan_produk(sheet, kunci_produk, master_id);

-- Hasil pencarian di dalam toko (dipakai ulang selama umur_cache_jam).
CREATE TABLE IF NOT EXISTS kandidat_cache (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    master_id   INTEGER,
    jenis       TEXT,                   -- cari | etalase
    kata_kunci  TEXT,
    hasil       TEXT DEFAULT '[]',
    n           INTEGER DEFAULT 0,
    sumber      TEXT DEFAULT '',
    diambil_pada TEXT,
    UNIQUE (master_id, jenis, kata_kunci)
);

-- Isi halaman detail listing (varian, harga sebelum kupon, kupon, stok).
CREATE TABLE IF NOT EXISTS listing_detail (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    platform     TEXT,
    listing_id   TEXT,
    url          TEXT,
    judul        TEXT,
    data         TEXT DEFAULT '{}',
    galat        TEXT DEFAULT '',
    diambil_pada TEXT,
    UNIQUE (platform, listing_id)
);

-- Satu baris per barang × toko × hari. Ambil ulang di hari yang sama
-- memperbarui baris itu; baris hari sebelumnya tidak pernah diubah.
CREATE TABLE IF NOT EXISTS riwayat_harga (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    tanggal      TEXT NOT NULL,
    sheet        TEXT,
    kunci_produk TEXT,
    produk       TEXT,
    platform     TEXT,
    master_id    INTEGER,
    pasangan_id  INTEGER,
    status       TEXT,
    harga_dasar  INTEGER,
    harga_tampil INTEGER,
    harga_coret  INTEGER,
    nilai_kupon  INTEGER,
    stok         INTEGER,
    flash_sale   INTEGER DEFAULT 0,
    langkah      TEXT,
    listing_id   TEXT,
    varian_id    TEXT,
    url          TEXT,
    judul        TEXT,
    varian       TEXT,
    bukti        TEXT DEFAULT '{}',
    catatan      TEXT DEFAULT '',
    proses_id    INTEGER,
    waktu_ambil  TEXT,
    UNIQUE (sheet, kunci_produk, master_id, tanggal)
);
CREATE INDEX IF NOT EXISTS idx_riwayat_tanggal ON riwayat_harga(tanggal);

CREATE TABLE IF NOT EXISTS proses (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    sumber_id    INTEGER,
    pilihan      TEXT DEFAULT '{}',
    status       TEXT,                  -- berjalan | selesai | dihentikan | galat
    job_id       TEXT,
    dibuat       TEXT,
    selesai      TEXT,
    toko_selesai TEXT DEFAULT '[]',
    biaya_ai     REAL DEFAULT 0,
    ringkasan    TEXT DEFAULT '{}',
    catatan      TEXT DEFAULT ''
);

-- Hasil per SEL template dalam satu proses (yang ditulis ke salinan Excel).
CREATE TABLE IF NOT EXISTS hasil_proses (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    proses_id    INTEGER NOT NULL,
    sumber_id    INTEGER,
    baris_id     INTEGER,
    sheet        TEXT,
    baris        INTEGER,
    platform     TEXT,
    kunci_produk TEXT,
    produk       TEXT,
    master_id    INTEGER,
    toko         TEXT,
    peran        TEXT,                  -- sendiri | kompetitor
    sel_tujuan   TEXT,
    isi_lama     TEXT,
    jenis_lama   TEXT,
    status       TEXT,
    harga_dasar  INTEGER,
    riwayat_id   INTEGER,
    langkah      TEXT,
    tindakan     TEXT,                  -- tulis | strip | kuning | abu | lewati
    catatan      TEXT DEFAULT '',
    UNIQUE (proses_id, sel_tujuan)
);
CREATE INDEX IF NOT EXISTS idx_hasil_proses ON hasil_proses(proses_id);

CREATE TABLE IF NOT EXISTS log_ai (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    waktu           TEXT,
    tanggal         TEXT,
    jenis           TEXT,               -- A | B
    versi_prompt    TEXT,
    model           TEXT,
    hash_input      TEXT,
    input           TEXT,
    output          TEXT,
    token_masuk     INTEGER DEFAULT 0,
    token_keluar    INTEGER DEFAULT 0,
    token_reasoning INTEGER DEFAULT 0,
    token_cache     INTEGER DEFAULT 0,
    biaya           REAL DEFAULT 0,
    status          TEXT,               -- ok | galat | tidak_valid
    galat           TEXT DEFAULT '',
    proses_id       INTEGER
);
CREATE INDEX IF NOT EXISTS idx_log_ai_hash ON log_ai(hash_input);
CREATE INDEX IF NOT EXISTS idx_log_ai_tanggal ON log_ai(tanggal);

-- Fase 3: set uji tetap (pasangan barang × listing dari toko asli, dibekukan)
CREATE TABLE IF NOT EXISTS set_uji (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    nama        TEXT,
    pilihan     TEXT,               -- JSON parameter pengumpulan
    status      TEXT,               -- mengumpulkan | siap_label | galat
    dibuat      TEXT,
    catatan     TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS set_uji_pasangan (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    set_id      INTEGER NOT NULL,
    urutan      INTEGER,            -- urutan tampil (acak, tetap)
    sheet       TEXT, kunci_produk TEXT, produk TEXT, platform TEXT,
    master_id   INTEGER, toko TEXT,
    listing_id  TEXT, varian_id TEXT DEFAULT '',
    judul       TEXT, varian TEXT DEFAULT '', url TEXT,
    harga       INTEGER, stok INTEGER,
    harga_tim   TEXT,               -- isi sel Excel tim untuk barang × toko ini
    jenis_sampel TEXT,              -- sama | ragu | mirip (TIDAK pernah ditampilkan saat melabeli)
    dibuat      TEXT,
    UNIQUE(set_id, sheet, kunci_produk, master_id, listing_id, varian_id)
);
-- Label manusia (spesifikasi <data>). Tidak pernah ditimpa: koreksi = baris baru.
CREATE TABLE IF NOT EXISTS label_review (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    set_pasangan_id INTEGER,
    sheet TEXT, kunci_produk TEXT, produk TEXT, platform TEXT, master_id INTEGER,
    listing_id TEXT, varian_id TEXT DEFAULT '', judul TEXT, varian TEXT DEFAULT '',
    spesifikasi TEXT DEFAULT '', saudara TEXT DEFAULT '',
    jawaban_sistem  TEXT DEFAULT '', langkah TEXT DEFAULT '', skor REAL, versi TEXT DEFAULT '',
    jawaban_manusia TEXT,           -- SAMA | BEDA | LEWATI
    alasan          TEXT DEFAULT '',
    peninjau        TEXT DEFAULT '',
    sumber          TEXT DEFAULT 'MANUSIA',
    waktu           TEXT
);
CREATE INDEX IF NOT EXISTS idx_label_set ON label_review(set_pasangan_id);
CREATE TABLE IF NOT EXISTS evaluasi_uji (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    set_id      INTEGER,
    model       TEXT, versi TEXT, pakai_ai INTEGER,
    status      TEXT,               -- berjalan | selesai | galat
    ringkasan   TEXT, detail TEXT,
    dibuat      TEXT, selesai TEXT
);

-- Jejak scraping per proses / set uji (tidak hilang saat server restart).
CREATE TABLE IF NOT EXISTS log_scraping (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    proses_id  INTEGER,
    set_id     INTEGER,
    waktu      TEXT,
    master_id  INTEGER,
    toko       TEXT,
    jenis      TEXT,                -- toko | cari | etalase | halaman
    kata       TEXT DEFAULT '',
    sumber     TEXT DEFAULT '',     -- api | dom | cache | ...
    n          INTEGER DEFAULT 0,
    baru       INTEGER DEFAULT 0,
    galat      TEXT DEFAULT '',
    tingkat    TEXT                 -- ok | kosong | info | galat | blokir | henti
);
CREATE INDEX IF NOT EXISTS idx_scr_proses ON log_scraping(proses_id);
CREATE INDEX IF NOT EXISTS idx_scr_set ON log_scraping(set_id);

-- Opini AI per pasangan set uji (BUKAN label manusia; dipakai untuk cek ulang beda pendapat).
CREATE TABLE IF NOT EXISTS opini_ai_uji (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    set_pasangan_id  INTEGER NOT NULL,
    putusan          TEXT,
    kutipan_bukti    TEXT DEFAULT '',
    perbedaan        TEXT DEFAULT '[]',
    model            TEXT, versi TEXT, log_id INTEGER,
    waktu            TEXT,
    UNIQUE (set_pasangan_id)
);
"""

_TABEL_SUMBER = ("sumber_slot", "sumber_baris", "sumber_toko", "sumber_blok", "sumber_masalah")


# ─── Koneksi ──────────────────────────────────────────────────────────────────

def get_conn():
    global _conn
    with _lock:
        if _conn is None:
            DB_PATH.parent.mkdir(parents=True, exist_ok=True)
            c = sqlite3.connect(str(DB_PATH), check_same_thread=False)
            c.row_factory = sqlite3.Row
            c.execute("PRAGMA journal_mode=WAL")
            c.executescript(SKEMA)
            c.commit()
            _conn = c
        return _conn


def init():
    """Buat database + tabel, dan daftarkan diri ke cadangan harian."""
    get_conn()
    backup.EKSTRA["mapping"] = DB_PATH
    proses_tandai_terputus()


def _now():
    return datetime.now().isoformat(timespec="seconds")


def _json(teks, bawaan):
    try:
        nilai = json.loads(teks or "")
    except (TypeError, ValueError):
        return bawaan
    return nilai if isinstance(nilai, type(bawaan)) else bawaan


def _int_atau_none(v):
    if v is None:
        return None
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


# ─── Pengaturan ───────────────────────────────────────────────────────────────

def pengaturan():
    with _lock:
        return db.kv_ambil(get_conn(), K.PENGATURAN_BAWAAN,
                           kosong_boleh=K.PENGATURAN_BOLEH_KOSONG)


def simpan_pengaturan(nilai):
    with _lock:
        db.kv_simpan(get_conn(), K.PENGATURAN_BAWAAN, nilai)
    return pengaturan()


def alias_jadwal():
    return K.urai_alias(pengaturan().get("alias_jadwal"))


# ─── Master toko ──────────────────────────────────────────────────────────────

def _master_dict(r):
    d = dict(r)
    d["alias"] = _json(d.get("alias"), [])
    return d


def master_daftar():
    with _lock:
        rows = get_conn().execute(
            "SELECT * FROM master_toko ORDER BY platform DESC, peran DESC, nama").fetchall()
    return [_master_dict(r) for r in rows]


def master_impor(daftar):
    """
    Upsert per (platform, nama). Alias digabung dengan alias yang sudah ada
    (alias tambahan user tidak hilang). Toko yang tidak ada di berkas dibiarkan.
    Return (baru, diperbarui).
    """
    baru = diperbarui = 0
    sekarang = _now()
    with _lock:
        c = get_conn()
        for m in daftar:
            lama = c.execute("SELECT * FROM master_toko WHERE platform = ? AND nama = ?",
                             (m["platform"], m["nama"])).fetchone()
            if lama:
                alias = _json(lama["alias"], [])
                alias += [a for a in m.get("alias") or [] if a not in alias]
                c.execute("UPDATE master_toko SET url = ?, username = ?, alias = ?, peran = ?, "
                          "status = ?, dipakai_di = ?, diubah = ? WHERE id = ?",
                          (m["url"], m["username"], json.dumps(alias, ensure_ascii=False),
                           m["peran"], m["status"], m["dipakai_di"], sekarang, lama["id"]))
                diperbarui += 1
            else:
                c.execute("INSERT INTO master_toko (nama, platform, url, username, alias, peran, "
                          "status, dipakai_di, dibuat, diubah) VALUES (?,?,?,?,?,?,?,?,?,?)",
                          (m["nama"], m["platform"], m["url"], m["username"],
                           json.dumps(m.get("alias") or [], ensure_ascii=False), m["peran"],
                           m["status"], m["dipakai_di"], sekarang, sekarang))
                baru += 1
        c.commit()
    return baru, diperbarui


def master_simpan_alias(master_id, alias):
    alias = [" ".join(str(a).split()) for a in alias if str(a).strip()]
    with _lock:
        c = get_conn()
        n = c.execute("UPDATE master_toko SET alias = ?, diubah = ? WHERE id = ?",
                      (json.dumps(alias, ensure_ascii=False), _now(), master_id)).rowcount
        c.commit()
    return n


# ─── Sumber (template yang dibaca) ────────────────────────────────────────────

def sumber_terakhir():
    with _lock:
        r = get_conn().execute("SELECT * FROM sumber ORDER BY id DESC LIMIT 1").fetchone()
    return _sumber_dict(r) if r else None


def _sumber_dict(r):
    d = dict(r)
    for k in ("ringkasan", "jadwal", "sheet_gagal"):
        d[k] = _json(d.get(k), {})
    return d


def sumber_daftar():
    with _lock:
        rows = get_conn().execute(
            "SELECT s.*, (SELECT COUNT(*) FROM sumber_masalah m WHERE m.sumber_id = s.id "
            "AND m.tingkat IN ('galat','peringatan')) AS n_masalah "
            "FROM sumber s ORDER BY id DESC").fetchall()
    return [_sumber_dict(r) for r in rows]


def sumber_get(sumber_id):
    with _lock:
        r = get_conn().execute("SELECT * FROM sumber WHERE id = ?", (sumber_id,)).fetchone()
    return _sumber_dict(r) if r else None


def sumber_aktif():
    with _lock:
        r = get_conn().execute(
            "SELECT * FROM sumber WHERE aktif = 1 ORDER BY id DESC LIMIT 1").fetchone()
    return _sumber_dict(r) if r else None


def sumber_set_aktif(sumber_id):
    with _lock:
        c = get_conn()
        c.execute("UPDATE sumber SET aktif = CASE WHEN id = ? THEN 1 ELSE 0 END", (sumber_id,))
        c.commit()


def _tulis_hasil(c, sumber_id, hasil):
    """Simpan hasil excel_baca.baca_template() untuk satu sumber (di dalam transaksi)."""
    master = hasil.get("master") or []

    def mid(i):
        return master[i]["id"] if i is not None and i < len(master) and "id" in master[i] else None

    for m in hasil["masalah"]:
        c.execute("INSERT INTO sumber_masalah (sumber_id, tingkat, jenis, sheet, platform, blok, "
                  "sel, pesan) VALUES (?,?,?,?,?,?,?,?)",
                  (sumber_id, m["tingkat"], m["jenis"], m["sheet"], m["platform"], m["blok"],
                   m["sel"], m["pesan"]))
    for b in hasil["blok"]:
        lengkap = [br["baris"] for br in b["baris"]]
        blok_id = c.execute(
            "INSERT INTO sumber_blok (sumber_id, sheet, jenis, blok_ke, platform, baris_header, "
            "kolom_awal, kolom_akhir, peta_kolom, baris_awal, baris_akhir, toko_warisan) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (sumber_id, b["sheet"], b["jenis"], b["blok_ke"], b["platform"], b["baris_header"],
             b["kolom_awal"], b["kolom_akhir"], json.dumps(b["peta_kolom"]),
             min(lengkap) if lengkap else None, max(lengkap) if lengkap else None,
             b["toko_warisan"])).lastrowid
        id_toko = []
        for i, t in enumerate(b["toko"], start=1):
            id_toko.append(c.execute(
                "INSERT INTO sumber_toko (sumber_id, blok_id, sheet, platform, urutan, nama_asli, "
                "sel_nama, url_asli, sel_url, url_bersih, username, nama_baku, master_id, catatan, "
                "diwarisi_dari) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (sumber_id, blok_id, b["sheet"], b["platform"], i,
                 "" if t["nama_asli"] is None else str(t["nama_asli"]),
                 t.get("sel_nama"), str(t.get("url_asli") or ""), t.get("sel_url"),
                 t.get("url_bersih"), t.get("username"), t.get("nama_baku"),
                 mid(t.get("master_i")), "; ".join(t.get("catatan") or []),
                 t.get("diwarisi_dari"))).lastrowid)
        for br in b["baris"]:
            baris_id = c.execute(
                "INSERT INTO sumber_baris (sumber_id, blok_id, sheet, platform, baris, produk_asli, "
                "produk_rapi, kunci_produk, modal_asli, modal_angka, modal_jenis, toko_sendiri, "
                "harga_jual_asli, harga_jual_angka, harga_jual_jenis, sel_harga_jual, "
                "perubahan_asli, lengkap, ganda, masalah) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (sumber_id, blok_id, b["sheet"], b["platform"], br["baris"], br["produk_asli"],
                 br["produk_rapi"], br["kunci_produk"], br.get("modal_asli"),
                 _int_atau_none(br.get("modal_angka")), br.get("modal_jenis"),
                 br.get("toko_sendiri"), br.get("harga_jual_asli"),
                 _int_atau_none(br.get("harga_jual_angka")), br.get("harga_jual_jenis"),
                 br.get("sel_harga_jual"), br.get("perubahan_asli"), br["lengkap"],
                 br.get("ganda", 0), "; ".join(br["masalah"]))).lastrowid
            for s in br["slot"]:
                c.execute(
                    "INSERT INTO sumber_slot (sumber_id, baris_id, urutan, sel_kompetitor, "
                    "kompetitor_asli, toko_id, master_id, status_toko, sel_harga, isi_asli, "
                    "isi_jenis, harga_angka) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                    (sumber_id, baris_id, s["urutan"], s["sel_kompetitor"], s["kompetitor_asli"],
                     id_toko[s["toko_i"]] if s.get("toko_i") is not None else None,
                     mid(s.get("master_i")), s.get("status_toko"), s["sel_harga"], s["isi_asli"],
                     s["isi_jenis"], _int_atau_none(s["harga_angka"])))
    c.execute("UPDATE sumber SET ringkasan = ?, jadwal = ?, sheet_gagal = ?, jumlah_sheet = ?, "
              "dibaca_pada = ? WHERE id = ?",
              (json.dumps(hasil["ringkasan"], ensure_ascii=False),
               json.dumps(hasil["jadwal"], ensure_ascii=False),
               json.dumps(hasil["sheet_gagal"], ensure_ascii=False),
               len(hasil["sheets"]), _now(), sumber_id))


def sumber_simpan(meta, hasil):
    """Sumber baru + hasil bacanya dalam satu transaksi; jadi sumber aktif. Return id."""
    with _lock:
        c = get_conn()
        try:
            sid = c.execute(
                "INSERT INTO sumber (asal, nama_asli, path, sha256, ukuran, diunggah_pada, aktif) "
                "VALUES (?,?,?,?,?,?,0)",
                (meta.get("asal", "unggah"), meta["nama_asli"], meta["path"], meta["sha256"],
                 meta.get("ukuran", 0), _now())).lastrowid
            _tulis_hasil(c, sid, hasil)
            c.execute("UPDATE sumber SET aktif = CASE WHEN id = ? THEN 1 ELSE 0 END", (sid,))
            c.commit()
        except Exception:
            c.rollback()
            raise
    return sid


def sumber_baca_ulang(sumber_id, hasil):
    """Ganti hasil baca sumber yang sudah ada (mis. setelah MASTER TOKO / alias berubah)."""
    with _lock:
        c = get_conn()
        try:
            for t in _TABEL_SUMBER:
                c.execute(f"DELETE FROM {t} WHERE sumber_id = ?", (sumber_id,))
            _tulis_hasil(c, sumber_id, hasil)
            c.commit()
        except Exception:
            c.rollback()
            raise


def sumber_hapus(sumber_id):
    """
    Hapus catatan sumber beserta hasil bacanya. Return nama berkas unggahan yang
    boleh dihapus dari disk, atau None bila masih dipakai sumber lain.
    """
    with _lock:
        c = get_conn()
        r = c.execute("SELECT path, aktif FROM sumber WHERE id = ?", (sumber_id,)).fetchone()
        if not r:
            return None
        for t in _TABEL_SUMBER:
            c.execute(f"DELETE FROM {t} WHERE sumber_id = ?", (sumber_id,))
        c.execute("DELETE FROM sumber WHERE id = ?", (sumber_id,))
        if r["aktif"]:
            c.execute("UPDATE sumber SET aktif = 1 WHERE id = (SELECT MAX(id) FROM sumber)")
        c.commit()
        dipakai = c.execute("SELECT COUNT(*) FROM sumber WHERE path = ?", (r["path"],)).fetchone()[0]
    return None if dipakai else r["path"]


def masalah(sumber_id):
    urut = "CASE tingkat WHEN 'galat' THEN 0 WHEN 'peringatan' THEN 1 ELSE 2 END"
    with _lock:
        rows = get_conn().execute(
            f"SELECT * FROM sumber_masalah WHERE sumber_id = ? ORDER BY {urut}, sheet, platform, id",
            (sumber_id,)).fetchall()
    return [dict(r) for r in rows]


def blok_daftar(sumber_id):
    """Blok + toko acuannya (untuk panel toko di tab Sumber Data)."""
    with _lock:
        c = get_conn()
        blok = [dict(r) for r in c.execute(
            "SELECT * FROM sumber_blok WHERE sumber_id = ? ORDER BY sheet, platform DESC, blok_ke",
            (sumber_id,))]
        toko = [dict(r) for r in c.execute(
            "SELECT * FROM sumber_toko WHERE sumber_id = ? ORDER BY blok_id, urutan", (sumber_id,))]
    per_blok = {}
    for t in toko:
        per_blok.setdefault(t["blok_id"], []).append(t)
    for b in blok:
        b["peta_kolom"] = _json(b["peta_kolom"], {})
        b["toko"] = per_blok.get(b["id"], [])
    return blok


def baris(sumber_id, sheet="", platform="", hanya_masalah=False, cari="", batas=2000):
    """Baris template + slot kompetitornya, untuk tabel detail."""
    syarat, args = ["b.sumber_id = ?"], [sumber_id]
    if sheet:
        syarat.append("b.sheet = ?")
        args.append(sheet)
    if platform:
        syarat.append("b.platform = ?")
        args.append(platform)
    if hanya_masalah:
        syarat.append("(b.masalah <> '' OR EXISTS (SELECT 1 FROM sumber_slot s WHERE "
                      "s.baris_id = b.id AND (s.status_toko NOT IN ('ok', 'alias') "
                      "OR s.isi_jenis = 'teks')))")
    if cari:
        syarat.append("b.produk_rapi LIKE ?")
        args.append(f"%{cari}%")
    with _lock:
        c = get_conn()
        rows = [dict(r) for r in c.execute(
            f"SELECT b.*, k.blok_ke FROM sumber_baris b JOIN sumber_blok k ON k.id = b.blok_id "
            f"WHERE {' AND '.join(syarat)} ORDER BY b.sheet, b.platform DESC, b.baris LIMIT ?",
            args + [batas])]
        if rows:
            ids = [r["id"] for r in rows]
            slot = {}
            for i in range(0, len(ids), 900):
                bagian = ids[i:i + 900]
                for s in c.execute(
                        "SELECT s.*, t.nama_baku FROM sumber_slot s "
                        "LEFT JOIN sumber_toko t ON t.id = s.toko_id "
                        f"WHERE s.baris_id IN ({','.join('?' * len(bagian))}) "
                        "ORDER BY s.baris_id, s.urutan", bagian):
                    slot.setdefault(s["baris_id"], []).append(dict(s))
            for r in rows:
                r["slot"] = slot.get(r["id"], [])
    return rows


def baris_get(baris_id):
    with _lock:
        r = get_conn().execute("SELECT b.*, k.blok_ke FROM sumber_baris b JOIN sumber_blok k "
                               "ON k.id = b.blok_id WHERE b.id = ?", (baris_id,)).fetchone()
    return dict(r) if r else None


def stats():
    with _lock:
        c = get_conn()
        return {
            "sumber": c.execute("SELECT COUNT(*) FROM sumber").fetchone()[0],
            "master_toko": c.execute("SELECT COUNT(*) FROM master_toko").fetchone()[0],
            "keyword": c.execute("SELECT COUNT(*) FROM keyword_produk").fetchone()[0],
        }


def master_get(master_id):
    with _lock:
        r = get_conn().execute("SELECT * FROM master_toko WHERE id = ?", (master_id,)).fetchone()
    return _master_dict(r) if r else None


# ─── Keyword & konfirmasi ─────────────────────────────────────────────────────

_KOLOM_JSON_KW = ("kata_wajib", "kata_terlarang", "kode_pabrik")


def _kw_dict(r, jawaban=None):
    d = dict(r)
    for k in _KOLOM_JSON_KW:
        d[k] = _json(d.get(k), [])
    d["status"] = status_keyword(d, jawaban)
    return d


def status_keyword(kw, jawaban=None):
    """
    Status berlaku: 'Perlu jawaban' di berkas berubah jadi 'Siap' setelah
    pertanyaan konfirmasinya dijawab (di berkas atau di aplikasi).
    """
    st = kw.get("status_berkas") or "Siap"
    if "PERLU" not in st.upper():
        return "Siap"
    kode = kw.get("konfirmasi") or ""
    if kode and jawaban is not None and (jawaban.get(kode) or "").strip():
        return "Siap"
    return "Perlu jawaban"


def jawaban_konfirmasi():
    with _lock:
        return {r["kode"]: r["jawaban"] or "" for r in
                get_conn().execute("SELECT kode, jawaban FROM konfirmasi")}


def keyword_impor(daftar_kw, daftar_konfirmasi):
    """
    Upsert keyword per (sheet, kunci_produk) — baris berkas menimpa hasil
    Prompt A. Jawaban konfirmasi di berkas menimpa; sel jawaban kosong di
    berkas TIDAK menghapus jawaban yang sudah diisi di aplikasi.
    Return dict jumlah.
    """
    n = {"kw_baru": 0, "kw_diperbarui": 0, "konfirmasi": 0, "dijawab_berkas": 0}
    sekarang = _now()
    with _lock:
        c = get_conn()
        try:
            for k in daftar_kw or []:
                nilai = (k["nama"], k["merek"], k["kategori"], k["kapasitas"], k["kw1"], k["kw2"],
                         k["kw3"], k["kw_keluarga"],
                         json.dumps(k["kata_wajib"], ensure_ascii=False),
                         json.dumps(k["kata_terlarang"], ensure_ascii=False),
                         json.dumps(k["kode_pabrik"], ensure_ascii=False),
                         k["konfirmasi"], k["status_berkas"], k["catatan"], sekarang)
                lama = c.execute("SELECT id FROM keyword_produk WHERE sheet = ? AND kunci_produk = ?",
                                 (k["sheet"], k["kunci_produk"])).fetchone()
                if lama:
                    c.execute("UPDATE keyword_produk SET nama=?, merek=?, kategori=?, kapasitas=?, "
                              "kw1=?, kw2=?, kw3=?, kw_keluarga=?, kata_wajib=?, kata_terlarang=?, "
                              "kode_pabrik=?, konfirmasi=?, status_berkas=?, catatan=?, diubah=?, "
                              "asal='berkas' WHERE id=?", nilai + (lama["id"],))
                    n["kw_diperbarui"] += 1
                else:
                    c.execute("INSERT INTO keyword_produk (nama, merek, kategori, kapasitas, kw1, kw2, "
                              "kw3, kw_keluarga, kata_wajib, kata_terlarang, kode_pabrik, konfirmasi, "
                              "status_berkas, catatan, diubah, sheet, kunci_produk, asal) "
                              "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'berkas')",
                              nilai + (k["sheet"], k["kunci_produk"]))
                    n["kw_baru"] += 1
            for q in daftar_konfirmasi or []:
                lama = c.execute("SELECT jawaban FROM konfirmasi WHERE kode = ?",
                                 (q["kode"],)).fetchone()
                jawab_berkas = (q.get("jawaban") or "").strip()
                if lama is None:
                    c.execute("INSERT INTO konfirmasi (kode, barang, pertanyaan, jawaban, saran, "
                              "alasan, jumlah, dijawab_oleh, dijawab_pada) VALUES (?,?,?,?,?,?,?,?,?)",
                              (q["kode"], q["barang"], q["pertanyaan"], jawab_berkas, q["saran"],
                               q["alasan"], q["jumlah"], "berkas" if jawab_berkas else "",
                               sekarang if jawab_berkas else None))
                else:
                    c.execute("UPDATE konfirmasi SET barang=?, pertanyaan=?, saran=?, alasan=?, "
                              "jumlah=? WHERE kode=?",
                              (q["barang"], q["pertanyaan"], q["saran"], q["alasan"], q["jumlah"],
                               q["kode"]))
                    if jawab_berkas:
                        c.execute("UPDATE konfirmasi SET jawaban=?, dijawab_oleh='berkas', "
                                  "dijawab_pada=? WHERE kode=?", (jawab_berkas, sekarang, q["kode"]))
                n["konfirmasi"] += 1
                n["dijawab_berkas"] += bool(jawab_berkas)
            c.commit()
        except Exception:
            c.rollback()
            raise
    return n


def keyword_tambah_prompt_a(sheet, kunci_produk, nama, d):
    """Keyword dari Prompt A untuk barang yang BELUM ada di berkas. Baris berkas tidak ditimpa."""
    with _lock:
        c = get_conn()
        ada = c.execute("SELECT asal FROM keyword_produk WHERE sheet=? AND kunci_produk=?",
                        (sheet, kunci_produk)).fetchone()
        if ada and ada["asal"] != "prompt_a":
            return False
        kunci = d.get("kata_kunci_cari") or []
        nilai = (nama, d.get("merek") or "", d.get("kategori") or "",
                 f"{d['kapasitas_gb']}GB" if d.get("kapasitas_gb") else "",
                 kunci[0] if len(kunci) > 0 else "", kunci[1] if len(kunci) > 1 else "",
                 kunci[2] if len(kunci) > 2 else "", d.get("keyword_keluarga") or "",
                 json.dumps(d.get("kata_wajib") or [], ensure_ascii=False),
                 json.dumps(d.get("kata_terlarang") or [], ensure_ascii=False),
                 "Perlu jawaban" if d.get("perlu_konfirmasi") else "Siap",
                 d.get("catatan") or "", _now())
        if ada:
            c.execute("UPDATE keyword_produk SET nama=?, merek=?, kategori=?, kapasitas=?, kw1=?, "
                      "kw2=?, kw3=?, kw_keluarga=?, kata_wajib=?, kata_terlarang=?, status_berkas=?, "
                      "catatan=?, diubah=? WHERE sheet=? AND kunci_produk=?",
                      nilai + (sheet, kunci_produk))
        else:
            c.execute("INSERT INTO keyword_produk (nama, merek, kategori, kapasitas, kw1, kw2, kw3, "
                      "kw_keluarga, kata_wajib, kata_terlarang, status_berkas, catatan, diubah, "
                      "sheet, kunci_produk, asal) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'prompt_a')",
                      nilai + (sheet, kunci_produk))
        c.commit()
    return True


def keyword_peta(sheet=None):
    """{(sheet, kunci_produk): keyword dict dengan status berlaku}."""
    jawab = jawaban_konfirmasi()
    with _lock:
        if sheet:
            rows = get_conn().execute("SELECT * FROM keyword_produk WHERE sheet = ?", (sheet,))
        else:
            rows = get_conn().execute("SELECT * FROM keyword_produk")
        rows = rows.fetchall()
    return {(r["sheet"], r["kunci_produk"]): _kw_dict(r, jawab) for r in rows}


def keyword_ringkas():
    peta = keyword_peta()
    hasil = {"total": len(peta), "siap": 0, "perlu": 0, "prompt_a": 0}
    for k in peta.values():
        hasil["siap" if k["status"] == "Siap" else "perlu"] += 1
        hasil["prompt_a"] += k["asal"] == "prompt_a"
    return hasil


def konfirmasi_daftar():
    jawab = jawaban_konfirmasi()
    with _lock:
        c = get_conn()
        rows = [dict(r) for r in c.execute("SELECT * FROM konfirmasi ORDER BY kode")]
        hitung = {}
        for r in c.execute("SELECT konfirmasi, status_berkas FROM keyword_produk "
                           "WHERE konfirmasi <> ''"):
            hitung[r["konfirmasi"]] = hitung.get(r["konfirmasi"], 0) + 1
    for r in rows:
        r["n_keyword"] = hitung.get(r["kode"], 0)
        r["terjawab"] = bool((jawab.get(r["kode"]) or "").strip())
    return rows


def konfirmasi_jawab(kode, jawaban):
    with _lock:
        c = get_conn()
        n = c.execute("UPDATE konfirmasi SET jawaban=?, dijawab_oleh=?, dijawab_pada=? WHERE kode=?",
                      (" ".join(str(jawaban or "").split()),
                       "aplikasi" if str(jawaban or "").strip() else "",
                       _now() if str(jawaban or "").strip() else None, kode)).rowcount
        c.commit()
    return n


# ─── Prompt A ─────────────────────────────────────────────────────────────────

def spesifikasi_simpan(sheet, kunci_produk, teks_asli, hasil, versi, model, valid, catatan,
                       log_ai_id):
    with _lock:
        c = get_conn()
        c.execute("INSERT OR REPLACE INTO produk_spesifikasi (sheet, kunci_produk, teks_asli, hasil, "
                  "versi_prompt, model, valid, catatan_validasi, log_ai_id, dibuat) "
                  "VALUES (?,?,?,?,?,?,?,?,?,?)",
                  (sheet, kunci_produk, teks_asli, json.dumps(hasil, ensure_ascii=False), versi,
                   model, int(bool(valid)), catatan, log_ai_id, _now()))
        c.commit()


def spesifikasi_peta(sheet, versi):
    with _lock:
        rows = get_conn().execute("SELECT * FROM produk_spesifikasi WHERE sheet = ? AND "
                                  "versi_prompt = ?", (sheet, versi)).fetchall()
    hasil = {}
    for r in rows:
        d = dict(r)
        d["hasil"] = _json(d["hasil"], {})
        hasil[d["kunci_produk"]] = d
    return hasil


# ─── Pasangan barang ↔ listing ───────────────────────────────────────────────

def pasangan_daftar(sheet, kunci_produk, master_id):
    with _lock:
        return [dict(r) for r in get_conn().execute(
            "SELECT * FROM pasangan_produk WHERE sheet=? AND kunci_produk=? AND master_id=?",
            (sheet, kunci_produk, master_id))]


def pasangan_simpan(p):
    """
    Upsert pasangan. Keputusan MANUSIA tidak ditimpa sumber lain. Return id.
    """
    sekarang = _now()
    with _lock:
        c = get_conn()
        lama = c.execute("SELECT id, sumber FROM pasangan_produk WHERE sheet=? AND kunci_produk=? "
                         "AND master_id=? AND listing_id=? AND varian_id=?",
                         (p["sheet"], p["kunci_produk"], p["master_id"], p["listing_id"],
                          p.get("varian_id") or "")).fetchone()
        if lama and lama["sumber"] == "MANUSIA" and p["sumber"] != "MANUSIA":
            return lama["id"]
        if lama:
            c.execute("UPDATE pasangan_produk SET produk=?, platform=?, url=?, judul_saat_sah=?, "
                      "varian_saat_sah=?, status=?, sumber=?, langkah=?, alasan=?, diubah=? "
                      "WHERE id=?",
                      (p["produk"], p["platform"], p["url"], p["judul"], p.get("varian") or "",
                       p["status"], p["sumber"], p["langkah"], p.get("alasan") or "", sekarang,
                       lama["id"]))
            pid = lama["id"]
        else:
            pid = c.execute(
                "INSERT INTO pasangan_produk (sheet, kunci_produk, produk, platform, master_id, "
                "listing_id, varian_id, url, judul_saat_sah, varian_saat_sah, status, sumber, "
                "langkah, alasan, dibuat, diubah) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (p["sheet"], p["kunci_produk"], p["produk"], p["platform"], p["master_id"],
                 p["listing_id"], p.get("varian_id") or "", p["url"], p["judul"],
                 p.get("varian") or "", p["status"], p["sumber"], p["langkah"],
                 p.get("alasan") or "", sekarang, sekarang)).lastrowid
        c.commit()
    return pid


# ─── Cache pencarian & detail listing ─────────────────────────────────────────

def kandidat_cache_ambil(master_id, jenis, kata_kunci, umur_jam):
    if umur_jam <= 0:
        return None
    with _lock:
        r = get_conn().execute("SELECT * FROM kandidat_cache WHERE master_id=? AND jenis=? AND "
                               "kata_kunci=?", (master_id, jenis, kata_kunci.lower())).fetchone()
    if not r:
        return None
    try:
        umur = (datetime.now() - datetime.fromisoformat(r["diambil_pada"])).total_seconds() / 3600
    except (TypeError, ValueError):
        return None
    if umur > umur_jam:
        return None
    return {"hasil": _json(r["hasil"], []), "sumber": r["sumber"], "diambil_pada": r["diambil_pada"]}


def kandidat_cache_simpan(master_id, jenis, kata_kunci, hasil, sumber):
    with _lock:
        c = get_conn()
        c.execute("INSERT OR REPLACE INTO kandidat_cache (master_id, jenis, kata_kunci, hasil, n, "
                  "sumber, diambil_pada) VALUES (?,?,?,?,?,?,?)",
                  (master_id, jenis, kata_kunci.lower(), json.dumps(hasil, ensure_ascii=False),
                   len(hasil), sumber, _now()))
        c.commit()


def detail_ambil(platform, listing_id, hari_ini_saja=True):
    with _lock:
        r = get_conn().execute("SELECT * FROM listing_detail WHERE platform=? AND listing_id=?",
                               (platform, str(listing_id))).fetchone()
    if not r or r["galat"]:
        return None
    if hari_ini_saja and not str(r["diambil_pada"] or "").startswith(tanggal_hari_ini()):
        return None
    d = _json(r["data"], {})
    d["_diambil_pada"] = r["diambil_pada"]
    return d


def detail_simpan(platform, listing_id, url, judul, data, galat=""):
    with _lock:
        c = get_conn()
        c.execute("INSERT OR REPLACE INTO listing_detail (platform, listing_id, url, judul, data, "
                  "galat, diambil_pada) VALUES (?,?,?,?,?,?,?)",
                  (platform, str(listing_id), url, judul, json.dumps(data, ensure_ascii=False),
                   galat, _now()))
        c.commit()


# ─── Riwayat harga ────────────────────────────────────────────────────────────

def tanggal_hari_ini():
    """Tanggal Asia/Jakarta (server berjalan di mesin lokal WIB)."""
    return datetime.now().strftime("%Y-%m-%d")


_KOLOM_RIWAYAT = ("pasangan_id", "status", "harga_dasar", "harga_tampil", "harga_coret",
                  "nilai_kupon", "stok", "flash_sale", "langkah", "listing_id", "varian_id",
                  "url", "judul", "varian", "bukti", "catatan", "proses_id")


def riwayat_simpan(r):
    """Upsert satu baris per (sheet, barang, toko, tanggal). Return id."""
    tanggal = r.get("tanggal") or tanggal_hari_ini()
    nilai = {k: r.get(k) for k in _KOLOM_RIWAYAT}
    nilai["bukti"] = json.dumps(r.get("bukti") or {}, ensure_ascii=False)
    nilai["flash_sale"] = int(bool(r.get("flash_sale")))
    with _lock:
        c = get_conn()
        lama = c.execute("SELECT id FROM riwayat_harga WHERE sheet=? AND kunci_produk=? AND "
                         "master_id=? AND tanggal=?",
                         (r["sheet"], r["kunci_produk"], r["master_id"], tanggal)).fetchone()
        if lama:
            sets = ", ".join(f"{k} = ?" for k in _KOLOM_RIWAYAT)
            c.execute(f"UPDATE riwayat_harga SET {sets}, produk = ?, platform = ?, waktu_ambil = ? "
                      f"WHERE id = ?",
                      [nilai[k] for k in _KOLOM_RIWAYAT] + [r.get("produk"), r.get("platform"),
                                                            _now(), lama["id"]])
            rid = lama["id"]
        else:
            kolom = ("tanggal", "sheet", "kunci_produk", "produk", "platform", "master_id") \
                + _KOLOM_RIWAYAT + ("waktu_ambil",)
            rid = c.execute(
                f"INSERT INTO riwayat_harga ({', '.join(kolom)}) VALUES "
                f"({', '.join('?' * len(kolom))})",
                [tanggal, r["sheet"], r["kunci_produk"], r.get("produk"), r.get("platform"),
                 r["master_id"]] + [nilai[k] for k in _KOLOM_RIWAYAT] + [_now()]).lastrowid
        c.commit()
    return rid


def harga_sah_terakhir(sheet, kunci_produk, master_id, sebelum_tanggal):
    """Harga dasar SAH terakhir SEBELUM tanggal itu (penjaga perubahan >15%)."""
    with _lock:
        r = get_conn().execute(
            "SELECT harga_dasar, tanggal FROM riwayat_harga WHERE sheet=? AND kunci_produk=? AND "
            "master_id=? AND tanggal < ? AND status='SAH' AND harga_dasar > 0 "
            "ORDER BY tanggal DESC LIMIT 1",
            (sheet, kunci_produk, master_id, sebelum_tanggal)).fetchone()
    return dict(r) if r else None


# ─── Proses ───────────────────────────────────────────────────────────────────

def proses_baru(sumber_id, pilihan, job_id):
    with _lock:
        c = get_conn()
        pid = c.execute("INSERT INTO proses (sumber_id, pilihan, status, job_id, dibuat) "
                        "VALUES (?,?,?,?,?)",
                        (sumber_id, json.dumps(pilihan, ensure_ascii=False), "berjalan", job_id,
                         _now())).lastrowid
        c.commit()
    return pid


def _proses_dict(r):
    d = dict(r)
    d["pilihan"] = _json(d.get("pilihan"), {})
    d["toko_selesai"] = _json(d.get("toko_selesai"), [])
    d["ringkasan"] = _json(d.get("ringkasan"), {})
    return d


def proses_get(proses_id):
    with _lock:
        r = get_conn().execute("SELECT * FROM proses WHERE id = ?", (proses_id,)).fetchone()
    return _proses_dict(r) if r else None


def proses_daftar(batas=30):
    with _lock:
        rows = get_conn().execute("SELECT * FROM proses ORDER BY id DESC LIMIT ?",
                                  (batas,)).fetchall()
    return [_proses_dict(r) for r in rows]


def proses_ubah(proses_id, **kolom):
    if not kolom:
        return
    for k in ("pilihan", "toko_selesai", "ringkasan"):
        if k in kolom and not isinstance(kolom[k], str):
            kolom[k] = json.dumps(kolom[k], ensure_ascii=False)
    sets = ", ".join(f"{k} = ?" for k in kolom)
    with _lock:
        c = get_conn()
        c.execute(f"UPDATE proses SET {sets} WHERE id = ?", list(kolom.values()) + [proses_id])
        c.commit()


def proses_tandai_terputus():
    """Saat server mulai: proses 'berjalan' pasti terputus (job ada di memori)."""
    with _lock:
        c = get_conn()
        c.execute("UPDATE proses SET status='terputus' WHERE status='berjalan'")
        c.commit()


_KOLOM_HASIL = ("sumber_id", "baris_id", "sheet", "baris", "platform", "kunci_produk", "produk",
                "master_id", "toko", "peran", "sel_tujuan", "isi_lama", "jenis_lama", "status",
                "harga_dasar", "riwayat_id", "langkah", "tindakan", "catatan")


def hasil_simpan(proses_id, daftar):
    """Upsert hasil per sel (dipanggil per toko — proses bisa dilanjutkan)."""
    kolom = ("proses_id",) + _KOLOM_HASIL
    with _lock:
        c = get_conn()
        for h in daftar:
            c.execute(f"INSERT OR REPLACE INTO hasil_proses ({', '.join(kolom)}) VALUES "
                      f"({', '.join('?' * len(kolom))})",
                      [proses_id] + [h.get(k) for k in _KOLOM_HASIL])
        c.commit()


def hasil_daftar(proses_id):
    with _lock:
        rows = get_conn().execute(
            "SELECT h.*, r.harga_tampil, r.harga_coret, r.nilai_kupon, r.stok, r.flash_sale, "
            "r.url, r.judul, r.varian, r.bukti, r.waktu_ambil "
            "FROM hasil_proses h LEFT JOIN riwayat_harga r ON r.id = h.riwayat_id "
            "WHERE h.proses_id = ? ORDER BY h.sheet, h.platform DESC, h.baris, h.peran DESC, h.toko",
            (proses_id,)).fetchall()
    keluar = []
    for r in rows:
        d = dict(r)
        d["bukti"] = _json(d.get("bukti"), {})
        keluar.append(d)
    return keluar


# ─── Log AI & anggaran ────────────────────────────────────────────────────────

def log_ai_cari(hash_input):
    """Balasan sah terakhir untuk input yang persis sama (tidak dikirim dua kali)."""
    with _lock:
        r = get_conn().execute("SELECT id, output FROM log_ai WHERE hash_input=? AND status='ok' "
                               "ORDER BY id DESC LIMIT 1", (hash_input,)).fetchone()
    return dict(r) if r else None


def log_ai_simpan(d):
    kolom = ("waktu", "tanggal", "jenis", "versi_prompt", "model", "hash_input", "input", "output",
             "token_masuk", "token_keluar", "token_reasoning", "token_cache", "biaya", "status",
             "galat", "proses_id")
    d = dict(d, waktu=_now(), tanggal=tanggal_hari_ini())
    with _lock:
        c = get_conn()
        lid = c.execute(f"INSERT INTO log_ai ({', '.join(kolom)}) VALUES "
                        f"({', '.join('?' * len(kolom))})", [d.get(k) for k in kolom]).lastrowid
        c.commit()
    return lid


def biaya_ai(tanggal=None, bulan=None, proses_id=None):
    syarat, args = ["status <> 'cache'"], []
    if tanggal:
        syarat.append("tanggal = ?")
        args.append(tanggal)
    if bulan:
        syarat.append("substr(tanggal, 1, 7) = ?")
        args.append(bulan)
    if proses_id:
        syarat.append("proses_id = ?")
        args.append(proses_id)
    with _lock:
        r = get_conn().execute(
            f"SELECT COALESCE(SUM(biaya), 0) AS biaya, COUNT(*) AS n, "
            f"COALESCE(SUM(token_masuk), 0) AS masuk, COALESCE(SUM(token_keluar), 0) AS keluar "
            f"FROM log_ai WHERE {' AND '.join(syarat)}", args).fetchone()
    return dict(r)


# ─── Fase 3: set uji & label manusia ──────────────────────────────────────────

_KOLOM_PASANGAN_UJI = ("sheet", "kunci_produk", "produk", "platform", "master_id", "toko",
                       "listing_id", "varian_id", "judul", "varian", "url", "harga", "stok",
                       "harga_tim", "jenis_sampel")


def set_uji_baru(nama, pilihan):
    with _lock:
        c = get_conn()
        sid = c.execute("INSERT INTO set_uji (nama, pilihan, status, dibuat) VALUES (?,?,?,?)",
                        (nama, json.dumps(pilihan, ensure_ascii=False), "mengumpulkan", _now())).lastrowid
        c.commit()
    return sid


def set_uji_ubah(set_id, **kolom):
    if "pilihan" in kolom and not isinstance(kolom["pilihan"], str):
        kolom["pilihan"] = json.dumps(kolom["pilihan"], ensure_ascii=False)
    sets = ", ".join(f"{k} = ?" for k in kolom)
    with _lock:
        c = get_conn()
        c.execute(f"UPDATE set_uji SET {sets} WHERE id = ?", list(kolom.values()) + [set_id])
        c.commit()


def set_uji_tambah(set_id, daftar):
    """Tambah pasangan (duplikat diabaikan). Return jumlah yang masuk."""
    n = 0
    with _lock:
        c = get_conn()
        for d in daftar:
            n += c.execute(
                f"INSERT OR IGNORE INTO set_uji_pasangan (set_id, {', '.join(_KOLOM_PASANGAN_UJI)}, dibuat) "
                f"VALUES (?, {', '.join('?' * len(_KOLOM_PASANGAN_UJI))}, ?)",
                [set_id] + [d.get(k) if k != "varian_id" else (d.get(k) or "") for k in _KOLOM_PASANGAN_UJI]
                + [_now()]).rowcount
        c.commit()
    return n


def set_uji_acak_urutan(set_id, seed=7):
    import random
    with _lock:
        c = get_conn()
        ids = [r["id"] for r in c.execute("SELECT id FROM set_uji_pasangan WHERE set_id=? ORDER BY id",
                                          (set_id,))]
        random.Random(seed).shuffle(ids)
        for i, pid in enumerate(ids, start=1):
            c.execute("UPDATE set_uji_pasangan SET urutan=? WHERE id=?", (i, pid))
        c.commit()


def set_uji_daftar():
    with _lock:
        rows = [dict(r) for r in get_conn().execute(
            "SELECT s.*, (SELECT COUNT(*) FROM set_uji_pasangan p WHERE p.set_id = s.id) AS n "
            "FROM set_uji s ORDER BY s.id DESC")]
    for r in rows:
        r["pilihan"] = _json(r["pilihan"], {})
        r.update(set_uji_hitung_label(r["id"]))
    return rows


def set_uji_get(set_id):
    with _lock:
        r = get_conn().execute("SELECT * FROM set_uji WHERE id=?", (set_id,)).fetchone()
    if not r:
        return None
    d = dict(r)
    d["pilihan"] = _json(d["pilihan"], {})
    return d


def _label_terakhir_sql():
    # Label MANUSIA terakhir per pasangan uji (koreksi = baris baru).
    return ("SELECT l.* FROM label_review l JOIN (SELECT set_pasangan_id, MAX(id) AS mid FROM label_review "
            "WHERE sumber='MANUSIA' AND set_pasangan_id IS NOT NULL GROUP BY set_pasangan_id) m "
            "ON m.mid = l.id")


def set_uji_pasangan(set_id, dengan_sampel=False):
    """Pasangan + label manusia terakhirnya. `jenis_sampel` hanya untuk penilai/laporan."""
    with _lock:
        rows = [dict(r) for r in get_conn().execute(
            f"SELECT p.*, l.jawaban_manusia, l.alasan AS alasan_label, l.peninjau, l.waktu AS waktu_label "
            f"FROM set_uji_pasangan p LEFT JOIN ({_label_terakhir_sql()}) l ON l.set_pasangan_id = p.id "
            f"WHERE p.set_id = ? ORDER BY p.urutan, p.id", (set_id,))]
    if not dengan_sampel:
        for r in rows:
            r.pop("jenis_sampel", None)
    return rows


def set_uji_hitung_label(set_id):
    with _lock:
        rows = get_conn().execute(
            f"SELECT l.jawaban_manusia AS j, COUNT(*) AS n FROM set_uji_pasangan p JOIN "
            f"({_label_terakhir_sql()}) l ON l.set_pasangan_id = p.id WHERE p.set_id=? GROUP BY j",
            (set_id,)).fetchall()
    h = {r["j"]: r["n"] for r in rows}
    return {"label_sama": h.get("SAMA", 0), "label_beda": h.get("BEDA", 0),
            "label_lewati": h.get("LEWATI", 0)}


def label_simpan(set_pasangan_id, jawaban, peninjau="", alasan=""):
    if jawaban not in ("SAMA", "BEDA", "LEWATI"):
        raise ValueError("jawaban harus SAMA, BEDA, atau LEWATI")
    with _lock:
        c = get_conn()
        p = c.execute("SELECT * FROM set_uji_pasangan WHERE id=?", (set_pasangan_id,)).fetchone()
        if not p:
            return None
        lid = c.execute(
            "INSERT INTO label_review (set_pasangan_id, sheet, kunci_produk, produk, platform, master_id, "
            "listing_id, varian_id, judul, varian, jawaban_manusia, alasan, peninjau, sumber, waktu) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,'MANUSIA',?)",
            (p["id"], p["sheet"], p["kunci_produk"], p["produk"], p["platform"], p["master_id"],
             p["listing_id"], p["varian_id"], p["judul"], p["varian"], jawaban,
             str(alasan or "")[:300], str(peninjau or "")[:60], _now())).lastrowid
        c.commit()
    return lid


def evaluasi_baru(set_id, model, versi, pakai_ai):
    with _lock:
        c = get_conn()
        eid = c.execute("INSERT INTO evaluasi_uji (set_id, model, versi, pakai_ai, status, dibuat) "
                        "VALUES (?,?,?,?,?,?)", (set_id, model, versi, int(bool(pakai_ai)), "berjalan",
                                                 _now())).lastrowid
        c.commit()
    return eid


def evaluasi_selesai(eid, status, ringkasan, detail):
    with _lock:
        c = get_conn()
        c.execute("UPDATE evaluasi_uji SET status=?, ringkasan=?, detail=?, selesai=? WHERE id=?",
                  (status, json.dumps(ringkasan, ensure_ascii=False),
                   json.dumps(detail, ensure_ascii=False), _now(), eid))
        c.commit()


def evaluasi_daftar(set_id=None):
    with _lock:
        q = "SELECT id, set_id, model, versi, pakai_ai, status, ringkasan, dibuat, selesai FROM evaluasi_uji"
        rows = get_conn().execute(q + (" WHERE set_id=?" if set_id else "") + " ORDER BY id DESC",
                                  (set_id,) if set_id else ()).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["ringkasan"] = _json(d["ringkasan"], {})
        out.append(d)
    return out


def evaluasi_get(eid):
    with _lock:
        r = get_conn().execute("SELECT * FROM evaluasi_uji WHERE id=?", (eid,)).fetchone()
    if not r:
        return None
    d = dict(r)
    d["ringkasan"] = _json(d["ringkasan"], {})
    d["detail"] = _json(d["detail"], [])
    return d


def log_ai_get(log_id):
    with _lock:
        r = get_conn().execute("SELECT id, biaya, token_masuk, token_keluar, status FROM log_ai WHERE id=?",
                               (log_id,)).fetchone()
    return dict(r) if r else None


# ─── Log scraping ─────────────────────────────────────────────────────────────

def scraping_catat(proses_id=None, set_id=None, master_id=None, toko="", jenis="", kata="",
                   sumber="", n=0, baru=0, galat="", tingkat="ok"):
    with _lock:
        c = get_conn()
        c.execute("INSERT INTO log_scraping (proses_id, set_id, waktu, master_id, toko, jenis, kata, "
                  "sumber, n, baru, galat, tingkat) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                  (proses_id, set_id, _now(), master_id, toko, jenis, str(kata or "")[:200],
                   str(sumber or "")[:60], int(n or 0), int(baru or 0), str(galat or "")[:500], tingkat))
        c.commit()


def scraping_ringkas(proses_id=None, set_id=None):
    """Per toko: status akhir, jumlah pencarian, tanpa hasil, galat, + daftar baris."""
    if proses_id is None and set_id is None:
        return {"ada_log": False, "toko": [], "total": {}}
    kolom, nilai = ("proses_id", proses_id) if proses_id is not None else ("set_id", set_id)
    with _lock:
        rows = [dict(r) for r in get_conn().execute(
            f"SELECT * FROM log_scraping WHERE {kolom}=? ORDER BY id", (nilai,))]
    per = OrderedDict()
    for r in rows:
        k = (r["master_id"], r["toko"])
        d = per.setdefault(k, {"master_id": r["master_id"], "toko": r["toko"], "status": "ok",
                               "pencarian": 0, "kosong": 0, "info": 0, "galat": 0,
                               "halaman_gagal": 0, "baris": []})
        d["baris"].append({x: r[x] for x in ("waktu", "jenis", "kata", "sumber", "n", "baru", "galat",
                                             "tingkat")})
        if r["jenis"] in ("cari", "etalase"):
            d["pencarian"] += 1
        if r["tingkat"] == "kosong":
            d["kosong"] += 1
        elif r["tingkat"] == "info":
            d["info"] += 1
        elif r["tingkat"] == "galat":
            d["galat"] += 1
            if r["jenis"] == "halaman":
                d["halaman_gagal"] += 1
        if r["jenis"] == "toko" and r["tingkat"] in ("blokir", "galat", "henti"):
            d["status"] = {"blokir": "diblokir", "galat": "gagal", "henti": "dihentikan"}[r["tingkat"]]
    toko = list(per.values())
    total = {"toko": len(toko), "toko_gagal": sum(t["status"] in ("diblokir", "gagal") for t in toko),
             "pencarian": sum(t["pencarian"] for t in toko), "kosong": sum(t["kosong"] for t in toko),
             "info": sum(t["info"] for t in toko), "galat": sum(t["galat"] for t in toko),
             "halaman_gagal": sum(t["halaman_gagal"] for t in toko)}
    return {"ada_log": bool(rows), "toko": toko, "total": total}


# ─── Opini AI set uji ─────────────────────────────────────────────────────────

def opini_simpan(daftar):
    with _lock:
        c = get_conn()
        for o in daftar:
            c.execute("INSERT OR REPLACE INTO opini_ai_uji (set_pasangan_id, putusan, kutipan_bukti, "
                      "perbedaan, model, versi, log_id, waktu) VALUES (?,?,?,?,?,?,?,?)",
                      (o["set_pasangan_id"], o["putusan"], str(o.get("kutipan_bukti") or "")[:500],
                       json.dumps(o.get("perbedaan") or [], ensure_ascii=False), o.get("model"),
                       o.get("versi"), o.get("log_id"), _now()))
        c.commit()


def opini_peta(set_id):
    """{set_pasangan_id: opini} untuk satu set."""
    with _lock:
        rows = get_conn().execute(
            "SELECT o.* FROM opini_ai_uji o JOIN set_uji_pasangan p ON p.id = o.set_pasangan_id "
            "WHERE p.set_id=?", (set_id,)).fetchall()
    out = {}
    for r in rows:
        d = dict(r)
        d["perbedaan"] = _json(d["perbedaan"], [])
        out[d["set_pasangan_id"]] = d
    return out


def label_riwayat(set_id):
    """Semua label MANUSIA per pasangan (urut waktu) — untuk melihat label yang diubah saat cek ulang."""
    with _lock:
        rows = get_conn().execute(
            "SELECT l.set_pasangan_id, l.jawaban_manusia, l.alasan, l.waktu FROM label_review l "
            "JOIN set_uji_pasangan p ON p.id = l.set_pasangan_id WHERE p.set_id=? AND l.sumber='MANUSIA' "
            "ORDER BY l.id", (set_id,)).fetchall()
    out = {}
    for r in rows:
        out.setdefault(r["set_pasangan_id"], []).append(dict(r))
    return out


def opini_get(set_pasangan_id):
    with _lock:
        r = get_conn().execute("SELECT * FROM opini_ai_uji WHERE set_pasangan_id=?",
                               (set_pasangan_id,)).fetchone()
    if not r:
        return None
    d = dict(r)
    d["perbedaan"] = _json(d["perbedaan"], [])
    return d


def label_riwayat_pasangan(set_pasangan_id):
    with _lock:
        rows = get_conn().execute("SELECT jawaban_manusia, alasan, waktu FROM label_review WHERE "
                                  "set_pasangan_id=? AND sumber='MANUSIA' ORDER BY id",
                                  (set_pasangan_id,)).fetchall()
    return [dict(r) for r in rows]
