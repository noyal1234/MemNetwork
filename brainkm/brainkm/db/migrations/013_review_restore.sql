-- Trace review restorations and materialize the reopened validity interval.
CREATE TRIGGER audit_restore_review_item
AFTER INSERT ON audit_log
WHEN NEW.event_type = 'review_restored' AND NEW.node_id IS NOT NULL
BEGIN
  UPDATE nodes
  SET valid_until = NULL, updated_at = NEW.ts
  WHERE id = NEW.node_id
    AND valid_until = json_extract(NEW.payload, '$.archived_at');
END;
