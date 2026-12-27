// SB Website Research v1.9.4 - local PC app (original code)
// Collects public business details from websites the user provides or finds
// by niche + location. It does not create accounts or Pages and does not
// auto-fill any external form.
import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { spawn, execFile } from 'node:child_process';
import crypto from 'node:crypto';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const PORT = Number(process.env.PORT || 8791);
const DATA_FILE = path.join(HERE, 'data.json');
const BROWSER_UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36';
const APP_UA = 'SB-Website-Research/1.9.4 (local business research tool)';
const APP_VERSION = '1.9.4';

const FIELDS = ['businessName','legalName','email','phone','street','city','state','stateFullName','zip','country'];
const GATE_FIELDS = ['businessName','legalName','email','phone','street','city','state','zip'];
// Bangladesh has no US-style state/ZIP: district (city) is required, postal
// code is kept when the page shows it but never blocks saving.
const GATE_FIELDS_BD = ['businessName','legalName','email','phone','street','city'];
function gateFieldsFor(country){ return country === 'Bangladesh' ? GATE_FIELDS_BD : GATE_FIELDS; }
const BD_DISTRICTS = ['Bagerhat','Bandarban','Barguna','Barishal','Bhola','Bogura','Brahmanbaria','Chandpur','Chapainawabganj','Chattogram','Chuadanga','Cox\'s Bazar','Cumilla','Dhaka','Dinajpur','Faridpur','Feni','Gaibandha','Gazipur','Gopalganj','Habiganj','Jamalpur','Jashore','Jhalokati','Jhenaidah','Joypurhat','Khagrachari','Khulna','Kishoreganj','Kurigram','Kushtia','Lakshmipur','Lalmonirhat','Madaripur','Magura','Manikganj','Meherpur','Moulvibazar','Munshiganj','Mymensingh','Naogaon','Narail','Narayanganj','Narsingdi','Natore','Netrokona','Nilphamari','Noakhali','Pabna','Panchagarh','Patuakhali','Pirojpur','Rajbari','Rajshahi','Rangamati','Rangpur','Satkhira','Shariatpur','Sherpur','Sirajganj','Sunamganj','Sylhet','Tangail','Thakurgaon'];
const FIELD_LABELS = { businessName:'Business Name', legalName:'Legal Name', email:'Email', phone:'Phone',
  street:'Street Address', city:'City', state:'State / District', stateFullName:'State Full Name', zip:'ZIP / Postal Code', country:'Country' };

function stateFullNameFor(state, country) {
  const st = String(state || '').trim();
  if (!st) return '';
  if (country === 'Bangladesh') return st; // district name is already full
  return US_STATE_NAMES[st.toUpperCase()] || {PR:'Puerto Rico',GU:'Guam',VI:'U.S. Virgin Islands',AS:'American Samoa',MP:'Northern Mariana Islands'}[st.toUpperCase()] || st;
}
// Generic words are not a legal name ("Our Company" on a site is not a
// registered name). A legal name needs a distinctive word of its own.
function isGenericLegalName(name) {
  const words = String(name || '').toLowerCase().replace(/[^a-z ]/g, ' ').split(' ').filter(Boolean);
  const generic = new Set(['our','the','your','my','a','an','company','business','enterprise','enterprises','group','holdings','about','us','home','welcome','contact','team','store','shop','restaurant','services','service','solutions','llc','inc','corp','corporation','ltd','limited','co','copyright','all','rights','reserved']);
  return !words.length || words.every(w => generic.has(w));
}
function loadData() {
  try { const d = JSON.parse(fs.readFileSync(DATA_FILE, 'utf8'));
    const history = Array.isArray(d.history) ? d.history : [];
    for (const h of history) {
      if (h.legalName && isGenericLegalName(h.legalName)) h.legalName = '';
      if (!h.stateFullName) h.stateFullName = stateFullNameFor(h.state, h.country);
    }
    return { history }; }
  catch { return { history: [] }; }
}
function saveData(d) { fs.writeFileSync(DATA_FILE, JSON.stringify(d, null, 2)); }
const sleep = ms => new Promise(r => setTimeout(r, ms));

// ---------------- Temp / cache auto-clean (v1.6) ----------------
// Search/research leaves temp files behind. They are deleted
// automatically so the software folder never grows heavy on this PC:
//  - on every start: leftover update files, tmp folders, old update
//    backups (newest 2 kept), oversized logs
//  - "Clean Now" in the sidebar: same cleanup on demand
// NEVER touched: data.json, API Keys, the business list, saved Excel
// files in Downloads, or anything outside the explicit temp targets below.
const TEMP_DIRS = ['.update-tmp', 'tmp', 'temp', '.cache'].map(d => path.join(HERE, d));
const MAX_LOG_BYTES = 1024 * 1024;        // logs are trimmed above 1 MB
const KEEP_LOG_BYTES = 256 * 1024;        // ...keeping the last 256 KB
const KEEP_BACKUPS = 2;                   // update backups kept

function pathSize(p) {
  try {
    const st = fs.statSync(p);
    if (!st.isDirectory()) return st.size;
    let total = 0;
    for (const e of fs.readdirSync(p)) total += pathSize(path.join(p, e));
    return total;
  } catch { return 0; }
}
function oldBackups() {
  try {
    return fs.readdirSync(HERE)
      .filter(n => n.startsWith('backup-'))
      .map(n => ({ n, p: path.join(HERE, n), t: fs.statSync(path.join(HERE, n)).mtimeMs }))
      .sort((a, b) => b.t - a.t)
      .slice(KEEP_BACKUPS);
  } catch { return []; }
}
function logFiles() {
  const out = [];
  for (const dir of [HERE]) {
    try {
      for (const n of fs.readdirSync(dir))
        if (/\.log(\..+)?$/.test(n)) out.push(path.join(dir, n));
    } catch {}
  }
  return out;
}
function tempInfo() {
  let bytes = 0;
  for (const p of [...TEMP_DIRS, path.join(HERE, '.update.zip')]) bytes += pathSize(p);
  for (const b of oldBackups()) bytes += pathSize(b.p);
  for (const p of logFiles()) bytes += Math.max(0, pathSize(p) - KEEP_LOG_BYTES);
  return { tempBytes: bytes };
}
function cleanTemp(allProjects) {
  let freed = 0, removed = 0;
  const del = p => {
    const size = pathSize(p);
    try { fs.rmSync(p, { recursive: true, force: true }); freed += size; removed++; } catch {}
  };
  for (const p of TEMP_DIRS) if (fs.existsSync(p)) del(p);
  const zip = path.join(HERE, '.update.zip');
  if (fs.existsSync(zip)) del(zip);
  for (const b of oldBackups()) del(b.p);
  for (const p of logFiles()) {
    try {
      const size = fs.statSync(p).size;
      if (/\.log\..+$/.test(p)) { del(p); continue; }
      if (size > MAX_LOG_BYTES) {
        const buf = fs.readFileSync(p);
        fs.writeFileSync(p, buf.subarray(buf.length - KEEP_LOG_BYTES));
        freed += size - KEEP_LOG_BYTES; removed++;
      }
    } catch {}
  }
  return { freedBytes: freed, removed, tempBytes: tempInfo().tempBytes };
}


// ---------------- HTML / text helpers ----------------
function decodeEntities(s) {
  return String(s || '')
    .replace(/&amp;/g,'&').replace(/&lt;/g,'<').replace(/&gt;/g,'>')
    .replace(/&quot;/g,'"').replace(/&#0?39;/g,"'").replace(/&apos;/g,"'")
    .replace(/&nbsp;/g,' ').replace(/&#(\d+);/g, (_, n) => String.fromCharCode(+n));
}
function htmlToText(html) {
  return decodeEntities(String(html || '')
    .replace(/<script[\s\S]*?<\/script>/gi,' ')
    .replace(/<style[\s\S]*?<\/style>/gi,' ')
    .replace(/<noscript[\s\S]*?<\/noscript>/gi,' ')
    .replace(/<!--[\s\S]*?-->/g,' ')
    .replace(/<br\s*\/?>/gi,'\n')
    .replace(/<\/(p|div|li|tr|h[1-6]|footer|section|article)>/gi,'\n')
    .replace(/<[^>]+>/g,' ')
  ).replace(/[ \t]+/g,' ').replace(/\n\s*\n+/g,'\n').trim();
}
function metaContent(html, prop) {
  const a = new RegExp(`<meta[^>]+(?:property|name)=["']${prop}["'][^>]*content=["']([^"']*)["']`,'i');
  const b = new RegExp(`<meta[^>]+content=["']([^"']*)["'][^>]*(?:property|name)=["']${prop}["']`,'i');
  const m = html.match(a) || html.match(b);
  return m ? decodeEntities(m[1]).trim() : '';
}
function jsonLdNodes(html) {
  const out = [];
  const re = /<script[^>]+type=["']application\/ld\+json["'][^>]*>([\s\S]*?)<\/script>/gi;
  let m;
  const walk = n => {
    if (Array.isArray(n)) return n.forEach(walk);
    if (n && typeof n === 'object') { out.push(n); if (n['@graph']) walk(n['@graph']); }
  };
  while ((m = re.exec(html))) { try { walk(JSON.parse(m[1].trim())); } catch { /* skip broken block */ } }
  return out;
}

async function fetchWithTimeout(url, opts = {}, timeoutMs = 15000) {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), timeoutMs);
  try { return await fetch(url, { ...opts, signal: ctrl.signal }); }
  finally { clearTimeout(timer); }
}
async function fetchPage(url, timeoutMs = 15000) {
  const res = await fetchWithTimeout(url, {
    redirect: 'follow',
    headers: { 'User-Agent': BROWSER_UA, Accept: 'text/html,application/xhtml+xml' },
  }, timeoutMs);
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  const type = res.headers.get('content-type') || '';
  if (!/html|text/.test(type)) throw new Error('Not an HTML page');
  const buf = await res.arrayBuffer();
  const html = new TextDecoder('utf-8', { fatal: false }).decode(buf.slice(0, 2500000));
  return { html, finalUrl: res.url };
}
function subPageUrls(html, baseUrl) {
  const found = {};
  const keys = [['contact',/contact/i],['about',/about/i],['privacy',/privacy/i],['terms',/terms/i]];
  const re = /<a[^>]+href=["']([^"'#]+)["'][^>]*>([\s\S]*?)<\/a>/gi;
  let m;
  while ((m = re.exec(html))) {
    let href;
    try { href = new URL(decodeEntities(m[1]), baseUrl).href; } catch { continue; }
    if (new URL(href).hostname !== new URL(baseUrl).hostname) continue;
    const label = `${htmlToText(m[2])} ${href}`;
    for (const [kind, rx] of keys) if (!found[kind] && rx.test(label)) found[kind] = href;
  }
  const origin = new URL(baseUrl).origin;
  const list = [...new Set(Object.values(found))];
  for (const p of ['/contact','/contact-us','/pages/contact','/pages/contact-us','/about','/about-us','/pages/about','/privacy-policy','/pages/privacy-policy']) {
    const u = origin + p;
    if (!list.includes(u)) list.push(u);
  }
  return list;
}

// ---------------- Detail extraction (page content only) ----------------
const US_STATES = 'AL|AK|AZ|AR|CA|CO|CT|DE|FL|GA|HI|ID|IL|IN|IA|KS|KY|LA|ME|MD|MA|MI|MN|MS|MO|MT|NE|NV|NH|NJ|NM|NY|NC|ND|OH|OK|OR|PA|RI|SC|SD|TN|TX|UT|VT|VA|WA|WV|WI|WY|DC';

function extractDetails(text, html) {
  const r = Object.fromEntries(FIELDS.map(f => [f, '']));

  for (const node of jsonLdNodes(html)) {
    const type = String(node['@type'] || '');
    if (!/Organization|LocalBusiness|Store|Restaurant|Corporation|Company|ProfessionalService|FoodEstablishment|Bakery|CafeOrCoffeeShop/i.test(type) && !node.address) continue;
    if (!r.businessName && node.name) r.businessName = String(node.name).trim();
    if (!r.legalName && node.legalName && !isGenericLegalName(node.legalName)) r.legalName = String(node.legalName).trim();
    if (!r.email && node.email) r.email = String(node.email).replace(/^mailto:/,'').trim();
    if (!r.phone && node.telephone) r.phone = String(node.telephone).trim();
    const a = Array.isArray(node.address) ? node.address[0] : node.address;
    if (a && typeof a === 'object') {
      if (!r.street && a.streetAddress) r.street = String(a.streetAddress).trim();
      if (!r.city && a.addressLocality) r.city = String(a.addressLocality).trim();
      if (!r.state && a.addressRegion) r.state = String(a.addressRegion).trim();
      if (!r.zip && a.postalCode) r.zip = String(a.postalCode).trim();
      if (!r.country && a.addressCountry) r.country = typeof a.addressCountry === 'string' ? a.addressCountry : (a.addressCountry.name || '');
    } else if (typeof a === 'string' && !r.street) r.street = a.trim();
  }

  if (!r.businessName) r.businessName = metaContent(html, 'og:site_name');
  if (!r.businessName) {
    const t = html.match(/<title[^>]*>([\s\S]*?)<\/title>/i);
    if (t) r.businessName = decodeEntities(t[1]).split(/[|\-–—:]/)[0].trim();
  }
  if (!r.email) { const m = html.match(/mailto:([A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,})/i); if (m) r.email = m[1].toLowerCase(); }
  if (!r.phone) { const m = html.match(/href=["']tel:([+0-9().\- ]{7,20})["']/i); if (m) r.phone = m[1].trim(); }
  if (!r.email) {
    const emails = (text.match(/[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}/g) || [])
      .map(e => e.toLowerCase())
      .filter(e => !/(example|sentry|wixpress|domain\.com|yourcompany|@2x|\.png|\.jpg)/.test(e));
    r.email = emails.find(e => /^(info|contact|hello|support|sales|admin|office)@/.test(e)) || emails[0] || '';
  }
  if (!r.phone) {
    const phones = (text.match(/(?:\+?1[\s.\-]?)?(?:\(\d{3}\)|\d{3})[\s.\-]\d{3}[\s.\-]\d{4}/g) || [])
      .map(p => p.trim())
      .filter(p => { const d = p.replace(/\D/g,''); return d.length === 10 || (d.length === 11 && d[0] === '1'); });
    if (phones.length) r.phone = phones[0];
  }
  if (!r.street || !r.city || !r.zip) {
    const re = new RegExp(String.raw`((?:\d{1,6}\s+[A-Za-z0-9.'’\- ]{2,60}?\b(?:Street|St\.?|Avenue|Ave\.?|Boulevard|Blvd\.?|Road|Rd\.?|Drive|Dr\.?|Lane|Ln\.?|Court|Ct\.?|Place|Pl\.?|Way|Parkway|Pkwy\.?|Highway|Hwy\.?)\b[^,\n]{0,40})|(?:P\.?\s?O\.?\s+Box\s+\d+))\s*,\s*([A-Za-z.'’\- ]{2,40}?)\s*,\s*(${US_STATES})\b\s+(\d{5}(?:-\d{4})?)`, 'i');
    const m = text.match(re);
    if (m) {
      if (!r.street) r.street = m[1].replace(/\s+/g,' ').trim();
      if (!r.city) r.city = m[2].trim();
      if (!r.state) r.state = m[3].toUpperCase();
      if (!r.zip) r.zip = m[4];
    }
  }
  if (!r.city || !r.zip) {
    const m = text.match(new RegExp(String.raw`\b([A-Z][A-Za-z.'’\- ]{1,35}?),\s*(${US_STATES})\s+(\d{5}(?:-\d{4})?)\b`));
    if (m) { if (!r.city) r.city = m[1].trim(); if (!r.state) r.state = m[2]; if (!r.zip) r.zip = m[3]; }
  }

  // Bangladesh details: mobile numbers, district names, 4-digit postal code.
  if (!r.phone) {
    const m = text.match(/(?:\+?880[\s.\-]?)?0?1[3-9]\d{2}[\s.\-]?\d{6}\b/) || text.match(/\+880[\s.\-]?\d[\d\s.\-]{7,12}\d/);
    if (m) r.phone = m[0].replace(/\s+/g,' ').trim();
  }
  const bdDistrict = BD_DISTRICTS.find(d => new RegExp('\\b' + d.replace(/[.*+?^${}()|[\]\\]/g,'\\$&') + '\\b','i').test(text));
  if (bdDistrict && /bangladesh/i.test(text)) {
    if (!r.city) r.city = bdDistrict;
    if (!r.country) r.country = 'Bangladesh';
    if (!r.zip) {
      const pm = text.match(new RegExp(bdDistrict.replace(/[.*+?^${}()|[\]\\]/g,'\\$&') + '[^0-9]{0,20}(\\d{4})\\b','i'))
        || text.match(/postal code[:\s]*(\d{4})/i);
      if (pm) r.zip = pm[1];
    }
    if (!r.street) {
      const sm = text.match(/((?:House|Holding|Plot)\s*(?:No\.?|#)?\s*\d+[^,\n]{0,60}|Road\s*(?:No\.?|#)?\s*\d+[^,\n]{0,50})/i);
      if (sm) r.street = sm[1].replace(/\s+/g,' ').trim();
    }
  }
  if (!r.legalName) {
    const candidates = [];
    const re = /([A-Z][A-Za-z0-9&.'’,\- ]{2,60}?\b(?:LLC|L\.L\.C\.|Inc\.?|Corp\.?|Corporation|Ltd\.?|Limited|Company|Co\.))\b/g;
    let m;
    while ((m = re.exec(text)) && candidates.length < 20) {
      let name = m[1].replace(/\s+/g,' ').trim().replace(/^(©|\(c\)|copyright|all rights reserved[.,]?|operated by|owned by|by|the)\s+/i,'');
      if (/\d{4}|["“”]/.test(name)) {
        const words = name.split(' ');
        name = words.slice(-6).join(' ');
        if (/\d{4}|["“”]/.test(name)) continue;
      }
      if (name.split(' ').length <= 8 && name.length >= 4 && !isGenericLegalName(name)) candidates.push(name);
    }
    if (candidates.length) {
      const first = r.businessName.toLowerCase().split(' ')[0];
      r.legalName = candidates.find(c => first && c.toLowerCase().includes(first)) || candidates[0];
    }
  }
  for (const f of FIELDS) r[f] = String(r[f] || '').replace(/\s+/g, ' ').trim();
  if (r.street && r.city) {
    const tail = new RegExp(',?\\s*' + r.city.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + ',?\\s*' + (r.state || '') + ',?\\s*' + (r.zip || '') + '.*$', 'i');
    r.street = r.street.replace(tail, '').replace(/[,\s]+$/, '').trim();
  }
  if (!r.country && r.state && r.zip) r.country = 'United States';
  if (r.country === 'US' || r.country === 'USA') r.country = 'United States';
  r.stateFullName = stateFullNameFor(r.state, r.country);
  if (r.legalName && isGenericLegalName(r.legalName)) r.legalName = '';
  return r;
}
function mergeMissing(target, src) { for (const f of FIELDS) if (!target[f] && src[f]) target[f] = src[f]; }

// ---------------- Optional AI fill, 10 slots with rotation ----------------
let aiInFlight = 0;
const aiWaiters = [];
async function aiSlot() {
  if (aiInFlight < 1) { aiInFlight++; return; } // one slot at a time (v1.9 quota)
  await new Promise(r => aiWaiters.push(r));
  aiInFlight++;
}
function aiRelease() {
  aiInFlight--;
  const next = aiWaiters.shift();
  if (next) next();
}

// ---------------- API Key status + usage (v1.7) ----------------
// Per-slot live status and the software's OWN usage count, kept across
// restarts in key-usage.json. Only a one-way fingerprint of each key is
// stored - never the key itself. Honest limit: Google does not report how
// much quota is left for an API Key, so no "remaining quota" number is
// shown anywhere; this is requests/success/fail counted by this software
// (AI Search, AI fill and Test) plus the last answer Google gave.
const KEY_USAGE_FILE = path.join(HERE, 'key-usage.json');
function normalizeKeys(apiKeys) {
  const arr = Array.isArray(apiKeys) ? apiKeys : [apiKeys];
  return [0,1,2,3,4,5,6,7,8,9].map(i => String(arr[i] || '').trim());
}
function keyFingerprint(key) {
  return crypto.createHash('sha256').update(String(key)).digest('hex').slice(0, 16);
}
function todayKey() {
  const d = new Date();
  return d.getFullYear() + '-' + String(d.getMonth()+1).padStart(2,'0') + '-' + String(d.getDate()).padStart(2,'0');
}
function loadKeyUsage() {
  try { const d = JSON.parse(fs.readFileSync(KEY_USAGE_FILE, 'utf8')); return { slots: d.slots || {} }; }
  catch { return { slots: {} }; }
}
function saveKeyUsage(d) {
  try { fs.writeFileSync(KEY_USAGE_FILE, JSON.stringify(d, null, 2), { mode: 0o600 }); } catch { /* non-fatal */ }
}
function slotRecord(d, slot, key) {
  const fp = keyFingerprint(key);
  let rec = d.slots[slot];
  if (!rec || rec.fp !== fp) { // key changed in this slot: fresh count for the new key
    rec = { fp, days: {}, last: null };
    d.slots[slot] = rec;
  }
  return rec;
}
function dayCounts(rec) {
  const t = todayKey();
  if (!rec.days[t]) rec.days[t] = { requests: 0, success: 0, fail: 0, limit: 0 };
  // keep only the last 31 days so the file never grows heavy
  for (const k of Object.keys(rec.days)) if (k < new Date(Date.now() - 31*864e5).toISOString().slice(0,10)) delete rec.days[k];
  return rec.days[t];
}
function recordKeyStart(slot, key) {
  if (!slot || !key) return;
  const d = loadKeyUsage();
  dayCounts(slotRecord(d, slot, key)).requests++;
  saveKeyUsage(d);
}
function recordKeyResult(slot, key, r, purpose) {
  if (!slot || !key) return;
  const d = loadKeyUsage();
  const rec = slotRecord(d, slot, key);
  const c = dayCounts(rec);
  let state, cooldownUntil = 0;
  if (r.ok) { c.success++; state = 'working'; }
  else {
    c.fail++;
    if (r.status === 429) {
      c.limit++; state = 'limit';
      cooldownUntil = Date.now() + Math.max(15, Math.min(r.retryAfterSec || 60, 900)) * 1000; // Google retry hint if given, else a short 60s - never a blind 10 minutes
    } else {
      state = 'error';
      if (r.status === 403) cooldownUntil = Date.now() + 120 * 1000;
    }
  }
  rec.last = { state, http: r.status || 0, model: r.model || '', purpose,
    message: r.ok ? 'Working' : (r.status === 0 ? r.message : classifyAiError(r.status, r.message)),
    at: new Date().toISOString(), cooldownUntil };
  saveKeyUsage(d);
}
function cooldownLeftMs(slot, key) {
  if (!key) return 0;
  const rec = loadKeyUsage().slots[slot];
  if (!rec || rec.fp !== keyFingerprint(key) || !rec.last) return 0;
  return Math.max(0, (rec.last.cooldownUntil || 0) - Date.now());
}
function fmtWait(ms) {
  const sec = Math.ceil(ms / 1000);
  if (sec < 60) return sec + 's';
  return Math.floor(sec/60) + 'm ' + String(sec%60).padStart(2,'0') + 's';
}
function totalAiRequests() {
  const d = loadKeyUsage(); let n = 0;
  for (const rec of Object.values(d.slots)) n += (rec.days?.[todayKey()]?.requests || 0);
  return n;
}
// Quota saving (v1.7): repeat AI Search / gap-fill results are cached on
// this PC, so the same search does not spend API quota again.
const AI_CACHE_FILE = path.join(HERE, 'ai-cache.json');
function loadAiCache() { try { return JSON.parse(fs.readFileSync(AI_CACHE_FILE,'utf8')); } catch { return {}; } }
function saveAiCache(c) { try { fs.writeFileSync(AI_CACHE_FILE, JSON.stringify(c), { mode: 0o600 }); } catch {} }
function cacheGet(kind, key, ttlMs) {
  const e = loadAiCache()[kind + ':' + key];
  return e && Date.now() - e.at < ttlMs ? e.value : null;
}
function cachePut(kind, key, value) {
  const c = loadAiCache();
  c[kind + ':' + key] = { at: Date.now(), value };
  const keys = Object.keys(c);
  if (keys.length > 300) for (const k of keys.slice(0, keys.length - 300)) delete c[k];
  saveAiCache(c);
}
const DAILY_METER_REF = 100; // software meter reference only - NOT Google quota (Google does not report remaining quota)
function meterFor(state, counts, cooldownLeft) {
  let used;
  if (state === 'limit' && cooldownLeft > 0) used = 100;
  else used = Math.min(100, Math.round((counts.requests || 0) / DAILY_METER_REF * 100));
  return { usedPercent: used, leftPercent: 100 - used, reference: DAILY_METER_REF };
}
function clearCooldown(slot, key) {
  if (!slot || !key) return;
  const d = loadKeyUsage();
  const rec = slotRecord(d, slot, key); // fresh record if the key changed
  if (rec.last) rec.last.cooldownUntil = 0;
  saveKeyUsage(d);
}
function keyStatuses(apiKeys) {
  const keys = normalizeKeys(apiKeys);
  const d = loadKeyUsage();
  return keys.map((key, i) => {
    const slot = i + 1;
    if (!key) return { slot, state: 'empty', label: 'Empty', active: false, counts: { requests:0, success:0, fail:0, limit:0 }, meter: meterFor('empty', {requests:0}, 0) };
    const rec = d.slots[slot];
    if (!rec || rec.fp !== keyFingerprint(key) || !rec.last)
      return { slot, state: 'not-tested', label: 'Not tested yet', active: slot === activeAiSlot, counts: { requests:0, success:0, fail:0, limit:0 }, meter: meterFor('not-tested', {requests:0}, 0) };
    const counts = rec.days[todayKey()] || { requests:0, success:0, fail:0, limit:0 };
    const left = Math.max(0, (rec.last.cooldownUntil || 0) - Date.now());
    let state = rec.last.state, label;
    if (state === 'working') label = 'Working';
    else if (state === 'limit') label = left > 0 ? 'Limit finished (HTTP 429) - cooldown ' + fmtWait(left) : 'Limit finished (HTTP 429) - you can try again now';
    else if (left > 0) { state = 'cooldown'; label = 'Cooldown ' + fmtWait(left) + ' - ' + rec.last.message; }
    else label = 'Error' + (rec.last.http ? ' (HTTP ' + rec.last.http + ')' : '') + ' - ' + rec.last.message;
    return { slot, state, label, counts, active: slot === activeAiSlot, model: rec.last.model || '', meter: meterFor(state, counts, left),
      lastAt: rec.last.at, cooldownUntil: rec.last.cooldownUntil || 0, http: rec.last.http || 0 };
  });
}


// v1.9.4 token saving: gap-fill used to send up to 12,000 chars of page
// text per website (6,000 x 10 = 60,000 chars in one batch call). Only
// lines that can contain the missing fields are sent now - contact /
// address / email / phone / legal-name lines, deduped, capped. Same
// fields, same verification against the full page text, no slowdown:
// smaller prompts also answer faster.
function fillSnippet(pageText, missing, cap = 1500) {
  const text = String(pageText || '');
  const want = new Set(missing);
  const pats = [];
  if (want.has('email')) pats.push(/@|\bemail\b|\bmail\b/i);
  if (want.has('phone')) pats.push(/\+?\d[\d\s().-]{6,}\d|\bphone\b|\bcall\b|\btel\b/i);
  if (want.has('street') || want.has('city') || want.has('state') || want.has('zip') || want.has('country'))
    pats.push(/\b(street|st\.|avenue|ave\.|road|rd\.|boulevard|blvd|drive|dr\.|lane|ln\.|suite|ste\.|p\.?o\.? box|address|located|visit us)\b|\b[A-Z]{2}\s+\d{5}(-\d{4})?\b|\b\d{4,5}\b.*\b(bangladesh|dhaka|usa|united states)\b/i);
  if (want.has('legalName') || want.has('businessName'))
    pats.push(/\b(llc|l\.l\.c\.|inc\.?|corp\.?|company|co\.|ltd\.?|limited|©|copyright|all rights reserved|operated by|owned by)\b/i);
  pats.push(/\b(contact|about us|get in touch|reach us)\b/i);
  const lines = text.split(/\n+/).map(l => l.replace(/\s+/g, ' ').trim()).filter(l => l.length > 2);
  const seen = new Set(); const picked = [];
  // first lines usually carry the business name / title
  for (const l of lines.slice(0, 3)) { const k = l.toLowerCase(); if (!seen.has(k)) { seen.add(k); picked.push(l.slice(0, 200)); } }
  for (const l of lines) {
    if (picked.join('\n').length >= cap) break;
    const k = l.toLowerCase();
    if (seen.has(k)) continue;
    if (pats.some(rx => rx.test(l))) { seen.add(k); picked.push(l.slice(0, 300)); }
  }
  let out = picked.join('\n').slice(0, cap);
  if (out.length < 200) out = text.replace(/\s+/g, ' ').slice(0, cap); // thin page: send what there is
  return out;
}

async function aiFill(details, pageText, apiKeys, maxMissing = 99) {
  const keys = normalizeKeys(apiKeys);
  const attempts = [];
  const missing = FIELDS.filter(f => !details[f]);
  if (!missing.length || !keys.some(Boolean)) return { attempts, slotUsed: null };
  // Quota saving: in Find Businesses, a website missing many gate fields
  // will be skipped anyway - do not spend an AI call trying to rescue it.
  if (missing.length > maxMissing) return { attempts, slotUsed: null, skippedQuota: true };
  const fillCacheKey = crypto.createHash('sha256')
    .update(missing.join(',') + '|' + pageText.slice(0, 4000)).digest('hex').slice(0, 24);
  const cachedFill = cacheGet('fill', fillCacheKey, 7 * 864e5);
  if (cachedFill) {
    for (const f of missing) if (cachedFill[f]) details[f] = cachedFill[f];
    return { attempts, slotUsed: null, cached: true };
  }
  if (process.env.SBWR_FILL_BATCH === '0') { // measurement toggle: old one-call-per-website path
    await aiSlot();
    try { const r = await aiFillInner(details, pageText, keys, missing, attempts);
      if (r.slotUsed) cachePut('fill', fillCacheKey, Object.fromEntries(missing.map(f => [f, details[f] || ''])));
      return r; }
    finally { aiRelease(); }
  }
  // Batch gap-fill (v1.9): websites checked in parallel that need AI
  // fill within a short window share ONE AI call (up to 10 websites),
  // instead of one call each. The 120ms window does not slow the run -
  // website checks keep going in parallel meanwhile.
  return queueBatchFill({ details, pageText, keys, missing, attempts, fillCacheKey });
}
const pendingFills = [];
let fillTimer = null;
function queueBatchFill(item) {
  return new Promise(resolve => {
    item.resolve = resolve;
    pendingFills.push(item);
    if (pendingFills.length >= 10) flushBatchFill();
    else if (!fillTimer) fillTimer = setTimeout(flushBatchFill, 120);
  });
}
async function flushBatchFill() {
  if (fillTimer) { clearTimeout(fillTimer); fillTimer = null; }
  const group = pendingFills.splice(0, 10);
  if (!group.length) return;
  if (pendingFills.length) fillTimer = setTimeout(flushBatchFill, 50);
  await aiSlot();
  try {
    if (group.length === 1) {
      const g = group[0];
      const r = await aiFillInner(g.details, g.pageText, g.keys, g.missing, g.attempts);
      if (r.slotUsed) cachePut('fill', g.fillCacheKey, Object.fromEntries(g.missing.map(f => [f, g.details[f] || ''])));
      g.resolve(r);
      return;
    }
    const keys = group[0].keys;
    const prompt = 'Extract ONLY the listed fields if they literally appear. Return ONLY a JSON array, one object per website in order, empty string when absent. Never invent.\n' +
      group.map((g, i) => `#${i + 1} fields: ${g.missing.join(',')}\n${fillSnippet(g.pageText, g.missing, 1200)}`).join('\n---\n');
    let done = null;
    for (let slot = 0; slot < keys.length && !done; slot++) {
      const key = keys[slot];
      if (!key || cooldownLeftMs(slot + 1, key) > 0) continue;
      const r = await callGemini(key, {
        contents: [{ parts: [{ text: prompt }] }],
        generationConfig: { responseMimeType: 'application/json', maxOutputTokens: 80 * group.length + 100 },
      }, 'fill', 60000, slot + 1);
      if (!r.ok) { for (const g of group) g.attempts.push({ slot: slot + 1, status: `HTTP ${r.status}` }); continue; }
      try {
        const txt = r.data?.candidates?.[0]?.content?.parts?.map(x => x.text).join('') || '[]';
        const arr = JSON.parse(txt.match(/\[[\s\S]*\]/)?.[0] || '[]');
        group.forEach((g, i) => {
          const obj = arr[i] || {};
          const low = g.pageText.toLowerCase();
          for (const f of g.missing) {
            const v = String(obj[f] || '').trim();
            if (!v) continue;
            const probes = v.toLowerCase().replace(/[^a-z0-9]/g,' ').split(' ').filter(w => w.length > 2);
            if (probes.length && probes.every(w => low.includes(w)) && !(f === 'legalName' && isGenericLegalName(v))) g.details[f] = v;
          }
          g.attempts.push({ slot: slot + 1, status: 'ok-batch', model: r.model });
          cachePut('fill', g.fillCacheKey, Object.fromEntries(g.missing.map(f => [f, g.details[f] || ''])));
          g.resolve({ attempts: g.attempts, slotUsed: slot + 1, modelUsed: r.model, batchSize: group.length });
        });
        done = true;
      } catch { /* unparseable: resolve empty below, no extra calls spent */ }
    }
    if (!done) for (const g of group) g.resolve({ attempts: g.attempts, slotUsed: null, batchSize: group.length });
  } finally { aiRelease(); }
}

// ---------------- AI model fallback + discovery ----------------
// Root cause of the 2026-12-26 "HTTP 404 on both keys" report: Google retired
// the gemini-2.5-* models for new keys/projects ("no longer available to new
// users"), so a hardcoded model name 404s even with a perfectly valid key.
// Fix: try a chain of current models, ask the API which models this key can
// see (ListModels), remember the model that worked, and surface the
// provider's own error text (never the key).
const MODEL_PREF_FILE = path.join(HERE, 'model-pref.json');
const STATIC_MODELS = {
  fill: ['gemini-3.5-flash-lite','gemini-flash-lite-latest','gemini-3.6-flash','gemini-flash-latest','gemini-3.5-flash'],
  search: ['gemini-3.5-flash-lite','gemini-flash-lite-latest','gemini-3.6-flash','gemini-flash-latest','gemini-3.5-flash'], // v1.9.2 lite first: it is the model that actually works on the owner's keys
  test: ['gemini-3.5-flash-lite','gemini-flash-lite-latest','gemini-3.6-flash','gemini-flash-latest'],
};
// Remembered model is PER PURPOSE (v1.8 root-cause fix): a Test success on
// flash-lite used to be remembered globally, so AI Search then tried
// flash-lite first - and Google Search grounding on that model/tier
// answers HTTP 429 even for a brand-new key, so every fresh key looked
// "limit finished" on its first search while Test said Working.
let rememberedModels = {};
try { const p = JSON.parse(fs.readFileSync(MODEL_PREF_FILE,'utf8'));
  rememberedModels = p.models || (p.model ? { fill: p.model, test: p.model } : {}); } catch { /* none yet */ }
function rememberModel(model, purpose) {
  rememberedModels[purpose] = model;
  try { fs.writeFileSync(MODEL_PREF_FILE, JSON.stringify({ models: rememberedModels }, null, 2)); } catch { /* non-fatal */ }
}
const discoveredCache = new Map();
const overloadedModels = new Map(); // model -> until ms (v1.9.2: a 503 model is skipped on every slot, no wasted calls) // key -> {at, models} (memory only, key never written to disk/log)
function modelScore(name) {
  const m = name.match(/gemini-(\d+)\.(\d+)/);
  const ver = m ? Number(m[1]) * 10 + Number(m[2]) : 0;
  let score = ver * 100;
  if (/flash-lite/.test(name)) score += 30;
  else if (/flash/.test(name)) score += 40;
  if (/latest/.test(name)) score += 25;
  if (/preview|exp/.test(name)) score -= 50;
  if (/pro/.test(name)) score -= 20;
  return score;
}
async function discoverModels(key) {
  const cached = discoveredCache.get(key);
  if (cached && Date.now() - cached.at < 30 * 60 * 1000) return cached.models;
  let models = [];
  try {
    const url = process.env.SBWR_MODELS_URL || 'https://generativelanguage.googleapis.com/v1beta/models?pageSize=200';
    const res = await fetchWithTimeout(url, { headers: { 'x-goog-api-key': key } }, 20000);
    if (res.ok) {
      const data = await res.json();
      models = (data.models || [])
        .filter(m => (m.supportedGenerationMethods || []).includes('generateContent'))
        .map(m => String(m.name || '').replace(/^models\//,''))
        .filter(n => /^gemini-/.test(n) && !/embedding|image|tts|live|audio|veo|imagen|aqa/.test(n))
        .sort((a,b) => modelScore(b) - modelScore(a))
        .slice(0, 8);
    }
  } catch { /* discovery is best-effort; static chain still applies */ }
  discoveredCache.set(key, { at: Date.now(), models });
  return models;
}
function aiUrlFor(model) {
  const tpl = process.env.SBWR_AI_URL_TEMPLATE || process.env.SBWR_AI_SEARCH_URL || process.env.SBWR_AI_URL;
  if (tpl) return tpl.includes('{model}') ? tpl.replaceAll('{model}', model) : tpl;
  return `https://generativelanguage.googleapis.com/v1beta/models/${model}:generateContent`;
}
function retryAfterSec(res, text) {
  const h = Number(res.headers?.get?.('retry-after'));
  if (h > 0) return h;
  try {
    const details = JSON.parse(text)?.error?.details || [];
    for (const d of details) {
      const m = String(d.retryDelay || '').match(/([0-9.]+)s/);
      if (m) return Math.ceil(Number(m[1]));
    }
  } catch { /* none */ }
  const m = String(text || '').match(/retry in ([0-9.]+)s/i);
  return m ? Math.ceil(Number(m[1])) : 0;
}
function providerMessage(status, text, key) {
  let msg = '';
  try { msg = JSON.parse(text)?.error?.message || ''; } catch { msg = String(text || ''); }
  msg = String(msg).replace(/\s+/g,' ').trim();
  if (key) msg = msg.split(key).join('[key hidden]');
  return msg.slice(0, 220);
}
// Calls generateContent, walking the model chain on 404 (retired / not
// available to this key) and on 400 tool-unsupported errors. Other errors
// (wrong key, limit, restriction) stop immediately - another model would
// fail the same way. Returns {ok, status, data, model, message, tried}.
// Quota pacing without slowing down (v1.9, owner's correction): website
// checks stay parallel and fast, but AI calls run ONE at a time on ONE
// slot - the next slot is touched only when the current one really hits
// its limit. No artificial delay is added; quota is saved by removing
// waste (batch gap-fill, search cache), not by slowing the work.
let activeAiSlot = 0;
let aiChain = Promise.resolve();
async function callGemini(key, body, purpose = 'fill', timeoutMs = 30000, slot = 0, force = false, opts = {}) {
  let release;
  const prev = aiChain;
  aiChain = new Promise(r => release = r);
  await prev;
  if (slot) activeAiSlot = slot;
  try { return await callGeminiInner(key, body, purpose, timeoutMs, slot, force, opts); }
  finally { if (activeAiSlot === slot) activeAiSlot = 0; release(); }
}
async function callGeminiInner(key, body, purpose = 'fill', timeoutMs = 30000, slot = 0, force = false, opts = {}) {
  if (slot && !force && cooldownLeftMs(slot, key) > 0)
    return { ok: false, status: 429, model: '', tried: [], cooldownSkip: true,
      message: 'Slot ' + slot + ' is on cooldown - skipped without spending quota.' };
  recordKeyStart(slot, key);
  const finish = r => { if (r.ok || !opts.softFail) recordKeyResult(slot, key, r, purpose); return r; }; // v1.9.2 softFail (grounding try): a failed optional try never puts the slot on cooldown/Error
  const remembered = rememberedModels[purpose] || '';
  const discovered = remembered ? [] : await discoverModels(key);
  let chain = [...new Set([remembered, ...(STATIC_MODELS[purpose] || STATIC_MODELS.fill), ...discovered].filter(Boolean))];
  // Grounding needs a full flash model; without the search tool the lite
  // model is allowed (v1.9.2) - it kept working while 3.6-flash was 503.
  if (purpose === 'search' && body.tools) chain = chain.filter(m => !/flash-lite/.test(m));
  if (purpose === 'search' && !body.tools) chain = [...chain.filter(m => /flash-lite/.test(m)), ...chain.filter(m => !/flash-lite/.test(m))]; // v1.9.2 lite first, remembered big model must not jump ahead
  const notOverloaded = chain.filter(m => (overloadedModels.get(m) || 0) < Date.now());
  if (!notOverloaded.length && purpose === 'search' && body.tools)
    return finish({ ok:false, status:503, model: chain[0] || '', tried: [],
      message:'Search models are overloaded right now - skipped without spending quota, lite model will be used.' });
  if (notOverloaded.length) chain = notOverloaded;
  if (!chain.length) chain = STATIC_MODELS.search;
  const tried = [];
  let last = { ok:false, status:0, message:'', model:'' };
  for (const model of chain) {
    let res, text;
    try {
      res = await fetchWithTimeout(aiUrlFor(model), {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'x-goog-api-key': key },
        body: JSON.stringify(body),
      }, timeoutMs);
      text = await res.text();
    } catch (e) {
      return finish({ ok:false, status:0, model, tried, message:'Network problem - could not reach the API (' + String(e.message || e) + '). Check your internet connection.' });
    }
    if (res.ok) {
      let data = {};
      try { data = JSON.parse(text); } catch { /* keep empty */ }
      rememberModel(model, purpose);
      return finish({ ok:true, status:res.status, data, model, tried });
    }
    const msg = providerMessage(res.status, text, key);
    tried.push(`${model}: HTTP ${res.status}${msg ? ' - ' + msg : ''}`);
    last = { ok:false, status:res.status, model, message:msg, tried, retryAfterSec: retryAfterSec(res, text) };
    if (res.status === 503) overloadedModels.set(model, Date.now() + 10 * 60 * 1000);
    const modelProblem = res.status === 404 || res.status >= 500 || (res.status === 429 && !body.tools && (purpose === 'search' || purpose === 'fill')) || // v1.9.2 quota is per model: 429 on one model, try the next - lite must be reached
      (res.status === 400 && /google_search|grounding|tool|not supported|not found/i.test(msg));
    if (!modelProblem) return finish(last);
    // else: this model is retired/unavailable for this key - try the next one
  }
  return finish(last);
}

async function aiFillInner(details, pageText, keys, missing, attempts) {
  const prompt = `Extract ONLY these fields if they literally appear: ${missing.join(',')}. Return ONLY a JSON object with those keys, empty string when absent. Never invent.\n${fillSnippet(pageText, missing, 1500)}`;
  for (let slot = 0; slot < keys.length; slot++) {
    const key = keys[slot];
    if (!key) continue;
    if (cooldownLeftMs(slot + 1, key) > 0) { attempts.push({ slot: slot + 1, status: 'cooldown' }); continue; }
    const r = await callGemini(key, {
      contents: [{ parts: [{ text: prompt }] }],
      generationConfig: { responseMimeType: 'application/json', maxOutputTokens: 80 * missing.length + 100 },
    }, 'fill', 30000, slot + 1);
    if (!r.ok) {
      attempts.push({ slot: slot + 1, status: `HTTP ${r.status}`, model: r.model, message: r.message, tried: r.tried });
      continue;
    }
    try {
      const txt = r.data?.candidates?.[0]?.content?.parts?.map(p => p.text).join('') || '{}';
      const obj = JSON.parse(txt);
      const low = pageText.toLowerCase();
      for (const f of missing) {
        const v = String(obj[f] || '').trim();
        if (!v) continue;
        const probes = v.toLowerCase().replace(/[^a-z0-9]/g,' ').split(' ').filter(w => w.length > 2);
        if (probes.length && probes.every(w => low.includes(w)) && !(f === 'legalName' && isGenericLegalName(v))) details[f] = v;
      }
    } catch { /* unparseable AI reply: keep page-only details */ }
    attempts.push({ slot: slot + 1, status: 'ok', model: r.model });
    return { attempts, slotUsed: slot + 1, modelUsed: r.model };
  }
  return { attempts, slotUsed: null };
}


// Classify a provider error into a plain-English reason + what to do.
// The key itself is never logged or returned.
function classifyAiError(status, bodyText) {
  const t = String(bodyText || '').toLowerCase();
  if (status === 400 && /api key not valid|api_key_invalid|invalid api key/.test(t))
    return 'Wrong API Key - this key is not valid. Copy the key again from Google AI Studio and paste it carefully.';
  if (status === 400 && /google_search|grounding|tool/.test(t))
    return 'Google Search grounding is not supported for this key/model. Use Web Search (Free) instead, or try another API Key.';
  if (status === 401 || status === 403)
    return 'Key blocked / project restriction (HTTP ' + status + '). In Google AI Studio check the project is not restricted, or create the key in a new project.';
  if (status === 429)
    return 'Limit finished (HTTP 429) - this key has used up its quota for now. Wait, or use the next slot.';
  if (status === 404)
    return 'Model not available for this key (HTTP 404) - Google retired the old model for new keys/projects. The software tried its other models automatically; if you still see this, every model was refused: ' + String(bodyText || '').slice(0, 200);
  if (status >= 500)
    return 'Provider server error (HTTP ' + status + '). Try again in a few minutes.';
  return 'Request failed (HTTP ' + status + ')' + (bodyText ? ': ' + String(bodyText).slice(0, 180) : '');
}
async function testApiKey(key, slot = 0) {
  const r = await callGemini(key, {
    contents: [{ parts: [{ text: 'Reply with the single word: OK' }] }],
    generationConfig: { maxOutputTokens: 64 },
  }, 'test', 30000, slot, true); // Test always really checks, even during cooldown
  if (r.ok) return { ok: true, model: r.model,
    message: 'Working - this API Key is valid (model: ' + r.model + ').' +
      (r.tried.length ? ' Note: ' + r.tried.join('; ') + ' - the software switched model automatically.' : '') };
  if (r.status === 0) return { ok: false, message: r.message };
  return { ok: false, status: r.status, model: r.model,
    message: classifyAiError(r.status, r.message) +
      (r.tried.length > 1 ? ' Models tried: ' + r.tried.join('; ') : '') };
}

// ---------------- Country filter (v1.9.3) ----------------
// Owner's PC test 2026-12-27: Country = USA selected, yet Web Search
// (Free) brought Bangladeshi websites and they were saved. Two causes:
// DuckDuckGo was asked with no region, and researchSite overwrote the
// extracted country with the selected one without ever checking the
// website's own evidence. Now every source is filtered the same way:
//  1) before research: a .bd domain (or a listing that says Bangladesh)
//     is skipped when USA is selected, and the reverse for Bangladesh;
//  2) after research: strong evidence on the page itself (+880 phone,
//     Bangladesh address, or US state + ZIP) must match the selected
//     country, otherwise the record is skipped with the reason logged.
function hostOf(u) {
  try { return new URL(/^https?:\/\//i.test(u) ? u : 'https://' + u).hostname.replace(/^www\./,'').toLowerCase(); }
  catch { return ''; }
}
function candidateCountryProblem(website, seed, country) {
  const host = hostOf(website);
  const seedCountry = String(seed?.country || '');
  if (country === 'USA') {
    if (host.endsWith('.bd')) return `Bangladesh website (.bd domain) - you selected USA`;
    if (/bangladesh/i.test(seedCountry)) return `listing country is Bangladesh - you selected USA`;
  } else if (country === 'Bangladesh') {
    if (host.endsWith('.us')) return `USA website (.us domain) - you selected Bangladesh`;
    if (/united states|^usa?$/i.test(seedCountry)) return `listing country is United States - you selected Bangladesh`;
  }
  return '';
}
function extractedCountryProblem(details, allText, finalUrl, country) {
  if (!country) return '';
  const host = hostOf(finalUrl || '');
  const phone = String(details.phone || '');
  const text = String(allText || '');
  const bdPhone = /\+?880[\s.\-]?\d/.test(phone) || /^0?1[3-9]\d{8}$/.test(phone.replace(/[\s.\-]/g,''));
  const bdAddress = details.country === 'Bangladesh'
    || (BD_DISTRICTS.some(d => d.toLowerCase() === String(details.city || '').toLowerCase()) && /bangladesh/i.test(text));
  const usAddress = (details.country === 'United States' && details.state && /^\d{5}/.test(String(details.zip || '')))
    || (!!details.state && /^\d{5}(-\d{4})?$/.test(String(details.zip || '')) && !bdPhone);
  if (country === 'USA') {
    if (host.endsWith('.bd')) return 'Bangladesh website (.bd domain)';
    if (bdPhone) return 'Bangladesh phone number (+880) on the website';
    if (bdAddress && !usAddress) return 'address on the website is in Bangladesh';
  } else if (country === 'Bangladesh') {
    if (host.endsWith('.us')) return 'USA website (.us domain)';
    if (usAddress && !bdPhone && !bdAddress) return 'address on the website is in the United States';
  }
  return '';
}

async function researchSite(rawUrl, apiKeys, seed = {}) {
  let url = String(rawUrl).trim();
  if (!/^https?:\/\//i.test(url)) url = 'https://' + url;
  const started = Date.now();
  const home = await fetchPage(url, 10000);
  const details = extractDetails(htmlToText(home.html), home.html);
  let allText = htmlToText(home.html);
  const pagesRead = [home.finalUrl];
  let tried = 0;
  for (const sub of subPageUrls(home.html, home.finalUrl)) {
    if (++tried > 6 || gateFieldsFor(seed.country).every(f => details[f])) break;
    try {
      const page = await fetchPage(sub, 8000);
      pagesRead.push(page.finalUrl);
      const t = htmlToText(page.html);
      allText += '\n' + t;
      mergeMissing(details, extractDetails(t, page.html));
    } catch { /* a missing sub-page is fine */ }
  }
  // Seed data (from a map listing) only fills gaps the website itself left,
  // and only for name / phone / address parts the listing published.
  for (const f of ['businessName','phone','street','city','state','zip','country']) {
    if (!details[f] && seed[f]) details[f] = seed[f];
  }
  const ai = await aiFill(details, allText, apiKeys, seed.aiFillMaxMissing ?? 99);
  // v1.9.3: check the website's own country evidence BEFORE stamping the
  // selected country on it. A mismatch is reported, never saved over.
  const countryProblem = extractedCountryProblem(details, allText, home.finalUrl, seed.country);
  if (seed.country && !countryProblem) details.country = seed.country === 'USA' ? 'United States' : seed.country;
  if (details.legalName && isGenericLegalName(details.legalName)) details.legalName = '';
  details.stateFullName = stateFullNameFor(details.state, details.country);
  const missing = FIELDS.filter(f => !details[f]);
  return {
    url: String(rawUrl).trim(), finalUrl: home.finalUrl, ok: true, ...details,
    foundCount: FIELDS.length - missing.length, totalFields: FIELDS.length, missing,
    pagesRead: pagesRead.length, ms: Date.now() - started, at: new Date().toISOString(),
    aiSlotUsed: ai.slotUsed, aiAttempts: ai.attempts,
    source: seed.source || '', niche: seed.niche || '', searchLocation: seed.searchLocation || '', searchCountry: seed.country || '', countryProblem, complete: !countryProblem && gateFieldsFor(seed.country).every(f => details[f]),
  };
}
function domainKey(u) {
  try { const x = new URL(/^https?:\/\//i.test(u) ? u : 'https://' + u);
    return x.hostname.replace(/^www\./,'').toLowerCase() + (x.port ? ':' + x.port : ''); }
  catch { return String(u).trim().toLowerCase(); }
}
function normalizeSiteKey(u) {
  try {
    const x = new URL(/^https?:\/\//i.test(u) ? u : 'https://' + u);
    return x.hostname.replace(/^www\./,'').toLowerCase() + (x.port ? ':' + x.port : '') + x.pathname.replace(/\/$/,'');
  } catch { return String(u).trim().toLowerCase(); }
}

// ---------------- Find Businesses: free source (OpenStreetMap) ----------------
const NICHE_OSM = {
  'Restaurant': [['amenity','restaurant']],
  'Coffee Shop': [['amenity','cafe']],
  'Bakery': [['shop','bakery']],
  'E-commerce Store': [['shop','ecommerce'],['office','ecommerce']],
  'Gym / Fitness': [['leisure','fitness_centre'],['amenity','gym']],
  'Playground': [['leisure','playground']],
  'Salon & Spa': [['shop','hairdresser'],['shop','beauty'],['leisure','spa']],
  'Hotel': [['tourism','hotel']],
  'Clothing Store': [['shop','clothes']],
  'Grocery Store': [['shop','supermarket'],['shop','convenience'],['shop','grocery']],
  'Pharmacy': [['amenity','pharmacy']],
  'Real Estate': [['office','estate_agent']],
  'Car Repair': [['shop','car_repair']],
  'Pet Store': [['shop','pet']],
  'Jewelry Store': [['shop','jewelry']],
};
async function geocode(location) {
  const url = (process.env.SBWR_NOMINATIM_URL || 'https://nominatim.openstreetmap.org/search?format=jsonv2&limit=1&q=') + encodeURIComponent(location);
  const res = await fetchWithTimeout(url, { headers: { 'User-Agent': APP_UA, Accept: 'application/json' } }, 20000);
  if (!res.ok) throw new Error(`Location lookup failed (HTTP ${res.status})`);
  const rows = await res.json();
  if (!rows.length) throw new Error(`Location not found: ${location}`);
  return { lat: Number(rows[0].lat), lon: Number(rows[0].lon), label: rows[0].display_name };
}
function osmSeed(tags) {
  const street = [tags['addr:housenumber'], tags['addr:street']].filter(Boolean).join(' ').trim();
  return {
    businessName: tags.name || '',
    phone: tags.phone || tags['contact:phone'] || '',
    street,
    city: tags['addr:city'] || '',
    state: tags['addr:state'] || '',
    zip: tags['addr:postcode'] || '',
    country: tags['addr:country'] === 'US' ? 'United States' : tags['addr:country'] === 'BD' ? 'Bangladesh' : (tags['addr:country'] || ''),
  };
}
async function findFree(niche, location, limit, onStage, country = 'USA', round = 0) {
  const place = await geocode(country === 'Bangladesh' ? `${location}, Bangladesh` : `${location}, USA`);
  onStage(`Location found: ${place.label}`);
  const radius = [20000, 40000, 80000, 160000, 320000][Math.min(round, 4)]; // widen each round until the target is met
  const selectors = [];
  const pairs = NICHE_OSM[niche];
  if (pairs) {
    for (const [k, v] of pairs) {
      selectors.push(`nwr["${k}"="${v}"]["website"](around:${radius},${place.lat},${place.lon});`);
      selectors.push(`nwr["${k}"="${v}"]["contact:website"](around:${radius},${place.lat},${place.lon});`);
    }
  } else {
    const safe = niche.replace(/["\\]/g,'').trim();
    const value = safe.toLowerCase().replace(/[^a-z0-9]+/g,'_').replace(/^_|_$/g,'');
    for (const k of ['amenity','shop','leisure','office','tourism']) {
      selectors.push(`nwr["${k}"="${value}"]["website"](around:${radius},${place.lat},${place.lon});`);
    }
    selectors.push(`nwr["name"~"${safe}",i]["website"](around:${radius},${place.lat},${place.lon});`);
    selectors.push(`nwr["name"~"${safe}",i]["contact:website"](around:${radius},${place.lat},${place.lon});`);
  }
  const query = `[out:json][timeout:60];(${selectors.join('')});out center tags ${Math.max(limit * 3, 60)};`;
  // Overpass mirrors (v1.8): the main server often answers 429/504 under
  // load - that was the "Free Source error" on the owner's PC. Try each
  // mirror before giving up; the caller then falls back to Web Search.
  const mirrors = process.env.SBWR_OSM_URL ? [process.env.SBWR_OSM_URL]
    : ['https://overpass-api.de/api/interpreter', 'https://overpass.kumi.systems/api/interpreter',
       'https://overpass.nchc.org.tw/api/interpreter'];
  let data = null; const osmErrors = [];
  for (const mirror of mirrors) {
    try {
      const res = await fetchWithTimeout(mirror, {
        method: 'POST',
        headers: { 'User-Agent': APP_UA, 'Content-Type': 'application/x-www-form-urlencoded' },
        body: 'data=' + encodeURIComponent(query),
      }, 70000);
      if (!res.ok) { osmErrors.push(mirror.split('/')[2] + ' HTTP ' + res.status); continue; }
      data = await res.json(); break;
    } catch (e) { osmErrors.push(mirror.split('/')[2] + ' ' + String(e.message || e)); }
  }
  if (!data) throw new Error('Free source (OpenStreetMap) could not answer (' + osmErrors.join('; ') + ')');
  const seen = new Set();
  const found = [];
  for (const el of data.elements || []) {
    const tags = el.tags || {};
    const website = tags.website || tags['contact:website'] || '';
    if (!website) continue;
    try { if (isBlockedHost(new URL(/^https?:\/\//i.test(website) ? website : 'https://' + website).hostname)) continue; } catch { continue; }
    const key = normalizeSiteKey(website);
    if (seen.has(key)) continue;
    seen.add(key);
    found.push({ website, seed: osmSeed(tags) });
    if (found.length >= limit) break;
  }
  return found;
}

// ---------------- Find Businesses: Google Places API (official) ----------------
function parseGoogleAddress(formatted) {
  const out = { street:'', city:'', state:'', zip:'', country:'' };
  if (!formatted) return out;
  const parts = formatted.split(',').map(s => s.trim()).filter(Boolean);
  if (/^(USA|United States)$/i.test(parts[parts.length - 1] || '')) { out.country = 'United States'; parts.pop(); }
  if (/^Bangladesh$/i.test(parts[parts.length - 1] || '')) { out.country = 'Bangladesh'; parts.pop(); }
  const bdPostal = (parts[parts.length - 1] || '').match(/^(.*?)\s+(\d{4})$/);
  if (out.country === 'Bangladesh' && bdPostal) { out.zip = bdPostal[2]; parts[parts.length - 1] = bdPostal[1].trim(); }
  const last = parts[parts.length - 1] || '';
  const m = last.match(new RegExp(`^(${US_STATES})\\s+(\\d{5}(?:-\\d{4})?)$`));
  if (m) { out.state = m[1]; out.zip = m[2]; parts.pop(); }
  if (parts.length >= 2) { out.city = parts.pop(); out.street = parts.join(', '); }
  else if (parts.length === 1) out.street = parts[0];
  return out;
}
async function googleJson(url) {
  const res = await fetchWithTimeout(url, { headers: { 'User-Agent': APP_UA } }, 30000);
  if (!res.ok) throw new Error(`Google Places API request failed (HTTP ${res.status})`);
  const data = await res.json();
  if (data.status && !['OK','ZERO_RESULTS'].includes(data.status)) {
    throw new Error(`Google Places API: ${data.status}${data.error_message ? ' - ' + data.error_message : ''}`);
  }
  return data;
}
async function findGoogle(niche, location, limit, googleKey, onStage, country = 'USA') {
  if (!googleKey) {
    throw new Error('Google Places API Key is empty. Paste your Google Places API Key in the Find Businesses section, or choose Free Source.');
  }
  const base = process.env.SBWR_GOOGLE_BASE || 'https://maps.googleapis.com/maps/api/place';
  const found = [];
  const seen = new Set();
  let pageToken = '';
  let pages = 0;
  while (found.length < limit && pages < 3) {
    pages++;
    const url = pageToken
      ? `${base}/textsearch/json?pagetoken=${encodeURIComponent(pageToken)}&key=${encodeURIComponent(googleKey)}`
      : `${base}/textsearch/json?query=${encodeURIComponent(`${niche} in ${location}, ${country}`)}&region=${country === 'Bangladesh' ? 'bd' : 'us'}&key=${encodeURIComponent(googleKey)}`;
    const data = await googleJson(url);
    onStage(`Google Places page ${pages}: ${(data.results || []).length} places`);
    for (const place of data.results || []) {
      if (found.length >= limit) break;
      const detailUrl = `${base}/details/json?place_id=${encodeURIComponent(place.place_id)}&fields=name,website,formatted_phone_number,formatted_address&key=${encodeURIComponent(googleKey)}`;
      let detail;
      try { detail = (await googleJson(detailUrl)).result || {}; } catch { continue; }
      const website = detail.website || '';
      if (!website) continue;
      const key = normalizeSiteKey(website);
      if (seen.has(key)) continue;
      seen.add(key);
      found.push({
        website,
        seed: { businessName: detail.name || place.name || '', phone: detail.formatted_phone_number || '',
          ...parseGoogleAddress(detail.formatted_address || place.formatted_address || '') },
      });
    }
    pageToken = data.next_page_token || '';
    if (!pageToken) break;
    await sleep(2000); // a fresh page token needs a moment before it works
  }
  return found;
}


// ---------------- Find Businesses: Web Search (free) ----------------
// Note: Google's own search page is not scraped - automated searches there
// get captcha / IP blocks. DuckDuckGo HTML is tried first, Bing second.
const BLOCKED_HOSTS = [
  'yelp.com','tripadvisor.com','facebook.com','instagram.com','twitter.com','x.com',
  'youtube.com','tiktok.com','linkedin.com','pinterest.com','wikipedia.org','wikimedia.org',
  'opentable.com','resy.com','grubhub.com','doordash.com','ubereats.com','seamless.com',
  'restaurantji.com','restaurantguru.com','zomato.com','mapquest.com','yellowpages.com',
  'bbb.org','chamberofcommerce.com','indeed.com','glassdoor.com','google.com','bing.com',
  'duckduckgo.com','merriam-webster.com','dictionary.com','thefreedictionary.com',
  'spanishdict.com','vocabulary.com','definitions.net','cambridge.org','lowes.com',
  'bestbuy.com','amazon.com','eater.com','timeout.com','thrillist.com','infatuation.com',
  'foursquare.com','mapcarta.com','openstreetmap.org','apple.com','microsoft.com',
  'latimes.com','nytimes.com','michelin.com','discoverlosangeles.com','visitcalifornia.com',
  'cnn.com','bbc.com','bikroy.com','daraz.com.bd','foodpanda.com.bd','pathao.com','hungrynaki.com','shohoz.com','prothomalo.com','thedailystar.net','dhakatribune.com','banglanews24.com','bdjobs.com','ajkerdeal.com','forbes.com','washingtonpost.com','usatoday.com','abc7.com',
];
function isBlockedHost(host) {
  host = host.replace(/^www\./,'').toLowerCase();
  return BLOCKED_HOSTS.some(b => host === b || host.endsWith('.' + b));
}
function candidateFromUrl(raw, title) {
  try {
    const u = new URL(raw);
    if (!/^https?:$/.test(u.protocol) || isBlockedHost(u.hostname)) return null;
    return { website: u.href, seed: { businessName: '' }, title: title || '' };
  } catch { return null; }
}
async function searchDuckDuckGo(query, country = 'USA') {
  // v1.9.3: ask DuckDuckGo for the selected country's region (kl=us-en /
  // kl=bd-en). Without it, a PC in Bangladesh got Bangladeshi results
  // even when USA was selected.
  const kl = country === 'Bangladesh' ? 'bd-en' : 'us-en';
  const base = process.env.SBWR_DDG_URL || `https://html.duckduckgo.com/html/?kl=${kl}&q=`;
  const res = await fetchWithTimeout(base + encodeURIComponent(query), {
    headers: { 'User-Agent': BROWSER_UA, 'Accept-Language': country === 'Bangladesh' ? 'en-BD,en;q=0.9' : 'en-US,en;q=0.9' },
  }, 25000);
  if (!res.ok) throw new Error(`DuckDuckGo HTTP ${res.status}`);
  const html = await res.text();
  if (/anomaly|captcha/i.test(html) && !html.includes('result__a')) throw new Error('DuckDuckGo blocked the search (captcha)');
  const out = [];
  const re = /<a[^>]+class="result__a"[^>]+href="([^"]+)"[^>]*>([\s\S]*?)<\/a>/gi;
  let m;
  while ((m = re.exec(html))) {
    let href = decodeEntities(m[1]);
    const uddg = href.match(/[?&]uddg=([^&]+)/);
    if (uddg) href = decodeURIComponent(uddg[1]);
    const c = candidateFromUrl(href, htmlToText(m[2]));
    if (c) out.push(c);
  }
  return out;
}
async function searchBing(query, first = 1, country = 'USA') {
  const cc = country === 'Bangladesh' ? 'BD' : 'US';
  const url = process.env.SBWR_BING_URL ? process.env.SBWR_BING_URL + encodeURIComponent(query) + '&first=' + first
    : `https://www.bing.com/search?mkt=en-${cc}&cc=${cc}&count=20&first=` + first + '&q=' + encodeURIComponent(query);
  const res = await fetchWithTimeout(url, {
    headers: { 'User-Agent': BROWSER_UA, 'Accept-Language': country === 'Bangladesh' ? 'en-BD,en;q=0.9' : 'en-US,en;q=0.9' },
  }, 25000);
  if (!res.ok) throw new Error(`Bing HTTP ${res.status}`);
  const html = await res.text();
  const out = [];
  const blocks = html.match(/<li class="b_algo"[\s\S]*?<\/li>/gi) || [];
  for (const block of blocks) {
    const m = block.match(/<h2[^>]*><a[^>]+href="([^"]+)"[^>]*>([\s\S]*?)<\/a>/i);
    if (!m) continue;
    let href = decodeEntities(m[1]);
    const u = href.match(/[?&]u=a1([^&]+)/);
    if (u) {
      try { href = Buffer.from(decodeURIComponent(u[1]), 'base64url').toString('utf8'); } catch { /* keep original */ }
    }
    const c = candidateFromUrl(href, htmlToText(m[2]));
    if (c) out.push(c);
  }
  return out;
}
async function findWebSearch(niche, location, limit, onStage, country = 'USA', round = 0) {
  const place = `${location}, ${country}`;
  const queries = [
    `${niche} ${place} official website`,
    `${niche} in ${place} contact address`,
    `best ${niche} ${place} official site`,
    `${niche} ${place} menu reservations`,
    `${niche} near ${place} contact us`,
    `top ${niche} in ${place}`,
    `${place} ${niche} hours address phone`,
    `${niche} ${place} downtown`,
    `${niche} ${place} reviews contact`,
    `${niche} ${place} order online`,
    `local ${niche} ${place} website`,
    `${niche} ${place} facebook alternative official`,
  ];
  const rotated = queries.slice(round % queries.length).concat(queries.slice(0, round % queries.length));
  const seenDomains = new Set();
  const found = [];
  const errors = [];
  let emptyQueries = 0;
  for (const query of rotated) {
    if (found.length >= limit || emptyQueries >= 4) break;
    const beforeCount = found.length;
    let results = [];
    try { results = await searchDuckDuckGo(query, country); }
    catch (e) { errors.push(String(e.message || e)); }
    if (!results.length) {
      try { results = await searchBing(query, 1 + round * 20, country); }
      catch (e) { errors.push(String(e.message || e)); }
    }
    if (limit > 50 && results.length) {
      try { results = results.concat(await searchBing(query, 11 + round * 20, country), await searchBing(query, 21 + round * 20, country)); }
      catch { /* extra pages are a bonus */ }
    }
    for (const c of results) {
      const domain = domainKey(c.website); // v1.9.2 same dedupe key as everywhere else
      if (seenDomains.has(domain)) continue;
      seenDomains.add(domain);
      found.push(c);
      if (found.length >= limit) break;
    }
    if (found.length === beforeCount) emptyQueries++; else emptyQueries = 0;
    onStage(`Web search "${query}" - ${found.length} business websites so far`);
    await sleep(700); // stay gentle with the free search engines
  }
  if (!found.length && errors.length) {
    throw new Error('Web Search could not collect websites (' + [...new Set(errors)].join('; ') +
      '). Try Free Source (OpenStreetMap) or AI Search instead.');
  }
  return found;
}

// ---------------- Find Businesses: AI Search (the 10 API Key slots) ----------------
// Uses the same 10 API Key slots as AI Settings, with rotation/cooldown, and
// the model's Google Search grounding tool. Every website the AI returns is
// fetched and verified before it is accepted - invented or wrong URLs and
// directory/social sites are dropped. The same research + quality gate then
// runs on the verified websites, exactly like every other source.
async function findAiSearch(niche, location, limit, apiKeys, onStage, onSkip, country = 'USA', excludeDomains = []) {
  const cacheKey = crypto.createHash('sha256')
    .update([niche, location, country].join('|').toLowerCase()).digest('hex').slice(0, 24);
  const cached = cacheGet('search', cacheKey, 24 * 3600e3);
  if (cached && cached.length) {
    const freshCached = cached.filter(c => !excludeDomains.includes(domainKey(c.website)));
    if (freshCached.length) {
      onStage(`AI Search: using saved result for this search (24h cache) - 0 API calls spent.`);
      return freshCached.slice(0, Math.max(limit, 50));
    }
    // v1.9.2 small batches: saved batch fully checked - ask for the NEXT
    // small batch (already-checked domains are excluded in the prompt),
    // so a big target keeps moving instead of stopping.
    onStage(`AI Search: previous batch for ${location} fully checked - asking for the next small batch...`);
  }
  const keys = normalizeKeys(apiKeys);
  if (!keys.some(Boolean)) {
    throw new Error('AI Search needs an API Key. Paste at least one key in AI Settings (10 slots), or choose Web Search (Free) / Free Source.');
  }
  const prompt = `List up to ${limit} real ${niche} businesses in ${location}, ${country} with their own official website. Verify with Google Search. Return ONLY a JSON array of website URLs: ["https://..."]. No Yelp/TripAdvisor/Facebook/Instagram/directories/delivery sites. Only businesses physically in ${country}. Never invent a URL; if unsure, leave it out.` +
    (excludeDomains.length ? ` Exclude: ${excludeDomains.slice(-60).join(',')}.` : '');
  const failures = [];
  const nextSlot = from => { for (let j = from + 1; j < keys.length; j++) if (keys[j]) return j + 1; return 0; };
  for (let slot = 0; slot < keys.length; slot++) {
    const key = keys[slot];
    if (!key) continue;
    const left = cooldownLeftMs(slot + 1, key);
    if (left > 0) {
      failures.push(`API Key ${slot + 1}: limit finished, cooling down - try again in ${fmtWait(left)}`);
      const nx = nextSlot(slot);
      onStage(`🔴 API Key slot ${slot + 1} is on cooldown (${fmtWait(left)} left)` + (nx ? ` - trying slot ${nx}...` : ''));
      continue;
    }
    try {
      onStage(`AI Search with API Key slot ${slot + 1}...`);
      let r = await callGemini(key, {
        contents: [{ parts: [{ text: prompt }] }],
        tools: [{ google_search: {} }],
        generationConfig: { maxOutputTokens: 40 * limit + 200 },
      }, 'search', 90000, slot + 1, false, { softFail: true }); // grounding is an optional try only
      if (!r.ok && (r.status === 429 || r.status >= 500)) {
        // Grounding quota is separate and can be 0 on free keys while the
        // key itself works (Test passes). Retry once without the search
        // tool; every returned website is still fetched and verified.
        onStage(`API Key slot ${slot + 1}: ${r.status >= 500 ? 'search model overloaded (HTTP ' + r.status + ') - retrying this key on the lite model without grounding' : 'Google Search grounding quota finished - retrying this key without grounding'} (websites still verified)...`);
        r = await callGemini(key, { contents: [{ parts: [{ text: prompt }] }], generationConfig: { maxOutputTokens: 40 * limit + 200 } }, 'search', 90000, slot + 1, true);
      }
      if (!r.ok) {
        failures.push(`API Key ${slot + 1}: ${r.status === 0 ? r.message : classifyAiError(r.status, r.message)}` +
          (r.tried.length > 1 ? ' Models tried: ' + r.tried.join('; ') : ''));
        const nx = nextSlot(slot);
        const wait = cooldownLeftMs(slot + 1, key);
        onStage((r.status === 429
          ? `🔴 API Key slot ${slot + 1}: limit finished (HTTP 429)` + (wait > 0 ? `, cooldown ${fmtWait(wait)}` : '')
          : `🔴 API Key slot ${slot + 1}: error (HTTP ${r.status})`) +
          (nx ? ` - trying slot ${nx} automatically...` : ' - no more slots to try'));
        continue;
      }
      onStage(`AI Search answered with model ${r.model}. Verifying websites...`);
      const data = r.data;
      const text = data?.candidates?.[0]?.content?.parts?.map(p => p.text || '').join('') || '';
      let items = [];
      const jsonMatch = text.match(/\[[\s\S]*\]/);
      if (jsonMatch) { try { items = JSON.parse(jsonMatch[0]); } catch { items = []; } }
      if (!items.length) {
        const urls = text.match(/https?:\/\/[^\s"'\)\]]+/g) || [];
        items = urls.map(u => ({ website: u.replace(/[.,;]+$/, '') }));
      }
      // Grounding sources as a fallback if the model listed no URLs in text.
      if (!items.length) {
        const chunks = data?.candidates?.[0]?.groundingMetadata?.groundingChunks || [];
        items = chunks.map(c => ({ businessName: c?.web?.title || '', website: c?.web?.uri || '' })).filter(i => i.website);
      }
      if (!items.length) { failures.push(`API Key ${slot + 1}: AI replied but returned no websites for this niche/location`); continue; }
      const seenDomains = new Set();
      const verified = [];
      for (const item of items) {
        if (verified.length >= limit) break;
        const c = candidateFromUrl(String(typeof item === 'string' ? item : item.website || '').trim(), String(typeof item === 'string' ? '' : item.businessName || ''));
        if (!c) {
          if (item && (item.website || typeof item === 'string')) onSkip({ website: String(typeof item === 'string' ? item : item.website), reason: 'Dropped before research - directory/social or invalid website' });
          continue;
        }
        const domain = domainKey(c.website); // v1.9.2 same dedupe key as everywhere else
        if (seenDomains.has(domain)) continue;
        seenDomains.add(domain);
        try {
          const page = await fetchPage(c.website, 15000); // verify it really exists
          verified.push({ website: page.finalUrl, seed: { businessName: String(typeof item === 'string' ? '' : item.businessName || '').trim() } });
          onStage(`AI Search: verified ${verified.length} websites so far`);
        } catch (e) {
          onSkip({ website: c.website, reason: 'Dropped before research - website could not be verified (' + String(e.message || e) + ')' });
        }
      }
      if (verified.length) {
        const prev = cacheGet('search', cacheKey, 24 * 3600e3) || [];
        const merged = [...prev];
        for (const v of verified) if (!merged.some(m => domainKey(m.website) === domainKey(v.website))) merged.push(v);
        cachePut('search', cacheKey, merged.slice(-500));
        return verified;
      }
      failures.push(`API Key ${slot + 1}: websites returned could not be verified (wrong/invented links are dropped)`);
    } catch (e) {
      failures.push(`API Key ${slot + 1}: network problem (${String(e.message || e)}) - check your internet connection`);
    }
  }
  const limitFails = failures.filter(f => /429|limit finished/i.test(f)).length;
  const sharedHint = limitFails >= 2 ? ' Hint: several slots hit the limit at the same time. If these keys were created in the same Google project, they share one quota - one finished means all finished. Create keys in separate projects/accounts for separate quota.' : '';
  if (sharedHint) onStage('Note:' + sharedHint);
  const waits = keys.map((k, i) => k ? cooldownLeftMs(i + 1, k) : 0).filter(w => w > 0);
  const retryNote = waits.length ? ` Earliest retry: in ${fmtWait(Math.min(...waits))} (when the first cooldown ends).` : '';
  throw new Error('AI Search could not collect websites. Reason: ' + failures.join(' | ') + '.' + sharedHint + retryNote +
    ' What to do: look at the red status under each API Key in AI Settings, press Test to re-check a key, add another key in an empty slot, or choose Web Search (Free) - it needs no key.');
}

// ---------------- Jobs ----------------
const jobs = new Map();
let latestJobId = '';
// Live log (v1.9, owner's order): every real event of a run is appended
// here in memory only (never a file, temp-clean rules untouched) so the
// page can show exactly where the work is: area, website being checked,
// saved, skipped with reason, API slot changes, source fallback.
function jobLog(job, type, text) {
  const last = job.log[job.log.length - 1];
  if (last && last.type === type && last.text === text) return;
  job.log.push({ seq: ++job.logSeq, at: new Date().toLocaleTimeString('en-GB'), type, text });
  if (job.log.length > 200) job.log.splice(0, job.log.length - 200);
}
function newJob(kind, total) {
  const id = Math.random().toString(36).slice(2, 10);
  const job = { id, kind, total, done: 0, finished: false, results: [], stage: '',
    found: 0, researched: 0, kept: 0, skipped: 0, skipReasons: [], error: '', stageLog: [],
    log: [], logSeq: 0, currentArea: '',
    startedAt: Date.now(), elapsedSec: 0, target: 0, stopRequested: false, stopReason: '' };
  jobs.set(id, job);
  latestJobId = id;
  // Keep only the last few jobs in memory.
  while (jobs.size > 5) jobs.delete(jobs.keys().next().value);
  return job;
}
async function runBatchJob(job, urls, apiKeys, concurrency = 12) {
  job.results = new Array(urls.length).fill(null);
  let idx = 0;
  async function worker() {
    while (idx < urls.length) {
      const my = idx++;
      jobLog(job, 'checking', `Checking ${domainKey(urls[my])} (${my + 1}/${urls.length})...`);
      try { job.results[my] = await researchSite(urls[my], apiKeys);
        const r = job.results[my];
        if (r && r.ok) jobLog(job, 'saved', `✓ Saved ${r.businessName || domainKey(urls[my])} - ${domainKey(urls[my])}`);
        else jobLog(job, 'skip', `Skipped ${domainKey(urls[my])} - ${(r && r.error) || 'incomplete details'}`);
      }
      catch (e) {
        jobLog(job, 'skip', `Skipped ${domainKey(urls[my])} - could not be read: ${String(e.message || e)}`);
        job.results[my] = { url: urls[my], ok: false, error: String(e.message || e), foundCount: 0,
          totalFields: FIELDS.length, missing: [...FIELDS], at: new Date().toISOString() };
      }
      job.done++;
    }
  }
  await Promise.all(Array.from({ length: Math.min(concurrency, urls.length) }, worker));
  const data = loadData();
  data.history = [...job.results.filter(r => r && r.ok), ...data.history].slice(0, 500);
  saveData(data);
  job.elapsedSec = Math.round((Date.now() - job.startedAt) / 100) / 10;
  job.finished = true;
}
const US_STATE_NAMES = {AL:'Alabama',AK:'Alaska',AZ:'Arizona',AR:'Arkansas',CA:'California',CO:'Colorado',CT:'Connecticut',DE:'Delaware',FL:'Florida',GA:'Georgia',HI:'Hawaii',ID:'Idaho',IL:'Illinois',IN:'Indiana',IA:'Iowa',KS:'Kansas',KY:'Kentucky',LA:'Louisiana',ME:'Maine',MD:'Maryland',MA:'Massachusetts',MI:'Michigan',MN:'Minnesota',MS:'Mississippi',MO:'Missouri',MT:'Montana',NE:'Nebraska',NV:'Nevada',NH:'New Hampshire',NJ:'New Jersey',NM:'New Mexico',NY:'New York',NC:'North Carolina',ND:'North Dakota',OH:'Ohio',OK:'Oklahoma',OR:'Oregon',PA:'Pennsylvania',RI:'Rhode Island',SC:'South Carolina',SD:'South Dakota',TN:'Tennessee',TX:'Texas',UT:'Utah',VT:'Vermont',VA:'Virginia',WA:'Washington',WV:'West Virginia',WI:'Wisconsin',WY:'Wyoming',DC:'District of Columbia'};
// Geographic expansion (owner asked what happens when a city runs out):
// 1) the chosen city  2) nearby cities in the same state / other districts
// 3) the whole state / country. Progress always names the current area -
// the search never silently leaves the chosen city.
function expansionAreas(location, country) {
  const areas = [{ label: location, query: location }];
  if (country === 'Bangladesh') {
    for (const d of BD_DISTRICTS) if (d.toLowerCase() !== location.toLowerCase())
      areas.push({ label: d + ' district (expanded from ' + location + ')', query: d });
    areas.push({ label: 'all of Bangladesh (expanded)', query: 'Bangladesh' });
    return areas;
  }
  const m = location.match(/,\s*([A-Z]{2})\s*$/);
  const state = m ? m[1] : '';
  const nearby = {
    CA:['Long Beach, CA','Pasadena, CA','Santa Monica, CA','Glendale, CA','Burbank, CA','Anaheim, CA','Riverside, CA','San Diego, CA','San Jose, CA','San Francisco, CA','Sacramento, CA','Fresno, CA'],
    TX:['Houston, TX','Dallas, TX','Austin, TX','San Antonio, TX','Fort Worth, TX','El Paso, TX'],
    NY:['Buffalo, NY','Rochester, NY','Syracuse, NY','Albany, NY','Yonkers, NY'],
    FL:['Miami, FL','Orlando, FL','Tampa, FL','Jacksonville, FL','Fort Lauderdale, FL'],
  }[state] || [];
  for (const c of nearby) if (c.toLowerCase() !== location.toLowerCase())
    areas.push({ label: c + ' (nearby, expanded from ' + location + ')', query: c });
  if (state && US_STATE_NAMES[state])
    areas.push({ label: 'all of ' + US_STATE_NAMES[state] + ' state (expanded)', query: US_STATE_NAMES[state] });
  return areas;
}
async function runFindJob(job, { niche, location, country = 'USA', limit, source, googleKey, apiKeys, concurrency = 12, durationMinutes = 0 }) {
  // Target loop (v1.8, owner's order): keep collecting + researching until
  // `limit` COMPLETE records are saved, or every source is truly
  // exhausted, or the owner presses Stop. Skips never stop the run.
  job.target = limit;
  job.durationMinutes = durationMinutes;
  const deadline = durationMinutes > 0 ? Date.now() + durationMinutes * 60000 : 0;
  job.deadlineAt = deadline ? new Date(deadline).toISOString() : '';
  const timeLeft = () => deadline ? deadline - Date.now() : Infinity;
  const areas = expansionAreas(location, country);
  let areaIdx = 0;
  const sourceNames = { google: 'Google Places API', free: 'Free Source (OpenStreetMap)',
    web: 'Web Search (Free)', ai: 'AI Search (API Keys)' };
  const aiCallsAtStart = totalAiRequests(); job.aiCalls = 0;
  const onStage = s => { job.stage = s; job.aiCalls = totalAiRequests() - aiCallsAtStart;
    if (job.stageLog[job.stageLog.length-1] !== s) job.stageLog.push(s);
    if (job.stageLog.length > 200) job.stageLog.splice(0, job.stageLog.length - 200);
    if (/^Location found:|^Round \d+: no new websites found/.test(s)) return;
    jobLog(job, /API Key slot|cooldown|limit finished/i.test(s) ? 'slot'
      : /switched to|fallback/i.test(s) ? 'fallback'
      : /expanding|searching .* in |no new websites/i.test(s) ? 'area' : 'stage', s); };
  const onSkip = s => { job.skipped++; job.skipReasons.push(s);
    jobLog(job, 'skip', `Skipped ${domainKey(s.website)} - ${s.reason}`); };
  jobLog(job, 'area', `Started: ${niche} in ${location}, ${country} - target ${limit} complete businesses, source ${sourceNames[source]}` +
    (durationMinutes ? `, run time ${durationMinutes >= 1440 ? '24 hours' : durationMinutes >= 720 ? 'all day (12 hours)' : durationMinutes + ' minutes'}` : '') + '.');
  const seen = new Set(loadData().history.map(h => domainKey(h.finalUrl || h.url)));
  const seenThisRun = [];
  const keptRows = [];
  const maxResearched = Math.max(limit * 30, 600);
  let exhaustedRounds = 0;
  try {
    for (let round = 0; round < 10000 && job.kept < limit && !job.stopRequested; round++) {
      if (timeLeft() <= 0) { job.stopReason = 'the chosen run time finished'; break; }
      if (job.researched >= maxResearched) { job.stopReason = `stopped after researching ${job.researched} websites (safety cap)`; break; }
      // v1.9.2 (owner: split the work so it never stops): AI Search asks
      // in small batches of 10 - one failed batch never kills the run,
      // the next batch continues. Other sources keep big batches.
      const batchSize = source === 'ai' ? 10 : Math.max(50, Math.min(250, (limit - job.kept) * 5));
      const area = areas[Math.min(areaIdx, areas.length - 1)];
      job.currentArea = area.label;
      if (source === 'ai') jobLog(job, 'stage', `Batch ${round + 1}: asking AI Search for up to ${batchSize} websites in ${area.label} (saved ${job.kept}/${limit})...`);
      onStage(`Round ${round + 1}: searching ${sourceNames[source]} in ${area.label} - saved ${job.kept}/${limit} so far` +
        (deadline ? ` - run time left ${fmtWait(timeLeft())}` : '') + '...');
      // No source auto-switch (owner's order 2026-12-26): only the
      // source he chose runs. If it cannot continue, the run reports
      // that honestly instead of switching to another source.
      let candidates = null; const sourceErrors = [];
      const order = [source];
      let fresh = [], roundSource = source;
      for (let si = 0; si < order.length; si++) {
        const src = order[si];
        if (job.stopRequested) break;
        let reason = '';
        try {
          candidates = src === 'google' ? await findGoogle(niche, area.query, batchSize, googleKey, onStage, country)
            : src === 'web' ? await findWebSearch(niche, area.query, batchSize, onStage, country, round)
            : src === 'ai' ? await findAiSearch(niche, area.query, batchSize, apiKeys, onStage, onSkip, country, seenThisRun)
            : await findFree(niche, area.query, batchSize, onStage, country, round);
          fresh = [];
          for (const c of candidates || []) {
            const key = domainKey(c.website);
            if (seen.has(key)) continue;
            seen.add(key); seenThisRun.push(key);
            // v1.9.3 country filter, same for every source: a website
            // from the other country is skipped before research, with
            // the reason in the live log.
            const problem = candidateCountryProblem(c.website, c.seed, country);
            if (problem) {
              job.skipped++;
              const reason = 'Wrong country - ' + problem;
              job.skipReasons.push({ website: c.website, reason });
              jobLog(job, 'skip', `Skipped ${key} - ${reason} (saved ${job.kept}/${limit}, skipped ${job.skipped})`);
              continue;
            }
            fresh.push(c);
          }
          if (fresh.length) {
            roundSource = src;
            if (src !== source) jobLog(job, 'fallback',
              `Source switch: now searching with ${sourceNames[src]} in ${area.label} (saved ${job.kept}/${limit}, target not full yet - search continues).`);
            break;
          }
          reason = 'no new websites from this source in this area';
          candidates = [];
        } catch (e) {
          reason = String(e.message || e);
          sourceErrors.push(sourceNames[src] + ': ' + reason);
          candidates = null; fresh = [];
        }
        const next = order[si + 1];
        if (next && !job.stopRequested) {
          jobLog(job, 'fallback',
            `Source switch: ${sourceNames[src]} could not continue (${reason.slice(0, 180)}) - switched to ${sourceNames[next]} automatically. Saved ${job.kept}/${limit}, target not full yet.`);
          onStage(`Switched source: ${sourceNames[src]} -> ${sourceNames[next]} (saved ${job.kept}/${limit})...`);
        }
      }
      if (!candidates && !fresh.length && sourceErrors.length === order.length) {
        // v1.9.2: one failed batch never ends the run - move to the next
        // area and keep going. Only when every area failed do we stop.
        if (areaIdx < areas.length - 1 && !job.stopRequested) {
          areaIdx++; exhaustedRounds = 0;
          jobLog(job, 'area', `Batch failed in ${area.label} - moving to the next area: ${areas[areaIdx].label}. Saved ${job.kept}/${limit} so far, search continues.`);
          continue;
        }
        job.stopReason = 'all areas failed: ' + sourceErrors.join(' | '); break;
      }
      job.found += fresh.length;
      if (fresh.length) jobLog(job, 'stage', `Found ${fresh.length} new websites in ${area.label} - checking them now (saved ${job.kept}/${limit}, skipped ${job.skipped}).`);
      if (!fresh.length) {
        exhaustedRounds++;
        onStage(`Round ${round + 1}: no new websites found (${exhaustedRounds}/3 empty rounds) - widening the search...`);
        if (exhaustedRounds >= (source === 'ai' ? 1 : 2)) {
          if (areaIdx < areas.length - 1) {
            areaIdx++; exhaustedRounds = 0;
            onStage(`No new websites left in ${area.label} - expanding search to ${areas[areaIdx].label}. Saved ${job.kept}/${limit} so far.`);
            continue;
          }
          if (deadline && timeLeft() > 0) {
            onStage(`All areas searched. Deep continuous mode: waiting, then searching again until the run time ends. Saved ${job.kept}/${limit}. Press Stop any time.`);
            for (let w = 0; w < 60 && !job.stopRequested && timeLeft() > 0; w++) await sleep(1000);
            areaIdx = 0; exhaustedRounds = 0;
            continue;
          }
          job.stopReason = 'no more new websites could be found - city, nearby areas and the whole ' +
            (country === 'Bangladesh' ? 'country' : 'state') + ' were all searched';
          break;
        }
        continue;
      }
      exhaustedRounds = 0;
      let idx = 0;
      async function worker() {
        while (idx < fresh.length && job.kept < limit && !job.stopRequested && timeLeft() > 0) {
          const c = fresh[idx++];
          jobLog(job, 'checking', `Checking ${domainKey(c.website)} (from ${sourceNames[roundSource]}, area: ${area.label})...`);
          try {
            const row = await researchSite(c.website, apiKeys,
              { ...c.seed, aiFillMaxMissing: 3, city: c.seed?.city || (country === 'Bangladesh' ? location : ''),
                source: sourceNames[roundSource] || roundSource, niche, searchLocation: area.query, country });
            job.researched++;
            const missingGate = gateFieldsFor(country).filter(f => !row[f]);
            if (row.countryProblem) {
              // v1.9.3: the website's own address/phone is in the other
              // country - never save it under the selected country.
              job.skipped++;
              const reason = `Wrong country - ${row.countryProblem} (you selected ${country})`;
              job.skipReasons.push({ website: c.website, reason });
              jobLog(job, 'skip', `Skipped ${domainKey(c.website)} - ${reason} (saved ${job.kept}/${limit}, skipped ${job.skipped})`);
            } else if (missingGate.length) {
              job.skipped++;
              const reason = 'Incomplete - missing ' + missingGate.map(f => FIELD_LABELS[f]).join(', ');
              job.skipReasons.push({ website: c.website, reason });
              jobLog(job, 'skip', `Skipped ${domainKey(c.website)} - ${reason} (saved ${job.kept}/${limit}, skipped ${job.skipped})`);
            } else {
              if (job.kept >= limit) { job.skipped++; jobLog(job, 'skip', `Skipped ${domainKey(c.website)} - target already full (${limit})`); continue; }
              keptRows.push(row); job.kept++;
              const data = loadData();           // save immediately, live
              data.history = [row, ...data.history].slice(0, 5000);
              saveData(data);
              jobLog(job, 'saved', `✓ Saved ${row.businessName || domainKey(c.website)} - ${domainKey(c.website)} (saved ${job.kept}/${limit}, researched ${job.researched}, skipped ${job.skipped})`);
              onStage(`Saved ${job.kept}/${limit} complete businesses (researched ${job.researched}, skipped ${job.skipped}) - still searching until the target is full...`);
            }
          } catch (e) {
            job.researched++; job.skipped++;
            job.skipReasons.push({ website: c.website, reason: 'Website could not be read: ' + String(e.message || e) });
            jobLog(job, 'skip', `Skipped ${domainKey(c.website)} - website could not be read: ${String(e.message || e)} (saved ${job.kept}/${limit}, skipped ${job.skipped})`);
          }
          job.done = job.researched + job.skipped;
          job.total = Math.max(job.found, job.done);
        }
      }
      await Promise.all(Array.from({ length: Math.min(concurrency, Math.max(fresh.length, 1)) }, worker));
    }
    if (job.stopRequested) job.stopReason = 'stopped by you';
    job.results = keptRows;
    job.aiCalls = totalAiRequests() - aiCallsAtStart;
    job.stage = job.kept >= limit
      ? `Target complete: saved ${job.kept}/${limit} complete businesses. Researched ${job.researched}, skipped ${job.skipped}. API calls used: ${job.aiCalls}.`
      : `Finished: saved ${job.kept}/${limit} complete businesses (${job.stopReason || 'sources exhausted'}). Researched ${job.researched}, skipped ${job.skipped}. API calls used: ${job.aiCalls}.`;
  } catch (e) {
    job.error = String(e.message || e);
    job.stage = job.error;
  }
  jobLog(job, job.error ? 'skip' : 'saved', job.stage);
  job.elapsedSec = Math.round((Date.now() - job.startedAt) / 100) / 10;
  job.finished = true;
}

// ---------------- Excel (.xlsx) export, no dependencies ----------------
const CRC_TABLE = (() => { const t = []; for (let n = 0; n < 256; n++) { let c = n;
  for (let k = 0; k < 8; k++) c = c & 1 ? 0xEDB88320 ^ (c >>> 1) : c >>> 1; t[n] = c >>> 0; } return t; })();
function crc32(buf) { let c = 0xFFFFFFFF; for (const b of buf) c = CRC_TABLE[(c ^ b) & 0xFF] ^ (c >>> 8); return (c ^ 0xFFFFFFFF) >>> 0; }
function zipStore(files) {
  const chunks = [], central = [];
  let offset = 0;
  for (const f of files) {
    const name = Buffer.from(f.name), crc = crc32(f.data);
    const local = Buffer.alloc(30);
    local.writeUInt32LE(0x04034b50, 0); local.writeUInt16LE(20, 4);
    local.writeUInt32LE(crc, 14); local.writeUInt32LE(f.data.length, 18); local.writeUInt32LE(f.data.length, 22);
    local.writeUInt16LE(name.length, 26);
    chunks.push(local, name, f.data);
    const cen = Buffer.alloc(46);
    cen.writeUInt32LE(0x02014b50, 0); cen.writeUInt16LE(20, 4); cen.writeUInt16LE(20, 6);
    cen.writeUInt32LE(crc, 16); cen.writeUInt32LE(f.data.length, 20); cen.writeUInt32LE(f.data.length, 24);
    cen.writeUInt16LE(name.length, 28); cen.writeUInt32LE(offset, 42);
    central.push(cen, name);
    offset += 30 + name.length + f.data.length;
  }
  const cenBuf = Buffer.concat(central);
  const end = Buffer.alloc(22);
  end.writeUInt32LE(0x06054b50, 0); end.writeUInt16LE(files.length, 8); end.writeUInt16LE(files.length, 10);
  end.writeUInt32LE(cenBuf.length, 12); end.writeUInt32LE(offset, 16);
  return Buffer.concat([...chunks, cenBuf, end]);
}
const xmlEsc = s => String(s ?? '').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
function colName(i) { let s = ''; i++; while (i > 0) { const m = (i - 1) % 26; s = String.fromCharCode(65 + m) + s; i = Math.floor((i - 1) / 26); } return s; }
function buildXlsx(rows) {
  const headers = ['Website', ...FIELDS.map(f => FIELD_LABELS[f]), 'Found', 'Missing'];
  const all = [headers, ...rows.map(r => [r.finalUrl || r.url || '', ...FIELDS.map(k => r[k] || ''),
    `${r.foundCount ?? 0}/${r.totalFields ?? 9}`, (r.missing || []).join(', ')])];
  const widths = [34,26,26,28,18,34,16,10,18,12,16,10,24];
  const sheetRows = all.map((row, ri) => `<row r="${ri + 1}">` + row.map((v, ci) =>
    `<c r="${colName(ci)}${ri + 1}" t="inlineStr"${ri === 0 ? ' s="1"' : ''}><is><t xml:space="preserve">${xmlEsc(v)}</t></is></c>`).join('') + '</row>').join('');
  const cols = widths.map((w, i) => `<col min="${i + 1}" max="${i + 1}" width="${w}" customWidth="1"/>`).join('');
  const sheet = `<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><cols>${cols}</cols><sheetData>${sheetRows}</sheetData></worksheet>`;
  const styles = `<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">` +
    `<fonts count="2"><font><sz val="11"/><name val="Calibri"/></font><font><b/><sz val="11"/><color rgb="FFFFFFFF"/><name val="Calibri"/></font></fonts>` +
    `<fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill>` +
    `<fill><patternFill patternType="solid"><fgColor rgb="FF5B3DF0"/></patternFill></fill></fills>` +
    `<borders count="1"><border/></borders><cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>` +
    `<cellXfs count="2"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>` +
    `<xf numFmtId="0" fontId="1" fillId="2" borderId="0" xfId="0" applyFont="1" applyFill="1"/></cellXfs></styleSheet>`;
  return zipStore([
    { name: '[Content_Types].xml', data: Buffer.from(`<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/><Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/></Types>`) },
    { name: '_rels/.rels', data: Buffer.from(`<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>`) },
    { name: 'xl/workbook.xml', data: Buffer.from(`<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="Business List" sheetId="1" r:id="rId1"/></sheets></workbook>`) },
    { name: 'xl/_rels/workbook.xml.rels', data: Buffer.from(`<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/><Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/></Relationships>`) },
    { name: 'xl/worksheets/sheet1.xml', data: Buffer.from(sheet) },
    { name: 'xl/styles.xml', data: Buffer.from(styles) },
  ]);
}

// ---------------- HTTP ----------------
function sendJson(res, code, obj) {
  res.writeHead(code, { 'Content-Type': 'application/json; charset=utf-8' });
  res.end(JSON.stringify(obj));
}
function readBody(req) {
  return new Promise(resolve => {
    let b = '';
    req.on('data', c => { b += c; if (b.length > 2000000) req.destroy(); });
    req.on('end', () => { try { resolve(JSON.parse(b || '{}')); } catch { resolve({}); } });
  });
}

const server = http.createServer(async (req, res) => {
  const u = new URL(req.url, `http://127.0.0.1:${PORT}`);
  try {
    if (u.pathname === '/' || u.pathname === '/index.html') {
      res.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8' });
      return res.end(fs.readFileSync(path.join(HERE, 'public', 'index.html')));
    }
    if (u.pathname === '/api/research' && req.method === 'POST') {
      const body = await readBody(req);
      const urls = (Array.isArray(body.urls) ? body.urls : String(body.urls || '').split(/\s+/))
        .map(s => String(s).trim()).filter(Boolean).slice(0, 1000);
      if (!urls.length) return sendJson(res, 400, { error: 'Website list is empty' });
      const seenD = new Set();
      const uniqueUrls = urls.filter(u => { const d = domainKey(u); if (seenD.has(d)) return false; seenD.add(d); return true; });
      const job = newJob('batch', uniqueUrls.length);
      const conc = [8, 12, 20].includes(Number(body.concurrency)) ? Number(body.concurrency) : 12;
      runBatchJob(job, uniqueUrls, Array.isArray(body.apiKeys) ? body.apiKeys.slice(0, 10) : [body.apiKey], conc);
      return sendJson(res, 200, { jobId: job.id, total: job.total });
    }
    if (u.pathname === '/api/find' && req.method === 'POST') {
      const body = await readBody(req);
      const niche = String(body.customNiche || '').trim() || String(body.niche || '').trim();
      const location = String(body.location || '').trim();
      const country = body.country === 'Bangladesh' ? 'Bangladesh' : 'USA';
      const source = ['google','web','ai','free'].includes(body.source) ? body.source : 'free';
      const limit = Math.max(1, Math.min(5000, Number(body.limit) || 20)); // target of complete records to save
      if (!niche) return sendJson(res, 400, { error: 'Choose a niche or type a custom niche' });
      if (!location) return sendJson(res, 400, { error: 'Type a location, for example Los Angeles' });
      if (source === 'google' && !String(body.googleKey || '').trim()) {
        return sendJson(res, 400, { error: 'Google Places API Key is empty. Paste your Google Places API Key, or choose Free Source.' });
      }
      if (source === 'ai' && !(Array.isArray(body.apiKeys) && body.apiKeys.some(k => String(k || '').trim()))) {
        return sendJson(res, 400, { error: 'AI Search needs an API Key. Paste at least one key in AI Settings (10 slots), or choose Web Search (Free) / Free Source.' });
      }
      const job = newJob('find', 0);
      runFindJob(job, { niche, location, country, limit, source,
        durationMinutes: Math.max(0, Math.min(1440, Number(body.durationMinutes) || 0)),
        googleKey: String(body.googleKey || '').trim(),
        concurrency: [8, 12, 20].includes(Number(body.concurrency)) ? Number(body.concurrency) : 12,
        apiKeys: Array.isArray(body.apiKeys) ? body.apiKeys.slice(0, 10) : [] });
      return sendJson(res, 200, { jobId: job.id });
    }
    if (u.pathname === '/api/version') return sendJson(res, 200, { version: APP_VERSION });
    if (u.pathname === '/api/keys/save' && req.method === 'POST') {
      const body = await readBody(req);
      const keys = normalizeKeys(body.apiKeys);
      keys.forEach((k, i) => { if (k) clearCooldown(i + 1, k); }); // new/changed key: old cooldown gone
      return sendJson(res, 200, { ok: true, slots: keyStatuses(keys) });
    }
    if (u.pathname === '/api/job/stop' && req.method === 'POST') {
      const body = await readBody(req);
      const job = jobs.get(body.id);
      if (!job) return sendJson(res, 404, { error: 'Job not found' });
      job.stopRequested = true;
      return sendJson(res, 200, { ok: true });
    }
    if (u.pathname === '/api/job/active') {
      const job = jobs.get(latestJobId);
      if (!job) return sendJson(res, 200, { job: null });
      return sendJson(res, 200, { job: { ...job, elapsedSec: job.finished ? job.elapsedSec : Math.round((Date.now() - job.startedAt) / 100) / 10 } });
    }
    if (u.pathname === '/api/job/clear-log' && req.method === 'POST') {
      const body = await readBody(req);
      const job = jobs.get(body.id || latestJobId);
      if (job) job.log = [];
      return sendJson(res, 200, { ok: true });
    }
    if (u.pathname === '/api/job') {
      const job = jobs.get(u.searchParams.get('id'));
      if (!job) return sendJson(res, 404, { error: 'Job not found' });
      return sendJson(res, 200, { ...job, elapsedSec: job.finished ? job.elapsedSec : Math.round((Date.now() - job.startedAt) / 100) / 10 });
    }
    if (u.pathname === '/api/export-xlsx' && req.method === 'POST') {
      const body = await readBody(req);
      const rows = Array.isArray(body.rows) ? body.rows : loadData().history;
      res.writeHead(200, { 'Content-Type': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        'Content-Disposition': 'attachment; filename="website-research.xlsx"' });
      return res.end(buildXlsx(rows));
    }
    if (u.pathname === '/api/test-key' && req.method === 'POST') {
      const body = await readBody(req);
      const key = String(body.key || '').trim();
      if (!key) return sendJson(res, 400, { ok: false, message: 'No API Key in this slot. Paste a key first, then press Test.' });
      const slot = Math.min(10, Math.max(1, Number(body.slot) || 1)); // v1.9.2 all 10 slots
      const result = await testApiKey(key, slot);
      const arr = Array.from({length:10}, (_,i) => i === slot - 1 ? key : ''); // v1.9.2 all 10 slots
      return sendJson(res, 200, { ...result, slotStatus: keyStatuses(arr)[slot - 1] });
    }

    if (u.pathname === '/api/key-status' && req.method === 'POST') {
      const body = await readBody(req);
      return sendJson(res, 200, { slots: keyStatuses(body.apiKeys) });
    }
    if (u.pathname === '/api/check-update' && req.method === 'POST') {
      // Update hosting (v1.7): the GitHub repo is public (owner's
      // decision), so this PC can fetch version.json + the update ZIP
      // with no login/token. No key, data or license secret is ever
      // committed to that repo (.gitignore covers them all).
      let local = { version: APP_VERSION };
      try { local = JSON.parse(fs.readFileSync(path.join(HERE,'version.json'),'utf8')); } catch {}
      try {
        const r = await fetch(local.update_url + (local.update_url.includes('?') ? '&' : '?') + 't=' + Date.now(), { signal: AbortSignal.timeout(10000) }); // cache-buster: raw CDN can hold a stale 404
        if (!r.ok) throw new Error('HTTP ' + r.status);
        const remote = await r.json();
        const newer = String(remote.version||'') !== String(local.version||'') &&
          String(remote.version).localeCompare(String(local.version), undefined, {numeric:true}) > 0;
        return sendJson(res, 200, { ok:true, current: local.version, latest: remote.version,
          updateAvailable: newer, zipUrl: remote.zip_url || local.zip_url || '' });
      } catch(e) {
        return sendJson(res, 200, { ok:false, current: local.version,
          message: 'Could not check for updates: the update file could not be downloaded (' + String(e.message||e) + '). ' +
            'This is usually not your internet - the update hosting may not be published yet. ' +
            'You can still update manually: download the newest ZIP and extract it over this folder (keep data.json).' });
      }
    }
    if (u.pathname === '/api/apply-update' && req.method === 'POST') {
      const body = await readBody(req);
      const zipUrl = String(body.zipUrl || '');
      if (!/^https:\/\//.test(zipUrl)) return sendJson(res, 400, { error: 'No update download link.' });
      try {
        const r = await fetch(zipUrl + (zipUrl.includes('?') ? '&' : '?') + 't=' + Date.now(), { signal: AbortSignal.timeout(120000) }); // cache-buster, same stale-CDN reason as check
        if (!r.ok) throw new Error('Download failed HTTP ' + r.status);
        const buf = Buffer.from(await r.arrayBuffer());
        const stamp = new Date().toISOString().replace(/[:.]/g,'-');
        const backupDir = path.join(HERE, 'backup-' + stamp);
        fs.mkdirSync(backupDir, { recursive:true });
        for (const f of ['server.mjs','version.json','START.bat','README.txt'])
          if (fs.existsSync(path.join(HERE,f))) fs.copyFileSync(path.join(HERE,f), path.join(backupDir,f));
        if (fs.existsSync(path.join(HERE,'public'))) fs.cpSync(path.join(HERE,'public'), path.join(backupDir,'public'), {recursive:true});
        const zipPath = path.join(HERE, '.update.zip');
        fs.writeFileSync(zipPath, buf);
        const tmpDir = path.join(HERE, '.update-tmp');
        fs.rmSync(tmpDir, { recursive:true, force:true }); fs.mkdirSync(tmpDir);
        await new Promise((resolve, reject) => {
          const cmd = process.platform === 'win32' ? 'powershell' : 'unzip';
          const args = process.platform === 'win32'
            ? ['-NoProfile','-Command', `Expand-Archive -Force '${zipPath}' '${tmpDir}'`]
            : ['-o','-q', zipPath, '-d', tmpDir];
          execFile(cmd, args, e => e ? reject(e) : resolve());
        });
        // find extracted root (folder containing server.mjs)
        let src = tmpDir;
        if (!fs.existsSync(path.join(src,'server.mjs'))) {
          for (const d of fs.readdirSync(tmpDir)) if (fs.existsSync(path.join(tmpDir,d,'server.mjs'))) { src = path.join(tmpDir,d); break; }
        }
        const preserve = new Set(['data.json','.shared-api-keys.json','key-usage.json','ai-cache.json','model-pref.json','.update.zip','.update-tmp']);
        for (const entry of fs.readdirSync(src)) {
          if (preserve.has(entry) || entry.startsWith('backup-')) continue;
          fs.cpSync(path.join(src,entry), path.join(HERE,entry), {recursive:true, force:true});
        }
        fs.rmSync(tmpDir, { recursive:true, force:true }); fs.rmSync(zipPath, { force:true });
        return sendJson(res, 200, { ok:true, message:'Update installed. Close this software window and run START.bat again. Your business list and API Keys were kept. Backup saved in ' + path.basename(backupDir) });
      } catch(e) { return sendJson(res, 500, { error: 'Update failed: ' + String(e.message||e) + '. Your current version was not changed (backup kept if created).' }); }
    }
    if (u.pathname === '/api/temp-info') return sendJson(res, 200, tempInfo());
    if (u.pathname === '/api/clean-temp' && req.method === 'POST') {
      await readBody(req);
      return sendJson(res, 200, { ok: true, ...cleanTemp(true) });
    }
    if (u.pathname === '/api/history') return sendJson(res, 200, loadData());
    if (u.pathname === '/api/update' && req.method === 'POST') {
      const body = await readBody(req);
      const data = loadData();
      const item = data.history.find(h => h.at === body.at && h.url === body.url) || data.history.find(h => h.url === body.url);
      if (!item) return sendJson(res, 404, { error: 'Record not found' });
      const oldState = item.state, oldFull = item.stateFullName;
      for (const f of FIELDS) if (body.fields && f in body.fields) item[f] = String(body.fields[f] || '').trim();
      if (item.legalName && isGenericLegalName(item.legalName)) item.legalName = '';
      // State changed and full name was the old auto value (or empty): re-derive.
      if (!item.stateFullName || (item.state !== oldState && item.stateFullName === oldFull))
        item.stateFullName = stateFullNameFor(item.state, item.country);
      item.foundCount = FIELDS.filter(f => item[f]).length;
      item.missing = FIELDS.filter(f => !item[f]);
      item.editedAt = new Date().toISOString();
      saveData(data);
      return sendJson(res, 200, { ok: true, item });
    }
    if (u.pathname === '/api/history/clear' && req.method === 'POST') {
      saveData({ history: [] });
      return sendJson(res, 200, { ok: true });
    }
    res.writeHead(404); res.end('Not found');
  } catch (e) { sendJson(res, 500, { error: String(e.message || e) }); }
});

// v1.9: the local PDF option was removed at the owner's order. Delete
// the old pdf-editor folder left by earlier versions so the software
// stays light (the website PDF Editor is separate and untouched).
try { fs.rmSync(path.join(HERE, 'pdf-editor'), { recursive: true, force: true }); } catch {}
const startupClean = cleanTemp(false);
if (startupClean.freedBytes > 0)
  console.log(`Temp auto-clean: freed ${(startupClean.freedBytes / 1048576).toFixed(1)} MB of old temp files.`);
server.listen(PORT, '127.0.0.1', () => {
  console.log(`SB Website Research v1.9.4 is running: http://127.0.0.1:${PORT}`);
});
