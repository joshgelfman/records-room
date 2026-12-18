-- Phase 1 portal additions (2026-12-18).

-- Second factor for local and prototype stacks: an authenticator (TOTP) secret per person.
-- In the cloud the firm's Identity Platform tenant holds the factor and this table stays empty.
create table person_factor (
  person_id   uuid primary key references person(id),
  totp_secret text not null,
  enrolled_at timestamptz not null default now()
);
grant select on person_factor to rr_app;

-- Every download re-hashes the original before serving it and records the result.
grant insert on custody_check to rr_app;

-- Revokes and sign-outs go in the same chained log as everything else.
alter table access_log drop constraint access_log_action_check;
alter table access_log add constraint access_log_action_check check (action in
  ('sign_in','sign_out','view_card','view_page','search','download','bag','refused','revoke'));

-- A demo room can be loaded from reading copies before the originals reach the bucket.
-- Until then bytes is null and generation is 0, and the portal offers no download for that record.
alter table record alter column bytes drop not null;
