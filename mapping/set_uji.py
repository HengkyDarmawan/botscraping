"""
mapping/set_uji.py — Fase 3: set uji tetap berlabel manusia.

Spesifikasi: "set uji 200 pasangan berlabel manusia, minimal setengahnya
pasangan mirip tapi beda. Lulus jika minimal 98% putusan SAH otomatis benar.
Laporkan juga persentase yang masuk REVIEW." dan "hanya MANUSIA yang dihitung
untuk syarat jumlah label dan set uji".

1. KUMPULKAN (job): buka toko asli lewat pipa yang sama dengan proses harian
   (Proses._kumpulkan + _detail), lalu ambil per barang × toko: kandidat yang
   menurut aturan SAMA, yang RAGU, dan yang MIRIP tapi ditolak aturan. Disimpan
   beku di set_uji_pasangan (judul/varian/harga saat itu) supaya ujian bisa
   diulang tanpa membuka toko lagi.
2. LABEL: manusia menjawab Sama/Bukan per pasangan. Jawaban sistem dan jenis
   sampel TIDAK ditampilkan, supaya label tidak terpengaruh.
3. NILAI (job): aturan + validasi kode + Prompt B dijalankan BUTA terhadap label
   dan TANPA pasangan tersimpan (langkah a), lalu dibandingkan dengan label.
"""
import asyncio
import random
import time
import traceback
from collections import OrderedDict

import db_mapping as dm

from . import ai as AI
from . import ambil_harga as AH
from . import cocok as CK
from . import proses as PR

SHEET_BAWAAN = ["SANDISK LEXAR", "WD", "SSD MSI", "MONITOR ASUS", "MONITOR SAMSUNG"]
TARGET_PASANGAN = 200
AMBANG_LULUS = 0.98


# ─── 1. Kumpulkan ─────────────────────────────────────────────────────────────

def kumpul_job(params, cb, should_stop):
    sid = params["set_id"]
    dm.set_uji_ubah(sid, status="mengumpulkan")
    try:
        n = asyncio.run(Pengumpul(sid, cb, should_stop, params.get("pilihan")).jalan())
        n = n or len(dm.set_uji_pasangan(sid))
    except Exception as e:
        dm.set_uji_ubah(sid, status="galat", catatan=f"{type(e).__name__}: {e}")
        cb(None, traceback.format_exc()[-1200:], 0)
        raise
    dm.set_uji_ubah(sid, status="siap_label" if n else "galat",
                    catatan="" if n else "tidak ada pasangan terkumpul")
    return f"set_uji_{sid}" if n else None


class Pengumpul(PR.Proses):
    """Memakai ulang pencarian & pembacaan halaman produk dari Proses, tanpa
    menulis hasil, riwayat, atau pasangan."""

    def __init__(self, set_id, cb, should_stop, pilihan=None):  # noqa: super() sengaja tidak dipanggil
        self.su = dm.set_uji_get(set_id)
        if pilihan:                                   # tambah ke set yang ada dengan pilihan lain
            self.su["pilihan"] = dict(self.su["pilihan"], **pilihan)
        self.set_id = set_id
        self.sudah = {(p["sheet"], p["kunci_produk"]) for p in dm.set_uji_pasangan(set_id)}
        pil = self.su["pilihan"]
        self.pil = {"tampilkan_browser": bool(pil.get("tampilkan_browser"))}
        self.p = {"sumber_id": pil["sumber_id"], "toko_selesai": []}
        self.pid = None
        self.cb = cb
        self.berhenti = should_stop
        self.atur = dm.pengaturan()
        self.umur_cache = float(self.atur.get("umur_cache_jam") or 0)
        self.paksa = False
        self.stat = {"ai_b": 0, "ai_b_cache": 0, "ai_a": 0, "ai_galat": 0, "halaman_produk": 0,
                     "pencarian": 0, "biaya_ai": 0.0}
        self.ai_boleh, self.ai_alasan, self.anggaran = False, "set uji", None
        self.jawaban = dm.jawaban_konfirmasi()
        self.rng = random.Random(int(pil.get("seed") or 7))

    def _pilih_tugas(self, sheet, pil):
        """Barang ber-keyword 'Siap' dan toko dengan sel terbanyak di sheet itu."""
        r = PR.rencana(self.p["sumber_id"], sheet, "tokopedia")
        kw = dm.keyword_peta(sheet)
        siap = {k for (s, k), v in kw.items() if v["status"] == "Siap" and (sheet, k) not in self.sudah}
        tugas = [t for t in r["tugas"] if t["kunci_produk"] in siap
                 and t.get("jenis_lama") in ("angka", "strip", "kosong")]
        hit = {}
        for t in tugas:
            hit[t["master_id"]] = hit.get(t["master_id"], 0) + 1
        toko = [m for m, _ in sorted(hit.items(), key=lambda x: -x[1])][:int(pil.get("maks_toko") or 3)]
        produk = list(OrderedDict((t["kunci_produk"], 1) for t in tugas if t["master_id"] in toko))
        n = int(pil.get("maks_produk") or 10)
        if len(produk) > n:
            produk = sorted(self.rng.sample(produk, n), key=produk.index)
        return [t for t in tugas if t["master_id"] in toko and t["kunci_produk"] in set(produk)]

    async def jalan(self):
        pil = self.su["pilihan"]
        sheets = pil.get("sheets") or SHEET_BAWAAN
        semua = []
        rencana = {sh: self._pilih_tugas(sh, pil) for sh in sheets}
        n_kunjungan = sum(len({t["master_id"] for t in v}) for v in rencana.values())
        self.log(f"▶ Set uji #{self.set_id}: {len(sheets)} sheet, {n_kunjungan} kunjungan toko", 1)
        i = 0
        async with AH.sesi_browser(self.cb, headless=not self.pil["tampilkan_browser"]) as page:
            for sheet, tugas in rencana.items():
                if self.berhenti():
                    break
                self.sheet, self.tugas = sheet, tugas
                self.kw = dm.keyword_peta(sheet)
                self._bangun_target()
                for mid in list(OrderedDict((t["master_id"], 1) for t in tugas)):
                    if self.berhenti():
                        break
                    i += 1
                    semua += await self._satu_toko(page, sheet, dm.master_get(mid), tugas,
                                                   5 + int(90 * i / max(1, n_kunjungan)))
        akhir = self._saring(semua, int(pil.get("target") or 260))
        n = dm.set_uji_tambah(self.set_id, akhir)
        dm.set_uji_acak_urutan(self.set_id, int(pil.get("seed") or 7))
        jenis = {}
        for d in akhir:
            jenis[d["jenis_sampel"]] = jenis.get(d["jenis_sampel"], 0) + 1
        self.log(f"🏁 {n} pasangan disimpan ({', '.join(f'{k} {v}' for k, v in sorted(jenis.items()))}) "
                 f"dari {len(semua)} terkumpul.", 99)
        return n

    async def _satu_toko(self, page, sheet, master, tugas, pct):
        toko = AH.Toko(master)
        produk = OrderedDict()
        for t in tugas:
            if t["master_id"] == toko.id:
                produk.setdefault(t["kunci_produk"], []).append(t)
        self.log(f"🏪 {sheet} · {toko.nama}: {len(produk)} barang", pct)
        pacer = AH.S.Pacer(self.cb, jeda_min=1.5, jeda_maks=3.0, maks_req=400)
        try:
            await AH.siapkan_toko(page, toko, pacer, None)
            pool, _ = await self._kumpulkan(page, toko, produk, pacer)
            await self._detail(page, toko, produk, pool, pacer)
        except AH.Diblokir as e:
            self.log(f"  ⛔ {toko.nama} diblokir: {e} — dilewati")
            self._catat(toko, "toko", "blokir", galat=str(e))
            return []
        except Exception as e:
            self.log(f"  ❌ {toko.nama}: {type(e).__name__}: {e} — dilewati")
            self._catat(toko, "toko", "galat", galat=f"{type(e).__name__}: {e}")
            return []
        self._catat(toko, "toko", "ok", n=len(produk))
        keluar = []
        for kunci, sel in produk.items():
            n = self._nilai(pool, kunci, toko)
            mirip = sorted([c for c in n["beda"]
                            if not c["alasan_aturan"].startswith(("kondisi", "aksesori"))],
                           key=lambda c: -c["skor"])
            for jenis, daftar in (("sama", n["sama"][:2]), ("ragu", n["ragu"][:3]), ("mirip", mirip[:3])):
                for c in daftar:
                    keluar.append(self._baris(sheet, kunci, sel[0], toko, pool, c, jenis))
        self.log(f"  ✓ {toko.nama}: {len(keluar)} pasangan calon")
        return keluar

    @staticmethod
    def _baris(sheet, kunci, sel, toko, pool, c, jenis):
        L = pool[c["listing_id"]]
        det = L.get("detail") or {}
        harga, stok = L.get("harga_cari") or None, det.get("stok")
        if c.get("varian_id"):
            v = next((v for v in det.get("varian") or [] if v["varian_id"] == c["varian_id"]), {})
            harga, stok = v.get("harga") or harga, v.get("stok")
        return {"sheet": sheet, "kunci_produk": kunci, "produk": sel["produk"], "platform": "tokopedia",
                "master_id": toko.id, "toko": toko.nama, "listing_id": c["listing_id"],
                "varian_id": c.get("varian_id") or "", "judul": c["judul"], "varian": c.get("varian") or "",
                "url": c.get("url") or L.get("url"), "harga": harga, "stok": stok,
                "harga_tim": sel.get("isi_lama"), "jenis_sampel": jenis}

    def _saring(self, semua, target):
        """Maks 3 pasangan per barang × toko (utamakan sama, ragu, mirip), lalu acak ke `target`
        dengan menjaga minimal 55% bukan-'sama' (calon pasangan mirip tapi beda)."""
        per = OrderedDict()
        for d in semua:
            per.setdefault((d["sheet"], d["kunci_produk"], d["master_id"]), []).append(d)
        pilih = []
        for daftar in per.values():
            ambil = []
            for jenis in ("sama", "ragu", "mirip"):
                ambil += [d for d in daftar if d["jenis_sampel"] == jenis][:1]
            sisa = [d for d in daftar if d not in ambil and d["jenis_sampel"] != "sama"]
            ambil += sisa[:max(0, 3 - len(ambil))]
            pilih += ambil
        if len(pilih) <= target:
            return pilih
        sama = [d for d in pilih if d["jenis_sampel"] == "sama"]
        lain = [d for d in pilih if d["jenis_sampel"] != "sama"]
        n_lain = min(len(lain), max(int(target * 0.55), target - len(sama)))
        return self.rng.sample(lain, n_lain) + self.rng.sample(sama, min(len(sama), target - n_lain))


# ─── 3. Nilai ─────────────────────────────────────────────────────────────────

def nilai_job(params, cb, should_stop):
    eid = params["evaluasi_id"]
    try:
        r = asyncio.run(_nilai(params, cb, should_stop))
    except Exception as e:
        dm.evaluasi_selesai(eid, "galat", {"galat": f"{type(e).__name__}: {e}"}, [])
        cb(None, traceback.format_exc()[-1200:], 0)
        raise
    return f"evaluasi_{eid}" if r else None


def _id(p):
    return p["listing_id"] + (f"#{p['varian_id']}" if p["varian_id"] else "")


async def _nilai(params, cb, should_stop):
    eid, set_id = params["evaluasi_id"], params["set_id"]
    model, pakai_ai = params.get("model") or None, bool(params.get("pakai_ai", True))
    mulai = time.time()
    pasangan = [p for p in dm.set_uji_pasangan(set_id, dengan_sampel=True)
                if p["jawaban_manusia"] in ("SAMA", "BEDA")]
    atur = dict(dm.pengaturan(), **(params.get("tarif") or {}))
    anggaran = AI.Anggaran(-eid, atur, cb) if pakai_ai else None
    jawaban = dm.jawaban_konfirmasi()
    model_nyata = model or AI.konfigurasi_koneksi()["model"]
    cb(1, f"▶ Penilaian #{eid}: {len(pasangan)} pasangan berlabel · model {model_nyata}"
          + ("" if pakai_ai else " · AI mati (aturan saja)"), 0)

    per_sheet = {}
    for p in pasangan:
        per_sheet.setdefault(p["sheet"], []).append(p)
    detail = []
    sem = asyncio.Semaphore(max(1, min(10, int(float(atur.get("ai_bersamaan") or 4)))))
    tugas_ai = []

    for sheet, daftar in per_sheet.items():
        kw_peta = dm.keyword_peta(sheet)
        target = {k: CK.target_dari_keyword(v["nama"], v, s) for (s, k), v in kw_peta.items()}
        saudara = list(target.values())
        grup = OrderedDict()
        for p in daftar:
            grup.setdefault((p["kunci_produk"], p["master_id"]), []).append(p)
        for (kunci, mid), ps in grup.items():
            kw = kw_peta.get((sheet, kunci)) or {}
            t = target.get(kunci) or CK.target_dari_keyword(ps[0]["produk"], None, sheet)
            nld = PR.nama_lama_dipisah(kw, jawaban)
            siap = kw.get("status") == "Siap"
            ragu = []
            for p in ps:
                k = {"id": _id(p), "judul": p["judul"], "varian": p["varian"]}
                d = {"pasangan_id": p["id"], "sheet": sheet, "produk": p["produk"], "toko": p["toko"],
                     "judul": p["judul"], "varian": p["varian"], "url": p["url"],
                     "manusia": p["jawaban_manusia"], "jenis_sampel": p["jenis_sampel"],
                     "relevan": CK.relevan(t, k)}
                if not d["relevan"]:
                    d.update(sistem="BEDA", langkah="saring", alasan="tidak memuat kata inti barang")
                else:
                    put, alasan = CK.putusan_aturan(t, k, saudara, nld)
                    if put == "SAMA":
                        batal = CK.validasi_sama(t, k)
                        d.update(sistem="BEDA" if batal else "SAMA", langkah="b",
                                 alasan=f"dibatalkan validasi: {batal}" if batal else alasan)
                    elif put == "BEDA":
                        d.update(sistem="BEDA", langkah="b", alasan=alasan)
                    else:
                        d.update(sistem="REVIEW", langkah="e", alasan=alasan)
                        ragu.append((d, dict(k, alasan_aturan=alasan)))
                if d["sistem"] == "SAMA" and not siap:
                    d.update(sistem="REVIEW", alasan="keyword menunggu jawaban konfirmasi | " + d["alasan"])
                detail.append(d)
            if ragu and pakai_ai:
                tugas_ai.append((t, kw, saudara, ps[0]["toko"], ragu, nld, siap))

    hasil_ai = {"panggilan": 0, "cache": 0, "galat": 0, "log": []}

    async def satu(t, kw, saudara, toko, ragu, nld, siap):
        tgt, sdr, kand = PR.bahan_prompt_b(t, kw, saudara, [k for _, k in ragu])
        async with sem:
            if should_stop():
                return
            try:
                put, info = await asyncio.to_thread(AI.prompt_b, tgt, sdr, toko, kand, anggaran,
                                                    nld is False, None, -eid, model)
            except (AI.AnggaranHabis, AI.GalatAI) as e:
                hasil_ai["galat"] += 1
                for d, _ in ragu:
                    d["alasan"] += f" | AI gagal: {e}"
                return
        hasil_ai["panggilan"] += 1
        hasil_ai["cache"] += bool(info["dari_cache"])
        hasil_ai["log"].append(info["log_id"])
        for d, k in ragu:
            p = put.get(k["id"]) or {}
            if p.get("putusan") == "SAMA":
                batal = CK.validasi_sama(t, k, nama_lama_disamakan=nld is False)
                if batal:
                    d.update(sistem="REVIEW", langkah="e", alasan=f"AI SAMA dibatalkan validasi: {batal}")
                elif not siap:
                    d.update(sistem="REVIEW", langkah="d", alasan="AI SAMA, keyword menunggu konfirmasi")
                else:
                    d.update(sistem="SAMA", langkah="d", alasan="AI: " + p.get("kutipan_bukti", "")[:80])
            elif p.get("putusan") == "BEDA":
                d.update(sistem="BEDA", langkah="d", alasan="AI: " + "; ".join(p.get("perbedaan") or [])[:120])
            else:
                d.update(sistem="REVIEW", langkah="e", alasan=f"AI: {p.get('putusan') or '?'}")

    if tugas_ai:
        cb(10, f"🤖 Prompt B: {len(tugas_ai)} grup barang × toko dengan pasangan ragu", 0)
        await asyncio.gather(*(satu(*x) for x in tugas_ai))

    ring = ringkas(detail)
    # Informasi: kesepakatan dengan opini AI (validasi AI) & label yang diubah saat cek ulang.
    opini, riwayat = dm.opini_peta(set_id), dm.label_riwayat(set_id)
    banding = [(d["manusia"], (opini.get(d["pasangan_id"]) or {}).get("putusan")) for d in detail]
    banding = [(m, a) for m, a in banding if a in ("SAMA", "BEDA")]
    ring["kesepakatan_ai_pct"] = (round(sum(m == a for m, a in banding) / len(banding) * 100, 1)
                                  if banding else None)
    ring["kesepakatan_ai_n"] = len(banding)
    ring["label_diubah"] = [{"pasangan_id": d["pasangan_id"], "produk": d["produk"], "judul": d["judul"],
                             "dari": riwayat[d["pasangan_id"]][0]["jawaban_manusia"], "ke": d["manusia"]}
                            for d in detail if len(riwayat.get(d["pasangan_id"], [])) > 1
                            and riwayat[d["pasangan_id"]][0]["jawaban_manusia"] != d["manusia"]]
    biaya = sum((dm.log_ai_get(i) or {}).get("biaya") or 0 for i in hasil_ai["log"])
    n_tidak_valid = dm.get_conn().execute(
        "SELECT COUNT(*) FROM log_ai WHERE proses_id=? AND status='tidak_valid'", (-eid,)).fetchone()[0]
    ring.update(model=model_nyata, pakai_ai=pakai_ai, versi=f"{AI.VERSI_B} · aturan cocok.py",
                ai_panggilan=hasil_ai["panggilan"], ai_dari_cache=hasil_ai["cache"],
                ai_galat=hasil_ai["galat"], ai_tidak_valid=n_tidak_valid,
                biaya_ai=round(biaya, 2),
                biaya_per_100=round(biaya / max(1, ring["n"]) * 100, 2),
                detik=int(time.time() - mulai))
    dm.evaluasi_selesai(eid, "selesai", ring, detail)
    cb(99, f"🏁 Presisi SAMA otomatis {ring['presisi_pct']}% ({ring['sama_benar']}/{ring['sama_otomatis']}) · "
           f"REVIEW {ring['review_pct']}% · salah SAMA {ring['salah_sama']} · "
           f"{'LULUS' if ring['lulus'] else 'BELUM LULUS'}", 0)
    return ring


def ringkas(detail):
    n = len(detail)
    sama = [d for d in detail if d["sistem"] == "SAMA"]
    beda = [d for d in detail if d["sistem"] == "BEDA"]
    review = [d for d in detail if d["sistem"] == "REVIEW"]
    benar = sum(d["manusia"] == "SAMA" for d in sama)
    mirip_beda = sum(d["manusia"] == "BEDA" and d["relevan"] for d in detail)
    langkah = {}
    for d in detail:
        key = f"{d['langkah']}:{d['sistem']}"
        langkah[key] = langkah.get(key, 0) + 1
    presisi = benar / len(sama) if sama else None
    syarat = {
        "min_200_label": n >= TARGET_PASANGAN,
        "min_setengah_mirip_beda": n > 0 and mirip_beda * 2 >= n,
        "presisi_98": presisi is not None and presisi >= AMBANG_LULUS,
    }
    return {
        "n": n, "label_sama": sum(d["manusia"] == "SAMA" for d in detail),
        "label_beda": sum(d["manusia"] == "BEDA" for d in detail), "mirip_beda": mirip_beda,
        "sama_otomatis": len(sama), "sama_benar": benar, "salah_sama": len(sama) - benar,
        "presisi_pct": round(presisi * 100, 2) if presisi is not None else None,
        "beda_otomatis": len(beda), "salah_beda": sum(d["manusia"] == "SAMA" for d in beda),
        "review": len(review), "review_pct": round(len(review) / n * 100, 1) if n else 0,
        "review_sebenarnya_sama": sum(d["manusia"] == "SAMA" for d in review),
        "langkah": langkah, "syarat": syarat, "lulus": all(syarat.values()),
    }


# ─── 2b. Opini AI (sebelum/selama pelabelan, tersembunyi dari pelabel) ─────────

def _grup_opini(set_id):
    """Pasangan yang belum punya opini AI, dikelompokkan per (sheet, barang, toko), dipecah
    per MAKS_KANDIDAT_B. Return list (sheet, kunci, toko, [pasangan])."""
    sudah = dm.opini_peta(set_id)
    grup = OrderedDict()
    for p in dm.set_uji_pasangan(set_id):
        if p["id"] in sudah:
            continue
        grup.setdefault((p["sheet"], p["kunci_produk"], p["toko"]), []).append(p)
    keluar = []
    for (sheet, kunci, toko), ps in grup.items():
        for i in range(0, len(ps), AI.MAKS_KANDIDAT_B):
            keluar.append((sheet, kunci, toko, ps[i:i + AI.MAKS_KANDIDAT_B]))
    return keluar


def opini_pratinjau(set_id):
    g = _grup_opini(set_id)
    n_pas = sum(len(x[3]) for x in g)
    row = dm.get_conn().execute(
        "SELECT AVG(biaya), COUNT(*) FROM log_ai WHERE jenis='B' AND status='ok' AND biaya > 0").fetchone()
    rata = row[0] or 0
    return {"panggilan": len(g), "pasangan": n_pas, "sudah": len(dm.opini_peta(set_id)),
            "rata_biaya_b": round(rata, 1), "n_contoh_biaya": row[1],
            "perkiraan_biaya": round(rata * len(g)) if rata else None,
            "model": AI.konfigurasi_koneksi()["model"]}


def opini_job(params, cb, should_stop):
    return asyncio.run(_opini(params["set_id"], cb, should_stop))


async def _opini(set_id, cb, should_stop):
    atur = dm.pengaturan()
    anggaran = AI.Anggaran(-(10000 + set_id), atur, cb)
    jawaban = dm.jawaban_konfirmasi()
    model = AI.konfigurasi_koneksi()["model"]
    grup = _grup_opini(set_id)
    cb(1, f"▶ Validasi AI set uji #{set_id}: {sum(len(g[3]) for g in grup)} pasangan, "
          f"{len(grup)} panggilan Prompt B · model {model}", 0)
    target_cache = {}
    sem = asyncio.Semaphore(max(1, min(10, int(float(atur.get("ai_bersamaan") or 4)))))
    hit = {"ok": 0, "galat": 0, "selesai": 0}

    def target_untuk(sheet, kunci, produk):
        if sheet not in target_cache:
            kwp = dm.keyword_peta(sheet)
            target_cache[sheet] = (kwp, {k: CK.target_dari_keyword(v["nama"], v, s) for (s, k), v in kwp.items()})
        kwp, peta = target_cache[sheet]
        kw = kwp.get((sheet, kunci)) or {}
        return kw, peta.get(kunci) or CK.target_dari_keyword(produk, None, sheet), list(peta.values())

    async def satu(sheet, kunci, toko, ps):
        kw, t, saudara = target_untuk(sheet, kunci, ps[0]["produk"])
        kand = [{"id": str(p["id"]), "judul": p["judul"], "varian": p["varian"]} for p in ps]
        tgt, sdr, kand = PR.bahan_prompt_b(t, kw, saudara, kand)
        nld = PR.nama_lama_dipisah(kw, jawaban)
        async with sem:
            if should_stop():
                return
            try:
                put, info = await asyncio.to_thread(AI.prompt_b, tgt, sdr, toko, kand, anggaran,
                                                    nld is False, None, -(10000 + set_id))
            except (AI.AnggaranHabis, AI.GalatAI) as e:
                hit["galat"] += 1
                cb(None, f"  ⚠ {ps[0]['produk']} @ {toko}: AI gagal — {e}", 0)
                return
        dm.opini_simpan([{"set_pasangan_id": p["id"], "putusan": (put.get(str(p["id"])) or {}).get("putusan"),
                          "kutipan_bukti": (put.get(str(p["id"])) or {}).get("kutipan_bukti"),
                          "perbedaan": (put.get(str(p["id"])) or {}).get("perbedaan"),
                          "model": model, "versi": AI.VERSI_B, "log_id": info["log_id"]} for p in ps])
        hit["ok"] += 1
        hit["selesai"] += 1
        if hit["selesai"] % 10 == 0:
            cb(5 + int(90 * hit["selesai"] / max(1, len(grup))), f"  … {hit['selesai']}/{len(grup)} panggilan", 0)

    await asyncio.gather(*(satu(*g) for g in grup))
    row = dm.get_conn().execute(
        "SELECT COUNT(*), COALESCE(SUM(biaya),0), SUM(status='tidak_valid') FROM log_ai WHERE proses_id=?",
        (-(10000 + set_id),)).fetchone()
    cb(99, f"🏁 AI menilai {len(dm.opini_peta(set_id))} pasangan · {hit['ok']} panggilan sukses, "
           f"{hit['galat']} gagal · total log {row[0]} panggilan ({row[2] or 0} JSON tidak valid) · "
           f"biaya Rp{row[1]:,.0f}".replace(",", "."), 0)
    return f"opini_{set_id}"
