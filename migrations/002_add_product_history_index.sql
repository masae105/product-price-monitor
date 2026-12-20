CREATE INDEX IF NOT EXISTS idx_product_history_item_code_checked_at
    ON product_history (item_code, checked_at DESC);
