-- 2026-12-28: team comments on invoices
create table if not exists comments (
  id varchar(36) primary key,
  invoice_id varchar(36) not null references invoices(id) on delete cascade,
  user_email varchar(255) not null,
  body text not null,
  created_at timestamptz default now()
);
create index if not exists ix_comments_invoice_id on comments (invoice_id);

-- the API connects as the table owner; keep the table closed to the anon/authenticated Supabase roles
alter table comments enable row level security;
