"""
scrapers/helipod.py — Klien tipis API Helipod (kompatibel OpenAI).

Dipakai validasi AI ruang komponen (scrapers/validasi_ai.py). Sengaja memakai
`requests` saja — tidak menambah dependensi `openai`.

Endpoint: POST {base_url}/chat/completions, header Authorization: Bearer <kunci>.
Model bawaan `deepseek-v4.1-flash` (lihat GET {base_url}/models untuk daftar).

Kunci API TIDAK ditulis di kode: disimpan di tabel `pengaturan` komponen.db
(lihat db_komponen.PENGATURAN_BAWAAN, kunci `ai_api_key`).
"""
import json
import re
import time

import requests

BASE_URL = "https://ai.helipod.io/v1"
MODEL = "deepseek-v4.1-flash"
TIMEOUT = 90


class GalatAI(Exception):
    """Galat yang pesannya aman & jelas untuk ditampilkan ke user."""

    def __init__(self, pesan, fatal=False, usage=None):
        super().__init__(pesan)
        # fatal = mengulang tidak ada gunanya (kunci salah, saldo habis, model
        # tidak ada) → job validasi berhenti, bukan menghabiskan ribuan lead.
        self.fatal = fatal
        # Token yang tetap terpakai walau gagal (mis. balasan terpotong).
        self.usage = usage or {}


def konfigurasi(atur):
    """Pengaturan komponen → dict konfigurasi klien."""
    return {
        "base_url": (str(atur.get("ai_base_url") or "").strip() or BASE_URL).rstrip("/"),
        "model": str(atur.get("ai_model") or "").strip() or MODEL,
        "api_key": str(atur.get("ai_api_key") or "").strip(),
    }


def _pesan_galat(resp):
    try:
        d = resp.json()
        err = d.get("error") if isinstance(d, dict) else None
        if isinstance(err, dict):
            return str(err.get("message") or err)[:300]
        if err:
            return str(err)[:300]
        return str(d)[:300]
    except ValueError:
        return (resp.text or "")[:300]


def ambil_json(teks):
    """
    Teks balasan model → dict. Model kadang membungkus JSON dengan ```json ... ```
    atau menambah kalimat pembuka; ambil objek {...} terluar yang valid.
    """
    t = str(teks or "").strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t, flags=re.I).strip()
    try:
        hasil = json.loads(t)
        if isinstance(hasil, dict):
            return hasil
    except ValueError:
        pass
    awal, akhir = t.find("{"), t.rfind("}")
    if awal != -1 and akhir > awal:
        try:
            hasil = json.loads(t[awal:akhir + 1])
            if isinstance(hasil, dict):
                return hasil
        except ValueError:
            pass
    raise GalatAI(f"Balasan AI bukan JSON: {t[:160]}")


# DeepSeek V4.x adalah model "reasoning": token berpikirnya (400-800 untuk
# satu lead, diukur 2026-12-18) IKUT dihitung dalam max_tokens. Batas 900 dulu
# membuat JSON balasan terpotong/kosong pada ±40% lead.
MAX_TOKENS = 4000


def chat(cfg, pesan, json_mode=True, max_tokens=MAX_TOKENS, ulang=3):
    """
    Kirim `pesan` (list {"role","content"}) dan kembalikan teks balasan.

    429/5xx/timeout diulang dengan jeda bertambah. 401/402/403/404 = fatal.
    Bila server menolak `response_format`, permintaan diulang tanpanya sekali.
    Balasan terpotong (finish_reason "length") / kosong diulang dengan batas
    token dua kali lipat.
    """
    return chat_lengkap(cfg, pesan,
                        response_format={"type": "json_object"} if json_mode else None,
                        max_tokens=max_tokens, ulang=ulang)["isi"]


def chat_lengkap(cfg, pesan, response_format=None, max_tokens=MAX_TOKENS, ulang=3,
                 naikkan_batas=True, ekstra=None, timeout=TIMEOUT):
    """
    Seperti `chat`, tetapi mengembalikan dict {isi, usage, finish_reason,
    response_format} supaya pemanggil bisa mencatat token yang benar-benar
    terpakai (dipakai menu Mapping Harga untuk menjaga anggaran).

    `response_format` boleh {"type": "json_schema", ...}: bila server menolak,
    turun ke json_object, lalu tanpa response_format.
    `naikkan_batas=False`: balasan terpotong TIDAK diulang dengan batas lebih
    besar, melainkan GalatAI — biaya per panggilan tidak boleh melebihi
    cadangan anggaran pemanggil.
    `ekstra`: field tambahan body (mis. reasoning_effort); dibuang bila server
    menolak dengan 400.
    `timeout`: detik per permintaan (balasan panjang dengan penalaran butuh lebih).
    """
    if not cfg.get("api_key"):
        raise GalatAI("Kunci API Helipod belum diisi (Pengaturan → AI).", fatal=True)
    url = f"{cfg['base_url']}/chat/completions"
    body = {"model": cfg["model"], "messages": pesan, "temperature": 0,
            "max_tokens": max_tokens}
    if response_format:
        body["response_format"] = response_format
    for k, v in (ekstra or {}).items():
        body[k] = v
    headers = {"Authorization": f"Bearer {cfg['api_key']}",
               "Content-Type": "application/json"}
    terakhir = ""
    for coba in range(ulang):
        try:
            resp = requests.post(url, json=body, headers=headers, timeout=timeout)
        except (requests.ConnectionError, requests.Timeout) as e:
            terakhir = f"tidak bisa menghubungi Helipod ({type(e).__name__})"
            time.sleep(2 * (coba + 1))
            continue
        if resp.status_code == 200:
            try:
                d = resp.json()
                pilihan = d["choices"][0]
                isi = pilihan["message"].get("content") or ""
            except (ValueError, KeyError, IndexError, TypeError):
                raise GalatAI(f"Format balasan Helipod tidak dikenal: {resp.text[:200]}")
            if pilihan.get("finish_reason") == "length" or not isi.strip():
                terakhir = "balasan AI terpotong/kosong (batas token)"
                if not naikkan_batas:
                    raise GalatAI(terakhir, usage=d.get("usage"))
                body["max_tokens"] = min(int(body["max_tokens"]) * 2, 16000)
                continue
            return {"isi": isi, "usage": d.get("usage") or {},
                    "finish_reason": pilihan.get("finish_reason"),
                    "response_format": (body.get("response_format") or {}).get("type", "")}
        pesan_srv = _pesan_galat(resp)
        if resp.status_code == 400 and ekstra and any(k in body for k in ekstra):
            for k in ekstra:
                body.pop(k, None)
            continue
        if resp.status_code == 400 and "response_format" in body:
            # Sebagian model tidak mendukung mode JSON — prompt tetap meminta JSON.
            if body["response_format"].get("type") == "json_schema":
                body["response_format"] = {"type": "json_object"}
            else:
                body.pop("response_format")
            continue
        if resp.status_code == 401:
            raise GalatAI("Kunci API Helipod ditolak (401). Periksa kunci di Pengaturan.",
                          fatal=True)
        if resp.status_code == 402:
            raise GalatAI(f"Saldo/kuota Helipod habis (402): {pesan_srv}", fatal=True)
        if resp.status_code in (403, 404):
            raise GalatAI(f"Helipod menolak ({resp.status_code}) — periksa model "
                          f"'{cfg['model']}' & base URL: {pesan_srv}", fatal=True)
        terakhir = f"HTTP {resp.status_code}: {pesan_srv}"
        if resp.status_code == 429 or resp.status_code >= 500:
            time.sleep(min(30, 4 * (coba + 1) ** 2))
            continue
        raise GalatAI(f"Helipod galat {terakhir}")
    raise GalatAI(f"Helipod gagal setelah {ulang}x coba: {terakhir}")


def tes_koneksi(cfg):
    """Panggilan kecil untuk tombol "Tes koneksi". Return (ok, pesan)."""
    try:
        teks = chat(cfg, [
            {"role": "system", "content": "Balas hanya dengan JSON."},
            {"role": "user", "content": 'Balas persis: {"ok": true, "pesan": "siap"}'},
        ], max_tokens=1500, ulang=2)
        d = ambil_json(teks)
        return True, f"Terhubung ke {cfg['model']} — balasan: {json.dumps(d, ensure_ascii=False)}"
    except GalatAI as e:
        return False, str(e)
