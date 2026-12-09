CREATE TABLE products (
    id INT PRIMARY KEY,
    name VARCHAR(100),
    price NUMERIC
);

INSERT INTO products (id, name, price)
VALUES
(1, 'Laptop', 1000),
(2, 'Phone', 600),
(3, 'Monitor', 300);