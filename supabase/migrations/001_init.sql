-- InvoiceFlow schema for Supabase Postgres.
-- The FastAPI backend also creates these tables on start (SQLAlchemy create_all), so running this
-- file is optional; it is here so the schema is reviewable and can be applied with `supabase db push`.

create table if not exists users (
  id varchar(36) primary key,
  email varchar(255) unique not null,
  name varchar(255) default '',
  role varchar(32) default 'reviewer',
  password_hash varchar(255) not null,
  approval_limit double precision,
  is_active boolean default true,
  created_at timestamptz default now()
);

create table if not exists vendors (
  id varchar(36) primary key,
  name varchar(255) not null,
  normalized_name varchar(255) unique not null,
  aliases json default '[]',
  email varchar(255),
  tax_id varchar(64),
  default_category varchar(128),
  default_category_name varchar(255),
  category_stats json default '{}',
  extraction_hints text,
  qbo_vendor_id varchar(64),
  xero_contact_id varchar(64),
  invoice_count integer default 0,
  created_at timestamptz default now()
);

create table if not exists purchase_orders (
  id varchar(36) primary key,
  po_number varchar(64) unique not null,
  vendor_name varchar(255) not null,
  vendor_id varchar(36) references vendors(id),
  total double precision not null,
  currency varchar(3) default 'USD',
  status varchar(16) default 'open',
  description text,
  lines json default '[]',
  billed_amount double precision default 0,
  created_at timestamptz default now()
);

create table if not exists invoices (
  id varchar(36) primary key,
  status varchar(24) not null default 'NEW',
  source varchar(16) default 'upload',
  source_email varchar(255),
  source_subject varchar(500),
  file_name varchar(500) not null,
  file_path varchar(500) not null,
  file_mime varchar(100) not null,
  file_hash varchar(64) not null,
  page_count integer default 1,
  extraction_method varchar(16),
  document_type varchar(24),
  vendor_id varchar(36) references vendors(id),
  vendor_name varchar(255),
  vendor_address text,
  vendor_tax_id varchar(64),
  invoice_number varchar(128),
  invoice_number_normalized varchar(128),
  invoice_date date,
  due_date date,
  currency varchar(3),
  subtotal double precision,
  tax double precision,
  total double precision,
  po_number varchar(64),
  payment_terms varchar(128),
  category varchar(128),
  category_name varchar(255),
  category_source varchar(16),
  confidence json default '{}',
  raw_extraction json default '{}',
  validation json default '[]',
  notes text,
  error text,
  purchase_order_id varchar(36) references purchase_orders(id),
  required_approval_levels integer default 1,
  approved_by varchar(255),
  approved_at timestamptz,
  auto_approved boolean default false,
  external_provider varchar(16),
  external_id varchar(64),
  synced_at timestamptz,
  sync_attempts integer default 0,
  payment_status varchar(16) default 'unpaid',
  paid_at timestamptz,
  reminder_sent_at timestamptz,
  created_at timestamptz default now(),
  updated_at timestamptz default now()
);
create index if not exists ix_invoices_status on invoices(status);
create index if not exists ix_invoices_file_hash on invoices(file_hash);
create index if not exists ix_invoices_number on invoices(invoice_number_normalized);
create index if not exists ix_invoices_created on invoices(created_at);
create index if not exists ix_invoices_due on invoices(due_date) where payment_status = 'unpaid';

create table if not exists line_items (
  id varchar(36) primary key,
  invoice_id varchar(36) not null references invoices(id) on delete cascade,
  position integer default 0,
  description text default '',
  quantity double precision,
  unit_price double precision,
  amount double precision default 0,
  category varchar(128)
);
create index if not exists ix_line_items_invoice on line_items(invoice_id);

create table if not exists approval_rules (
  id varchar(36) primary key,
  name varchar(255) not null,
  level integer default 1,
  min_amount double precision default 0,
  approver_role varchar(32) default 'approver',
  is_active boolean default true
);

create table if not exists approvals (
  id varchar(36) primary key,
  invoice_id varchar(36) not null references invoices(id) on delete cascade,
  user_email varchar(255) not null,
  level integer not null,
  action varchar(16) not null,
  comment text,
  created_at timestamptz default now()
);

create table if not exists audit_log (
  id varchar(36) primary key,
  invoice_id varchar(36),
  actor varchar(255) default 'system',
  action varchar(64) not null,
  details json default '{}',
  created_at timestamptz default now()
);
create index if not exists ix_audit_invoice on audit_log(invoice_id);

create table if not exists integrations (
  id varchar(36) primary key,
  provider varchar(16) unique not null,
  tenant_id varchar(128) not null,
  tenant_name varchar(255),
  access_token text not null,
  refresh_token text not null,
  expires_at timestamptz not null,
  connected_at timestamptz default now()
);

create table if not exists app_settings (
  key varchar(64) primary key,
  value json
);

-- The backend connects with the service role / postgres user. Lock the tables against the
-- public anon key so nobody can read invoices through the auto-generated REST API.
alter table users enable row level security;
alter table vendors enable row level security;
alter table purchase_orders enable row level security;
alter table invoices enable row level security;
alter table line_items enable row level security;
alter table approval_rules enable row level security;
alter table approvals enable row level security;
alter table audit_log enable row level security;
alter table integrations enable row level security;
alter table app_settings enable row level security;

-- Private storage bucket for the original PDFs / photos.
insert into storage.buckets (id, name, public)
values ('invoices', 'invoices', false)
on conflict (id) do nothing;
