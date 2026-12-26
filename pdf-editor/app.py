#!/usr/bin/env python3
# SB PDF Text Editor — PDF upload, sob text line scan, edit, same-layout save.
# Logo/background/design-e hat pore na, sudhu text bodlay.
import base64, hashlib, hmac, io, json, os, re, secrets, shutil, sqlite3, sys, time, urllib.request, urllib.error, uuid, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote, unquote

ROOT = Path(__file__).resolve().parent
PROJECTS = ROOT / "projects"; PROJECTS.mkdir(exist_ok=True)

def cleanup_projects(max_age_sec=24*3600, keep_job=""):
    """Temp auto-clean (v1.6): uploaded/processed PDF temp files are deleted
    so the folder never grows heavy. The saved PDF in Downloads is never
    touched. keep_job protects the job currently being edited."""
    now = time.time()
    try:
        for p in PROJECTS.iterdir():
            if p.name == ".gitkeep" or (keep_job and p.name.startswith(keep_job)):
                continue
            try:
                if now - p.stat().st_mtime > max_age_sec:
                    if p.is_dir():
                        import shutil; shutil.rmtree(p, ignore_errors=True)
                    else:
                        p.unlink()
            except Exception:
                pass
    except Exception:
        pass
ENV_FILE = ROOT / ".env"
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.6-flash")
GEMINI_MODELS = [GEMINI_MODEL, "gemini-flash-latest", "gemini-3.5-flash",
                 "gemini-3.5-flash-lite", "gemini-flash-lite-latest"]
WEB_MODE = os.environ.get("SB_PDF_WEB", "") == "1"
BASE_PATH = os.environ.get("SB_PDF_BASE", "/pdf-editor").rstrip("/")  # demo-te /pdf-editor-demo
# ---------- Studio Keys license gate (website mode) ----------
# Website-e dhukte Studio Keys panel-er license key lagbe (Page Agent-er moto).
# Product: sb-pdf-text-editor — owner Studio Keys panel theke key banaben.
# Desktop (nijer computer) mode-e gate nai.
LICENSE_PRODUCT = "sb-pdf-text-editor"
LICENSE_API = os.environ.get("SB_PDF_LICENSE_API",
    "http://127.0.0.1:8093/api/studio-license/validate")
LICENSE_DB = os.environ.get("SB_PDF_LICENSE_DB",
    "/home/mikonewk/studio-license/data.db")
# Login 7 din mone thakbe (trusted device cookie), tarpor abar login.
LICENSE_SESSION_DAYS = 7
_license_sessions_file = ROOT / ".license-sessions.json"
_license_fails = {}   # ip -> [count, window_start]

def _license_sessions_load():
    try:
        d = json.loads(_license_sessions_file.read_text(encoding="utf-8"))
        now = time.time()
        out = {}
        for k, v in d.items():
            if isinstance(v, dict) and v.get("exp", 0) > now and v.get("lic"):
                out[k] = v
        return out
    except Exception:
        return {}

def _license_sessions_save(d):
    try:
        _license_sessions_file.write_text(json.dumps(d), encoding="utf-8")
        os.chmod(_license_sessions_file, 0o600)
    except Exception:
        pass

def license_id_of(key):
    """License-er porichoy = key-er hash. Asol key kokhono store/log hoy na."""
    norm = re.sub(r"\s+", "", str(key or "")).upper()
    return hashlib.sha256(("sbpdf-license|" + norm).encode()).hexdigest()

def license_session_create(lic, device="", ip=""):
    tok = secrets.token_urlsafe(32)
    d = _license_sessions_load()
    now = time.time()
    d[hashlib.sha256(tok.encode()).hexdigest()] = {
        "exp": now + LICENSE_SESSION_DAYS * 86400, "lic": lic,
        "created": now, "device": device,
        "ip": hashlib.sha256(("sbpdf-ip|" + ip).encode()).hexdigest()[:16] if ip else ""}
    _license_sessions_save(d)
    return tok

def license_session_lic(tok, device=""):
    """Session theke license identity; na thakle ''.
    Trusted device: session je device-e login hoyeche, sei device cookie
    thaklei cholbe (7 din). IP bodle gele atkabe na (mobile network)."""
    if not tok: return ""
    rec = _license_sessions_load().get(hashlib.sha256(tok.encode()).hexdigest())
    if not rec: return ""
    if rec.get("device") and device and rec["device"] != device:
        return ""
    return rec.get("lic", "")

def license_session_ok(tok):
    return bool(license_session_lic(tok))

def license_session_delete(tok):
    if not tok: return
    d = _license_sessions_load()
    d.pop(hashlib.sha256(tok.encode()).hexdigest(), None)
    _license_sessions_save(d)

_LICENSE_REASONS_BN = {
    "not_found": "Key not found. Enter the SB PDF Text Editor key from Studio Keys.",
    "wrong_product": "This key is for another product. Create a key for SB PDF Text Editor in Studio Keys.",
    "revoked": "This key was revoked. Check Studio Keys.",
    "expired": "This key expired. Create a new key in Studio Keys.",
    "device_limit": "Device limit reached. Reset PCs for this key in Studio Keys, then try again.",
    "key_required": "Enter your license key.",
    "license_unreachable": "License check failed. Try again later.",
}

def license_key_ok(key, device, client_ip=""):
    """Studio Keys diye key jachai (same server, localhost API + HMAC signature).
    Key kokhono log/store hoy na. Returns (ok, reason_bn)."""
    key = re.sub(r"\s+", "", str(key or "")).upper()
    if not key:
        return False, _LICENSE_REASONS_BN["key_required"]
    nonce = secrets.token_hex(16); ts = int(time.time())
    # Studio Keys log-e asol login IP/ISP/location uthbe: server localhost
    # theke call kore bole client-er asol IP (nginx X-Real-IP) pathano hoy.
    payload = {"product": LICENSE_PRODUCT, "key": key, "device_id": device,
               "client_ip": client_ip,
               "hostname": "pdf-editor-web", "os": "web",
               "app_version": VERSION, "ts": ts, "nonce": nonce}
    try:
        req = urllib.request.Request(
            LICENSE_API, data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json",
                     "User-Agent": "SB-PDF-Text-Editor/" + VERSION})
        with urllib.request.urlopen(req, timeout=10) as r:
            res = json.load(r)
    except Exception as e:
        print("license check failed:", type(e).__name__, flush=True)
        return False, _LICENSE_REASONS_BN["license_unreachable"]
    # HMAC signature jachai — bhua localhost reply jeno pass na kore
    try:
        conn = sqlite3.connect(f"file:{LICENSE_DB}?mode=ro", uri=True)
        row = conn.execute("SELECT signing_secret FROM products WHERE code=?",
                           (LICENSE_PRODUCT,)).fetchone()
        conn.close()
        if row and res.get("sig"):
            msg = "|".join([LICENSE_PRODUCT, key, device, nonce,
                            str(res.get("ts") or ""),
                            "1" if res.get("ok") else "0",
                            str(res.get("reason") or ""),
                            str(res.get("expires_at") or "")])
            expect = hmac.new(row[0].encode(), msg.encode(),
                              hashlib.sha256).hexdigest()
            if not hmac.compare_digest(expect, str(res["sig"])):
                return False, _LICENSE_REASONS_BN["license_unreachable"]
    except Exception:
        pass  # localhost API already answered; signature is extra defence
    if res.get("ok"):
        return True, "ok"
    return False, _LICENSE_REASONS_BN.get(str(res.get("reason") or ""),
                                         "Invalid key. Check and try again.")

LOGIN_HTML = r"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<link rel="icon" href="/pdf-editor/favicon.ico?v=1.5.4" sizes="any">
<link rel="icon" type="image/png" sizes="32x32" href="/pdf-editor/icon-32.png?v=1.5.4">
<link rel="apple-touch-icon" sizes="180x180" href="/pdf-editor/apple-touch-icon.png?v=1.5.4">
<meta name="theme-color" content="#05080f">
<title>SB PDF Text Editor — License Key</title><style>
/* Login panel design copied from Sourav's own Page Agent (toolorabox.website/page-agent/)
   2026-12-21: black stage, gold/teal glass card, gradient title, feature chips,
   dark inputs, gold->teal button, animated progress bar. Logic unchanged. */
*{box-sizing:border-box;font-family:'Noto Sans Bengali','Hind Siliguri',system-ui,'Inter',sans-serif}
body{margin:0;min-height:100dvh;color:#f5ecd7;display:grid;place-items:center;padding:20px 14px;background:#000}
body::before{content:"";position:fixed;inset:0;z-index:0;pointer-events:none;background:
 radial-gradient(1000px 560px at 85% -10%,rgba(20,184,166,.28),transparent 60%),
 radial-gradient(900px 540px at 0% 110%,rgba(212,175,55,.30),transparent 62%),
 radial-gradient(760px 560px at 50% 118%,rgba(180,120,30,.22),transparent 62%),
 linear-gradient(155deg,#05080f 0%,#0a1424 45%,#06231f 80%,#04070d 100%)}
.card{position:relative;z-index:2;width:min(400px,94vw);padding:22px 22px 18px;border-radius:22px;
 color:#f5ecd7;background:linear-gradient(165deg,rgba(10,16,30,.84),rgba(5,10,20,.90));
 border:1px solid rgba(212,175,55,.45);
 box-shadow:0 26px 70px rgba(0,0,0,.62),0 0 0 1px rgba(94,234,212,.18),inset 0 1px 0 rgba(255,255,255,.16);
 backdrop-filter:blur(14px) saturate(1.25);-webkit-backdrop-filter:blur(14px) saturate(1.25);text-align:center}
.card::after{content:"";position:absolute;top:0;left:22px;right:22px;height:4px;border-radius:0 0 8px 8px;
 background:linear-gradient(90deg,#b8860b,#f5d76e,#14b8a6,#f5d76e,#b8860b)}
.loginring{width:62px;height:62px;margin:2px auto 9px;border-radius:50%;display:grid;place-items:center;
 background:radial-gradient(circle at 35% 30%,#1d3357,#081120 72%);
 box-shadow:0 0 0 3px rgba(212,175,55,.85),0 0 0 6px rgba(20,184,166,.45),0 14px 34px rgba(0,0,0,.5)}
.loginring svg{width:40px;height:40px;filter:drop-shadow(0 0 10px rgba(94,234,212,.75))}
h1{margin:0;font-size:24px;font-weight:900;letter-spacing:-.02em;
 background:linear-gradient(90deg,#f5d76e,#fff3c4 45%,#5eead4);
 -webkit-background-clip:text;background-clip:text;color:transparent}
.loginsub{color:#c9d4e8;font-size:13px;margin:5px 0 13px;line-height:1.5}
.loginfeats{display:grid;grid-template-columns:1fr 1fr 1fr;gap:7px;margin:0 0 14px}
.loginfeats div{position:relative;overflow:hidden;text-align:center;font-size:11px;font-weight:800;
 color:#f3f8ff;padding:9px 3px;border-radius:13px;background:rgba(255,255,255,.06);
 border:1px solid rgba(212,175,55,.30)}
.loginfeats b{display:block;color:#5eead4;font-size:16px;margin-bottom:2px;
 filter:drop-shadow(0 0 8px rgba(94,234,212,.8))}
.keywrap{position:relative}
input#key{width:100%;padding:12px 46px 12px 13px;font-size:16px;text-align:center;letter-spacing:1px;
 border-radius:11px;border:1.5px solid rgba(212,175,55,.35);background:rgba(255,255,255,.07);
 color:#fff;outline:none;text-transform:uppercase}
input#key::placeholder{color:#93a5c0}
input#key:focus{border-color:#14b8a6;box-shadow:0 0 0 4px rgba(20,184,166,.22)}
.eye{position:absolute;right:6px;top:50%;transform:translateY(-50%);border:0;background:transparent;
 cursor:pointer;font-size:19px;padding:7px;line-height:1}
.savekey{display:flex;gap:10px;align-items:flex-start;text-align:left;margin-top:11px;cursor:pointer;
 background:rgba(255,255,255,.06);border:1px solid rgba(212,175,55,.30);border-radius:13px;padding:10px 12px}
.savekey input{width:20px;height:20px;margin:2px 0 0;accent-color:#14b8a6;flex:none;cursor:pointer}
.savekey b{font-size:15px;color:#f3f8ff}.savekey small{display:block;color:#c9d4e8;line-height:1.5;margin-top:2px}
#savednote{margin-top:10px;color:#86efac;font-size:14px;line-height:1.5}
.clearbtn{margin-top:4px;border:0;background:transparent;color:#fda4af;cursor:pointer;
 font-size:14px;text-decoration:underline;padding:4px}
.btn{width:100%;margin-top:13px;border:0;cursor:pointer;color:#14100a;font-weight:900;font-size:18px;
 border-radius:12px;padding:13px;background:linear-gradient(90deg,#b8860b,#f0c94a 45%,#14b8a6);
 box-shadow:0 12px 30px rgba(212,175,55,.35)}
.btn:hover{filter:brightness(1.08)}.btn:disabled{opacity:.5;cursor:wait}
#msg{margin-top:10px;color:#fda4af;min-height:20px;font-size:15px;line-height:1.5}
.loginprog{height:5px;border-radius:99px;background:rgba(255,255,255,.12);overflow:hidden;margin-top:12px}
.loginprog i{display:block;height:100%;width:38%;border-radius:99px;
 background:linear-gradient(90deg,#f5d76e,#14b8a6);animation:loginflow 2.6s ease-in-out infinite alternate}
@keyframes loginflow{from{transform:translateX(-30%)}to{transform:translateX(190%)}}
a{color:#f5d76e;font-weight:700}
@media(max-width:640px){.card{padding:18px 16px 15px}h1{font-size:22px}.loginfeats div{font-size:10px}}
@media(prefers-reduced-motion:reduce){.loginprog i{animation:none}}

/* ===== Page Agent background effects copied whole 2026-12-21 (v1.5.4):
   WebGL point-cloud girl face (MATLAB rainbow contour dots, cursor follow,
   drag 360), orbit rings, electric streams, particles, floating chips,
   wave glows, caption. Source: Sourav's own page-agent panel.html. ===== */
body{overflow:hidden;background:#000}
body::before{inset:-20%;z-index:0;background:radial-gradient(42% 34% at 22% 28%,rgba(251,191,36,.34),transparent 70%),radial-gradient(46% 38% at 78% 22%,rgba(34,211,238,.36),transparent 70%),radial-gradient(50% 42% at 68% 82%,rgba(167,139,250,.34),transparent 72%),radial-gradient(38% 32% at 18% 85%,rgba(45,212,191,.30),transparent 70%);filter:blur(38px) saturate(1.35);animation:waveFlow 11s ease-in-out infinite alternate;opacity:.5}
body::after{content:"";position:fixed;inset:-30%;z-index:0;pointer-events:none;opacity:.28;background:conic-gradient(from 0deg at 62% 48%,transparent 0deg,rgba(94,234,212,.20) 55deg,transparent 120deg,rgba(245,215,110,.18) 190deg,transparent 255deg,rgba(244,114,182,.16) 315deg,transparent 360deg);filter:blur(30px);animation:waveSpin 26s linear infinite}
@keyframes waveFlow{0%{transform:translate(-3%,-2%) scale(1) rotate(-2deg)}50%{transform:translate(3%,2%) scale(1.12) rotate(2deg)}100%{transform:translate(-2%,3%) scale(1.05) rotate(-1deg)}}
@keyframes waveSpin{to{transform:rotate(360deg) scale(1.08)}}
#brainStage{position:fixed;inset:0;z-index:1;display:grid;place-items:center;overflow:hidden}
.brainGlow{position:absolute;width:min(760px,95%);aspect-ratio:1;border-radius:50%;background:radial-gradient(circle,rgba(94,234,212,.34),rgba(167,139,250,.20) 42%,rgba(245,215,110,.10) 62%,transparent 72%);filter:blur(6px);animation:brainPulse 4.5s ease-in-out infinite}
@keyframes brainPulse{0%,100%{transform:scale(.94);opacity:.75}50%{transform:scale(1.06);opacity:1}}
.brain3dWrap{position:relative;z-index:1;width:min(1100px,100vw);height:100dvh;display:grid;place-items:center;background:transparent}
#brain3d{position:absolute;inset:0;width:100%;height:100%;display:block;touch-action:pan-y;filter:drop-shadow(0 30px 60px rgba(34,211,238,.20))}
#brain3dFallback{display:none;place-items:center;text-align:center;color:#b9c9de;font-weight:800;padding:24px}
.brain3dHint{position:absolute;z-index:5;bottom:44px;left:50%;transform:translateX(-50%);padding:6px 14px;border-radius:99px;font-size:11.5px;font-weight:800;letter-spacing:.08em;color:#dff6ff;background:rgba(10,22,42,.72);border:1px solid rgba(94,234,212,.45);box-shadow:0 10px 26px rgba(0,0,0,.4),0 0 18px rgba(20,184,166,.25);backdrop-filter:blur(8px);white-space:nowrap;pointer-events:none}
.msgIcon{position:absolute;z-index:3;display:flex;align-items:center;gap:7px;padding:9px 13px;border-radius:16px 16px 16px 4px;font-size:13px;font-weight:800;color:#eaf6ff;background:linear-gradient(145deg,rgba(30,48,80,.92),rgba(12,24,44,.92));border:1px solid rgba(94,234,212,.45);box-shadow:0 14px 34px rgba(0,0,0,.45),0 0 22px rgba(20,184,166,.22);backdrop-filter:blur(8px);animation:iconFloat 4.6s ease-in-out infinite;white-space:nowrap;pointer-events:none}
.msgIcon span{font-size:19px;line-height:1}.msgIcon small{color:#9fd8cb;font-weight:700}
@keyframes iconFloat{0%,100%{transform:translateY(0) rotate(-1deg)}50%{transform:translateY(-11px) rotate(1.5deg)}}
.mi1{top:4%;left:2%}.mi2{top:2%;right:4%;animation-delay:.7s}.mi3{top:42%;left:1%}.mi4{top:40%;right:1%;animation-delay:.4s}.mi5{bottom:9%;left:5%;animation-delay:1.8s}.mi6{bottom:6%;right:6%;animation-delay:1s}
.dataChip{position:absolute;z-index:3;padding:6px 11px;border-radius:99px;font-size:12px;font-weight:800;color:#14100a;background:linear-gradient(90deg,#f5d76e,#5eead4);box-shadow:0 10px 26px rgba(212,175,55,.35);opacity:0;pointer-events:none}
.dc1{top:24%;left:8%;animation:chipIn 5s ease-in-out infinite}.dc2{top:22%;right:8%;animation:chipOut 5s ease-in-out 1.6s infinite}.dc3{bottom:24%;left:12%;animation:chipIn 5s ease-in-out 3.1s infinite}
@keyframes chipIn{0%{transform:translate(0,0) scale(.85);opacity:0}18%{opacity:1}55%{transform:translate(120px,70px) scale(1);opacity:1}75%,100%{transform:translate(170px,105px) scale(.7);opacity:0}}
@keyframes chipOut{0%{transform:translate(-150px,90px) scale(.7);opacity:0}25%{opacity:1}60%{transform:translate(-40px,25px) scale(1);opacity:1}85%,100%{transform:translate(10px,0) scale(.9);opacity:0}}
.particle{position:absolute;z-index:2;border-radius:50%;background:#5eead4;box-shadow:0 0 12px #5eead4;opacity:0;animation:particleUp 6s linear infinite;pointer-events:none}
@keyframes particleUp{0%{transform:translateY(30px);opacity:0}15%{opacity:.95}85%{opacity:.7}100%{transform:translateY(-190px);opacity:0}}
.orbitChip{position:absolute;z-index:4;padding:6px 11px;border-radius:13px 13px 13px 4px;font-size:12px;font-weight:800;color:#eaf6ff;background:linear-gradient(145deg,rgba(30,48,80,.88),rgba(10,20,40,.88));border:1px solid rgba(251,191,36,.5);box-shadow:0 10px 26px rgba(0,0,0,.45),0 0 18px rgba(34,211,238,.25);backdrop-filter:blur(6px);white-space:nowrap;opacity:0;pointer-events:none}
.orbitChip.reply{border-radius:13px 13px 4px 13px;color:#14100a;background:linear-gradient(90deg,#f5d76e,#5eead4);border-color:transparent}
@keyframes chipToBrain{0%{transform:translate(0,0) scale(.9) rotate(-2deg);opacity:0}14%{opacity:1}70%{opacity:1}100%{transform:translate(var(--tx),var(--ty)) scale(.55) rotate(2deg);opacity:0}}
@keyframes chipFromBrain{0%{transform:translate(calc(var(--tx)*-1),calc(var(--ty)*-1)) scale(.55);opacity:0}18%{opacity:1}75%{opacity:1}100%{transform:translate(0,0) scale(.95);opacity:0}}
.oc{animation:chipToBrain 7s ease-in-out infinite}.ocR{animation:chipFromBrain 7s ease-in-out infinite}
.brainCaption{position:absolute;z-index:5;bottom:10px;left:50%;transform:translateX(-50%);text-align:center;width:max-content;max-width:96vw;pointer-events:none}
.brainCaption b{display:block;font-size:19px;letter-spacing:.01em;background:linear-gradient(90deg,#f5d76e,#fff3c4 45%,#5eead4);-webkit-background-clip:text;background-clip:text;color:transparent}
.brainCaption small{color:#b9c9de;font-size:11.5px;font-weight:700;letter-spacing:.06em}
.loginfeats div::after{content:"";position:absolute;inset:0;background:linear-gradient(115deg,transparent 30%,rgba(255,255,255,.28) 50%,transparent 70%);transform:translateX(-120%);animation:chipShine 4.5s ease-in-out infinite}
.loginfeats div:nth-child(2)::after{animation-delay:1.2s}.loginfeats div:nth-child(3)::after{animation-delay:2.4s}
@keyframes chipShine{0%,55%{transform:translateX(-120%)}85%,100%{transform:translateX(120%)}}
@media(max-width:980px){.orbitChip{font-size:10.5px;padding:4px 8px}.ocHide{display:none}.msgIcon{padding:6px 9px;font-size:11px}.msgIcon span{font-size:15px}.msgIcon small{display:none}.dataChip{display:none}.brainCaption b{font-size:16px}.brain3dHint{bottom:64px;font-size:10px}}
@media(prefers-reduced-motion:reduce){body::before,body::after,.brainGlow,.msgIcon,.dataChip,.particle,.orbitChip,.loginfeats div::after{animation:none!important}.dataChip,.particle,.orbitChip{opacity:.85}.brain3dHint{display:none}}
</style></head><body>
<aside id="brainStage" aria-hidden="true">
<div class="brainGlow"></div>
<div class="brain3dWrap"><canvas id="brain3d" role="img" aria-label="Interactive point-cloud face, rainbow dots, follows your cursor, drag to rotate 360 degrees"></canvas><div id="brain3dFallback">✨ AI Face<br><small>WebGL is off in this browser — login still works normally.</small></div><div class="brain3dHint">↔ DRAG 360° · CURSOR FOLLOW · RAINBOW DOTS</div></div>
<div class="msgIcon mi1"><span>📄</span>PDF <small>upload</small></div>
<div class="msgIcon mi2"><span>✏️</span>Edit Text <small>lines</small></div>
<div class="msgIcon mi3"><span>✨</span>Smart <small>scan</small></div>
<div class="msgIcon mi4"><span>⬇️</span>Download <small>same name</small></div>
<div class="msgIcon mi5"><span>🔍</span>Search <small>find</small></div>
<div class="msgIcon mi6"><span>🔒</span>License <small>key</small></div>
<div class="dataChip dc1">PDF uploaded ✓</div><div class="dataChip dc2">57 fields ✓</div><div class="dataChip dc3">Saved ✓</div>
<span class="particle" style="left:18%;bottom:18%;width:7px;height:7px"></span>
<span class="particle" style="left:34%;bottom:10%;width:5px;height:5px;animation-delay:1.2s"></span>
<span class="particle" style="left:58%;bottom:14%;width:8px;height:8px;animation-delay:2.1s"></span>
<span class="particle" style="left:76%;bottom:20%;width:5px;height:5px;animation-delay:.6s"></span>
<span class="particle" style="left:88%;bottom:34%;width:6px;height:6px;animation-delay:3s"></span>
<span class="particle" style="left:8%;bottom:40%;width:5px;height:5px;animation-delay:2.6s"></span>
<div class="orbitChip oc" style="top:12%;left:2%;--tx:150px;--ty:90px;animation-delay:0s">📄 Upload PDF</div><div class="orbitChip oc" style="top:8%;right:2%;--tx:-160px;--ty:100px;animation-delay:1.2s">✏️ Edit a line</div><div class="orbitChip oc ocHide" style="top:30%;left:1%;--tx:190px;--ty:40px;animation-delay:2.4s">✨ Smart Scan</div><div class="orbitChip oc ocHide" style="top:28%;right:1%;--tx:-190px;--ty:50px;animation-delay:3.1s">Bold stays bold</div><div class="orbitChip oc" style="top:55%;left:1%;--tx:180px;--ty:-40px;animation-delay:4.0s">🖼️ Image PDF</div><div class="orbitChip oc ocHide" style="top:58%;right:1%;--tx:-180px;--ty:-30px;animation-delay:4.8s">Background untouched</div><div class="orbitChip oc" style="bottom:20%;left:3%;--tx:160px;--ty:-90px;animation-delay:5.5s">🔍 Search lines</div><div class="orbitChip oc ocHide" style="bottom:16%;right:3%;--tx:-160px;--ty:-90px;animation-delay:6.2s">Original filename</div><div class="orbitChip ocR reply" style="top:20%;right:12%;--tx:-120px;--ty:90px;animation-delay:3.6s">Saved ✓</div><div class="orbitChip ocR reply" style="bottom:30%;left:10%;--tx:130px;--ty:-70px;animation-delay:5.0s">Download ready ✓</div>
<div class="brainCaption"><b>✨ Point-Cloud Face — Rainbow Dots</b><small>CONTOUR RINGS · CURSOR FOLLOW · DRAG 360°</small></div>
</aside>
<div class="card" id="login">
 <div class="loginring" role="img" aria-label="SB PDF logo"><svg viewBox="0 0 64 64" fill="none" aria-hidden="true"><path d="M14 22 L30 14 L46 20 L52 34 L42 48 L24 50 L12 38 Z" stroke="#5eead4" stroke-width="2" stroke-linejoin="round" opacity=".85"/><path d="M14 22 L32 32 L46 20 M30 14 L32 32 L24 50 M32 32 L52 34 M32 32 L42 48 M12 38 L32 32" stroke="#f5d76e" stroke-width="1.6" opacity=".8"/><circle cx="14" cy="22" r="3.4" fill="#f5d76e"/><circle cx="30" cy="14" r="3.8" fill="#5eead4"/><circle cx="46" cy="20" r="3.4" fill="#f9a8d4"/><circle cx="52" cy="34" r="3.2" fill="#5eead4"/><circle cx="42" cy="48" r="3.6" fill="#f5d76e"/><circle cx="24" cy="50" r="3.2" fill="#93c5fd"/><circle cx="12" cy="38" r="3" fill="#f9a8d4"/><circle cx="32" cy="32" r="4.4" fill="#ffffff"/></svg></div>
 <h1>SB PDF Text Editor</h1>
 <div class="loginsub">License Key</div>
 <div class="loginfeats"><div><b>📄</b>PDF</div><div><b>✏️</b>Edit Text</div><div><b>⬇️</b>Download</div></div>
 <div class="keywrap">
  <input id="key" type="password" placeholder="XXXX-XXXX-XXXX-XXXX" autocomplete="off"
    onkeydown="if(event.key==='Enter')login()">
  <button class="eye" id="eye" type="button" onclick="toggleKey()" title="Show / hide key">👁</button>
 </div>
 <label class="savekey" for="savekey">
  <input type="checkbox" id="savekey" checked>
  <span><b>Save key</b>
  <small>Do not save on a shared computer.</small></span>
 </label>
 <div id="savednote" style="display:none">✅ Saved key found
  <br><button class="clearbtn" type="button" onclick="clearSaved()">Clear</button></div>
 <button class="btn" id="btn" onclick="login()">Login</button>
 <div id="msg"></div>
 <div class="loginprog"><i></i></div>
 <div class="loginsub" style="margin:10px 0 0">
  <a href="https://toolorabox.website/studio-keys/" target="_blank" rel="noopener">Studio Keys</a></div>
</div>
<script>
// Save kora license key sudhu ei browser-ei (localStorage) thake —
// server-e pathano hoy sudhu login jachai-er jonno, server-e store hoy na.
const SAVED_KEY='sbpdf_saved_license_key';
function savedKey(){try{return localStorage.getItem(SAVED_KEY)||''}catch(e){return ''}}
function toggleKey(){
 const k=document.getElementById('key');
 k.type=(k.type==='password')?'text':'password';
 document.getElementById('eye').textContent=(k.type==='password')?'👁':'🙈';
 k.focus();
}
function clearSaved(){
 try{localStorage.removeItem(SAVED_KEY)}catch(e){}
 document.getElementById('key').value='';
 document.getElementById('savednote').style.display='none';
 document.getElementById('msg').textContent='Saved key cleared.';
 document.getElementById('key').focus();
}
async function login(){
 const btn=document.getElementById('btn'),msg=document.getElementById('msg');
 const key=document.getElementById('key').value.trim();
 if(!key){msg.textContent='Enter your license key first.';return}
 btn.disabled=true;btn.textContent='Checking…';msg.textContent='';
 try{
  const r=await fetch('api/license/login',{method:'POST',headers:{'Content-Type':'application/json'},
   body:JSON.stringify({key})});
  const d=await r.json();
  if(d.ok){
   try{
    if(document.getElementById('savekey').checked)localStorage.setItem(SAVED_KEY,key);
    else localStorage.removeItem(SAVED_KEY);
   }catch(e){}
   location.reload();return}
  msg.textContent='⚠ '+(d.error||'Invalid key.');
 }catch(e){msg.textContent='⚠ Check failed. Try again.'}
 btn.disabled=false;btn.textContent='Login';
}
(function(){
 const s=savedKey();
 if(s){
  document.getElementById('key').value=s;
  document.getElementById('savekey').checked=true;
  document.getElementById('savednote').style.display='block';
 }
 document.getElementById('key').focus();
})();
</script><script>
/* BRAIN3D_WEBGL_V1 — true interactive 3D human brain (WebGL point cloud).
   Two cerebral hemispheres + cerebellum + brainstem, gyri-fold shading,
   glowing neuron network with travelling pulses, electric orbit streams.
   Drag to rotate (inertia), mouse parallax, wheel zoom, touch, dblclick reset. */
(function () {
  var stage = document.getElementById('brainStage');
  var canvas = document.getElementById('brain3d');
  if (!stage || !canvas) return;
  var gl = null;
  try { gl = canvas.getContext('webgl', { alpha: true, antialias: true }) || canvas.getContext('experimental-webgl'); } catch (e) { gl = null; }
  if (!gl) { var fb = document.getElementById('brain3dFallback'); if (fb) fb.style.display = 'grid'; canvas.style.display = 'none'; return; }
  var reduced = window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches;

  /* ---------- deterministic RNG ---------- */
  var seed = 987654321;
  function rnd() { seed = (seed * 1103515245 + 12345) & 0x7fffffff; return seed / 0x7fffffff; }
  function rr(a, b) { return a + rnd() * (b - a); }
  function clamp(v, a, b) { return Math.max(a, Math.min(b, v)); }
  function mix(a, b, t) { return a + (b - a) * t; }

  /* ---------- FACE_POINTS_V1: boy face/head sampled from CC0 head mesh ---------- */
  var brainGeo = null, nodeGeo = null, lineBufP = null, lineBufC = null, lineCount = 0;
  var pulseGeo = null, pulses = [], brainCount = 0;
  var PULSE_N = 280, pulsePos = new Float32Array(PULSE_N * 3);
  /* GIRL_FACE_V3: CC0 East Asian Woman Head (mint.gg), 320k huge bright points.
     Hair = electric violet/cyan (never black/invisible), skin = peach-pink,
     eyes/brows dark, lips pink. Cursor follow + drag 360. */
  function girlColor(x, y, z, nx, ny, nz, ox, oy, oz, tr, tg, tb) {
    /* MATLAB_DOTS_V4: rainbow by height, distinct dots, hair dark frame,
       skin warm-bright, eyes dark, lips magenta */
    var nl = Math.sqrt(nx*nx + ny*ny + nz*nz) || 1; nx/=nl; ny/=nl; nz/=nl;
    var diff = clamp(nx*-0.36 + ny*0.45 + nz*0.64, 0, 1);
    var lum = 0.34 + 1.05*Math.pow(diff,1.5) + 0.42*Math.pow(clamp(oz/0.62,0,1),2) + 0.22*clamp(nz,0,1);
    lum *= 0.55 + 0.45*clamp(nz*1.4 + 0.25, 0, 1);
    var tl = (tr + tg + tb) / 3;
    var t = clamp((y + 1.15) / 2.45, 0, 1), r, g, b;
    var stops = [[0.45,0.10,0.95],[0.10,0.25,1.0],[0.05,0.85,1.0],[0.15,0.95,0.45],[0.95,0.95,0.15],[1.0,0.55,0.10]];
    var spos = [0,0.22,0.45,0.65,0.88,1.0], si = 0;
    while (si < 4 && t > spos[si+1]) si++;
    var su = (t - spos[si]) / Math.max(0.001, spos[si+1] - spos[si]);
    r = mix(stops[si][0], stops[si+1][0], su);
    g = mix(stops[si][1], stops[si+1][1], su);
    b = mix(stops[si][2], stops[si+1][2], su);
    var front = clamp((z + 0.25) / 1.15, 0, 1);
    var shade = (0.60 + 0.70*clamp(lum*0.55,0,1)) * (0.18 + 1.05*front);
    r *= shade; g *= shade; b *= shade;
    if (tl < 0.20) { r *= 0.42; g *= 0.42; b *= 0.55; } /* hair dark frame */
    else { /* skin warm peach mix so face separates */
      var pf = 0.38 * (0.35 + 0.65*front);
      r = r*0.62 + 1.0*pf; g = g*0.62 + 0.62*pf; b = b*0.62 + 0.50*pf;
      r *= 1.18; g *= 1.18; b *= 1.18;
      if (oy > -0.30 && oy < -0.02 && tr > 0.35 && tr > tg*1.65 && tr > tb*1.4) return [1.1,0.15,0.55];
    }
    var ax = Math.abs(ox);
    if (ax > 0.07 && ax < 0.32 && oy > 0.13 && oy < 0.33 && oz > 0.30 && tl < 0.38) return [0.04,0.04,0.09];
    if (ax > 0.06 && ax < 0.27 && oy >= 0.33 && oy < 0.44 && oz > 0.38 && tl < 0.42) return [0.10,0.06,0.22];
    return [r, g, b];
  }
  var texData = null, texW = 0, texH = 0;
  function loadTex() {
    return new Promise(function (res) {
      var img = new Image();
      img.onload = function () {
        try {
          var cv = document.createElement('canvas'); cv.width = img.width; cv.height = img.height;
          var cx2 = cv.getContext('2d'); cx2.drawImage(img, 0, 0);
          texData = cx2.getImageData(0, 0, img.width, img.height).data;
          texW = img.width; texH = img.height;
        } catch (e) { texData = null; }
        res();
      };
      img.onerror = function () { res(); };
      img.src = 'assets/girl-diffuse-v3.webp';
    });
  }
  Promise.all([fetch('assets/girl-face-v3.bin').then(function (r) { return r.arrayBuffer(); }), loadTex()]).then(function (res) { var buf = res[0];
    var dv = new DataView(buf);
    var nv = dv.getUint32(0, true), ni = dv.getUint32(4, true), scale = dv.getUint32(8, true);
    var o = 16;
    var pq = new Int16Array(buf, o, nv * 3); o += nv * 6;
    var nq = new Int8Array(buf, o, nv * 3); o += nv * 3;
    var uvq = new Uint16Array(buf, o, nv * 2); o += nv * 4;
    var idx = new Uint16Array(buf, o, ni);
    var P = new Float32Array(nv * 3), N = new Float32Array(nv * 3);
    for (var i = 0; i < nv * 3; i++) { P[i] = pq[i] / scale; N[i] = nq[i] / 127; }
    /* triangle areas for area-weighted sampling */
    var tris = ni / 3, cum = new Float64Array(tris), total = 0;
    for (var tI = 0; tI < tris; tI++) {
      var a = idx[tI * 3] * 3, b = idx[tI * 3 + 1] * 3, c = idx[tI * 3 + 2] * 3;
      var ux = P[b] - P[a], uy = P[b + 1] - P[a + 1], uz = P[b + 2] - P[a + 2];
      var vx = P[c] - P[a], vy = P[c + 1] - P[a + 1], vz = P[c + 2] - P[a + 2];
      var cx = uy * vz - uz * vy, cy = uz * vx - ux * vz, cz = ux * vy - uy * vx;
      total += Math.sqrt(cx * cx + cy * cy + cz * cz) * 0.5;
      cum[tI] = total;
    }
    /* MATLAB_DOTS_V4: contour-ring bands + voxel-distinct dots (skin dense, hair sparse) */
    var pools = [{cum:[],total:0,tris:[]},{cum:[],total:0,tris:[]}];
    for (var tI2 = 0; tI2 < tris; tI2++) {
      var a3 = idx[tI2*3]*3, b3 = idx[tI2*3+1]*3, c3 = idx[tI2*3+2]*3;
      var cy = (P[a3+1]+P[b3+1]+P[c3+1])/3;
      if (cy <= -0.62) continue;
      var cnz = (N[a3+2]+N[b3+2]+N[c3+2])/3;
      var pool = pools[cnz > 0.02 ? 0 : 1];
      var area = (tI2 === 0 ? cum[0] : cum[tI2]-cum[tI2-1]);
      pool.total += area; pool.cum.push(pool.total); pool.tris.push(tI2);
    }
    var COUNT = 34000, fPos = new Float32Array(COUNT*3), fCol = new Float32Array(COUNT*3), fSiz = new Float32Array(COUNT), nodes = [], seenVox = {}, accepted = 0, tries = 0;
    var HS = 1.5;
    for (var k = 0; accepted < COUNT && tries < 800000; k++, tries++) {
      var pool2 = pools[(tries % 4) < 3 ? 0 : 1];
      var target = rnd() * pool2.total, lo = 0, hi = pool2.cum.length - 1;
      while (lo < hi) { var mid = (lo + hi) >> 1; if (pool2.cum[mid] < target) lo = mid + 1; else hi = mid; }
      var tri = pool2.tris[lo];
      var a2 = idx[tri*3]*3, b2 = idx[tri*3+1]*3, c2 = idx[tri*3+2]*3;
      var r1 = Math.sqrt(rnd()), r2 = rnd();
      var wa = 1-r1, wb = r1*(1-r2), wc = r1*r2;
      var ox = P[a2]*wa + P[b2]*wb + P[c2]*wc;
      var oy = P[a2+1]*wa + P[b2+1]*wb + P[c2+1]*wc;
      var oz = P[a2+2]*wa + P[b2+2]*wb + P[c2+2]*wc;
      var bandF = ((oy + 1.0) * 21.0) % 1.0; if (bandF < 0) bandF += 1;
      if (bandF >= 0.38) continue; /* contour ring gap */
      var x = ox * HS, y = (oy - 0.16) * HS, z = oz * HS;
      var nx = N[a2]*wa + N[b2]*wb + N[c2]*wc;
      var ny = N[a2+1]*wa + N[b2+1]*wb + N[c2+1]*wc;
      var nz = N[a2+2]*wa + N[b2+2]*wb + N[c2+2]*wc;
      var uu = (uvq[idx[tri*3]*2]*wa + uvq[idx[tri*3+1]*2]*wb + uvq[idx[tri*3+2]*2]*wc) / 65535;
      var vv = (uvq[idx[tri*3]*2+1]*wa + uvq[idx[tri*3+1]*2+1]*wb + uvq[idx[tri*3+2]*2+1]*wc) / 65535;
      var tr2 = 0.82, tg2 = 0.62, tb2 = 0.55;
      if (texData) {
        var txi = Math.min(texW-1, Math.max(0, (uu*(texW-1))|0));
        var tyi = Math.min(texH-1, Math.max(0, (vv*(texH-1))|0));
        var to = (tyi*texW + txi) * 4;
        tr2 = texData[to]/255; tg2 = texData[to+1]/255; tb2 = texData[to+2]/255;
      }
      var isHair = ((tr2 + tg2 + tb2) / 3) < 0.20;
      var cell = isHair ? 0.020 : 0.013;
      var vkey = Math.round(x/cell) + ',' + Math.round(y/cell) + ',' + Math.round(z/cell);
      if (seenVox[vkey]) continue; /* distinct separated dot */
      seenVox[vkey] = 1;
      var col = girlColor(x, y, z, nx, ny, nz, ox, oy, oz, tr2, tg2, tb2);
      var ai = accepted++;
      fPos[ai*3]=x; fPos[ai*3+1]=y; fPos[ai*3+2]=z;
      fCol[ai*3]=col[0]; fCol[ai*3+1]=col[1]; fCol[ai*3+2]=col[2];
      fSiz[ai] = isHair ? rr(2.9, 3.7) : rr(3.5, 4.4); /* bright distinct dot */
      if (ai % 195 === 0 && nodes.length < 270) nodes.push([x, y, z]);
    }
    brainCount = accepted;
    brainGeo = makePoints(fPos.subarray(0, accepted*3), fCol.subarray(0, accepted*3), fSiz.subarray(0, accepted));
    /* electric network lines between near nodes on the face */
    var linePairs = [], lPos = [], lCol = [];
    for (var i2 = 0; i2 < nodes.length; i2++) {
      for (var j2 = i2 + 1; j2 < nodes.length; j2++) {
        var pa = nodes[i2], pb = nodes[j2];
        var ddx = pa[0] - pb[0], ddy = pa[1] - pb[1], ddz = pa[2] - pb[2];
        var dist = Math.sqrt(ddx * ddx + ddy * ddy + ddz * ddz);
        if (dist > 0.14 && dist < 0.42 && rnd() < 0.5) {
          linePairs.push([pa, pb]);
          var gold = rnd() < 0.4;
          var cr = gold ? 1.0 : 0.25, cg = gold ? 0.78 : 0.88, cb = gold ? 0.30 : 1.0;
          lPos.push(pa[0], pa[1], pa[2], pb[0], pb[1], pb[2]);
          lCol.push(cr, cg, cb, cr, cg, cb);
        }
      }
    }
    lineBufP = buffer(lPos); lineBufC = buffer(lCol); lineCount = lPos.length / 3;
    var nPos = [], nCol = [], nSiz = [];
    nodes.forEach(function (p, kk) {
      nPos.push(p[0], p[1], p[2]);
      if (kk % 3 === 0) nCol.push(1.08, 0.82, 0.32); else nCol.push(0.38, 0.96, 1.08);
      nSiz.push(rr(3.2, 5.0));
    });
    nodeGeo = makePoints(nPos, nCol, nSiz);
    var pulseCol = [], pulseSiz = [];
    for (var pi = 0; pi < PULSE_N; pi++) {
      pulses.push({ pair: linePairs[Math.floor(rnd() * linePairs.length)] || [nodes[0], nodes[1]], t: rnd(), sp: rr(0.3, 0.9) });
      if (pi % 3 === 0) pulseCol.push(1.12, 0.88, 0.40); else pulseCol.push(0.55, 1.0, 1.12);
      pulseSiz.push(rr(3.0, 5.0));
    }
    pulseGeo = { p: buffer(pulsePos, true), c: buffer(pulseCol), s: buffer(pulseSiz), count: PULSE_N };
    canvas.dataset.facePoints = String(brainCount);
    window.__facePointsStats = { points: brainCount, nodes: nodes.length, source: 'CC0 East Asian Woman Head (mint.gg) MATLAB contour-ring rainbow dots, cursor follow, drag 360' };
  }).catch(function (e) { console.warn('girl face load failed', e); });

  /* orbit rings */
  function ring(count, radius, color) {
    var p = [], c = [], s = [];
    for (var i = 0; i < count; i++) {
      var th = (i / count) * Math.PI * 2 + rr(-0.01, 0.01);
      var rad = radius + rr(-0.015, 0.015);
      p.push(Math.cos(th) * rad, rr(-0.012, 0.012), Math.sin(th) * rad);
      c.push(color[0], color[1], color[2]); s.push(rr(1.6, 2.8));
    }
    return { pos: p, col: c, siz: s, count: count };
  }
  var rings = [
    { geo: ring(240, 1.62, [0.30, 0.95, 0.85]), tiltX: 0.42, tiltZ: -0.30, speed: 0.22 },
    { geo: ring(220, 1.80, [0.72, 0.50, 1.05]), tiltX: -0.30, tiltZ: 0.38, speed: -0.16 },
    { geo: ring(200, 1.46, [1.05, 0.82, 0.35]), tiltX: 0.95, tiltZ: 0.15, speed: 0.30 }
  ];
  /* background particles */
  var sPos = [], sCol = [], sSiz = [];
  for (var i = 0; i < 520; i++) {
    var u = rnd() * 2 - 1, th = rnd() * Math.PI * 2, s = Math.sqrt(1 - u * u), rad = rr(2.1, 3.3);
    sPos.push(s * Math.cos(th) * rad, u * rad * 0.75, s * Math.sin(th) * rad);
    var pick = rnd();
    if (pick < 0.4) sCol.push(0.30, 0.85, 0.95); else if (pick < 0.7) sCol.push(0.75, 0.55, 1.0); else sCol.push(1.0, 0.85, 0.45);
    sSiz.push(rr(1.2, 2.6));
  }
  /* electric anchors (social icons) -> brain */
  var anchors = [
    { p: [-1.78, 1.02, 0.25], c: [0.40, 0.65, 1.05] },
    { p: [1.78, 1.10, -0.25], c: [1.05, 0.45, 0.75] },
    { p: [-1.95, 0.05, 0.45], c: [0.35, 0.95, 0.85] },
    { p: [1.95, 0.12, -0.45], c: [0.35, 0.95, 0.45] },
    { p: [-1.58, -1.05, 0.30], c: [1.05, 0.82, 0.35] },
    { p: [1.62, -1.10, -0.30], c: [0.55, 0.80, 1.05] }
  ];
  var targets = [[-0.42, 0.92, 0.42], [0.45, 0.95, 0.35], [-0.58, 0.18, 0.45],
                 [0.58, 0.22, 0.40], [-0.30, -0.42, 0.52], [0.34, -0.38, 0.48]];

  /* ---------- GL setup ---------- */
  function shader(type, src) {
    var sh = gl.createShader(type); gl.shaderSource(sh, src); gl.compileShader(sh);
    if (!gl.getShaderParameter(sh, gl.COMPILE_STATUS)) { console.warn(gl.getShaderInfoLog(sh)); }
    return sh;
  }
  function program(vs, fs) {
    var pr = gl.createProgram();
    gl.attachShader(pr, shader(gl.VERTEX_SHADER, vs));
    gl.attachShader(pr, shader(gl.FRAGMENT_SHADER, fs));
    gl.linkProgram(pr); return pr;
  }
  var pointProg = program(
    'attribute vec3 p;attribute vec3 c;attribute float s;' +
    'uniform mat4 proj;uniform mat4 mv;uniform float t;uniform float uScale;uniform float uAlpha;' +
    'varying vec3 vc;varying float va;' +
    'void main(){vec4 v=mv*vec4(p,1.0);gl_Position=proj*v;' +
    'float tw=0.88+0.24*sin(t*2.2+p.x*19.0+p.y*15.0+p.z*11.0);' +
    'gl_PointSize=s*tw*uScale/max(0.6,-v.z);vc=c;va=uAlpha;}',
    'precision mediump float;varying vec3 vc;varying float va;' +
    'void main(){float d=length(gl_PointCoord-vec2(0.5));' +
    'float a=smoothstep(0.5,0.44,d)*va;if(a<0.012)discard;' +
    'gl_FragColor=vec4(vc,a);}');
  var lineProg = program(
    'attribute vec3 p;attribute vec3 c;uniform mat4 proj;uniform mat4 mv;uniform float uAlpha;' +
    'varying vec3 vc;varying float va;' +
    'void main(){gl_Position=proj*mv*vec4(p,1.0);vc=c;va=uAlpha;}',
    'precision mediump float;varying vec3 vc;varying float va;' +
    'void main(){gl_FragColor=vec4(vc,va);}');
  function buffer(data, dynamic) {
    var buf = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, buf);
    gl.bufferData(gl.ARRAY_BUFFER, (data instanceof Float32Array) ? data : new Float32Array(data), dynamic ? gl.DYNAMIC_DRAW : gl.STATIC_DRAW);
    return buf;
  }
  function makePoints(pos, col, siz, dynamic) {
    return { p: buffer(pos, dynamic), c: buffer(col, dynamic), s: buffer(siz, dynamic), count: siz.length };
  }
  var starGeo = makePoints(sPos, sCol, sSiz);
  rings.forEach(function (r) { r.buf = makePoints(r.geo.pos, r.geo.col, r.geo.siz); });

  var STREAM_N = 150, streamPos = new Float32Array(STREAM_N * 3), streamCol = [], streamSiz = [], streams = [];
  for (var i = 0; i < STREAM_N; i++) {
    var ai = i % anchors.length;
    streams.push({ a: ai, t: rnd(), sp: rr(0.14, 0.34), out: rnd() < 0.35 });
    var ac = anchors[ai].c; streamCol.push(ac[0], ac[1], ac[2]); streamSiz.push(rr(2.6, 4.4));
  }
  var streamGeo = { p: buffer(streamPos, true), c: buffer(streamCol), s: buffer(streamSiz), count: STREAM_N };

  var boltPos = new Float32Array(anchors.length * 9 * 2 * 3), boltCol = [];
  anchors.forEach(function (a) { for (var k = 0; k < 18; k++) boltCol.push(a.c[0], a.c[1], a.c[2]); });
  var boltBufP = buffer(boltPos, true), boltBufC = buffer(boltCol);
  function regenBolts() {
    var o = 0;
    anchors.forEach(function (a, ai) {
      var from = a.p, to = targets[ai], prev = from;
      for (var seg = 1; seg <= 9; seg++) {
        var t = seg / 9;
        var pt = [mix(from[0], to[0], t), mix(from[1], to[1], t), mix(from[2], to[2], t)];
        if (seg < 9) { var j = 0.14 * Math.sin(t * Math.PI); pt[0] += rr(-j, j); pt[1] += rr(-j, j); pt[2] += rr(-j, j); }
        boltPos[o++] = prev[0]; boltPos[o++] = prev[1]; boltPos[o++] = prev[2];
        boltPos[o++] = pt[0]; boltPos[o++] = pt[1]; boltPos[o++] = pt[2];
        prev = pt;
      }
    });
    gl.bindBuffer(gl.ARRAY_BUFFER, boltBufP);
    gl.bufferSubData(gl.ARRAY_BUFFER, 0, boltPos);
  }
  regenBolts();

  /* ---------- matrices (column-major) ---------- */
  function ident() { return [1,0,0,0, 0,1,0,0, 0,0,1,0, 0,0,0,1]; }
  function mul(a, b) {
    var o = new Array(16);
    for (var c = 0; c < 4; c++) for (var r = 0; r < 4; r++) {
      o[c * 4 + r] = a[r] * b[c * 4] + a[4 + r] * b[c * 4 + 1] + a[8 + r] * b[c * 4 + 2] + a[12 + r] * b[c * 4 + 3];
    }
    return o;
  }
  function persp(fov, asp, near, far) {
    var f = 1 / Math.tan(fov / 2), o = new Array(16).fill(0);
    o[0] = f / asp; o[5] = f; o[10] = (far + near) / (near - far); o[11] = -1;
    o[14] = 2 * far * near / (near - far); return o;
  }
  function trans(x, y, z) { var o = ident(); o[12] = x; o[13] = y; o[14] = z; return o; }
  function scaleM(s) { var o = ident(); o[0] = s; o[5] = s; o[10] = s; return o; }
  function rotX(a) { var o = ident(), c = Math.cos(a), s = Math.sin(a); o[5] = c; o[6] = s; o[9] = -s; o[10] = c; return o; }
  function rotY(a) { var o = ident(), c = Math.cos(a), s = Math.sin(a); o[0] = c; o[2] = -s; o[8] = s; o[10] = c; return o; }
  function rotZ(a) { var o = ident(), c = Math.cos(a), s = Math.sin(a); o[0] = c; o[1] = s; o[4] = -s; o[5] = c; return o; }


  /* chips emitted from the face through the lightning */
  var CHIP_TEXTS = ['\uD83D\uDCC4 PDF uploaded','\u270F\uFE0F Edit text','\u2B07\uFE0F Download','\u2728 Smart Scan','\uD83D\uDD0D Search lines','\u2713 Saved','\uD83D\uDCC4 57 fields found','\u2728 Bold stays bold','\uD83D\uDD12 License key','\u2713 Original filename','\uD83D\uDDBC Image PDF scan','\u2728 Background untouched'];
  var chipLayer = document.createElement('div');
  chipLayer.style.cssText = 'position:absolute;inset:0;overflow:visible;pointer-events:none;z-index:4';
  stage.appendChild(chipLayer);
  var chipIdx = 0;
  function emitChip() {
    if (reduced || document.hidden) return;
    var login = document.getElementById('login');
    if (!login || login.classList.contains('hidden')) return;
    var el = document.createElement('div');
    el.textContent = CHIP_TEXTS[chipIdx++ % CHIP_TEXTS.length];
    var ang = -Math.PI / 2 + (Math.random() - 0.5) * 2.6, dist = 160 + Math.random() * 200;
    var dx = Math.cos(ang) * dist * 1.3, dy = Math.sin(ang) * dist;
    var hues = [320,190,265,45,140,25,215], hue = hues[Math.floor(Math.random() * hues.length)];
    el.style.cssText = 'position:absolute;left:50%;top:40%;transform:translate(-50%,-50%) scale(.7);' +
      'padding:6px 12px;border-radius:14px 14px 14px 4px;font-size:12.5px;font-weight:800;white-space:nowrap;' +
      'color:#eaf6ff;background:linear-gradient(145deg,rgba(24,36,64,.94),rgba(10,18,36,.94));' +
      'border:1px solid hsla(' + hue + ',95%,68%,.75);' +
      'box-shadow:0 10px 26px rgba(0,0,0,.45),0 0 16px hsla(' + hue + ',95%,62%,.45);opacity:0;' +
      'transition:transform 2.6s cubic-bezier(.16,.7,.3,1),opacity 2.6s ease';
    chipLayer.appendChild(el);
    requestAnimationFrame(function () { el.style.opacity = '1';
      el.style.transform = 'translate(calc(-50% + ' + dx.toFixed(0) + 'px),calc(-50% + ' + dy.toFixed(0) + 'px)) scale(1)'; });
    setTimeout(function () { el.style.opacity = '0'; }, 1750);
    setTimeout(function () { if (el.parentNode) el.parentNode.removeChild(el); }, 2750);
  }
  if (!reduced) setInterval(emitChip, 900);

  /* ---------- interaction ---------- */
  var yaw = 0.0, pitch = 0.02, zoom = 1, tYaw = yaw, tPitch = pitch;
  var drag = false, lx = 0, ly = 0, vYaw = 0, vPitch = 0, parX = 0, parY = 0;
  stage.style.cursor = 'grab';
  stage.addEventListener('pointerdown', function (e) {
    drag = true; lx = e.clientX; ly = e.clientY; vYaw = 0; vPitch = 0;
    stage.style.cursor = 'grabbing';
    try { stage.setPointerCapture(e.pointerId); } catch (_) {}
  });
  stage.addEventListener('pointermove', function (e) {
    var r = stage.getBoundingClientRect();
    if (drag) {
      vYaw = (e.clientX - lx) * 0.005; vPitch = (e.clientY - ly) * 0.004;
      tYaw += vYaw; tPitch = clamp(tPitch + vPitch, -0.85, 0.85);
      lx = e.clientX; ly = e.clientY;
    } else {
      /* face looks/follows toward cursor anywhere on screen */
      parX = (e.clientX / Math.max(1, window.innerWidth) - 0.5) * 1.1;
      parY = (e.clientY / Math.max(1, window.innerHeight) - 0.5) * 0.64;
    }
  });
  function endDrag() { drag = false; stage.style.cursor = 'grab'; }
  stage.addEventListener('pointerup', endDrag);
  stage.addEventListener('pointercancel', endDrag);
  window.addEventListener('pointermove', function (e) {
    if (drag) return;
    parX = (e.clientX / Math.max(1, window.innerWidth) - 0.5) * 1.1;
    parY = (e.clientY / Math.max(1, window.innerHeight) - 0.5) * 0.64;
  }, { passive: true });
  document.addEventListener('mouseleave', function () { parX = 0; parY = 0; });
  stage.addEventListener('wheel', function (e) {
    zoom = clamp(zoom - Math.sign(e.deltaY) * 0.07, 0.78, 1.38);
  }, { passive: true });
  stage.addEventListener('dblclick', function () { tYaw = 0.0; tPitch = 0.02; zoom = 1; vYaw = 0; vPitch = 0; });

  function resize() {
    var dpr = Math.min(window.devicePixelRatio || 1, 2);
    var w = canvas.clientWidth, h = canvas.clientHeight;
    if (!w || !h) return;
    if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) {
      canvas.width = Math.round(w * dpr); canvas.height = Math.round(h * dpr);
    }
    gl.viewport(0, 0, canvas.width, canvas.height);
  }

  function drawPoints(geo, proj, mv, t, alpha, additive, depthWrite) {
    gl.useProgram(pointProg);
    gl.uniformMatrix4fv(gl.getUniformLocation(pointProg, 'proj'), false, proj);
    gl.uniformMatrix4fv(gl.getUniformLocation(pointProg, 'mv'), false, mv);
    gl.uniform1f(gl.getUniformLocation(pointProg, 't'), t);
    gl.uniform1f(gl.getUniformLocation(pointProg, 'uScale'), canvas.height / 250);
    gl.uniform1f(gl.getUniformLocation(pointProg, 'uAlpha'), alpha);
    var lp = gl.getAttribLocation(pointProg, 'p'), lc = gl.getAttribLocation(pointProg, 'c'), ls = gl.getAttribLocation(pointProg, 's');
    gl.bindBuffer(gl.ARRAY_BUFFER, geo.p); gl.enableVertexAttribArray(lp); gl.vertexAttribPointer(lp, 3, gl.FLOAT, false, 0, 0);
    gl.bindBuffer(gl.ARRAY_BUFFER, geo.c); gl.enableVertexAttribArray(lc); gl.vertexAttribPointer(lc, 3, gl.FLOAT, false, 0, 0);
    gl.bindBuffer(gl.ARRAY_BUFFER, geo.s); gl.enableVertexAttribArray(ls); gl.vertexAttribPointer(ls, 1, gl.FLOAT, false, 0, 0);
    gl.blendFunc(gl.SRC_ALPHA, additive ? gl.ONE : gl.ONE_MINUS_SRC_ALPHA);
    gl.depthMask(depthWrite);
    gl.drawArrays(gl.POINTS, 0, geo.count);
    gl.disableVertexAttribArray(lp); gl.disableVertexAttribArray(lc); gl.disableVertexAttribArray(ls);
  }
  function drawLines(bufP, bufC, count, proj, mv, alpha) {
    gl.useProgram(lineProg);
    gl.uniformMatrix4fv(gl.getUniformLocation(lineProg, 'proj'), false, proj);
    gl.uniformMatrix4fv(gl.getUniformLocation(lineProg, 'mv'), false, mv);
    gl.uniform1f(gl.getUniformLocation(lineProg, 'uAlpha'), alpha);
    var lp = gl.getAttribLocation(lineProg, 'p'), lc = gl.getAttribLocation(lineProg, 'c');
    gl.bindBuffer(gl.ARRAY_BUFFER, bufP); gl.enableVertexAttribArray(lp); gl.vertexAttribPointer(lp, 3, gl.FLOAT, false, 0, 0);
    gl.bindBuffer(gl.ARRAY_BUFFER, bufC); gl.enableVertexAttribArray(lc); gl.vertexAttribPointer(lc, 3, gl.FLOAT, false, 0, 0);
    gl.blendFunc(gl.SRC_ALPHA, gl.ONE);
    gl.depthMask(false);
    gl.drawArrays(gl.LINES, 0, count);
    gl.disableVertexAttribArray(lp); gl.disableVertexAttribArray(lc);
  }

  var last = performance.now(), boltTimer = 0;
  function frame(now) {
    requestAnimationFrame(frame);
    var login = document.getElementById('login');
    if (!login || login.classList.contains('hidden') || !canvas.clientWidth) { last = now; return; }
    var dt = Math.min(0.05, (now - last) / 1000); last = now;
    var t = now / 1000;
    resize();
    if (!drag) {
      tYaw += vYaw; tPitch = clamp(tPitch + vPitch, -0.85, 0.85);
      vYaw *= 0.94; vPitch *= 0.94;
    }
    yaw += ((tYaw + parX) - yaw) * 0.09;
    pitch += ((tPitch + parY) - pitch) * 0.09;
    boltTimer += dt;
    if (boltTimer > 0.13 && !reduced) { boltTimer = 0; regenBolts(); }

    /* pulses + streams */
    for (var i = 0; pulseGeo && i < PULSE_N; i++) {
      var pu = pulses[i]; pu.t += dt * pu.sp; if (pu.t > 1) pu.t -= 1;
      var a = pu.pair[0], b = pu.pair[1];
      pulsePos[i * 3] = mix(a[0], b[0], pu.t);
      pulsePos[i * 3 + 1] = mix(a[1], b[1], pu.t);
      pulsePos[i * 3 + 2] = mix(a[2], b[2], pu.t);
    }
    if (pulseGeo) { gl.bindBuffer(gl.ARRAY_BUFFER, pulseGeo.p);
    gl.bufferSubData(gl.ARRAY_BUFFER, 0, pulsePos); }
    for (var i = 0; i < STREAM_N; i++) {
      var st = streams[i]; st.t += dt * st.sp; if (st.t > 1) st.t -= 1;
      var from = st.out ? targets[st.a] : anchors[st.a].p;
      var to = st.out ? anchors[st.a].p : targets[st.a];
      var e = st.t, arc = Math.sin(e * Math.PI) * 0.22;
      streamPos[i * 3] = mix(from[0], to[0], e);
      streamPos[i * 3 + 1] = mix(from[1], to[1], e) + arc;
      streamPos[i * 3 + 2] = mix(from[2], to[2], e);
    }
    gl.bindBuffer(gl.ARRAY_BUFFER, streamGeo.p);
    gl.bufferSubData(gl.ARRAY_BUFFER, 0, streamPos);

    var asp = canvas.width / Math.max(1, canvas.height);
    var proj = persp(0.72, asp, 0.1, 30);
    var bob = reduced ? 0 : Math.sin(t * 0.9) * 0.045;
    var base = mul(trans(0, bob - 0.02, -4.15), mul(scaleM(zoom), mul(rotX(pitch), rotY(yaw))));
    var world = mul(trans(0, bob - 0.02, -4.15), scaleM(zoom));

    gl.clearColor(0, 0, 0, 0);
    gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    gl.enable(gl.BLEND); gl.enable(gl.DEPTH_TEST);

    drawPoints(starGeo, proj, mul(world, rotY(t * 0.02)), t, 0.55, true, false);
    rings.forEach(function (r) {
      var mv = mul(base, mul(rotX(r.tiltX), mul(rotZ(r.tiltZ), rotY(reduced ? 0.6 : t * r.speed))));
      drawPoints(r.buf, proj, mv, t, 0.85, true, false);
    });
    drawLines(boltBufP, boltBufC, anchors.length * 18, proj, world, 0.55 + 0.35 * Math.abs(Math.sin(t * 7)));
    drawPoints(streamGeo, proj, world, t, 0.95, true, false);
    if (lineBufP) drawLines(lineBufP, lineBufC, lineCount, proj, base, 0.34);
    if (brainGeo) { drawPoints(brainGeo, proj, base, t, 1.0, false, true); }
    if (nodeGeo) drawPoints(nodeGeo, proj, base, t, 0.95, true, false);
    if (pulseGeo) drawPoints(pulseGeo, proj, base, t, 1.0, true, false);
    gl.depthMask(true);
  }
  requestAnimationFrame(frame);
  canvas.dataset.facePoints = 'loading';
})();

</script></body></html>"""

try:
    VERSION = json.loads((ROOT / "version.json").read_text(encoding="utf-8"))["version"]
except Exception:
    VERSION = "1.0.0"
_cooldown = {}

try:
    import pymupdf as fitz
except ImportError:
    import fitz  # old name

# ---------- Gemini key slots (10) — PROTI LICENSE-er alada key ----------
# Website-e protiti license-er nijer 10 slot (.gemini-keys.json, license-hash
# diye alada). Ek license-er key onno license kokhono pabe na/dekhbe na.
# Desktop (nijer computer) mode-e ager moto local .env.
_GEMINI_KEYS_FILE = ROOT / ".gemini-keys.json"

def _gemini_store_load():
    try:
        d = json.loads(_GEMINI_KEYS_FILE.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}

def _gemini_store_save(d):
    _GEMINI_KEYS_FILE.write_text(json.dumps(d), encoding="utf-8")
    try: os.chmod(_GEMINI_KEYS_FILE, 0o600)
    except Exception: pass

_LEGACY_OWNER_FILE = ROOT / ".legacy-owner"  # malik-er license hash (key na)

def legacy_owner():
    try: return _LEGACY_OWNER_FILE.read_text(encoding="utf-8").strip()
    except Exception: return ""

def load_legacy_keys():
    """Ager global .env key (license gate-er ager). Sudhu malik-er license
    (.legacy-owner-e bandha) claim korte parbe; onno license pabe na.
    Admin password lagbe na — license login-i porichoy."""
    return _load_env_keys()

def legacy_available_for(lic):
    return bool(WEB_MODE and lic and legacy_owner() and lic == legacy_owner()
                and any(load_legacy_keys()))

def load_keys(lic=None):
    if WEB_MODE:
        if not lic:
            return [""] * 10
        saved = _gemini_store_load().get(lic, [])
        return [(saved[i] if i < len(saved) else "") for i in range(10)]
    return _load_env_keys()

def _load_env_keys():
    keys = [""] * 10
    try:
        shared = json.loads((ROOT / ".shared-api-keys.json").read_text(encoding="utf-8"))
        if isinstance(shared, list):
            for i, k in enumerate(shared[:5]):
                if isinstance(k, str) and k.strip():
                    keys[i] = k.strip()
    except Exception:
        pass
    if ENV_FILE.exists():
        for line in ENV_FILE.read_text(encoding="utf-8", errors="ignore").splitlines():
            m = re.match(r"\s*GEMINI_KEY_(\d+)\s*=\s*(.+?)\s*$", line)
            if m and 1 <= int(m.group(1)) <= 10:
                keys[int(m.group(1)) - 1] = keys[int(m.group(1)) - 1] or m.group(2).strip().strip('"').strip("'")
    return keys

def save_keys(keys, lic=None):
    if WEB_MODE:
        if not lic:
            raise RuntimeError("license nai")
        d = _gemini_store_load()
        d[lic] = [(keys[i].strip() if i < len(keys) else "") for i in range(10)]
        _gemini_store_save(d)
        return
    keep = []
    if ENV_FILE.exists():
        keep = [l for l in ENV_FILE.read_text(encoding="utf-8", errors="ignore").splitlines()
                if l.strip() and not re.match(r"\s*GEMINI_KEY_\d+\s*=", l)
                and "API Keys" not in l]
    lines = ["# SB PDF Text Editor - API Keys (local only, share korben na)"] + keep
    for i, k in enumerate(keys[:10], 1):
        if k.strip():
            lines.append(f"GEMINI_KEY_{i}={k.strip()}")
    ENV_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")
    try: os.chmod(ENV_FILE, 0o600)
    except Exception: pass

def merge_keys(old, new):
    """Khali ghor = ager key thakbe; '__CLEAR__' = oi slot muche felo;
    notun key likhle setai bosbe. (Extension-e save kora key ghore
    dekhano hoy na bole khali ghor diye muche fela jabe na.)"""
    out = []
    for i in range(10):
        v = new[i].strip() if i < len(new) and isinstance(new[i], str) else ""
        if v == "__CLEAR__":
            out.append("")
        elif v:
            out.append(v)
        else:
            out.append(old[i] if i < len(old) else "")
    return out

def clear_legacy_keys():
    try: _LEGACY_OWNER_FILE.unlink()
    except Exception: pass
    if ENV_FILE.exists():
        keep = [l for l in ENV_FILE.read_text(encoding="utf-8", errors="ignore").splitlines()
                if l.strip() and not re.match(r"\s*GEMINI_KEY_\d+\s*=", l)
                and "API Keys" not in l]
        ENV_FILE.write_text(("\n".join(keep) + "\n") if keep else "", encoding="utf-8")
        try: os.chmod(ENV_FILE, 0o600)
        except Exception: pass


# ---------- Gemini connection status (v1.4.8) ----------
# User-ke porishkar dekhano hobe: key bosano ache kina, test hoyeche kina,
# kon SLOT connect hoyeche, na hole Google-er asol karon Banglay.
# Key-er kono ongsho (prefix/suffix-o na) kokhono UI/log/status-e jabe na.
_GEMINI_STATUS_FILE = ROOT / ".gemini-status.json"

def _bn_digits(n):
    return str(n)

class GeminiError(RuntimeError):
    def __init__(self, message_bn, slot=None, http=None, code=""):
        super().__init__(message_bn)
        self.message_bn = message_bn
        self.slot = slot
        self.http = http
        self.code = code or ""

def _sanitize_gemini_detail(text):
    """Google error detail theke key-jatiyo jekono string muche fela."""
    t = str(text or "")
    t = re.sub(r"(?i)(api[_-]?key|key|token|authorization)\s*[:=]\s*\S+", r"\1=[lukano]", t)
    t = re.sub(r"\b(?:AIza|AQ\.)[A-Za-z0-9_\-\.]{8,}\b", "[lukano-key]", t)
    t = re.sub(r"\b[A-Za-z0-9_\-]{32,}\b", "[lukano]", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t[:180]

def _gemini_error_bn(http, code, detail):
    code_u = (code or "").upper()
    d = (detail or "").lower()
    if "API_KEY_INVALID" in code_u or "api key not valid" in d or "invalid api key" in d:
        return "The API service rejected this key (invalid, expired or deleted). Create a new API Key and paste it in this slot."
    if http == 401 or "UNAUTHENTICATED" in code_u:
        return "Key authentication failed. Copy the exact API Key again, with no spaces."
    if http == 403 or "PERMISSION_DENIED" in code_u or "denied access" in d:
        return "The API service denied this key/project (AI API off, project restricted, or billing/region block). Check the key project, or create a key in a new project."
    if http == 429 or "RESOURCE_EXHAUSTED" in code_u or "quota" in d:
        return "Quota/rate limit reached for this key. Test again later, or add another key in another slot."
    if http == 404 or "NOT_FOUND" in code_u or "not found" in d:
        return "AI model not available for this key. Check model access for this key."
    if http == 400 or "INVALID_ARGUMENT" in code_u:
        return "The API service rejected the request (HTTP 400). Test the key first with Key Test."
    if http and http >= 500:
        return "Temporary API server problem. Try again later."
    return "Could not reach the API service. Check internet and key, then test again."

def _parse_gemini_http_error(e, slot):
    """HTTPError body theke Google-er status/message ber kore Bangla karon banano.
    Ager version body fele dito, tai sudhu 'HTTP 400' dekhato."""
    body = ""
    try:
        body = e.read().decode("utf-8", "ignore")[:4000]
    except Exception:
        pass
    code, detail = "", ""
    try:
        err = (json.loads(body) or {}).get("error") or {}
        code = str(err.get("status") or "")
        detail = str(err.get("message") or "")
        for det in err.get("details") or []:
            if isinstance(det, dict) and det.get("reason"):
                code = code or str(det.get("reason"))
                if "API_KEY" in str(det.get("reason")).upper():
                    code = str(det.get("reason"))
    except Exception:
        detail = body
    detail = _sanitize_gemini_detail(detail)
    bn = _gemini_error_bn(e.code, code, detail)
    label = f"Slot {slot}" if slot else "API Key"
    msg = f"❌ {label} not connected — {bn}"
    tech = " · ".join(x for x in [f"HTTP {e.code}", code, detail] if x)
    if tech:
        msg += f" ({tech})"
    return GeminiError(msg, slot=slot, http=e.code, code=code)

def _keys_fingerprint(keys):
    return hashlib.sha256("|".join(keys or []).encode()).hexdigest()[:24]

def _gemini_status_load():
    try:
        d = json.loads(_GEMINI_STATUS_FILE.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}

def _gemini_status_save(d):
    try:
        _GEMINI_STATUS_FILE.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        os.chmod(_GEMINI_STATUS_FILE, 0o600)
    except Exception:
        pass

def _status_lic(lic):
    return lic or ("" if WEB_MODE else "desktop")

def record_gemini_status(lic, keys, state, slot=None, error_bn="", code="", http=None):
    lic = _status_lic(lic)
    if not lic:
        return
    d = _gemini_status_load()
    d[lic] = {"state": state, "slot": slot, "checked_at": int(time.time()),
              "error_bn": _sanitize_gemini_detail(error_bn) if state == "failed" else "",
              "code": code or "", "http": http,
              "fingerprint": _keys_fingerprint(keys)}
    _gemini_status_save(d)

def gemini_status(lic, keys=None):
    """UI-er jonno nirapod status: slot number + Bangla barta, key kokhono na."""
    if keys is None:
        keys = load_keys(lic or None)
    keys = [(keys[i] if i < len(keys) else "") for i in range(10)]
    slots_saved = [bool(k.strip()) for k in keys]
    saved_slots = [i + 1 for i, ok in enumerate(slots_saved) if ok]
    base = {"slots_saved": slots_saved, "saved_slots": saved_slots,
            "saved_count": len(saved_slots), "slot": None,
            "checked_at": None, "code": "", "http": None}
    if not saved_slots:
        return {**base, "state": "no_key",
                "message_bn": "API Key: No key"}
    rec = _gemini_status_load().get(_status_lic(lic)) or {}
    # Key bodle gele ager test-er fol ar cholbe na — notun kore test korte hobe.
    if rec.get("fingerprint") != _keys_fingerprint(keys) or rec.get("state") not in ("connected", "failed"):
        return {**base, "state": "untested",
"message_bn": "API Key: Not tested"}
    slot = rec.get("slot")
    checked = rec.get("checked_at")
    when = ""
    if checked:
        try:
            when = time.strftime("%d-%m-%Y %H:%M", time.localtime(checked))
        except Exception:
            when = ""
    if rec.get("state") == "connected":
        return {**base, "state": "connected", "slot": slot,
                "checked_at": checked,
"message_bn": f"API Key: Slot {slot} ✓"}
    err = rec.get("error_bn") or "Not connected."
    return {**base, "state": "failed", "slot": slot, "checked_at": checked,
            "code": rec.get("code", ""), "http": rec.get("http"),
"error_bn": err, "message_bn": "API Key: Not connected"}

def _single_gemini_request(key, slot, prompt, image_png=None, grounded=False):
    """Ekta slot-e ekta-i deliberate call. Slot number kokhono harabe na."""
    parts = [{"text": prompt}]
    if image_png:
        parts.append({"inline_data": {"mime_type": "image/png",
                                      "data": base64.b64encode(image_png).decode()}})
    attempts = [True, False] if grounded else [False]
    last_err = None
    for model in dict.fromkeys(GEMINI_MODELS):
     url = (f"https://generativelanguage.googleapis.com/v1beta/models/"
           f"{model}:generateContent")
     for use_grounding in attempts:
         payload = {"contents": [{"parts": parts}]}
         if use_grounding:
             payload["tools"] = [{"google_search": {}}]
         req = urllib.request.Request(
             url, data=json.dumps(payload).encode(), method="POST",
             headers={"Content-Type": "application/json", "x-goog-api-key": key})
         try:
             with urllib.request.urlopen(req, timeout=120) as r:
                 data = json.loads(r.read())
             cand = data["candidates"][0]
             text = "".join(p.get("text", "") for p in
                            cand.get("content", {}).get("parts", []))
             meta = cand.get("groundingMetadata") or {}
             sources = []
             for ch in meta.get("groundingChunks") or []:
                 w = (ch or {}).get("web") or {}
                 if w.get("uri"):
                     sources.append({"title": str(w.get("title", ""))[:120],
                                     "uri": str(w["uri"])[:300]})
             result = {"text": text, "grounded": bool(use_grounding and meta),
                       "sources": sources[:5], "slot": slot}
             return result if grounded else text
         except urllib.error.HTTPError as e:
             last_err = _parse_gemini_http_error(e, slot)
             if use_grounding and e.code == 400:
                 continue  # grounding na cholle eki slot-e sadharon call
             if e.code == 404:
                 break
             raise last_err
         except GeminiError:
             raise
         except Exception as e:
             detail = _sanitize_gemini_detail(str(e))
             raise GeminiError(
                 f"❌ Slot {slot} not connected — network/server unreachable."
                 + (f" ({detail})" if detail else ""),
                 slot=slot, code="NETWORK")
    raise last_err or GeminiError("Gemini not connected.", slot=slot)

def gemini_call(prompt, image_png=None, keys=None, lic="", grounded=False):
    """Auto-switch slot onujayi: 429/403 hole 1 ghonta cooldown + porer slot,
    onno error-e 5 min. Kon slot kaj korlo status-e lekha thake."""
    if keys is None:
        keys = load_keys(lic or None)
    keys = [(keys[i] if i < len(keys) else "") for i in range(10)]
    saved = [(i + 1, k) for i, k in enumerate(keys) if k and k.strip()]
    if not saved:
        raise GeminiError("⚪ No API Key. Add your API Key in Settings, then press Key Test.",
                          code="NO_KEY")
    lic_key = _status_lic(lic)
    last_err, skipped, failed_slots = None, [], []
    for slot, key in saved:
        if _cooldown.get((lic_key, slot), 0) > time.time():
            skipped.append(slot)
            continue
        try:
            result = _single_gemini_request(key, slot, prompt, image_png, grounded)
            _cooldown.pop((lic_key, slot), None)
            record_gemini_status(lic, keys, "connected", slot=slot)
            return result
        except GeminiError as e:
            last_err = e; failed_slots.append(slot)
            _cooldown[(lic_key, slot)] = time.time() + (
                3600 if e.http in (429, 403) else 300)
            continue
    if last_err is None and skipped:
        # Ager bug: ekhane 'Gemini call fail (None)' asto.
        wait = max(1, int((min(_cooldown.get((lic_key, s), 0) for s in skipped)
                           - time.time() + 59) // 60))
        last_err = GeminiError(
            "⏳ API Key on cooldown (slot " +
            ", ".join(str(s) for s in skipped) +
            f"). Press Key Test in about {wait} min, "
            "or add a new key in another slot.", slot=skipped[0], code="COOLDOWN")
    if len(failed_slots) > 1:
        last_err.message_bn += (" (all tried slots failed: " +
                                ", ".join(str(x) for x in failed_slots) + ")")
        last_err.args = (last_err.message_bn,)
    record_gemini_status(lic, keys, "failed", slot=last_err.slot,
                         error_bn=last_err.message_bn, code=last_err.code,
                         http=last_err.http)
    raise last_err

def test_gemini_keys(lic):
    """Slot 1 theke porpor test, prothom success-ei thambe.
    Prottek slot-e ekta kore call — burst test na. Fol status-e save thake."""
    keys = load_keys(lic or None)
    keys = [(keys[i] if i < len(keys) else "") for i in range(10)]
    saved = [(i + 1, k) for i, k in enumerate(keys) if k and k.strip()]
    if not saved:
        record_gemini_status(lic, keys, "failed", error_bn="No API Key.",
                             code="NO_KEY")
        st = gemini_status(lic, keys)
        return {**st, "ok": False, "tested_slots": [], "failures": []}
    lic_key = _status_lic(lic)
    failures, tested = [], []
    for slot, key in saved:
        tested.append(slot)
        try:
            _single_gemini_request(key, slot, "Reply with exactly: OK")
            _cooldown.pop((lic_key, slot), None)
            record_gemini_status(lic, keys, "connected", slot=slot)
            st = gemini_status(lic, keys)
            return {**st, "ok": True, "tested_slots": tested,
                    "failures": failures}
        except GeminiError as e:
            _cooldown[(lic_key, slot)] = time.time() + (
                3600 if e.http in (429, 403) else 300)
            failures.append({"slot": slot, "http": e.http, "code": e.code,
                             "error_bn": e.message_bn})
    last = failures[-1]
    record_gemini_status(lic, keys, "failed", slot=last["slot"],
                         error_bn=last["error_bn"], code=last["code"],
                         http=last["http"])
    st = gemini_status(lic, keys)
    return {**st, "ok": False, "tested_slots": tested, "failures": failures}


# ---------- Gemini smart mapping: Autofill/Manual-er jonno ----------
# Extension PDF theke ber kora profile + form-er khali ghorer label/name/type
# pathay; Gemini (ei license-er nijer key, 10 slot auto-switch) strict JSON
# mapping ferot dey. Password/OTP/card/bank/NID/passport ghor ekhane
# ashei na, elo-o baad. Website-er kono content/data neya hoy na.
AUTOFILL_PROFILE_KEYS = [
    "fullName", "firstName", "lastName", "email", "phone", "website",
    "address", "city", "state", "zip", "country", "company", "jobTitle",
    "nationality", "dob", "gender", "education", "summary",
    "facebook", "twitter", "linkedin", "github", "youtube", "instagram",
    "tiktok",
    "businessName", "businessAddress", "businessCity", "businessState",
    "businessZip", "businessCountry", "businessPhone", "businessEmail",
    "businessWebsite", "businessRegNo", "businessType",
    "businessEstablished", "address2", "businessAddress2", "taxId",
]
# Multilingual rule (v1.5.7): document/form jekono bhasha/script-e hote
# pare (Chinese, Hindi, Arabic, Bengali, ...). Gemini label/value pore
# English profile key-te map korbe; value document-er motoi thakbe,
# sudhu form-er dorkare desh/shohor/state-er English naam hobe.
MULTILINGUAL_RULE = (
    "MULTILINGUAL: the document and the form may be in ANY language or "
    "script in the world (Chinese, Hindi, Arabic, Bengali, Spanish, "
    "Russian, ...). Read labels and values in their original language, "
    "understand what each one means, and map it to the English profile "
    "keys above. Keep values exactly as written in the document "
    "(original script) for names, legal/business names, addresses, "
    "ids, phone, email and links. Only where a form needs a standard "
    "English option, give the English name for country, city, "
    "state/region, nationality, gender and business category "
    "(e.g. a Chinese/Hindi country or city name becomes its English "
    "name). Never invent a value that is not in the document/profile; "
    "if a field is absent, leave it out. "
)
# v1.5.8 sanity validation: fragment values from a wrapped/split PDF
# line (country "s", postcode "7", street "e Park,", a date as the
# established year, the city as education) are rejected, and country
# is cross-checked against state/ZIP/phone/LLC. No default country:
# uncertain stays empty for the user to edit.
US_STATE_ABBR = set(("AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY "
                     "LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH "
                     "OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY").split())
def clean_profile_value(key, value, profile=None):
    v = re.sub(r"\s+", " ", str(value or "")).strip()
    if not v:
        return ""
    if key in ("address", "address2", "businessAddress", "businessAddress2",
               "city", "businessCity", "state", "businessState",
               "country", "businessCountry"):
        v = v.rstrip(",;").strip()
    if key in ("country", "businessCountry"):
        if re.fullmatch(r"(?i)usa|u\.s\.a\.?|u\.s\.|united states of america", v):
            return "United States"
        if len(v) < 3 or not re.fullmatch(r"[^\W\d_][\w .'-]*", v, re.UNICODE):
            return ""
        return v
    if key in ("zip", "businessZip"):
        return "" if len(v) < 3 or re.fullmatch(r"\d{1,2}", v) else v
    if key in ("address", "businessAddress"):
        if len(v) < 8 or re.fullmatch(r"[a-z]\s+\S+", v):
            return ""
        return v
    if key in ("address2", "businessAddress2"):
        return "" if len(v) < 3 or re.fullmatch(r"[a-z]\s+\S+", v) else v
    if key == "businessEstablished":
        m = re.search(r"\b(?:19|20)\d\d\b", v)
        return m.group(0) if m else ""
    if key == "education":
        city = str((profile or {}).get("businessCity") or
                   (profile or {}).get("city") or "").strip().lower()
        if city and v.lower() == city:
            return ""
        if re.fullmatch(r"[A-Z][a-z]+ Park", v):
            return ""
        if re.search(r"\b(avenue|street|road|boulevard|drive|lane)\b", v, re.I) and "," in v:
            return ""
        return v
    if key in ("city", "businessCity") and len(v) < 2:
        return ""
    return v

def sanitize_profile(profile):
    p = {}
    for k, v in (profile or {}).items():
        if isinstance(v, str):
            c = clean_profile_value(k, v, profile)
            if c:
                p[k] = c
    st = str(p.get("businessState") or p.get("state") or "").strip().upper()
    phone = re.sub(r"[\s\-()]", "", str(p.get("businessPhone") or p.get("phone") or ""))
    zipv = str(p.get("businessZip") or p.get("zip") or "").strip()
    biz = str(p.get("businessName") or p.get("company") or "")
    signals = sum([st in US_STATE_ABBR, bool(re.fullmatch(r"\+1\d{10}", phone)),
                   bool(re.fullmatch(r"\d{5}(-\d{4})?", zipv)),
                   bool(re.search(r"\bLLC\b", biz, re.I))])
    if signals >= 2:
        p["country"] = p["businessCountry"] = "United States"
        if p.get("nationality") == "Bangladeshi":
            p.pop("nationality", None)
    for b, a in (("businessCountry", "country"), ("businessZip", "zip"),
                 ("businessAddress", "address"), ("businessCity", "city"),
                 ("businessState", "state")):
        if not p.get(b) and p.get(a):
            p[b] = p[a]
        if not p.get(a) and p.get(b):
            p[a] = p[b]
    return p

_ADDRESS_CACHE = {}
def verify_address_grounded(profile, lic=""):
    """Smart Scan reads the document address, then Google Search grounding
    gets the full details of that address (where it is, what goes in
    which field). Returns (profile, note). Postcode is only taken
    when grounding actually ran and confidence is high; uncertain
    fields stay for the user to edit. Graceful fallback: any failure
    returns the sanitized profile unchanged with an English note."""
    p = sanitize_profile(profile)
    addr_bits = [p.get("businessName") or p.get("company") or "",
                 p.get("businessAddress") or p.get("address") or "",
                 p.get("businessCity") or p.get("city") or "",
                 p.get("businessState") or p.get("state") or "",
                 p.get("businessZip") or p.get("zip") or "",
                 p.get("businessCountry") or p.get("country") or ""]
    query = ", ".join(b for b in addr_bits if b)
    if len(query) < 8:
        return p, ""
    cache_key = (lic, query.lower())
    if cache_key in _ADDRESS_CACHE:
        cached, note = _ADDRESS_CACHE[cache_key]
        merged = dict(p); merged.update(cached)
        return sanitize_profile(merged), note
    prompt = (
        "Use Google Search to verify this business address from a "
        "document and find its full details: where it is and what "
        "belongs in each field. Reply with STRICT JSON only, exactly: "
        '{"businessAddress":"<full street address>","businessCity":"",'
        '"businessState":"<state/region>","businessZip":"<postcode>",'
        '"businessCountry":"<country>","confidence":"high|medium|low",'
        '"source_note":"<short English note>"}\n'
        "Rules: complete or correct city/state/country from the search "
        "results. Give businessZip ONLY if the search results clearly "
        "confirm that exact postcode for this address; otherwise leave "
        "it empty — never guess a postcode. Keep the street address "
        "complete (full line, never a fragment). If the address cannot "
        "be verified, confidence low and fields empty.\n"
        "ADDRESS FROM DOCUMENT: " + query)
    try:
        res = gemini_call(prompt, keys=load_keys(lic or None), lic=lic,
                          grounded=True)
    except Exception:
        return p, ("Address check: Google verification was unavailable, "
                   "so the document address was used as scanned — please "
                   "check city/state/postcode/country before submitting.")
    text = res.get("text", "") if isinstance(res, dict) else str(res)
    grounded = bool(res.get("grounded")) if isinstance(res, dict) else False
    sources = res.get("sources", []) if isinstance(res, dict) else []
    m = re.search(r"\{.*\}", re.sub(r"^```(?:json)?\s*|\s*```$", "",
                                     text.strip(), flags=re.I), re.S)
    try:
        data = json.loads(m.group(0)) if m else {}
    except Exception:
        data = {}
    if not isinstance(data, dict) or not data:
        return p, ("Address check: Google verification gave no clear "
                   "result, so the document address was used as scanned "
                   "— please check it before submitting.")
    conf = str(data.get("confidence", "")).strip().lower()
    updates = {}
    for k in ("businessCity", "businessState", "businessCountry"):
        c = clean_profile_value(k, data.get(k, ""), p)
        if c and conf in ("high", "medium"):
            updates[k] = c
    street = clean_profile_value("businessAddress",
                                 data.get("businessAddress", ""), p)
    if street and conf in ("high", "medium") and (
            not p.get("businessAddress") or
            len(street) > len(p.get("businessAddress", ""))):
        updates["businessAddress"] = street
    zipv = clean_profile_value("businessZip", data.get("businessZip", ""), p)
    if zipv and grounded and sources and conf == "high":
        updates["businessZip"] = zipv
    merged = dict(p); merged.update(updates)
    merged = sanitize_profile(merged)
    src = ""
    if sources:
        src = " Source: " + "; ".join(
            (x.get("title") or x.get("uri", "")) for x in sources[:2])
    if updates:
        note = ("🌐 Address verified with Google" +
                ("" if grounded else " (search grounding unavailable on "
                 "this key/model, AI knowledge used)") +
                ": " + ", ".join(sorted(updates)) +
                " completed/corrected." + src +
                " Check everything before submitting.")
    else:
        note = ("Address check: Google could not confirm extra details, "
                "so nothing was guessed — the document address is used "
                "as scanned; edit any field that looks wrong." + src)
    _ADDRESS_CACHE[cache_key] = (updates, note)
    return merged, note

_AUTOFILL_BLOCKED_RE = re.compile(
    r"password|passwd|passcode|\botp\b|one[ -]?time|verification code|"
    r"security code|\bcvv\b|\bcvc\b|card number|credit card|debit card|"
    r"expiry|bank|account number|\bnid\b|national id|passport|\bssn\b|"
    r"social security|\bpin\b|secret|token|captcha", re.I)
# Ei key-gulor value profile thekei ashte hobe (Gemini baniye dite parbe na)
_AUTOFILL_EXACT_KEYS = {"email", "phone", "website", "facebook", "twitter",
                        "linkedin", "github", "youtube", "instagram", "tiktok",
                        "dob", "zip", "businessEmail", "businessPhone",
                        "businessWebsite", "businessZip", "businessRegNo",
                        "businessEstablished", "businessName", "taxId"}

def sanitize_autofill_input(profile, fields):
    clean_profile = {}
    if isinstance(profile, dict):
        raw = {}
        for k in AUTOFILL_PROFILE_KEYS:
            v = profile.get(k)
            if isinstance(v, str) and v.strip():
                raw[k] = v.strip()[:2000]
        clean_profile = sanitize_profile(raw)
    clean_fields, seen = [], set()
    if isinstance(fields, list):
        for f in fields[:120]:
            if not isinstance(f, dict):
                continue
            fid = str(f.get("id", "")).strip()[:40]
            if not fid or fid in seen:
                continue
            label = str(f.get("label", "")).strip()[:120]
            name = str(f.get("name", "")).strip()[:80]
            ftype = str(f.get("type", "")).strip().lower()[:30]
            placeholder = str(f.get("placeholder", "")).strip()[:120]
            if ftype == "password" or _AUTOFILL_BLOCKED_RE.search(
                    " ".join([label, name, ftype, placeholder])):
                continue  # sensitive ghor Gemini-r kacheo jabe na
            seen.add(fid)
            clean_fields.append({"id": fid, "label": label, "name": name,
                                 "type": ftype, "placeholder": placeholder})
    return clean_profile, clean_fields

def parse_gemini_mapping(text, profile, fields):
    """Gemini-r uttor theke sudhu boidho mapping rakha: field id obosshoi
    scan kora talikay, key obosshoi allowed talikay. Baki sob baad."""
    raw = str(text or "").strip()
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.I)
    m = re.search(r"\{.*\}", raw, re.S)
    if not m:
        return []
    try:
        data = json.loads(m.group(0))
    except Exception:
        return []
    items = data.get("mapping") if isinstance(data, dict) else None
    if isinstance(items, dict):
        items = [{"field": k, "key": v} for k, v in items.items()]
    if not isinstance(items, list):
        return []
    field_ids = {f["id"] for f in fields}
    out, used = [], set()
    for it in items:
        if not isinstance(it, dict):
            continue
        fid = str(it.get("field", "")).strip()
        key = str(it.get("key", "")).strip()
        if fid not in field_ids or fid in used or key not in AUTOFILL_PROFILE_KEYS:
            continue
        value = str(it.get("value", "") or "").strip()[:2000]
        if key in _AUTOFILL_EXACT_KEYS and profile.get(key):
            value = profile[key]  # jogajoger tothyo profile thekei, banano noy
        elif not value:
            value = profile.get(key, "")
        value = clean_profile_value(key, value, profile)
        if not value:
            value = clean_profile_value(key, profile.get(key, ""), profile)
        if not value:
            continue
        used.add(fid)
        out.append({"field": fid, "key": key, "value": value})
    return out

def gemini_autofill_map(profile, fields, lic=""):
    prompt = (
        "You match a person's profile data (extracted from their own PDF) to "
        "empty web form fields. Reply with STRICT JSON only, no markdown, "
        'exactly: {"mapping":[{"field":"<field id>","key":"<profile key>",'
        '"value":"<value to fill>"}]}\n'
        "Rules: use only field ids from the FIELDS list; use only these "
        "profile keys: " + ", ".join(AUTOFILL_PROFILE_KEYS) + ". "
        + MULTILINGUAL_RULE +
        "Match by label/name/type/placeholder meaning. "
        "You may derive values the profile supports (split full name into "
        "first/last, city/zip/country from address, a short summary from "
        "the profile). Business form fields (legal name of business, "
        "street address, town/city, country/region/state, postcode, "
        "business phone/website) map to the business* keys; if a business "
        "key is missing, the matching company/personal key may be used. "
        "Meta Business Manager create form: 'Business account name' and "
        "'Legal business name' -> businessName, 'Your name' -> fullName, "
        "'Business email' -> businessEmail, 'Country' -> businessCountry, "
        "'Street address' -> businessAddress, 'City'/'Town' -> "
        "businessCity, 'State/Province/Region' -> businessState (only if "
        "the profile supports it), 'ZIP/Postal code' -> businessZip, "
        "'Business phone number' -> businessPhone, 'Website' -> "
        "businessWebsite, 'Business category'/'Category' -> businessType, "
        "'Address 2'/'Address line 2' -> businessAddress2, 'Tax ID'/TIN/"
        "VAT/EIN -> taxId (only if the profile has it, never invent). "
        "Fields may already contain old values — mapping still applies, "
        "the extension overwrites them with the document data. "
        "Return COMPLETE values only, never a fragment of a wrapped line "
        "(no 1-letter country, no single-digit postcode, no street "
        "fragment ending in a comma, no full date as established year: "
        "year only, never a city name as education). Cross-check "
        "country/state/postcode/phone consistency (MD + 5-digit ZIP + "
        "+1 phone + LLC means United States, never Bangladesh); if "
        "country is uncertain leave it out for the user to edit. "
        "Never invent email, phone, links, dates or ids. "
        "Skip fields you are not confident about. Skip password/OTP/payment "
        "fields entirely.\n"
        "PROFILE: " + json.dumps(profile, ensure_ascii=False) + "\n"
        "FIELDS: " + json.dumps(fields, ensure_ascii=False))
    txt = gemini_call(prompt, keys=load_keys(lic or None), lic=lic)
    return parse_gemini_mapping(txt, profile, fields)


# ---------- Gemini smart classify: scan kora line-er label ----------
# Extension scan kora line-gulor text pathay; Gemini (ei license-er nijer
# key, 10 slot auto-switch) protiti line ki dhoroner tothyo (naam/phone/
# thikana/postcode...) strict JSON-e ferot dey. Shudhu line text jay,
# website-er kono content noy. Heuristic label extension-ei thake —
# Gemini na holeo label dekhabe.
LABEL_KEYS = AUTOFILL_PROFILE_KEYS + ["general"]

def sanitize_classify_input(lines):
    """Whole-document context: every scanned line in document order with
    page/line position, so Gemini reads the full document/history first
    instead of guessing from isolated fragments. Safe limits: 400 lines,
    500 chars/line, ~70000 chars total."""
    clean, seen, total = [], set(), 0
    if isinstance(lines, list):
        for ln in lines[:400]:
            if not isinstance(ln, dict):
                continue
            lid = str(ln.get("id", "")).strip()[:40]
            text = str(ln.get("text", "")).strip()[:500]
            if not lid or lid in seen or not text:
                continue
            if total + len(text) > 70000:
                break
            total += len(text)
            seen.add(lid)
            try:
                size = float(ln.get("size") or 0)
            except Exception:
                size = 0
            def _int(v):
                try: return int(v)
                except Exception: return 0
            clean.append({"id": lid, "text": text,
                          "page": _int(ln.get("page")),
                          "line": _int(ln.get("line")),
                          "bold": bool(ln.get("bold")), "size": size})
    return clean

def parse_gemini_labels(text, lines):
    """Gemini-r uttor theke sudhu boidho label: id obosshoi pathano
    talikay, key obosshoi allowed talikay. Baki sob baad."""
    raw = str(text or "").strip()
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.I)
    m = re.search(r"\{.*\}", raw, re.S)
    if not m:
        return []
    try:
        data = json.loads(m.group(0))
    except Exception:
        return []
    items = data.get("labels") if isinstance(data, dict) else None
    if isinstance(items, dict):
        items = [{"id": k, "key": v} for k, v in items.items()]
    if not isinstance(items, list):
        return []
    line_ids = {ln["id"] for ln in lines}
    out, used = [], set()
    for it in items:
        if not isinstance(it, dict):
            continue
        lid = str(it.get("id", "")).strip()
        key = str(it.get("key", "")).strip()
        if lid not in line_ids or lid in used or key not in LABEL_KEYS:
            continue
        used.add(lid)
        item = {"id": lid, "key": key}
        value = str(it.get("value", "") or "").strip()[:300]
        if value:
            line_text = next((ln["text"] for ln in lines if ln["id"] == lid), "")
            # Exact tothyo (email/phone/id/postcode...) obosshoi line-ei
            # thakte hobe — Gemini baniye dite parbe na. Desh/shohor/
            # state-er English onubad line-e nao thakte pare, seta cholbe.
            exact = {"email", "businessEmail", "phone", "businessPhone",
                     "website", "businessWebsite", "taxId", "zip",
                     "businessZip", "dob", "businessRegNo",
                     "businessEstablished"}
            value = clean_profile_value(key, value)
            if value and (key not in exact or value in line_text or \
                    re.sub(r"\D", "", value) and \
                    re.sub(r"\D", "", value) in re.sub(r"\D", "", line_text)):
                item["value"] = value
        out.append(item)
    return out

_EXACT_EVIDENCE_KEYS = {"email", "businessEmail", "phone", "businessPhone",
                        "website", "businessWebsite", "taxId", "zip",
                        "businessZip", "dob", "businessRegNo",
                        "businessEstablished", "facebook", "twitter",
                        "linkedin", "github", "youtube", "instagram",
                        "tiktok"}

def parse_gemini_document(text, lines):
    """Whole-document extraction validation. Gemini must return profile
    fields WITH evidence line ids; exact fields (email/phone/website/
    tax id/postcode/dates/ids) are rejected unless the value literally
    appears in an evidence line. Fragment/inconsistent values are
    rejected by clean_profile_value + sanitize_profile cross-check
    (country/state/postcode/phone). Uncertain (low confidence) fields
    are omitted, never guessed."""
    labels = parse_gemini_labels(text, lines)
    raw = str(text or "").strip()
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.I)
    m = re.search(r"\{.*\}", raw, re.S)
    try:
        data = json.loads(m.group(0)) if m else {}
    except Exception:
        data = {}
    if not isinstance(data, dict):
        data = {}
    doc_type = str(data.get("document_type", "") or "").strip()[:80]
    line_text = {ln["id"]: ln["text"] for ln in lines}
    entries = data.get("profile")
    if isinstance(entries, dict):
        entries = [{"key": k, "value": v} for k, v in entries.items()]
    profile, evidence = {}, {}
    if isinstance(entries, list):
        for it in entries:
            if not isinstance(it, dict):
                continue
            key = str(it.get("key", "")).strip()
            if key not in AUTOFILL_PROFILE_KEYS or key in profile:
                continue
            if str(it.get("confidence", "high")).strip().lower() == "low":
                continue
            ev = it.get("evidence")
            if isinstance(ev, (str, int)):
                ev = [ev]
            ev = [str(e).strip() for e in ev if str(e).strip() in line_text] \
                if isinstance(ev, list) else []
            if not ev:
                continue  # no evidence line: not accepted
            value = clean_profile_value(key, str(it.get("value", "") or "")[:500])
            if not value:
                continue  # fragment/invalid
            if key in _EXACT_EVIDENCE_KEYS:
                ev_text = " ".join(line_text[e] for e in ev)
                digits = re.sub(r"\D", "", value)
                if value not in ev_text and not (
                        digits and digits in re.sub(r"\D", "", ev_text)):
                    continue  # exact value must be in the evidence line
            profile[key] = value
            evidence[key] = ev
    # Cross-field consistency (US signals override a wrong country,
    # fragments already dropped, business/personal mirrors filled).
    checked = sanitize_profile(profile)
    out_profile = [{"key": k, "value": checked[k],
                    "evidence": evidence.get(k, [])}
                   for k in profile if checked.get(k)]
    # Mirror keys sanitize added (business<->personal) keep evidence of source
    for k, v in checked.items():
        if k not in profile and v:
            src = next((e for e in evidence if checked.get(e) == v), None)
            if src:
                out_profile.append({"key": k, "value": v,
                                    "evidence": evidence[src]})
    return {"labels": labels, "profile": out_profile,
            "document_type": doc_type}

def gemini_classify_lines(lines, lic=""):
    """Whole-document reading (v1.5.9): Gemini receives the ENTIRE
    scanned document in order (all pages/lines with page/line context),
    reads and understands it first (document type, language, what each
    part is), then labels lines and extracts profile fields, each with
    evidence line ids. Not random line-by-line guessing."""
    prompt = (
        "You are given the COMPLETE scanned document below, every line "
        "in document order with its page/line position. FIRST read the "
        "whole document from start to end and understand it: what type "
        "of document it is (CV, trade licence, business certificate, "
        "invoice...), what language/script it is in, who/what it is "
        "about, and what each part means in context. Only THEN decide "
        "what each line is and extract the profile fields. Never guess "
        "from an isolated line: use the surrounding lines and the whole "
        "document history (headings, address blocks, label/value pairs "
        "split across lines, wrapped lines that continue on the next "
        "line). Reply with STRICT JSON only, no markdown, exactly: "
        '{"document_type":"<short English type>","labels":[{"id":"<line '
        'id>","key":"<label key>","value":"<value part>"}],'
        '"profile":[{"key":"<profile key>","value":"<complete value>",'
        '"evidence":["<line id>",...],"confidence":"high|medium|low"}]}\n'
        + MULTILINGUAL_RULE +
        "PROFILE extraction: one entry per field the document clearly "
        "supports, value complete (join wrapped lines), evidence = the "
        "line id(s) the value came from (REQUIRED for every field; "
        "email/phone/website/tax id/postcode/date/id values must appear "
        "literally in an evidence line). Omit any field you are not "
        "confident about (confidence low = omit it yourself). Before "
        "returning, cross-check consistency across the whole document: "
        "country vs state/postcode/phone, city vs address block, "
        "business vs personal details, dates vs established year. "
        "Profile keys: " + ", ".join(AUTOFILL_PROFILE_KEYS) + ". "
        "LABELS: classify every line; use only line ids from the "
        "DOCUMENT list; use only these label keys: " +
        ", ".join(LABEL_KEYS) + ". For each line also return value: "
        "only the value part, without its label, in the original script "
        "(a label before a colon in any language is removed); for "
        "country/city/state/nationality/gender/business category give "
        "the standard English name as value. Use general for headings "
        "and anything unsure. A standalone town/city name is city "
        "(businessCity in a business address block), a standalone "
        "postcode is zip, a standalone country is country, a state/"
        "district/division/region name is state, a full street address "
        "line is address. Business legal name, business address/town/"
        "region/postcode/country/phone/email/website map to the "
        "business* keys. In a trade licence / business document: "
        "'Name of the Business' is businessName, 'Proprietor' / 'Owner' "
        "is fullName, 'Nature of Business' / 'Category' is "
        "businessType, 'Address of Business' is businessAddress, "
        "licence/registration number is businessRegNo, 'Address 2'/"
        "'Address line 2' is businessAddress2 (address2 outside a "
        "business block), a clearly labelled Tax ID/TIN/VAT/EIN line is "
        "taxId, and document headings (Trade Licence, Government...) "
        "are general. The person's own name (usually bold, large, near "
        "the top) is fullName. Email, phone, website and social links "
        "by their obvious format. Date of birth only when it is "
        "clearly a birth date. Return COMPLETE values only, never a "
        "fragment of a wrapped line: no 1-letter country, no "
        "single-digit postcode, no street fragment ending in a comma; "
        "join a comma-separated address into street/city/state/ZIP/"
        "country parts. Established is the YEAR only. A city name "
        "(e.g. College Park) is city, never education. Cross-check "
        "country/state/postcode/phone consistency (MD + 5-digit ZIP "
        "+ +1 phone + LLC = United States, never Bangladesh); "
        "uncertain country stays out. Never invent ids.\n"
        "DOCUMENT (all lines, in order): " +
        json.dumps(lines, ensure_ascii=False))
    txt = gemini_call(prompt, keys=load_keys(lic or None), lic=lic)
    return parse_gemini_document(txt, lines)

# ---------- PDF scan: protiti line alada field ----------
def is_bold(font, flags):
    n = font.lower()
    return bool(flags & 16) or any(w in n for w in
        ("bold", "black", "heavy", "semibold", "demi", "-bd", "700", "800", "900"))

def is_italic(font, flags):
    n = font.lower()
    return bool(flags & 2) or "italic" in n or "oblique" in n

def bold_first(fields):
    """Scan-er por bold ghor gulo age, tarpor baki ghor.
    Prottek doler bhetore asol krom (page/line) thik thake (stable sort)."""
    return sorted(fields, key=lambda f: 0 if f.get("bold") else 1)

def _font_family(font):
    """Font naam theke family ber kora: subset prefix + style shobdo baad.

    Kichu PDF-e ek-i line-e HelveticaWorld-Bold / Helvetica-Bold
    palakrome ashe (Sourav-er asol PDF, v1.4.9); font naam hubohu
    milte hobe dhorle puro address 12 tukro ghore bhenge jeto.
    Tai family millei hobe — bold/regular, size, colour alada kore
    jachai hoy, tai asol style bodol kokhono merge hobe na."""
    n = str(font or "").split("+")[-1].lower()
    n = re.sub(r"[^a-z0-9]+", "", n)
    for w in ("semibold", "demibold", "extrabold", "ultrabold", "bold",
              "black", "heavy", "italic", "oblique", "regular", "book",
              "medium", "light", "thin", "roman", "mt", "ps", "std",
              "pro", "display", "text", "100", "200", "300", "400",
              "500", "600", "700", "800", "900"):
        n = n.replace(w, "")
    for fam in ("helvetica", "roboto", "arial", "times", "courier",
                "caladea", "cambria", "georgia", "verdana", "tahoma",
                "garamond", "notosans", "notoserif", "opensans", "lato",
                "montserrat", "poppins", "inter", "hindsiliguri"):
        if n.startswith(fam):
            return fam
    return n

def _same_run(prev, sp):
    """Ek-i line-er porpor duto span ek ghore jabe kina."""
    if _font_family(prev["font"]) != _font_family(sp["font"]):
        return False
    if is_bold(prev["font"], prev["flags"]) != is_bold(sp["font"], sp["flags"]):
        return False
    if is_italic(prev["font"], prev["flags"]) != is_italic(sp["font"], sp["flags"]):
        return False
    if prev["color"] != sp["color"]:
        return False
    if abs(prev["size"] - sp["size"]) > 0.15:
        return False
    gap = sp["bbox"][0] - prev["bbox"][2]
    return -sp["size"] < gap < sp["size"] * 2.5


def _norm_text(t):
    return re.sub(r"[^0-9a-z\u0980-\u09ff]+", "", str(t or "").lower())

def _bbox_overlap(a, b):
    x0, y0 = max(a[0], b[0]), max(a[1], b[1])
    x1, y1 = min(a[2], b[2]), min(a[3], b[3])
    if x1 <= x0 or y1 <= y0:
        return 0.0
    return (x1 - x0) * (y1 - y0)

def _covered_by_fields(fields, page_no, bbox, text):
    """Words/annotation/widget text agei field-e ache kina (duplicate atkate)."""
    nt = _norm_text(text)
    area = max((bbox[2] - bbox[0]) * (bbox[3] - bbox[1]), 1)
    cx, cy = (bbox[0] + bbox[2]) / 2, (bbox[1] + bbox[3]) / 2
    covered_area = 0.0
    for f in fields:
        if f.get("page") != page_no:
            continue
        fb = f["bbox"]
        # Ekta word koyekta pasapashi field-e chhoriye thakleo (tukro
        # font-er line) mot overlap diye dhora hobe — duplicate na.
        covered_area += _bbox_overlap(fb, bbox)
        if fb[0] - 3 <= cx <= fb[2] + 3 and fb[1] - 3 <= cy <= fb[3] + 3:
            if nt and nt in _norm_text(f.get("text", "")):
                return True
            if _bbox_overlap(fb, bbox) / area > 0.5:
                return True
    return covered_area / area > 0.6

def scan_pdf_with_report(path):
    """Sob text-layer lekha editable field-e ana + ki miss hote pare tar report.

    Root cause (v1.4.7): sudhu dict blocks/lines/spans neya hoto. Chhobir
    bhetorer lekha (scan/photo/outlined) text layer-e thake na bole nirobe
    hariye jeto, ar mixed PDF-e 3+ text field thakle auto Smart OCR-o
    cholto na. Ekhon: words-fallback + annotation/widget check + boro
    chhobi/outlined page chinhe report-e sotorko kora hoy, jate kichui
    nirobe na haray."""
    doc = fitz.open(path)
    fields, pages = [], []
    image_pages, outlined_pages = [], []
    fallback_count = 0
    words_total = words_uncovered = 0
    for pno, page in enumerate(doc):
        page_no = pno + 1
        pix = page.get_pixmap(dpi=110)
        page_area = max(page.rect.width * page.rect.height, 1)
        # --- boro chhobi ache kina (chhobir lekha text layer-e thake na) ---
        img_area, img_max_w = 0.0, 0.0
        try:
            for img in page.get_images(full=True):
                for r in page.get_image_rects(img[0]):
                    rr = fitz.Rect(r) & page.rect
                    if not rr.is_empty:
                        img_area += rr.width * rr.height
                        img_max_w = max(img_max_w, rr.width / max(page.rect.width, 1))
        except Exception:
            pass
        img_ratio = min(img_area / page_area, 1.0)
        d = page.get_text("dict")
        line_no = 0
        page_start = len(fields)
        for block in d["blocks"]:
            if block.get("type") != 0:
                continue
            for line in block["lines"]:
                spans = [sp for sp in line["spans"] if sp["text"].strip()]
                if not spans:
                    continue
                line_no += 1
                runs = []
                for sp in spans:
                    if runs and _same_run(runs[-1]["spans"][-1], sp):
                        runs[-1]["spans"].append(sp)
                    else:
                        runs.append({"spans": [sp]})
                for run in runs:
                    sps = run["spans"]; main = sps[0]
                    text = ""
                    for i, sp in enumerate(sps):
                        if i:
                            gap = sp["bbox"][0] - sps[i-1]["bbox"][2]
                            if gap > sp["size"] * 0.28 and not text.endswith(" ") \
                                    and not sp["text"].startswith(" "):
                                text += " "
                        text += sp["text"]
                    text = text.strip()
                    if not text:
                        continue
                    bold = is_bold(main["font"], main["flags"])
                    italic = is_italic(main["font"], main["flags"])
                    fields.append({
                        "id": len(fields), "page": page_no, "line": line_no,
                        "text": text,
                        "bbox": [round(min(sp["bbox"][0] for sp in sps), 2),
                                 round(min(sp["bbox"][1] for sp in sps), 2),
                                 round(max(sp["bbox"][2] for sp in sps), 2),
                                 round(max(sp["bbox"][3] for sp in sps), 2)],
                        "origin": [round(main["origin"][0], 2), round(main["origin"][1], 2)],
                        "size": round(main["size"], 2), "font": main["font"],
                        "color": main["color"], "flags": main["flags"],
                        "bold": bold, "italic": italic,
                        "style": ("Bold" if bold else "Regular") + (" Italic" if italic else ""),
                        "page_w": round(page.rect.width, 2), "source": "text",
                    })
        # --- words-fallback: dict pass ja miss koreche ---
        try:
            groups = {}
            for w in page.get_text("words"):
                x0, y0, x1, y1, word = w[0], w[1], w[2], w[3], w[4]
                if not str(word).strip():
                    continue
                words_total += 1
                if _covered_by_fields(fields, page_no, [x0, y0, x1, y1], word):
                    continue
                words_uncovered += 1
                gkey = (w[5], w[6]) if len(w) > 6 else (0, round(y0))
                groups.setdefault(gkey, []).append(w)
            for gkey in sorted(groups):
                ws = sorted(groups[gkey], key=lambda w: w[0])
                text = " ".join(str(w[4]) for w in ws).strip()
                if not text:
                    continue
                line_no += 1; fallback_count += 1
                bbox = [round(min(w[0] for w in ws), 2), round(min(w[1] for w in ws), 2),
                        round(max(w[2] for w in ws), 2), round(max(w[3] for w in ws), 2)]
                size = max(7.0, min(40.0, (bbox[3] - bbox[1]) * 0.82))
                fields.append({
                    "id": len(fields), "page": page_no, "line": line_no,
                    "text": text, "bbox": bbox,
                    "origin": [bbox[0], round(bbox[3] - size * 0.22, 2)],
                    "size": round(size, 2), "font": "PDF text", "color": 0,
                    "flags": 0, "bold": False, "italic": False,
                    "style": "Regular", "page_w": round(page.rect.width, 2),
                    "source": "words"})
        except Exception:
            pass
        # --- annotation / form widget-er lekha ---
        extras = []
        try:
            for annot in page.annots() or []:
                info = annot.info or {}
                txt = str(info.get("content") or "").strip()
                if txt:
                    extras.append((txt, list(annot.rect), "annotation"))
        except Exception:
            pass
        try:
            for widget in page.widgets() or []:
                val = widget.field_value
                if isinstance(val, str) and val.strip():
                    extras.append((val.strip(), list(widget.rect), "widget"))
        except Exception:
            pass
        for txt, rect, source in extras:
            if _covered_by_fields(fields, page_no, rect, txt):
                continue
            line_no += 1; fallback_count += 1
            size = max(8.0, min(24.0, (rect[3] - rect[1]) * 0.55))
            fields.append({
                "id": len(fields), "page": page_no, "line": line_no,
                "text": txt, "bbox": [round(v, 2) for v in rect],
                "origin": [round(rect[0] + 2, 2), round(rect[1] + size + 2, 2)],
                "size": round(size, 2), "font": "PDF text", "color": 0,
                "flags": 0, "bold": False, "italic": False,
                "style": "Regular", "page_w": round(page.rect.width, 2),
                "source": source, "ocr": True})
        page_fields = fields[page_start:]
        page_chars = sum(len(f["text"]) for f in page_fields)
        # Boro chhobi = chhobir bhetore lekha thakte pare, ja text layer-e nai.
        if img_ratio >= 0.12 or (img_ratio >= 0.03 and page_chars < 20):
            image_pages.append(page_no)
        # Outlined/vector lekha: onek drawing path, kintu text layer pray khali.
        if page_chars < 100:
            try:
                if len(page.get_drawings()) > 120:
                    outlined_pages.append(page_no)
            except Exception:
                pass
        pages.append({"page": page_no, "w": page.rect.width, "h": page.rect.height,
                      "img": "data:image/png;base64," + base64.b64encode(pix.tobytes("png")).decode(),
                      "field_count": len(page_fields),
                      "image_ratio": round(img_ratio, 3)})
    doc.close()
    fields = bold_first(fields)
    report = scan_report(fields, len(pages), image_pages, outlined_pages,
                         fallback_count, words_total=words_total,
                         words_uncovered=words_uncovered)
    return fields, pages, report

def scan_report(fields, page_count, image_pages=None, outlined_pages=None,
                fallback_count=0, ocr_added=0, ocr_done_pages=None,
                words_total=0, words_uncovered=0):
    image_pages = image_pages or []
    outlined_pages = outlined_pages or []
    suspect = sorted(set(image_pages) | set(outlined_pages))
    warnings = []
    if suspect:
        warnings.append(
"⚠ Image text may exist")
    return {
        "pages": page_count, "total_fields": len(fields),
        "bold_fields": sum(1 for f in fields if f.get("bold")),
        "regular_fields": sum(1 for f in fields if not f.get("bold")),
        "ocr_fields": sum(1 for f in fields if f.get("source") == "ocr"),
        "fallback_fields": fallback_count,
        "image_text_suspected_pages": suspect,
        "outlined_suspected_pages": outlined_pages,
        "ocr_added": ocr_added, "ocr_done_pages": ocr_done_pages or [],
        "garbled": text_layer_garbled(fields),
        "text_words_total": words_total,
        "text_words_fallback_added": words_uncovered,
        # fallback-er por text layer-er sob word-i kono na kono ghore ache
        "text_coverage_percent": 100 if words_total else None,
        "warning_bn": " ".join(warnings),
    }

def scan_pdf(path):
    fields, pages, _report = scan_pdf_with_report(path)
    return fields, pages

def merge_ocr_fields(existing, ocr_fields):
    """OCR field jog kora, kintu asol text field muche na fele duplicate bad diye.
    Ager version OCR diye sob replace korto — exact font/jayga hariye jeto."""
    merged = list(existing or [])
    added = 0
    for of in ocr_fields or []:
        dup = False
        for f in merged:
            if f.get("page") != of.get("page"):
                continue
            if _norm_text(f.get("text")) == _norm_text(of.get("text")) and _norm_text(of.get("text")):
                # eki page-e hubehu eki lekha = OCR duplicate (asol-tai thakbe)
                dup = True; break
            if _bbox_overlap(f["bbox"], of["bbox"]) > 0.35 * max(
                    (of["bbox"][2] - of["bbox"][0]) * (of["bbox"][3] - of["bbox"][1]), 1):
                if _norm_text(of.get("text")) in _norm_text(f.get("text")) or \
                   _norm_text(f.get("text")) in _norm_text(of.get("text")):
                    dup = True; break
        if not dup:
            merged.append(dict(of)); added += 1
    merged = bold_first(merged)
    for i, f in enumerate(merged):
        f["id"] = i
    return merged, added

def color_rgb(c):
    return ((c >> 16 & 255) / 255, (c >> 8 & 255) / 255, (c & 255) / 255)

def pick_font(field, text):
    """Bengali hole bundled Noto font, na hole kachakachi built-in font."""
    if re.search(r"[\u0980-\u09FF]", text):
        bold = field.get("bold", is_bold(field["font"], field["flags"]))
        p = ROOT / "fonts" / ("NotoSansBengali-Bold.ttf" if bold else "NotoSansBengali-Regular.ttf")
        if p.exists():
            return ("bnbold" if bold else "bn", str(p))
    name = field["font"].lower()
    bold = field.get("bold", is_bold(field["font"], field["flags"]))
    italic = field.get("italic", is_italic(field["font"], field["flags"]))
    if "times" in name or "serif" in name or "roman" in name:
        return ({(0,0):"tiro",(1,0):"tibo",(0,1):"tiit",(1,1):"tibi"}[(bold,italic)], None)
    if "courier" in name or "mono" in name:
        return ({(0,0):"cour",(1,0):"cobo",(0,1):"coit",(1,1):"cobi"}[(bold,italic)], None)
    return ({(0,0):"helv",(1,0):"hebo",(0,1):"heit",(1,1):"hebi"}[(bold,italic)], None)

def text_width(text, fontname, fontfile, size):
    try:
        if fontfile:
            return fitz.Font(fontfile=fontfile).text_length(text, fontsize=size)
        return fitz.get_text_length(text, fontname=fontname, fontsize=size)
    except Exception:
        return len(text) * size * 0.55

_orig_font_cache = {}
def original_font(doc, page, field, text):
    """PDF-er bhetore thaka asol font-tai abar bosano jay kina dekhe.
    Sob notun okkhor font-e thakle (name, tempfile) ferot dey — font hubohu ek thake."""
    import tempfile
    try:
        def norm(n):
            n = re.sub(r"[^a-z0-9]", "", n.split("+")[-1].lower())
            return n.replace("book", "").replace("regular", "").replace("roman", "")
        target = norm(field["font"])
        for f in page.get_fonts(full=True):
            xref, ext, basefont = f[0], f[1], f[3]
            if ext not in ("ttf", "otf"):
                continue
            bn = norm(basefont)
            if bn != target and not (bn.startswith(target) or target.startswith(bn)):
                continue
            # bold lekha bold font-ei, regular regular font-ei — ulta-palta hobe na
            if is_bold(basefont, 0) != bool(field.get("bold")):
                continue
            if is_italic(basefont, 0) != bool(field.get("italic")):
                continue
            if xref not in _orig_font_cache:
                buf = doc.extract_font(xref)[3]
                if not buf:
                    return None
                tf = tempfile.NamedTemporaryFile(suffix="." + ext, delete=False)
                tf.write(buf); tf.close()
                _orig_font_cache[xref] = (f"orig{xref}", tf.name, fitz.Font(fontfile=tf.name))
            name, path, font = _orig_font_cache[xref]
            if all(font.has_glyph(ord(ch)) for ch in text if not ch.isspace()):
                return (name, path)
            return None
    except Exception:
        return None
    return None

def _redact_rect(f, fields, edited_ids):
    """Redaction box for one edited field, clipped so it never touches a
    neighbouring field. v1.5.3 fix: the merged address field bbox
    (y0=323.85) overlapped the small ENDERECO label above it
    (y1=324.26); with +1pt padding the redaction erased that label.
    Trim each side at the neighbour's edge; the edited glyphs still
    intersect the trimmed box, so the old text is fully removed."""
    r = fitz.Rect(f["bbox"]); r.x0 -= 1; r.y0 -= 1; r.x1 += 1; r.y1 += 1
    cx, cy = (f["bbox"][0] + f["bbox"][2]) / 2, (f["bbox"][1] + f["bbox"][3]) / 2
    for o in fields:
        if o["page"] != f["page"] or o["id"] == f["id"] or o["id"] in edited_ids:
            continue
        ob = o["bbox"]
        if _bbox_overlap([r.x0, r.y0, r.x1, r.y1], ob) <= 0:
            continue
        ocx, ocy = (ob[0] + ob[2]) / 2, (ob[1] + ob[3]) / 2
        h_over = min(r.x1, ob[2]) - max(r.x0, ob[0])
        v_over = min(r.y1, ob[3]) - max(r.y0, ob[1])
        # Neighbour above/below (shared horizontal span): trim top/bottom.
        if h_over > 0 and ocy < cy and ob[3] < f["origin"][1]:
            r.y0 = max(r.y0, ob[3] + 0.05)
        elif h_over > 0 and ocy > cy and ob[1] > f["bbox"][1]:
            r.y1 = min(r.y1, ob[1] - 0.05)
        # Neighbour on the same line (shared vertical span, similar centre):
        # trim left/right. Above/below neighbours never trim sideways.
        if v_over > 0 and abs(ocy - cy) < max(f["bbox"][3] - f["bbox"][1], 1):
            if ocx < cx and ob[2] <= f["bbox"][0] + 2:
                r.x0 = max(r.x0, ob[2] + 0.05)
            elif ocx > cx and ob[0] >= f["bbox"][2] - 2:
                r.x1 = min(r.x1, ob[0] - 0.05)
    if r.is_empty or r.width < 1 or r.height < 1:
        # Fallback: tight glyph box around the baseline.
        size = f.get("size") or 10
        r = fitz.Rect(f["bbox"][0], f["origin"][1] - size * 0.85,
                      f["bbox"][2], f["origin"][1] + size * 0.25)
    return r

def _bg_patch_png(page, rect, color):
    """Old (image) text-er jayga sada box diye na dheke, ashepasher
    background (watermark/pattern shoho) continue kore patch banay.
    Text pixel mask kore BFS diffusion inpaint: mask-er baire pixel
    ekdom original thake, tai patch-er edge mile jay."""
    try:
        from collections import deque
        zoom = 300 / 72
        pad = 10
        clip = fitz.Rect(max(page.rect.x0, rect.x0 - pad), max(page.rect.y0, rect.y0 - pad),
                         min(page.rect.x1, rect.x1 + pad), min(page.rect.y1, rect.y1 + pad))
        pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), clip=clip, alpha=False)
        w, h, n, stride = pix.width, pix.height, pix.n, pix.stride
        if w < 4 or h < 4 or n < 3:
            return None
        px = bytearray(pix.samples)
        tx0 = max(0, int((rect.x0 - clip.x0) * zoom) - 2)
        ty0 = max(0, int((rect.y0 - clip.y0) * zoom) - 2)
        tx1 = min(w, int((rect.x1 - clip.x0) * zoom) + 3)
        ty1 = min(h, int((rect.y1 - clip.y0) * zoom) + 3)
        tr, tg, tb = (color >> 16 & 255), (color >> 8 & 255), (color & 255)
        mask = bytearray(w * h)
        for y in range(ty0, ty1):
            row = y * stride
            for x in range(tx0, tx1):
                i = row + x * n
                r, g, b = px[i], px[i + 1], px[i + 2]
                lum = (r * 3 + g * 6 + b) // 10
                dist = abs(r - tr) + abs(g - tg) + abs(b - tb)
                # text-er rong-er kachakachi, ba background-er tulonay onek kalo
                if dist < 160 or lum < 205:
                    mask[y * w + x] = 1
        # anti-aliased kinara dhorte mask 2px chorano
        for _ in range(2):
            add = []
            for y in range(ty0, ty1):
                base = y * w
                for x in range(tx0, tx1):
                    if mask[base + x]:
                        continue
                    if (x > 0 and mask[base + x - 1]) or (x + 1 < w and mask[base + x + 1]) \
                            or (y > 0 and mask[base - w + x]) or (y + 1 < h and mask[base + w + x]):
                        add.append(base + x)
            for i in add:
                mask[i] = 1
        if not any(mask):
            return None
        # BFS diffusion: jana pixel theke dheere dheere mask bhora
        filled = bytearray(1 - m for m in mask)
        q = deque()
        for y in range(ty0, ty1):
            for x in range(tx0, tx1):
                i = y * w + x
                if mask[i] and ((x > 0 and filled[i - 1]) or (x + 1 < w and filled[i + 1])
                                or (y > 0 and filled[i - w]) or (y + 1 < h and filled[i + w])):
                    q.append(i)
        while q:
            i = q.popleft()
            if filled[i]:
                continue
            x, y = i % w, i // w
            sr = sg = sb = cnt = 0
            for j in (i - 1 if x > 0 else -1, i + 1 if x + 1 < w else -1,
                      i - w if y > 0 else -1, i + w if y + 1 < h else -1):
                if j >= 0 and filled[j]:
                    k = (j // w) * stride + (j % w) * n
                    sr += px[k]; sg += px[k + 1]; sb += px[k + 2]; cnt += 1
            if not cnt:
                continue
            k = y * stride + x * n
            px[k], px[k + 1], px[k + 2] = sr // cnt, sg // cnt, sb // cnt
            filled[i] = 1
            for j in (i - 1 if x > 0 else -1, i + 1 if x + 1 < w else -1,
                      i - w if y > 0 else -1, i + w if y + 1 < h else -1):
                if j >= 0 and mask[j] and not filled[j]:
                    q.append(j)
        # sudhu rect-er ongsho crop
        cx0 = max(0, int((rect.x0 - clip.x0) * zoom))
        cy0 = max(0, int((rect.y0 - clip.y0) * zoom))
        cx1 = min(w, int((rect.x1 - clip.x0) * zoom) + 1)
        cy1 = min(h, int((rect.y1 - clip.y0) * zoom) + 1)
        cw, ch = cx1 - cx0, cy1 - cy0
        if cw < 2 or ch < 2:
            return None
        out = bytearray(cw * ch * 3)
        for y in range(ch):
            src = (cy0 + y) * stride + cx0 * n
            dst = y * cw * 3
            if n == 3:
                out[dst:dst + cw * 3] = px[src:src + cw * 3]
            else:
                for x in range(cw):
                    s = src + x * n; d = dst + x * 3
                    out[d:d + 3] = px[s:s + 3]
        return fitz.Pixmap(fitz.csRGB, cw, ch, bytes(out), False).tobytes("png")
    except Exception:
        return None

def _refine_ocr_field(page, f):
    """Gemini bbox 0-1000 scale-e anumank, tai origin/size sore jay.
    Asol page render kore dark glyph pixel mepe tight bbox, baseline,
    font size ar bold ber kore — notun text hubohu purano jaygay bosbe."""
    try:
        from collections import deque
        bb = [float(v) for v in f["bbox"]]
        bw, bh = max(bb[2]-bb[0], 4), max(bb[3]-bb[1], 4)
        pad_x, pad_y = max(14.0, bh*1.6), max(9.0, bh*0.75)
        clip = fitz.Rect(max(page.rect.x0, bb[0]-pad_x), max(page.rect.y0, bb[1]-pad_y),
                         min(page.rect.x1, bb[2]+pad_x), min(page.rect.y1, bb[3]+pad_y))
        zoom = 300/72
        pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), clip=clip, alpha=False)
        w, h, n, stride = pix.width, pix.height, pix.n, pix.stride
        px = pix.samples
        dark = bytearray(w*h)
        for y in range(h):
            row = y*stride
            for x in range(w):
                i = row + x*n
                if (px[i]*3 + px[i+1]*6 + px[i+2])//10 < 175:
                    dark[y*w+x] = 1
        seen = bytearray(w*h); comps = []
        for start in range(w*h):
            if not dark[start] or seen[start]:
                continue
            q = deque([start]); seen[start] = 1
            x0 = x1 = start % w; y0 = y1 = start // w; area = 0
            while q:
                i = q.popleft(); area += 1
                x, y = i % w, i // w
                x0 = min(x0, x); x1 = max(x1, x); y0 = min(y0, y); y1 = max(y1, y)
                for dy in (-1, 0, 1):
                    for dx in (-1, 0, 1):
                        nx, ny = x+dx, y+dy
                        if 0 <= nx < w and 0 <= ny < h:
                            j = ny*w+nx
                            if dark[j] and not seen[j]:
                                seen[j] = 1; q.append(j)
            comps.append((x0, y0, x1, y1, area))
        # sudhu sei component, jar kendro Gemini bbox-r kachakachi
        keep = []
        for x0, y0, x1, y1, area in comps:
            cx = clip.x0 + (x0+x1)/2/zoom; cy = clip.y0 + (y0+y1)/2/zoom
            ch = (y1-y0+1)/zoom
            if area < 4 or ch < bh*0.18 or ch > bh*2.4:
                continue
            if bb[0]-pad_x*0.55 <= cx <= bb[2]+pad_x*0.55 and bb[1]-pad_y*0.6 <= cy <= bb[3]+pad_y*0.6:
                keep.append((x0, y0, x1, y1, area))
        if not keep:
            return f
        tx0 = clip.x0 + min(c[0] for c in keep)/zoom
        ty0 = clip.y0 + min(c[1] for c in keep)/zoom
        tx1 = clip.x0 + (max(c[2] for c in keep)+1)/zoom
        ty1 = clip.y0 + (max(c[3] for c in keep)+1)/zoom
        th = ty1-ty0
        if tx1-tx0 < bw*0.25 or th < bh*0.35 or th > bh*2.2:
            return f
        text = str(f.get("text", ""))
        bengali = bool(re.search(r"[\u0980-\u09FF]", text))
        desc = bool(re.search(r"[gjpqy]", text)) and not bengali
        # glyph height theke font size (Noto Bengali / Helvetica mepe calibrate kora)
        factor = 0.875 if bengali else (0.95 if desc else 0.76)
        size = max(6.0, min(48.0, th/factor))
        # stroke width mepe bold kina
        runs = []
        ry0 = max(0, int((ty0-clip.y0)*zoom)); ry1 = min(h, int((ty1-clip.y0)*zoom)+1)
        rx0 = max(0, int((tx0-clip.x0)*zoom)); rx1 = min(w, int((tx1-clip.x0)*zoom)+1)
        cap = max(3, int(th*zoom*0.4))
        for y in range(ry0, ry1):
            run = 0
            for x in range(rx0, rx1+1):
                if x < rx1 and dark[y*w+x]:
                    run += 1
                else:
                    if 1 <= run <= cap:
                        runs.append(run)
                    run = 0
        bold = bool(f.get("bold"))
        if runs:
            runs.sort()
            stroke = runs[int(len(runs)*0.75)]/zoom
            bold = stroke > size*0.14
        origin_y = ty1 + size*0.19 if bengali else ty1 - (size*0.21 if desc else 0.0)
        origin_x = tx0 if bengali else tx0 - size*0.05
        out = dict(f)
        out["bbox"] = [round(tx0,2), round(ty0,2), round(tx1,2), round(ty1,2)]
        out["origin"] = [round(origin_x,2), round(origin_y,2)]
        out["size"] = round(size,2); out["bold"] = bold
        out["flags"] = 16 if bold else 0
        return out
    except Exception:
        return f


# ---------- Photo replace (demo) ----------
def _photo_is_color(page, rect):
    """Original chhobi rongin naki sada-kalo: saturation mepe bola hoy.
    Sada-kalo hole notun chhobio sada-kalo hoye bosbe (Sourav order)."""
    try:
        pix = page.get_pixmap(matrix=fitz.Matrix(1.2, 1.2), clip=rect, alpha=False)
        w, h, n, stride = pix.width, pix.height, pix.n, pix.stride
        if w < 4 or h < 4 or n < 3:
            return True
        px = pix.samples
        total = sat = 0
        step = max(1, (w * h) // 4000)
        for idx in range(0, w * h, step):
            i = (idx // w) * stride + (idx % w) * n
            r, g, b = px[i], px[i+1], px[i+2]
            mx, mn = max(r, g, b), min(r, g, b)
            if mx < 25 or mx > 245:  # khub kalo/sada pixel bad
                continue
            total += 1
            sat += (mx - mn)
        if not total:
            return True
        return (sat / total) > 14  # gor saturation beshi = rongin
    except Exception:
        return True

def _photo_thumb(page, rect):
    try:
        zoom = min(2.0, 220 / max(rect.width, 1))
        pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), clip=rect, alpha=False)
        return "data:image/png;base64," + base64.b64encode(pix.tobytes("png")).decode()
    except Exception:
        return ""

def detect_photos(path, ocr_photos=None):
    """Manusher chhobir jayga ber kore: (1) PDF-e bosano alada chhobi
    (embedded image rect, puro page background bad), (2) image-PDF-e
    Gemini scan-e paoa photo bbox. Protitar thumbnail + rongin/sada-kalo."""
    doc = fitz.open(path)
    photos = []
    def add(page_no, rect, source):
        page = doc[page_no - 1]
        r = fitz.Rect(rect) & page.rect
        if r.is_empty or r.width < 28 or r.height < 28:
            return
        for q in photos:
            if q["page"] == page_no and _bbox_overlap(
                    [r.x0, r.y0, r.x1, r.y1], q["bbox"]) > 0.45 * min(
                    r.width * r.height,
                    (q["bbox"][2]-q["bbox"][0]) * (q["bbox"][3]-q["bbox"][1])):
                return
        photos.append({
            "id": "p%d" % len(photos), "page": page_no,
            "bbox": [round(r.x0, 2), round(r.y0, 2), round(r.x1, 2), round(r.y1, 2)],
            "w": round(r.width, 1), "h": round(r.height, 1),
            "color": _photo_is_color(page, r), "source": source,
            "thumb": _photo_thumb(page, r)})
    for pno, page in enumerate(doc):
        pw, ph = page.rect.width, page.rect.height
        try:
            for img in page.get_images(full=True):
                for r in page.get_image_rects(img[0]):
                    rr = fitz.Rect(r) & page.rect
                    if rr.is_empty:
                        continue
                    # puro-page background/scan chhobi photo na
                    if rr.width > pw * 0.62 or rr.height > ph * 0.62:
                        continue
                    if rr.width * rr.height > pw * ph * 0.30:
                        continue
                    aspect = rr.width / max(rr.height, 1)
                    if aspect < 0.35 or aspect > 2.6:
                        continue
                    add(pno + 1, rr, "embedded")
        except Exception:
            pass
    for it in (ocr_photos or []):
        try:
            add(int(it["page"]), fitz.Rect(it["bbox"]), "gemini")
        except Exception:
            pass
    doc.close()
    photos.sort(key=lambda q: (q["page"], q["bbox"][1], q["bbox"][0]))
    for i, q in enumerate(photos):
        q["id"] = "p%d" % i
    return photos

def _prepare_photo_png(data, frame_w, frame_h, make_gray):
    """Notun chhobi frame-er aspect-e center-crop (tena lomba/chapta na).
    Original sada-kalo hole notun chhobio sada-kalo. PNG bytes ferot."""
    pix = fitz.Pixmap(data)
    if pix.n > 3 or (pix.colorspace and pix.colorspace.n > 3):
        pix = fitz.Pixmap(fitz.csRGB, pix)
    if pix.alpha:
        # transparent ongsho sada background-e bosano
        bg = fitz.Pixmap(fitz.csRGB, pix.irect, False)
        bg.clear_with(255)
        bg.copy(pix, pix.irect)
        pix = bg
    elif pix.n == 1:
        pix = fitz.Pixmap(fitz.csRGB, pix)
    w, h, n, stride = pix.width, pix.height, pix.n, pix.stride
    if w < 8 or h < 8:
        raise ValueError("Photo is too small. Upload a bigger photo.")
    target = frame_w / max(frame_h, 1)
    cur = w / h
    if cur > target:
        cw = max(8, int(h * target)); ch = h; x0 = (w - cw) // 2; y0 = 0
    else:
        cw = w; ch = max(8, int(w / target)); x0 = 0
        y0 = max(0, int((h - ch) * 0.28))  # mukh uporer dike thake, tai upor ghese crop
    px = pix.samples
    out = bytearray(cw * ch * 3)
    for y in range(ch):
        src = (y0 + y) * stride + x0 * n
        dst = y * cw * 3
        if n == 3:
            out[dst:dst + cw * 3] = px[src:src + cw * 3]
        else:
            for x in range(cw):
                s2 = src + x * n; d2 = dst + x * 3
                out[d2:d2+3] = px[s2:s2+3]
    if make_gray:
        for i in range(0, len(out), 3):
            g = (out[i] * 299 + out[i+1] * 587 + out[i+2] * 114) // 1000
            out[i] = out[i+1] = out[i+2] = g
    return fitz.Pixmap(fitz.csRGB, cw, ch, bytes(out), False).tobytes("png")


def save_pdf(src, fields, edits, out, photos=None, photo_edits=None):
    """Sudhu bodlano line: purano text redact (logo/image/background-e hat na), notun text same jaygay."""
    doc = fitz.open(src)
    changed = 0
    by_page = {}
    for f in fields:
        new = edits.get(str(f["id"]), f["text"])
        if new != f["text"]:
            by_page.setdefault(f["page"], []).append((f, new))
    for pno, items in by_page.items():
        page = doc[pno - 1]
        items = [(_refine_ocr_field(page, f) if f.get("ocr") else f, new)
                 for f, new in items]
        edited_ids = {f["id"] for f, _ in items}
        patches = {}
        for f, _ in items:
            r = _redact_rect(f, fields, edited_ids)
            # scan/image page-e purano lekha chhobir ongsho: sada box na,
            # ashepasher background (watermark shoho) inpaint kore patch bosbe.
            # asol text PDF-e fill nai, background/logo ekdom chhowa hoy na
            if f.get("ocr"):
                patches[f["id"]] = (r, _bg_patch_png(page, r, f.get("color") or 0))
            fill = (1, 1, 1) if (f.get("ocr") and not patches[f["id"]][1]) else False
            page.add_redact_annot(r, fill=fill)
        # image/graphics chhobe na — sudhu text muchbe
        try:
            page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE,
                                  graphics=getattr(fitz, "PDF_REDACT_LINE_ART_NONE", 0))
        except TypeError:
            page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE)
        for f, _ in items:
            if f["id"] in patches and patches[f["id"]][1]:
                page.insert_image(patches[f["id"]][0], stream=patches[f["id"]][1],
                                  keep_proportion=False)
        for f, new in items:
            if not new.strip():
                changed += 1; continue
            orig = original_font(doc, page, f, new)
            fontname, fontfile = orig if orig else pick_font(f, new)
            size = f["size"]
            # dan dike khali jayga thakle size ekdom bodlabe na; pashe onno lekha
            # thakle sei porjonto, na hole page-er margin porjonto jayga
            right = page.rect.width - 36
            for o in fields:
                if o["page"] == f["page"] and o["id"] != f["id"] \
                        and abs(o["origin"][1] - f["origin"][1]) < 2 \
                        and o["bbox"][0] > f["bbox"][2]:
                    right = min(right, o["bbox"][0] - 4)
            avail = max(right - f["origin"][0], f["bbox"][2] - f["bbox"][0], 10)
            # font size ager motoi thakbe; sudhu page-er baire gele kombe
            page_avail = max(page.rect.width - 24 - f["origin"][0], 10)
            while size > 4 and text_width(new, fontname, fontfile, size) > page_avail:
                size -= 0.5
            if fontfile and "NotoSansBengali" in str(fontfile):  # Bengali shaping
                import html as _html
                r, g, b = color_rgb(f["color"])
                weight = "700" if f.get("bold") else "400"
                style = "italic" if f.get("italic") else "normal"
                css = ("@font-face{font-family:bn;src:url(" + Path(fontfile).name + ")}"
                       f"body{{font-family:bn,sans-serif;font-size:{size}pt;font-weight:{weight};"
                       f"font-style:{style};color:rgb({int(r*255)},{int(g*255)},{int(b*255)});margin:0;padding:0;line-height:1}}")
                rect = fitz.Rect(f["origin"][0], f["origin"][1] - size * 1.05,
                                 max(f["bbox"][2] + size * 2, f["origin"][0] + avail * 1.3),
                                 f["origin"][1] + size * 0.55)
                page.insert_htmlbox(rect, _html.escape(new), css=css,
                                    archive=fitz.Archive(str(ROOT / "fonts")))
            else:
                page.insert_text(fitz.Point(f["origin"][0], f["origin"][1]), new,
                                 fontsize=size, fontname=fontname, fontfile=fontfile,
                                 color=color_rgb(f["color"]))
            changed += 1
    # Photo replace: notun chhobi hubohu purano frame-e (center-crop,
    # original sada-kalo hole notun-o sada-kalo). Na bodlale original okkhoto.
    for ph in (photos or []):
        data_b64 = (photo_edits or {}).get(str(ph.get("id")))
        if not data_b64:
            continue
        raw = base64.b64decode(str(data_b64).split(",")[-1])
        if len(raw) > 12 * 1024 * 1024:
            raise ValueError("Photo is too large (max 12 MB).")
        rect = fitz.Rect(ph["bbox"])
        png = _prepare_photo_png(raw, rect.width, rect.height,
                                 make_gray=not ph.get("color", True))
        doc[ph["page"] - 1].insert_image(rect, stream=png, keep_proportion=False)
        changed += 1
    doc.save(out, garbage=3, deflate=True)
    doc.close()
    return changed


def text_layer_garbled(fields):
    """Text layer ache kintu noshto (mojibake/replacement/private-use
    character beshi) hole True — tokhon Smart OCR diye pora hobe."""
    text = "".join(str(f.get("text", "")) for f in fields or [])
    if len(text) < 20:
        return False
    bad = sum(1 for ch in text
              if ch == "\ufffd" or "\ue000" <= ch <= "\uf8ff"
              or (ord(ch) < 32 and ch not in "\n\t"))
    return bad / max(len(text), 1) > 0.08

def gemini_ocr_lines(path, pno=1, keys=None, lic=""):
    """Scan kora (image) PDF hole Gemini diye line pora — sahajjo hisebe."""
    doc = fitz.open(path); page = doc[pno - 1]
    png = page.get_pixmap(dpi=170).tobytes("png"); doc.close()
    txt = gemini_call("Read every text line on this PDF page top to bottom. "
                      "The page may be in ANY language or script in the world "
                      "(Chinese, Hindi, Arabic, Bengali, ...). Transcribe each "
                      "line EXACTLY in its original script — do not translate, "
                      "transliterate or summarise. Reply with a JSON array only: "
                      "[\"line1\",\"line2\",...] nothing else.", png,
                      keys=keys, lic=lic)
    m = re.search(r"\[.*\]", txt, re.S)
    return json.loads(m.group(0)) if m else []

def gemini_ocr_fields(path, max_pages=10, keys=None, lic="", pages=None, photos_out=None):
    """Scan kora PDF: Gemini diye protiti line + jayga (bbox) ber kore editable field banay."""
    doc = fitz.open(path)
    fields = []
    # pages dile sudhu sei page-gulo OCR hobe (mixed PDF-e chhobir page);
    # na dile ager moto prothom max_pages page.
    page_list = ([x - 1 for x in pages if 1 <= x <= len(doc)][:max_pages]
                 if pages else list(range(min(len(doc), max_pages))))
    for pno in page_list:
        page = doc[pno]
        png = page.get_pixmap(dpi=200).tobytes("png")
        txt = gemini_call(
            "Read every text line on this PDF page. The page may be in ANY "
            "language or script in the world (Chinese, Hindi, Arabic, "
            "Bengali, ...). Transcribe each line EXACTLY in its original "
            "script — do not translate or transliterate. Reply with a JSON "
            "array only, nothing else. Each item: "
            "{\"text\":\"line\",\"x0\":0,\"y0\":0,\"x1\":0,\"y1\":0,\"bold\":false} "
            "where x0,y0,x1,y1 is the line bounding box on a 0-1000 scale "
            "of page width/height. Order top to bottom, left to right "
            "(right to left for RTL scripts). ALSO: if the page has a "
            "person's portrait photo, add one item per photo: "
            "{\"type\":\"photo\",\"x0\":0,\"y0\":0,\"x1\":0,\"y1\":0} with the "
            "tight bounding box of the photo frame only (not logos, "
            "seals, stamps, signatures or background patterns).", png, keys=keys, lic=lic)
        m = re.search(r"\[.*\]", txt, re.S)
        if not m:
            doc.close()
            raise RuntimeError("Smart Scan replied, but the text list could not be read. Press Smart Scan again.")
        try:
            items = json.loads(m.group(0))
        except Exception:
            doc.close()
            raise RuntimeError("Smart Scan reply format was invalid. Press Smart Scan again.")
        W, Hh = page.rect.width, page.rect.height
        line_no = 0
        for it in items:
            if isinstance(it, str): it = {"text": it}
            if str(it.get("type", "")).lower() == "photo":
                if photos_out is not None:
                    try:
                        px0 = max(0.0, min(1000.0, float(it["x0"]))) / 1000 * W
                        py0 = max(0.0, min(1000.0, float(it["y0"]))) / 1000 * Hh
                        px1 = max(0.0, min(1000.0, float(it["x1"]))) / 1000 * W
                        py1 = max(0.0, min(1000.0, float(it["y1"]))) / 1000 * Hh
                        if px1 - px0 >= 28 and py1 - py0 >= 28:
                            photos_out.append({"page": pno + 1,
                                "bbox": [round(px0,2), round(py0,2),
                                         round(px1,2), round(py1,2)]})
                    except Exception:
                        pass
                continue
            text = str(it.get("text", "")).strip()
            if not text: continue
            line_no += 1
            try:
                x0 = max(0.0, min(1000.0, float(it.get("x0", 60)))) / 1000 * W
                y0 = max(0.0, min(1000.0, float(it.get("y0", 40 + line_no * 30)))) / 1000 * Hh
                x1 = max(x0 + 20, min(1000.0, float(it.get("x1", 940)))) / 1000 * W
                y1 = max(y0 + 8, min(1000.0, float(it.get("y1", 70 + line_no * 30)))) / 1000 * Hh
            except Exception:
                x0, y0, x1, y1 = 48, 40 + line_no * 22, W - 48, 58 + line_no * 22
            size = max(7.0, min(40.0, (y1 - y0) * 0.82))
            bold = bool(it.get("bold"))
            fields.append({
                "id": len(fields), "page": pno + 1, "line": line_no, "text": text,
                "bbox": [round(x0,2), round(y0,2), round(x1,2), round(y1,2)],
                "origin": [round(x0,2), round(y1 - size * 0.22, 2)],
                "size": round(size,2), "font": "Smart OCR", "color": 0, "flags": 16 if bold else 0,
                "bold": bold, "italic": False,
                "style": ("Bold" if bold else "Regular") + " · Smart",
                "page_w": round(W,2), "ocr": True, "source": "ocr",
            })
    doc.close()
    return bold_first(fields)

# ---------- Web UI ----------
HTML = r"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<link rel="icon" href="/pdf-editor/favicon.ico?v=1.5.4" sizes="any">
<link rel="icon" type="image/png" sizes="32x32" href="/pdf-editor/icon-32.png?v=1.5.4">
<link rel="apple-touch-icon" sizes="180x180" href="/pdf-editor/apple-touch-icon.png?v=1.5.4">
<meta name="theme-color" content="#7c3aed">
<title>SB PDF Text Editor</title><style>
*{box-sizing:border-box;font-family:'Noto Sans Bengali','Hind Siliguri',system-ui,sans-serif}
body{margin:0;min-height:100vh;color:#fff;background:
 radial-gradient(700px 500px at 88% 0%,rgba(124,58,237,.55),transparent 60%),
 radial-gradient(600px 500px at 5% 100%,rgba(8,145,178,.45),transparent 60%),
 linear-gradient(160deg,#0a0c1c,#141036 55%,#1d0f45)}
header{display:flex;align-items:center;gap:16px;padding:26px 42px 6px}
.logo{width:62px;height:62px;border-radius:17px;background:linear-gradient(135deg,#7c3aed,#db2777);
 display:grid;place-items:center;font-size:28px;font-weight:800;box-shadow:0 10px 30px rgba(219,39,119,.45)}
h1{margin:0;font-size:34px}.sub{color:#a5b4dc;margin-top:2px}
.step{margin-left:auto;border:2px solid #fbbf24;color:#fde047;border-radius:999px;padding:9px 26px;font-weight:700}
main{padding:22px 42px 46px;max-width:1760px;margin:auto}
.card{background:rgba(255,255,255,.07);border:1.5px solid rgba(167,139,250,.55);border-radius:28px;
 padding:30px;backdrop-filter:blur(8px)}
.drop{border:3px dashed #67e8f9;border-radius:22px;padding:64px 20px;text-align:center;cursor:pointer;transition:.2s}
.drop:hover,.drop.over{background:rgba(103,232,249,.1)}
.pdfbadge{width:118px;height:118px;margin:auto;border-radius:24px;background:linear-gradient(145deg,#ef4444,#b91c1c);
 display:grid;place-items:center;font-size:40px;font-weight:800;box-shadow:0 16px 40px rgba(239,68,68,.4)}
.big{font-size:36px;font-weight:800;margin:28px 0 8px}.muted{color:#a5b4dc}
.btn{border:0;cursor:pointer;color:#fff;font-weight:800;font-size:22px;border-radius:17px;padding:17px 44px;
 background:linear-gradient(90deg,#7c3aed,#db2777);box-shadow:0 12px 32px rgba(219,39,119,.4)}
.btn:hover{filter:brightness(1.12)}.btn:disabled{opacity:.5;cursor:wait}
.btn2{background:rgba(255,255,255,.12);border:1.5px solid rgba(255,255,255,.4);box-shadow:none}
.feats{display:grid;grid-template-columns:repeat(3,1fr);gap:22px;margin-top:26px}
.feat{background:rgba(255,255,255,.06);border:1px solid rgba(255,255,255,.22);border-radius:22px;padding:20px;text-align:center}
.feat b{color:#fde047;font-size:22px}.feat div{color:#becdf0;margin-top:5px}
.grid{display:grid;grid-template-columns:.8fr 1.45fr;gap:14px;align-items:start}
.pageimg{width:100%;border-radius:12px;background:#fff}
.pager{display:flex;gap:10px;align-items:center;margin:12px 0}
.pager button{background:rgba(255,255,255,.14);color:#fff;border:1px solid rgba(255,255,255,.35);
 border-radius:10px;padding:7px 16px;cursor:pointer;font-size:17px}
#fields{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:7px 10px}
.field{min-width:0}.field.wide{grid-column:span 2}
.field label{display:block;color:#94b4e6;font-size:11px;line-height:1.25;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.field input{width:100%;margin-top:2px;padding:6px 8px;font-size:13.5px;line-height:1.3;border-radius:8px;
 border:1.5px solid rgba(167,139,250,.8);background:rgba(255,255,255,.95);color:#0f172a;outline:none}
.field input.changed{border-color:#f59e0b;background:#fef9c3}
.badge{background:rgba(16,185,129,.22);border:1.5px solid #34d399;color:#6ee7b7;
 border-radius:999px;padding:6px 18px;font-weight:700}
.row{display:flex;gap:16px;align-items:center;flex-wrap:wrap}
#msg{margin:16px 0;font-size:19px;color:#fde047;min-height:26px}
.keys{display:grid;grid-template-columns:1fr 1fr;gap:12px}
.keys input{padding:12px 15px;border-radius:12px;border:1.5px solid rgba(167,139,250,.7);
 background:rgba(255,255,255,.95);color:#0f172a;font-size:16px;width:100%}
.gstatus{margin:8px 0;font-size:14px;font-weight:700;color:#fde68a}
.gstatus.connected{color:#6ee7b7}.gstatus.failed,.gstatus.no_key{color:#fca5a5}
.slotchips{display:flex;gap:7px;flex-wrap:wrap;margin-top:10px}
.slotchip{font-size:13px;font-weight:800;padding:5px 11px;border-radius:999px;border:1.5px solid rgba(255,255,255,.4);color:#cbd5e1;background:rgba(255,255,255,.08)}
.slotchip.saved{border-color:#fbbf24;color:#fde68a}
.slotchip.ok{border-color:#34d399;color:#052e22;background:#34d399}
.slotchip.bad{border-color:#f87171;color:#fff;background:rgba(239,68,68,.75)}
.scanwarn{margin:4px 0;font-size:13px;font-weight:700;color:#fde047}
.searchbox{width:100%;padding:11px 15px;border-radius:12px;border:1.5px solid rgba(103,232,249,.8);
 background:rgba(255,255,255,.95);color:#0f172a;font-size:16px;margin:4px 0 12px}
#photos{display:flex;gap:12px;flex-wrap:wrap;margin:4px 0 14px}
.photoitem{display:flex;gap:12px;align-items:center;background:rgba(255,255,255,.08);
 border:1.5px solid rgba(103,232,249,.6);border-radius:14px;padding:10px 14px}
.photoitem img{height:74px;width:auto;border-radius:8px;background:#fff}
.photoitem .plabel{font-size:13px;color:#94b4e6;line-height:1.35}
.photoitem button{background:linear-gradient(90deg,#0891b2,#7c3aed);color:#fff;border:0;
 border-radius:10px;padding:9px 16px;font-weight:800;cursor:pointer;font-size:14px}
.photoitem.changed{border-color:#f59e0b;background:rgba(245,158,11,.14)}
.hidden{display:none}details{margin-top:24px}summary{cursor:pointer;font-size:22px;font-weight:800;color:#fde047}
@media(min-width:1500px){#fields{grid-template-columns:repeat(3,minmax(0,1fr))}.field.wide{grid-column:span 2}.field.xwide{grid-column:span 3}}
@media(max-width:900px){.grid,.feats,.keys{grid-template-columns:1fr}main,header{padding-left:14px;padding-right:14px}#fields{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media(max-width:560px){#fields{grid-template-columns:1fr}.field.wide,.field.xwide{grid-column:span 1}}
</style></head><body>
<header><div class="logo">SB</div><div><h1>SB PDF Text Editor</h1>
<div class="sub" style="font-size:14px">v<span id="ver"></span> · <a href="#" id="upd" style="color:#fde047">Update</a></div></div>
<div class="step" id="step">Step 1 / 3</div><button class="btn btn2 hidden" id="logoutbtn" style="font-size:16px;padding:11px 22px" onclick="logout()">Logout</button></header>
<main>
<section id="up">
 <div class="card"><div class="drop" id="drop">
  <div class="pdfbadge">PDF</div>
  <div class="big">Drop PDF here</div>
 </div>
 <div class="gstatus gemini-status">Gemini: …</div>
 <div style="text-align:center;margin-top:28px">
  <button class="btn" onclick="document.getElementById('file').click()">Upload PDF</button>
  <input type="file" id="file" accept="application/pdf" class="hidden"></div></div>
 <details class="card" id="settings"><summary>⚙ API Keys</summary>
  <div id="legacylock" class="hidden">
   <div class="row" style="margin-top:12px"><button class="btn" onclick="claimLegacy()">Import Old Keys</button>
   <span id="legacymsg" class="muted"></span></div>
  </div>
  <div id="keyarea">
  <div class="gstatus gemini-status with-chips">Gemini: …</div>
  <div class="keys" id="keys"></div>
  <div class="row" style="margin-top:16px"><button class="btn" onclick="saveKeys()">Save</button>
  <button class="btn btn2" onclick="testKeys()">Key Test</button>
  <span id="keymsg" class="muted"></span></div></div>
  <p class="muted" style="margin-top:22px">GitHub Token</p>
  <div class="keys"><input id="ghtoken" type="password" placeholder="Paste GitHub token"></div>
  <div class="row" style="margin-top:12px"><button class="btn" onclick="saveToken()">Save</button>
  <span id="tokenmsg" class="muted"></span></div></details>
</section>
<section id="ed" class="hidden">
 <div id="msg"></div>
 <div class="row" style="margin:14px 0">
  <button class="btn btn2" id="backbtn" onclick="goBack()">⬅ Back</button>
  <button class="btn" id="savebtn" onclick="save()">Save</button></div>
 <div class="grid">
  <div class="card"><div class="row"><b style="font-size:18px">Preview</b></div>
   <div class="pager"><button onclick="setPage(cur-1)">◀ Prev</button>
   <span id="pinfo"></span><button onclick="setPage(cur+1)">Next ▶</button></div>
   <img class="pageimg" id="pimg" alt="PDF page"></div>
  <div class="card" style="padding:16px"><div class="row"><b style="font-size:18px">Text</b>
   <span class="badge" id="count"></span></div>
   <div class="scanwarn hidden" id="scanwarn"></div>
   <input class="searchbox" id="fieldsearch" type="search" placeholder="Search" oninput="filterFields()">
   <div class="row" style="margin-bottom:14px">
    <button class="btn btn2" style="font-size:17px;padding:11px 24px" id="gbtn" onclick="geminiScan()">Smart Scan</button>
    <button class="btn btn2" style="font-size:15px;padding:11px 18px" onclick="testKeys()">Key Test</button>
    <button class="btn btn2" style="font-size:15px;padding:11px 18px" id="orderbtn" onclick="toggleOrder()">Page Order</button>
    <span class="muted" id="gmsg"></span></div>
   <div class="gstatus gemini-status">Gemini: …</div>
   <div id="photobox" class="hidden"><b style="font-size:16px">Photo</b>
    <div id="photos"></div></div>
   <div id="fields"></div>
  </div>
 </div>
 <div class="row" style="margin:18px 0">
  <button class="btn btn2" onclick="goBack()">⬅ Back</button>
  <button class="btn" onclick="save()">Save</button></div>
</section></main>
<script>
let S=null,cur=0,orderMode='bold',photoEdits={};
const bn=n=>String(n);
let geminiState='';
function showGeminiStatus(st){
 if(!st||!st.message_bn)return;
 geminiState=st.state||'';
 document.querySelectorAll('.gemini-status').forEach(el=>{
  const chipsBox=el.classList.contains('with-chips');
  el.className='gstatus gemini-status '+(st.state||'')+(chipsBox?' with-chips':'');
  let chips='';
  if(chipsBox&&st.slots_saved){chips='<div class="slotchips">'+st.slots_saved.map((saved,i)=>{
   let cls='slotchip'+(saved?' saved':'');
   if(st.state==='connected'&&st.slot===i+1)cls+=' ok';
   if(st.state==='failed'&&st.slot===i+1)cls+=' bad';
   return `<span class="${cls}">${i+1}${saved?' ✓':''}</span>`;}).join('')+'</div>';}
  el.innerHTML=st.message_bn+chips;});
}
function showScanReport(r){
 const el=document.getElementById('scanwarn');if(!el)return;
 const suspect=r&&r.image_text_suspected_pages&&r.image_text_suspected_pages.length;
 if(suspect){el.textContent='⚠ Image text may exist — Smart Scan';el.classList.remove('hidden');}
 else{el.textContent='';el.classList.add('hidden');}
}
function filterFields(){
 const q=(document.getElementById('fieldsearch').value||'').trim().toLowerCase();
 let shown=0;
 document.querySelectorAll('#fields .field').forEach(d=>{
  const hit=!q||(d.title||'').toLowerCase().includes(q);
  d.style.display=hit?'':'none';if(hit)shown++;});
 if(S)document.getElementById('count').textContent=q?(bn(shown)+' / '+bn(S.fields.length)+' lines'):(bn(S.fields.length)+' lines');
}
fetch('api/version').then(r=>r.json()).then(d=>{document.getElementById('ver').textContent=d.version;
 if(d.web){document.getElementById('upd').style.display='none';document.getElementById('logoutbtn').classList.remove('hidden');
}}).catch(()=>{});
async function saveToken(){const t=document.getElementById('ghtoken').value.trim();
 if(!t){document.getElementById('tokenmsg').textContent='Enter token first';return}
 const r=await(await fetch('api/github-token',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({token:t})})).json();
 document.getElementById('ghtoken').value='';
 document.getElementById('tokenmsg').textContent=r.ok?'✅ Saved':'Save failed: '+(r.error||'');}
document.getElementById('upd').onclick=async e=>{e.preventDefault();e.target.textContent='Checking...';
 try{const d=await(await fetch('api/update-check')).json();
  if(d.error){alert('Update check failed: '+d.error+'\n\nSave a GitHub token in Settings below, then click again.');}
  else if(!d.update_available){alert('You are on the latest version: '+d.current);}
  else if(confirm('New update: '+d.latest+' (current '+d.current+')\nUpdate now?')){
   e.target.textContent='Updating...';
   const r=await(await fetch('api/update',{method:'POST',headers:{'Content-Type':'application/json'},body:'{}'})).json();
   alert(r.ok?('✅ Updated: '+r.current+' → '+r.latest+'\nRestart the software.'):('Update failed: '+(r.error||'Unknown error')));}}
 catch(err){alert('Update check failed: '+err)}
 e.target.textContent='Update';};
const drop=document.getElementById('drop'),file=document.getElementById('file');
['dragover','dragenter'].forEach(e=>drop.addEventListener(e,ev=>{ev.preventDefault();drop.classList.add('over')}));
['dragleave','drop'].forEach(e=>drop.addEventListener(e,ev=>{ev.preventDefault();drop.classList.remove('over')}));
drop.addEventListener('drop',ev=>{const f=ev.dataTransfer.files[0];if(f)upload(f)});
drop.addEventListener('click',()=>file.click());
file.addEventListener('change',()=>{if(file.files[0])upload(file.files[0])});
async function upload(f){
 if(!f.name.toLowerCase().endsWith('.pdf')){alert('PDF files only');return}
 document.querySelector('#up .big').textContent='Scanning…';
 const b64=await new Promise(r=>{const fr=new FileReader();fr.onload=()=>r(fr.result.split(',')[1]);fr.readAsDataURL(f)});
 const res=await fetch('api/upload',{method:'POST',headers:{'Content-Type':'application/json'},
  body:JSON.stringify({name:f.name,data:b64})});
 S=await res.json();
 if(S.error){alert(S.error);location.reload();return}
 document.getElementById('up').classList.add('hidden');
 document.getElementById('ed').classList.remove('hidden');
 document.getElementById('step').textContent='Step 2 / 3';
 document.getElementById('count').textContent=bn(S.fields.length)+' lines';
 showGeminiStatus(S.gemini_status);showScanReport(S.scan_report);
 if(S.gemini_error)document.getElementById('msg').textContent='⚠ '+S.gemini_error;
 else if(S.gemini_used)document.getElementById('msg').textContent='';
 else if(!S.fields.length)document.getElementById('msg').textContent=
  '⚠ No text found — press Smart Scan';
 else document.getElementById('msg').textContent='';
 photoEdits={};renderPhotos();renderFields();setPage(0);
}
function goBack(){
 const changed=[...document.querySelectorAll('#fields input.changed')].length+Object.keys(photoEdits).length;
 if(changed&&!confirm('You changed '+bn(changed)+' lines without saving. Go back and lose them?'))return;
 S=null;cur=0;photoEdits={};
 document.getElementById('ed').classList.add('hidden');
 document.getElementById('up').classList.remove('hidden');
 document.getElementById('step').textContent='Step 1 / 3';
 document.getElementById('msg').textContent='';
 document.getElementById('fields').innerHTML='';document.getElementById('photos').innerHTML='';document.getElementById('photobox').classList.add('hidden');
 document.getElementById('gmsg').textContent='';
 showScanReport(null);const fs=document.getElementById('fieldsearch');if(fs)fs.value='';
 document.querySelector('#up .big').textContent='Drop PDF here';
 file.value='';
 window.scrollTo({top:0,behavior:'smooth'});
}
function toggleOrder(){
 orderMode=orderMode==='bold'?'page':'bold';
 document.getElementById('orderbtn').textContent=orderMode==='bold'?'Page Order':'Bold First';
 renderFields();filterFields();
}
function renderFields(){
 const box=document.getElementById('fields');
 const edits={};box.querySelectorAll('input').forEach(i=>edits[i.dataset.id]=i.value);
 box.innerHTML='';
 const list=orderMode==='page'?[...S.fields].sort((a,b)=>a.page-b.page||(a.line||0)-(b.line||0)||a.bbox[1]-b.bbox[1]||a.bbox[0]-b.bbox[0]):S.fields;
 list.forEach(f=>{
  const d=document.createElement('div');d.className='field'+((f.text||'').length>70?' wide xwide':(f.text||'').length>34?' wide':'');d.title=f.text||'';
  const src=f.source==='ocr'?' · ✨ Smart OCR':(f.source&&f.source!=='text'?' · Extra found':'');
  d.innerHTML=`<label>Page ${bn(f.page)} — Line ${bn(f.line||f.id+1)} · <b>${f.style||''}</b> · ${f.font} · ${bn(f.size)}pt${src}</label>`;
  const i=document.createElement('input');i.value=(f.id in edits?edits[f.id]:f.text);i.dataset.id=f.id;
  if(i.value!==f.text)i.classList.add('changed');
  if(f.bold)i.style.fontWeight='800'; if(f.italic)i.style.fontStyle='italic';
  i.oninput=()=>i.classList.toggle('changed',i.value!==f.text);
  i.onfocus=()=>setPage(f.page-1);
  d.appendChild(i);box.appendChild(d);});
}
function renderPhotos(){
 const box=document.getElementById('photos'),wrap=document.getElementById('photobox');
 const list=(S&&S.photos)||[];
 wrap.classList.toggle('hidden',!list.length);box.innerHTML='';
 list.forEach(ph=>{
  const d=document.createElement('div');
  d.className='photoitem'+(photoEdits[ph.id]?' changed':'');
  const img=document.createElement('img');img.alt='Photo';
  img.src=photoEdits[ph.id]||ph.thumb||'';
  const info=document.createElement('div');
  info.innerHTML=`<div class="plabel">Page ${bn(ph.page)} · ${ph.color?'Color':'Black &amp; white'}<br>${photoEdits[ph.id]?'✅ New photo ready':'Same size &amp; frame'}</div>`;
  const btn=document.createElement('button');btn.type='button';
  btn.textContent=photoEdits[ph.id]?'Change Again':'Upload New Photo';
  const inp=document.createElement('input');inp.type='file';
  inp.accept='image/*';inp.className='hidden';
  btn.onclick=()=>inp.click();
  inp.onchange=()=>{
   const f=inp.files[0];if(!f)return;
   if(f.size>12*1024*1024){alert('Photo is too large (max 12 MB).');return}
   const fr=new FileReader();
   fr.onload=()=>{photoEdits[ph.id]=fr.result;renderPhotos();};
   fr.readAsDataURL(f);};
  d.appendChild(img);d.appendChild(info);d.appendChild(btn);d.appendChild(inp);
  box.appendChild(d);});
}
function setPage(p){
 if(!S||p<0||p>=S.pages.length)return;cur=p;
 document.getElementById('pimg').src=S.pages[p].img;
 document.getElementById('pinfo').textContent='Page '+bn(p+1)+' / '+bn(S.pages.length);
}
async function save(){
 const edits={};document.querySelectorAll('#fields input').forEach(i=>edits[i.dataset.id]=i.value);
 const btn=document.getElementById('savebtn');btn.disabled=true;
 const t0=Date.now();btn.textContent='Saving… 0s';
 const tick=setInterval(()=>{btn.textContent='Saving… '+Math.round((Date.now()-t0)/1000)+'s';},1000);
 let r;
 try{
  const ctl=new AbortController();const killer=setTimeout(()=>ctl.abort(),120000);
  const res=await fetch('api/save',{method:'POST',headers:{'Content-Type':'application/json'},
   body:JSON.stringify({job:S.job,edits,photos:photoEdits}),signal:ctl.signal});
  clearTimeout(killer);
  r=await res.json().catch(()=>({error:'Save failed: the editor gave an unreadable reply. Press Save again to retry.'}));
 }catch(e){
  r={error:(e.name==='AbortError'
    ? 'Save timed out after 120 seconds. Your edits are still here - press Save again to retry. If it keeps timing out, the PDF may be very large or damaged; try a smaller copy.'
    : 'Save failed: could not reach the editor ('+e.message+'). Press Save again to retry.')};
 }finally{clearInterval(tick);btn.disabled=false;btn.textContent='Save';}
 if(r.error){document.getElementById('msg').innerHTML='❌ '+r.error;alert(r.error);return}
 document.getElementById('step').textContent='Step 3 / 3';
 document.getElementById('msg').innerHTML=
  `✅ Saved.`+
  (r.saved_to?` <b>${r.saved_to}</b>`:'')+
  ` <a style="color:#6ee7b7;font-weight:800" href="${r.url}" download="${r.filename||'input.pdf'}">Download</a>`;
 if(!r.saved_to){const a=document.createElement('a');a.href=r.url;a.download=r.filename||'input.pdf';document.body.appendChild(a);a.click();a.remove();}
}
async function claimLegacy(){
 const r=await(await fetch('api/keys/claim-legacy',{method:'POST',headers:{'Content-Type':'application/json'},
  body:'{}'})).json();
 if(r.ok){document.getElementById('legacymsg').textContent='✅ Imported';showGeminiStatus(r.gemini_status);loadKeys();}
 else document.getElementById('legacymsg').textContent='⚠ '+(r.error||'Import failed');}
async function testKeys(){
 const km=document.getElementById('keymsg'),gm=document.getElementById('gmsg');
 if(km)km.textContent='Testing…';
 if(gm)gm.textContent='Testing keys…';
 try{
  const r=await(await fetch('api/keys/test',{method:'POST',headers:{'Content-Type':'application/json'},body:'{}'})).json();
  showGeminiStatus(r);
  const msg=r.message_bn||(r.ok?'API Key: ✓':'API Key: Not connected');
  if(km)km.textContent=msg; if(gm)gm.textContent=msg;
 }catch(e){const m='⚠ Test failed: '+e;if(km)km.textContent=m;if(gm)gm.textContent=m;}}
async function geminiScan(){
 const b=document.getElementById('gbtn');b.disabled=true;
 document.getElementById('gmsg').textContent='Scanning…';
 try{
  const r=await(await fetch('api/gemini-scan',{method:'POST',headers:{'Content-Type':'application/json'},
   body:JSON.stringify({job:S.job})})).json();
  showGeminiStatus(r.gemini_status);
  if(r.error){document.getElementById('gmsg').textContent='⚠ '+r.error;}
  else{S.fields=r.fields;S.scan_report=r.scan_report;
   if(r.photos){S.photos=r.photos;photoEdits={};renderPhotos();}
   document.getElementById('count').textContent=bn(S.fields.length)+' lines';
   showScanReport(r.scan_report);renderFields();filterFields();
   document.getElementById('gmsg').textContent='✅ Done · '+bn(S.fields.length)+' lines';}
 }catch(e){document.getElementById('gmsg').textContent='⚠ Scan failed: '+e}
 b.disabled=false;}
async function loadKeys(){
 const res=await fetch('api/keys');
 if(res.status===401){location.reload();return}
 const r=await res.json();
 showGeminiStatus(r.gemini_status);
 document.getElementById('legacylock').classList.toggle('hidden',!r.legacy_available);
 const box=document.getElementById('keys');
 box.innerHTML='';r.masked.forEach((m,i)=>{
  const inp=document.createElement('input');inp.type='password';
  inp.placeholder='Slot '+(i+1)+(m?'  ✓':'');
  inp.dataset.i=i;box.appendChild(inp);});
}
async function saveKeys(){
 const keys=[...document.querySelectorAll('#keys input')].map(i=>i.value);
 const r=await(await fetch('api/keys',{method:'POST',headers:{'Content-Type':'application/json'},
  body:JSON.stringify({keys})})).json();
 showGeminiStatus(r.gemini_status);
 document.getElementById('keymsg').textContent=r.ok?'✅ Saved':'⚠ '+(r.error||'Error');
 if(r.ok)loadKeys();
}
async function logout(){await fetch('api/license/logout',{method:'POST',headers:{'Content-Type':'application/json'},body:'{}'});location.reload();}
loadKeys();
</script></body></html>"""

# ---------- Anti-copy (frontend) ----------
# Right-click / view-source shortcut bondho + minified HTML pathano hoy.
# Sotyo sima: browser-e HTML/JS jetei hoy, tai determined keu network theke
# nite parbe; asol surakkha server-side code + license gate (code kokhono
# browser-e jay na, Gemini key-o server-ei thake).
_ANTI_COPY = """<script>
document.addEventListener('contextmenu',e=>e.preventDefault());
document.addEventListener('keydown',e=>{
 const k=(e.key||'').toLowerCase();
 if(k==='f12'||((e.ctrlKey||e.metaKey)&&(k==='u'||k==='s'))||
    ((e.ctrlKey||e.metaKey)&&e.shiftKey&&['i','j','c'].includes(k))){
  e.preventDefault();e.stopPropagation();return false}});
document.addEventListener('dragstart',e=>{if(e.target.tagName==='IMG')e.preventDefault()});
</script><style>body{-webkit-user-select:none;user-select:none}input,textarea{-webkit-user-select:text;user-select:text}</style>"""

def minify_html(html):
    """Served HTML chhoto/obscure kora: line-er ager faka jayga + khali line bad."""
    out = "\n".join(line.strip() for line in html.splitlines() if line.strip())
    return out.replace("</body>", _ANTI_COPY + "</body>")

JOBS = {}

def display_name(raw, fallback="input.pdf"):
    """User-er deya nam sudhu dekhanor/download-er jonno; disk-e kokhono ei nam na.
    Space/Bangla/() thakle ager version-e download URL venge 'file nai' asto."""
    name = Path(str(raw or fallback).replace("\\", "/")).name
    name = re.sub(r"[\x00-\x1f\x7f]", "", name).strip().strip(".")
    if not name:
        name = fallback
    if not name.lower().endswith(".pdf"):
        name += ".pdf"
    return name[:150]

def unique_path(folder, name):
    p = folder / name
    stem, suffix = p.stem, p.suffix
    n = 1
    while p.exists():
        p = folder / f"{stem} ({n}){suffix}"; n += 1
    return p

def copy_to_downloads(src, name):
    """Desktop window-e browser download na thakleo file jeno Downloads-e pay."""
    try:
        folder = Path.home() / "Downloads"
        folder.mkdir(parents=True, exist_ok=True)
        dest = unique_path(folder, display_name(name))
        shutil.copyfile(src, dest)
        return dest.name
    except Exception:
        return ""

class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def send_json(self, obj, code=200):
        b = json.dumps(obj).encode()
        self.send_response(code); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def cookie_val(self, name):
        m = re.search(r"(?:^|;\s*)" + name + r"=([A-Za-z0-9_\-]+)",
                      self.headers.get("Cookie", ""))
        return m.group(1) if m else ""
    def lic_id(self):
        """Ei session kon license-er — Gemini key sudhu tar-i hobe."""
        if not WEB_MODE:
            return "desktop"
        raw = self.cookie_val("sbpdf_device")
        device = hashlib.sha256(("sbpdf|" + raw).encode()).hexdigest()[:32] if raw else ""
        return license_session_lic(self.cookie_val("sbpdf_license"), device)
    def is_licensed(self):
        if not WEB_MODE:
            return True  # nijer computer-e license gate nai
        return bool(self.lic_id())
    def need_license(self):
        if self.is_licensed(): return False
        self.send_json({"ok": False, "error": "Login with your Studio Keys license key first."}, 401)
        return True
    def device_id(self):
        raw = self.cookie_val("sbpdf_device")
        if not raw:
            raw = secrets.token_urlsafe(24)
            self._new_device_cookie = raw
        return hashlib.sha256(("sbpdf|" + raw).encode()).hexdigest()[:32]
    def body_json(self):
        n = int(self.headers.get("Content-Length", 0))
        if n > 45 * 1024 * 1024:
            raise ValueError("File too large (max about 30 MB PDF). Use a smaller file.")
        return json.loads(self.rfile.read(n) or b"{}")
    def route(self):
        path = self.path.split("?", 1)[0]
        if path.startswith(BASE_PATH + "/"):
            path = path[len(BASE_PATH):]
        elif path == BASE_PATH:
            path = "/"
        return path
    def do_GET(self):
        self.path = self.route()
        if self.path in ("/", "/index.html"):
            if WEB_MODE and not self.is_licensed():
                b = minify_html(LOGIN_HTML).encode(); self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                if not self.cookie_val("sbpdf_device"):
                    self.send_header("Set-Cookie",
                        f"sbpdf_device={secrets.token_urlsafe(24)}; Path={BASE_PATH}/; "
                        f"HttpOnly; SameSite=Lax; Max-Age={365*86400}"
                        + ("; Secure" if self.headers.get("X-Forwarded-Proto") == "https" else ""))
                self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
                return
            b = minify_html(HTML).encode(); self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
        elif self.path in ("/favicon.ico", "/icon-32.png", "/icon-192.png",
                           "/icon-512.png", "/apple-touch-icon.png"):
            # Browser tab icon — login page-eo dekhate hobe, tai license chara public.
            f = ROOT / "icons" / self.path.lstrip("/")
            if f.is_file():
                b = f.read_bytes(); self.send_response(200)
                self.send_header("Content-Type",
                    "image/x-icon" if f.suffix == ".ico" else "image/png")
                self.send_header("Cache-Control", "public, max-age=86400")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Content-Length", str(len(b))); self.end_headers()
                self.wfile.write(b)
            else:
                self.send_json({"error": "not found"}, 404)
        elif self.path in ("/assets/girl-face-v3.bin", "/assets/girl-diffuse-v3.webp"):
            # Login background point-cloud assets (copied from Page Agent) —
            # login page-e lagbe, tai license chara public, cache soho.
            f = ROOT / "assets" / self.path.rsplit("/", 1)[-1]
            if f.is_file():
                b = f.read_bytes(); self.send_response(200)
                self.send_header("Content-Type",
                    "application/octet-stream" if f.suffix == ".bin" else "image/webp")
                self.send_header("Cache-Control", "public, max-age=604800")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Content-Length", str(len(b))); self.end_headers()
                self.wfile.write(b)
            else:
                self.send_json({"error": "not found"}, 404)
        elif self.path == "/api/version":
            self.send_json({"version": VERSION, "web": WEB_MODE,
                            "licensed": self.is_licensed(),
                            "gemini_ready": any(load_keys(self.lic_id())) if self.is_licensed() else False,
                            "gemini_status": gemini_status(self.lic_id()) if self.is_licensed() else None})
        elif self.path == "/api/update-check":
            if WEB_MODE:
                self.send_json({"current": VERSION, "latest": VERSION,
                                "update_available": False, "error": "website version"}); return
            try:
                import updater
                self.send_json(updater.check())
            except Exception as e:
                self.send_json({"current": VERSION, "latest": None,
                                "update_available": False, "error": str(e)[:200]})
        elif self.path == "/api/keys":
            if self.need_license(): return
            _keys = load_keys(self.lic_id())
            self.send_json({
                # Key-er kono ongsho dekhano hobe na — sudhu slot-e ache kina.
                "masked": ["Saved" if k else "" for k in _keys],
                "slots_saved": [bool(k) for k in _keys],
                "gemini_status": gemini_status(self.lic_id(), _keys),
                "legacy_available": legacy_available_for(self.lic_id())})
        elif self.path.startswith("/download/"):
            if self.need_license(): return
            # URL-e sudhu job id thake (nam na), tai space/Bangla name-eo vangbe na.
            # Purano link (file-er nam) eleo unquote kore khuje neya hoy.
            key = unquote(self.path[10:].split("?", 1)[0]).strip("/")
            job = JOBS.get(key, {})
            candidates = []
            if re.fullmatch(r"[0-9a-f]{6,32}", key):
                candidates.append(PROJECTS / f"{key}-output.pdf")
            candidates.append(PROJECTS / Path(key).name)
            p = next((c for c in candidates if c.is_file()), None)
            if p is not None:
                name = display_name(job.get("name") or job.get("out_name") or "input.pdf")
                ascii_name = re.sub(r"[^\x20-\x7e]", "_", name).replace('"', "_")
                b = p.read_bytes(); self.send_response(200)
                self.send_header("Content-Type", "application/pdf")
                self.send_header("Content-Disposition",
                    f"attachment; filename=\"{ascii_name}\"; "
                    f"filename*=UTF-8''{quote(name)}")
                self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
                # Temp auto-clean: processed output temp deleted after
                # download (saved copy in Downloads stays; Save again
                # regenerates it). Input stays for further edits.
                if p.name.endswith("-output.pdf"):
                    try: p.unlink()
                    except Exception: pass
            else:
                self.send_json({"error": "File not found. Click Save again, or upload the PDF again."}, 404)
        else: self.send_json({"error": "not found"}, 404)
    def do_POST(self):
        self.path = self.route()
        try:
            data = self.body_json()
            if self.path == "/api/license/login":
                if not WEB_MODE:
                    self.send_json({"ok": True}); return
                ip = self.headers.get("X-Real-IP") or self.client_address[0]
                cnt, start = _license_fails.get(ip, (0, time.time()))
                if time.time() - start > 900: cnt, start = 0, time.time()
                if cnt >= 8:
                    self.send_json({"ok": False, "error": "Too many wrong keys. Try again in 15 minutes."}, 429); return
                device = self.device_id()
                ok, reason = license_key_ok(data.get("key", ""), device, ip)
                if not ok:
                    _license_fails[ip] = (cnt + 1, start)
                    self.send_json({"ok": False, "error": reason}, 401); return
                _license_fails.pop(ip, None)
                token = license_session_create(license_id_of(data.get("key", "")), device, ip)
                b = json.dumps({"ok": True}).encode()
                self.send_response(200); self.send_header("Content-Type", "application/json")
                secure = "; Secure" if self.headers.get("X-Forwarded-Proto") == "https" else ""
                if getattr(self, "_new_device_cookie", ""):
                    self.send_header("Set-Cookie",
                        f"sbpdf_device={self._new_device_cookie}; Path={BASE_PATH}/; "
                        f"HttpOnly; SameSite=Lax; Max-Age={365*86400}" + secure)
                self.send_header("Set-Cookie",
                    f"sbpdf_license={token}; Path={BASE_PATH}/; HttpOnly; SameSite=Lax; "
                    f"Max-Age={LICENSE_SESSION_DAYS*86400}" + secure)
                self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
            elif self.path == "/api/license/logout":
                license_session_delete(self.cookie_val("sbpdf_license"))
                b = json.dumps({"ok": True}).encode()
                self.send_response(200); self.send_header("Content-Type", "application/json")
                self.send_header("Set-Cookie",
                    f"sbpdf_license=; Path={BASE_PATH}/; HttpOnly; SameSite=Lax; Max-Age=0")
                self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
            elif WEB_MODE and self.path in ("/api/github-token", "/api/update"):
                self.send_json({"ok": False, "error": "This setting is disabled on the website."}, 403)
            elif self.path == "/api/github-token":
                tok = str(data.get("token", "")).strip()
                if not tok: self.send_json({"ok": False, "error": "token khali"}); return
                (ROOT / ".github-token").write_text(tok, encoding="utf-8")
                self.send_json({"ok": True})
            elif self.path == "/api/update":
                import updater
                self.send_json(updater.update_with_result())
            elif self.path == "/api/keys/test":
                if self.need_license(): return
                # Manual test click = cooldown bypass kore asol test
                # (slot porpor, prothom success-e thambe). '(None)' ar na.
                result = test_gemini_keys(self.lic_id())
                self.send_json(result)
            elif self.path == "/api/autofill-map":
                if self.need_license(): return
                if not any(load_keys(self.lic_id())):
                    self.send_json({"ok": False, "code": "no_gemini_key",
                        "error": "No API Key saved. Add your API Key in API Key Settings. Basic matching and manual fill still work without it."}, 400); return
                profile, fields = sanitize_autofill_input(
                    data.get("profile"), data.get("fields"))
                if not profile or not fields:
                    self.send_json({"ok": False, "code": "no_input",
                        "error": "No PDF data or form fields found. Upload a PDF, then open the extension on the form page."}, 400); return
                profile, address_note = verify_address_grounded(
                    profile, lic=self.lic_id())
                try:
                    mapping = gemini_autofill_map(profile, fields, lic=self.lic_id())
                except Exception as e:
                    self.send_json({"ok": False, "code": "gemini_failed",
                        "error": "Smart matching failed (" + str(e)[:160] + "). Basic matching and manual fill still work — test your key in Settings."}, 502); return
                self.send_json({"ok": True, "gemini_used": True,
                                "mapping": mapping,
                                "address_note": address_note,
                                "verified_profile": profile})
            elif self.path == "/api/classify-lines":
                if self.need_license(): return
                if not any(load_keys(self.lic_id())):
                    self.send_json({"ok": False, "code": "no_gemini_key",
                        "error": "No API Key — basic labels only."}, 400); return
                lines = sanitize_classify_input(data.get("lines"))
                if not lines:
                    self.send_json({"ok": False, "code": "no_input",
                        "error": "No scanned lines found."}, 400); return
                try:
                    doc = gemini_classify_lines(lines, lic=self.lic_id())
                except Exception as e:
                    self.send_json({"ok": False, "code": "gemini_failed",
                        "error": "Smart labeling failed (" + str(e)[:160] + ") — basic labels only."}, 502); return
                self.send_json({"ok": True, "gemini_used": True,
                                "labels": doc["labels"],
                                "profile": doc["profile"],
                                "document_type": doc["document_type"]})
            elif self.path == "/api/gemini-scan":
                if self.need_license(): return
                job_id = str(data.get("job", ""))
                job = JOBS.get(job_id)
                if not job or not Path(job["src"]).is_file():
                    self.send_json({"error": "Previous upload not found. Upload the PDF again."}, 404); return
                if not any(load_keys(self.lic_id())):
                    self.send_json({"error": "⚪ No API Key on your license. Go back, add your key in Settings, then press Key Test.",
                                    "gemini_status": gemini_status(self.lic_id())}, 400); return
                ocr_photos = []
                try:
                    ocr = gemini_ocr_fields(job["src"], keys=load_keys(self.lic_id()),
                                            lic=self.lic_id(),
                                            photos_out=ocr_photos)
                except Exception as e:
                    self.send_json({"error": str(e)[:400],
                                    "gemini_status": gemini_status(self.lic_id())}, 502); return
                if not ocr:
                    self.send_json({"error": "Smart Scan found no text in this PDF.",
                                    "gemini_status": gemini_status(self.lic_id())}, 422); return
                # Asol text field muche na fele OCR-er notun lekha jog kora
                fields, added = merge_ocr_fields(job.get("fields") or [], ocr)
                job["fields"] = fields
                _old = job.get("scan_report") or {}
                report = scan_report(fields, len(job.get("pages") or []) or
                                     max([f["page"] for f in fields], default=1),
                                     ocr_added=added,
                                     fallback_count=_old.get("fallback_fields", 0),
                                     words_total=_old.get("text_words_total", 0),
                                     words_uncovered=_old.get("text_words_fallback_added", 0))
                job["scan_report"] = report
                photos = detect_photos(job["src"], ocr_photos)
                job["photos"] = photos
                self.send_json({"fields": fields, "gemini_used": True,
                                "photos": photos,
                                "ocr_added": added, "scan_report": report,
                                "gemini_status": gemini_status(self.lic_id())})
            elif self.path == "/api/keys":
                if self.need_license(): return
                merged = merge_keys(load_keys(self.lic_id()), data.get("keys", []))
                save_keys(merged, self.lic_id())
                self.send_json({"ok": True,
                                "gemini_status": gemini_status(self.lic_id(), merged)})
            elif self.path == "/api/keys/claim-legacy":
                # Ager global key sudhu malik-er license-i ante parbe
                # (.legacy-owner-e bandha). Admin password nai — license
                # login-i porichoy. Onno license kokhono pabe na.
                if self.need_license(): return
                if not WEB_MODE or not any(load_legacy_keys()):
                    self.send_json({"ok": False, "error": "No old keys to import."}, 400); return
                if not legacy_available_for(self.lic_id()):
                    self.send_json({"ok": False, "error": "Old keys can only be imported to the owner license."}, 403); return
                legacy, merged = load_legacy_keys(), load_keys(self.lic_id())
                for k in legacy:
                    if k and k not in merged:
                        if "" not in merged:
                            self.send_json({"ok": False, "error": "All 10 slots are full. Clear one slot and try again."}, 400); return
                        merged[merged.index("")] = k
                save_keys(merged, self.lic_id())
                clear_legacy_keys()
                self.send_json({"ok": True,
                                "gemini_status": gemini_status(self.lic_id(), merged)})
            elif self.path == "/api/upload":
                if self.need_license(): return
                cleanup_projects(max_age_sec=1800)
                job = uuid.uuid4().hex[:16]
                name = display_name(data.get("name", "input.pdf"))
                # Disk-e sudhu nirapod job-id nam; user-er nam alada kore rakha hoy.
                src = PROJECTS / f"{job}-input.pdf"
                src.write_bytes(base64.b64decode(data["data"]))
                fields, pages, report = scan_pdf_with_report(str(src))
                ocr_photos = []
                gemini_used, gemini_error, ocr_added = False, "", 0
                suspect = report["image_text_suspected_pages"]
                garbled = report["garbled"]
                # v1.5.2: back to v1.5.0 scan behavior (Sourav order
                # 2026-12-21) — slower but better result, small text
                # captured. Suspect pages (big image >=12%) auto Gemini
                # OCR on upload even with a text layer.
                # Mixed PDF-eo chhobir lekha jeno na haray: suspect page OCR.
                # Text pray na thakle / garbled hole sob page (max 10).
                if len(fields) < 3 or garbled:
                    ocr_pages = list(range(1, min(len(pages), 10) + 1))
                else:
                    ocr_pages = suspect[:10]
                if ocr_pages and any(load_keys(self.lic_id())):
                    try:
                        ocr = gemini_ocr_fields(str(src), keys=load_keys(self.lic_id()),
                                                lic=self.lic_id(), pages=ocr_pages,
                                                photos_out=ocr_photos)
                        if garbled and ocr:
                            keep = [f for f in fields if f["page"] not in ocr_pages]
                            fields, ocr_added = merge_ocr_fields(keep, ocr)
                            gemini_used = True
                        elif ocr:
                            fields, ocr_added = merge_ocr_fields(fields, ocr)
                            gemini_used = ocr_added > 0
                        report = scan_report(
                            fields, len(pages),
                            [] if gemini_used else suspect,
                            report["outlined_suspected_pages"],
                            report["fallback_fields"],
                            words_total=report.get("text_words_total", 0),
                            words_uncovered=report.get("text_words_fallback_added", 0),
                            ocr_added=ocr_added,
                            ocr_done_pages=ocr_pages if ocr else [])
                    except Exception as e:
                        # Nirobe fail na — karon user-ke dekhano hobe
                        gemini_error = str(e)[:400]
                elif ocr_pages:
                    pass  # UI-te ek line scanwarn-i jothesto, duplicate na
                photos = detect_photos(str(src), ocr_photos)
                JOBS[job] = {"src": str(src), "fields": fields, "name": name,
                             "pages": pages, "scan_report": report,
                             "photos": photos}
                self.send_json({"job": job, "fields": fields, "pages": pages,
                                "photos": photos,
                                "gemini_used": gemini_used,
                                "gemini_error": gemini_error,
                                "scan_report": report,
                                "gemini_status": gemini_status(self.lic_id())})
            elif self.path == "/api/save":
                if self.need_license(): return
                job_id = str(data.get("job", ""))
                job = JOBS.get(job_id)
                if not job or not Path(job["src"]).is_file():
                    self.send_json({"error": "Previous upload not found. Upload the PDF again."}, 404)
                    return
                out_name = display_name(job["name"])  # download-e hubehu asol file-er nam, -edited jog hobe na
                out = PROJECTS / f"{job_id}-output.pdf"  # disk-e sudhu job-id nam (bhitore), download nam alada
                tmp_out = PROJECTS / f"{job_id}-output.tmp.pdf"
                # Save never calls the AI/API, so an exhausted quota cannot
                # block it. It runs with a hard timeout so the page can
                # never sit on "Saving..." forever.
                import concurrent.futures as _cf
                _timeout = float(os.environ.get("SB_PDF_SAVE_TIMEOUT", "110"))
                try:
                    with _cf.ThreadPoolExecutor(max_workers=1) as _ex:
                        changed = _ex.submit(
                            save_pdf, job["src"], job["fields"],
                            data.get("edits", {}), str(tmp_out),
                            photos=job.get("photos") or [],
                            photo_edits=data.get("photos") or {},
                        ).result(timeout=_timeout)
                except _cf.TimeoutError:
                    self.send_json({"error": "Save timed out. Your edits are still in the page - press Save again to retry. "
                                             "If it keeps timing out, the PDF may be very large or damaged; try a smaller copy."}, 504)
                    return
                except Exception as _e:
                    self.send_json({"error": "Save failed: " + str(_e)[:200] + " - press Save again to retry."}, 500)
                    return
                if not tmp_out.is_file():
                    self.send_json({"error": "Saved file was not created. Press Save again to retry."}, 500)
                    return
                tmp_out.replace(out)
                job["out_name"] = out_name
                saved_to = "" if WEB_MODE else copy_to_downloads(out, out_name)
                self.send_json({"changed": changed, "url": f"download/{job_id}",
                                "filename": out_name, "saved_to": saved_to})
            else: self.send_json({"error": "not found"}, 404)
        except Exception as e:
            self.send_json({"error": str(e)[:300]}, 500)

def serve(port=8766):
    cleanup_projects()  # temp auto-clean on start (24h+)
    print(f"SB PDF Text Editor chalu: http://127.0.0.1:{port}")
    print("Bondho korte ei window bondho korun.")
    ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()

def serve_desktop(port=8766):
    """Asol desktop window (pywebview/WebView2) — browser tab na.
    Window na khulle Edge app-window, setao na hole default browser."""
    import threading
    server = ThreadingHTTPServer(("127.0.0.1", port), H)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{port}"
    try:
        import webview
        try:
            webview.settings["ALLOW_DOWNLOADS"] = True
        except Exception:
            pass
        webview.create_window("SB PDF Text Editor", url,
                              width=1320, height=880, min_size=(900, 620))
        webview.start()
        return
    except Exception as e:
        print("Desktop window kholeni, app-window try hocche:", str(e)[:200])
    # Fallback: Edge/Chrome app mode — address bar chara alada software window
    import subprocess
    candidates = [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    ]
    for exe in candidates:
        if os.path.exists(exe):
            profile = str(ROOT / ".appwindow")
            proc = subprocess.Popen([exe, f"--app={url}", "--window-size=1320,880",
                                     f"--user-data-dir={profile}"])
            proc.wait()
            return
    webbrowser.open(url)
    server.serve_forever()

if __name__ == "__main__":
    args = sys.argv[1:]
    if args and args[0] == "update":
        import updater
        if "--check" in args:
            info = updater.check()
            print(f"Ekhnkar version: {info['current']}")
            if info["error"]:
                print("Update check hoyni:", info["error"]); sys.exit(1)
            print(f"GitHub-e latest version: {info['latest']}")
            print("Notun update ache! UPDATE.bat chalan." if info["update_available"]
                  else "Latest version-ei achen.")
        else:
            sys.exit(updater.update(force="--force" in args))
    elif args and args[0] == "scan":
        f, p = scan_pdf(args[1]); print(json.dumps(f, ensure_ascii=False, indent=1))
    elif args and args[0] == "test-edit":
        fields, _ = scan_pdf(args[1])
        edits = {str(f["id"]): f["text"] for f in fields}
        for pair in args[3:]:
            k, v = pair.split("=", 1); edits[k] = v
        print("changed:", save_pdf(args[1], fields, edits, args[2]))
    else:
        port = int(args[args.index("--port") + 1]) if "--port" in args else 8766
        if "--desktop" in args:
            serve_desktop(port)
        else:
            if "--no-browser" not in args:
                import threading; threading.Timer(1.2, lambda: webbrowser.open(f"http://127.0.0.1:{port}")).start()
            serve(port)
