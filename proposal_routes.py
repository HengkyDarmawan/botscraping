"""
proposal_routes.py — Menu "Proposal AI" di bawah NXTG (/nxtg/proposal).

Alur: tempel permintaan klien → AI menyusun draf dari template → orang memeriksa
dan mengisi harga → DOCX + PDF ber-kop NXTG. Menu ini tidak mengirim apa pun ke
klien; balasan untuk klien hanya disiapkan untuk disalin.

Tidak mengimpor `app` (alasan yang sama dengan `dokumen_routes.py`).
"""
from datetime import date

from flask import Blueprint, abort, jsonify, render_template, request, send_file, url_for

import dokumen_db as ddb
import proposal_db as pdb
from scrapers import docx_inti as inti
from scrapers import dokumen_buat as buat
from scrapers import helipod
from scrapers import proposal_ai as ai
from scrapers import proposal_docx
from scrapers import validasi_ai

bp = Blueprint("proposal", __name__, url_prefix="/nxtg/proposal")

FOLDER = inti.BASE_DIR / "output" / "proposal_ai"
MAKS_TEKS = 12_000
MAKS_GAMBAR = 3
MAKS_BYTE_GAMBAR = 3_000_000


def pasang(app):
    pdb.init()
    app.register_blueprint(bp)


def _galat(pesan, kode=400, **lain):
    return jsonify({"ok": False, "error": pesan, **lain}), kode


def _ambil(pid):
    p = pdb.get(pid)
    if not p:
        abort(404)
    return p


def _nxtg():
    """(pengaturan identitas, katalog) dari menu NXTG."""
    with ddb.menu("nxtg"):
        return ddb.pengaturan(), ddb.produk_daftar()


def _sumber(p):
    return "\n".join(m["teks"] for m in pdb.pesan(p["id"]) if m["dari"] in ("klien", "tim"))


def _profil(atur, setelan):
    return setelan["profil"] or str(atur.get("profil_usaha") or "")


def _hitung(p, tanggal=None):
    """(data, total, templat, atur) draf ini; total 0 bila isinya belum bisa dihitung."""
    atur, _ = _nxtg()
    t = pdb.templat().get(p["draf"]["templat"])
    d, tot = ai.hitung(p["draf"], t, atur, tanggal or date.today())
    return d, tot, t, atur


def _keadaan(pid):
    """Semua yang dibutuhkan layar editor sesudah perubahan apa pun."""
    p = _ambil(pid)
    d, tot, t, atur = _hitung(p)
    setelan = pdb.pengaturan()
    temuan = ai.periksa(p["draf"], t, tot["total"], _sumber(p),
                        _profil(atur, setelan) + "\n" + setelan["portofolio"])
    return {
        "id": p["id"], "nomor": p["nomor"], "status": p["status"], "draf": p["draf"],
        "pesan_klien": p["pesan_klien"], "pesan": pdb.pesan(pid), "temuan": temuan,
        "total": tot["total"], "total_teks": inti.rupiah(tot["total"]),
        "jadwal": [{"label": j["label"], "pemicu": j["pemicu"],
                    "nominal": inti.rupiah(j["nominal"])} for j in tot["jadwal"]],
        "basi": bool(p["basi"] and p["docx"]), "diperiksa": p["diperiksa"],
        "docx": url_for("proposal.berkas", pid=pid, jenis="docx") if p["docx"] else "",
        "pdf": url_for("proposal.berkas", pid=pid, jenis="pdf") if p["pdf"] else "",
    }


# ─── Halaman ──────────────────────────────────────────────────────────────────

@bp.route("")
def daftar():
    status = request.args.get("status", "")
    return render_template("proposal.html", proposal=pdb.daftar(status), status=status,
                           pilihan_status=pdb.STATUS, setelan=pdb.pengaturan(), model=ai.MODEL,
                           hari_follow_up=pdb.HARI_FOLLOW_UP)


@bp.route("/baru", methods=["POST"])
def baru():
    pid = pdb.buat()
    return jsonify({"ok": True, "url": url_for("proposal.editor", pid=pid)})


@bp.route("/<int:pid>")
def editor(pid):
    atur, katalog = _nxtg()
    setelan = pdb.pengaturan()
    return render_template("proposal_editor.html", keadaan=_keadaan(pid), templat=pdb.templat(),
                           setelan=setelan, model=ai.MODEL, katalog=katalog,
                           pilihan_status=pdb.STATUS, termin=buat.TERMIN_ITEM,
                           penanda=atur.get("penanda_nama") or "",
                           profil_ada=bool(_profil(atur, setelan)),
                           ttd_ada=buat.ttd_path("nxtg").is_file())


@bp.route("/templat")
def halaman_templat():
    return render_template("proposal_templat.html", templat=pdb.templat())


# ─── Chat ─────────────────────────────────────────────────────────────────────

def _gambar(nilai):
    hasil = []
    for g in (nilai if isinstance(nilai, list) else [])[:MAKS_GAMBAR]:
        g = str(g)
        if g.startswith(("data:image/jpeg;base64,", "data:image/png;base64,")) \
                and len(g) <= MAKS_BYTE_GAMBAR:
            hasil.append(g)
    return hasil


@bp.route("/<int:pid>/chat", methods=["POST"])
def chat(pid):
    p = _ambil(pid)
    b = request.get_json(silent=True) or {}
    dari = "tim" if b.get("dari") == "tim" else "klien"
    teks = str(b.get("teks") or "").strip()
    gambar = _gambar(b.get("gambar"))
    if not teks and not gambar:
        return _galat("Tempel permintaan klien atau tulis arahan dulu.")
    if len(teks) > MAKS_TEKS:
        return _galat(f"Teks terlalu panjang ({inti.angka(len(teks))} huruf). Batasnya "
                      f"{inti.angka(MAKS_TEKS)}.")
    ok, alasan = validasi_ai.siap({**validasi_ai.dk.pengaturan(), "ai_aktif": "1"})
    if not ok:
        return _galat(alasan + " Isi lewat tombol Pengaturan AI di halaman Leads Komponen.")

    atur, katalog = _nxtg()
    setelan, semua = pdb.pengaturan(), pdb.templat()
    pilihan = b.get("templat") if b.get("templat") in semua else ""
    kunci = pilihan or (p["draf"]["templat"] if p["draf"]["templat"] in semua else "")
    model = setelan["ai_model"]
    cfg = {**helipod.konfigurasi(validasi_ai.dk.pengaturan()), "model": model}
    pesan = ai.susun_pesan(p["draf"], [m for m in pdb.pesan(pid)], dari,
                           teks or "(lihat gambar)", {kunci: semua[kunci]} if kunci else semua,
                           katalog, _profil(atur, setelan), gambar)
    try:
        hasil, usage = ai.jalankan(cfg, pesan)
    except helipod.GalatAI as e:
        return _galat(str(e), 502)

    if gambar:
        salinan = ai.rapikan_teks(hasil.get("teks_gambar"), 6000)
        teks = "\n".join(x for x in (teks, f"[Isi gambar] {salinan}" if salinan else
                                     "[Gambar tanpa teks terbaca]") if x)
    pdb.tambah_pesan(pid, dari, teks)
    # Dibaca ulang: selama AI menjawab, orang bisa saja menyunting draf.
    sekarang = _ambil(pid)["draf"]
    draf = ai.gabung(sekarang, hasil["draf"])
    if pilihan or draf["templat"] not in semua:
        draf["templat"] = kunci or "umum"
    teks_tim = "\n".join(m["teks"] for m in pdb.pesan(pid) if m["dari"] == "tim")
    ai.tandai_sumber(draf, katalog, teks_tim, sekarang)
    pdb.tambah_pesan(pid, "ai", ai.rapikan_teks(hasil.get("balasan"), 1500) or "Draf diperbarui.",
                     model, ai.perkiraan_biaya(model, usage))
    kolom = {}
    balasan = ai.rapikan_teks(hasil.get("pesan_klien"), 1500)
    if balasan:
        kolom["pesan_klien"] = balasan
    _simpan(pid, draf, **kolom)
    return jsonify({"ok": True, **_keadaan(pid)})


def _simpan(pid, draf, **kolom):
    atur, _ = _nxtg()
    _, tot = ai.hitung(draf, pdb.templat().get(draf["templat"]), atur, date.today())
    pdb.simpan(pid, draf, total=tot["total"], **kolom)


@bp.route("/<int:pid>/draf", methods=["POST"])
def simpan_draf(pid):
    """Suntingan tangan. Hanya bagian yang dikirim yang berubah."""
    p = _ambil(pid)
    b = request.get_json(silent=True) or {}
    draf = ai.gabung(p["draf"], b.get("draf"))
    if draf["templat"] not in pdb.templat():
        draf["templat"] = p["draf"]["templat"]
    kolom = {"pesan_klien": str(b["pesan_klien"])[:1500]} if "pesan_klien" in b else {}
    if draf == p["draf"] and kolom:
        pdb.simpan(pid, **kolom)
    elif draf != p["draf"]:
        _simpan(pid, draf, **kolom)
    return jsonify({"ok": True, **_keadaan(pid)})


# ─── Berkas & status ──────────────────────────────────────────────────────────

@bp.route("/<int:pid>/buat", methods=["POST"])
def buat_berkas(pid):
    b = request.get_json(silent=True) or {}
    pemeriksa = ai.rapikan_teks(b.get("diperiksa"), 60)
    if not pemeriksa:
        return _galat("Isi nama yang memeriksa proposal ini.")
    p = _ambil(pid)
    hari_ini = date.today()
    d, tot, t, atur = _hitung(p, hari_ini)
    wajib = [x for x in _keadaan(pid)["temuan"] if x["tingkat"] == "wajib"]
    if wajib:
        return _galat("Belum bisa dibuat: " + " ".join(x["pesan"] for x in wajib[:4]))
    kurang = buat.cek_siap(atur, "invoice_layanan")
    if kurang:
        return _galat("Lengkapi dulu Pengaturan Dokumen di Riwayat NXTG: " + ", ".join(kurang))

    setelan = pdb.pengaturan()
    nomor = pdb.terbitkan_nomor(pid, hari_ini)
    try:
        folder = inti.folder_hari(FOLDER, hari_ini)
        nama = proposal_docx.nama_berkas(nomor, d["pelanggan_nama"])
        docx, pdf = folder / f"{nama}.docx", folder / f"{nama}.pdf"
        proposal_docx.buat_docx(
            p["draf"], d, docx, atur=atur, nomor=nomor, total=tot, syarat=ai.syarat(d, t, atur, tot),
            profil=_profil(atur, setelan), ttd=b.get("ttd") is True,
            portofolio=[x.strip() for x in setelan["portofolio"].split("\n") if x.strip()])
    except PermissionError:
        pdb.kembalikan_nomor(pid, p)
        return _galat("Berkas proposal ini sedang dibuka di Word. Tutup dulu, lalu coba lagi.")
    except Exception as e:
        pdb.kembalikan_nomor(pid, p)
        return _galat(f"{type(e).__name__}: {e}")
    hasil = inti.ke_pdf([(docx, pdf)])
    ada_pdf = pdf.exists() and not hasil[docx]
    pdb.simpan(pid, docx=docx.relative_to(FOLDER).as_posix(),
               pdf=pdf.relative_to(FOLDER).as_posix() if ada_pdf else "", basi=0, status="siap",
               tanggal=hari_ini.isoformat(), diperiksa=pemeriksa)
    with ddb.menu("nxtg"):          # supaya muncul di pencarian pelanggan saat membuat invoice
        ddb.pelanggan_simpan({
            "nama": d["pelanggan_nama"], "alamat": d["pelanggan_alamat"], "kota": d["pelanggan_kota"],
            "pic": d["pelanggan_pic"], "jabatan_pic": d["pelanggan_jabatan"],
            "telepon": d["pelanggan_telepon"], "email": d["pelanggan_email"]})
    return jsonify({"ok": True, "peringatan": inti.ringkas_galat_pdf(hasil), **_keadaan(pid)})


@bp.route("/<int:pid>/berkas/<jenis>")
def berkas(pid, jenis):
    p = _ambil(pid)
    if jenis not in ("docx", "pdf") or not p[jenis]:
        abort(404)
    jalur = (FOLDER / p[jenis]).resolve()
    if FOLDER.resolve() not in jalur.parents or not jalur.is_file():
        abort(404)
    return send_file(jalur, as_attachment=request.args.get("lihat") != "1", download_name=jalur.name,
                     max_age=0)


@bp.route("/<int:pid>/status", methods=["POST"])
def status(pid):
    p = _ambil(pid)
    s = (request.get_json(silent=True) or {}).get("status")
    if s not in pdb.STATUS:
        return _galat("Status tidak dikenal.")
    if s in ("siap", "terkirim", "menang") and not p["docx"]:
        return _galat("Buat dulu dokumennya sebelum memakai status ini.")
    if s == "terkirim" and p["basi"]:
        return _galat("Draf berubah sesudah PDF dibuat. Buat ulang PDF sebelum menandai terkirim.")
    kolom = {"tanggal_kirim": date.today().isoformat()} if s == "terkirim" else {}
    pdb.simpan(pid, status=s, **kolom)
    return jsonify({"ok": True, **_keadaan(pid)})


@bp.route("/<int:pid>/invoice")
def invoice(pid):
    """Form invoice NXTG yang sudah terisi dari proposal ini. Belum menyimpan apa pun."""
    import dokumen_routes as dr

    p = _ambil(pid)
    d, tot, _, atur = _hitung(p)
    awal = {**d, "tanggal": date.today().isoformat(),
            "jatuh_tempo": date.fromordinal(date.today().toordinal()
                                            + atur["tempo_hari"]).isoformat(),
            "tempo_hari": atur["tempo_hari"], "perihal": p["draf"]["judul"],
            "tahap_tagih": 1 if len(tot["jadwal"]) > 1 else 0,
            "referensi": f"Proposal No. {p['nomor']}" if p["nomor"] else ""}
    with ddb.menu("nxtg"):
        return render_template("dokumen_form.html", awal=awal, jenis_aktif="invoice_layanan",
                               perbarui=None, induk_id=None, paket=ddb.paket_daftar(),
                               kategori=ddb.produk_kategori(), label_ppn=buat.LABEL_PPN,
                               **dr._konteks())


# ─── Pengaturan & template ────────────────────────────────────────────────────

@bp.route("/pengaturan", methods=["POST"])
def pengaturan():
    b = request.get_json(silent=True) or {}
    if "ai_model" in b and b["ai_model"] not in ai.MODEL:
        return _galat("Model tidak dikenal.")
    try:
        return jsonify({"ok": True, "setelan": pdb.simpan_pengaturan(b)})
    except ValueError as e:
        return _galat(str(e))


@bp.route("/templat/<kunci>", methods=["POST", "DELETE"])
def ubah_templat(kunci):
    try:
        if request.method == "DELETE":
            pdb.kembalikan_templat(kunci)
        else:
            pdb.simpan_templat(kunci, request.get_json(silent=True))
    except ValueError as e:
        return _galat(str(e))
    return jsonify({"ok": True})
