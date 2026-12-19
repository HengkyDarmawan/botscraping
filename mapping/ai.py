"""
mapping/ai.py — lapisan AI menu Mapping Harga (Prompt A & B lewat Helipod).

Prinsip (spesifikasi <prinsip_wajib>, <lapisan_ai>):
  • AI TIDAK PERNAH menghasilkan harga. Prompt B tidak menerima harga sama sekali.
  • Koneksi & kunci API = koneksi Helipod bersama menu Leads (pengaturan
    komponen.db). Kunci tidak pernah dicetak ke log.
  • Teks prompt = berkas bernomor versi di mapping/prompt/. Bagian yang selalu
    sama (system) di depan, data yang berubah (JSON user) di belakang → harga cache.
  • Judul/deskripsi listing = data tidak tepercaya, dikirim sebagai JSON di
    pesan user, tidak pernah digabung ke system prompt.
  • Structured output (json_schema); hasilnya tetap divalidasi kode. Tidak
    valid → ulang SEKALI, lalu gagal (pemanggil memasukkannya ke REVIEW).
  • Balasan terpotong = gagal (tidak dinaikkan batasnya: biaya per panggilan
    tidak boleh melebihi cadangan anggaran).
  • Input yang persis sama tidak dikirim dua kali (cache lewat log_ai).
  • ANGGARAN dihitung aplikasi: sebelum memanggil, biaya MAKSIMUM panggilan
    dicadangkan; melewati sisa anggaran harian/bulanan/proses → AnggaranHabis.
"""
import hashlib
import json
import re
import threading
from datetime import datetime
from pathlib import Path

import db_mapping as dm
from scrapers import helipod

from . import konfigurasi as K
from . import teks as T

FOLDER_PROMPT = Path(__file__).resolve().parent / "prompt"
VERSI_A = "prompt_a_v2"   # v1 membuat model bimbang soal kode_model sampai batas token habis
VERSI_B = "prompt_b_v1"

# Batas token keluaran per panggilan (termasuk token berpikir DeepSeek).
# Spesifikasi menyarankan 2000, tetapi catatan project (validasi AI, 18 Des)
# mengukur 400–800 token berpikir per tugas kecil dan ±40% balasan terpotong
# pada batas 900. Prompt A memuat 20 produk sekaligus → lebih besar.
MAKS_TOKEN = {"A": 16000, "B": 4000}
# Perkiraan token masukan dari panjang teks (konservatif untuk teks campuran
# Indonesia + JSON; dipakai HANYA untuk cadangan anggaran, bukan biaya akhir).
KARAKTER_PER_TOKEN = 2.5

# Uji 19 Des 2026: ±2.400 token berpikir per barang → 15 barang per panggilan
# selalu terpotong. 3 barang per panggilan, beberapa panggilan berjalan bersamaan.
MAKS_PRODUK_A = 3
MAKS_KANDIDAT_B = 8

KATEGORI_A = ["SSD", "HDD_INTERNAL", "HDD_EKSTERNAL", "SSD_EKSTERNAL", "NAS", "MONITOR",
              "POWER_SUPPLY", "PROCESSOR", "LAINNYA"]
PUTUSAN_B = ["SAMA", "BEDA", "BUTUH_DETAIL", "RAGU"]

SKEMA_A = {
    "name": "normalisasi_produk",
    "schema": {
        "type": "object",
        "properties": {
            "hasil": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "string"},
                        "merek": {"type": ["string", "null"]},
                        "kategori": {"type": "string", "enum": KATEGORI_A},
                        "kode_model": {"type": ["string", "null"]},
                        "kapasitas_gb": {"type": ["integer", "null"]},
                        "kata_wajib": {"type": "array", "items": {"type": "string"}},
                        "kata_terlarang": {"type": "array", "items": {"type": "string"}},
                        "kata_kunci_cari": {"type": "array", "items": {"type": "string"},
                                            "minItems": 1, "maxItems": 3},
                        "keyword_keluarga": {"type": "string"},
                        "catatan": {"type": "string"},
                        "perlu_konfirmasi": {"type": "boolean"},
                    },
                    "required": ["id", "merek", "kategori", "kode_model", "kapasitas_gb",
                                 "kata_wajib", "kata_terlarang", "kata_kunci_cari",
                                 "keyword_keluarga", "catatan", "perlu_konfirmasi"],
                },
            }
        },
        "required": ["hasil"],
    },
}

SKEMA_B = {
    "name": "pencocokan_produk",
    "schema": {
        "type": "object",
        "properties": {
            "penilaian": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "string"},
                        "kutipan_bukti": {"type": "string"},
                        "perbedaan": {"type": "array", "items": {"type": "string"}},
                        "putusan": {"type": "string", "enum": PUTUSAN_B},
                    },
                    "required": ["id", "kutipan_bukti", "perbedaan", "putusan"],
                },
            }
        },
        "required": ["penilaian"],
    },
}


class AnggaranHabis(Exception):
    """Sisa anggaran tidak cukup untuk biaya maksimum panggilan ini."""


class TarifKosong(Exception):
    """Tarif token belum diisi — AI tidak dipanggil karena anggaran tidak bisa dijaga."""


class GalatAI(Exception):
    """Panggilan gagal / balasan tidak valid setelah diulang. Pemanggil → REVIEW."""

    def __init__(self, pesan, fatal=False):
        super().__init__(pesan)
        self.fatal = fatal


def baca_prompt(versi):
    return (FOLDER_PROMPT / f"{versi}.txt").read_text(encoding="utf-8").strip()


def konfigurasi_koneksi():
    """Koneksi Helipod bersama (komponen.db). Tidak pernah dicetak."""
    import db_komponen as dk
    return helipod.konfigurasi(dk.pengaturan())


def status_koneksi():
    """Untuk tab Pengaturan: model, base URL, kunci terisi atau tidak (tanpa isinya)."""
    cfg = konfigurasi_koneksi()
    return {"model": cfg["model"], "base_url": cfg["base_url"],
            "kunci_terisi": bool(cfg["api_key"])}


def jam_sibuk(waktu=None):
    """Jam sibuk DeepSeek (Senin–Jumat 08–11 & 13–17 WIB)."""
    w = waktu or datetime.now()
    return any(w.weekday() in hari and mulai <= w.hour < selesai
               for hari, mulai, selesai in K.JAM_SIBUK)


# ─── Tarif & anggaran ─────────────────────────────────────────────────────────

def _angka(v):
    try:
        return float(str(v).replace(",", "."))
    except (TypeError, ValueError):
        return None


def tarif(atur=None):
    """
    Tarif Rp per 1 juta token {masuk, keluar, cache}. TarifKosong bila belum
    lengkap. Harga tidak pernah ditebak (spesifikasi <larangan>).
    """
    atur = atur or dm.pengaturan()
    masuk, keluar = _angka(atur.get("tarif_masuk_per_juta")), _angka(atur.get("tarif_keluar_per_juta"))
    if masuk is None or keluar is None:
        raise TarifKosong("Tarif token AI belum diisi (Mapping Harga → Pengaturan → Tarif token & anggaran AI). "
                          "Helipod tidak mengirim biaya per panggilan, jadi anggaran Rp25.000/hari "
                          "tidak bisa dijaga tanpa tarif.")
    cache = _angka(atur.get("tarif_cache_per_juta"))
    kali = 1.0
    if str(atur.get("tarif_mata_uang") or "IDR").upper() == "USD":
        kurs = _angka(atur.get("tarif_kurs_usd"))
        if not kurs:
            raise TarifKosong("Tarif dalam USD, tetapi kurs USD→Rp belum diisi.")
        kali = kurs
    return {"masuk": masuk * kali, "keluar": keluar * kali,
            "cache": (cache if cache is not None else masuk) * kali}


def biaya_dari_usage(usage, trf):
    masuk = int(usage.get("prompt_tokens") or 0)
    keluar = int(usage.get("completion_tokens") or 0)
    cache = int(((usage.get("prompt_tokens_details") or {}).get("cached_tokens")) or 0)
    return ((masuk - cache) * trf["masuk"] + cache * trf["cache"] + keluar * trf["keluar"]) / 1e6


class Anggaran:
    """
    Penjaga biaya satu proses. Thread-safe: panggilan AI berjalan paralel.
    Cadangan = biaya maksimum (token masukan diperkirakan + batas token keluaran).
    """

    def __init__(self, proses_id=None, atur=None, cb=None):
        self.atur = atur or dm.pengaturan()
        self.trf = tarif(self.atur)
        self.proses_id = proses_id
        self.cb = cb
        self._lock = threading.Lock()
        self._dicadangkan = 0.0
        self._peringatan = False
        self.dipakai_proses = 0.0

    def _batas(self):
        return {"harian": _angka(self.atur.get("anggaran_ai_harian")) or 0,
                "bulanan": _angka(self.atur.get("anggaran_ai_bulanan")) or 0,
                "proses": _angka(self.atur.get("anggaran_ai_proses")) or 0}

    def terpakai(self):
        hari = dm.tanggal_hari_ini()
        return {"harian": dm.biaya_ai(tanggal=hari)["biaya"],
                "bulanan": dm.biaya_ai(bulan=hari[:7])["biaya"],
                "proses": self.dipakai_proses}

    def cadangkan(self, teks_masuk, maks_keluar):
        est = (len(teks_masuk) / KARAKTER_PER_TOKEN * self.trf["masuk"]
               + maks_keluar * self.trf["keluar"]) / 1e6
        with self._lock:
            pakai, batas = self.terpakai(), self._batas()
            for jenis, b in batas.items():
                if b and pakai[jenis] + self._dicadangkan + est > b:
                    raise AnggaranHabis(
                        f"anggaran AI {jenis} Rp{b:,.0f} tidak cukup "
                        f"(terpakai Rp{pakai[jenis]:,.0f}, dicadangkan Rp{self._dicadangkan:,.0f}, "
                        f"panggilan ini maks Rp{est:,.0f})".replace(",", "."))
            self._dicadangkan += est
            if (not self._peringatan and batas["harian"]
                    and pakai["harian"] + self._dicadangkan >= 0.8 * batas["harian"]):
                self._peringatan = True
                if self.cb:
                    self.cb(None, "⚠ Biaya AI hari ini sudah mencapai 80% anggaran harian.", 0)
        return est

    def lepas(self, est, biaya_nyata):
        with self._lock:
            self._dicadangkan = max(0.0, self._dicadangkan - est)
            self.dipakai_proses += biaya_nyata


# ─── Panggilan inti ───────────────────────────────────────────────────────────

def _hash(versi, model, data):
    mentah = json.dumps({"v": versi, "m": model, "d": data}, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(mentah.encode("utf-8")).hexdigest()


def _panggil(jenis, versi, skema, data, validasi, anggaran, proses_id=None, model=None):
    """
    Satu tugas AI: cache → cadangan anggaran → panggil (maks 2x bila tidak valid).
    `model`: ganti model untuk panggilan ini saja (uji pembanding model, Fase 3).
    Return (hasil_tervalidasi, info {log_id, dari_cache, biaya, token}).
    """
    cfg = konfigurasi_koneksi()
    if model:
        cfg = dict(cfg, model=model)
    if not cfg["api_key"]:
        raise GalatAI("Kunci API Helipod belum diisi.", fatal=True)
    h = _hash(versi, cfg["model"], data)
    lama = dm.log_ai_cari(h)
    if lama:
        try:
            hasil = validasi(helipod.ambil_json(lama["output"]))
            return hasil, {"log_id": lama["id"], "dari_cache": True, "biaya": 0.0, "token": 0}
        except (helipod.GalatAI, ValueError):
            pass
    system = baca_prompt(versi)
    user = json.dumps(data, ensure_ascii=False)
    pesan = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    maks = MAKS_TOKEN[jenis]
    galat_terakhir = ""
    for coba in range(2):
        est = anggaran.cadangkan(system + user, maks)
        biaya, usage, isi, status, galat = 0.0, {}, "", "ok", ""
        try:
            r = helipod.chat_lengkap(cfg, pesan, max_tokens=maks, naikkan_batas=False,
                                     response_format={"type": "json_schema",
                                                      "json_schema": skema},
                                     timeout=300)
            usage, isi = r["usage"], r["isi"]
        except helipod.GalatAI as e:
            usage, status, galat = getattr(e, "usage", {}) or {}, "galat", str(e)
            biaya = biaya_dari_usage(usage, anggaran.trf)
            anggaran.lepas(est, biaya)
            _log(jenis, versi, cfg, h, user, "", usage, biaya, status, galat, proses_id)
            if e.fatal:
                raise GalatAI(str(e), fatal=True)
            galat_terakhir = galat
            continue
        biaya = biaya_dari_usage(usage, anggaran.trf)
        anggaran.lepas(est, biaya)
        try:
            hasil = validasi(helipod.ambil_json(isi))
        except (helipod.GalatAI, ValueError) as e:
            _log(jenis, versi, cfg, h, user, isi, usage, biaya, "tidak_valid", str(e), proses_id)
            galat_terakhir = f"balasan tidak valid: {e}"
            continue
        log_id = _log(jenis, versi, cfg, h, user, isi, usage, biaya, "ok", "", proses_id)
        return hasil, {"log_id": log_id, "dari_cache": False, "biaya": biaya,
                       "token": int(usage.get("total_tokens") or 0)}
    raise GalatAI(galat_terakhir or "AI gagal")


def _log(jenis, versi, cfg, h, user, isi, usage, biaya, status, galat, proses_id):
    return dm.log_ai_simpan({
        "jenis": jenis, "versi_prompt": versi, "model": cfg["model"], "hash_input": h,
        "input": user, "output": isi,
        "token_masuk": int(usage.get("prompt_tokens") or 0),
        "token_keluar": int(usage.get("completion_tokens") or 0),
        "token_reasoning": int(((usage.get("completion_tokens_details") or {})
                                .get("reasoning_tokens")) or 0),
        "token_cache": int(((usage.get("prompt_tokens_details") or {})
                            .get("cached_tokens")) or 0),
        "biaya": biaya, "status": status, "galat": galat[:500], "proses_id": proses_id,
    })


# ─── Prompt A ─────────────────────────────────────────────────────────────────

def _ada_di_teks(potongan, teks):
    """Kode model benar-benar ada di teks asli (spasi & huruf besar diabaikan)."""
    a = re.sub(r"\s+", "", str(potongan or "")).lower()
    b = re.sub(r"\s+", "", str(teks or "")).lower()
    return bool(a) and a in b


_NEGASI = {"bukan", "tanpa", "non", "no", "tidak", "without"}


def validasi_a(produk):
    """Validator balasan Prompt A untuk daftar `produk` [{id, nama}]."""
    nama = {p["id"]: p["nama"] for p in produk}

    def periksa(d):
        hasil = d.get("hasil") if isinstance(d, dict) else None
        if not isinstance(hasil, list):
            raise ValueError("field 'hasil' tidak ada")
        keluar = {}
        for h in hasil:
            if not isinstance(h, dict) or h.get("id") not in nama:
                raise ValueError(f"id tidak dikenal: {h.get('id') if isinstance(h, dict) else h}")
            if h.get("kategori") not in KATEGORI_A:
                raise ValueError(f"kategori tidak sah: {h.get('kategori')}")
            kunci = h.get("kata_kunci_cari")
            if not isinstance(kunci, list) or not 1 <= len(kunci) <= 3:
                raise ValueError("kata_kunci_cari harus 1–3 frasa")
            for f in ("kata_wajib", "kata_terlarang"):
                if not isinstance(h.get(f), list):
                    raise ValueError(f"{f} harus list")
            catatan = []
            # Kata negasi dari saudara ("bukan heatsink") bukan pembeda produk.
            negasi = [k for k in h["kata_terlarang"] if str(k).strip().lower() in _NEGASI]
            if negasi:
                h["kata_terlarang"] = [k for k in h["kata_terlarang"] if k not in negasi]
                catatan.append(f"kata negasi dibuang dari kata_terlarang: {negasi}")
            if h.get("kode_model") and not _ada_di_teks(h["kode_model"], nama[h["id"]]):
                # Spesifikasi: kode_model WAJIB ada di teks asli. Kode karangan
                # dibuang, barang ditandai perlu konfirmasi.
                catatan.append(f"kode_model '{h['kode_model']}' tidak ada di nama asli — dibuang")
                h["kode_model"] = None
                h["perlu_konfirmasi"] = True
            cap = h.get("kapasitas_gb")
            if cap is not None and not isinstance(cap, int):
                raise ValueError("kapasitas_gb harus bilangan bulat")
            cap_teks = kapasitas_gb(nama[h["id"]])
            if cap is not None and cap_teks and cap not in cap_teks:
                catatan.append(f"kapasitas {cap}GB tidak sesuai nama asli")
                h["perlu_konfirmasi"] = True
            h["_catatan_validasi"] = "; ".join(catatan)
            keluar[h["id"]] = h
        hilang = set(nama) - set(keluar)
        if hilang:
            raise ValueError(f"produk tidak dijawab: {sorted(hilang)[:5]}")
        return keluar

    return periksa


def prompt_a(sheet, produk, saudara, anggaran, proses_id=None):
    """
    produk = [{id, nama}] (≤ 20), saudara = nama produk lain di sheet yang sama.
    Return ({id: hasil}, info).
    """
    data = {"sheet": sheet, "produk": [{"id": p["id"], "nama": p["nama"]} for p in produk],
            "saudara": list(saudara)}
    return _panggil("A", VERSI_A, SKEMA_A, data, validasi_a(produk), anggaran, proses_id)


# ─── Prompt B ─────────────────────────────────────────────────────────────────

def validasi_b(kandidat):
    ids = {k["id"] for k in kandidat}

    def periksa(d):
        nilai = d.get("penilaian") if isinstance(d, dict) else None
        if not isinstance(nilai, list):
            raise ValueError("field 'penilaian' tidak ada")
        keluar = {}
        for p in nilai:
            if not isinstance(p, dict):
                raise ValueError("penilaian bukan objek")
            if p.get("id") not in ids:
                # Spesifikasi <alur> 6: id kandidat harus benar-benar ada di input.
                raise ValueError(f"id kandidat tidak ada di input: {p.get('id')}")
            if p.get("putusan") not in PUTUSAN_B:
                raise ValueError(f"putusan tidak sah: {p.get('putusan')}")
            if not isinstance(p.get("perbedaan"), list):
                raise ValueError("perbedaan harus list")
            keluar[p["id"]] = {"putusan": p["putusan"],
                               "kutipan_bukti": str(p.get("kutipan_bukti") or ""),
                               "perbedaan": [str(x) for x in p["perbedaan"]]}
        hilang = ids - set(keluar)
        if hilang:
            raise ValueError(f"kandidat tidak dinilai: {sorted(hilang)[:5]}")
        return keluar

    return periksa


def prompt_b(target, saudara, toko, kandidat, anggaran, nama_lama_disamakan=False,
             contoh=None, proses_id=None, model=None):
    """
    target = {nama_asli, kode_model, kapasitas_gb, kata_wajib, kata_terlarang}
    kandidat = [{id, judul, varian, spesifikasi}] — TANPA harga.
    Return ({id: {putusan, kutipan_bukti, perbedaan}}, info).
    """
    data = {"target": target, "saudara": list(saudara), "toko": toko,
            "kandidat": [{"id": k["id"], "judul": k.get("judul") or "",
                          "varian": k.get("varian") or "",
                          "spesifikasi": k.get("spesifikasi") or ""}
                         for k in kandidat[:MAKS_KANDIDAT_B]]}
    if nama_lama_disamakan:
        data["nama_lama_disamakan"] = True
    if contoh:
        data["contoh_terverifikasi"] = contoh
    return _panggil("B", VERSI_B, SKEMA_B, data, validasi_b(data["kandidat"]), anggaran,
                    proses_id, model)


# ─── Bantu ────────────────────────────────────────────────────────────────────

def kapasitas_gb(teks):
    """Semua kapasitas di teks dalam GB (1TB = 1000GB)."""
    hasil = set()
    for m in re.finditer(r"(\d+(?:[.,]\d+)?)\s*(tb|gb)\b", T.rapikan(teks).lower()):
        n = float(m.group(1).replace(",", "."))
        hasil.add(int(round(n * 1000)) if m.group(2) == "tb" else int(round(n)))
    return hasil
