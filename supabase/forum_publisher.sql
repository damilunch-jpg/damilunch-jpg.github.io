-- Ruolo publisher: nel forum ha gli stessi poteri dello staff;
-- sul sito può pubblicare articoli solo nel comune assegnato.
-- Idempotente. Non contiene indirizzi email. Non usa la service_role.

alter table public.profiles drop constraint if exists profiles_role_check;
alter table public.profiles
  add constraint profiles_role_check
  check (role in ('registrato', 'iscritto', 'staff', 'publisher', 'admin'));

alter table public.profiles add column if not exists comune text;

alter table public.profiles drop constraint if exists profiles_comune_check;
alter table public.profiles
  add constraint profiles_comune_check
  check (
    (
      role = 'publisher'
      and comune in (
        'sezze', 'fondi', 'cisterna-di-latina', 'priverno', 'monte-san-biagio',
        'roccasecca-dei-volsci', 'cori', 'bassiano', 'norma', 'lenola',
        'sermoneta', 'terracina', 'rocca-massima', 'roccagorga', 'ceccano', 'sonnino'
      )
    )
    or (role <> 'publisher' and comune is null)
  );

create or replace function public.forum_e_staff()
returns boolean
language sql
stable
security definer
set search_path = public
as $$
  select exists (
    select 1 from public.profiles
    where id = auth.uid()
      and role in ('staff', 'publisher', 'admin')
      and blocked = false
  );
$$;

create or replace function public.forum_etichetta(utente uuid)
returns text
language sql
stable
security definer
set search_path = public
as $$
  select case role
    when 'admin' then 'Admin'
    when 'staff' then 'Staff'
    when 'publisher' then 'Publisher'
    when 'iscritto' then 'Iscritto'
    else 'Registrato'
  end
  from public.profiles
  where id = utente;
$$;

create or replace function public.forum_puo_leggere(visibilita text)
returns boolean
language sql
stable
security definer
set search_path = public
as $$
  select case
    when auth.uid() is null then false
    when public.forum_bloccato() then false
    when public.forum_ruolo() = 'admin' then true
    when visibilita = 'aperta' then public.forum_ruolo() in ('registrato', 'iscritto', 'staff', 'publisher')
    when visibilita = 'iscritti' then public.forum_ruolo() in ('iscritto', 'staff', 'publisher')
    when visibilita = 'staff' then public.forum_ruolo() in ('staff', 'publisher')
    else false
  end;
$$;

revoke all on function public.forum_e_staff() from public, anon;
revoke all on function public.forum_etichetta(uuid) from public, anon;
revoke all on function public.forum_puo_leggere(text) from public, anon;
grant execute on function public.forum_e_staff() to authenticated;
grant execute on function public.forum_etichetta(uuid) to authenticated;
grant execute on function public.forum_puo_leggere(text) to authenticated;

create or replace function forum_private.forum_proteggi_profilo()
returns trigger
language plpgsql
security definer
set search_path = public
as $$
begin
  if new.id is distinct from old.id then
    raise exception 'id non modificabile';
  end if;

  if new.role = 'admin' and old.role is distinct from 'admin' then
    raise exception 'non si può nominare un admin da qui';
  end if;

  if new.role not in ('registrato', 'iscritto', 'staff', 'publisher', 'admin') then
    raise exception 'ruolo non valido';
  end if;

  if new.role = 'publisher' and new.comune is null then
    raise exception 'un publisher deve avere un comune';
  end if;

  if new.role <> 'publisher' and new.comune is not null then
    raise exception 'il comune si assegna solo a un publisher';
  end if;

  if old.role = 'admin' then
    if auth.uid() is distinct from old.id then
      raise exception 'solo l''admin può modificare il proprio profilo';
    end if;
    return new;
  end if;

  if public.forum_e_admin() then
    return new;
  end if;

  if public.forum_ruolo() in ('staff', 'publisher') then
    if old.role not in ('registrato', 'iscritto') or new.role not in ('registrato', 'iscritto') then
      raise exception 'lo staff non può nominare o togliere lo staff o un publisher, né agire su staff, publisher o admin';
    end if;
    if new.comune is not null then
      raise exception 'solo l''admin assegna il comune';
    end if;
    return new;
  end if;

  if new.role is distinct from old.role or new.blocked is distinct from old.blocked or new.comune is distinct from old.comune then
    raise exception 'solo l''admin può cambiare ruolo, blocco o comune';
  end if;

  return new;
end;
$$;

revoke all on function forum_private.forum_proteggi_profilo() from public, anon, authenticated;

drop policy if exists profiles_staff_aggiorna on public.profiles;
create policy profiles_staff_aggiorna on public.profiles
  for update to authenticated
  using (
    (public.forum_e_admin() and (id = auth.uid() or role <> 'admin'))
    or (
      public.forum_ruolo() in ('staff', 'publisher')
      and not public.forum_e_admin()
      and role in ('registrato', 'iscritto')
    )
  )
  with check (
    (
      public.forum_e_admin()
      and (
        (id = auth.uid() and role in ('registrato', 'iscritto', 'staff', 'publisher', 'admin'))
        or (id <> auth.uid() and role in ('registrato', 'iscritto', 'staff', 'publisher'))
      )
    )
    or (
      public.forum_ruolo() in ('staff', 'publisher')
      and not public.forum_e_admin()
      and role in ('registrato', 'iscritto')
      and comune is null
    )
  );

create or replace function public.forum_puo_scrivere_articolo(destinazione text)
returns boolean
language sql
stable
security definer
set search_path = public
as $$
  select exists (
    select 1 from public.profiles p
    where p.id = auth.uid()
      and p.blocked = false
      and (
        p.role in ('admin', 'staff')
        or (p.role = 'publisher' and p.comune = destinazione)
      )
  );
$$;

revoke all on function public.forum_puo_scrivere_articolo(text) from public, anon;
grant execute on function public.forum_puo_scrivere_articolo(text) to authenticated;

create table if not exists public.articoli_sito (
  id uuid primary key default gen_random_uuid(),
  comune text,
  titolo text not null check (char_length(titolo) between 3 and 180),
  corpo text not null check (char_length(corpo) between 1 and 15000),
  immagine_url text,
  author_id uuid not null references public.profiles (id) on delete cascade,
  pubblicato boolean not null default true,
  created_at timestamptz not null default now(),
  constraint articoli_sito_comune_check check (
    comune is null
    or comune in (
      'sezze', 'fondi', 'cisterna-di-latina', 'priverno', 'monte-san-biagio',
      'roccasecca-dei-volsci', 'cori', 'bassiano', 'norma', 'lenola',
      'sermoneta', 'terracina', 'rocca-massima', 'roccagorga', 'ceccano', 'sonnino'
    )
  ),
  constraint articoli_sito_immagine_check check (
    immagine_url is null
    or (
      immagine_url ~ '^https://[^[:space:]]+$'
      and char_length(immagine_url) <= 500
    )
  )
);

alter table public.articoli_sito enable row level security;
revoke all on public.articoli_sito from public, anon, authenticated;
grant select on public.articoli_sito to anon, authenticated;
grant insert, update, delete on public.articoli_sito to authenticated;

drop policy if exists articoli_sito_leggi on public.articoli_sito;
create policy articoli_sito_leggi on public.articoli_sito
  for select to anon, authenticated
  using (pubblicato = true);

drop policy if exists articoli_sito_crea on public.articoli_sito;
create policy articoli_sito_crea on public.articoli_sito
  for insert to authenticated
  with check (
    author_id = auth.uid()
    and pubblicato = true
    and public.forum_puo_scrivere_articolo(comune)
  );

drop policy if exists articoli_sito_aggiorna on public.articoli_sito;
create policy articoli_sito_aggiorna on public.articoli_sito
  for update to authenticated
  using (
    public.forum_puo_scrivere_articolo(comune)
    and (
      public.forum_ruolo() in ('admin', 'staff')
      or author_id = auth.uid()
    )
  )
  with check (
    public.forum_puo_scrivere_articolo(comune)
    and pubblicato = true
    and (
      public.forum_ruolo() in ('admin', 'staff')
      or author_id = auth.uid()
    )
  );

drop policy if exists articoli_sito_cancella on public.articoli_sito;
create policy articoli_sito_cancella on public.articoli_sito
  for delete to authenticated
  using (
    public.forum_puo_scrivere_articolo(comune)
    and (
      public.forum_ruolo() in ('admin', 'staff')
      or author_id = auth.uid()
    )
  );
