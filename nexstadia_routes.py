"""
nexstadia_routes.py — Grup menu "NEXSTADIA" (PT Nexa Teknologi Group).

Scraper, CRM, analitik pasar, export, dan template pesan WA/email untuk calon
pengguna Nexstadia: pemilik venue olahraga (padel, futsal, mini soccer,
badminton, biliar, sport center, ...) plus mitra turnamen, klub, sponsor, dan
kontraktor lapangan. Seluruh datanya tinggal di data/nexstadia.db (lihat
db.ruang), terpisah dari lead klien website & komponen.

Helper job (_new_job/_jalankan) disuntikkan oleh app.py lewat `pasang()` —
modul ini TIDAK mengimpor app (lihat catatan di komponen_routes.py).
"""
import json
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

from flask import Blueprint, jsonify, render_template, request, url_for

import ai_routes
import db
import db_nexstadia as dn
import ekspor
from scrapers import kontak, nexstadia

bp = Blueprint("nexstadia", __name__)
_job = {"baru": None, "jalankan": None, "berjalan": None}
JENIS_JOB = "nexstadia"

DATA_DIR = Path(__file__).resolve().parent / "data"


def pasang(app, new_job, jalankan, berjalan):
    _job.update(baru=new_job, jalankan=jalankan, berjalan=berjalan)
    with db.ruang(dn.RUANG):
        db.init_db()
    dn.bersihkan_tertunda()
    app.register_blueprint(bp)


# ─── Scraper ──────────────────────────────────────────────────────────────────

@bp.route("/api/keywords-nexstadia")
def api_keywords():
    with open(DATA_DIR / "keywords_nexstadia.json", encoding="utf-8") as f:
        return jsonify(json.load(f))


@bp.route("/nexstadia")
def halaman_scraper():
    with open(DATA_DIR / "keywords_nexstadia.json", encoding="utf-8") as f:
        paket = json.load(f).get("paket_sweep") or []
    return render_template("nexstadia.html", stats=dn.stats(), paket_sweep=paket,
                           mode_kontak=kontak.LABEL_MODE)


def _tolak_bila_berjalan():
    jid = _job["berjalan"](JENIS_JOB)
    if jid:
        return jsonify({"ok": False, "job_id": jid,
                        "error": "Masih ada scraping Nexstadia yang berjalan — tunggu "
                                 "selesai atau tekan Stop dulu."}), 409
    return None


@bp.route("/nexstadia/run", methods=["POST"])
def run():
    from scrapers.gmaps import run_scrape_nexstadia
    tolak = _tolak_bila_berjalan()
    if tolak:
        return tolak
    job_id = _job["baru"]()
    _job["jalankan"](job_id, run_scrape_nexstadia, request.json or {},
                     "Scraping Nexstadia", jenis=JENIS_JOB)
    return jsonify({"job_id": job_id})


@bp.route("/nexstadia/terputus")
def terputus():
    with db.ruang(dn.RUANG):
        run = db.run_terputus_terakhir()
    if not run:
        return jsonify({"ada": False})
    return jsonify({"ada": True, "run_id": run["run_id"],
                    "mulai_pada": run.get("mulai_pada"),
                    "target_selesai": run.get("target_index"),
                    "total_target": run.get("total_target"),
                    "sisa_target": run.get("sisa_target"),
                    "jumlah_lead": run.get("jumlah_lead")})


@bp.route("/nexstadia/lanjutkan", methods=["POST"])
def lanjutkan():
    body = request.json or {}
    with db.ruang(dn.RUANG):
        run = db.run_get(body.get("run_id"))
    if not run:
        return jsonify({"ok": False, "error": "Run tidak ditemukan"}), 404
    params = dict(run.get("params") or {})
    semua = params.get("search_targets") or []
    sudah = int(run.get("target_index") or 0)
    sisa = semua[sudah:]
    if not sisa:
        return jsonify({"ok": False,
                        "error": "Run ini sudah menyelesaikan semua targetnya"}), 400
    params.update(search_targets=sisa, _run_id=run["run_id"], _offset_target=sudah,
                  _total_target=int(run.get("total_target") or len(semua)))
    if body.get("apify_proxy_token"):
        params["apify_proxy_token"] = body["apify_proxy_token"]
    from scrapers.gmaps import run_scrape_nexstadia
    tolak = _tolak_bila_berjalan()
    if tolak:
        return tolak
    job_id = _job["baru"]()
    _job["jalankan"](job_id, run_scrape_nexstadia, params,
                     "Lanjutan scraping Nexstadia", jenis=JENIS_JOB)
    return jsonify({"ok": True, "job_id": job_id, "sisa_target": len(sisa)})


# ─── CRM ──────────────────────────────────────────────────────────────────────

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
        "q": s("q"), "segmen": s("segmen"), "tier": s("tier"), "cabor": s("cabor"),
        "status_booking": s("booking"), "paket_rekomendasi": s("paket"),
        "pesaing": s("pesaing"), "hanya_venue": a.get("venue") == "1",
        "area_pencarian": s("area"), "kota": s("kota"), "status": s("status"),
        "kontak": s("kontak"), "website": s("website"), "skor_min": skor_min,
        "kanal": s("kanal"),
        "tab": tab if tab and tab != "semua" else None,
        "follow_up": a.get("fu") == "1", "run": s("run"),
        "bd": s("bd"), "siap": a.get("siap") == "1",
        "ai": s("ai"), "hasil_kontak": s("hasil_kontak"),
    }


def _halaman(nilai):
    try:
        return max(int(nilai or 1), 1)
    except (TypeError, ValueError):
        return 1


@bp.route("/nexstadia/leads")
def leads():
    f = _filter()
    urut = request.args.get("urut") or ("dihubungi" if f["tab"] == "sudah" else "skor")
    per = 50
    hal = _halaman(request.args.get("hal"))
    rows, total = dn.query(f, urut=urut, limit=per, offset=(hal - 1) * per)
    for r in rows:
        r["nomor_wa"] = kontak.nomor_wa(r)
        r["email_semua"] = kontak.email_semua(r)
        r["cabor_label"] = [nexstadia.LABEL_CABOR.get(c.strip(), c.strip())
                            for c in str(r.get("cabor") or "").split(",") if c.strip()]
        r["tahan_kontak"] = nexstadia.alasan_tahan_kontak(r)
        r["disetujui"] = nexstadia.sudah_disetujui(r)
        ai_routes.siapkan_baris(r)
    total_hal = max((total + per - 1) // per, 1)
    opsi_segmen = dn.nilai_unik("segmen")
    opsi_kota = dn.nilai_unik("kota")
    target = [
        ai_routes.pilih("tab", "Status kontak", [
            ("belum", "Belum dikontak"), ("sudah", "Sudah dikontak"),
            ("fu", "Follow-up hari ini"), ("dipin", "Dipin")]),
        ai_routes.kontak_target(),
        ai_routes.pilih("segmen", "Segmen", opsi_segmen),
        ai_routes.pilih("kota", "Kota", opsi_kota),
        ai_routes.pilih("booking", "Cara booking", nexstadia.STATUS_BOOKING),
        ai_routes.pilih("tier", "Prioritas", nexstadia.URUTAN_TIER, lebar=3),
        ai_routes.angka("skor_min", "Skor min", lebar=3),
    ]
    return render_template(
        "nexstadia_leads.html", leads=rows, total=total, halaman=hal,
        total_halaman=total_hal, f=f, urut=urut,
        args={k: v for k, v in request.args.items() if k != "hal"},
        tabs=dn.tab_leads(), tab_aktif=f["tab"] or "semua", jumlah_tab=dn.hitung_tab(f),
        tim_bd=dn.tim_bd(),
        opsi_bd=list(dict.fromkeys([b["nama"] for b in dn.tim_bd()] + dn.nilai_unik("bd"))),
        bd_kosong=dn.BD_KOSONG,
        opsi_segmen=opsi_segmen, opsi_tier=nexstadia.URUTAN_TIER,
        opsi_area=dn.nilai_unik("area_pencarian"), opsi_kota=opsi_kota,
        opsi_booking=nexstadia.STATUS_BOOKING, opsi_paket=nexstadia.PAKET,
        opsi_cabor=dn.cabor_unik(),
        opsi_pesaing=[p[0] for p in nexstadia.PLATFORM_PESAING if p[0] != "Nexstadia"],
        opsi_status=nexstadia.STATUS_PILIHAN, stats=dn.stats(),
        opsi_segmen_edit=nexstadia.NAMA_SEGMEN,
        **ai_routes.konteks("nexstadia", target, ("q", "area", "run", "cabor", "paket", "pesaing",
                                                  "venue", "bd", "kanal", "ai", "website")),
    )


@bp.route("/nexstadia/status", methods=["POST"])
def status():
    d = request.json or {}
    if not d.get("place_key"):
        return jsonify({"ok": False, "error": "place_key kosong"}), 400
    if d.get("status") is not None and d["status"] not in nexstadia.STATUS_PILIHAN:
        return jsonify({"ok": False, "error": "Status tidak dikenal"}), 400
    # Pengaman tim: lead milik BD lain tidak diubah tanpa konfirmasi, dan lead
    # tanpa pemilik otomatis jadi milik BD yang pertama kali menghubunginya.
    saya = str(d.get("saya") or request.args.get("saya") or "").strip()
    lama = dn.get(d["place_key"])
    if not lama:
        return jsonify({"ok": False, "error": "Lead tidak ditemukan"}), 404
    # Pengaman utama: lead harus disetujui user/BD sebelum ditandai dihubungi.
    if d.get("status") in nexstadia.STATUS_KIRIM:
        tahan = nexstadia.alasan_tahan_kontak(lama)
        if tahan:
            return jsonify({"ok": False, "perlu_review": True, "error": tahan,
                            "status": lama.get("status_leads") or nexstadia.STATUS_BELUM}), 409
    paksa = bool(d.get("paksa")) or request.args.get("paksa") == "1"
    if saya and lama.get("bd") and lama["bd"] != saya and not paksa:
        return jsonify({"ok": False, "bentrok": lama["bd"],
                        "error": f"Lead ini dipegang {lama['bd']}. Koordinasikan dulu "
                                 "supaya venue tidak dihubungi dua BD."}), 409
    if saya and not lama.get("bd") and d.get("status") not in (None, nexstadia.STATUS_BELUM):
        dn.klaim_bd([d["place_key"]], saya)
    row = dn.update_crm(d["place_key"], status=d.get("status"),
                        catatan=d.get("catatan"),
                        tanggal_follow_up=d.get("tanggal_follow_up"),
                        nama_pic=d.get("nama_pic"))
    if not row:
        return jsonify({"ok": False, "error": "Lead tidak ditemukan"}), 404
    return jsonify({"ok": True, "status": row.get("status_leads"),
                    "tanggal_follow_up": row.get("tanggal_follow_up") or "",
                    "tanggal_dihubungi": row.get("tanggal_dihubungi") or "",
                    "bd": row.get("bd") or ""})


# ─── Review manusia, LinkedIn, izin WA ───────────────────────────────────────

@bp.route("/nexstadia/review", methods=["POST"])
def review():
    d = request.json or {}
    keys = d.get("keys") or ([d["place_key"]] if d.get("place_key") else [])
    if not keys:
        return jsonify({"ok": False, "error": "Pilih minimal satu lead."}), 400
    oleh = str(d.get("oleh") or "").strip()
    if not oleh and d.get("status") != nexstadia.REVIEW_BELUM:
        return jsonify({"ok": False, "error": "Isi nama Anda di kolom \"Saya BD\" dulu, supaya "
                                              "tercatat siapa yang mereview."}), 400
    try:
        hasil = dn.review(keys, d.get("status"), d.get("catatan"), oleh)
    except ValueError as e:
        return jsonify({"ok": False, "error": str(e)}), 400
    return jsonify({"ok": True, **hasil})


def _tautan_cari(row):
    """Tautan pencarian PIC. Hanya dibuka user di tab baru; aplikasi tidak mengambil isinya."""
    nama = str(row.get("nama_sapaan") or row.get("nama_bisnis") or "").strip()
    return {
        "linkedin": "https://www.linkedin.com/search/results/people/?keywords=" + quote(nama),
        "google": "https://www.google.com/search?q="
                  + quote(f'site:linkedin.com "{nama}" (owner OR founder OR manager)'),
    }


@bp.route("/nexstadia/linkedin/<path:place_key>")
def linkedin(place_key):
    """Isi popup LinkedIn: tautan cari PIC, draf undangan, dan pesan setelah diterima."""
    row = dn.get(place_key)
    if not row:
        return jsonify({"ok": False, "error": "Lead tidak ditemukan"}), 404
    tahan = nexstadia.alasan_tahan_kontak(row)
    if tahan:
        return jsonify({"ok": False, "perlu_review": True, "error": tahan}), 409
    bagian = nexstadia.isi_pesan(row, dn.pengaturan())
    return jsonify({
        "ok": True, "nama": row.get("nama_bisnis"), "cari": _tautan_cari(row),
        "nama_pic": row.get("nama_pic") or "", "linkedin_pic": row.get("linkedin_pic") or "",
        "undangan": bagian["li_undangan"], "pesan": bagian["li_pesan"],
        "batas": {"undangan": nexstadia.BATAS_PESAN["li_undangan"],
                  "pesan": nexstadia.BATAS_PESAN["li_pesan"]},
        "status": row.get("status_leads") or nexstadia.STATUS_BELUM,
    })


@bp.route("/nexstadia/linkedin", methods=["POST"])
def simpan_linkedin():
    d = request.json or {}
    if not d.get("place_key") or not dn.get(d["place_key"]):
        return jsonify({"ok": False, "error": "Lead tidak ditemukan"}), 404
    try:
        row = dn.simpan_pic(d["place_key"], d.get("nama_pic"), d.get("linkedin_pic"))
    except ValueError as e:
        return jsonify({"ok": False, "error": str(e)}), 400
    return jsonify({"ok": True, "nama_pic": row.get("nama_pic") or "",
                    "linkedin_pic": row.get("linkedin_pic") or ""})


@bp.route("/nexstadia/izin-wa", methods=["POST"])
def izin_wa():
    d = request.json or {}
    if not d.get("place_key") or not dn.get(d["place_key"]):
        return jsonify({"ok": False, "error": "Lead tidak ditemukan"}), 404
    return jsonify({"ok": True, "izin_wa": dn.set_izin_wa(d["place_key"], bool(d.get("izin")),
                                                          d.get("oleh"))})


@bp.route("/nexstadia/bd", methods=["POST"])
def klaim_bd():
    """Serahkan lead terpilih ke satu BD (bd kosong = lepaskan)."""
    d = request.json or {}
    keys = d.get("keys") or []
    if not keys:
        return jsonify({"ok": False, "error": "Pilih minimal satu lead."}), 400
    bd = str(d.get("bd") or "").strip()
    if bd:
        dn.tambah_bd(bd)   # nama BD baru yang diketik manual ikut terdaftar
    n, bentrok = dn.klaim_bd(keys, bd, paksa=bool(d.get("paksa")))
    return jsonify({"ok": True, "jumlah": n, "bentrok": bentrok})


@bp.route("/nexstadia/bd/tambah", methods=["POST"])
def tambah_bd():
    """Tambah nama BD yang diketik manual ke daftar tim."""
    d = request.json or {}
    if not str(d.get("nama") or "").strip():
        return jsonify({"ok": False, "error": "Nama BD kosong."}), 400
    return jsonify({"ok": True, "tim": dn.tambah_bd(d.get("nama"), d.get("wa"), d.get("email"))})


@bp.route("/nexstadia/bd/bagi", methods=["POST"])
def bagi_bd():
    """Bagi rata lead Siap BD yang belum punya BD (sesuai filter aktif)."""
    d = request.json or {}
    bds = d.get("bds") or [b["nama"] for b in dn.tim_bd()]
    if not bds:
        return jsonify({"ok": False, "error": "Isi daftar tim BD dulu di Pengaturan."}), 400
    try:
        batas = max(int(d.get("batas") or 0), 0)
    except ValueError:
        batas = 0
    beban = dn.bagi_rata(bds, _filter(d.get("filter") or {}), batas=batas)
    return jsonify({"ok": True, "pembagian": beban, "total": sum(beban.values())})


@bp.route("/nexstadia/saring", methods=["POST"])
def saring():
    """Jalankan ulang saringan Siap BD (termasuk cek MX email)."""
    if _job["berjalan"](JENIS_JOB):
        return jsonify({"ok": False, "error": "Tunggu scraping selesai dulu."}), 409
    return jsonify({"ok": True, **dn.saring_kualitas(cek_email=True)})


@bp.route("/nexstadia/panduan")
def panduan():
    atur = dn.pengaturan()
    return render_template("nexstadia_panduan.html", stats=dn.stats(), tim_bd=dn.tim_bd(),
                           skor_min=atur.get("skor_min_siap"),
                           fu1=atur.get("fu1_hari"), fu2=atur.get("fu2_hari"))


@bp.route("/nexstadia/pin", methods=["POST"])
def pin():
    d = request.json or {}
    keys = d.get("keys") or ([d["place_key"]] if d.get("place_key") else [])
    if not keys:
        return jsonify({"ok": False, "error": "Pilih minimal satu lead."}), 400
    n = dn.set_pin(keys, bool(d.get("dipin", True)))
    return jsonify({"ok": True, "jumlah": n, "dipin": bool(d.get("dipin", True))})


@bp.route("/nexstadia/detail/<path:place_key>")
def detail(place_key):
    row = dn.get(place_key)
    if not row:
        return jsonify({"error": "Lead tidak ditemukan"}), 404
    with db.ruang(dn.RUANG):
        row["perubahan"] = db.perubahan_terbaru(place_key, batas=20)
    return jsonify(row)


def _tolak_input(d, kecuali=None):
    if not str(d.get("nama_bisnis") or "").strip():
        return jsonify({"ok": False, "error": "Nama venue/bisnis wajib diisi."}), 400
    if not kecuali and not any(str(d.get(k) or "").strip()
                               for k in ("telepon", "email", "email_lain", "instagram",
                                         "linkedin_pic")):
        return jsonify({"ok": False, "error": "Isi minimal satu kontak: WhatsApp, email, "
                                              "Instagram, atau LinkedIn PIC."}), 400
    if str(d.get("linkedin_pic") or "").strip() and not dn.rapikan_linkedin(d["linkedin_pic"]):
        return jsonify({"ok": False, "error": "LinkedIn PIC harus alamat profil, mis. "
                                              "https://www.linkedin.com/in/nama"}), 400
    if not d.get("paksa"):
        peringatan = dn.cek_bentrok(d, kecuali=kecuali)
        if peringatan:
            return jsonify({"ok": False, "peringatan": peringatan})
    return None


@bp.route("/nexstadia/tambah", methods=["POST"])
def tambah():
    d = request.json or {}
    tolak = _tolak_input(d)
    if tolak:
        return tolak
    key = dn.tambah_manual(d)
    return jsonify({"ok": True, "place_key": key, "stats": dn.stats()})


@bp.route("/nexstadia/edit", methods=["POST"])
def edit():
    d = request.json or {}
    key = d.get("place_key")
    if not key or not dn.get(key):
        return jsonify({"ok": False, "error": "Lead tidak ditemukan"}), 404
    tolak = _tolak_input(d, kecuali=key)
    if tolak:
        return tolak
    row = dn.edit_lead(key, d)
    return jsonify({"ok": True, "nama": row.get("nama_bisnis")})


@bp.route("/nexstadia/hapus", methods=["POST"])
def hapus():
    d = request.json or {}
    jangan = bool(d.get("jangan_ambil_lagi"))
    if d.get("keys"):
        n = dn.hapus_leads(d["keys"], jangan_ambil_lagi=jangan)
        return jsonify({"ok": True, "terhapus": n, "stats": dn.stats()})
    if (d.get("konfirmasi") or "").strip().upper() != "HAPUS":
        return jsonify({"ok": False, "error": "Ketik HAPUS untuk konfirmasi."}), 400
    if _job["berjalan"](JENIS_JOB):
        return jsonify({"ok": False, "error": "Scraping Nexstadia sedang berjalan. "
                                              "Hentikan atau tunggu selesai dulu."}), 409
    n, lewati = dn.hapus_sesuai_filter(_filter(d.get("filter") or {}),
                                       jangan_ambil_lagi=jangan,
                                       kosongkan_lewati=bool(d.get("kosongkan_lewati")))
    return jsonify({"ok": True, "terhapus": n, "lewati_dikosongkan": lewati,
                    "stats": dn.stats()})


@bp.route("/nexstadia/nilai-ulang", methods=["POST"])
def nilai_ulang():
    """Hitung ulang skor semua lead dengan aturan terbaru (tanpa scraping ulang)."""
    if _job["berjalan"](JENIS_JOB):
        return jsonify({"ok": False, "error": "Tunggu scraping selesai dulu."}), 409
    return jsonify({"ok": True, "jumlah": dn.nilai_ulang_semua(), "stats": dn.stats()})


# ─── Analitik pasar ───────────────────────────────────────────────────────────

@bp.route("/nexstadia/analitik")
def analitik():
    return render_template("nexstadia_analitik.html", a=dn.analitik(), stats=dn.stats(),
                           kinerja_bd=dn.stats_bd(),
                           segmen_venue=[s[0] for s in nexstadia.SEGMEN
                                         if s[0] in nexstadia.SEGMEN_VENUE])


# ─── Export ───────────────────────────────────────────────────────────────────

@bp.route("/nexstadia/export/kolom")
def export_kolom():
    return jsonify(ekspor.katalog("nexstadia"))


@bp.route("/nexstadia/export", methods=["POST"])
def export():
    d = request.json or {}
    f = _filter(d.get("filter") or {})
    if d.get("keys"):
        f = {"keys": d["keys"]}
    f["untuk_export"] = True
    rows, _ = dn.query(f, urut=d.get("urut") or "skor", limit=0)
    ringkasan = {"Diekspor pada": datetime.now().strftime("%d-%m-%Y %H:%M"),
                 "Sumber": "baris terpilih" if d.get("keys") else "filter aktif"}
    nama, n = ekspor.tulis(rows, "nexstadia", d.get("kolom") or [],
                           fmt=d.get("format") or "xlsx", wajib=d.get("wajib") or "",
                           awalan="nexstadia-export", ringkasan=ringkasan)
    if not nama:
        return jsonify({"ok": False, "error": "Tidak ada lead yang cocok — periksa filter "
                                              "atau syarat kontak export."}), 404
    return jsonify({"ok": True, "jumlah": n,
                    "url": url_for("download", filename=nama)})


# ─── Template pesan & pengaturan ─────────────────────────────────────────────

@bp.route("/nexstadia/pesan/<path:place_key>")
def pesan(place_key):
    row = dn.get(place_key)
    if not row:
        return jsonify({"ok": False, "error": "Lead tidak ditemukan"}), 404
    tahan = nexstadia.alasan_tahan_kontak(row)
    if tahan:
        return jsonify({"ok": False, "perlu_review": True, "error": tahan}), 409
    return jsonify({
        "ok": True, "bagian": nexstadia.isi_pesan(row, dn.pengaturan()),
        "urutan": list(nexstadia.URUTAN_PESAN),
        "nama": row.get("nama_bisnis"), "emails": kontak.email_semua(row),
        "nomor_wa": kontak.nomor_wa(row), "wa_link": row.get("whatsapp_link") or "",
        "nama_pic": row.get("nama_pic") or "", "status": row.get("status_leads") or "",
    })


@bp.route("/nexstadia/pengaturan", methods=["GET", "POST"])
def pengaturan():
    if request.method == "GET":
        return jsonify({"pengaturan": dn.pengaturan(),
                        "placeholder": nexstadia.PLACEHOLDER_PESAN})
    d = request.json or {}
    for k in ("fu1_hari", "fu2_hari", "skor_min_siap"):
        if k in d and not str(d[k]).strip().isdigit():
            return jsonify({"ok": False, "error": "Hari follow-up & skor minimal harus angka."}), 400
    lama_min = dn.pengaturan().get("skor_min_siap")
    hasil = dn.simpan_pengaturan(d)
    if hasil.get("skor_min_siap") != lama_min:
        dn.saring_kualitas(cek_email=False)
    return jsonify({"ok": True, "pengaturan": hasil})
