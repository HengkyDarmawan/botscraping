"""
nexaevent_routes.py — Grup menu "NEXA EVENT": calon vendor rekanan acara.

Dua sumber scraping (Google Maps & Threads), satu database (data/nexaevent.db),
dan satu alur kerja: SCRAPE → REVIEW (bintang, ulasan, followers, bio) →
SETUJUI / TOLAK → baru HUBUNGI. Status kontak (WA/Email/DM Terkirim) ditolak
server untuk vendor yang belum disetujui.

Helper job disuntikkan app.py lewat `pasang()` (lihat komponen_routes.py).
"""
import json
from datetime import datetime
from pathlib import Path

from flask import Blueprint, jsonify, render_template, request, url_for

import ai_routes
import db
import db_nexaevent as dn
import ekspor
from scrapers import kontak, nexaevent, rute

bp = Blueprint("nexaevent", __name__)
_job = {"baru": None, "jalankan": None, "berjalan": None}
JOB_MAPS = "nexaevent"
JOB_THREADS = "nexaevent_threads"
DATA_DIR = Path(__file__).resolve().parent / "data"

# Status yang berarti vendor SUDAH dihubungi — hanya boleh untuk vendor disetujui.
STATUS_KONTAK = {"WA Terkirim", "Email Terkirim", "DM Terkirim", "Follow-up 1", "Follow-up 2"}


def pasang(app, new_job, jalankan, berjalan):
    _job.update(baru=new_job, jalankan=jalankan, berjalan=berjalan)
    with db.ruang(dn.RUANG):
        db.init_db()
    dn.bersihkan_tertunda()
    app.register_blueprint(bp)

    def _nilai_ulang():
        try:
            dn.nilai_ulang_bila_aturan_baru()
        except Exception as e:   # tidak boleh menghalangi app menyala
            print(f"  ⚠ Nilai ulang Nexa Event gagal: {type(e).__name__}: {e}")
    import threading
    threading.Thread(target=_nilai_ulang, daemon=True).start()


def _pustaka():
    with open(DATA_DIR / "keywords_nexaevent.json", encoding="utf-8") as f:
        return json.load(f)


# ─── Scraper ──────────────────────────────────────────────────────────────────

@bp.route("/api/keywords-nexaevent")
def api_keywords():
    return jsonify(_pustaka())


@bp.route("/nexaevent")
def halaman_scraper():
    from scrapers import threads
    p = _pustaka()
    return render_template("nexaevent.html", stats=dn.stats(), per_kategori=dn.per_kategori(),
                           paket_sweep=p.get("paket_sweep") or [],
                           kata_threads=p.get("threads") or [], atur=dn.pengaturan(),
                           login_threads=threads.status_login())


def _tolak(jenis, label):
    jid = _job["berjalan"](jenis)
    if jid:
        return jsonify({"ok": False, "job_id": jid,
                        "error": f"Masih ada {label} yang berjalan — tunggu selesai atau Stop dulu."}), 409
    return None


@bp.route("/nexaevent/run", methods=["POST"])
def run_maps():
    from scrapers.gmaps import run_scrape_nexaevent
    t = _tolak(JOB_MAPS, "scraping Google Maps Nexa Event")
    if t:
        return t
    job_id = _job["baru"]()
    _job["jalankan"](job_id, run_scrape_nexaevent, request.json or {},
                     "Nexa Event — Google Maps", jenis=JOB_MAPS)
    return jsonify({"job_id": job_id})


@bp.route("/nexaevent/threads/run", methods=["POST"])
def run_threads():
    from scrapers.threads import run_scrape_threads
    t = _tolak(JOB_THREADS, "scraping Threads")
    if t:
        return t
    job_id = _job["baru"]()
    _job["jalankan"](job_id, run_scrape_threads, request.json or {},
                     "Nexa Event — Threads", jenis=JOB_THREADS)
    return jsonify({"job_id": job_id})


@bp.route("/nexaevent/threads/login", methods=["POST"])
def login_threads():
    """Buka jendela browser di komputer ini agar user login Threads sekali."""
    from scrapers.threads import run_login_threads
    t = _tolak(JOB_THREADS, "proses Threads")
    if t:
        return t
    job_id = _job["baru"]()
    _job["jalankan"](job_id, run_login_threads, {}, "Login Threads", jenis=JOB_THREADS)
    return jsonify({"job_id": job_id})


@bp.route("/nexaevent/terputus")
def terputus():
    with db.ruang(dn.RUANG):
        run = db.run_terputus_terakhir()
    if not run:
        return jsonify({"ada": False})
    return jsonify({"ada": True, "run_id": run["run_id"], "mulai_pada": run.get("mulai_pada"),
                    "target_selesai": run.get("target_index"), "total_target": run.get("total_target"),
                    "sisa_target": run.get("sisa_target"), "jumlah_lead": run.get("jumlah_lead"),
                    "threads": (run.get("params") or {}).get("sumber") == "threads"})


@bp.route("/nexaevent/lanjutkan", methods=["POST"])
def lanjutkan():
    body = request.json or {}
    with db.ruang(dn.RUANG):
        run = db.run_get(body.get("run_id"))
    if not run:
        return jsonify({"ok": False, "error": "Run tidak ditemukan"}), 404
    params = dict(run.get("params") or {})
    if params.get("sumber") == "threads":
        return jsonify({"ok": False, "error": "Run Threads tidak dilanjutkan — jalankan ulang saja; "
                                              "akun yang sudah tersimpan otomatis dilewati."}), 400
    semua = params.get("search_targets") or []
    sudah = int(run.get("target_index") or 0)
    sisa = semua[sudah:]
    if not sisa:
        return jsonify({"ok": False, "error": "Run ini sudah menyelesaikan semua targetnya"}), 400
    params.update(search_targets=sisa, _run_id=run["run_id"], _offset_target=sudah,
                  _total_target=int(run.get("total_target") or len(semua)))
    if body.get("apify_proxy_token"):
        params["apify_proxy_token"] = body["apify_proxy_token"]
    from scrapers.gmaps import run_scrape_nexaevent
    t = _tolak(JOB_MAPS, "scraping Google Maps Nexa Event")
    if t:
        return t
    job_id = _job["baru"]()
    _job["jalankan"](job_id, run_scrape_nexaevent, params, "Lanjutan Nexa Event — Maps", jenis=JOB_MAPS)
    return jsonify({"ok": True, "job_id": job_id, "sisa_target": len(sisa)})


# ─── Review & CRM ─────────────────────────────────────────────────────────────

def _filter(sumber=None):
    a = sumber if sumber is not None else request.args

    def s(nama):
        return (str(a.get(nama) or "")).strip() or None

    try:
        skor_min = int(s("skor_min")) if s("skor_min") else None
    except ValueError:
        skor_min = None
    tab = s("tab")
    return {
        "q": s("q"), "segmen": s("segmen"), "sumber": s("sumber"), "tier": s("tier"),
        "kota": s("kota"), "area_pencarian": s("area"), "status": s("status"),
        "status_review": s("review"), "rating_min": s("bintang"), "ulasan_min": s("ulasan"),
        "followers_min": s("followers"), "skor_min": skor_min, "kontak": s("kontak"),
        "duplikat": s("duplikat"), "run": s("run"), "follow_up": a.get("fu") == "1",
        "kelayakan": s("kelayakan"), "jenis_venue": s("jenis"), "kapasitas_min": s("kapasitas"),
        "disaring": a.get("disaring") == "1",
        "tab": tab if tab and tab != "semua" else None,
        "ai": s("ai"), "hasil_kontak": s("hasil_kontak"),
    }


def _halaman(nilai):
    try:
        return max(int(nilai or 1), 1)
    except (TypeError, ValueError):
        return 1


@bp.route("/nexaevent/leads")
def leads():
    f = _filter()
    urut = request.args.get("urut") or ("dihubungi" if f["tab"] == "sudah" else "skor")
    per = 50
    hal = _halaman(request.args.get("hal"))
    rows, total = dn.query(f, urut=urut, limit=per, offset=(hal - 1) * per)
    for r in rows:
        r["nomor_wa"] = kontak.nomor_wa(r)
        r["email_semua"] = kontak.email_semua(r)
        r["bintang"] = nexaevent.bintang(r.get("rating"))
        ai_routes.siapkan_baris(r)
    atur = dn.pengaturan()
    opsi_segmen = dn.nilai_unik("segmen")
    opsi_kota = dn.nilai_unik("kota")
    target = [
        ai_routes.pilih("tab", "Tahap", [
            ("review", "Perlu review"), ("disetujui", "Disetujui, siap kontak"),
            ("belum", "Belum dikontak"), ("sudah", "Sudah dikontak")]),
        ai_routes.kontak_target(),
        ai_routes.pilih("segmen", "Kategori vendor", opsi_segmen),
        ai_routes.pilih("kota", "Kota", opsi_kota),
        ai_routes.pilih("sumber", "Sumber", ["Google Maps", "Threads", "Manual"], lebar=4),
        ai_routes.pilih("tier", "Prioritas", nexaevent.URUTAN_TIER, lebar=4),
        ai_routes.angka("skor_min", "Skor min"),
    ]
    return render_template(
        "nexaevent_leads.html", leads=rows, total=total, halaman=hal,
        total_halaman=max((total + per - 1) // per, 1), f=f, urut=urut,
        args={k: v for k, v in request.args.items() if k != "hal"},
        tabs=db.TAB_LEADS_NEXAEVENT, tab_aktif=f["tab"] or "semua", jumlah_tab=dn.hitung_tab(f),
        opsi_segmen=opsi_segmen, opsi_kota=opsi_kota,
        opsi_area=dn.nilai_unik("area_pencarian"), opsi_tier=nexaevent.URUTAN_TIER,
        opsi_status=nexaevent.STATUS_PILIHAN, opsi_review=nexaevent.STATUS_REVIEW,
        opsi_kategori_edit=nexaevent.NAMA_KATEGORI, stats=dn.stats(),
        opsi_kelayakan=nexaevent.KELAYAKAN, opsi_jenis=dn.nilai_unik("jenis_venue"),
        reviewer=atur.get("reviewer") or "",
        meeting=_meeting_vendor([r["place_key"] for r in rows]),
        hari_ini=datetime.now().strftime("%Y-%m-%d"),
        **ai_routes.konteks("nexaevent", target, ("q", "area", "run", "review", "bintang", "ulasan",
                                                  "followers", "duplikat", "kelayakan", "jenis",
                                                  "kapasitas", "status", "ai")))


def _meeting_vendor(keys):
    import db_kunjungan as dk
    try:
        return dk.meeting_vendor(keys)
    except Exception:   # tabel kunjungan belum ada / rusak: halaman vendor tetap tampil
        return {}


@bp.route("/nexaevent/review", methods=["POST"])
def review():
    d = request.json or {}
    keys = d.get("keys") or ([d["place_key"]] if d.get("place_key") else [])
    if not keys:
        return jsonify({"ok": False, "error": "Pilih minimal satu vendor."}), 400
    try:
        n = dn.review(keys, d.get("status"), d.get("catatan"), d.get("oleh") or "")
    except ValueError as e:
        return jsonify({"ok": False, "error": str(e)}), 400
    if d.get("oleh"):
        dn.simpan_pengaturan({"reviewer": d["oleh"]})
    return jsonify({"ok": True, "jumlah": n, "status": d.get("status"), "stats": dn.stats()})


@bp.route("/nexaevent/kelayakan", methods=["POST"])
def kelayakan():
    """Reviewer menetapkan kelayakan venue (Layak / Perlu dicek / Tidak layak / "" = otomatis)."""
    d = request.json or {}
    keys = d.get("keys") or ([d["place_key"]] if d.get("place_key") else [])
    if not keys:
        return jsonify({"ok": False, "error": "Pilih minimal satu venue."}), 400
    try:
        n = dn.set_kelayakan(keys, str(d.get("nilai") or ""))
    except ValueError as e:
        return jsonify({"ok": False, "error": str(e)}), 400
    row = dn.get(keys[0]) or {}
    return jsonify({"ok": True, "jumlah": n, "kelayakan": row.get("kelayakan_venue"),
                    "alasan": row.get("alasan_venue"), "skor": row.get("skor_pembeli"),
                    "tersembunyi": row.get("verifikasi") == "disaring"})


@bp.route("/nexaevent/status", methods=["POST"])
def status():
    d = request.json or {}
    key = d.get("place_key")
    if not key:
        return jsonify({"ok": False, "error": "place_key kosong"}), 400
    if d.get("status") is not None and d["status"] not in nexaevent.STATUS_PILIHAN:
        return jsonify({"ok": False, "error": "Status tidak dikenal"}), 400
    lama = dn.get(key)
    if not lama:
        return jsonify({"ok": False, "error": "Vendor tidak ditemukan"}), 404
    # Pengaman utama menu ini: vendor harus direview & disetujui sebelum dihubungi.
    if d.get("status") in STATUS_KONTAK and \
            (lama.get("status_review") or nexaevent.REVIEW_BELUM) != nexaevent.REVIEW_OK:
        return jsonify({"ok": False, "perlu_review": True,
                        "error": "Vendor ini belum disetujui. Review & setujui dulu sebelum dihubungi."}), 409
    row = dn.update_crm(key, status=d.get("status"), catatan=d.get("catatan"),
                        tanggal_follow_up=d.get("tanggal_follow_up"), nama_pic=d.get("nama_pic"))
    return jsonify({"ok": True, "status": row.get("status_leads"),
                    "tanggal_follow_up": row.get("tanggal_follow_up") or "",
                    "tanggal_dihubungi": row.get("tanggal_dihubungi") or ""})


@bp.route("/nexaevent/pin", methods=["POST"])
def pin():
    d = request.json or {}
    keys = d.get("keys") or ([d["place_key"]] if d.get("place_key") else [])
    if not keys:
        return jsonify({"ok": False, "error": "Pilih minimal satu vendor."}), 400
    return jsonify({"ok": True, "jumlah": dn.set_pin(keys, bool(d.get("dipin", True))),
                    "dipin": bool(d.get("dipin", True))})


@bp.route("/nexaevent/detail/<path:place_key>")
def detail(place_key):
    row = dn.get(place_key)
    if not row:
        return jsonify({"error": "Vendor tidak ditemukan"}), 404
    return jsonify(row)


def _tolak_input(d, kecuali=None):
    if not str(d.get("nama_bisnis") or "").strip():
        return jsonify({"ok": False, "error": "Nama vendor wajib diisi."}), 400
    if not kecuali and not any(str(d.get(k) or "").strip() for k in ("telepon", "email", "instagram")):
        return jsonify({"ok": False, "error": "Isi minimal satu kontak: WhatsApp, email, atau Instagram."}), 400
    if not d.get("paksa"):
        p = dn.cek_bentrok(d, kecuali=kecuali)
        if p:
            return jsonify({"ok": False, "peringatan": p})
    return None


@bp.route("/nexaevent/tambah", methods=["POST"])
def tambah():
    d = request.json or {}
    t = _tolak_input(d)
    if t:
        return t
    return jsonify({"ok": True, "place_key": dn.tambah_manual(d)})


@bp.route("/nexaevent/edit", methods=["POST"])
def edit():
    d = request.json or {}
    key = d.get("place_key")
    if not key or not dn.get(key):
        return jsonify({"ok": False, "error": "Vendor tidak ditemukan"}), 404
    t = _tolak_input(d, kecuali=key)
    if t:
        return t
    return jsonify({"ok": True, "nama": dn.edit_lead(key, d).get("nama_bisnis")})


@bp.route("/nexaevent/hapus", methods=["POST"])
def hapus():
    d = request.json or {}
    jangan = bool(d.get("jangan_ambil_lagi"))
    if d.get("keys"):
        return jsonify({"ok": True, "terhapus": dn.hapus_leads(d["keys"], jangan_ambil_lagi=jangan)})
    if (d.get("konfirmasi") or "").strip().upper() != "HAPUS":
        return jsonify({"ok": False, "error": "Ketik HAPUS untuk konfirmasi."}), 400
    if _job["berjalan"](JOB_MAPS) or _job["berjalan"](JOB_THREADS):
        return jsonify({"ok": False, "error": "Scraping sedang berjalan. Tunggu selesai dulu."}), 409
    n, lewati = dn.hapus_sesuai_filter(_filter(d.get("filter") or {}), jangan_ambil_lagi=jangan,
                                       kosongkan_lewati=bool(d.get("kosongkan_lewati")))
    return jsonify({"ok": True, "terhapus": n, "lewati_dikosongkan": lewati})


@bp.route("/nexaevent/nilai-ulang", methods=["POST"])
def nilai_ulang():
    return jsonify({"ok": True, "jumlah": dn.nilai_ulang_semua()})


@bp.route("/nexaevent/saring", methods=["POST"])
def saring():
    return jsonify({"ok": True, **dn.saring_kualitas(cek_email=True)})


# ─── Export ───────────────────────────────────────────────────────────────────

@bp.route("/nexaevent/export/kolom")
def export_kolom():
    return jsonify(ekspor.katalog("nexaevent"))


@bp.route("/nexaevent/export", methods=["POST"])
def export():
    d = request.json or {}
    f = _filter(d.get("filter") or {})
    if d.get("keys"):
        f = {"keys": d["keys"]}
    f["untuk_export"] = True
    f["hanya_disetujui"] = str(d.get("hanya_disetujui", "1")) == "1"
    rows, _ = dn.query(f, urut=d.get("urut") or "skor", limit=0)
    ringkasan = {"Diekspor pada": datetime.now().strftime("%d-%m-%Y %H:%M"),
                 "Sumber": "baris terpilih" if d.get("keys") else "filter aktif",
                 "Hanya disetujui": "ya" if f["hanya_disetujui"] else "tidak"}
    nama, n = ekspor.tulis(rows, "nexaevent", d.get("kolom") or [], fmt=d.get("format") or "xlsx",
                           wajib=d.get("wajib") or "", awalan="nexaevent-export", ringkasan=ringkasan)
    if not nama:
        return jsonify({"ok": False, "error": "Tidak ada vendor yang cocok."}), 404
    return jsonify({"ok": True, "jumlah": n, "url": url_for("download", filename=nama)})


# ─── Pesan & pengaturan ──────────────────────────────────────────────────────

@bp.route("/nexaevent/pesan/<path:place_key>")
def pesan(place_key):
    row = dn.get(place_key)
    if not row:
        return jsonify({"ok": False, "error": "Vendor tidak ditemukan"}), 404
    if (row.get("status_review") or nexaevent.REVIEW_BELUM) != nexaevent.REVIEW_OK:
        return jsonify({"ok": False, "error": "Vendor ini belum disetujui. Review dulu sebelum dihubungi."}), 409
    return jsonify({
        "ok": True, "bagian": nexaevent.isi_pesan(row, dn.pengaturan()),
        "urutan": list(nexaevent.URUTAN_PESAN), "nama": row.get("nama_bisnis"),
        "emails": kontak.email_semua(row), "nomor_wa": kontak.nomor_wa(row),
        "wa_link": row.get("whatsapp_link") or "", "nama_pic": row.get("nama_pic") or "",
        "status": row.get("status_leads") or "",
    })


@bp.route("/nexaevent/pengaturan", methods=["GET", "POST"])
def pengaturan():
    if request.method == "GET":
        return jsonify({"pengaturan": dn.pengaturan(), "placeholder": nexaevent.PLACEHOLDER_PESAN})
    d = request.json or {}
    for k in ("fu1_hari", "fu2_hari", "kapasitas_min"):
        if k in d and not str(d[k]).strip().isdigit():
            return jsonify({"ok": False, "error": "Hari follow-up & kapasitas minimal harus angka."}), 400
    lama = dn.pengaturan()
    baru = dn.simpan_pengaturan(d)
    # Aturan venue berubah → nilai ulang semua lead (tanpa scraping ulang).
    if any(lama.get(k) != baru.get(k) for k in ("venue_ketat", "kapasitas_min", "rantai_dikecualikan")):
        dn.nilai_ulang_semua()
    return jsonify({"ok": True, "pengaturan": baru})


# ─── Rencana kunjungan ────────────────────────────────────────────────────────

def _galat(e, kode=400):
    return jsonify({"ok": False, "error": str(e)}), kode


@bp.route("/nexaevent/kunjungan")
def kunjungan_daftar():
    import db_kunjungan as dk
    atur = dk.pengaturan()
    return render_template("nexaevent_kunjungan.html", rencana=dk.daftar_rencana(), atur=atur,
                           kantor_ok=bool(rute.parse_koordinat(atur.get("kantor_lokasi"))),
                           hari_ini=datetime.now().strftime("%Y-%m-%d"), stats=dn.stats())


@bp.route("/nexaevent/kunjungan/daftar.json")
def kunjungan_daftar_json():
    import db_kunjungan as dk
    return jsonify({"rencana": dk.daftar_rencana(sejak=datetime.now().strftime("%Y-%m-%d"))})


@bp.route("/nexaevent/kunjungan/buat", methods=["POST"])
def kunjungan_buat():
    import db_kunjungan as dk
    d = request.json or {}
    try:
        rid = dk.buat_rencana(d)
        n, ditolak = dk.tambah_stop(rid, d.get("keys") or [])
    except ValueError as e:
        return _galat(e)
    return jsonify({"ok": True, "id": rid, "ditambah": n, "ditolak": ditolak,
                    "url": url_for("nexaevent.kunjungan_detail", rid=rid)})


@bp.route("/nexaevent/kunjungan/<int:rid>")
def kunjungan_detail(rid):
    import db_kunjungan as dk
    ren = dk.get_rencana(rid)
    if not ren:
        return render_template("nexaevent_kunjungan.html", rencana=dk.daftar_rencana(),
                               atur=dk.pengaturan(), kantor_ok=False, stats=dn.stats(),
                               hari_ini=datetime.now().strftime("%Y-%m-%d"), galat="Rencana tidak ditemukan.")
    return render_template("nexaevent_kunjungan_detail.html", r=ren,
                           status_stop=nexaevent.STATUS_STOP, opsi_kota=dn.nilai_unik("kota"),
                           opsi_segmen=dn.nilai_unik("segmen"), stats=dn.stats(),
                           hasil_kunjungan=list(dk.HASIL_KUNJUNGAN),
                           opsi_kategori=nexaevent.NAMA_KATEGORI)


@bp.route("/nexaevent/kunjungan/<int:rid>/ubah", methods=["POST"])
def kunjungan_ubah(rid):
    import db_kunjungan as dk
    try:
        dk.ubah_rencana(rid, request.json or {})
    except ValueError as e:
        return _galat(e)
    return jsonify({"ok": True})


@bp.route("/nexaevent/kunjungan/<int:rid>/hapus", methods=["POST"])
def kunjungan_hapus(rid):
    import db_kunjungan as dk
    dk.hapus_rencana(rid)
    return jsonify({"ok": True, "url": url_for("nexaevent.kunjungan_daftar")})


@bp.route("/nexaevent/kunjungan/<int:rid>/tambah", methods=["POST"])
def kunjungan_tambah(rid):
    import db_kunjungan as dk
    try:
        n, ditolak = dk.tambah_stop(rid, (request.json or {}).get("keys") or [])
    except ValueError as e:
        return _galat(e)
    return jsonify({"ok": True, "ditambah": n, "ditolak": ditolak})


@bp.route("/nexaevent/kunjungan/<int:rid>/library")
def kunjungan_library(rid):
    import db_kunjungan as dk
    a = request.args
    rows = dk.library(rid, q=a.get("q", "").strip(), kota=a.get("kota", ""), segmen=a.get("segmen", ""),
                      hanya_belum=a.get("semua") != "1", kontak_status=a.get("kontak", ""))
    kolom = ("place_key", "nama_bisnis", "segmen", "kota", "alamat", "rating", "jumlah_ulasan",
             "bintang", "jarak_km", "punya_lokasi", "nomor_wa", "kelayakan_venue", "status_leads",
             "sumber", "threads_followers")
    return jsonify({"vendor": [{k: r.get(k) for k in kolom} for r in rows]})


@bp.route("/nexaevent/kunjungan/<int:rid>/manual", methods=["POST"])
def kunjungan_manual(rid):
    import db_kunjungan as dk
    try:
        hasil = dk.tambah_vendor_manual(rid, request.json or {})
    except ValueError as e:
        return _galat(e)
    return jsonify({"ok": True, **hasil})


@bp.route("/nexaevent/kunjungan/meeting", methods=["POST"])
def kunjungan_meeting():
    """Set meeting dari halaman Siap Dihubungi → masuk rencana kunjungan tanggal itu."""
    import db_kunjungan as dk
    d = request.json or {}
    try:
        hasil = dk.set_meeting(d.get("place_key"), d.get("tanggal"), d.get("jam"),
                               durasi=d.get("durasi"), catatan=d.get("catatan"),
                               petugas=d.get("petugas") or "", rid=d.get("rid"))
    except ValueError as e:
        return _galat(e)
    return jsonify({"ok": True, **hasil})


@bp.route("/nexaevent/kunjungan/meeting/batal", methods=["POST"])
def kunjungan_meeting_batal():
    import db_kunjungan as dk
    return jsonify({"ok": True, "dibatalkan": dk.batal_meeting((request.json or {}).get("place_key"))})


@bp.route("/nexaevent/kunjungan/<int:rid>/susun", methods=["POST"])
def kunjungan_susun(rid):
    import db_kunjungan as dk
    try:
        ren = dk.susun(rid, optimalkan=(request.json or {}).get("optimalkan", True) is not False)
    except ValueError as e:
        return _galat(e)
    return jsonify({"ok": True, "hasil": ren["hasil"]})


@bp.route("/nexaevent/kunjungan/<int:rid>/urut", methods=["POST"])
def kunjungan_urut(rid):
    import db_kunjungan as dk
    ids = [int(x) for x in (request.json or {}).get("stop_ids") or []]
    dk.urut_manual(rid, ids)
    try:
        dk.susun(rid, optimalkan=False)
    except ValueError as e:
        return _galat(e)
    return jsonify({"ok": True})


@bp.route("/nexaevent/kunjungan/stop/<int:sid>", methods=["POST"])
def kunjungan_stop_ubah(sid):
    import db_kunjungan as dk
    try:
        ubah = dk.ubah_stop(sid, request.json or {})
    except ValueError as e:
        return _galat(e)
    return jsonify({"ok": True, "ubah": ubah})


@bp.route("/nexaevent/kunjungan/stop/<int:sid>/hapus", methods=["POST"])
def kunjungan_stop_hapus(sid):
    import db_kunjungan as dk
    dk.hapus_stop(sid)
    return jsonify({"ok": True})


@bp.route("/nexaevent/kunjungan/stop/<int:sid>/pesan")
def kunjungan_stop_pesan(sid):
    import db_kunjungan as dk
    try:
        return jsonify({"ok": True, **dk.pesan_stop(sid, request.args.get("jenis") or "janji")})
    except ValueError as e:
        return _galat(e, 404)


@bp.route("/nexaevent/kunjungan/pengaturan", methods=["GET", "POST"])
def kunjungan_pengaturan():
    import db_kunjungan as dk
    from scrapers import rute
    if request.method == "GET":
        return jsonify({"pengaturan": dk.pengaturan(), "placeholder": dk.PLACEHOLDER_KUNJUNGAN})
    d = request.json or {}
    if d.get("kantor_lokasi") and not rute.parse_koordinat(d["kantor_lokasi"]):
        return _galat("Lokasi kantor tidak terbaca. Tempel link Google Maps atau koordinat \"-6.2,106.8\".")
    for k in ("jam_mulai", "jam_selesai"):
        if k in d and d[k] and rute.ke_menit(d[k]) is None:
            return _galat("Jam harus berformat 09:00.")
    return jsonify({"ok": True, "pengaturan": dk.simpan_pengaturan(d)})


@bp.route("/nexaevent/kunjungan/<int:rid>/excel")
def kunjungan_excel(rid):
    """Itinerary satu hari sebagai Excel (untuk dicetak / dibagikan ke tim lapangan)."""
    import db_kunjungan as dk
    import pandas as pd
    from flask import send_file
    ren = dk.get_rencana(rid)
    if not ren:
        return _galat("Rencana tidak ditemukan", 404)
    baris = [{"No": i, "Vendor": s.get("nama_bisnis"), "Kategori": s.get("segmen"),
              "Status janji": s.get("status"), "Jam janji": s.get("jam_janji") or "",
              "Perkiraan tiba": s.get("tiba") or "", "Mulai": s.get("mulai") or "",
              "Selesai": s.get("selesai") or "", "Tempuh (menit)": s.get("tempuh_menit"),
              "Jarak (km)": s.get("km"), "WA": s.get("nomor_wa"), "Alamat": s.get("alamat") or "",
              "Bintang": s.get("rating"), "Lokasi": s.get("maps"), "Catatan": s.get("catatan") or ""}
             for i, s in enumerate(ren["stops"], start=1)]
    from pathlib import Path
    out = Path(__file__).resolve().parent / "output" / f"nexaevent-kunjungan_{ren['tanggal']}_{rid}.xlsx"
    out.parent.mkdir(exist_ok=True)
    with pd.ExcelWriter(out, engine="xlsxwriter") as w:
        pd.DataFrame(baris).to_excel(w, index=False, sheet_name="Rute")
        ws = w.sheets["Rute"]
        for i, lebar in enumerate((4, 30, 22, 18, 10, 13, 8, 8, 13, 10, 15, 45, 8, 40, 30)):
            ws.set_column(i, i, lebar)
        ring = (ren.get("hasil") or {}).get("ringkasan") or {}
        info = pd.DataFrame([
            ("Rencana", ren.get("nama")), ("Tanggal", f"{ren['hari']}, {ren['tanggal_teks']}"),
            ("Petugas", ren.get("petugas")), ("Titik awal", ren.get("awal_label")),
            ("Mulai", ring.get("mulai")), ("Selesai", ring.get("selesai")),
            ("Total jarak (km)", ring.get("km")), ("Total tempuh (menit)", ring.get("tempuh_menit"))]
            + [(f"Link rute {i + 1}", u) for i, u in enumerate((ren.get("hasil") or {}).get("links") or [])],
            columns=["Info", "Nilai"])
        info.to_excel(w, index=False, sheet_name="Ringkasan")
        w.sheets["Ringkasan"].set_column(0, 0, 22)
        w.sheets["Ringkasan"].set_column(1, 1, 90)
    return send_file(out, as_attachment=True, download_name=out.name)
