{#
  Override dbt's default schema-name generation so custom schemas are used
  verbatim.  Without this, dbt would produce "main_staging" / "main_marts"
  instead of the clean "staging" / "marts" we want.
#}

{% macro generate_schema_name(custom_schema_name, node) -%}
    {%- if custom_schema_name is none -%}
        {{ target.schema }}
    {%- else -%}
        {{ custom_schema_name | trim }}
    {%- endif -%}
{%- endmacro %}
