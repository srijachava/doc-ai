create table public.docai_documents (
  user_id uuid not null references auth.users(id) on delete cascade,
  id text not null check (id ~ '^[a-f0-9]{64}$'),
  source text not null check (char_length(source) between 1 and 512),
  strategy text not null check (strategy in ('fixed','recursive','semantic')),
  normalized jsonb not null check (jsonb_typeof(normalized) = 'array'),
  chunks jsonb not null check (jsonb_typeof(chunks) = 'array' and jsonb_array_length(chunks) <= 5000),
  duplicates integer not null default 0 check (duplicates >= 0),
  object_path text not null,
  embedding_model text not null,
  created timestamptz not null default now(),
  primary key (user_id, id),
  constraint own_object_path check (object_path = user_id::text || '/' || id || '/original')
);
create index docai_documents_user_created_idx on public.docai_documents(user_id, created);
alter table public.docai_documents enable row level security;
revoke all on table public.docai_documents from anon, authenticated;
grant select, insert, update, delete on table public.docai_documents to authenticated;
create policy docai_read_own on public.docai_documents for select to authenticated
using ((select auth.uid()) = user_id);
create policy docai_insert_own on public.docai_documents for insert to authenticated
with check ((select auth.uid()) = user_id);
create policy docai_update_own on public.docai_documents for update to authenticated
using ((select auth.uid()) = user_id) with check ((select auth.uid()) = user_id);
create policy docai_delete_own on public.docai_documents for delete to authenticated
using ((select auth.uid()) = user_id);
insert into storage.buckets(id, name, public, file_size_limit, allowed_mime_types)
values ('docai-originals','docai-originals',false,20971520,array['application/octet-stream']);
create policy docai_storage_read_own on storage.objects for select to authenticated
using (bucket_id = 'docai-originals' and (storage.foldername(name))[1] = (select auth.uid())::text);
create policy docai_storage_insert_own on storage.objects for insert to authenticated
with check (bucket_id = 'docai-originals' and (storage.foldername(name))[1] = (select auth.uid())::text);
create policy docai_storage_update_own on storage.objects for update to authenticated
using (bucket_id = 'docai-originals' and (storage.foldername(name))[1] = (select auth.uid())::text)
with check (bucket_id = 'docai-originals' and (storage.foldername(name))[1] = (select auth.uid())::text);
create policy docai_storage_delete_own on storage.objects for delete to authenticated
using (bucket_id = 'docai-originals' and (storage.foldername(name))[1] = (select auth.uid())::text);
