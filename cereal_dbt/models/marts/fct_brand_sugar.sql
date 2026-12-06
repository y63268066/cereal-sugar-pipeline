-- One row per brand with at least var('min_products_per_brand') products.
-- The Streamlit app raises that minimum further with a slider.

with cereals as (

    select * from {{ ref('stg_cereals') }}
    where brand is not null

)

select
    brand,
    count(*)                                         as product_count,
    count(sugar_100g)                                as products_with_sugar,
    round(avg(sugar_100g), 2)                        as avg_sugar_100g,
    round(median(sugar_100g), 2)                     as median_sugar_100g,
    min(sugar_100g)                                  as min_sugar_100g,
    max(sugar_100g)                                  as max_sugar_100g,
    count(nova_group)                                as products_with_nova,
    count_if(is_ultra_processed)                     as ultra_processed_count,
    round(count_if(is_ultra_processed) / nullif(count(nova_group), 0), 3)
                                                     as pct_ultra_processed,
    mode(nutriscore_grade)                           as most_common_grade
from cereals
group by brand
having count(*) >= {{ var('min_products_per_brand', 3) }}
