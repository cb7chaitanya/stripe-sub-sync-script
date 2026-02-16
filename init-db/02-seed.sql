-- Seed example users (replace with real Stripe customer emails)
INSERT INTO users (email, sub_status) VALUES
    ('customer1@example.com', 'inactive'),
    ('customer2@example.com', 'inactive')
ON CONFLICT (email) DO NOTHING;
