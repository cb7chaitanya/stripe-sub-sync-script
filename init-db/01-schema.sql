-- Create users table for Stripe sync
CREATE TABLE IF NOT EXISTS users (
    email TEXT PRIMARY KEY,
    sub_status TEXT DEFAULT 'inactive'
);
