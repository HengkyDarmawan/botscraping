"""
proposal_db.py — Database menu Proposal AI (data/proposal.db).

Terpisah dari nxtg.db: draf proposal berubah tiap pesan chat, sedangkan nxtg.db
menyimpan dokumen bernomor (penawaran, invoice, kuitansi). Identitas usaha,
katalog harga, dan buku pelanggan TIDAK disalin; dibaca dari `dokumen_db`
dengan menu "nxtg" supaya sumbernya satu.
"""
import json
import sqlite3
import threading
from datetime import date, datetime, timedelta
from pathlib import Path

import backup
import db
from scrapers import docx_inti as inti
from scrapers import proposal_ai as ai

DB_PATH = Path(__file__).resolve().parent / "data" / "proposal.db"
_lock = threading.RLock()
_conn = {}

STATUS = {"draf": "Draf", "siap": "Siap kirim", "terkirim": "Terkirim", "menang": "Disetujui klien",
          "kalah": "Tidak jadi", "arsip": "Diarsipkan"}
HARI_FOLLOW_UP = 3

PENGATURAN_BAWAAN = {
    "ai_model": ai.MODEL_BAWAAN,
    "profil": "",               # tentang kami; satu-satunya sumber klaim yang boleh dicetak
    "portofolio": "",           # satu per baris
    "pola_nomor": "{urut:03d}/PRO-NXTG/{romawi}/{tahun}",
}
KOSONG_BOLEH = frozenset(("profil", "portofolio"))

SKEMA = """
CREATE TABLE IF NOT EXISTS pengaturan (kunci TEXT PRIMARY KEY, nilai TEXT);
CREATE TABLE IF NOT EXISTS proposal (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    nomor         TEXT DEFAULT '',
    periode       TEXT DEFAULT '',
    urut          INTEGER DEFAULT 0,
    revisi        INTEGER DEFAULT 0,
    status        TEXT DEFAULT 'draf',
    sumber        TEXT DEFAULT '',        -- Instagram, WhatsApp, ...
    draf          TEXT DEFAULT '{}',
    pesan_klien   TEXT DEFAULT '',
    total         INTEGER DEFAULT 0,
    tanggal       TEXT DEFAULT '',        -- tanggal proposal terbit
    diperiksa     TEXT DEFAULT '',
    tanggal_kirim TEXT DEFAULT '',
    docx          TEXT DEFAULT '',
    pdf           TEXT DEFAULT '',
    basi          INTEGER DEFAULT 0,      -- draf berubah sesudah berkas dibuat
    dibuat        TEXT,
    diubah        TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_prop_urut ON proposal(periode, urut) WHERE urut > 0;
CREATE TABLE IF NOT EXISTS pesan (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    proposal_id INTEGER NOT NULL,
    dari        TEXT NOT NULL,            -- klien | tim | ai
    teks        TEXT NOT NULL,
    model       TEXT DEFAULT '',
    biaya       INTEGER,
    dibuat      TEXT
);
CREATE INDEX IF NOT EXISTS idx_pesan_prop ON pesan(proposal_id);
CREATE TABLE IF NOT EXISTS templat (kunci TEXT PRIMARY KEY, isi TEXT NOT NULL, diubah TEXT);
"""


def get_conn():
    with _lock:
        c = _conn.get(str(DB_PATH))
        if c is None:
            DB_PATH.parent.mkdir(parents=True, exist_ok=True)
            c = sqlite3.connect(str(DB_PATH), check_same_thread=False)
            c.row_factory = sqlite3.Row
            c.execute("PRAGMA journal_mode=WAL")
            c.executescript(SKEMA)
            c.commit()
            _conn[str(DB_PATH)] = c
        return c


def init():
    get_conn()
    backup.EKSTRA["proposal"] = DB_PATH


def _now():
    return datetime.now().isoformat(timespec="seconds")


def pengaturan():
    with _lock:
        return db.kv_ambil(get_conn(), PENGATURAN_BAWAAN, KOSONG_BOLEH)


def simpan_pengaturan(nilai):
    nilai = {k: str(v).strip() for k, v in (nilai or {}).items() if k in PENGATURAN_BAWAAN}
    if "pola_nomor" in nilai:
        contoh = inti.bentuk_nomor(nilai["pola_nomor"], 1, date.today())
        if "{urut" not in nilai["pola_nomor"] or not contoh.strip():
            raise ValueError("Pola nomor harus memuat {urut}.")
    with _lock:
        db.kv_simpan(get_conn(), PENGATURAN_BAWAAN, nilai)
    return pengaturan()


# ─── Template ─────────────────────────────────────────────────────────────────

def templat():
    """{kunci: isi} bawaan yang sudah ditimpa suntingan user."""
    with _lock:
        ubah = {r["kunci"]: json.loads(r["isi"]) for r in
                get_conn().execute("SELECT kunci, isi FROM templat")}
    return {k: {**v, **ubah.get(k, {}), "diubah": k in ubah} for k, v in ai.TEMPLAT.items()}


def simpan_templat(kunci, isi):
    if kunci not in ai.TEMPLAT:
        raise ValueError("Template tidak dikenal.")
    bersih = {k: str((isi or {}).get(k) or "").replace("\r", "").strip() for k in ai.KOLOM_TEMPLAT}
    if not bersih["nama"]:
        raise ValueError("Nama template belum diisi.")
    with _lock:
        conn = get_conn()
        conn.execute("INSERT INTO templat (kunci, isi, diubah) VALUES (?, ?, ?) ON CONFLICT(kunci) "
                     "DO UPDATE SET isi = excluded.isi, diubah = excluded.diubah",
                     (kunci, json.dumps(bersih, ensure_ascii=False), _now()))
        conn.commit()


def kembalikan_templat(kunci):
    with _lock:
        conn = get_conn()
        conn.execute("DELETE FROM templat WHERE kunci = ?", (kunci,))
        conn.commit()


# ─── Proposal & chat ──────────────────────────────────────────────────────────

def buat(sumber=""):
    with _lock:
        conn = get_conn()
        cur = conn.execute("INSERT INTO proposal (sumber, draf, dibuat, diubah) VALUES (?, ?, ?, ?)",
                           (str(sumber or "")[:40], json.dumps(ai.draf_kosong()), _now(), _now()))
        conn.commit()
        return cur.lastrowid


def _baca(r):
    d = dict(r)
    d["draf"] = {**ai.draf_kosong(), **json.loads(d["draf"] or "{}")}
    d["status_label"] = STATUS.get(d["status"], d["status"])
    d["follow_up"] = ""
    if d["status"] == "terkirim" and d["tanggal_kirim"]:
        d["follow_up"] = (date.fromisoformat(d["tanggal_kirim"])
                          + timedelta(days=HARI_FOLLOW_UP)).isoformat()
        d["telat"] = d["follow_up"] <= date.today().isoformat()
    return d


def get(pid):
    with _lock:
        r = get_conn().execute("SELECT * FROM proposal WHERE id = ?", (int(pid),)).fetchone()
    return _baca(r) if r else None


def daftar(status=""):
    sql, arg = "SELECT * FROM proposal WHERE status <> 'arsip'", []
    if status in STATUS:
        sql, arg = "SELECT * FROM proposal WHERE status = ?", [status]
    with _lock:
        return [_baca(r) for r in get_conn().execute(sql + " ORDER BY diubah DESC LIMIT 300", arg)]


KOLOM_UBAH = ("sumber", "pesan_klien", "total", "status", "tanggal_kirim", "docx", "pdf", "basi",
              "tanggal", "diperiksa")


def simpan(pid, draf=None, **kolom):
    isi = {k: v for k, v in kolom.items() if k in KOLOM_UBAH}
    if draf is not None:
        isi["draf"] = json.dumps(draf, ensure_ascii=False)
        isi.setdefault("basi", 1)
    isi["diubah"] = _now()
    with _lock:
        conn = get_conn()
        conn.execute(f"UPDATE proposal SET {', '.join(f'{k} = ?' for k in isi)} WHERE id = ?",
                     [*isi.values(), int(pid)])
        conn.commit()


def tambah_pesan(pid, dari, teks, model="", biaya=None):
    with _lock:
        conn = get_conn()
        conn.execute("INSERT INTO pesan (proposal_id, dari, teks, model, biaya, dibuat) "
                     "VALUES (?, ?, ?, ?, ?, ?)", (int(pid), dari, teks, model, biaya, _now()))
        conn.commit()


def pesan(pid):
    with _lock:
        return [dict(r) for r in get_conn().execute(
            "SELECT dari, teks, model, biaya, dibuat FROM pesan WHERE proposal_id = ? ORDER BY id",
            (int(pid),))]


def terbitkan_nomor(pid, tanggal):
    """
    Nomor untuk berkas yang akan dibuat. Draf yang belum terbit mendapat nomor
    baru; yang sudah dikirim ke klien mendapat akhiran -R supaya berkas yang
    dipegang klien tidak tertimpa; selain itu nomornya tetap.
    """
    with _lock:
        conn = get_conn()
        p = get(pid)
        if p["nomor"] and p["status"] in ("draf", "siap"):
            return p["nomor"]
        if p["nomor"]:
            rev = p["revisi"] + 1
            nomor = f"{p['nomor'].split('-R')[0]}-R{rev}"
            conn.execute("UPDATE proposal SET nomor = ?, revisi = ? WHERE id = ?",
                         (nomor, rev, int(pid)))
        else:
            per = tanggal.strftime("%Y-%m")
            urut = int(conn.execute("SELECT COALESCE(MAX(urut), 0) FROM proposal WHERE periode = ?",
                                    (per,)).fetchone()[0]) + 1
            nomor = inti.bentuk_nomor(pengaturan()["pola_nomor"], urut, tanggal)
            conn.execute("UPDATE proposal SET nomor = ?, periode = ?, urut = ? WHERE id = ?",
                         (nomor, per, urut, int(pid)))
        conn.commit()
        return nomor


def kembalikan_nomor(pid, lama):
    """Pembuatan berkas gagal: nomor kembali seperti sebelum `terbitkan_nomor`."""
    with _lock:
        conn = get_conn()
        conn.execute("UPDATE proposal SET nomor = ?, periode = ?, urut = ?, revisi = ? WHERE id = ?",
                     (lama["nomor"], lama["periode"], lama["urut"], lama["revisi"], int(pid)))
        conn.commit()
