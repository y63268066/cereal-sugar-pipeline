-- Every graded product in staging should be counted exactly once in fct_sugar_by_grade.
-- Returns a row (= test failure) if the totals differ.

with staged as (
    select count(*) as n from {{ ref('stg_cereals') }} where nutriscore_grade is not null
),

mart as (
    select sum(product_count) as n from {{ ref('fct_sugar_by_grade') }}
)

select staged.n as staged_count, mart.n as mart_count
from staged cross join mart
where staged.n != mart.n
