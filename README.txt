SB Website Research v1.9.4 - How to use
======================================

HOW IT WORKS / WHAT YOU NEED
----------------------------
- A Windows PC, internet connection and a browser.
- Node.js installed once (free, from https://nodejs.org - LTS version).
- API Keys are optional for basic use. They are needed for AI Search
  and for the optional AI gap-filling (see below).
- Double-click START.bat. A small local server starts on your own PC
  at http://127.0.0.1:8791 and the browser opens the software.
  "Local" means it runs inside your PC only - it is not a website
  other people can open.
- Your data stays in this folder on your PC (data.json). Nothing is
  uploaded anywhere, except: the websites being researched are opened,
  search sources are asked for business websites, and - only if you
  saved API Keys - page text is sent to the AI to fill gaps.
- Measured size (real test, 2026-12-26): the whole folder is under
  100 KB. RAM use was about 65 MB idle and about 195 MB peak while
  scanning 50 websites in parallel. On a PC with 48 GB RAM that is
  less than half of one percent - very light.
- To stop: close the black server window. The software ends and all
  RAM is released. Your saved list stays in data.json for next time.

FIND BUSINESSES - STEP BY STEP (one click does everything)
-----------------------------------------------------------
1. Choose a niche: Restaurant, Coffee Shop, Bakery, E-commerce Store,
   Gym / Fitness, Playground, Salon & Spa, Hotel, Clothing Store,
   Grocery Store, Pharmacy, Real Estate, Car Repair, Pet Store,
   Jewelry Store - or type your own custom niche.
2. Choose a Country: USA or Bangladesh.
   - USA: a city list appears (250+ cities with state, for example
     Los Angeles, CA). Type to search the list, click a city, or
     write your own city.
   - Bangladesh: all 64 districts appear in a dropdown (Dhaka,
     Cumilla, Chattogram, Sylhet and so on). Select a district, or
     type a custom location under it.
3. Choose how many businesses to find: 20 / 50 / 100 / 500 / 1000.
4. Choose the source. Each source card says what it needs:
   AI Search needs an API Key; Web Search (Free) and Free Source
   need nothing; Google Places needs a Google API Key + billing.
   a) AI Search (API Keys): uses your 10 API Keys from AI Settings
      below, rotating automatically when one hits its limit. The AI
      searches Google (official search grounding) and lists official
      business websites. Every website it returns is opened and
      verified by the software before research - invented or wrong
      addresses and directory/social sites are dropped. This uses
      your API quota. If API Keys are saved, this source is selected
      automatically.
   b) Web Search (Free): free web search through DuckDuckGo / Bing.
      No key, no cost. Directory and social sites (Yelp, TripAdvisor,
      Facebook, Instagram and similar) are removed automatically.
      Honest limit: result quality can vary by niche and location.
      Why not search Google directly? Searching by hand in a browser
      is fine, but software making hundreds of automatic searches on
      Google's search page gets captcha checks and IP blocks, so the
      software uses search engines that allow it, plus the AI Search
      above which reaches Google search the official way.
   c) Free Source (OpenStreetMap): map listings. No key, no cost.
      Honest limit: not every business is listed there, and only some
      listings have a website saved, so results can be fewer.
   d) Google Places API: Google Maps data through the official API.
      Paste your own key in the "Google Places API Key" box in the
      Find Businesses section. This key is separate from the 5 AI
      API Key slots. Google requires billing to be switched on for
      the key and charges for usage - the cost is Google's, not ours.
      Without a key, use one of the free sources or AI Search.
5. Press "Get Started" ONCE. That is all you press. Automatically:
   websites are collected -> each website is researched -> full
   details are saved to the Business List, incomplete ones are
   skipped with the reason. You never copy a list or press a second
   Research button.
6. Just wait. Big progress shows, for example:
   "Found 18 websites -> Researching 5/18 -> Saved 3, Skipped 2".
7. When the green summary appears, press "Go to Business List".
   Saved businesses are already there. Edit anything if needed.
8. Press "Excel Download" at the top to download the list
   (CSV and JSON are also there).

THE DETAIL CHECK (same for every source)
----------------------------------------
Whichever source collected a website, the software then opens the
website itself and checks the original details - there is no weaker
path for auto-collected websites:
- It reads the homepage, then the contact / about / privacy pages
  only if details are still missing.
- It extracts business name, legal name, email, phone, street
  address (or P.O. Box), city, state/district, ZIP/postal code
  and country. The country is saved in every record and appears
  as a Country column in Excel / CSV / JSON.
- USA gate (strict): business name, legal name, email, phone,
  street, city, state and ZIP must all be present.
- Bangladesh gate: business name, legal name, email, phone, street
  and district/city must be present. Bangladesh has no US-style
  state/ZIP, so those never block saving; a 4-digit postal code is
  kept when the website shows it. Honest limit: many Bangladesh
  business websites do not show an email or legal name, so fewer
  businesses pass the full-detail check there.
- If a detail is not on the website, it is never made up. The
  business is skipped and the reason is shown, for example
  "Incomplete - missing Email, Legal Name".
- A business is saved to your list only when the full detail set is
  present in the right format.
- A website/domain that is already in your list is never added twice.
- Optional AI gap-filling reads only the page text and fills only
  details that really appear there; values are checked against the
  page before they are accepted.

SPEED
-----
- Websites are scanned in parallel. Scan speed can be set in Find
  Businesses: Normal (8 at a time), Fast (12, recommended) or
  Turbo (20). One slow website does not hold up the others.
- Each website gets a short timeout (about 10 seconds for the
  homepage, 8 seconds for sub-pages); failures are skipped quickly
  with the reason shown.
- As soon as full details are found, no more pages of that website
  are read.
- AI is called only when details are missing, never for every site,
  and at most 3 AI calls run at the same time so key limits are not
  burned.
- Real benchmark (2026-12-26, this test machine): 50 real restaurant
  websites scanned in 33.4 seconds at Fast speed. At that rate 500
  websites would take roughly 5-6 minutes and 1000 roughly 11
  minutes - that part is an estimate, because real time depends on
  your internet speed and how fast each website answers. Very high
  parallel scanning can make some websites treat the software as a
  bot and block it, which is why Fast (12) is the balanced default.

BATCH RESEARCH (your own website list)
--------------------------------------
1. Paste websites in the big box, one per line, up to 1000 at a time.
   Duplicate domains are removed automatically.
2. Press "Research all & save". Real progress numbers and elapsed
   time are shown.
3. Batch results are saved even when incomplete, so you can see what
   was found and fix the rest with Edit. (Find Businesses is stricter:
   only full-detail businesses are saved.)

EDIT AND DOWNLOAD
-----------------
- Every field can be fixed with the Edit button and saved.
- Download CSV, Excel (.xlsx) or JSON - edited data is included.
- Search and status filter work on the whole list.

AI API KEYS (10 slots, in AI Settings)
-------------------------------------
- The same 10 slots power AI Search and AI gap-filling.
- When one key hits its limit, the next slot is used automatically,
  with a 10-minute cooldown for the limited key.
- Keys stay in this PC's browser only.
- Press the Test button beside a slot to check that key right away.
  It shows "Working" or the real reason: wrong key, limit finished
  (429), project restriction, model access, or network problem.
  If AI Search fails, the exact reason and what to do are shown on
  screen - also try Web Search (Free), which needs no key.

Please note:
- This software only collects public business details from websites.
  It does not open any account or Page and does not auto-fill forms.
- Use it for your own business or for clients who gave permission.

v1.4 FIX - "AI Search ... HTTP 404" ON BOTH KEYS
-------------------------------------------------
- Cause: Google retired the old gemini-2.5 models for new keys/projects
  ("no longer available to new users"), so the old hardcoded model name
  returned HTTP 404 even with a valid key. Your keys were not the problem.
- Fix: the software now tries a chain of current models automatically
  (for example gemini-3.6-flash, gemini-flash-latest,
  gemini-3.5-flash-lite), asks the API which models your key can see
  (ListModels), and remembers the model that worked for next time
  (model-pref.json - it contains only a model name, never a key).
- The Test button beside each API Key now shows which model answered,
  for example "Working - this API Key is valid (model: ...)", and error
  messages include Google's own error text so the reason is visible.
- If a future model is retired, the software switches by itself.


CHECK FOR UPDATE
----------------
- Press "Check for Update" in the left sidebar. If a new version
  is on GitHub, it asks, then downloads and installs it in one
  click. Your business list (data.json) and API Keys are kept.
  A backup of the old version is saved in a backup-... folder
  first, so you can go back if anything breaks.
- After updating, close the software window and run START.bat again.

TEMP AUTO-CLEAN (new in v1.6)
-----------------------------
- Searching/researching creates temp files. They are deleted
  automatically so the software folder never grows heavy on your PC:
  * Every start: leftover update files, tmp folders, old update
    backups (the newest 2 are kept) and oversized log files.
  * Log files are trimmed automatically above 1 MB.
- The left sidebar shows the current temp size and a "Clean Now"
  button if you want to clean immediately.
- NEVER deleted: your business list (data.json), your API Keys,
  and your saved Excel files.


API KEY STATUS, USAGE COUNT + QUOTA SAVING (new in v1.8)
--------------------------------------------------------
- Under every API Key slot you now see a live status:
  green dot = Working, yellow = Cooldown (with countdown),
  red = Limit finished (HTTP 429) or Error (with the reason),
  grey = Empty or Not tested yet.
- Under the status: today's count for that slot - requests,
  success, failed, limit. The count is kept after restart
  (key-usage.json; it stores only a fingerprint, never the key).
- Honest limit: Google does not tell how much quota is left for
  an API Key, so no remaining-quota number can be shown. The
  count is this software's own AI requests (AI Search, AI
  gap-fill, Test) and the colour is Google's last answer.
- During AI Search the progress shows which slot is being used.
  If a slot's limit finishes you see a red line and the next
  slot is tried automatically. If every slot is limited, it
  tells you when the earliest retry is possible.
- Quota saving: the same AI Search (same niche + location +
  country + count) is served from a 24-hour saved result with
  0 API calls - change any of those for a fresh search.
  Websites missing many required fields no longer spend a
  gap-fill call (they would be skipped anyway). The working
  model is remembered, so no model-lookup call is repeated.
  One call per slot runs at a time, so parallel workers cannot
  all hit a limited slot before its cooldown is recorded.
- The finished message shows "API calls used in this search".

WHAT IS NEW IN v1.9
-------------------
- LIVE LOG panel under the 3D timer: watch the work as it happens.
  Every line is real and timed - which area is being searched
  (city -> nearby -> state, always named), which website is being
  checked right now and from which source, saved businesses with
  their name, skipped websites with the reason (which field is
  missing, or the site could not be read), API Key slot changes
  and limit/cooldown, and automatic source fallback. Saved
  businesses still appear in the Business List immediately.
- The log keeps the last 200 lines, scrolls by itself (scroll up
  to read older lines - it will not pull you back), and has a
  Clear log button. Refreshing the page brings back the running
  search and its log. The log is kept in memory only, never in a
  file.
- QUOTA SAVING WITHOUT SLOWING DOWN: website checks stay parallel
  and fast. AI calls now run one at a time on one slot - the next
  slot is touched only when the current one really hits its
  limit, and the slot in use is marked "Now using this slot" on
  its bar. Several websites needing AI gap-fill share ONE AI
  call (batch fill, up to 10 websites) instead of one call each.
  A repeated AI Search for the same niche + area is served from
  the 24-hour saved result with 0 calls, and when that saved
  result is fully checked the search expands to the next area
  instead of repeating the same call. One AI Search call brings
  as many websites as possible.
- API Key slots increased from 5 to 10: your existing keys, status
  and bars stay as they are, 5 new empty slots are added, and
  rotation/cooldown/bars work on all 10.
- Edit Details has a new "State Full Name" row: OR becomes Oregon,
  CA becomes California, NY becomes New York - every US state is
  filled automatically, stays editable, and is included in the
  Excel, CSV and JSON exports.
- Generic words are never accepted as a Legal Name: "Our Company"
  and similar phrases are rejected, so Legal Name stays empty /
  Not found unless the site shows a real registered name.
- The local document-editor option was removed at the owner's
  order, so the software is lighter and Python is no longer
  needed - only Node.js. Updating to v1.9 deletes the old
  editor folder from this software folder automatically.


WHAT IS NEW IN v1.9.1
--------------------
- AI Search now works in small batches of 20 websites. A big target
  (for example 1000) is split into many small batches - if one batch
  fails, the next batch continues, the run does not stop.
- If the big search model is overloaded (HTTP 503), the same API Key
  automatically retries on the lite model. The key is not shown as
  Error when the lite model works.
- An overloaded model is remembered for 10 minutes and skipped on
  every slot, so API calls are not wasted repeating the same failure.
- The Live Log shows each batch: "Batch 1: asking AI Search for up
  to 20 websites..." with saved/target progress.


WHAT IS NEW IN v1.9.2
--------------------
- Root-cause fix: the lite model is now the FIRST choice for AI
  Search (it is the model that actually works on free keys). Before,
  a big-model limit stopped the slot before the lite model was ever
  tried, so even a target of 20 failed.
- Google Search grounding is only an optional first try. If its
  quota is finished, the same key continues on the lite model and
  the slot is NOT put on cooldown or shown as Error.
- If one model hits its limit (HTTP 429), the next model in the
  chain is tried automatically.
- AI Search batches are now 10 websites. One failed batch moves to
  the next area and keeps going - the run does not stop.
- Test button fixed for slots 6-10.
- If several slots hit the limit at the same time, the Live Log
  explains: keys created in the same Google project share one
  quota. Create keys in separate projects for separate quota.


WHAT IS NEW IN v1.9.3
--------------------
- Country filter fixed. Before, selecting USA could still bring
  Bangladeshi websites (Web Search asked DuckDuckGo with no region,
  and the selected country was stamped on every record without
  checking). Now:
  - Web Search asks DuckDuckGo/Bing for the selected country's
    region, and Google Places gets the region too.
  - A .bd website is skipped when USA is selected (and a .us
    website when Bangladesh is selected), for every source.
  - After research, the website's own address/phone must match the
    selected country (+880 / Bangladesh address, or US state + ZIP).
    A mismatch is skipped and the Live Log says "Wrong country"
    with the reason. It is never saved under the wrong country.

WHAT IS NEW IN v1.9.4
---------------------
- Much lower token use, same speed. Before, AI gap-filling sent up
  to 12,000 characters of page text per website (6,000 x 10 =
  60,000 characters in one batch call). Now only the lines that can
  contain the missing fields are sent (contact / address / email /
  phone / legal-name lines, duplicates removed, capped at 1,200-
  1,500 characters). Measured on a 16,159-character page: batch
  gap-fill prompt about 95% smaller, single gap-fill about 97%
  smaller, AI Search prompt about 50% smaller, AI Search reply
  about 64% smaller (website URLs only). Smaller prompts also
  answer faster - search was NOT slowed down.
- AI replies are capped to the size actually needed, so a long
  reply cannot waste tokens.
- Everything else is unchanged: Live Log, lite model first,
  batches of 10, country filter, 10 API Key slots, State Full
  Name, no source auto-switch.
