-- Articoli del Gruppo territoriale.
-- comune vuoto = articolo solo del gruppo, visibile solo in quella pagina.
-- comune valorizzato = stesso articolo in pagina comune e nel Gruppo territoriale.
-- Idempotente. Non usa la service_role.

alter table public.articoli_sito alter column comune drop not null;

alter table public.articoli_sito drop constraint if exists articoli_sito_comune_check;
alter table public.articoli_sito
  add constraint articoli_sito_comune_check
  check (
    comune is null
    or comune in (
      'sezze', 'fondi', 'cisterna-di-latina', 'priverno', 'monte-san-biagio',
      'roccasecca-dei-volsci', 'cori', 'bassiano', 'norma', 'lenola',
      'sermoneta', 'terracina', 'rocca-massima', 'roccagorga', 'ceccano', 'sonnino'
    )
  );
