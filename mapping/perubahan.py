"""
mapping/perubahan.py — apa yang berubah dibanding isi Excel tim, per sel.

Dihitung dari baris hasil_proses (isi_lama = isi sel template saat proses,
harga_dasar/status/tindakan = keputusan sistem), jadi proses lama ikut terbaca.
"""
from collections import OrderedDict

# Urutan tampil kartu + label.
KATEGORI = OrderedDict([
    ("naik", "Naik"),
    ("turun", "Turun"),
    ("tetap", "Tetap"),
    ("baru", "Baru ketemu"),
    ("hilang", "Hilang — tim punya harga"),
    ("tetap_kosong", "Tetap kosong"),
    ("tidak_ditulis", "Tidak ditulis"),
])


def _angka(x):
    s = str(x if x is not None else "").strip().replace(".", "").replace(",", "")
    return int(s) if s.isdigit() else None


def kategori(h):
    """Return dict {kategori, lama, baru, selisih, pct, catatan}."""
    lama = _angka(h.get("isi_lama"))
    t, st = h.get("tindakan"), h.get("status")
    d = {"lama": lama, "baru": None, "selisih": None, "pct": None, "catatan": ""}
    if t == "tulis" and h.get("harga_dasar"):
        baru = int(h["harga_dasar"])
        d["baru"] = baru
        if lama is None:
            d["kategori"] = "baru"
        elif baru == lama:
            d["kategori"] = "tetap"
        else:
            d["selisih"] = baru - lama
            d["pct"] = round((baru - lama) / lama * 100, 1) if lama else None
            d["kategori"] = "naik" if baru > lama else "turun"
        return d
    if t == "strip":
        if lama is not None:
            d["kategori"] = "hilang"
            d["catatan"] = ("cek: mungkin gagal scraping / pencarian meleset — tim punya harga "
                            "tapi sistem tidak menemukan" if st == "TIDAK_DITEMUKAN"
                            else "stok habis di toko")
        else:
            d["kategori"] = "tetap_kosong"
        return d
    d["kategori"] = "tidak_ditulis"
    d["catatan"] = {"REVIEW": "perlu review manusia", "DIBLOKIR": "toko memblokir",
                    "GAGAL": "scraping gagal"}.get(st, "isi tim dipertahankan (catatan/EOL)")
    if h.get("harga_dasar"):
        d["baru"] = int(h["harga_dasar"])
    return d


def ringkas(hasil):
    """Tempel field `perubahan` ke tiap baris; return hitungan per kategori."""
    hit = {k: 0 for k in KATEGORI}
    for h in hasil:
        h["perubahan"] = kategori(h)
        hit[h["perubahan"]["kategori"]] += 1
    return hit


JUDUL_LEMBAR = ["Sheet", "Sel", "Barang", "Toko", "Peran", "Perubahan", "Isi tim", "Harga baru",
                "Selisih", "Selisih %", "Status", "Catatan"]


def baris_lembar(hasil):
    """Baris sheet PERUBAHAN: hanya yang naik/turun/baru/hilang/tidak ditulis karena gagal."""
    keluar = []
    for h in hasil:
        p = h.get("perubahan") or kategori(h)
        if p["kategori"] in ("tetap", "tetap_kosong"):
            continue
        if p["kategori"] == "tidak_ditulis" and h.get("status") not in ("DIBLOKIR", "GAGAL"):
            continue
        keluar.append([h["sheet"], h["sel_tujuan"], h["produk"], h["toko"], h["peran"],
                       KATEGORI[p["kategori"]], p["lama"] if p["lama"] is not None else (h.get("isi_lama") or ""),
                       p["baru"], p["selisih"], p["pct"], h["status"], p["catatan"]])
    return keluar


JUDUL_EKSPOR = ["Sheet", "Sel", "Barang", "Toko", "Peran", "Status", "Langkah", "Perubahan", "Isi tim",
                "Harga baru (sebelum kupon)", "Selisih", "Selisih %", "Harga tampil (sesudah kupon)", "Kupon",
                "Stok", "Judul listing", "Varian", "URL", "Catatan"]


def baris_ekspor(hasil):
    keluar = []
    for h in hasil:
        p = h.get("perubahan") or kategori(h)
        keluar.append([h["sheet"], h["sel_tujuan"], h["produk"], h["toko"],
                       "HARGA JUAL" if h["peran"] == "sendiri" else "kompetitor", h["status"], h["langkah"] or "",
                       KATEGORI.get(p["kategori"], p["kategori"]),
                       p["lama"] if p["lama"] is not None else (h.get("isi_lama") or ""),
                       h.get("harga_dasar"), p["selisih"], p["pct"], h.get("harga_tampil"),
                       h.get("nilai_kupon") or None, h.get("stok"), h.get("judul") or "", h.get("varian") or "",
                       h.get("url") or "", (h.get("catatan") or "")[:500]])
    return keluar
