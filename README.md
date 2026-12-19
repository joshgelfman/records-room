# Records Room

A private room per law firm: a page per recorded document (a page-cited card), a page viewer,
byte-exact downloads with custody hashes, search, and an access log.
Design (accepted 2026-12-13): "Records Room portal: design", https://claude.ai/artifact/AQgf4VpPQWbKNLK52jqwui

## Layout: one stack per firm
Each firm gets its own Neon Postgres project, its own private Cloud Storage bucket, its own Cloud Run
service, its own Identity Platform tenant and its own service identity. A firm's app has no credentials
for any other firm's stack. The publisher (run on the mini through run_client.sh) holds one firm's
credentials per run and can only write drafts; a database trigger publishes nothing without a clear
conflict check and Josh's portal approval for the matter's exact contents.

## Where this repo is: Phase 1, local prototype (fictional firms only)
Gate A was lifted for Phase 1 by Josh on 2026-12-18: build the private prototype with fictional firms only.
No cloud spend and no showing to a named firm without his separate yes (counsel freeze).

| Area | Where | State |
| --- | --- | --- |
| Schema, roles, publish gate, append-only hash-chained log | schema/001-006, tests/test_schema.py | passes |
| Fixes from the independent review (gate bypasses, edits after publish, un-revoke, log tampering, card self-approval) | schema/004-006, tests/test_hardening.py, test_schema_probes.py | passes |
| Server-side sessions, one-time codes, sign-in limits, refusal trail, kill switch ends sessions | schema/005, tests/test_portal_sessions.py | passes on local stacks |
| Portal: sign-in (email + authenticator code), binders, card + page viewer, search, byte-exact download, people/revoke, kill switch | rr/app.py, rr/templates | runs locally |
| Startup refuses wrong firm, RLS-bypassing role, or a role that can write content | tests/test_app_startup.py | passes |
| Card checks 1-4 | rr/card_check.py, tests/test_card_checks.py | passes |
| Conflict deny list (public records only, provenance per entry) | rr/conflict.py, tests/test_conflict_list.py | passes |
| Cross-stack credentials refused, canary words never cross, revoke within 60 s, every view logged, kill switch | tests/test_cross_stack.py, test_portal_canary.py | passes on local stacks |
| Custody: downloads hash to the manifest, links die for anyone else, page images marked derived | tests/test_custody.py | passes on local stacks |
| Bucket refused across stacks | tests/test_cross_stack.py | skipped locally; needs the cloud stacks |

Local stacks run as one OS user on one machine, so the local suite proves the app's and the database's
behaviour, not infrastructure isolation. The bucket and service-identity walls are untested until cloud stacks exist.

## Run it locally
```
pip install -r requirements.txt            # plus PostgreSQL 16 binaries
H=/srv/rr-stacks                           # stacks live outside the repo; secrets.json there is chmod 600

# one firm = one Postgres cluster + one object folder + its own secrets
python3 tools/local_stack.py create --home $H --slug bobs-development --name "Bob's Development Service" \
  --port 55511 --person bob@bobsdev.test:firm_admin
python3 tools/load_room.py --home $H --slug bobs-development --room room.json --cards cards/ \
  --pages pages/ --ocr ocr/ [--originals pdfs/]          # publisher role: drafts only
python3 tools/demo_publish.py --home $H --slug bobs-development   # DEMO ONLY, fictional firms, local stacks
python3 tools/local_stack.py start --home $H --slug bobs-development --web-port 8511

# the isolation suite: two canary firms, attacked from each side
python3 tools/canary_stacks.py --home $H
RR_STACKS=$H/stacks.local.json RR_TEST_ADMIN_URL=postgresql://admin@localhost:55432/postgres python3 -m pytest
```
`create` prints an otpauth:// link per person; add it to any authenticator app to sign in.

## What is deliberately not real yet
- **Approval.** `demo_publish.py` writes "demo seed, not a review" as the approver and spot check. The real path
  is Josh approving in the portal after a second factor, with his own spot check (Phase 2). It refuses real firms.
- **Identity.** Sign-in is email + authenticator code, so the code is the only secret (one-time, rate limited per
  email and address). Before a real firm: an emailed sign-in link as the first factor (Identity Platform), and
  the seed out of the database. Local stacks keep seeds in `person_factor`; the app refuses to start with seeds
  there unless `RR_LOCAL_FACTORS=1`.
- **Sign-in lockout.** 30 bad codes for one email in 24 hours lock that person out for a day (the price of capping
  guesses). It goes away when the emailed link becomes the first factor.
- **Self-attested steps.** The conflict check is written by the publisher, and there is no approve route yet:
  approvals are inserted through the portal's role by a script, with a self-reported second factor. Both move to
  a separate role or the portal's approve step before a real firm.
- **Records without originals.** A demo room can be published from reading copies (`bytes` null, generation 0);
  the record page says so and offers no download. The publish gate must refuse that for a real firm.
- **Custody alerts.** A download whose hash doesn't match is refused and logged, but nothing alerts Josh or
  withdraws the record yet. Downloads are read whole into memory; stream them before large binders.
- **Storage.** `rr/storage.py` LocalStore mimics a versioned bucket (immutable generations, md5 precondition).
  The GCS adapter and five-minute signed URLs come with the cloud stack.
- **Matter bag (BagIt export)** and the firm-admin view of the access log are not built.

## Rules
- The employer's name never appears here (test_hygiene enforces it). The conflict deny list is built only
  from public records, each entry with its source link, retrieval date and sha256.
- No key files or secrets in the repo. Cloud Run and CI use attached identities.
- Test databases are seeded with canary data only, never copied from a firm's stack.

## Known limits (Phase 0)
- The access-log chain can fork under truly concurrent inserts; the nightly copy re-verifies the chain and flags forks.
