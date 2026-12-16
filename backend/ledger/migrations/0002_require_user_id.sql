-- Every write names its owner, so an insert that leaves out user_id now fails instead of
-- landing in the shared demo workspace.

ALTER TABLE documents ALTER COLUMN user_id DROP DEFAULT;
ALTER TABLE entries ALTER COLUMN user_id DROP DEFAULT;
ALTER TABLE subscriptions ALTER COLUMN user_id DROP DEFAULT;
ALTER TABLE category_budgets ALTER COLUMN user_id DROP DEFAULT;
