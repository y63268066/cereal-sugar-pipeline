-- One row per Nutri-Score grade (A-E). Products without a valid grade are left out.

with cereals as (

    select * from {{ ref('stg_cereals') }}
    where nutriscore_grade is not null

)

select
    nutriscore_grade,
    count(*)                                         as product_count,
    count(sugar_100g)                                as products_with_sugar,
    round(avg(sugar_100g), 2)                        as avg_sugar_100g,
    round(median(sugar_100g), 2)                     as median_sugar_100g,
    round(avg(fiber_100g), 2)                        as avg_fiber_100g,
    count(nova_group)                                as products_with_nova,
    count_if(is_ultra_processed)                     as ultra_processed_count,
    round(count_if(is_ultra_processed) / nullif(count(nova_group), 0), 3)
                                                     as pct_ultra_processed
from cereals
group by nutriscore_grade
