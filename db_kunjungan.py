"""
db_kunjungan.py — Rencana kunjungan vendor Nexa Event (tabel di data/nexaevent.db).

Satu RENCANA = satu hari kunjungan (tanggal, petugas, titik awal, jam mulai).
Satu STOP = satu vendor yang SUDAH DISETUJUI di halaman Review, dengan status
janji ("Perlu bikin janji" → "Menunggu konfirmasi" → "Janji dikonfirmasi" →
"Selesai dikunjungi" / "Batal / reschedule"), jam janji, durasi, dan lokasi.

Urutan & jadwal dihitung scrapers/rute.py. Status janji ikut memperbarui CRM
lead: dikonfirmasi → status "Meeting / Presentasi" + follow-up = tanggal kunjungan.
"""
import functools
import json
import re
import urllib.parse
from datetime import date, datetime

import db
import db_nexaevent as dn
from scrapers import kontak, nexaevent, rute

RUANG = "nexaevent"

PENGATURAN_KUNJUNGAN = {
    "kantor_label": "Kantor Nexa Event",
    "kantor_lokasi": "",          # "lat,lng" atau link Google Maps
    "kecepatan_kmh": str(rute.KECEPATAN_KMH),
    "faktor_macet": str(rute.FAKTOR_MACET),
    "jam_mulai": "09:00",
    "jam_selesai": "17:30",
    "durasi_default": "45",
    "tpl_janji": (
        "Halo {sapaan} {nama}, saya {pengirim} dari Nexa Event. Terima kasih sudah berkenan "
        "ngobrol soal kerja sama {kategori}.\n\nKami ingin mampir untuk berkenalan langsung. "
        "Apakah {hari}, {tanggal} sekitar pukul {jam} ada waktu? Kalau kurang pas, boleh info jam "
        "yang lebih nyaman di hari itu."),
    "tpl_otw": (
        "Halo {sapaan}, sesuai janji, saya {pengirim} dari Nexa Event dalam perjalanan dan "
        "diperkirakan tiba sekitar pukul {jam}. Terima kasih!"),
    "tpl_ingat": (
        "Halo {sapaan}, mengingatkan janji kita besok {hari}, {tanggal} pukul {jam} di {nama}. "
        "Sampai bertemu!\n\n{pengirim}, Nexa Event"),
}
PLACEHOLDER_KUNJUNGAN = {
    "nama": "nama vendor", "sapaan": "Kak / Bapak/Ibu atau nama PIC", "kategori": "kategori vendor",
    "pengirim": "nama pengirim (Pengaturan pesan)", "hari": "nama hari kunjungan",
    "tanggal": "tanggal kunjungan (mis. 21 November)", "jam": "jam janji / usulan jam tiba",
}

_HARI = ["Senin", "Selasa", "Rabu", "Kamis", "Jumat", "Sabtu", "Minggu"]
_BULAN = ["Januari", "Februari", "Maret", "April", "Mei", "Juni", "Juli", "Agustus",
          "September", "Oktober", "November", "Desember"]


def _di_ruang(fn):
    @functools.wraps(fn)
    def bungkus(*a, **kw):
        with db.ruang(RUANG):
            return fn(*a, **kw)
    return bungkus


def _now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def tanggal_indo(tgl):
    try:
        d = date.fromisoformat(str(tgl))
    except ValueError:
        return str(tgl or ""), ""
    return f"{d.day} {_BULAN[d.month - 1]} {d.year}", _HARI[d.weekday()]


@_di_ruang
def pengaturan():
    return db.pengaturan(PENGATURAN_KUNJUNGAN)


@_di_ruang
def simpan_pengaturan(nilai):
    return db.simpan_pengaturan(PENGATURAN_KUNJUNGAN, nilai)


def _angka(v, bawaan, jenis=float):
    try:
        return jenis(str(v).replace(",", "."))
    except (TypeError, ValueError):
        return bawaan


# ─── Rencana ─────────────────────────────────────────────────────────────────

@_di_ruang
def daftar_rencana(sejak=None):
    with db._lock:
        rows = db.get_conn().execute(
            "SELECT r.*, COUNT(s.id) AS jumlah, "
            "SUM(CASE WHEN s.status = 'Janji dikonfirmasi' THEN 1 ELSE 0 END) AS dikonfirmasi, "
            "SUM(CASE WHEN s.status = 'Selesai dikunjungi' THEN 1 ELSE 0 END) AS selesai "
            "FROM kunjungan_rencana r LEFT JOIN kunjungan_stop s ON s.rencana_id = r.id "
            + ("WHERE r.tanggal >= ? " if sejak else "")
            + "GROUP BY r.id ORDER BY r.tanggal DESC, r.id DESC LIMIT 200",
            (sejak,) if sejak else ()).fetchall()
    hasil = []
    for r in rows:
        d = dict(r)
        d["tanggal_teks"], d["hari"] = tanggal_indo(d["tanggal"])
        d["ringkasan"] = json.loads(d.get("ringkasan_json") or "{}").get("ringkasan")
        hasil.append(d)
    return hasil


def _awal_bawaan():
    atur = pengaturan()
    k = rute.parse_koordinat(atur.get("kantor_lokasi"))
    return atur, k


@_di_ruang
def buat_rencana(data):
    atur, k = _awal_bawaan()
    tgl = str(data.get("tanggal") or date.today().isoformat())
    lokasi = rute.parse_koordinat(data.get("awal_lokasi")) or k
    with db._lock:
        conn = db.get_conn()
        cur = conn.execute(
            "INSERT INTO kunjungan_rencana (tanggal, nama, petugas, awal_label, awal_lat, awal_lng, "
            "jam_mulai, jam_selesai, durasi_default, kembali, pakai_osrm, catatan, dibuat, diubah) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (tgl, str(data.get("nama") or "").strip() or f"Kunjungan {tanggal_indo(tgl)[0]}",
             str(data.get("petugas") or "").strip(),
             str(data.get("awal_label") or atur.get("kantor_label") or "Titik awal").strip(),
             lokasi[0] if lokasi else None, lokasi[1] if lokasi else None,
             str(data.get("jam_mulai") or atur.get("jam_mulai") or "09:00"),
             str(data.get("jam_selesai") or atur.get("jam_selesai") or "17:30"),
             _angka(data.get("durasi_default") or atur.get("durasi_default"), 45, int),
             1 if data.get("kembali") else 0, 0 if data.get("pakai_osrm") is False else 1,
             str(data.get("catatan") or ""), _now(), _now()))
        conn.commit()
        return cur.lastrowid


_KOLOM_RENCANA = ("tanggal", "nama", "petugas", "awal_label", "jam_mulai", "jam_selesai",
                  "durasi_default", "kembali", "pakai_osrm", "catatan")


@_di_ruang
def ubah_rencana(rid, data):
    ubah = {}
    for k in _KOLOM_RENCANA:
        if k in data:
            v = data[k]
            if k in ("kembali", "pakai_osrm"):
                v = 1 if v in (True, 1, "1", "true", "on") else 0
            elif k == "durasi_default":
                v = _angka(v, 45, int)
            ubah[k] = v
    if "awal_lokasi" in data:
        lok = rute.parse_koordinat(data["awal_lokasi"])
        if data["awal_lokasi"] and not lok:
            raise ValueError("Lokasi titik awal tidak terbaca. Tempel link Google Maps atau "
                             "koordinat \"-6.2,106.8\".")
        ubah["awal_lat"], ubah["awal_lng"] = (lok or (None, None))
    if not ubah:
        return get_rencana(rid)
    ubah["diubah"] = _now()
    with db._lock:
        conn = db.get_conn()
        conn.execute(f"UPDATE kunjungan_rencana SET {', '.join(f'{k} = ?' for k in ubah)} "
                     "WHERE id = ?", list(ubah.values()) + [rid])
        conn.commit()
    return get_rencana(rid)


@_di_ruang
def hapus_rencana(rid):
    with db._lock:
        conn = db.get_conn()
        conn.execute("DELETE FROM kunjungan_stop WHERE rencana_id = ?", (rid,))
        conn.execute("DELETE FROM kunjungan_rencana WHERE id = ?", (rid,))
        conn.commit()


_KOLOM_LEAD = ("nama_bisnis", "nama_sapaan", "segmen", "kategori", "rating", "jumlah_ulasan",
               "threads_followers", "alamat", "kota", "area_pencarian", "telepon",
               "whatsapp_link", "email", "instagram", "threads_url", "source_url", "koordinat",
               "kelayakan_venue", "kapasitas_est", "status_review", "status_leads", "nama_pic",
               "sumber")


@_di_ruang
def get_rencana(rid):
    with db._lock:
        conn = db.get_conn()
        r = conn.execute("SELECT * FROM kunjungan_rencana WHERE id = ?", (rid,)).fetchone()
        if not r:
            return None
        rencana = dict(r)
        stops = conn.execute(
            "SELECT s.*, " + ", ".join(f"b.{k} AS {k}" for k in _KOLOM_LEAD)
            + " FROM kunjungan_stop s LEFT JOIN businesses b ON b.place_key = s.place_key "
              "WHERE s.rencana_id = ? ORDER BY s.urutan, s.id", (rid,)).fetchall()
        # Vendor yang juga dijadwalkan di rencana lain (hari lain) — supaya tidak dobel.
        lain = {}
        for x in conn.execute(
                "SELECT s.place_key, r.tanggal, r.id FROM kunjungan_stop s JOIN kunjungan_rencana r "
                "ON r.id = s.rencana_id WHERE s.rencana_id != ? AND s.status != 'Batal / reschedule' "
                "AND s.place_key IN (SELECT place_key FROM kunjungan_stop WHERE rencana_id = ?)",
                (rid, rid)).fetchall():
            lain.setdefault(x["place_key"], []).append(x["tanggal"])
    rencana["tanggal_teks"], rencana["hari"] = tanggal_indo(rencana["tanggal"])
    rencana["hasil"] = json.loads(rencana.get("ringkasan_json") or "{}")
    rencana["stops"] = []
    for s in stops:
        d = dict(s)
        d["nomor_wa"] = kontak.nomor_wa(d)
        d["bintang"] = nexaevent.bintang(d.get("rating"))
        d["jadwal_lain"] = [" ".join(reversed(tanggal_indo(t))) for t in sorted(lain.get(d["place_key"], []))]
        d["maps"] = rute.link_titik(d["lat"], d["lng"]) if d.get("lat") is not None else ""
        rencana["stops"].append(d)
    return rencana


# ─── Stop ────────────────────────────────────────────────────────────────────

def _lokasi_lead(row):
    k = rute.parse_koordinat(row.get("koordinat")) or rute.parse_koordinat(row.get("source_url"))
    return k


@_di_ruang
def tambah_stop(rid, keys):
    """
    Masukkan vendor ke rencana. Hanya vendor yang sudah DISETUJUI di Review.
    Return (jumlah_ditambah, [alasan ditolak]).
    """
    keys = list(dict.fromkeys(keys or []))
    ditolak, n = [], 0
    with db._lock:
        conn = db.get_conn()
        if not conn.execute("SELECT 1 FROM kunjungan_rencana WHERE id = ?", (rid,)).fetchone():
            raise ValueError("Rencana tidak ditemukan")
        ur = (conn.execute("SELECT MAX(urutan) AS m FROM kunjungan_stop WHERE rencana_id = ?",
                           (rid,)).fetchone()["m"] or 0)
        for k in keys:
            b = conn.execute("SELECT * FROM businesses WHERE place_key = ?", (k,)).fetchone()
            if not b:
                continue
            b = dict(b)
            if (b.get("status_review") or nexaevent.REVIEW_BELUM) != nexaevent.REVIEW_OK:
                ditolak.append(f"{b.get('nama_bisnis')}: belum disetujui di Review")
                continue
            if b.get("status_leads") in ("Jangan Hubungi", "Tidak Tertarik"):
                ditolak.append(f"{b.get('nama_bisnis')}: status {b.get('status_leads')}")
                continue
            lok = _lokasi_lead(b)
            ur += 1
            try:
                conn.execute(
                    "INSERT INTO kunjungan_stop (rencana_id, place_key, urutan, lat, lng, lokasi_label) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (rid, k, ur, lok[0] if lok else None, lok[1] if lok else None,
                     "Google Maps" if lok else ""))
                n += 1
            except Exception:
                ditolak.append(f"{b.get('nama_bisnis')}: sudah ada di rencana ini")
        conn.commit()
    return n, ditolak


_STATUS_KE_CRM = {"Janji dikonfirmasi": "Meeting / Presentasi"}

# Hasil kunjungan → status CRM lead (None = status tidak diubah).
HASIL_KUNJUNGAN = {"Deal": "Deal", "Lanjut negosiasi": "Negosiasi",
                   "Perlu follow-up": "Follow-up 1", "Tidak tertarik": "Tidak Tertarik",
                   "Hanya perkenalan": None}


@_di_ruang
def ubah_stop(stop_id, data):
    with db._lock:
        conn = db.get_conn()
        s = conn.execute("SELECT s.*, r.tanggal FROM kunjungan_stop s JOIN kunjungan_rencana r "
                         "ON r.id = s.rencana_id WHERE s.id = ?", (stop_id,)).fetchone()
    if not s:
        raise ValueError("Stop tidak ditemukan")
    s = dict(s)
    ubah = {}
    if "status" in data:
        if data["status"] not in nexaevent.STATUS_STOP:
            raise ValueError("Status tidak dikenal")
        ubah["status"] = data["status"]
    if "jam_janji" in data:
        j = str(data["jam_janji"] or "").strip().replace(".", ":")
        if j and rute.ke_menit(j) is None:
            raise ValueError("Jam janji harus berformat 10:30")
        ubah["jam_janji"] = j or None
        # Mengisi jam janji = vendor sudah setuju: status ikut naik.
        if j and s.get("status") in ("Perlu bikin janji", "Menunggu konfirmasi") and "status" not in data:
            ubah["status"] = "Janji dikonfirmasi"
    if "durasi" in data:
        ubah["durasi"] = _angka(data["durasi"], None, int) if str(data["durasi"]).strip() else None
    if "catatan" in data:
        ubah["catatan"] = str(data["catatan"] or "")
    if "lokasi" in data:
        teks = str(data["lokasi"] or "").strip()
        lok = rute.parse_koordinat(teks)
        if teks and not lok:
            hasil = rute.geocode(teks)
            if not hasil:
                raise ValueError("Lokasi tidak ditemukan. Tempel link Google Maps / koordinat, "
                                 "atau tulis alamat yang lebih lengkap.")
            lok = hasil[:2]
            ubah["lokasi_label"] = "alamat: " + hasil[2][:80]
        else:
            ubah["lokasi_label"] = "diisi manual" if lok else ""
        ubah["lat"], ubah["lng"] = (lok or (None, None))
    if ubah:
        with db._lock:
            conn = db.get_conn()
            conn.execute(f"UPDATE kunjungan_stop SET {', '.join(f'{k} = ?' for k in ubah)} "
                         "WHERE id = ?", list(ubah.values()) + [stop_id])
            conn.commit()
    status = ubah.get("status")
    if status in _STATUS_KE_CRM:
        dn.update_crm(s["place_key"], status=_STATUS_KE_CRM[status], tanggal_follow_up=s["tanggal"])
    elif status == "Selesai dikunjungi":
        lead = dn.get(s["place_key"]) or {}
        hasil = str(data.get("hasil") or "").strip()
        if hasil and hasil not in HASIL_KUNJUNGAN:
            raise ValueError("Hasil kunjungan tidak dikenal")
        tambahan = f"Dikunjungi {s['tanggal']}" + (f" ({hasil})" if hasil else "")
        catatan = (str(lead.get("catatan") or "") + " | " + tambahan).strip(" |")
        if hasil and HASIL_KUNJUNGAN[hasil]:
            dn.update_crm(s["place_key"], status=HASIL_KUNJUNGAN[hasil], catatan=catatan)
        else:
            dn.update_crm(s["place_key"], catatan=catatan)
    return ubah


@_di_ruang
def hapus_stop(stop_id):
    with db._lock:
        conn = db.get_conn()
        conn.execute("DELETE FROM kunjungan_stop WHERE id = ?", (stop_id,))
        conn.commit()


@_di_ruang
def urut_manual(rid, stop_ids):
    with db._lock:
        conn = db.get_conn()
        for i, sid in enumerate(stop_ids, start=1):
            conn.execute("UPDATE kunjungan_stop SET urutan = ? WHERE id = ? AND rencana_id = ?",
                         (i, sid, rid))
        conn.commit()


# ─── Susun rute ──────────────────────────────────────────────────────────────

@_di_ruang
def susun(rid, optimalkan=True):
    """
    Hitung urutan & jadwal. optimalkan=False = pertahankan urutan sekarang
    (setelah diatur manual), hanya jamnya yang dihitung ulang.
    """
    ren = get_rencana(rid)
    if not ren:
        raise ValueError("Rencana tidak ditemukan")
    if ren.get("awal_lat") is None:
        raise ValueError("Titik awal belum diisi. Isi lokasi kantor / titik berangkat dulu.")
    atur = pengaturan()
    aktif = [s for s in ren["stops"] if s["status"] != "Batal / reschedule"]
    data = [{"id": s["id"], "nama": s.get("nama_bisnis") or "?", "lat": s.get("lat"),
             "lng": s.get("lng"), "janji": s.get("jam_janji"),
             "durasi": s.get("durasi") or ren.get("durasi_default") or 45} for s in aktif]
    awal = (ren["awal_lat"], ren["awal_lng"])
    kec = _angka(atur.get("kecepatan_kmh"), rute.KECEPATAN_KMH)
    macet = _angka(atur.get("faktor_macet"), rute.FAKTOR_MACET)
    if optimalkan:
        hasil = rute.susun(awal, data, ren["jam_mulai"], bool(ren["kembali"]),
                           bool(ren["pakai_osrm"]), kec, macet, jam_selesai_maks=ren["jam_selesai"])
    else:
        hasil = rute.jadwal_tetap(awal, data, ren["jam_mulai"], bool(ren["kembali"]),
                                  bool(ren["pakai_osrm"]), kec, macet, jam_selesai_maks=ren["jam_selesai"])
    urut = hasil["urutan"]
    hasil["links"] = rute.link_rute(awal, [(x["lat"], x["lng"]) for x in urut], bool(ren["kembali"]))
    hasil["dihitung"] = _now()
    with db._lock:
        conn = db.get_conn()
        for i, x in enumerate(urut, start=1):
            conn.execute(
                "UPDATE kunjungan_stop SET urutan = ?, tiba = ?, mulai = ?, selesai = ?, "
                "tempuh_menit = ?, km = ?, tunggu_menit = ?, telat_menit = ?, usulan_jam = ? "
                "WHERE id = ?", (i, x["tiba"], x["mulai"], x["selesai"], x["tempuh_menit"],
                                 x["km"], x["tunggu_menit"], x["telat_menit"], x["usulan_jam"], x["id"]))
        sisa = [s["id"] for s in ren["stops"] if s["id"] not in {x["id"] for x in urut}]
        for j, sid in enumerate(sisa, start=len(urut) + 1):
            conn.execute("UPDATE kunjungan_stop SET urutan = ?, tiba = NULL, mulai = NULL, "
                         "selesai = NULL, usulan_jam = NULL WHERE id = ?", (j, sid))
        simpan = {k: v for k, v in hasil.items() if k != "urutan"}
        simpan["tanpa_lokasi"] = [x.get("nama") for x in hasil.get("tanpa_lokasi") or []]
        conn.execute("UPDATE kunjungan_rencana SET ringkasan_json = ?, diubah = ? WHERE id = ?",
                     (json.dumps(simpan, ensure_ascii=False), _now(), rid))
        conn.commit()
    return get_rencana(rid)


# ─── Library vendor (yang bisa ditambahkan) ──────────────────────────────────

_SUDAH_KONTAK = "COALESCE(status_leads, 'Belum Dihubungi') != 'Belum Dihubungi'"
_FILTER_KONTAK = {
    "sudah": _SUDAH_KONTAK,
    "membalas": "status_leads IN ('Membalas', 'Meeting / Presentasi', 'Negosiasi')",
    "belum": "COALESCE(status_leads, 'Belum Dihubungi') = 'Belum Dihubungi'",
}


@_di_ruang
def library(rid, q="", kota="", segmen="", hanya_belum=True, batas=150, kontak_status=""):
    """
    Vendor DISETUJUI yang belum ada di rencana ini, diurutkan dari yang paling
    dekat dengan titik tengah rencana (stop yang sudah ada, atau titik awal).
    """
    ren = get_rencana(rid)
    if not ren:
        return []
    titik = [(s["lat"], s["lng"]) for s in ren["stops"] if s.get("lat") is not None]
    if titik:
        pusat = (sum(a for a, _ in titik) / len(titik), sum(b for _, b in titik) / len(titik))
    elif ren.get("awal_lat") is not None:
        pusat = (ren["awal_lat"], ren["awal_lng"])
    else:
        pusat = None
    where = [db.SQL_AKTIF, "status_review = 'Disetujui'",
             "place_key NOT IN (SELECT place_key FROM kunjungan_stop WHERE rencana_id = ?)",
             "COALESCE(status_leads, 'Belum Dihubungi') NOT IN ('Jangan Hubungi', 'Tidak Tertarik', 'Deal')"]
    args = [rid]
    if hanya_belum:
        where.append("place_key NOT IN (SELECT s.place_key FROM kunjungan_stop s JOIN kunjungan_rencana r "
                     "ON r.id = s.rencana_id WHERE r.tanggal >= ? AND s.status != 'Batal / reschedule')")
        args.append(date.today().isoformat())
    if q:
        where.append("(nama_bisnis LIKE ? OR alamat LIKE ? OR kota LIKE ?)")
        args += [f"%{q}%"] * 3
    if kota:
        where.append("kota = ?")
        args.append(kota)
    if segmen:
        where.append("segmen = ?")
        args.append(segmen)
    if kontak_status in _FILTER_KONTAK:
        where.append(_FILTER_KONTAK[kontak_status])
    with db._lock:
        rows = [dict(r) for r in db.get_conn().execute(
            f"SELECT * FROM businesses WHERE {' AND '.join(where)}", args).fetchall()]
    for r in rows:
        lok = _lokasi_lead(r)
        r["jarak_km"] = round(rute.jarak_km(pusat, lok), 1) if (pusat and lok) else None
        r["punya_lokasi"] = bool(lok)
        r["bintang"] = nexaevent.bintang(r.get("rating"))
        r["nomor_wa"] = kontak.nomor_wa(r)
    rows.sort(key=lambda r: (r["jarak_km"] is None, r["jarak_km"] or 0, -(r.get("skor_pembeli") or 0)))
    return rows[:batas]


# ─── Pesan WA per stop ───────────────────────────────────────────────────────

class _Isian(dict):
    def __missing__(self, k):
        return "{" + k + "}"


@_di_ruang
def pesan_stop(stop_id, jenis="janji"):
    with db._lock:
        s = db.get_conn().execute("SELECT * FROM kunjungan_stop WHERE id = ?", (stop_id,)).fetchone()
    if not s:
        raise ValueError("Stop tidak ditemukan")
    s = dict(s)
    ren = get_rencana(s["rencana_id"])
    lead = dn.get(s["place_key"]) or {}
    atur, atur_pesan = pengaturan(), dn.pengaturan()
    seg = lead.get("segmen") or ""
    tgl, hari = tanggal_indo(ren["tanggal"])
    isian = _Isian({
        "nama": lead.get("nama_sapaan") or lead.get("nama_bisnis") or "Anda",
        "sapaan": str(lead.get("nama_pic") or "").strip() or (
            "Kak" if seg in ("MUA & Rias Pengantin", "Dekorasi", "Foto & Video", "Kue & Dessert",
                             "Bunga & Florist") else "Bapak/Ibu"),
        "kategori": nexaevent.SEBUTAN.get(seg, "vendor acara"),
        "pengirim": str(ren.get("petugas") or atur_pesan.get("pengirim") or "").strip() or "[isi nama Anda]",
        "hari": hari, "tanggal": tgl.rsplit(" ", 1)[0],
        "jam": (s.get("jam_janji") or s.get("usulan_jam") or s.get("tiba") or "[jam]").replace(":", "."),
    })
    tpl = {"janji": atur.get("tpl_janji"), "otw": atur.get("tpl_otw"),
           "ingat": atur.get("tpl_ingat")}.get(jenis) or atur.get("tpl_janji")
    teks = str(tpl).format_map(isian).strip()
    wa = lead.get("whatsapp_link") or ""
    return {"teks": teks, "wa_link": (wa.split("?")[0] + "?text=" + urllib.parse.quote(teks)) if wa else "",
            "nomor_wa": kontak.nomor_wa(lead), "nama": lead.get("nama_bisnis")}


# ─── Set meeting langsung dari "Siap Dihubungi" ──────────────────────────────

def _cek_tanggal(tgl):
    try:
        return date.fromisoformat(str(tgl or "").strip()).isoformat()
    except ValueError:
        raise ValueError("Tanggal meeting tidak valid.")


def _cek_jam(jam, wajib=True):
    j = str(jam or "").strip().replace(".", ":")
    if not j:
        if wajib:
            raise ValueError("Jam meeting wajib diisi (mis. 10:30).")
        return ""
    if rute.ke_menit(j) is None:
        raise ValueError("Jam harus berformat 10:30.")
    m = rute.ke_menit(j)
    return f"{m // 60:02d}:{m % 60:02d}"


@_di_ruang
def rencana_tanggal(tanggal, petugas=""):
    """Rencana untuk tanggal itu (per petugas bila diisi); dibuat bila belum ada."""
    tanggal = _cek_tanggal(tanggal)
    petugas = str(petugas or "").strip()
    with db._lock:
        rows = [dict(r) for r in db.get_conn().execute(
            "SELECT id, petugas FROM kunjungan_rencana WHERE tanggal = ? ORDER BY id", (tanggal,))]
    if petugas:
        cocok = [r for r in rows if (r["petugas"] or "").strip().lower() == petugas.lower()] or \
                [r for r in rows if not (r["petugas"] or "").strip()]
        if cocok:
            if not (cocok[0]["petugas"] or "").strip():
                ubah_rencana(cocok[0]["id"], {"petugas": petugas})
            return cocok[0]["id"], False
    elif rows:
        return rows[0]["id"], False
    return buat_rencana({"tanggal": tanggal, "petugas": petugas}), True


def _stop_mendatang(conn, place_key):
    return [dict(r) for r in conn.execute(
        "SELECT s.id, s.rencana_id, s.status, s.jam_janji, s.tiba, r.tanggal, r.petugas "
        "FROM kunjungan_stop s JOIN kunjungan_rencana r ON r.id = s.rencana_id "
        "WHERE s.place_key = ? AND r.tanggal >= ? "
        "AND s.status NOT IN ('Batal / reschedule', 'Selesai dikunjungi') "
        "ORDER BY r.tanggal, s.jam_janji", (place_key, date.today().isoformat()))]


@_di_ruang
def set_meeting(place_key, tanggal, jam, durasi=None, catatan=None, petugas="", rid=None):
    """
    Vendor setuju bertemu → masukkan ke rencana kunjungan tanggal itu dengan jam janji.
    Jadwal lama vendor ini (tanggal lain) dipindah, bukan digandakan.
    """
    b = dn.get(place_key)
    if not b:
        raise ValueError("Vendor tidak ditemukan")
    if (b.get("status_review") or nexaevent.REVIEW_BELUM) != nexaevent.REVIEW_OK:
        raise ValueError("Vendor belum disetujui di Review.")
    if b.get("status_leads") in ("Jangan Hubungi", "Tidak Tertarik"):
        raise ValueError(f"Status vendor: {b.get('status_leads')}.")
    jam = _cek_jam(jam)
    if rid:
        with db._lock:
            r = db.get_conn().execute("SELECT id, tanggal FROM kunjungan_rencana WHERE id = ?",
                                      (rid,)).fetchone()
        if not r:
            raise ValueError("Rencana tidak ditemukan")
        rid, baru = r["id"], False
    else:
        rid, baru = rencana_tanggal(tanggal, petugas)
    dipindah = []
    with db._lock:
        conn = db.get_conn()
        sid = None
        for x in _stop_mendatang(conn, place_key):
            if x["rencana_id"] == rid:
                sid = x["id"]
            else:
                conn.execute("DELETE FROM kunjungan_stop WHERE id = ?", (x["id"],))
                dipindah.append(" ".join(reversed(tanggal_indo(x["tanggal"]))))
        if sid is None:
            row = conn.execute("SELECT id FROM kunjungan_stop WHERE rencana_id = ? AND place_key = ?",
                               (rid, place_key)).fetchone()
            sid = row["id"] if row else None
        conn.commit()
    if sid is None:
        tambah_stop(rid, [place_key])
        with db._lock:
            sid = db.get_conn().execute(
                "SELECT id FROM kunjungan_stop WHERE rencana_id = ? AND place_key = ?",
                (rid, place_key)).fetchone()["id"]
    ubah = {"jam_janji": jam, "status": "Janji dikonfirmasi"}
    if durasi not in (None, ""):
        ubah["durasi"] = durasi
    if catatan is not None:
        ubah["catatan"] = catatan
    ubah_stop(sid, ubah)
    with db._lock:
        r = dict(db.get_conn().execute("SELECT tanggal, petugas FROM kunjungan_rencana WHERE id = ?",
                                       (rid,)).fetchone())
    teks, hari = tanggal_indo(r["tanggal"])
    return {"rid": rid, "stop_id": sid, "rencana_baru": baru, "dipindah": dipindah,
            "tanggal": r["tanggal"], "tanggal_teks": teks, "hari": hari, "jam": jam,
            "petugas": r["petugas"] or "", "url": f"/nexaevent/kunjungan/{rid}"}


@_di_ruang
def batal_meeting(place_key):
    """Batalkan meeting mendatang vendor ini (stop ditandai Batal / reschedule)."""
    with db._lock:
        conn = db.get_conn()
        stops = _stop_mendatang(conn, place_key)
        for x in stops:
            conn.execute("UPDATE kunjungan_stop SET status = 'Batal / reschedule' WHERE id = ?", (x["id"],))
        conn.commit()
    return len(stops)


@_di_ruang
def meeting_vendor(keys):
    """{place_key: meeting mendatang terdekat} untuk ditampilkan di halaman vendor."""
    keys = [k for k in dict.fromkeys(keys or []) if k]
    if not keys:
        return {}
    hasil = {}
    with db._lock:
        rows = db.get_conn().execute(
            "SELECT s.id, s.place_key, s.rencana_id, s.status, s.jam_janji, s.tiba, s.durasi, "
            "s.catatan, r.tanggal, r.petugas FROM kunjungan_stop s "
            "JOIN kunjungan_rencana r ON r.id = s.rencana_id "
            f"WHERE s.place_key IN ({','.join('?' * len(keys))}) AND r.tanggal >= ? "
            "AND s.status NOT IN ('Batal / reschedule', 'Selesai dikunjungi') "
            "ORDER BY r.tanggal DESC, s.jam_janji DESC", keys + [date.today().isoformat()]).fetchall()
    for r in rows:   # urutan DESC → yang terdekat menimpa terakhir
        d = dict(r)
        d["tanggal_teks"], d["hari"] = tanggal_indo(d["tanggal"])
        d["jam"] = d.get("jam_janji") or d.get("tiba") or ""
        hasil[d["place_key"]] = d
    return hasil


# ─── Vendor manual (belum ada di data) ───────────────────────────────────────

def _cari_vendor_sama(telepon, nama):
    tel = dn._digit_telepon(telepon)
    with db._lock:
        rows = db.get_conn().execute(
            "SELECT place_key, nama_bisnis, telepon, status_leads FROM businesses").fetchall()
    for r in rows:
        if tel and dn._digit_telepon(r["telepon"]) == tel:
            return dict(r)
    nm = re.sub(r"\s+", " ", str(nama or "")).strip().lower()
    for r in rows:
        if nm and re.sub(r"\s+", " ", str(r["nama_bisnis"] or "")).strip().lower() == nm:
            return dict(r)
    return None


@_di_ruang
def tambah_vendor_manual(rid, data):
    """
    Vendor yang belum ada di hasil scrape (kenalan, rekomendasi, dsb.). Disimpan sebagai
    vendor manual yang otomatis Disetujui, lalu dimasukkan ke rencana. Bila nomor WA /
    nama sama dengan vendor yang sudah ada, vendor itu yang dipakai (tidak dobel).
    """
    nama = re.sub(r"\s+", " ", str(data.get("nama_bisnis") or "")).strip()
    if not nama:
        raise ValueError("Nama vendor wajib diisi.")
    with db._lock:
        if not db.get_conn().execute("SELECT 1 FROM kunjungan_rencana WHERE id = ?", (rid,)).fetchone():
            raise ValueError("Rencana tidak ditemukan")
    jam = _cek_jam(data.get("jam_janji"), wajib=False)
    teks_lok = str(data.get("lokasi") or "").strip()
    lok, label = rute.parse_koordinat(teks_lok), "diisi manual"
    if teks_lok and not lok:
        g = rute.geocode(teks_lok)
        if not g:
            raise ValueError("Lokasi tidak ditemukan. Tempel link Google Maps / koordinat, "
                             "atau tulis alamat yang lebih lengkap.")
        lok, label = g[:2], "alamat: " + g[2][:80]
    lama = _cari_vendor_sama(data.get("telepon"), nama)
    if lama:
        if lama.get("status_leads") == "Jangan Hubungi":
            raise ValueError(f"\"{lama['nama_bisnis']}\" sudah ada dengan status Jangan Hubungi.")
        key = lama["place_key"]
    else:
        isi = {k: data.get(k) for k in ("nama_bisnis", "segmen", "telepon", "alamat", "kota",
                                        "instagram", "nama_pic") if data.get(k)}
        isi["nama_bisnis"] = nama
        key = dn.tambah_manual(isi)
    v = dn.get(key) or {}
    if v.get("status_review") != nexaevent.REVIEW_OK:
        dn.review([key], nexaevent.REVIEW_OK, oleh="input manual (rencana kunjungan)")
    if v.get("verifikasi") == "disaring" or v.get("kelayakan_venue") == nexaevent.TIDAK_LAYAK:
        dn.set_kelayakan([key], nexaevent.LAYAK)   # dipilih sendiri oleh tim
    if lok and not rute.parse_koordinat(v.get("koordinat")):
        with db._lock:
            conn = db.get_conn()
            conn.execute("UPDATE businesses SET koordinat = ? WHERE place_key = ?",
                         (f"{lok[0]},{lok[1]}", key))
            conn.commit()
    tambah_stop(rid, [key])
    with db._lock:
        sid = db.get_conn().execute("SELECT id FROM kunjungan_stop WHERE rencana_id = ? AND place_key = ?",
                                    (rid, key)).fetchone()["id"]
    ubah = {}
    if lok:
        ubah["lokasi"] = f"{lok[0]},{lok[1]}"
    if jam:
        ubah.update(jam_janji=jam, status="Janji dikonfirmasi")
    if data.get("catatan"):
        ubah["catatan"] = data["catatan"]
    if data.get("durasi"):
        ubah["durasi"] = data["durasi"]
    if ubah:
        ubah_stop(sid, ubah)
        if lok and label != "diisi manual":
            with db._lock:
                conn = db.get_conn()
                conn.execute("UPDATE kunjungan_stop SET lokasi_label = ? WHERE id = ?", (label, sid))
                conn.commit()
    return {"place_key": key, "stop_id": sid, "nama": (dn.get(key) or {}).get("nama_bisnis") or nama,
            "dipakai_ulang": bool(lama)}
