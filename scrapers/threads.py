"""
scrapers/threads.py — Cari calon vendor acara (MUA, dekor, venue, ...) di Threads.

Alur:
  1. LOGIN SEKALI (`run_login_threads`): membuka jendela browser yang terlihat,
     user masuk ke Threads sendiri (lewat akun Instagram). Sesi disimpan di
     data/threads_profile/ dan dipakai ulang oleh setiap run. Password tidak
     pernah dibaca atau disimpan aplikasi ini — yang tersimpan hanya cookie sesi
     di profil browser, sama seperti Chrome biasa.
  2. CARI (`run_scrape_threads`): untuk setiap "kata kunci + kota" dibuka
     halaman pencarian Threads, di-scroll, dan semua akun yang muncul (pembuat
     postingan & hasil profil) dikumpulkan.
  3. BACA PROFIL: tiap akun dibuka satu per satu. Data diambil dari JSON yang
     tertanam di halaman / respons jaringan (lebih tahan perubahan tampilan),
     dengan cadangan meta tag: nama, bio, followers, centang biru, link di bio.
  4. SARING: hanya akun yang nama/bionya jelas vendor acara (lihat
     scrapers/nexaevent.klasifikasi), followers ≥ batas, dan — bila diminta —
     punya kontak (WA / email di bio atau di website/link-in-bio yang dibuka).
  5. SIMPAN ke data/nexaevent.db (ruang "nexaevent") dengan status review
     "Belum direview", lalu file Excel run dibuat.

Kecepatan sengaja pelan (jeda 4-9 detik per profil, istirahat tiap 25 profil)
dan jumlah profil per run dibatasi supaya akun Threads tidak dibatasi. Scraping
otomatis tetap berisiko melanggar ketentuan Meta: pakai akun khusus kerja,
bukan akun pribadi.
"""
import asyncio
import json
import random
import re
import sys
import urllib.parse
import uuid
from datetime import datetime
from pathlib import Path

import db
from scrapers import enrich, nexaevent

BASE_DIR = Path(__file__).resolve().parent.parent
PROFIL_DIR = BASE_DIR / "data" / "threads_profile"
URL_DASAR = "https://www.threads.com"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36")
MAKS_PROFIL_RUN = 300
RUANG = "nexaevent"

_RE_USERNAME_HREF = re.compile(r"^/@([A-Za-z0-9._]{2,30})/?(?:$|\?)")
_USERNAME_SISTEM = {"threads", "instagram", "meta", "login", "search"}


# ─── Parsing (tanpa browser — bisa diuji dengan HTML contoh) ─────────────────

def angka_singkat(teks):
    """'1.234' / '1,2K' / '12,3 rb' / '1.5M' / '2 jt' → int, atau None."""
    t = str(teks or "").strip().lower().replace(" ", " ")
    m = re.match(r"^([\d.,]+)\s*(k|rb|ribu|m|jt|juta)?\b", t)
    if not m:
        return None
    angka, satuan = m.group(1), m.group(2)
    if satuan:
        angka = angka.replace(",", ".")
        if angka.count(".") > 1:
            angka = angka.replace(".", "", angka.count(".") - 1)
        try:
            nilai = float(angka)
        except ValueError:
            return None
        return int(nilai * (1_000 if satuan in ("k", "rb", "ribu") else 1_000_000))
    try:
        return int(re.sub(r"[.,]", "", angka))
    except ValueError:
        return None


def _bersihkan_json(teks):
    t = str(teks or "").strip()
    if t.startswith("for (;;);"):
        t = t[len("for (;;);"):]
    hasil = []
    try:
        hasil.append(json.loads(t))
        return hasil
    except ValueError:
        pass
    for baris in t.splitlines():   # beberapa respons berisi satu JSON per baris
        baris = baris.strip()
        if baris.startswith(("{", "[")):
            try:
                hasil.append(json.loads(baris))
            except ValueError:
                continue
    return hasil


def kumpulkan_user(obj, hasil=None, _dalam=0):
    """
    Telusuri JSON apa pun dan kumpulkan objek pengguna Threads:
    {username: {username, full_name, biography, follower_count, is_verified, links}}.
    Objek yang sama bisa muncul berkali-kali dengan isi berbeda — digabung.
    """
    if hasil is None:
        hasil = {}
    if _dalam > 60:
        return hasil
    if isinstance(obj, dict):
        u = obj.get("username")
        if isinstance(u, str) and re.fullmatch(r"[A-Za-z0-9._]{2,30}", u) and (
                {"follower_count", "biography", "full_name", "is_verified", "pk",
                 "profile_pic_url", "bio_links"} & set(obj)):
            d = hasil.setdefault(u, {"username": u, "links": []})
            for k_src, k_dst in (("full_name", "full_name"), ("biography", "biography"),
                                 ("follower_count", "follower_count"),
                                 ("is_verified", "is_verified")):
                v = obj.get(k_src)
                if v not in (None, "") and not d.get(k_dst):
                    d[k_dst] = v
            tc = obj.get("text_post_app_biography") or {}
            if isinstance(tc, dict) and not d.get("biography"):
                frag = (tc.get("text_fragments") or {}).get("fragments") or []
                teks = "".join(f.get("plaintext", "") for f in frag if isinstance(f, dict))
                if teks:
                    d["biography"] = teks
            for kunci in ("bio_links", "external_url", "external_lynx_url", "link_in_bio"):
                v = obj.get(kunci)
                for item in (v if isinstance(v, list) else [v]):
                    url = item.get("url") if isinstance(item, dict) else item
                    if isinstance(url, str) and url.startswith("http") and url not in d["links"]:
                        d["links"].append(url)
        for v in obj.values():
            if isinstance(v, (dict, list)):
                kumpulkan_user(v, hasil, _dalam + 1)
    elif isinstance(obj, list):
        for v in obj:
            if isinstance(v, (dict, list)):
                kumpulkan_user(v, hasil, _dalam + 1)
    return hasil


def _meta(html, nama):
    for pola in (rf'<meta[^>]+(?:property|name)=["\']{re.escape(nama)}["\'][^>]+content=["\']([^"\']*)',
                 rf'<meta[^>]+content=["\']([^"\']*)["\'][^>]+(?:property|name)=["\']{re.escape(nama)}["\']'):
        m = re.search(pola, html or "", re.I)
        if m:
            import html as _h
            return _h.unescape(m.group(1)).strip()
    return ""


def parse_profil(html, username):
    """Data profil dari HTML halaman threads.com/@username (JSON tertanam + meta tag)."""
    users = {}
    for blob in re.findall(r'<script[^>]+type=["\']application/(?:json|ld\+json)["\'][^>]*>(.*?)</script>',
                           html or "", re.S | re.I):
        for j in _bersihkan_json(blob):
            kumpulkan_user(j, users)
    d = dict(users.get(username) or next((v for k, v in users.items()
                                          if k.lower() == username.lower()), {}))
    d.setdefault("username", username)
    d.setdefault("links", [])

    judul = _meta(html, "og:title")
    desk = _meta(html, "og:description") or _meta(html, "description")
    if not d.get("full_name") and judul:
        m = re.match(r"^(.*?)\s*\(@", judul)
        if m and m.group(1).strip():
            d["full_name"] = m.group(1).strip()
    if d.get("follower_count") in (None, "") and desk:
        m = re.search(r"([\d.,]+\s*(?:k|rb|ribu|m|jt|juta)?)\s*(?:followers|pengikut)", desk, re.I)
        if m:
            d["follower_count"] = angka_singkat(m.group(1))
    if not d.get("biography") and desk:
        # "1.2K Followers • 30 Threads • <bio>. See the latest conversations with @x."
        bagian = [b.strip() for b in re.split(r"\s+[•·]\s+", desk)]
        sisa = [b for b in bagian if not re.search(r"\b(followers|pengikut|threads|replies)\b", b, re.I)
                or len(b) > 40]
        bio = " · ".join(sisa)
        bio = re.sub(r"\s*(See the latest conversations with|Lihat percakapan terbaru dengan)\s*@\S+\.?$",
                     "", bio, flags=re.I).strip()
        if bio:
            d["biography"] = bio
    d["login_wall"] = bool(re.search(r'href=["\'][^"\']*/login', html or "")
                           and not users and not desk)
    return d


def usernames_dari_html(html):
    """Semua @username yang ditautkan di HTML hasil pencarian."""
    hasil = []
    for href in re.findall(r'href=["\']([^"\']+)["\']', html or ""):
        path = urllib.parse.urlparse(href).path if href.startswith("http") else href
        m = _RE_USERNAME_HREF.match(path)
        if m and m.group(1).lower() not in _USERNAME_SISTEM and m.group(1) not in hasil:
            hasil.append(m.group(1))
    return hasil


def baris_dari_profil(p, kata="", kota=""):
    """Profil Threads → baris lead ruang nexaevent (belum dinilai)."""
    u = p["username"]
    links = [x for x in p.get("links") or [] if "threads.com" not in x and "threads.net" not in x]
    website = ""
    link_bio = ""
    for url in links:
        jenis = enrich.klasifikasi_tautan(url)
        if jenis == "" and not website:
            website = url
        elif jenis in ("linkinbio", "whatsapp") and not link_bio:
            link_bio = url
    bio = str(p.get("biography") or "").strip()
    wa_link = next((x for x in links if enrich.klasifikasi_tautan(x) == "whatsapp"), "")
    row = {
        "place_key": f"threads:@{u.lower()}",
        "nama_bisnis": str(p.get("full_name") or "").strip() or u,
        "kategori": "",
        "sumber": nexaevent.SUMBER_THREADS,
        "threads_username": u,
        "threads_url": f"{URL_DASAR}/@{u}",
        "threads_followers": p.get("follower_count"),
        "threads_bio": bio,
        "threads_verified": 1 if p.get("is_verified") else 0,
        # Akun Threads dibuat dari akun Instagram dengan username yang sama.
        "instagram": f"https://www.instagram.com/{u}",
        "website": website or link_bio,
        "link_bio": link_bio or (links[0] if links and not website else ""),
        "kota": nexaevent.kota_dari_teks(bio) or kota,
        "area_pencarian": kota or nexaevent.kota_dari_teks(bio) or "Threads",
        "kata_kunci": kata,
        "source_url": f"{URL_DASAR}/@{u}",
        "status_leads": "Belum Dihubungi",
        "tanggal_scraping": datetime.now().strftime("%Y-%m-%d"),
        "lolos_filter": 1,
    }
    if wa_link:
        m = re.search(r"(\d{9,15})", wa_link)
        if m:
            row["whatsapp_web"] = m.group(1)
    return row


def relevan(row):
    """Kategori vendor dari nama/username/bio — None bila bukan vendor acara."""
    seg, _, _ = nexaevent.klasifikasi("", f"{row.get('nama_bisnis')} {row.get('threads_username')}",
                                      row.get("threads_bio"))
    return None if seg == nexaevent.KATEGORI_LAIN[0] else seg


# ─── Browser ─────────────────────────────────────────────────────────────────

def _loop_windows():
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())


async def _context(p, headless):
    PROFIL_DIR.mkdir(parents=True, exist_ok=True)
    ctx = await p.chromium.launch_persistent_context(
        str(PROFIL_DIR), headless=headless, user_agent=UA, locale="id-ID",
        viewport={"width": 1280, "height": 900},
        args=["--disable-blink-features=AutomationControlled", "--lang=id-ID,id"])
    try:
        from playwright_stealth import Stealth
        await Stealth().apply_stealth_async(ctx)
    except Exception:
        pass
    return ctx


async def _sudah_login(ctx):
    cookies = await ctx.cookies([URL_DASAR, "https://www.instagram.com"])
    return any(c["name"] == "sessionid" and c.get("value") for c in cookies)


def status_login():
    """Info ringan untuk UI: apakah profil browser Threads sudah pernah dibuat."""
    return {"ada_profil": PROFIL_DIR.exists() and any(PROFIL_DIR.iterdir()),
            "folder": str(PROFIL_DIR)}


async def _login(params, cb, should_stop):
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        ctx = await _context(p, headless=False)
        try:
            if await _sudah_login(ctx):
                cb(100, "✅ Sudah login Threads — sesi tersimpan dan siap dipakai.", 0)
                return "ok"
            page = ctx.pages[0] if ctx.pages else await ctx.new_page()
            await page.goto(f"{URL_DASAR}/login", wait_until="domcontentloaded")
            cb(5, "🔑 Jendela browser terbuka. Silakan masuk ke Threads (lewat akun Instagram) "
                  "di jendela itu. Menunggu maksimal 5 menit...", 0)
            for i in range(150):
                if should_stop and should_stop():
                    return None
                await asyncio.sleep(2)
                if await _sudah_login(ctx):
                    cb(100, "✅ Login berhasil. Sesi disimpan; jendela akan ditutup.", 0)
                    await asyncio.sleep(2)
                    return "ok"
                if i % 15 == 14:
                    cb(5 + i // 2, "⏳ Masih menunggu login...", 0)
            cb(100, "⚠ Login tidak terdeteksi dalam 5 menit. Coba lagi.", 0)
            return None
        finally:
            await ctx.close()


def run_login_threads(params, callback, should_stop=None):
    _loop_windows()
    return asyncio.run(_login(params or {}, callback, should_stop))


async def _jeda(a, b):
    await asyncio.sleep(random.uniform(a, b))


async def _cari(page, q, maks, users_jaringan, cb, should_stop):
    """Username dari halaman pencarian Threads untuk satu kueri."""
    url = f"{URL_DASAR}/search?q={urllib.parse.quote(q)}&serp_type=default"
    await page.goto(url, wait_until="domcontentloaded", timeout=45000)
    await _jeda(3, 5)
    if "/login" in page.url:
        raise PermissionError("Threads meminta login")
    terkumpul, diam = [], 0
    for _ in range(25):
        if should_stop and should_stop():
            break
        html = await page.content()
        baru = [u for u in usernames_dari_html(html) + list(users_jaringan)
                if u not in terkumpul and u.lower() not in _USERNAME_SISTEM]
        terkumpul += baru
        if len(terkumpul) >= maks:
            break
        diam = diam + 1 if not baru else 0
        if diam >= 3:
            break
        await page.mouse.wheel(0, random.randint(1800, 2600))
        await _jeda(1.8, 3.2)
    return terkumpul[:maks]


async def _baca_profil(page, u, users_jaringan):
    await page.goto(f"{URL_DASAR}/@{u}", wait_until="domcontentloaded", timeout=45000)
    await _jeda(2.0, 3.5)
    html = await page.content()
    p = parse_profil(html, u)
    dari_jaringan = users_jaringan.get(u) or {}
    for k, v in dari_jaringan.items():
        if k == "links":
            p["links"] = list(dict.fromkeys((p.get("links") or []) + v))
        elif p.get(k) in (None, "") and v not in (None, ""):
            p[k] = v
    return p


async def _scrape(params, cb, should_stop):
    from playwright.async_api import async_playwright
    from scrapers import gmaps

    kata = [k.strip() for k in params.get("kata_kunci") or [] if str(k).strip()]
    kota = [k.strip() for k in params.get("kota") or [] if str(k).strip()] or [""]
    maks = max(1, min(int(params.get("max_results") or 20), 100))
    min_fol = int(params.get("min_followers") or 0)
    wajib_kontak = bool(params.get("wajib_kontak", True))
    buka_web = bool(params.get("enrich_website", True))
    dedup = bool(params.get("dedup_enabled", True))
    headless = bool(params.get("headless", True))
    kueri = [(k, c, f"{k} {c}".strip()) for k in kata for c in kota]
    if not kueri:
        cb(100, "⚠ Isi minimal satu kata kunci.", 0)
        return None

    run_id = params.get("_run_id") or uuid.uuid4().hex[:12]
    params["_run_id"] = run_id   # dipakai validasi AI otomatis setelah run
    db.run_start(run_id, {**params, "sumber": "threads"}, len(kueri))
    stat = {"dicek": 0, "baru": 0, "update": 0, "tidak_relevan": 0, "followers": 0,
            "tanpa_kontak": 0, "sudah_ada": 0, "gagal": 0}
    users_jaringan = {}
    leads = []
    dilihat = set()

    async def tangkap(resp):
        try:
            url = resp.url
            if not ("graphql" in url or "/api/" in url):
                return
            if "json" not in (resp.headers.get("content-type") or "") and \
                    "javascript" not in (resp.headers.get("content-type") or ""):
                return
            for j in _bersihkan_json(await resp.text()):
                kumpulkan_user(j, users_jaringan)
        except Exception:
            pass

    status_run = "selesai"
    async with async_playwright() as p:
        ctx = await _context(p, headless)
        page = ctx.pages[0] if ctx.pages else await ctx.new_page()
        page.on("response", lambda r: asyncio.ensure_future(tangkap(r)))
        try:
            if not await _sudah_login(ctx):
                cb(2, "⚠ Belum login Threads. Pencarian Threads umumnya butuh login — tekan "
                      "\"Login Threads\" dulu. Mencoba tanpa login...", 0)
            for i, (k, c, q) in enumerate(kueri):
                if should_stop and should_stop():
                    status_run = "dibatalkan"
                    break
                pct = 5 + int(i / len(kueri) * 85)
                cb(pct, f"🔎 [{i + 1}/{len(kueri)}] Threads: \"{q}\"", len(leads))
                try:
                    calon = await _cari(page, q, maks * 3, users_jaringan, cb, should_stop)
                except PermissionError:
                    cb(pct, "⛔ Threads meminta login. Tekan \"Login Threads\", masuk sekali, "
                            "lalu jalankan lagi.", len(leads))
                    status_run = "terputus"
                    break
                except Exception as e:
                    stat["gagal"] += 1
                    cb(pct, f"⚠ Pencarian \"{q}\" gagal: {type(e).__name__}: {str(e)[:120]}", len(leads))
                    continue
                calon = [u for u in calon if u.lower() not in dilihat]
                cb(pct, f"   ↳ {len(calon)} akun kandidat", len(leads))
                didapat = 0
                for u in calon:
                    if didapat >= maks or len(dilihat) >= MAKS_PROFIL_RUN:
                        break
                    if should_stop and should_stop():
                        break
                    dilihat.add(u.lower())
                    key = f"threads:@{u.lower()}"
                    if dedup and db.classify(key) == db.LAMA_SEGAR:
                        stat["sudah_ada"] += 1
                        continue
                    if db.lewati_aktif(key):
                        continue
                    # Akun yang sudah jelas tidak relevan dari data jaringan: jangan dibuka.
                    pra = users_jaringan.get(u)
                    if pra and pra.get("biography") is not None:
                        coba = baris_dari_profil({**pra, "username": u}, k, c)
                        if not relevan(coba):
                            stat["tidak_relevan"] += 1
                            continue
                    try:
                        prof = await _baca_profil(page, u, users_jaringan)
                    except Exception as e:
                        stat["gagal"] += 1
                        cb(None, f"⚠ @{u}: {type(e).__name__}", None)
                        continue
                    stat["dicek"] += 1
                    if prof.get("login_wall"):
                        cb(pct, "⛔ Profil tertutup login. Tekan \"Login Threads\" dulu.", len(leads))
                        status_run = "terputus"
                        break
                    row = baris_dari_profil(prof, k, c)
                    seg = relevan(row)
                    if not seg:
                        stat["tidak_relevan"] += 1
                        cb(None, f"⏭ @{u}: bukan vendor acara", None)
                        await _jeda(1.5, 3)
                        continue
                    fol = row.get("threads_followers") or 0
                    if min_fol and fol < min_fol:
                        stat["followers"] += 1
                        cb(None, f"⏭ @{u}: {fol} followers (< {min_fol})", None)
                        await _jeda(1.5, 3)
                        continue
                    if buka_web and row.get("website"):
                        hasil = await enrich.enrich_website(row["website"], 10)
                        for kk in ("email", "email_lain", "whatsapp_web", "tiktok", "facebook",
                                   "youtube"):
                            if hasil.get(kk) and not row.get(kk):
                                row[kk] = hasil[kk]
                        row["web_status"] = hasil.get("web_status")
                    nexaevent.nilai_lead(row)
                    if wajib_kontak and not (row.get("whatsapp_link") or row.get("email")):
                        stat["tanpa_kontak"] += 1
                        db.lewati_catat(key, row["nama_bisnis"], "tanpa WA/email di bio",
                                        "kontak", "threads")
                        cb(None, f"⏭ @{u}: tanpa WA/email (bisa DM, tapi tidak disimpan)", None)
                        await _jeda(2, 4)
                        continue
                    jenis = db.upsert_business(row)
                    db.run_catat_lead(run_id, key, "baru" if jenis == "insert" else "update")
                    stat["baru" if jenis == "insert" else "update"] += 1
                    leads.append(row)
                    didapat += 1
                    cb(None, f"✓ @{u} — {seg} · {fol} followers"
                             + (" · WA" if row.get("whatsapp_link") else "")
                             + (" · email" if row.get("email") else ""), len(leads))
                    # Pelan & manusiawi: akun Threads yang terlalu cepat dibatasi.
                    await _jeda(4, 9)
                    if stat["dicek"] % 25 == 0:
                        cb(None, "☕ Istirahat sebentar supaya akun aman...", None)
                        await _jeda(30, 60)
                db.run_tandai_target(run_id, i + 1)
                if status_run == "terputus":
                    break
        finally:
            await ctx.close()

    ringkas = (f"Threads selesai: {stat['baru']} vendor baru, {stat['update']} diperbarui · "
               f"{stat['dicek']} profil dibuka · dilewati: {stat['tidak_relevan']} bukan vendor, "
               f"{stat['followers']} followers kurang, {stat['tanpa_kontak']} tanpa kontak, "
               f"{stat['sudah_ada']} sudah ada")
    cb(95, ringkas, len(leads))
    nama = None
    if leads:
        nama = gmaps._tulis_output(leads, [], [], {
            "Sumber": "Threads", "Kata kunci": ", ".join(kata), "Kota": ", ".join(c for c in kota if c),
            "Vendor baru": stat["baru"], "Diperbarui": stat["update"],
            "Profil dibuka": stat["dicek"]}, params.get("output_format", "excel"), cb,
            gmaps.PROFIL["nexaevent"])
    db.run_finish(run_id, status_run, nama or "", stat["baru"], stat["update"])
    return nama


def run_scrape_threads(params, callback, should_stop=None):
    """Entry point job (app.py): seluruh data ditulis ke ruang nexaevent."""
    _loop_windows()
    import db_nexaevent
    db_nexaevent.pengaturan()   # sinkronkan aturan kelayakan venue ke penilai
    with db.ruang(RUANG):
        params = params if params is not None else {}
        hasil = asyncio.run(_scrape(params, callback, should_stop))
    try:
        db_nexaevent.saring_kualitas(callback)
    except Exception as e:
        callback(None, f"⚠ Saringan kualitas gagal: {type(e).__name__}: {e}", None)
    from scrapers import validasi_ai
    validasi_ai.setelah_scraping(RUANG, params.get("_run_id"), callback, should_stop)
    return hasil
