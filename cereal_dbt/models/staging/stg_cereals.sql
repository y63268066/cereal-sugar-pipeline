-- One row per product (barcode). Pulls the fields we need out of the nested
-- JSON, cleans brand / Nutri-Score / NOVA values, and removes duplicate barcodes.

with source as (

    select * from {{ source('raw', 'cereal_products') }}

),

parsed as (

    select
        raw_json:code::varchar                                        as barcode,
        nullif(trim(raw_json:product_name::varchar), '')              as product_name,
        -- brands is one string like "Kellogg's, Kellanova"; keep the first one
        nullif(trim(split_part(raw_json:brands::varchar, ',', 1)), '') as brand_raw,
        lower(trim(raw_json:nutriscore_grade::varchar))               as nutriscore_raw,
        try_to_number(raw_json:nova_group::varchar)                   as nova_raw,
        try_to_double(raw_json:nutriments:sugars_100g::varchar)       as sugar_raw,
        try_to_double(raw_json:nutriments:"energy-kcal_100g"::varchar) as energy_kcal_100g,
        try_to_double(raw_json:nutriments:fiber_100g::varchar)        as fiber_100g,
        to_timestamp_ntz(try_to_number(raw_json:last_modified_t::varchar)) as off_last_modified_at,
        extracted_at,
        loaded_at
    from source

),

deduped as (

    select *
    from parsed
    where barcode is not null
    qualify row_number() over (
        partition by barcode
        order by off_last_modified_at desc nulls last
    ) = 1

),

brand_aliases as (

    select * from {{ ref('brand_aliases') }}

)

select
    d.barcode,
    d.product_name,
    -- known spellings map to one name; everything else gets consistent capitalization
    coalesce(a.canonical_brand, initcap(d.brand_raw, ' -'))   as brand,
    d.brand_raw,

    case when d.nutriscore_raw in ('a', 'b', 'c', 'd', 'e')
         then upper(d.nutriscore_raw) end                       as nutriscore_grade,

    case when d.nova_raw between 1 and 4
         then d.nova_raw::int end                               as nova_group,
    case when d.nova_raw between 1 and 4
         then d.nova_raw = 4 end                                as is_ultra_processed,

    -- missing or impossible sugar values stay null (never 0), so averages are not flattered
    case when d.sugar_raw between 0 and 100
         then round(d.sugar_raw, 2) end                         as sugar_100g,
    case when d.energy_kcal_100g between 0 and 900
         then round(d.energy_kcal_100g, 1) end                  as energy_kcal_100g,
    case when d.fiber_100g between 0 and 100
         then round(d.fiber_100g, 2) end                        as fiber_100g,

    d.off_last_modified_at,
    d.extracted_at,
    d.loaded_at

from deduped d
left join brand_aliases a
    on lower(d.brand_raw) = a.raw_brand
