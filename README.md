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

## Where this repo is: Phase 0 (tests and schema, no app)
Gate A (Josh, 2026-12-13): nothing past Phase 0 is written until IP counsel says the portal may be built now.

| Area | File | State |
| --- | --- | --- |
| Schema, roles, publish gate, append-only hash-chained log | schema/, tests/test_schema.py | passes (15 incl. hygiene) |
| Repo hygiene: no employer name, no keys | tests/test_hygiene.py | passes |
| Cross-stack credentials refused | tests/test_cross_stack.py | fails until Phase 1 |
| Read-side canary, revoke, logging, kill switch | tests/test_portal_canary.py | fails until Phase 1 |
| Custody of downloads and page images | tests/test_custody.py | fails until Phase 1 |
| Conflict deny list (public records only, provenance per entry) | tests/test_conflict_list.py | fails until Phase 1 |
| Card checks 1 to 4 from the card spec | tests/test_card_checks.py | fails until Phase 1 |

## Run
```
# throwaway Postgres only, never a firm's stack
RR_TEST_ADMIN_URL=postgresql://admin@localhost:55432/postgres python3 -m pytest
```
Stack tests read RR_STACKS (see stacks.example.json). Canary users sign in with a real authenticator
code from Secret Manager; there is no test bypass, and none may be added.

## Rules
- The employer's name never appears here (test_hygiene enforces it). The conflict deny list is built only
  from public records, each entry with its source link, retrieval date and sha256.
- No key files or secrets in the repo. Cloud Run and CI use attached identities.
- Test databases are seeded with canary data only, never copied from a firm's stack.

## Known limits (Phase 0)
- The access-log chain can fork under truly concurrent inserts; the nightly copy re-verifies the chain and flags forks.
