"""Tabel tren harga harian dari riwayat harga (`mp_price_history`).

Pertanyaan yang dijawab: "harga produk X di toko A, B, C dari hari ke hari
bagaimana — siapa yang naik, siapa yang banting harga?". Sumbernya riwayat yang
tersimpan, bukan satu file hasil run, jadi beberapa run lintas hari bisa dibaca
dalam satu tabel.

Aturan yang sengaja dipegang:
  • Satu produk = satu jalur baca harga. Jalur 'utama' (API / halaman produk)
    diutamakan; jalur 'etalase' (kartu halaman toko) hanya dipakai bila produk
    itu tidak pernah terbaca lewat jalur utama. Mencampur keduanya pernah
    menghasilkan ratusan "perubahan" ±Rp25.000 yang tidak pernah terjadi.
  • Hari tanpa catatan diisi harga terakhir yang diketahui (ditandai abu-abu),
    tapi tidak melewati `last_seen_at` produk — sesudah itu produk mungkin sudah
    tidak dijual, dan menyambung harganya sama saja mengarang.
"""
from collections import defaultdict
from datetime import datetime

import pandas as pd

import db
from . import mp_harga, mp_lexicon, mp_match


def _tgl(s):
    return str(s or "")[:10]


def _label_tgl(t):
    """'2026-11-04' → '04 Nov 2026' (judul kolom Excel)."""
    bulan = ["Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep",
             "Okt", "Nov", "Des"]
    try:
        d = datetime.strptime(t, "%Y-%m-%d")
        return f"{d.day:02d} {bulan[d.month - 1]} {d.year}"
    except ValueError:
        return t


def kumpulkan(dari, sampai, store_ids=None, kueri="",
              metode=mp_harga.METODE_DEFAULT):
    """Susun data tren. Return dict {tanggal, produk, grup, toko} atau None."""
    snaps = db.mp_riwayat_rentang(dari, sampai, store_ids or None)
    if not snaps:
        return None

    info, seri = {}, defaultdict(lambda: defaultdict(dict))
    for s in snaps:
        k = s["product_key"]
        info.setdefault(k, {
            "product_key": k, "nama_produk": s.get("nama_produk") or "-",
            "varian_toko": s.get("varian_toko") or "", "url": s.get("url") or "",
            "store_id": s.get("store_id") or "", "toko": s.get("toko") or s.get("store_id") or "-",
            "is_own": int(bool(s.get("is_own"))),
            "last_seen": _tgl(s.get("last_seen_at")),
        })
        # Urut waktu naik → catatan terakhir hari itu yang menang.
        seri[k][s["jalur"]][_tgl(s["captured_at"])] = int(s["harga"] or 0)

    if kueri:
        from . import mp_api
        try:
            lex_cari = mp_lexicon.bangun_dari_db()
        except Exception:
            lex_cari = mp_lexicon.Lexicon()
        cocok = mp_api.saring_keyword([dict(v) for v in info.values()], kueri, lex_cari)
        lolos = {r["product_key"] for r in cocok}
        info = {k: v for k, v in info.items() if k in lolos}
        if not info:
            return None

    awal = db.mp_harga_terakhir_sebelum(list(info), dari)

    for k, p in info.items():
        punya_utama = bool(seri[k].get("utama")) or (k, "utama") in awal
        p["jalur"] = "utama" if punya_utama else "etalase"
        p["catatan"] = seri[k].get(p["jalur"]) or {}
        p["harga_awal_rentang"] = awal.get((k, p["jalur"]))

    tanggal = sorted({t for p in info.values() for t in p["catatan"]})
    if not tanggal:
        return None

    for p in info.values():
        harian, terakhir = [], p["harga_awal_rentang"]
        for t in tanggal:
            if t in p["catatan"]:
                terakhir = p["catatan"][t]
                harian.append((terakhir, True))
            elif terakhir and (not p["last_seen"] or t <= p["last_seen"]):
                harian.append((terakhir, False))
            else:
                harian.append((None, False))
        p["harian"] = harian
        angka = [h for h, _ in harian if h]
        p["awal"] = angka[0] if angka else None
        p["akhir"] = angka[-1] if angka else None
        p["terendah"] = min(angka) if angka else None
        p["tertinggi"] = max(angka) if angka else None
        p["perubahan"] = (p["akhir"] - p["awal"]) if angka else None
        p["perubahan_persen"] = (p["perubahan"] / p["awal"]) if angka and p["awal"] else None

    # Kelompok produk lintas toko — mesin yang sama dengan sheet Matriks.
    siap = []
    judul = defaultdict(list)
    for p in info.values():
        judul[p["toko"]].append(p["nama_produk"])
    lex = mp_lexicon.bangun(dict(judul))
    for p in info.values():
        tok = mp_lexicon.normalisasi(p["nama_produk"])
        siap.append({**p, "harga": p["akhir"] or 0, "_token": tok, "_skor": 1.0,
                     "_model": sorted({t for t in tok if lex.kelas(t) == "model"})})
    try:
        grup = mp_match.kelompokkan(siap, lex)
    except Exception:
        grup = []
    for g in grup:
        for b in g["baris"]:
            p = info[b["product_key"]]
            p["kelompok"], p["kunci_grup"] = g["label"], g["kunci"]
    for p in info.values():
        p.setdefault("kelompok", p["nama_produk"])
        p.setdefault("kunci_grup", f"solo:{p['product_key']}")

    nama_toko, own = {}, set()
    for p in info.values():
        nama_toko[p["store_id"]] = p["toko"]
        if p["is_own"]:
            own.add(p["store_id"])
    toko_urut = sorted(nama_toko, key=lambda s: (s not in own, str(nama_toko[s]).lower()))

    return {"tanggal": tanggal, "produk": list(info.values()),
            "toko": [(s, nama_toko[s], s in own) for s in toko_urut],
            "metode": metode, "dari": dari, "sampai": sampai, "kueri": kueri}


def _urut_produk(produk):
    return sorted(produk, key=lambda p: (str(p["kelompok"]).lower(), not p["is_own"],
                                         str(p["toko"]).lower(), p["nama_produk"].lower()))


def _pergerakan(data):
    """Setiap perubahan harga nyata dalam rentang: satu baris per kejadian."""
    keluar = []
    for p in data["produk"]:
        lalu = p["harga_awal_rentang"]
        for t in data["tanggal"]:
            h = p["catatan"].get(t)
            if h is None:
                continue
            if lalu and h != lalu:
                keluar.append({"tanggal": t, "p": p, "lama": lalu, "baru": h,
                               "selisih": h - lalu, "persen": (h - lalu) / lalu})
            lalu = h
    keluar.sort(key=lambda x: (x["tanggal"], -abs(x["persen"])))
    return keluar


def tulis_xlsx(path, data):
    """Tulis workbook tren 4 sheet. Return jumlah baris sheet pertama."""
    from .pricing import _tulis_sheet
    tanggal = data["tanggal"]
    label_tgl = [_label_tgl(t) for t in tanggal]
    produk = _urut_produk(data["produk"])
    writer = pd.ExcelWriter(str(path), engine="xlsxwriter")

    # ── 1. Tren per Produk ──
    kolom = (["Kelompok Produk", "Nama Produk", "Toko", "Toko Sendiri"] + label_tgl
             + ["Harga Awal", "Harga Akhir", "Perubahan (Rp)", "Perubahan (%)",
                "Terendah", "Tertinggi", "Link"])
    baris = []
    for p in produk:
        nama = p["nama_produk"] + (f" — {p['varian_toko']}" if p["varian_toko"] else "")
        baris.append([p["kelompok"], nama, p["toko"], "Ya" if p["is_own"] else "Tidak"]
                     + [h for h, _ in p["harian"]]
                     + [p["awal"], p["akhir"], p["perubahan"], p["perubahan_persen"],
                        p["terendah"], p["tertinggi"], p["url"]])
    df = pd.DataFrame(baris, columns=kolom)
    uang = label_tgl + ["Harga Awal", "Harga Akhir", "Perubahan (Rp)", "Terendah", "Tertinggi"]
    wb, ws = _tulis_sheet(writer, "Tren per Produk", df, uang=uang,
                          persen=["Perubahan (%)"], lebar_maks=40)
    f = {
        "naik": wb.add_format({"num_format": "Rp #,##0", "bg_color": "#FADBD8",
                               "font_color": "#922B21", "bold": True}),
        "turun": wb.add_format({"num_format": "Rp #,##0", "bg_color": "#D5F5E3",
                                "font_color": "#1E8449", "bold": True}),
        "isi": wb.add_format({"num_format": "Rp #,##0", "font_color": "#A6ACAF",
                              "italic": True}),
    }
    for ri, p in enumerate(produk):
        sebelum = p["harga_awal_rentang"]
        for ci, (h, asli) in enumerate(p["harian"]):
            if h is None:
                continue
            if not asli:
                ws.write_number(ri + 1, 4 + ci, h, f["isi"])
            elif sebelum and h > sebelum:
                ws.write_number(ri + 1, 4 + ci, h, f["naik"])
            elif sebelum and h < sebelum:
                ws.write_number(ri + 1, 4 + ci, h, f["turun"])
            sebelum = h
    ws.freeze_panes(1, 3)
    n = len(df)

    # ── 2. Antar Toko per Tanggal ──
    toko = data["toko"]
    per_grup = defaultdict(list)
    for p in produk:
        per_grup[p["kunci_grup"]].append(p)
    urut_grup = sorted(per_grup.values(),
                       key=lambda ps: (-len({x["store_id"] for x in ps}),
                                       str(ps[0]["kelompok"]).lower()))
    kolom2 = (["Kelompok Produk", "Tanggal", "Jumlah Toko"] + [t[1] for t in toko]
              + ["Termurah", "Median Pesaing", "Toko Termurah", "Harga Toko Kita",
                 "Selisih Kita vs Median"])
    baris2 = []
    for ps in urut_grup:
        for i, t in enumerate(tanggal):
            isi = [{"store_id": p["store_id"], "harga": p["harian"][i][0],
                    "is_own": p["is_own"]} for p in ps if p["harian"][i][0]]
            if not isi:
                continue
            wakil = mp_harga.harga_per_toko(isi, data["metode"])
            rival = [b for b in isi if not b["is_own"]]
            stat = mp_harga.statistik_pasar(rival, data["metode"]) if rival else {}
            kita = [h for s, h in wakil.items() if any(s == x[0] and x[2] for x in toko)]
            harga_kita = min(kita) if kita else None
            per_rival = {s: h for s, h in wakil.items() if not any(s == x[0] and x[2] for x in toko)}
            sid_min = min(per_rival, key=per_rival.get) if per_rival else None
            baris2.append([ps[0]["kelompok"], _label_tgl(t), len(wakil)]
                          + [wakil.get(s) for s, _, _ in toko]
                          + [stat.get("min"), stat.get("median"),
                             dict((s, nm) for s, nm, _ in toko).get(sid_min, ""),
                             harga_kita,
                             (harga_kita - stat["median"]) if harga_kita and stat.get("median") else None])
    df2 = pd.DataFrame(baris2, columns=kolom2)
    nama_kol_toko = [t[1] for t in toko]
    wb, ws2 = _tulis_sheet(writer, "Antar Toko per Tanggal", df2,
                           uang=nama_kol_toko + ["Termurah", "Median Pesaing",
                                                 "Harga Toko Kita", "Selisih Kita vs Median"],
                           lebar_maks=30)
    hijau = wb.add_format({"bg_color": "#D5F5E3", "bold": True, "num_format": "Rp #,##0"})
    for ri, nilai in enumerate(df2[nama_kol_toko].itertuples(index=False) if nama_kol_toko else []):
        angka = [v for v in nilai if v is not None and not pd.isna(v)]
        if len(angka) < 2:
            continue
        for ci, v in enumerate(nilai):
            if v is not None and not pd.isna(v) and v == min(angka):
                ws2.write_number(ri + 1, 3 + ci, int(v), hijau)
    ws2.freeze_panes(1, 2)

    # ── 3. Pergerakan ──
    gerak = _pergerakan(data)
    df3 = pd.DataFrame([[_label_tgl(g["tanggal"]), g["p"]["kelompok"], g["p"]["nama_produk"],
                         g["p"]["toko"], "Naik" if g["selisih"] > 0 else "Turun",
                         g["lama"], g["baru"], g["selisih"], g["persen"], g["p"]["url"]]
                        for g in gerak],
                       columns=["Tanggal", "Kelompok Produk", "Nama Produk", "Toko", "Arah",
                                "Harga Lama", "Harga Baru", "Selisih (Rp)", "Selisih (%)",
                                "Link"])
    _tulis_sheet(writer, "Pergerakan", df3,
                 uang=["Harga Lama", "Harga Baru", "Selisih (Rp)"], persen=["Selisih (%)"])

    # ── 4. Ringkasan Toko ──
    ring = []
    for sid, nm, sendiri in toko:
        ps = [p for p in produk if p["store_id"] == sid]
        ada = [p for p in ps if p["awal"] and p["akhir"]]
        naik = sum(1 for p in ada if p["akhir"] > p["awal"])
        turun = sum(1 for p in ada if p["akhir"] < p["awal"])
        n_gerak = sum(1 for g in gerak if g["p"]["store_id"] == sid)
        rata = (sum(p["perubahan_persen"] for p in ada) / len(ada)) if ada else None
        ring.append([nm, "Ya" if sendiri else "Tidak", len(ps), naik, turun,
                     len(ada) - naik - turun, n_gerak, rata])
    df4 = pd.DataFrame(ring, columns=["Toko", "Toko Sendiri", "Jumlah Produk",
                                      "Produk Naik", "Produk Turun", "Produk Tetap",
                                      "Jumlah Pergerakan", "Rata-rata Perubahan (%)"])
    _tulis_sheet(writer, "Ringkasan Toko", df4, persen=["Rata-rata Perubahan (%)"])

    # Keterangan singkat supaya file bisa dibaca orang lain tanpa penjelasan.
    ket = wb.add_worksheet("Keterangan")
    teks = [
        f"Rentang: {_label_tgl(data['dari'])} s.d. {_label_tgl(data['sampai'])}"
        + (f"   |   Kata kunci: {data['kueri']}" if data["kueri"] else ""),
        f"Kolom tanggal = hari yang punya catatan harga ({len(tanggal)} hari).",
        "Merah = harga naik dari catatan sebelumnya; hijau = turun.",
        "Abu-abu miring = hari itu tidak tercatat, diisi harga terakhir yang diketahui.",
        "Sel kosong = produk belum/tidak lagi terlihat di toko pada tanggal itu.",
        f"Antar Toko: harga wakil tiap toko = {mp_harga.METODE_MEDIAN[data['metode']].lower()}; "
        "median dihitung dari toko pesaing saja (toko sendiri tidak ikut).",
        "Harga dari API toko / halaman produk. Kartu etalase hanya dipakai bila "
        "produk tidak pernah terbaca lewat API.",
    ]
    for i, t in enumerate(teks):
        ket.write(i, 0, t)
    ket.set_column(0, 0, 110)
    writer.close()
    return n


def ekspor(dari, sampai, store_ids=None, kueri="", metode=None):
    """Return (nama_file, ringkasan) atau (None, alasan)."""
    from .pricing import OUTPUT_DIR
    metode = metode if metode in mp_harga.METODE_MEDIAN else mp_harga.METODE_DEFAULT
    if dari > sampai:
        dari, sampai = sampai, dari
    data = kumpulkan(dari, sampai, store_ids, kueri, metode)
    if not data:
        return None, ("Tidak ada catatan harga untuk pilihan ini"
                      + (f" (kata kunci '{kueri}')" if kueri else "") + ".")
    OUTPUT_DIR.mkdir(exist_ok=True)
    nama = f"pricing-tren_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"
    n = tulis_xlsx(OUTPUT_DIR / nama, data)
    return nama, {"produk": n, "hari": len(data["tanggal"]), "toko": len(data["toko"]),
                  "pergerakan": len(_pergerakan(data))}
