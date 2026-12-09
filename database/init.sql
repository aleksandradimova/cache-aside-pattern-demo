CREATE TABLE IF NOT EXISTS products (
    id INT PRIMARY KEY,
    name VARCHAR(100),
    category VARCHAR(100),
    price NUMERIC,
    stock INT
);

INSERT INTO products (id, name, category, price, stock)
VALUES
(1, 'Laptop', 'Electronics', 1000, 15),
(2, 'Phone', 'Electronics', 600, 25),
(3, 'Monitor', 'Electronics', 300, 10)
ON CONFLICT (id) DO NOTHING;
