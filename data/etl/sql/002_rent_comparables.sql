-- 002_rent_comparables.sql
-- 建立比較案例表 stats.rent_comparables：591 與實價登錄整理成同一種格式，供後端以 H3 網格查詢。
-- 執行方式：先執行 001_geo_stats.sql，再到 Supabase SQL Editor 貼上執行；可重複執行。
-- 資料由 etl.rent.build_comparables 寫入。

create table if not exists stats.rent_comparables (
    source               text not null,              -- 'rental591' | 'rental591_history'（刊登價）| 'lvr'（成交價），刊登價與成交價不可直接混算
    source_id            text not null,              -- 591：網址上的物件編號；lvr：serial_no
    h3_r10               text not null,              -- H3 解析度 10 網格代碼，由 lat/lng 計算
    lat                  double precision not null,  -- 緯度（WGS84）
    lng                  double precision not null,  -- 經度（WGS84）
    geocode_precision    text not null,              -- 'listing'：刊登座標 | 'address'：門牌地址定位（TGOS）
    address              text,                       -- 來源地址
    room_type            text not null,              -- 統一房型（stats.room_type_map）
    rent_twd_per_month   numeric not null,           -- 租金（元/月）
    area_ping            numeric,                    -- 坪數（坪）
    floor                integer,                    -- 樓層；負數為地下樓層
    total_floors         integer,                    -- 總樓層
    building_type        text,                       -- 建物型態，例如 公寓、電梯大樓
    building_age_years   numeric,                    -- 屋齡（年）
    event_date           date not null,              -- rental591：最後一次看到仍在刊登的日期；rental591_history：月快照的 1 日；lvr：租賃日期
    computed_at          timestamptz not null default now(),
    primary key (source, source_id)
);
-- 社會住宅包租代管案件（只有 lvr 有）：租金明顯低於一般市場，估市價時應排除或分開看
alter table stats.rent_comparables
    add column if not exists is_social_housing boolean not null default false;
create index if not exists rent_comparables_h3_idx
    on stats.rent_comparables (h3_r10, room_type, event_date);
comment on table stats.rent_comparables is '租金比較案例（591 刊登價、實價登錄成交價），每個物件或每筆成交一列';

-- 權限：service_role 可寫；anon / authenticated 唯讀（與 001 相同）
grant all on stats.rent_comparables to service_role;
grant select on stats.rent_comparables to anon, authenticated;
alter table stats.rent_comparables enable row level security;
drop policy if exists "public read" on stats.rent_comparables;
create policy "public read" on stats.rent_comparables for select using (true);

-- 讓 REST API 立刻認得新表
notify pgrst, 'reload schema';
