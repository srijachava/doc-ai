-- Transaction-only fixtures; no accounts, records, or objects survive this check.
begin;
insert into auth.users(id,email) values
('11111111-1111-4111-8111-111111111111','docai-rls-a@example.invalid'),
('22222222-2222-4222-8222-222222222222','docai-rls-b@example.invalid');
insert into public.docai_documents(user_id,id,source,strategy,normalized,chunks,object_path,embedding_model) values
('11111111-1111-4111-8111-111111111111',repeat('a',64),'a.txt','fixed','[]','[]','11111111-1111-4111-8111-111111111111/'||repeat('a',64)||'/original','nomic-embed-text'),
('22222222-2222-4222-8222-222222222222',repeat('b',64),'b.txt','fixed','[]','[]','22222222-2222-4222-8222-222222222222/'||repeat('b',64)||'/original','nomic-embed-text');
insert into storage.objects(bucket_id,name) values
('docai-originals','11111111-1111-4111-8111-111111111111/test/original'),
('docai-originals','22222222-2222-4222-8222-222222222222/test/original');
do $$ begin
 if has_table_privilege('anon','public.docai_documents','select') or has_table_privilege('authenticated','public.docai_documents','truncate') then raise exception 'Unexpected table grants'; end if;
 if not (select relrowsecurity from pg_class where oid='public.docai_documents'::regclass) then raise exception 'RLS disabled'; end if;
 if (select public from storage.buckets where id='docai-originals') then raise exception 'Public bucket'; end if;
end $$;
set local role authenticated;
select set_config('request.jwt.claims','{"sub":"11111111-1111-4111-8111-111111111111","role":"authenticated"}',true);
do $$ declare affected integer; begin
 if (select count(*) from public.docai_documents) <> 1 then raise exception 'Document read isolation failed'; end if;
 if (select source from public.docai_documents) <> 'a.txt' then raise exception 'Wrong owner visible'; end if;
 if (select count(*) from storage.objects where bucket_id='docai-originals') <> 1 then raise exception 'Object read isolation failed'; end if;
 update public.docai_documents set source='updated.txt' where id=repeat('a',64);
 get diagnostics affected = row_count;
 if affected <> 1 then raise exception 'Own update failed'; end if;
 update public.docai_documents set source='stolen.txt' where id=repeat('b',64);
 get diagnostics affected = row_count;
 if affected <> 0 then raise exception 'Cross-owner update allowed'; end if;
 begin
   update public.docai_documents set user_id='22222222-2222-4222-8222-222222222222',object_path='22222222-2222-4222-8222-222222222222/'||repeat('a',64)||'/original' where id=repeat('a',64);
   raise exception 'Ownership transfer allowed';
 exception when insufficient_privilege then null; end;
 begin
   insert into public.docai_documents(user_id,id,source,strategy,normalized,chunks,object_path,embedding_model)
   values ('22222222-2222-4222-8222-222222222222',repeat('c',64),'bad.txt','fixed','[]','[]','22222222-2222-4222-8222-222222222222/'||repeat('c',64)||'/original','nomic-embed-text');
   raise exception 'Cross-owner insert allowed';
 exception when insufficient_privilege then null; end;
 begin
   insert into storage.objects(bucket_id,name) values ('docai-originals','22222222-2222-4222-8222-222222222222/stolen/original');
   raise exception 'Cross-owner object insert allowed';
 exception when insufficient_privilege then null; end;
 begin
   update storage.objects set name='22222222-2222-4222-8222-222222222222/moved/original' where name='11111111-1111-4111-8111-111111111111/test/original';
   raise exception 'Cross-owner object move allowed';
 exception when insufficient_privilege then null; end;
 delete from public.docai_documents where id=repeat('b',64);
 get diagnostics affected = row_count;
 if affected <> 0 then raise exception 'Cross-owner delete allowed'; end if;
 delete from public.docai_documents where id=repeat('a',64);
 get diagnostics affected = row_count;
 if affected <> 1 then raise exception 'Own delete failed'; end if;
end $$;
rollback;
select 'DOC.ai document and private storage isolation checks passed; fixtures rolled back' as result;
