-- 008: a record's current card must be one of its own cards (independent review, third pass).
-- Before this, a record could point at a card version belonging to another matter's record and so escape
-- both the freeze and the approved hash.
alter table card_version add constraint card_version_id_record unique (id, record_id);
alter table record add constraint record_current_card_is_own
  foreign key (current_card_version, id) references card_version (id, record_id);
