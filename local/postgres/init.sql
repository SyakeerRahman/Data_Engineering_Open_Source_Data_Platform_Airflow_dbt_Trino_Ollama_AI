-- ============================================================
-- LOCAL SEED DATA
-- Auto-loaded on first PostgreSQL container startup
-- Simulates three source system schemas: CRM, Finance, Ops
-- All data is synthetic — no real PII
-- ============================================================

-- ── CRM Schema ───────────────────────────────────────────────
CREATE SCHEMA IF NOT EXISTS source_crm;

CREATE TABLE IF NOT EXISTS source_crm.customers (
    customer_id     VARCHAR(20) PRIMARY KEY,
    customer_name   VARCHAR(100) NOT NULL,
    customer_segment VARCHAR(20) NOT NULL,   -- SME | Enterprise | Consumer
    email           VARCHAR(100),
    phone           VARCHAR(20),
    state           VARCHAR(50),
    country         VARCHAR(10) DEFAULT 'MY',
    revenue_myr     NUMERIC(15,2),
    created_at      TIMESTAMP,
    updated_at      TIMESTAMP
);

CREATE TABLE IF NOT EXISTS source_crm.contacts (
    contact_id      VARCHAR(20) PRIMARY KEY,
    customer_id     VARCHAR(20) REFERENCES source_crm.customers(customer_id),
    contact_name    VARCHAR(100),
    role            VARCHAR(50),
    email           VARCHAR(100),
    is_primary      BOOLEAN DEFAULT FALSE,
    created_at      TIMESTAMP
);

INSERT INTO source_crm.customers VALUES
  ('CUST-001','Syarikat Maju Jaya Sdn Bhd','SME','accounts@majujaya.com.my','60123456789','Selangor','MY',125000.00,'2023-01-15 09:00:00','2024-06-01 10:00:00'),
  ('CUST-002','Primavera Holdings Bhd','Enterprise','finance@primavera.com.my','60378901234','Kuala Lumpur','MY',2450000.00,'2022-08-20 08:30:00','2024-05-15 14:00:00'),
  ('CUST-003','Ahmad bin Razali','Consumer','ahmad.razali@gmail.com','60112233445','Penang','MY',8500.00,'2023-11-01 11:00:00','2024-03-10 09:00:00'),
  ('CUST-004','Tech Solutions MY Sdn Bhd','SME','info@techsol.com.my','60356789012','Johor','MY',340000.00,'2023-03-22 10:00:00','2024-04-20 16:00:00'),
  ('CUST-005','Global Retail Group Bhd','Enterprise','procurement@globalretail.com.my','60389012345','Kuala Lumpur','MY',8900000.00,'2021-05-10 08:00:00','2024-06-10 11:00:00'),
  ('CUST-006','Siti Norbayah binti Hassan','Consumer','sitinorbayah@yahoo.com','60167890123','Kedah','MY',3200.00,'2024-01-05 12:00:00','2024-04-01 08:00:00'),
  ('CUST-007','Borneo Trading Co Sdn Bhd','SME','ops@borneotrading.com.my','60882345678','Sabah','MY',560000.00,'2022-12-01 09:00:00','2024-05-30 13:00:00'),
  ('CUST-008','Lim Brothers Hardware Sdn Bhd','SME','lim.brothers@gmail.com','60456789012','Perak','MY',180000.00,'2023-07-14 10:30:00','2024-06-05 09:30:00'),
  ('CUST-009','Northstar Capital Bhd','Enterprise','admin@northstarcap.com.my','60312345678','Kuala Lumpur','MY',5600000.00,'2020-09-01 08:00:00','2024-06-12 15:00:00'),
  ('CUST-010','Raj Kumar a/l Selvam','Consumer','rajkumar.selvam@outlook.com','60198765432','Negeri Sembilan','MY',12400.00,'2023-09-20 14:00:00','2024-02-28 10:00:00');

INSERT INTO source_crm.contacts VALUES
  ('CON-001','CUST-001','Azlan bin Mohd Noor','Finance Manager','azlan@majujaya.com.my',TRUE,'2023-01-15 09:00:00'),
  ('CON-002','CUST-001','Nurul Ain binti Yusof','Operations','nurulain@majujaya.com.my',FALSE,'2023-02-01 09:00:00'),
  ('CON-003','CUST-002','Dato Krishnan Pillai','CFO','krishnan@primavera.com.my',TRUE,'2022-08-20 08:30:00'),
  ('CON-004','CUST-002','Wong Li Mei','Accounts Payable','limei.wong@primavera.com.my',FALSE,'2022-09-01 09:00:00'),
  ('CON-005','CUST-004','Faridah binti Kassim','Director','faridah@techsol.com.my',TRUE,'2023-03-22 10:00:00'),
  ('CON-006','CUST-005','Tan Sri Liew Cheng Huat','CEO','ceo@globalretail.com.my',TRUE,'2021-05-10 08:00:00'),
  ('CON-007','CUST-007','James Ongkili','GM Operations','james@borneotrading.com.my',TRUE,'2022-12-01 09:00:00'),
  ('CON-008','CUST-009','Datin Rashidah Aziz','COO','rashidah@northstarcap.com.my',TRUE,'2020-09-01 08:00:00');

-- ── Finance Schema ────────────────────────────────────────────
CREATE SCHEMA IF NOT EXISTS source_finance;

CREATE TABLE IF NOT EXISTS source_finance.transactions (
    trx_id          VARCHAR(20) PRIMARY KEY,
    customer_id     VARCHAR(20),
    invoice_id      VARCHAR(20),
    trx_type        VARCHAR(20) NOT NULL,   -- payment | refund | adjustment
    amount_myr      NUMERIC(15,2) NOT NULL,
    currency        VARCHAR(3) DEFAULT 'MYR',
    payment_method  VARCHAR(30),
    status          VARCHAR(20),            -- completed | pending | failed
    trx_date        DATE NOT NULL,
    created_at      TIMESTAMP
);

CREATE TABLE IF NOT EXISTS source_finance.invoices (
    invoice_id      VARCHAR(20) PRIMARY KEY,
    customer_id     VARCHAR(20),
    invoice_number  VARCHAR(30) UNIQUE,
    amount_myr      NUMERIC(15,2) NOT NULL,
    tax_amount_myr  NUMERIC(15,2) DEFAULT 0,
    status          VARCHAR(20),            -- draft | sent | paid | overdue | cancelled
    issue_date      DATE,
    due_date        DATE,
    paid_date       DATE,
    created_at      TIMESTAMP
);

INSERT INTO source_finance.invoices VALUES
  ('INV-001','CUST-001','INV-2024-0001',5000.00,300.00,'paid','2024-01-10','2024-02-10','2024-02-05','2024-01-10 10:00:00'),
  ('INV-002','CUST-002','INV-2024-0002',120000.00,7200.00,'paid','2024-01-15','2024-02-15','2024-02-12','2024-01-15 09:00:00'),
  ('INV-003','CUST-003','INV-2024-0003',850.00,51.00,'paid','2024-02-01','2024-03-01','2024-02-28','2024-02-01 11:00:00'),
  ('INV-004','CUST-004','INV-2024-0004',22000.00,1320.00,'paid','2024-02-15','2024-03-15','2024-03-10','2024-02-15 10:00:00'),
  ('INV-005','CUST-005','INV-2024-0005',500000.00,30000.00,'paid','2024-03-01','2024-03-31','2024-03-28','2024-03-01 09:00:00'),
  ('INV-006','CUST-001','INV-2024-0006',7500.00,450.00,'sent','2024-04-01','2024-05-01',NULL,'2024-04-01 10:00:00'),
  ('INV-007','CUST-007','INV-2024-0007',35000.00,2100.00,'overdue','2024-03-15','2024-04-15',NULL,'2024-03-15 09:00:00'),
  ('INV-008','CUST-009','INV-2024-0008',280000.00,16800.00,'paid','2024-04-10','2024-05-10','2024-05-08','2024-04-10 08:00:00'),
  ('INV-009','CUST-002','INV-2024-0009',95000.00,5700.00,'sent','2024-05-01','2024-05-31',NULL,'2024-05-01 09:00:00'),
  ('INV-010','CUST-008','INV-2024-0010',12000.00,720.00,'paid','2024-05-10','2024-06-10','2024-06-02','2024-05-10 10:00:00');

INSERT INTO source_finance.transactions VALUES
  ('TRX-001','CUST-001','INV-001','payment',5300.00,'MYR','online_banking','completed','2024-02-05','2024-02-05 14:30:00'),
  ('TRX-002','CUST-002','INV-002','payment',127200.00,'MYR','bank_transfer','completed','2024-02-12','2024-02-12 10:00:00'),
  ('TRX-003','CUST-003','INV-003','payment',901.00,'MYR','credit_card','completed','2024-02-28','2024-02-28 16:00:00'),
  ('TRX-004','CUST-004','INV-004','payment',23320.00,'MYR','online_banking','completed','2024-03-10','2024-03-10 11:00:00'),
  ('TRX-005','CUST-005','INV-005','payment',530000.00,'MYR','bank_transfer','completed','2024-03-28','2024-03-28 09:30:00'),
  ('TRX-006','CUST-003',NULL,'refund',-200.00,'MYR','credit_card','completed','2024-03-05','2024-03-05 14:00:00'),
  ('TRX-007','CUST-009','INV-008','payment',296800.00,'MYR','bank_transfer','completed','2024-05-08','2024-05-08 10:00:00'),
  ('TRX-008','CUST-008','INV-010','payment',12720.00,'MYR','online_banking','completed','2024-06-02','2024-06-02 15:00:00'),
  ('TRX-009','CUST-007',NULL,'adjustment',-500.00,'MYR',NULL,'completed','2024-04-20','2024-04-20 09:00:00'),
  ('TRX-010','CUST-002',NULL,'payment',50000.00,'MYR','bank_transfer','pending','2024-06-10','2024-06-10 11:00:00');

-- ── Operations Schema ─────────────────────────────────────────
CREATE SCHEMA IF NOT EXISTS source_ops;

CREATE TABLE IF NOT EXISTS source_ops.products (
    product_id      VARCHAR(20) PRIMARY KEY,
    product_name    VARCHAR(100) NOT NULL,
    category        VARCHAR(50),
    sku             VARCHAR(30) UNIQUE,
    unit_price_myr  NUMERIC(10,2),
    is_active       BOOLEAN DEFAULT TRUE,
    created_at      TIMESTAMP
);

CREATE TABLE IF NOT EXISTS source_ops.orders (
    order_id        VARCHAR(20) PRIMARY KEY,
    customer_id     VARCHAR(20),
    product_id      VARCHAR(20) REFERENCES source_ops.products(product_id),
    quantity        INTEGER NOT NULL,
    unit_price_myr  NUMERIC(10,2) NOT NULL,
    total_myr       NUMERIC(15,2) NOT NULL,
    status          VARCHAR(20),            -- pending | confirmed | shipped | delivered | cancelled
    region          VARCHAR(50),
    order_date      DATE NOT NULL,
    delivered_date  DATE,
    created_at      TIMESTAMP
);

INSERT INTO source_ops.products VALUES
  ('PROD-001','Industrial Air Compressor 50L','Industrial Equipment','SKU-ACP-001',4500.00,TRUE,'2022-01-01 08:00:00'),
  ('PROD-002','Safety Helmet Class E','Safety Equipment','SKU-SHE-001',85.00,TRUE,'2022-01-01 08:00:00'),
  ('PROD-003','Network Switch 24-Port','IT Equipment','SKU-NSW-001',1200.00,TRUE,'2022-03-15 09:00:00'),
  ('PROD-004','Office Chair Ergonomic','Furniture','SKU-OCH-001',650.00,TRUE,'2022-06-01 10:00:00'),
  ('PROD-005','Warehouse Shelving Unit','Storage','SKU-WSU-001',380.00,TRUE,'2022-06-01 10:00:00'),
  ('PROD-006','Water Filtration System','Industrial Equipment','SKU-WFS-001',8200.00,TRUE,'2023-01-10 09:00:00'),
  ('PROD-007','LED Flood Light 200W','Electrical','SKU-LED-001',320.00,TRUE,'2023-03-01 10:00:00'),
  ('PROD-008','Barcode Scanner Wireless','IT Equipment','SKU-BCS-001',450.00,TRUE,'2023-05-01 09:00:00'),
  ('PROD-009','Forklift Battery 48V','Industrial Equipment','SKU-FLB-001',6800.00,FALSE,'2021-08-01 08:00:00'),
  ('PROD-010','Thermal Label Printer','IT Equipment','SKU-TLP-001',890.00,TRUE,'2023-07-01 10:00:00');

INSERT INTO source_ops.orders VALUES
  ('ORD-001','CUST-001','PROD-002',20,85.00,1700.00,'delivered','Selangor','2024-01-20','2024-01-25','2024-01-20 10:00:00'),
  ('ORD-002','CUST-004','PROD-003',5,1200.00,6000.00,'delivered','Johor','2024-02-01','2024-02-07','2024-02-01 09:00:00'),
  ('ORD-003','CUST-005','PROD-001',10,4500.00,45000.00,'delivered','Kuala Lumpur','2024-02-10','2024-02-20','2024-02-10 08:00:00'),
  ('ORD-004','CUST-007','PROD-005',30,380.00,11400.00,'delivered','Sabah','2024-02-20','2024-03-05','2024-02-20 10:00:00'),
  ('ORD-005','CUST-002','PROD-006',3,8200.00,24600.00,'delivered','Kuala Lumpur','2024-03-01','2024-03-15','2024-03-01 09:00:00'),
  ('ORD-006','CUST-008','PROD-007',15,320.00,4800.00,'delivered','Perak','2024-03-10','2024-03-18','2024-03-10 10:00:00'),
  ('ORD-007','CUST-001','PROD-008',3,450.00,1350.00,'shipped','Selangor','2024-04-05',NULL,'2024-04-05 11:00:00'),
  ('ORD-008','CUST-009','PROD-001',5,4500.00,22500.00,'confirmed','Kuala Lumpur','2024-05-15',NULL,'2024-05-15 09:00:00'),
  ('ORD-009','CUST-004','PROD-010',2,890.00,1780.00,'delivered','Johor','2024-05-20','2024-05-28','2024-05-20 10:00:00'),
  ('ORD-010','CUST-003','PROD-004',1,650.00,650.00,'pending','Penang','2024-06-10',NULL,'2024-06-10 14:00:00');

-- ── Indexes ────────────────────────────────────────────────────
CREATE INDEX IF NOT EXISTS idx_trx_customer ON source_finance.transactions(customer_id);
CREATE INDEX IF NOT EXISTS idx_trx_date ON source_finance.transactions(trx_date);
CREATE INDEX IF NOT EXISTS idx_inv_customer ON source_finance.invoices(customer_id);
CREATE INDEX IF NOT EXISTS idx_orders_customer ON source_ops.orders(customer_id);
CREATE INDEX IF NOT EXISTS idx_orders_date ON source_ops.orders(order_date);
CREATE INDEX IF NOT EXISTS idx_contacts_customer ON source_crm.contacts(customer_id);
