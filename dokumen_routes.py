"""
dokumen_routes.py — Menu "Dokumen & Surat" dan menu "NXTG" (website/hosting/domain).

Membuat surat penawaran, proposal, invoice, surat jalan, BAST, kwitansi, dan
surat pengantar sebagai DOCX + PDF ber-kop NXTG, lengkap dengan nomor urut
otomatis dan total yang terhitung sendiri.

Modul ini TIDAK mengimpor `app` — saat dijalankan sebagai `python app.py`,
modul itu bernama `__main__` dan impor ulang akan membuat objek aplikasi kedua
(alasan yang sama dengan `komponen_routes.py`).

Semua handler POST memakai konvensi proyek ini: JSON masuk, JSON keluar
`{ok: bool, ...}`, tanpa `flash()` — base.html tidak punya
`get_flashed_messages`.
"""
from datetime import date, datetime, timedelta
from pathlib import Path

from flask import (Blueprint, abort, g, jsonify, render_template, request,
                   send_file, url_for)

import db
import dokumen_db as ddb
from scrapers import docx_inti as inti
from scrapers import dokumen_buat as buat

bp = Blueprint("dokumen", __name__)

BASE_DIR = Path(__file__).resolve().parent
OUTPUT_DIR = BASE_DIR / "output"

RUANG_LABEL = {"webdev": "Klien Website", "komponen": "Distributor Komponen"}
KOLOM_IMPOR = ("kode", "nama", "deskripsi", "satuan", "harga", "siklus",
               "kategori")

# Blueprint yang SAMA dipasang dua kali: "dokumen" di /dokumen (Dokumen & Surat)
# dan "nxtg" di /nxtg/dokumen (PT. Nexa Teknologi Group — website & hosting).
# Nama blueprint menentukan menu → database, kop, dan jenis dokumen.
MENU_BLUEPRINT = {"dokumen": "umum", "nxtg": "nxtg"}
PREFIX = {"umum": "", "nxtg": "/nxtg"}


def pasang(app):
    ddb.init()
    app.register_blueprint(bp)
    app.register_blueprint(bp, name="nxtg", url_prefix="/nxtg")


@bp.before_request
def _pilih_menu():
    g._dok_menu = ddb._menu.set(MENU_BLUEPRINT.get(request.blueprint, "umum"))


@bp.teardown_request
def _lepas_menu(_galat=None):
    token = g.pop("_dok_menu", None)
    if token is not None:
        try:
            ddb._menu.reset(token)
        except ValueError:
            pass        # konteks berbeda (mis. galat sebelum before_request)


def _menu():
    return ddb.menu_aktif()


# ─── Halaman ──────────────────────────────────────────────────────────────────

def _konteks():
    m = _menu()
    atur = ddb.pengaturan()
    return {"jenis": buat.daftar_jenis(m), "atur": atur,
            "kurang_pengaturan": buat.cek_siap(atur),
            "stats": ddb.stats(), "menu": m, "menu_label": buat.MENU[m]["label"],
            "P": PREFIX[m], "layanan_pilihan": buat.LAYANAN,
            "spek_pilihan": buat.SPEK, "label_tanpa": buat.LABEL_TANPA,
            "ttd_ada": buat.ttd_path(m).is_file(),
            "termin_pilihan": {k: v["label"] for k, v in buat.TERMIN_ITEM.items()}}


@bp.route("/dokumen")
def riwayat():
    jenis = request.args.get("jenis", "")
    q = request.args.get("q", "").strip()
    dokumen = ddb.dokumen_daftar(jenis, q)
    # Invoice bertermin yang tahap berikutnya belum ditagih → tombol "Tagih
    # pelunasan"; yang sudah punya invoice lanjutan → tautan ke nomornya.
    lanjutan = {x["data"].get("invoice_sebelumnya"): x["nomor"] for x in dokumen
                if x["data"].get("invoice_sebelumnya")}
    for x in dokumen:
        if x["jenis"] == "invoice_layanan":
            x["lanjutan"] = lanjutan.get(x["nomor"])
            x["berikut"] = None if x["lanjutan"] else buat.tahap_berikut(x)
    return render_template("dokumen.html", dokumen=dokumen,
                           total=ddb.dokumen_hitung(jenis, q), filter_jenis=jenis,
                           q=q, label_ppn=buat.LABEL_PPN,
                           teks_bawaan=buat.teks_menu(_menu()), **_konteks())


def _dari_dokumen(lama, jenis_tujuan):
    """
    Isian awal dokumen baru yang diturunkan dari dokumen lain:
    penawaran yang disetujui → invoice, invoice yang dibayar → kwitansi.
    Nomor, tanggal, dan syarat TIDAK ikut — itu milik dokumen asal.
    """
    data = {k: v for k, v in lama["data"].items()
            if k not in ("tanggal", "jatuh_tempo", "syarat", "referensi",
                         "tanggal_referensi")}
    if jenis_tujuan == "kwitansi":
        # `sisa` = yang ditagih dokumen itu: total dikurangi uang muka, atau
        # nominal termin pada invoice bertahap (invoice DP 50% → kwitansi 50%).
        data["jumlah_terima"] = lama["sisa"] if (lama["uang_muka"] or lama["sisa"]) \
            else lama["total"]
        # "DP Pembuatan Website & Hosting abc.com, termin 1 dari 2" — dicetak
        # di kwitansi sebagai "Pembayaran ...".
        hal = lama["hal"] or lama["perihal"]
        if lama["data"].get("tahap_tagih"):
            try:
                t = buat.hitung(lama["data"])
            except ValueError:
                t = None
            if t and t.get("tahap_tagih"):
                n, jadwal = t["tahap_tagih"], t["jadwal"]
                hal = (f"{jadwal[n - 1]['label']} {lama['perihal'] or hal}, "
                       f"termin {n} dari {len(jadwal)}")
        data["peruntukan"] = hal
        data["invoice_nomor"] = lama["nomor"]
        data["invoice_tanggal"] = lama["tanggal"]
    elif lama["jenis"] in ("penawaran", "penawaran_layanan"):
        data["referensi"] = f"Penawaran No. {lama['nomor']}"
        data["tanggal_referensi"] = lama["tanggal"]
        if jenis_tujuan == "invoice_layanan":
            # Penawaran bertermin → invoice pertama menagih tahap 1 (DP).
            try:
                data["tahap_tagih"] = 1 if len(buat.hitung(lama["data"])["jadwal"]) > 1 else 0
            except ValueError:
                data["tahap_tagih"] = 0
    elif lama["jenis"] == "invoice_layanan" and jenis_tujuan == "invoice_layanan":
        # Tombol "Tagih pelunasan": isian sama, tahap berikutnya, belum lunas.
        berikut = buat.tahap_berikut(lama)
        data["tahap_tagih"] = berikut[0] if berikut else 0
        data["status_bayar"] = "belum"
        data["invoice_sebelumnya"] = lama["nomor"]
        for k in ("referensi", "tanggal_referensi"):
            if lama["data"].get(k):
                data[k] = lama["data"][k]
    data.pop("perbarui_id", None)
    return data


@bp.route("/dokumen/baru")
def form_baru():
    m = _menu()
    jenis_menu = buat.MENU[m]["jenis"]
    jenis_aktif = request.args.get("jenis", "")
    if jenis_aktif not in jenis_menu:
        jenis_aktif = jenis_menu[0]
    awal = {"tanggal": date.today().isoformat()}
    atur = ddb.pengaturan()
    awal["ppn_mode"] = atur["ppn_mode"]
    awal["termin"] = atur["termin"]
    awal["waktu_kerja"] = atur["waktu_kerja"]
    awal["garansi"] = atur["garansi"]
    awal["tempo_hari"] = atur["tempo_hari"]
    awal["jatuh_tempo"] = (date.today() + timedelta(days=atur["tempo_hari"])).isoformat()
    if m == "nxtg":
        awal["transaksi"] = "baru"
        awal["layanan"] = []
        # Termasuk/Tidak termasuk sengaja kosong: form mengisinya otomatis
        # dari layanan yang dicentang (buat.cakupan_bawaan via /dokumen/syarat).

    # Prefill dari lead (tombol "Dokumen" di halaman Leads).
    place_key = request.args.get("place_key", "")
    ruang = request.args.get("ruang", "webdev")
    if place_key and ruang in db.RUANG_PATH:
        lead = _lead(ruang, place_key)
        if lead:
            awal.update(lead)

    # Prefill dari dokumen lama (Edit / Duplikat / Revisi / turunan).
    sumber = (request.args.get("edit") or request.args.get("duplikat")
              or request.args.get("revisi") or request.args.get("dari"))
    induk = perbarui = None
    if sumber:
        lama = ddb.dokumen_get(sumber)
        if lama:
            if request.args.get("dari"):
                awal.update(_dari_dokumen(lama, jenis_aktif))
            else:
                awal.update(lama["data"])
            if request.args.get("edit") and lama["jenis"] in jenis_menu:
                # Mode Perbarui: nomor & tanggal dokumen asli dipertahankan.
                perbarui = lama
                jenis_aktif = lama["jenis"]
            else:
                awal["tanggal"] = date.today().isoformat()
            if request.args.get("revisi"):
                induk = lama["id"]
    if awal.get("perihal_auto"):
        awal["perihal"] = ""        # perihal otomatis ikut dihitung ulang
    return render_template("dokumen_form.html", awal=awal,
                           jenis_aktif=jenis_aktif,
                           perbarui=perbarui,
                           induk_id=induk, paket=ddb.paket_daftar(),
                           kategori=ddb.produk_kategori(),
                           label_ppn=buat.LABEL_PPN, **_konteks())


@bp.route("/dokumen/produk")
def halaman_produk():
    return render_template("dokumen_produk.html",
                           produk=ddb.produk_daftar(aktif_saja=False),
                           kategori=ddb.produk_kategori(),
                           siklus=ddb.SIKLUS, paket=ddb.paket_daftar(),
                           **_konteks())


# ─── Pembuatan dokumen ────────────────────────────────────────────────────────

def _lead(ruang, place_key):
    """Data pelanggan dari satu lead, siap dipakai form."""
    with db.ruang(ruang):
        row = db.get(place_key)
    if not row:
        return None
    email = str(row.get("email") or "").strip() or \
        str(row.get("email_lain") or "").split("|")[0].strip()
    return {
        "pelanggan_nama": row.get("nama_bisnis") or "",
        "pelanggan_alamat": row.get("alamat") or "",
        "pelanggan_kota": row.get("kota") or "",
        "pelanggan_pic": row.get("nama_pic") or "",
        "pelanggan_telepon": row.get("telepon") or "",
        "pelanggan_email": email,
        "place_key": place_key,
        "ruang": ruang,
    }


@bp.route("/dokumen/cari-pelanggan")
def cari_pelanggan():
    """Saran pelanggan dari buku pelanggan + kedua ruang lead."""
    q = request.args.get("q", "").strip()
    if len(q) < 2:
        return jsonify({"ok": True, "hasil": []})
    hasil = [{"sumber": "Buku pelanggan", "nama": p["nama"],
              "pelanggan_nama": p["nama"], "pelanggan_alamat": p["alamat"],
              "pelanggan_kota": p["kota"], "pelanggan_pic": p["pic"],
              "pelanggan_jabatan": p["jabatan_pic"],
              "pelanggan_telepon": p["telepon"], "pelanggan_email": p["email"],
              "pelanggan_npwp": p["npwp"]}
             for p in ddb.pelanggan_cari(q, 6)]
    sudah = {h["nama"].lower() for h in hasil}
    for ruang, label in RUANG_LABEL.items():
        with db.ruang(ruang):
            with db._lock:
                baris = db.get_conn().execute(
                    "SELECT place_key, nama_bisnis, alamat, kota, telepon, email, "
                    "email_lain, nama_pic FROM businesses "
                    "WHERE nama_bisnis LIKE ? ORDER BY nama_bisnis LIMIT 6",
                    (f"%{q}%",)).fetchall()
        for r in baris:
            nama = str(r["nama_bisnis"] or "").strip()
            if not nama or nama.lower() in sudah:
                continue
            sudah.add(nama.lower())
            hasil.append({
                "sumber": label, "nama": nama, "pelanggan_nama": nama,
                "pelanggan_alamat": r["alamat"] or "", "pelanggan_kota": r["kota"] or "",
                "pelanggan_pic": r["nama_pic"] or "", "pelanggan_jabatan": "",
                "pelanggan_telepon": r["telepon"] or "",
                "pelanggan_email": (r["email"] or "")
                or str(r["email_lain"] or "").split("|")[0].strip(),
                "pelanggan_npwp": "", "place_key": r["place_key"], "ruang": ruang,
            })
    return jsonify({"ok": True, "hasil": hasil[:12]})


def _folder():
    return buat.folder_menu(_menu())


def _relatif(p):
    return p.relative_to(_folder()).as_posix()


def _url(p):
    return url_for(f"{request.blueprint}.berkas", jalur=_relatif(p))


def _boleh_timpa(lama):
    """
    None bila dokumen boleh diperbarui di tempat, atau alasan penolakannya.

    Kwitansi dan invoice berstatus LUNAS adalah bukti transaksi: setelah hari
    terbitnya hanya boleh direvisi (-R1), supaya salinan yang sudah dipegang
    klien tidak diam-diam berbeda dari arsip kita. Di hari yang sama masih
    boleh ditimpa — itu kasus "baru generate, ternyata salah ketik".
    """
    bukti = lama["jenis"] == "kwitansi" or lama["data"].get("status_bayar") == "lunas"
    if bukti and str(lama.get("dibuat") or "")[:10] != date.today().isoformat():
        return (f"{lama['jenis_label']} {lama['nomor']} sudah berstatus bukti pembayaran "
                f"dan dibuat sebelum hari ini. Pakai 'Simpan sebagai revisi' supaya "
                f"arsipnya tetap sama dengan yang dipegang klien.")
    if lama["status"] != "jadi":
        return f"Dokumen {lama['nomor']} sudah dibatalkan."
    return None


def _buang_berkas_lama(lama, tetap):
    """Hapus DOCX/PDF lama yang namanya berubah (pelanggan/tanggal diganti)."""
    for kunci in ("docx", "pdf"):
        if not lama.get(kunci):
            continue
        p = (_folder() / lama[kunci]).resolve()
        if p in tetap or _folder().resolve() not in p.parents:
            continue
        try:
            p.unlink(missing_ok=True)
        except OSError:
            pass        # sedang dibuka di Word/viewer: biarkan, tidak fatal


@bp.route("/dokumen/buat", methods=["POST"])
def buat_dokumen():
    d = request.get_json(silent=True) or {}
    jenis = d.pop("jenis", "")
    induk_id = d.pop("induk_id", None) or None
    perbarui_id = d.pop("perbarui_id", None) or None
    m = _menu()
    if jenis not in buat.MENU[m]["jenis"]:
        return jsonify({"ok": False, "error": "Jenis dokumen belum dipilih."}), 400

    lama = None
    if perbarui_id:
        lama = ddb.dokumen_get(perbarui_id)
        if not lama:
            return jsonify({"ok": False, "error": "Dokumen yang diperbarui tidak "
                                                  "ditemukan."}), 404
        if lama["jenis"] != jenis:
            return jsonify({"ok": False, "error": f"{lama['nomor']} adalah "
                            f"{lama['jenis_label']}; jenisnya tidak bisa diganti saat "
                            f"diperbarui. Pilih 'Buat dokumen baru'."}), 400
        alasan = _boleh_timpa(lama)
        if alasan:
            return jsonify({"ok": False, "error": alasan}), 400

    atur = ddb.pengaturan()
    kurang = buat.cek_siap(atur, jenis)
    if kurang:
        return jsonify({"ok": False, "error": "Lengkapi dulu Pengaturan Dokumen: "
                                              + ", ".join(kurang),
                        "pengaturan": True}), 400
    try:
        bersih = buat.validasi(jenis, d, m)
        total = buat.hitung(bersih)
    except ValueError as e:
        return jsonify({"ok": False, "error": str(e)}), 400

    if lama:
        dok_id, nomor = lama["id"], lama["nomor"]
    else:
        dok_id, nomor = ddb.mulai_dokumen(jenis, bersih, total, atur, induk_id=induk_id)
    try:
        folder = buat.folder_hari(bersih["tanggal"], m)
        # Nama file dirangkai sebagai teks, BUKAN lewat Path.with_suffix():
        # pelanggan "PT. Lion Wings" membuat with_suffix memperlakukan
        # " Lion Wings" sebagai ekstensi lalu menggantinya, sehingga filenya
        # jadi "SPH 001 - PT.docx".
        nama = buat.nama_berkas(jenis, nomor, bersih)
        info = buat.buat(jenis, bersih, nomor, folder / f"{nama}.docx", atur, menu=m)
    except PermissionError:
        if not lama:
            ddb.batalkan_dokumen(dok_id)
        return jsonify({"ok": False, "error": f"Berkas {nomor} sedang dibuka di Word. "
                                              f"Tutup dulu, lalu klik lagi."}), 400
    except Exception as e:
        # Nomor tidak boleh hangus hanya karena pembuatan berkas gagal. Saat
        # memperbarui, baris & berkas lama dibiarkan utuh.
        if not lama:
            ddb.batalkan_dokumen(dok_id)
        return jsonify({"ok": False, "error": f"{type(e).__name__}: {e}"}), 400

    docx_path = info["docx"]
    pdf_path = folder / f"{nama}.pdf"
    hasil_pdf = inti.ke_pdf([(docx_path, pdf_path)])
    peringatan = " ".join(x for x in (info.get("peringatan") or [])
                          + [inti.ringkas_galat_pdf(hasil_pdf)] if x) or None
    ada_pdf = pdf_path.exists() and not hasil_pdf[docx_path]

    if lama:
        if not ada_pdf:
            # PDF lama tidak boleh tertinggal seolah versi terbaru.
            try:
                pdf_path.unlink(missing_ok=True)
            except OSError:
                pass
        ddb.perbarui_dokumen(dok_id, bersih, total, atur, _relatif(docx_path),
                             _relatif(pdf_path) if ada_pdf else "")
        _buang_berkas_lama(lama, {docx_path.resolve(), pdf_path.resolve()})
    else:
        ddb.selesaikan_dokumen(dok_id, _relatif(docx_path),
                               _relatif(pdf_path) if ada_pdf else "")
    ddb.set_pelanggan(dok_id, ddb.pelanggan_simpan({
        "nama": bersih.get("pelanggan_nama"),
        "alamat": bersih.get("pelanggan_alamat"), "kota": bersih.get("pelanggan_kota"),
        "pic": bersih.get("pelanggan_pic"), "jabatan_pic": bersih.get("pelanggan_jabatan"),
        "telepon": bersih.get("pelanggan_telepon"), "email": bersih.get("pelanggan_email"),
        "npwp": bersih.get("pelanggan_npwp"), "place_key": bersih.get("place_key"),
        "ruang": bersih.get("ruang"),
    }))
    berikut = None
    if jenis == "invoice_layanan" and total.get("tahap_tagih") \
            and total["tahap_tagih"] < len(total["jadwal"]):
        t = total["jadwal"][total["tahap_tagih"]]
        berikut = {"tahap": t["ke"], "label": t["label"],
                   "nominal_teks": inti.rupiah(t["nominal"]),
                   "url": url_for(f"{request.blueprint}.form_baru", dari=dok_id,
                                  jenis="invoice_layanan")}
    return jsonify({"ok": True, "id": dok_id, "nomor": nomor,
                    "diperbarui": bool(lama), "berikut": berikut,
                    "jenis": buat.JENIS[jenis]["label"],
                    "total": info["total"]["total"],
                    "total_teks": inti.rupiah(info["total"]["total"]),
                    "peringatan": peringatan,
                    "docx": _url(docx_path),
                    "pdf": _url(pdf_path) if ada_pdf else ""})


@bp.route("/dokumen/hitung", methods=["POST"])
def hitung_jalan():
    """Rekap total untuk pratinjau di layar — sumber angka yang sama dengan PDF."""
    d = request.get_json(silent=True) or {}
    try:
        t = buat.hitung(d)
    except ValueError as e:
        return jsonify({"ok": False, "error": str(e)}), 400
    baris = [{"jumlah": b["jumlah"],
              "teks": (b.get("label_tanpa") or buat.LABEL_TANPA[0])
              if b["mode_harga"] == "tanpa" else inti.rupiah(b["jumlah"]),
              "termin": b.get("termin")}
             for b in t["baris"]]
    invoice = d.get("jenis") in buat.JENIS and buat.JENIS[d["jenis"]]["judul"] is not None
    rekap = [(a, b) for a, b, _, _ in
             buat.rekap_baris(t, "TOTAL TAGIHAN" if t.get("tahap_tagih") else "TOTAL")]
    return jsonify({"ok": True, "baris": baris,
                    "rekap": [{"label": a, "teks": inti.rupiah(b)} for a, b in rekap],
                    "terbilang": inti.rupiah_kata(t["tagihan"]),
                    "jadwal": [{**j, "nominal_teks": inti.rupiah(j["nominal"])}
                               for j in t["jadwal"]],
                    "tahap": buat.label_tahap(t), "invoice": invoice})


def _pratinjau_data(d):
    """Normalkan isian form setengah jadi untuk pratinjau (tanpa wajib-wajiban)."""
    d = dict(d)
    for kunci in buat.KUNCI_TANGGAL:
        try:
            d[kunci] = buat.ke_tanggal(d.get(kunci)) if d.get(kunci) else None
        except ValueError:
            d[kunci] = None
    d["tanggal"] = d.get("tanggal") or date.today()
    return buat._validasi_layanan(d)


@bp.route("/dokumen/syarat", methods=["POST"])
def syarat_pratinjau():
    """
    S&K yang akan dicetak + Termasuk/Tidak termasuk bawaan + perihal otomatis,
    untuk isian form saat ini. Satu sumber dengan dokumen jadi, jadi daftar yang
    dicentang di layar = yang tercetak.
    """
    d = request.get_json(silent=True) or {}
    jenis = d.get("jenis") if d.get("jenis") in buat.JENIS else "penawaran_layanan"
    atur = ddb.pengaturan()
    try:
        data = _pratinjau_data(d)
        grup = buat.syarat_layanan_grup(data, atur)
    except ValueError as e:
        return jsonify({"ok": False, "error": str(e)}), 400
    ya, tidak = buat.cakupan_bawaan(data.get("layanan"), atur)
    return jsonify({"ok": True,
                    "grup": [{"judul": j, "butir": b} for j, b in grup],
                    "termasuk": ya, "tidak_termasuk": tidak,
                    "perihal": buat.perihal_otomatis(data, jenis),
                    "awalan_hal": buat.awalan_hal(jenis, data)})


# ─── Tanda tangan digital ─────────────────────────────────────────────────────

@bp.route("/dokumen/ttd", methods=["GET", "POST", "DELETE"])
def ttd():
    """
    PNG tanda tangan milik menu ini (digambar sekali di Pengaturan).

    POST {png: "data:image/png;base64,..."}. Gambar sudah dipangkas & diperkecil
    di browser; di sini hanya diperiksa benar-benar PNG dan ukurannya wajar.
    """
    jalur = buat.ttd_path(_menu())
    if request.method == "GET":
        if not jalur.is_file():
            abort(404)
        r = send_file(jalur, mimetype="image/png", max_age=0)
        r.headers["Cache-Control"] = "no-store"
        return r
    if request.method == "DELETE":
        jalur.unlink(missing_ok=True)
        return jsonify({"ok": True})
    import base64
    teks = str((request.get_json(silent=True) or {}).get("png") or "")
    awalan = "data:image/png;base64,"
    if not teks.startswith(awalan):
        return jsonify({"ok": False, "error": "Data tanda tangan bukan gambar PNG."}), 400
    try:
        isi = base64.b64decode(teks[len(awalan):], validate=True)
    except ValueError:
        return jsonify({"ok": False, "error": "Data tanda tangan rusak."}), 400
    if not isi.startswith(b"\x89PNG\r\n\x1a\n") or len(isi) > 2_000_000:
        return jsonify({"ok": False, "error": "Gambar tanda tangan tidak sah atau "
                                              "terlalu besar."}), 400
    jalur.parent.mkdir(parents=True, exist_ok=True)
    sementara = jalur.with_name(jalur.name + ".baru")
    sementara.write_bytes(isi)
    try:
        lebar, tinggi = buat.ukuran_png(sementara)
    except ValueError as e:
        sementara.unlink(missing_ok=True)
        return jsonify({"ok": False, "error": str(e)}), 400
    if not (10 <= lebar <= 4000 and 10 <= tinggi <= 4000):
        sementara.unlink(missing_ok=True)
        return jsonify({"ok": False, "error": "Ukuran gambar tanda tangan tidak wajar."}), 400
    sementara.replace(jalur)
    return jsonify({"ok": True})


@bp.route("/dokumen/<int:dok_id>")
def detail(dok_id):
    d = ddb.dokumen_get(dok_id)
    if not d:
        return jsonify({"ok": False, "error": "Dokumen tidak ditemukan"}), 404
    for kunci in ("docx", "pdf"):
        if d[kunci]:
            p = _folder() / d[kunci]
            d[kunci + "_url"] = _url(p) if p.is_file() else ""
        else:
            d[kunci + "_url"] = ""
    return jsonify({"ok": True, "dokumen": d})


@bp.route("/dokumen/hapus", methods=["POST"])
def hapus():
    d = request.get_json(silent=True) or {}
    dok = ddb.dokumen_get(d.get("id"))
    if not dok:
        return jsonify({"ok": False, "error": "Dokumen tidak ditemukan"}), 404
    ddb.dokumen_hapus(dok["id"])
    return jsonify({"ok": True, "catatan": f"Dokumen {dok['nomor']} dibatalkan. "
                                           "Catatannya disimpan; nomornya tidak dipakai ulang."})


@bp.route("/dokumen/berkas/<path:jalur>")
def berkas(jalur):
    """Unduh dari folder keluaran menu ini — jalur di luar folder itu ditolak."""
    akar = _folder().resolve()
    calon = (akar / jalur).resolve()
    if akar not in calon.parents or not calon.is_file():
        abort(404)
    return send_file(calon, as_attachment=request.args.get("lihat") != "1",
                     download_name=calon.name)


# ─── Pengaturan ───────────────────────────────────────────────────────────────

@bp.route("/dokumen/pengaturan", methods=["GET", "POST"])
def pengaturan():
    if request.method == "POST":
        atur = ddb.simpan_pengaturan(request.get_json(silent=True) or {})
    else:
        atur = ddb.pengaturan()
    return jsonify({"ok": True, "atur": atur, "kurang": buat.cek_siap(atur),
                    "wajib": list(buat.WAJIB_PENGATURAN)
                    + list(buat.WAJIB_PENGATURAN_BAYAR)})


# ─── Katalog produk ───────────────────────────────────────────────────────────

@bp.route("/dokumen/produk/cari")
def produk_cari():
    return jsonify({"ok": True,
                    "hasil": ddb.produk_daftar(q=request.args.get("q", "").strip(),
                                               kategori=request.args.get("kategori", ""),
                                               limit=30)})


@bp.route("/dokumen/produk/simpan", methods=["POST"])
def produk_simpan():
    try:
        p = ddb.produk_simpan(request.get_json(silent=True) or {})
    except ValueError as e:
        return jsonify({"ok": False, "error": str(e)}), 400
    return jsonify({"ok": True, "produk": p})


@bp.route("/dokumen/produk/hapus", methods=["POST"])
def produk_hapus():
    d = request.get_json(silent=True) or {}
    n = ddb.produk_hapus(d.get("ids") or ([d["id"]] if d.get("id") else []))
    return jsonify({"ok": True, "jumlah": n})


@bp.route("/dokumen/produk/impor", methods=["POST"])
def produk_impor():
    """
    Impor katalog dari Excel/CSV.

    pandas membaca kolom harga sebagai float64, dan '1250000.0' yang lolos ke
    katalog akan merembet jadi angka pecahan di dokumen — `ddb.produk_impor`
    menormalkan ke int dan MENOLAK (bukan memotong) bagian desimal.
    """
    berkas_unggah = request.files.get("berkas")
    if berkas_unggah is None or not berkas_unggah.filename:
        return jsonify({"ok": False, "error": "Pilih dulu file Excel atau CSV."}), 400
    nama = berkas_unggah.filename.lower()
    try:
        import pandas as pd
        if nama.endswith(".csv"):
            df = pd.read_csv(berkas_unggah, dtype=str, keep_default_na=False)
        else:
            df = pd.read_excel(berkas_unggah, dtype=str, keep_default_na=False)
    except Exception as e:
        return jsonify({"ok": False,
                        "error": f"File tidak terbaca ({type(e).__name__}: {e})"}), 400

    peta = {str(c).strip().lower(): c for c in df.columns}
    if "nama" not in peta:
        return jsonify({"ok": False, "error": "Kolom 'nama' tidak ada. Judul kolom yang "
                                              "dikenali: " + ", ".join(KOLOM_IMPOR)}), 400
    baris = [{k: str(r[peta[k]]).strip() for k in KOLOM_IMPOR if k in peta}
             for _, r in df.iterrows()]
    baris = [b for b in baris if any(b.values())]
    masuk, galat = ddb.produk_impor(baris)
    return jsonify({"ok": True, "jumlah": masuk, "gagal": galat,
                    "produk": ddb.produk_daftar(aktif_saja=False)})


@bp.route("/dokumen/produk/ekspor")
def produk_ekspor():
    import pandas as pd

    data = ddb.produk_daftar(aktif_saja=False, limit=100000)
    if not data:
        return jsonify({"ok": False, "error": "Katalog masih kosong."}), 404
    df = pd.DataFrame([{k: p[k] for k in KOLOM_IMPOR} for p in data])
    OUTPUT_DIR.mkdir(exist_ok=True)
    nama = f"katalog_produk_{datetime.now():%Y%m%d_%H%M%S}.xlsx"
    df.to_excel(OUTPUT_DIR / nama, index=False)
    return jsonify({"ok": True, "url": url_for("download", filename=nama)})


# ─── Paket ────────────────────────────────────────────────────────────────────

@bp.route("/dokumen/paket", methods=["GET", "POST"])
def paket():
    if request.method == "POST":
        d = request.get_json(silent=True) or {}
        try:
            if d.get("hapus"):
                ddb.paket_hapus(d["hapus"])
            else:
                ddb.paket_simpan(d)
        except ValueError as e:
            return jsonify({"ok": False, "error": str(e)}), 400
    return jsonify({"ok": True, "paket": ddb.paket_daftar()})
