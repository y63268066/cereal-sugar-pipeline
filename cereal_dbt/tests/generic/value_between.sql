{#
  Fails for any non-null value outside [min_value, max_value].
  Usage in schema.yml:
    - value_between:
        arguments:
          min_value: 0
          max_value: 100
#}
{% test value_between(model, column_name, min_value, max_value) %}

select {{ column_name }}
from {{ model }}
where {{ column_name }} is not null
  and ({{ column_name }} < {{ min_value }} or {{ column_name }} > {{ max_value }})

{% endtest %}
