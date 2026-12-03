-- 001_geo_stats.sql
-- 建立空間運算單位（geo）與租金統計（stats）兩個 schema。
-- 執行方式：Supabase SQL Editor 貼上執行；可重複執行（IF NOT EXISTS / ON CONFLICT）。
-- 執行後請到 Settings → API → Exposed schemas 加入 geo、stats（以及 rental591_history），
-- ETL 腳本才能透過 REST（SUPABASE_SECRET）寫入。

create schema if not exists geo;
create schema if not exists stats;

-- =========================================================
-- geo.village：臺北市里界（來源 data.taipei 臺北市里界圖，TWD97 → WGS84）
-- =========================================================
create table if not exists geo.village (
    village_code   text primary key,                -- 里代碼（來源圖層原始代碼）
    village_name   text not null,                   -- 里名
    district_name  text not null,                   -- 行政區名
    area_m2        double precision,                -- 面積（平方公尺，TWD97 計算）
    geom           extensions.geometry(MultiPolygon, 4326) not null,
    source_updated text,                            -- 來源資料版本/更新日期
    updated_at     timestamptz not null default now()
);
create index if not exists village_geom_gix on geo.village using gist (geom);
comment on table geo.village is '臺北市里界（data.taipei 臺北市里界圖），WGS84';

-- =========================================================
-- geo.h3_r10：覆蓋臺北市的 H3 res10 網格，兼作 h3 → 村里 連結表
-- 歸屬規則：網格中心點落在哪個里就歸哪個里
-- =========================================================
create table if not exists geo.h3_r10 (
    h3_r10         text primary key,                -- H3 解析度 10 網格代碼
    village_code   text references geo.village (village_code),  -- 中心點所在里；落在市界外為 null
    district_name  text,                            -- 行政區名（冗餘，方便查詢）
    lat            double precision not null,       -- 網格中心緯度
    lng            double precision not null,       -- 網格中心經度
    geom           extensions.geometry(Polygon, 4326) not null,
    updated_at     timestamptz not null default now()
);
create index if not exists h3_r10_village_idx on geo.h3_r10 (village_code);
create index if not exists h3_r10_geom_gix on geo.h3_r10 using gist (geom);
comment on table geo.h3_r10 is 'H3 res10 網格（臺北市），village_code 依網格中心點所在里';

-- =========================================================
-- stats.room_type_map：各來源房型 → 統一房型對照表（人工確認用）
-- source_value 為來源原始值；來源為 NULL 時以字串 '(null)' 表示
-- room_type 為 NULL 代表排除，不進統計
-- =========================================================
create table if not exists stats.room_type_map (
    source         text not null,                   -- 房型對照來源：'rental591'（含 rental591_history）| 'lvr'
    source_value   text not null,                   -- 來源原始房型值
    room_type      text,                            -- 統一房型；NULL = 排除
    is_confirmed   boolean not null default false,  -- 人工確認後改為 true
    note           text,
    updated_at     timestamptz not null default now(),
    primary key (source, source_value)
);
comment on table stats.room_type_map is '房型對照表：來源房型 → 統一房型（NULL = 排除）';

insert into stats.room_type_map (source, source_value, room_type, note) values
    ('rental591', '整層住家',     '整層住家', null),
    ('rental591', '獨立套房',     '獨立套房', null),
    ('rental591', '分租套房',     '分租套房', null),
    ('rental591', '雅房',         '雅房',     null),
    ('rental591', '車位',         null,       '非居住用，排除'),
    ('lvr',       '整棟(戶)出租', '整層住家', null),
    ('lvr',       '獨立套房',     '獨立套房', null),
    ('lvr',       '分租套房',     '分租套房', null),
    ('lvr',       '分租雅房',     '雅房',     null),
    ('lvr',       '分層出租',     null,       '待確認：併入整層住家或排除（275 筆）'),
    ('lvr',       '(null)',       null,       '待確認：出租型態空值，是否以格局推估（6,178 筆）')
on conflict (source, source_value) do nothing;

-- =========================================================
-- stats.rent_monthly_village / stats.rent_monthly_h3：各月 × 空間單位 × 統一房型 租金統計
-- 不做樣本數門檻過濾，n 如實寫入；顯示時再由前端/後端決定門檻
-- =========================================================
create table if not exists stats.rent_monthly_village (
    source                      text not null,     -- 'rental591_history' | 'rental591' | 'lvr'
    month                       date not null,     -- 該月 1 日
    village_code                text not null references geo.village (village_code),
    room_type                   text not null,     -- 統一房型
    n                           integer not null,  -- 樣本數（筆）
    mean_rent_twd_per_month     numeric,           -- 平均租金（元/月）
    median_rent_twd_per_month   numeric,           -- 中位數租金（元/月）
    n_with_area                 integer not null,  -- 有有效坪數的樣本數（筆）
    mean_rent_twd_per_ping      numeric,           -- 平均單價（元/坪/月）
    median_rent_twd_per_ping    numeric,           -- 中位數單價（元/坪/月）
    computed_at                 timestamptz not null default now(),
    primary key (source, month, village_code, room_type)
);

create table if not exists stats.rent_monthly_h3 (
    source                      text not null,
    month                       date not null,
    h3_r10                      text not null references geo.h3_r10 (h3_r10),
    room_type                   text not null,
    n                           integer not null,
    mean_rent_twd_per_month     numeric,
    median_rent_twd_per_month   numeric,
    n_with_area                 integer not null,
    mean_rent_twd_per_ping      numeric,
    median_rent_twd_per_ping    numeric,
    computed_at                 timestamptz not null default now(),
    primary key (source, month, h3_r10, room_type)
);
comment on table stats.rent_monthly_village is '各月 × 里 × 統一房型 租金統計（n 不設門檻）';
comment on table stats.rent_monthly_h3 is '各月 × H3 res10 × 統一房型 租金統計（n 不設門檻）';

-- =========================================================
-- 權限：service_role 可寫；anon / authenticated 唯讀（RLS + select policy）
-- =========================================================
grant usage on schema geo, stats to anon, authenticated, service_role;
grant all on all tables in schema geo, stats to service_role;
grant select on all tables in schema geo, stats to anon, authenticated;

do $$
declare t record;
begin
    for t in select schemaname, tablename from pg_tables where schemaname in ('geo', 'stats') loop
        execute format('alter table %I.%I enable row level security', t.schemaname, t.tablename);
        if not exists (
            select 1 from pg_policies
            where schemaname = t.schemaname and tablename = t.tablename and policyname = 'public read'
        ) then
            execute format('create policy "public read" on %I.%I for select using (true)', t.schemaname, t.tablename);
        end if;
    end loop;
end $$;
