"""
ai_routes.py — Validasi & cleansing AI untuk SEMUA halaman Leads:
Klien Website (webdev), Distributor Komponen, NexStadia, Nexa Event.

Satu set route `/ai/<ruang>/...` dipakai keempat halaman lewat partial
templates/_ai_validasi.html + static/js/ai-validasi.js. Mesinnya di
scrapers/validasi_ai.py.

Helper job dan parser filter tiap halaman disuntikkan app.py lewat `pasang()`
(modul ini tidak mengimpor app — lihat catatan di komponen_routes.py).
"""
import json

from flask import Blueprint, abort, jsonify, request

import db
from scrapers import kontak, kualitas, nexaevent
from scrapers import validasi_ai as vai

bp = Blueprint("ai", __name__)
_job = {"baru": None, "jalankan": None, "berjalan": None, "filter": {}}

# Job scraping tiap menu — validasi AI menolak jalan bersamaan dengannya.
JENIS_SCRAPING = {"webdev": ("gmaps",), "komponen": ("komponen",),
                  "nexstadia": ("nexstadia",), "nexaevent": ("nexaevent", "nexaevent_threads")}


def jenis_job_ai(ruang):
    # "komponen_ai" dipertahankan: komponen_routes menolak scraping selama job ini jalan.
    return f"{ruang}_ai"


def pasang(app, new_job, jalankan, berjalan, parser_filter):
    _job.update(baru=new_job, jalankan=jalankan, berjalan=berjalan, filter=parser_filter)
    app.register_blueprint(bp)


def _ruang(ruang):
    if ruang not in vai.PROFIL:
        abort(404)
    return ruang


def _filter(ruang, sumber):
    return _job["filter"][ruang](dict(sumber or {}))


def _keys(d):
    return [k for k in (d.get("keys") or []) if k][:5000]


def _saran(row):
    try:
        return json.loads(row.get("ai_saran") or "{}") or {}
    except (TypeError, ValueError):
        return {}


def _get(ruang, key):
    with db.ruang(ruang):
        return db.get(key)


def _tolak_bila_berjalan(ruang):
    for jenis in JENIS_SCRAPING[ruang]:
        if _job["berjalan"](jenis):
            return jsonify({"ok": False, "error": "Scraping menu ini masih berjalan — tunggu "
                                                  "selesai atau tekan Stop dulu."}), 409
    if _job["berjalan"](jenis_job_ai(ruang)):
        return jsonify({"ok": False, "error": "Validasi AI menu ini sedang berjalan — tunggu "
                                              "selesai atau tekan Stop dulu."}), 409
    return None


# ─── Pengaturan ──────────────────────────────────────────────────────────────

@bp.route("/ai/<ruang>/pengaturan", methods=["GET", "POST"])
def pengaturan(ruang):
    _ruang(ruang)
    if request.method == "GET":
        return jsonify(vai.atur_publik(ruang))
    d = request.json or {}
    if "ai_konkuren" in d and not str(d["ai_konkuren"]).strip().isdigit():
        return jsonify({"ok": False, "error": "Jumlah paralel AI harus berupa angka."}), 400
    return jsonify({"ok": True, "pengaturan": vai.simpan_atur(ruang, d)})


@bp.route("/ai/<ruang>/tes", methods=["POST"])
def tes(ruang):
    """Tes koneksi Helipod. Kunci dari form (bila diketik baru) atau yang tersimpan."""
    from scrapers import helipod
    d = request.json or {}
    atur = vai.atur(_ruang(ruang))
    for k in ("ai_base_url", "ai_model", "ai_api_key"):
        v = str(d.get(k) or "").strip()
        if v and "…" not in v:
            atur[k] = v
    ok, pesan = helipod.tes_koneksi(helipod.konfigurasi(atur))
    return jsonify({"ok": ok, "pesan": pesan})


# ─── Validasi ────────────────────────────────────────────────────────────────

@bp.route("/ai/<ruang>/validasi", methods=["POST"])
def validasi(ruang):
    """
    Mulai validasi AI di latar belakang: `keys` terpilih, atau lead sesuai
    `filter` (panel Target). Yang sudah divalidasi dilewati kecuali `ulang`.
    """
    _ruang(ruang)
    tolak = _tolak_bila_berjalan(ruang)
    if tolak:
        return tolak
    ok, alasan = vai.siap(vai.atur(ruang))
    if not ok:
        return jsonify({"ok": False, "error": alasan}), 400
    d = request.json or {}
    try:
        batas = max(0, int(d.get("batas") or 0))
    except (TypeError, ValueError):
        return jsonify({"ok": False, "error": "Jumlah lead harus berupa angka."}), 400
    keys = _keys(d)
    if not keys and not isinstance(d.get("filter"), dict):
        # Tanpa lead terpilih DAN tanpa filter: jangan pernah diartikan "semua lead".
        return jsonify({"ok": False, "error": "Pilih lead atau tentukan target dulu."}), 400
    params = {"ruang": ruang, "keys": keys,
              "filter": None if keys else _filter(ruang, d.get("filter")),
              "ulang": bool(d.get("ulang")), "batas": batas}
    n = len(vai.keys_validasi(ruang, keys=keys or None, f=params["filter"],
                              ulang=params["ulang"], batas=batas))
    if not n:
        return jsonify({"ok": False, "error": "Tidak ada lead yang perlu divalidasi — semua "
                                              "sudah divalidasi. Pilih mode cek ulang bila "
                                              "ingin memeriksanya lagi."}), 400
    job_id = _job["baru"]()
    label = f"Validasi AI {n} lead {vai.PROFIL[ruang]['nama']}"
    _job["jalankan"](job_id, vai.jalankan_batch, params, label, jenis=jenis_job_ai(ruang))
    return jsonify({"ok": True, "job_id": job_id})


@bp.route("/ai/<ruang>/hitung", methods=["POST"])
def hitung(ruang):
    """Jumlah kandidat validasi (terpilih / target): total, belum, sudah dicek."""
    _ruang(ruang)
    d = request.json or {}
    keys = _keys(d)
    if keys:
        return jsonify(vai.hitung_validasi(ruang, keys=keys))
    return jsonify(vai.hitung_validasi(ruang, f=_filter(ruang, d.get("filter"))))


@bp.route("/ai/<ruang>/detail/<path:place_key>")
def detail(ruang, place_key):
    row = _get(_ruang(ruang), place_key)
    if not row:
        return jsonify({"error": "Lead tidak ditemukan"}), 404
    try:
        bukti = json.loads(row.get("ai_bukti") or "{}") or {}
    except (TypeError, ValueError):
        bukti = {}
    return jsonify({
        "place_key": place_key, "nama_bisnis": row.get("nama_bisnis"),
        "ai_status": row.get("ai_status"), "ai_skor": row.get("ai_skor"),
        "ai_alasan": row.get("ai_alasan"), "ai_tanggal": row.get("ai_tanggal"),
        "ai_pembuka": row.get("ai_pembuka"),
        "bukti": bukti, "saran": _saran(row),
        "verifikasi": row.get("verifikasi"), "alasan_saring": row.get("alasan_saring"),
        "status_review": row.get("status_review"), "direview_oleh": row.get("direview_oleh"),
        "nama_gmaps": row.get("nama_gmaps"),
        "hasil_kontak": row.get("hasil_kontak"),
    })


@bp.route("/ai/<ruang>/kembalikan-nama", methods=["POST"])
def kembalikan_nama(ruang):
    """Batalkan rename dari AI — pakai lagi nama dari Google Maps."""
    key = (request.json or {}).get("place_key")
    with db.ruang(_ruang(ruang)):
        row = db.kembalikan_nama_ai(key) if key else None
    if not row:
        return jsonify({"ok": False, "error": "Lead ini tidak punya nama Google Maps tersimpan."}), 400
    return jsonify({"ok": True, "nama": row.get("nama_bisnis")})


@bp.route("/ai/<ruang>/terapkan-nama", methods=["POST"])
def terapkan_nama(ruang):
    """Pakai `nama_bersih` saran AI sebagai nama lead (dikunci seperti edit manual)."""
    key = (request.json or {}).get("place_key")
    row = _get(_ruang(ruang), key) if key else None
    nama = str(_saran(row).get("nama_bersih") or "").strip() if row else ""
    if not nama:
        return jsonify({"ok": False, "error": "Tidak ada saran nama untuk lead ini."}), 400
    nilai = {"nama_bisnis": nama, "nama_sapaan": kualitas.nama_sapaan(nama),
             "kolom_dikunci": ",".join(sorted(db.kolom_terkunci(row) | {"nama_bisnis"}))}
    if not row.get("nama_gmaps") and not str(key).startswith(vai.AWALAN_MANUAL):
        nilai["nama_gmaps"] = row.get("nama_bisnis")
    with db.ruang(ruang):
        db.simpan_ai(key, nilai, row.get("nama_bisnis"))
    return jsonify({"ok": True, "nama": nama})


@bp.route("/ai/<ruang>/kembalikan", methods=["POST"])
def kembalikan(ruang):
    """
    Keluarkan lead dari tab Disaring (ditandai sudah dicek user). Nexa Event:
    vendor yang ditolak AI/BD kembali ke antrean review.
    """
    _ruang(ruang)
    keys = _keys(request.json or {})
    if not keys:
        return jsonify({"ok": False, "error": "Pilih minimal satu lead."}), 400
    with db.ruang(ruang):
        if vai.PROFIL[ruang]["aksi_tidak_valid"] == "tolak_review":
            import db_nexaevent
            n = db_nexaevent.review(keys, nexaevent.REVIEW_BELUM)
        else:
            n = db.set_verifikasi(keys, "valid", "")
    return jsonify({"ok": True, "jumlah": n})


@bp.route("/ai/<ruang>/setujui-rekomendasi", methods=["POST"])
def setujui_rekomendasi(ruang):
    """
    Nexa Event: setujui vendor yang direkomendasikan AI (valid & belum direview),
    terpilih atau sesuai filter halaman. Reviewer tetap tercatat.
    """
    if _ruang(ruang) != "nexaevent":
        abort(404)
    import db_nexaevent
    d = request.json or {}
    keys = _keys(d)
    f = {"keys": keys} if keys else _filter(ruang, d.get("filter"))
    f["tab"] = "ai_setujui"
    with db.ruang(ruang):
        klausa, args = db_nexaevent._where(f)
        with db._lock:
            cocok = [r["place_key"] for r in db.get_conn().execute(
                f"SELECT place_key FROM businesses{klausa}", args).fetchall()]
    if not cocok:
        return jsonify({"ok": False, "error": "Tidak ada vendor rekomendasi AI yang belum direview."}), 400
    oleh = str(d.get("oleh") or "").strip()
    n = db_nexaevent.review(cocok, nexaevent.REVIEW_OK, oleh=(oleh + " (rekomendasi AI)").strip())
    return jsonify({"ok": True, "jumlah": n})


# ─── Umpan balik BD & laporan kualitas ───────────────────────────────────────

@bp.route("/ai/<ruang>/hasil-kontak", methods=["POST"])
def hasil_kontak(ruang):
    _ruang(ruang)
    d = request.json or {}
    keys = _keys(d) or [k for k in [d.get("place_key")] if k]
    if not keys:
        return jsonify({"ok": False, "error": "Pilih minimal satu lead."}), 400
    try:
        n = vai.catat_hasil_kontak(ruang, keys, d.get("hasil"), d.get("oleh"))
    except ValueError as e:
        return jsonify({"ok": False, "error": str(e)}), 400
    row = _get(ruang, keys[0]) or {}
    tersembunyi = (row.get("verifikasi") == "disaring"
                   or (row.get("status_review") == nexaevent.REVIEW_TOLAK
                       and str(row.get("catatan_review") or "").startswith(vai.PREFIX_BD)))
    return jsonify({"ok": True, "jumlah": n, "disembunyikan": bool(tersembunyi),
                    "wa_dihapus": not row.get("whatsapp_link") and d.get("hasil") == "nomor_salah",
                    "punya_email": kontak.punya_email(row)})


@bp.route("/ai/<ruang>/laporan")
def laporan(ruang):
    _ruang(ruang)
    kelompok = request.args.get("kelompok") or "area_pencarian"
    return jsonify({"kelompok": kelompok, "baris": vai.laporan(ruang, kelompok)})


# ─── Konteks template (dipakai route halaman Leads tiap menu) ────────────────

OPSI_KONTAK = [("", "Semua"), ("wa", "Punya WhatsApp"), ("email", "Punya email"),
               ("wa_dan_email", "WA dan email"), ("wa_atau_email", "WA atau email"),
               ("tanpa", "Tanpa WA & email")]


def pilih(f, label, nilai, lebar=6, semua="Semua"):
    """Satu isian <select> panel Target. `nilai` = list nilai atau (nilai, label)."""
    opsi = [("", semua)] + [(v if isinstance(v, (list, tuple)) else (v, v)) for v in nilai]
    return {"f": f, "label": label, "opsi": [list(o) for o in opsi], "lebar": lebar}


def angka(f, label, lebar=4):
    return {"f": f, "label": label, "jenis": "angka", "lebar": lebar}


def kontak_target(lebar=6):
    return {"f": "kontak", "label": "Kontak", "opsi": [list(o) for o in OPSI_KONTAK],
            "lebar": lebar}


def siapkan_baris(r):
    """Tambahan per baris untuk badge AI: saran nama & jumlah kolom yang dirapikan."""
    saran = _saran(r)
    r["ai_nama_bersih"] = saran.get("nama_bersih") or ""
    r["ai_dirapikan"] = len(saran.get("perubahan") or [])
    return r


def konteks(ruang, target, filter_halaman=()):
    """
    Variabel template untuk partial _ai_validasi.html.

      target          — isian panel Target (lihat pilih/angka/kontak_target);
                        nama parameter = form filter halaman itu
      filter_halaman  — parameter filter halaman yang tidak ada di panel tapi
                        tetap ikut (cari, area, run, ...)
    """
    atur = vai.atur(ruang)
    return {
        "ai_ruang": ruang,
        "ai_nama_menu": vai.PROFIL[ruang]["nama"],
        "ai_label": vai.STATUS_LABEL,
        "ai_target": target,
        "ai_filter_ikut": list(filter_halaman),
        "ai_fix_nama_aktif": str(atur.get("ai_fix_nama", "1")) == "1",
        "ai_punya_segmen": bool(vai.PROFIL[ruang]["segmen"]),
        "ai_tolak_review": vai.PROFIL[ruang]["aksi_tidak_valid"] == "tolak_review",
        "hasil_kontak_opsi": db.HASIL_KONTAK,
        "hasil_kontak_buruk": db.HASIL_KONTAK_BURUK,
    }
