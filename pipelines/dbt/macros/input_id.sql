{% macro input_id(name) -%}
  {% set value = var(name) | string %}
  {% set pattern = '^[0-9]{7}$' if name == 'city_geoid' else '^[0-9a-f]{64}$' %}
  {% if not modules.re.fullmatch(pattern, value) %}
    {{ exceptions.raise_compiler_error('Invalid pinned input: ' ~ name) }}
  {% endif %}
  '{{ value }}'
{%- endmacro %}
