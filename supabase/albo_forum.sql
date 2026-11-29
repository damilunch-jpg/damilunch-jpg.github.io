-- Zip giornaliero dell'albo nella discussione «Analisi atti albo pretorio»
-- dell'Area staff. Idempotente. Da eseguire nel SQL Editor di Supabase
-- DOPO supabase/forum.sql, supabase/forum_admin.sql e supabase/forum_macroaree.sql.
--
-- Non usa la service_role e non aggiunge secret. Il database, ogni mattina,
-- legge le Release pubbliche di GitHub e, se manca, aggiunge la risposta.
-- La discussione e il primo messaggio nascono alla prima esecuzione utile,
-- non in questo script.
--
-- Estensioni necessarie, disponibili sul progetto ma non ancora attive:
-- pg_net (chiamate HTTP) e pg_cron (orario). Se CREATE EXTENSION fallisce,
-- attivarle da Database → Extensions e rieseguire questo file.
--
-- Orario: 06:30 UTC, cioè dopo le 04:00 di Roma sia con l'ora solare sia
-- con l'ora legale (07:30 in inverno, 08:30 in estate).
--
-- Prova subito, dopo aver applicato il file (non crea dati finti: pubblica
-- le release reali albo-AAAA-MM-GG ancora online, le più vecchie prima):
--   select forum_private.albo_forum_controlla();
-- Attendere qualche secondo, poi:
--   select creato_il, esito, dettaglio
--   from forum_private.albo_forum_log
--   order by id desc
--   limit 5;
-- Il tag di prova albo-sezze-test-... viene ignorato.

create extension if not exists pg_net;
create extension if not exists pg_cron;

create table if not exists forum_private.albo_forum_richieste (
  id bigint primary key,
  creato_il timestamptz not null default now()
);

create table if not exists forum_private.albo_forum_pubblicati (
  tag text primary key,
  creato_il timestamptz not null default now()
);

create table if not exists forum_private.albo_forum_log (
  id bigint generated always as identity primary key,
  creato_il timestamptz not null default now(),
  esito text not null,
  dettaglio text not null default ''
);

revoke all on forum_private.albo_forum_richieste from public, anon, authenticated;
revoke all on forum_private.albo_forum_pubblicati from public, anon, authenticated;
revoke all on forum_private.albo_forum_log from public, anon, authenticated;
alter table forum_private.albo_forum_richieste enable row level security;
alter table forum_private.albo_forum_pubblicati enable row level security;
alter table forum_private.albo_forum_log enable row level security;

-- Chiede a GitHub l'elenco delle release. Il risultato arriva dopo, in
-- net._http_response, e lo legge il trigger qui sotto.
create or replace function forum_private.albo_forum_controlla()
returns bigint
language plpgsql
security definer
set search_path = net, public
as $$
declare
  richiesta bigint;
begin
  richiesta := net.http_get(
    'https://api.github.com/repos/damilunch-jpg/damilunch-jpg.github.io/releases?per_page=15',
    '{}'::jsonb,
    jsonb_build_object(
      'User-Agent', 'gt-lepini-ausoni-forum',
      'Accept', 'application/vnd.github+json'
    ),
    15000
  );
  insert into forum_private.albo_forum_richieste (id) values (richiesta);
  return richiesta;
end;
$$;

create or replace function forum_private.albo_forum_da_risposta()
returns trigger
language plpgsql
security definer
set search_path = public
as $$
declare
  payload jsonb;
  elemento jsonb;
  nuovi jsonb := '[]'::jsonb;
  tag text;
  corpo text;
  atti text;
  zip_url text;
  release_url text;
  admin_id uuid;
  sezione_id uuid;
  categoria_id uuid;
  discussione uuid;
  giorno date;
  mese int;
  inseriti int := 0;
  mesi text[] := array[
    'gennaio', 'febbraio', 'marzo', 'aprile', 'maggio', 'giugno',
    'luglio', 'agosto', 'settembre', 'ottobre', 'novembre', 'dicembre'
  ];
begin
  if not exists (
    select 1 from forum_private.albo_forum_richieste r where r.id = new.id
  ) then
    return new;
  end if;

  if coalesce(new.timed_out, false)
     or new.error_msg is not null
     or coalesce(new.status_code, 0) <> 200
     or new.content is null then
    insert into forum_private.albo_forum_log (esito, dettaglio)
    values (
      'errore',
      left(coalesce(new.error_msg, 'HTTP ' || coalesce(new.status_code::text, 'senza codice')), 500)
    );
    delete from forum_private.albo_forum_richieste where id = new.id;
    return new;
  end if;

  begin
    payload := new.content::jsonb;
  exception when others then
    insert into forum_private.albo_forum_log (esito, dettaglio)
    values ('errore', 'risposta non json');
    delete from forum_private.albo_forum_richieste where id = new.id;
    return new;
  end;

  if jsonb_typeof(payload) <> 'array' then
    insert into forum_private.albo_forum_log (esito, dettaglio)
    values ('errore', left(coalesce(payload->>'message', 'elenco release non valido'), 500));
    delete from forum_private.albo_forum_richieste where id = new.id;
    return new;
  end if;

  for elemento in
    select t.value
    from jsonb_array_elements(payload) as t(value)
    where coalesce(t.value->>'tag_name', '') ~ '^albo-[0-9]{4}-[0-9]{2}-[0-9]{2}$'
    order by t.value->>'tag_name'
  loop
    tag := elemento->>'tag_name';
    begin
      giorno := substring(tag from 6)::date;
    exception when others then
      continue;
    end;
    if giorno < (timezone('Europe/Rome', now()))::date - 30 then
      continue;
    end if;
    if exists (select 1 from forum_private.albo_forum_pubblicati p where p.tag = tag) then
      continue;
    end if;
    nuovi := nuovi || jsonb_build_array(elemento);
  end loop;

  if jsonb_array_length(nuovi) = 0 then
    insert into forum_private.albo_forum_log (esito, dettaglio)
    values ('niente', 'nessuno zip nuovo da pubblicare');
    delete from forum_private.albo_forum_richieste where id = new.id;
    return new;
  end if;

  select p.id into admin_id
  from public.profiles p
  where lower(p.email) = 'damilunch@gmail.com'
    and p.role = 'admin'
    and p.blocked = false
  limit 1;
  if admin_id is null then
    insert into forum_private.albo_forum_log (esito, dettaglio)
    values ('errore', 'profilo admin damilunch@gmail.com non trovato');
    delete from forum_private.albo_forum_richieste where id = new.id;
    return new;
  end if;

  select s.id into sezione_id
  from public.sections s
  where s.slug = 'staff' and s.visibilita = 'staff'
  limit 1;
  if sezione_id is null then
    insert into forum_private.albo_forum_log (esito, dettaglio)
    values ('errore', 'sezione Area staff non trovata');
    delete from forum_private.albo_forum_richieste where id = new.id;
    return new;
  end if;

  select c.id into categoria_id
  from public.categories c
  where c.section_id = sezione_id and c.slug = 'generale'
  order by c.ordine
  limit 1;
  if categoria_id is null then
    insert into forum_private.albo_forum_log (esito, dettaglio)
    values ('errore', 'macroarea Generale dell''Area staff non trovata');
    delete from forum_private.albo_forum_richieste where id = new.id;
    return new;
  end if;

  perform pg_advisory_xact_lock(hashtext('albo-forum-staff'));

  select t.id into discussione
  from public.threads t
  where t.section_id = sezione_id
    and t.titolo = 'Analisi atti albo pretorio'
  order by t.created_at
  limit 1;

  if discussione is null then
    insert into public.threads (section_id, category_id, author_id, titolo)
    values (sezione_id, categoria_id, admin_id, 'Analisi atti albo pretorio')
    returning id into discussione;

    insert into public.posts (thread_id, author_id, corpo)
    values (
      discussione,
      admin_id,
      'Questa discussione raccoglie lo zip degli atti nuovi pubblicati ogni giorno sugli albi pretori dei comuni del gruppo.'
      || E'\n\n'
      || 'Ogni messaggio indica la data, il numero di atti nuovi quando è noto, il link per scaricare lo zip e il link alla release. Gli zip restano disponibili circa 30 giorni.'
    );
  end if;

  for elemento in
    select t.value
    from jsonb_array_elements(nuovi) as t(value)
    order by t.value->>'tag_name'
  loop
    tag := elemento->>'tag_name';
    if exists (
      select 1 from public.posts p
      where p.thread_id = discussione
        and position(tag in p.corpo) > 0
    ) or exists (
      select 1 from forum_private.albo_forum_pubblicati g where g.tag = tag
    ) then
      insert into forum_private.albo_forum_pubblicati (tag) values (tag)
      on conflict do nothing;
      continue;
    end if;

    giorno := substring(tag from 6)::date;
    mese := extract(month from giorno)::int;
    atti := substring(coalesce(elemento->>'body', '') from 'Atti nuovi: ([0-9]+)');
    release_url := 'https://github.com/damilunch-jpg/damilunch-jpg.github.io/releases/tag/' || tag;
    zip_url := 'https://github.com/damilunch-jpg/damilunch-jpg.github.io/releases/download/' || tag || '/' || tag || '.zip';

    corpo := 'Atti del ' || extract(day from giorno)::int || ' ' || mesi[mese] || ' ' || extract(year from giorno)::int || '.'
      || E'\n';
    if atti is null or atti = '' then
      corpo := corpo || 'Atti nuovi: non indicato nella release.';
    else
      corpo := corpo || 'Atti nuovi: ' || atti || '.';
    end if;
    corpo := corpo || E'\n\n' || 'Zip: ' || zip_url || E'\n' || 'Release: ' || release_url
      || E'\n\n' || 'Riferimento: ' || tag;

    insert into public.posts (thread_id, author_id, corpo)
    values (discussione, admin_id, corpo);
    insert into forum_private.albo_forum_pubblicati (tag) values (tag)
    on conflict do nothing;
    inseriti := inseriti + 1;
  end loop;

  insert into forum_private.albo_forum_log (esito, dettaglio)
  values ('ok', 'messaggi aggiunti: ' || inseriti::text);
  delete from forum_private.albo_forum_richieste where id = new.id;
  return new;
exception when others then
  insert into forum_private.albo_forum_log (esito, dettaglio)
  values ('errore', left(sqlerrm, 500));
  delete from forum_private.albo_forum_richieste where id = new.id;
  return new;
end;
$$;

revoke all on function forum_private.albo_forum_controlla() from public, anon, authenticated;
revoke all on function forum_private.albo_forum_da_risposta() from public, anon, authenticated;

drop trigger if exists albo_forum_da_risposta on net._http_response;
create trigger albo_forum_da_risposta
  after insert on net._http_response
  for each row
  execute function forum_private.albo_forum_da_risposta();

do $$
declare
  lavoro record;
begin
  for lavoro in
    select jobid from cron.job where jobname = 'albo-forum-mattina'
  loop
    perform cron.unschedule(lavoro.jobid);
  end loop;
end $$;

select cron.schedule(
  'albo-forum-mattina',
  '30 6 * * *',
  $$select forum_private.albo_forum_controlla();$$
);
