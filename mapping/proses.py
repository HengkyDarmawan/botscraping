"""
mapping/proses.py — satu proses Mapping Harga (job latar).

Alur (spesifikasi <alur>, <keyword>, <status_hasil>):
  1. RENCANA   : baris template terpilih → tugas per SEL (HARGA JUAL toko sendiri
                 + HARGA KOMPETITOR), dikelompokkan per toko lalu per barang.
                 "TIDAK USAH CEK" dilewati dan tidak diubah.
  2. KEYWORD   : keyword berkas; barang tanpa keyword → Prompt A.
  3. KANDIDAT  : per toko, satu kali buka: keyword keluarga SEKALI, lalu
                 keyword 1–3 untuk barang yang belum ketemu, lalu etalase merek.
  4. COCOKKAN  : a) pasangan SAH tersimpan → pakai (judul berubah = nilai ulang)
                 b) aturan kata wajib/terlarang/kapasitas/saudara
                 d) Prompt B untuk yang RAGU (tanpa harga)
                 e) sisanya REVIEW. Validasi kode berhak membatalkan b & d.
  5. HARGA     : harga sebelum kupon (lihat ambil_harga.tentukan_harga);
                 beberapa listing sah → termurah yang berstok; penjaga harga per sel.
  6. SIMPAN    : riwayat_harga (barang × toko × hari), hasil per sel, pasangan.
Proses bisa dilanjutkan: toko yang sudah selesai tidak diulang.
"""
import asyncio
import json
import time
import traceback
from collections import OrderedDict

import db_mapping as dm

from . import ai as AI
from . import ambil_harga as AH
from . import cocok as CK
from . import excel_baca
from . import konfigurasi as K
from . import keyword as KW
from . import teks as T

STATUS_TULIS = {"SAH": "tulis", "TIDAK_DITEMUKAN": "strip", "STOK_HABIS": "strip",
                "REVIEW": "kuning", "DIBLOKIR": "abu", "GAGAL": "abu"}


# ─── Rencana ──────────────────────────────────────────────────────────────────

def _master_id_dari_nama(idx, master, platform, nama):
    i = idx.cari_nama(platform, nama)
    return master[i]["id"] if i is not None else None


def rencana(sumber_id, sheet, platform, blok=None, toko_ids=None, cari=""):
    """
    Tugas per sel. Return dict {tugas[], toko{master_id: ringkas}, produk, lewati, tanpa_toko}.
    Tidak menyentuh jaringan — dipakai juga untuk pratinjau "Hitung tugas".
    """
    rows = dm.baris(sumber_id, sheet=sheet, platform=platform, cari=T.rapikan(cari), batas=5000)
    blok = set(int(b) for b in blok or [])
    master = dm.master_daftar()
    idx = excel_baca.IndeksToko(master)
    nama_master = {m["id"]: m["nama"] for m in master}
    tugas, lewati, tanpa_toko = [], [], []
    for r in rows:
        if not r["lengkap"] or (blok and r["blok_ke"] not in blok):
            continue
        dasar = {"baris_id": r["id"], "sheet": r["sheet"], "baris": r["baris"],
                 "platform": r["platform"], "blok_ke": r["blok_ke"], "produk": r["produk_rapi"],
                 "kunci_produk": r["kunci_produk"], "modal": r.get("modal_angka"),
                 "harga_jual": r.get("harga_jual_angka"),
                 "harga_jual_jenis": r.get("harga_jual_jenis")}
        if r.get("sel_harga_jual"):
            mid = _master_id_dari_nama(idx, master, r["platform"], r.get("toko_sendiri"))
            t = dict(dasar, peran="sendiri", master_id=mid, toko=nama_master.get(mid) or
                     r.get("toko_sendiri") or "", sel=r["sel_harga_jual"],
                     isi_lama=r.get("harga_jual_asli"), jenis_lama=r.get("harga_jual_jenis"))
            (tugas if mid else tanpa_toko).append(t)
        for s in r["slot"]:
            t = dict(dasar, peran="kompetitor", master_id=s.get("master_id"),
                     toko=nama_master.get(s.get("master_id")) or s.get("kompetitor_asli") or "",
                     sel=s["sel_harga"], isi_lama=s.get("isi_asli"), jenis_lama=s.get("isi_jenis"),
                     status_toko=s.get("status_toko"))
            if s.get("isi_jenis") == "tidak_usah_cek":
                lewati.append(t)
            elif not s.get("master_id"):
                tanpa_toko.append(t)
            else:
                tugas.append(t)
    if toko_ids:
        pilih = set(int(x) for x in toko_ids)
        tugas = [t for t in tugas if t["master_id"] in pilih]
        lewati = [t for t in lewati if t["master_id"] in pilih]
        tanpa_toko = []
    per_toko = OrderedDict()
    for t in tugas:
        d = per_toko.setdefault(t["master_id"], {"master_id": t["master_id"], "nama": t["toko"],
                                                 "sel": 0, "produk": set(), "sendiri": 0})
        d["sel"] += 1
        d["produk"].add(t["kunci_produk"])
        d["sendiri"] += t["peran"] == "sendiri"
    for d in per_toko.values():
        d["produk"] = len(d["produk"])
    return {"tugas": tugas, "toko": list(per_toko.values()), "lewati": lewati,
            "tanpa_toko": tanpa_toko,
            "produk": len({t["kunci_produk"] for t in tugas})}


def pratinjau(sumber_id, sheet, platform, blok=None, toko_ids=None, cari=""):
    """Jumlah tugas & perkiraan biaya AI MAKSIMUM sebelum jalan."""
    r = rencana(sumber_id, sheet, platform, blok, toko_ids, cari)
    kw = dm.keyword_peta(sheet)
    produk = {t["kunci_produk"]: t["produk"] for t in r["tugas"]}
    tanpa_kw = [p for k, p in produk.items() if (sheet, k) not in kw]
    perlu = sorted({kw[(sheet, k)]["konfirmasi"] or "?" for k in produk
                    if (sheet, k) in kw and kw[(sheet, k)]["status"] != "Siap"})
    n_perlu = sum(1 for k in produk if (sheet, k) in kw and kw[(sheet, k)]["status"] != "Siap")
    pasangan_produk_toko = len({(t["kunci_produk"], t["master_id"]) for t in r["tugas"]})
    n_a = -(-len(tanpa_kw) // AI.MAKS_PRODUK_A) if tanpa_kw else 0
    biaya = {"tarif_terisi": False}
    atur = dm.pengaturan()
    try:
        trf = AI.tarif(atur)
        len_a = len(AI.baca_prompt(AI.VERSI_A)) + 3000
        len_b = len(AI.baca_prompt(AI.VERSI_B)) + 2500
        per_a = (len_a / AI.KARAKTER_PER_TOKEN * trf["masuk"] + AI.MAKS_TOKEN["A"] * trf["keluar"]) / 1e6
        per_b = (len_b / AI.KARAKTER_PER_TOKEN * trf["masuk"] + AI.MAKS_TOKEN["B"] * trf["keluar"]) / 1e6
        biaya = {"tarif_terisi": True, "per_a": per_a, "per_b": per_b,
                 "maks": n_a * per_a + pasangan_produk_toko * per_b}
    except AI.TarifKosong as e:
        biaya["pesan"] = str(e)
    hari = dm.tanggal_hari_ini()
    return {
        "sel": len(r["tugas"]), "produk": r["produk"], "toko": r["toko"],
        "lewati": len(r["lewati"]), "tanpa_toko": len(r["tanpa_toko"]),
        "tanpa_keyword": tanpa_kw, "perlu_jawaban": n_perlu, "kode_perlu": perlu,
        "panggilan_a": n_a, "panggilan_b_maks": pasangan_produk_toko,
        "biaya": biaya, "terpakai_hari_ini": dm.biaya_ai(tanggal=hari)["biaya"],
        "anggaran_harian": float(atur.get("anggaran_ai_harian") or 0),
        "jam_sibuk": AI.jam_sibuk(), "hindari_jam_sibuk": atur.get("hindari_jam_sibuk") == "1",
        "koneksi": AI.status_koneksi(),
    }


# ─── Bantu bersama (proses & penilai set uji) ────────────────────────────────

def nama_lama_dipisah(kw, jawaban):
    """Q4: listing bernama lama → True dipisah, False boleh disamakan, None belum dijawab."""
    if kw.get("konfirmasi") != K.KONFIRMASI_NAMA_LAMA:
        return None if kw.get("kw3") else True
    jawab = jawaban.get(K.KONFIRMASI_NAMA_LAMA) or ""
    if not jawab.strip():
        return None
    return not KW.jawaban_ya(jawab)


def bahan_prompt_b(t, kw, saudara_semua, ragu):
    """Target, saudara (≤15, berbagi token inti), dan kandidat untuk Prompt B — tanpa harga."""
    inti = set(x for f in t["wajib_inti"] for x in f)
    saudara = [s["nama"] for s in saudara_semua if s["nama"] != t["nama"]
               and set(x for f in s["wajib_inti"] for x in f) & inti][:15]
    kode = next((f[0] for f in t["wajib_inti"] if len(f) == 1 and any(ch.isdigit() for ch in f[0])), None)
    target = {"nama_asli": t["nama"], "kode_model": kode,
              "kapasitas_gb": next(iter(t["kapasitas"])) if len(t["kapasitas"]) == 1 else None,
              "kata_wajib": kw.get("kata_wajib") or [" ".join(f) for f in t["wajib"]],
              "kata_terlarang": kw.get("kata_terlarang") or [" ".join(f) for f in t["terlarang"]]}
    kandidat = [{"id": c["id"], "judul": c["judul"], "varian": c.get("varian") or "",
                 "spesifikasi": ""} for c in ragu]
    return target, saudara, kandidat


# ─── Job ──────────────────────────────────────────────────────────────────────

def jalankan_job(params, cb, should_stop):
    """Dipanggil app._jalankan di thread. Return label (non-kosong = selesai)."""
    pid = params["proses_id"]
    mulai = time.time()
    try:
        ringkas = asyncio.run(Proses(pid, cb, should_stop).jalan())
    except Exception as e:
        dm.proses_ubah(pid, status="galat", selesai=dm._now(),
                       catatan=f"{type(e).__name__}: {e}")
        cb(None, f"❌ Proses #{pid} galat: {type(e).__name__}: {e}", 0)
        cb(None, traceback.format_exc()[-1500:], 0)
        raise
    status = "dihentikan" if should_stop() else "selesai"
    ringkas["detik"] = int(time.time() - mulai)
    dm.proses_ubah(pid, status=status, selesai=dm._now(), ringkasan=ringkas,
                   biaya_ai=ringkas.get("biaya_ai", 0))
    return f"mapping_proses_{pid}"


class Proses:
    def __init__(self, proses_id, cb, should_stop):
        self.p = dm.proses_get(proses_id)
        self.pid = proses_id
        self.cb = cb
        self.berhenti = should_stop
        self.pil = self.p["pilihan"]
        self.atur = dm.pengaturan()
        self.umur_cache = float(self.atur.get("umur_cache_jam") or 0)
        self.paksa = bool(self.pil.get("paksa_segar"))
        self.stat = {"ai_b": 0, "ai_b_cache": 0, "ai_a": 0, "ai_galat": 0, "halaman_produk": 0,
                     "pencarian": 0, "biaya_ai": 0.0}
        self.ai_boleh, self.ai_alasan, self.anggaran = self._siapkan_ai()

    def log(self, msg, pct=None):
        self.cb(pct, msg, 0)

    # ── AI ──
    def _siapkan_ai(self):
        if not self.pil.get("pakai_ai", True):
            return False, "AI dimatikan untuk proses ini", None
        if not AI.status_koneksi()["kunci_terisi"]:
            return False, "kunci API Helipod belum diisi", None
        if (self.atur.get("hindari_jam_sibuk") == "1" and AI.jam_sibuk()
                and not self.pil.get("abaikan_jam_sibuk")):
            return False, "jam sibuk DeepSeek (Sen–Jum 08–11 & 13–17 WIB) — AI ditunda", None
        try:
            return True, "", AI.Anggaran(self.pid, self.atur, self.cb)
        except AI.TarifKosong as e:
            return False, str(e), None

    # ── Jalan ──
    async def jalan(self):
        pil = self.pil
        r = rencana(self.p["sumber_id"], pil["sheet"], pil["platform"], pil.get("blok"),
                    pil.get("toko_ids"), pil.get("cari") or "")
        self.sheet = pil["sheet"]
        self.tugas = r["tugas"]
        self.log(f"▶ Proses #{self.pid}: {pil['sheet']} / {pil['platform']} — {len(r['tugas'])} sel, "
                 f"{r['produk']} barang, {len(r['toko'])} toko"
                 + (f"; {len(r['lewati'])} sel TIDAK USAH CEK dilewati" if r["lewati"] else ""), 1)
        if not self.ai_boleh:
            self.log(f"ℹ AI tidak dipakai: {self.ai_alasan}. Kasus ragu masuk REVIEW.")
        # Sel tanpa toko dikenal / TIDAK USAH CEK — dicatat sekali.
        if not self.p["toko_selesai"]:
            dm.hasil_simpan(self.pid, [self._sel(t, "REVIEW", None, "e", "kuning",
                                                 "toko belum dikenal (tambahkan alias di Pengaturan)")
                                       for t in r["tanpa_toko"]]
                            + [self._sel(t, "LEWATI", None, "", "lewati", "TIDAK USAH CEK")
                               for t in r["lewati"]])

        self.kw = dm.keyword_peta(self.sheet)
        self.jawaban = dm.jawaban_konfirmasi()
        await self._prompt_a()
        self._bangun_target()

        selesai = set(self.p["toko_selesai"])
        toko_list = [t for t in r["toko"] if t["master_id"] not in selesai]
        if selesai:
            self.log(f"↻ Melanjutkan: {len(selesai)} toko sudah selesai sebelumnya dilewati.")
        if toko_list:
            async with AH.sesi_browser(self.cb, headless=not self.pil.get("tampilkan_browser")) as page:
                for i, tk in enumerate(toko_list):
                    if self.berhenti():
                        break
                    pct = 5 + int(90 * i / max(1, len(toko_list)))
                    await self._toko(page, dm.master_get(tk["master_id"]), pct)
                    if not self.berhenti():
                        selesai.add(tk["master_id"])
                        dm.proses_ubah(self.pid, toko_selesai=sorted(selesai))
        self._penjaga_median()
        return self._ringkasan()

    # ── Prompt A ──
    async def _prompt_a(self):
        produk = OrderedDict((t["kunci_produk"], t["produk"]) for t in self.tugas)
        tanpa = [(k, n) for k, n in produk.items() if (self.sheet, k) not in self.kw]
        banding = [(k, n) for k, n in produk.items()] if self.pil.get("banding_prompt_a") else []
        target = OrderedDict(tanpa + [b for b in banding if b not in tanpa])
        if not target:
            return
        if not self.ai_boleh:
            if tanpa:
                self.log(f"⚠ {len(tanpa)} barang tanpa keyword dan AI tidak tersedia — "
                         f"barang itu tidak bisa SAH otomatis.")
            return
        saudara_semua = [k.get("nama") for k in self.kw.values()] + list(produk.values())
        saudara_semua = list(dict.fromkeys(saudara_semua))
        item = list(target.items())
        self.log(f"🧠 Prompt A: {len(item)} barang ({len(tanpa)} tanpa keyword"
                 + (f", {len(item) - len(tanpa)} pembanding mutu" if banding else "") + ")")
        sem = asyncio.Semaphore(max(1, min(10, int(float(self.atur.get("ai_bersamaan") or 4)))))

        async def satu(bagian):
            daftar = [{"id": f"p{j}", "nama": n} for j, (_, n) in enumerate(bagian)]
            nama_bagian = {n for _, n in bagian}
            saudara = [s for s in saudara_semua if s not in nama_bagian][:60]
            async with sem:
                if self.berhenti() or not self.ai_boleh:
                    return
                try:
                    hasil, info = await asyncio.to_thread(AI.prompt_a, self.sheet, daftar, saudara,
                                                          self.anggaran, self.pid)
                except (AI.AnggaranHabis, AI.GalatAI) as e:
                    self.stat["ai_galat"] += 1
                    self.log(f"⚠ Prompt A gagal untuk {len(bagian)} barang: {e}")
                    if isinstance(e, AI.GalatAI) and e.fatal:
                        self.ai_boleh, self.ai_alasan = False, str(e)
                    return
            self.stat["ai_a"] += 1
            self.stat["biaya_ai"] += info["biaya"]
            for j, (kunci, nama) in enumerate(bagian):
                h = hasil[f"p{j}"]
                dm.spesifikasi_simpan(self.sheet, kunci, nama, h, AI.VERSI_A,
                                      AI.konfigurasi_koneksi()["model"],
                                      not h.get("_catatan_validasi"), h.get("_catatan_validasi", ""),
                                      info["log_id"])
                if (self.sheet, kunci) not in self.kw:
                    dm.keyword_tambah_prompt_a(self.sheet, kunci, nama, h)

        await asyncio.gather(*(satu(item[i:i + AI.MAKS_PRODUK_A])
                               for i in range(0, len(item), AI.MAKS_PRODUK_A)))
        self.kw = dm.keyword_peta(self.sheet)

    def _bangun_target(self):
        self.target = {}
        for (sh, kunci), kw in self.kw.items():
            self.target[kunci] = CK.target_dari_keyword(kw["nama"], kw, sh)
        for t in self.tugas:
            if t["kunci_produk"] not in self.target:
                self.target[t["kunci_produk"]] = CK.target_dari_keyword(t["produk"], None, self.sheet)
        self.saudara = [v for v in self.target.values()]

    def _nama_lama_dipisah(self, kunci):
        return nama_lama_dipisah(self.kw.get((self.sheet, kunci)) or {}, self.jawaban)

    # ── Jejak scraping (tersimpan di log_scraping) ──
    def _catat(self, toko, jenis, tingkat, **kw):
        try:
            dm.scraping_catat(proses_id=self.pid, set_id=getattr(self, "set_id", None),
                              master_id=toko.id, toko=toko.nama, jenis=jenis, tingkat=tingkat, **kw)
        except Exception as e:                      # jejak tidak boleh menggagalkan proses
            self.log(f"  (jejak scraping tidak tersimpan: {e})")

    @staticmethod
    def tingkat_cari(n, galat):
        if galat:
            return "info" if str(galat).startswith("tidak ada etalase bernama") else "galat"
        return "ok" if n else "kosong"

    # ── Satu toko ──
    async def _toko(self, page, master, pct):
        toko = AH.Toko(master)
        tugas = [t for t in self.tugas if t["master_id"] == toko.id]
        produk = OrderedDict()
        for t in tugas:
            produk.setdefault(t["kunci_produk"], []).append(t)
        self.log(f"🏪 {toko.nama} ({toko.platform}): {len(produk)} barang, {len(tugas)} sel", pct)
        pacer = AH.S.Pacer(self.cb, jeda_min=1.5, jeda_maks=3.0, maks_req=400)
        hasil_produk = {}
        try:
            galat = await AH.siapkan_toko(page, toko, pacer, None)
            if galat and not toko.shop_id:
                self.log(f"  ↳ shop_id tidak terbaca ({galat}) — pakai halaman pencarian toko")
                self._catat(toko, "toko", "info", galat=f"shop_id tidak terbaca: {galat}")
            pool, gagal_cari = await self._kumpulkan(page, toko, produk, pacer)
            await self._detail(page, toko, produk, pool, pacer)
            hasil_produk = await self._putuskan(toko, produk, pool, gagal_cari)
        except AH.Diblokir as e:
            self.log(f"  ⛔ {toko.nama} DIBLOKIR: {e} — toko ini dihentikan untuk sesi ini.")
            self._catat(toko, "toko", "blokir", galat=str(e))
            for k in produk:
                hasil_produk.setdefault(k, {"status": "DIBLOKIR", "langkah": "", "catatan": str(e)})
        except Exception as e:
            self.log(f"  ❌ {toko.nama} GAGAL: {type(e).__name__}: {e}")
            self._catat(toko, "toko", "galat", galat=f"{type(e).__name__}: {e}")
            for k in produk:
                hasil_produk.setdefault(k, {"status": "GAGAL", "langkah": "",
                                            "catatan": f"{type(e).__name__}: {e}"})
        if self.berhenti() and len(hasil_produk) < len(produk):
            self.log(f"  ⏹ {toko.nama}: dihentikan sebelum selesai — toko ini diulang saat dilanjutkan.")
            self._catat(toko, "toko", "henti", galat="dihentikan sebelum selesai")
            return
        if not any(h.get("status") in ("DIBLOKIR", "GAGAL") for h in hasil_produk.values()):
            self._catat(toko, "toko", "ok", n=len(produk))
        self._simpan_toko(toko, produk, hasil_produk)

    # ── Kandidat ──
    def _cache_cari(self, toko, jenis, kata):
        if self.paksa:
            return None
        return dm.kandidat_cache_ambil(toko.id, jenis, kata, self.umur_cache)

    async def _cari(self, page, toko, kata, pool, pacer, jenis="cari"):
        kata = T.rapikan(kata)
        if not kata or kata.lower() in self._sudah_cari:
            return True
        self._sudah_cari.add(kata.lower())
        c = self._cache_cari(toko, jenis, kata)
        if c is not None:
            rows, sumber, galat = c["hasil"], c["sumber"] + " (cache)", ""
        else:
            self.stat["pencarian"] += 1
            if jenis == "etalase":
                rows, sumber, galat = await AH.cari_etalase(page, toko, kata.split("|"), pacer, None)
            else:
                rows, sumber, galat = await AH.cari(page, toko, kata, pacer, None)
            if not galat:
                dm.kandidat_cache_simpan(toko.id, jenis, kata, rows, sumber)
        baru = 0
        for r in rows:
            lid = r.get("listing_id")
            if lid and lid not in pool:
                pool[lid] = dict(r)
                baru += 1
            elif lid and r.get("sumber") == "api" and pool[lid].get("sumber") != "api":
                pool[lid].update(r)          # harga API lebih tepercaya
        self.log(f"  ↳ {'etalase' if jenis == 'etalase' else 'cari'} '{kata}' [{sumber}]: "
                 f"{len(rows)} listing, {baru} baru" + (f" — galat: {galat}" if galat else ""))
        self._catat(toko, jenis, self.tingkat_cari(len(rows), galat), kata=kata, sumber=sumber,
                    n=len(rows), baru=baru, galat=galat)
        return not galat

    def _kandidat(self, pool, kunci, toko):
        """Pool listing → kandidat per varian, tanpa pasangan DITOLAK."""
        tolak = {(p["listing_id"], p["varian_id"] or "") for p in
                 dm.pasangan_daftar(self.sheet, kunci, toko.id) if p["status"] == "DITOLAK"}
        keluar = []
        for lid, L in pool.items():
            varian = ((L.get("detail") or {}).get("varian")) or []
            if varian:
                for v in varian:
                    if (lid, v["varian_id"]) in tolak:
                        continue
                    keluar.append({"id": f"{lid}#{v['varian_id']}", "listing_id": lid,
                                   "varian_id": v["varian_id"], "judul": L["judul"],
                                   "varian": v["nama"], "url": v.get("url") or L["url"]})
            elif (lid, "") not in tolak:
                keluar.append({"id": lid, "listing_id": lid, "varian_id": "", "judul": L["judul"],
                               "varian": "", "url": L["url"]})
        return keluar

    def _nilai(self, pool, kunci, toko):
        t = self.target[kunci]
        return CK.pilih_kandidat(t, self._kandidat(pool, kunci, toko), self.saudara,
                                 self._nama_lama_dipisah(kunci), AI.MAKS_KANDIDAT_B)

    def _ketemu(self, pool, kunci, toko):
        n = self._nilai(pool, kunci, toko)
        sah = {p["listing_id"] for p in dm.pasangan_daftar(self.sheet, kunci, toko.id)
               if p["status"] == "SAH"}
        return bool(n["sama"] or n["ragu"] or (sah & set(pool)))

    async def _kumpulkan(self, page, toko, produk, pacer):
        """Tangga pencarian. Return (pool, gagal_cari: set kunci yang pencariannya gagal)."""
        pool, self._sudah_cari = OrderedDict(), set()
        ok_semua = True
        keluarga = list(dict.fromkeys(
            (self.kw.get((self.sheet, k)) or {}).get("kw_keluarga") or "" for k in produk))
        for kata in keluarga:
            if self.berhenti():
                return pool, set()
            if kata:
                ok_semua &= await self._cari(page, toko, kata, pool, pacer)
        for tingkat in ("kw1", "kw2", "kw3"):
            belum = [k for k in produk if not self._ketemu(pool, k, toko)]
            for k in belum:
                if self.berhenti():
                    return pool, set()
                kw = self.kw.get((self.sheet, k)) or {}
                kata = kw.get(tingkat) or (self.target[k]["nama"] if tingkat == "kw1" else "")
                if kata:
                    ok_semua &= await self._cari(page, toko, kata, pool, pacer)
        belum = [k for k in produk if not self._ketemu(pool, k, toko)]
        if belum and not self.berhenti():
            merek = list(dict.fromkeys((self.kw.get((self.sheet, k)) or {}).get("merek") or ""
                                       for k in belum))
            kata = "|".join([m for m in merek if m] + [self.sheet])
            ok_semua &= await self._cari(page, toko, kata, pool, pacer, jenis="etalase")
        belum = {k for k in produk if not self._ketemu(pool, k, toko)}
        return pool, (belum if not ok_semua else set())

    async def _detail(self, page, toko, produk, pool, pacer):
        """Buka halaman produk untuk kandidat SAMA/RAGU & pasangan SAH (maks 2 putaran:
        varian yang baru terbaca bisa memunculkan kandidat baru)."""
        for _ in range(2):
            perlu = OrderedDict()
            for k in produk:
                n = self._nilai(pool, k, toko)
                for c in n["sama"] + n["ragu"]:
                    perlu[c["listing_id"]] = True
                for p in dm.pasangan_daftar(self.sheet, k, toko.id):
                    if p["status"] == "SAH" and p["listing_id"] in pool:
                        perlu[p["listing_id"]] = True
            perlu = [lid for lid in perlu if "detail" not in pool[lid]]
            if not perlu:
                return
            self.log(f"  ↳ membuka {len(perlu)} halaman produk (varian, stok, kupon)")
            for lid in perlu:
                if self.berhenti():
                    return
                L = pool[lid]
                d = None if self.paksa else dm.detail_ambil("tokopedia", lid)
                if d is None:
                    try:
                        d = await AH.detail(page, L["url"], pacer)
                        self.stat["halaman_produk"] += 1
                        dm.detail_simpan("tokopedia", lid, L["url"], d.get("judul"), d)
                    except AH.Diblokir:
                        raise
                    except Exception as e:
                        d = {"galat": f"{type(e).__name__}: {e}", "varian": []}
                        dm.detail_simpan("tokopedia", lid, L["url"], "", d, d["galat"])
                        self._catat(toko, "halaman", "galat", kata=L.get("url") or lid, galat=d["galat"])
                L["detail"] = d

    # ── Putuskan ──
    async def _putuskan(self, toko, produk, pool, gagal_cari):
        hasil, perlu_ai = {}, []
        for k in produk:
            if self.berhenti():
                return hasil
            if k in gagal_cari:
                hasil[k] = {"status": "GAGAL", "langkah": "",
                            "catatan": "pencarian di toko gagal (bukan 'tidak ditemukan')"}
                continue
            t = self.target[k]
            n = self._nilai(pool, k, toko)
            kand = {c["id"]: c for c in self._kandidat(pool, k, toko)}
            sah_a = []
            for p in dm.pasangan_daftar(self.sheet, k, toko.id):
                cid = p["listing_id"] + (f"#{p['varian_id']}" if p["varian_id"] else "")
                c = kand.get(cid)
                if p["status"] == "SAH" and c and \
                        CK.normalisasi(c["judul"]) == CK.normalisasi(p["judul_saat_sah"]) and \
                        CK.normalisasi(c["varian"]) == CK.normalisasi(p["varian_saat_sah"]):
                    sah_a.append(dict(c, langkah="a", alasan=f"pasangan {p['sumber']} tersimpan",
                                      pasangan_id=p["id"]))
            sama_b = []
            for c in n["sama"]:
                batal = CK.validasi_sama(t, c)
                if not batal:
                    sama_b.append(dict(c, langkah="b", alasan=c["alasan_aturan"]))
            ringkas = {"relevan": n["n_relevan"], "sama": len(n["sama"]), "ragu": len(n["ragu"]),
                       "beda": [(CK.ringkas_teks(c["judul"] + " " + c["varian"], 70), c["alasan_aturan"])
                                for c in n["beda"][:6]]}
            if sah_a or sama_b:
                hasil[k] = self._harga(k, toko, pool, sah_a or sama_b, ringkas)
            elif n["ragu"]:
                perlu_ai.append((k, n, ringkas))
            elif n["n_relevan"] == 0:
                hasil[k] = {"status": "TIDAK_DITEMUKAN", "langkah": "b", "bukti": ringkas,
                            "catatan": "tidak ada listing yang relevan di toko ini"}
            else:
                hasil[k] = {"status": "TIDAK_DITEMUKAN", "langkah": "b", "bukti": ringkas,
                            "catatan": f"{n['n_relevan']} listing dinilai aturan: semua barang lain"}
        if perlu_ai:
            await self._ai(toko, pool, perlu_ai, hasil)
        for k, h in hasil.items():
            st = (self.kw.get((self.sheet, k)) or {})
            if h["status"] in ("SAH", "STOK_HABIS"):
                if (self.sheet, k) not in self.kw:
                    h["catatan"] = "barang tanpa keyword (Prompt A tidak tersedia) — " + (h.get("catatan") or "")
                    h["status_asli"], h["status"] = h["status"], "REVIEW"
                elif st.get("status") != "Siap":
                    h["catatan"] = (f"keyword menunggu jawaban {st.get('konfirmasi') or 'konfirmasi'} — "
                                    + (h.get("catatan") or ""))
                    h["status_asli"], h["status"] = h["status"], "REVIEW"
        return hasil

    async def _ai(self, toko, pool, perlu_ai, hasil):
        if not self.ai_boleh:
            for k, n, ringkas in perlu_ai:
                hasil[k] = {"status": "REVIEW", "langkah": "e", "bukti": ringkas,
                            "catatan": f"{len(n['ragu'])} kandidat ragu; AI tidak dipakai ({self.ai_alasan})",
                            "kandidat_ragu": [self._ringkas_kand(c) for c in n["ragu"]]}
            return
        sem = asyncio.Semaphore(max(1, min(10, int(float(self.atur.get("ai_bersamaan") or 4)))))

        async def satu(k, n, ringkas):
            t = self.target[k]
            nama_lama = self._nama_lama_dipisah(k) is False
            target, saudara, kandidat = bahan_prompt_b(t, self.kw.get((self.sheet, k)) or {},
                                                       self.saudara, n["ragu"])
            async with sem:
                if self.berhenti():
                    return
                try:
                    putusan, info = await asyncio.to_thread(
                        AI.prompt_b, target, saudara, toko.nama, kandidat, self.anggaran,
                        nama_lama, None, self.pid)
                except (AI.AnggaranHabis, AI.GalatAI) as e:
                    self.stat["ai_galat"] += 1
                    if isinstance(e, AI.GalatAI) and e.fatal:
                        self.ai_boleh, self.ai_alasan = False, str(e)
                    hasil[k] = {"status": "REVIEW", "langkah": "e", "bukti": ringkas,
                                "catatan": f"AI tidak memutuskan: {e}",
                                "kandidat_ragu": [self._ringkas_kand(c) for c in n["ragu"]]}
                    return
            self.stat["ai_b_cache" if info["dari_cache"] else "ai_b"] += 1
            self.stat["biaya_ai"] += info["biaya"]
            ringkas["ai"] = {"log_id": info["log_id"], "dari_cache": info["dari_cache"],
                             "putusan": {cid: p["putusan"] for cid, p in putusan.items()}}
            sama, sisa_ragu, batal = [], [], []
            for c in n["ragu"]:
                p = putusan.get(c["id"]) or {}
                if p.get("putusan") == "SAMA":
                    alasan = CK.validasi_sama(t, c, nama_lama_disamakan=nama_lama)
                    if alasan:
                        batal.append((c, alasan))
                    else:
                        sama.append(dict(c, langkah="d", alasan=f"AI: {p.get('kutipan_bukti', '')[:80]}",
                                         log_ai_id=info["log_id"]))
                elif p.get("putusan") in ("RAGU", "BUTUH_DETAIL"):
                    sisa_ragu.append(dict(c, alasan_ai=p.get("putusan")))
            if sama:
                hasil[k] = self._harga(k, toko, pool, sama, ringkas)
            elif sisa_ragu or batal:
                catatan = []
                if sisa_ragu:
                    catatan.append(f"AI: {len(sisa_ragu)} kandidat {'/'.join(sorted({c['alasan_ai'] for c in sisa_ragu}))}")
                if batal:
                    catatan.append("SAMA dari AI dibatalkan validasi kode: "
                                   + "; ".join(a for _, a in batal[:2]))
                hasil[k] = {"status": "REVIEW", "langkah": "e", "bukti": ringkas,
                            "catatan": " | ".join(catatan),
                            "kandidat_ragu": [self._ringkas_kand(c) for c in sisa_ragu + [b for b, _ in batal]]}
            else:
                hasil[k] = {"status": "TIDAK_DITEMUKAN", "langkah": "d", "bukti": ringkas,
                            "catatan": f"AI menilai {len(n['ragu'])} kandidat ragu: semua BEDA"}

        self.log(f"  🤖 Prompt B: {len(perlu_ai)} barang dengan kandidat ragu")
        await asyncio.gather(*(satu(k, n, r) for k, n, r in perlu_ai))

    @staticmethod
    def _ringkas_kand(c):
        return {"id": c["id"], "judul": c["judul"], "varian": c["varian"], "url": c.get("url"),
                "alasan": c.get("alasan_aturan") or c.get("alasan_ai") or ""}

    def _harga(self, kunci, toko, pool, sah, ringkas):
        """Kandidat yang sudah dinyatakan barang yang sama → harga → status."""
        dihitung = []
        for c in sah:
            L = pool[c["listing_id"]]
            det = L.get("detail") or {}
            if det.get("galat") or not det:
                dihitung.append(dict(c, ragu=f"halaman produk gagal dibaca: {det.get('galat', '')}"))
                continue
            var = None
            if c["varian_id"]:
                var = next((v for v in det.get("varian") or [] if v["varian_id"] == c["varian_id"]), None)
            h = AH.tentukan_harga(L, det, var)
            dihitung.append(dict(c, **h))
        pasti = [d for d in dihitung if not d.get("ragu") and d.get("harga_dasar")]
        pilih, status = CK.pilih_termurah(pasti)
        if pilih is None:
            alasan = "; ".join(sorted({d.get("ragu") or "harga kosong" for d in dihitung}))
            return {"status": "REVIEW", "langkah": "e", "bukti": ringkas,
                    "catatan": f"barang cocok, harga belum pasti: {alasan}",
                    "kandidat_ragu": [self._ringkas_kand(c) for c in dihitung]}
        catatan = pilih.get("alasan") or ""
        if len(pasti) > 1:
            catatan += f" | {len(pasti)} listing sah, dipakai termurah{' berstok' if status == 'SAH' else ''}"
        if any(d.get("ragu") for d in dihitung):
            catatan += " | sebagian listing sah harganya belum pasti"
        return {"status": status, "langkah": pilih["langkah"], "pilih": pilih, "bukti": ringkas,
                "semua_sah": [{"id": d["id"], "harga_dasar": d.get("harga_dasar"), "stok": d.get("stok"),
                               "ragu": d.get("ragu", "")} for d in dihitung],
                "catatan": catatan.strip(" |")}

    # ── Simpan ──
    def _sel(self, t, status, harga, langkah, tindakan, catatan, riwayat_id=None):
        return {k: t.get(k) for k in ("baris_id", "sheet", "baris", "platform", "kunci_produk",
                                      "produk", "master_id", "toko", "peran", "isi_lama")} | {
            "sumber_id": self.p["sumber_id"], "sel_tujuan": t["sel"], "jenis_lama": t.get("jenis_lama"),
            "status": status, "harga_dasar": harga, "langkah": langkah, "tindakan": tindakan,
            "catatan": catatan, "riwayat_id": riwayat_id}

    def _simpan_toko(self, toko, produk, hasil_produk):
        hari = dm.tanggal_hari_ini()
        sel_out, hitung = [], {}
        for kunci, tugas in produk.items():
            h = hasil_produk.get(kunci) or {"status": "GAGAL", "langkah": "", "catatan": "tidak diproses"}
            pilih = h.get("pilih") or {}
            pid_pasangan = pilih.get("pasangan_id")
            final = h.get("status_asli") or h["status"]
            if pilih and final in ("SAH", "STOK_HABIS") and h["status"] in ("SAH", "STOK_HABIS") \
                    and pilih.get("langkah") in ("b", "d"):
                pid_pasangan = dm.pasangan_simpan({
                    "sheet": self.sheet, "kunci_produk": kunci, "produk": tugas[0]["produk"],
                    "platform": toko.platform, "master_id": toko.id,
                    "listing_id": pilih["listing_id"], "varian_id": pilih["varian_id"],
                    "url": pilih["url"], "judul": pilih["judul"], "varian": pilih["varian"],
                    "status": "SAH", "sumber": "ATURAN" if pilih["langkah"] == "b" else "AI",
                    "langkah": pilih["langkah"], "alasan": pilih.get("alasan", "")})
            bukti = dict(h.get("bukti") or {})
            for k in ("kandidat_ragu", "semua_sah"):
                if h.get(k):
                    bukti[k] = h[k]
            if pilih:
                bukti["sumber_harga"] = pilih.get("sumber_harga")
            rid = dm.riwayat_simpan({
                "tanggal": hari, "sheet": self.sheet, "kunci_produk": kunci,
                "produk": tugas[0]["produk"], "platform": toko.platform, "master_id": toko.id,
                "pasangan_id": pid_pasangan, "status": h["status"],
                "harga_dasar": pilih.get("harga_dasar"), "harga_tampil": pilih.get("harga_tampil"),
                "harga_coret": pilih.get("harga_coret"), "nilai_kupon": pilih.get("nilai_kupon"),
                "stok": pilih.get("stok"), "flash_sale": pilih.get("flash_sale"),
                "langkah": h.get("langkah"), "listing_id": pilih.get("listing_id"),
                "varian_id": pilih.get("varian_id"), "url": pilih.get("url"),
                "judul": pilih.get("judul"), "varian": pilih.get("varian"), "bukti": bukti,
                "catatan": h.get("catatan") or "", "proses_id": self.pid})
            hitung[h["status"]] = hitung.get(h["status"], 0) + 1
            for t in tugas:
                sel_out.append(self._sel_dari_produk(t, h, pilih, rid))
        dm.hasil_simpan(self.pid, sel_out)
        self.log("  ✓ " + toko.nama + ": " + ", ".join(f"{k} {v}" for k, v in sorted(hitung.items())))

    def _sel_dari_produk(self, t, h, pilih, rid):
        st, harga = h["status"], pilih.get("harga_dasar")
        catatan = h.get("catatan") or ""
        ditemukan = st in ("SAH", "STOK_HABIS") or h.get("status_asli") in ("SAH", "STOK_HABIS")
        if t["peran"] == "sendiri" and t.get("jenis_lama") == "catatan":
            # HARGA JUAL berisi catatan ("ready ISB", "plan week 3") — jangan ditimpa.
            if ditemukan:
                return self._sel(t, "REVIEW", harga, h.get("langkah"), "review_saja",
                                 "HARGA JUAL berisi catatan, tidak ditimpa; harga ditemukan | " + catatan, rid)
            return self._sel(t, st, harga, h.get("langkah"), "lewati",
                             "HARGA JUAL berisi catatan, tidak ditimpa | " + catatan, rid)
        if t["peran"] == "sendiri" and t.get("jenis_lama") == "kosong_eol":
            if ditemukan:
                return self._sel(t, "REVIEW", harga, h.get("langkah"), "review_saja",
                                 "HARGA JUAL tertulis KOSONG/EOL, tetapi ada listing aktif | " + catatan, rid)
            return self._sel(t, st, harga, h.get("langkah"), "lewati",
                             "HARGA JUAL KOSONG/EOL dibiarkan | " + catatan, rid)
        if st == "SAH":
            alasan = CK.penjaga(
                harga, harga_jual=t.get("harga_jual"),
                modal=t.get("modal"),
                harga_lalu=dm.harga_sah_terakhir(self.sheet, t["kunci_produk"], t["master_id"],
                                                 dm.tanggal_hari_ini()),
                atur=self.atur)
            if alasan:
                return self._sel(t, "REVIEW", harga, h.get("langkah"), "kuning",
                                 "penjaga harga: " + "; ".join(alasan) + " | " + catatan, rid)
            if not t.get("harga_jual"):
                catatan = "menunggu_median | " + catatan
        return self._sel(t, st, harga, h.get("langkah"), STATUS_TULIS.get(st, "kuning"), catatan, rid)

    def _penjaga_median(self):
        """Baris tanpa HARGA JUAL: penjaga memakai median kompetitor SAH di baris itu."""
        hasil = dm.hasil_daftar(self.pid)
        per_baris = {}
        for h in hasil:
            if h["status"] == "SAH" and h["peran"] == "kompetitor" and h["harga_dasar"]:
                per_baris.setdefault(h["baris_id"], []).append(h["harga_dasar"])
        ubah = []
        for h in hasil:
            if not str(h.get("catatan") or "").startswith("menunggu_median"):
                continue
            catatan = h["catatan"].replace("menunggu_median | ", "").replace("menunggu_median", "")
            med = CK.median(per_baris.get(h["baris_id"], []))
            alasan = CK.penjaga(h["harga_dasar"], median_kompetitor=med, atur=self.atur) if med else []
            d = {k: h.get(k) for k in dm._KOLOM_HASIL}
            d["catatan"] = catatan
            if alasan:
                d.update(status="REVIEW", tindakan="kuning",
                         catatan="penjaga harga: " + "; ".join(alasan) + " | " + catatan)
            ubah.append(d)
        if ubah:
            dm.hasil_simpan(self.pid, ubah)

    def _ringkasan(self):
        hasil = dm.hasil_daftar(self.pid)
        per_status, per_langkah, per_toko = {}, {}, {}
        for h in hasil:
            per_status[h["status"]] = per_status.get(h["status"], 0) + 1
            if h["langkah"]:
                per_langkah[h["langkah"]] = per_langkah.get(h["langkah"], 0) + 1
            pt = per_toko.setdefault(h["toko"] or "?", {})
            pt[h["status"]] = pt.get(h["status"], 0) + 1
        b = dm.biaya_ai(proses_id=self.pid)
        self.stat["biaya_ai"] = b["biaya"]
        r = {"sel": len(hasil), "status": per_status, "langkah": per_langkah, "toko": per_toko,
             "ai_boleh": self.ai_boleh, "ai_alasan": self.ai_alasan,
             "token_masuk": b["masuk"], "token_keluar": b["keluar"], **self.stat}
        self.log(f"🏁 Selesai: {len(hasil)} sel — " +
                 ", ".join(f"{k} {v}" for k, v in sorted(per_status.items())) +
                 f". AI: {self.stat['ai_b']} panggilan B, {self.stat['ai_a']} A, "
                 f"{self.stat['ai_b_cache']} dari cache, biaya Rp{b['biaya']:,.0f}".replace(",", "."), 99)
        return r


# ─── Excel hasil ──────────────────────────────────────────────────────────────

JUDUL_REVIEW = ["Sheet", "Baris", "Sel", "Barang", "Toko", "Peran", "Status", "Langkah", "Alasan",
                "Harga dasar", "Harga tampil", "Kupon", "Stok", "Judul listing", "Varian", "URL",
                "Diambil"]


def perubahan_excel(proses_id):
    """Hasil per sel → (perubahan[], baris_review[]) untuk excel_tulis.tulis_salinan."""
    hasil = dm.hasil_daftar(proses_id)
    perubahan, review, baris_ditulis = [], [], {}
    for h in hasil:
        t = h["tindakan"]
        if t != "lewati":
            baris_ditulis[h["baris_id"]] = h
        if t == "tulis" and h["harga_dasar"]:
            perubahan.append({"sheet": h["sheet"], "sel": h["sel_tujuan"], "nilai": int(h["harga_dasar"])})
        elif t == "strip":
            perubahan.append({"sheet": h["sheet"], "sel": h["sel_tujuan"], "nilai": "-"})
        elif t == "kuning":
            perubahan.append({"sheet": h["sheet"], "sel": h["sel_tujuan"], "warna": "kuning"})
        elif t == "abu":
            perubahan.append({"sheet": h["sheet"], "sel": h["sel_tujuan"], "warna": "abu"})
        if h["status"] in ("REVIEW", "STOK_HABIS") or t == "review_saja":
            review.append([h["sheet"], h["baris"], h["sel_tujuan"], h["produk"], h["toko"], h["peran"],
                           h["status"], h["langkah"] or "", (h["catatan"] or "")[:500],
                           h["harga_dasar"], h.get("harga_tampil"), h.get("nilai_kupon"), h.get("stok"),
                           h.get("judul") or "", h.get("varian") or "", h.get("url") or "",
                           h.get("waktu_ambil") or ""])
    # MARGIN dikosongkan pada baris yang diproses (fitur margin bawaan mati —
    # spesifikasi <alur> 8–9; tarif biaya marketplace belum ada).
    peta_blok = {}
    for b in dm.blok_daftar(dm.proses_get(proses_id)["sumber_id"]):
        peta_blok[(b["sheet"], b["platform"], b["blok_ke"])] = b["peta_kolom"]
    for bid, h in baris_ditulis.items():
        info = dm.baris_get(bid)
        if not info:
            continue
        peta = peta_blok.get((info["sheet"], info["platform"], info["blok_ke"])) or {}
        if peta.get("margin"):
            from openpyxl.utils import get_column_letter
            perubahan.append({"sheet": info["sheet"], "sel": f"{get_column_letter(peta['margin'])}{info['baris']}",
                              "nilai": None})
    return perubahan, review
