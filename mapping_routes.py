"""
mapping_routes.py — Menu "Mapping Harga" (grup Distributor Komponen).

Mengisi template MAPPING_PRICE_KOMPETITOR.xlsx milik tim. Satu halaman dengan
tab Sumber Data, Jalankan, Review, Hasil Harian, Pengaturan
(spesifikasi/PROMPT_AI_PRICE_COMPARISON.md Bagian 1).

Fase 1: unggah template, baca semua barang & toko, tampilkan, unduh salinan
tanpa merusak format; impor MASTER TOKO sebagai sumber alias toko.
Fase 2: impor KEYWORD + KONFIRMASI, jalankan proses (job latar, jenis
"mapping"), hasil per sel + Excel hasil, Koneksi AI bersama, tarif & anggaran.

Seperti komponen_routes/dokumen_routes, modul ini TIDAK mengimpor `app`;
helper job disuntikkan lewat `pasang()` (dipakai mulai Fase 2).
Menu Price Comparison (/pricing) tidak disentuh.
"""
import hashlib
import os
import re
from datetime import datetime
from pathlib import Path

from flask import Blueprint, abort, jsonify, render_template, request, send_file

import db_mapping as dm
from mapping import excel_baca, excel_tulis
from mapping import keyword as KW
from mapping import konfigurasi as K

JENIS_JOB = "mapping"
# Job lain yang memakai browser ke marketplace yang sama — tidak dijalankan bersamaan.
JOB_BENTROK = {"pricing": "Price Comparison"}

bp = Blueprint("mapping", __name__)
_job = {"baru": None, "jalankan": None, "berjalan": None}

BASE_DIR = Path(__file__).resolve().parent
UKURAN_MAKS = 20 * 1024 * 1024          # template tim ±1 MB; 20 MB = batas wajar
TAB = ("sumber", "jalankan", "review", "hasil", "pengaturan")


def pasang(app, new_job, jalankan, berjalan):
    _job.update(baru=new_job, jalankan=jalankan, berjalan=berjalan)
    dm.init()
    app.register_blueprint(bp)


# ─── Bantu ────────────────────────────────────────────────────────────────────

def _galat(pesan, kode=400):
    return jsonify({"ok": False, "error": pesan}), kode


def _terima_xlsx(nama_field="berkas"):
    """
    Berkas unggahan → (bytes, nama_asli) atau (None, pesan galat).
    Hanya .xlsx (zip berawalan 'PK'); ukuran dibatasi.
    """
    f = request.files.get(nama_field)
    if not f or not f.filename:
        return None, "Pilih berkas Excel (.xlsx) dulu."
    nama = Path(f.filename).name
    if not nama.lower().endswith(".xlsx"):
        return None, f"'{nama}' bukan berkas .xlsx. Simpan/unduh template sebagai Excel (.xlsx)."
    data = f.read(UKURAN_MAKS + 1)
    if len(data) > UKURAN_MAKS:
        return None, f"Berkas lebih dari {UKURAN_MAKS // 1024 // 1024} MB."
    if not data.startswith(b"PK"):
        return None, f"'{nama}' bukan berkas Excel yang sah (isi bukan format .xlsx)."
    return (data, nama), ""


def _path_abs(nama_berkas):
    """Nama berkas di folder unggahan → path absolut; jalur keluar folder ditolak."""
    akar = dm.FOLDER_UNGGAH.resolve()
    p = (akar / nama_berkas).resolve()
    if akar not in p.parents:
        abort(404)
    return p


def _baca(path):
    """Baca template memakai master toko & alias jadwal yang tersimpan."""
    return excel_baca.baca_template(path, master=dm.master_daftar(),
                                    alias_jadwal=dm.alias_jadwal())


def _tanpa_ekstensi(nama):
    # Dirangkai sebagai teks: Path.with_suffix() memotong nama seperti "PT. X".
    return nama[:-5] if nama.lower().endswith(".xlsx") else nama


def _nama_aman(nama):
    return re.sub(r'[\\/:*?"<>|]+', "_", nama).strip(" .") or "template"


def _bandingkan_acuan(ringkasan):
    """Baris tabel ringkasan + angka acuan spesifikasi (hanya informasi)."""
    baris = []
    for sheet, s in ringkasan.items():
        acuan = K.ACUAN["baris_per_sisi"].get(sheet, {})
        for platform, p in sorted(s["platform"].items(), key=lambda x: x[0] != "tokopedia"):
            a = acuan.get(platform)
            baris.append({"sheet": sheet, "jenis": s["jenis"], "platform": platform, **p,
                          "acuan": a, "cocok": None if a is None else a == p["baris_lengkap"]})
    return baris


# ─── Halaman ──────────────────────────────────────────────────────────────────

@bp.route("/mapping")
def halaman():
    tab = request.args.get("tab", "sumber")
    if tab not in TAB:
        tab = "sumber"
    sumber_id = request.args.get("sumber", type=int)
    sumber = dm.sumber_get(sumber_id) if sumber_id else dm.sumber_aktif()
    if sumber_id and not sumber:
        abort(404)
    from mapping import ai as AI
    ctx = {"tab": tab, "sumber": sumber, "daftar_sumber": dm.sumber_daftar(),
           "master": dm.master_daftar(), "atur": dm.pengaturan(),
           "hari_ini": K.HARI[datetime.now().weekday()],
           "keyword": dm.keyword_ringkas(), "konfirmasi": dm.konfirmasi_daftar(),
           "koneksi": AI.status_koneksi(), "jam_sibuk": AI.jam_sibuk(),
           "biaya_hari_ini": dm.biaya_ai(tanggal=dm.tanggal_hari_ini()),
           "biaya_bulan_ini": dm.biaya_ai(bulan=dm.tanggal_hari_ini()[:7]),
           "daftar_proses": dm.proses_daftar(30), "job_aktif": _job_aktif(), "struktur": {},
           "mode": request.args.get("mode", ""), "daftar_set": dm.set_uji_daftar(),
           "daftar_evaluasi": dm.evaluasi_daftar()}
    if sumber:
        ringkas = sumber["ringkasan"]
        ctx.update(
            tabel_ringkasan=_bandingkan_acuan(ringkas),
            total_harga=excel_baca.total(ringkas, "harga"),
            total_banding=excel_baca.total(ringkas, "perbandingan"),
            acuan=K.ACUAN,
            masalah=dm.masalah(sumber["id"]),
            blok=dm.blok_daftar(sumber["id"]),
            sheets=list(ringkas.keys()),
        )
        struktur = {}
        for bl in ctx["blok"]:
            struktur.setdefault(bl["sheet"], []).append(
                {"blok_ke": bl["blok_ke"], "platform": bl["platform"], "jenis": bl["jenis"],
                 "toko": [x["nama_baku"] or x["nama_asli"] for x in bl["toko"]]})
        ctx["struktur"] = struktur
    return render_template("mapping.html", **ctx)


# ─── Sumber data ──────────────────────────────────────────────────────────────

@bp.route("/mapping/unggah", methods=["POST"])
def unggah():
    hasil, pesan = _terima_xlsx()
    if not hasil:
        return _galat(pesan)
    data, nama = hasil
    sha = hashlib.sha256(data).hexdigest()
    terakhir = dm.sumber_terakhir()
    if terakhir and terakhir["sha256"] == sha:
        dm.sumber_set_aktif(terakhir["id"])
        return jsonify({"ok": True, "sumber_id": terakhir["id"], "sama": True,
                        "pesan": "Isi berkas sama persis dengan unggahan terakhir — tidak dibuat "
                                 "versi baru."})
    dm.FOLDER_UNGGAH.mkdir(parents=True, exist_ok=True)
    nama_berkas = f"{datetime.now():%Y%m%d_%H%M%S}_{sha[:8]}.xlsx"
    path = dm.FOLDER_UNGGAH / nama_berkas
    path.write_bytes(data)
    try:
        h = _baca(path)
        sid = dm.sumber_simpan({"nama_asli": nama, "sha256": sha, "ukuran": len(data),
                                "path": nama_berkas}, h)
    except excel_baca.GalatBaca as e:
        path.unlink(missing_ok=True)
        return _galat(str(e))
    except Exception as e:
        path.unlink(missing_ok=True)
        return _galat(f"Gagal membaca template: {type(e).__name__}: {e}", 500)
    t = excel_baca.total(h["ringkasan"])
    return jsonify({"ok": True, "sumber_id": sid, "sama": False,
                    "pesan": f"Terbaca {len(h['sheets'])} sheet, {t.get('baris_lengkap', 0)} "
                             f"baris lengkap, {t.get('slot', 0)} slot harga.",
                    "sheet_gagal": h["sheet_gagal"]})


@bp.route("/mapping/sumber/<int:sumber_id>/data")
def data_baris(sumber_id):
    if not dm.sumber_get(sumber_id):
        return _galat("Sumber tidak ditemukan.", 404)
    rows = dm.baris(sumber_id, sheet=request.args.get("sheet", ""),
                    platform=request.args.get("platform", ""),
                    hanya_masalah=request.args.get("masalah") == "1",
                    cari=request.args.get("cari", "").strip())
    return jsonify({"ok": True, "baris": rows})


@bp.route("/mapping/sumber/<int:sumber_id>/unduh")
def unduh(sumber_id):
    s = dm.sumber_get(sumber_id)
    if not s:
        abort(404)
    asli = _path_abs(s["path"])
    if not asli.is_file():
        return _galat("Berkas unggahan tidak ditemukan di disk.", 404)
    nama = f"{_nama_aman(_tanpa_ekstensi(s['nama_asli'] or 'template'))}_salinan_" \
           f"{datetime.now():%Y%m%d_%H%M%S}.xlsx"
    try:
        tujuan = excel_tulis.tulis_salinan(asli, dm.FOLDER_KELUARAN / nama)
    except excel_tulis.GalatTulis as e:
        return _galat(str(e))
    return send_file(tujuan, as_attachment=True, download_name=nama)


@bp.route("/mapping/sumber/<int:sumber_id>/aktif", methods=["POST"])
def set_aktif(sumber_id):
    if not dm.sumber_get(sumber_id):
        return _galat("Sumber tidak ditemukan.", 404)
    dm.sumber_set_aktif(sumber_id)
    return jsonify({"ok": True})


@bp.route("/mapping/sumber/<int:sumber_id>/baca-ulang", methods=["POST"])
def baca_ulang(sumber_id):
    s = dm.sumber_get(sumber_id)
    if not s:
        return _galat("Sumber tidak ditemukan.", 404)
    try:
        h = _baca(_path_abs(s["path"]))
    except excel_baca.GalatBaca as e:
        return _galat(str(e))
    dm.sumber_baca_ulang(sumber_id, h)
    return jsonify({"ok": True})


@bp.route("/mapping/sumber/<int:sumber_id>/hapus", methods=["POST"])
def hapus(sumber_id):
    if not dm.sumber_get(sumber_id):
        return _galat("Sumber tidak ditemukan.", 404)
    rel = dm.sumber_hapus(sumber_id)
    if rel:
        p = _path_abs(rel)
        if p.is_file():
            os.remove(p)
    return jsonify({"ok": True})


# ─── Master toko & pengaturan ─────────────────────────────────────────────────

@bp.route("/mapping/master-toko", methods=["POST"])
def master_impor():
    """
    Impor KEYWORD_DAN_MASTER_TOKO.xlsx: sheet MASTER TOKO (alias toko), KEYWORD
    dan KONFIRMASI. Lalu baca ulang sumber aktif supaya alias baru berlaku.
    """
    hasil, pesan = _terima_xlsx()
    if not hasil:
        return _galat(pesan)
    data, _ = hasil
    dm.FOLDER_UNGGAH.mkdir(parents=True, exist_ok=True)
    tmp = dm.FOLDER_UNGGAH / f"_master_{datetime.now():%Y%m%d_%H%M%S}.xlsx"
    tmp.write_bytes(data)
    try:
        daftar = excel_baca.baca_master_toko(tmp)
        kw = KW.baca_berkas(tmp)
    except excel_baca.GalatBaca as e:
        return _galat(str(e))
    except Exception as e:
        return _galat(f"Gagal membaca berkas: {type(e).__name__}: {e}")
    finally:
        tmp.unlink(missing_ok=True)
    baru, diperbarui = dm.master_impor(daftar)
    pesan = f"MASTER TOKO: {baru} toko baru, {diperbarui} diperbarui."
    if kw["keyword"] is not None:
        r = dm.keyword_impor(kw["keyword"], kw["konfirmasi"])
        ring = dm.keyword_ringkas()
        pesan += (f" KEYWORD: {r['kw_baru']} baru, {r['kw_diperbarui']} diperbarui "
                  f"({ring['siap']} siap, {ring['perlu']} menunggu jawaban). "
                  f"KONFIRMASI: {len(kw['konfirmasi'])} pertanyaan.")
    else:
        pesan += " Sheet KEYWORD tidak ada di berkas ini — keyword lama tetap dipakai."
    dibaca_ulang = _baca_ulang_aktif()
    return jsonify({"ok": True, "baru": baru, "diperbarui": diperbarui,
                    "pesan": pesan + (" Sumber aktif dibaca ulang." if dibaca_ulang else "")})


def _baca_ulang_aktif():
    s = dm.sumber_aktif()
    if not s:
        return False
    try:
        dm.sumber_baca_ulang(s["id"], _baca(_path_abs(s["path"])))
        return True
    except excel_baca.GalatBaca:
        return False


@bp.route("/mapping/master-toko/alias", methods=["POST"])
def master_alias():
    d = request.get_json(silent=True) or {}
    try:
        mid = int(d.get("id"))
    except (TypeError, ValueError):
        return _galat("Toko tidak dikenal.")
    alias = [a for a in str(d.get("alias") or "").split("|")]
    if not dm.master_simpan_alias(mid, alias):
        return _galat("Toko tidak ditemukan.", 404)
    _baca_ulang_aktif()
    return jsonify({"ok": True})


def _validasi_pengaturan(d):
    """Form Pengaturan → (nilai bersih, pesan galat)."""
    bersih = {}
    for k, v in d.items():
        if k not in K.PENGATURAN_BAWAAN or k == "tulis_balik_sheets":
            continue
        v = str(v if v is not None else "").strip()
        if k in K.PENGATURAN_ANGKA:
            if v == "" and k in K.PENGATURAN_BOLEH_KOSONG:
                bersih[k] = ""
                continue
            try:
                x = float(v.replace(",", "."))
            except ValueError:
                return None, f"{k}: harus berupa angka."
            lo, hi = K.PENGATURAN_ANGKA[k]
            if not lo <= x <= hi:
                return None, f"{k}: harus di antara {lo:g} dan {hi:g}."
            bersih[k] = f"{x:g}" if not x.is_integer() else str(int(x))
        elif k == "tarif_mata_uang":
            if v not in ("IDR", "USD"):
                return None, "Mata uang tarif harus IDR atau USD."
            bersih[k] = v
        elif k == "hindari_jam_sibuk":
            bersih[k] = "1" if v in ("1", "true", "True", "on") else "0"
        else:
            bersih[k] = v
    if float(bersih.get("penjaga_rasio_min", 0) or 0) and float(bersih.get("penjaga_rasio_maks", 9) or 9) \
            and float(bersih.get("penjaga_rasio_min", 0)) >= float(bersih.get("penjaga_rasio_maks", 9)):
        return None, "Batas bawah penjaga harga harus lebih kecil dari batas atas."
    return bersih, ""


@bp.route("/mapping/pengaturan", methods=["GET", "POST"])
def pengaturan():
    if request.method == "POST":
        d = request.get_json(silent=True) or {}
        bersih, pesan = _validasi_pengaturan(d)
        if bersih is None:
            return _galat(pesan)
        atur = dm.simpan_pengaturan(bersih)
        if "alias_jadwal" in bersih:
            _baca_ulang_aktif()
    else:
        atur = dm.pengaturan()
    return jsonify({"ok": True, "atur": atur, "alias_jadwal": K.urai_alias(atur["alias_jadwal"])})


@bp.route("/mapping/konfirmasi", methods=["POST"])
def konfirmasi():
    d = request.get_json(silent=True) or {}
    kode = str(d.get("kode") or "").strip()
    if not dm.konfirmasi_jawab(kode, d.get("jawaban")):
        return _galat("Kode konfirmasi tidak ditemukan.", 404)
    return jsonify({"ok": True, "ringkas": dm.keyword_ringkas(),
                    "konfirmasi": dm.konfirmasi_daftar()})


# ─── Koneksi AI (bersama semua menu, disimpan di komponen.db) ─────────────────

_KONEKSI = ("ai_base_url", "ai_model", "ai_api_key")


@bp.route("/mapping/koneksi", methods=["GET", "POST"])
def koneksi():
    """Koneksi Helipod yang sama dengan tombol Pengaturan AI di menu Leads. Kunci disamarkan."""
    import db_komponen as dk
    if request.method == "POST":
        d = request.get_json(silent=True) or {}
        dk.simpan_pengaturan({k: str(d[k]).strip() for k in _KONEKSI if k in d})
    pub = dk.pengaturan_publik()
    return jsonify({"ok": True, **{k: pub.get(k, "") for k in _KONEKSI}})


@bp.route("/mapping/koneksi/tes", methods=["POST"])
def koneksi_tes():
    import db_komponen as dk
    from scrapers import helipod
    d = request.get_json(silent=True) or {}
    atur = dict(dk.pengaturan())
    for k in _KONEKSI:
        v = str(d.get(k) or "").strip()
        if v and "…" not in v:
            atur[k] = v
    ok, pesan = helipod.tes_koneksi(helipod.konfigurasi(atur))
    return jsonify({"ok": ok, "pesan": pesan})


# ─── Jalankan proses ──────────────────────────────────────────────────────────

def _job_aktif():
    jid = _job["berjalan"](JENIS_JOB) if _job["berjalan"] else None
    return jid


def _pilihan(d):
    """Form Jalankan → pilihan proses yang sah, atau (None, pesan)."""
    s = dm.sumber_aktif() if not d.get("sumber_id") else dm.sumber_get(int(d["sumber_id"]))
    if not s:
        return None, None, "Belum ada template. Unggah di tab Sumber Data."
    sheet = str(d.get("sheet") or "").strip()
    platform = str(d.get("platform") or "tokopedia").strip()
    if sheet not in (s["ringkasan"] or {}):
        return None, None, "Pilih sheet."
    if platform != "tokopedia":
        return None, None, "Fase 2 baru mendukung Tokopedia (Shopee di Fase 7)."
    def daftar_int(v):
        if isinstance(v, str):
            v = [x for x in re.split(r"[,\s]+", v) if x]
        try:
            return [int(x) for x in (v or [])]
        except (TypeError, ValueError):
            return None
    blok, toko = daftar_int(d.get("blok")), daftar_int(d.get("toko_ids"))
    if blok is None or toko is None:
        return None, None, "Pilihan blok/toko tidak sah."
    pil = {"sheet": sheet, "platform": platform, "blok": blok, "toko_ids": toko,
           "cari": str(d.get("cari") or "").strip()[:80],
           "pakai_ai": bool(d.get("pakai_ai", True)),
           "abaikan_jam_sibuk": bool(d.get("abaikan_jam_sibuk")),
           "paksa_segar": bool(d.get("paksa_segar")),
           "banding_prompt_a": bool(d.get("banding_prompt_a")),
           "tampilkan_browser": bool(d.get("tampilkan_browser"))}
    return s, pil, ""


@bp.route("/mapping/jalankan/pratinjau", methods=["POST"])
def pratinjau():
    from mapping import proses as PR
    s, pil, pesan = _pilihan(request.get_json(silent=True) or {})
    if not s:
        return _galat(pesan)
    r = PR.pratinjau(s["id"], pil["sheet"], pil["platform"], pil["blok"], pil["toko_ids"],
                     pil["cari"])
    return jsonify({"ok": True, **r})


def _tolak_bentrok():
    if _job_aktif():
        return "Proses Mapping lain masih berjalan — tunggu selesai atau tekan Stop."
    for jenis, nama in JOB_BENTROK.items():
        if _job["berjalan"](jenis):
            return f"Scraping {nama} sedang berjalan — tunggu selesai dulu (marketplace yang sama)."
    return ""


def _mulai(pid, label):
    from mapping import proses as PR
    job_id = _job["baru"]()
    dm.proses_ubah(pid, status="berjalan", job_id=job_id, selesai=None)
    _job["jalankan"](job_id, PR.jalankan_job, {"proses_id": pid}, label, JENIS_JOB)
    return job_id


@bp.route("/mapping/jalankan", methods=["POST"])
def jalankan():
    s, pil, pesan = _pilihan(request.get_json(silent=True) or {})
    if not s:
        return _galat(pesan)
    bentrok = _tolak_bentrok()
    if bentrok:
        return _galat(bentrok, 409)
    pid = dm.proses_baru(s["id"], pil, "")
    job_id = _mulai(pid, f"Mapping #{pid} {pil['sheet']}")
    return jsonify({"ok": True, "job_id": job_id, "proses_id": pid})


@bp.route("/mapping/proses/<int:pid>/lanjut", methods=["POST"])
def lanjut(pid):
    p = dm.proses_get(pid)
    if not p:
        return _galat("Proses tidak ditemukan.", 404)
    if p["status"] not in ("terputus", "dihentikan", "galat"):
        return _galat("Hanya proses yang terputus/dihentikan/galat yang bisa dilanjutkan.")
    bentrok = _tolak_bentrok()
    if bentrok:
        return _galat(bentrok, 409)
    job_id = _mulai(pid, f"Mapping #{pid} {p['pilihan'].get('sheet', '')} (lanjut)")
    return jsonify({"ok": True, "job_id": job_id, "proses_id": pid})


# ─── Hasil ────────────────────────────────────────────────────────────────────

@bp.route("/mapping/proses/<int:pid>/hasil")
def hasil(pid):
    p = dm.proses_get(pid)
    if not p:
        return _galat("Proses tidak ditemukan.", 404)
    from mapping import perubahan as PB
    rows = dm.hasil_daftar(pid)
    hit = PB.ringkas(rows)
    status = request.args.get("status", "")
    if status:
        rows = [r for r in rows if r["status"] == status]
    return jsonify({"ok": True, "proses": p, "hasil": rows, "ringkasan_perubahan": hit,
                    "label_perubahan": [[k, v] for k, v in PB.KATEGORI.items()], "scraping": dm.scraping_ringkas(proses_id=pid)})


@bp.route("/mapping/proses/<int:pid>/unduh")
def unduh_hasil(pid):
    from mapping import proses as PR
    p = dm.proses_get(pid)
    if not p:
        abort(404)
    s = dm.sumber_get(p["sumber_id"])
    if not s:
        return _galat("Template sumber proses ini sudah dihapus.", 404)
    asli = _path_abs(s["path"])
    from mapping import perubahan as PB
    perubahan, review = PR.perubahan_excel(pid)
    rows = dm.hasil_daftar(pid)
    PB.ringkas(rows)
    lembar_ubah = PB.baris_lembar(rows)
    nama = f"{_nama_aman(_tanpa_ekstensi(s['nama_asli'] or 'template'))}_hasil_{pid}_" \
           f"{datetime.now():%Y%m%d_%H%M%S}.xlsx"
    try:
        tujuan = excel_tulis.tulis_salinan(
            asli, dm.FOLDER_KELUARAN / nama, perubahan, (PR.JUDUL_REVIEW, review) if review else None,
            {"PERUBAHAN": (PB.JUDUL_LEMBAR, lembar_ubah or [["(tidak ada harga yang naik/turun/baru/hilang "
                                                             "dibanding isi Excel tim pada proses ini)"]])})
    except excel_tulis.GalatTulis as e:
        return _galat(str(e))
    return send_file(tujuan, as_attachment=True, download_name=nama)


@bp.route("/mapping/proses/<int:pid>/ekspor", methods=["POST"])
def ekspor_hasil(pid):
    """Ekspor baris pilihan (id hasil_proses) ke Excel baru — bukan salinan template."""
    from mapping import perubahan as PB
    p = dm.proses_get(pid)
    if not p:
        return _galat("Proses tidak ditemukan.", 404)
    d = request.get_json(silent=True) or {}
    try:
        ids = {int(x) for x in (d.get("ids") or [])}
    except (TypeError, ValueError):
        return _galat("Daftar baris tidak sah.")
    if not ids:
        return _galat("Tidak ada baris yang dipilih untuk diekspor.")
    rows = [h for h in dm.hasil_daftar(pid) if h["id"] in ids]
    if not rows:
        return _galat("Baris yang dipilih tidak ada di proses ini.", 404)
    PB.ringkas(rows)
    keterangan = str(d.get("keterangan") or "")[:300]
    info = [f"Mapping Harga — proses #{pid} ({p['pilihan'].get('sheet', '')}), dibuat {(p.get('dibuat') or '').replace('T', ' ')}",
            f"Diekspor {datetime.now():%d-%m-%Y %H:%M} · {len(rows)} baris" + (f" · {keterangan}" if keterangan else ""),
            "Harga baru = harga SEBELUM kupon (sama dengan yang ditulis ke Excel tim)."]
    nama = f"mapping_proses_{pid}_ekspor_{datetime.now():%Y%m%d_%H%M%S}.xlsx"
    tujuan = excel_tulis.buat_laporan(dm.FOLDER_KELUARAN / nama, "EKSPOR", PB.JUDUL_EKSPOR,
                                      PB.baris_ekspor(rows), info)
    return send_file(tujuan, as_attachment=True, download_name=nama)


# ─── Fase 3: set uji berlabel manusia ─────────────────────────────────────────

@bp.route("/mapping/uji/kumpul", methods=["POST"])
def uji_kumpul():
    """Kumpulkan pasangan barang × listing dari toko asli (job latar)."""
    from mapping import set_uji as SU
    d = request.get_json(silent=True) or {}
    s = dm.sumber_aktif()
    if not s:
        return _galat("Belum ada template. Unggah di tab Sumber Data.")
    sheets = [x for x in (d.get("sheets") or SU.SHEET_BAWAAN) if x in (s["ringkasan"] or {})]
    if not sheets:
        return _galat("Sheet tidak ada di template aktif.")
    try:
        pil = {"sumber_id": s["id"], "sheets": sheets,
               "maks_produk": max(1, min(40, int(d.get("maks_produk") or 10))),
               "maks_toko": max(1, min(6, int(d.get("maks_toko") or 3))),
               "target": max(50, min(600, int(d.get("target") or 260))),
               "seed": int(d.get("seed") or 7), "tampilkan_browser": bool(d.get("tampilkan_browser"))}
    except (TypeError, ValueError):
        return _galat("Angka tidak sah.")
    bentrok = _tolak_bentrok()
    if bentrok:
        return _galat(bentrok, 409)
    ke = d.get("tambah_ke")
    if ke:
        if not dm.set_uji_get(int(ke)):
            return _galat("Set uji tujuan tidak ditemukan.", 404)
        sid, param = int(ke), {"set_id": int(ke), "pilihan": pil}
    else:
        sid = dm.set_uji_baru(d.get("nama") or f"Set uji {datetime.now():%d-%m-%Y}", pil)
        param = {"set_id": sid}
    job_id = _job["baru"]()
    _job["jalankan"](job_id, SU.kumpul_job, param, f"Kumpul set uji #{sid}", JENIS_JOB)
    return jsonify({"ok": True, "job_id": job_id, "set_id": sid})


def _saudara_label(sheet, kunci, cache):
    """Nama barang lain di sheet yang berbagi kata inti — konteks bagi pelabel."""
    from mapping import cocok as CK
    if sheet not in cache:
        kw = dm.keyword_peta(sheet)
        cache[sheet] = {k: CK.target_dari_keyword(v["nama"], v, s) for (s, k), v in kw.items()}
    peta = cache[sheet]
    t = peta.get(kunci)
    if not t:
        return []
    inti = set(x for f in t["wajib_inti"] for x in f)
    return [s["nama"] for k, s in peta.items() if k != kunci
            and set(x for f in s["wajib_inti"] for x in f) & inti][:8]


@bp.route("/mapping/uji/<int:set_id>/pasangan")
def uji_pasangan(set_id):
    if not dm.set_uji_get(set_id):
        return _galat("Set uji tidak ditemukan.", 404)
    rows = dm.set_uji_pasangan(set_id)          # tanpa jenis_sampel & tanpa jawaban sistem
    opini = dm.opini_peta(set_id)
    riwayat = dm.label_riwayat(set_id)
    cache = {}
    for r in rows:
        r["saudara"] = _saudara_label(r["sheet"], r["kunci_produk"], cache)
        # Opini AI hanya dikirim untuk pasangan yang SUDAH dilabel manusia (label tetap buta).
        o = opini.get(r["id"])
        r["ada_opini_ai"] = bool(o)
        if o and r.get("jawaban_manusia"):
            r["ai"] = {k: o[k] for k in ("putusan", "kutipan_bukti", "perbedaan", "model")}
            r["label_pertama"] = riwayat.get(r["id"], [{}])[0].get("jawaban_manusia")
    return jsonify({"ok": True, "set": dm.set_uji_get(set_id), "pasangan": rows,
                    "hitung": dm.set_uji_hitung_label(set_id),
                    "scraping": dm.scraping_ringkas(set_id=set_id)})


@bp.route("/mapping/uji/<int:set_id>/opini-ai", methods=["GET", "POST"])
def uji_opini(set_id):
    """GET: pratinjau jumlah panggilan & perkiraan biaya. POST: mulai validasi AI (job)."""
    from mapping import set_uji as SU
    from mapping import ai as AI
    if not dm.set_uji_get(set_id):
        return _galat("Set uji tidak ditemukan.", 404)
    pr = SU.opini_pratinjau(set_id)
    if request.method == "GET":
        return jsonify({"ok": True, **pr})
    if not pr["panggilan"]:
        return _galat("Semua pasangan sudah dinilai AI.")
    try:
        AI.tarif(dm.pengaturan())
    except AI.TarifKosong as e:
        return _galat(str(e))
    bentrok = _tolak_bentrok()
    if bentrok:
        return _galat(bentrok, 409)
    job_id = _job["baru"]()
    _job["jalankan"](job_id, SU.opini_job, {"set_id": set_id}, f"Validasi AI set uji #{set_id}", JENIS_JOB)
    return jsonify({"ok": True, "job_id": job_id, **pr})


@bp.route("/mapping/uji/label", methods=["POST"])
def uji_label():
    d = request.get_json(silent=True) or {}
    try:
        lid = dm.label_simpan(int(d.get("pasangan_id")), str(d.get("jawaban") or ""),
                              d.get("peninjau") or "", d.get("alasan") or "")
    except (TypeError, ValueError) as e:
        return _galat(str(e))
    if not lid:
        return _galat("Pasangan tidak ditemukan.", 404)
    # Sudah dilabel → opini AI pasangan ini boleh ditampilkan.
    o = dm.opini_get(int(d.get("pasangan_id")))
    ai = {k: o[k] for k in ("putusan", "kutipan_bukti", "perbedaan", "model")} if o else None
    riw = dm.label_riwayat_pasangan(int(d.get("pasangan_id")))
    return jsonify({"ok": True, "label_id": lid, "ai": ai,
                    "label_pertama": riw[0]["jawaban_manusia"] if riw else None})


@bp.route("/mapping/uji/<int:set_id>/nilai", methods=["POST"])
def uji_nilai(set_id):
    from mapping import set_uji as SU
    from mapping import ai as AI
    if not dm.set_uji_get(set_id):
        return _galat("Set uji tidak ditemukan.", 404)
    d = request.get_json(silent=True) or {}
    hit = dm.set_uji_hitung_label(set_id)
    if hit["label_sama"] + hit["label_beda"] == 0:
        return _galat("Belum ada label Sama/Bukan di set ini.")
    pakai_ai = bool(d.get("pakai_ai", True))
    model = str(d.get("model") or "").strip() or None
    tarif = {}
    if model:
        for k in ("tarif_masuk_per_juta", "tarif_keluar_per_juta", "tarif_cache_per_juta"):
            v = str(d.get(k) or "").strip()
            if v:
                tarif[k] = v
        if pakai_ai and not (tarif.get("tarif_masuk_per_juta") and tarif.get("tarif_keluar_per_juta")):
            return _galat(f"Isi tarif token model {model} (Rp per 1 juta token) — tarif model utama "
                          f"tidak berlaku untuk model lain.")
    if pakai_ai:
        try:
            AI.tarif(dict(dm.pengaturan(), **tarif))
        except AI.TarifKosong as e:
            return _galat(str(e))
    bentrok = _tolak_bentrok()
    if bentrok:
        return _galat(bentrok, 409)
    eid = dm.evaluasi_baru(set_id, model or AI.konfigurasi_koneksi()["model"], AI.VERSI_B, pakai_ai)
    job_id = _job["baru"]()
    _job["jalankan"](job_id, SU.nilai_job, {"evaluasi_id": eid, "set_id": set_id, "model": model,
                                            "pakai_ai": pakai_ai, "tarif": tarif},
                     f"Nilai set uji #{set_id}", JENIS_JOB)
    return jsonify({"ok": True, "job_id": job_id, "evaluasi_id": eid})


@bp.route("/mapping/uji/evaluasi/<int:eid>")
def uji_evaluasi(eid):
    e = dm.evaluasi_get(eid)
    if not e:
        return _galat("Penilaian tidak ditemukan.", 404)
    return jsonify({"ok": True, "evaluasi": e})
