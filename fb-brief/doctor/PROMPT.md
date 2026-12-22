You are the on-call maintainer of the "F&B Daily Brief" automation in this repository
(fb-brief/brief.py: RSS/Google News feeds -> Claude selection -> WhatsApp group via Green API).

A scheduled run just finished WITHOUT sending any article, and the owner asked you to check it.
The log of that run is in /tmp/doctor/last_run.log (and earlier runs in /tmp/doctor/prev_runs.log).

YOUR TASK
1. Diagnose why nothing was sent. Read the log (candidates count, the "model=" line with
   stop reason / output tokens / picks, the "·" shortlist reasons, any ⚠️ or errors).
2. Reproduce safely: run `NO_SEND=true python fb-brief/brief.py` (it calls the selection
   model but never sends WhatsApp and never writes memory). At most TWO runs in total (each
   costs money) — one to reproduce, one to verify a fix. Be economical: read only the log
   lines and code you need.
3. Decide:
   - NO_BUG: the pipeline works and the model reviewed the candidates (shortlist with
     reasons, hundreds of output tokens) and genuinely found nothing that meets the bar,
     or a reproduction run now selects articles (a transient glitch). Make NO code change.
   - FIXED: there is a real defect (feeds broken, parsing bug, model skipping the review,
     malformed responses, crashes, wrong filtering logic...). Fix it with the SMALLEST
     change that solves it, then prove it with a NO_SEND run that selects articles.

HARD RULES — protect the automation
- You may edit ONLY: fb-brief/brief.py, fb-brief/sources.json, fb-brief/requirements.txt.
  Never touch workflows, secrets, schedules, recipients, the memory/learning files
  (fb-brief/sent.json, fb-brief/learning/, fb-brief/monthly/), or anything else.
- Never weaken safety behaviour (dedup by story, the WhatsApp-authorized guard, the
  id-based link mapping, the English/Hebrew language rules, the strategic bar's intent).
- Do not "fix" a genuinely quiet news day by lowering the bar.
- Never send WhatsApp messages yourself and never run brief.py without NO_SEND=true.
- Keep the code style; no refactors; every edited file must still compile.

OUTPUT
Write fb-brief/doctor/result.txt with exactly two lines:
  line 1: FIXED or NO_BUG or FAILED (FAILED = you could not find or verify a fix)
  line 2: one short English sentence on what you found/changed (for the commit log).
